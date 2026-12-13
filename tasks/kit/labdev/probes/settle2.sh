#!/bin/bash
HZ=$1; O=~/jh/l13-labdev/out/settle2_$HZ; mkdir -p $O; LABD=$HOME/jh/lab/83bd936
source ~/isaaclab3/env.sh >/dev/null 2>&1; cd $LABD
export PYTHONPATH=$LABD:$LABD/robots PYTHONDONTWRITEBYTECODE=1
echo "$(date -u +%H:%M:%S) start settle2 $HZ" >> $O/run.log
timeout 2400 nice -n 5 python -u assets/equipment/_lib/composed_settle.py ~/jh/l13-labdev/TL3P_box.usda --seconds 3 --stepping direct \
  --scene-override physxScene:timeStepsPerSecond=$HZ --cfgs ~/jh/l13-labdev/cfgs.json > $O/settle.out 2>&1 < /dev/null
echo "$(date -u +%H:%M:%S) done settle2 $HZ rc=$?" >> $O/run.log
