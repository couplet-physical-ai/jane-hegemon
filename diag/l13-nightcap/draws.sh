#!/usr/bin/env bash
# jh-l13-nightcap: l13recheck.py on every Vault draw of an exam's first-time list (one held out per family with >= 2
# tasks; a 1-task family's task dev or held out), then --no-carry and the weak-by-start sensitivity.
#   draws.sh [EXAM]   (default: lineage-13.DRY-plan-only.json here). Task ids are read from the exam, never written here.
set -u; cd "$(dirname "$0")"
EXAM=${1:-lineage-13.DRY-plan-only.json}
mapfile -t DRAWS < <(timeout 60 python3 - "$EXAM" <<'EOF'
import itertools, json, sys
e = json.load(open(sys.argv[1]))
fam = {}
for t, s in sorted(((e.get('first_time') or {}).get('tasks') or {}).items()):
    fam.setdefault(int(s.get('family') or 0), []).append(t)
opts = []
for f, ts in sorted(fam.items()):
    if len(ts) >= 2:
        opts.append([(f, list(c)) for c in itertools.combinations(ts, len(ts) - 1)])
    else:
        opts.append([(f, []), (f, list(ts))])
for combo in itertools.product(*opts):
    print(json.dumps({str(f): v for f, v in combo}))
EOF
)
i=0
for d in "${DRAWS[@]}"; do
  i=$((i+1))
  timeout 3100 ./run.sh --exam "$EXAM" --tag "draw$i" --draw "$d" > "run-draw$i.log" 2>&1
  echo "draw$i exit $? $(grep -E 'row lean' run-draw$i.log | head -1 | cut -c1-60)" >> draws.log
done
timeout 3100 ./run.sh --exam "$EXAM" --tag nocarry --no-carry > run-nocarry.log 2>&1; echo "nocarry exit $?" >> draws.log
timeout 3100 ./run.sh --exam "$EXAM" --tag weakstart --weak-group start > run-weakstart.log 2>&1; echo "weakstart exit $?" >> draws.log
echo DONE >> draws.log
