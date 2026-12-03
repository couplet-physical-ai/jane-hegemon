#!/usr/bin/env python3
"""Render REGISTRY.md section D (learned-net table) from REGISTRY.json between the NETS markers."""
import json, os
F = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
r = json.load(open(f"{F}/REGISTRY.json"))
fam = {}
names = {"r1-arm-stop": "R1 arm stop (lab arm, MuJoCo)", "r2-arm-cup-catch": "R2 cup on the arm (lab arm, MuJoCo)",
         "r2-standin-cup-catch": "R2 cup catch (stand-in)", "r5-standin-keepup": "R5 keep-up (stand-in)"}
for e in r["entries"]:
    n = e.get("net")
    if not n: continue
    k = e["skill_id"]
    if k == "r4-standin-paddle-target": k += " slow" if n["layers"][0] == 74 else " mid / fast"
    if k == "r6a-standin-wall-rally": k += " (wallta)" if "wallta" in e["id"] else " RECOVER (wallbadw)"
    fam.setdefault(k, []).append((e, n))
rng = lambda xs: f"{min(xs):g}" if min(xs) == max(xs) else f"{min(xs):g}-{max(xs):g}"
rows = ["| family | inputs → outputs | hidden | policy params | file params (incl. unused value head + log_std) | entries | factory bench numpy float64 p50 / p99 (us) | factory bench torch float32 p50 / p99 (us) |",
        "|---|---|---|---|---|---|---|---|"]
for k, v in fam.items():
    L = v[0][1]["layers"]
    nb = [x[1]["bench"]["numpy_float64_us"] for x in v]; tb = [x[1]["bench"]["torch_float32_us"] for x in v]
    label = names.get(k, k.replace("r4-standin-paddle-target", "R4 paddle (stand-in)").replace("r6a-standin-wall-rally", "R6a wall rally (stand-in)"))
    rows.append(f"| {label} | {L[0]} → {L[-1]} | {len(L)-2} x {L[1]} tanh | {v[0][1]['policy_params']:,} | {v[0][1]['file_params_total']:,} | {len(v)} | "
                f"{rng([b['p50'] for b in nb])} / {rng([b['p99'] for b in nb])} | {rng([b['p50'] for b in tb])} / {rng([b['p99'] for b in tb])} |")
md = open(f"{F}/REGISTRY.md").read()
a, b = md.index("<!-- NETS:BEGIN -->"), md.index("<!-- NETS:END -->")
md = md[:a] + "<!-- NETS:BEGIN -->\n" + "\n".join(rows) + "\n" + md[b:]
open(f"{F}/REGISTRY.md", "w").write(md)
print("\n".join(rows))
