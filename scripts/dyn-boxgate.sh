#!/usr/bin/env bash
# L13 B6 / B8: the dynamics gates on an Isaac box (research/L13/dynamics/r1-exam.md). Runs on the devbox; every remote
# command is bounded (timeout) and non-interactive (BatchMode, no prompts). Nothing here is a lane: plain detached
# processes in ~/jh-l13-dynexam on the box, the same way the carded xeng runs were made.
#
#   scripts/dyn-boxgate.sh ship   BOX SHA           clean tree of SHA (git archive: tasks/__init__.py tasks/kit tasks/T1350)
#                                                   + the lab tree 9ddb6bf -> BOX:~/jh-l13-dynexam/{src-SHA8,lab}
#   scripts/dyn-boxgate.sh preflight BOX            Isaac venv, GPU, free disk, CPUs, nothing of ours running
#   scripts/dyn-boxgate.sh run    BOX SHA TAG PLAN [CAP_S]   start one detached tasks.kit.dynbatch on PLAN (out/TAG)
#   scripts/dyn-boxgate.sh status BOX               per TAG: episodes done (result.json) / planned, live pids
#   scripts/dyn-boxgate.sh pull   BOX TAG           rsync out/TAG back to scratch/jh-l13-dynexam/box/<BOX>/<TAG>
#   scripts/dyn-boxgate.sh stop   BOX TAG           kill that run's process group (its own pid file only)
#
# BOX = ubuntu@<ip>; key: DYN_SSH_KEY (default ~/.ssh/isaac-orb-devbox).
set -euo pipefail
export GIT_TERMINAL_PROMPT=0
KEY=${DYN_SSH_KEY:-$HOME/.ssh/isaac-orb-devbox}
SSHO=(-o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes -o LogLevel=ERROR -i "$KEY")
RSH="ssh ${SSHO[*]}"
REPO=$(cd "$(dirname "$0")/.." && pwd)
LAB=/data/jane-hegemon/lab/9ddb6bf4319aee354da0c690ea3f01c32c8bfa92
SCR=${DYN_SCRATCH:-/data/jane-hegemon/scratch/jh-l13-dynexam}
D='~/jh-l13-dynexam'
cmd=${1:?usage: see the header}; BOX=${2:?BOX}
# BOX "local" (tests only: scripts/tests/test_dyn_boxgate.sh): the "box" is this machine's $HOME
rsh() { if [ "$BOX" = local ]; then timeout "${T:-120}" bash -c "$*"; else timeout "${T:-120}" ssh "${SSHO[@]}" "$BOX" "$@"; fi; }
rs() {   # rs TIMEOUT SRC DST, with "@:" standing for the box side
  local to=$1 src=$2 dst=$3
  if [ "$BOX" = local ]; then src=${src/#@:/$HOME/}; dst=${dst/#@:/$HOME/}; timeout "$to" rsync -a "${@:4}" "$src" "$dst";
  else src=${src/#@:/$BOX:}; dst=${dst/#@:/$BOX:}; timeout "$to" rsync -a "${@:4}" -e "$RSH" "$src" "$dst"; fi
}

case "$cmd" in
ship)
  SHA=${3:?SHA}; S8=${SHA:0:8}
  [ -f "${DYN_LAB_TREE:-$LAB}/.jh-snapshot.json" ] || { echo "lab tree $LAB missing: python3 -c 'from stage import box as B; B.build_lab(\"9ddb6bf4319aee354da0c690ea3f01c32c8bfa92\")'" >&2; exit 2; }
  SRC=$SCR/src-$S8
  if [ ! -d "$SRC" ]; then
    mkdir -p "$SRC.tmp"
    timeout 120 git -C "$REPO" archive "$SHA" tasks/__init__.py tasks/kit tasks/T1350 | tar -x -C "$SRC.tmp"
    mv "$SRC.tmp" "$SRC"
  fi
  rsh "mkdir -p $D/src-$S8 $D/lab $D/out $D/plans"
  rs 1800 "$SRC/" "@:jh-l13-dynexam/src-$S8/" --delete
  rs 3600 "${DYN_LAB_TREE:-$LAB}/" "@:jh-l13-dynexam/lab/" --delete
  rsh "sha256sum $D/src-$S8/tasks/T1350/ref/jldyn_rs.abi3.so; cat $D/lab/REVISION.json; echo; du -sh $D/lab $D/src-$S8"
  ;;
preflight)
  T=60 rsh 'set +e; test -f ~/isaaclab3/env.sh && echo isaac_env=ok || echo isaac_env=MISSING; nproc; free -g | head -2; df -h ~ | tail -1;
            nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv,noheader;
            for f in ~/jh-l13-dynexam/out/*.pid; do [ -f "$f" ] && { p=$(cat "$f"); kill -0 "$p" 2>/dev/null && echo "running $(basename "$f" .pid) pid $p"; }; done; true'
  ;;
run)
  SHA=${3:?SHA}; TAG=${4:?TAG}; PLAN=${5:?PLAN}; CAP=${6:-21600}; S8=${SHA:0:8}
  rs 120 "$PLAN" "@:jh-l13-dynexam/plans/$TAG.json"
  rsh "mkdir -p $D/out/$TAG; cd $D/lab || exit 7
       nohup setsid timeout -k 30 $CAP bash -c 'source ~/isaaclab3/env.sh >/dev/null 2>&1; cd ~/jh-l13-dynexam/lab;
         export PYTHONPATH=\$HOME/jh-l13-dynexam/lab:\$HOME/jh-l13-dynexam/lab/robots/vendor/openyam-bench:\$HOME/jh-l13-dynexam/lab/robots:\$HOME/jh-l13-dynexam/src-$S8
         export JH_DYN_LAB=\$HOME/jh-l13-dynexam/lab PYTHONDONTWRITEBYTECODE=1 OMNI_KIT_ACCEPT_EULA=YES GIT_TERMINAL_PROMPT=0
         exec nice -n 5 python -u -m tasks.kit.dynbatch --plan \$HOME/jh-l13-dynexam/plans/$TAG.json --out \$HOME/jh-l13-dynexam/out/$TAG --lanes 1 --port0 0' \
         > $D/out/$TAG.log 2>&1 < /dev/null & echo \$! > $D/out/$TAG.pid; echo started $TAG pid \$(cat $D/out/$TAG.pid)"
  ;;
status)
  T=60 rsh 'cd ~/jh-l13-dynexam/out 2>/dev/null || exit 0; for p in *.pid; do [ -f "$p" ] || continue; t=${p%.pid};
            n=$(find "$t" -name result.json 2>/dev/null | wc -l); m=$(python3 -c "import json;print(len(json.load(open(\"../plans/$t.json\"))[\"episodes\"]))" 2>/dev/null);
            kill -0 "$(cat "$p")" 2>/dev/null && s=running || s=ended; echo "$t $n/$m $s $(tail -n 1 "$t.log" 2>/dev/null | cut -c1-160)"; done'
  ;;
pull)
  TAG=${3:?TAG}; H=${BOX#*@}
  mkdir -p "$SCR/box/$H/$TAG"
  rs 1800 "@:jh-l13-dynexam/out/$TAG/" "$SCR/box/$H/$TAG/"
  rs 120 "@:jh-l13-dynexam/out/$TAG.log" "$SCR/box/$H/$TAG.log" || true
  echo "$SCR/box/$H/$TAG"
  ;;
stop)
  TAG=${3:?TAG}
  rsh "p=\$(cat $D/out/$TAG.pid 2>/dev/null); [[ \"\$p\" =~ ^[0-9]+\$ ]] && [ \"\$p\" -gt 1 ] && kill -- -\$p 2>/dev/null; echo stopped $TAG \$p"
  ;;
*) echo "unknown command $cmd" >&2; exit 2 ;;
esac
