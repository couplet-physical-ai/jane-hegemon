#!/usr/bin/env python3
"""Fleet floor check (overseer, Nov 18): while a lineage runs, compare the live rehearsal/scoring lanes of its campaign
with the lineage's planned count, and log a `capacity-incident` event into its events.jsonl when they drop below
(state "started") and when they recover (state "ended"). The console's Timing page shows the incidents.

Why: Nov 18 18:17Z the hourly fleet tick idle-swept two lane boxes in a restart gap; lineage 3 gen 1's six nights then
shared 30 lanes instead of 42 and five full rehearsals were cut at the night cap. Nothing logged it.

Plan: runs/lineage-N/capacity.json {"campaign": "jh-l1", "planned_lanes": 48} (written by the operator; absent = no
check for that lineage). Live lanes: `python3 -m fleet status --json`, the campaign's running, ready boxes' lanes.
A night is running when a rounds/<id>/night/ dir has no night.json yet and was written in the last 15 min.
Only transitions are logged (state in /data/jane-hegemon/driver/capacity-state.json). Read-only on the fleet.

Reap (Nov 19): every run first releases lane reservations whose runner is dead and whose lane is no longer alive on its
box (`python3 -m stage status --reap`). Without it a lane job that dies or is abandoned (an operator stop, a voided
draft) keeps its reservations forever: Nov 19 07:02-07:51Z lineage 3 gen 3's nights got no Isaac lane at all behind the
voided draft's 25 dead reservations. A live lane is never touched; a lane alive on its box is released on a later run.

    python3 scripts/capacity_check.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

RUNS = Path(os.environ.get("JH_RUNS", "/data/jane-hegemon/runs"))
STATE = Path(os.environ.get("JH_CAPACITY_STATE", "/data/jane-hegemon/driver/capacity-state.json"))
ACTIVE_S = 15 * 60


def iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def live_lanes(status: dict, campaign: str) -> tuple[int, list[str]]:
    """Lanes of the campaign's running, ready boxes; and the names of its boxes that are not."""
    n, down = 0, []
    for b in status.get("boxes") or []:
        if b.get("campaign") != campaign:
            continue
        if b.get("state") == "running" and b.get("ready"):
            n += int(b.get("lanes") or 0)
        else:
            down.append(str(b.get("name") or b.get("id")))
    return n, sorted(down)


def nights_running(run: Path, now: float) -> int:
    n = 0
    for d in (run / "rounds").glob("*/night"):
        if d.parent.name.startswith("_void") or (d / "night.json").exists():
            continue
        try:
            newest = max((p.stat().st_mtime for p in d.iterdir()), default=d.stat().st_mtime)
        except OSError:
            continue
        if now - newest <= ACTIVE_S:
            n += 1
    return n


def check(status: dict, runs: Path, state: dict, now: float) -> tuple[list[tuple[Path, dict]], dict]:
    """-> (events to append [(run dir, event)], new state). Pure but for reading run dirs."""
    out, new = [], {}
    for run in sorted(runs.glob("lineage-*")):
        plan = jload(run / "capacity.json")
        if not plan or (run / "ended.json").exists():
            continue
        camp, want = str(plan.get("campaign") or "jh-l1"), int(plan.get("planned_lanes") or 0)
        have, down = live_lanes(status, camp)
        nights = nights_running(run, now)
        key = run.name
        prev = state.get(key) or {}
        low = have < want
        st = jload(run / "state.json", {}) or {}
        base = {"ts": iso(now), "lineage": run.name, "gen": st.get("gen", 0), "examDigest": st.get("examDigest"),
                "event": "capacity-incident", "side": "system", "actor": "capacity", "campaign": camp,
                "lanes_live": have, "lanes_planned": want, "nights_running": nights, "boxes_down": down}
        if low and not prev.get("open"):
            out.append((run, {**base, "state": "started",
                              "summary": f"{camp}: {have} of {want} planned lanes live ({nights} night(s) running)"}))
            new[key] = {"open": True, "since": iso(now), "min_lanes": have}
        elif low:
            new[key] = {**prev, "min_lanes": min(have, int(prev.get("min_lanes", have)))}
        elif prev.get("open"):
            out.append((run, {**base, "state": "ended", "since": prev.get("since"), "min_lanes": prev.get("min_lanes"),
                              "summary": f"{camp}: back to {have} of {want} planned lanes"}))
            new[key] = {"open": False}
        else:
            new[key] = {"open": False}
    return out, new


