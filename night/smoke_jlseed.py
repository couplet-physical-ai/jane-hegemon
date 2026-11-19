"""Real-Jane smoke of a Rust seed (D56, W6 jl-seed): one full night with the real night agent (phi in the night's
sandbox, the Rust crystallizer skill, the real code gate) on a jlseed-built seed, on TRAIN shift logs only, its
rehearsals on real MuJoCo lanes, outside any lineage.

    AWS_PROFILE=exowatt-sso python -m night.smoke_jlseed --run /data/jane-hegemon/runs/smoke-jlseed \\
        --seed /data/jane-hegemon/libs/jl-seed-<sha8>-generic-rs [--campaign jh-jseed] [--step all|exam|day|night|report]

1. exam: pack/exams/lineage-4.json + night.library {lang: rust} (it already has night.gpu_train) -> RUN/exam.json, a
   temp copy (never the real lineage-4.json). Everything else as lineage 4 will run it (routing, the night rule).
2. day: lineage 3's day shifts (train split, read only: runs/lineage-3/shared/day-*) of the scenarios whose L2-off cells
   route to MuJoCo under that exam, copied to RUN/rounds/smoke/shifts/day. The night's rehearsal cells are the day's
   orders, so every rehearsal cell runs on the campaign's CPU box (no GPU box needed).
3. night: stage.round.night, the real driver (night_preflight, run_night with the bubblewrap sandbox and the real
   agent, the code gate, rehearse_fn = real lane arms with the seed as the old library), with the harness = jane/ on
   main + the seed's harness patch (the Rust crystallizer skill), as the lineage driver's RUN/seed-harness.
   Lanes, training jobs and MuJoCo lanes use --campaign only; the MuJoCo autoscaler is off (it would launch in jh-mj).
4. report: RUN/smoke-report.json (did Jane edit Rust, gate runs and step times, rehearsals, ship, LLM cost, errors).
5. gate (offline, no LLM, no box; never part of `all`): the night's code gate, as run_night builds it (the staged
   runtime the night would find, a fresh cache from its warm build, the bubblewrap sandbox, the night's shift logs,
   the seed as the base library, the recipe's tests cap), on each --gate-lib (default: the seed and Jane's last
   workspace library of the night) -> RUN/gate/<name>.json. RUN/exam.json is read as it is (never rewritten).

--relax exercises the ship path alone (ship_floor 0, no repeats, no defer gate, a 60 min night): a MuJoCo-only
rehearsal never measures the defer gate (MuJoCo rows carry no would-defer count), so under lineage 4's own rule such
a night cannot ship.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAND = "smoke"
DAY_SRC = Path("/data/jane-hegemon/runs/lineage-3/shared/day-80a1f44f4427")
HARNESS = ("AGENT.md", "settings.json", "skills/realtime/SKILL.md")


def smoke_exam(run: Path, relax: bool = False) -> Path:
    e = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
    e["night"] = {**e["night"], "library": {"lang": "rust"}}
    if relax:   # the ship path only: no repeats, ship at wins - losses >= 0, no defer gate (MuJoCo rows carry no
        # would-defer count, stage/lanes.py build_row, so a MuJoCo-only rehearsal can never pass it)
        e["night"].update(rerun_discordant=0, ship_floor=0)
        e["night"].pop("defer_gate", None)
    if not e["night"].get("gpu_train"):
        raise SystemExit("lineage-4.json has no night.gpu_train")
    e["_doc"] = "jl-seed smoke (W6): lineage-4.json + night.library; NOT a lineage exam"
    p = run / "exam.json"
    p.write_text(json.dumps(e, indent=1) + "\n")
    return p


def mujoco_scenarios(exam: dict) -> list[str]:
    from stage import routing
    scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
    return [s for s in scen if routing.route_scenario(s, False, exam.get("routing")) == "mujoco"]


def copy_day(run: Path, exam: dict) -> list[str]:
    """The day's shifts: lineage 3's train day shifts of the MuJoCo-routed scenarios (dir names P4a-<cond>-<prof>-sN)."""
    want = {s.replace("/", "-").replace(":", "_") for s in mujoco_scenarios(exam)}
    day = run / "rounds" / CAND / "shifts" / "day"
    day.mkdir(parents=True, exist_ok=True)
    got = []
    for d in sorted(DAY_SRC.iterdir()):
        if d.is_dir() and d.name.rsplit("-s", 1)[0] in want and (d / "result.json").is_file():
            spec = json.loads((d / "spec.json").read_text())
            if (spec.get("jh") or {}).get("split") != "train":
                raise SystemExit(f"{d} is not a train shift")
            if not (day / d.name).exists():
                shutil.copytree(d, day / d.name, symlinks=True)
            got.append(d.name)
    return got


def harness_dir(run: Path, seed: Path) -> Path:
    patch = Path(str(seed) + ".harness")
    h = run / "harness"
    for rel in HARNESS:
        (h / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / "jane" / rel, h / rel)
    for f in ("SKILL.md", "recipe.json"):
        (h / "skills" / "crystallizer").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(patch / "skills" / "crystallizer" / f, h / "skills" / "crystallizer" / f)
    return h


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="/data/jane-hegemon/runs/smoke-jlseed")
    ap.add_argument("--seed", required=True)
    ap.add_argument("--campaign", default="jh-jseed")
    ap.add_argument("--step", default="all", choices=["all", "exam", "day", "night", "report", "gate"])
    ap.add_argument("--gate-lib", action="append", default=[], help="(--step gate) a library dir; repeatable")
    ap.add_argument("--relax", action="store_true", help="the ship path only: ship_floor 0, no repeats, no defer gate, "
                                                       "a 60 min night")
    a = ap.parse_args(argv)
    run = Path(a.run)
    if "/runs/lineage-" in str(run):
        raise SystemExit("never under runs/lineage-*")
    run.mkdir(parents=True, exist_ok=True)
    for k in ("JH_LANE_CAMPAIGNS", "JH_MJ_LANE_CAMPAIGNS", "JH_TRAIN_CAMPAIGNS"):
        os.environ[k] = a.campaign
    seed = Path(a.seed).resolve()
    if a.step == "gate":
        os.environ["JH_EXAM"] = str(run / "exam.json")
        libs = [Path(x).resolve() for x in a.gate_lib] or [seed, run / "rounds" / CAND / "night" / "workspace" / "lib"]
        print(json.dumps(gate(run, seed, libs), indent=1, default=str))
        return 0
    os.environ["JH_EXAM"] = str(smoke_exam(run, a.relax))
    steps = {"exam", "day", "night", "report"} if a.step == "all" else {a.step}
    exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())
    t = json.loads((run / "timing.json").read_text()) if (run / "timing.json").exists() else {}
    if "day" in steps:
        t["day_shifts"] = copy_day(run, exam)
    if "night" in steps:
        from stage import mjlanes
        from stage import round as R   # reads JH_EXAM at import
        mjlanes.MjFleetView.want = lambda self, n_todo, now=None: "off (smoke: campaign boxes only)"
        h = harness_dir(run, seed)
        if a.relax:
            rp = h / "skills" / "crystallizer" / "recipe.json"
            rp.write_text(json.dumps({**json.loads(rp.read_text()), "night_max_min": 60}, indent=2) + "\n")
        day = run / "rounds" / CAND / "shifts" / "day"
        t0 = time.time()
        res = R.night(run, CAND, h, seed, day, fake=False)
        t["night_s"] = round(time.time() - t0, 1)
        print(json.dumps({k: res.get(k) for k in ("shipped", "ship_reason", "version_out", "usd", "llm_usd",
                                                  "rehearsal_usd", "library_out")}), flush=True)
    (run / "timing.json").write_text(json.dumps(t, indent=1))
    if "report" in steps:
        rep = report(run, seed, t)
        (run / "smoke-report.json").write_text(json.dumps(rep, indent=1, default=str))
        print(json.dumps(rep, indent=1, default=str)[:8000])
    return 0


def gate(run: Path, seed: Path, libs: list[Path]) -> dict:
    """The night's code gate on each library, offline (see step 5 of the module doc)."""
    from night import jlbuild as JL
    from night import sandbox as SB
    key = JL.check_key(json.loads((run / "exam.json").read_text())["night"]["library"])
    floor = Path(os.environ.get("JH_FLOOR_ROOT", "/data/floor"))
    rt = SB.stage_runtime(SB.RuntimeSources.from_settings(None), root=floor / "rt", log=print)
    recipe = json.loads((run / "harness" / "skills" / "crystallizer" / "recipe.json").read_text())
    shiftlogs = run / "rounds" / CAND / "night" / "workspace" / "shiftlogs"
    out = {}
    for i, lib in enumerate(libs):
        name = "input" if lib == seed else f"lib-{i}"   # bind paths carry no Veil word ("seed" is one)
        rust_rt = JL.find_runtime(key, lib, floor / "rt")
        if rust_rt is None:   # as run_night does: stage from the seed (the night's input library)
            rust_rt = JL.stage_runtime(key, seed, floor / "rt", log=print,
                                       warm_runner=JL.warm_with(rt, floor / "rt" / ".jl-warm-smoke", log=print))
        base = floor / f"g-smoke-{name}"
        if base.exists():
            SB.sudo_rm(base)
        base.mkdir(parents=True)
        logs = base / "logs"
        JL.pristine_logs(shiftlogs, logs)
        JL.prepare_cache(base / "cache", rust_rt / "warm" if (rust_rt / "warm").is_dir() else None)
        box = JL.bwrap_box(rt, rust_rt, base, logs)
        box.hand_over(base / "cache")
        t0 = time.time()
        g = JL.run_gate(lib, box, key, log=print, base=seed, tests_max_s=JL.tests_cap(recipe))
        g["text"] = JL.floor_text(g.get("text") or "")
        g.update(lib=str(lib), runtime=rust_rt.name, wall_s=round(time.time() - t0, 1),
                 at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        (run / "gate").mkdir(exist_ok=True)
        (run / "gate" / f"{name}.json").write_text(json.dumps(g, indent=1, default=str))
        out[name] = {k: g.get(k) for k in ("ok", "failed", "text", "steps", "wall_s", "tests", "runtime")}
        out[name]["replay_by_kind"] = (g.get("replay") or {}).get("by_kind")
        SB.sudo_rm(base)
    return out


def report(run: Path, seed: Path, t: dict) -> dict:
    rd = run / "rounds" / CAND
    nj = json.loads((rd / "night" / "night.json").read_text())
    code = nj.get("code") or {}
    out = Path(nj["library_out"])
    changed = []
    for base, new in ((seed, out),):
        for p in sorted(new.rglob("*")):
            if p.is_file() and "target" not in p.parts:
                q = base / p.relative_to(new)
                if not q.exists() or q.read_bytes() != p.read_bytes():
                    changed.append(str(p.relative_to(new)))
        for q in sorted(base.rglob("*")):
            if q.is_file() and not (new / q.relative_to(base)).exists():
                changed.append(f"(removed) {q.relative_to(base)}")
    arms = {}
    for p in sorted((rd / "arms").glob("*.json")):
        rows = json.loads(p.read_text())
        arms[p.stem] = {"cells": len(rows), "valid": sum(1 for r in rows if r.get("valid")),
                        "success": sum(1 for r in rows if r.get("valid") and r.get("success")),
                        "backends": sorted({str(r.get("backend")) for r in rows}),
                        "usd": round(sum(float(r.get("usd") or 0) for r in rows), 3)}
    return {
        "timing": t,
        "night": {k: nj.get(k) for k in ("shipped", "ship_reason", "version_out", "library_sha_in", "library_sha_out",
                                         "usd", "llm_usd", "rehearsal_usd", "gpu_usd", "wall_s", "agent_wall_s",
                                         "agent_rc", "agent_killed", "shipped_is_final", "orders", "shift_rows")},
        "usage": nj.get("usage"),
        "rehearsals": nj.get("rehearsals"),
        "gate_runs": [{k: r.get(k) for k in ("n", "ok", "failed", "error", "text", "steps", "wall_s",
                                             "artifact_sha256", "replay")} for r in code.get("runs") or []],
        "shipped_module": code.get("shipped_module"),
        "files_changed_vs_seed": changed[:200],
        "rust_changed": [c for c in changed if c.startswith("rust/") or c.startswith("(removed) rust/")],
        "arms": arms,
        "gpu_train": {k: (nj.get("gpu_train") or {}).get(k) for k in ("usd", "jobs_run", "refused", "jobs")},
        "lint": nj.get("lint"),
        "tests": nj.get("tests"),
        "hard_cap": nj.get("hard_cap"),
    }


if __name__ == "__main__":
    sys.exit(main())
