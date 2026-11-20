#!/usr/bin/env bash
# Permanent archive of all jane-hegemon data to s3://exowatt-jane-hegemon-archive (docs/operations/data-archive.md).
#
#   archive.sh sync [--reason R] [--lineage L] [--only GLOB]
#                                                sync every source (or prefixes matching GLOB), refresh INDEX.json + INDEX.md
#   archive.sh restore <prefix> <dest>           download a prefix (and recreate its symlinks); never vault-sealed/
#   archive.sh verify <local-dir> <prefix> [--quick] [--keep DIR]
#                                                sha256 of every local file vs a fresh restore (default), or
#                                                md5/ETag (single-part) and size (multipart) without download (--quick)
#   archive.sh ensure-bucket                     (re)apply versioning, BPA, encryption, lifecycle, policy, tags
#   archive.sh sources                           print the prefix -> source table
#
# Rules: never deletes anything (no --delete, no expiration); every aws call is bounded with `timeout`; runs at low
# priority (nice 19, ionice idle, CPUQuota=100% via `systemd-run --user --scope` or the unit's own cgroup); one sync at a
# time (flock: a second invocation waits); secrets are scanned for and excluded before upload; the Vault's sealed
# objects are copied server-side only (never decrypted, never on local disk). Log: /data/jane-hegemon/archive/archive.log.
set -uo pipefail

export AWS_PROFILE=${AWS_PROFILE:-exowatt-sso} AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1
export AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off GIT_TERMINAL_PROMPT=0
export PATH=/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin:$PATH
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}

BUCKET=${JH_ARCHIVE_BUCKET:-exowatt-jane-hegemon-archive}
ROOT=${JH_ROOT:-/data/jane-hegemon}
REPO=${JH_REPO:-$HOME/src/jane-hegemon}
ADIR=${JH_ARCHIVE_DIR:-$ROOT/archive}
LOG=$ADIR/archive.log
VAULT_SRC=s3://exowatt-ml-models-340752802981/jane-hegemon/vault/
VAULT_KMS=arn:aws:kms:us-east-1:340752802981:key/f8e7e57d-f4b9-4838-8833-63bc6fe0e8bd   # alias/aws/s3, as the Vault
ADMIN_ROLE='arn:aws:iam::340752802981:role/aws-reserved/sso.amazonaws.com/*/AWSReservedSSO_AdministratorAccess_*'
SYNC_TIMEOUT=${JH_ARCHIVE_SYNC_TIMEOUT:-10800}

# Code checkouts and scratch: code lives in git, never archived (also skipped: wt-*, tmp-*, *.tmp and any dir with a
# .git). Anything else that appears under $ROOT is archived under other/<name> automatically, so new data dirs are
# never silently left out.
CODE_DIRS=" lab src wt orbsrc repo tmp-snap tmp archive restore-test libhistory "   # libhistory: a code clone + scratch
# Sealed exposure data (D44 addendum, Nov 18): first-time validation runs live in $ROOT/sealed/ft-validate/<TID>/ and go
# ONLY to the deny-read prefix vault-sealed/ft-validate/ (SSE-KMS, like the Vault's objects); never to a normal prefix.
SEALED_DIRS=" sealed "
SEALED_SRC=$ROOT/sealed/ft-validate

# Name patterns that are never uploaded (matched on the file name, case-insensitive).
SECRET_NAMES=(.env '.env.*' '*.env' '*key*' '*secret*' '*credential*' '*password*' '*passwd*' '*.pem' '*.p12' '*.pfx'
              'id_rsa*' 'id_dsa*' 'id_ecdsa*' 'id_ed25519*' .netrc .npmrc .pypirc auth.json '*.kubeconfig')
