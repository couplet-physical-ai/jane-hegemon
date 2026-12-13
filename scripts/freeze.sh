#!/usr/bin/env bash
# Freeze lineage N before gen 0: draw + seal held-out (Vault), compute the exam digest, fill and register the
# ADOPTION-RULE, commit the digest + the rule copy, write the rule into the run dir. Idempotent up to the draw
# (a lineage is drawn once). Run from a clean, pushed main.
#
#   scripts/freeze.sh N
set -euo pipefail
N=${1:?lineage number}
REPO=$(cd "$(dirname "$0")/.." && pwd); cd "$REPO"
SIB=$(dirname "$REPO")/hegemon; [ -f "$SIB/core/cli.ts" ] || SIB=$HOME/src/hegemon   # sibling workspace, else ~/src
CORE_DIR=${HEGEMON_CORE_DIR:-$SIB}
JH_ROOT=${JH_ROOT:-/data/jane-hegemon}
RUN=$JH_ROOT/runs/lineage-$N
export AWS_PROFILE=example-sso AWS_PAGER="" GIT_TERMINAL_PROMPT=0
[ -z "$(git status --porcelain -- pack stage floor veil vault jane tasks/diversity-ledger.json)" ] || { echo "refusing: uncommitted changes" >&2; exit 2; }
timeout 60 git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "refusing: HEAD is not origin/main" >&2; exit 2; }
[ -f "$RUN/final.json" ] && { echo "refusing: final already ran" >&2; exit 2; }
mkdir -p "$RUN"
# the exam file this lineage runs: pack/exams/lineage-N.json when it exists (D26), else pack/exam.json (lineage 1)
EXAM=pack/exams/lineage-$N.json; [ -f "$EXAM" ] || EXAM=pack/exam.json
export JH_EXAM="$REPO/$EXAM"
# R2-AS4-S2 (overseer, Dec 7): the static-only exam's sealed-completion switch is recorded in the freeze manifest
# (pack/freeze-manifest.lineage-N.json `sealed_completion` "on" | "off"); absent or malformed refuses, before any Vault call
timeout 60 python3 -m stage.sealedcomplete freeze-check "$N" "$JH_EXAM" || exit 2
# lineage 11 on (overseer, Nov 25): no first-time task (first_time.tasks, before the draw also the sealed ones, and
# first_time_carry) was held by an earlier lineage (stage/neverheld.py: exam-file history + run-dir names; a task
# scored at a sealed final is never first-time again). Refuses before the Vault draws; no-op below lineage 11.
if [ "$N" -ge 11 ]; then
  timeout 900 python3 -m stage.neverheld --exam "$JH_EXAM" --lineage "$N" --root "$JH_ROOT" \
    || { echo "refusing: a first-time task was held by an earlier lineage (stage/neverheld.py, above)" >&2; exit 2; }
fi
# D132 ruling 8 (lineage 12 on): no box package and no lane-bundle file names a sealed task (scripts/era2.py check-ready
# --sealed-lint-only, scripts/era2_check.py: the sealed ids in memory from every exam file's history, before the draw
# every first-time task of this exam; counts only, never an id). Refuses before the Vault draws.
if [ "$N" -ge 12 ]; then
  timeout 600 python3 scripts/era2.py check-ready --exam "$JH_EXAM" --lineage "$N" --sealed-lint-only \
    || { echo "refusing: a box package or lane-bundle file names a sealed task (D132 r8; counts above; the locations: rerun with --sealed-private FILE)" >&2; exit 2; }
