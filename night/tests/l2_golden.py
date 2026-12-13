"""Lineage 2's night, captured byte for byte (D34): the rehearsal answer Jane reads, the driver's events, the rehearsal
files, the ship decision and the README, for a recorded lineage-2 rehearsal and a whole fake night. The goldens in
data/l2-golden.json were written by the code BEFORE the lineage-3 night rule existed (origin/main 04966b7); the test
(test_rule.Lineage2Unchanged) re-captures them with today's code on the lineage-2 path (no `night` exam key) and
compares. Regenerate only for a deliberate lineage-2 change: `python -m night.tests.l2_golden --write`."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from night.run import LocalIsolation, run_night, ship_check
from night.spool import RehearsalService
from veil.tests.fixtures import make_day, make_library

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "data" / "l2-rehearsal.json"
GOLDEN = HERE / "data" / "l2-golden.json"
TIMING = ("wall_s", "t", "ts", "agent_wall_s")
RID = re.compile(r"\b\d{6}-[0-9a-f]{6}\b")   # the client's request id: the clock + a random suffix


def _strip(x):
    """Drop wall-clock fields and request ids (they differ run to run, never by code)."""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k not in TIMING}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    if isinstance(x, str):
        return RID.sub("RID", x)
    return x


def recorded_rehearsal(**svc_kw) -> dict:
    """The recorded rehearsal (84 orders, 5 W / 2 L) through the service, synchronously."""
    fx = json.loads(FIXTURE.read_text())
    tmp = Path(tempfile.mkdtemp(prefix="jh-l2g-"))
    try:
        work = tmp / "work"
        lib = make_library(work / "lib")
        (lib / "library" / "r2.py").write_text("from .r1 import *  # noqa\n")
        (lib / "library" / "test_r2.py").write_text("")
        base = make_library(tmp / "base")
        spool = tmp / "spool"
        (spool / "req").mkdir(parents=True)
        events, calls = [], []

        def fn(cells, lib_dir, base_dir, **kw):
            calls.append({"cells": len(cells), **{k: v for k, v in kw.items() if k != "deadline"}})
            return {"new": [dict(r) for r in fx["rows"]["new"]], "old": [dict(r) for r in fx["rows"]["old"]]}

        svc = RehearsalService(spool=spool, orders=fx["orders"], rehearse_fn=fn, baseline_pkg=base,
                               snap_root=tmp / "snaps", copy_in=lambda s, d: shutil.copytree(s, d, symlinks=True),
                               max_rehearsals=3, max_cells=84, work_inside=str(work), on_event=events.append, **svc_kw)
        svc._handle("r1", {"id": "r1", "library": f"{work}/lib", "orders": "all"})
        last = svc.last_ok()
        recipe = {"max_cells": 84, "ship": {"wins_minus_losses_min": 0, "full_set_frac": 1.0}}
        ships = {str(m): list(ship_check(last, 84, {**recipe, "ship": {"wins_minus_losses_min": m}}, 1)) for m in (0, 3, 4)}
        reh_file = json.dumps({"cells": last.cells, "rows": last.rows, "score": last.score}, default=str, indent=1)
        return {"resp": (spool / "resp" / "r1.json").read_text(), "status": (spool / "status.json").read_text(),
                "events": _strip(events), "rehearsal_file": reh_file, "ship": ships, "calls": calls}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fake_night(mode: str = "ship", rehearse_fn=None, **night_kw) -> dict:
    """A whole fake night (fake agent through the real client, a fake rig), normalised for wall-clock values."""
    tmp = Path(tempfile.mkdtemp(prefix="jh-l2n-"))
    try:
        run = tmp / "runs" / "lineage-2"
        rd = run / "rounds" / "c3"
        day = rd / "shifts" / "day"
        make_day(day, n=4)
        (run / "veil").mkdir(parents=True, exist_ok=True)   # a fixed salt: the same work-order numbers every run
        (run / "veil" / "work-orders.json").write_text(json.dumps({"salt": "00" * 16, "orders": {}}))
        lib_in = make_library(tmp / "libs" / "base-r1")
        harness = tmp / "cand"
        for rel in ("AGENT.md", "skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            # lineage 2's seed harness as it was frozen (04966b7), not today's jane/: the lineage-3 seed edits jane/
            (harness / rel).write_text((HERE / "data" / "l2-harness" / rel).read_text())

        def default_fn(cells, library_pkg_dir, baseline_pkg_dir, **kw):
            bad = "BAD" in (Path(library_pkg_dir) / "library" / "r2.py").read_text()
            new = [{**c, "valid": True, "success": not bad, "strict": True, "usd": 0.07} for c in cells]
            old = [{**c, "valid": True, "success": i % 2 == 0, "strict": True, "usd": 0.07} for i, c in enumerate(cells)]
            return {"new": new, "old": old}

        recipe = {"night_max_min": 5, "max_rehearsals": 2, "max_cells": 84, "ship": {"wins_minus_losses_min": 0},
                  "checker": {"backbone": "resnet18-frozen", "band": [0.05, 0.5]}}
        old_env = {k: os.environ.get(k) for k in ("JH_GEN", "JH_EXAM_DIGEST", "FAKE_MODE")}
        os.environ.update(JH_GEN="4", JH_EXAM_DIGEST="abc123", FAKE_MODE=mode)
        drv = {"floor_root": str(tmp / "floor"), "agent_cmd": [sys.executable, str(HERE / "fake_agent.py")],
               "day": "2026-11-17", "keep_night_dir": False}
        iso = LocalIsolation(test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "library", "-p", "{test}",
                                       "-t", "."])
        try:
            res = run_night(rd, lib_in, [day], harness, recipe, rehearse_fn or default_fn,
                            library_out=tmp / "libs" / "out", events_path=run / "events.jsonl", candidate="c3",
                            driver=drv, isolation=iso, **night_kw)
        finally:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        evs = [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()]
        out = rd / "night"
        ends = re.compile(r"\b\d\d:\d\d\b")
        nj = json.loads((out / "night.json").read_text())
        keep = ("shipped", "ship_reason", "usd", "llm_usd", "rehearsal_usd", "rehearsal", "rehearsals", "version_out",
                "library_sha_in", "library_sha_out", "shipped_is_final", "orders", "shift_rows", "events")
        rehs = {p.name: RID.sub("RID", p.read_text()) for p in sorted((out / "rehearsals").glob("*.json"))}
        # the client's answer as Jane read it (the fake agent pastes it into its report)
        return {"events": _strip(evs), "readme": ends.sub("HH:MM", (out / "workspace" / "README.md").read_text()),
                "system_prompt": ends.sub("HH:MM", (out / "system-prompt.md").read_text()),
                "report": RID.sub("RID", (out / "report.md").read_text()), "night_keys": sorted(nj),
                "night": _strip({k: nj.get(k) for k in keep}), "rehearsal_files": rehs, "res": res}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def capture() -> dict:
    fn = fake_night("ship")
    fn.pop("res")
    lose = fake_night("lose")
    lose.pop("res")
    return {"recorded": recorded_rehearsal(), "fake_night_ship": fn, "fake_night_lose": lose}


if __name__ == "__main__":
    got = capture()
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN}")
    else:
        print(json.dumps(got, indent=1, sort_keys=True)[:4000])
