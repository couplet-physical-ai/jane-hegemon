import json, glob, statistics as st, sys
from collections import defaultdict
sys.path.insert(0, '/data/jane-hegemon/wt/mj-rehearse')
CAND = ["v1:pose_far", "v2:pose_far", "v2:cart_parked_badly"]
lane = defaultdict(list); ncell = defaultdict(lambda: defaultdict(int)); arms = defaultdict(int)
for f in glob.glob('/data/jane-hegemon/runs/lineage-3/rounds/*/arms/*.json'):
    name = f.split('/')[-1][:-5]
    kind = 'dev-off' if name.startswith('dev-off') else 'guard' if 'guard' in name else None
    if not kind: continue
    rows = json.load(open(f)); arms[kind] += 1
    for r in rows:
        c = r['scenario'].split('/')[1]
        if r.get('backend') == 'isaac' and r.get('valid'):
            lane[(kind, c)].append(float(r.get('lane_s') or r.get('wall_s') or 0))
        ncell[(kind, f)][c] += 1
print('arms', dict(arms))
for k in sorted(lane):
    if k[1] in CAND: v = lane[k]; print(k, len(v), 'median', round(st.median(v)), 'mean', round(st.mean(v)))
# lineage-4 exam: cells per dev-off / guard arm for the candidate conditions (stage.exam compiler)
from stage import exam as X
e = json.load(open('/data/jane-hegemon/wt/mj-rehearse/pack/exams/lineage-4.json'))
print([n for n in dir(X) if 'cell' in n.lower()][:20])
