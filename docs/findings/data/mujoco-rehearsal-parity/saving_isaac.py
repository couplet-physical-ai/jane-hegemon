import json, statistics as st
from collections import defaultdict
from pathlib import Path
plan=json.load(open('plan.json'))
EXTRA=["v1:pose_far","v2:pose_far","v2:cart_parked_badly"]
D33=["nominal","v1:different_ball","v1:friction_low","v1:distractors_near","v1:nudge_boat","v2:stall_short","v2:stall_long","v2:missing_object"]
lane=defaultdict(list); wall=defaultdict(list)
tot_i=0; tot_x=0; tot_m=0
for r in plan['rehearsals']:
    if r['lineage']!=3: continue
    d=json.load(open(r['file']))
    for arm in ('new','old'):
        for x in d['rows'][arm]:
            if not x.get('valid') or x.get('cutoff'): continue
            c=x['scenario'].split('/')[1]
            lane[(x.get('backend'),c)].append(float(x.get('lane_s') or x.get('wall_s') or 0))
for (b,c),v in sorted(lane.items()):
    print(b,c,len(v),'median lane_s',round(st.median(v)),'p90',round(sorted(v)[int(.9*len(v))-1]), 'sum',round(sum(v)))
isa=sum(sum(v) for (b,c),v in lane.items() if b=='isaac')
ext=sum(sum(v) for (b,c),v in lane.items() if b=='isaac' and c in EXTRA)
print('isaac lane-s total',round(isa),'extra share',round(ext/isa,3))
# per full first pass: isaac cells median lane_s
