#!/usr/bin/env bash
# Permanent archive of all jane-hegemon data to s3://exowatt-jane-hegemon-archive (docs/operations/data-archive.md).
#
#   archive.sh sync --lane fast|slow|all [--reason R] [--only GLOB] [--full]
#                                                fast: the running lineage's run dir, any lineage that ended since
#                                                its last complete sync, and the small prefixes (FAST_STATIC), by
#                                                change against a local manifest (a full compare every 6 h / --full);
#                                                slow: every other source, as before; all: fast then slow
#   archive.sh sync --lineage L [--reason R]     boundary: L's run dir + every fast-lane prefix, full compare, boundary
#                                                recorded; no slow sources (`--reason lineage-N-end` implies L)
#   archive.sh lag                               age of each fast prefix's last sync + local files newer than it;
#                                                exit 1 when the running lineage's run dir is > 45 min behind
#   archive.sh health                            ALERT lines (exit 1): failed/killed archive units, a boundary sync
#                                                that died, lag failing, an ended lineage's archive not verified;
#                                                WARN lines: a sync past 80 % of its limit; writes archive/health.json
#   archive.sh compare <local-dir> <prefix>      listing proof: local files (no symlinks, no exclusions) vs S3, sizes;
#                                                files written after the prefix's last sync walk count as live, not gaps
#   archive.sh restore <prefix> <dest>           download a prefix (and recreate its symlinks); never vault-sealed/
#   archive.sh verify <local-dir> <prefix> [--quick] [--keep DIR]
#                                                sha256 of every local file vs a fresh restore (default), or
#                                                md5/ETag (single-part) and size (multipart) without download (--quick)
#   archive.sh ensure-bucket                     (re)apply versioning, BPA, encryption, lifecycle, policy, tags
#   archive.sh lifecycle-check                   read-only: the bucket's live lifecycle vs what ensure-bucket applies
#                                                (one rule, storage class only); any expiration fails; exit 0 / 1
#   archive.sh parse-check <prefix> [--full] [--fix]
#                                                the current version of every multi-version *.json parses; by default
#                                                only keys uploaded since the last OK check (stamp), --full: all
#   archive.sh sources                           print the prefix -> source table
#
# Rules: never deletes anything (no --delete); no version is ever expired (overseer, Nov 25 2026 16:08Z: the lifecycle
# only changes storage class; versions that are not a beginning of the current file were also copied to the plain
# prefix runs-attempts/<lineage>/<path>.<version-time>, see the doc). Every aws call is bounded with `timeout`; runs at low
# priority (nice 19, CPUQuota=100% via `systemd-run --user --scope` or the unit's own cgroup). The read rate is capped
# by the upload rate: each lane writes a private AWS config with s3.max_bandwidth (fast 15 MB/s, slow 12 MB/s); ionice
# and the units' IO cgroup lines do nothing on devbox-farce (io controller not delegated, no disk scheduler). One pass
# per lane at a time (flock fast.lock / sync.lock); the index is written under its own short lock (index.lock);
# secrets are scanned for and excluded before upload; the Vault's sealed objects are copied server-side only (never
# decrypted, never on local disk). Build output under other/* is left out. Log: /data/jane-hegemon/archive/archive.log.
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
# --- per-source time limits from the data (jh-archive-slowfix, Nov 29; the model of scripts/fit_timeouts.py) --------
# Nov 27-28 the slow lane's other/scratch sync was killed by SYNC_TIMEOUT 4 times in a row (full `aws s3 sync` with
# 1,441 --exclude globs against 823k S3 keys: aws fnmatches every local file and every key against every glob) and
# its secret scan was refused twice (find exit 1 on one mode-000 dir, through pipefail). Now each limit is
# max(floor = the old fixed value, 3 x predicted), predicted from the source's files/bytes and the slowest rates
# measured in archive.log (Nov 27-28):
#   compare   slow-lane full compares: runs/lineage-7 323,759 files in 473 s (684/s), lineage-10 100,817 in 142 s,
#             other/msdata 329,161 in 78 s                                                         -> 500 files/s
#   upload    fast-lane incremental passes: median 115 files/s, slowest 4.4 files/s with the walk; bytes capped by
#             the lane's s3.max_bandwidth (12 MB/s slow)                                -> 20 files/s + 8 MB/s
#   scan      rg over new files: 50 MB/s + 2,000 files/s (rg on nice 19; per chunk of SCAN_CHUNK files)
SCAN_TIMEOUT=${JH_ARCHIVE_SCAN_TIMEOUT:-1800}          # floor of a source's content-scan limit (the old fixed value)
SCAN_CHUNK=${JH_ARCHIVE_SCAN_CHUNK:-2000}              # files per rg call; each chunk is time-boxed and resumable
SCAN_CHUNK_TIMEOUT=${JH_ARCHIVE_SCAN_CHUNK_TIMEOUT:-600}
RATE_CMP_FPS=${JH_ARCHIVE_RATE_CMP_FPS:-500} RATE_UP_FPS=${JH_ARCHIVE_RATE_UP_FPS:-20}
RATE_UP_BPS=${JH_ARCHIVE_RATE_UP_BPS:-8000000} RATE_SCAN_BPS=${JH_ARCHIVE_RATE_SCAN_BPS:-50000000}
RATE_SCAN_FPS=${JH_ARCHIVE_RATE_SCAN_FPS:-2000}
# Slow-lane sources with at least this many files go by manifest like the fast lane (incremental; a full compare when
# there is no manifest, else at most every max(SLOW_FULL_EVERY, SLOW_FULL_SHARE x its predicted full-compare time)).
# Default 0: every slow source without --exclude globs (the manifest's ctime is the only check that sees a file
# rewritten with its old size and mtime; a plain `aws s3 sync` never does). Sources with globs keep sync_one.
SLOW_INCR_FILES=${JH_ARCHIVE_SLOW_INCR_FILES:-0}
SLOW_FULL_EVERY=${JH_ARCHIVE_SLOW_FULL_EVERY:-86400}
SLOW_FULL_SHARE=${JH_ARCHIVE_SLOW_FULL_SHARE:-20}

# --- lanes (Nov 25: one pass over everything took ~5 h, so a run dir reached S3 once per pass) --------------------
# Fast lane, every 15 min: these prefixes (if present) + the running lineage's run dir + any lineage that ended since
# its last complete sync. Each goes by change against a local manifest (relpath, size, mtime) of what was uploaded;
# a full `aws s3 sync` compare runs when there is no manifest, every FULL_EVERY seconds, at a boundary, or with --full.
FAST_STATIC=" fleet notes/briefs notes/hegemon vault/digests findings analysis stage-logs other/driver other/era2 other/diag
  other/reports other/seeds other/spend other/timing other/jlib-ready other/jlib-review other/mem "
FAST_BW=${JH_ARCHIVE_FAST_BW:-15MB/s}; SLOW_BW=${JH_ARCHIVE_SLOW_BW:-12MB/s}
FULL_EVERY=${JH_ARCHIVE_FULL_EVERY:-21600}
LAG_MAX_MIN=${JH_ARCHIVE_LAG_MAX_MIN:-45}
FAST_WAIT=${JH_ARCHIVE_FAST_WAIT:-1800}         # a fast pass waits this long for the fast lock, then skips
INDEX_WAIT=${JH_ARCHIVE_INDEX_WAIT:-300}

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

