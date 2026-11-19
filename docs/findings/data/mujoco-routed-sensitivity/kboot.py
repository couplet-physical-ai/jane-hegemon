"""K sensitivity under the core's statistic (scenario weighting, per-arm stratified bootstrap, 4000, one-sided 90 %).
For each measured candidate night arm vs the champion's same night: delta K, bootstrap SE, lower bound,
(a) as run; (b) 'blind' = the 8 D33 conditions' candidate rows replaced by the champion's (what a library-blind,
deterministic backend gives: identical rows) ; (c) Isaac-only K (D33 scenarios dropped)."""
import json, random, math, statistics as stt
from collections import defaultdict
from pathlib import Path
R = Path('/data/jane-hegemon/runs')
LIBS = json.load(open('libs.json'))
D33 = {"nominal", "v1:different_ball", "v1:distractors_near", "v1:friction_low", "v1:nudge_boat", "v2:missing_object", "v2:stall_long", "v2:stall_short"}
def cond(s):
    p = s.split('/'); return p[1] if p[0] == 'P4a' else p[0]
def load(L, c, k):
    f = R / f'lineage-{L}/rounds/{c}/arms/dev-off{"" if k == 0 else "-n%d" % k}.json'
    return json.loads(f.read_text()) if f.exists() else None
def by_scen(rows):
    d = defaultdict(list)
    for r in rows:
        if r['scenario'].startswith('P4a'):   # K = known P4a part
            d[r['scenario']].append(1.0 if (r.get('valid') and r.get('success')) else 0.0)
    return d
def boot(cs, hs, B=4000, seed=7):
    rng = random.Random(seed); sc = sorted(set(cs) & set(hs)); out = []
    for _ in range(B):
        t = 0.0
        for s in sc:
            a, b = cs[s], hs[s]
            t += sum(a[int(rng.random() * len(a))] for _ in a) / len(a) - sum(b[int(rng.random() * len(b))] for _ in b) / len(b)
        out.append(t / len(sc))
    out.sort()
    d = sum(stt.mean(cs[s]) - stt.mean(hs[s]) for s in sc) / len(sc)
    return {'delta': round(d, 4), 'se': round(stt.pstdev(out), 4), 'lower': round(out[int(0.10 * (B - 1))], 4), 'S': len(sc)}
res = []
for L in (2, 3):
    ch = 'g0-jane-harness-seed'; chs = LIBS[f'L{L}/{ch}']['shas']
    for c, info in LIBS.items():
        if not c.startswith(f'L{L}/') or c.endswith(ch) or not info['shas']: continue
        cand = c.split('/')[1]
        for k in range(2):
            cr, hr = load(L, cand, k), load(L, ch, k)
            if cr is None: continue
            # pair only valid-in-both cells (core: a cell valid in both arms)
            hi = {(r['scenario'], r['rep']): r for r in hr}
            cr2 = [r for r in cr if (r['scenario'], r['rep']) in hi and r.get('valid') and hi[(r['scenario'], r['rep'])].get('valid')]
            hr2 = [hi[(r['scenario'], r['rep'])] for r in cr2]
            cs, hs = by_scen(cr2), by_scen(hr2)
            blind = {s: (hs[s] if cond(s) in D33 else v) for s, v in cs.items()}
            iso_c = {s: v for s, v in cs.items() if cond(s) not in D33}; iso_h = {s: v for s, v in hs.items() if cond(s) not in D33}
            backend = sorted({r.get('backend', 'isaac') for r in cr2 if cond(r['scenario']) in D33})
            rec = {'L': L, 'cand': cand, 'k': k, 'lib_diff': info['shas'][k] != chs[k], 'd33_backend': backend,
                   'as_run': boot(cs, hs), 'blind': boot(blind, hs), 'isaac_only': boot(iso_c, iso_h)}
            if L == 2: rec['d33_only'] = boot({s: v for s, v in cs.items() if cond(s) in D33}, {s: v for s, v in hs.items() if cond(s) in D33})
            res.append(rec); print(json.dumps(rec))
json.dump(res, open('kboot.json', 'w'), indent=1)
