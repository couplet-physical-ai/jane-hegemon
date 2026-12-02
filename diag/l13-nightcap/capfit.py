#!/usr/bin/env python3
"""jh-l13-nightcap: cap sizing from lineage 12's measured walls (reads out/walls.json from walls.py).

Model: a night's end = S + D + T, S = the start offset of its LAST rehearsal (Jane-paced), D = that rehearsal's wall as
it needed (box-paced; for the 2 cut rehearsals: the measured wall at the cut + the cut repeat cells at the observed
repeat rate (central) or + the slowest repeat round ever seen (upper)), T = Jane's tail after it (cut nights: 0.5 min). A REHEARSAL is cut iff S + D > C (Jane's own tail
is stopped at the cap with no rehearsal lost, so T is reported, not counted).
(i) as run: each night keeps its own S, D, T; (ii) resampled: S, D, T drawn independently (with replacement) from the
28 nights with a rehearsal (and from the 16 gen-1 nights alone), 200000 draws, seed 13.
"""
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
d = json.loads((HERE / "out/walls.json").read_text())
rows = [n for n in d["nights"] if n["rehearsals"] and n["reh"]]
max_rep_round = d["repeat_round_min"]["max"]
SDT = []
for n in rows:
    last = n["reh"][-1]
    S = last["t0"] / 60
    if last.get("status") == "cutoff":
        t1, r0 = last["t1"] / 60, last["rep_t0"] / 60
        rp = last["repeats"]
        D_c = (t1 - S) + (rp["cut"] / max(1, rp["done"])) * (t1 - r0)
        D_u = (r0 - S) + max_rep_round
        T = 0.5
    else:
        D_c = D_u = last["t1"] / 60 - S
        T = n["wall_min"] - last["t1"] / 60
    SDT.append({"gen": n["gen"], "arm": n["arm"], "night": n["night"], "S": S, "Dc": D_c, "Du": max(D_u, D_c), "T": T,
                "cut": last.get("status") == "cutoff", "end_c": S + D_c, "end_u": S + max(D_u, D_c)})
CAPS = [110, 120, 125, 130, 135, 140, 145, 150, 160, 180]
res = {"cut_estimates": [x for x in SDT if x["cut"]], "as_run": {}, "resampled": {}, "resampled_g1": {}}
for C in CAPS:
    res["as_run"][C] = {"central": sum(1 for x in SDT if x["end_c"] > C), "upper": sum(1 for x in SDT if x["end_u"] > C)}
rng = random.Random(13)
for key, pool in (("resampled", SDT), ("resampled_g1", [x for x in SDT if x["gen"] == 1])):
    G = 200000
    ends_c, ends_u = [], []
    for _ in range(G):
        a, b, c = rng.choice(pool), rng.choice(pool), rng.choice(pool)
        ends_c.append(a["S"] + b["Dc"])
        ends_u.append(a["S"] + b["Du"])
    for C in CAPS:
        res[key][C] = {"central": sum(1 for e in ends_c if e > C) / G, "upper": sum(1 for e in ends_u if e > C) / G}
    ends_c.sort()
    res[key]["p95_p99_central"] = (ends_c[int(.95 * G)], ends_c[int(.99 * G)])
    ends_u.sort()
    res[key]["p95_p99_upper"] = (ends_u[int(.95 * G)], ends_u[int(.99 * G)])
(HERE / "out/capfit.json").write_text(json.dumps(res, indent=1))
for x in res["cut_estimates"]:
    print("cut", {k: round(v, 1) if isinstance(v, float) else v for k, v in x.items()})
print("as run (nights of 28 whose needed end > C):", res["as_run"])
for k in ("resampled", "resampled_g1"):
    print(k, {C: (round(v["central"], 4), round(v["upper"], 4)) for C, v in res[k].items() if isinstance(C, int)},
          "p95/p99 central", [round(v, 1) for v in res[k]["p95_p99_central"]],
          "upper", [round(v, 1) for v in res[k]["p95_p99_upper"]])
