#!/usr/bin/env bash
# jh-l13-nightcap: run l13recheck.py bounded (memory 8G, 1.5 CPU, nice 10), as scratch/jh-l11-recheck/freeze_recheck.sh did.
set -u
cd "$(dirname "$0")"
export GIT_TERMINAL_PROMPT=0 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
export JH_REPO=${JH_REPO:-/data/jane-hegemon/wt/jh-l13-nightcap}
PY=${JH_RECHECK_PY:-/home/operator/src/physical-ai-lab/.venv/bin/python}
exec systemd-run --user --scope -q -p MemoryMax=8G -p CPUQuota=150% nice -n 10 timeout 3000 "$PY" -B l13recheck.py "$@"
