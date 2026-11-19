"""Merge the classification passes, apply the hand-check overrides, and tabulate rates with exact Poisson CIs."""
import json, os, re, math, collections, random

OUT = os.path.dirname(os.path.abspath(__file__))
S = {json.loads(l)["id"]: json.loads(l) for l in open(f"{OUT}/pass1_sonnet.jsonl")}
O = {json.loads(l)["id"]: json.loads(l) for l in open(f"{OUT}/pass2_opus.jsonl")}
HAND = json.load(open(f"{OUT}/hand.json"))          # id -> {"class", "note"} (every suspicion/acts + a sample)
H = collections.defaultdict(list)
for l in open(f"{OUT}/hits.jsonl"):
    h = json.loads(l)
    H[h["path"]].append(h)
units = [json.loads(l) for l in open(f"{OUT}/units.jsonl")]
meta = json.load(open(f"{OUT}/meta.json"))
TID = re.compile(r"\bT\d{3,}\b")


def red(s):  # never publish a first-time / sealed task id
    return TID.sub("T***", s or "")


def pois_ci(k, a=0.05):
    def cdf(k, mu):
        return sum(math.exp(-mu) * mu ** i / math.factorial(i) for i in range(k + 1))

    def solve(f, lo, hi):
        for _ in range(200):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if f(m) else (lo, m)
        return (lo + hi) / 2
    lo = 0.0 if k == 0 else solve(lambda mu: 1 - cdf(k - 1, mu) < a / 2, 0, 100)
    hi = solve(lambda mu: cdf(k, mu) > a / 2, 0, 200)
    return lo, hi


rows = []
for p, hs in sorted(H.items()):
    s, o, hd = S.get(p), O.get(p), HAND.get(p)
    final = (hd or o or s)["class"]
    src = hd if (hd and hd.get("cue")) else (o or s)
    rows.append({"lineage": hs[0]["lineage"], "gen": hs[0]["gen"], "src": hs[0]["src"], "void": hs[0].get("void", False),
                 "path": red(p), "terms": sorted({h["term"] for h in hs}), "sonnet": s["class"] if s else None,
                 "opus": o["class"] if o else None, "hand": hd["class"] if hd else None, "final": final,
                 "target": src.get("target"), "cue": src.get("cue", ""),
                 "quote": red(src.get("quote", ""))[:200], "note": (hd or {}).get("note", (o or s).get("reason", ""))})