fi
# jh-archive-gate (overseer, Nov 28): lineage N is frozen only once lineage N-1's archive is verified
# (`scripts/lineages.py archive-check N-1`: archive/verified/lineage-(N-1).json ok, newer than its ended.json and its
# lineage-(N-1)-end sync row, or a reason in $JH_ROOT/driver/ARCHIVE-WAIVED-lineage-(N-1)). The driver checks it itself
# before the freeze (boundary step 7a); this is the same check for a driver process started before the gate existed
# (it pulls this file at the boundary) and for a hand freeze. Lineage 12 on (lineage 11's end), only after N-1 ended.
if [ "$N" -ge 12 ] && [ -f "$JH_ROOT/runs/lineage-$((N - 1))/ended.json" ]; then
  JH_ROOT=$JH_ROOT timeout 120 python3 scripts/lineages.py archive-check "$((N - 1))" \
    || { echo "refusing: lineage $((N - 1))'s archive is not verified (above); the driver starts the verifier; override: a reason in $JH_ROOT/driver/ARCHIVE-WAIVED-lineage-$((N - 1))" >&2; exit 2; }
fi
# >>> rulings due (D132 ruling 7; D131 ruling 9; overseer Nov 25: a hard gate of lineage 12's freeze; jh-l12-rulingsdue)
# Lineage 12 on: every obligation of lineages/rulings-due.json due at N (a dated lineage <= N, or standing "every
# freeze" / "every boundary") has its proof (a bounded read-only command) or a dated sign-off committed in the register,
# and no due sentence of the decision log is left uncovered (scripts/rulings_due.py; prints no task id). Refuses before
# the Vault draws; the driver reads any non-zero exit as BLOCKED. No environment override: a ruling is met, signed or
# superseded by a commit to the register on main.
if [ "$N" -ge 12 ]; then
  JH_ROOT=$JH_ROOT timeout 900 python3 scripts/rulings_due.py --lineage "$N" --at freeze \
    || { echo "refusing: a ruling due at lineage $N has no proof or sign-off (scripts/rulings_due.py --lineage $N, above)" >&2; exit 2; }
fi
# <<< rulings due

# 0a. first-time split (D44; only when the exam has a `first_time` block): the Vault draws which validated first-time
#     tasks are held out (max(2, round(0.4 n)), n >= 4), seals their packages and cells, and writes the exam's dev TIDs,
#     R and the non-inferiority tolerances (stage/firsttime.py plan_power) before the seed check and the digest; the
#     held-out packages leave this checkout (git rm) and so every box bundle. Needs the core's rule.parts (hegemon #14).
#     D72: with `first_time.sealed_carry` (the driver's 3-task fallback) the Vault reads the previous lineage's carried
#     tasks from its sealed blob and holds them out first; that lineage's ft digest records the carry (committed below).
#     R2-AS1 rev 2: when `static_heldout_ref` is set, static & first-time held-out custody stays untouched in the
#     referenced lineage (0 redraws, 0 ACL changes, 0 custody transfer); verified read-only via stage.neverheld + vault verify.
FT=$(timeout 30 python3 -c "import json, os; print(1 if (json.load(open(os.environ['JH_EXAM'])).get('first_time') or {}).get('tasks') else 0)")
FT_SC=$(timeout 30 python3 -c "import json, os; print(((json.load(open(os.environ['JH_EXAM'])).get('first_time') or {}).get('sealed_carry') or {}).get('lineage') or '')")
STATIC_REF=$(timeout 30 python3 -c "import json, os; r = json.load(open(os.environ['JH_EXAM'])).get('static_heldout_ref') or {}; print(r.get('lineage') or '')")
DYN_HELD=$(timeout 30 python3 -c "import json, os; d = json.load(open(os.environ['JH_EXAM'])).get('dynamics') or {}; print(1 if d.get('tasks') and d.get('heldout_draw') else 0)")
GLOBAL_SC=$(timeout 30 python3 -c "import json, os; print(1 if json.load(open(os.environ['JH_EXAM'])).get('global_seed_check') else 0)")
# R2-AS1 rev 2 / R2-AS4 fail-closed freeze guard (Gate 7 Rev 3.1 Hold B): lineage >= 14 MUST set both
# `static_heldout_ref.lineage` (reusing L13's unopened static/FT custody without burning a new L14 static
# Vault ledger entry) AND `dynamics.heldout_draw: true` (3x16 sealed dynamics + strictHeldoutParts),
# checked BEFORE any Vault command runs!
if [ "$N" -ge 14 ]; then
  if [ -z "$STATIC_REF" ]; then
    echo "refusing: lineage $N >= 14 requires static_heldout_ref.lineage on $EXAM before any Vault call (R2-AS1 rev 2)" >&2; exit 2
  fi
  # R2-FA3-7-A2 fallback B: a static-only L14 exam (no dynamics key) passes only with the exact marker
  # "dynamics_dropped": "R2-FA3-7-A2 fallback B" (stage/l14static.py); a malformed marker or one beside a dynamics
  # block refuses. Without the marker the R2-AS4 rule stands.
  DYN_STATE=$(timeout 30 python3 -m stage.l14static "$JH_EXAM") \
    || { echo "refusing: lineage $N >= 14 dynamics marker on $EXAM (stage/l14static.py, above) before any Vault call" >&2; exit 2; }
  if [ "$DYN_HELD" != 1 ] && [ "$DYN_STATE" != static-only ]; then
    echo "refusing: lineage $N >= 14 requires dynamics.heldout_draw=true on $EXAM before any Vault call (R2-AS4)" >&2; exit 2
  fi
  if [ "$DYN_STATE" = static-only ]; then
    # K1 (R2-FA3-7-A2-B-DROPLIST): no dynamics token environment in this process (the freeze's own unit) or in the
    # user manager (what every later core unit inherits; lineage.sh adds no such variable), before any Vault call
    MGR_ENV=$(mktemp)
    if ! timeout 10 systemctl --user show-environment > "$MGR_ENV"; then
      rm -f "$MGR_ENV"; echo "refusing: lineage $N static-only: cannot read the user manager environment (K1)" >&2; exit 2
    fi
    if ! timeout 30 python3 -m stage.l14static --env-check --manager-env "$MGR_ENV"; then
      rm -f "$MGR_ENV"; echo "refusing: lineage $N static-only: dynamics token environment present (K1, above)" >&2; exit 2
    fi
    rm -f "$MGR_ENV"
    echo "lineage $N: static-only (R2-FA3-7-A2 fallback B): no sealed dynamics draw; sealed static final, dynamics not run"
  fi