# Content patterns (ripgrep): any file containing one is never uploaded.
SECRET_RE=('\bsk-[A-Za-z0-9_-]{20,}' '\bAKIA[0-9A-Z]{16}\b' '\bASIA[0-9A-Z]{16}\b' '-----BEGIN [A-Z ]*PRIVATE KEY'
           '(?i)aws_secret_access_key' '(?i)aws_session_token' '(?i)\bbearer [A-Za-z0-9._~+/=-]{20,}'
           '(?i)x-api-key["'"'"']?\s*[:=]\s*["'"'"']?[A-Za-z0-9._-]{16,}' '\bgh[pousr]_[A-Za-z0-9]{30,}'
           'github_pat_[A-Za-z0-9_]{30,}' '\bxox[abpors]-[A-Za-z0-9-]{10,}' '\bhg_[A-Za-z0-9]{20,}'
           '\beyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.'
           '(?i)"(api_?key|apikey|access_?token|auth_?token|password|client_secret|private_key)"\s*:\s*"[^"]{12,}"')

mkdir -p "$ADIR/excluded" "$ADIR/stamps" "$ADIR/symlinks"
log() { printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG" >&2; }
die() { log "ERROR: $*"; exit 1; }

# Low priority everywhere. The systemd units set JH_ARCHIVE_SCOPED=1 and carry CPUQuota=100% themselves.
if [ -z "${JH_ARCHIVE_SCOPED:-}" ] && [ "${1:-}" != sources ] && command -v systemd-run >/dev/null; then
  export JH_ARCHIVE_SCOPED=1
  exec systemd-run --user --scope -q -p CPUQuota=100% -p MemoryMax=4G -- nice -n 19 ionice -c3 "$0" "$@"
fi
renice -n 19 $$ >/dev/null 2>&1; ionice -c3 -p $$ >/dev/null 2>&1

aws_() { timeout "${T:-300}" "${JH_AWS_BIN:-aws}" "$@" --no-cli-pager; }

# --- a sync that cannot authenticate is loud, never silent (overseer, Nov 17) --------------------------------------
# The archive runs on Felipe's SSO session (no long-lived IAM keys, by design). When the session lapses:
#   ADIR/STALLED      first failure time; a change-ledger row `archive-stalled` in the active lineage (the Ansible
#                     console shows any ledger kind as a journal note)
#   ADIR/STALLED-1H   written once the stall passes 1 h (+ a second ledger row): Hegemon reports it to the overseer
# The first sync that authenticates again writes `archive-resumed` and clears both. Data waits on /data meanwhile.
active_lineage_dir() {
  local d best="" n bn=-1
  for d in "$ROOT"/runs/lineage-*; do
    [ -f "$d/ADOPTION-RULE.md" ] && [ ! -f "$d/ended.json" ] || continue
    n=${d##*lineage-}; [[ $n =~ ^[0-9]+$ ]] || continue
    [ "$n" -gt "$bn" ] && { bn=$n; best=$d; }
  done
  echo "$best"
}
ledger_row() {  # kind summary
  local run; run=$(active_lineage_dir); [ -n "$run" ] || return 0
  python3 - "$run/change-ledger.jsonl" "$1" "$2" <<'PYEOF'
import json, sys, time
path, kind, summary = sys.argv[1:4]
row = {"schemaVersion": 1, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "side": "teacher",
       "actor": "archive", "kind": kind, "subject": "archive", "summary": summary}
with open(path, "a") as f:
    f.write(json.dumps(row) + "\n")
PYEOF
}
stalled() {
  local now first age
  now=$(date -u +%s)
  if [ ! -f "$ADIR/STALLED" ]; then
    date -u +%FT%TZ > "$ADIR/STALLED"
    ledger_row archive-stalled "archive sync cannot authenticate to AWS (SSO session lapsed?); uploads paused, data waits on /data. Fix: aws sso login --profile exowatt-sso"
    log "STALLED: AWS auth failed; wrote $ADIR/STALLED and a change-ledger row"
  fi
  first=$(date -u -d "$(cat "$ADIR/STALLED")" +%s 2>/dev/null || echo "$now"); age=$(( (now - first) / 60 ))
  if [ "$age" -ge 60 ] && [ ! -f "$ADIR/STALLED-1H" ]; then
    echo "stalled since $(cat "$ADIR/STALLED") (${age} min)" > "$ADIR/STALLED-1H"
    ledger_row archive-stalled "archive sync still cannot authenticate after ${age} min (since $(cat "$ADIR/STALLED")); a human runs: aws sso login --profile exowatt-sso"
    log "STALLED over 1 h: wrote $ADIR/STALLED-1H"
  fi
}
resumed() {
  [ -f "$ADIR/STALLED" ] || return 0
  local since; since=$(cat "$ADIR/STALLED")
  ledger_row archive-resumed "archive sync authenticates again (stalled since $since); catching up"
  rm -f "$ADIR/STALLED" "$ADIR/STALLED-1H"
  log "RESUMED after a stall since $since"
}

# prefix|source|extra aws excludes (space separated globs, relative to source)|extra find prunes
sources() {
  local d n
  for d in "$ROOT"/runs/*/; do [ -d "$d" ] && n=$(basename "$d") && echo "runs/$n|${d%/}||"; done
  cat <<EOF
libs|$ROOT/libs||
models|$ROOT/models||
smoke|$ROOT/smoke||
parity/mj|$ROOT/mj|uv-cache/* venv/*|uv-cache venv
parity/mjprobe|$ROOT/mjprobe|src/*|src
parity/janegate|$ROOT/janegate|src/* */__pycache__/* __pycache__/*|src __pycache__
findings|$ROOT/findings||
analysis|$ROOT/analysis||
fleet|$ROOT/fleet||
stage|$ROOT/stage|src/*|src
stage-logs|$ROOT/stage-logs||
notes/briefs|$ROOT/briefs||
notes/hegemon|$REPO/.pi/notes||
context/ingest|$ROOT/ingest||
context/deck|$ROOT/deck||
context/deck-shots|$ROOT/deck-shots||
vault/digests|$REPO/vault/digests||
library-history/library.git|$ROOT/library.git||
reference|$ROOT/reference||
EOF
  for d in "$ROOT"/*/; do
    n=$(basename "$d")
    case " runs libs models smoke mj mjprobe janegate findings analysis fleet stage stage-logs briefs ingest deck deck-shots library.git reference $CODE_DIRS $SEALED_DIRS" in
      *" $n "*) continue ;;
    esac
    case $n in wt-*|*.tmp|tmp-*) continue ;; esac            # worker worktrees / scratch
    [ -e "$d/.git" ] && continue                              # any other git checkout is code
    echo "other/$n|${d%/}||"
  done
}

