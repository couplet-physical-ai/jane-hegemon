"""The lane runner over our GPU fleet (pack/CONTRACT.md "Lane runner API").

    rows = run_job({"id", "run_dir", "phase", "l2_on", "cells": [episode spec], "out_dir", "events_path",
                    "max_attempts": 2, "candidate", "split", "library_pkg", "harness_dir"})

A **lane** = one `learning.eval.batch --lanes 1` process on a box (one Isaac server at a time, a fresh one per
episode), fed a few cells, launched detached with setsid. Its pid is the setsid leader in ~/jane-lanes/<lane>/pid and
it keeps ~/jane-lanes/<lane>/progress = {units, unit: "episode", expected_per_h, ts} current (a box-side loop), so the
fleet's status / idle-sweep count it as our live work and measure its throughput.

- Dispatch: cells go to ready own boxes (prepared: ~/jh/READY.json at the job's lab commit, EBS hydrated) by free
  lanes = fleet capacity `lanes_fit` (status.json, refreshed when stale) minus every lane our ledger already holds on
  the box. Per-box accounting and the fleet-wide L2-on cap (default 12; operator file fleet/l2on-cap.json, 44 since Nov 17) are
  reservations under flock: /data/jane-hegemon/fleet/stage-lanes.json and /data/jane-hegemon/fleet/l2on.json.
  Several jobs (one per candidate, threads or processes) share boxes safely through them.
- Starved boxes (status.json `rebalance`) get no new lanes, and the advised number of lanes is stopped there (once per
  box per window, coordinated in the ledger); their unfinished cells go back to the queue.
- A lost box (gone from the fleet: spot interruption, stopped, terminated; or unreachable for 5 min) or a dead lane:
  its unfinished cells go back to the queue (invalid is not failure; no attempt is charged).
- Finished episode dirs are pulled (bounded rsync) to out_dir/<cell_key>/; an invalid episode is retried once on
  another lane (another box when one has room); the earlier attempt moves to out_dir/_attempts/.
- Events (job.events_path, JSON lines): shift-started {candidate, split, phase, cell, lane, box} when the episode
  starts on the box, shift-scored {..., success, strict, llm_calls, l1_ms_p95, usd, valid} when it is pulled.
- Resumable: re-running the same job id reuses pulled results, re-adopts its lanes still in flight (ledger), and
  runs only what is missing.
- Speed levers (D63, lineage 4+; env flags scripts/lineage.sh sets for N >= 4, unset = exactly the old behaviour):
  JH_REHEARSAL_FIRST=1 a scored arm (dev / guard / held-out) leaves freed lanes to a night's rehearsal that is waiting
  for one (fleet/rehearsal-waiting.json; at most 90 s per freed lane); JH_TAIL_PACK=1 one cell per lane once a job's
  undispatched cells are <= 20 % of it; JH_TAIL_DUP=1 a scored L2-off Isaac arm's last running cells get a duplicate
  lane on another box that is used ONLY when the original's lane is lost (the attempt today's rule would start anyway,
  started early), never by finish order; a duplicate's own result is never read otherwise. JH_DEV_SPECULATE=1 (D64)
  a job with the key `speculative` (stage/round.py's speculative dev arm) runs at the lowest priority: one cell per
  lane, never while any other job of its backend waits for a lane (every non-speculative job marks itself in
  fleet/lanes-waiting.json), never an autoscale request, no tail duplicates; a started cell always runs to its end
  (no preemption: a killed-and-requeued cell would favour short episodes); its promote file makes it an ordinary
  arm, its cancel file ends it (lanes stopped, nothing read).
- First among scored arms (D105, lineage 10+; job key `lanes_first`, set by stage.round eval --lanes-first, which the
  pack passes only for the champion repeat's arms under the exam key champion_repeat.lanes = "first"; absent = exactly
  the old dispatch): such a job marks itself in fleet/first-waiting.json while it has cells and no free lane (`why`
  "lanes") or no fleet-wide L2-on slot (`why` "l2cap"), and every OTHER scored arm (dev / guard / held-out) of its
  backend leaves freed lanes (an L2-on arm: also freed L2-on slots) to it, for at most YIELD_MAX_S while they stay
  free (a first job that cannot use them never starves anyone), and starts no tail duplicate meanwhile. Order:
  a night's rehearsal (JH_REHEARSAL_FIRST; the first job yields to it like any scored arm), then the first job, then
  the other scored arms, then a speculative arm (it waits for every marked job). A running cell is never preempted.
  A rehearsal (scripts/rehearse.py) honours only its own first jobs' marks, a lineage only the lineage's (`scope`);
  the reference arm neither marks nor yields.
- Night lane reserve (overseer ruling 2, Nov 30; lineage 12+, code default on, stage/nightreserve.py; no env flag, so
  no unit restart): while a night of the job's lineage is in flight (RUN/night-slots.json `running`), a non-night job
  (all but a night's rehearsal legs and repeats: day, dev, guard, the champion repeat, the speculative pair, another
  round's basefill, tail duplicates) starts no new
  lane on a box of the night's rehearsal GPU kind that would leave fewer than R of those lanes free or held by night
  jobs (R = fleet/night-reserve.json `lanes`, default 84 = the exam night max_cells, never above their live lane count;
  checked under the ledger flock, so it holds fleet-wide across rounds and processes). A night's own jobs ignore it, a
  running cell is never stopped, and with no night in flight nothing changes. Like D63/D64/D105 it moves only WHEN a
  cell starts, never which cells run, their seeds, libraries, rules or what a cell computes. Kill switch:
  fleet/night-reserve.json {"off": true}. The reference arm and scripts/rehearse.py keep their behaviour.

Rows: {scenario, seed, rep, cell_key, valid, success (success_referee), strict (success_referee_strict), llm_calls
(Jev L2 questions + Jane realtime calls: floor's hook_results.crystal.llm_calls), jev_calls, l1_ms_p95, realtime_calls, wall_s (episode), lane_s (claim to
result, incl. the server boot), box, gpu, usd (box $/h x lane_s / the box's lane slots + floor realtime_usd), usd_box,
usd_realtime, attempts, invalid_reason, failure_mode, phase}.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import math
import os
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from fleet import config as fconfig
from fleet import state as fstate

from . import blowupcheck as BC
from . import deepcontact as DCA
from . import deepflag as DF
from . import wristguard as WGD
from . import box as B
from . import cellpkg as CP
from floor import epsandbox as ES
from . import wallcap as WC
from . import gpukind as GK
from . import safekill as SK
from . import exam
from . import laneweight as LW
from . import nightreserve as NR

L2ON_CAP = 12
PORT0, PORT_SPAN = 8900, 100
PORT_COOLDOWN_S = 120
EXPECTED_EPISODE_S = float(os.environ.get("JH_EXPECTED_EPISODE_S", "300"))   # measured ~200-215 s per lane, 4 lanes on g7e.4xlarge
CELLS_PER_LANE = int(os.environ.get("JH_CELLS_PER_LANE", "2"))
POLL_S = float(os.environ.get("JH_POLL_S", "30"))
EPISODE_TIMEOUT_S = 3600
STALL_S = int(os.environ.get("JH_STALL_S", "600"))   # an episode log silent this long = wedged (box-side watchdog)
LOST_AFTER_S = 300
MAX_LOST = 3
STATUS_MAX_AGE_S = 600
SCORED_SPLITS = ("dev", "guard", "heldout")
REHEARSAL_WAIT_FRESH_S = 2 * POLL_S + 30   # a waiting rehearsal re-marks itself every poll
YIELD_MAX_S = 90                           # a scored arm yields freed lanes at most this long (never starves)
FIRST_KEY = "lanes_first"                  # job key: first among scored arms (the champion repeat, D105; lineage 10+)
TAIL_PACK_FRAC = 0.2
TAIL_DUP_FRAC = 0.1
CAPACITY_FRESH_S = fconfig.CAPACITY_FRESH_S
REBALANCE_WINDOW_S = fconfig.STARVED_WINDOW_S
TUNNEL_PORT = 18443
PREFLIGHT_TTL_S = 1200
GATEWAY_HOST = "llm.example.internal"
PULL_EXCLUDE = ("server_*.log", "*.mp4")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] lanes: {msg}", file=sys.stderr, flush=True)


def fleet_dir() -> Path:
    return Path(fconfig.fleet_dir())


def ledger_path() -> Path:
    return fleet_dir() / "stage-lanes.json"


def l2on_path() -> Path:
    return fleet_dir() / "l2on.json"


def iso(ts: float | None = None) -> str:
    t = time.time() if ts is None else ts
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int((t % 1) * 1000):03d}Z"


# ------------------------------------------------------------------------------------------------ flock'd json files
@contextlib.contextmanager
def locked_json(path: Path, empty: dict):
    """Exclusive flock + read-modify-write (atomic rename) of a small JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            data = json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            data = json.loads(json.dumps(empty))
        for k, v in empty.items():
            data.setdefault(k, json.loads(json.dumps(v)))
        yield data
        tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, path)


def read_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, ValueError):
        return default


def runner_id() -> dict:
    return {"host": socket.gethostname(), "pid": os.getpid(), "start": _proc_start(os.getpid())}


def _proc_start(pid: int) -> str | None:
    try:
        s = Path(f"/proc/{pid}/stat").read_text()
        return s[s.rindex(")") + 2:].split()[19]
    except (OSError, IndexError):
        return None


def runner_alive(r: dict | None) -> bool:
    """Is the runner that holds a reservation still alive? (other hosts: assumed alive; pid reuse: start time)."""
    if not r:
        return False
    if r.get("host") != socket.gethostname():
        return True
    if SK.alive(r["pid"]) is False:   # gone, or a pid <= 1 / not an integer (os.kill(-1, 0) would "succeed")
        return False
    return r.get("start") is None or _proc_start(int(r["pid"])) == r.get("start")


def rehearsal_tag() -> str | None:
    """scripts/rehearse.py only (D106): the rehearsal's --out while JH_REHEARSE_BOXES is set, else None. A rehearsal on
    shared era2 boxes counts only its own ledger lanes against its booking (other tenants' lanes are theirs: era2_box.py
    bookings keep the box within capacity); without the knob every count is as before."""
    return (os.environ.get("JH_REHEARSE_OUT") or "?") if os.environ.get("JH_REHEARSE_BOXES") else None


# scripts/rehearse.py (D106): a rehearsal takes an L2-on slot only while this many of the fleet-wide cap stay free, so a
# running lineage always wins the gateway's L2-on slots (Nov 24: lineage 9 hit the cap of 44 while a rehearsal held 2)
REHEARSE_L2_MARGIN = int(os.environ.get("JH_REHEARSE_L2_MARGIN") or 12)


# Operator key for a lineage's reference arm only (D83, stage/refarm.py): JH_REFERENCE_ARM_BOXES="i-a:3" or "@FILE" (JSON
# {box: lanes}) = the lanes era2_box.py bookings hold on shared Era-2 boxes. Honoured only after stage.refarm.run
# called allow_reference_boxes(work) for a work dir under /data/jane-hegemon/reference/runs (process-local: never
# inherited, never a lineage's round); anywhere else the key raises. Under it the arm uses only those boxes, counts
# only its own lanes there, runs on the box's ADDITIONAL lab tree ~/jh/lab/<commit> (never re-prepares the box or
# touches READY.json), never marks itself waiting fleet-wide, never yields, rebalances or duplicates. Its rows are
# ordinary rows (no rehearsal tag anywhere).
REF_ARM_BOXES = "JH_REFERENCE_ARM_BOXES"
_REF_ARM_WORK: str | None = None


class ReferenceBoxesRefused(RuntimeError):
    pass


def allow_reference_boxes(work) -> None:
    """stage.refarm.run only: let JH_REFERENCE_ARM_BOXES act in this process for the reference arm's work dir."""
    global _REF_ARM_WORK
    root = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
    w = Path(work).resolve()
    ref_runs, runs = (root / "reference" / "runs").resolve(), (root / "runs").resolve()
    if ref_runs not in w.parents or w == runs or runs in w.parents:
        raise ReferenceBoxesRefused(f"{REF_ARM_BOXES}: work dir {w} is not under {ref_runs}")
    if os.environ.get("JH_REHEARSE_BOXES"):
        raise ReferenceBoxesRefused(f"{REF_ARM_BOXES} and JH_REHEARSE_BOXES together")
    _REF_ARM_WORK = str(w)


def reference_tag() -> str | None:
    """'refarm:<work>' while the reference arm runs on its booked boxes (JH_REFERENCE_ARM_BOXES), else None."""
    if not os.environ.get(REF_ARM_BOXES):
        return None
    if _REF_ARM_WORK is None:
        raise ReferenceBoxesRefused(f"{REF_ARM_BOXES} is set outside stage.refarm's reference arm")
    return f"refarm:{_REF_ARM_WORK}"


def reference_boxes() -> dict[str, int] | None:
    v = os.environ.get(REF_ARM_BOXES, "")
    if not v:
        return None
    reference_tag()   # raises outside the reference arm
    if v.startswith("@"):
        try:
            return {str(k): int(n) for k, n in json.loads(Path(v[1:]).read_text()).items()}
        except (OSError, ValueError):
            return {}
    return {k.strip(): int(n) for k, n in (x.split(":") for x in v.split(",") if x)}


def booked_boxes() -> dict[str, int] | None:
    """The era2_box.py-booked lanes this runner may use (a rehearsal's or the reference arm's), else None."""
    only = rehearsal_boxes()
    return only if only is not None else reference_boxes()


def lane_counts(e: dict) -> bool:
    tag = rehearsal_tag()
    if tag is not None:
        return e.get("rehearsal") == tag
    rt = reference_tag()
    return rt is None or e.get("refarm") == rt


def rehearsal_boxes() -> dict[str, int] | None:
    """JH_REHEARSE_BOXES: "i-a:4,i-b:2", or "@FILE" (a JSON {box: lanes} re-read on every call, so the rehearsal can
    add a booking while its arms run). Refused outside a rehearsal (raises)."""
    v = os.environ.get("JH_REHEARSE_BOXES", "")
    if not v:
        return None
    from stage import rehearsecap as RC  # noqa: PLC0415
    RC.guard(None, "JH_REHEARSE_BOXES")
    if v.startswith("@"):
        try:
            return {str(k): int(n) for k, n in json.loads(Path(v[1:]).read_text()).items()}
        except (OSError, ValueError):
            return {}
    return {k.strip(): int(n) for k, n in (x.split(":") for x in v.split(",") if x)}


class Ledger:
    """Per-box lane accounting + the fleet-wide L2-on cap. Lock order: stage-lanes.json, then l2on.json."""

    EMPTY = {"lanes": {}, "rebalanced": {}}
    EMPTY_L2 = {"cap": L2ON_CAP, "lanes": {}}

    def __init__(self, path: Path | None = None, l2_path: Path | None = None, cap: int = L2ON_CAP):
        self.path, self.l2_path, self.cap = path or ledger_path(), l2_path or l2on_path(), cap
        self._tl = threading.local()   # this thread's last reserve() refusal reason ("reserve": the night lane reserve)

    def last_refusal(self) -> str | None:
        return getattr(self._tl, "why", None)

    def cap_now(self) -> int:
        """The fleet-wide L2-on cap: the operator file l2on-cap.json {"cap": N, "why": ...} next to the ledger when it
        exists (read on every reservation, so the cap moves without restarting runners), else the constructor's."""
        f = self.l2_path.with_name("l2on-cap.json")
        with contextlib.suppress(Exception):
            return max(0, int(json.loads(f.read_text())["cap"]))
        return self.cap

    @contextlib.contextmanager
    def both(self):
        with locked_json(self.path, self.EMPTY) as led, locked_json(self.l2_path, self.EMPTY_L2) as l2:
            l2["cap"] = self.cap_now()
            yield led, l2

    def snapshot(self) -> tuple[dict, dict]:
        return read_json(self.path, dict(self.EMPTY)), read_json(self.l2_path, dict(self.EMPTY_L2))

    def box_lanes(self, box_id: str) -> int:
        led, _ = self.snapshot()
        return sum(1 for e in led.get("lanes", {}).values() if e.get("box") == box_id)

    def reserve(self, job_id: str, name: str, box_id: str, l2_on: bool, capacity: int, cells: list[str],
                dup: bool = False, weight: int = 1, particle_cap: int | None = None,
                night_reserve: dict | None = None, night: bool | None = None) -> int | None:
        """Atomically reserve one lane on box_id; None when the box is full or (l2_on) the fleet-wide L2-on cap is hit.
        Returns the lane's port. `dup` (JH_TAIL_DUP, lineage 4+): a tail duplicate's lane, marked so that a restarted
        runner never adopts it as a normal lane. `weight` (Era 2, stage/laneweight.py): the lane takes that many of the
        box's slots; `particle_cap`: at most that many lanes of weight > 1 on the box. Weight 1 (every Era-1 lane) is
        the old count exactly, and its ledger entry has no `w`. `night_reserve` (stage/nightreserve.py, a non-night job
        of lineage 12+ while a night is in flight): None when the lane would leave fewer than R of the night's pool lanes
        free or held by night jobs (last_refusal() "reserve"); None (every other caller): exactly as before. `night`
        (lineage 12+ jobs only): the entry's `night` mark (a night job's lane or not); None: no key, as before."""
        self._tl.why = None
        with self.both() as (led, l2):
            on_box = [e for e in led["lanes"].values() if e.get("box") == box_id]
            mine = [e for e in on_box if lane_counts(e)]   # a rehearsal: only its own lanes (else on_box, as before)
            w = max(1, int(weight))
            if sum(int(e.get("w", 1)) for e in mine) + w > capacity:
                return None
            if w > 1 and particle_cap is not None and sum(1 for e in mine if int(e.get("w", 1)) > 1) >= particle_cap:
                return None
            if night_reserve is not None and NR.refuses(led["lanes"], box_id, w, night_reserve):
                self._tl.why = "reserve"
                return None
            if night_reserve is not None and NR.holds(led["lanes"], box_id, night_reserve, time.time(), runner_alive):
                self._tl.why = "hold"   # night box hold (JH_NIGHT_BOX_HOLD): a night lane runs on this box
                return None
            if l2_on and len(l2["lanes"]) >= l2["cap"]:
                return None
            if l2_on and rehearsal_tag() is not None and len(l2["lanes"]) >= l2["cap"] - REHEARSE_L2_MARGIN:
                return None   # a rehearsal's L2-on lane leaves the last slots of the fleet-wide cap to the lineages
            used = {e.get("port") for e in on_box}
            # Nov 17: a port reused right after its lane was released hit "network server failed to start" (the old
            # server still bound): ports cool down for PORT_COOLDOWN_S on their box before reuse
            now = time.time()
            used |= {int(k.split(":")[1]) for k, t in (led.get("cooling") or {}).items()
                     if k.startswith(f"{box_id}:") and now - t < PORT_COOLDOWN_S}
            port = next((p for p in range(PORT0, PORT0 + PORT_SPAN) if p not in used), None)
            if port is None:
                return None
            ent = {"job": job_id, "box": box_id, "l2_on": bool(l2_on), "port": port, "ts": int(time.time()),
                   "runner": runner_id(), "cells": list(cells)}
            if dup:
                ent["dup"] = True
            if night is not None:
                ent["night"] = bool(night)
            if w != 1:
                ent["w"] = w
            if rehearsal_tag() is not None:
                ent["rehearsal"] = rehearsal_tag()
            elif reference_tag() is not None:
                ent["refarm"] = reference_tag()
            led["lanes"][name] = ent
            if l2_on:
                l2["lanes"][name] = {"job": job_id, "box": box_id, "ts": ent["ts"], "runner": ent["runner"]}
            return port

    def release(self, name: str) -> None:
        with self.both() as (led, l2):
            e = led["lanes"].pop(name, None)
            l2["lanes"].pop(name, None)
            if e and e.get("port"):   # the lane's Isaac server may still be shutting down on that port
                cool = led.setdefault("cooling", {})
                cool[f"{e.get('box')}:{e['port']}"] = int(time.time())
                now = time.time()
                for k in [k for k, t in cool.items() if now - t > 3 * PORT_COOLDOWN_S]:
                    cool.pop(k, None)

    def adopt(self, job_id: str) -> dict:
        """Take over this job's lanes left by an earlier runner (same job id): {lane: entry}."""
        me = runner_id()
        with self.both() as (led, l2):
            out = {}
            for name, e in led["lanes"].items():
                if e.get("job") == job_id:
                    e["runner"] = me
                    if name in l2["lanes"]:
                        l2["lanes"][name]["runner"] = me
                    out[name] = dict(e)
            return out

    def l2_count(self) -> int:
        return len(self.snapshot()[1].get("lanes", {}))

    def undup(self, name: str) -> None:
        """A tail duplicate adopted as its cell's lane (JH_TAIL_DUP): from now on a normal lane of its job."""
        with self.both() as (led, _):
            if name in led["lanes"]:
                led["lanes"][name].pop("dup", None)

    def claim_rebalance(self, box_id: str, now: float) -> bool:
        """One rebalance action per starved box per window, whichever runner sees it first."""
        with self.both() as (led, _):
            last = led["rebalanced"].get(box_id) or 0
            if now - last < REBALANCE_WINDOW_S:
                return False
            led["rebalanced"][box_id] = int(now)
            return True


