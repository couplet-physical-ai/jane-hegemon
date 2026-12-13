"""Reference (not a criterion): Isaac against Isaac where the same (library, cell) ran twice on Isaac, unselected:
the same library rehearsed twice in one night (a subset pass and the full pass; the baseline row is the cached one in
both, so only the new library's row varies). Also the lineage-3 repeats (selected: orders that were discordant)."""
import json, sys
from collections import defaultdict, Counter
from pathlib import Path
sys.path.insert(0, '/data/jane-hegemon/wt/mj-rehearse')
from night import spool as S
sys.path.insert(0, '/data/jane-hegemon/mjpar')
from analyze import kappa, label, key, cond, ROUTES, D33

RUNS = Path('/data/jane-hegemon/runs')
by = defaultdict(list)   # (lineage, round, sha) -> [rehearsal file]
for ln in (2, 3):
    for rd in sorted((RUNS / f'lineage-{ln}' / 'rounds').iterdir()):
        nj = rd / 'night' / 'night.json'
        if not nj.exists():
            continue
        for r in json.loads(nj.read_text()).get('rehearsals') or []:
            if r.get('status') in ('ok', 'cutoff') and r.get('sha'):
                f = rd / 'night' / 'rehearsals' / f"rehearsal-{r['n']}.json"
                if f.exists():
                    by[(ln, rd.name, r['sha'][:8])].append(f)
succ, kp = [], []
for (ln, rnd, sha), fs in by.items():
    if len(fs) < 2:
        continue
    ds = [json.loads(f.read_text()) for f in fs]
    for i in range(len(ds)):
        for j in range(i + 1, len(ds)):
            a, b = ds[i], ds[j]
            ia = {key(x): x for x in a['rows']['new']}; ib = {key(x): x for x in b['rows']['new']}
            oa = {key(x): x for x in a['rows']['old']}; ob = {key(x): x for x in b['rows']['old']}
            common = [c for c in a['cells'] if key(c) in {key(y) for y in b['cells']}]
            wo = {key(c): f'WO-{n:04d}' for n, c in enumerate(common)}
            sa = S.score(common, a['rows'], wo); sb = S.score(common, b['rows'], wo)
            for c, x, y in zip(common, sa['orders'], sb['orders']):
                k = key(c)
                ra, rb = ia.get(k), ib.get(k)
                if ra and rb and ra.get('valid') and rb.get('valid') and ra.get('backend', 'isaac') == 'isaac' == rb.get('backend', 'isaac') \
                        and not ra.get('cutoff') and not rb.get('cutoff'):
                    succ.append((ra['success'], rb['success'], S._done(ra), S._done(rb), cond(k[0]), ln))
                if 'not run' not in (x['new'], x['old'], y['new'], y['old']):
                    same_old = oa.get(k, {}).get('wall_s') == ob.get(k, {}).get('wall_s')
                    kp.append((label(x), label(y), cond(k[0]), ln, same_old))
n = len(succ)
print('Isaac vs Isaac, new-library rows of the same library and cell, two passes in one night:', n, 'pairs')
print('  success agree', round(sum(a == b for a, b, *_ in succ) / n, 4), ' done agree', round(sum(c == d for _, _, c, d, *_ in succ) / n, 4))
for nm, conds in (('H11 conds', ROUTES['H11']),):
    s2 = [x for x in succ if x[4] in conds]
    print(f'  {nm}: n {len(s2)} success agree', round(sum(a == b for a, b, *_ in s2) / len(s2), 4) if s2 else None)
print('W/L/T labels on the common orders:', len(kp), 'kappa', round(kappa([(a, b) for a, b, *_ in kp]), 4),
      'agree', round(sum(a == b for a, b, *_ in kp) / len(kp), 4), Counter((a, b) for a, b, *_ in kp))
print('  of which the old row was the same cached run in both:', sum(x[4] for x in kp))
k11 = [x for x in kp if x[2] in ROUTES['H11']]
print('  H11 conds: n', len(k11), 'kappa', round(kappa([(a, b) for a, b, *_ in k11]), 4) if k11 else None)
json.dump({'succ_pairs': n, 'succ_agree': sum(a == b for a, b, *_ in succ) / n, 'done_agree': sum(c == d for _, _, c, d, *_ in succ) / n,
           'kappa_n': len(kp), 'kappa': kappa([(a, b) for a, b, *_ in kp]), 'kappa_h11_n': len(k11),
           'kappa_h11': kappa([(a, b) for a, b, *_ in k11]) if k11 else None},
          open('/data/jane-hegemon/mjpar/isaac_ref.json', 'w'), indent=1)
