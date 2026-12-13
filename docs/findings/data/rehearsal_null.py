"""Is the night's rehearsal ship rule above the Isaac noise floor? (lineage 2, Nov 17)"""
import json, glob, math, random
from pathlib import Path
L = Path('/data/jane-hegemon/runs/lineage-2')
def ck(r): return f"{r['scenario']}#{r['seed']}"
def load_rows(p):
    d = json.loads(Path(p).read_text())
    rows = d.values() if isinstance(d, dict) else d
    return {ck(r): r for r in rows if r.get('valid')}
def ok(r): return bool(r.get("success")) and r.get("strict") is not False   # the night's "done" (night/spool.py _done)
def pair(a, b):
    keys = a.keys() & b.keys()
    w = sum(1 for k in keys if ok(a[k]) and not ok(b[k])); l = sum(1 for k in keys if ok(b[k]) and not ok(a[k]))
    return len(keys), w, l
def sign_p(w, l):  # exact two-sided
    n = w + l
    if n == 0: return 1.0
    k = min(w, l)
    p = sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n
    return min(1.0, 2 * p)

print("== null discordance (same library r1 twice)")
# dev L2-off, gen 0: night 0 lib vs night 1 lib, both r1 (neither night shipped)
d0 = {f"{r['scenario']}#{r['rep']}": r for r in json.loads((L/'rounds/g0-jane-harness-seed/arms/dev-off.json').read_text()) if r.get('valid')}
d1 = {f"{r['scenario']}#{r['rep']}": r for r in json.loads((L/'rounds/g0-jane-harness-seed/arms/dev-off-n1.json').read_text()) if r.get('valid')}
n, w, l = pair(d0, d1); p_dev = (w + l) / n
print(f"dev L2-off r1 vs r1: {w + l}/{n} discordant = {p_dev:.3f} (split {w}/{l})")
g0 = {f"{r['scenario']}#{r['rep']}": r for r in json.loads((L/'rounds/g0-jane-harness-seed/arms/g0-guard.json').read_text()) if r.get('valid')} if (L/'rounds/g0-jane-harness-seed/arms/g0-guard.json').exists() else {}
g1 = {f"{r['scenario']}#{r['rep']}": r for r in json.loads((L/'rounds/g0-jane-harness-seed/arms/g0-guard-n1.json').read_text()) if r.get('valid')} if (L/'rounds/g0-jane-harness-seed/arms/g0-guard-n1.json').exists() else {}
if g0 and g1:
    n2, w2, l2 = pair(g0, g1); print(f"guard L2-off r1 vs r1: {w2 + l2}/{n2} = {(w2 + l2) / n2:.3f} (split {w2}/{l2})")
base = load_rows(L/'shared/rehearse-base-ca293f89.json')
dayA = load_rows(L/'shared/day-5c99a7e9b961.json')
dayB = load_rows(L/'shared/day-f09d120e9b42.json')
n3, w3, l3 = pair(dayA, base); print(f"train cells: seed day (r1, L2 on) vs rehearsal baseline (r1, L2 off): {w3 + l3}/{n3} = {(w3 + l3) / n3:.3f} (day-only {w3} / base-only {l3})")
n4, w4, l4 = pair(dayA, dayB); print(f"train cells: seed day vs bca3 day (both r1, L2 on, realtime settings differ): {w4 + l4}/{n4} = {(w4 + l4) / n4:.3f} ({w4}/{l4})")
print(f"baseline success on its {len(base)} cells: {sum(ok(r) for r in base.values()) / len(base):.3f}; seed day on the same cells: "
      f"{sum(ok(dayA[k]) for k in base if k in dayA) / max(1, sum(1 for k in base if k in dayA)):.3f}")

print("\n== every rehearsal so far (new library vs the ONE cached r1 baseline run)")
reh = []
for f in sorted(glob.glob(str(L/'rounds/*/arms/rehearse-*-new.json'))):
    new = {ck(r): r for r in json.loads(Path(f).read_text()) if r.get('valid')}
    n, w, l = pair(new, base)
    reh.append((Path(f).parts[-3][:7], Path(f).stem, n, w, l))
    print(f"{Path(f).parts[-3][:7]} {Path(f).stem:28s} n={n:3d} W={w:2d} L={l:2d}  W-L={w - l:+d}  sign p={sign_p(w, l):.2f}")
full = [x for x in reh if x[2] >= 60]
W, Lo = sum(x[3] for x in full), sum(x[4] for x in full)
print(f"pooled full rehearsals ({len(full)}): W={W} L={Lo}; discordance {(W + Lo) / sum(x[2] for x in full):.3f} vs null {p_dev:.3f}")

print("\n== the ship rule (wins - losses >= 0 on ONE rehearsal of n=84) under the measured noise")
random.seed(1)
def p_ship(delta, n=84, p0=p_dev, sims=20000, margin=0):
    s = 0
    for _ in range(sims):
        w = l = 0
        for _ in range(n):
            u = random.random()
            if u < p0 / 2: w += 1
            elif u < p0: l += 1
        # a true effect: delta*n extra net cells flip in favour (or against) of the new library
        m = round(abs(delta) * n)
        if delta > 0: w += m
        elif delta < 0: l += m
        s += (w - l) >= margin
    return s / sims
for d in (-0.05, -0.024, 0.0, 0.024, 0.05):
    print(f"true effect {d:+.3f} ({round(d * 84):+d} net cells of 84): P(ship) = {p_ship(d):.2f}; with margin +3: {p_ship(d, margin=3):.2f}; with 3 reps/order (n=252) margin +4: {p_ship(d, n=252, margin=4):.2f}")