mkdir -p "$ADIR/excluded" "$ADIR/stamps" "$ADIR/symlinks" "$ADIR/manifests" "$ADIR/staging" "$ADIR/meta-sent"
log() { printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG" >&2; }
die() { log "ERROR: $*"; exit 1; }

# Low priority everywhere. The systemd units set JH_ARCHIVE_SCOPED=1 and carry CPUQuota=100% themselves.
if [ -z "${JH_ARCHIVE_SCOPED:-}" ] && [ "${1:-}" != sources ] && command -v systemd-run >/dev/null; then
  export JH_ARCHIVE_SCOPED=1
  exec systemd-run --user --scope -q -p CPUQuota=100% -p MemoryMax=4G -- nice -n 19 ionice -c3 "$0" "$@"
fi
renice -n 19 $$ >/dev/null 2>&1; ionice -c3 -p $$ >/dev/null 2>&1

aws_() { timeout "${T:-300}" "${JH_AWS_BIN:-aws}" "$@" --no-cli-pager; }

# --- python helper: metadata walks only (lstat), never reads file contents --------------------------------------
read -r -d '' PYH <<'PY'
import json, os, re, sys, time
cmd, a = sys.argv[1], sys.argv[2:]
BUILD_NAMES = {"node_modules", "__pycache__"}

def lines(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            return [l.rstrip("\n") for l in f if l.strip()]
    except OSError:
        return []

def is_build(full, name):
    """Directories rebuilt from code: cargo target/, node_modules/, Python venvs, __pycache__, caches that carry
    CACHEDIR.TAG, nested git checkouts."""
    if name in BUILD_NAMES:
        return True
    ex = lambda n: os.path.lexists(os.path.join(full, n))
    if ex("CACHEDIR.TAG") or ex("pyvenv.cfg") or ex(".git"):
        return True
    return name == "target" and (ex(".rustc_info.json") or ex(".rustc_info") or ex("debug/.fingerprint")
                                 or ex("release/.fingerprint"))

def walk(src, prunes, build):
    """Yield (rel, DirEntry) of every non-dir entry; prunes = set of rel dirs; build=True also yields (None, rel) per build dir."""
    stack = [""]
    while stack:
        rel = stack.pop()
        try:
            it = os.scandir(os.path.join(src, rel) if rel else src)
        except OSError:
            continue
        with it:
            for e in it:
                r = f"{rel}/{e.name}" if rel else e.name
                try:
                    isdir = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if isdir:
                    if r in prunes:
                        continue
                    if build and is_build(e.path, e.name):
                        yield None, r
                        continue
                    stack.append(r)
                else:
                    yield r, e

def enc(s):
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")

def dec(s):
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n"}.get(m.group(1), m.group(1)), s)

def load_manifest(path):
    """rel -> (size, mtime_ns[, ctime_ns]). The ctime (jh-archive-slowfix, Nov 29: lineage-8's seed library was
    re-installed with its old mtimes and the same sizes, and neither path re-uploaded it) changes with any content
    write or utime and cannot be set back; manifests written before it have no third value (compared on size+mtime,
    and the next walk fills it in)."""
    return dict(iter_manifest(path))

def iter_manifest(path):
    """(rel, value) per manifest line, streamed (lineage 11: 4.3M lines; one dict of them is ~1.7 GB)."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            for l in f:
                p = l.rstrip("\n").split("\t")
                try:
                    if len(p) == 4:
                        yield dec(p[0]), (int(p[1]), int(p[2]), int(p[3]))
                    elif len(p) == 3:
                        yield dec(p[0]), (int(p[1]), int(p[2]))
                except ValueError:
                    pass
    except OSError:
        return

def same(o, v):
    """A manifest entry still describes the file: size, mtime and (when both have it) ctime equal."""
    if o is None or v is None:
        return False
    n = min(len(o), len(v))
    return o[:n] == v[:n]

def fmt(r, v):
    return enc(r) + "".join(f"\t{x}" for x in v) + "\n"

def stat2(p):
    try:
        s = os.stat(p)
        return (s.st_size, s.st_mtime_ns)
    except OSError:
        return None

def stage_link(srcpath, dst):
    """Hard link srcpath at dst (staging dir only); a symlink when they are on different filesystems,
    JH_ARCHIVE_STAGE_LINK=symlink, or the prefix's policy says symlink (JH_STAGE_POLICY, set by stage_policy in the
    shell: hard links only for the running lineage and the live-state prefixes; a hard link changes the source's ctime,
    which stage/seedcheck.py's cache of an ended lineage keys on). Returns 'hard', 'sym' or None (the source vanished)."""
    import errno
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.environ.get("JH_ARCHIVE_STAGE_LINK") != "symlink" and os.environ.get("JH_STAGE_POLICY", "hard") == "hard":
        try:
            os.link(srcpath, dst, follow_symlinks=False)
            if os.environ.get("JH_LINKLOG"):      # rectime: a hard link changes the source's ctime (link + unlink)
                with open(os.environ["JH_LINKLOG"], "a", encoding="utf-8", errors="surrogateescape") as lf:
                    lf.write(enc(srcpath) + "\n")
            return "hard"
        except FileNotFoundError:
            return None
        except OSError as e:
            if e.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK):
                raise
    if not os.path.lexists(srcpath):
        return None
    os.symlink(srcpath, dst)
    return "sym"

if cmd == "builddirs":            # src -> rel dirs, one per line
    for r in sorted(r for k, r in walk(a[0], set(), True) if k is None):
        print(r)

elif cmd == "snapshot":           # src prunes-file excluded-file out-manifest out-links
    src, prunes, excl = a[0], set(lines(a[1])), set(lines(a[2]))
    n = b = 0
    with open(a[3], "w", encoding="utf-8", errors="surrogateescape") as mf, \
         open(a[4], "w", encoding="utf-8", errors="surrogateescape") as lf:
        for r, e in walk(src, prunes, False):
            try:
                if e.is_symlink():
                    lf.write(f"{r}\t{os.readlink(e.path)}\n"); continue
                if not e.is_file(follow_symlinks=False) or r in excl:
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue                   # vanished meanwhile: not an error
            mf.write(fmt(r, (st.st_size, st.st_mtime_ns, st.st_ctime_ns))); n += 1; b += st.st_size
    print(n, b)

elif cmd == "diff":               # old-manifest new-manifest src stage linkstat-out gone-out -> "n bytes hard sym"
    # Stage a HARD LINK of each new/changed file (aws reads the size first and the bytes later: a file replaced by
    # tmp + rename in between went up cut to the old size through a symlink; a hard link is the old file, whole).
    # A symlink only when the stage is on another filesystem. linkstat-out: stat of every staged *.json at link time
    # (the same-pass size check); gone-out: files that vanished since the walk (left out of the manifest).
    old, new, src, stage = load_manifest(a[0]), iter_manifest(a[1]), a[2], a[3]
    n = b = hard = sym = 0
    with open(a[4], "w", encoding="utf-8", errors="surrogateescape") as ls, \
         open(a[5], "w", encoding="utf-8", errors="surrogateescape") as gone:
        for r, v in new:
            if same(old.get(r), v):
                continue
            k = stage_link(os.path.join(src, r), os.path.join(stage, r))
            if k is None:
                gone.write(f"{enc(r)}\n"); continue
            hard += k == "hard"; sym += k == "sym"; n += 1; b += v[0]
            if r.endswith(".json"):
                st = stat2(os.path.join(stage, r))
                if st:
                    ls.write(f"{enc(r)}\t{st[0]}\t{st[1]}\n")
    print(n, b, hard, sym)

elif cmd == "commit":             # new-manifest aws-output base src out-manifest [gone] -> "<hard> <soft> <fatal>"
    # Files aws could not upload are left out of the manifest (retried next pass). A failure is soft when the file
    # vanished or changed since the walk (a live rewrite, a worker removing old files); otherwise hard.
    new, base, src, out = load_manifest(a[0]), a[2].rstrip("/") + "/", a[3], a[4]
    hard = soft = fatal = 0
    for l in (lines(a[5]) if len(a) > 5 else []):
        if new.pop(dec(l), None) is not None:
            soft += 1
    for l in lines(a[1]):
        m = re.match(r"^upload failed: (.+?) to s3://", l) or re.match(r"^warning: Skipping file (.+?)\. ", l)
        if not m:
            if l.startswith("fatal error") or l.startswith("An error occurred"):
                fatal += 1
            continue
        p = os.path.abspath(m.group(1))
        rel = p[len(base):] if p.startswith(base) else None
        snap = new.pop(rel, None) if rel is not None else None
        try:
            st = os.stat(os.path.join(src, rel)) if rel is not None else None
        except OSError:
            st = None
        if rel is None:
            hard += 1
        elif st is None or snap is None or (st.st_size, st.st_mtime_ns) != snap[:2]:
            soft += 1
        else:
            hard += 1
    with open(out + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
        for r, v in new.items():
            f.write(fmt(r, v))
    os.replace(out + ".tmp", out)
    print(hard, soft, fatal)

elif cmd == "whole":              # kind(stage|full) snap linkstat src stage stage2 manifest bucket prefix log
    # The same-pass size check (overseer, Nov 25: a broken snapshot lasts one pass, not 15 minutes). Every uploaded
    # *.json whose file changed during the upload (stat now != stat at link time; full mode: != the walk) gets one
    # head-object (8 at a time, 60 s per prefix in all); if S3's size differs from the file's size now, it is uploaded
    # again from a fresh hard link, once; if it differs again (or S3 gave no answer) it is left out of the manifest,
    # so the next pass takes it. Edits the manifest in place; prints "reup still noanswer".
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    kind, snapf, lsf, src, stage, stage2, mff, bucket, prefix, logf = a
    aws = os.environ.get("JH_AWS_BIN") or "aws"
    deadline = time.time() + float(os.environ.get("JH_ARCHIVE_HEAD_CAP", "60"))
    man = load_manifest(mff)
    if kind == "full":
        ref, base = iter_manifest(snapf), src          # streamed: only the changed json are kept
    else:
        ref, base = iter_manifest(lsf), stage
    def head(r):
        left = deadline - time.time()
        if left <= 1:
            return r, None
        try:
            p = subprocess.run([aws, "s3api", "head-object", "--bucket", bucket, "--key", f"{prefix}/{r}", "--query",
                                "ContentLength", "--output", "text", "--no-cli-pager"], capture_output=True,
                               text=True, timeout=min(30, left))
        except Exception:
            return r, None
        if p.returncode == 0:
            try:
                return r, int(p.stdout.strip())
            except ValueError:
                return r, None
        return r, (-1 if ("Not Found" in p.stderr or "404" in p.stderr) else None)
    def check(cands, root):         # -> (differ, noanswer)
        differ, noans = [], []
        if not cands:
            return differ, noans
        with ThreadPoolExecutor(8) as ex:
            for r, size in ex.map(head, cands):
                now = stat2(os.path.join(root, r))
                if size is None:
                    noans.append(r)
                elif now is None or size != now[0]:
                    differ.append(r)
        return differ, noans
    cands = [r for r, v in ref if r.endswith(".json") and r in man and stat2(os.path.join(base, r)) != v[:2]]
    differ, noans = check(cands, base)
    still = set(noans)
    reup = 0
    if differ:
        ls2 = {}
        for r in differ:
            k = stage_link(os.path.join(src, r), os.path.join(stage2, r))
            if k is None:
                man.pop(r, None); continue          # vanished meanwhile
            ls2[r] = stat2(os.path.join(stage2, r))
        failed = set()
        if ls2:
            reup = len(ls2)
            try:
                p = subprocess.run([aws, "s3", "cp", stage2.rstrip("/") + "/", f"s3://{bucket}/{prefix}/", "--recursive",
                                    "--only-show-errors", "--no-cli-pager"], capture_output=True, text=True,
                                   timeout=300, cwd=stage2)
                out = p.stdout + p.stderr
            except subprocess.TimeoutExpired:
                out, failed = "re-upload timed out\n", set(ls2)
            with open(logf, "a") as f:
                f.write(out)
            for l in out.splitlines():
                m = re.match(r"^upload failed: (.+?) to s3://", l) or re.match(r"^warning: Skipping file (.+?)\. ", l)
                if m:
                    failed.add(os.path.relpath(os.path.join(stage2, m.group(1)), stage2))
            if "fatal error" in out:
                failed = set(ls2)
        cands2 = [r for r in ls2 if r not in failed and stat2(os.path.join(stage2, r)) != ls2[r]]
        d2, n2 = check(cands2, stage2)
        still |= failed | set(d2) | set(n2)
        for r, v in ls2.items():
            if r not in still and v is not None:
                man[r] = v                           # what S3 now holds
    for r in still:
        man.pop(r, None)
    with open(mff + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
        for r, v in man.items():
            f.write(fmt(r, v))
    os.replace(mff + ".tmp", mff)
    print(reup, len(still), len(noans))

elif cmd == "parseplan":          # versions.tsv includes-out keys-out -> "json_keys multi bytes skipped"
    # versions.tsv: IsLatest<TAB>Size<TAB>LastModified<TAB>Key per version (list-object-versions --output text).
    # Only a rewritten file (more than one version) can have been cut off: plan to read the CURRENT version of each.
    # PC_SINCE (epoch; empty = full): incremental, only keys whose current version was uploaded after it (a key whose
    # current version is older was read by an earlier check that ended OK: S3 never puts a new version below the
    # current one, and nothing is ever deleted); the others are counted as skipped.
    import calendar, collections
    def epoch(lm):
        try:
            return calendar.timegm(time.strptime(lm[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            return None
    nver, cur = collections.Counter(), {}
    for l in lines(a[0]):
        p = l.split("\t", 3)
        if len(p) != 4 or not p[3].endswith(".json"):
            continue
        nver[p[3]] += 1
        if p[0] == "True":
            cur[p[3]] = (int(p[1]), p[2])
    multi = sorted(k for k, n in nver.items() if n > 1 and k in cur)
    since, skipped = os.environ.get("PC_SINCE", ""), 0
    if since:
        keep = [k for k in multi if (epoch(cur[k][1]) is None or epoch(cur[k][1]) > float(since))]
        skipped, multi = len(multi) - len(keep), keep
    esc = lambda s: s.replace("[", "\0").replace("*", "[*]").replace("?", "[?]").replace("\0", "[[]")
    pre = os.environ["PC_PREFIX"].rstrip("/") + "/"
    # one download per directory group (4 levels under the prefix): aws matches every listed key against every
    # --include, so one call for the whole prefix costs keys x patterns (4 min of CPU on lineage 11's 70k objects)
    with open(a[1], "w") as f:
        for k in multi:
            parts = k[len(pre):].split("/")
            d = min(4, len(parts) - 1)
            f.write("/".join(parts[:d]) + "\x1f" + esc("/".join(parts[d:])) + "\n")
    with open(a[2], "w") as f:
        for k in multi:
            f.write(json.dumps([k, cur[k][0], cur[k][1]]) + "\n")
    print(len(nver), len(multi), sum(cur[k][0] for k in multi), skipped)

elif cmd == "parsecheck":         # keys-file download-dir local-dir running(0|1) result-out bad-out
    import calendar
    keys, dl, local, running = [json.loads(l) for l in lines(a[0])], a[1], a[2], a[3] == "1"
    pre = os.environ["PC_PREFIX"].rstrip("/") + "/"
    now, LIVE = time.time(), 1200
    ok, cut, live, same, unread, nbytes = [], [], [], [], [], 0
    since, skipped = os.environ.get("PC_SINCE", ""), int(os.environ.get("PC_SKIPPED") or 0)
    live_lm = []
    def parses(p):
        try:
            with open(p, "rb") as f:
                json.loads(f.read())
            return True
        except Exception:
            return False
    for k, size, lm in keys:
        rel = k[len(pre):]
        p = os.path.join(dl, rel)
        if not os.path.isfile(p):
            unread.append(k); continue
        nbytes += os.path.getsize(p)
        if parses(p):
            ok.append(k); continue
        lp = os.path.join(local, rel)
        ls = stat2(lp)
        if ls and ls[0] == os.path.getsize(p) and not parses(lp):
            same.append(k); continue                 # the file itself is not whole json: S3 holds it as it is
        try:
            t = calendar.timegm(time.strptime(lm[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            t = 0
        if running and (now - t < LIVE or (ls and now - ls[1] / 1e9 < LIVE)):
            live.append(k); live_lm.append(t)
        else:
            cut.append(k)
    res = {"prefix": pre.rstrip("/"), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "multi_version_json": len(keys),
           "read": len(keys) - len(unread), "bytes": nbytes, "parse_ok": len(ok), "cut_off": len(cut), "live": len(live),
           "local_not_json": len(same), "unread": len(unread), "running": running,
           "mode": "incremental" if since else "full", "skipped_unchanged": skipped}
    if since:
        res["since"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(since)))
    # the stamp the next incremental run starts from, if this one ends OK: the listing's start minus a margin (an upload
    # in flight at listing time carries an earlier LastModified), and never past a live key (read again next time)
    nxt = float(os.environ.get("PC_START") or now) - float(os.environ.get("PC_MARGIN") or 900)
    if live_lm:
        nxt = min(nxt, min(live_lm) - 1)
    res["next_since"] = int(nxt)
    json.dump(res, open(a[4], "w"))
    with open(a[5], "w") as f:
        for k in cut + unread:
            f.write(k[len(pre):] + "\n")
    mode = (f"incremental since {res['since']}, skipped {skipped} unchanged" if since
            else "full, skipped 0 unchanged")
    print(f"parse-check {res['prefix']}: mode={mode}; {len(keys)} json with more than one version, read {res['read']} "
          f"({nbytes} bytes): whole {len(ok)}, cut off {len(cut)}, live {len(live)}, not json locally either "
          f"{len(same)}, unread {len(unread)} -> {'FAIL' if cut or unread else 'OK'}")
    for k in cut:
        print(f"  cut off: {k}")
    for k in unread:
        print(f"  unread: {k}")
    for k in live:
        print(f"  live (changed in the last 20 min): {k}")
    for k in same:
        print(f"  not json locally either: {k}")
    sys.exit(1 if cut or unread else 0)

elif cmd == "changed":            # snapshot manifest since-epoch -> "files bytes" new/changed since the manifest
    # (no manifest: files modified after since-epoch; 0 = all): what a full compare of the snapshot would upload
    new, old, since = iter_manifest(a[0]), load_manifest(a[1]), int(a[2]) * 10**9
    n = b = 0
    for r, v in new:
        if (not same(old.get(r), v)) if old else (v[1] > since):
            n += 1; b += v[0]
    print(n, b)

elif cmd == "listsize":           # nul-list src -> "files bytes" (lstat; vanished files skipped)
    n = b = 0
    with open(a[0], "rb") as f:
        for p in f.read().split(b"\0"):
            if p:
                try:
                    b += os.lstat(os.path.join(a[1].encode(), p)).st_size; n += 1
                except OSError:
                    pass
    print(n, b)

elif cmd == "unreadable":         # find-stderr -> rel paths find could not read (one per line, sorted, unique)
    out = set()
    for l in lines(a[0]):
        m = re.match(r"^find: [\u2018'`](?:\./)?(.*)[\u2019'`]: (Permission denied|Input/output error)$", l)
        if m:
            out.add(m.group(1))
    for r in sorted(out):
        print(r)

elif cmd == "prev":               # state prefix -> "files bytes" of the last recorded set (0 0 = none)
    try:
        e = json.load(open(a[0]))["prefixes"].get(a[1], {})
    except Exception:
        e = {}
    print(int(e.get("files") or 0), int(e.get("bytes") or 0))

elif cmd == "blind":              # old-manifest snapshot -> rel paths a full compare (`aws s3 sync`: size + mtime)
    # cannot see: size and mtime unchanged, ctime changed (rewritten or replaced with the old mtime kept)
    old, new = load_manifest(a[0]), iter_manifest(a[1])
    for r, v in new:
        o = old.get(r)
        if o is not None and len(o) == 3 and len(v) == 3 and o[:2] == v[:2] and o[2] != v[2]:
            print(r)

elif cmd == "dropm":              # manifest list -> the listed rel paths removed (uploaded again next pass)
    man, drop = load_manifest(a[0]), set(lines(a[1]))
    with open(a[0] + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
        for r, v in man.items():
            if r not in drop:
                f.write(fmt(r, v))
    os.replace(a[0] + ".tmp", a[0])

elif cmd == "rectime":            # manifest linklog src -> the ctime of files this pass hard linked, after the unlink
    # Staging by hard link changes the source's ctime (link, unlink): without this every pass would upload again what
    # the previous one staged. Only when size, mtime and the inode's identity still match the manifest.
    man, src, n = load_manifest(a[0]), a[2].rstrip("/") + "/", 0
    for l in lines(a[1]):
        p = dec(l)
        r = p[len(src):] if p.startswith(src) else None
        v = man.get(r) if r else None
        if v is None or len(v) != 3:
            continue
        try:
            st = os.stat(p, follow_symlinks=False)
        except OSError:
            continue
        if (st.st_size, st.st_mtime_ns) == v[:2] and st.st_ctime_ns != v[2]:
            man[r] = (st.st_size, st.st_mtime_ns, st.st_ctime_ns); n += 1
    with open(a[0] + ".tmp", "w", encoding="utf-8", errors="surrogateescape") as f:
        for r, v in man.items():
            f.write(fmt(r, v))
    os.replace(a[0] + ".tmp", a[0])
    print(n)

elif cmd == "relink":             # list-file src stage -> hard links (or symlinks) of the listed rel paths; prints n
    n = 0
    for r in lines(a[0]):
        if stage_link(os.path.join(a[1], r), os.path.join(a[2], r)):
            n += 1
    print(n)

elif cmd == "awsconfig":          # src dst profile bandwidth concurrency
    src, dst, prof, bw, conc = a
    try:
        text = open(src).read().splitlines()
    except OSError:
        text = []
    head = "[default]" if prof == "default" else f"[profile {prof}]"
    blk = ["s3 =", f"  max_bandwidth = {bw}", f"  max_concurrent_requests = {conc}",
           "  preferred_transfer_client = classic"]
    out, insec, skip, found = [], False, False, False
    for l in text:
        if l.strip().startswith("["):
            insec, skip = l.strip() == head, False
            out.append(l)
            if insec:
                out += blk; found = True
            continue
        if insec and re.match(r"^s3\s*=", l):
            skip = True; continue
        if skip and l[:1] in (" ", "\t") and l.strip():
            continue
        skip = False
        out.append(l)
    if not found:
        out += [head] + blk
    open(dst + ".tmp", "w").write("\n".join(out) + "\n"); os.chmod(dst + ".tmp", 0o600); os.replace(dst + ".tmp", dst)

elif cmd == "lastfull":           # state prefix -> epoch of the last complete sync (0 = never)
    import calendar
    try:
        e = json.load(open(a[0]))["prefixes"].get(a[1], {})
    except Exception:
        e = {}
    ts = e.get("last_full") or (e.get("last_sync") if "synced_through" not in e else None)
    print(calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")) if ts else 0)

elif cmd == "lag":                # state max_min running_prefix  then prefix=src|prunes-file|excluded-file ...
    import calendar
    st = json.load(open(a[0])) if os.path.exists(a[0]) else {"prefixes": {}}
    mx, running, now, rows, worst = float(a[1]), a[2], time.time(), [], None
    for spec in a[3:]:
        prefix, rest = spec.split("=", 1)
        src, pf, xf = rest.split("|")
        e = st["prefixes"].get(prefix, {})
        ts = e.get("synced_through") or e.get("last_sync")
        t0 = calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")) if ts else None
        n = b = 0
        prunes, excl = set(lines(pf)), set(lines(xf))
        for r, de in walk(src, prunes, False):
            try:
                if de.is_symlink() or r in excl:
                    continue
                s = de.stat(follow_symlinks=False)
            except OSError:
                continue
            if t0 is None or max(s.st_mtime, s.st_ctime) > t0:
                n += 1; b += s.st_size
        age = None if t0 is None else (now - t0) / 60
        behind = (99999 if t0 is None else age) if n else 0
        flag = " BEHIND" if behind > mx else ""
        rows.append(f"{prefix} last sync {'never' if age is None else f'{age:.0f} min ago'}"
                    f" ({ts or '-'}), newer local files {n} ({b} bytes){flag}")
        if prefix == running and behind > mx:
            worst = f"{prefix} {behind:.0f}"
    print(f"archive lag: BEHIND {worst}" if worst else "archive lag: OK")
    print("\n".join(rows))
    sys.exit(1 if worst else 0)

elif cmd == "compare":            # local prefix s3-ls-file cutoff excluded-files... -> counts and bytes both ways
    # cutoff (epoch, 0 = none): the walk time of the prefix's last successful sync. A file missing or of another size
    # whose mtime and ctime are after it was written since that sync (live), not a gap; only older ones fail.
    local, prefix, listing, cutoff, xfiles = a[0], a[1].rstrip("/"), a[2], float(a[3]), a[4:]
    s3 = {}
    for l in lines(listing):
        p = l.split(None, 3)
        if len(p) == 4 and p[3].startswith(prefix + "/"):
            s3[p[3][len(prefix) + 1:]] = int(p[2])
    excl = set()
    for x in xfiles:
        excl |= set(lines(x))
    builds = [d.rstrip("/") + "/" for d in excl if d.endswith("/")]
    loc, skipped = {}, 0
    for r, de in walk(local, set(), False):
        try:
            if de.is_symlink():
                continue
            if r in excl or any(r.startswith(d) for d in builds):
                skipped += 1; continue
            s = de.stat(follow_symlinks=False)
        except OSError:
            continue
        loc[r] = (s.st_size, max(s.st_mtime, s.st_ctime))
    missing = sorted(r for r in loc if r not in s3)
    sizediff = sorted(r for r in loc if r in s3 and s3[r] != loc[r][0])
    only_s3 = [r for r in s3 if r not in loc]
    res = {"local_dir": local, "prefix": prefix, "local_files": len(loc), "local_bytes": sum(v[0] for v in loc.values()),
           "s3_objects": len(s3), "s3_bytes": sum(s3.values()),
           "local_in_s3_same_size": len(loc) - len(missing) - len(sizediff),
           "local_missing_in_s3": len(missing), "local_size_differs": len(sizediff),
           "s3_only_objects": len(only_s3), "s3_only_bytes": sum(s3[r] for r in only_s3),
           "excluded_local_files": skipped}
    gap = [r for r in missing + sizediff if not cutoff or loc[r][1] <= cutoff]
    live = [r for r in missing + sizediff if cutoff and loc[r][1] > cutoff]
    if cutoff:
        res["last_sync_walk"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(cutoff))
        res["written_since_last_sync"] = {"files": len(live), "bytes": sum(loc[r][0] for r in live)}
    res["gaps_older_than_last_sync"] = len(gap)
    res["gap_sample"], res["live_sample"] = gap[:20], live[:5]
    print(json.dumps(res, indent=1))
    sys.exit(1 if gap else 0)

elif cmd == "health":             # adir root lag_rc lag_out_file -> ALERT/WARN lines, health.json; exit 1 on ALERT
    # jh-archive-gate (overseer, Nov 28 22:25Z): a killed or missing sync is loud. Read-only except health.json.
    import calendar, subprocess
    adir, root, lag_rc, lag_out = a[0], a[1], int(a[2]), a[3]
    now = float(os.environ.get("JH_HEALTH_NOW") or time.time())
    SC = os.environ.get("JH_SYSTEMCTL") or "systemctl"
    JC = os.environ.get("JH_JOURNALCTL") or "journalctl"
    STAMP_FROM = int(os.environ.get("JH_ARCHIVE_STAMP_FROM") or 11)        # lineages that need a verified stamp
    GRACE = float(os.environ.get("JH_ARCHIVE_STAMP_GRACE_S") or 7200)      # ... 2 h after their ended.json
    WINDOW = 7 * 86400                                                     # archive.log history that counts
    JWINDOW_H = 48                                                         # journal history that counts
    alerts, warns, notes = [], [], []
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    def ep(ts):
        try:
            return float(calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")))
        except (ValueError, TypeError):
            return None
    def run(cmd, t=60):
        try:
            r = subprocess.run(["timeout", str(t), *cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            return r.returncode, r.stdout
        except OSError as e:
            return 127, str(e)
    def lin_of(s):
        m = re.search(r"lineage-(\d+)", s) or re.search(r"\bl(\d+)-end\b", s)
        return int(m.group(1)) if m else None
    def show(u):
        rc, out = run([SC, "--user", "show", u, "-p", "Result", "-p", "ExecMainStatus", "-p", "ActiveState", "-p",
                       "InactiveEnterTimestamp", "-p", "TimeoutStartUSec", "-p", "RuntimeMaxUSec", "-p",
                       "InactiveExitTimestampMonotonic", "-p", "InactiveExitTimestamp", "-p", "Type"])
        return dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    def usec(v):
        v = (v or "").strip()
        if not v or v == "infinity":
            return None
        if v.isdigit():
            return int(v) / 1e6
        tot, ok = 0.0, False      # systemd's pretty form, e.g. "16h 30min", "4h", "1d 2h", "90s", "500ms"
        for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|us|min|month|[smhdwy])", v):
            tot += float(n) * {"us": 1e-6, "ms": 1e-3, "s": 1, "min": 60, "h": 3600, "d": 86400, "w": 604800,
                               "month": 2629800, "y": 31557600}[u]; ok = True
        return tot if ok else None
    def hours(s):
        return f"{s / 3600:.1f} h"
    # --- archive.log: boundary syncs in the fast.lock family (fast and boundary passes hold fast.lock, so their
    # start/done lines alternate; a start before the previous one's done means the previous holder died)
    runs_, open_, errs = [], None, []
    pat = re.compile(r"^\[(\S+)\] sync (start|done) lane=(fast|boundary) reason=(\S+)(?: lineage=(\S+))?"
                     r"(?: failures=(\d+))?(?: secs=(\d+))?")
    try:
        with open(os.path.join(adir, "archive.log"), "rb") as f:
            size = f.seek(0, 2); f.seek(max(0, size - (24 << 20)))
            text = f.read().decode(errors="replace")
    except OSError:
        text = ""
    for ln in text.splitlines():
        if "] ERROR: " in ln and open_ is not None:
            open_.setdefault("error", ln[ln.index("ERROR: ") + 7:][:200])
        m = pat.match(ln)
        if not m:
            continue
        t = ep(m.group(1))
        if t is None or now - t > WINDOW:
            continue
        if m.group(2) == "start":
            if open_ is not None:
                open_["end"] = "died"; runs_.append(open_)
            open_ = {"t": t, "ts": m.group(1), "lane": m.group(3), "reason": m.group(4),
                     "lineage": lin_of(m.group(5) or m.group(4) or "")}
        elif open_ is not None and m.group(3) == open_["lane"]:
            open_["end"], open_["failures"], open_["done_ts"] = "done", int(m.group(6) or 0), m.group(1)
            runs_.append(open_); open_ = None
    def lock_held(path):
        try:
            st = os.stat(path)
        except OSError:
            return False
        dev = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
        try:
            return any(dev in l.split() for l in open("/proc/locks"))
        except OSError:
            return False
    if open_ is not None:
        if lock_held(os.path.join(adir, "fast.lock")):
            open_["end"] = "running"
        else:
            open_["end"] = "died"
        runs_.append(open_)
    # journal: timeouts and failures of jh-archive* units (transient --collect units leave nothing else)
    jrc, jout = run([JC, "--user", "--no-pager", "-o", "short-iso", "--since", f"-{JWINDOW_H}h", "-u", "jh-archive*",
                     "--grep", "start operation timed out|reached runtime time limit|Failed with result"], 60)
    jev = {}
    for l in jout.splitlines() if jrc in (0, 1) else []:
        m = re.match(r"^(\S+) \S+ \S+\[\d+\]: (jh-archive[^:\s]*\.service): (.*)$", l)
        if m:
            u, what = m.group(2), m.group(3)
            t = ep(m.group(1)) or 0
            kind = "timeout" if ("timed out" in what or "time limit" in what or "'timeout'" in what) else "failed"
            prev = jev.get(u)
            if prev is None or t >= prev[0]:     # the latest event per unit; a timeout in it keeps the timeout
                jev[u] = (t, m.group(1)[:19] + "Z", "timeout" if kind == "timeout" or (prev and prev[2] == "timeout"
                                                                                      and t - prev[0] < 5) else kind)
    def ok_after(lineage, t):
        return any(r["lane"] == "boundary" and r["lineage"] == lineage and r["end"] == "done" and r["failures"] == 0
                   and r["t"] > t for r in runs_)
    # 1. failed units
    frc, fout = run([SC, "--user", "list-units", "--all", "--state=failed", "--no-legend", "--plain", "jh-archive*"])
    failed = [l.split()[0] for l in fout.splitlines() if l.strip()]
    for u in failed:
        p = show(u)
        res = p.get("Result", "?")
        why = {"timeout": "killed by its time limit", "exit-code": "exited non-zero", "signal": "killed by a signal"}.get(res, res)
        alerts.append(f"{u} failed: Result={res} ({why}), status {p.get('ExecMainStatus', '?')}, at "
                      f"{p.get('InactiveEnterTimestamp', '?')}; journalctl --user -u {u} (clear: systemctl --user "
                      f"reset-failed {u}, once handled)")
    # 1b. sources whose last sync failed, by name (jh-archive-slowfix: the unit's failure alone did not say which
    # source; reset-failed would have hidden it). index-state.json: last_rc != 0 until a good sync; a scan's unscanned
    # remainder (scan_pending, left out of the sync) alerts; unreadable paths (not archived) warn. Sources whose dir
    # is gone are skipped (nothing left to sync).
    RCWHY = {124: "killed by its time limit", 97: "secret scan's file listing did not finish; not synced",
             98: "the walk failed; not synced", 1: "some files failed to upload", 2: "some files were skipped"}
    try:
        stp = json.load(open(os.path.join(adir, "index-state.json"))).get("prefixes", {})
    except (OSError, ValueError):
        stp = {}
    for pfx, e in sorted(stp.items()):
        if not isinstance(e, dict):
            continue
        src = e.get("source") or ""
        if not (src.startswith("s3://") or os.path.isdir(src)):
            continue
        rc = e.get("last_rc")
        lim = f" (limit {e['limit_s']} s)" if rc == 124 and e.get("limit_s") else ""
        ls_age = now - (ep(e.get("last_sync") or "") or 0)
        if e.get("lane") == "fast" and ls_age < 3600:
            rc = 0                    # a fast-lane failure is retried every 15 min: named once it lasts an hour
        if isinstance(rc, int) and rc != 0:
            alerts.append(f"archive source {pfx} ({src}) failed: last attempt {e.get('last_attempt', '?')} rc={rc} "
                          f"({RCWHY.get(rc, 'aws error')}{lim}, lane {e.get('lane', '?')}); last good sync "
                          f"{e.get('last_sync', 'never')}")
        if (e.get("scan_pending") or 0) > 0:
            alerts.append(f"archive source {pfx}: content scan incomplete at {e.get('last_attempt', '?')}: "
                          f"{e['scan_pending']} file(s) not scanned and not synced (excluded/{pfx.replace('/', '+')}.pending; "
                          f"scanned first next pass)")
        if (e.get("unreadable") or 0) > 0:
            warns.append(f"archive source {pfx}: {e['unreadable']} path(s) unreadable, not archived "
                         f"(excluded/{pfx.replace('/', '+')}.unreadable)")
    # 2. boundary syncs that died (killed or crashed) and were not followed by a complete one of the same lineage
    for r in runs_:
        if r["lane"] != "boundary":
            continue
        if r["end"] == "died" and not ok_after(r["lineage"], r["t"]):
            how = r.get("error") or "no 'sync done' line: killed or crashed"
            for u, (t, ts, kind) in jev.items():
                if kind == "timeout" and lin_of(u) == r["lineage"] and t >= r["t"]:
                    how = f"killed by its time limit ({u}, journal {ts})"
            alerts.append(f"boundary sync of lineage-{r['lineage']} (reason={r['reason']}) started {r['ts']} never "
                          f"finished: {how}; no complete boundary sync of lineage-{r['lineage']} since")
        elif r["end"] == "done" and r["failures"] and not ok_after(r["lineage"], r["t"]):
            alerts.append(f"boundary sync of lineage-{r['lineage']} (reason={r['reason']}) started {r['ts']} ended "
                          f"{r['done_ts']} with failures={r['failures']} (archive.log); none complete since")
    # journal-only timeouts/failures of units that are gone now (transient, collected)
    for u, (t, ts, kind) in sorted(jev.items()):
        if u in failed:
            continue
        n = lin_of(u)
        if "verify" in u:
            st = None
            try:
                st = json.load(open(os.path.join(adir, "verified", f"lineage-{n}.json")))
            except (OSError, ValueError, TypeError):
                pass
            if st and st.get("ok") and (ep(st.get("ts") or "") or 0) > t:
                continue
            alerts.append(f"the archive verifier {u} {'was killed by its time limit' if kind == 'timeout' else 'failed'} "
                          f"at {ts} (journal); no ok stamp since")
        elif n is not None and not ok_after(n, t) and not any(
                r["lane"] == "boundary" and r["lineage"] == n and r["end"] == "died" for r in runs_):
            if any(r["lane"] == "boundary" and r["lineage"] == n and r["end"] == "running" for r in runs_):
                continue
            alerts.append(f"{u} {'was killed by its time limit' if kind == 'timeout' else 'failed'} at {ts} (journal); "
                          f"no complete boundary sync of lineage-{n} since")
    # 3. running archive units near their limit (WARN at 80 %), or without one
    arc, aout = run([SC, "--user", "list-units", "--state=active,activating", "--no-legend", "--plain", "--type=service",
                     "jh-archive*"])
    try:
        mono = time.clock_gettime(time.CLOCK_MONOTONIC)
    except AttributeError:
        mono = time.monotonic()
    mono = float(os.environ.get("JH_HEALTH_MONO") or mono)
    for l in aout.splitlines():
        if not l.strip():
            continue
        u = l.split()[0]
        p = show(u)
        st = (p.get("InactiveExitTimestampMonotonic") or "0").strip()
        if not st.isdigit() or int(st) == 0:
            continue
        el = mono - int(st) / 1e6
        lim = usec(p.get("TimeoutStartUSec")) if p.get("ActiveState") == "activating" else usec(p.get("RuntimeMaxUSec"))
        if lim is None:
            lim = usec(p.get("RuntimeMaxUSec"))
        if lim is None:
            if el > 4 * 3600 and ("lineage" in u or "end" in u or "verify" in u):
                warns.append(f"{u} running {hours(el)} without a time limit (no TimeoutStartSec/RuntimeMaxSec)")
            continue
        if el >= 0.8 * lim:
            warns.append(f"{u} running {hours(el)}, {100 * el / lim:.0f} % of its {hours(lim)} limit (started "
                         f"{p.get('InactiveExitTimestamp', '?')})")
    # 3b. the watch timer's time-limit fit (scripts/fit_timeouts.py --apply writes fit.json)
    try:
        fj = json.load(open(os.path.join(adir, "fit.json")))
    except (OSError, ValueError):
        fj = None
    if isinstance(fj, dict):
        if not fj.get("ok"):
            alerts.append(f"fit_timeouts.py --apply failed at {fj.get('ts')}: {str(fj.get('error'))[:200]} (the "
                          f"archive units' time limits are not being fitted)")
        elif now - (ep(fj.get("ts") or "") or 0) > 7200:
            warns.append(f"fit_timeouts.py --apply last ran {fj.get('ts')} (jh-archive-watch.timer stopped?)")
    # 4. the fast lane's lag check
    if lag_rc != 0:
        first = (lines(lag_out) or ["(no output)"])[0]
        alerts.append(f"archive.sh lag exit {lag_rc}: {first[:200]}")
    # 5. ended lineages (>= STAMP_FROM): a verified stamp, ok and newer than ended.json, 2 h after the end
    for e in sorted(os.listdir(os.path.join(root, "runs")) if os.path.isdir(os.path.join(root, "runs")) else []):
        m = re.fullmatch(r"lineage-(\d+)", e)
        ended = os.path.join(root, "runs", e, "ended.json")
        if not m or int(m.group(1)) < STAMP_FROM or not os.path.exists(ended):
            continue
        n, em = int(m.group(1)), os.stat(ended).st_mtime
        age = now - em
        if age < GRACE:
            continue
        wv = os.path.join(os.path.dirname(adir.rstrip("/")), "driver", f"ARCHIVE-WAIVED-lineage-{n}")
        sp = os.path.join(adir, "verified", f"lineage-{n}.json")
        why = None
        try:
            st = json.load(open(sp))
        except FileNotFoundError:
            st, why = None, f"no stamp {sp}"
        except (OSError, ValueError) as x:
            st, why = None, f"stamp unreadable ({type(x).__name__})"
        if st is not None:
            t_st = ep(st.get("ts") or "") or os.stat(sp).st_mtime
            if not st.get("ok"):
                why = "stamp not ok: " + "; ".join(st.get("not_ok_because") or ["ok false"])[:200]
            elif t_st < em:
                why = f"stamp {st.get('ts')} is older than ended.json ({iso(em)})"
            elif isinstance(st.get("refresh"), dict) and st["refresh"].get("ok") is False:
                rf = st["refresh"]       # verify_refresh.py: a file changed since the verification (allow-listed
                bad = "; ".join(str(x.get("path")) for x in (rf.get("bad") or [])[:3])   # driver files never count)
                why = (f"{rf.get('bad_count', len(rf.get('bad') or []))} file(s) changed since the verification are "
                       f"not in S3 as they are now (refresh {rf.get('started')}: {bad})")
        if why and os.path.exists(wv):
            notes.append(f"lineage {n}: archive not verified ({why}), waived by {wv}: "
                         f"{open(wv, errors='replace').read().strip()[:160]}")
        elif why:
            alerts.append(f"lineage {n} ended {hours(age)} ago and its archive is not verified: {why}")
    out = {"ts": iso(now), "alerts": alerts, "warns": warns, "notes": notes, "rc": 1 if alerts else 0}
    tmp = os.path.join(adir, f"health.json.tmp.{os.getpid()}")
    try:
        with open(tmp, "w") as f:
            json.dump(out, f, indent=1); f.write("\n")
        os.replace(tmp, os.path.join(adir, "health.json"))
    except OSError:
        pass
    for x in alerts:
        print(f"ALERT: {x}")
    for x in warns:
        print(f"WARN: {x}")
    for x in notes:
        print(f"note: {x}")
    print("archive health: OK" if not alerts and not warns else
          f"archive health: {len(alerts)} alert(s), {len(warns)} warning(s)")
    sys.exit(1 if alerts else 0)
PY
pyh() { python3 -c "$PYH" "$@"; }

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
# The content scan runs in chunks of SCAN_CHUNK files, each time-boxed (SCAN_CHUNK_TIMEOUT) under the source's scan
# limit (max(SCAN_TIMEOUT, 3 x predicted from the files and bytes to scan)). A chunk that does not finish, and every
# chunk after the limit, goes to excluded/<s>.pending: left out of this sync (SCAN_PENDING = the count, recorded in
# the index; `health` alerts on it, naming the source) and scanned first next time (resumable). Directories find
# cannot read (a mode-000 dir: Permission denied) go to excluded/<s>.unreadable (SCAN_UNREADABLE; health warns); they
# no longer fail the scan (Nov 27-28: find's exit 1 on one such dir, through pipefail, refused other/scratch twice).
# Returns non-zero only when the file listing itself did not finish (then the source is not synced this time).
scan() {
  local prefix=$1 src=$2 prunes=$3 s ex stamp new nargs=() rx=() p r rc lrc pend unr ferr lst cdir n b lim
  local t_end chunk left crc npend=0 nchunks=0
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt; stamp=$ADIR/stamps/$s.scanned; new=$stamp.new
  pend=$ADIR/excluded/$s.pending; unr=$ADIR/excluded/$s.unreadable; ferr=$ADIR/staging/$s.finderr
  lst=$ADIR/staging/$s.scanlist; cdir=$ADIR/staging/$s.chunks
  SCAN_PENDING=0 SCAN_UNREADABLE=0
  touch "$ex"; : > "$new"; : > "$ferr"
  for p in "${SECRET_NAMES[@]}"; do nargs+=(-o -iname "$p"); done
  for r in "${SECRET_RE[@]}"; do rx+=(-e "$r"); done
  local before; before=$(wc -l < "$ex")
  (cd "$src" && timeout 600 find . \( $(for p in $prunes; do printf -- '-path ./%s -o ' "$p"; done) -false \) -prune \
     -o -type f \( -false "${nargs[@]}" \) -printf '%P\n') > "$ex.names" 2>> "$ferr"
  list_files "$src" "$prunes" "$( [ -f "$stamp" ] && echo "$stamp")" > "$lst" 2>> "$ferr"; lrc=$?
  # find: 0 ok, 1 = some path unreadable or vanished (the rest is listed); 124 = killed by its timeout (incomplete)
  if [ $lrc -ne 0 ] && [ $lrc -ne 1 ]; then
    cat "$ex" "$ex.names" | LC_ALL=C sort -u > "$ex.tmp" && mv "$ex.tmp" "$ex"
    rm -f "$new" "$ex.names" "$lst"; cat "$ferr" >&2; rm -f "$ferr"
    SCAN_PENDING=-1; log "secret-scan $prefix: file listing incomplete (find rc=$lrc); not syncing it"; return 1
  fi
  # the previous scan's remainder first (still-existing files only), then everything changed since the stamp
  if [ -s "$pend" ]; then
    { while IFS= read -r r; do [ -f "$src/$r" ] && [ ! -L "$src/$r" ] && printf '%s\0' "$r"; done < "$pend"; cat "$lst"; } > "$lst.2"
    mv -f "$lst.2" "$lst"
  fi
  read -r n b < <(timeout 600 python3 -c "$PYH" listsize "$lst" "$src")
  SCAN_NEW_FILES=${n:-0} SCAN_NEW_BYTES=${b:-0}
  lim=$(fit_limit "$SCAN_TIMEOUT" "$(pred_scan "${n:-0}" "${b:-0}")")
  t_end=$(( $(date +%s) + lim ))
  rm -rf --one-file-system -- "$cdir"; mkdir -p "$cdir"; : > "$ex.content"; : > "$pend.new"
  [ -s "$lst" ] && (cd "$cdir" && split -t '\0' -l "$SCAN_CHUNK" -a 6 - c. < "$lst")
  for chunk in "$cdir"/c.*; do
    [ -f "$chunk" ] || continue
    left=$(( t_end - $(date +%s) )); [ $left -gt "$SCAN_CHUNK_TIMEOUT" ] && left=$SCAN_CHUNK_TIMEOUT
    crc=124
    if [ $left -gt 0 ]; then
      (cd "$src" && timeout "$left" xargs -0 -r "${JH_ARCHIVE_RG:-rg}" -l --no-messages --hidden --no-ignore "${rx[@]}" -- < "$chunk") >> "$ex.content"
      crc=$?   # xargs: 0 = every rg matched, 123 = some rg returned 1/2 (no match / vanished file); else not finished
    fi
    nchunks=$((nchunks + 1))
    if [ $crc -ne 0 ] && [ $crc -ne 123 ]; then tr '\0' '\n' < "$chunk" >> "$pend.new"; fi
  done
  rm -rf --one-file-system -- "$cdir" "$lst"
  LC_ALL=C sort -u "$pend.new" > "$pend.tmp" && mv -f "$pend.tmp" "$pend"; rm -f "$pend.new"
  npend=$(wc -l < "$pend"); [ "$npend" -gt 0 ] || rm -f "$pend"
  cat "$ex" "$ex.names" "$ex.content" | LC_ALL=C sort -u > "$ex.tmp" && mv "$ex.tmp" "$ex"
  rm -f "$ex.names" "$ex.content"
  local after; after=$(wc -l < "$ex")
  [ "$after" -gt "$before" ] && log "secret-scan $prefix: $((after - before)) new exclusion(s): $(tail -n +$((before + 1)) "$ex" | head -20 | tr '\n' ' ')"
  timeout 60 python3 -c "$PYH" unreadable "$ferr" > "$unr.tmp" && mv -f "$unr.tmp" "$unr"
  SCAN_UNREADABLE=$(wc -l < "$unr"); [ "$SCAN_UNREADABLE" -gt 0 ] || rm -f "$unr"
  [ "$SCAN_UNREADABLE" -gt 0 ] && log "secret-scan $prefix: $SCAN_UNREADABLE path(s) unreadable (not scanned, not archived): $(head -5 "$unr" | tr '\n' ' ')(excluded/$s.unreadable)"
  rm -f "$ferr"
  SCAN_PENDING=$npend
  if [ "$npend" -gt 0 ]; then
    log "secret-scan $prefix: content scan incomplete: $npend of ${n:-0} file(s) not scanned within ${lim}s (chunks of $SCAN_CHUNK, ${SCAN_CHUNK_TIMEOUT}s each); syncing the scanned rest, these wait in excluded/$s.pending for the next pass"
  fi
  mv "$new" "$stamp"
  return 0
}
# The files a sync leaves out of a source: its permanent exclusions + this scan's unscanned remainder. Prints a path.
excl_all() {  # safe-prefix
  local ex=$ADIR/excluded/$1.txt pend=$ADIR/excluded/$1.pending
  if [ -s "$pend" ]; then cat "$ex" "$pend" > "$ADIR/staging/$1.exall"; echo "$ADIR/staging/$1.exall"; else echo "$ex"; fi
}

# Time limits: max(floor, 3 x predicted), rounded up to 5 min (see RATE_* above).
fit_limit() {  # floor predicted-s
  local l=$(( 3 * $2 )); l=$(( (l + 299) / 300 * 300 )); [ "$l" -lt "$1" ] && l=$1; echo "$l"
}
pred_sync() { echo $(( ${1:-0} / RATE_CMP_FPS + ${2:-0} / RATE_UP_FPS + ${3:-0} / RATE_UP_BPS + 60 )); }  # files new-files new-bytes
pred_up()   { echo $(( ${1:-0} / RATE_UP_FPS + ${2:-0} / RATE_UP_BPS + 60 )); }                         # new-files new-bytes
pred_scan() { echo $(( ${1:-0} / RATE_SCAN_FPS + ${2:-0} / RATE_SCAN_BPS + 60 )); }                     # files bytes

# Escape aws-cli glob metacharacters in a literal path.
glob_escape() { sed -e 's/\[/[[]/g' -e 's/\*/[*]/g' -e 's/?/[?]/g'; }

# Build output under other/* (rebuilt from code, not archive material): cargo target/, node_modules/, venvs,
# __pycache__, CACHEDIR.TAG caches, nested git checkouts. Listed per prefix in excluded/<s>.build.txt ("dir/" per line,
# uploaded to meta/excluded/), pruned from the scans and walks, excluded from the upload. Nothing in S3 is deleted.
# Sets BUILD_PRUNES (space separated; dirs with whitespace are not pruned from finds, only excluded) and BUILD_ARGS.
build_excl() {  # prefix src
  local s bf d; s=$(safe "$1"); bf=$ADIR/excluded/$s.build.txt
  BUILD_PRUNES="" BUILD_ARGS=()
  case $1 in other/*) ;; *) return 0;; esac
  timeout 900 nice -n 19 python3 -c "$PYH" builddirs "$2" | sed -n 's|^\(..*\)$|\1/|p' > "$bf.tmp" && mv "$bf.tmp" "$bf"
  while IFS= read -r d; do
    [ -n "$d" ] || continue; d=${d%/}
    BUILD_ARGS+=(--exclude "$(printf '%s' "$d" | glob_escape)/*")
    [[ $d =~ [[:space:]] ]] || BUILD_PRUNES+=" $d"
  done < "$bf"
  [ -s "$bf" ] && log "build output left out of $1: $(wc -l < "$bf") dir(s) (excluded/$s.build.txt)"
  return 0
}

# Upload a meta file (symlink manifest / exclusion list) only when it changed since its last upload.
send_meta() {  # local-file s3-key
  local sent=$ADIR/meta-sent/$(safe "$2")
  [ -f "$sent" ] && cmp -s "$1" "$sent" && return 0
  T=120 aws_ s3 cp "$1" "s3://$BUCKET/$2" --only-show-errors >> "$LOG" 2>&1 && cp -f "$1" "$sent"
}

sync_one() {
  local prefix=$1 src=$2 globs=$3 prunes=$4 s ex args=() g rc t0
  [ -d "$src" ] || { log "skip $prefix: $src missing"; return 0; }
  t0=$(date -u +%FT%TZ)
  build_excl "$prefix" "$src"; prunes="$prunes$BUILD_PRUNES"
  scan "$prefix" "$src" "$prunes" || { record_fail "$prefix" "$src" 97; return 1; }
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt
  local lim pf pb; read -r pf pb < <(timeout 60 python3 -c "$PYH" prev "$STATE" "$prefix")
  lim=$(fit_limit "$SYNC_TIMEOUT" "$(pred_sync "${pf:-0}" "${SCAN_NEW_FILES:-0}" "${SCAN_NEW_BYTES:-0}")")
  for g in $globs; do args+=(--exclude "$g"); done
  args+=("${BUILD_ARGS[@]}")
  [ "$prefix" = parity/mjprobe ] || [ "$prefix" = parity/janegate ] && args+=(--include src/SRC_COMMIT)
  while IFS= read -r g; do [ -n "$g" ] && args+=(--exclude "$(printf '%s' "$g" | glob_escape)"); done < "$(excl_all "$s")"
  # symlinks are not followed (they point into shared/ which is synced anyway); record them for restore
  (cd "$src" && timeout 600 find . $(for p in $prunes; do printf -- '-path ./%s -prune -o ' "$p"; done) -type l \
     -printf '%P\t%l\n') > "$ADIR/symlinks/$s.tsv"
  T=$lim aws_ s3 sync "$src/" "s3://$BUCKET/$prefix/" --no-follow-symlinks --only-show-errors "${args[@]}" \
    >> "$LOG" 2>&1; rc=$?
  send_meta "$ADIR/symlinks/$s.tsv" "meta/symlinks/$s.tsv"
  send_meta "$ex" "meta/excluded/$s.txt"
  [ -s "$ADIR/excluded/$s.build.txt" ] && send_meta "$ADIR/excluded/$s.build.txt" "meta/excluded/$s.build.txt"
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
  REC_THROUGH=$t0 REC_FULL=1 REC_MODE=full REC_LANE=${LANE:-slow} REC_LIMIT=$lim REC_PENDING=$SCAN_PENDING \
    REC_UNREADABLE=$SCAN_UNREADABLE record "$prefix" "$src" "$rc" $stats "$(wc -l < "$ex")"
  log "sync $prefix <- $src rc=$rc files=${stats% *} bytes=${stats#* }$([ $rc -eq 124 ] && echo " KILLED by its ${lim}s limit") limit=${lim}s"
  [ $rc -eq 0 ] && [ "${SCAN_PENDING:-0}" -gt 0 ] && return 96     # synced, but the scan's remainder waits: a failure
  return $rc
}

# First-time validation runs (sealed exposure data): uploaded only under the deny-read vault-sealed/ft-validate/, SSE-KMS
# with the Vault's key, after the same secret scan as every source. `restore` refuses vault-sealed*.
sync_sealed() {
  local prefix=vault-sealed/ft-validate s ex args=() g rc
  [ -d "$SEALED_SRC" ] || { log "skip $prefix: $SEALED_SRC missing"; return 0; }
  scan "$prefix" "$SEALED_SRC" "" || { record_fail "$prefix" "$SEALED_SRC" 97; return 1; }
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
# The index (index-state.json -> INDEX.json + INDEX.md) is one file for both lanes: every read-modify-write of it runs
# under the short flock index.lock. Optional env: REC_THROUGH (the snapshot time the synced set is current to),
# REC_FULL=1 (a complete compare: sets last_full), REC_MODE, REC_LANE.
index_locked() {  # cmd...
  ( flock -w "$INDEX_WAIT" 8 || { log "index lock: waited ${INDEX_WAIT}s, not written"; exit 1; }; "$@" ) 8>"$ADIR/index.lock"
}
record() { index_locked record_ "$@"; }
# A source that could not be synced at all this pass (rc 97: the secret scan's file listing did not finish): the
# failure is recorded (last_rc; files/bytes kept), so `health` names it until a good sync.
record_fail() {  # prefix source rc
  REC_LANE=${LANE:-slow} REC_PENDING=${SCAN_PENDING:-} record "$1" "$2" "$3" -1 -1 -1
}
record_() {  # prefix source rc files bytes excluded
  REC_THROUGH=${REC_THROUGH:-} REC_FULL=${REC_FULL:-1} REC_MODE=${REC_MODE:-full} REC_LANE=${REC_LANE:-slow} \
  REC_PENDING=${REC_PENDING:-} REC_UNREADABLE=${REC_UNREADABLE:-} REC_LIMIT=${REC_LIMIT:-} python3 - "$STATE" "$@" "$REASON" <<'PY'
import json, os, sys, time
st, prefix, src, rc, files, nbytes, excl, reason = sys.argv[1:9]
d = json.load(open(st)) if os.path.exists(st) else {"prefixes": {}, "boundaries": {}}
e = d["prefixes"].setdefault(prefix, {})
e.update(source=src, last_attempt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), last_reason=reason,
         last_rc=int(rc))
if int(files) >= 0:                                  # record_fail passes -1: keep the last known set
    e.update(files=int(files), bytes=int(nbytes), excluded_files=int(excl))
for k, v in (("scan_pending", "REC_PENDING"), ("unreadable", "REC_UNREADABLE"), ("limit_s", "REC_LIMIT")):
    if (os.environ.get(v) or "").lstrip("-").isdigit():
        e[k] = int(os.environ[v])
e["lane"], e["mode"] = os.environ["REC_LANE"], os.environ["REC_MODE"]
if int(rc) == 0:
    e["last_sync"], e["reason"] = e["last_attempt"], reason
    e["synced_through"] = os.environ["REC_THROUGH"] or e["last_attempt"]
    if os.environ["REC_FULL"] == "1":
        e["last_full"] = os.environ["REC_THROUGH"] or e["last_attempt"]
if prefix.startswith("runs/"):
    try: e["generation"] = json.load(open(os.path.join(src, "state.json"))).get("gen")
    except Exception: pass
json.dump(d, open(st + ".tmp", "w"), indent=1, sort_keys=True); os.replace(st + ".tmp", st)
PY
}

write_index() { index_locked write_index_ "$@"; }
write_index_() {
  python3 - "$STATE" "$BUCKET" "$ADIR" "$@" <<'PY'
import json, os, sys, time
st, bucket, adir = sys.argv[1:4]
extra = sys.argv[4:]
d = json.load(open(st)) if os.path.exists(st) else {"prefixes": {}, "boundaries": {}}
now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
if extra and extra[0] == "boundary":
    lin, gen = extra[1], extra[2]
    row = {"generation": None if gen == "" else int(gen), "ts": now}
    if len(extra) > 3:
        row["reason"] = extra[3]
    if len(extra) > 4:
        try: row["parse_check"] = json.loads(extra[4])
        except ValueError: row["parse_check"] = {"error": extra[4][:200]}
    d["boundaries"].setdefault(lin, []).append(row)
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
    L.append(f"- {lin}: last boundary sync at generation {last['generation']} ({last['ts']}"
             f"{', ' + last['reason'] if last.get('reason') else ''}), {len(rows)} recorded")
open(os.path.join(adir, "INDEX.md"), "w").write("\n".join(L) + "\n")
PY
  T=120 aws_ s3 cp "$ADIR/INDEX.json" "s3://$BUCKET/INDEX.json" --only-show-errors --content-type application/json >> "$LOG" 2>&1
  T=120 aws_ s3 cp "$ADIR/INDEX.md" "s3://$BUCKET/INDEX.md" --only-show-errors --content-type text/markdown >> "$LOG" 2>&1
}

# --- lanes -------------------------------------------------------------------------------------------------------
ORIG_AWS_CONFIG=${JH_AWS_CONFIG_SRC:-${AWS_CONFIG_FILE:-$HOME/.aws/config}}
# The upload rate is the read rate: a private AWS config per lane caps it (s3.max_bandwidth). This is the only read
# cap that works on devbox-farce (no io cgroup delegation, no disk scheduler).
use_bw() {  # fast|slow
  local bw conc
  if [ "$1" = fast ]; then bw=$FAST_BW conc=${JH_ARCHIVE_FAST_CONC:-8}; else bw=$SLOW_BW conc=${JH_ARCHIVE_SLOW_CONC:-4}; fi
  pyh awsconfig "$ORIG_AWS_CONFIG" "$ADIR/aws-config-$1" "$AWS_PROFILE" "$bw" "$conc" || die "aws config for lane $1"
  export AWS_CONFIG_FILE=$ADIR/aws-config-$1
}

auth_check() {
  if ! T=60 aws_ sts get-caller-identity --output text >/dev/null 2>>"$LOG"; then
    stalled
    die "AWS credentials unavailable (SSO expired? a human runs: aws sso login --profile exowatt-sso)"
  fi
  resumed
}

FAST_STATIC_N=" $(echo $FAST_STATIC) "
# prefix|source|globs|prunes of the fast lane: lineages that ended since their last complete sync (catch-up first),
# the running lineage's run dir, then the FAST_STATIC prefixes that exist.
fast_set() {
  local run n lf em active p s g pr
  for run in "$ROOT"/runs/lineage-*; do
    [ -f "$run/ended.json" ] || continue
    n=runs/${run##*/}; lf=$(pyh lastfull "$STATE" "$n"); em=$(stat -c %Y "$run/ended.json" 2>/dev/null || echo 0)
    [ "$em" -gt "$lf" ] && echo "$n|$run||"
  done
  active=$(active_lineage_dir)
  [ -n "$active" ] && echo "runs/${active##*/}|$active||"
  while IFS='|' read -r p s g pr; do
    case $FAST_STATIC_N in *" $p "*) [ -e "$s" ] && echo "$p|$s|$g|$pr";; esac
  done < <(sources)
}

# How a prefix's files are staged (Hegemon, Nov 25): a hard link changes the source file's ctime (on link and again on
# unlink), and stage/seedcheck.py keys its per-source cache on (path, size, mtime_ns, ctime_ns, inode) of every json of
# an ENDED lineage's run dir. The cut-off race hard links fix exists only for files that can still be replaced, so:
#   hard     the running lineage's run dir (runs/lineage-N without ended.json that active_lineage_dir picks: highest N
#            with ADOPTION-RULE.md and no ended.json) and the live-state prefixes (FAST_STATIC: fleet, notes, other/...)
#   symlink  everything else: any runs/* with ended.json (decided by ended.json, as fast_set, active_lineage_dir and
#            parse-check's `running` do), any other runs/* dir, any other prefix.
# Decided right before each staging step (diff, the same-pass re-upload, parse-check --fix), not at the walk, so a
# lineage that ends during a pass is symlinked from that point on. Links the in-flight pass made before ended.json
# appeared stay hard links until its staging is removed (at most one pass, <= ~20 min, after the end; the unlink changes
# their ctime once more). That is fine: the lineage's files no longer change after the end, and a seed check caches
# the lineage only at a later freeze; one that cached it inside that window would read it cold once, never wrongly.
stage_policy() {  # prefix src -> hard|symlink
  local active
  case $1 in
    runs/*)
      [ -f "$2/ended.json" ] && { echo symlink; return; }
      active=$(active_lineage_dir)
      if [ -n "$active" ] && [ "$1" = "runs/${active##*/}" ]; then echo hard; else echo symlink; fi;;
    *) case $FAST_STATIC_N in *" $1 "*) echo hard;; *) echo symlink;; esac;;
  esac
}

# One fast-lane prefix. Incremental: walk (lstat only) -> diff against the manifest of what was uploaded -> symlink
# the new/changed files into a staging dir -> `aws s3 cp --recursive` of it (no S3 listing). Full: `aws s3 sync`
# (lists the prefix). Either way the manifest becomes the walk taken BEFORE the upload, minus anything aws skipped
# (a file that vanished meanwhile is not an error), and only when the upload succeeded.
fast_one() {  # prefix src prunes full(0|1)
  local prefix=$1 src=$2 prunes=$3 full=$4 s ex mf snap pf out stage base st rc=0 n b bad mode lf t0 t1 g args=()
  local lsf gone stage2 nhard=0 nsym=0 reup=0 still=0 noans=0 policy
  # FO_LANE=slow (lane_slow's big sources): the same manifest path, its own full-compare interval (FO_FULL_EVERY),
  # time limits from the data, and a full compare over a staging tree of the set (no --exclude globs: aws fnmatches
  # every file and every S3 key against every glob; 1,441 globs x 1.1M paths for other/scratch was > 3 h).
  local lane=${FO_LANE:-fast} every=${FO_FULL_EVERY:-$FULL_EVERY} lim=$SYNC_TIMEOUT cn=0 cb=0 blind nb=0 brc=0 stage3
  local JH_LINKLOG; export JH_LINKLOG     # hard links this pass made (rectime below)
  [ -d "$src" ] || { log "skip $prefix: $src missing"; return 0; }
  s=$(safe "$prefix"); ex=$ADIR/excluded/$s.txt; mf=$ADIR/manifests/$s.tsv
  if [ "$lane" = slow ]; then
    # the slow lane's own manifests: a prefix can be in both lanes around a lineage's end (it enters the fast set when
    # ended.json is newer than its last full compare), and the lanes do not share a lock. Seeded once from the fast
    # lane's manifest (what the fast lane uploaded; written by rename, so a copy is whole).
    mf=$ADIR/manifests/slow/$s.tsv; mkdir -p "$ADIR/manifests/slow"
    if [ ! -f "$mf" ] && [ -f "$ADIR/manifests/$s.tsv" ]; then
      cp -f "$ADIR/manifests/$s.tsv" "$mf.seed" && mv -f "$mf.seed" "$mf" && log "slow $prefix: manifest seeded from the fast lane's"
    fi
  fi
  [ -f "$mf" ] || full=1
  if [ "$full" != 1 ]; then lf=$(pyh lastfull "$STATE" "$prefix"); [ $(( $(date +%s) - lf )) -ge "$every" ] && full=1; fi
  t0=$(date -u +%FT%TZ); t1=$(date +%s)
  build_excl "$prefix" "$src"; prunes="$prunes$BUILD_PRUNES"
  if ! scan "$prefix" "$src" "$prunes"; then [ "$lane" = slow ] && record_fail "$prefix" "$src" 97; return 1; fi
  pf=$ADIR/staging/$s.prunes; snap=$ADIR/staging/$s.snap; out=$ADIR/staging/$s.out
  lsf=$ADIR/staging/$s.linkstat; gone=$ADIR/staging/$s.gone; stage2=$ADIR/staging/$s.re.d; : > "$lsf"; : > "$gone"
  rm -rf --one-file-system -- "$stage2"; mkdir -p "$stage2"
  { for g in $prunes; do printf '%s\n' "$g"; done; [ -f "$ADIR/excluded/$s.build.txt" ] && sed 's|/$||' "$ADIR/excluded/$s.build.txt"; } > "$pf"
  st=$(timeout 1200 python3 -c "$PYH" snapshot "$src" "$pf" "$(excl_all "$s")" "$snap" "$ADIR/symlinks/$s.tsv") \
    || { log "$lane $prefix: walk failed"; [ "$lane" = slow ] && record_fail "$prefix" "$src" 98; return 1; }
  JH_LINKLOG=$ADIR/staging/$s.linklog; : > "$JH_LINKLOG"
  # a full compare (`aws s3 sync`: size + mtime) cannot see a file rewritten or replaced with its old mtime and size;
  # the manifest's ctime can: those go up by `s3 cp` after the sync (blind list, empty without an older manifest)
  blind=$ADIR/staging/$s.blind; : > "$blind"
  [ "$full" = 1 ] && [ -f "$mf" ] && timeout 600 python3 -c "$PYH" blind "$mf" "$snap" > "$blind"
  if [ "$full" = 1 ] && [ "$lane" = slow ]; then
    # staged full compare: every file of the set linked into the stage (symlinks for these prefixes, stage_policy),
    # then `aws s3 sync` of the stage (follows the links: compares the files' own size/mtime with S3)
    mode=full stage=$ADIR/staging/$s.d base=$stage
    read -r cn cb < <(timeout 600 python3 -c "$PYH" changed "$snap" "$mf" "$(pyh lastfull "$STATE" "$prefix")")
    lim=$(fit_limit "$SYNC_TIMEOUT" "$(pred_sync "${st% *}" "${cn:-0}" "${cb:-0}")")
    rm -rf --one-file-system -- "$stage"; mkdir -p "$stage"
    policy=$(stage_policy "$prefix" "$src")
    read -r n b nhard nsym < <(JH_STAGE_POLICY=$policy timeout 1200 python3 -c "$PYH" diff /dev/null "$snap" "$src" "$stage" "$lsf" "$gone")
    log "$lane $prefix: full compare of ${n:-0} file(s) (staged), predicted upload ${cn:-0} file(s) ${cb:-0} bytes, limit ${lim}s"
    T=$lim aws_ s3 sync "$stage/" "s3://$BUCKET/$prefix/" --only-show-errors > "$out" 2>&1; rc=$?
  elif [ "$full" = 1 ]; then
    mode=full base=$src; read -r n b <<< "$st"
    while IFS= read -r g; do [ -n "$g" ] && args+=(--exclude "$(printf '%s' "$g" | glob_escape)"); done < "$ex"
    args+=("${BUILD_ARGS[@]}")
    T=$SYNC_TIMEOUT aws_ s3 sync "$src/" "s3://$BUCKET/$prefix/" --no-follow-symlinks --only-show-errors "${args[@]}" \
      > "$out" 2>&1; rc=$?
  else
    mode=incremental stage=$ADIR/staging/$s.d base=$stage
    rm -rf --one-file-system -- "$stage"; mkdir -p "$stage"      # only our own links live here (rm removes links, not data)
    policy=$(stage_policy "$prefix" "$src")
    read -r n b nhard nsym < <(JH_STAGE_POLICY=$policy timeout 600 python3 -c "$PYH" diff "$mf" "$snap" "$src" "$stage" "$lsf" "$gone")
    [ "${nsym:-0}" != 0 ] && [ "$policy" = hard ] && log "fast $prefix: staged ${nsym} file(s) as symlinks, not hard links (another filesystem or JH_ARCHIVE_STAGE_LINK=symlink): a file replaced during the upload can go up cut off; the size check catches json"
    : > "$out"
    [ "$lane" = slow ] && lim=$(fit_limit "$SYNC_TIMEOUT" "$(pred_up "${n:-0}" "${b:-0}")")
    if [ "${n:-0}" -gt 0 ]; then
      T=$lim aws_ s3 cp "$stage/" "s3://$BUCKET/$prefix/" --recursive --only-show-errors > "$out" 2>&1; rc=$?
    fi
  fi
  cat "$out" >> "$LOG"
  local hard=0 soft=0 fatal=0 arc=$rc
  read -r hard soft fatal < <(timeout 600 python3 -c "$PYH" commit "$snap" "$out" "$base" "$src" "$mf.new" "$gone")
  # aws rc 1/2 = some files failed/skipped: keep the rest (the manifest leaves the failed ones out, so the next pass
  # retries them); a failure is an error only when the file is still there unchanged. Any other rc: nothing kept.
  if [ $rc -le 2 ] && [ "${fatal:-1}" = 0 ] && [ -n "$hard" ] && { [ $rc -eq 0 ] || [ $((hard + soft)) -gt 0 ]; }; then
    # same-pass size check: json changed during the upload whose S3 size differs from the file -> uploaded again once
    policy=$(stage_policy "$prefix" "$src")
    if read -r reup still noans < <(JH_STAGE_POLICY=$policy timeout 420 python3 -c "$PYH" whole "$([ "$base" = "$src" ] && echo full || echo stage)" \
         "$snap" "$lsf" "$src" "${stage:-$src}" "$stage2" "$mf.new" "$BUCKET" "$prefix" "$LOG") && [ -n "$noans" ]; then
      [ "$noans" != 0 ] && log "fast $prefix: no size answer from S3 for $noans json within the cap; left out of the manifest (next pass)"
      mv -f "$mf.new" "$mf"; [ "$hard" = 0 ] && rc=0 || rc=1
    else
      log "fast $prefix: same-pass size check failed; manifest not advanced (next pass uploads this pass's files again)"
      rm -f "$mf.new"; rc=1; reup=0 still=0
    fi
  else
    rm -f "$mf.new"; [ $rc -eq 0 ] && rc=1
  fi
  [ "${soft:-0}" != 0 ] && log "fast $prefix: $soft file(s) changed or vanished during the upload; retried next pass"
  if [ -s "$blind" ] && [ -f "$mf" ]; then
    stage3=$ADIR/staging/$s.blind.d; rm -rf --one-file-system -- "$stage3"; mkdir -p "$stage3"
    nb=$(JH_STAGE_POLICY=$(stage_policy "$prefix" "$src") timeout 600 python3 -c "$PYH" relink "$blind" "$src" "$stage3")
    T=$lim aws_ s3 cp "$stage3/" "s3://$BUCKET/$prefix/" --recursive --only-show-errors > "$out.b" 2>&1; brc=$?
    cat "$out.b" >> "$LOG"
    if [ $brc -ne 0 ] || grep -q '^upload failed\|^warning: Skipping' "$out.b"; then
      timeout 600 python3 -c "$PYH" dropm "$mf" "$blind"; [ "$rc" = 0 ] && rc=1     # left out: uploaded next pass
    fi
    log "$lane $prefix: ${nb:-0} file(s) changed with size and mtime kept (ctime differs; a sync cannot see them): uploaded by cp rc=$brc"
    rm -rf --one-file-system -- "$stage3"; rm -f "$out.b"
  fi
  [ -n "${stage:-}" ] && rm -rf --one-file-system -- "$stage"
  rm -rf --one-file-system -- "$stage2"
  rm -f "$snap" "$pf" "$out" "$lsf" "$gone" "$blind"
  # the stages are gone: record the ctime the unlinks left on the files this pass hard linked
  [ -s "$JH_LINKLOG" ] && [ -f "$mf" ] && timeout 600 python3 -c "$PYH" rectime "$mf" "$JH_LINKLOG" "$src" >/dev/null
  rm -f "$JH_LINKLOG"
  send_meta "$ADIR/symlinks/$s.tsv" "meta/symlinks/$s.tsv"
  send_meta "$ex" "meta/excluded/$s.txt"
  [ -s "$ADIR/excluded/$s.build.txt" ] && send_meta "$ADIR/excluded/$s.build.txt" "meta/excluded/$s.build.txt"
  REC_THROUGH=$t0 REC_FULL=$full REC_MODE=$mode REC_LANE=$lane REC_PENDING=$SCAN_PENDING REC_UNREADABLE=$SCAN_UNREADABLE \
    REC_LIMIT=$([ "$lane" = slow ] && echo "$lim") record "$prefix" "$src" "$rc" $st "$(wc -l < "$ex")"
  [ "$arc" = 124 ] && log "$lane $prefix: aws KILLED by its ${lim}s limit (mode=$mode); the manifest is not advanced (the next pass compares again)"
  log "$lane $prefix <- $src mode=$mode rc=$rc aws_rc=$arc $([ "$mode" = full ] && echo "compared" || echo "uploaded")=${n:-0} bytes=${b:-0} set=${st% *} hard=$hard soft=$soft reup=${reup:-0} still=${still:-0} link=${policy:-none} secs=$(( $(date +%s) - t1 ))"
  [ "$rc" -eq 0 ] && [ "${SCAN_PENDING:-0}" -gt 0 ] && return 96     # synced, but the scan's remainder waits
  return $rc
}

lane_fast() {  # [boundary]
  local kind=${1:-fast} fail=0 prefix src globs prunes full=$FULL t0 seen=" " list
  use_bw fast
  exec 7>"$ADIR/fast.lock"
  if ! flock -n 7; then
    if [ "$kind" = boundary ]; then
      log "sync ($REASON): a fast pass is running; waiting on fast.lock"
      flock -w 14400 7 || die "sync ($REASON): fast.lock wait timed out after 4 h"
    else
      log "fast ($REASON): previous fast pass still running; waiting up to ${FAST_WAIT}s"
      flock -w "$FAST_WAIT" 7 || { log "fast ($REASON): skipped, fast.lock still held"; return 0; }
    fi
  fi
  auth_check
  t0=$(date +%s); log "sync start lane=$kind reason=$REASON${LINEAGE:+ lineage=$LINEAGE}"
  [ "$kind" = boundary ] && full=1
  list=$(fast_set)
  if [ "$kind" = boundary ] && [ -d "$ROOT/runs/$LINEAGE" ]; then list=$(printf 'runs/%s|%s||\n%s' "$LINEAGE" "$ROOT/runs/$LINEAGE" "$list"); fi
  while IFS='|' read -r -u 3 prefix src globs prunes; do
    [ -n "$prefix" ] || continue
    case $seen in *" $prefix "*) continue;; esac; seen+="$prefix "
    # shellcheck disable=SC2053
    [ -n "$ONLY" ] && [[ $prefix != $ONLY ]] && continue
    fast_one "$prefix" "$src" "$prunes" "$full" </dev/null || fail=$((fail + 1))
  done 3<<< "$list"
  sync_root_files || fail=$((fail + 1))
  if [ "$kind" = boundary ]; then
    T=120 aws_ s3 cp "$LOG" "s3://$BUCKET/meta/archive.log" --only-show-errors 2>/dev/null
    local gen; gen=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gen",""))' \
      "$ROOT/runs/$LINEAGE/state.json" 2>/dev/null)
    PC_RESULT='{}'
    if [ -d "$ROOT/runs/$LINEAGE" ]; then cmd_parse_check "runs/$LINEAGE" --full --fix >/dev/null || fail=$((fail + 1)); fi
    write_index boundary "$LINEAGE" "$gen" "$REASON" "$PC_RESULT"; log "boundary $LINEAGE generation=$gen recorded (reason=$REASON)"
  else
    write_index
  fi
  log "sync done lane=$kind reason=$REASON failures=$fail secs=$(( $(date +%s) - t0 ))"
  exec 7>&-
  [ $fail -eq 0 ]
}

# Slow-lane sources that go by manifest: at least SLOW_INCR_FILES files in the last recorded set, or a manifest already
# (once incremental, a source stays so). Runs dirs of ended lineages are staged as symlinks (stage_policy), never hard
# links, so their files' ctime never changes.
slow_incremental() {  # prefix
  local pf pb
  [ -f "$ADIR/manifests/slow/$(safe "$1").tsv" ] || [ -f "$ADIR/manifests/$(safe "$1").tsv" ] && return 0
  read -r pf pb < <(timeout 60 python3 -c "$PYH" prev "$STATE" "$1")
  [ "${pf:-0}" -ge "$SLOW_INCR_FILES" ]
}

lane_slow() {
  local fail=0 prefix src globs prunes t0 skip=" "
  use_bw slow
  exec 9>"$ADIR/sync.lock"
  if ! flock -n 9; then
    log "sync ($REASON): another slow pass is running; waiting on the lock"
    flock -w 14400 9 || die "sync ($REASON): lock wait timed out after 4 h"
  fi
  auth_check
  t0=$(date +%s); log "sync start lane=slow reason=$REASON"
  while IFS='|' read -r prefix _; do skip+="$prefix "; done < <(fast_set)
  while IFS='|' read -r -u 3 prefix src globs prunes; do
    case $skip in *" $prefix "*) continue;; esac          # the fast lane owns these
    # shellcheck disable=SC2053
    [ -n "$ONLY" ] && [[ $prefix != $ONLY ]] && continue
    if [ -z "$globs" ] && slow_incremental "$prefix"; then
      local pf pb every; read -r pf pb < <(timeout 60 python3 -c "$PYH" prev "$STATE" "$prefix")
      every=$(( SLOW_FULL_SHARE * $(pred_sync "${pf:-0}" 0 0) )); [ "$every" -lt "$SLOW_FULL_EVERY" ] && every=$SLOW_FULL_EVERY
      FO_LANE=slow FO_FULL_EVERY=$every fast_one "$prefix" "$src" "$prunes" "${FULL:-0}" </dev/null || fail=$((fail + 1))
    else
      sync_one "$prefix" "$src" "$globs" "$prunes" </dev/null || fail=$((fail + 1))
    fi
  done 3< <(sources)
  if [ -n "$ONLY" ] && [[ vault-sealed != $ONLY ]]; then
    write_index; log "sync done lane=slow reason=$REASON only=$ONLY failures=$fail secs=$(( $(date +%s) - t0 ))"; exec 9>&-; [ $fail -eq 0 ]; return
  fi
  # Vault: sealed ciphertext copied server-side only, re-encrypted under the Vault's own KMS key.
  T=1800 aws_ s3 sync "$VAULT_SRC" "s3://$BUCKET/vault-sealed/" --sse aws:kms --sse-kms-key-id "$VAULT_KMS" \
    --only-show-errors >> "$LOG" 2>&1; local rc=$?
  [ $rc -eq 0 ] || fail=$((fail + 1))
  local vn; vn=$(T=1200 aws_ s3 ls --recursive "s3://$BUCKET/vault-sealed/" 2>/dev/null | awk '{n++; b+=$3} END{print n+0, b+0}')
  record vault-sealed "$VAULT_SRC" "$rc" $vn 0
  log "sync vault-sealed <- $VAULT_SRC rc=$rc (server-side, SSE-KMS)"
  sync_sealed || fail=$((fail + 1))
  T=120 aws_ s3 cp "$LOG" "s3://$BUCKET/meta/archive.log" --only-show-errors 2>/dev/null
  write_index
  log "sync done lane=slow reason=$REASON failures=$fail secs=$(( $(date +%s) - t0 ))"
  exec 9>&-
  [ $fail -eq 0 ]
}

cmd_sync() {
  REASON=manual LINEAGE="" ONLY="" LANE="" FULL=0
  while [ $# -gt 0 ]; do case $1 in --reason) REASON=$2; shift 2;; --lineage) LINEAGE=$2; shift 2;;
    --only) ONLY=$2; shift 2;; --lane) LANE=$2; shift 2;; --full) FULL=1; shift;;
    *) die "sync: unknown arg $1";; esac; done
  # lineages.py starts `sync --reason lineage-N-end` at a lineage's end: that is lineage N's boundary sync.
  if [ -z "$LINEAGE" ] && [[ $REASON =~ ^lineage-([0-9]+)-end$ ]]; then LINEAGE=lineage-${BASH_REMATCH[1]}; fi
  [ -n "$LINEAGE" ] && LANE=boundary
  case ${LANE:-all} in
    fast) lane_fast;;
    slow) lane_slow;;
    boundary) lane_fast boundary;;
    all) local r=0; lane_fast || r=1; lane_slow || r=1; return $r;;
    *) die "sync: unknown lane $LANE (fast|slow|all)";;
  esac
}

