import json, random, math
from collections import defaultdict, Counter
P = [p for p in json.load(open('pairs.json')) if p['k'] == p['kc']]
D33 = ["nominal", "v1:different_ball", "v1:distractors_near", "v1:friction_low", "v1:nudge_boat", "v2:missing_object", "v2:stall_long", "v2:stall_short"]
rng = random.Random(7)

def wilson(x, n, z=1.96):
    if n == 0: return (None, None)
    p = x / n; d = 1 + z*z/n; c = p + z*z/(2*n); h = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    return (round((c-h)/d, 4), round((c+h)/d, 4))

def summ(ps):
    n = len(ps); disc = sum(p['sc'] != p['sh'] for p in ps); d = sum(p['sc'] - p['sh'] for p in ps)
    w = sum(p['sc'] > p['sh'] for p in ps); l = sum(p['sc'] < p['sh'] for p in ps)
    return {'n': n, 'disc': disc, 'rate': round(disc/n, 4) if n else None, 'ci': wilson(disc, n), 'W': w, 'L': l,
            'mean_d': round(d/n, 4) if n else None, 'champ_succ': round(sum(p['sh'] for p in ps)/n, 3) if n else None}

def boot_diff(a, b, f, B=4000):
    """cluster bootstrap over (arm, scenario) clusters within each group; f(list)->stat; returns 95% CI of f(a)-f(b)."""
    ca, cb = defaultdict(list), defaultdict(list)
    for p in a: ca[(p['L'], p['cand'], p['k'], p['scen'])].append(p)
    for p in b: cb[(p['L'], p['cand'], p['k'], p['scen'])].append(p)
    ka, kb = list(ca), list(cb); out = []
    for _ in range(B):
        sa = [x for k in (rng.choice(ka) for _ in ka) for x in ca[k]]
        sb = [x for k in (rng.choice(kb) for _ in kb) for x in cb[k]]
        out.append(f(sa) - f(sb))
    out.sort(); return (round(out[int(.025*B)], 4), round(out[int(.975*B)], 4))

disc = lambda ps: sum(p['sc'] != p['sh'] for p in ps)/len(ps)
md = lambda ps: sum(p['sc'] - p['sh'] for p in ps)/len(ps)
res = {}
def grp(**kw):
    return [p for p in P if all((p[k] == v) if not callable(v) else v(p[k]) for k, v in kw.items())]
print('== by backend x lib_diff (primary pairing: candidate night k vs champion night k)')
for L in (2, 3, None):
    for b in ('isaac', 'mujoco'):
        for ld in (False, True):
            for sub in ('D33', 'other', 'all'):
                f = {'backend': b, 'lib_diff': ld}
                if L: f['L'] = L
                if sub == 'D33': f['d33'] = True
                if sub == 'other': f['d33'] = False
                g = grp(**f)
                if not g: continue
                s = summ(g); key = f"L{L or '2+3'}|{b}|libdiff={ld}|{sub}"; res[key] = s
                print(key, s)
# excess discordance & diff-in-diff
print('== excess discordance (lib differs - lib same) and DiD mean delta')
ex = {}
for name, a, b in [
    ('L2 isaac D33', grp(L=2, backend='isaac', d33=True, lib_diff=True), grp(L=2, backend='isaac', d33=True, lib_diff=False)),
    ('L2 isaac other', grp(L=2, backend='isaac', d33=False, lib_diff=True), grp(L=2, backend='isaac', d33=False, lib_diff=False)),
    ('L3 isaac P4a-other', grp(L=3, backend='isaac', d33=False, lib_diff=True, cond=lambda c: c.startswith('v') ), grp(L=3, backend='isaac', d33=False, lib_diff=False, cond=lambda c: c.startswith('v'))),
    ('L3 isaac F(T3xx)', grp(L=3, lib_diff=True, cond=lambda c: c.startswith('T')), grp(L=3, lib_diff=False, cond=lambda c: c.startswith('T'))),
    ('L3 mujoco D33', grp(L=3, backend='mujoco', lib_diff=True), grp(L=3, backend='mujoco', lib_diff=False)),
    ('L2+3 isaac P4a non-D33', grp(backend='isaac', d33=False, lib_diff=True, cond=lambda c: not c.startswith('T')), grp(backend='isaac', d33=False, lib_diff=False, cond=lambda c: not c.startswith('T'))),
]:
    e = {'excess_disc': round(disc(a)-disc(b), 4), 'ci': boot_diff(a, b, disc), 'did_mean_d': round(md(a)-md(b), 4), 'did_ci': boot_diff(a, b, md), 'n': (len(a), len(b))}
    ex[name] = e; print(name, e)
res['excess'] = ex
# per condition
print('== per condition (L2 isaac, L3 isaac/mujoco), lib_diff True/False')
pc = {}
conds = sorted({p['cond'] for p in P})
for c in conds:
    row = {}
    for L in (2, 3):
        for ld in (True, False):
            g = grp(L=L, cond=c, lib_diff=ld)
            if g:
                s = summ(g); row[f'L{L}|{g[0]["backend"]}|{"diff" if ld else "same"}'] = s
    pc[c] = row
    print(c, '|', '; '.join(f"{k}: {v['disc']}/{v['n']} W{v['W']}L{v['L']}" for k, v in row.items()))
res['per_condition'] = pc
json.dump(res, open('stats.json', 'w'), indent=1)
