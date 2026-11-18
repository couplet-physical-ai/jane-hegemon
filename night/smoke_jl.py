"""End-to-end smoke of the Rust-library night (D56, exam night.library) outside any lineage.

    AWS_PROFILE=exowatt-sso python -m night.smoke_jl --run /data/jane-hegemon/runs/smoke-jl-night --box i-... \\
        --seed-src /data/jane-hegemon/jlib-cache/night/standin-r1 [--step all|exam|stage|seed|night|report]

1. exam: pack/exams/lineage-4.json with night = {tz, hard_cap, rerun_discordant 0, ship_floor 0, library {lang: rust}}
   (the stand-in rig decides nothing; NOT a lineage exam) -> RUN/exam.json
2. stage: the Rust runtime for the seed (toolchain, vendored crates, warm cache built in the gate's sandbox)
3. seed: RUN/libs/r1 = the stand-in library built by the code gate (`--install`), replayed on train shift logs
4. night: the real driver (BwrapIsolation: user jane, bubblewrap, the night's own memory slice, the real code gate)
   on 4 train shifts at the D41 validation offsets +16..+19 (940116-940119, copied from runs/smoke-models-l4), with a
   scripted agent instead of the model: lab-check on r1 (timed), then three libraries offered to the rig in turn:
   a clippy finding (refused), a monitor answer out of shape (refused at the replay), a small general edit (passes,
   rehearsed, shipped). The stand-in rig installs both libraries on a real x86_64 box (stage.box.install_library:
   sha256 here and there, import in the box's python) and scores the new one ahead.
5. report: RUN/smoke-report.json (gate runs and step times, refusals, ship, installs and the import line)
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAND = "smoke"
DAY_SRC = Path("/data/jane-hegemon/runs/smoke-models-l4/rounds/smoke/shifts/day")
SEED_LOGS = Path("/data/jane-hegemon/runs/lineage-3/rounds/g0-jane-harness-seed/night/workspace/shiftlogs")

AGENT = r'''import json, os, re, subprocess, sys, time
from pathlib import Path
W = Path("/work")
L = W / "lib"
R = L / "rust" / "crates" / "jl-skills" / "src"
log = []
def sh(cmd, timeout=900):
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd="/work")
    log.append(f"$ {cmd}  (rc {r.returncode}, {time.time() - t0:.1f} s)\n{(r.stdout + r.stderr)[-1500:]}")
    return r
def rehearse():
    return sh("timeout 900 rehearse --all --wait-min 12", timeout=960)
sh("command -v cargo cargo-zigbuild zig; cargo --version; cargo clippy --version; echo CARGO_TARGET_DIR=$CARGO_TARGET_DIR")
sh("timeout 900 lab-check")                                   # r1 as it came: all three checks, timed
k = max(int(m.group(1)) for p in (L / "library").glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name)))
(L / "library" / f"r{k + 1}.py").write_text((L / "library" / f"r{k}.py").read_text().replace(f'"r{k}"', f'"r{k + 1}"'))
rec, lib, rsn = R / "recovery.rs", R / "lib.rs", R / "reason.rs"
rec0, lib0, rsn0 = rec.read_text(), lib.read_text(), rsn.read_text()
# 1. a clippy finding (the code builds; clippy::needless_return)
rec.write_text(rec0 + "\n/// Twice the attempt number.\n#[must_use]\npub fn twice(n: u32) -> u32 {\n    return n.saturating_mul(2);\n}\n")
rehearse()
# 2. clippy clean, but the monitor's answer is out of shape (probabilities no longer sum to 1): the replay
rec.write_text(rec0)
lib.write_text(lib0.replace("Probability::saturating(1.0 - hand.get())", "Probability::saturating(1.05 - hand.get())"))
rehearse()
# 3. a small general edit: "no straight-line path" is a reach failure on every procedure
lib.write_text(lib0)
rsn.write_text(rsn0.replace("const PHRASES: [(&str, Stage); 12] = [", "const PHRASES: [(&str, Stage); 13] = [\n    (\"straight-line\", Stage::Reach),"))
sh("timeout 900 lab-check")
rehearse()
(W / "night-report.md").write_text("# Night report (scripted)\n\n" + "\n\n".join(log))
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {"input": 1, "output": 1,
      "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.0}}}}))
'''


def smoke_exam(run: Path) -> Path:
    e = copy.deepcopy(json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text()))
    e["_doc"] = "NOT a lineage exam: the D56 Rust-night smoke (runs/smoke-jl-night), train cells at +16..+19 only."
    e["night"] = {"tz": e["night"].get("tz", "America/New_York"), "hard_cap": True, "rerun_discordant": 0,
                  "ship_floor": 0, "library": {"lang": "rust"}}
    p = run / "exam.json"
    p.write_text(json.dumps(e, indent=1))
    return p


def sh(argv: list[str], timeout: int, log: Path) -> int:
    with open(log, "a") as f:
        f.write(f"\n$ {' '.join(argv)}\n")
        f.flush()
        return subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT, timeout=timeout, cwd=REPO).returncode


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="/data/jane-hegemon/runs/smoke-jl-night")
    ap.add_argument("--box", required=True)
    ap.add_argument("--seed-src", default="/data/jane-hegemon/jlib-cache/night/standin-r1")
    ap.add_argument("--step", default="all", choices=["all", "exam", "stage", "seed", "night", "report"])
    a = ap.parse_args(argv)
    run = Path(a.run)
    if "/runs/lineage-" in str(run):
        raise SystemExit("never under runs/lineage-*")
    run.mkdir(parents=True, exist_ok=True)
    os.environ["JH_EXAM"] = str(smoke_exam(run))
    steps = {"exam", "stage", "seed", "night", "report"} if a.step == "all" else {a.step}
    seed = run / "libs" / "r1"
    py = sys.executable
    t = {}
    if "stage" in steps:
        t0 = time.time()
        rc = sh([py, "-m", "night.jlbuild", "stage", "--seed", a.seed_src, "--exam", os.environ["JH_EXAM"]], 3600,
                run / "stage.log")
        t["stage_s"] = round(time.time() - t0, 1)
        if rc:
            raise SystemExit(f"stage failed (rc {rc}): {run / 'stage.log'}")
    if "seed" in steps:
        if seed.exists():
            shutil.rmtree(seed)
        shutil.copytree(a.seed_src, seed, ignore=shutil.ignore_patterns("target", "*.so", "build.json"))
        t0 = time.time()
        gd = Path("/data/floor/jl-smoke-r1-gate")   # sandbox binds: never /data/jane-hegemon, no Veil words
        rc = sh([py, "-m", "night.jlbuild", "gate", "--lib", str(seed), "--logs", str(SEED_LOGS), "--out", str(gd),
                 "--exam", os.environ["JH_EXAM"], "--install"], 3600, run / "seed.log")
        t["seed_gate_s"] = round(time.time() - t0, 1)
        (run / "seed-gate").mkdir(exist_ok=True)
        if (gd / "gate.json").exists():
            shutil.copyfile(gd / "gate.json", run / "seed-gate" / "gate.json")
        subprocess.run(["sudo", "-n", "rm", "-rf", "--one-file-system", str(gd)], timeout=600, check=False)
        if rc:
            raise SystemExit(f"seed gate failed (rc {rc}): {run / 'seed.log'}")
    rd = run / "rounds" / CAND
    if "night" in steps:
        from night.run import run_night
        from stage import box as B
        day = rd / "shifts" / "day"
        if not day.exists():
            day.mkdir(parents=True)
            for d in sorted(DAY_SRC.glob("P4a-*")):
                shutil.copytree(d, day / d.name)
        box = B.own_box(a.box)
        installs = []

        def rehearse_fn(cells, lib, base_pkg, **kw):   # a stand-in rig: real installs + imports on a box, no lanes
            for name, d in (("new", lib), ("old", base_pkg)):
                t1 = time.time()
                try:
                    prefix = B.install_library(box, Path(d))
                    mod = json.loads((Path(d) / "library" / "build.json").read_text())["module"]
                    rc, out, err = B.bash(box, B.import_check_script(prefix, mod), 200)
                    installs.append({"arm": name, "lib": str(d), "prefix": prefix, "ok": rc == 0 and "IMPORT_OK" in out,
                                     "import": (out.strip().splitlines() or [""])[-1], "wall_s": round(time.time() - t1, 1)})
                except RuntimeError as e:
                    installs.append({"arm": name, "lib": str(d), "ok": False, "error": str(e)[:400]})
                    raise
            (run / "installs.json").write_text(json.dumps(installs, indent=1))
            return {"new": [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells],
                    "old": [{**c, "valid": True, "success": False, "strict": True, "usd": 0.0} for c in cells]}

        harness = run / "harness"
        for rel in ("AGENT.md", "skills/realtime/SKILL.md", "settings.json"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / "jane" / rel, harness / rel)
        (harness / "skills" / "crystallizer").mkdir(parents=True, exist_ok=True)
        for f in ("SKILL.md", "recipe.json"):
            shutil.copyfile(REPO / "jane" / "skills" / "crystallizer" / "rust" / f, harness / "skills" / "crystallizer" / f)
        recipe = json.loads((harness / "skills" / "crystallizer" / "recipe.json").read_text())
        recipe.update(night_max_min=40, max_rehearsals=3)
        drv = {"agent_cmd": ["/opt/py/bin/python3", "-c", AGENT], "network": False, "keep_night_dir": False,
               "lineage": run.name, "day": dt.date.today().isoformat()}
        exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())
        t0 = time.time()
        res = run_night(rd, seed, [day], harness, recipe, rehearse_fn, library_out=run / "libs" / "r2",
                        events_path=run / "events.jsonl", candidate=CAND, driver=drv, rule=exam["night"])
        t["night_s"] = round(time.time() - t0, 1)
        print(json.dumps({k: res.get(k) for k in ("shipped", "ship_reason", "version_out", "usd")}), flush=True)
    if "report" in steps:
        rep = report(run, rd, t)
        (run / "smoke-report.json").write_text(json.dumps(rep, indent=1))
        print(json.dumps(rep, indent=1)[:8000])
    return 0


def report(run: Path, rd: Path, t: dict) -> dict:
    nj = json.loads((rd / "night" / "night.json").read_text())
    seed_gate = json.loads((run / "seed-gate" / "gate.json").read_text()) if (run / "seed-gate" / "gate.json").exists() else {}
    code = nj.get("code") or {}
    ws_report = (rd / "night" / "report.md").read_text() if (rd / "night" / "report.md").exists() else ""
    return {
        "timing": t,
        "seed_gate": {k: seed_gate.get(k) for k in ("ok", "failed", "steps", "wall_s", "glibc_max", "module")},
        "night": {k: nj.get(k) for k in ("shipped", "ship_reason", "version_out", "library_sha_in", "library_sha_out",
                                         "usd", "wall_s", "agent_wall_s")},
        "rehearsals": [{k: r.get(k) for k in ("n", "status", "orders", "wins", "losses", "error")}
                       for r in nj.get("rehearsals") or []],
        "gate_runs": [{k: r.get(k) for k in ("n", "ok", "failed", "text", "steps", "wall_s", "artifact_sha256", "replay")}
                      for r in code.get("runs") or []],
        "shipped_module": code.get("shipped_module"),
        "installs": json.loads((run / "installs.json").read_text()) if (run / "installs.json").exists() else None,
        "jane_side": [b for b in ws_report.split("\n\n$ ") if "lab-check" in b[:40] or "cargo --version" in b[:80]],
        "library_git": libhistory_demo(run),
    }


def libhistory_demo(run: Path) -> dict | None:
    """The shipped r2 as scripts/libhistory.py records it (a scratch repo: smoke runs never enter library.git)."""
    import importlib.util
    lib = run / "libs" / "r2"
    if not lib.is_dir():
        return None
    spec = importlib.util.spec_from_file_location("libhistory_smoke", REPO / "scripts" / "libhistory.py")
    LH = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = LH
    spec.loader.exec_module(LH)
    repo = run / "libhistory-demo.git"
    old = {k: os.environ.get(k) for k in ("JH_LIBHISTORY_REPO", "JH_ROOT")}
    os.environ.update(JH_LIBHISTORY_REPO=str(repo), JH_ROOT=str(run / "libhistory-demo"))
    try:
        LH.ensure_repo()
        tb = LH.TreeBuild()
        tb.add_lib(lib)
        tree = tb.write()
        files = LH.git("ls-tree", "-r", "--name-only", tree).split()
        man = json.loads(LH.git("cat-file", "-p", f"{tree}:models.json"))
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return {"tree": tree, "files": files, "built": [m for m in man if m.get("built")], "n_built": tb.built}


if __name__ == "__main__":
    sys.exit(main())
