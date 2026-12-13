"""mj-rehearse: score every rehearsal on Isaac (as the night ran it) and with the moved conditions on MuJoCo, under the
pre-registered criteria (docs/findings/2026-11-19-mujoco-rehearsal-parity.md). Writes results.json + prints tables.

    python3 analyze.py [--reruns-plan FILE]   (FILE: the lineage-3 MuJoCo repeats a D34 night would run)
"""
import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

WT = Path("/data/jane-hegemon/wt/mj-rehearse")
sys.path.insert(0, str(WT))
from night import spool as S  # noqa: E402

OUT = Path("/data/jane-hegemon/mjpar")
RUN = OUT / "run"
BASE = "ca293f89"
D33 = ["nominal", "v1:different_ball", "v1:friction_low", "v1:distractors_near", "v1:nudge_boat", "v2:stall_short",
       "v2:stall_long", "v2:missing_object"]
EXTRA = ["v1:pose_far", "v2:pose_far", "v2:cart_parked_badly"]
FAIL = ["v1:nudge_ball", "v1:cart_offset", "v1:obstacle_mid_reach"]
ROUTES = {"H11": D33 + EXTRA, "H8": D33, "H14": D33 + EXTRA + FAIL}
RULE3 = {"rerun": 2, "bar": 2, "defer": {"ratio": 1.25, "slack": 0.5}}


def cond(scenario: str) -> str:
    return scenario.split("/")[1]


def key(x) -> tuple:
    return (str(x["scenario"]), int(x["seed"]))


def load_mj() -> dict:
    """(lineage, sha8, rep) -> {(scenario, seed): row}"""
    out = {}
    for f in RUN.glob("L*/*/r*/rows.json"):
        ln, sha, rep = int(f.parts[-4][1:]), f.parts[-3], int(f.parts[-2][1:])
        out[(ln, sha, rep)] = {key(r): r for r in json.loads(f.read_text())}
    return out


