"""Reference (not a criterion): how often would the 23 full rehearsals keep their decision if the moved orders (H11)
were simply re-run on Isaac? Each (order, library) outcome flips done <-> not done with probability q per run
(q = 0.095: r1 against r1 on dev cells, docs/findings/2026-11-17-rehearsal-noise-floor.md; also 0.15: the subset/full
pairs of this study). Lineage 3: the moved orders are first passes; a flipped order that becomes discordant is decided
by the majority of 3 independent draws around the recorded outcome."""
import json, random, sys
sys.path.insert(0, '/data/jane-hegemon/mjpar')
from analyze import ROUTES, D33, key, cond
from pathlib import Path
res = json.load(open('results.json'))
plan = json.load(open('plan.json'))
files = {(r['lineage'], r['round'], r['n']): r['file'] for r in plan['rehearsals']}
sys.path.insert(0, '/data/jane-hegemon/wt/mj-rehearse')
from night import spool as S

def flip(s, q, rng):
    if s == 'not run' or rng.random() >= q:
        return s
    return 'not done' if s == 'done' else 'done'

out = {}
ROUTE = sys.argv[1] if len(sys.argv) > 1 else "H11"
for q in (0.095, 0.15):
    agree_tot, n_tot = 0.0, 0
    per, UP, DN = [], [], []
    for r in res['rehearsals']:
        if not r["full"] or (ROUTE == "H8" and r["lineage"] == 3):
            continue
        ln = r['lineage']
        d = json.loads(Path(files[(ln, r['round'], r['n'])]).read_text())
        wo = {key(c): f'WO-{i:04d}' for i, c in enumerate(d['cells'])}
        if ln == 3:
            sc = S.score_repeated(d['cells'], d['rows'], d['rows'].get('reruns') or [], wo, 2)
        else:
            sc = S.score(d['cells'], d['rows'], wo)
        moved = {key(c) for c in d['cells'] if cond(c['scenario']) in ROUTES[ROUTE] and not (ln == 3 and cond(c['scenario']) in D33)}
        bar = 2 if ln == 3 else 0
        rng = random.Random(7)
        same = up = dn = 0
        N = 2000
        for _ in range(N):
            w = l = 0
            for c, o in zip(d['cells'], sc['orders']):
                if key(c) in moved:
                    fn, fo = o.get('first_new', o['new']), o.get('first_old', o['old'])
                    nn, oo = flip(fn, q, rng), flip(fo, q, rng)
                    if ln == 3 and ((nn == 'done') != (oo == 'done')) and 'not run' not in (nn, oo):
                        nv = [nn, flip(fn, q, rng), flip(fn, q, rng)]; ov = [oo, flip(fo, q, rng), flip(fo, q, rng)]
                        nn = 'done' if sum(x == 'done' for x in nv) >= 2 else 'not done'
                        oo = 'done' if sum(x == 'done' for x in ov) >= 2 else 'not done'
                    w += nn == 'done' and oo in S.NOT_DONE
                    l += oo == 'done' and nn in S.NOT_DONE
                else:
                    w += o['win']; l += o['loss']
            clears = (w - l) >= bar
            same += clears == r['isaac']['clears_bar']; up += clears and not r['isaac']['clears_bar']; dn += (not clears) and r['isaac']['clears_bar']
        per.append(same / N); UP.append(up / N); DN.append(dn / N)
        agree_tot += same / N
        n_tot += 1
    out[str(q)] = {'expected_decision_agreement': round(agree_tot / n_tot, 4), 'n': n_tot,
                   'per_rehearsal': [round(x, 3) for x in per], 'expected_flips_to_ship': round(sum(UP), 2), 'expected_flips_to_keep': round(sum(DN), 2)}
    print(q, out[str(q)])
json.dump(out, open(f'noise_ref_{ROUTE}.json', 'w'), indent=1)