# ------------------------------------------------------------------------------------------------ the fleet view
class FleetView:
    """Ready boxes and their capacity, from the fleet controller's status.json (refreshed when stale, one refresher at a
    time) + state.json. Own boxes only for lanes (guests get no gateway tunnel and no prepare)."""

    def __init__(self, refresh: bool = True, campaigns: str | None = None, box_class: str = "gpu"):
        self.refresh = refresh
        self._last_refresh = 0.0
        # only the campaigns this runner may use (default jh-l1): other campaigns' boxes (e.g. jh-parity, a worker's
        # dedicated box) are never dispatched to; "*" allows all. Only boxes of this class (gpu: Isaac lanes; cpu:
        # MuJoCo lanes, stage/mjlanes.py): an Isaac lane never lands on a CPU box, nor a MuJoCo lane on a GPU box.
        self.campaigns = campaigns
        self.box_class = box_class

    def status(self) -> dict:
        p = fleet_dir() / "status.json"
        st = read_json(p, {})
        age = time.time() - float(st.get("ts") or 0)
        if self.refresh and age > STATUS_MAX_AGE_S and time.time() - self._last_refresh > STATUS_MAX_AGE_S:
            self._last_refresh = time.time()
            self._refresh()
            st = read_json(p, st)
        return st

    def _refresh(self) -> None:
        lk = open(fleet_dir() / "stage-status.lock", "a")
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lk.close()
            return
        try:
            subprocess.run(["timeout", "600", sys.executable, "-m", "fleet", "status", "--json", "--no-quota"],
                           cwd=str(B.REPO), capture_output=True, text=True, timeout=630, stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError) as e:
            log(f"fleet status refresh failed: {e!r}")
        finally:
            lk.close()

    def boxes(self) -> list[dict]:
        """[{id, ip, name, type, region, usd_h, lanes_fit, lanes_ours, ready, starved}] for our running, gated boxes."""
        st = self.status()
        fs = fstate.load()
        now = time.time()
        out = []
        camps = {c for c in (self.campaigns or os.environ.get("JH_LANE_CAMPAIGNS", "jh-l1")).split(",") if c}
        # scripts/rehearse.py only (D106): JH_REHEARSE_BOXES="i-a:4,i-b:2" = the lanes its era2_box.py bookings hold on
        # shared boxes; only these boxes, at most that many lanes each. Refused outside a rehearsal (raises)
        only = booked_boxes()   # or the reference arm's own booked lanes (JH_REFERENCE_ARM_BOXES, stage/refarm.py)
        for b in st.get("boxes") or []:
            if only is not None and b.get("id") not in only:
                continue
            rec = (fs.get("boxes") or {}).get(b.get("id")) or {}
            if not rec or not rec.get("active", True):
                continue
            if only is None and "*" not in camps and (rec.get("campaign") or b.get("campaign")) not in camps:
                continue
            if fconfig.box_class(b.get("type") or rec.get("type")) != self.box_class:
                continue
            if b.get("state") != "running" or not b.get("ready") or rec.get("state") != "running":
                continue
            cap = b.get("capacity") or {}
            fresh = cap and now - float(st.get("ts") or 0) <= CAPACITY_FRESH_S
            fit = cap.get("lanes_fit") if fresh else None
            if fit is None:
                fit = rec.get("lanes_fit") if rec.get("capacity_ts") and now - rec["capacity_ts"] <= CAPACITY_FRESH_S else None
            if fit is None:
                fit = rec.get("lanes") or fconfig.lanes_for(b.get("type") or "")
            if only is not None:
                fit = min(int(fit), only[b["id"]])
            out.append({"id": b["id"], "ip": rec.get("ip") or b.get("ip"), "name": b.get("name") or b["id"],
                        "type": b.get("type"), "region": b.get("region"), "usd_h": b.get("usd_h") or rec.get("usd_h") or 0.0,
                        "lanes_fit": int(fit), "lanes_ours": int(cap.get("lanes_ours") or 0) if fresh and only is None else 0,
                        "starved": bool((b.get("throughput") or {}).get("starved")) and bool(b.get("tenants")),
                        "tenants": list(b.get("tenants") or []), "role": "own"})
        return out

    def rebalance(self) -> list[dict]:
        """Starvation advice only for boxes that actually have another tenant. On a box that is ours alone a slow
        window means long episodes (an obstacle_mid_reach shift runs 15-30 min), not starvation; moving a lane there
        only restarts its episode elsewhere (Nov 17: 5+ cells restarted from zero this way)."""
        st = self.status()
        tenants = {b["id"]: b.get("tenants") for b in st.get("boxes") or []}
        return [r for r in (st.get("rebalance") or []) if tenants.get(r.get("from"))]

    def box_any(self, box_id: str) -> dict | None:
        """A box we may still have lanes on even if it is not dispatchable now (gate re-run, not ready): running in
        the fleet state with an ip. None = it left the fleet (stopped, terminated, spot interruption)."""
        rec = (fstate.load().get("boxes") or {}).get(box_id) or {}
        if not rec.get("active", True) or rec.get("state") != "running" or not rec.get("ip"):
            return None
        return {"id": box_id, "ip": rec["ip"], "name": rec.get("name") or box_id, "type": rec.get("type"),
                "region": rec.get("region"), "usd_h": rec.get("usd_h") or 0.0, "lanes_fit": 0, "lanes_ours": 0,
                "starved": False, "role": "own"}

    @staticmethod
    def box_obj(b: dict) -> B.Box:
        return B.Box(id=b["id"], ip=b["ip"], name=b.get("name") or b["id"], region=b.get("region") or "",
                     type=b.get("type") or "", usd_h=b.get("usd_h"))


# ------------------------------------------------------------------------------------------------ box-side operations
PROBE = r'''
import json, os
Q = json.loads(QJSON)
#DIGEST_PY#
H = os.path.expanduser("~")
def alive(pid):
    if pid <= 1:   # signal hygiene (stage/safekill.py, inline: no repo here): os.kill(-1|0, 0) "succeeds"
        return False
    try:
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
def mt(p):
    try:
        return os.stat(p).st_mtime
    except Exception:
        return None
out = {"hydrated": os.path.exists(H + "/.jh-hydrated"), "lanes": {}, "srcs": {}}
try:
    out["ready"] = json.load(open(H + "/jh/READY.json"))
except Exception:
    out["ready"] = None
try:
    for c in os.listdir(H + "/jh/srcs"):   # content-addressed bundles: their import records (box.sync_src)
        try:
            r = json.load(open(H + "/jh/srcs/" + c + "/IMPORTS.json"))
            out["srcs"][c] = {k: r.get(k) for k in ("version", "lab_commit", "imports", "scene_sha256", "render", "ready")
                              if k in r}
        except Exception:
            pass
except Exception:
    pass
out["labs"] = {}
try:
    for c in os.listdir(H + "/jh/lab"):   # lab trees and their snapshot commit (the reference arm's additional tree)
        try:
            out["labs"][c] = {"repo_commit": json.load(open(H + "/jh/lab/" + c + "/.jh-snapshot.json")).get("repo_commit")}
        except Exception:
            pass
except Exception:
    pass
for name, ln in Q.items():
    run = ln["run"].replace("~", H, 1)
    try:
        pid = int(open(H + "/jane-lanes/" + name + "/pid").read().split()[0])
    except Exception:
        pid = None
    try:
        ex = open(run + "/EXIT").read().strip()
    except Exception:
        ex = None
    cells = {}
    for key, rel in ln["cells"].items():
        d = run + "/" + rel
        cells[key] = {"claim": mt(d + "/.claim"), "spec": mt(d + "/spec.json"), "result": mt(d + "/result.json")}
        if (ln.get("digest") or ln.get("dca")) and cells[key]["result"]:   # lineage 12+ (blowup_check): the server-log digest
            try:   # 3 under blowup_check v2; dca: + the deep-contact audit's lines (exam deep_contact_audit)
                jh_digest(d, ver=ln["digest"] if type(ln.get("digest")) is int else 2, **({"dca": True} if ln.get("dca") else {}))
            except Exception as e:
                cells[key]["digest_error"] = repr(e)[:200]
    out["lanes"][name] = {"pid": pid, "alive": bool(pid) and alive(pid), "exit": ex, "cells": cells}
print("JHPROBE=" + json.dumps(out))
'''

PROBE = PROBE.replace("#DIGEST_PY#", BC.DIGEST_PY.strip("\n"))

# Stop OUR lanes by recorded pid only: the setsid leader in ~/jane-lanes/<lane>/pid (its process group) and the
# lane's Isaac servers (run/servers/*.pid, their own process groups), after checking they belong to us. Plus every
# process of the lane's own session below its leader, each by its exact pid, collected before anything is signalled:
# GNU `timeout` puts itself in a new process group, so killpg(leader) never reached `timeout <batch>` and the batch
# under it (nor an episode's `timeout`); the batch then booted a new server and ran the lane's next cell after its
# night had ended (D42 cutoff, D67 smoke, Nov 19). The session bound keeps a box service the lane started (the look
# server, its own session) out of it.
STOP = r'''
import glob, json, os, signal, time
Q = json.loads(QJSON)
H = os.path.expanduser("~")
def stat(pid):
    try:
        s = open("/proc/%d/stat" % pid).read()
        f = s[s.rindex(")") + 2:].split()
        return int(f[1]), int(f[3])   # ppid, session
    except Exception:
        return None
def session_tree(leader):
    """The leader's descendants in its own session (ppid links read once, before any signal)."""
    me = stat(leader)
    if me is None:
        return []
    sid, kids = me[1], {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            st = stat(int(d))
            if st is not None and st[1] == sid:
                kids.setdefault(st[0], []).append(int(d))
    out, todo = [], [leader]
    while todo:
        p = todo.pop()
        for c in kids.get(p, []):
            if c not in out:
                out.append(c)
                todo.append(c)
    return out
def alive(pid):
    if pid <= 1:   # signal hygiene (stage/safekill.py, inline: no repo here): os.kill(-1|0, 0) "succeeds"
        return False
    try:
        os.kill(pid, 0)
        st = open("/proc/%d/stat" % pid).read()
        return st[st.rindex(")") + 2] != "Z"
    except Exception:
        return False
def pids(name, run):
    out = []
    for pf in [H + "/jane-lanes/" + name + "/pid"] + sorted(glob.glob(run + "/servers/*.pid")):
        try:
            out.append(int(open(pf).read().split()[0]))
        except Exception:
            pass
    return out
ME, MYPG = os.getpid(), os.getpgid(0)
def ok(pid):   # signal hygiene: never <= 1, never ourselves, never our own process group (killpg(pid) when pid leads)
    return pid > 1 and pid != ME and pid != MYPG
def mine(pid):
    try:
        return ok(pid) and alive(pid) and os.stat("/proc/%d" % pid).st_uid == os.getuid()
    except Exception:
        return False
targets, res, tree = [], {}, []
for name, run in Q.items():
    run = run.replace("~", H, 1)
    ps = pids(name, run)
    if ps and mine(ps[0]):
        tree += [p for p in session_tree(ps[0]) if p not in ps and mine(p)]
    for pid in ps:
        if not mine(pid):
            continue
        try:
            os.killpg(pid, signal.SIGTERM) if os.getpgid(pid) == pid else os.kill(pid, signal.SIGTERM)
            targets.append(pid)
        except Exception:
            pass
for pid in tree:   # exact pids: the lane's `timeout <batch>`, the batch, an episode and its `timeout`
    if mine(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            targets.append(pid)
        except Exception:
            pass
    try:
        os.unlink("/dev/shm/jh_env_" + name)
    except Exception:
        pass
end = time.time() + 25
while time.time() < end and any(alive(p) for p in targets):
    time.sleep(1)
for pid in targets:
    if ok(pid) and alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL) if os.getpgid(pid) == pid else os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
print("JHSTOP=" + json.dumps({"signalled": targets, "tree": tree}))
'''


