"""Night lane reserve (overseer ruling 2, Nov 30; lineage 12+): while a night of the lineage is in flight, the lanes a
night's rehearsal can use keep at least R of them free or held by night work, so the night's first pass finds one free
lane per cell (C <= R) whatever else runs (the D64 speculative dev pair, the other round's day / dev arms, the champion
repeat "paired", tail duplicates). Scheduling only: it moves WHEN a non-night lane starts, never which cells run, their
seeds, libraries, rules or what a cell computes; a running cell is never stopped (a killed-and-requeued cell would
favour short episodes). Off outside nights: then every job fills every lane exactly as before.

- In flight: RUN/night-slots.json `running` has an entry whose pid is alive (stage/round.py night_slot holds it for
  the whole night: Jane's coding, every rehearsal, the repeats). RUN = the job's `run_dir`.
- Handover (jh-l12-handover, Dec 1): with no night in flight but a night of the run queued for a slot (`queue`, a live
  pid), the reserve holds too (nights_reserved). Serial nights hand the slot over by polling: night j frees it and the
  next queued night takes it at its own next poll, up to SLOT_POLL_S (30 s) later; without this, a waiting non-night
  job dispatching in that gap took the lanes night j's rehearsal had just freed (2 cells per lane, ~30 min) and the
  next night's first send found more than N - R of them busy. So the reserve holds for the whole nights phase: from
  the first night's slot to the end of the last night anyone has queued. A dead round's entries hold nothing (the
  same live-pid test), and with a night in flight the queued ones change nothing (its pool as before).
- Scope: jobs of a lineage run dir runs/lineage-N with N >= FROM_LINEAGE (12), Isaac backend, not a night job (phase
  `rehearse`: a night's rehearsal legs, its cache-miss old leg and its repeats), not the reference arm
  (JH_REFERENCE_ARM_BOXES) and not scripts/rehearse.py (JH_REHEARSE_BOXES): those keep their behaviour exactly.
  basefill (phase `rehearse`, arm `basefill-*`) is NOT night work: it fills a round's old-leg cache before that round's
  own nights start, so it can only overlap another round's night, and the reserve holds it like any other job.
- Night lanes in the ledger: a lane-ledger entry of a lineage-12+ job carries `night` (True: a night job's lane; False:
  any other, basefill included); an entry without it (a runner from before this change, e.g. gen 0's round) is a night
  lane when its job id is a `rehearse` phase job's (stage/round.py job_id).
- Pool: the boxes of the in-flight nights' rehearsal GPU kind (exam gpu_kinds: stage/gpukind.py rehearsal_kind; no
  key: every box). N = their lanes_fit (running, ready, not starved: what a rehearsal could use), re-read at every
  dispatch, so a reclaim re-derives the cap. R_eff = min(R, N). A non-night lane on a pool box starts only while
  (non-night lanes on pool boxes) + its weight <= N - R_eff, checked atomically under the lane ledger's flock
  (stage/lanes.py Ledger.reserve), so concurrent rounds and processes can never overshoot. Lanes on other boxes are
  untouched (a rehearsal cannot use them).
- R: the operator file fleet/night-reserve.json {"lanes": R, "why": ...} read at every dispatch (no restart); absent,
  DEFAULT_LANES (84 = the exam night max_cells). Kill switch: {"off": true, "why": ...} (or "lanes": 0) in that file.
- Record (S4, read by scripts/night_reserve_report.py): RUN/night-reserve.jsonl, one line per night job's first
  dispatch (`night-dispatch`: pool lanes free / held by night / held by other jobs at that moment) and one per wait of a
  non-night job held back by the reserve (`held`). Never events.jsonl (nothing that reads it sees a new line).
- Night box hold (jh-l12-nightpack, Dec 1; OFF unless JH_NIGHT_BOX_HOLD=1 or fleet/night-box-hold.json {"on": true}):
  while the reserve governs a non-night job (the same scope and the same nights: in flight, or queued in a handover),
  that job starts no new lane on a pool box that runs a night lane (each extra lane on a box adds ~2.4 min to a
  rehearsal run, research/L12-speed/nightwall.md); it uses the other boxes or waits. The hold ends on a box when its
  night lanes leave the ledger (the night job releases them as they end). A night lane whose runner is dead or that
  is older than HOLD_MAX_S holds nothing (a stale entry can never pin a box), so a held job waits at most until the
  night lanes on that box end. It only removes boxes from a non-night job's choice: the reserve's count (S4 (i)), the
  night jobs, which cells run, seeds and results are untouched. Operator file (re-read every dispatch, no restart):
  {"on": false} turns it off whatever the env says, {"on": true} turns it on; absent: the env flag (default off).
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
from pathlib import Path

DEFAULT_LANES = 84             # exam night max_cells (night/run.py RECIPE_DEFAULTS, the seed recipe): one lane per cell
FROM_LINEAGE = 12              # lineage 12+ (overseer ruling 2): earlier lineages, smoke and test runs never see it
FILE = "night-reserve.json"    # operator file next to the lane ledger (fleet/), like fleet/l2on-cap.json
RECORD = "night-reserve.jsonl"
NIGHT_PHASE = "rehearse"
_NIGHT_JOB = re.compile(r"-rehearse-[0-9a-f]{8}(-mj)?$")   # stage/round.py job_id: {run}-{cand}-{phase}-{sha8}
HOLD_ENV = "JH_NIGHT_BOX_HOLD"       # "1": the night box hold (module doc); unset / anything else: off (the old dispatch)
HOLD_FILE = "night-box-hold.json"    # operator file next to the lane ledger: {"on": bool, "why": ...}, wins over the env
HOLD_MAX_S = 45 * 60                 # a night lane older than this holds nothing (rehearsal lanes run one run: g1 max 30.5 min)


def lineage_of(run_dir) -> int | None:
    """N for a lineage's run dir (.../lineage-N), else None (smoke runs, tests). The reference arm's work dir
    (.../reference/runs/lineage-N, stage/refarm.py work_dir) is not a lineage's run dir: None (it runs no night, and with
    or without its booked boxes it keeps its behaviour exactly)."""
    p = Path(str(run_dir or ""))
    m = re.fullmatch(r"lineage-(\d+)", p.name)
    if not m or "reference" in p.parts:
        return None
    return int(m.group(1))


def config(fleet_dir) -> dict:
    """{"lanes": R, "off": bool, "why": str, "source": "file" | "default"} from fleet/night-reserve.json (re-read on every
    call: the operator moves R or turns it off without a restart). An unreadable file is the default (never silently off)."""
    p = Path(fleet_dir) / FILE
    with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
        d = json.loads(p.read_text())
        lanes = int(d.get("lanes", DEFAULT_LANES))
        return {"lanes": max(0, lanes), "off": bool(d.get("off")) or lanes <= 0, "why": str(d.get("why") or ""),
                "source": "file"}
    return {"lanes": DEFAULT_LANES, "off": False, "why": "", "source": "default"}


def night_job(job: dict) -> bool:
    """A night's work: its rehearsal legs (incl. a cache-miss old leg) and repeats: phase `rehearse`, arm not basefill."""
    job = job or {}
    return job.get("phase") == NIGHT_PHASE and not str(job.get("arm") or "").startswith("basefill")