safe() { echo "$1" | tr '/' '+'; }

# Single files under $ROOT archived as they are: "<file>|<prefix>" (the library history's console index).
ROOT_FILES="library-index.json|library-history"
sync_root_files() {
  local f prefix rc fail=0
  for e in $ROOT_FILES; do
    f=${e%%|*}; prefix=${e#*|}
    [ -n "$ONLY" ] && [[ $prefix != $ONLY ]] && continue
    [ -f "$ROOT/$f" ] || { log "skip $prefix/$f: $ROOT/$f missing"; continue; }
    local stamp=$ADIR/stamps/$(safe "$prefix/$f").synced
    [ -f "$stamp" ] && ! [ "$ROOT/$f" -nt "$stamp" ] && continue     # unchanged since the last upload
    T=120 aws_ s3 cp "$ROOT/$f" "s3://$BUCKET/$prefix/$f" --only-show-errors >> "$LOG" 2>&1; rc=$?
    log "sync $prefix/$f <- $ROOT/$f rc=$rc"
    if [ $rc -eq 0 ]; then touch -r "$ROOT/$f" "$stamp"; else fail=$((fail + 1)); fi
  done
  return $fail
}

# Files (relative paths) under $1, minus prunes $2, NUL-separated. Optional $3: only files newer than this stamp.
list_files() {
  local src=$1 prunes=$2 newer=${3:-} args=() p
  for p in $prunes; do args+=(-path "./$p" -prune -o); done
  (cd "$src" && timeout 600 find . "${args[@]}" -type f ${newer:+-newer "$newer"} -printf '%P\0')
}

# Secret scan: name hits (all files) + content hits (files changed since the last scan). The excluded set only grows.
# Returns non-zero if the content scan did not finish (then the source is not synced this time).
scan() {
  local prefix=$1 src=$2 prunes=$3 s ex stamp new nargs=() rx=() p r rc
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt; stamp=$ADIR/stamps/$s.scanned; new=$stamp.new
  touch "$ex"; : > "$new"
  for p in "${SECRET_NAMES[@]}"; do nargs+=(-o -iname "$p"); done
  for r in "${SECRET_RE[@]}"; do rx+=(-e "$r"); done
  local before; before=$(wc -l < "$ex")
  (cd "$src" && timeout 600 find . \( $(for p in $prunes; do printf -- '-path ./%s -o ' "$p"; done) -false \) -prune \
     -o -type f \( -false "${nargs[@]}" \) -printf '%P\n') > "$ex.names"
  list_files "$src" "$prunes" "$( [ -f "$stamp" ] && echo "$stamp")" \
    | (cd "$src" && timeout 1800 xargs -0 -r rg -l --no-messages --hidden --no-ignore "${rx[@]}" --) > "$ex.content"
  rc=$?   # xargs: 0 = no rg run matched-nothing, 123 = some rg returned 1/2 (no match / vanished file); else failed
  cat "$ex" "$ex.names" "$ex.content" | LC_ALL=C sort -u > "$ex.tmp" && mv "$ex.tmp" "$ex"
  rm -f "$ex.names" "$ex.content"
  local after; after=$(wc -l < "$ex")
  [ "$after" -gt "$before" ] && log "secret-scan $prefix: $((after - before)) new exclusion(s): $(tail -n +$((before + 1)) "$ex" | head -20 | tr '\n' ' ')"
  if [ $rc -ne 0 ] && [ $rc -ne 123 ]; then rm -f "$new"; log "secret-scan $prefix: content scan incomplete (rc=$rc); not syncing it"; return 1; fi
  mv "$new" "$stamp"
}

# Escape aws-cli glob metacharacters in a literal path.
glob_escape() { sed -e 's/\[/[[]/g' -e 's/\*/[*]/g' -e 's/?/[?]/g'; }

sync_one() {
  local prefix=$1 src=$2 globs=$3 prunes=$4 s ex args=() g rc
  [ -d "$src" ] || { log "skip $prefix: $src missing"; return 0; }
  scan "$prefix" "$src" "$prunes" || return 1
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt
  for g in $globs; do args+=(--exclude "$g"); done
  [ "$prefix" = parity/mjprobe ] || [ "$prefix" = parity/janegate ] && args+=(--include src/SRC_COMMIT)
  while IFS= read -r g; do [ -n "$g" ] && args+=(--exclude "$(printf '%s' "$g" | glob_escape)"); done < "$ex"
  # symlinks are not followed (they point into shared/ which is synced anyway); record them for restore
  (cd "$src" && timeout 600 find . $(for p in $prunes; do printf -- '-path ./%s -prune -o ' "$p"; done) -type l \
     -printf '%P\t%l\n') > "$ADIR/symlinks/$s.tsv"
  T=$SYNC_TIMEOUT aws_ s3 sync "$src/" "s3://$BUCKET/$prefix/" --no-follow-symlinks --only-show-errors "${args[@]}" \
    >> "$LOG" 2>&1; rc=$?
  T=120 aws_ s3 cp "$ADIR/symlinks/$s.tsv" "s3://$BUCKET/meta/symlinks/$s.tsv" --only-show-errors >> "$LOG" 2>&1
  T=120 aws_ s3 cp "$ex" "s3://$BUCKET/meta/excluded/$s.txt" --only-show-errors >> "$LOG" 2>&1
  # local stats of the synced set (files minus prunes minus exclusions)
  local stats
  stats=$(list_files "$src" "$prunes" | python3 -c '
import os, sys
src, ex = sys.argv[1], set(open(sys.argv[2]).read().split("\n"))
n = b = 0
for p in sys.stdin.buffer.read().split(b"\0"):
    if not p: continue
    q = p.decode("utf-8", "surrogateescape")
    if q in ex: continue
    try: b += os.lstat(os.path.join(src, q)).st_size; n += 1
    except OSError: pass
print(n, b)' "$src" "$ex")
  record "$prefix" "$src" "$rc" $stats "$(wc -l < "$ex")"
  log "sync $prefix <- $src rc=$rc files=${stats% *} bytes=${stats#* }"
  return $rc
}

# First-time validation runs (sealed exposure data): uploaded only under the deny-read vault-sealed/ft-validate/, SSE-KMS
# with the Vault's key, after the same secret scan as every source. `restore` refuses vault-sealed*.
sync_sealed() {
  local prefix=vault-sealed/ft-validate s ex args=() g rc
  [ -d "$SEALED_SRC" ] || { log "skip $prefix: $SEALED_SRC missing"; return 0; }
  scan "$prefix" "$SEALED_SRC" "" || return 1
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt
  while IFS= read -r g; do [ -n "$g" ] && args+=(--exclude "$(printf '%s' "$g" | glob_escape)"); done < "$ex"
  T=$SYNC_TIMEOUT aws_ s3 sync "$SEALED_SRC/" "s3://$BUCKET/$prefix/" --no-follow-symlinks --only-show-errors \
    --sse aws:kms --sse-kms-key-id "$VAULT_KMS" "${args[@]}" >> "$LOG" 2>&1; rc=$?
  local stats; stats=$(list_files "$SEALED_SRC" "" | tr -cd '\0' | wc -c)
  record "$prefix" "$SEALED_SRC" "$rc" "$stats" 0 "$(wc -l < "$ex")"
  log "sync $prefix <- $SEALED_SRC rc=$rc files=$stats (deny-read, SSE-KMS)"
  return $rc
}

STATE=$ADIR/index-state.json
record() {  # prefix source rc files bytes excluded
  python3 - "$STATE" "$@" "$REASON" <<'PY'
import json, os, sys, time
st, prefix, src, rc, files, nbytes, excl, reason = sys.argv[1:9]
d = json.load(open(st)) if os.path.exists(st) else {"prefixes": {}, "boundaries": {}}
e = d["prefixes"].setdefault(prefix, {})
e.update(source=src, last_attempt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), last_reason=reason,
         last_rc=int(rc), files=int(files), bytes=int(nbytes), excluded_files=int(excl))
if int(rc) == 0:
    e["last_sync"], e["reason"] = e["last_attempt"], reason
if prefix.startswith("runs/"):
    try: e["generation"] = json.load(open(os.path.join(src, "state.json"))).get("gen")
    except Exception: pass
json.dump(d, open(st + ".tmp", "w"), indent=1, sort_keys=True); os.replace(st + ".tmp", st)
PY
}

write_index() {
  python3 - "$STATE" "$BUCKET" "$ADIR" "$@" <<'PY'
import json, os, sys, time
st, bucket, adir = sys.argv[1:4]
extra = sys.argv[4:]
d = json.load(open(st)) if os.path.exists(st) else {"prefixes": {}, "boundaries": {}}
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
if extra and extra[0] == "boundary":
    lin, gen = extra[1], extra[2]
    d["boundaries"].setdefault(lin, []).append({"generation": None if gen == "" else int(gen), "ts": now})
    d["boundaries"][lin] = d["boundaries"][lin][-200:]
d["bucket"], d["updated"] = bucket, now
json.dump(d, open(st + ".tmp", "w"), indent=1, sort_keys=True); os.replace(st + ".tmp", st)
idx = {"bucket": f"s3://{bucket}", "updated": now, "prefixes": d["prefixes"], "boundaries": d["boundaries"],
       "never_deleted": True, "doc": "https://jane-hegemon.docs.exowatt.com/operations/data-archive/"}
json.dump(idx, open(os.path.join(adir, "INDEX.json"), "w"), indent=1, sort_keys=True)
L = [f"# s3://{bucket}", "", f"Updated {now}. Every prefix, its source on devbox-farce, the synced set "
     "(files/bytes after exclusions), and the last successful sync. Nothing here is ever deleted.", "",
     "| prefix | source | files | bytes | excluded | last sync | reason | gen | last rc |", "|---|---|---:|---:|---:|---|---|---:|---:|"]
for p in sorted(d["prefixes"]):
    e = d["prefixes"][p]
    L.append(f"| `{p}/` | `{e.get('source','')}` | {e.get('files','')} | {e.get('bytes','')} | {e.get('excluded_files','')} | "
             f"{e.get('last_sync','never')} | {e.get('reason','')} | {e.get('generation','')} | {e.get('last_rc','')} |")
L += ["", "## Generation boundaries", ""]
for lin, rows in sorted(d["boundaries"].items()):
    last = rows[-1]
    L.append(f"- {lin}: last boundary sync at generation {last['generation']} ({last['ts']}), {len(rows)} recorded")
open(os.path.join(adir, "INDEX.md"), "w").write("\n".join(L) + "\n")
PY
  T=120 aws_ s3 cp "$ADIR/INDEX.json" "s3://$BUCKET/INDEX.json" --only-show-errors --content-type application/json >> "$LOG" 2>&1
  T=120 aws_ s3 cp "$ADIR/INDEX.md" "s3://$BUCKET/INDEX.md" --only-show-errors --content-type text/markdown >> "$LOG" 2>&1
}

cmd_sync() {
  REASON=manual LINEAGE="" ONLY=""
  while [ $# -gt 0 ]; do case $1 in --reason) REASON=$2; shift 2;; --lineage) LINEAGE=$2; shift 2;;
    --only) ONLY=$2; shift 2;;
    *) die "sync: unknown arg $1";; esac; done
  exec 9>"$ADIR/sync.lock"
  if ! flock -n 9; then
    log "sync ($REASON): another sync is running; waiting on the lock"
    flock -w 14400 9 || die "sync ($REASON): lock wait timed out after 4 h"
  fi
  log "sync start reason=$REASON"
  if ! T=60 aws_ sts get-caller-identity --output text >/dev/null 2>>"$LOG"; then
    stalled
    die "AWS credentials unavailable (SSO expired? a human runs: aws sso login --profile exowatt-sso)"
  fi
  resumed
  local fail=0 prefix src globs prunes
  while IFS='|' read -r -u 3 prefix src globs prunes; do
    # shellcheck disable=SC2053
    [ -n "$ONLY" ] && [[ $prefix != $ONLY ]] && continue
    sync_one "$prefix" "$src" "$globs" "$prunes" </dev/null || fail=$((fail + 1))
  done 3< <(sources)
  sync_root_files || fail=$((fail + 1))
  if [ -n "$ONLY" ] && [[ vault-sealed != $ONLY ]]; then write_index; log "sync done reason=$REASON only=$ONLY failures=$fail"; [ $fail -eq 0 ]; return; fi
  # Vault: sealed ciphertext copied server-side only, re-encrypted under the Vault's own KMS key.
  T=1800 aws_ s3 sync "$VAULT_SRC" "s3://$BUCKET/vault-sealed/" --sse aws:kms --sse-kms-key-id "$VAULT_KMS" \
    --only-show-errors >> "$LOG" 2>&1; local rc=$?
  [ $rc -eq 0 ] || fail=$((fail + 1))
  local vn; vn=$(T=120 aws_ s3 ls --recursive "s3://$BUCKET/vault-sealed/" 2>/dev/null | awk '{n++; b+=$3} END{print n+0, b+0}')
  record vault-sealed "$VAULT_SRC" "$rc" $vn 0
  log "sync vault-sealed <- $VAULT_SRC rc=$rc (server-side, SSE-KMS)"
  sync_sealed || fail=$((fail + 1))
  T=120 aws_ s3 cp "$LOG" "s3://$BUCKET/meta/archive.log" --only-show-errors 2>/dev/null
  if [ -n "$LINEAGE" ]; then
    local gen; gen=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gen",""))' \
      "$ROOT/runs/$LINEAGE/state.json" 2>/dev/null)
    write_index boundary "$LINEAGE" "$gen"; log "boundary $LINEAGE generation=$gen recorded"
  else
    write_index
  fi
  log "sync done reason=$REASON failures=$fail"
  [ $fail -eq 0 ]
}

