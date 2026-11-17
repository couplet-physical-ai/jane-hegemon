"""Jane-stack parity: lineage cells (scripted routine + Jane's floor hook, L1 library, L2 off, profile faults) on
MuJoCo vs the Isaac rows they already have. Not the scripted-teacher gate (sim/parity/GATE.md): the question is whether
the scripted parity result carries over once the floor hook (floor.hook:make_hook -> CrystalSupervisor -> JevSupervisor)
runs on top, given that MuJoCo has no RGB (sim/mujoco/episode.py).

    python -m sim.parity.jane plan --isaac SHIFT_DIR --conditions nominal v1:pose_far ... --seeds 960000:960003 \
        --scene-sha256 SHA --out-dir PLANS            # -> PLANS/plan-<profile>.json, one per profile
    python -m sim.mujoco.batch --plan PLANS/plan-reg.json --out RUN_REG ...   (one run dir per profile: the batch
                                                      layout is <task>/<cond>/<policy>/s<seed>, no profile)
    python -m sim.parity.jane compare --isaac SHIFT_DIR --mujoco reg=RUN_REG hard=RUN_HARD --json OUT.json [--md OUT.md]

Parity seeds (the GATE.md n >= 20 run, sim/parity/jane/GATE-n20.md): no shift dir has them, so the cells are compiled
the way a lineage compiles them and both backends run the same specs:

    python -m stage compile --scenarios P4a/<cond>/<profile> ... --seeds 962000 ... 962019 --split parity \
        --phase parity-n20 --l2 off --library-pkg LIB --harness-dir HARNESS --candidate C --lab-commit cb81121 -o SPECS
    python -m learning.eval.batch --plan SPECS ...                    (Isaac; one run dir per profile)
    python -m sim.parity.jane plan --specs SPECS --scene-sha256 SHA --out-dir PLANS      (-> the MuJoCo plans)
    python -m sim.parity.jane compare --isaac-runs reg=DIR[,DIR] hard=DIR[,DIR] --mujoco reg=DIR[,DIR] hard=... \
        --conditions ... --seeds 962000:962020 --json OUT.json --md OUT.md

SHIFT_DIR is a stage.lanes shift dir (P4a-<cond>-<profile>-s<seed>/{spec.json,result.json}, e.g. lineage-1 g0's
dev-off). The MuJoCo spec is the Isaac cell's own spec.json minus the Isaac-only transport fields (target, stage, out,
server_env, server_script): same params, chaos, hooks, jev, crystal (library, l2), floor (profile, faults, realtime).
Only cells that already have an Isaac row are planned, and seeds in other teams' sealed blocks are refused.
Stdlib only (the lab tree is needed by the episodes, not here).
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

ISAAC_ONLY = ("target", "stage", "out", "server_env", "server_script")
SEALED = ((900000, 959999),)     # bake-off held-outs, validation pool, proof, Ender: never ours
RULE = "agree >= 0.85 and |success diff| <= 0.10 over n >= 20 (sim/parity/GATE.md); n < 20 = pending"


def check_seed(seed) -> int:
    s = int(seed)
    for lo, hi in SEALED:
        if lo <= s <= hi:
            raise SystemExit(f"seed {s} lies in a sealed block {lo}-{hi} (refused)")
    return s


def cell_dir_name(cond: str, profile: str, seed: int) -> str:
    """stage.lanes' cell key: P4a-<cond with ':' -> '_'>-<profile>-s<seed>."""
    return f"P4a-{cond.replace(':', '_')}-{profile}-s{int(seed)}"


def chaos_name(cond: str) -> str:
    """exam condition -> the batch run dir's condition folder (chaos name; v1:x -> x, v2:x -> v2_x)."""
    if cond == "nominal":
        return "nominal"
    if cond.startswith("v1:"):
        return cond[3:]
    return cond.replace(":", "_")


