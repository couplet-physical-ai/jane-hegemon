#!/bin/bash
# box side: settle.sh <hz> : the lab's composed_settle on the kit episode stage (setting + L12 PhysicsScene + OpenYAM cell)
HZ=$1; O=~/jh/l13-labdev/out/settle_$HZ; mkdir -p $O; LABD=$HOME/jh/lab/83bd936
source ~/isaaclab3/env.sh >/dev/null 2>&1; cd $LABD
export PYTHONPATH=$LABD:$LABD/robots PYTHONDONTWRITEBYTECODE=1
echo "$(date -u +%H:%M:%S) start settle $HZ" >> $O/run.log
timeout 1500 nice -n 5 python -u assets/equipment/_lib/composed_settle.py ~/jh/l13-labdev/TL3P_box.usda --seconds 5 --stepping direct \
  --scene-override physxScene:timeStepsPerSecond=$HZ > $O/settle.out 2>&1 < /dev/null
echo "$(date -u +%H:%M:%S) done settle $HZ rc=$?" >> $O/run.log