fi
if [ "$FT" = 1 ]; then
  grep -q "export function partsGate" "$CORE_DIR/core/stats.ts" \
    || { echo "refusing: the exam has first_time but the hegemon core at $CORE_DIR has no rule.parts (pull it to d1fe296+)" >&2; exit 2; }
  if [ -n "$STATIC_REF" ]; then
    # R2-AS1 rev 2: static & first-time held-out remain unopened in referenced lineage's unchanged Vault custody.
    timeout 300 python3 -m vault ft-verify --lineage "$STATIC_REF"
  else
    if [ ! -f "vault/digests/lineage-$N.ft.json" ]; then
      FT_ALL=$(timeout 30 python3 -c "import json, os; print(' '.join(sorted(json.load(open(os.environ['JH_EXAM']))['first_time']['tasks'])))")
      timeout 900 python3 -m vault ft-draw --lineage "$N" --exam "$JH_EXAM" --tasks-dir tasks
      FT_DEV=$(timeout 30 python3 -c "import json, os; print(' '.join(json.load(open(os.environ['JH_EXAM']))['first_time']['dev']))")
      for t in $FT_ALL; do
        case " $FT_DEV " in *" $t "*) ;; *) git rm -rq --ignore-unmatch "tasks/$t"; rm -rf "tasks/$t" ;; esac
      done
    fi
    # D60: a held-out task's diversity-ledger entry lives only in the sealed supplement. With the packages gone, every
    # public entry without a package moves there (and a sealed entry whose package came back moves back); counts only.
    # Staged here so the move lands in the "Vault digest" commit below. The ledger is not a frozen path or an
    # instrument file (the digest does not read it); the move still happens before the digest is computed.
    timeout 120 python3 -m tasks.diversity reseal || { echo "refusing: diversity-ledger reseal failed" >&2; exit 2; }
    git add tasks/diversity-ledger.json
    timeout 300 python3 -m vault ft-verify --lineage "$N"
  fi
  timeout 30 python3 -c "
