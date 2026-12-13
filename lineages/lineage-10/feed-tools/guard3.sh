#!/bin/bash
# era2-feed guard on one box: cells $4 (a:b) of the 24, arm v1 and arm imx678, 1 lane each ($1 box, $2 port0, $5 tag)
set -u
cd /data/jane-hegemon/wt/era2-feed
BOXID=$1; P0=$2; L=$(( $3 / 2 )); CELLS=$4; TAG=$5; LIB=$6
TREE=$(timeout 120 python3 -c "
import sys; sys.path.insert(0,'.')
from stage import box as B
print((B.ready_info(B.own_box('$BOXID')) or {}).get('lab_commit'))")
echo "tree $TREE"
P=/data/jane-hegemon/scratch/era2-feed/bin/pnpfeed.py
timeout 600 python3 $P run G-v1-$TAG --feed v1 --tree $TREE --lanes $L --port0 $P0 --box $BOXID --cells $CELLS --lib $LIB
timeout 600 python3 $P run G-imx-$TAG --feed imx678 --tree $TREE --lanes $L --port0 $(( P0 + L )) --box $BOXID --cells $CELLS --lib $LIB
timeout 7000 python3 $P wait G-v1-$TAG &
timeout 7000 python3 $P wait G-imx-$TAG
wait
python3 $P table G-v1-$TAG G-imx-$TAG
