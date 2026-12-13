import json, statistics as st
from pathlib import Path
from collections import defaultdict
R = Path('/data/jane-hegemon/runs')
D33 = {"nominal", "v1:different_ball", "v1:distractors_near", "v1:friction_low", "v1:nudge_boat", "v2:missing_object", "v2:stall_long", "v2:stall_short"}
def cond(s):
    p = s.split('/'); return p[1] if p[0] == 'P4a' else p[0]
acc = defaultdict(list)
for L in (2, 3):
    for f in (R / f'lineage-{L}/rounds').glob('*/arms/*.json'):
        if f.name.endswith('.cells.json') or 'discarded' in f.name: continue
        st_ = f.stem
        kind = 'rehearse' if st_.startswith('rehearse') else 'dev-off' if st_.startswith('dev-off') else 'dev-on' if st_.startswith('dev-on') else 'guard' if 'guard' in st_ else 'day' if st_.startswith('day') else None
        if not kind: continue
        try: rows = json.loads(f.read_text())
        except Exception: continue
        for r in rows:
            if not isinstance(r, dict) or not r.get('lane_s') or r.get('cutoff'): continue
            c = cond(r['scenario']); grp = 'D33' if c in D33 else ('F' if not r['scenario'].startswith('P4a') else 'other')
            acc[(L, kind, r.get('backend') or 'isaac', grp)].append(r['lane_s'] / 60)
out = {}
for k, v in sorted(acc.items()):
    out['|'.join(map(str, k))] = {'n': len(v), 'mean': round(st.mean(v), 2), 'median': round(st.median(v), 2)}
    print(k, len(v), 'mean %.2f median %.2f' % (st.mean(v), st.median(v)))
json.dump(out, open('lanetime.json', 'w'), indent=1)
