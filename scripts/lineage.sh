#!/usr/bin/env bash
# Run a Hegemon <-> Jane lineage under systemd --user (never a shell: a lineage outlives sessions).
#
#   scripts/lineage.sh start N [--generations G] [--candidates K] [--max-usd D] [--bar B]   (resumable: same N resumes;
#                                      --max-usd only to resume a lineage started with one: D101, no budget)
#   scripts/lineage.sh status N        unit state, last log lines, state.json summary, spend
#   scripts/lineage.sh stop N REASON   writes RUN/STOP (the core stops before the next generation; a running round
#                                      finishes its current arm); `systemctl --user stop` only if you must
#   scripts/lineage.sh final N         the one held-out touch (needs RUN/ADOPTION-RULE.md, registered with the Vault)
#
# Run dir: /data/jane-hegemon/runs/lineage-N. Drafter: Opus 5.5 on Bedrock (profile example-sso), effort JH_DRAFT_EFFORT
# (default high: D51-size drafts at xhigh are content-filtered or run past Bedrock's ~15 min response window, Nov 18).
set -euo pipefail
cmd=${1:?start|status|stop|final}; N=${2:?lineage number}; shift 2 || true
REPO=$(cd "$(dirname "$0")/.." && pwd)
SIB=$(dirname "$REPO")/hegemon/core/cli.ts   # the sibling workspace (scripts/setup-workspace.sh), else ~/src/hegemon
[ -f "$SIB" ] || SIB=$HOME/src/hegemon/core/cli.ts
CORE=${HEGEMON_CORE:-$SIB}
RUN=/data/jane-hegemon/runs/lineage-$N
UNIT=jane-lineage-$N
GENS=8; K=3; USD=; BAR=0.95   # USD: no default since D101 (no budget): without --max-usd the core checks no spend
while [ $# -gt 0 ]; do
  case $1 in
    --generations) GENS=$2; shift 2 ;;
    --candidates) K=$2; shift 2 ;;
    --max-usd) USD=$2; shift 2 ;;
    --bar) BAR=$2; shift 2 ;;
    *) break ;;
  esac
done
# the exam file this lineage runs (D26): pack/exams/lineage-N.json when it exists, else pack/exam.json (lineage 1)
EXAM=$REPO/pack/exams/lineage-$N.json; [ -f "$EXAM" ] || EXAM=$REPO/pack/exam.json
# the unit's PATH always carries the tools the round needs (phi for Jane's night, uv/cargo, node), whatever started it
# (a restart from a bare systemd unit once ran nights without phi on PATH, Nov 18)
PATH="$HOME/.pi/agent/bin:$HOME/.local/bin:$HOME/.cargo/bin:/usr/local/bin:$PATH"
# the lineage's slice: the devbox no-starve caps (4 cores / 8 GB) hold for the unit AND every night scope together
SLICE="jh-lineage-$N.slice"
ENVS=(--setenv=JH_EXAM="$EXAM" --setenv=AWS_PROFILE=example-sso --setenv=AWS_REGION=us-east-1 --setenv=AWS_PAGER= --setenv=GIT_TERMINAL_PROMPT=0
      --setenv=PATH="$PATH" --setenv=HOME="$HOME" --setenv=JH_PYTHON="${JH_PYTHON:-python3}"
      # the box bundle (floor/ veil/ jane/) is the commit this lineage runs from, never a moving origin/main: other
      # workers' commits must not reach a running lineage's boxes (stage/box.py want_src / sync_src, mjlanes)
      --setenv=JH_SRC_REF="${JH_SRC_REF:-$(git -C "$REPO" rev-parse HEAD)}"
      # each night's own memory slice (Nov 18, overseer; night/sandbox.py memory_scope): every sandbox launch is a
      # transient scope with this MemoryMax inside the lineage's slice, so a night can only ever kill itself
      --setenv=JH_NIGHT_SLICE="$SLICE" --setenv=JH_NIGHT_MEMORY_MAX="${JH_NIGHT_MEMORY_MAX:-3G}")