def ep_rel(spec: dict) -> str:
    """The episode dir inside a batch run dir (learning/eval/batch.py _ep_dir, scripted policy)."""
    cond = ((spec.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
    who = spec.get("policy", "scripted")
    return f"{spec['task']}/{cond}/{who}/s{spec['seed']}"


BATCH_MODULES = ("learning.eval.batch", "tasks.kit.batch", "tasks.kit.dynbatch")
DYN_BATCH = "tasks.kit.dynbatch"   # L13 DYNAMICS cells (tasks/kit/dynbatch.py): a lane holds dynamics episodes only
DRESSING_BATCH = "veil.dressing.batch"
LIGHTING_BATCH = "veil.lighting.batch"   # D54: lit (and dressed) P4a cells, lineage 5+


def batch_module(specs: list[dict]) -> str:
    """The Isaac lane's batch module: learning.eval.batch, or the first-time task kit's (tasks/kit/batch.py: the same
    batch with the bundle's tasks registered with learning.eval) when any spec asks for it (`batch_module`, set by
    tasks.kit.base_episode). Only these two; anything else is refused. A lane with any `lab_dressing` spec (exam key
    veil.lab_dressing, lineage 4+, D48) runs veil.dressing.batch, which wraps whichever of the two the plan needs; a lane
    with any `lab_lighting` spec (veil.lab_lighting, lineage 5+, D54) runs veil.lighting.batch, which wraps that."""
    mods = {str(s.get("batch_module") or BATCH_MODULES[0]) for s in specs or []}
    bad = mods - set(BATCH_MODULES)
    if bad:
        raise ValueError(f"unknown batch_module {sorted(bad)}")
    if DYN_BATCH in mods:   # L13: dynamics episodes never share a lane with a static cell (own server per episode)
        if len(mods) > 1:
            raise ValueError(f"a lane mixes dynamics episodes with {sorted(mods - {DYN_BATCH})}")
        if any(s.get("lab_lighting") or s.get("lab_dressing") for s in specs or []):
            raise ValueError("a dynamics lane takes no lab_dressing / lab_lighting wrapper")
        return DYN_BATCH
    if any(s.get("lab_lighting") for s in specs or []):
        return LIGHTING_BATCH
    if any(s.get("lab_dressing") for s in specs or []):
        return DRESSING_BATCH
    return BATCH_MODULES[1] if BATCH_MODULES[1] in mods else BATCH_MODULES[0]


def launch_script(lane: dict) -> str:
    """The lane's box-side launcher. Isaac (default): learning.eval.batch in the Isaac venv. A MuJoCo lane
    (stage/mjlanes.py) passes its own `env` (venv, PYTHONPATH, osmesa), `batch` (sim.mujoco.batch) and `spec_file`
    (the batch's per-episode spec.in.json, which names the episode in its argv); the rest is the same lane."""
    name, run, port = lane["name"], lane["run"], int(lane["port"])
    plan = json.dumps({"episodes": lane["specs"]}, default=str)
    n = len(lane["specs"])
    run_timeout = n * (lane["episode_timeout"] + 900) + 600
    keys = (f"set -a; . /dev/shm/jh_env_{name}; set +a; rm -f /dev/shm/jh_env_{name}\n" if lane["l2_on"]
            else f"rm -f /dev/shm/jh_env_{name}\n")
    env = lane.get("env") or B.env_prelude(lane["lab_commit"])
    batch = lane.get("batch") or (f'python -u -m {batch_module(lane["specs"])} --plan "$L/plan.json" --out "$L" --lanes 1 '
                                   f'--port0 {port} --episode-timeout {lane["episode_timeout"]}')
    dyn_lane = not lane.get("batch") and batch_module(lane["specs"]) == DYN_BATCH
    if dyn_lane and lane.get("epsb") and lane["l2_on"]:   # dynamics cells run L2 off only (floor/epsandbox.py refuses too)
        raise ES.SandboxError(f"lane {name}: a dynamics lane is never help-on")
    # under the sandbox key a dynamics lane runs floor.epsandbox tasks.kit.dynbatch: each episode's runner (the lab
    # server with Jane's reflex in it) in bubblewrap (floor/epsandbox.py DynPopen), below like every Isaac lane
    if lane.get("wall_cap") and not dyn_lane:   # L12 boundary (exam episode_wall, stage/wallcap.py): a cut episode = a
        # TIMED-OUT result. A dynamics episode has a fixed simulated length and its own per-episode timeout
        # (tasks/kit/dynbatch.py: a timeout there is apparatus, INVALID), so the wrapper is not used on its lanes
        if lane.get("batch"):
            raise ValueError(f"lane {name}: episode_wall covers Isaac lanes only, not {lane['batch'][:60]!r}")
        # with the episode sandbox (below) floor.epsandbox runs tasks.kit.wallbatch, which wraps the sandbox's run:
        # `python -u <epsandbox copy> tasks.kit.wallbatch --inner <batch module> ...`
        batch = batch.replace(f"python -u -m {batch_module(lane['specs'])} ",
                              f"python -u -m tasks.kit.wallbatch --inner {batch_module(lane['specs'])} ", 1)
    if lane.get("cellpkg"):   # D108 rule 7 (exam task_packages): the lane's package only, gone when the lane ends
        env = env + "\n" + CP.lane_lines(name, lane.get("lab_commit"), lane.get("src_content")).rstrip("\n")
    sweep = CP.sweep_lines(name) if lane.get("cellpkg") else ""
    if lane.get("epsb"):   # D108 rule 11(b) (exam episode_sandbox / JH_EPISODE_SANDBOX): each episode in bubblewrap
        if lane.get("batch"):
            raise ES.SandboxError(f"lane {name}: the episode sandbox covers Isaac lanes only, not {lane['batch'][:60]!r}")
        bin_sh, bin_path = ES.bin_lines()
        batch = batch.replace("python -u -m ", f"python -u {bin_path} ", 1)
        env = env + "\n" + ES.lane_env(name, lane["l2_on"]).rstrip("\n")
        sweep = sweep + bin_sh
    spec_file = lane.get("spec_file") or "spec.json"
    return f"""set -u
L={run}; D=~/jane-lanes/{name}
mkdir -p "$L" "$D"
{sweep}cat > "$L/plan.json" <<'JH_PLAN_EOF'
{plan}
JH_PLAN_EOF
cat > "$L/lane.sh" <<'JH_LANE_EOF'
#!/bin/bash
# one jane-hegemon lane (stage/lanes.py): the setsid session leader; batch + progress loop are its children
L={run}; D=~/jane-lanes/{name}
{keys}{env}{boot_line(lane)}{DCA.lane_line(lane)}
prog() {{ n=$(find "$L" -name result.json 2>/dev/null | wc -l); printf '{{"units": %s, "unit": "episode", "expected_per_h": %s, "ts": %s}}\\n' "$n" {lane["expected_per_h"]:.3f} "$(date +%s)" > "$D/progress.tmp" && mv "$D/progress.tmp" "$D/progress"; }}
# stall watchdog: an episode whose log has not moved for STALL_S is wedged (Nov 17: a sim hung 30 min at t=30 s with a
# 60 min episode cap). Kill that episode (the batch's own child, by exact pid); the batch re-attempts it, then scores it
# invalid (infra) if it wedges again. Legit episodes log every plan step (longest valid shift so far: 31 min, never silent).
STALL_S={int(lane.get("stall_s") or STALL_S)}
# children of pid $1, read straight from /proc/<pid>/stat (field 4 = ppid): no procps (pgrep/ps) needed on the box
kids() {{ local s r; for s in /proc/[0-9]*/stat; do read -r r < "$s" 2>/dev/null || continue; r=${{r##*") "}}; r=${{r#* }}
  if [ "${{r%% *}}" = "$1" ]; then s=${{s#/proc/}}; echo "${{s%/stat}}"; fi; done; }}
stall() {{ [ -n "$BATCH" ] || return; local f age pyb ep
  f=$(ls -t $(find "$L" -name episode.log 2>/dev/null) 2>/dev/null | head -1); [ -n "$f" ] || return
  [ -f "$(dirname "$f")/result.json" ] && return
  age=$(( $(date +%s) - $(stat -c %Y "$f") )); [ "$age" -ge "$STALL_S" ] || return
  # exact PID, never a pattern: walk the batch's own process tree by parent pid and kill only the child whose argv is
  # this episode's spec (`... --spec <episode dir>/spec.json`)
  local spec="$(dirname "$f")/{spec_file}"
  for pyb in $(kids "$BATCH"); do for ep in $(kids "$pyb"); do
    if tr '\0' '\n' < /proc/$ep/cmdline 2>/dev/null | grep -qxF "$spec"; then
      echo "$(date -u +%FT%TZ) stall ${{age}}s: killing episode pid $ep ($spec)" >> "$L/STALLS"; [[ "$ep" =~ ^[0-9]+$ ]] && [ "$ep" -gt 1 ] && kill -TERM "$ep"; fi; done; done; }}
prog
{LW.warm_lines(lane["lab_commit"]) if lane.get("warm") else ""}{look_lines(lane.get("look") or [])}timeout {run_timeout} {batch} &
BATCH=$!
( while sleep 60; do prog; stall; done ) &
LOOP=$!
wait "$BATCH"
rc=$?
prog
echo "$rc" > "$L/EXIT"
[[ "$LOOP" =~ ^[0-9]+$ ]] && [ "$LOOP" -gt 1 ] && kill "$LOOP" 2>/dev/null
exit 0
JH_LANE_EOF
nohup setsid bash "$L/lane.sh" > "$L/lane.log" 2>&1 < /dev/null &
echo $! > "$D/pid"
sleep 1
echo "LAUNCHED=$(cat "$D/pid")"
"""


class BoxOps:
    """Everything the runner does on a box, over stage.box ssh/rsync (tests swap in a fake)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._installed: set = set()
        self._preparing: dict = {}
        self._gpu: dict = {}
        self._pre_ok: dict = {}

    # readiness ------------------------------------------------------------------------------------------------
    def ensure_ready(self, b: dict, job: dict, probe: dict | None = None) -> bool:
        box = FleetView.box_obj(b)
        if probe is None:
            probe = self.probe(b, {})
        if probe is None:
            return False
        ready, commit = probe.get("ready") or {}, job["lab_commit"]
        ref_arm = reference_tag() is not None
        if ref_arm and ready.get("ready") and ready.get("lab_commit") != commit:
            # the reference arm on a shared booked box: the job's lab is an ADDITIONAL tree ~/jh/lab/<commit>, checked
            # against the devbox's build of that commit; the box is never re-prepared (its READY.json is the host's)
            bad = self._extra_tree_problem(b, commit, probe)
            if bad:
                self._import_bad(box, job, bad)
                return False
        elif not ready.get("ready") or ready.get("lab_commit") != commit:
            if ref_arm:
                self._import_bad(box, job, f"box not ready (READY.json {ready.get('lab_commit')})")
                return False
            self._prepare_bg(box, commit)
            return False
        # this runner's bundle, in its own dir ~/jh/srcs/<want> (never another runner's ~/jh/src): installed and
        # import-checked in this lab, else install it
        want = job.get("src_content") or B.want_src()
        rec = (probe.get("srcs") or {}).get(want)
        if not rec or rec.get("lab_commit") != commit:
            self._sync_bg(box, want, None, **({"lab_commit": commit} if ref_arm else {}))
            return False
        bad = B.job_import_problem(B.bundle_ready(rec), job)   # a bundle hook only this job loads (floor.escalation, D36)
        if bad == "stale":                                     # no import results: a re-sync re-imports
            self._sync_bg(box, want, None, **({"lab_commit": commit} if ref_arm else {}))
            return False
        if CP.on() and not self._sealed_ok(box):   # D108 rule 12 (exam task_packages): no sealed task on a lane box
            return False
        if ES.on() and not self._epsb_ok(box):     # D108 rule 11(b): a box that cannot start the sandbox runs nothing
            return False
        if bad:
            self._import_bad(box, job, bad)
            return False
        if not probe.get("hydrated"):
            B.hydrate(box)
            return False
        self._gpu[b["id"]] = (ready.get("gpu") or "").split(",")[0].strip() or b.get("type")
        with self._lock:
            for kind, src in (("lib", job.get("library_pkg")), ("harness", job.get("harness_dir") or "")):
                if kind == "lib" and not src:
                    continue
                key = (b["id"], kind, str(src))
                if key in self._installed:
                    continue
                if kind == "lib":
                    B.install_library(box, Path(src))
                else:
                    B.install_harness(box, Path(src) if src else None)
                self._installed.add(key)
            if job.get("vla_skill"):   # D59: a VLA candidate's hand skill (checkpoint + encoder, sha256-checked)
                key = (b["id"], "vla", json.dumps(job["vla_skill"], sort_keys=True))
                if key not in self._installed:
                    B.install_skill(box, job["vla_skill"])
                    self._installed.add(key)
            if job.get("vlm_skill"):   # D61: a VLM candidate's look skill (base model + adapter, sha256-checked, unpacked)
                key = (b["id"], "vlm", json.dumps(job["vlm_skill"], sort_keys=True))
                if key not in self._installed:
                    B.install_skill(box, job["vlm_skill"])
                    self._installed.add(key)
        return True

    def _sealed_ok(self, box: B.Box) -> bool:
        """D108 rule 12, under the key: once per box per runner, in the background (the box sits out meanwhile), the
        sealed purge + --verify (stage/cellpkg.py sealed_gate). A box that fails stays out for this runner."""
        with self._lock:
            st = self.__dict__.setdefault("_sealed", {})
            v = st.get(box.id)
            if v is not None and not isinstance(v, threading.Thread):
                return bool(v)
            if isinstance(v, threading.Thread) and v.is_alive():
                return False

            def go():
                try:
                    ok, why = CP.sealed_gate(box)
                except Exception as e:  # noqa: BLE001 - a box that cannot be checked runs nothing
                    ok, why = False, f"sealed check failed: {e!r}"[:300]
                log(f"{box.name}: D108 rule 12 sealed check: {'ok' if ok else 'NOT OK'}: {why}")
                with self._lock:
                    st[box.id] = ok
            t = threading.Thread(target=go, daemon=True)
            st[box.id] = t
            t.start()
            return False

    def _epsb_ok(self, box: B.Box) -> bool:
        """D108 rule 11(b), under the key: once per box per runner, in the background (the box sits out meanwhile),
        bubblewrap installed if missing and one real test sandbox started (floor/epsandbox.py BOX_CHECK)."""
        with self._lock:
            st = self.__dict__.setdefault("_epsb", {})
            v = st.get(box.id)
            if v is not None and not isinstance(v, threading.Thread):
                return bool(v)
            if isinstance(v, threading.Thread) and v.is_alive():
                return False

            def go():
                try:
                    rc, out, err = B.bash(box, ES.BOX_CHECK, 420)
                    ok = rc == 0 and "EPSB_OK" in out
                    why = next((x for x in out.splitlines() if x.startswith(("EPSB_OK", "EPSB_WHY="))), f"rc={rc} {err[-200:]}")
                except Exception as e:  # noqa: BLE001 - a box that cannot be checked runs nothing
                    ok, why = False, f"episode sandbox check failed: {e!r}"[:300]
                log(f"{box.name}: D108 rule 11(b) episode sandbox: {'ok' if ok else 'NOT OK'}: {why}")
                with self._lock:
                    st[box.id] = ok
            t = threading.Thread(target=go, daemon=True)
            st[box.id] = t
            t.start()
            return False

    def _extra_tree_problem(self, b: dict, commit: str, probe: dict) -> str | None:
        """JH_REFERENCE_ARM_BOXES: None when ~/jh/lab/<commit> on the box is the devbox's build of that commit (the
        same .jh-snapshot.json repo_commit stage.box.prepare compares), else why not."""
        have = ((probe.get("labs") or {}).get(commit) or {}).get("repo_commit")
        if not have:
            return f"no lab tree ~/jh/lab/{commit} on the box"
        with self._lock:
            want = self.__dict__.setdefault("_lab_repo_commit", {}).get(commit)
        if want is None:
            want = json.loads((B.build_lab(commit) / ".jh-snapshot.json").read_text())["repo_commit"]
            with self._lock:
                self._lab_repo_commit[commit] = want
        return None if have == want else f"lab tree ~/jh/lab/{commit} is {have}, not {want}"

    def _import_bad(self, box: B.Box, job: dict, why: str) -> None:
        """The box sits out for this job; said once per (box, job, failure)."""
        key = (box.id, job.get("id"), why)
        with self._lock:
            seen = self.__dict__.setdefault("_import_seen", set())
            if key in seen:
                return
            seen.add(key)
        log(f"{box.name}: not used for job {job.get('id')}: its hooks do not import here ({why[:300]})")

    def _prepare_bg(self, box: B.Box, commit: str) -> None:
        with self._lock:
            t = self._preparing.get(box.id)
            if t is not None and t.is_alive():
                return

            def go():
                lk = open(Path("/data/jane-hegemon/stage") / f"prepare-{box.id}.lock", "a")
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return
                try:
                    log(f"{box.name}: not prepared for lab {commit}: preparing")
                    rep = B.prepare(box, commit)
                    log(f"{box.name}: prepared ready={rep.get('ready')} ({rep.get('wall_s')} s)")
                except Exception as e:  # noqa: BLE001 - a failed prepare leaves the box unused
                    log(f"{box.name}: prepare failed: {e!r}")
                finally:
                    lk.close()

            Path("/data/jane-hegemon/stage").mkdir(parents=True, exist_ok=True)
            t = threading.Thread(target=go, daemon=True)
            self._preparing[box.id] = t
            t.start()

    def _sync_bg(self, box: B.Box, want: str, have: str | None, lab_commit: str | None = None) -> None:
        with self._lock:
            t = self._preparing.get(box.id)
            if t is not None and t.is_alive():
                return

            def go():
                lk = open(Path("/data/jane-hegemon/stage") / f"prepare-{box.id}.lock", "a")
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return
                try:
                    log(f"{box.name}: bundle {want} not installed: syncing ~/jh/srcs/{want}")
                    v = B.sync_src(box, lab_commit=lab_commit) if lab_commit else B.sync_src(box)
                    log(f"{box.name}: bundle {v} installed")
                except Exception as e:  # noqa: BLE001 - the box stays unused until a sync succeeds
                    log(f"{box.name}: bundle sync failed: {e!r}")
                finally:
                    lk.close()

            Path("/data/jane-hegemon/stage").mkdir(parents=True, exist_ok=True)
            t = threading.Thread(target=go, daemon=True)
            self._preparing[box.id] = t
            t.start()

    def _preflight(self, b: dict, box: B.Box, lane: dict) -> None:
        """One real Jane + Jev call in this lane's exact env before L2-on lanes start on a box (passes are cached
        PREFLIGHT_TTL_S per box in this runner). A failure removes the lane's secrets and raises: the launch fails, the
        box sits out, and no L2-on lane runs anywhere the language models do not really answer."""
        with self._lock:
            ok_ts = self._pre_ok.get(b["id"], 0.0)
        if time.time() - ok_ts < PREFLIGHT_TTL_S:
            return
        res = B.preflight_l2(box, lane["lab_commit"], lane["name"], lane.get("src_content") or B.want_src())
        ok, why = B.preflight_ok(res)
        rec = {"ts": int(time.time()), "box": b["id"], "name": b.get("name"), "ok": ok, "why": why, "res": res}
        with contextlib.suppress(Exception):
            d = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / "preflight"
            d.mkdir(parents=True, exist_ok=True)
            with open(d / f"{b['id']}.jsonl", "a") as f:
                f.write(json.dumps(rec) + "\n")
        if ok:
            j, v = res.get("jane") or {}, res.get("jev") or {}
            log(f"{b.get('name')}: L2 preflight ok (Jane {j.get('latency_ms')} ms ${j.get('usd')}, Jev {v.get('latency_ms')} ms)")
            with self._lock:
                self._pre_ok[b["id"]] = time.time()
            return
        B.ssh(box, f"rm -f /dev/shm/jh_env_{lane['name']}", 20)
        raise RuntimeError(f"L2 preflight failed on {b.get('name')}: {why}")

    def gpu(self, box_id: str) -> str | None:
        return self._gpu.get(box_id)

    # lanes ----------------------------------------------------------------------------------------------------
    def launch(self, b: dict, lane: dict) -> int:
        box = FleetView.box_obj(b)
        # the lane imports exactly the bundle ensure_ready installed for this runner: ~/jh/srcs/<content>
        lane = {**lane, "src_content": lane.get("src_content") or B.want_src()}
        lane["env"] = lane.get("env") or B.env_prelude(lane["lab_commit"], lane["src_content"])
        if CP.on() and CP.lane_tids(lane["specs"]):   # D108 rule 7: the lane's task package travels with it
            sent = CP.put(box, lane["name"], lane["specs"])
            lane["cellpkg"] = True
            log(f"{b.get('name')}: lane {lane['name']}: package {','.join(sent['tids'])} "
                f"({sent['bytes'] / 1e6:.1f} MB, {sent['gz'] / 1e6:.1f} MB gz, {sent['s']} s)")
            self._cellpkg_sent(lane, sent)
        elif CP.on():
            lane["cellpkg"] = True   # no package, but the sweep and the cleanup still run
        if ES.on():   # D108 rule 11(b): every lane of every job kind (day, dev, guard, rehearsal, reference) the same way
            lane["epsb"] = True
        if lane["l2_on"]:
            ensure_tunnel(box)
            B.push_secrets(box, lane["name"], gateway_url=f"https://{GATEWAY_HOST}:{TUNNEL_PORT}")
            self._preflight(b, box, lane)
        rc, out, err = B.bash(box, launch_script(lane), 90)
        pid = B._marked(out, "LAUNCHED")
        if rc != 0 or not pid or not pid.isdigit():
            B.ssh(box, f"rm -f /dev/shm/jh_env_{lane['name']}", 20)
            if lane.get("cellpkg"):
                B.bash(box, CP.cleanup_cmd(lane["name"], lane.get("lab_commit")), 30)
            raise RuntimeError(f"launch {lane['name']} on {b['name']}: rc={rc} {(err or out)[-300:]}")
        return int(pid)

    def _cellpkg_sent(self, lane: dict, sent: dict) -> None:
        """D108 rule 7: one line per lane package sent (JH_STAGE_DIR/cellpkg-sent.jsonl): the per-cell cost, and the
        package's task.json against the one each cell was compiled with (spec params.kit.task_json_sha256)."""
        want = {CP.spec_tid(s): ((s.get("params") or {}).get("kit") or {}).get("task_json_sha256") for s in lane["specs"]}
        bad = sorted(t for t, h in sent["task_json_sha256"].items() if want.get(t) and want[t] != h)
        if bad:
            log(f"lane {lane['name']}: WARNING package task.json differs from the compiled cells' for {bad}")
        with contextlib.suppress(Exception):
            d = Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage"))
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "cellpkg-sent.jsonl", "a") as f:
                f.write(json.dumps({"ts": int(time.time()), "lane": lane["name"], "cells": len(lane["specs"]),
                                    "tids": sent["tids"], "bytes": sent["bytes"], "gz": sent.get("gz"), "s": sent["s"],
                                    "sha_bad": bad}) + "\n")

    def probe(self, b: dict, lanes: dict) -> dict | None:
        """lanes {name: {run, cells: {key: rel}}} -> {hydrated, ready, lanes: {name: {pid, alive, exit, cells}}} or None."""
        box = FleetView.box_obj(b)
        rc, out, _ = B.ssh(box, "python3 -", 60, stdin=PROBE.replace("QJSON", repr(json.dumps(lanes))))
        res = B._marked(out, "JHPROBE")
        if rc != 0 or res is None:
            return None
        try:
            return json.loads(res)
        except ValueError:
            return None

    def pull(self, b: dict, run: str, rel: str, dest: Path) -> dict | None:
        """rsync one finished episode dir to dest (atomically); returns its result.json or None."""
        box = FleetView.box_obj(b)
        tmp = dest.with_name(f".pull-{dest.name}")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        ex = [x for p in PULL_EXCLUDE for x in ("--exclude", p)]
        rc = B.rsync(box, f"{run.replace('~/', '')}/{rel}/", str(tmp) + "/", 600, down=True, extra=ex)
        if rc != 0 or not (tmp / "result.json").exists():
            shutil.rmtree(tmp, ignore_errors=True)
            return None
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
        return read_json(dest / "result.json", None)

    def stop(self, b: dict, lanes: dict) -> None:
        """lanes {name: run}: stop OUR lane processes (recorded pids/process groups only)."""
        if not lanes:
            return
        box = FleetView.box_obj(b)
        B.ssh(box, "python3 -", 90, stdin=STOP.replace("QJSON", repr(json.dumps(lanes))))
        if CP.on():   # D108 rule 7: a stopped lane's package and episode stages go now (lane.sh's trap may not run)
            B.bash(box, "; ".join(CP.cleanup_cmd(n) for n in lanes), 30)

    def cleanup(self, b: dict, name: str) -> None:
        box = FleetView.box_obj(b)
        B.ssh(box, f"rm -rf ~/jane-lanes/{shlex.quote(name)} /dev/shm/jh_env_{shlex.quote(name)}", 30)
        if CP.on():   # D108 rule 7: the lane's package, episode stages and run dir (every result is pulled by now)
            B.bash(box, CP.cleanup_cmd(name, runs=True), 30)


# ------------------------------------------------------------------------------------------------ the gateway tunnel
def tunnel_dir() -> Path:
    return Path(os.environ.get("JH_STAGE_DIR", "/data/jane-hegemon/stage")) / "tunnels"


def ensure_tunnel(box: B.Box, bound_s: int | None = None) -> None:
    """The LLM gateway is not reachable from cloud boxes: one reverse tunnel per box while L2-on lanes run
    there (box 127.0.0.1:18443 -> controller -> llm.example.internal:443), and `127.0.0.1 llm.example.internal` in the box's
    /etc/hosts (prepare), so JH_GATEWAY_URL=https://llm.example.internal:18443/v1/chat/completions keeps TLS valid. Bounded (timeout 12 h),
    pid-recorded, shared by every job on the box. `bound_s` (night boxes only, night/remote.py: a whole generation)
    replaces the 12 h and is kept in the record as `bound`; without it (lanes) the argv and the record are as before."""
    d = tunnel_dir()
    d.mkdir(parents=True, exist_ok=True)
    pf = d / f"{box.id}.json"
    with open(str(pf) + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        t = read_json(pf, {})
        if t.get("ip") == box.ip and _tunnel_alive(t):
            return
        if t.get("pid") and _tunnel_alive(t):
            _kill_tunnel(t)
        B.ssh(box, "grep -q ' llm.example.internal$' /etc/hosts || echo '127.0.0.1 llm.example.internal' | sudo -n tee -a /etc/hosts >/dev/null", 30)
        argv = ["timeout", str(int(bound_s)) if bound_s else "43200", *shlex.split(box.ssh_cmd()), "-N", "-o",
                "ExitOnForwardFailure=yes", "-R", f"127.0.0.1:{TUNNEL_PORT}:{GATEWAY_HOST}:443", box.target()]
        logf = open(d / f"{box.id}.log", "a")
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True)
        logf.close()
        rec = {"pid": p.pid, "ip": box.ip, "start": _proc_start(p.pid), "ts": int(time.time())}
        if bound_s:   # a night box's tunnel: its own bound (an old record without the field: 12 h)
            rec["bound"] = int(bound_s)
        pf.write_text(json.dumps(rec))
        time.sleep(4)
        if p.poll() is not None:
            raise RuntimeError(f"gateway tunnel to {box.name} exited rc={p.returncode} (see {d / (box.id + '.log')})")
        rc, out, _ = B.ssh(box, f"curl -s -o /dev/null -w '%{{http_code}}' --max-time 10 https://{GATEWAY_HOST}:{TUNNEL_PORT}/", 30)
        if rc != 0 or not out.strip().isdigit() or out.strip() == "000":
            raise RuntimeError(f"gateway tunnel to {box.name} up but the gateway does not answer through it ({out.strip()!r})")


def _tunnel_alive(t: dict) -> bool:
    pid = t.get("pid")
    if not pid:
        return False
    if SK.alive(pid) is not True:   # gone, not ours, or a pid <= 1 / not an integer
        return False
    return t.get("start") is None or _proc_start(int(pid)) == t.get("start")


def _kill_tunnel(t: dict) -> None:
    SK.safe_killpg(t.get("pid"), 15)   # refuses pgid <= 1 / our own group; gone or not ours: nothing to do


