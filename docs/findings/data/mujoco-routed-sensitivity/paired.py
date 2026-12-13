"""mj-sense: dev-off cells of each measured candidate paired with its generation's champion (same cell, seed, rep, night)."""
import json, random, math
from collections import defaultdict, Counter
from pathlib import Path
R = Path('/data/jane-hegemon/runs')
LIBS = json.load(open('/data/jane-hegemon/mjsense/libs.json'))
D33 = ["nominal", "v1:different_ball", "v1:distractors_near", "v1:friction_low", "v1:nudge_boat", "v2:missing_object", "v2:stall_long", "v2:stall_short"]
CHAMP = 'g0-jane-harness-seed'

def arm(L, cand, k, kind='dev-off'):
    f = R / f'lineage-{L}/rounds/{cand}/arms/{kind}{"" if k == 0 else f"-n{k}"}.json'
    return json.loads(f.read_text()) if f.exists() else None

def cond(s):
    p = s.split('/')
    return p[1] if p[0] == 'P4a' else p[0]

pairs = []   # dicts
for L in (2, 3):
    champ_sha = LIBS[f'L{L}/{CHAMP}']['shas']
    for rd in sorted((R / f'lineage-{L}/rounds').iterdir()):
        cand = rd.name
        if cand.endswith('.n1') or cand == CHAMP:
            continue
        info = LIBS.get(f'L{L}/{cand}')
        if not info or not info['shas']:
            continue
        for k in range(2):
            c = arm(L, cand, k)
            if c is None:
                continue
            for kc in range(2):   # champion night kc (primary: kc == k)
                ch = arm(L, CHAMP, kc)
                idx = {(r['scenario'], r['rep'], r['seed']): r for r in ch}
                for r in c:
                    h = idx.get((r['scenario'], r['rep'], r['seed']))
                    if not h or not (r.get('valid') and h.get('valid')):
                        continue
                    b = r.get('backend') or 'isaac'
                    assert b == (h.get('backend') or 'isaac'), (cand, r['scenario'])
                    pairs.append({'L': L, 'cand': cand, 'k': k, 'kc': kc, 'scen': r['scenario'], 'rep': r['rep'],
                                  'cond': cond(r['scenario']), 'backend': b, 'd33': cond(r['scenario']) in D33,
                                  'lib_diff': info['shas'][k] != champ_sha[kc], 'shipped': bool(info['shipped'][k]),
                                  'sc': int(bool(r['success'])), 'sh': int(bool(h['success']))})
json.dump(pairs, open('pairs.json', 'w'))
print(len(pairs), Counter((p['L'], p['backend'], p['lib_diff'], p['k'] == p['kc']) for p in pairs))
