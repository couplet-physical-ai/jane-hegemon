"""The lanes' faithful-cooking gate (jh-l12-cookguard, lineage 12+): no night on a lab tree whose convex colliders can be
cooked more than 1 % smaller than authored.

Isaac's convex cooking only ever cooks INSIDE the authored hull (a ~0.7 mm plane tolerance, at most 64 polygons per
hull: l12-world/cookfix.md). The L12 world fixed it in the robot (openyam-bench l12-cook), the lab stage (physical-ai-lab
world-l12-cook) and the kit (nothing cooked). The lab's asset builders now re-apply the fix when they regenerate a layer
and the lab carries the guard, tools/cookcheck.py (physical-ai-lab world-l12-cookguard; pxr + numpy/scipy, seconds):
every convex collider of the composed lab stage, every asset layer and the vendored robot fails when (a) the measured
table says it needs the fix and it lacks it, (b) it is new or changed since the Isaac probe and a validated predictor
says it may cook > 1 % short, (c) its split pieces no longer tile the measured hull.

This runs that check on the lab tree the lanes use: LAB_ROOT/<the exam's lab_commit> (the git-archive tree stage.box
builds and rsyncs to every box), with the lab's python (JH_LAB_PYTHON, as scripts/era2_check.py). It is a row of
stage/conformance.py host_checks for every exam that names the lineage-12 world (world_marker.values physics_hz /
position_iterations; or world_marker.values.faithful_cook), so:
  - the boundary checklist (scripts/lineages.py boundary_checklist, D104: generation 0's conformance host rows before
    the freeze and before the start) does not freeze / start the lineage while it fails;
  - every generation's round (stage/round.py do_round -> conformance.gate) fails closed: no repair can fix a lab tree,
    so the round holds (CONFORMANCE-FAILED) and no night runs on it.
A lab tree without tools/cookcheck.py (a lab commit before world-l12-cookguard) fails the row: the check cannot vouch
for it. Report-only is not enough here (overseer, Nov 28).

  python3 -m stage.cookgate --lab <commit>     # the boundary checklist's line (LAB_ROOT/<commit>); exit 1 on a failure
  python3 -m stage.cookgate --tree <dir>       # any lab tree (a checkout, a box copy)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

LAB_ROOT = Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab"))
TIMEOUT_S = 600
KEY = "lab tree faithful cooking (tools/cookcheck.py: stage, asset layers, robot)"
_CACHE: dict = {}


def lab_python() -> str:
    return os.environ.get("JH_LAB_PYTHON", str(Path.home() / "src/physical-ai-lab/.venv/bin/python"))


def wanted(exam: dict) -> bool:
    """Lineage 12+: the exam names the L12 world (world_marker.values physics_hz / position_iterations, the same
    condition as conformance's lab-tree physics row) or asks for it by name (world_marker.values.faithful_cook)."""
    v = ((exam.get("world_marker") or {}).get("values")) or {}
    return any(k in v for k in ("physics_hz", "position_iterations", "faithful_cook"))


def run(tree: Path, timeout: int = TIMEOUT_S) -> dict:
    """The lab tree's own tools/cookcheck.py on itself, as JSON: {ok, failures, findings, counts, ...}; {"error": ...}
    when it cannot run. Cached per tree (a lab tree under LAB_ROOT is immutable once built: .jh-snapshot.json)."""
    tree = Path(tree)
    snap = tree / ".jh-snapshot.json"
    key = (str(tree.resolve()), snap.stat().st_mtime_ns if snap.exists() else None)
    if key[1] is not None and key in _CACHE:
        return _CACHE[key]
    tool = tree / "tools" / "cookcheck.py"
    if not tree.is_dir():
        return {"error": f"no lab tree at {tree} (python3 -m stage prepare builds it)"}
    if not tool.exists():
        return {"error": f"{tree} has no tools/cookcheck.py: a lab commit before physical-ai-lab world-l12-cookguard "
                         "(cherry-pick it onto the lineage's lab; jane-hegemon l12-world/cookguard.md)"}
    py = lab_python()
    if not Path(py).exists():
        return {"error": f"no lab python at {py} (JH_LAB_PYTHON): the check cannot run"}
    try:
        p = subprocess.run(["timeout", str(timeout), py, str(tool), "--root", str(tree), "--json", "-"],
                           capture_output=True, text=True, timeout=timeout + 30, stdin=subprocess.DEVNULL,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    except subprocess.TimeoutExpired:
        return {"error": f"tools/cookcheck.py did not finish in {timeout} s"}
    try:
        rep = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": f"tools/cookcheck.py rc {p.returncode}, no report: {(p.stderr or p.stdout)[-400:]}"}
    if key[1] is not None:
        _CACHE[key] = rep
    return rep


def verdict(tree: Path) -> str:
    """'ok', or why not (the conformance row's `have`)."""
    rep = run(tree)
    if "error" in rep:
        return f"error: {rep['error']}"[:600]
    if rep.get("ok"):
        return "ok"
    bad = [f for f in rep.get("findings") or [] if f.get("fail")]
    first = "; ".join(f"({f['rule']}) {f['layer']} {f['spec']}: {f['msg']}" for f in bad[:3])
    return f"FAILED: {rep.get('failures', len(bad))} convex collider(s) may cook > 1 % short: {first}"[:900]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--lab", help="a lab commit: its tree LAB_ROOT/<commit> (the lanes' tree)")
    g.add_argument("--tree", help="a lab tree directory")
    a = ap.parse_args(argv)
    tree = Path(a.tree) if a.tree else LAB_ROOT / a.lab
    v = verdict(tree)
    print(f"{KEY} on {tree}: {v}")
    return 0 if v == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