cmd_restore() {
  [ $# -eq 2 ] || die "usage: restore <prefix> <dest>"
  local prefix=${1%/} dest=$2
  case $prefix in vault-sealed*) die "restore: vault-sealed/ is never downloaded (sealed held-out; use the Vault CLI)";; esac
  mkdir -p "$dest"
  T=$SYNC_TIMEOUT aws_ s3 sync "s3://$BUCKET/$prefix/" "$dest/" --only-show-errors >> "$LOG" 2>&1 \
    || die "restore $prefix failed"
  # recreate symlinks recorded for this prefix (or an ancestor prefix), targets verbatim
  local top rel n=0 tsv path target
  tsv=$(T=60 aws_ s3 ls "s3://$BUCKET/meta/symlinks/" 2>/dev/null | awk '{print $4}')
  for top in $tsv; do
    top=${top%.tsv}; local tp=${top//+//}
    case "$prefix/" in "$tp"/*) ;; *) continue;; esac
    rel=${prefix#"$tp"}; rel=${rel#/}
    while IFS=$'\t' read -r path target; do
      [ -z "$rel" ] || case $path in "$rel"/*) path=${path#"$rel"/};; *) continue;; esac
      [ -e "$dest/$path" ] || [ -L "$dest/$path" ] || { mkdir -p "$(dirname "$dest/$path")"; ln -s "$target" "$dest/$path"; n=$((n + 1)); }
    done < <(T=60 aws_ s3 cp "s3://$BUCKET/meta/symlinks/$top.tsv" - 2>/dev/null)
  done
  log "restore $prefix -> $dest ($(find "$dest" -type f | wc -l) files, $n symlinks)"
}

cmd_verify() {
  local local_dir="" prefix="" quick=0 keep=""
  while [ $# -gt 0 ]; do case $1 in --quick) quick=1; shift;; --keep) keep=$2; shift 2;;
    *) if [ -z "$local_dir" ]; then local_dir=$1; elif [ -z "$prefix" ]; then prefix=${1%/}; else die "verify: extra arg $1"; fi; shift;; esac; done
  [ -n "$local_dir" ] && [ -n "$prefix" ] || die "usage: verify <local-dir> <prefix> [--quick] [--keep DIR]"
  local listing; listing=$(mktemp -p "$ADIR" verify-list.XXXXXX)
  T=900 aws_ s3api list-objects-v2 --bucket "$BUCKET" --prefix "$prefix/" --output json > "$listing" 2>>"$LOG" \
    || die "verify: listing $prefix failed"
  local rdir=""
  if [ $quick -eq 0 ]; then
    rdir=${keep:-$(mktemp -d -p "$ADIR" verify-restore.XXXXXX)}
    cmd_restore "$prefix" "$rdir" || die "verify: restore failed"
  fi
  python3 - "$local_dir" "$prefix" "$listing" "$rdir" "$ADIR" <<'PY'
import datetime, glob, hashlib, json, os, sys
local, prefix, listing, rdir, adir = sys.argv[1:6]
lm = lambda o: datetime.datetime.fromisoformat(o["LastModified"].replace("Z", "+00:00")).timestamp()
objs = {}
for o in (json.load(open(listing)).get("Contents") or []):
    objs[o["Key"][len(prefix) + 1:]] = o
excluded = set()
for f in glob.glob(os.path.join(adir, "excluded", "*.txt")):
    excluded |= {l.strip() for l in open(f) if l.strip()}
def h(p, alg):
    x = hashlib.new(alg)
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""): x.update(c)
    return x.hexdigest()
ok, live, bad, missing, excl, sizeonly = [], [], [], [], [], []
for dp, dn, fn in os.walk(local):
    for n in fn:
        p = os.path.join(dp, n); rel = os.path.relpath(p, local)
        if os.path.islink(p): continue
        if rel not in objs and any(e == rel or e.endswith("/" + rel) for e in excluded): excl.append(rel); continue
        if rel not in objs: missing.append(rel); continue
        if rdir:
            r = os.path.join(rdir, rel)
            if h(p, "sha256") == h(r, "sha256"): ok.append(rel)
            elif os.stat(p).st_mtime > os.stat(r).st_mtime: live.append(rel)
            else: bad.append(rel)
        else:
            o, et = objs[rel], objs[rel]["ETag"].strip('"')
            newer = os.stat(p).st_mtime > lm(o)
            if os.path.getsize(p) != o["Size"]: (live if newer else bad).append(rel)
            elif "-" in et: sizeonly.append(rel)
            elif h(p, "md5") == et: ok.append(rel)
            else: (live if newer else bad).append(rel)
res = {"local": local, "prefix": prefix, "mode": "sha256-vs-restore" if rdir else "etag/size",
       "match": len(ok), "size_only_multipart": len(sizeonly), "changed_locally_since_sync": live,
       "mismatch": bad, "not_in_archive": missing, "excluded_by_design": excl}
print(json.dumps(res, indent=1))
sys.exit(1 if bad else 0)
PY
  local rc=$?
  rm -f "$listing"
  [ -n "$rdir" ] && [ -z "$keep" ] && rm -rf -- "$rdir"
  log "verify $local_dir vs $prefix rc=$rc"
  return $rc
}

cmd_ensure_bucket() {
  local tmp; tmp=$(mktemp -d)
  T=60 aws_ s3api head-bucket --bucket "$BUCKET" 2>/dev/null \
    || T=60 aws_ s3api create-bucket --bucket "$BUCKET" --object-ownership BucketOwnerEnforced >/dev/null || die "create-bucket"
  T=60 aws_ s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true || die bpa
  T=60 aws_ s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled || die versioning
  T=60 aws_ s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}' || die encryption
  T=60 aws_ s3api put-bucket-tagging --bucket "$BUCKET" --tagging \
    'TagSet=[{Key=project,Value=jane-hegemon},{Key=owner,Value=farce},{Key=purpose,Value=permanent-archive}]' || die tags
  # Transition only. There is deliberately no Expiration / NoncurrentVersionExpiration rule: nothing is ever deleted.
  cat > "$tmp/lc.json" <<'EOF'
{"Rules":[{"ID":"glacier-ir-after-30d","Status":"Enabled","Filter":{"Prefix":""},
  "Transitions":[{"Days":30,"StorageClass":"GLACIER_IR"}],
  "NoncurrentVersionTransitions":[{"NoncurrentDays":30,"StorageClass":"GLACIER_IR"}]}]}
EOF
  T=60 aws_ s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration "file://$tmp/lc.json" >/dev/null || die lifecycle
  cat > "$tmp/policy.json" <<EOF
{"Version":"2012-10-17","Statement":[
 {"Sid":"DenyNonTLS","Effect":"Deny","Principal":"*","Action":"s3:*",
  "Resource":["arn:aws:s3:::$BUCKET","arn:aws:s3:::$BUCKET/*"],"Condition":{"Bool":{"aws:SecureTransport":"false"}}},
 {"Sid":"VaultSealedReadAdminOnly","Effect":"Deny","Principal":"*",
  "Action":["s3:GetObject","s3:GetObjectVersion","s3:GetObjectAttributes","s3:GetObjectVersionAttributes","s3:RestoreObject"],
  "Resource":["arn:aws:s3:::$BUCKET/vault-sealed/*","arn:aws:s3:::$BUCKET/other/sealed/*"],
  "Condition":{"ArnNotLike":{"aws:PrincipalArn":"$ADMIN_ROLE"}}}]}
EOF
  T=60 aws_ s3api put-bucket-policy --bucket "$BUCKET" --policy "file://$tmp/policy.json" || die policy
  rm -rf "$tmp"; log "ensure-bucket $BUCKET: config applied"
}

case "${1:-}" in
  sync) shift; cmd_sync "$@";;
  restore) shift; cmd_restore "$@";;
  verify) shift; cmd_verify "$@";;
  ensure-bucket) shift; cmd_ensure_bucket;;
  sources) sources | column -t -s'|';;
  *) sed -n '2,15p' "$0"; exit 2;;
esac