# D101: --max-usd only for a restart of a lineage that ran with one (lineage 8); a new lineage passes none
USDARGS=()
if [ -n "$USD" ]; then ENVS+=(--setenv=JH_MAX_USD="$USD"); USDARGS=(--max-usd "$USD"); fi
# the lab commit the boxes run is THIS lineage's exam's `lab_commit` (Nov 19 apparatus fix: stage/exam.py, frozen, reads
# lab_commit from pack/exam.json = lineage 1's cb81121, so lineage 4's boxes ran cb81121 although its exam pins cce64b7;
# lab_commit() honours JH_LAB_COMMIT first). Lineages 1-3 pin cb81121: unchanged for them.
LAB_COMMIT=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("lab_commit") or "")' "$EXAM")
if [ -n "$LAB_COMMIT" ]; then ENVS+=(--setenv=JH_LAB_COMMIT="$LAB_COMMIT"); fi
# generation timing (the operator, Nov 18; docs/concepts/observability.md "Generation timing"): lineage 4+ write the additive
# timing events (stage-started/-finished, lane-launched, lanes-waiting, rehearsal-started, draft-started/-finished,
# process-started). An env flag, never an exam key: lineages 1-3 keep their exam digests and their events byte for byte.
if [ "$N" -ge 4 ]; then ENVS+=(--setenv=JH_TIMING_EVENTS="${JH_TIMING_EVENTS:-1}"); fi
# D63 speed levers (measurement-neutral: they move when arms and nights start, never which cells, seeds, libraries or
# rules; docs/decisions D63): lineage 4+ only, one env flag each (export one =0 before a start to turn it off). Never an
# exam key: lineages 1-3 keep their digests and their rounds byte for byte.
# D64 (JH_DEV_SPECULATE): one speculative dev pair per candidate on library_in during the nights, lowest lane priority.
if [ "$N" -ge 4 ]; then
  for f in JH_DEV_PER_NIGHT JH_GUARD_WITH_DEV JH_NIGHT_SLOTS JH_REHEARSAL_FIRST JH_TAIL_PACK JH_TAIL_DUP JH_DEV_SPECULATE; do
    ENVS+=(--setenv="$f=${!f:-1}")
  done
fi
# D83 (lineage 6+): F_ref's reporting arm. stage/round.py, right after gen 0's round, spawns stage/refarm.py (detached,
# lowest lane priority, at most JH_REFERENCE_ARM_LANES lanes) on the first-time dev cells with this frozen reference
# (L2 off); the result goes to /data/jane-hegemon/reference/results/lineage-N.json, which only the driver reads (F_ref
# next to F). Never an exam key; lineages 1-5 unchanged. Export JH_REFERENCE_ARM= (empty) before a start to turn it off.
if [ "$N" -ge 6 ]; then
  ENVS+=(--setenv=JH_REFERENCE_ARM="${JH_REFERENCE_ARM-/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5}")
  ENVS+=(--setenv=JH_REFERENCE_ARM_LANES="${JH_REFERENCE_ARM_LANES:-16}")
fi
# a lineage the lineage driver seeded from the previous one (D35: scripts/lineages.py writes RUN/seed-library): every
# round's base library. Absent (lineages 1 and 2): stage/round.py's default, r1 from the frozen lab tree.
if [ -d "$RUN/seed-library" ]; then
  ENVS+=(--setenv=JH_BASE_LIBRARY="$RUN/seed-library")
  SEED_LABEL=$(timeout 10 python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("label",""))' "$RUN/seed-library.json" 2>/dev/null || true)
  [ -n "$SEED_LABEL" ] && ENVS+=(--setenv=JH_SEED_LABEL="$SEED_LABEL")
fi
# a seed harness (D56: the driver writes RUN/seed-harness = jane/ on main + an operator override's harness patch, e.g.
# lineage 4's Rust crystallizer skill): the core's gen-0 seed reads the harness files from there instead of jane/
# (pack/pack.ts, the student domains' root). Absent (lineages 1-3): jane/ as before.
if [ -d "$RUN/seed-harness" ]; then
  ENVS+=(--setenv=JH_SEED_HARNESS="$RUN/seed-harness")