def kappa(pairs: list[tuple]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    labs = sorted({x for p in pairs for x in p})
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[l] * cb[l] for l in labs) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def label(o: dict) -> str:
    return "win" if o["win"] else "loss" if o["loss"] else "tie"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    plan = json.loads((OUT / "plan.json").read_text())
    mj = load_mj()
    reh = [r for r in plan["rehearsals"] if r["lib_dir"]]
    res = {"rehearsals": [], "pairs": {}, "kappa": {}, "coverage": {}}
    pairs_succ = defaultdict(dict)      # route -> {(lib, cell, isaac row id): (succ_i, succ_m, done_i, done_m, cond)}
    kap = defaultdict(list)             # route -> [(label_i, label_m, cond)]
    dist = Counter()                    # disturbed station counts per backend on moved conds
    for r in reh:
        ln = r["lineage"]
        d = json.loads(Path(r["file"]).read_text())
        cells = d["cells"]
        rows = d["rows"]
        wo_of = {key(c): f"WO-{i:04d}" for i, c in enumerate(cells)}
        reruns = rows.get("reruns") or []
        # Isaac, as the night ran it
        if ln == 3:
            isc = S.score_repeated(cells, rows, reruns, wo_of, RULE3["rerun"])
            isc["defer"] = S.defer_score(cells, {"new": rows["new"], "old": rows["old"], "reruns": reruns}, RULE3["defer"])
        else:
            isc = S.score(cells, rows, wo_of)
        rec = {k: r[k] for k in ("lineage", "round", "n", "status", "orders", "sha8")}
        rec["isaac"] = {"wins": isc["wins"], "losses": isc["losses"], "paired": isc["paired"],
                        "night_wins": r["night_wins"], "night_losses": r["night_losses"],
                        "defer_ok": (isc.get("defer") or {}).get("ok"), "defer_pairs": (isc.get("defer") or {}).get("pairs")}
        bar = RULE3["bar"] if ln == 3 else 0
        full = r["status"] == "ok" and len(cells) >= 84
        rec["full"] = full
        rec["isaac"]["ships"] = bool(full and isc["wins"] - isc["losses"] >= bar and (ln == 2 or rec["isaac"]["defer_ok"]))
        rec["isaac"]["clears_bar"] = isc["wins"] - isc["losses"] >= bar
        fp_i = S.score(cells, rows, wo_of)   # first pass labels (Isaac)
        new_mj, old_mj = mj.get((ln, r["sha8"], 0)), mj.get((ln, BASE, 0))
        for route, conds in ROUTES.items():
            if ln == 3 and route == "H8":
                continue
            moved = [c for c in cells if cond(c["scenario"]) in conds and not (ln == 3 and cond(c["scenario"]) in D33)]
            mk = {key(c) for c in moved}
            if new_mj is None or old_mj is None:
                rec[route] = {"pending": True}
                continue
            miss = [k for k in mk if k not in new_mj or k not in old_mj]
            hrows = {"new": [x for x in rows["new"] if key(x) not in mk] + [new_mj[k] for k in mk if k in new_mj],
                     "old": [x for x in rows["old"] if key(x) not in mk] + [old_mj[k] for k in mk if k in old_mj]}
            fp_m = S.score(cells, hrows, wo_of)
            if ln == 3:
                disc = {key(c) for c, o in zip(cells, fp_m["orders"]) if (o["win"] or o["loss"]) and key(c) in mk}
                hre = []
                for i, rr in enumerate(reruns, start=1):
                    nm, om = mj.get((ln, r["sha8"], i)) or {}, mj.get((ln, BASE, i)) or {}
                    hre.append({"new": [x for x in rr["new"] if key(x) not in mk] + [nm[k] for k in disc if k in nm],
                                "old": [x for x in rr["old"] if key(x) not in mk] + [om[k] for k in disc if k in om]})
                need = [k for k in disc for i in range(1, len(reruns) + 1) if k not in (mj.get((ln, r["sha8"], i)) or {})]
                hsc = S.score_repeated(cells, hrows, hre, wo_of, RULE3["rerun"])
                hsc["defer"] = S.defer_score(cells, {**hrows, "reruns": hre}, RULE3["defer"])
            else:
                need = []
                hsc = fp_m
            ok_defer = (hsc.get("defer") or {}).get("ok")
            rec[route] = {"moved_orders": len(mk), "missing_mj": len(miss), "need_reruns": sorted(map(list, need)),
                          "wins": hsc["wins"], "losses": hsc["losses"], "paired": hsc["paired"],
                          "first_pass_wins": fp_m["wins"], "first_pass_losses": fp_m["losses"],
                          "defer_ok": ok_defer, "defer_pairs": (hsc.get("defer") or {}).get("pairs"),
                          "clears_bar": hsc["wins"] - hsc["losses"] >= bar}
            rec[route]["ships"] = bool(full and rec[route]["clears_bar"] and (ln == 2 or ok_defer))
            # per-order pairs (first pass), moved orders, Isaac rows only (D33 rows in lineage 3 are already MuJoCo)
            ii = {"new": {key(x): x for x in rows["new"]}, "old": {key(x): x for x in rows["old"]}}
            for k in mk:
                for arm, m in (("new", new_mj), ("old", old_mj)):
                    xi, xm = ii[arm].get(k), m.get(k)
                    if not xi or not xm or xi.get("backend", "isaac") != "isaac" or not xi.get("valid") or not xm.get("valid"):
                        continue
                    if xi.get("cutoff"):
                        continue
                    lib = r["sha8"] if arm == "new" else BASE
                    rid = (ln, lib, k, xi.get("box_id"), xi.get("wall_s"))
                    pairs_succ[route][rid] = (bool(xi["success"]), bool(xm["success"]), S._done(xi), S._done(xm), cond(k[0]))
            oi = {key(c): o for c, o in zip(cells, fp_i["orders"])}
            om = {key(c): o for c, o in zip(cells, fp_m["orders"])}
            for k in mk:
                a1, b1 = oi[k], om[k]
                if "not run" in (a1["new"], a1["old"], b1["new"], b1["old"]):
                    continue
                kap[route].append((label(a1), label(b1), cond(k[0]), r["round"], r["n"]))
        res["rehearsals"].append(rec)
    # per-order stats
    for route, ps in pairs_succ.items():
        v = list(ps.values())
        n = len(v)
        by = defaultdict(list)
        for x in v:
            by[x[4]].append(x)
        res["pairs"][route] = {
            "n": n, "success_agree": round(sum(a == b for a, b, *_ in v) / n, 4) if n else None,
            "done_agree": round(sum(c == d for _, _, c, d, _ in v) / n, 4) if n else None,
            "isaac_success": round(sum(a for a, *_ in v) / n, 4) if n else None,
            "mujoco_success": round(sum(b for _, b, *_ in v) / n, 4) if n else None,
            "isaac_disturbed": sum(c == "disturbed station" for _, _, c, _, _ in v),
            "mujoco_disturbed": sum(d == "disturbed station" for _, _, _, d, _ in v),
            "discordant_i_only": sum(a and not b for a, b, *_ in v), "discordant_m_only": sum(b and not a for a, b, *_ in v),
            "by_cond": {c: {"n": len(xs), "success_agree": round(sum(a == b for a, b, *_ in xs) / len(xs), 3),
                            "i_succ": sum(a for a, *_ in xs), "m_succ": sum(b for _, b, *_ in xs),
                            "done_agree": round(sum(x[2] == x[3] for x in xs) / len(xs), 3)}
                        for c, xs in sorted(by.items())}}
    for route, ks in kap.items():
        res["kappa"][route] = {"n": len(ks), "kappa": None if not ks else round(kappa([(a, b) for a, b, *_ in ks]), 4),
                               "agree": round(sum(a == b for a, b, *_ in ks) / len(ks), 4) if ks else None,
                               "table": {f"{a}->{b}": c for (a, b), c in sorted(Counter((a, b) for a, b, *_ in ks).items())}}
    # per-condition test (pre-registered addendum): pairs + labels of every ported condition (route H14 holds them all)
    pc = {}
    ps = list(pairs_succ.get("H14", {}).values())
    ks = kap.get("H14", [])
    for c in ROUTES["H14"]:
        v = [x for x in ps if x[4] == c]
        kl = [(a, b) for a, b, cc, *_ in ks if cc == c]
        n = len(v)
        if not n:
            continue
        si, sm = sum(a for a, *_ in v) / n, sum(b for _, b, *_ in v) / n
        agree = sum(a == b for a, b, *_ in v) / n
        wl = any(x != "tie" for p in kl for x in p)
        kv = kappa(kl) if wl else None
        lab_agree = sum(a == b for a, b in kl) / len(kl) if kl else None
        d_ok = (kv is not None and kv >= 0.6) if wl else (lab_agree == 1.0)
        pc[c] = {"n": n, "success_agree": round(agree, 4), "isaac_success": round(si, 4), "mujoco_success": round(sm, 4),
                 "diff": round(sm - si, 4), "i_only": sum(a and not b for a, b, *_ in v),
                 "m_only": sum(b and not a for a, b, *_ in v),
                 "done_agree": round(sum(x[2] == x[3] for x in v) / n, 4),
                 "isaac_disturbed": sum(x[2] == "disturbed station" for x in v),
                 "mujoco_disturbed": sum(x[3] == "disturbed station" for x in v),
                 "labels": len(kl), "label_agree": None if lab_agree is None else round(lab_agree, 4),
                 "kappa": None if kv is None else round(kv, 4),
                 "wl": {f"{a}->{b}": m for (a, b), m in sorted(Counter(kl).items()) if not (a == b == "tie")},
                 "a": n >= 40, "b": agree >= 0.90, "c": abs(sm - si) <= 0.10, "d": d_ok}
        pc[c]["confirmed"] = all(pc[c][x] for x in "abcd")
    res["per_condition"] = pc
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=list))
    if a.quiet:
        return
    for route in ("H11", "H8", "H14"):
        rs = [x for x in res["rehearsals"] if route in x and not x[route].get("pending")]
        full = [x for x in rs if x["full"]]
        agree = sum(x["isaac"]["ships"] == x[route]["ships"] for x in full)
        bad = [x for x in full if x["isaac"]["wins"] - x["isaac"]["losses"] < 0 and x[route]["ships"]]
        print(f"{route}: full rehearsals {len(full)}: decision agree {agree}/{len(full)}; Isaac-loses-MuJoCo-ships {len(bad)}; "
              f"pairs {res['pairs'].get(route, {}).get('n')} succ_agree {res['pairs'].get(route, {}).get('success_agree')} "
              f"kappa {res['kappa'].get(route, {}).get('kappa')} (n {res['kappa'].get(route, {}).get('n')})")


if __name__ == "__main__":
    main()
