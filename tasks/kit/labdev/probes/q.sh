#!/bin/bash
# box side: q.sh <queue file>: run each line "device hz mode case value [ENV=VAL]" in order (one process at a time)
while read -r L; do [ -z "$L" ] && continue; bash ~/jh/l13-labdev/run.sh $L; done < "$1"