def stop_tunnel_if_idle(box_id: str, ledger: Ledger) -> None:
    led, _ = ledger.snapshot()
    if any(e.get("box") == box_id and e.get("l2_on") for e in led.get("lanes", {}).values()):
        return
    pf = tunnel_dir() / f"{box_id}.json"
    if not pf.exists():
        return
    with open(str(pf) + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        t = read_json(pf, {})
        if _tunnel_alive(t):
            _kill_tunnel(t)
        pf.unlink(missing_ok=True)


def lane_prefix(job_id: str) -> str:
    """Lane names of a job: <prefix>-NNN (and its run dir on the box). One per job id."""
    return "jh-" + hashlib.sha256(str(job_id).encode()).hexdigest()[:8]


# ------------------------------------------------------------------------------------------------ rows + events
def _hook_parts(res: dict) -> tuple[dict, dict]:
    """(crystal accounting, floor accounting) from result.json hook_results, whatever the floor hook calls itself."""
    hr = res.get("hook_results") or {}
    crystal = next((v for k, v in hr.items() if isinstance(v, dict) and "llm_calls" in v), {})
    floor = hr.get("floor") if isinstance(hr.get("floor"), dict) else None
    if floor is None:
        floor = next((v["floor"] for v in hr.values() if isinstance(v, dict) and isinstance(v.get("floor"), dict)), {})
    return crystal or {}, floor or {}


BLOWUP_INVALID = "apparatus: physics blow-up"
BLOWUP_CHECK_INVALID = "apparatus: blow-up check could not run"   # lineage 12+: no server-log digest etc. (retried)
LOOK_INVALID = "apparatus: look skill unavailable"   # D76: a VLM arm's cell that ran without its look skill
BOOT_INVALID = "apparatus: lane boot"   # D109 rule 2: a cell whose server did not boot as the exam asks
LANE_BOOTS = ("paused",)   # the lab's learning/eval/batch.py boot_args (LAB_BOOT) accepts exactly these


def boot_line(lane: dict) -> str:
    """D109 rule 2 (exam `lane_boot`, job key): the lane.sh line that asks the lab for that server boot (LAB_BOOT,
    learning/eval/batch.py boot_args); "" without the key, so every other lane script is exactly as before."""
    v = lane.get("lane_boot")
    if not v:
        return ""
    if v not in LANE_BOOTS:
        raise ValueError(f"lane_boot {v!r}: want one of {list(LANE_BOOTS)}")
    return f"\nexport LAB_BOOT={v}"


def boot_problem(want: str | None, res: dict | None) -> str | None:
    """D109 rule 2: why a cell's result does not show the boot its job asked for (None when it does, or when nothing
    was asked). The lab writes `lane_boot` (what LAB_BOOT said) and `boot_steps` (the physics steps the server ran
    before the episode paused it) only under LAB_BOOT; a paused boot runs none."""
    if not want or res is None or res.get("backend") == "mujoco":   # sim/mujoco/serve.py always boots paused
        return None
    got = res.get("lane_boot")
    if got != want:
        return f"asked {want}, result says {got}"
    if want == "paused" and res.get("boot_steps") != 0:
        return f"paused boot but {res.get('boot_steps')} physics steps ran before the episode's pause"
    return None


def look_problem(spec: dict, res: dict | None) -> str | None:
    """D76 (lineage 4+, exam key `vlm`): why a cell of a VLM arm (its spec has `floor.vlm`) ran without its look skill,
    or None. The hook's record (hook_results.crystal.vlm, floor/vlm.py) says it did not load (`load_error`: out of GPU
    memory, no look server, missing deps), a call failed for a reason other than its input (`unavailable`: a CUDA
    error, the server gone), or there is no record at all. Such a cell is apparatus (invalid, retried), never a score
    for the candidate without its change. None for every other cell (no `floor.vlm`) and on MuJoCo (no images there:
    the skill abstains on every call by design, D61)."""
    if not (spec.get("floor") or {}).get("vlm") or not res or res.get("backend") == "mujoco":
        return None
    v = _hook_parts(res)[0].get("vlm")
    if not isinstance(v, dict):
        return "the hook kept no record"
    if v.get("load_error"):
        return f"did not load: {v['load_error']}"[:300]
    if v.get("unavailable"):
        return f"failed during the shift: {v['unavailable']}"[:300]
    return None


def look_row(res: dict | None, problem: str | None) -> dict:
    """D76: a VLM arm's row field `look`: was the skill there in this shift (logged per cell), how often it was asked,
    its latency, and the problem when it was not."""
    v = _hook_parts(res or {})[0].get("vlm")
    v = v if isinstance(v, dict) else {}
    return {"loaded": v.get("loaded"), "via": v.get("via"), "adapter": v.get("adapter"), "server_pid": v.get("server_pid"),
            "asked": v.get("asked"), "settled": v.get("settled"), "bg_asked": v.get("bg_asked"),
            "abstain": v.get("abstain"), "errors": v.get("errors"), "ms_p95": v.get("look_ms_p95"),
            "bg_ms_p95": v.get("look_ms_bg_p95"), "problem": problem}


def look_targets(specs: list[dict]) -> list[dict]:
    """D76: the look servers a lane's cells need (one per base; each adapter registered): [{base, base_sha256, adapter,
    adapter_sha256, px}] from the specs' `floor.vlm` with a `server`; [] for every lane without a look skill."""
    out, seen = [], set()
    for s in specs or []:
        v = (s.get("floor") or {}).get("vlm") or {}
        if not v.get("server"):
            continue
        px = int(((v.get("config") or {}).get("model") or {}).get("image_px") or 256)
        k = (v["base_sha256"], v["adapter_sha256"], px)
        if k not in seen:
            seen.add(k)
            out.append({"base": v["base"], "base_sha256": v["base_sha256"], "adapter": v["adapter"],
                        "adapter_sha256": v["adapter_sha256"], "px": px})
    return out


LOOK_WAIT_S = 420   # a lane waits at most this long for the box's look server (load ~10-40 s + graph capture)


def look_lines(targets: list[dict]) -> str:
    """lane.sh lines (D76): make sure the box's look server answers and has the lane's adapter before the batch starts
    (floor/lookserve.py ensure: one starter at a time, flock). A failure is only logged: the episodes then find no
    server, record it, and stage/lanes.py makes those cells invalid (apparatus)."""
    q = shlex.quote
    return "".join(
        f"timeout {LOOK_WAIT_S + 60} python -u -m floor.lookserve ensure --base {q(t['base'])} --base-sha "
        f"{q(t['base_sha256'])} --adapter {q(t['adapter'])} --adapter-sha {q(t['adapter_sha256'])} --px {int(t['px'])} "
        f"--wait {LOOK_WAIT_S} >> \"$L/look.log\" 2>&1 || echo \"look: not ready (rc $?)\" >> \"$L/look.log\"\n"
        for t in targets)


def physics_blowup(res: dict | None) -> bool:
    """Did the lab say the physics diverged on this episode? (learning/eval/episode.py BAKEOFF A3: `sim_blowup` on the
    row, failure_mode "sim_blowup (second time on this episode)" when scored, or an invalid_reason "sim_blowup at ...")"""
    res = res or {}
    return bool(res.get("sim_blowup")) or any("sim_blowup" in str(res.get(k) or "") for k in ("failure_mode", "invalid_reason"))


def blowup_final(res: dict | None, blowup: str | None) -> bool:
    """Exam `blowup: "invalid"` (lineage 3+): a physics blow-up ends the cell invalid with no further retry (the
    divergence is deterministic per layout: the same seed blew up under different libraries)."""
    return blowup == "invalid" and physics_blowup(res)


def final_invalid(job: dict, reason: str | None) -> bool:
    """An invalid row that is never retried: a physics blow-up (exam blowup "invalid"); under blowup_check v2 the
    integrity and cap over-turn reasons. Every other invalid row is retried up to max_attempts, as before, including
    a TIMED-OUT episode under episode_wall that is APPARATUS-caused ("timed out (apparatus): ...") or UNATTRIBUTED
    ("timed out (unattributed; treated as apparatus): ...") (Hegemon Nov 28 + the overseer's split ~11:45Z,
    stage/wallcap.py "TIMED-OUT split": the cut attempt's dir is kept aside under _attempts/ with its TIMED-OUT result,
    never overwritten, and the retry runs in a fresh dir on another lane; a cell whose last attempt also timed out stays
    INVALID with that reason and counts in the invalid-task gate). A POLICY-caused time-out is no invalid row at all:
    it is a scored failure (valid, failure_mode "timed_out_policy"), never retried (no free re-roll)."""
    r = str(reason or "")
    return r == BLOWUP_INVALID or r.startswith(BC.FINAL_V2_PREFIXES)


def build_row(spec: dict, res: dict | None, meta: dict, blowup: str | None = None, boot: str | None = None) -> dict:
    """One row per cell. `blowup` is the exam's `blowup` key: None (lineages 1-2) keeps the lab's BAKEOFF A3 scoring (a
    second blow-up is a valid failure); "invalid" marks any blow-up row invalid (apparatus, not the robot's failure).
    `boot` is the job's `lane_boot` (D109 rule 2): a result that does not show that boot is apparatus (invalid,
    retried); None (lineages 1-9) changes nothing."""
    jh = spec.get("jh") or {}
    # episode_wall (L12 boundary): a TIMED-OUT result that is already invalid (apparatus / unattributed) keeps its own
    # reason (a cut episode never wrote its boot); a policy-caused one carries the boot mark() took from the lane's
    # LAB_BOOT and the episode's server log, and is checked like any row
    bp = boot_problem(boot, res) if res and not (res.get("timed_out") and not res.get("valid")) else None
    if bp and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": f"{BOOT_INVALID}: {bp}"}
    res = res or {}
    if blowup_final(res, blowup) and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": BLOWUP_INVALID}
    scan = meta.get("blowup_scan")   # lineage 12+ (job key blowup_check): the fail-loud check of the pulled episode
    if scan and scan.get("verdict") == "blowup" and meta.get("invalid_reason") in (None, "") :
        # v2 names its first decisive class (integrity, cap over-turn); v1 / a physics blow-up: BLOWUP_INVALID
        meta = {**meta, "invalid_reason": scan.get("reason") or BLOWUP_INVALID}
    elif scan and scan.get("verdict") == "apparatus" and res.get("valid") and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": f"{BLOWUP_CHECK_INVALID}: {'; '.join(scan.get('why') or [])}"[:400]}
    crystal, floor = _hook_parts(res)
    rt = int(floor.get("realtime_calls") or 0)
    if "llm_calls_jev" in crystal:   # floor.hook: llm_calls already counts Jev + Jane
        jev, total = int(crystal.get("llm_calls_jev") or 0), int(crystal.get("llm_calls") or 0)
    else:                            # the plain crystal hook: Jev only
        jev = int(crystal.get("llm_calls") or 0)
        total = jev + rt
    rt_usd = float(floor.get("realtime_usd") or 0.0)
    lane_s = meta.get("lane_s")
    if lane_s is None:
        lane_s = res.get("wall_s")
    usd_box = float(meta.get("usd_h") or 0.0) * float(lane_s or 0.0) / 3600.0 / max(1, int(meta.get("lanes_on_box") or 1))
    # Jane asked but never answered by the model (transport/HTTP failure: no reply, no cost) is an apparatus failure,
    # like a lost box: the cell is invalid and retried, never scored as the robot's own outcome (ADOPTION-RULE: an
    # inference-provider outage is invalid, never a failure)
    jane_down = rt > 0 and int(floor.get("realtime_ok") or 0) == 0 and rt_usd == 0.0
    # v2 (L12 boundary): the cap over-turn a cap task's judge measured, on every row that has it (the gate report reads it)
    cap_turn = ((scan or {}).get("m") or {}).get("cap_turn_past_seat_deg")
    if jane_down and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": f"jane unreachable: {rt} realtime call(s), none answered"}
    # D76: a VLM arm's cell that ran without its look skill is apparatus, retried like a lost box, never scored as the
    # candidate's (D67's smoke: 6 of 9 cells checked ran without it, out of GPU memory). Only cells with `floor.vlm`.
    vlm_cell = bool((spec.get("floor") or {}).get("vlm"))
    lp = look_problem(spec, res) if vlm_cell and res else None
    if lp and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": f"{LOOK_INVALID}: {lp}"}
    # L13 chain judge (tasks/kit/chainjudge.py): a stage-start cell whose start check failed (the previous stage's end
    # predicate not true on the first settled sample) is INVALID, retried, never a loss; absent on every other row
    ssi = stage_start_invalid(res)
    if ssi and not meta.get("invalid_reason"):
        meta = {**meta, "invalid_reason": ssi}
    valid = bool(res.get("valid")) and not meta.get("invalid_reason")
    return {
        "scenario": jh.get("scenario") or (spec.get("floor") or {}).get("scenario"), "seed": int(spec["seed"]),
        "rep": int(jh.get("rep", 0)), "cell_key": spec["cell_key"], "phase": jh.get("phase"),
        "valid": valid,
        "success": bool(res.get("success_referee", res.get("success"))) if valid else False,
        "strict": bool(res.get("success_referee_strict", res.get("success_strict"))) if valid else False,
        "llm_calls": total, "jev_calls": jev, "realtime_calls": rt,
        "jane_ok": int(floor.get("realtime_ok") or 0), "jane_err": max(0, rt - int(floor.get("realtime_ok") or 0)),
        "jev_err": int((floor.get("jev_real_errors") or {}).get("errors") or 0) + int((floor.get("jev_real_errors") or {}).get("r429") or 0),
        "l1_ms_p95": crystal.get("l1_ms_p95"),
        "wall_s": res.get("wall_s"), "lane_s": round(float(lane_s), 1) if lane_s is not None else None,
        "box": meta.get("box"), "gpu": meta.get("gpu"),
        "usd": round(usd_box + rt_usd, 4), "usd_box": round(usd_box, 4), "usd_realtime": round(rt_usd, 4),
        "attempts": meta.get("attempts", 1),
        "invalid_reason": meta.get("invalid_reason") or (None if res.get("valid") else res.get("invalid_reason")),
        "failure_mode": res.get("failure_mode"),
        # D43 (lineage 3+, floor.escalation): the library's monitor + decide answers and the unsure ones among them (L2
        # on would hand those to Jev), counted with L2 off too; absent when the hook does not count (lineages 1-2), on an
        # invalid row, and on a MuJoCo row: MuJoCo has no camera images, so the library's camera checks abstain on every
        # monitor question (unsure = every question, for every library; the D43 calibration), which says nothing about
        # L2 on, which always runs on Isaac
        **({"l1_answers": int(crystal.get("l1_answers") or 0), "l1_unsure": int(crystal.get("l1_unsure") or 0)}
           if "l1_unsure" in crystal and valid and res.get("backend") != "mujoco" else {}),
        # D56 (lineage 4+, floor.liberrors): the library's own error counter for this shift ({kind: n} + total), only
        # when the hook read one (a library without take_errors, lineages 1-3: absent, the row unchanged)
        **({"l1_errors": dict(crystal["l1_errors"]), "l1_errors_total": int(crystal.get("l1_errors_total") or 0)}
           if isinstance(crystal.get("l1_errors"), dict) else {}),
        # D76 (lineage 4+, exam key `vlm`): a VLM arm's cell says whether its look skill was there; no other row has it
        **({"look": look_row(res, lp)} if vlm_cell else {}),
        # D99 family 9 (tasks.kit.multistep): a multi-goal task's partial credit (sub-goals reached in order), reported
        # beside the all-or-nothing success; no other task's row has it
        **({"subgoals": subgoals_row(res)} if valid and subgoals_row(res) else {}),
        # D109 rule 2: the server's boot and the policy's start step, as the lab records them under LAB_BOOT (lineage
        # 10+); a result without them (lineages 1-9) leaves the row unchanged
        **({k: res[k] for k in ("lane_boot", "boot_steps", "t0_steps") if k in res} if "lane_boot" in res else {}),
        # lineage 12+ (job key blowup_check, stage/blowupcheck.py): every row states its blow-up check (verdict, why,
        # the measures: PhysX invalid-transform lines, fastest body, robot freeze, ...); absent without the key
        **({"blowup_check": meta["blowup_scan"]} if meta.get("blowup_scan") else {}),
        **({"cap_turn_past_seat_deg": cap_turn} if cap_turn is not None else {}),
        # L13 DYNAMICS cells (tasks/kit/dyn/judge.py): the run score (½ mean + ½ worst third over K attempts) is the
        # row's `score`; `dyn` carries the K credits, the per-rule failures and the reflex the episode ran; absent on
        # every other row
        **(dyn_row(res) if valid and isinstance(res.get("dyn"), dict) else {}),
        # episode_wall (L12 boundary, stage/wallcap.py "TIMED-OUT split"): a cut episode's cause and its accounting;
        # absent on every episode that was not cut (no result before the key has timed_out)
        **({"timed_out_cause": WC.cause_of(res),
            "timed_out_acct": {k: res.get(k) for k in ("wall_s", "wall_cap_s", "policy_s", "apparatus_s",
                                                       "sim_reached_s", "allowance_s")}}
           if res.get("timed_out") else {}),
    }


def dyn_row(res: dict) -> dict:
    """The lane row's dynamics fields (a valid dynamics episode's result.json): score + a compact `dyn`."""
    d = res["dyn"]
    keep = ("run_score", "credits", "K", "worst_k", "successes", "task_successes", "fail_by_rule", "task_ok_but_rule",
            "source")
    return {"score": d.get("run_score"),
            "dyn": {**{k: d.get(k) for k in keep}, "reflex": (res.get("reflex") or {}).get("name") or (res.get("reflex") or {}).get("kind"),
                    "reflex_absent": (res.get("reflex") or {}).get("absent"), "engine": res.get("engine"),
                    "package_sha256": res.get("package_sha256"), "traj_shas": res.get("traj_shas")}}


def subgoals_row(res: dict | None) -> dict | None:
    """{of, in_order, reached, frac} of a multi-goal referee's score (gt.subgoals), else None. L13 stage kit: plus
    `stages` (the per-stage block, STAGE_ROW_KEYS) when the referee reported one; absent otherwise (row unchanged)."""
    sg = ((res or {}).get("gt") or {}).get("subgoals") if isinstance((res or {}).get("gt"), dict) else None
    if not isinstance(sg, dict) or not sg.get("of"):
        return None
    out = {k: sg.get(k) for k in ("of", "in_order", "reached", "frac")}
    if isinstance(sg.get("stages"), dict):   # L13 chain judge: the per-stage block (absent: the row exactly as before)
        out["stages"] = {k: sg["stages"].get(k) for k in STAGE_ROW_KEYS if k in sg["stages"]}
        hc = (res.get("gt") or {}).get("hot_contact")
        if isinstance(hc, dict):
            out["stages"]["hot_contacts"] = int(hc.get("n") or 0)
    return out


# the per-stage block a lane row carries (tasks/kit/chainjudge.py report): the per-goal vector, the weights and stage
# ids, per-stage credit and pass, credit, chain success, the run score, the first failed stage, time per stage
STAGE_ROW_KEYS = ("of", "ids", "style", "weights", "required", "credit_k", "passed", "credit", "chain_success", "success",
                  "run_score", "first_failed", "dt", "hot_stages", "goal_stage", "goal_reached", "start", "window",
                  "full_chain")


STAGE_START_INVALID = "stage start not satisfied"   # = tasks/kit/chainjudge.py START_INVALID (the box side's text)


def stage_start_invalid(res: dict | None) -> str | None:
    """L13 chain judge: the invalid reason of a stage-start cell whose start check failed (the referee's
    gt.start_check.valid false), else None (every other result)."""
    gt = (res or {}).get("gt") if isinstance((res or {}).get("gt"), dict) else None
    ss = (gt or {}).get("start_check")
    if not isinstance(ss, dict) or ss.get("valid") is not False:
        return None
    return str(ss.get("why") or "stage start not satisfied")[:300]


def append_event(path: str | os.PathLike | None, ev: dict) -> None:
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(ev, default=str) + "\n"
    with open(p, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(line)
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)


def timing_on() -> bool:
    """JH_TIMING_EVENTS=1 (scripts/lineage.sh sets it for lineage 4+): the additive generation-timing events
    (docs/concepts/observability.md "Generation timing"). Unset (lineages 1-3): not one byte more in events.jsonl."""
    return os.environ.get("JH_TIMING_EVENTS") == "1"


def speed_on(name: str) -> bool:
    """A D63 speed lever's env flag (JH_REHEARSAL_FIRST, JH_TAIL_PACK, JH_TAIL_DUP): "1" = on. scripts/lineage.sh sets
    them for lineage 4+ only; unset (lineages 1-3, smoke runs) = the old dispatch, byte for byte."""
    return os.environ.get(name) == "1"


def waiting_path() -> Path:
    """JH_REHEARSAL_FIRST: {"jobs": {job id: {ts, cells, backend}}}, the night rehearsal jobs that have queued cells
    and no free lane, fleet-wide (every runner process shares fleet_dir())."""
    return fleet_dir() / "rehearsal-waiting.json"


def rehearsals_waiting(backend: str, now: float, exclude: str = "") -> list[str]:
    """Job ids of rehearsals of this backend that marked themselves waiting within REHEARSAL_WAIT_FRESH_S."""
    w = read_json(waiting_path(), {}) or {}
    return sorted(k for k, v in (w.get("jobs") or {}).items()
                  if k != exclude and (v.get("backend") or "isaac") == backend
                  and now - float(v.get("ts") or 0) <= REHEARSAL_WAIT_FRESH_S)


def lanes_waiting_path() -> Path:
    """JH_DEV_SPECULATE: {"jobs": {job id: {ts, cells, backend, l2_on}}}, every NON-speculative job (rehearsal, day, dev,
    guard, held-out) that has queued cells and no free lane, fleet-wide. A speculative arm never dispatches while any
    entry of its backend is fresh: it only takes lanes nothing else wants."""
    return fleet_dir() / "lanes-waiting.json"


def jobs_waiting(backend: str, now: float, exclude: str = "") -> list[str]:
    """Job ids of non-speculative jobs of this backend that marked themselves waiting within REHEARSAL_WAIT_FRESH_S."""
    w = read_json(lanes_waiting_path(), {}) or {}
    return sorted(k for k, v in (w.get("jobs") or {}).items()
                  if k != exclude and (v.get("backend") or "isaac") == backend
                  and now - float(v.get("ts") or 0) <= REHEARSAL_WAIT_FRESH_S)


def first_waiting_path() -> Path:
    """Job key `lanes_first` (the champion repeat, D105): {"jobs": {job id: {ts, cells, backend, l2_on, why, scope}}},
    the first-priority jobs that have queued cells and no free lane (why "lanes") or no L2-on slot (why "l2cap")."""
    return fleet_dir() / "first-waiting.json"


def first_scope() -> str:
    """A rehearsal (scripts/rehearse.py) only ever orders its own jobs; a lineage's jobs have scope ""."""
    return rehearsal_tag() or ""


def firsts_waiting(backend: str, now: float, l2_on: bool, exclude: str = "") -> list[str]:
    """Job ids of first-priority jobs of this backend and scope, marked within REHEARSAL_WAIT_FRESH_S, that a scored arm
    must leave freed lanes to: every one waiting for a lane, and (an L2-on arm only) every one waiting for an L2-on
    slot. No file (no `lanes_first` job anywhere): [] and the dispatch is the old one."""
    p = first_waiting_path()
    if not p.exists():
        return []
    w = read_json(p, {}) or {}
    scope = first_scope()
    return sorted(k for k, v in (w.get("jobs") or {}).items()
                  if k != exclude and (v.get("backend") or "isaac") == backend and (v.get("scope") or "") == scope
                  and (v.get("why") != "l2cap" or l2_on)
                  and now - float(v.get("ts") or 0) <= REHEARSAL_WAIT_FRESH_S)


# ------------------------------------------------------------------------------------------------ the job
class JobRun:
    def __init__(self, job: dict, fleet=None, ops=None, ledger: Ledger | None = None, sleep=time.sleep, now=time.time):
        self.job = dict(job)
        self.job.setdefault("max_attempts", 2)
        self.job.setdefault("lab_commit", exam.lab_commit())
        self.job.setdefault("episode_timeout", EPISODE_TIMEOUT_S)
        self.id = str(self.job["id"])
        self.slug = lane_prefix(self.id)
        self.fleet = fleet if fleet is not None else FleetView()
        self.ops = ops if ops is not None else BoxOps()
        self.ledger = ledger or Ledger()
        self.sleep, self.now = sleep, now
        self.out = Path(self.job["out_dir"])
        # a routed job's MuJoCo part shares out_dir with its Isaac part (cell dirs are distinct): own state dir
        self.sdir = self.out / str(self.job.get("lanes_dir") or "_lanes")
        self.specs: dict[str, dict] = {}
        self.order: list[str] = []
        for s in self.job["cells"]:
            s = dict(s)
            s.setdefault("cell_key", exam.cell_key((s.get("jh") or {}).get("scenario") or s["floor"]["scenario"], s["seed"]))
            s.setdefault("jh", {"scenario": (s.get("floor") or {}).get("scenario"), "rep": 0, "seed": s["seed"]})
            if s["cell_key"] in self.specs:
                raise ValueError(f"job {self.id}: duplicate cell {s['cell_key']}")
            self.specs[s["cell_key"]] = s
            self.order.append(s["cell_key"])
        self.cells = {k: {"status": "todo", "attempts": 0, "lost": 0, "avoid": [], "lane": None, "started": False,
                          "pull_fail": 0} for k in self.order}
        self._weights()
        self._kinds()
        self.rows: dict[str, dict] = {}
        self.lanes: dict[str, dict] = {}
        self.zombies: dict[str, dict] = {}
        self.unreach: dict[str, float] = {}
        self.bad_box: dict[str, float] = {}
        self.seq = 0
        self.l2_full_logged = False
        self.waiting_since: float | None = None   # timing: cells queued with no free lane (one lanes-waiting per wait)
        self.dups: dict[str, dict] = {}           # JH_TAIL_DUP: duplicate lanes not (yet) adopted: name -> lane record
        self.yield_since: float | None = None     # JH_REHEARSAL_FIRST: free lanes left to a waiting rehearsal since
        self.marked_waiting = False               # JH_REHEARSAL_FIRST: this rehearsal job is in waiting_path()
        self.marked_lanes_waiting = False         # JH_DEV_SPECULATE: this (non-speculative) job is in lanes_waiting_path()
        self.first_since: float | None = None     # `lanes_first`: free lanes left to a waiting first job since
        self.marked_first = False                 # `lanes_first`: this first job is in first_waiting_path()
        self.cellpkg = CP.on()                    # D108 rule 7 (exam task_packages): a lane holds cells of one task
        self.nr_ctx: dict | None = None           # night lane reserve (stage/nightreserve.py): this dispatch's context
        self.nr_held: tuple | bool = False        # ... held back by it now: (nights, handover) (one line per wait + set)
        self.nr_recorded = False                  # ... a night job's first dispatch is recorded (S4)
        self.nh_back = 0                          # night box hold (JH_NIGHT_BOX_HOLD): lanes it kept this job off now
        self.nh_noted: tuple | bool = False       # ... one `box-hold` record per wait and set of nights
        self.nr_mark = NR.mark(self.job, rehearsal_tag(), reference_tag())   # ... its ledger entries' `night` (None: none)

    def _weights(self) -> None:
        """Era 2 (stage/laneweight.py): each cell's lane weight and the per-box particle-lane cap, from the exam. Era 1
        (lineage 8): no weights (every cell 1), no cap."""
        self.cw: dict[str, int] = {}
        self.pcap: int | None = None
        # the job's own exam (stage/laneweight.py job_keys: lineage 11+, only with gpu_kinds or era2.lane_weight); else
        # stage/exam.py's pack/exam.json exactly as before (lineage 1's: no weights, every lineage 1-10 job unchanged)
        ex = self.job.get("lane_exam") or exam.exam_json()
        wt = LW.weights(ex)
        if not wt:
            return
        self.pcap = LW.particle_cap(ex)
        for k, s in self.specs.items():
            try:
                self.cw[k] = LW.cell_weight(s, ex)
            except Exception as e:  # noqa: BLE001 - an unknown family weighs the most (never over-packs a box)
                log(f"{self.id}: {k}: lane weight unknown ({e!r}); heaviest")
                self.cw[k] = max(wt.values())

    def _w(self, k: str) -> int:
        return self.cw.get(k, 1)

    def _kinds(self) -> None:
        """D122 addendum item 8 (exam gpu_kinds, lineage 11+): each cell's GPU kind. A scored arm's cells by the exam's
        fixed map (stage/gpukind.py: scenario, seed, rep, help on/off; never the arm, night or time); a job that names
        `gpu_kind` (a night's rehearsal legs, stage/round.py) puts every cell on it; other jobs (the day) are not routed.
        A cell runs only on a box of its kind and waits otherwise: never moved. Without the key: None (today).
        The map is the one the JOB carries (stage/round.py exam_job_keys from the lineage exam, GK.of_job), never
        stage/exam.py's pack/exam.json (lineage 1's: era2-l11-gate-review item 9)."""
        self.kinds: dict[str, str] | None = None
        self.gk_exam: dict | None = None
        self.kind_gone: dict[str, dict] = {}        # kind -> its wait clock {since, absent_s, last, alerted} (_kind_waits)
        self.kind_checked: float | None = None      # the last _kind_waits check (the clock adds the time between checks)
        self.box_refused: dict[str, str] = {}       # box id -> why its GPU model is not its type's kind (logged once)
        ex = GK.of_job(self.job)
        if GK.spec_of(ex) is None:
            return
        self.gk_exam = ex
        forced = self.job.get("gpu_kind")
        scored = self._is_scored_arm()
        l2 = bool(self.job.get("l2_on"))
        self.kinds = {}
        for k, s in self.specs.items():
            jh = s.get("jh") or {}
            if forced:
                self.kinds[k] = str(forced)
            elif scored:
                self.kinds[k] = str(GK.kind_of_cell(ex, str(jh.get("scenario") or (s.get("floor") or {}).get("scenario")),
                                                    int(s["seed"]), int(jh.get("rep") or 0), l2))
        if os.environ.get("JH_REHEARSE_KIND_SUB"):   # scripts/rehearse.py only: a kind no box could be started for runs on
            from stage import rehearsecap as RC  # noqa: PLC0415 - another kind's boxes (refused outside a rehearsal)
            sub = RC.kind_sub(None)
            self.kinds = {k: sub.get(v, v) for k, v in self.kinds.items()}

    def _box_kind(self, b: dict) -> str | None:
        """The kind a box's lanes may take: its instance type's, unless its recorded GPU model (READY.json `gpu`, the
        nvidia-smi name) is another model, then none (refused, logged once with an event: D122 addendum item 2)."""
        if self.gk_exam is None:
            return None
        gpu = None
        with contextlib.suppress(Exception):
            gpu = self.ops.gpu(b["id"])
        k, why = GK.box_kind(self.gk_exam, b.get("type"), gpu)
        if why and b["id"] not in self.box_refused:
            self.box_refused[b["id"]] = why
            log(f"{self.id}: {b.get('name') or b['id']} refused for scored cells: {why}")
            with contextlib.suppress(Exception):
                append_event(self.job.get("events_path"), {"event": "gpu-kind-box-refused", "job": self.id, "box": b["id"],
                                                           "name": b.get("name"), "why": why, "ts": self.now()})
        return k

    def _kind_waits(self, boxes: dict, present: set[str]) -> None:
        """D122 addendum item 2, Hegemon's wait rule (Nov 24 23:40Z; replaces "ends as gpu kind unavailable after
        max_wait_min"). A map-routed scored cell waits for its kind; it never moves to the other kind. The wait clock of a
        kind runs only while scored cells of it wait AND no box of the kind is alive, preparing or launching
        (`_kinds_around`); a box preparing or launching pauses the clock, a box of the kind alive with a lane (`present`)
        resets it. At gpu_kinds.max_wait_min: an ALERT (event `gpu-kind-unavailable` {alert, waiting}, a log line and
        runs/<lineage>/GPU-KIND-WAITING, rewritten each check, removed when a box of the kind is alive again, with a
        `gpu-kind-returned` event) and the cells KEEP WAITING. At gpu_kinds.void_after_min (no D113 deadline covers a
        waiting shift: GK.void_after_s), and only while another kind has a box alive (a whole-fleet outage ends nothing),
        the waiting cells end invalid "gpu kind unavailable" (cutoff rows); D113's 90 % bar then voids the generation.
        A job that names its kind (a night's rehearsal) waits inside its own time cap instead (addendum item 4).
        Without the key: nothing."""
        if not self.kinds or self.job.get("gpu_kind") or not self._is_scored_arm():
            return
        alert_s, void_s = GK.max_wait_s(self.gk_exam), GK.void_after_s(self.gk_exam)
        todo = [k for k in self.order if self.cells[k]["status"] == "todo" and k in self.kinds]
        want = {self.kinds[k] for k in todo}
        now, prev = self.now(), self.kind_checked
        self.kind_checked = now
        around = set(present) | self._kinds_around(boxes)
        for kind in list(self.kind_gone):
            if kind in present or kind not in want:   # alive again with a lane, or nothing of it waits any more
                self._kind_back(kind, now, returned=kind in present)
        for kind in sorted(want - around):
            g = self.kind_gone.setdefault(kind, {"since": now, "absent_s": 0.0, "last": now, "alerted": False})
            if prev is not None and g["last"] == prev:   # absent at the last check too: the clock adds the interval
                g["absent_s"] += now - prev
            g["last"] = now
        for kind, g in sorted(self.kind_gone.items()):
            cells = [k for k in todo if self.kinds[k] == kind]
            if not g["alerted"] and g["absent_s"] >= alert_s:
                g["alerted"] = True
                log(f"{self.id}: ALERT gpu kind {kind}: no box of the kind alive, preparing or launching for "
                    f"{int(g['absent_s'] / 60)} min (gpu_kinds.max_wait_min {int(alert_s / 60)}); {len(cells)} cell(s) "
                    f"keep waiting, never run on another kind")
                with contextlib.suppress(Exception):
                    append_event(self.job.get("events_path"), {
                        "event": "gpu-kind-unavailable", "alert": True, "waiting": True, "job": self.id, "kind": kind,
                        "cells": len(cells), "absent_s": round(g["absent_s"], 1), "since": iso(g["since"]), "ts": now,
                        "max_wait_min": int(alert_s / 60), "void_after_min": int(void_s / 60)})
            if g["alerted"]:
                self._kind_waiting_file(kind, g, len(cells), now)
            if g["absent_s"] < void_s or not (present - {kind}):
                continue
            why = (f"gpu kind unavailable: no box of kind {kind} alive, preparing or launching for "
                   f"{int(g['absent_s'] / 60)} min (gpu_kinds.void_after_min {int(void_s / 60)}); never run on another "
                   f"kind (D122 addendum item 2; D113's 90 % bar decides the generation)")
            log(f"{self.id}: {why}: {len(cells)} cell(s) end invalid")
            with contextlib.suppress(Exception):
                append_event(self.job.get("events_path"), {
                    "event": "gpu-kind-unavailable", "alert": True, "waiting": False, "ended": len(cells), "job": self.id,
                    "kind": kind, "cells": len(cells), "absent_s": round(g["absent_s"], 1), "since": iso(g["since"]),
                    "ts": now, "void_after_min": int(void_s / 60)})
            for k in cells:
                self._final_invalid(k, why)
                self.rows[k]["cutoff"] = True
            self._kind_back(kind, now, returned=False)

    def _kinds_around(self, boxes: dict) -> set[str]:
        """The kinds with a box alive, preparing or launching (Hegemon's wait rule): every box the fleet view lists (busy,
        free, starved, or not yet prepared for this job), plus the fleet controller's state.json records of the lane
        campaigns (a box pending or running but not yet ready = booting or preparing) and its pending launches. A box
        whose GPU model was refused (`box_refused`) is no box of any kind."""
        out = {k for b in boxes.values() if (k := self._box_kind(b))}
        camps = {c for c in (getattr(self.fleet, "campaigns", None) or os.environ.get("JH_LANE_CAMPAIGNS", "jh-l1")).split(",") if c}
        with contextlib.suppress(Exception):
            st = fstate.load()
            for bid, rec in (st.get("boxes") or {}).items():
                if bid in self.box_refused or not rec.get("active", True) or rec.get("state") not in fconfig.RUNNING_STATES:
                    continue
                if "*" in camps or rec.get("campaign") in camps:
                    k = GK.kind_of_type(self.gk_exam, rec.get("type"))
                    if k:
                        out.add(k)
            for rec in (st.get("pending") or {}).values():
                if "*" in camps or rec.get("campaign") in camps:
                    k = GK.kind_of_type(self.gk_exam, rec.get("type"))
                    if k:
                        out.add(k)
        return out

    def _kind_back(self, kind: str, now: float, returned: bool) -> None:
        """A kind's wait is over (alive again with a lane, nothing of it waits, or its cells ended): its clock goes, its
        line in GPU-KIND-WAITING goes, and after an alert a `gpu-kind-returned` event when a box of it is alive again."""
        g = self.kind_gone.pop(kind, None)
        if not g:
            return
        if g["alerted"]:
            self._kind_waiting_file(kind, None, 0, now)
            if returned:
                log(f"{self.id}: gpu kind {kind} is back after {int((now - g['since']) / 60)} min")
                with contextlib.suppress(Exception):
                    append_event(self.job.get("events_path"), {
                        "event": "gpu-kind-returned", "alert": False, "waiting": False, "job": self.id, "kind": kind,
                        "absent_s": round(g["absent_s"], 1), "since": iso(g["since"]), "ts": now})

    def _kind_waiting_file(self, kind: str, g: dict | None, cells: int, now: float) -> None:
        """runs/<lineage>/GPU-KIND-WAITING: one line per kind whose alert is up, summed over the lane jobs that wait for it
        (their entries in GPU-KIND-WAITING.json under a lock; an entry not re-checked for 15 min is a dead runner's and is
        dropped), rewritten at every check and removed when no entry is left. The driver's LAST.md shows it (a `GPU:`
        line, lineages.py patch; until then the file and the event are the alert). `g` None: this job's entry goes."""
        run = self.job.get("run_dir")
        if not run:
            return
        d = Path(run)
        with contextlib.suppress(Exception), open(d / "GPU-KIND-WAITING.lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            jp = d / "GPU-KIND-WAITING.json"
            ent = read_json(jp, {}) or {}
            key = f"{self.id}#{kind}"
            if g is None:
                ent.pop(key, None)
            else:
                ent[key] = {"kind": kind, "since": g["since"], "absent_s": g["absent_s"], "cells": cells, "checked": now}
            ent = {k: v for k, v in ent.items() if now - float(v.get("checked") or 0) <= 900}
            if not ent:
                jp.unlink(missing_ok=True)
                (d / "GPU-KIND-WAITING").unlink(missing_ok=True)
                return
            jp.write_text(json.dumps(ent, indent=1, sort_keys=True) + "\n")
            lines = []
            for kd in sorted({v["kind"] for v in ent.values()}):
                vs = [v for v in ent.values() if v["kind"] == kd]
                lines.append(f"gpu kind {kd}: no box alive, preparing or launching since {iso(min(v['since'] for v in vs))} "
                             f"({int(max(v['absent_s'] for v in vs) / 60)} min absent); {sum(v['cells'] for v in vs)} "
                             f"scored cells waiting in {len(vs)} arm job(s); last checked {iso(max(v['checked'] for v in vs))}; "
                             f"never moved to another kind; ends at gpu_kinds.void_after_min (D122 addendum item 2)")
            tmp = d / "GPU-KIND-WAITING.tmp"
            tmp.write_text("\n".join(lines) + "\n")
            tmp.replace(d / "GPU-KIND-WAITING")

    # persistence -----------------------------------------------------------------------------------------------
    def save(self) -> None:
        self.sdir.mkdir(parents=True, exist_ok=True)
        st = {"id": self.id, "seq": self.seq, "rows": self.rows,
              "cells": {k: {**{x: c[x] for x in ("status", "attempts", "lost", "avoid", "started")},
                            **({"look_invalid": c["look_invalid"]} if c.get("look_invalid") else {}),
                            **({"timed_out": c["timed_out"]} if c.get("timed_out") else {}),
                            **({"deep_flags": c["deep_flags"]} if c.get("deep_flags") else {})}
                        for k, c in self.cells.items()}}
        tmp = self.sdir / f"state.json.tmp.{os.getpid()}.{threading.get_ident()}"
        tmp.write_text(json.dumps(st, indent=1, default=str))
        os.replace(tmp, self.sdir / "state.json")
        if DCA.key(self.job):   # exam deep_contact_audit (report-only): the shift's summary beside its state
            DCA.write_summary(self.sdir, list(self.rows.values()))
        if DF.on(self.job):     # deep_contact_audit "v2": the shift's FLAGGED / INVALID counts beside it
            DF.write_shift(self.sdir, list(self.rows.values()))

    def resume(self) -> None:
        st = read_json(self.sdir / "state.json", {})
        self.seq = int(st.get("seq") or 0)
        for k, c in (st.get("cells") or {}).items():
            if k in self.cells:
                self.cells[k].update(attempts=int(c.get("attempts") or 0), lost=int(c.get("lost") or 0),
                                     avoid=list(c.get("avoid") or []), started=bool(c.get("started")))
                if c.get("look_invalid"):   # D76
                    self.cells[k]["look_invalid"] = int(c["look_invalid"])
                if isinstance(c.get("timed_out"), dict):   # episode_wall: the cell's TIMED-OUT attempts per cause
                    self.cells[k]["timed_out"] = {x: int(v) for x, v in c["timed_out"].items()}
                if isinstance(c.get("deep_flags"), list):   # deep_contact_audit v2: every attempt's flag record
                    self.cells[k]["deep_flags"] = list(c["deep_flags"])
        rows = st.get("rows") or {}
        for k in self.order:
            res = read_json(self.out / k / "result.json", None)
            if res is None:
                if k in rows and not rows[k].get("valid") and self.cells[k]["lost"] >= MAX_LOST:
                    self.rows[k], self.cells[k]["status"] = rows[k], "done"    # lost too often: final invalid row
                continue
            c = self.cells[k]
            c["attempts"] = max(c["attempts"], 1)
            bm = self._blowup_meta(k, res) if k not in rows else {}
            if (res.get("valid") or c["attempts"] >= self.job["max_attempts"] or blowup_final(res, self.job.get("blowup"))
                    or (bm.get("blowup_scan") or {}).get("verdict") == "blowup"):
                self.rows[k] = rows.get(k) or build_row(self.specs[k], res, {"attempts": c["attempts"], **bm},
                                                            self.job.get("blowup"), self.job.get("lane_boot"))
                if DCA.key(self.job) and DCA.KEY not in self.rows[k]:   # report-only
                    self.rows[k][DCA.KEY] = DCA.row(self.out / k, res)
                if WGD.KEY not in self.rows[k]:   # the lab's wrist guard counts (report-only; absent on older lab trees)
                    wg = WGD.row(self.out / k, res)
                    if wg is not None:
                        self.rows[k][WGD.KEY] = wg
                if DF.on(self.job) and k not in rows and not self._deep_flag_resumed(k, res):
                    continue   # deep_contact_audit v2: a pulled result the last runner never scored, INVALID: retried
                self.rows[k].setdefault("backend", self.job.get("backend") or "isaac")
                c["status"] = "done"
        done = sum(1 for c in self.cells.values() if c["status"] == "done")
        if done:
            log(f"{self.id}: resumed, {done}/{len(self.order)} cells already pulled")

    def _deep_flag_resumed(self, k: str, res: dict) -> bool:
        """deep_contact_audit v2 on resume: the L12 lane rule on a pulled result whose row was never saved. False when
        the rule makes it INVALID with attempts left (its dir is kept aside and the cell runs again, as in _scored)."""
        c, row = self.cells[k], self.rows[k]
        try:
            df = DF.judge(self.out / k, res, row.get(DCA.KEY), self.specs.get(k))
        except Exception as e:  # noqa: BLE001
            df = {"v": 1, "error": f"{e!r}"[:300], "flagged": False, "invalid": None}
        row[DF.ROW] = df
        rec = DF.compact(df, c["attempts"])
        if rec is not None:
            c.setdefault("deep_flags", []).append(rec)
            row["deep_flag_attempts"] = list(c["deep_flags"])
        if not (df.get("invalid") and row.get("valid")):
            return True
        row.update(valid=False, success=False, strict=False, invalid_reason=df["invalid"])
        if c["attempts"] >= self.job["max_attempts"]:
            return True
        del self.rows[k]
        dst = self.out / "_attempts" / f"{k}.a{c['attempts']}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        (self.out / k).rename(dst)
        c.update(status="todo", lane=None)
        return False

    def adopt(self) -> None:
        for name, e in self.ledger.adopt(self.id).items():
            keys = [k for k in e.get("cells") or [] if k in self.cells and self.cells[k]["status"] != "done"]
            if e.get("dup"):   # a tail duplicate (JH_TAIL_DUP): stays a duplicate, never a lane of its cell
                self.dups[name] = {"name": name, "box": e["box"], "port": e.get("port"), "l2_on": e.get("l2_on"),
                                   "run": f"~/jh/runs/{self.slug}/{name}", "cells": list(e.get("cells") or []),
                                   "ts": e.get("ts") or self.now(), "box_name": e["box"]}
                continue
            self.lanes[name] = {"name": name, "box": e["box"], "port": e.get("port"), "l2_on": e.get("l2_on"),
                                "run": f"~/jh/runs/{self.slug}/{name}", "cells": keys, "handled": set(),
                                "ts": e.get("ts") or self.now(), "box_name": e["box"]}
            for k in keys:
                self.cells[k].update(status="running", lane=name)
            log(f"{self.id}: re-adopted lane {name} on {e['box']} ({len(keys)} cells)")

    # the loop --------------------------------------------------------------------------------------------------
    def done(self) -> bool:
        return all(c["status"] == "done" for c in self.cells.values())

    def run(self) -> list[dict]:
        self.resume()
        self.adopt()
        for k, c in self.cells.items():   # a shift the last runner saw start but never closed: close it (lost)
            if c["started"] and c["status"] == "todo":
                self._requeue_lost(k, "runner restarted", "")
                c["avoid"] = [x for x in c["avoid"] if x]
        self.exclude_cells()
        deadline = self.now() + float(self.job.get("timeout_s") or 48 * 3600)
        self.save()
        while not self.done():
            if self.now() > deadline:
                self.give_up("job timeout")
                break
            if self._cancelled():   # JH_DEV_SPECULATE: a speculative arm whose night shipped (never read)
                self.give_up("speculative arm discarded")
                break
            boxes = {b["id"]: b for b in self.fleet.boxes()}
            self.poll(boxes)
            if self.tail_cutoff():
                break
            self.act_rebalance(boxes)
            self.dispatch(boxes)
            self.tail_dups(boxes)
            self.save()
            if self.done():
                break
            self.sleep(POLL_S)
        if self.kinds:   # gpu_kinds only: this job's lines in GPU-KIND-WAITING go with it
            for kind in list(self.kind_gone):
                self._kind_back(kind, self.now(), returned=False)
        self.finish()
        return [self.rows[k] for k in self.order]

    def exclude_cells(self) -> None:
        """Job key `exclude` (stage/scoringplan.py, a lineage's RUN/scoring-plan.json; absent = nothing happens): cell keys
        (stage.exam.cell_key) the plan does not score. Each one still `todo` (never started, or requeued after a restart)
        ends here as an `excluded` row (invalid, no spend, no attempt) and is never dispatched. A cell already running on
        a lane (re-adopted after a restart) runs to its end and a result already pulled stays: the round drops their rows
        before any score. The row is never a final result on disk: without the key the next run dispatches the cell."""
        ex = set(self.job.get("exclude") or ())
        if not ex:
            return
        n = 0
        for k in self.order:
            c = self.cells[k]
            if k in ex and c["status"] == "todo":
                self.rows[k] = {**build_row(self.specs[k], None, {"invalid_reason": "excluded by the scoring plan",
                                                                 "attempts": c["attempts"]}, self.job.get("blowup")),
                                "excluded": True, "usd": 0.0, "backend": self.job.get("backend") or "isaac"}
                c.update(status="done", lane=None)
                n += 1
        if n:
            log(f"{self.id}: scoring plan: {n} cell(s) excluded (never dispatched)")

    def tail_cutoff(self) -> bool:
        """Job option `tail_cutoff: {"after_s": S}` (rehearsals only: Jane's night feedback, never a scored arm). Once
        all but max(1, 10 %) of the cells are done, the rest get S more seconds; then their lanes are stopped (recorded
        pids) and they end invalid with no retry, so one slow layout cannot hold a whole rehearsal. Nov 17: a layout
        whose physics blows up runs each of its two attempts to the policy end in a non-finite state (~15 min each).
        A sim-time-rate floor cannot catch that: the library's long IK searches advance 0 sim-s in 10 min and end
        valid, while the blown-up episodes advance 30-64 sim-s per 10 min."""
        tc = self.job.get("tail_cutoff")
        if not tc:
            return False
        left = [k for k, c in self.cells.items() if c["status"] != "done"]
        if not left or len(left) > max(1, len(self.order) // 10):
            return False
        t = self.job.setdefault("_tail_since", self.now())
        if self.now() - t < float(tc.get("after_s") or 1200):
            return False
        why = f"tail cutoff: unfinished {int(self.now() - t)} s after the rest of the job was done"
        log(f"{self.id}: {why}: {left}")
        by_box: dict[str, dict] = {}
        for name, ln in list(self.lanes.items()):
            if any(k in left for k in ln["cells"]):
                by_box.setdefault(ln["box"], {})[name] = ln["run"]
        for box_id, lanes_ in by_box.items():
            b = self._box_dict(box_id)
            if b:
                with contextlib.suppress(Exception):
                    self.ops.stop(b, lanes_)
                    for name in lanes_:
                        self.ops.cleanup(b, name)
            for name in lanes_:
                self.ledger.release(name)
                self.lanes.pop(name, None)
        for k in left:
            c = self.cells[k]
            if c["started"]:
                t0 = c.get("started_ts")
                self._event("shift-scored", k, {"box": c.get("started_box"), "lane": c.get("started_lane"), "valid": False,
                                                "success": False, "strict": False, "llm_calls": 0, "usd": 0.0,
                                                "wall_s": round(self.now() - t0, 1) if t0 else 0.0, "invalid_reason": why},
                            attempt=c["attempts"] + 1)
                c["started"] = False
            self._final_invalid(k, why)
            self.rows[k]["cutoff"] = True
        self.save()
        return True

    def give_up(self, why: str) -> None:
        """The job's `timeout_s` ran out (only a hard-capped night's rehearsal jobs and lineage-3 rehearsal repeats set
        one, D34/D42; the default is 48 h). Like tail_cutoff: every lane still open is stopped by its recorded pids
        (ops.stop, never a pattern), cleaned up and released (close_lanes), and every unfinished cell ends invalid with
        no retry, marked `cutoff` (so a shared cache never keeps it), its open shift closed with a shift-scored."""
        left = [k for k, c in self.cells.items() if c["status"] != "done"]
        log(f"{self.id}: {why}: {len(left)} cell(s) unfinished, {len(self.lanes)} lane(s) stopped")
        self.close_lanes()
        for k in left:
            c = self.cells[k]
            if c["started"]:
                t0 = c.get("started_ts")
                self._event("shift-scored", k, {"box": c.get("started_box"), "lane": c.get("started_lane"), "valid": False,
                                                "success": False, "strict": False, "llm_calls": 0, "usd": 0.0,
                                                "wall_s": round(self.now() - t0, 1) if t0 else 0.0, "invalid_reason": why},
                            attempt=c["attempts"] + 1)
                c["started"] = False
            self._final_invalid(k, why)
            self.rows[k]["cutoff"] = True
        self.save()

    def finish(self) -> None:
        self.save()
        boxes = {ln["box"] for ln in self.lanes.values()} | {z["box"] for z in self.zombies.values()}
        self.close_dups("job done")
        self._mark_waiting(0)
        self.close_lanes()
        if self.job.get("l2_on"):
            for b in {r.get("box_id") for r in self.rows.values() if r.get("box_id")} | boxes:
                with contextlib.suppress(Exception):
                    stop_tunnel_if_idle(b, self.ledger)

    def close_lanes(self) -> None:
        """The job is over: lanes still open are stopped (recorded pids; a no-op once their script exited) and their
        reservations released. A lane whose last result the final probe pulled while its script was still finishing
        (it writes EXIT a few seconds after the batch ends) used to stay in the ledger with no runner, holding a slot on
        its box (and an L2-on slot) until someone ran `stage status --reap` (dress-l3, Nov 17: a rehearsal repeat)."""
        by_box: dict[str, dict] = {}
        for name, ln in self.lanes.items():
            by_box.setdefault(ln["box"], {})[name] = ln["run"]
        for box_id, lanes_ in by_box.items():
            b = self._box_dict(box_id) or self._box_any(box_id)
            if b:
                with contextlib.suppress(Exception):
                    self.ops.stop(b, lanes_)
                    for name in lanes_:
                        self.ops.cleanup(b, name)
            for name in lanes_:
                self.ledger.release(name)
                self.lanes.pop(name, None)
        if by_box:
            self.save()

    def _box_any(self, box_id: str) -> dict | None:
        fn = getattr(self.fleet, "box_any", None)
        return fn(box_id) if fn else None

    def _box_dict(self, box_id: str) -> dict | None:
        return next((b for b in self.fleet.boxes() if b["id"] == box_id), None)

    # poll -----------------------------------------------------------------------------------------------------
    def poll(self, boxes: dict) -> None:
        self._poll_zombies(boxes)
        by_box: dict[str, list[str]] = {}
        for name, ln in self.lanes.items():
            by_box.setdefault(ln["box"], []).append(name)
        for box_id, names in by_box.items():
            b = boxes.get(box_id) or self._box_any(box_id)
            if b is None:
                self.lose(names, "box left the fleet (spot interruption / stopped)", release=True)
                continue
            q = {n: {"run": self.lanes[n]["run"], "cells": {k: ep_rel(self.specs[k]) for k in self.lanes[n]["cells"]},
                     # v2 (L12 boundary): the digest counts PhysX error lines per class (digest v3)
                     **({"digest": BC.DIGEST_V3 if self.job.get("blowup_check") == "v2" else True}
                        if self.job.get("blowup_check") else {}),
                     # exam deep_contact_audit (stage/deepcontact.py, report-only): the digest copies the audit's lines
                     **({"dca": True} if DCA.key(self.job) else {})}
                 for n in names}
            res = self.ops.probe(b, q)
            if res is None:
                since = self.unreach.setdefault(box_id, self.now())
                if self.now() - since > LOST_AFTER_S:
                    self.lose(names, f"box unreachable for {int(self.now() - since)} s", release=False)
                continue
            self.unreach.pop(box_id, None)
            for n in names:
                self._poll_lane(b, n, (res.get("lanes") or {}).get(n))

    def _poll_lane(self, b: dict, name: str, lr: dict | None) -> None:
        ln = self.lanes[name]
        lr = lr or {"alive": False, "cells": {}}
        for k in list(ln["cells"]):
            if k in ln["handled"]:
                continue
            c = (lr.get("cells") or {}).get(k) or {}
            if (c.get("spec") or c.get("result")) and not self.cells[k]["started"]:
                self.cells[k]["started"] = True
                self.cells[k]["started_box"], self.cells[k]["started_lane"] = b["id"], name
                self.cells[k]["started_ts"] = c.get("spec") or c.get("result")
                self._event("shift-started", k, {"box": b["id"], "box_name": b.get("name"), "lane": name},
                            attempt=self.cells[k]["attempts"] + 1, ts=c.get("spec") or c.get("result"))
            if c.get("result"):
                res = self.ops.pull(b, ln["run"], ep_rel(self.specs[k]), self.out / k)
                if res is None:
                    self.cells[k]["pull_fail"] += 1
                    if self.cells[k]["pull_fail"] >= 3:
                        ln["handled"].add(k)
                        self._requeue_lost(k, "pull failed 3 times", b["id"])
                    continue
                ln["handled"].add(k)
                start = c.get("claim") or c.get("spec")
                lane_s = (c["result"] - start) if start else None
                self._scored(k, res, b, name, lane_s)
        if not lr.get("alive"):
            for k in ln["cells"]:
                if k not in ln["handled"] and self.cells[k]["status"] == "running":
                    ln["handled"].add(k)
                    self._requeue_lost(k, f"lane ended without a result (exit {lr.get('exit')})", b["id"])
            if all(k in ln["handled"] for k in ln["cells"]):
                with contextlib.suppress(Exception):
                    self.ops.cleanup(b, name)
                self.ledger.release(name)
                del self.lanes[name]

    def _poll_zombies(self, boxes: dict) -> None:
        """Lanes on an unreachable box: their cells are requeued, their reservations held (they may still run and
        call Jev) until the box answers (stop them) or leaves the fleet."""
        for name, z in list(self.zombies.items()):
            b = boxes.get(z["box"]) or self._box_any(z["box"])
            if b is None:
                self.ledger.release(name)
                del self.zombies[name]
                continue
            if self.ops.probe(b, {}) is not None:
                with contextlib.suppress(Exception):
                    self.ops.stop(b, {name: z["run"]})
                    self.ops.cleanup(b, name)
                self.ledger.release(name)
                del self.zombies[name]

    def lose(self, names: list[str], why: str, release: bool) -> None:
        for name in names:
            ln = self.lanes.pop(name)
            for k in ln["cells"]:
                if k not in ln["handled"] and self.cells[k]["status"] == "running":
                    self._requeue_lost(k, why, ln["box"])
            if release:
                self.ledger.release(name)
            else:
                self.zombies[name] = ln
            log(f"{self.id}: lane {name} on {ln['box']} lost: {why}")

    def _requeue_lost(self, k: str, why: str, box_id: str) -> None:
        c = self.cells[k]
        if c["started"]:   # close the shift in the console: lost is invalid, never a failure
            t0 = c.get("started_ts")
            self._event("shift-scored", k, {"box": c.get("started_box") or box_id, "lane": c.get("started_lane"),
                                            "valid": False, "success": False, "strict": False, "llm_calls": 0,
                                            "usd": 0.0, "wall_s": round(self.now() - t0, 1) if t0 else 0.0,
                                            "invalid_reason": f"lost: {why}"}, attempt=c["attempts"] + 1)
            c["started"] = False
        c["lost"] += 1
        if c["lost"] >= MAX_LOST:
            self._final_invalid(k, f"lost {c['lost']} times ({why})")
            return
        if box_id not in c["avoid"]:
            c["avoid"].append(box_id)
        if self._adopt_dup(k, box_id, why):   # JH_TAIL_DUP: the cell's next attempt is already running elsewhere
            return
        c.update(status="todo", lane=None)

    def _final_invalid(self, k: str, why: str) -> None:
        self.rows[k] = build_row(self.specs[k], None, {"invalid_reason": why, "attempts": self.cells[k]["attempts"]},
                                 self.job.get("blowup"))
        self.rows[k]["backend"] = self.job.get("backend") or "isaac"
        self.cells[k].update(status="done", lane=None)

    def _blowup_meta(self, k: str, res: dict | None) -> dict:
        """Lineage 12+ (job key `blowup_check`, stage/blowupcheck.py): {"blowup_scan": the pulled episode's check};
        {} without the key, so every other job's rows are exactly as before."""
        if not self.job.get("blowup_check"):
            return {}
        try:
            if self.job.get("blowup_check") == "v2":   # L12 boundary: integrity, cap over-turn, classes, reversal
                return {"blowup_scan": BC.scan(self.out / k, res, self.job.get("backend") or "isaac", "v2",
                                               spec=self.specs.get(k))}   # the cell's own spec: params.kit (supports)
            return {"blowup_scan": BC.scan(self.out / k, res, self.job.get("backend") or "isaac")}
        except Exception as e:  # noqa: BLE001 - a check that cannot run is apparatus (retried), never a pass
            return {"blowup_scan": {"verdict": "apparatus", "why": [f"check failed: {e!r}"[:300]], "m": {}}}

    def _scored(self, k: str, res: dict, b: dict, lane: str, lane_s: float | None) -> None:
        c = self.cells[k]
        c["attempts"] += 1
        # the box's $/h split over its lane slots (capacity, or more if we hold more): a stable per-cell price that
        # does not depend on how full the box happened to be when the cell finished (paired arms compare usd)
        slots = max(1, int(b.get("lanes_fit") or 0), self.ledger.box_lanes(b["id"]))
        meta = {"lane_s": lane_s, "usd_h": b.get("usd_h"), "lanes_on_box": slots,
                "box": b.get("name") or b["id"], "gpu": self.ops.gpu(b["id"]) or b.get("type"), "attempts": c["attempts"]}
        meta.update(self._blowup_meta(k, res))
        row = build_row(self.specs[k], res, meta, self.job.get("blowup"), self.job.get("lane_boot"))
        if DCA.key(self.job):   # exam deep_contact_audit: report-only, never a score / validity / retry input
            row[DCA.KEY] = DCA.row(self.out / k, res)
        wg = WGD.row(self.out / k, res)   # the lab's wrist guard counts (report-only; None on a lab tree without it)
        if wg is not None:
            row[WGD.KEY] = wg
        if DF.on(self.job):     # deep_contact_audit "v2" (L12 lane rule): FLAGGED (scored) / INVALID deep_contact_jump
            try:
                df = DF.judge(self.out / k, res, row.get(DCA.KEY), self.specs.get(k))
            except Exception as e:  # noqa: BLE001 - the rule could not run: stated, never an invalid by itself
                df = {"v": 1, "error": f"{e!r}"[:300], "flagged": False, "invalid": None}
            row[DF.ROW] = df
            if df.get("invalid") and row.get("valid"):   # an outcome-deciding pair flagged with a pose jump: retried
                row.update(valid=False, success=False, strict=False, invalid_reason=df["invalid"])
            rec = DF.compact(df, c["attempts"])
            if rec is not None:   # every attempt's record (an INVALID attempt's row is replaced by its retry)
                c.setdefault("deep_flags", []).append(rec)
                row["deep_flag_attempts"] = list(c["deep_flags"])
        if self.kinds and k in self.kinds and row.get("valid") and not GK.gpu_matches(self.gk_exam, self.kinds[k], row.get("gpu")):
            # D122 addendum item 8 (D114 rule 4 generalised): a row whose GPU is not its kind's is refused, never scored
            row.update(valid=False, success=False, strict=False,
                       invalid_reason=f"gpu kind: ran on {row.get('gpu')!r}, the map's kind is {self.kinds[k]} "
                                      f"({GK.model_of_kind(self.gk_exam, self.kinds[k])})")
        row["box_id"] = b["id"]
        row["backend"] = self.job.get("backend") or "isaac"
        if str(row.get("invalid_reason") or "").startswith(LOOK_INVALID):   # D76: counted per cell, kept on its row
            c["look_invalid"] = int(c.get("look_invalid") or 0) + 1
        if c.get("look_invalid"):
            row["look_invalid_attempts"] = int(c["look_invalid"])
        if row.get("timed_out_cause"):   # episode_wall: every TIMED-OUT attempt of the cell, per cause (the report counts them)
            c.setdefault("timed_out", {})
            c["timed_out"][row["timed_out_cause"]] = int(c["timed_out"].get(row["timed_out_cause"]) or 0) + 1
        if c.get("timed_out"):
            row["timed_out_attempts"] = dict(c["timed_out"])
        self._event("shift-scored", k, {"box": b["id"], "box_name": b.get("name"), "lane": lane}
                    | {x: row[x] for x in ("valid", "success", "strict", "llm_calls", "l1_ms_p95", "usd", "wall_s")}
                    | {x: row[x] for x in ("realtime_calls", "jane_ok", "jane_err", "jev_err", "invalid_reason")}
                    | {x: row[x] for x in ("l1_errors_total", "l1_errors") if x in row}   # D56, only with a count
                    | {x: row[x] for x in ("timed_out_cause",) if x in row},   # episode_wall: a cut episode's cause
                    attempt=c["attempts"])
        c["started"] = False
        if row["valid"] or c["attempts"] >= self.job["max_attempts"] or final_invalid(self.job, row["invalid_reason"]):
            self.rows[k] = row
            c.update(status="done", lane=None)
            return
        # invalid: one more attempt on another lane; keep this attempt's episode dir aside
        dst = self.out / "_attempts" / f"{k}.a{c['attempts']}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        (self.out / k).rename(dst)
        c.update(status="todo", lane=None)
        if b["id"] not in c["avoid"]:
            c["avoid"].append(b["id"])
        log(f"{self.id}: {k} invalid ({row['invalid_reason']}): retry {c['attempts'] + 1}/{self.job['max_attempts']}")

    # rebalance -------------------------------------------------------------------------------------------------
    def act_rebalance(self, boxes: dict) -> None:
        if reference_tag() is not None:   # the reference arm's booked lanes are its own: never moved
            return
        for r in self.fleet.rebalance():
            box_id = r.get("from")
            # only lanes with >= 2 cells: moving a one-cell lane restarts its episode from zero, never faster
            mine = sorted((n for n, ln in self.lanes.items() if ln["box"] == box_id and len(ln.get("cells") or []) >= 2),
                          key=lambda n: -self.lanes[n]["ts"])
            move = int(r.get("lanes") or 0)
            if not mine or move <= 0 or not self.ledger.claim_rebalance(box_id, self.now()):
                continue
            pick = mine[:move]
            b = boxes.get(box_id)
            if b is not None:
                with contextlib.suppress(Exception):
                    self.ops.stop(b, {n: self.lanes[n]["run"] for n in pick})
                    for n in pick:
                        self.ops.cleanup(b, n)
            self.lose(pick, f"rebalanced off starved box {r.get('name') or box_id}", release=True)

    def requeue_orphans(self) -> None:
        """A cell marked running whose lane this runner no longer tracks (neither live nor a zombie) can never finish:
        put it back in the queue (defence in depth; the job-id collision that caused it is fixed in stage.round)."""
        held = {k for ln in list(self.lanes.values()) + list(self.zombies.values()) for k in ln["cells"]}
        for k, c in self.cells.items():
            if c["status"] == "running" and k not in held:
                log(f"{self.id}: {k} was running on no lane: requeued")
                c.update(status="todo", lane=None, started=False)

    # dispatch --------------------------------------------------------------------------------------------------
    def dispatch(self, boxes: dict) -> None:
        self.requeue_orphans()
        todo = [k for k in self.order if self.cells[k]["status"] == "todo"]
        if not todo:
            self.yield_since = self.first_since = None
            self._mark_waiting(0)
            return
        spec = self._speculative()
        if spec and self._others_waiting():   # JH_DEV_SPECULATE: lowest priority, below every other job
            self.yield_since = None
            self._timing_wait(len(todo), "speculative: another job waits")
            return
        led, _ = self.ledger.snapshot()
        held: dict[str, int] = {}
        pheld: dict[str, int] = {}   # Era 2: lanes of weight > 1 per box (stage/laneweight.py's cap)
        for e in led.get("lanes", {}).values():
            if not lane_counts(e):
                continue
            held[e.get("box")] = held.get(e.get("box"), 0) + int(e.get("w", 1))
            if int(e.get("w", 1)) > 1:
                pheld[e.get("box")] = pheld.get(e.get("box"), 0) + 1
        avail = {}
        ref_arm = reference_tag() is not None
        present: set[str | None] = set()   # gpu_kinds only: the kinds that have a lane (busy or free) on a usable box
        for bid, b in boxes.items():
            if (b.get("starved") and not ref_arm) or self.bad_box.get(bid, 0) > self.now():
                continue
            # our lanes there: what the ledger holds, or what the fleet saw running (~/jane-lanes, e.g. a parity batch
            # outside the ledger), whichever is larger
            free = int(b.get("lanes_fit") or 0) - max(held.get(bid, 0), int(b.get("lanes_ours") or 0))
            if free <= 0:
                if self.kinds and int(b.get("lanes_fit") or 0) > 0:
                    present.add(self._box_kind(b))
                continue
            try:
                ok = self.ops.ensure_ready(b, self.job)
            except Exception as e:  # noqa: BLE001 - a box that can't be readied is skipped this round
                log(f"{self.id}: {b.get('name')} not usable: {e!r}")
                self.bad_box[bid] = self.now() + 300
                ok = False
            if ok:
                avail[bid] = free
                if self.kinds:
                    present.add(self._box_kind(b))
        if self.kinds:   # D122 addendum item 2: the wait limit of a kind with no lane (gpu_kinds.max_wait_min)
            self._kind_waits(boxes, {k for k in present if k})
            todo = [k for k in todo if self.cells[k]["status"] == "todo"]
            if not todo:
                self.yield_since = self.first_since = None
                self._mark_waiting(0)
                return
        if not self.nr_recorded and NR.recorded(self.job, rehearsal_tag(), reference_tag()):
            self.nr_recorded = True   # S4: the pool as a night job finds it at its first dispatch (its send)
            self._record_night_dispatch(boxes, led, len(todo))
        held_back = self._apply_night_reserve(boxes, led, avail)   # 0 (and avail untouched) unless it binds now
        total = sum(avail.values())
        if total <= 0:
            self.yield_since = self.first_since = None
            self._mark_waiting(len(todo))
            self._timing_wait(len(todo), "night reserve" if held_back else "night box hold" if self.nh_back
                              else "no free lane")
            if held_back:
                self._note_reserve_held(held_back, len(todo))
            if self.nh_back:
                self._note_box_hold(self.nh_back, len(todo))
            want = getattr(self.fleet, "want", None)   # a fleet view that can bring boxes up (stage/mjlanes.py)
            if want is not None and not spec and not (self.nh_back and not held_back):   # a hold ends by itself
                with contextlib.suppress(Exception):
                    want(len(todo))
            return
        if held_back:
            self._note_reserve_held(held_back, len(todo))
        if self.nh_back:
            self._note_box_hold(self.nh_back, len(todo))
        if self._yield_to_rehearsals(len(todo)):
            self._mark_first(len(todo))   # a first job waiting behind a night's rehearsal still holds the others back
            return
        if self._yield_to_first(len(todo)):
            return
        per = max(1, min(CELLS_PER_LANE, math.ceil(len(todo) / total)))
        if speed_on("JH_TAIL_PACK") and len(todo) <= max(1, int(TAIL_PACK_FRAC * len(self.order))):
            per = 1   # D63: the arm's last cells one per lane, so no straggler waits behind another episode
        if spec:
            per = 1   # JH_DEV_SPECULATE: a lane frees after the one cell it runs (a waiting job never waits for two)
        while todo and any(v > 0 for v in avail.values()):
            progressed = False
            for bid in sorted(avail, key=lambda x: (-avail[x], x)):
                if avail[bid] <= 0 or not todo:
                    continue
                others = any(v > 0 for x, v in avail.items() if x != bid)
                pick, rels, pw = [], set(), 1
                bkind = self._box_kind(boxes[bid]) if self.kinds else None
                for k in todo:
                    if self.kinds and k in self.kinds:
                        if self.kinds[k] != bkind:
                            continue   # D122 addendum item 8: a cell runs only on its kind (waits otherwise)
                        # an avoided box is passed over only when another box of the cell's kind has a free lane
                        if bid in self.cells[k]["avoid"] and any(v > 0 for x, v in avail.items()
                                                                 if x != bid and self._box_kind(boxes[x]) == bkind):
                            continue
                    elif bid in self.cells[k]["avoid"] and others:
                        continue
                    w = self._w(k)   # Era 2: a lane holds cells of one weight, and only where its slots are free
                    if w > avail[bid] or (pick and w != pw) or (w > 1 and self.pcap is not None
                                                                 and pheld.get(bid, 0) >= self.pcap):
                        continue
                    rel = ep_rel(self.specs[k])
                    if rel in rels:
                        continue
                    if getattr(self, "cellpkg", False) and pick and CP.spec_tid(self.specs[k]) != CP.spec_tid(self.specs[pick[0]]):
                        continue   # D108 rule 7: one task's package per lane
                    pick.append(k)
                    pw = w
                    rels.add(rel)
                    if len(pick) >= per:
                        break
                if not pick:
                    continue
                r = self._launch(boxes[bid], pick, int(boxes[bid].get("lanes_fit") or 0))
                if r == "reserve":   # night lane reserve: another round took the room meanwhile (the ledger's check)
                    for x in (self.nr_ctx or {}).get("pool") or ():
                        if x in avail:
                            avail[x] = 0
                    self._note_reserve_held(1, len(todo))
                    continue
                if r == "hold":   # night box hold: a night lane started on this box since the snapshot
                    avail[bid] = 0
                    self._note_box_hold(1, len(todo))
                    continue
                if r == "l2cap":
                    self._timing_wait(len(todo), "L2-on cap")
                    if not self.l2_full_logged:
                        log(f"{self.id}: fleet-wide L2-on cap ({self.ledger.cap_now()}) reached; waiting")
                        self.l2_full_logged = True
                    self._mark_lanes_waiting(len(todo))   # JH_DEV_SPECULATE: a speculative arm leaves L2-on slots too
                    self._mark_first(len(todo), "l2cap")  # `lanes_first`: L2-on arms leave freed L2-on slots to it
                    return
                if r != "ok":
                    avail[bid] = 0
                    continue
                self.l2_full_logged = False
                avail[bid] -= pw
                if pw > 1:
                    pheld[bid] = pheld.get(bid, 0) + 1
                todo = [k for k in todo if k not in pick]
                progressed = True
            if not progressed:
                break
        self._mark_waiting(len(todo))

    # night lane reserve (overseer ruling 2, lineage 12+; stage/nightreserve.py) ------------------------------------
    def _night_reserve(self, boxes: dict) -> dict | None:
        """This non-night job's reserve context now: {pool, n, r, outside, R, kinds, nights}, or None (out of scope, off,
        or no night of its lineage in flight or queued: the dispatch is exactly the old one). The pool: the boxes of the
        in-flight nights' rehearsal kind (none in flight: the queued nights', NR.nights_reserved: the handover between
        two serial nights; `handover` True) (every box without gpu_kinds), not starved; n: their lanes_fit (re-read every
        dispatch)."""
        if not NR.in_scope(self.job, rehearsal_tag(), reference_tag()):
            return None
        cfg = NR.config(fleet_dir())
        if cfg["off"]:
            return None
        nights = NR.nights_reserved(self.job.get("run_dir"))
        if not nights:
            return None
        kinds = {GK.rehearsal_kind(self.gk_exam, x["k"]) for x in nights} if self.gk_exam is not None else set()
        kinds.discard(None)
        pool, n, outside = [], 0, {}
        for bid, b in boxes.items():
            if b.get("starved") or (kinds and self._box_kind(b) not in kinds):
                continue
            pool.append(bid)
            n += int(b.get("lanes_fit") or 0)
            if int(b.get("lanes_ours") or 0) > 0:
                outside[bid] = int(b["lanes_ours"])
        ctx = {"pool": sorted(pool), "n": n, "r": min(int(cfg["lanes"]), n), "R": int(cfg["lanes"]), "outside": outside,
               "kinds": sorted(kinds), "nights": [x["key"] for x in nights],
               "handover": all(x.get("queued") for x in nights)}
        if NR.hold_config(fleet_dir())["on"]:   # night box hold (jh-l12-nightpack): off unless the flag / file says on
            ctx["hold"] = True
        return ctx

    def _apply_night_reserve(self, boxes: dict, led: dict, avail: dict) -> int:
        """Trim this dispatch's free pool lanes to the room the reserve leaves (n - r - other jobs' pool lanes), the
        boxes the loop would take first keeping theirs. -> the lanes held back (0: it does not bind, avail untouched).
        The ledger re-checks every reservation under its lock (Ledger.reserve night_reserve), so a lane another round
        took meanwhile is never exceeded."""
        nr = self.nr_ctx = self._night_reserve(boxes)
        self.nh_back = 0
        if nr is None:
            self.nr_held = self.nh_noted = False
            return 0
        pool = set(nr["pool"])
        if nr.get("hold"):   # night box hold: no new lane of this job on a pool box running a fresh night lane
            for x in NR.night_boxes(led.get("lanes", {}), pool, time.time(), runner_alive, nr.get("hold_max_s", NR.HOLD_MAX_S)):
                if avail.get(x, 0) > 0:
                    self.nh_back += avail[x]
                    avail[x] = 0
        if not self.nh_back:
            self.nh_noted = False
        c = NR.pool_counts(led.get("lanes", {}), pool, nr["outside"])
        room = max(0, nr["n"] - nr["r"] - c["other"])
        order = sorted((x for x in avail if x in pool and avail[x] > 0), key=lambda x: (-avail[x], x))
        have = sum(avail[x] for x in order)
        if have <= room:
            self.nr_held = False
            return 0
        left = room
        for x in order:
            avail[x], left = min(avail[x], left), left - min(avail[x], left)
        return have - room

    def _note_reserve_held(self, n_held: int, n_todo: int) -> None:
        """Once per wait and per set of nights it holds for (a handover gap, `handover` True, is its own line): a log line
        and a `held` record (RUN/night-reserve.jsonl)."""
        nr = self.nr_ctx or {}
        key = (tuple(nr.get("nights") or ()), bool(nr.get("handover")))
        if self.nr_held == key:
            return
        self.nr_held = key
        log(f"{self.id}: night lane reserve: {nr.get('r')} of {nr.get('n')} lanes of kind {','.join(nr.get('kinds') or ['*'])} "
            f"kept for the night ({', '.join(nr.get('nights') or [])}); {n_held} lane(s) held back, {n_todo} cells wait")
        NR.record(self.job.get("run_dir"), {"event": "held", "job": self.id, "phase": self.job.get("phase"),
                                           "arm": self.job.get("arm"), "candidate": self.job.get("candidate"),
                                           "held_back": int(n_held), "cells": int(n_todo), "n_pool": nr.get("n"),
                                           "r": nr.get("r"), "R": nr.get("R"), "kinds": nr.get("kinds"),
                                           "nights": nr.get("nights"), "handover": bool(nr.get("handover"))},
                  t=self.now())

    def _note_box_hold(self, n_held: int, n_todo: int) -> None:
        """Night box hold: once per wait and per set of nights, a log line and a `box-hold` record (RUN/night-reserve.jsonl;
        lanes = the free lanes on night boxes this job did not take at that dispatch)."""
        nr = self.nr_ctx or {}
        key = (tuple(nr.get("nights") or ()), bool(nr.get("handover")))
        if self.nh_noted == key:
            return
        self.nh_noted = key
        log(f"{self.id}: night box hold: {n_held} free lane(s) on boxes running a night lane left alone "
            f"({', '.join(nr.get('nights') or [])}); {n_todo} cells")
        NR.record(self.job.get("run_dir"), {"event": "box-hold", "job": self.id, "phase": self.job.get("phase"),
                                           "arm": self.job.get("arm"), "candidate": self.job.get("candidate"),
                                           "lanes": int(n_held), "cells": int(n_todo), "nights": nr.get("nights"),
                                           "handover": bool(nr.get("handover"))}, t=self.now())

    def _record_night_dispatch(self, boxes: dict, led: dict, n_todo: int) -> None:
        """S4 (i): a night job's first dispatch (the rehearsal send): its pool's lanes free / held by night jobs / held by
        other jobs at that moment, against R (RUN/night-reserve.jsonl `night-dispatch`). Best effort."""
        with contextlib.suppress(Exception):
            kind = self.job.get("gpu_kind")
            pool, n, outside = [], 0, {}
            for bid, b in boxes.items():
                if b.get("starved") or (kind and self.gk_exam is not None and self._box_kind(b) != kind):
                    continue
                pool.append(bid)
                n += int(b.get("lanes_fit") or 0)
                if int(b.get("lanes_ours") or 0) > 0:
                    outside[bid] = int(b["lanes_ours"])
            c = NR.pool_counts(led.get("lanes", {}), set(pool), outside)
            cfg = NR.config(fleet_dir())
            NR.record(self.job.get("run_dir"), {
                "event": "night-dispatch", "job": self.id, "phase": self.job.get("phase"), "arm": self.job.get("arm"),
                "night": self.job.get("night"), "candidate": self.job.get("candidate"), "cells": int(n_todo),
                "kind": kind, "n_pool": n, "boxes": len(pool), "night_lanes": c["night"], "other_lanes": c["other"],
                "free": n - c["night"] - c["other"], "R": cfg["lanes"], "r": min(int(cfg["lanes"]), n),
                "reserve": "off" if cfg["off"] else "on", "nights": [x["key"] for x in NR.nights_in_flight(self.job.get("run_dir"))],
            }, t=self.now())

    # D63 speed levers (lineage 4+) -------------------------------------------------------------------------------
    def _is_scored_arm(self) -> bool:
        return self.job.get("split") in SCORED_SPLITS and self.job.get("phase") != "rehearse"

    def _speculative(self) -> bool:
        """JH_DEV_SPECULATE (lineage 4+): a speculative dev arm (job key `speculative`: {promote_file, cancel_file}, set by
        stage/round.py) still at the lowest priority. Once its promote file exists (a night that did not ship adopted
        it as its dev arm) it is an ordinary scored arm."""
        sp = self.job.get("speculative")
        if not sp:
            return False
        pf = sp.get("promote_file") if isinstance(sp, dict) else None
        return not (pf and Path(pf).exists())

    def _cancelled(self) -> bool:
        sp = self.job.get("speculative")
        cf_ = sp.get("cancel_file") if isinstance(sp, dict) else self.job.get("cancel_file")   # the latter: refarm boxes
        return bool(cf_) and Path(cf_).exists()

    def _others_waiting(self) -> bool:
        """Any other job of this backend waiting for a lane: a night's rehearsal (rehearsal-waiting.json) or any
        non-speculative arm (lanes-waiting.json)."""
        be = self.job.get("backend") or "isaac"
        return bool(rehearsals_waiting(be, self.now(), exclude=self.id) or jobs_waiting(be, self.now(), exclude=self.id))

    def _mark_lanes_waiting(self, n_left: int) -> None:
        """JH_DEV_SPECULATE: every non-speculative job is in lanes_waiting_path() while it has cells and no lane."""
        if not speed_on("JH_DEV_SPECULATE") or self._speculative() or reference_tag() is not None:
            return   # the reference arm on its booked lanes never holds back another job's speculative arm
        if n_left <= 0 and not self.marked_lanes_waiting:
            return
        with contextlib.suppress(Exception), locked_json(lanes_waiting_path(), {"jobs": {}}) as w:
            jobs = w["jobs"]
            for k in [k for k, v in jobs.items() if self.now() - float(v.get("ts") or 0) > 3600]:
                jobs.pop(k, None)
            if n_left > 0:
                jobs[self.id] = {"ts": self.now(), "cells": int(n_left), "backend": self.job.get("backend") or "isaac",
                                 "l2_on": bool(self.job.get("l2_on"))}
            else:
                jobs.pop(self.id, None)
        self.marked_lanes_waiting = n_left > 0

    def _mark_waiting(self, n_left: int) -> None:
        """JH_REHEARSAL_FIRST, a night's rehearsal job: in waiting_path() while it has cells and no lane for them.
        JH_DEV_SPECULATE: every non-speculative job also in lanes_waiting_path(). `lanes_first`: in first_waiting_path()."""
        self._mark_lanes_waiting(n_left)
        self._mark_first(n_left)
        if not (speed_on("JH_REHEARSAL_FIRST") and self.job.get("phase") == "rehearse"):
            return
        if n_left <= 0 and not self.marked_waiting:
            return
        with contextlib.suppress(Exception), locked_json(waiting_path(), {"jobs": {}}) as w:
            jobs = w["jobs"]
            for k in [k for k, v in jobs.items() if self.now() - float(v.get("ts") or 0) > 3600]:
                jobs.pop(k, None)
            if n_left > 0:
                jobs[self.id] = {"ts": self.now(), "cells": int(n_left), "backend": self.job.get("backend") or "isaac"}
            else:
                jobs.pop(self.id, None)
        self.marked_waiting = n_left > 0

    def _yield_to_rehearsals(self, n_todo: int) -> bool:
        """JH_REHEARSAL_FIRST, a scored arm with free lanes in sight: leave them to a night's rehearsal that is waiting
        for a lane (it polls every POLL_S and takes them), for at most YIELD_MAX_S while they stay free (a rehearsal
        that cannot use them never starves the arm). A cell's result does not depend on when it runs: this moves only
        when a scored cell starts, never which cells run or how."""
        if not (speed_on("JH_REHEARSAL_FIRST") and self._is_scored_arm()) or reference_tag() is not None:
            return False
        if not rehearsals_waiting(self.job.get("backend") or "isaac", self.now(), exclude=self.id):
            self.yield_since = None
            return False
        if self.yield_since is None:
            self.yield_since = self.now()
            self._timing_wait(n_todo, "rehearsal first")
        return self.now() - self.yield_since <= YIELD_MAX_S

    # first among scored arms (job key `lanes_first`: the champion repeat, D105) ----------------------------------
    def _first(self) -> bool:
        """This job is first among scored arms (never the reference arm on its booked lanes)."""
        return bool(self.job.get(FIRST_KEY)) and reference_tag() is None

    def _mark_first(self, n_left: int, why: str = "lanes") -> None:
        """A first job is in first_waiting_path() while it has cells and no lane (or no L2-on slot) for them."""
        if not self._first():
            return
        if n_left <= 0 and not self.marked_first:
            return
        with contextlib.suppress(Exception), locked_json(first_waiting_path(), {"jobs": {}}) as w:
            jobs = w["jobs"]
            for k in [k for k, v in jobs.items() if self.now() - float(v.get("ts") or 0) > 3600]:
                jobs.pop(k, None)
            if n_left > 0:
                jobs[self.id] = {"ts": self.now(), "cells": int(n_left), "backend": self.job.get("backend") or "isaac",
                                 "l2_on": bool(self.job.get("l2_on")), "why": why, "scope": first_scope()}
            else:
                jobs.pop(self.id, None)
        self.marked_first = n_left > 0

    def _firsts_ahead(self) -> list[str]:
        """The first jobs this (other, scored) arm leaves freed lanes to; [] for a first job, a non-scored job (day,
        night rehearsal) and the reference arm."""
        if self._first() or not self._is_scored_arm() or reference_tag() is not None:
            return []
        return firsts_waiting(self.job.get("backend") or "isaac", self.now(), bool(self.job.get("l2_on")), exclude=self.id)

    def _yield_to_first(self, n_todo: int) -> bool:
        """A scored arm with free lanes in sight leaves them to a waiting first job (it polls every POLL_S and takes
        them), for at most YIELD_MAX_S while they stay free: as _yield_to_rehearsals, one place lower. Moves only when
        a scored cell starts, never which cells run or how."""
        if not self._firsts_ahead():
            self.first_since = None
            return False
        if self.first_since is None:
            self.first_since = self.now()
            self._timing_wait(n_todo, "champion repeat first")
        return self.now() - self.first_since <= YIELD_MAX_S

    def _dup_eligible(self) -> bool:
        """JH_TAIL_DUP applies to scored L2-off Isaac arms (no Jev calls, no L2-on slot) without a cutoff or timeout."""
        return (speed_on("JH_TAIL_DUP") and self._is_scored_arm() and not self.job.get("l2_on") and not self._speculative()
                and reference_tag() is None
                and (self.job.get("backend") or "isaac") == "isaac" and not self.job.get("tail_cutoff")
                and not self.job.get("timeout_s"))

    def _dup_event(self, state: str, k: str, d: dict, why: str = "") -> None:
        ev = {"ts": iso(), "event": "tail-dup", "job": self.id, "state": state, "cell_key": k, "lane": d["name"],
              "box": d["box"]}
        ev.update({f: self.job[f] for f in ("candidate", "split", "phase", "arm", "night") if self.job.get(f) is not None})
        if os.environ.get("JH_GEN", "").isdigit():
            ev["gen"] = int(os.environ["JH_GEN"])
        if os.environ.get("JH_EXAM_DIGEST"):
            ev["examDigest"] = os.environ["JH_EXAM_DIGEST"]
        if why:
            ev["why"] = why
        append_event(self.job.get("events_path"), ev)

    def tail_dups(self, boxes: dict) -> None:
        """JH_TAIL_DUP (D63): once every cell is dispatched and <= 10 % of the job is still running, each running cell
        gets ONE duplicate lane on another box with a free lane (none while a night's rehearsal waits for a lane). The
        duplicate is the cell's next attempt started early: it is adopted only when the original's lane is lost (the
        rule that requeues a lost cell today), and dropped the moment the original is scored, valid or not. Nothing
        ever reads a duplicate's result unless it was adopted, so finish order decides nothing."""
        if not self._dup_eligible():
            return
        self._poll_dups(boxes)
        if any(c["status"] == "todo" for c in self.cells.values()):
            return
        running = [k for k in self.order if self.cells[k]["status"] == "running"]
        if not running or len(running) > max(1, math.ceil(TAIL_DUP_FRAC * len(self.order))):
            return
        if rehearsals_waiting("isaac", self.now()):
            return
        if self._firsts_ahead():   # `lanes_first`: a waiting first job takes free lanes before a duplicate does
            return
        have = {k for d in self.dups.values() for k in d["cells"]}
        self.nr_ctx = self._night_reserve(boxes)   # a duplicate is a non-night lane: the night lane reserve holds
        led, _ = self.ledger.snapshot()
        held: dict[str, int] = {}
        for e in led.get("lanes", {}).values():
            if lane_counts(e):
                held[e.get("box")] = held.get(e.get("box"), 0) + int(e.get("w", 1))
        excluded = set(self.job.get("exclude") or ())   # scoring plan: a running excluded cell is never duplicated
        for k in running:
            ln = self.lanes.get(self.cells[k]["lane"] or "")
            if k in have or k in excluded or ln is None or self.cells[k]["lost"] + 1 >= MAX_LOST:
                continue
            for bid in sorted(boxes, key=lambda x: (-(int(boxes[x].get("lanes_fit") or 0) - held.get(x, 0)), x)):
                b = boxes[bid]
                if bid == ln["box"] or b.get("starved") or self.bad_box.get(bid, 0) > self.now():
                    continue
                if self.kinds and k in self.kinds and self._box_kind(b) != self.kinds[k]:
                    continue   # D122 addendum item 8 (gpu_kinds only; era2-l11-gate-review2): a duplicate on the other
                    # kind could only be refused (_scored) and would spend the cell's attempt when its lane is lost
                if int(b.get("lanes_fit") or 0) - max(held.get(bid, 0), int(b.get("lanes_ours") or 0)) <= 0:
                    continue
                try:
                    if not self.ops.ensure_ready(b, self.job):
                        continue
                except Exception:  # noqa: BLE001 - not usable now; the original runs on regardless
                    continue
                if self._launch_dup(b, k):
                    held[bid] = held.get(bid, 0) + self._w(k)
                    break

    def _launch_dup(self, b: dict, k: str) -> bool:
        self.seq += 1
        name = f"{self.slug}-{self.seq:03d}"
        port = self.ledger.reserve(self.id, name, b["id"], False, int(b.get("lanes_fit") or 0), [k], dup=True,
                                   **self._wkw([k]), **self._nrkw())
        if port is None:
            self.seq -= 1
            return False
        lane = {"name": name, "run": f"~/jh/runs/{self.slug}/{name}", "port": port, "l2_on": False,
                "specs": [self.specs[k]], "lab_commit": self.job["lab_commit"], "src_content": self.job.get("src_content"),
                "expected_per_h": 3600.0 / float(self.job.get("expected_episode_s") or EXPECTED_EPISODE_S),
                "episode_timeout": int(self.job["episode_timeout"])}
        lane.update(self._look_lane(lane["specs"]))
        lane.update(self._warm_lane([k]))
        lane.update(self._boot_lane())
        lane.update(WC.lane_keys(self.job, lane["specs"]))   # L12 boundary (exam episode_wall); {} without the key
        lane.update(DCA.lane_keys(self.job))   # exam deep_contact_audit (report-only); {} without the key
        try:
            self.ops.launch(b, lane)
        except Exception as e:  # noqa: BLE001
            log(f"{self.id}: duplicate {name} on {b.get('name')} failed: {e!r}")
            self.ledger.release(name)
            self.bad_box[b["id"]] = self.now() + 300
            return False
        d = {"name": name, "box": b["id"], "port": port, "l2_on": False, "run": lane["run"], "cells": [k],
             "ts": self.now(), "box_name": b.get("name")}
        self.dups[name] = d
        log(f"{self.id}: tail duplicate {name} on {b.get('name')} for {k} (used only if its lane is lost)")
        self._dup_event("launched", k, d)
        return True

    def _poll_dups(self, boxes: dict) -> None:
        """Drop the duplicates whose cell no longer runs on another lane (scored, final or adopted elsewhere), and free
        the ledger slot of one whose script exited (its run dir stays on the box until it is dropped or adopted)."""
        live: dict[str, list[str]] = {}
        for name, d in list(self.dups.items()):
            k = d["cells"][0] if d["cells"] else None
            c = self.cells.get(k) if k else None
            if c is None or c["status"] != "running" or c["lane"] == name:
                self._drop_dup(name, "original scored" if c is not None and c["status"] == "done" else "not needed")
                continue
            if (boxes.get(d["box"]) or self._box_any(d["box"])) is None:
                self.ledger.release(name)
                self.dups.pop(name, None)
                self._dup_event("dropped", k, d, "its box left the fleet")
                continue
            if not d.get("exited"):
                live.setdefault(d["box"], []).append(name)
        for box_id, names in live.items():   # one probe per box
            b = boxes.get(box_id) or self._box_any(box_id)
            res = None
            with contextlib.suppress(Exception):
                res = self.ops.probe(b, {n: {"run": self.dups[n]["run"],
                                            "cells": {k: ep_rel(self.specs[k]) for k in self.dups[n]["cells"]}}
                                        for n in names})
            for n in names:
                lr = ((res or {}).get("lanes") or {}).get(n)
                if lr is not None and not lr.get("alive"):
                    self.dups[n]["exited"] = True
                    self.ledger.release(n)

    def _drop_dup(self, name: str, why: str) -> None:
        d = self.dups.pop(name, None)
        if d is None:
            return
        b = self._box_dict(d["box"]) or self._box_any(d["box"])
        if b:
            with contextlib.suppress(Exception):
                self.ops.stop(b, {name: d["run"]})
                self.ops.cleanup(b, name)
        self.ledger.release(name)
        self._dup_event("dropped", d["cells"][0] if d["cells"] else "", d, why)

    def close_dups(self, why: str) -> None:
        for name in list(self.dups):
            self._drop_dup(name, why)

    def _adopt_dup(self, k: str, box_id: str, why: str) -> bool:
        """The original lane of k was lost: its duplicate (on another box) becomes the cell's lane, exactly as the
        requeued attempt would have. -> True when adopted."""
        d = next((x for x in self.dups.values() if k in x["cells"] and x["box"] != box_id), None)
        if d is None:
            return False
        self.dups.pop(d["name"], None)
        if d.get("exited"):   # finished (or died) after its slot was freed: re-hold it until its result is pulled
            self.ledger.reserve(self.id, d["name"], d["box"], False, 10 ** 6, [k], **self._wkw([k], cap=False),
                                **({"night": self.nr_mark} if self.nr_mark is not None else {}))
        else:
            self.ledger.undup(d["name"])
        self.lanes[d["name"]] = {"name": d["name"], "box": d["box"], "port": d.get("port"), "l2_on": False,
                                 "run": d["run"], "cells": [k], "handled": set(), "ts": d["ts"],
                                 "box_name": d.get("box_name")}
        self.cells[k].update(status="running", lane=d["name"])
        log(f"{self.id}: {k}: lane lost ({why}); its tail duplicate {d['name']} is now its lane")
        self._dup_event("adopted", k, d, why)
        return True

    def _launch(self, b: dict, keys: list[str], capacity: int) -> str:
        self.seq += 1
        name = f"{self.slug}-{self.seq:03d}"
        l2 = bool(self.job.get("l2_on"))
        port = self.ledger.reserve(self.id, name, b["id"], l2, capacity, keys, **self._wkw(keys), **self._nrkw())
        if port is None:
            self.seq -= 1
            why = getattr(self.ledger, "last_refusal", lambda: None)()
            if why in ("reserve", "hold"):
                return why
            return "l2cap" if l2 and self.ledger.l2_count() >= self.ledger.cap else "full"
        lane = {"name": name, "run": f"~/jh/runs/{self.slug}/{name}", "port": port, "l2_on": l2,
                "specs": [self.specs[k] for k in keys], "lab_commit": self.job["lab_commit"],
                "src_content": self.job.get("src_content"),
                "expected_per_h": 3600.0 / float(self.job.get("expected_episode_s") or EXPECTED_EPISODE_S),
                "episode_timeout": int(self.job["episode_timeout"])}
        lane.update(self._look_lane(lane["specs"]))
        lane.update(self._warm_lane(keys))
        lane.update(self._boot_lane())
        lane.update(WC.lane_keys(self.job, lane["specs"]))   # L12 boundary (exam episode_wall); {} without the key
        lane.update(DCA.lane_keys(self.job))   # exam deep_contact_audit (report-only); {} without the key
        try:
            self.ops.launch(b, lane)
        except Exception as e:  # noqa: BLE001 - the cells stay queued; the box sits out 5 min
            log(f"{self.id}: launch {name} on {b.get('name')} failed: {e!r}")
            self.ledger.release(name)
            self.bad_box[b["id"]] = self.now() + 300
            return "error"
        self.lanes[name] = {"name": name, "box": b["id"], "port": port, "l2_on": l2, "run": lane["run"], "cells": list(keys),
                            "handled": set(), "ts": self.now(), "box_name": b.get("name")}
        for k in keys:
            self.cells[k].update(status="running", lane=name)
        log(f"{self.id}: lane {name} on {b.get('name')} :{port} {'L2-on' if l2 else 'L2-off'}: {', '.join(keys)}")
        self._timing("lane-launched", {"lane": name, "box": b["id"], "box_name": b.get("name"), "cells": len(keys),
                                       "l2_on": l2, **({"waited_s": round(self.now() - self.waiting_since, 1)}
                                                       if self.waiting_since is not None else {})})
        self.waiting_since = None
        return "ok"

    def _nrkw(self) -> dict:
        """reserve() kwargs for the night lane reserve: the entry's `night` mark (lineage 12+) and, while it governs this
        dispatch, its context; {} for every other job (the old call exactly)."""
        return {**({"night_reserve": self.nr_ctx} if self.nr_ctx is not None else {}),
                **({"night": self.nr_mark} if self.nr_mark is not None else {})}

    def _wkw(self, keys: list[str], cap: bool = True) -> dict:
        """Era 2: reserve() kwargs for a lane of these cells ({} for weight 1: the old call exactly)."""
        w = max([self._w(k) for k in keys] or [1])
        if w == 1:
            return {}
        return {"weight": w, "particle_cap": self.pcap if cap else None}

    def _boot_lane(self) -> dict:
        """D109 rule 2: {"lane_boot": ...} when the job asks for a server boot (exam `lane_boot`); {} otherwise."""
        return {"lane_boot": self.job["lane_boot"]} if self.job.get("lane_boot") else {}

    def _warm_lane(self, keys: list[str]) -> dict:
        """Era 2: {"warm": True} for a lane of weight > 1 (lane.sh warms the box's particle shader cache first); {}
        otherwise, so every other lane script is exactly as before."""
        return {"warm": True} if max([self._w(k) for k in keys] or [1]) > 1 else {}

    @staticmethod
    def _look_lane(specs: list[dict]) -> dict:
        """D76: {"look": [...]} for a lane whose cells ask the box's look server (lane.sh starts it); {} otherwise, so
        every other lane (and its launch script) is exactly as before."""
        t = look_targets(specs)
        return {"look": t} if t else {}

    # timing (JH_TIMING_EVENTS=1, lineage 4+) -------------------------------------------------------------------
    def _timing(self, kind: str, extra: dict) -> None:
        """lane-launched / lanes-waiting: the job's identity (gen, examDigest, candidate, split, phase, arm, night,
        backend, job) plus `extra`. The lane launch is what turns cells-waiting into server-start time: the lane's
        first shift-started follows once its simulator is up."""
        if not timing_on():
            return
        ev = {"ts": iso(), "event": kind, "job": self.id}
        for f, env in (("gen", "JH_GEN"), ("examDigest", "JH_EXAM_DIGEST"), ("lineage", None)):
            v = self.job.get(f)
            if v is None and env and os.environ.get(env):
                v = int(os.environ[env]) if f == "gen" and os.environ[env].isdigit() else os.environ[env]
            if v is not None:
                ev[f] = v
        ev.update({f: self.job[f] for f in ("candidate", "split", "phase", "arm", "night") if self.job.get(f) is not None})
        ev["backend"] = self.job.get("backend") or "isaac"
        ev.update(extra)
        append_event(self.job.get("events_path"), ev)

    def _timing_wait(self, n: int, why: str) -> None:
        """One lanes-waiting per wait (cells queued, no lane to put them on); the next lane-launched ends it."""
        if self.waiting_since is None:
            self.waiting_since = self.now()
            self._timing("lanes-waiting", {"cells": n, "reason": why})

    # events ----------------------------------------------------------------------------------------------------
    def _event(self, kind: str, k: str, extra: dict, attempt: int, ts: float | None = None) -> None:
        """shift-started / shift-scored (the console's contract/CONTRACT.md section 1): ts, event, gen, examDigest, a `shift` id
        shared by the started/scored pair of one attempt, candidate, split, phase, cell = "<scenario>#<rep>" (the
        string round.py's arm-started lists), box = instance id, lane; scored adds success, strict, valid, llm_calls,
        l1_ms_p95 (only when measured), usd, wall_s. Optional (additive): arm and night, copied from the job when
        round.py set them (round.arm_tags: the arm's unique name, and the night whose library it scores)."""
        s = self.specs[k]
        jh = s.get("jh") or {}
        shift = hashlib.sha256(f"{self.id}|{k}|a{attempt}|l{self.cells[k]['lost']}".encode()).hexdigest()[:16]
        ev = {"ts": iso(ts), "event": kind}
        for f, env in (("gen", "JH_GEN"), ("examDigest", "JH_EXAM_DIGEST"), ("lineage", None)):
            v = self.job.get(f)
            if v is None and env and os.environ.get(env):
                v = int(os.environ[env]) if f == "gen" and os.environ[env].isdigit() else os.environ[env]
            if v is not None:
                ev[f] = v
        ev.update({"shift": shift, "backend": self.job.get("backend") or "isaac",
                   "candidate": self.job.get("candidate") or jh.get("candidate"),
                   "split": self.job.get("split") or jh.get("split"), "phase": self.job.get("phase") or jh.get("phase"),
                   "cell": f"{jh.get('scenario')}#{int(jh.get('rep', 0))}", "cell_key": k, "seed": s["seed"],
                   "attempt": attempt})
        ev.update({f: self.job[f] for f in ("arm", "night") if self.job.get(f) is not None})   # round.arm_tags (additive)
        ev.update({x: v for x, v in extra.items() if not (x == "l1_ms_p95" and v is None)})
        ev["id"] = f"{shift}:{kind}"
        sf = self.job.get("sealed_feed")   # R2-AS4-S1 v3 (council Q1): only a sealed static-only final held-out arm
        if sf and kind == "shift-scored":   # the event as before -> the private raw audit; the live copy without
            append_event(sf["audit_path"], ev)   # success / strict until final.json (stage/staticcomplete.py)
            ev = {**{x: v for x, v in ev.items() if x not in sf["withhold"]}, "outcome_withheld": sf["rule"]}
        append_event(self.job.get("events_path"), ev)


BACKENDS = {"isaac", "mujoco"}   # D24/D33: MuJoCo cells run on CPU lanes (stage/mjlanes.py: MjFleetView + MjBoxOps)


def mujoco_part(job: dict, specs: list[dict], scene_sha256: str) -> dict:
    """A job's MuJoCo part: its own id (lanes, ledger), state dir and backend; same out_dir, events, phase, arm."""
    sub = {k: v for k, v in job.items() if k != "routing"}
    # a parent with its own lane state dir (stage/round.py shared_cells_claimed, exam shared_claims) keeps its MuJoCo
    # part's next to it; every other job: "_lanes-mujoco" as before
    sub.update(id=f"{job['id']}-mj", backend="mujoco", cells=specs, scene_sha256=scene_sha256,
               lanes_dir=f"{job['lanes_dir']}-mujoco" if job.get("lanes_dir") else "_lanes-mujoco",
               expected_episode_s=job.get("mj_expected_episode_s") or 150)
    return sub


def run_job(job: dict, fleet=None, ops=None, ledger: Ledger | None = None, sleep=time.sleep, now=time.time,
            mujoco: tuple | None = None) -> list[dict]:
    """Run every cell of the job across the fleet's lanes; one row per cell, in job order (see the module doc).

    job["routing"] (the lineage exam's `routing` key, stage/routing.py; absent = every cell on Isaac exactly as
    before) splits the job by each cell's backend, a pure function of (real scenario, L2): the Isaac part keeps the
    job id and runs on `fleet`/`ops` (default FleetView/BoxOps), the MuJoCo part runs as job id + "-mj" on CPU lanes
    (`mujoco` = (fleet, ops); default stage.mjlanes MjFleetView/MjBoxOps), both at once; rows come back merged in job
    order, each with its `backend`. The queue, retries, ledger, events and rows are backend-agnostic.
    job["backend"] = "mujoco" (no routing) runs the whole job on MuJoCo lanes; it needs job["scene_sha256"]."""
    from . import routing as R  # noqa: PLC0415

    routing = R.check(job.get("routing"))
    backend = job.get("backend") or "isaac"
    if routing is None:
        if backend not in BACKENDS and ops is None:
            raise NotImplementedError(f"backend {backend!r}: no lane ops (only {sorted(BACKENDS)}); pass ops=")
        if backend == "mujoco" and ops is None:
            if not job.get("scene_sha256"):
                raise ValueError("a MuJoCo job needs scene_sha256 (the exam's routing.scene_sha256)")
            fleet, ops = _mujoco_pair(job, mujoco)
        return JobRun(job, fleet=fleet, ops=ops, ledger=ledger, sleep=sleep, now=now).run()
    if backend != "isaac":
        raise ValueError(f"a routed job is an Isaac job with MuJoCo-routed cells (backend {backend!r})")
    parts = R.split(job["cells"], routing)
    order = [s.get("cell_key") or exam.cell_key((s.get("jh") or {}).get("scenario") or s["floor"]["scenario"], s["seed"])
             for s in job["cells"]]
    subs: list[tuple] = []
    if parts.get("isaac"):
        subs.append(({k: v for k, v in job.items() if k != "routing"} | {"cells": parts["isaac"]}, fleet, ops))
    if parts.get("mujoco"):
        if job.get("l2_on"):
            raise ValueError(f"job {job['id']}: an L2-on job routed cells to MuJoCo (routing must keep L2 on on Isaac)")
        mj = mujoco_part(job, parts["mujoco"], routing["scene_sha256"])
        subs.append((mj, *_mujoco_pair(mj, mujoco)))
    if len(subs) == 1:
        rows = JobRun(subs[0][0], fleet=subs[0][1], ops=subs[0][2], ledger=ledger, sleep=sleep, now=now).run()
    else:
        log(f"{job['id']}: routed: {len(parts.get('isaac') or [])} cells on Isaac, {len(parts['mujoco'])} on MuJoCo")
        res: dict = {}

        def go(i: int, sub: dict, fl, op) -> None:
            try:
                res[i] = JobRun(sub, fleet=fl, ops=op, ledger=ledger, sleep=sleep, now=now).run()
            except BaseException as e:  # noqa: BLE001 - re-raised below, after the other part finished
                res[i] = e

        th = [threading.Thread(target=go, args=(i, *s), name=f"job-{s[0]['id']}", daemon=True) for i, s in enumerate(subs)]
        for t in th:
            t.start()
        for t in th:
            t.join()
        bad = [r for r in res.values() if isinstance(r, BaseException)]
        if bad:
            raise bad[0]
        rows = [r for i in sorted(res) for r in res[i]]
    by = {r["cell_key"]: r for r in rows}
    return [by[k] for k in order]


def _mujoco_pair(job: dict, given: tuple | None) -> tuple:
    if given is not None:
        return given
    from . import mjlanes  # noqa: PLC0415

    return mjlanes.MjFleetView(), mjlanes.MjBoxOps(scene_sha256=job["scene_sha256"])


# ------------------------------------------------------------------------------------------------ status / reap
def status(reap: bool = False, ops=None, fleet=None) -> dict:
    """Our lanes per box (ledger), the L2-on reservations against the cap; reap=True drops reservations whose runner
    is dead and whose lane is not alive on its box (or whose box left the fleet)."""
    ledger = Ledger()
    fleet = fleet or FleetView(refresh=False)
    if reap:
        ops = ops or BoxOps()
        boxes = {b["id"]: b for b in fleet.boxes()}
        led, _ = ledger.snapshot()
        stale = {n: e for n, e in led.get("lanes", {}).items() if not runner_alive(e.get("runner"))}
        by_box: dict[str, dict] = {}
        for n, e in stale.items():
            by_box.setdefault(e["box"], {})[n] = e
        for bid, ents in by_box.items():
            # a box outside this view (another campaign: a side run's own, a MuJoCo CPU box) is still probed when it
            # is running in the fleet: released without a look, a lane still alive there lost its reservation
            b = boxes.get(bid) or fleet.box_any(bid)
            if b is None:
                for n in ents:
                    ledger.release(n)
                continue
            res = ops.probe(b, {n: {"run": f"~/jh/runs/x/{n}", "cells": {}} for n in ents})
            if res is None:
                continue
            for n in ents:
                if not ((res.get("lanes") or {}).get(n) or {}).get("alive"):
                    ledger.release(n)
                    with contextlib.suppress(Exception):
                        ops.cleanup(b, n)
    led, l2 = ledger.snapshot()
    per_box: dict[str, dict] = {}
    for n, e in sorted(led.get("lanes", {}).items()):
        d = per_box.setdefault(e.get("box"), {"lanes": 0, "l2_on": 0, "jobs": set()})
        d["lanes"] += 1
        d["l2_on"] += 1 if e.get("l2_on") else 0
        d["jobs"].add(e.get("job"))
    return {"boxes": {k: {**v, "jobs": sorted(v["jobs"])} for k, v in per_box.items()},
            "l2_on": {"lanes": len(l2.get("lanes", {})), "cap": l2.get("cap", L2ON_CAP)},
            "lanes": led.get("lanes", {})}
