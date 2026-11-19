"""Phase 2: the lineage-3 MuJoCo repeats a D34 night would run (orders discordant in the hybrid first pass, moved to
MuJoCo), for H11 and H14 (union), reps 1 and 2 of the rehearsed library (the base library's r1/r2 ran in phase 1)."""
import json
from collections import defaultdict
res = json.load(open('results.json'))
plan = json.load(open('plan.json'))
want = defaultdict(set)
for r in res['rehearsals']:
    if r['lineage'] != 3:
        continue
    for route in ('H11', 'H14'):
        for scen, seed in (r.get(route) or {}).get('need_reruns') or []:
            c = scen.split('/')
            ck = f"P4a-{c[1].replace(':', '_')}-{c[2]}-s{seed}"
            want[r['sha8']].add(ck)
out = []
for sha, cks in sorted(want.items()):
    for rep in (1, 2):
        out.append({"lineage": 3, "sha8": sha, "rep": rep, "cells": sorted(cks)})
json.dump(out, open('reruns.json', 'w'), indent=1)
print(len(out), 'jobs', sum(len(x['cells']) for x in out), 'cells')
