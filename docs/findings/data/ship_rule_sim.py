"""Ship-rule operating characteristics under the measured noise (lineage 2 dev, r1 vs r1: 9.5% discordant per cell).
Cell model: a fraction q of cells is flaky with success p ~ U(0.1, 0.9) for BOTH libraries (q set so that two runs of the
same library disagree on 9.5% of cells); the rest are deterministic. A true effect of e net cells = e cells the new
library fixes for good (old always fails, new always succeeds) or, for e < 0, breaks."""
import random
random.seed(7)
N, DISC = 84, 0.095
q = DISC / (2 * (0.5 - (0.25 + 0.8 ** 2 / 12)))   # E[2p(1-p)] for p ~ U(.1,.9) = 0.3933
def cell_model(e):
    cells = []
    for i in range(N):
        if i < abs(e):
            cells.append((0.0, 1.0) if e > 0 else (1.0, 0.0))     # (old p, new p)
        elif random.random() < q:
            p = random.uniform(0.1, 0.9); cells.append((p, p))
        else:
            v = 1.0 if random.random() < 0.83 else 0.0; cells.append((v, v))
    return cells
def run(p): return random.random() < p
def rule(cells, margin=0, rerun=0, fresh_base=True):
    w = l = 0
    for po, pn in cells:
        o, n = run(po), run(pn)
        if o != n and rerun:       # paired re-runs of the discordant cell only: majority of 1 + rerun runs per arm
            o = (o + sum(run(po) for _ in range(rerun))) * 2 > rerun + 1
            n = (n + sum(run(pn) for _ in range(rerun))) * 2 > rerun + 1
        w += n and not o; l += o and not n
    return (w - l) >= margin
def P(e, sims=4000, **kw): return sum(rule(cell_model(e), **kw) for _ in range(sims)) / sims
rules = {"now: W-L>=0, 1 run": {}, "W-L>=3, 1 run": {"margin": 3},
         "re-run discordant x2, W-L>=0": {"rerun": 2}, "re-run discordant x2, W-L>=2": {"rerun": 2, "margin": 2},
         "re-run discordant x4, W-L>=2": {"rerun": 4, "margin": 2}}
print(f"flaky fraction q = {q:.3f}")
print(f"{'rule':34s}" + "".join(f"  e={e:+d}" for e in (-4, -2, 0, 2, 4)))
for name, kw in rules.items():
    print(f"{name:34s}" + "".join(f"  {P(e, **kw):.2f}" for e in (-4, -2, 0, 2, 4)))
