"""Would-defer (D43) on MuJoCo vs Isaac, same (library, cell), lineage-3 specs (floor.escalation counts on both)."""
import json, glob
from collections import defaultdict
from pathlib import Path
plan = json.load(open('plan.json'))
isaac = {}
for j in plan['jobs']:
    if j['lineage'] != 3: continue
    for ck, p in j['cells'].items():
        r = Path(p).parent / 'result.json'
        if r.exists():
            isaac[(j['sha8'], ck)] = json.loads(r.read_text())
tot = defaultdict(lambda: [0, 0, 0, 0])   # backend,kind -> asked, unsure, cells, none
pairs = []
for f in glob.glob('run/L3/*/r0/*/result.json'):
    sha, ck = f.split('/')[2], f.split('/')[4]
    m = json.load(open(f)); i = isaac.get((sha, ck))
    if not i or not m.get('valid') or not i.get('valid'): continue
    km = m['hook_results']['crystal'].get('l1_kinds') or {}
    ki = i['hook_results']['crystal'].get('l1_kinds') or {}
    for b, k in (('mujoco', km), ('isaac', ki)):
        for kind, (a, u) in k.items():
            t = tot[(b, kind)]; t[0] += a; t[1] += u; t[2] += 1
        t = tot[(b, 'none')]; t[0] += ({'mujoco': m, 'isaac': i}[b]['hook_results']['crystal'].get('l1_none') or 0); t[2] += 1
    du = lambda k: (k.get('decide') or [0, 0])[1]
    pairs.append((sum(v[1] for kk, v in ki.items() if kk in ('monitor', 'decide')), sum(v[1] for kk, v in km.items() if kk in ('monitor', 'decide')), du(ki), du(km)))
for k, v in sorted(tot.items()):
    print(k, 'asked', v[0], 'unsure', v[1], 'cells', v[2], 'per cell asked %.1f unsure %.1f' % (v[0] / v[2], v[1] / v[2]) if v[2] else '')
n = len(pairs)
print('pairs', n, 'monitor+decide unsure per shift: isaac %.2f mujoco %.2f' % (sum(p[0] for p in pairs) / n, sum(p[1] for p in pairs) / n),
      '| decide unsure per shift: isaac %.3f mujoco %.3f, equal in %d/%d' % (sum(p[2] for p in pairs) / n, sum(p[3] for p in pairs) / n, sum(p[2] == p[3] for p in pairs), n))
json.dump({k[0] + ':' + k[1]: v for k, v in tot.items()} | {'pairs': n}, open('defer_check.json', 'w'), indent=1)