def lane_spec(isaac_spec: dict, scene_sha256: str | None = None) -> dict:
    """A compiled cell's spec as a MuJoCo episode spec (sim.mujoco.episode): drop the Isaac transport, keep the rest
    (params, chaos, hooks, jev, crystal, floor), pin the scene. The lineage's MuJoCo lanes (stage/mjlanes.py) use this
    as is; their seeds were checked per split by the stage compiler (the train block 940100-940999 included)."""
    s = {k: v for k, v in isaac_spec.items() if k not in ISAAC_ONLY}
    if scene_sha256:
        s["expect_scene_sha256"] = scene_sha256
    s["jh"] = {**(s.get("jh") or {}), "backend": "mujoco", "isaac_cell": isaac_spec.get("cell_key")}
    return s


def mujoco_spec(isaac_spec: dict, scene_sha256: str | None = None) -> dict:
    """The Isaac cell's spec as a MuJoCo episode spec for a parity run: lane_spec, refusing sealed seeds."""
    check_seed(isaac_spec["seed"])
    if (isaac_spec.get("floor") or {}).get("cell_seed") is not None:
        check_seed(isaac_spec["floor"]["cell_seed"])
    return lane_spec(isaac_spec, scene_sha256)


def parse_seeds(spec: str) -> list[int]:
    if ":" in spec:
        a, b = spec.split(":")
        return list(range(int(a), int(b)))
    return [int(x) for x in spec.split(",")]


def plan(isaac: Path, conditions: list[str], seeds: list[int], profiles: list[str], scene_sha256: str | None) -> dict:
    out: dict[str, list] = {p: [] for p in profiles}
    missing = []
    for c in conditions:
        for p in profiles:
            for s in seeds:
                d = Path(isaac) / cell_dir_name(c, p, check_seed(s))
                if not (d / "spec.json").exists() or not (d / "result.json").exists():
                    missing.append(d.name)
                    continue
                out[p].append(mujoco_spec(json.loads((d / "spec.json").read_text()), scene_sha256))
    if missing:
        raise SystemExit(f"no Isaac row for {len(missing)} cell(s), e.g. {missing[:3]} (only existing cells are planned)")
    return out


def plan_specs(specs: list[dict], scene_sha256: str | None) -> dict:
    """Compiled lineage-cell specs (stage compile output) -> {profile: [MuJoCo spec]} (profile from floor.profile)."""
    out: dict[str, list] = {}
    for sp in specs:
        out.setdefault((sp.get("floor") or {}).get("profile") or "reg", []).append(mujoco_spec(sp, scene_sha256))
    return out


# ------------------------------------------------------------------------------------------------ compare
def summary(r: dict | None) -> dict | None:
    """What one row says about the run and the hook (crystal / floor accounting)."""
    if r is None:
        return None
    hr = r.get("hook_results") or {}
    cr = hr.get("crystal") or {}
    fl = hr.get("floor") or cr.get("floor") or {}
    att = cr.get("attempts") or []
    return {
        "valid": bool(r.get("valid")), "invalid_reason": r.get("invalid_reason"),
        "success": bool(r.get("success_referee")), "strict": bool(r.get("success_referee_strict")),
        "failure_mode": r.get("failure_mode"), "wall_s": r.get("wall_s_total") or r.get("wall_s"), "sim_s": r.get("sim_s"),
        "hooks": r.get("hooks"), "hook_error": {k: v.get("error") for k, v in hr.items() if isinstance(v, dict) and v.get("error")} or None,
        "questions": cr.get("questions"), "events": cr.get("events"), "pauses": cr.get("pauses"),
        "attempts": len(att),
        "reasons": [str(a.get("reason") or "")[:160] for a in att],
        "decisions": [((a.get("jev_next") or {}).get("action"), (a.get("jev_next") or {}).get("reflex")) for a in att
                      if a.get("jev_next")],
        "withheld_fired": [w.get("id") for w in cr.get("withheld_fired") or []],
        "library": cr.get("library"), "l2": cr.get("l2"), "llm_calls": cr.get("llm_calls"),
        "faults_applied": fl.get("faults_applied"), "profile": fl.get("profile"),
    }


