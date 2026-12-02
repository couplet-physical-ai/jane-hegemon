"""Gate 1's rate comparison and deep-contact audit for an L13 package batch, without editing the package (families.md 5.2).

The physics gate compares outcome and rate at 480 x 64 with 960 (and 1920 for an insertion at <= 2 mm clearance) on 4
cells per condition, and asks for the deep-contact audit. The kit already has the pieces: task.json `physics_hz`
(tasks/kit/stage.py task_rate: the episode stage's PhysicsScene rate, a whole multiple of the server's 240 Hz tick) and
LAB_DEEP_CONTACT_AUDIT (stage/deepcontact.py ENV; report-only, the lab's robots/lab_autonomy/deep_contact.py). What a
gate batch needs on top is to set the rate in the BUNDLE's copy of the package only (the package in git stays at the
lab's 480 Hz) under a content key of its own (lot L2, Dec 2 04:22Z: a 960 Hz bundle under the 480 bundle's key
overwrote its ~/jh/srcs dir on the box), and to export the audit flag in the batch's shell.

    from tasks.kit.gates import rategate as RG
    sdir, sver = B.build_src(src_dir=REPO)               # stage.box
    RG.set_bundle_rate(sdir, ["T1310"], 960)             # bundle copy only; refuses a rate the server cannot run
    content = RG.content_key(B.src_content(sver), 960)   # "<content>h960"
    cmd = RG.audit_export(True) + "python -m tasks.kit.batch ..."

    python3 -m tasks.kit.gates.rategate check T1310 960         offline: would the package's stage accept this rate?

Nothing here limits or clamps the simulation (D103): it only selects the solver rate the lab already supports.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

AUDIT_ENV = "LAB_DEEP_CONTACT_AUDIT"   # = stage/deepcontact.py ENV
LAB_RATE_LINE = "custom uint physxScene:timeStepsPerSecond = 480"   # the L12 world's lab stage (480 x 64)
GATE_RATES = (480, 960, 1920)


def check_rate(task: dict, hz: int) -> int:
    """The rate as task_rate would author it on the lab's 480 Hz stage; ValueError when the server cannot run it."""
    from tasks.kit.stage import task_rate   # noqa: PLC0415
    t = {**task, "physics_hz": int(hz)}
    if int(hz) != hz:
        raise ValueError(f"{task.get('id')}: physics_hz {hz!r} is not whole")
    task_rate(t, LAB_RATE_LINE)
    return int(hz)


def set_bundle_rate(sdir: Path, tids: list[str], hz: int | None) -> list[str]:
    """Write `physics_hz` into the bundle's copies of tasks/<TID>/task.json (never the checkout's). -> the files written.
    hz None or 480 (the lab's own rate) writes nothing."""
    if hz is None or int(hz) == 480:
        return []
    done = []
    for tid in tids:
        tj = Path(sdir) / "tasks" / tid / "task.json"
        if not tj.is_file():
            raise FileNotFoundError(f"the bundle has no tasks/{tid}/task.json")
        t = json.loads(tj.read_text())
        t["physics_hz"] = check_rate(t, int(hz))
        tj.write_text(json.dumps(t, indent=1) + "\n")
        done.append(str(tj))
    return done


def content_key(content: str, hz: int | None) -> str:
    """The bundle's content dir on the box: its own per rate (the lab's 480 keeps the plain key)."""
    return content if hz is None or int(hz) == 480 else f"{content}h{int(hz)}"


def audit_export(on: bool) -> str:
    """Shell prefix for the batch command: the deep-contact audit (report-only) when on."""
    return f"export {AUDIT_ENV}=1; " if on else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tasks.kit.gates.rategate", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="offline: would the package's stage accept this physics rate?")
    c.add_argument("tid")
    c.add_argument("hz", type=int)
    a = ap.parse_args(argv)
    repo = Path(__file__).resolve().parents[3]
    t = json.loads((repo / "tasks" / a.tid / "task.json").read_text())
    print(json.dumps({"task": a.tid, "physics_hz": check_rate(t, a.hz)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