def night_lane(entry: dict) -> bool:
    """A lane-ledger entry of a night job: its `night` mark (written by a lineage-12+ runner with this change), else its
    job id is a `rehearse` phase job's (an older runner: the same ids, no mark)."""
    entry = entry or {}
    if "night" in entry:
        return bool(entry["night"])
    return bool(_NIGHT_JOB.search(str(entry.get("job") or "")))


def mark(job: dict, rehearse_tag: str | None, reference_tag: str | None) -> bool | None:
    """The `night` mark this job's ledger entries carry: True / False for a lineage-12+ Isaac job, None (no key: the
    entry exactly as before) for everything else (lineages 1-11, tests, scripts/rehearse.py, the reference arm)."""
    n = lineage_of((job or {}).get("run_dir"))
    if n is None or n < FROM_LINEAGE or rehearse_tag is not None or reference_tag is not None \
            or (job.get("backend") or "isaac") != "isaac":
        return None
    return night_job(job)


def _alive(pid) -> bool:
    try:
        p = int(pid)
    except (TypeError, ValueError):
        return False
    if p <= 1:
        return False
    try:
        os.kill(p, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def nights_in_flight(run_dir) -> list[dict]:
    """[{key, k, pid, ts}] of RUN/night-slots.json `running` entries whose pid is alive (night_slot's own test)."""
    try:
        s = json.loads((Path(str(run_dir)) / "night-slots.json").read_text())
    except (OSError, ValueError, TypeError):
        return []
    out = []
    for key, v in sorted(((s or {}).get("running") or {}).items()):
        if isinstance(v, dict) and _alive(v.get("pid")):
            out.append({"key": key, "k": int(v.get("k") or 0), "pid": v.get("pid"), "ts": v.get("ts")})
    return out


def nights_reserved(run_dir) -> list[dict]:
    """The nights the reserve holds lanes for: those in flight (nights_in_flight, exactly as before); with none in flight,
    the nights queued for a slot whose pid is alive, each marked `queued` (the handover gap between two serial nights,
    module doc). [] outside every nights phase."""
    run = nights_in_flight(run_dir)
    if run:
        return run
    try:
        s = json.loads((Path(str(run_dir)) / "night-slots.json").read_text())
    except (OSError, ValueError, TypeError):
        return []
    return [{"key": key, "k": int(v.get("k") or 0), "pid": v.get("pid"), "ts": v.get("ts"), "queued": True}
            for key, v in sorted(((s or {}).get("queue") or {}).items()) if isinstance(v, dict) and _alive(v.get("pid"))]


def in_scope(job: dict, rehearse_tag: str | None, reference_tag: str | None) -> bool:
    """Does the reserve govern this job's new lanes (lineage >= FROM_LINEAGE, Isaac, not night work, not the reference
    arm, not scripts/rehearse.py)?"""
    n = lineage_of((job or {}).get("run_dir"))
    return (n is not None and n >= FROM_LINEAGE and not night_job(job) and (job.get("backend") or "isaac") == "isaac"
            and rehearse_tag is None and reference_tag is None)


def recorded(job: dict, rehearse_tag: str | None, reference_tag: str | None) -> bool:
    """Is this a night job of a lineage >= FROM_LINEAGE whose first dispatch is recorded (S4)?"""
    return mark(job, rehearse_tag, reference_tag) is True


def pool_counts(lanes: dict, pool: set, outside: dict | None = None) -> dict:
    """{night, other} lanes on pool boxes in a ledger's `lanes` (other = everything that is not a night lane: dev, day,
    repeat, speculative, duplicates). `outside` {box: lanes the fleet saw running beyond the ledger} counts as other."""
    night = other = 0
    held: dict[str, int] = {}
    for e in (lanes or {}).values():
        b = e.get("box")
        if b not in pool:
            continue
        w = int(e.get("w", 1))
        held[b] = held.get(b, 0) + w
        if night_lane(e):
            night += w
        else:
            other += w
    for b, n in (outside or {}).items():
        if b in pool and int(n) > held.get(b, 0):
            other += int(n) - held.get(b, 0)
    return {"night": night, "other": other}


def refuses(lanes: dict, box_id: str, weight: int, ctx: dict | None) -> bool:
    """Under the ledger lock: would a new non-night lane of `weight` on box_id leave fewer than R_eff pool lanes free or
    held by night work? ctx: {"pool": [box ids], "n": N, "r": R_eff, "outside": {box: n}} (None: no reserve now)."""
    if not ctx or box_id not in set(ctx.get("pool") or ()):
        return False
    c = pool_counts(lanes, set(ctx["pool"]), ctx.get("outside"))
    return c["other"] + max(1, int(weight)) > int(ctx["n"]) - int(ctx["r"])


def hold_config(fleet_dir) -> dict:
    """{"on": bool, "source": "file" | "env" | "default", "why": str}: fleet/night-box-hold.json's `on` when the file has
    one (re-read on every call: on or off without a restart), else JH_NIGHT_BOX_HOLD == "1" (default off). An unreadable
    file is the env's value."""
    with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
        d = json.loads((Path(fleet_dir) / HOLD_FILE).read_text())
        if isinstance(d, dict) and "on" in d:
            return {"on": d["on"] is True, "source": "file", "why": str(d.get("why") or "")}
    env = os.environ.get(HOLD_ENV)
    return {"on": env == "1", "source": "default" if env is None else "env", "why": ""}


def night_boxes(lanes: dict, pool, now: float, alive=None, max_age_s: float = HOLD_MAX_S) -> dict:
    """{box: night lanes} on pool boxes in a ledger's `lanes`, counting only fresh night lanes: younger than max_age_s
    (the entry's `ts`) and, when `alive` is given (stage/lanes.py runner_alive), held by a live runner."""
    pool = set(pool or ())
    out: dict[str, int] = {}
    for e in (lanes or {}).values():
        b = e.get("box")
        if b not in pool or not night_lane(e):
            continue
        with contextlib.suppress(TypeError, ValueError):
            if float(now) - float(e.get("ts")) > float(max_age_s):
                continue
        if alive is not None and not alive(e.get("runner")):
            continue
        out[b] = out.get(b, 0) + int(e.get("w", 1))
    return out


def holds(lanes: dict, box_id: str, ctx: dict | None, now: float, alive=None) -> bool:
    """Under the ledger lock: does the night box hold keep a new non-night lane off box_id (ctx `hold` on, box_id in the
    pool, a fresh night lane on it)? ctx None (no reserve now) or hold off: False, the old check exactly."""
    if not ctx or not ctx.get("hold") or box_id not in set(ctx.get("pool") or ()):
        return False
    return bool(night_boxes(lanes, {box_id}, now, alive, ctx.get("hold_max_s", HOLD_MAX_S)))


def record(run_dir, ev: dict, t: float | None = None) -> None:
    """One line in RUN/night-reserve.jsonl at time t (the job's clock; default now). Best effort: a record never stops
    a dispatch."""
    with contextlib.suppress(OSError, TypeError, ValueError):
        t = time.time() if t is None else float(t)
        line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int((t % 1) * 1000):03d}Z", "t": round(t, 3), **ev}
        with open(Path(str(run_dir)) / RECORD, "a") as f:
            f.write(json.dumps(line, sort_keys=True, default=str) + "\n")
