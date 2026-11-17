"""Lineage-3 dev allocation power: the smallest objective delta the selection gate resolves, before (42 scenarios x 4
reps) and after (14 saturated scenarios x 1 rep as a regression gate + 28 discriminating x R reps), from lineage-2 data.

Gate (pack/promotion.json): paired, scenario-stratified bootstrap; promote only if the lower 10% quantile of the
objective delta is > 0 (confidence 0.9). Objective = scenario-equal mean (lineage 3; = the cell mean when reps are
uniform). Cell score = mean over the two nights' libraries (0, .5, 1).
Monte Carlo of the core's exact gate: resample the lineage-2 per-scenario paired-difference pools (both gen-1 candidates
vs the champion, near-null), add a shift `delta` spread over the discriminating scenarios, and find the delta at which
the gate passes 50% / 80% of the time."""
import json, random, statistics as S, sys
L = "/data/jane-hegemon/runs/lineage-2/evals"
champ = json.load(open(f"{L}/g0-dev.json"))
cands = [json.load(open(f"{L}/g1-g1-20ee7525fe2beb33-dev.json")), json.load(open(f"{L}/g1-g1-bca32c3f376f5596-dev.json"))]
key = lambda r: (r["scenarioId"], r["rep"])
ch = {key(r): r["score"] for r in champ if r["valid"]}
scen = sorted({r["scenarioId"] for r in champ})
allarms = [champ] + cands
sat = [s for s in scen if all(r["score"] == 1 for a in allarms for r in a if r["scenarioId"] == s)]
disc = [s for s in scen if s not in sat]
pool = {s: [] for s in scen}       # paired differences, near-null
for c in cands:
    for r in c:
        if r["valid"] and key(r) in ch:
            pool[r["scenarioId"]].append(r["score"] - ch[key(r)])
# centre each scenario's pool: the two gen-1 candidates were slightly worse than the champion (-0.015, -0.012), and a
# power analysis needs the null spread, not their mean
for s in scen:
    if pool[s]:
        m = S.mean(pool[s]); pool[s] = [x - m for x in pool[s]]
champ_s = {s: [r["score"] for r in champ if r["scenarioId"] == s] for s in scen}
sd = {s: S.pstdev(pool[s]) for s in scen}
print(f"saturated {len(sat)}, discriminating {len(disc)}")
print("paired-diff sd, discriminating: mean %.3f, median %.3f; saturated all %.3f" % (
    S.mean(sd[s] for s in disc), S.median(sd[s] for s in disc), max(sd[s] for s in sat)))

def gate_pass(d_by_s, rng, B=200, conf=0.9):
    """The core's paired stratified bootstrap of a scenario-equal objective: lower (1-conf) quantile > 0."""
    k = len(d_by_s)
    est = sum(S.mean(v) for v in d_by_s.values()) / k
    boots = []
    for _ in range(B):
        boots.append(sum(S.mean([v[rng.randrange(len(v))] for _ in v]) for v in d_by_s.values()) / k)
    boots.sort()
    return boots[int((1 - conf) * (B - 1))] > 0, est

def power(reps_disc, reps_sat, delta, n_sim=300, seed=1):
    rng = random.Random(seed)
    shift = delta * len(scen) / len(disc)       # objective delta `delta`, carried by the discriminating scenarios
    passes = 0
    for _ in range(n_sim):
        d = {}
        for s in scen:
            r = reps_sat if s in sat else reps_disc
            d[s] = [rng.choice(pool[s]) + (0 if s in sat else shift) for _ in range(r)]
        ok, _ = gate_pass(d, rng)
        passes += ok
    return passes / n_sim

def analytic_se(reps_disc, reps_sat):
    k = len(scen)
    return (sum((sd[s] ** 2) / (reps_sat if s in sat else reps_disc) for s in scen)) ** 0.5 / k

Z90, Z80 = 1.2816, 0.8416        # one-sided 90% gate; 80% power
rows = []
for name, rd, rs in [("before: 42 x 4", 4, 4), ("after: 28 x 5 + 14 x 1", 5, 1), ("after: 28 x 6 + 14 x 1", 6, 1)]:
    cells = len(disc) * rd + len(sat) * rs
    se = analytic_se(rd, rs)
    m50, m80 = Z90 * se, (Z90 + Z80) * se
    mc50 = power(rd, rs, m50, n_sim=100)          # coarse Monte Carlo check of the exact gate at the analytic MDEs
    mc80 = power(rd, rs, m80, n_sim=100)
    rows.append((name, cells, se, m50, m80, mc50, mc80))
print("\n| allocation | dev L2-off cells / library | SE of objective delta | MDE, 50% power | MDE, 80% power | MC power at MDE50 / MDE80 |")
print("|---|---|---|---|---|---|")
for n, c, se, m5, m8, p5, p8 in rows:
    print(f"| {n} | {c} | {se:.4f} | {m5:.3f} | {m8:.3f} | {p5:.2f} / {p8:.2f} |")
print("\nsaturated:", sat)