import json, os; b = json.load(open(os.environ['JH_EXAM']))['first_time']; p = b['plan']
print(f\"first-time plan, lineage $N: {len(b['dev'])} dev task(s), {b['split_draw']['heldout']} held-out (sealed); R {p['R']}; \"
      f\"SE_K {p['se_k']} SE_F {p['se_f']} tol_K {p['tol_k']} tol_F {p['tol_f']}; held-out tol_K {p['tol_k_heldout']} \"
      f\"tol_F {p['tol_f_heldout']}; first-time dev cells/library {p['ft_dev_cells_per_library']} = {p['cost_frac']} of known\"
      + (f\"; FALLBACK {p['fallback']}: {p['note']} (MDE80 F {p['mde80_f']})\" if p.get('fallback') else ''))"
fi

# 0. seed overlap (D40; only when the exam opts in with "seed_check": true, lineage 3+): this lineage's dev and guard
#    seeds were never used (earlier exams, train block, every run dir under $JH_ROOT, the repo's parity results;
#    stage/seedcheck.py writes $JH_ROOT/seeds/used.json) and never drawn by the Vault (ledger, counts only). Before the
#    draw and before the digest: an overlap fails the freeze (the driver: BLOCKED).
SEEDCHECK=$(timeout 30 python3 -c "import json, os; print(1 if json.load(open(os.environ['JH_EXAM'])).get('seed_check') else 0)")
SEEDS=$JH_ROOT/seeds
if [ "$GLOBAL_SC" = 1 ] && [ "$SEEDCHECK" != 1 ]; then
  echo "refusing: global_seed_check requires seed_check: true (R2-AS1 rev 2 fail-closed)" >&2; exit 3
fi
if [ "$SEEDCHECK" = 1 ]; then
  mkdir -p "$SEEDS"
  SC_EXTRA=(); [ "$GLOBAL_SC" = 1 ] && SC_EXTRA=(--global-inventory --require-seed-check)
  # one read per source plus the per-source cache of ended lineage dirs ($SEEDS/cache; fill it before the gap with
  # `python3 -m stage.seedcheck --warm-cache --max-mb-s 12`); it prints "N of M sources from the cache" and its elapsed
  # seconds, and refuses on its own (exit 3, "out of time") at 1740 s, before the 1800 s timeout. The driver bounds the
  # whole freeze at 2400 s (scripts/lineages.py freeze(): self.sh(cmd, 2400)): that is the real cap.
  timeout 1800 python3 -m stage.seedcheck --exam "$JH_EXAM" --lineage "$N" --root "$JH_ROOT" --used-out "$SEEDS/used.json" \
      --against-out "$SEEDS/against-lineage-$N.json" --new-out "$SEEDS/new-lineage-$N.json" --deadline-s 1740 "${SC_EXTRA[@]}" \
    || { echo "refusing: seed overlap or seed-check failure (stage/seedcheck.py); lineage $N is not frozen" >&2; exit 3; }
  timeout 300 python3 -m vault check-overlap --lineage "$N" --scope ledger --against "$SEEDS/new-lineage-$N.json" \
    || { echo "refusing: the Vault's seed ledger overlaps lineage $N's dev/guard seeds (or could not be read)" >&2; exit 3; }
fi

# 1. held-out: the dev scenario list, drawn fresh by the Vault (opaque tokens); with the seed check the draw also avoids
#    every seed used outside the Vault and this lineage's own dev/guard seeds.
#    R2-AS1 rev 2: when static_heldout_ref is set, verify the referenced lineage's static blob read-only without redrawing
#    or touching its digest/tokens/ACLs, and initialize lineage-N.ref.json for L14 rule registration & release tracking.
STATIC_LIN="${STATIC_REF:-$N}"
if [ -n "$STATIC_REF" ]; then
  timeout 300 python3 -m vault verify --lineage "$STATIC_REF"
  if [ ! -f "vault/digests/lineage-$N.ref.json" ]; then
    FT_FLAG=(); [ "$FT" != 1 ] && FT_FLAG=(--no-first-time)
    timeout 60 python3 -m vault ref-init --lineage "$N" --from-lineage "$STATIC_REF" "${FT_FLAG[@]}"
  fi
  TOK="vault/digests/lineage-$STATIC_REF.tokens.json"
else
  if [ ! -f "vault/digests/lineage-$N.json" ]; then
    scen=$(mktemp)
    timeout 30 python3 -c "
import json, os; e=json.load(open(os.environ['JH_EXAM']))
print('\n'.join(f\"{e['task']}/{c}/{p}\" for c in e['conditions'] for p in e['profiles']))" > "$scen"
    AVOID=(); [ "$SEEDCHECK" = 1 ] && AVOID=(--avoid "$SEEDS/against-lineage-$N.json")
    timeout 900 python3 -m vault draw --lineage "$N" --scenarios "$scen" --reps "$(python3 -c "import json, os;print(json.load(open(os.environ['JH_EXAM']))['reps'])")" "${AVOID[@]}"
    rm -f "$scen"
  fi
  timeout 300 python3 -m vault verify --lineage "$N"
  if [ "$SEEDCHECK" = 1 ]; then
    timeout 300 python3 -m vault check-overlap --lineage "$N" --against "$SEEDS/against-lineage-$N.json" \
      || { echo "refusing: lineage $N's held-out seeds overlap a used seed (Vault check-overlap)" >&2; exit 3; }
  fi
  TOK=vault/digests/lineage-$N.tokens.json
  python3 - "$N" <<'EOF'
import json, sys
import os
n = sys.argv[1]; p = os.environ['JH_EXAM']; e = json.load(open(p))
want = f"vault/digests/lineage-{n}.tokens.json"
if e.get('heldout_tokens_file') != want:
    e['heldout_tokens_file'] = want
    open(p, 'w').write(json.dumps(e, indent=1) + "\n")
EOF
fi

# 1b. R2-AS4: separately Vault-drawn sealed known-dynamics block (3 strata x 16 seeds = 48 cells), leaving static untouched
if [ "$DYN_HELD" = 1 ]; then
  if [ ! -f "vault/digests/lineage-$N.dyn.json" ]; then
    [ "$SEEDCHECK" = 1 ] || { echo "refusing: dyn-draw requires seed_check: true and --avoid inventory" >&2; exit 3; }
    DYN_REPS=$(timeout 30 python3 -c "import json, os; print(int((json.load(open(os.environ['JH_EXAM'])).get('dynamics') or {}).get('heldout_reps') or 16))")
    timeout 900 python3 -m vault dyn-draw --lineage "$N" --exam "$JH_EXAM" --reps "$DYN_REPS" --avoid "$SEEDS/against-lineage-$N.json"
  fi
  timeout 300 python3 -m vault dyn-verify --lineage "$N"
fi

# push HEAD to main; a racing pusher (another worker) is rebased under our freeze commit (vault/, lineages/, the exam)
push() {
  for _ in 1 2 3; do
    timeout 60 git push -q origin HEAD:main && return 0
    timeout 60 git pull -q --rebase origin main || { git rebase --abort 2>/dev/null; return 1; }
  done
  return 1
}
digest() { timeout 120 node "$CORE_DIR/core/cli.ts" domains --pack pack | sed -n 's/^pack jane: exam \([0-9a-f]*\) .*/\1/p'; }

# 2. exam digest (splits + reps + instrument files + frozen paths, including the lab tree)
DIGEST=$(digest)
[ -n "$DIGEST" ] || { echo "no exam digest" >&2; exit 1; }
VD=$(python3 -c "import json;d=json.load(open('vault/digests/lineage-$STATIC_LIN.json'));print(d.get('plaintext_sha256','')[:16]+'/'+d.get('ciphertext_sha256','')[:16])")
NT=$(python3 -c "import json;print(len(json.load(open('$TOK'))['tokens']))")
REPS=$(python3 -c "import json;print(json.load(open('$TOK'))['reps'])")

# 3. commit the digest files first so the rule can name the commit they are in
if [ -z "$STATIC_REF" ]; then
  git add vault/digests/lineage-$N.json "$TOK" vault/digests/lineage-$N.log.jsonl "$EXAM" 2>/dev/null || true
  [ "$FT" = 1 ] && { git add vault/digests/lineage-$N.ft.json vault/digests/lineage-$N.ft-tokens.json 2>/dev/null || true; }
  [ "$FT" = 1 ] && [ -n "$FT_SC" ] && { git add "vault/digests/lineage-$FT_SC.ft.json" 2>/dev/null || true; }
else
  git add "$EXAM" vault/digests/lineage-$N.ref.json vault/digests/lineage-$N.log.jsonl 2>/dev/null || true
fi
[ "$DYN_HELD" = 1 ] && { git add vault/digests/lineage-$N.dyn.json vault/digests/lineage-$N.dyn-tokens.json 2>/dev/null || true; }
git diff --cached --quiet || { git commit -qm "lineage $N: Vault digest ($NT held-out tokens x $REPS), exam $DIGEST"; push || { echo "push failed" >&2; exit 1; }; }
# D60 post-check: no public diversity-ledger entry without its package (= a held-out entry left public), also after a
# rebase over someone else's push
if [ "$FT" = 1 ]; then
  timeout 60 python3 -m tasks.diversity unsealed \
    || { echo "refusing: a public diversity-ledger entry has no package after the reseal (a held-out entry left public)" >&2; exit 2; }
fi
# a rebase over someone else's push may have changed a frozen file: the rule must name the digest of what runs
D2=$(digest); [ "$D2" = "$DIGEST" ] || { echo "refusing: the exam digest moved during the freeze ($DIGEST -> $D2); re-run" >&2; exit 1; }
COMMIT=$(git rev-parse --short HEAD); CORE_COMMIT=$(git -C "$CORE_DIR" rev-parse --short HEAD)

# 4. the rule, filled, into the run dir (written once: its mtime is the registration). Optional placeholders for a
#    template written before the boundary: {{SEED}} <- $JH_SEED_DESC, {{MAX_USD}} <- $JH_FREEZE_MAX_USD (set by
#    scripts/lineages.py); present but unset = an unfilled placeholder = refused.
if [ ! -f "$RUN/ADOPTION-RULE.md" ]; then
  TS=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  sed -e "s|{{REGISTERED_AT}}|$TS|" -e "s|{{EXAM_DIGEST}}|$DIGEST|" -e "s|{{VAULT_DIGEST}}|$VD|" \
      -e "s|{{HELDOUT_TOKENS}}|$NT|" -e "s|{{HELDOUT_REPS}}|$REPS|" -e "s|{{REPO_COMMIT}}|$COMMIT|" \
      -e "s|{{CORE_COMMIT}}|$CORE_COMMIT|" "pack/ADOPTION-RULE.lineage-$N.md" > "$RUN/ADOPTION-RULE.md.tmp"
  # D44: the "First-time tasks" section is active only when the exam has the block (filled from the exam's plan);
  # without it the section is dropped and the rule reads exactly as before
  timeout 30 python3 -m stage.ftrule "$JH_EXAM" "$RUN/ADOPTION-RULE.md.tmp"
  timeout 30 python3 -c '
import os, sys
p = sys.argv[1]; t = open(p).read()
for key, env in (("{{SEED}}", "JH_SEED_DESC"), ("{{MAX_USD}}", "JH_FREEZE_MAX_USD")):
    if os.environ.get(env):
        t = t.replace(key, os.environ[env])
open(p, "w").write(t)' "$RUN/ADOPTION-RULE.md.tmp"
  grep -q '{{' "$RUN/ADOPTION-RULE.md.tmp" && { echo "unfilled placeholder in the rule" >&2; rm -f "$RUN/ADOPTION-RULE.md.tmp"; exit 1; }
  mv "$RUN/ADOPTION-RULE.md.tmp" "$RUN/ADOPTION-RULE.md"
fi
# registered exactly once; a crash between writing and registering must not leave the rule unregistered
if [ -n "$STATIC_REF" ]; then
  if ! timeout 30 python3 -c '
import hashlib, json, os, sys
n, run = sys.argv[1], os.path.realpath(sys.argv[2])
d = json.load(open(f"vault/digests/lineage-{n}.ref.json"))
sha = hashlib.sha256(open(f"{run}/ADOPTION-RULE.md", "rb").read()).hexdigest()
sys.exit(0 if any(r.get("sha256") == sha and os.path.realpath(r.get("run", "")) == run
                  for r in d.get("rule_registrations") or []) else 1)' "$N" "$RUN"; then
    timeout 300 python3 -m vault ref-register-rule --lineage "$N" --rule "$RUN/ADOPTION-RULE.md"
  fi
  if [ "$DYN_HELD" = 1 ]; then
    if ! timeout 30 python3 -c '
import hashlib, json, os, sys
n, run = sys.argv[1], os.path.realpath(sys.argv[2])
d = json.load(open(f"vault/digests/lineage-{n}.dyn.json"))
sha = hashlib.sha256(open(f"{run}/ADOPTION-RULE.md", "rb").read()).hexdigest()
sys.exit(0 if any(r.get("sha256") == sha and os.path.realpath(r.get("run", "")) == run
                  for r in d.get("rule_registrations") or []) else 1)' "$N" "$RUN"; then
      timeout 300 python3 -m vault dyn-register-rule --lineage "$N" --rule "$RUN/ADOPTION-RULE.md"
    fi
  fi
else
  if ! timeout 30 python3 -c '
import hashlib, json, os, sys
n, run = sys.argv[1], os.path.realpath(sys.argv[2])
d = json.load(open(f"vault/digests/lineage-{n}.json"))
sha = hashlib.sha256(open(f"{run}/ADOPTION-RULE.md", "rb").read()).hexdigest()
sys.exit(0 if any(r.get("sha256") == sha and os.path.realpath(r.get("run", "")) == run
                  for r in d.get("rule_registrations") or []) else 1)' "$N" "$RUN"; then
    timeout 300 python3 -m vault register-rule --lineage "$N" --rule "$RUN/ADOPTION-RULE.md"
  fi
fi
mkdir -p lineages/lineage-$N
cp -p "$RUN/ADOPTION-RULE.md" lineages/lineage-$N/ADOPTION-RULE.md
sha256sum "$RUN/ADOPTION-RULE.md" | awk '{print $1}' > lineages/lineage-$N/ADOPTION-RULE.sha256
if [ -n "$STATIC_REF" ]; then
  git add lineages/lineage-$N vault/digests/lineage-$N.ref.json vault/digests/lineage-$N.log.jsonl 2>/dev/null || true
  [ "$DYN_HELD" = 1 ] && git add vault/digests/lineage-$N.dyn.json 2>/dev/null || true
else
  git add lineages/lineage-$N vault/digests/lineage-$N.json vault/digests/lineage-$N.log.jsonl
fi
git diff --cached --quiet || {
  git commit -qm "lineage $N: ADOPTION-RULE pre-registered (exam $DIGEST, sha $(cut -c1-12 lineages/lineage-$N/ADOPTION-RULE.sha256))"
  push || { echo "push failed" >&2; exit 1; }
}
chmod 444 "$RUN/ADOPTION-RULE.md"
echo "lineage $N frozen: exam $DIGEST, vault $VD ($NT tokens x $REPS), rule $(sha256sum "$RUN/ADOPTION-RULE.md" | cut -c1-16)$([ "$FT" = 1 ] && echo ", first-time $(python3 -c "import json;d=json.load(open('vault/digests/lineage-$N.ft.json'));print(f\"{d['dev_tasks']} dev + {d['heldout_tasks']} sealed tasks, R {d['reps']}\")")")"