def _rate(xs: list[bool]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def table(pairs: list[dict], gate: bool = True) -> dict:
    """Paired stats over cells with a valid row on both backends. gate=False (pooled / per-profile aggregates over
    several conditions): GATE.md's rule is per condition, so the status is only whether the thresholds are met."""
    ok = [p for p in pairs if p["isaac"] and p["mujoco"] and p["isaac"]["valid"] and p["mujoco"]["valid"]]
    n = len(ok)
    i = [p["isaac"]["success"] for p in ok]
    m = [p["mujoco"]["success"] for p in ok]
    both_ok = sum(a and b for a, b in zip(i, m))
    both_fail = sum((not a) and (not b) for a, b in zip(i, m))
    io = sum(a and not b for a, b in zip(i, m))
    mo = sum(b and not a for a, b in zip(i, m))
    agree = round((both_ok + both_fail) / n, 4) if n else None
    diff = round(abs(sum(m) - sum(i)) / n, 4) if n else None
    meets = bool(n and agree >= 0.85 and diff <= 0.10)
    return {"n": n, "cells": len(pairs), "isaac": {"success": _rate(i), "strict": _rate([p["isaac"]["strict"] for p in ok])},
            "mujoco": {"success": _rate(m), "strict": _rate([p["mujoco"]["strict"] for p in ok])},
            "agree": agree, "abs_diff": diff, "discordant": io + mo,
            "detail": {"both_succeed": both_ok, "both_fail": both_fail, "isaac_only": io, "mujoco_only": mo,
                       "meets_thresholds": meets,
                       "status": (("pass" if meets else "fail") if n >= 20 else "pending") if gate else "aggregate",
                       "invalid": {"isaac": sum(1 for p in pairs if not (p["isaac"] or {}).get("valid")),
                                   "mujoco": sum(1 for p in pairs if not (p["mujoco"] or {}).get("valid"))}}}


def _dirs(x) -> list[Path]:
    return [Path(d) for d in (x if isinstance(x, (list, tuple)) else str(x).split(",")) if str(d)]


def _batch_row(runs, cond: str, seed: int) -> dict | None:
    """The result.json of (cond, seed) in batch-layout run dirs (<run>/P4a/<chaos>/scripted/s<seed>): the first VALID
    row in run order (an invalid row is re-run, never scored: GATE.md), else the first invalid one, else None."""
    first = None
    for r in _dirs(runs):
        f = r / "P4a" / chaos_name(cond) / "scripted" / f"s{seed}" / "result.json"
        if f.exists():
            row = json.loads(f.read_text())
            if row.get("valid"):
                return row
            first = first or row
    return first


def compare(isaac, mujoco: dict, conditions: list[str], seeds: list[int]) -> dict:
    """isaac: a stage.lanes shift dir (Path), or {profile: batch run dir(s)}; mujoco: {profile: batch run dir(s)}."""
    pairs = []
    for c in conditions:
        for prof, run in mujoco.items():
            for s in seeds:
                if isinstance(isaac, dict):
                    ri = _batch_row(isaac.get(prof) or [], c, s)
                else:
                    di = Path(isaac) / cell_dir_name(c, prof, s)
                    ri = json.loads((di / "result.json").read_text()) if (di / "result.json").exists() else None
                rm = _batch_row(run, c, s)
                pairs.append({"cell": cell_dir_name(c, prof, s), "condition": c, "profile": prof, "seed": s,
                              "isaac": summary(ri), "mujoco": summary(rm)})
    per_cond = {c: table([p for p in pairs if p["condition"] == c]) for c in conditions}
    per_cp = {f"{c}|{pr}": table([p for p in pairs if p["condition"] == c and p["profile"] == pr])
              for c in conditions for pr in mujoco}
    per_prof = {pr: table([p for p in pairs if p["profile"] == pr], gate=False) for pr in mujoco}
    disc = [p for p in pairs if p["isaac"] and p["mujoco"] and p["isaac"]["valid"] and p["mujoco"]["valid"]
            and p["isaac"]["success"] != p["mujoco"]["success"]]
    modes = {b: Counter((p[b] or {}).get("failure_mode") for p in pairs) for b in ("isaac", "mujoco")}
    return {"rule": RULE, "pooled": table(pairs, gate=False), "per_condition": per_cond,
            "per_condition_profile": per_cp, "per_profile": per_prof,
            "profile_consistency": profile_consistency(pairs), "diagnostics": diagnostics(pairs),
            "discordant": [{k: p[k] for k in ("cell", "isaac", "mujoco")} for p in disc],
            "failure_modes": {b: dict(v) for b, v in modes.items()}, "cells": pairs}


def _p50(xs: list) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    return round(xs[len(xs) // 2], 1) if xs else None


def diagnostics(pairs: list[dict]) -> dict:
    """What the stack did on each backend x profile (valid rows only): the L1 questions it asked, pauses, the faults
    the profile applied, withheld-branch firings, hook errors, LLM calls; plus per-cell decision-sequence agreement."""
    out: dict = {}
    for b in ("isaac", "mujoco"):
        for pr in sorted({p["profile"] for p in pairs}):
            rows = [p[b] for p in pairs if p["profile"] == pr and p[b] and p[b]["valid"]]
            q, f, w = Counter(), Counter(), Counter()
            for x in rows:
                q.update({k: v for k, v in (x.get("questions") or {}).items() if isinstance(v, (int, float))})
                f.update({k: v for k, v in (x.get("faults_applied") or {}).items() if isinstance(v, (int, float))})
                w.update(set(x.get("withheld_fired") or []))
            out[f"{b}|{pr}"] = {
                "cells": len(rows), "questions": dict(q), "faults_applied": dict(f), "withheld_fired_cells": dict(w),
                "pauses": sum(int(x.get("pauses") or 0) for x in rows),
                "cells_with_pause": sum(1 for x in rows if x.get("pauses")),
                "decisions": sum(len(x.get("decisions") or []) for x in rows),
                "llm_calls": sum(int(x.get("llm_calls") or 0) for x in rows),
                "hook_errors": sum(1 for x in rows if x.get("hook_error")),
                "wall_s_p50": _p50([x.get("wall_s") for x in rows]),
                "wall_h_total": round(sum(x.get("wall_s") or 0 for x in rows) / 3600, 2)}
    ok = [p for p in pairs if p["isaac"] and p["mujoco"] and p["isaac"]["valid"] and p["mujoco"]["valid"]]
    same = sum(1 for p in ok if [tuple(d) for d in p["isaac"]["decisions"] or []] == [tuple(d) for d in p["mujoco"]["decisions"] or []])
    out["decision_sequence_same"] = {"n": len(ok), "same": same}
    return out


def profile_consistency(pairs: list[dict]) -> dict:
    """Within one backend, how often the reg and hard cells of the same (condition, seed) agree on success: the
    profile's own effect plus the backend's run-to-run noise, the yardstick for the cross-backend numbers."""
    out = {}
    for b in ("isaac", "mujoco"):
        by: dict = {}
        for p in pairs:
            x = p[b]
            if x and x["valid"]:
                by.setdefault((p["condition"], p["seed"]), {})[p["profile"]] = x["success"]
        both = [v for v in by.values() if len(v) == 2]
        same = sum(1 for v in both if len(set(v.values())) == 1)
        out[b] = {"n": len(both), "agree": round(same / len(both), 4) if both else None,
                  "differ": sorted(f"{c}/s{s}" for (c, s), v in by.items() if len(v) == 2 and len(set(v.values())) == 2)}
    return out


def md_table(res: dict) -> str:
    lines = ["| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | abs diff | "
             "both ok / both fail / discordant (I-only, M-only) | rule at this n |",
             "|---|---|---|---|---|---|---|---|"]

    def row(name: str, t: dict) -> str:
        d = t["detail"]
        meets = "meets" if d["meets_thresholds"] else "misses"
        st = {"pending": f"pending (n < 20; {meets} thresholds)", "aggregate": f"{meets} thresholds (aggregate, not a gate)"}.get(
            d["status"], d["status"].upper())
        return (f"| {name} | {t['n']} | {t['isaac']['success']} / {t['mujoco']['success']} | {t['isaac']['strict']} / "
                f"{t['mujoco']['strict']} | {t['agree']} | {t['abs_diff']} | {d['both_succeed']} / {d['both_fail']} / "
                f"{t['discordant']} ({d['isaac_only']}, {d['mujoco_only']}) | {st} |")

    for c, t in res["per_condition"].items():
        lines.append(row(c, t))
    for k, t in (res.get("per_condition_profile") or {}).items():
        c, p = k.split("|")
        lines.append(row(f"{c}, {p}", t))
    for p, t in res["per_profile"].items():
        lines.append(row(f"*all, {p}*", t))
    lines.append(row("**pooled**", res["pooled"]))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--isaac", help="a stage.lanes shift dir with the Isaac rows (or --specs)")
    p.add_argument("--specs", help="compiled specs (stage compile -o FILE) instead of a shift dir")
    p.add_argument("--conditions", nargs="+")
    p.add_argument("--seeds")
    p.add_argument("--profiles", nargs="+", default=["reg", "hard"])
    p.add_argument("--scene-sha256")
    p.add_argument("--out-dir", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--isaac", help="a stage.lanes shift dir (or --isaac-runs)")
    c.add_argument("--isaac-runs", nargs="+", help="profile=RUN_DIR[,RUN_DIR] ... (learning.eval.batch run dirs)")
    c.add_argument("--mujoco", nargs="+", required=True, help="profile=RUN_DIR[,RUN_DIR] ...")
    c.add_argument("--conditions", nargs="+", required=True)
    c.add_argument("--seeds", required=True)
    c.add_argument("--json", required=True)
    c.add_argument("--md")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        out = Path(a.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        if a.specs:
            plans = plan_specs(json.loads(Path(a.specs).read_text())["episodes"], a.scene_sha256)
        elif a.isaac and a.conditions and a.seeds:
            plans = plan(Path(a.isaac), a.conditions, parse_seeds(a.seeds), a.profiles, a.scene_sha256)
        else:
            raise SystemExit("plan needs --specs, or --isaac with --conditions and --seeds")
        for prof, eps in plans.items():
            (out / f"plan-{prof}.json").write_text(json.dumps({"episodes": eps, "source": str(a.specs or a.isaac)}, indent=1))
            print(f"{prof}: {len(eps)} episodes -> {out / f'plan-{prof}.json'}")
        return 0
    runs = dict(x.split("=", 1) for x in a.mujoco)
    if a.isaac_runs:
        isaac = {k: _dirs(v) for k, v in (x.split("=", 1) for x in a.isaac_runs)}
    elif a.isaac:
        isaac = Path(a.isaac)
    else:
        raise SystemExit("compare needs --isaac or --isaac-runs")
    res = compare(isaac, {k: _dirs(v) for k, v in runs.items()}, a.conditions, parse_seeds(a.seeds))
    res["sources"] = {"isaac": a.isaac_runs or a.isaac, "mujoco": runs}
    Path(a.json).write_text(json.dumps(res, indent=1, default=str))
    if a.md:
        Path(a.md).write_text(md_table(res))
    print(md_table(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