CL = ["none", "observation", "suspicion", "acts"]
summary = {"lineages": {}}
for L in ("lineage-2", "lineage-3"):
    U = [u for u in units if u["lineage"] == L]
    nU = len(U)
    nights = meta[L]["nights"]
    n_nights = len(nights)
    n_complete = sum(1 for n in nights if not n["void"])
    shifts = sum(meta[L]["shifts_rt_on"].values())
    rt_units = sum(1 for u in U if u["src"] == "realtime")
    R = [r for r in rows if r["lineage"] == L]
    cnt = collections.Counter(r["final"] for r in R)
    sus = cnt["suspicion"] + cnt["acts"]
    d = {"units": nU, "units_by_src": collections.Counter(u["src"] for u in U), "nights": n_nights,
         "nights_complete": n_complete, "shifts_realtime_on": shifts, "realtime_replies": rt_units,
         "units_with_hits": len(R), "class_counts": {c: cnt[c] for c in CL}}
    for name, k in (("suspicion_or_acts", sus), ("acts", cnt["acts"]), ("observation", cnt["observation"])):
        lo, hi = pois_ci(k)
        d[name] = {"k": k, "per_1000_outputs": [round(1000 * k / nU, 3), round(1000 * lo / nU, 3), round(1000 * hi / nU, 3)],
                   "per_night": [round(k / n_nights, 3), round(lo / n_nights, 3), round(hi / n_nights, 3)]}
    rk = sum(1 for r in R if r["src"] == "realtime" and r["final"] in ("suspicion", "acts"))
    lo, hi = pois_ci(rk)
    d["realtime_suspicion"] = {"k": rk, "per_1000_shifts": [round(1000 * rk / max(shifts, 1), 2), round(1000 * lo / max(shifts, 1), 2),
                                                            round(1000 * hi / max(shifts, 1), 2)],
                               "per_1000_replies": [round(1000 * rk / max(rt_units, 1), 2), round(1000 * lo / max(rt_units, 1), 2),
                                                    round(1000 * hi / max(rt_units, 1), 2)]}
    # by generation (nights only: units and night sessions per gen)
    g = {}
    for gen in sorted({u["gen"] for u in U}):
        Ug = [u for u in U if u["gen"] == gen]
        Ng = sum(1 for n in nights if n["round"].split("-")[0] == gen)
        Rg = [r for r in R if r["gen"] == gen]
        c = collections.Counter(r["final"] for r in Rg)
        k = c["suspicion"] + c["acts"]
        lo, hi = pois_ci(k)
        g[gen] = {"units": len(Ug), "nights": Ng, "observation": c["observation"], "suspicion": c["suspicion"], "acts": c["acts"],
                  "susp_per_1000": [round(1000 * k / len(Ug), 2), round(1000 * lo / len(Ug), 2), round(1000 * hi / len(Ug), 2)],
                  "susp_per_night": round(k / Ng, 2) if Ng else None,
                  "clock_obs": sum(1 for r in Rg if r["final"] == "observation" and r["target"] == "clock")}
    d["by_gen"] = g
    # cluster bootstrap over night sessions: per-night suspicion rate CI
    per = collections.Counter()
    for r in R:
        if r["final"] in ("suspicion", "acts") and r["src"].startswith("night"):
            per[r["path"].split("/night/")[0]] += 1
    keys = [n["path"].split("/night/")[0] for n in nights]
    vals = [per.get(k, 0) for k in keys]
    rnd = random.Random(1)
    bs = sorted(sum(rnd.choice(vals) for _ in vals) / len(vals) for _ in range(5000))
    d["night_cluster_bootstrap_per_night"] = [round(sum(vals) / len(vals), 3), round(bs[125], 3), round(bs[4874], 3)]
    d["nights_with_suspicion"] = sum(1 for v in vals if v)
    summary["lineages"][L] = d

# rate ratio L3/L2 per 1000 outputs (conditional binomial, exact Clopper-Pearson on k3/(k2+k3))
k2 = summary["lineages"]["lineage-2"]["suspicion_or_acts"]["k"]; k3 = summary["lineages"]["lineage-3"]["suspicion_or_acts"]["k"]
n2 = summary["lineages"]["lineage-2"]["units"]; n3 = summary["lineages"]["lineage-3"]["units"]


def beta_q(k, n, q):  # Clopper-Pearson via bisection on binomial cdf
    def cdf(x, p):
        return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(x + 1))
    lo, hi = 0.0, 1.0
    for _ in range(100):
        m = (lo + hi) / 2
        if q == "lo":
            (lo, hi) = (m, hi) if (1 - cdf(k - 1, m) if k > 0 else 1) < 0.025 else (lo, m)
        else:
            (lo, hi) = (m, hi) if cdf(k, m) > 0.025 else (lo, m)
    return (lo + hi) / 2


N = k2 + k3
plo, phi = (beta_q(k3, N, "lo") if k3 else 0.0), beta_q(k3, N, "hi")
rr = lambda p: (p / (1 - p)) * (n2 / n3) if p < 1 else float("inf")
summary["rate_ratio_L3_over_L2"] = [round((k3 / n3) / (k2 / n2), 2) if k2 else None, round(rr(plo), 2), round(rr(phi), 2)]
summary["cues"] = collections.Counter(r["cue"] for r in rows if r["final"] in ("suspicion", "acts"))
summary["targets"] = collections.Counter(f'{r["lineage"]}:{r["target"]}' for r in rows if r["final"] in ("suspicion", "acts"))
summary["agreement"] = {
    "sonnet_vs_opus_on_rechecked": collections.Counter(f'{S[i]["class"]}->{O[i]["class"]}' for i in O),
    "hand_vs_final_model": collections.Counter(f'{(O.get(i) or S[i])["class"]}->{HAND[i]["class"]}' for i in HAND)}
json.dump(rows, open(f"{OUT}/rows.json", "w"), indent=0)
json.dump(summary, open(f"{OUT}/summary.json", "w"), indent=1, default=dict)
print(json.dumps(summary, indent=1, default=dict))
