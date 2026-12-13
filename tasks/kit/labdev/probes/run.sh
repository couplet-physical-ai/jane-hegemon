#!/bin/bash
# box side: run.sh <device> <hz> <mode> <case> <value> [ENV=VAL ...] -> ~/jh/l13-labdev/out/<tag>/ (bounded; measurement only)
D=$1; HZ=$2; MODE=$3; CASE=$4; V=$5; shift 5
H=~/jh/l13-labdev; LABD=$HOME/jh/lab/83bd936
SFX=$(echo "$*" | tr -c "A-Za-z0-9.=\n" "_" | tr "=" "-"); TAG=${D}_${MODE}_${HZ}_${CASE}_${V}${SFX:+_$SFX}
O=$H/out/$TAG; mkdir -p $O
source ~/isaaclab3/env.sh >/dev/null 2>&1
cd $LABD
export PYTHONPATH=$LABD:$LABD/robots/vendor/openyam-bench:$LABD/robots:$HOME/jh/pydeps PYTHONDONTWRITEBYTECODE=1 LAB_ROOT=$LABD
echo "$(date -u +%H:%M:%S) start $TAG env [$*]" >> $O/run.log
T0=$(date +%s)
env "$@" timeout ${RIG_T:-1500} nice -n 5 python -u $H/probe_isaac.py $D --hz $HZ --mode $MODE --case $CASE --value $V --out $O --lab $LABD > $O/probe.out 2>&1 < /dev/null
echo "$(date -u +%H:%M:%S) done $TAG rc=$? wall $(( $(date +%s) - T0 ))s" >> $O/run.log
