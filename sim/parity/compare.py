"""Paired comparison of an Isaac and a MuJoCo parity run (sim/parity/GATE.md): per condition, the gate numbers.

    python -m sim.parity.compare --isaac RUN_I --mujoco RUN_M [--write sim/parity/results] [--md table.md]

Run dirs are learning.eval.batch / sim.mujoco.batch layouts (<run>/P4a/<cond>/scripted/s<seed>/{result,trace}.json).
TCP positions come from forward kinematics (openyam_bench's arm chain, the arm bases each run recorded in trace.json
`rig`) of the executor's logged joints (trace.json `exec`) at the routine's events: grasp = first `close`, lift = first
`hold_check`, place = first `released`; the arm is the `close` event's side.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import numpy as np

RULE = "agree >= 0.85 and |success diff| <= 0.10 over n >= 20"
MOMENTS = (("grasp", "close"), ("lift", "hold_check"), ("place", "released"))


def rows(run: Path) -> dict[tuple[str, int], tuple[dict, Path]]:
    out = {}
    for rp in Path(run).glob("P4a/*/scripted/s*/result.json"):
        r = json.loads(rp.read_text())
        cond = rp.parts[-4].replace("v2_", "v2:", 1) if rp.parts[-4].startswith("v2_") else rp.parts[-4]
        out[(cond, int(r.get("seed") or rp.parent.name[1:]))] = (r, rp.parent)
    return out


_CHAIN = {}


def _chain(side: str):
    if side not in _CHAIN:
        from openyam_bench.description import default_description

        _CHAIN[side] = default_description("mock").arms[side].chain()
    return _CHAIN[side]


def tcp_at_moments(d: Path) -> dict | None:
    tp = d / "trace.json"
    if not tp.exists():
        return None
    tr = json.loads(tp.read_text())
    ev = tr.get("events") or []
    ex = [f for f in tr.get("exec") or [] if "t" in f]
    rig = tr.get("rig") or {}
    close = next((e for e in ev if e.get("event") == "close"), None)
    if not close or not ex or "left" not in rig:
        return None
    side = close.get("side") or "left"
    from openyam_bench.geometry import Pose

    base = Pose.from_list(rig[side]).matrix
    ts = np.array([f["t"] for f in ex])
    out = {"side": side}
    for name, evn in MOMENTS:
        e = next((x for x in ev if x.get("event") == evn), None)
        if e is None:
            continue
        k = int(np.argmin(np.abs(ts - float(e["t"]))))
        q = np.asarray(ex[k][f"{side}_q"], float)
        T = base @ _chain(side).fk(q).matrix
        out[name] = T[:3, 3].tolist()
        out[name + "_t"] = float(e["t"])
    return out


def compare(isaac: Path, mujoco: Path, conditions: list[str] | None = None) -> list[dict]:
    I, M = rows(isaac), rows(mujoco)
    conds = sorted({c for c, _ in I} & {c for c, _ in M}) if not conditions else conditions
    res = []
    for c in conds:
        seeds = sorted({s for cc, s in I if cc == c} & {s for cc, s in M if cc == c})
        pairs = [(s, I[(c, s)], M[(c, s)]) for s in seeds if I[(c, s)][0].get("valid") and M[(c, s)][0].get("valid")]
        n = len(pairs)
        if n == 0:
            res.append({"condition": c, "n": 0, "pass": False, "detail": {"status": "pending"}})
            continue
        si = np.array([bool(i[0].get("success_referee")) for _, i, _ in pairs])
        sm = np.array([bool(m[0].get("success_referee")) for _, _, m in pairs])
        ti = np.array([bool(i[0].get("success_referee_strict")) for _, i, _ in pairs])
        tm = np.array([bool(m[0].get("success_referee_strict")) for _, _, m in pairs])
        both_s, both_f = int((si & sm).sum()), int((~si & ~sm).sum())
        agree = (both_s + both_f) / n
        traj, ball, per_seed = [], [], []
        for s, (ri, di), (rm, dm) in pairs:
            a, b = tcp_at_moments(di), tcp_at_moments(dm)
            dmax = None
            if a and b and all(k in a and k in b for k, _ in MOMENTS):
                dmax = 1e3 * max(float(np.linalg.norm(np.subtract(a[k], b[k]))) for k, _ in MOMENTS)
                traj.append(dmax)
            gi, gm = (ri.get("gt") or {}).get("gt_final"), (rm.get("gt") or {}).get("gt_final")
            db = 1e3 * float(np.linalg.norm(np.subtract(gi, gm))) if gi and gm else None
            if db is not None:
                ball.append(db)
            per_seed.append({"seed": s, "isaac": [bool(ri.get("success_referee")), bool(ri.get("success_referee_strict")), ri.get("failure_mode")],
                             "mujoco": [bool(rm.get("success_referee")), bool(rm.get("success_referee_strict")), rm.get("failure_mode")],
                             "traj_mm": None if dmax is None else round(dmax, 1), "ball_final_mm": None if db is None else round(db, 1),
                             "sim_s": [ri.get("sim_s"), rm.get("sim_s")]})
        diff = float(sm.mean() - si.mean())
        ok = n >= 20 and agree >= 0.85 and abs(diff) <= 0.10 + 1e-9
        status = "pending" if n < 20 else ("pass" if ok else "fail")
        wi = [r[0].get("wall_s") for _, r, _ in pairs if r[0].get("wall_s")]
        wm = [r[0].get("wall_s_total") or r[0].get("wall_s") for _, _, r in pairs]
        res.append({
            "condition": c, "n": n,
            "isaac": {"success": round(float(si.mean()), 3), "strict": round(float(ti.mean()), 3)},
            "mujoco": {"success": round(float(sm.mean()), 3), "strict": round(float(tm.mean()), 3)},
            "agree": round(agree, 3), "discordant": n - both_s - both_f,
            "traj_mm_p50": round(statistics.median(traj), 1) if traj else None,
            "pass": bool(ok),
            "detail": {"status": status, "rule": RULE, "success_diff": round(diff, 3), "both_succeed": both_s, "both_fail": both_f,
                       "isaac_only": int((si & ~sm).sum()), "mujoco_only": int((~si & sm).sum()),
                       "strict_agree": round(float((ti == tm).mean()), 3),
                       "ball_final_mm_p50": round(statistics.median(ball), 1) if ball else None, "traj_n": len(traj),
                       "wall_s_p50": {"isaac": statistics.median(wi) if wi else None, "mujoco": statistics.median([w for w in wm if w]) if any(wm) else None},
                       "seeds": [p[0] for p in pairs], "isaac_run": str(isaac), "mujoco_run": str(mujoco),
                       "scene_sha256": next((m[0].get("mujoco") or {}).get("scene_sha256") for _, _, m in pairs),
                       "lab_commit": "cb81121", "per_seed": per_seed,
                       "invalid": {"isaac": [s for s in seeds if not I[(c, s)][0].get("valid")], "mujoco": [s for s in seeds if not M[(c, s)][0].get("valid")]}},
        })
    return res


def markdown(res: list[dict]) -> str:
    L = ["| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | both ok / both fail / discordant (I-only, M-only) | traj p50 mm | ball p50 mm | wall s/ep I / M | gate |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        if not r["n"]:
            L.append(f"| {r['condition']} | 0 | | | | | | | | pending |")
            continue
        d = r["detail"]
        w = d["wall_s_p50"]
        L.append(f"| {r['condition']} | {r['n']} | {r['isaac']['success']:.2f} / {r['mujoco']['success']:.2f} | {r['isaac']['strict']:.2f} / {r['mujoco']['strict']:.2f} | "
                 f"{r['agree']:.2f} | {d['both_succeed']} / {d['both_fail']} / {r['discordant']} ({d['isaac_only']}, {d['mujoco_only']}) | {r['traj_mm_p50']} | "
                 f"{d['ball_final_mm_p50']} | {w['isaac']} / {w['mujoco']} | **{d['status'].upper()}** |")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--isaac", required=True)
    ap.add_argument("--mujoco", required=True)
    ap.add_argument("--conditions", nargs="*")
    ap.add_argument("--write")
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    res = compare(Path(a.isaac), Path(a.mujoco), a.conditions)
    if a.write:
        w = Path(a.write)
        w.mkdir(parents=True, exist_ok=True)
        for r in res:
            (w / f"P4a__{r['condition'].replace(':', '_')}.json").write_text(json.dumps(r, indent=1, default=float))
    md = markdown(res)
    if a.md:
        Path(a.md).write_text(md + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