def reserved() -> int:
    path = Path(os.environ.get("JH_FLEET_DIR", "/data/jane-hegemon/fleet")) / "stage-lanes.json"
    return len((jload(path, {}) or {}).get("lanes") or {})


REAPED: list = []   # this run's reap: reservations released (before - after, never below 0), for the run line


def reap() -> str:
    """Release dead runners' lane reservations whose lanes are gone (stage status --reap); a one-line summary."""
    before = reserved()
    r = subprocess.run([sys.executable, "-m", "stage", "status", "--reap"], capture_output=True, text=True, timeout=300,
                       stdin=subprocess.DEVNULL)
    after = reserved()
    REAPED.append(max(0, before - after))
    return f"reap: {before} -> {after} lane reservations" + ("" if r.returncode == 0 else f" (rc {r.returncode})")


def run_line(status: dict | None, runs: Path, reaped: int | None, failed: str | None = None) -> str:
    """The one dated line per run for JH_CAPACITY_LOG (jh-trace-lines, Nov 25): `[ISO] checked: live X of planned Y
    lanes, reaped N` (one `live X of planned Y lanes (lineage-N ok|LOW)` per planned running lineage)."""
    parts = []
    for run in sorted(runs.glob("lineage-*")) if status is not None else []:
        plan = jload(run / "capacity.json")
        if not plan or (run / "ended.json").exists():
            continue
        want = int(plan.get("planned_lanes") or 0)
        have, _ = live_lanes(status, str(plan.get("campaign") or "jh-l1"))
        parts.append(f"live {have} of planned {want} lanes ({run.name} {'LOW' if have < want else 'ok'})")
    rp = "?" if reaped is None else str(reaped)
    if failed:
        return f"[{iso()}] check FAILED: {failed}, reaped {rp}"
    return f"[{iso()}] checked: {'; '.join(parts) or 'no plan'}, reaped {rp}"


def write_run_line(line: str) -> None:
    path = Path(os.environ.get("JH_CAPACITY_LOG", "/data/jane-hegemon/capacity/checked.log"))
    try:
        with open(path, "a") as f:
            f.write(line + "\n")
    except OSError as e:
        print(f"[{iso()}] run line not written to {path}: {e!r}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not a.dry_run:
        try:
            print(f"[{iso()}] {reap()}")
        except Exception as e:  # noqa: BLE001 - the capacity check runs either way
            print(f"[{iso()}] reap failed: {e!r}")
    r = subprocess.run([sys.executable, "-m", "fleet", "status", "--json"], capture_output=True, text=True,
                       timeout=420, stdin=subprocess.DEVNULL)
    try:
        status = json.loads(r.stdout[r.stdout.index("{"):])
    except ValueError:
        print(f"[{iso()}] fleet status failed (rc {r.returncode}): {(r.stderr or r.stdout)[-300:]}")
        if not a.dry_run:
            write_run_line(run_line(None, RUNS, REAPED[-1] if REAPED else None, f"fleet status rc {r.returncode}"))
        return 1
    events, new = check(status, RUNS, jload(STATE, {}) or {}, time.time())
    for run, ev in events:
        print(f"[{iso()}] {run.name}: {ev['summary']}")
        if not a.dry_run:
            with open(run / "events.jsonl", "a") as f:
                f.write(json.dumps(ev) + "\n")
    if not a.dry_run:
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(new, indent=1) + "\n")
        tmp.replace(STATE)
    print(f"[{iso()}] checked: " + (", ".join(f"{k} {'LOW' if v.get('open') else 'ok'}" for k, v in new.items()) or "no plan"))
    if not a.dry_run:
        write_run_line(run_line(status, RUNS, REAPED[-1] if REAPED else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