# Per fast-lane prefix: the age of the last successful sync (to its snapshot time) and the local files newer than it.
# Exit 1 when the running lineage's run dir is more than LAG_MAX_MIN behind.
cmd_lag() {
  local specs=() prefix src globs prunes s pf active running="" tmp g
  tmp=$(mktemp -d -p "$ADIR/staging" lag.XXXXXX)
  active=$(active_lineage_dir); [ -n "$active" ] && running=runs/${active##*/}
  while IFS='|' read -r prefix src globs prunes; do
    [ -d "$src" ] || continue
    s=$(safe "$prefix"); pf=$tmp/$s.prunes
    { for g in $prunes; do printf '%s\n' "$g"; done; [ -f "$ADIR/excluded/$s.build.txt" ] && sed 's|/$||' "$ADIR/excluded/$s.build.txt"; } > "$pf"
    specs+=("$prefix=$src|$pf|$ADIR/excluded/$s.txt")
  done < <(fast_set)
  timeout 600 nice -n 19 python3 -c "$PYH" lag "$STATE" "$LAG_MAX_MIN" "$running" "${specs[@]}"; local rc=$?
  rm -rf --one-file-system -- "$tmp"
  return $rc
}

# Listing proof (no file reads): every local file that is not a symlink and not excluded vs `aws s3 ls`, sizes.
cmd_compare() {
  [ $# -eq 2 ] || die "usage: compare <local-dir> <prefix>"
  local dir=${1%/} prefix=${2%/} s ls rc
  s=$(safe "$prefix"); ls=$(mktemp -p "$ADIR/staging" compare.XXXXXX)
  T=2400 aws_ s3 ls --recursive "s3://$BUCKET/$prefix/" > "$ls" 2>>"$LOG" || { rm -f "$ls"; die "compare: listing $prefix failed"; }
  local cutoff; cutoff=$(python3 -c 'import calendar,json,sys,time
try: ts = json.load(open(sys.argv[1]))["prefixes"][sys.argv[2]].get("synced_through")
except Exception: ts = None
print(calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")) if ts else 0)' "$STATE" "$prefix")
  timeout 1200 nice -n 19 python3 -c "$PYH" compare "$dir" "$prefix" "$ls" "$cutoff" "$ADIR/excluded/$s.txt" "$ADIR/excluded/$s.build.txt"; rc=$?
  rm -f "$ls"
  return $rc
}

# Whole-file check (overseer, Nov 25):  archive.sh parse-check <prefix> [--full] [--fix]
# Only a rewritten file can have been cut off, so: the *.json keys under <prefix> with more than one version in S3
# (list-object-versions, one listing), read the CURRENT version of each (one capped `s3 cp --recursive` per directory group,
# the fast lane's bandwidth config) and parse it. Exit 1 if any is cut off or could not be read. On a running lineage a
# failure on a file changed in the last 20 min is "live", not a failure. --fix (the end-of-lineage sync): re-upload the
# failures from a fresh link of the local file (stage_policy) and check once more. Result: archive log + PC_RESULT (json).
# Incremental by default (overseer, Nov 25 16:4xZ: 292 s on lineage 11 and growing): only keys whose current version
# was uploaded after the stamp stamps/<prefix>.parsecheck, written when a check ends OK (listing start minus
# PC_MARGIN, never past a live key). No stamp / unreadable stamp: full. --full: every key, stamp ignored (and
# rewritten on OK). The lineage-end boundary sync runs --full --fix. The listing is always the whole prefix.
PC_MARGIN=${JH_ARCHIVE_PC_MARGIN:-900}
parse_check_once() {  # prefix localdir running tmp since -> rc; writes $tmp/result.json, $tmp/bad.txt
  local prefix=$1 local_dir=$2 running=$3 tmp=$4 since=$5 inc=() chunk=0 n=0 g rc skipped t0
  rm -rf --one-file-system -- "$tmp/d"; mkdir -p "$tmp/d"
  t0=$(date +%s)
  T=1800 aws_ s3api list-object-versions --bucket "$BUCKET" --prefix "$prefix/" \
    --query 'Versions[?ends_with(Key, `.json`)].[IsLatest,Size,LastModified,Key]' --output text > "$tmp/versions.tsv" 2>>"$LOG" \
    || { log "parse-check $prefix: listing versions failed"; return 2; }
  PC_PREFIX=$prefix PC_SINCE=$since python3 -c "$PYH" parseplan "$tmp/versions.tsv" "$tmp/inc.txt" "$tmp/keys.jsonl" \
    > "$tmp/plan" || return 2
  local pj pm pb t1
  read -r pj pm pb skipped < "$tmp/plan"
  t1=$(date +%s)
  # the time a read-back takes is measured from these two lines (scripts/fit_timeouts.py fits the units' limits to them)
  log "parse-check $prefix: plan json=${pj:-0} multi=${pm:-0} bytes=${pb:-0} skipped=${skipped:-0} listing_secs=$((t1 - t0))"
  local grp="" cur=""
  flush_chunk() {
    [ ${#inc[@]} -gt 0 ] || return 0
    T=1800 aws_ s3 cp "s3://$BUCKET/$prefix/${cur:+$cur/}" "$tmp/d/${cur:+$cur/}" --recursive --only-show-errors \
      --exclude '*' "${inc[@]}" >> "$LOG" 2>&1
    inc=()
  }
  while IFS=$'\x1f' read -r grp g; do
    [ "$grp" != "$cur" ] && { flush_chunk; cur=$grp; }
    inc+=(--include "$g"); n=$((n + 1))
    [ ${#inc[@]} -ge 1000 ] && flush_chunk
  done < "$tmp/inc.txt"
  flush_chunk
  echo "$(( $(date +%s) - t1 ))" > "$tmp/reads_secs"
  PC_PREFIX=$prefix PC_SINCE=$since PC_SKIPPED=${skipped:-0} PC_START=$t0 PC_MARGIN=$PC_MARGIN timeout 600 \
    python3 -c "$PYH" parsecheck "$tmp/keys.jsonl" "$tmp/d" "$local_dir" "$running" \
    "$tmp/result.json" "$tmp/bad.txt" > "$tmp/report"; rc=$?
  return $rc
}

# The incremental stamp: one JSON line {"since": <epoch>, ...}; prints the epoch, nothing when missing or unreadable.
pc_stamp_read() {
  python3 -c 'import json, sys
try:
    v = json.load(open(sys.argv[1]))["since"]; assert isinstance(v, int) and v > 0; print(v)
except Exception:
    pass' "$1" 2>/dev/null
}

cmd_parse_check() {
  local prefix="" fix=0 full=0 local_dir running=0 tmp rc s n stamp since="" first_rc="" pc_t0 reads=0
  pc_t0=$(date +%s)
  while [ $# -gt 0 ]; do case $1 in --fix) fix=1; shift;; --full) full=1; shift;; *) prefix=${1%/}; shift;; esac; done
  [ -n "$prefix" ] || die "usage: parse-check <prefix> [--full] [--fix]"
  stamp=$ADIR/stamps/$(safe "$prefix").parsecheck
  [ $full = 1 ] || since=$(pc_stamp_read "$stamp")
  [ $full = 0 ] && [ -z "$since" ] && [ -e "$stamp" ] && log "parse-check $prefix: stamp $stamp unreadable; full run"
  [ -n "${AWS_CONFIG_FILE:-}" ] && [ "$AWS_CONFIG_FILE" = "$ADIR/aws-config-fast" ] || use_bw fast
  local_dir=$(sources 2>/dev/null | awk -F'|' -v p="$prefix" '$1 == p {print $2; exit}')
  [ -n "$local_dir" ] || local_dir=$ROOT/$prefix
  case $prefix in runs/lineage-*) [ -d "$local_dir" ] && [ ! -f "$local_dir/ended.json" ] && running=1;; esac
  tmp=$(mktemp -d -p "$ADIR/staging" parse.XXXXXX)
  parse_check_once "$prefix" "$local_dir" "$running" "$tmp" "$since"; rc=$?
  cat "$tmp/report" 2>/dev/null
  if [ $rc -eq 1 ] && [ $fix = 1 ] && [ -s "$tmp/bad.txt" ]; then
    s=$(safe "$prefix"); mkdir -p "$tmp/re"
    n=$(JH_STAGE_POLICY=$(stage_policy "$prefix" "$local_dir") timeout 300 python3 -c "$PYH" relink "$tmp/bad.txt" "$local_dir" "$tmp/re")
    log "parse-check $prefix: $(head -c 300 "$tmp/report" | head -1); re-uploading ${n:-0} from local"
    [ "${n:-0}" -gt 0 ] && T=900 aws_ s3 cp "$tmp/re/" "s3://$BUCKET/$prefix/" --recursive --only-show-errors >> "$LOG" 2>&1
    rm -rf --one-file-system -- "$tmp/re"
    parse_check_once "$prefix" "$local_dir" "$running" "$tmp" "$since"; rc=$?
    echo "after re-upload:"; cat "$tmp/report" 2>/dev/null
  fi
  PC_RESULT=$(cat "$tmp/result.json" 2>/dev/null || echo '{"error": "no result"}')
  if [ $rc -eq 0 ]; then                       # only a check that ended OK advances the stamp
    python3 -c 'import json, sys, time
r = json.load(open(sys.argv[1])); n = int(r["next_since"])
row = {"since": n, "since_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(n)), "mode": r.get("mode"),
       "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
open(sys.argv[2], "w").write(json.dumps(row) + "\n")' "$tmp/result.json" "$stamp.tmp" && mv -f "$stamp.tmp" "$stamp" \
      || log "parse-check $prefix: stamp not written"
  fi
  reads=$(cat "$tmp/reads_secs" 2>/dev/null || echo 0)
  log "$(head -1 "$tmp/report" 2>/dev/null || echo "parse-check $prefix: rc=$rc (no report)")$([ $fix = 1 ] && echo " (with --fix)") secs=$(( $(date +%s) - pc_t0 )) reads_secs=${reads:-0}"
  rm -rf --one-file-system -- "$tmp"
  return $rc
}

# archive.sh health (jh-archive-gate; overseer, Nov 28 22:25Z: "make a killed or missing sync raise an ALERT"):
# one `ALERT: ...` line per problem (exit 1), `WARN: ...` lines (exit 0 if no ALERT), then a summary line; the result
# also goes to $ADIR/health.json (scripts/lineages.py archive_status() shows its first ALERT in LAST.md). ALERT: a failed
# jh-archive* unit (name, Result, when); a boundary sync that died (archive.log `sync start lane=boundary` without its
# `sync done`, the journal's timeout if any) or ended with failures, with no complete boundary sync of that lineage
# since; a collected transient unit's timeout/failure (journal, 48 h); `archive.sh lag` failing; an ended lineage
# (>= 11) whose stamp archive/verified/lineage-N.json is missing, not ok or older than its ended.json, 2 h after the
# end (a driver/ARCHIVE-WAIVED-lineage-N file turns that one into a note). WARN: a running jh-archive* unit past 80 %
# of its time limit, or a lineage sync/verifier running > 4 h without one. Read-only (systemctl show/list-units,
# journalctl, /proc/locks, the log, the stamps); one health check at a time (health.lock), never re-entered.
cmd_health() {
  if [ -n "${JH_ARCHIVE_IN_HEALTH:-}" ]; then echo "archive health: re-entered from a health check; skipped"; return 0; fi
  export JH_ARCHIVE_IN_HEALTH=1
  exec 6>"$ADIR/health.lock"      # a concurrent check (the watch timer, a heartbeat) takes ~20 s: wait for it
  if ! flock -w "${JH_ARCHIVE_HEALTH_WAIT:-90}" 6; then echo "archive health: another health check is running; skipped"; return 0; fi
  local out rc
  out=$(mktemp -p "$ADIR/staging" health.XXXXXX)
  cmd_lag > "$out" 2>&1; rc=$?
  timeout 240 python3 -c "$PYH" health "$ADIR" "$ROOT" "$rc" "$out"; rc=$?
  rm -f "$out"
  exec 6>&-
  return $rc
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

# The bucket's lifecycle, applied by ensure-bucket and checked by lifecycle-check: ONE rule, storage class only.
# There is deliberately no expiration of any kind (overseer, Nov 25 2026 16:08Z: the noncurrent versions include the
# only copies of earlier attempts' logs): no Expiration, no NoncurrentVersionExpiration, no ExpiredObjectDeleteMarker.
lifecycle_json() {
  cat <<'EOF'
{"Rules":[{"ID":"glacier-ir-after-30d","Status":"Enabled","Filter":{"Prefix":""},
  "Transitions":[{"Days":30,"StorageClass":"GLACIER_IR"}],
  "NoncurrentVersionTransitions":[{"NoncurrentDays":30,"StorageClass":"GLACIER_IR"}]}]}
EOF
}

# Read-only: get-bucket-lifecycle-configuration only; never puts or deletes anything.
cmd_lifecycle_check() {
  local live rc
  live=$(T=60 aws_ s3api get-bucket-lifecycle-configuration --bucket "$BUCKET" --output json 2>&1); rc=$?
  if [ $rc -ne 0 ]; then
    case "$live" in
      *NoSuchLifecycleConfiguration*) live='{"Rules":[]}';;
      *) echo "lifecycle-check $BUCKET: ERROR reading the live configuration (rc=$rc): $live" >&2; return 1;;
    esac
  fi
  LC_LIVE=$live LC_WANT=$(lifecycle_json) LC_BUCKET=$BUCKET python3 - <<'PY'
import json, os, sys
b = os.environ["LC_BUCKET"]
try:
    live = json.loads(os.environ["LC_LIVE"])
except ValueError as e:
    print(f"lifecycle-check {b}: ERROR live configuration is not JSON: {e}"); sys.exit(1)
want = json.loads(os.environ["LC_WANT"])

def rules(c):
    return sorted(c.get("Rules") or [], key=lambda r: json.dumps(r, sort_keys=True))

def prefix(r):
    f = r.get("Filter")
    if f is None:
        return r.get("Prefix", "")
    if "And" in f:
        return f["And"].get("Prefix", "")
    return f.get("Prefix", "")

problems = []
for r in live.get("Rules") or []:
    rid = r.get("ID", "?")
    if r.get("Status") != "Enabled":
        continue
    exp = r.get("Expiration") or {}
    if "Days" in exp or "Date" in exp:
        problems.append(f"rule {rid}: Expiration of current versions {json.dumps(exp, sort_keys=True)}")
    if exp.get("ExpiredObjectDeleteMarker"):
        problems.append(f"rule {rid}: ExpiredObjectDeleteMarker")
    if "NoncurrentVersionExpiration" in r:
        problems.append(f"rule {rid}: NoncurrentVersionExpiration on prefix {prefix(r)!r} (no version is ever expired)")
lr, wr = rules(live), rules(want)
if lr != wr:
    lid = {json.dumps(r, sort_keys=True) for r in lr}
    wid = {json.dumps(r, sort_keys=True) for r in wr}
    for r in wr:
        if json.dumps(r, sort_keys=True) not in lid:
            problems.append("missing in the bucket (ensure-bucket applies it): " + json.dumps(r, sort_keys=True))
    for r in lr:
        if json.dumps(r, sort_keys=True) not in wid:
            problems.append("in the bucket, not in ensure-bucket: " + json.dumps(r, sort_keys=True))
if problems:
    print(f"lifecycle-check {b}: differs")
    for p in problems:
        print("  " + p)
    sys.exit(1)
print(f"lifecycle-check {b}: OK ({len(lr)} rule(s) = ensure-bucket's; storage class only, no expiration of any version)")
PY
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
  lifecycle_json > "$tmp/lc.json"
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
  lifecycle-check) shift; cmd_lifecycle_check;;
  lag) shift; cmd_lag;;
  health) shift; cmd_health;;
  compare) shift; cmd_compare "$@";;
  parse-check) shift; cmd_parse_check "$@";;
  sources) sources | column -t -s'|';;
  *) sed -n '2,33p' "$0"; exit 2;;
esac
