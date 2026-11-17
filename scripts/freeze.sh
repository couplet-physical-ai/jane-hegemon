#!/usr/bin/env bash
# Freeze lineage N before gen 0: draw + seal held-out (Vault), compute the exam digest, fill and register the
# ADOPTION-RULE, commit the digest + the rule copy, write the rule into the run dir. Idempotent up to the draw
# (a lineage is drawn once). Run from a clean, pushed main.
#
#   scripts/freeze.sh N
set -euo pipefail
N=${1:?lineage number}
REPO=$(cd "$(dirname "$0")/.." && pwd); cd "$REPO"
CORE_DIR=${HEGEMON_CORE_DIR:-$HOME/src/hegemon}
RUN=/data/jane-hegemon/runs/lineage-$N
export AWS_PROFILE=exowatt-sso AWS_PAGER="" GIT_TERMINAL_PROMPT=0
[ -z "$(git status --porcelain -- pack stage floor veil vault jane)" ] || { echo "refusing: uncommitted changes" >&2; exit 2; }
timeout 60 git fetch -q origin
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "refusing: HEAD is not origin/main" >&2; exit 2; }
[ -f "$RUN/final.json" ] && { echo "refusing: final already ran" >&2; exit 2; }
mkdir -p "$RUN"
# the exam file this lineage runs: pack/exams/lineage-N.json when it exists (D26), else pack/exam.json (lineage 1)
EXAM=pack/exams/lineage-$N.json; [ -f "$EXAM" ] || EXAM=pack/exam.json
export JH_EXAM="$REPO/$EXAM"

# 1. held-out: the dev scenario list, drawn fresh by the Vault (opaque tokens)
if [ ! -f "vault/digests/lineage-$N.json" ]; then
  scen=$(mktemp)
  timeout 30 python3 -c "
import json, os; e=json.load(open(os.environ['JH_EXAM']))
print('\n'.join(f\"{e['task']}/{c}/{p}\" for c in e['conditions'] for p in e['profiles']))" > "$scen"
  timeout 900 python3 -m vault draw --lineage "$N" --scenarios "$scen" --reps "$(python3 -c "import json, os;print(json.load(open(os.environ['JH_EXAM']))['reps'])")"
  rm -f "$scen"
fi
timeout 300 python3 -m vault verify --lineage "$N"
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
VD=$(python3 -c "import json;d=json.load(open('vault/digests/lineage-$N.json'));print(d.get('plaintext_sha256','')[:16]+'/'+d.get('ciphertext_sha256','')[:16])")
NT=$(python3 -c "import json;print(len(json.load(open('$TOK'))['tokens']))")
REPS=$(python3 -c "import json;print(json.load(open('$TOK'))['reps'])")

# 3. commit the digest files first so the rule can name the commit they are in
git add vault/digests/lineage-$N.json "$TOK" vault/digests/lineage-$N.log.jsonl "$EXAM" 2>/dev/null || true
git diff --cached --quiet || { git commit -qm "lineage $N: Vault digest ($NT held-out tokens x $REPS), exam $DIGEST"; push || { echo "push failed" >&2; exit 1; }; }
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
if ! timeout 30 python3 -c '
import hashlib, json, os, sys
n, run = sys.argv[1], os.path.realpath(sys.argv[2])
d = json.load(open(f"vault/digests/lineage-{n}.json"))
sha = hashlib.sha256(open(f"{run}/ADOPTION-RULE.md", "rb").read()).hexdigest()
sys.exit(0 if any(r.get("sha256") == sha and os.path.realpath(r.get("run", "")) == run
                  for r in d.get("rule_registrations") or []) else 1)' "$N" "$RUN"; then
  timeout 300 python3 -m vault register-rule --lineage "$N" --rule "$RUN/ADOPTION-RULE.md"
fi
mkdir -p lineages/lineage-$N
cp -p "$RUN/ADOPTION-RULE.md" lineages/lineage-$N/ADOPTION-RULE.md
sha256sum "$RUN/ADOPTION-RULE.md" | awk '{print $1}' > lineages/lineage-$N/ADOPTION-RULE.sha256
git add lineages/lineage-$N vault/digests/lineage-$N.json vault/digests/lineage-$N.log.jsonl
git diff --cached --quiet || {
  git commit -qm "lineage $N: ADOPTION-RULE pre-registered (exam $DIGEST, sha $(cut -c1-12 lineages/lineage-$N/ADOPTION-RULE.sha256))"
  push || { echo "push failed" >&2; exit 1; }
}
chmod 444 "$RUN/ADOPTION-RULE.md"
echo "lineage $N frozen: exam $DIGEST, vault $VD ($NT tokens x $REPS), rule $(sha256sum "$RUN/ADOPTION-RULE.md" | cut -c1-16)"
