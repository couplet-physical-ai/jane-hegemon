#!/bin/bash
# box side: launch.sh <queue> : detached, self-ending (timeout 7000 s), pid in ~/jh/l13-labdev/<queue>.pid
cd ~/jh/l13-labdev
setsid nohup timeout 7000 bash ~/jh/l13-labdev/q.sh ~/jh/l13-labdev/$1 > ~/jh/l13-labdev/$1.log 2>&1 < /dev/null &
echo $! > ~/jh/l13-labdev/$1.pid; echo "launched $1 pid $(cat ~/jh/l13-labdev/$1.pid)"
