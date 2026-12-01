#!/bin/bash
# box side: serve_probe.sh <hz> <seconds> : lab server on the TL3P kit stage (480 | 960 authored), client samples, both bounded
HZ=$1; SECS=$2; PORT=$((8790 + HZ / 480)); O=~/jh/l13-labdev/out/serve_$HZ; mkdir -p $O; LABD=$HOME/jh/lab/83bd936
sed "s/physxScene:timeStepsPerSecond = 480/physxScene:timeStepsPerSecond = $HZ/" ~/jh/l13-labdev/TL3P_box.usda > $O/stage.usda
source ~/isaaclab3/env.sh >/dev/null 2>&1; cd $LABD
export PYTHONPATH=$LABD:$LABD/robots/vendor/openyam-bench:$LABD/robots:$HOME/jh/pydeps PYTHONDONTWRITEBYTECODE=1 LAB_ROOT=$LABD LAB_GPU=1
echo "$(date -u +%H:%M:%S) start serve $HZ port $PORT" >> $O/run.log
timeout 1500 nice -n 5 python -u learning/eval/serve_eval.py serve --backend isaac --port $PORT --stage $O/stage.usda --rosbridge-port 0 --no-teleop --device cuda:0 --mode paused > $O/server.log 2>&1 < /dev/null &
SP=$!
timeout 1200 python -u ~/jh/l13-labdev/serve_probe_client.py $PORT $SECS $O/rows.json > $O/client.out 2>&1 < /dev/null
echo "$(date -u +%H:%M:%S) client rc=$? ; stopping server pid $SP" >> $O/run.log
kill $SP 2>/dev/null; sleep 5; kill -9 $SP 2>/dev/null
echo "$(date -u +%H:%M:%S) done serve $HZ invalid_transform_lines=$(grep -c 'Invalid PhysX transform' $O/server.log)" >> $O/run.log