fi
# remote nights (docs/operations/remote-nights.md): export JH_NIGHT_REMOTE=1 before a start (a restart at a generation
# boundary) and Jane's sandbox + the code gate run on a night box of campaign JH_NIGHT_CAMPAIGN (default jh-night); the
# devbox night cap (2) then does not apply. Unset (the default): nothing here changes.
if [ "${JH_NIGHT_REMOTE:-}" = "1" ]; then
  ENVS+=(--setenv=JH_NIGHT_REMOTE=1 --setenv=JH_NIGHT_CAMPAIGN="${JH_NIGHT_CAMPAIGN:-jh-night}")
fi
case $cmd in
  start)
    mkdir -p "$RUN"
    [ -f "$RUN/ADOPTION-RULE.md" ] || { echo "refusing: $RUN/ADOPTION-RULE.md must be pre-registered before gen 0" >&2; exit 2; }
    # devbox no-starve rule (the operator): a lineage uses at most 4 cores / 8 GB of the devbox. The orchestrator and Jane's
    # sandboxed nights share the slice's caps; each night runs in its own scope (3 GB, Nov 20: a Rust night OOMed at
    # 1.75 GB) inside it, and at most 2 nights run at once (stage/round.py DEVBOX_NIGHTS_MAX; the rest queue).
    # MemoryHigh=4608M (overseer, Nov 30): the orchestrator's soft ceiling inside the 8 GB slice. Above it the kernel
    # reclaims its page cache (132 lanes' traffic filled ~6 GB of it), so a night's own 3 GB scope always fits: lineage 12
    # gen 0 night 0 was OOM-killed at 05:21:15Z by the slice cap, under its own. Also a dash-prefix drop-in for every
    # lineage unit: ~/.config/systemd/user/jane-lineage-.service.d/50-memoryhigh.conf.
    # OOMPolicy=continue: a process the kernel kills for memory fails that process only; systemd's default (stop)
    # ended the whole lineage on it (Nov 18 18:59Z)
    timeout 30 systemctl --user set-property "$SLICE" CPUQuota=400% MemoryMax=8G
    timeout 30 systemd-run --user --unit="$UNIT" --collect --slice="$SLICE" --working-directory="$REPO" "${ENVS[@]}" \
      -p CPUQuota=400% -p MemoryMax=8G -p MemoryHigh=4608M -p OOMPolicy=continue \
      --property=StandardOutput=append:"$RUN/lineage.log" --property=StandardError=append:"$RUN/lineage.log" \
      node "$CORE" run --pack "$REPO/pack" --domain harness --out "$RUN" --generations "$GENS" --candidates "$K" \
        --drafter bedrock --effort "${JH_DRAFT_EFFORT:-high}" "${USDARGS[@]}" --bar "$BAR"
    echo "started $UNIT -> $RUN (log $RUN/lineage.log)" ;;
  status)
    timeout 10 systemctl --user --no-pager status "$UNIT" 2>/dev/null | head -5 || true
    tail -n 15 "$RUN/lineage.log" 2>/dev/null || true
    [ -f "$RUN/state.json" ] && timeout 10 python3 -c "import json;s=json.load(open('$RUN/state.json'));print('gen',s['gen'],'champion',s['champion']['id'],'promotions',len(s['promotions']),'streak',s['streak'],'exam',s['examDigest'])"
    timeout 30 node "$CORE" spend --out "$RUN" 2>/dev/null | head -12 || true ;;
  stop)
    echo "${1:-stopped by Hegemon}" > "$RUN/STOP"; echo "wrote $RUN/STOP" ;;
  final)
    timeout 30 systemctl --user set-property "$SLICE" CPUQuota=400% MemoryMax=8G
    timeout 30 systemd-run --user --unit="$UNIT-final" --collect --slice="$SLICE" --working-directory="$REPO" "${ENVS[@]}" \
      -p CPUQuota=400% -p MemoryMax=8G -p MemoryHigh=4608M -p OOMPolicy=continue \
      --property=StandardOutput=append:"$RUN/final.log" --property=StandardError=append:"$RUN/final.log" \
      node "$CORE" final --pack "$REPO/pack" --domain harness --out "$RUN"
    echo "final started ($RUN/final.log)" ;;
  *) sed -n 2,12p "$0"; exit 2 ;;
esac
