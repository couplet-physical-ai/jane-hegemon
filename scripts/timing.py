#!/usr/bin/env python3
"""Generation timing (the operator, Nov 18): where a Hegemon <-> Jane generation's wall time goes.

Derives stage intervals for every lineage run dir from what the run already records, and (with --write) appends them
to RUN/timing.jsonl, the one file under runs/ this script writes (append-only; the console publisher tails it like
events.jsonl). An ended lineage gets one final pass, recorded in
/data/jane-hegemon/timing/final-pass.jsonl, and no write after it (see "ended lineages"). docs/concepts/observability.md "Generation timing" is the schema the console reads.

Sources, by provenance (every interval says which):
  event     events.jsonl: generation-started, arm-started/-complete, shift-started/-scored, dream-started/-finished,
            rehearsal-finished/-cutoff, night-failed, the lineage-4+ timing events (JH_TIMING_EVENTS=1)
  log       lineage.log (gen lines, restarts), rounds/*/round.log (phases, lane launches), spend.jsonl (draft ends),
            gens/gen-N/{dossier.md mtime, drafted.json, record.json at}, rounds/*/night/{night.json, sessions/*.jsonl}
  inferred  a boundary nothing records directly (a crash = the last thing the run wrote before the restart line)
Nothing is invented: a stage with no record has no interval.

  python3 scripts/timing.py show  [--runs DIR] [--lineage N ...]     the per-generation table (stdout)
  python3 scripts/timing.py json  [--runs DIR] [--lineage N ...]     every derived interval (stdout, JSON)
  python3 scripts/timing.py write [--runs DIR] [--lineage N ...]     append new / changed intervals to RUN/timing.jsonl
  python3 scripts/timing.py selftest
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

RUNS = Path(os.environ.get("JH_RUNS", "/data/jane-hegemon/runs"))
SCHEMA = 1
MIN_GAP_S = 60.0          # an uncovered stretch shorter than this inside a generation is not reported as idle
TAIL_FRAC = 0.9           # an arm's tail = the time after this fraction of its cells were scored


# ---------------------------------------------------------------------------------------------------- time helpers
def parse_ts(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s) / (1000.0 if s > 1e11 else 1.0)
    s = str(s).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        t = dt.datetime.fromisoformat(s)
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        return t.timestamp()
    except ValueError:
        return None


def iso(t: float | None) -> str | None:
    if t is None:
        return None
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{int((t % 1) * 1000):03d}Z"


def union_len(spans: list[tuple[float, float]], lo: float | None = None, hi: float | None = None) -> float:
    """Total length of the union of [a, b) spans, clipped to [lo, hi)."""
    xs = sorted((max(a, lo) if lo is not None else a, min(b, hi) if hi is not None else b) for a, b in spans)
    tot, cur_a, cur_b = 0.0, None, None
    for a, b in xs:
        if b <= a:
            continue
        if cur_b is None or a > cur_b:
            if cur_b is not None:
                tot += cur_b - cur_a
            cur_a, cur_b = a, b
        else:
            cur_b = max(cur_b, b)
    if cur_b is not None:
        tot += cur_b - cur_a
    return tot


def read_jsonl(p: Path) -> list[dict]:
    out = []
    if not p.exists():
        return out
    with open(p, errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None


TS_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+(.*)$")
HMS_LINE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})Z\]\s+(.*)$")


def log_lines(p: Path) -> list[tuple[float, str]]:
    """(epoch, text) for every timestamped line: full ISO lines, and `[HH:MM:SSZ]` lines (stage/lanes.py) dated by the
    nearest full line before them (a wrap past midnight moves the date forward)."""
    out: list[tuple[float, str]] = []
    if not p.exists():
        return out
    day: dt.date | None = None
    last = None
    with open(p, errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            m = TS_LINE.match(line)
            if m:
                t = parse_ts(m.group(1))
                if t is not None:
                    day = dt.datetime.fromtimestamp(t, dt.timezone.utc).date()
                    out.append((t, m.group(2)))
                    last = t
                continue
            m = HMS_LINE.match(line)
            if m and day is not None:
                h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
                t = dt.datetime(day.year, day.month, day.day, h, mi, s, tzinfo=dt.timezone.utc).timestamp()
                if last is not None and t < last - 12 * 3600:
                    t += 86400
                    day = day + dt.timedelta(days=1)
                out.append((t, m.group(4)))
                last = t
    return out


# ---------------------------------------------------------------------------------------------------- the run
class Run:
    def __init__(self, path: Path):
        self.path = path
        self.name = path.name
        self.events = []
        for e in read_jsonl(path / "events.jsonl"):
            t = parse_ts(e.get("ts"))
            if t is not None:
                e["_t"] = t
                self.events.append(e)
        self.events.sort(key=lambda e: e["_t"])
        self.lineage_log = log_lines(path / "lineage.log")
        self.spend = [r | {"_t": parse_ts(r.get("ts"))} for r in read_jsonl(path / "spend.jsonl") if parse_ts(r.get("ts"))]
        self.round_logs: dict[str, list[tuple[float, str]]] = {}
        for rl in sorted((path / "rounds").glob("*/round.log")):
            self.round_logs[rl.parent.name] = log_lines(rl)
        # the lane launch times (stage/lanes.py "lane <name> on <box>") from every round log
        self.lane_launch: dict[str, float] = {}
        self.box_waits: list[tuple[float, str]] = []
        for lines in self.round_logs.values():
            for t, txt in lines:
                m = re.search(r"lanes: \S+: lane (\S+) on (\S+) :\d+", txt)
                if m:
                    self.lane_launch.setdefault(m.group(1), t)
                elif "cell(s) waiting: fleet up" in txt:
                    self.box_waits.append((t, txt))
        self.last_activity = max([e["_t"] for e in self.events] + [t for t, _ in self.lineage_log] + [r["_t"] for r in self.spend] +
                                 [t for lines in self.round_logs.values() for t, _ in lines] or [0.0])
        self._acts = sorted([e["_t"] for e in self.events] + [t for t, _ in self.lineage_log] + [r["_t"] for r in self.spend] +
                            [t for lines in self.round_logs.values() for t, _ in lines])
        # "now" for open intervals = the last thing the run wrote: a re-derivation with nothing new is byte-identical
        self.now = self.last_activity

    # -- generations ------------------------------------------------------------------------------------------
    def gen_dirs(self) -> dict[int, Path]:
        out = {}
        for d in (self.path / "gens").glob("gen-*"):
            m = re.match(r"gen-(\d+)$", d.name)
            if m:
                out[int(m.group(1))] = d
        return out

    def gen0_window(self) -> tuple[float | None, float | None]:
        start = next((e["_t"] for e in self.events if e.get("event") == "lineage-started"), None)
        if start is None:
            start = self.events[0]["_t"] if self.events else None
        end = next((t for t, txt in self.lineage_log if txt.startswith("gen 0 seed:")), None)
        return start, end

    def restarts(self) -> list[tuple[float, str]]:
        """Process (re)starts of the lineage unit: the driver's start/restart lines, Hegemon's boundary restarts and the
        core's "gen N resumed" line (every start of a process that finds a drafted generation logs one)."""
        out = []
        for t, txt in self.lineage_log:
            if re.match(r"(lineages: (start|restart) lineage|boundary-restart: restarted|gen \d+ resumed:)", txt):
                out.append((t, txt))
        return out

    def timeline(self) -> list[dict]:
        """events.jsonl plus a synthetic `_process-start` row per restart (never for the first start, and a resumed
        line within 5 s after a restart line is the same start; a second resumed line is a second process)."""
        starts, last = [], None
        for t, txt in self.restarts():
            if txt.startswith("lineages: start lineage") or (last is not None and t - last < 5 and txt.startswith("gen ")):
                last = t
                continue
            starts.append({"event": "_process-start", "_t": t, "why": txt})
            last = t
        return sorted(self.events + starts, key=lambda e: (e["_t"], e["event"] != "_process-start"))

    def crash_before(self, t: float) -> float:
        """The last thing the run wrote (events, logs, spend) before a restart at t: when the old process stopped."""
        before = [x for x in self._acts if x < t - 1]
        return before[-1] if before else t

    def stops(self) -> list[tuple[float, str]]:
        """Where a lineage process ended on purpose or crashed, as far as the log says (no ts on the crash lines)."""
        return [(t, txt) for t, txt in self.lineage_log if txt.startswith("boundary-restart: unit exited")]


def gen_of(e: dict) -> int | None:
    g = e.get("gen")
    if isinstance(g, int):
        return g
    if isinstance(g, str) and g.isdigit():
        return int(g)
    c = e.get("candidate") or ""
    m = re.match(r"g(\d+)-", c)
    return int(m.group(1)) if m else None


def arm_key(e: dict) -> str:
    """The arm's name: `arm` (lineage 3+), else phase (+ the night when the event carries one)."""
    a = e.get("arm")
    if a:
        return a
    p = e.get("phase") or "?"
    return p + (f"-n{e['night']}" if e.get("night") not in (None, 0) else "")


def stage_of_arm(phase: str, arm: str) -> str:
    if phase == "day":
        return "day"
    if (arm or "").startswith("spec-dev"):   # D64: a speculative dev arm runs during the nights, at the lowest priority
        return "speculative"
    if phase in ("dev-off", "dev-on"):
        return "dev"
    if phase == "rehearse":
        return "rehearsal"
    if re.match(r"g\d+-champ", phase or "") or re.match(r"g\d+-champ", arm or ""):
        return "rescore"
    if phase.endswith("guard") or "guard" in arm:
        return "guard"
    if phase.startswith("final") or arm.startswith("final"):
        return "final"
    return "other"


# ---------------------------------------------------------------------------------------------------- intervals
def interval(stage: str, start: float | None, end: float | None, prov: str, source: str, **kw) -> dict:
    d = {"stage": stage, "start": start, "end": end, "provenance": prov, "source": source}
    d.update({k: v for k, v in kw.items() if v is not None})
    return d


def arms(run: Run) -> list[dict]:
    """Every arm run (one per arm-started; paired first-in first-out with the arm-completes of the same
    candidate/arm/backend). An arm still open when the lineage process restarted is `interrupted` (it ends, inferred, at
    the last thing the run wrote before the restart line; the new process resumes the same lane job, keeping every cell
    already pulled and re-adopting the lanes still running); one still open now is `open`."""
    started: dict[tuple, list[dict]] = {}
    out = []
    shifts: dict[tuple, list[dict]] = {}
    for e in run.events:
        ev = e.get("event")
        if ev in ("shift-started", "shift-scored"):
            shifts.setdefault((e.get("candidate"), arm_key(e), e.get("backend") or "isaac"), []).append(e)
    for e in run.timeline():
        ev = e.get("event")
        if ev == "_process-start":
            crash = run.crash_before(e["_t"])
            for k in list(started):
                # an arm that started after the old process's last write belongs to the new one (second-precision
                # event stamps can sort just before the restart line)
                keep = [a for a in started[k] if a["start"] > crash]
                for a in started[k]:
                    if a["start"] <= crash:
                        a.update(outcome="interrupted", end=crash, end_prov="inferred")
                        out.append(a)
                if keep:
                    started[k] = keep
                else:
                    started.pop(k)
            continue
        if ev not in ("arm-started", "arm-complete"):
            continue
        k = (e.get("candidate"), arm_key(e), e.get("backend") or "isaac")
        if ev == "arm-started":
            started.setdefault(k, []).append({"key": k, "phase": e.get("phase"), "start": e["_t"], "end": None,
                                              "n": e.get("n"), "night": e.get("night"), "gen": gen_of(e),
                                              "split": e.get("split"), "outcome": "open"})
        else:
            lst = started.get(k)
            if lst:
                a = lst.pop(0)
                a.update(end=e["_t"], outcome="ok", valid=e.get("valid"), wall_s=e.get("wall_s"))
                out.append(a)
                if not lst:
                    started.pop(k)
    for lst in started.values():
        out.extend(lst)
    for a in out:
        a["shifts"] = [s for s in shifts.get(a["key"], []) if a["start"] - 5 <= s["_t"] <= (a["end"] or run.now) + 5]
        a["candidate"], a["arm"], a["backend"] = a["key"]
        a["stage"] = stage_of_arm(a["phase"] or "", a["arm"] or "")
    return sorted(out, key=lambda a: a["start"])


def arm_parts(run: Run, a: dict) -> dict:
    """Where an arm's wall time went: compute (a shift of the arm running), server_start (a lane of the arm launched,
    its first episode not started yet), box_wait (cells waiting with neither), and the tail (after 90 % of the cells
    were scored; overlaps the others). Seconds."""
    lo, hi = a["start"], a["end"] or run.now
    if hi <= lo:
        return {}
    runs, lanes_first = [], {}
    open_: dict[str, float] = {}
    for s in a["shifts"]:
        sid = s.get("shift")
        if s["event"] == "shift-started":
            open_[sid] = s["_t"]
            ln = s.get("lane")
            if ln:
                lanes_first[ln] = min(lanes_first.get(ln, s["_t"]), s["_t"])
        elif sid in open_:
            runs.append((open_.pop(sid), s["_t"]))
    for t0 in open_.values():
        runs.append((t0, hi))
    compute = union_len(runs, lo, hi)
    starting = [(run.lane_launch[ln], t) for ln, t in lanes_first.items() if ln in run.lane_launch and run.lane_launch[ln] < t]
    # server start = launched-but-not-yet-running time that no shift of the arm covers
    both = union_len(runs + starting, lo, hi)
    server = max(0.0, both - compute)
    scored = sorted(s["_t"] for s in a["shifts"] if s["event"] == "shift-scored")
    tail = 0.0
    n = int(a.get("n") or 0)
    if n and scored and a["end"]:
        k = max(1, int(TAIL_FRAC * n + 0.999))
        if len(scored) >= k:
            tail = max(0.0, a["end"] - scored[k - 1])
    wall = hi - lo
    return {"compute": round(compute, 1), "server_start": round(server, 1), "box_wait": round(max(0.0, wall - both), 1),
            "tail": round(tail, 1)}


def night_runs(run: Run) -> list[dict]:
    """Every night attempt: dream-started -> dream-finished (or night-failed) of the same candidate/night. An attempt
    still open when the lineage process restarted, or started again, is `void` (a restart re-runs a night whole)."""
    out, open_ = [], {}
    for e in run.timeline():
        ev = e.get("event")
        if ev == "_process-start":
            crash = run.crash_before(e["_t"])
            for k in [k for k, n in open_.items() if n["start"] <= crash]:
                n = open_.pop(k)
                n.update(outcome="void", end=crash, end_prov="inferred")
                out.append(n)
            continue
        if ev not in ("dream-started", "dream-finished", "night-failed"):
            continue
        k = (e.get("candidate"), int(e.get("night") or 0))
        if ev == "dream-started":
            if k in open_:
                n = open_.pop(k)
                n.update(outcome="void", end=run.crash_before(e["_t"]), end_prov="inferred")
                out.append(n)
            open_[k] = {"candidate": k[0], "night": k[1], "start": e["_t"], "end": None, "gen": gen_of(e), "outcome": "open"}
        elif ev == "dream-finished" and k in open_:
            n = open_.pop(k)
            n.update(end=e["_t"], outcome="ok", shipped=e.get("shipped"), wall_s=e.get("wall_s"))
            out.append(n)
        elif ev == "night-failed" and k in open_:
            n = open_.pop(k)
            n.update(end=e["_t"], outcome="failed")
            out.append(n)
    out.extend(open_.values())
    return sorted(out, key=lambda n: n["start"])


# a night tool call on a rehearsal: `rehearse ...`, or a sleep / poll on one running in the background
# (`sleep 900; cat reh2.txt`, `.rehearse/resp`): Jane waiting on the rig
REH_CMD = re.compile(r"rehears|\breh|\.rehearse")
# a night tool call on in-night training: a training run or its evaluation, or a sleep / poll on one
# (`nohup python3 tools/train_hand2.py`, `grep epoch trainA.log`, `hand_eval.py`, a torch / sklearn fit)
TRAIN_CMD = re.compile(r"train|epoch|eval_hand|hand_eval|\.pt\b|torch|sklearn|Logistic|\bfeat\w*\.py")


def night_dir_for(run: Run, cand: str, k: int) -> Path:
    return run.path / "rounds" / (cand if k == 0 else f"{cand}.n{k}") / "night"


def night_parts(run: Run, n: dict) -> dict:
    """A finished night's breakdown from Jane's own session file, in seconds of wall time (unions: Jane runs tool
    calls in parallel, so nothing is counted twice): llm (model latency, request -> reply: Jane thinking),
    rehearsal_wait (tool calls on a rehearsal: REH_CMD), training (tool calls on in-night training or its
    evaluation: TRAIN_CMD), other_tools (every other tool call), overhead (none of these: workspace, preflight,
    post-processing, the deadline), and tools = rehearsal_wait + training + other_tools. {} without a session."""
    if n["outcome"] != "ok":
        return {}
    nd = night_dir_for(run, n["candidate"], n["night"])
    nj = read_json(nd / "night.json") or {}
    sess = sorted(glob.glob(str(nd / "sessions" / "*.jsonl")))
    llm_s: list[tuple[float, float]] = []
    spans: dict[str, list[tuple[float, float]]] = {"rehearsal": [], "training": [], "other": []}
    calls = 0
    if sess:
        pending = {}
        for row in read_jsonl(Path(sess[-1])):
            if row.get("type") != "message":
                continue
            m = row.get("message") or {}
            t_end = parse_ts(row.get("timestamp"))
            if t_end is None:
                continue
            if m.get("role") == "assistant":
                t_req = parse_ts(m.get("timestamp"))
                if t_req is not None and t_end >= t_req:
                    llm_s.append((t_req, t_end))
                    calls += 1
                for c in m.get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "toolCall":
                        cmd = json.dumps(c.get("arguments") or c.get("args") or {})
                        kind = "rehearsal" if REH_CMD.search(cmd) else "training" if TRAIN_CMD.search(cmd) else "other"
                        pending[c.get("id")] = (t_end, kind)
            elif m.get("role") == "toolResult":
                st = pending.pop(m.get("toolCallId"), None)
                if st and t_end > st[0]:
                    spans[st[1]].append((st[0], t_end))
    lo, hi = n["start"], (n["end"] or run.now)
    wall = hi - lo
    out = {"wall_s": round(wall, 1)}
    if sess:
        reh = union_len(spans["rehearsal"], lo, hi)
        train = max(0.0, union_len(spans["rehearsal"] + spans["training"], lo, hi) - reh)
        tools_all = union_len(spans["rehearsal"] + spans["training"] + spans["other"], lo, hi)
        llm = union_len(llm_s, lo, hi)
        busy = union_len(llm_s + spans["rehearsal"] + spans["training"] + spans["other"], lo, hi)
        out.update(llm=round(llm, 1), llm_calls=calls, tools=round(tools_all, 1), rehearsal_wait=round(reh, 1),
                   training=round(train, 1), other_tools=round(max(0.0, tools_all - reh - train), 1),
                   overhead=round(max(0.0, wall - busy), 1))
    if nj:
        out.update(agent_wall_s=nj.get("agent_wall_s"), cap_min=(nj.get("hard_cap") or {}).get("cap_min"))
        rh = nj.get("rehearsal")
        if isinstance(rh, dict):
            out["rehearsals"] = rh.get("n")
    return out


def rehearsals(run: Run, arm_list: list[dict]) -> list[dict]:
    """A rehearsal = the new/old arm pair of one tag (rehearse-<tag>-{new,old}[-r<i>]); its repeats are separate."""
    groups: dict[tuple, list[dict]] = {}
    for a in arm_list:
        if a["stage"] != "rehearsal":
            continue
        m = re.match(r"rehearse-([0-9a-f]{8})-(new|old)(?:-r(\d+))?$", a["arm"] or "")
        tag, rep = (m.group(1), int(m.group(3) or 0)) if m else (None, 0)
        # lineages 1-2: no arm names; pair by start time (both arms start within seconds)
        key = (a["candidate"], tag or f"t{int(a['start'] // 30)}", rep, a.get("night"))
        groups.setdefault(key, []).append(a)
    out = []
    for (cand, tag, rep, night), arms_ in groups.items():
        ends = [a["end"] for a in arms_ if a["end"]]
        done = all(a["end"] for a in arms_)
        outcome = "ok" if done else ("void" if any(a["outcome"] == "void" for a in arms_) else "open")
        out.append({"candidate": cand, "tag": tag, "repeat": rep, "night": night, "start": min(a["start"] for a in arms_),
                    "end": max(ends) if done and ends else None, "outcome": outcome, "gen": arms_[0]["gen"],
                    "n": max(int(a.get("n") or 0) for a in arms_)})
    return sorted(out, key=lambda r: r["start"])


# ---------------------------------------------------------------------------------------------------- capacity
FLEET = Path(os.environ.get("JH_FLEET_DIR", "/data/jane-hegemon/fleet"))  # read at call time via fleet_dir()


def capacity_incidents(run: Run, windows: dict) -> list[dict]:
    """Lane-capacity incidents: the lineage's own `capacity-incident` events (scripts/capacity_check.py, provenance
    event), and, for a lineage with a plan (RUN/capacity.json `campaign`), the campaign's boxes stopped inside one of
    its generations, from the fleet controller's own mutation log (fleet/mutations.jsonl, provenance log): an incident
    runs from the first such stop until every stopped box is started again or replaced by another of the campaign's
    boxes. Lanes per box from fleet/state.json. Nothing else is inferred."""
    out: list[dict] = []
    open_ = None
    for e in run.events:
        if e.get("event") != "capacity-incident":
            continue
        if e.get("state") == "started" and open_ is None:
            open_ = {"start": e["_t"], "e": e}
        elif e.get("state") == "ended" and open_ is not None:
            out.append(interval("capacity", open_["start"], e["_t"], "event", "capacity-incident started -> ended",
                                gen=gen_of(open_["e"]), campaign=e.get("campaign"), lanes_planned=e.get("lanes_planned"),
                                lanes_live=open_["e"].get("lanes_live"), min_lanes=e.get("min_lanes"),
                                boxes_down=open_["e"].get("boxes_down"), outcome="ok", kind="capacity"))
            open_ = None
    if open_ is not None:
        e = open_["e"]
        out.append(interval("capacity", open_["start"], None, "event", "capacity-incident started (not ended yet)",
                            gen=gen_of(e), campaign=e.get("campaign"), lanes_planned=e.get("lanes_planned"),
                            lanes_live=e.get("lanes_live"), boxes_down=e.get("boxes_down"), outcome="open", kind="capacity"))
    plan = read_json(run.path / "capacity.json") or {}
    camp = plan.get("campaign")
    if not camp or not windows:
        return out
    fleet = Path(os.environ.get("JH_FLEET_DIR", str(FLEET)))
    boxes = (read_json(fleet / "state.json") or {}).get("boxes") or {}
    tag = f"campaign {camp}"
    in_gen = lambda t: any(w["start"] <= t <= (w["end"] or run.now) for w in windows.values())  # noqa: E731
    down: dict[str, float] = {}
    cur = None
    for m in read_jsonl(fleet / "mutations.jsonl"):
        if tag not in str(m.get("why") or "") and not str(m.get("why") or "").endswith(f'("{camp}")'):
            continue
        if int(m.get("rc") or 0) != 0:
            continue
        t, op, ids = float(m.get("ts") or 0), m.get("op"), [i for i in (m.get("ids") or []) if str(i).startswith("i-")]
        if op == "ec2 stop-instances" and (cur is not None or in_gen(t)):
            for i in ids:
                down.setdefault(i, t)
            if cur is None:
                cur = {"start": t, "boxes": set()}
            cur["boxes"].update(ids)
        elif op in ("ec2 start-instances", "ec2 run-instances") and cur is not None:
            for i in ids or ["new"]:
                if i in down:
                    down.pop(i)
                elif down:
                    down.pop(next(iter(down)))   # another of the campaign's boxes replaces a stopped one
            if not down:
                names = sorted((boxes.get(i) or {}).get("name") or i for i in cur["boxes"])
                lanes = sum(int((boxes.get(i) or {}).get("lanes") or 0) for i in cur["boxes"]) or None
                if any(lo <= t and cur["start"] <= (hi or run.now) for lo, hi in ((w["start"], w["end"]) for w in windows.values())):
                    if not any(o["provenance"] == "event" and o["start"] <= t and (o["end"] or run.now) >= cur["start"] for o in out):
                        g = next((g for g, w in sorted(windows.items()) if w["start"] <= cur["start"] <= (w["end"] or run.now)), None)
                        out.append(interval("capacity", cur["start"], t, "log",
                                            "fleet/mutations.jsonl: the campaign's boxes stopped -> started or replaced"
                                            " (the start call; their lanes come up a few minutes later)",
                                            gen=g, campaign=camp, lanes_down=lanes, boxes_down=names, outcome="ok", kind="capacity"))
                cur = None
    return out


# ---------------------------------------------------------------------------------------------------- derive
def derive(run: Run) -> dict:
    """Every interval of the run, plus a per-generation summary with the critical path (the stage the generation was
    waiting on at each moment) and where its wall time went."""
    ivs: list[dict] = []
    arm_list = arms(run)
    nights = night_runs(run)
    rehs = rehearsals(run, arm_list)
    gdirs = run.gen_dirs()
    restarts = run.restarts()

    # generation windows: gen 0 = lineage-started -> "gen 0 seed"; gen N = gen N-1's end -> record.json `at`
    windows: dict[int, dict] = {}
    g0s, g0e = run.gen0_window()
    if g0s is not None:
        windows[0] = {"start": g0s, "end": g0e, "prov_end": "log" if g0e else None}
    prev_end = g0e
    for g in sorted(gdirs):
        rec = read_json(gdirs[g] / "record.json")
        end = parse_ts((rec or {}).get("at"))
        start = prev_end
        if start is None:
            continue
        windows[g] = {"start": start, "end": end, "prov_end": "log" if end else None}
        prev_end = end
        if end is None:
            break
    max_gen = max(windows) if windows else None
    for g, w in windows.items():
        if w["end"] is None:
            # unfinished: open when the run is still being written, else stopped at its last activity
            # a STOP file is also how a boundary restart is done, so it does not end a lineage: ended.json or a later
            # lineage does
            later = any(p.name != run.name and re.match(r"lineage-\d+$", p.name) and int(p.name.split("-")[1]) >
                        int(run.name.split("-")[1]) for p in run.path.parent.glob("lineage-*")) if re.match(r"lineage-\d+$", run.name) else False
            stopped = (run.path / "ended.json").exists() or later or g != max_gen
            if stopped:
                last = max([e["_t"] for e in run.events if gen_of(e) == g] + [w["start"]])
                w.update(end=last, outcome="stopped", prov_end="inferred")
            else:
                w["outcome"] = "open"
        else:
            w["outcome"] = "ok"

    # -- draft attempts (gen >= 1): end = the core's spend row "draft gen" (failed attempts bill $0 or partial);
    # start = the latest process start / generation start before it, after the champion re-score if any
    rescore_end: dict[int, float] = {}
    for a in arm_list:
        if a["stage"] == "rescore" and a["end"] and a["gen"] is not None:
            rescore_end[a["gen"]] = max(rescore_end.get(a["gen"], 0.0), a["end"])
    drafts = [r for r in run.spend if r.get("phase") == "drafter"]
    for g, w in sorted(windows.items()):
        if g == 0:
            continue
        lo, hi = w["start"], w["end"] or run.now
        mine = [r for r in drafts if lo <= r["_t"] <= hi + 5]
        drafted_at = parse_ts((read_json(gdirs[g] / "drafted.json") or {}).get("at")) if g in gdirs else None
        if drafted_at is None:   # lineage 1 has no drafted.json: the core's "gen N drafted" line
            drafted_at = next((t for t, txt in run.lineage_log if txt.startswith(f"gen {g} drafted:")), None)
        dossier_t = (gdirs[g] / "dossier.md").stat().st_mtime if g in gdirs and (gdirs[g] / "dossier.md").exists() else None
        for i, r in enumerate(mine):
            starts = [w["start"]] + [t for t, _ in restarts if t < r["_t"]] + ([rescore_end[g]] if g in rescore_end and rescore_end[g] < r["_t"] else [])
            if i > 0:
                starts.append(mine[i - 1]["_t"])
            st = max(s for s in starts if s <= r["_t"])
            last = i == len(mine) - 1
            ok = last and drafted_at is not None and abs(drafted_at - r["_t"]) < 120
            if ok and dossier_t and st <= dossier_t <= r["_t"]:
                st = dossier_t   # the dossier is written right before the drafter is called
            ivs.append(interval("draft", st, r["_t"], "log", "spend.jsonl draft row; start: dossier.md / restart line",
                                gen=g, attempt=i + 1, outcome="ok" if ok else "failed", usd=round(float(r.get("usd") or 0), 4),
                                kind="llm"))

    # -- arms -> day / dev / guard / rescore / final (+ rehearsal arms as parts of rehearsals)
    for a in arm_list:
        if a["stage"] == "rehearsal":
            continue
        parts = arm_parts(run, a)
        ivs.append(interval(a["stage"], a["start"], a["end"], "event", "arm-started -> arm-complete", gen=a["gen"],
                            candidate=a["candidate"], arm=a["arm"], backend=a["backend"], night=a.get("night"),
                            n=a.get("n"), outcome=a["outcome"], parts=parts or None, kind="arm"))
    for n in nights:
        ivs.append(interval("night", n["start"], n["end"], "event", "dream-started -> dream-finished", gen=n["gen"],
                            candidate=n["candidate"], night=n["night"], outcome=n["outcome"],
                            parts=night_parts(run, n) or None, kind="night"))
    for r in rehs:
        rarms = [a for a in arm_list if a["stage"] == "rehearsal" and a["candidate"] == r["candidate"]
                 and r["start"] - 30 <= a["start"] and (r["end"] is None or (a["end"] or 0) <= r["end"] + 1)]
        parts: dict = {}
        for a in rarms:
            for k, v in arm_parts(run, a).items():
                parts[k] = round(max(parts.get(k, 0.0), v), 1)
        cut = any(e.get("event") == "rehearsal-cutoff" and e.get("candidate") == r["candidate"] and r["end"]
                  and abs(e["_t"] - r["end"]) < 120 for e in run.events)
        ivs.append(interval("rehearsal", r["start"], r["end"], "event", "rehearse-<tag>-new/old arm pair", gen=r["gen"],
                            candidate=r["candidate"], night=r["night"], repeat=r["repeat"] or None, n=r["n"],
                            outcome="cutoff" if cut else r["outcome"], parts=parts or None, kind="rehearsal"))

    # -- per candidate round: generation-started (or its first arm) -> its last dev arm
    rounds: dict[str, dict] = {}
    for iv in ivs:
        c = iv.get("candidate")
        if not c or iv["stage"] not in ("day", "night", "dev", "rehearsal", "speculative"):
            continue
        r = rounds.setdefault(c, {"gen": iv.get("gen"), "start": iv["start"], "end": None, "dev_end": None, "open": False})
        r["start"] = min(r["start"], iv["start"])
        if iv["end"] is None and iv.get("outcome") == "open":
            r["open"] = True
        if iv["stage"] in ("dev", "speculative") and iv["end"]:
            r["dev_end"] = max(r["dev_end"] or 0.0, iv["end"])
    for c, r in rounds.items():
        done = [t for t, txt in run.round_logs.get(c, []) if txt.startswith(f"round {c}: done")]
        end = done[-1] if done else r["dev_end"]
        ivs.append(interval("round", r["start"], None if r["open"] and not done else end, "event" if not done else "log",
                            "first arm -> 'round <cand>: done' (round.log) / last dev arm", gen=r["gen"], candidate=c,
                            outcome="open" if r["open"] and not done else ("ok" if end else "open"), kind="round"))

    # an interval still open in a generation that stopped (the lineage ended under it) never closes: `stopped`
    for iv in ivs:
        if iv.get("outcome") == "open" and windows.get(iv.get("gen"), {}).get("outcome") == "stopped":
            iv["outcome"] = "stopped"

    # -- restarts: the gap between the last thing the run wrote and a process start (inferred), inside a generation
    for e in run.timeline():
        if e["event"] != "_process-start":
            continue
        t = e["_t"]
        lo_t = run.crash_before(t)
        if lo_t >= t:
            continue
        g = next((g for g, w in windows.items() if w["start"] <= t <= (w["end"] or run.now)), None)
        ivs.append(interval("restart", lo_t, t, "inferred", "last write before the restart -> the restart line (lineage.log)",
                            gen=g, reason=e["why"][:200], kind="restart"))

    ivs.extend(capacity_incidents(run, windows))

    # -- generations: critical path + where the time went
    gens = []
    for g, w in sorted(windows.items()):
        hi_w = w["end"] or run.now
        gens.append(generation_summary(run, g, w, [iv for iv in ivs if (iv.get("gen") == g and iv["stage"] != "capacity") or
                                                   (iv["stage"] == "capacity" and iv["start"] < hi_w and
                                                    (iv["end"] or run.now) > w["start"])]))
    return {"lineage": run.name, "intervals": ivs, "generations": gens}


CAT = {  # critical-path segment -> where-the-time-goes category (when the segment has no finer parts)
    "draft": "llm", "restart": "restart", "idle": "idle", "verdict": "verdict", "lost": "lost",
}


def generation_summary(run: Run, g: int, w: dict, ivs: list[dict]) -> dict:
    lo, hi = w["start"], w["end"] or run.now
    # the critical candidate: its round ends last (the generation waits on it)
    rounds = [iv for iv in ivs if iv["stage"] == "round"]
    crit = max(rounds, key=lambda r: (r["end"] or run.now)) if rounds else None
    cc = crit["candidate"] if crit else None
    # labelled spans by priority (first match wins at each moment)
    ok = lambda iv: iv.get("outcome") != "void"  # noqa: E731
    pri: list[tuple[str, list[dict]]] = [
        ("restart", [iv for iv in ivs if iv["stage"] == "restart"]),
        ("draft", [iv for iv in ivs if iv["stage"] == "draft"]),
        # work a restart killed (re-run whole afterwards): time lost, whatever stage it was
        # a night a restart killed is re-run whole: its time is lost (an interrupted arm resumes its cells: not lost)
        ("lost", [iv for iv in ivs if iv["stage"] == "night" and not ok(iv)]),
        ("rescore", [iv for iv in ivs if iv["stage"] == "rescore"]),
        ("guard", [iv for iv in ivs if iv["stage"] == "guard"]),
        ("dev", [iv for iv in ivs if iv["stage"] == "dev" and iv.get("candidate") == cc and ok(iv)]),
        ("night", [iv for iv in ivs if iv["stage"] == "night" and iv.get("candidate") == cc and ok(iv)]),
        ("day", [iv for iv in ivs if iv["stage"] == "day" and iv.get("candidate") == cc and ok(iv)]),
        # D64: the critical candidate's speculative dev arm counts as dev only where nothing else of it runs (after its
        # nights: the adopted pair finishing as its dev; never inside a night)
        ("dev", [iv for iv in ivs if iv["stage"] == "speculative" and iv.get("candidate") == cc and ok(iv)]),
        # another candidate still working while the critical one has nothing running
        ("dev", [iv for iv in ivs if iv["stage"] == "dev" and ok(iv)]),
        ("night", [iv for iv in ivs if iv["stage"] == "night" and ok(iv)]),
        ("day", [iv for iv in ivs if iv["stage"] == "day" and ok(iv)]),
    ]
    cuts = {lo, hi}
    for _, lst in pri:
        for iv in lst:
            for x in (iv["start"], iv["end"] or run.now):
                if lo < x < hi:
                    cuts.add(x)
    cuts = sorted(cuts)
    last_work = max([iv["end"] or run.now for iv in ivs if iv["stage"] in ("dev", "guard", "rescore", "speculative")
                     and (iv["end"] or 0) <= hi] or [lo])
    segs: list[dict] = []
    for a, b in zip(cuts, cuts[1:]):
        mid = (a + b) / 2
        label, src = None, None
        for name, lst in pri:
            hit = next((iv for iv in lst if iv["start"] <= mid < (iv["end"] or run.now)), None)
            if hit:
                label, src = name, hit
                break
        if label is None:
            label = "verdict" if mid >= last_work and w.get("outcome") == "ok" else "idle"
        if segs and segs[-1]["stage"] == label and segs[-1].get("_src") is src:
            segs[-1]["end"] = b
        else:
            segs.append({"stage": label, "start": a, "end": b, "_src": src})
    # merge short idle into neighbours? no: report every idle >= MIN_GAP_S; shorter ones become "other"
    where: dict[str, float] = {}
    out_segs = []
    merged: list[dict] = []
    for s in segs:   # a sub-5-second uncovered sliver (stamps of second precision) belongs to the segment before it
        if merged and s["stage"] in ("idle", "verdict") and s["end"] - s["start"] < 5:
            merged[-1]["end"] = s["end"]
        else:
            merged.append(s)
    for s in merged:
        d = s["end"] - s["start"]
        st = s["stage"]
        if st == "idle" and d < MIN_GAP_S:
            st = "other"
        src = s.pop("_src")
        parts = (src or {}).get("parts") or {}
        if st == "draft" and src is not None and src.get("outcome") == "failed":
            where["draft_failed"] = where.get("draft_failed", 0.0) + d
        elif st in ("day", "dev", "guard", "rescore") and parts and src.get("outcome") in ("ok", "interrupted", "open"):
            wall = (src["end"] or run.now) - src["start"]
            f = d / wall if wall > 0 else 0
            for k, cat in (("compute", "compute"), ("server_start", "server_start"), ("box_wait", "box_wait")):
                where[cat] = where.get(cat, 0.0) + f * float(parts.get(k) or 0)
        elif st == "night" and parts and parts.get("wall_s"):
            f = d / float(parts["wall_s"])
            llm, reh = float(parts.get("llm") or 0), float(parts.get("rehearsal_wait") or 0)
            train = float(parts.get("training") or 0)
            tools = float(parts.get("tools") or 0)
            where["llm"] = where.get("llm", 0.0) + f * llm
            where["rehearsal_wait"] = where.get("rehearsal_wait", 0.0) + f * reh
            where["night_training"] = where.get("night_training", 0.0) + f * train
            where["night_tools"] = where.get("night_tools", 0.0) + f * max(0.0, tools - reh - train)
            where["night_overhead"] = where.get("night_overhead", 0.0) + f * float(parts.get("overhead") or 0)
        elif st == "night":
            where["night_unsplit"] = where.get("night_unsplit", 0.0) + d
        else:
            cat = CAT.get(st, "other")
            if st in ("day", "dev", "guard", "rescore"):
                cat = "arm_unsplit"
            where[cat] = where.get(cat, 0.0) + d
        out_segs.append({"stage": st, "start": iso(s["start"]), "end": iso(s["end"]), "wall_s": round(d, 1)})
    by_stage: dict[str, float] = {}
    for s in out_segs:
        by_stage[s["stage"]] = by_stage.get(s["stage"], 0.0) + s["wall_s"]
    # capacity incidents over the generation (clipped to it), and the critical-path work they overlapped: the
    # lane-starved part of the generation (it overlaps the stages, never added to them)
    caps = [iv for iv in ivs if iv["stage"] == "capacity"]
    capacity, starved = [], {}
    for c in caps:
        a, b = max(lo, c["start"]), min(hi, c["end"] or run.now)
        if b <= a:
            continue
        capacity.append({"start": iso(a), "end": iso(b), "wall_s": round(b - a, 1), "provenance": c["provenance"],
                         **{k: c[k] for k in ("campaign", "lanes_planned", "lanes_live", "lanes_down", "min_lanes",
                                              "boxes_down", "outcome") if c.get(k) is not None}})
        for sg in segs:
            if sg["stage"] in ("day", "night", "dev", "guard", "rescore"):
                ov = min(b, sg["end"]) - max(a, sg["start"])
                if ov > 0:
                    starved[sg["stage"]] = starved.get(sg["stage"], 0.0) + ov
    return {"gen": g, "start": iso(lo), "end": iso(w["end"]), "as_of": iso(hi), "wall_s": round(hi - lo, 1), "outcome": w.get("outcome"),
            "provenance_end": w.get("prov_end"), "critical_candidate": cc, "segments": out_segs,
            "by_stage": {k: round(v, 1) for k, v in by_stage.items()},
            "where": {k: round(v, 1) for k, v in sorted(where.items()) if v >= 0.5},
            **({"capacity": capacity, "starved_s": round(sum(starved.values()), 1),
                "starved_by_stage": {k: round(v, 1) for k, v in starved.items()}} if capacity else {})}


# ---------------------------------------------------------------------------------------------------- the file
def records(d: dict) -> list[dict]:
    """The stage-timing records of one derivation, each with a stable `key` (the same interval keeps its key across
    runs). No `id`: the reader gives every line its own (the publisher: <run>:timing.jsonl:<offset>), and a key's
    newest `rev` wins.
    Two intervals can share every key field (lineage 2: an arm logged twice with the same start; lineage 4: two
    rehearsal passes with the same start and another n). The first keeps the plain key, the next ones get `#2`, `#3`
    (in derivation order), so no key is shared: a shared key made write() re-append one of the pair at every run."""
    out = []
    ln = d["lineage"]
    used: dict[str, int] = {}
    for iv in d["intervals"]:
        key = "|".join(str(iv.get(k, "")) for k in ("stage", "gen", "candidate", "arm", "backend", "night", "repeat", "attempt"))
        key += f"|{int(iv['start'])}"
        used[key] = used.get(key, 0) + 1
        if used[key] > 1:
            key += f"#{used[key]}"
        rec = {"event": "stage-timing", "schema": SCHEMA, "lineage": ln, **{k: v for k, v in iv.items() if k not in ("start", "end")},
               "start": iso(iv["start"]), "end": iso(iv["end"]),
               "wall_s": round(iv["end"] - iv["start"], 1) if iv["end"] is not None else None}
        rec["key"] = f"timing:{ln}:{hashlib.sha256(key.encode()).hexdigest()[:16]}"
        out.append(rec)
    for gs in d["generations"]:
        rec = {"event": "generation-timing", "schema": SCHEMA, "lineage": ln, **gs, "provenance": "derived",
               "key": f"timing:{ln}:gen-{gs['gen']}"}
        out.append(rec)
    return out


def body_sha(rec: dict) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in rec.items() if k not in ("ts", "rev")}, sort_keys=True).encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------------------------------- ended lineages
# An ended lineage (runs/lineage-N/ended.json) gets exactly ONE final pass: the first `write` pass that STARTS after
# ended.json exists (it closes the last generation: ok / stopped). The pass is recorded in the job's own state file,
# one JSON line per lineage; after that line, nothing writes into that run dir again (the seed check caches an ended
# dir by its files' stats). When the state file does not exist yet, every lineage already ended is recorded as done
# (`bootstrap: true`) and gets no pass at all. A pass that started before ended.json appeared writes nothing if
# ended.json exists when it is about to write (the next pass is the final one).
STATE = Path(os.environ.get("JH_TIMING_STATE", "/data/jane-hegemon/timing/final-pass.jsonl"))


def final_state(state: Path) -> dict[str, dict] | None:
    """lineage name -> its final-pass line; None when the state file does not exist."""
    if not state.exists():
        return None
    return {r["lineage"]: r for r in read_jsonl(state) if r.get("lineage")}


def record_final(state: Path, rec: dict) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    with open(state, "a") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())


def ended_ns(path: Path) -> int | None:
    try:
        return (path / "ended.json").stat().st_mtime_ns
    except FileNotFoundError:
        return None


def write(run: Run, d: dict) -> int:
    """Append the records that are new or changed since the last line with their key (rev + 1); a key no longer
    derived gets one `void` line. Returns the number of lines appended. Which passes may write into an ended lineage:
    write_passes() (this function does not look at ended.json)."""
    p = run.path / "timing.jsonl"
    have: dict[str, tuple[int, str, bool]] = {}
    for r in read_jsonl(p):
        if "key" in r:
            have[r["key"]] = (int(r.get("rev") or 1), body_sha(r), bool(r.get("void")))
    now = iso(time.time())
    lines = []
    seen = set()
    for rec in records(d):
        seen.add(rec["key"])
        sha = body_sha(rec)
        old = have.get(rec["key"])
        if old and old[1] == sha and not old[2]:
            continue
        lines.append({"ts": now, **rec, "rev": (old[0] + 1) if old else 1})
    for k, (rev, _, void) in have.items():
        if k not in seen and not void:
            lines.append({"ts": now, "event": "stage-timing", "schema": SCHEMA, "lineage": run.name, "key": k,
                          "rev": rev + 1, "void": True})
    if lines:
        with open(p, "a") as f:
            for rec in lines:
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    return len(lines)


def fmt_s(s: float | None) -> str:
    if s is None:
        return "-"
    s = float(s)
    return f"{s / 3600:.1f}h" if s >= 5400 else f"{s / 60:.0f}m"


def show(ds: list[dict]) -> None:
    stages = ["rescore", "draft", "day", "night", "dev", "guard", "verdict", "restart", "lost", "idle", "other"]
    print(f"{'lineage':10} {'gen':>3} {'wall':>6} " + " ".join(f"{s[:7]:>7}" for s in stages) + "  critical / outcome")
    for d in ds:
        for gs in d["generations"]:
            print(f"{d['lineage']:10} {gs['gen']:>3} {fmt_s(gs['wall_s']):>6} " +
                  " ".join(f"{fmt_s(gs['by_stage'].get(s)) if gs['by_stage'].get(s) else '':>7}" for s in stages) +
                  f"  {gs['critical_candidate'] or '-'} / {gs['outcome']}")
            if gs["where"]:
                print(" " * 22 + "where: " + ", ".join(f"{k} {fmt_s(v)}" for k, v in gs["where"].items()))
    # per stage across all generations
    print("\nper stage across all generations (critical-path seconds; finished generations only)")
    allst: dict[str, list[float]] = {}
    for d in ds:
        for gs in d["generations"]:
            if gs["outcome"] != "ok":
                continue
            for s, v in gs["by_stage"].items():
                allst.setdefault(s, []).append(v)
    for s, vs in sorted(allst.items(), key=lambda kv: -sum(kv[1])):
        vs = sorted(vs)
        p90 = vs[min(len(vs) - 1, int(0.9 * len(vs) + 0.5) - 1)] if vs else 0
        print(f"  {s:10} n={len(vs):2} median {fmt_s(statistics.median(vs)):>6} p90 {fmt_s(p90):>6} total {fmt_s(sum(vs)):>6}")


def selftest() -> int:
    assert union_len([(0, 10), (5, 15), (20, 25)]) == 20
    assert union_len([(0, 10)], 2, 8) == 6
    assert parse_ts("2026-11-18T12:00:00Z") == parse_ts("2026-11-18T12:00:00.000Z")
    assert parse_ts(1795006503631) == 1795006503.631
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        r = Path(td) / "lineage-9"
        (r / "rounds" / "g0-s").mkdir(parents=True)
        (r / "gens" / "gen-1").mkdir(parents=True)
        ev = [
            {"ts": "2026-01-01T00:00:00Z", "event": "lineage-started", "gen": 0},
            {"ts": "2026-01-01T00:00:00Z", "event": "arm-started", "gen": 0, "candidate": "g0-s", "phase": "day", "n": 2},
            {"ts": "2026-01-01T00:10:00Z", "event": "shift-started", "gen": 0, "candidate": "g0-s", "phase": "day", "shift": "a", "lane": "L1"},
            {"ts": "2026-01-01T00:20:00Z", "event": "shift-scored", "gen": 0, "candidate": "g0-s", "phase": "day", "shift": "a", "lane": "L1"},
            {"ts": "2026-01-01T00:20:00Z", "event": "shift-started", "gen": 0, "candidate": "g0-s", "phase": "day", "shift": "b", "lane": "L1"},
            {"ts": "2026-01-01T00:30:00Z", "event": "shift-scored", "gen": 0, "candidate": "g0-s", "phase": "day", "shift": "b", "lane": "L1"},
            {"ts": "2026-01-01T00:30:00Z", "event": "arm-complete", "gen": 0, "candidate": "g0-s", "phase": "day", "n": 2},
            {"ts": "2026-01-01T00:30:00Z", "event": "dream-started", "gen": 0, "candidate": "g0-s"},
            {"ts": "2026-01-01T02:30:00Z", "event": "dream-finished", "gen": 0, "candidate": "g0-s"},
            {"ts": "2026-01-01T02:30:00Z", "event": "arm-started", "gen": 0, "candidate": "g0-s", "phase": "dev-off", "n": 1},
            {"ts": "2026-01-01T03:30:00Z", "event": "arm-complete", "gen": 0, "candidate": "g0-s", "phase": "dev-off", "n": 1},
        ]
        (r / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
        (r / "lineage.log").write_text("2026-01-01T03:40:00Z gen 0 seed: dev objective 0.8\n"
                                       "2026-01-01T03:50:00Z boundary-restart: restarted lineage 9 after gen 0\n")
        (r / "rounds" / "g0-s" / "round.log").write_text("2026-01-01T00:00:00Z round g0-s: day\n"
                                                           "[00:05:00Z] lanes: j: lane L1 on box :8900 L2-off: x\n"
                                                           "2026-01-01T03:30:00Z round g0-s: done\n")
        (r / "spend.jsonl").write_text(json.dumps({"ts": "2026-01-01T04:00:00Z", "phase": "drafter", "usd": 0.5}) + "\n")
        (r / "gens" / "gen-1" / "drafted.json").write_text(json.dumps({"at": "2026-01-01T04:00:00Z"}))
        run = Run(r)
        d = derive(run)
        g0 = d["generations"][0]
        assert g0["wall_s"] == 3 * 3600 + 40 * 60, g0
        assert g0["by_stage"] == {"day": 1800.0, "night": 7200.0, "dev": 3600.0, "verdict": 600.0}, g0["by_stage"]
        day = next(iv for iv in d["intervals"] if iv["stage"] == "day")
        assert day["parts"] == {"compute": 1200.0, "server_start": 300.0, "box_wait": 300.0, "tail": 0.0}, day["parts"]
        dr = next(iv for iv in d["intervals"] if iv["stage"] == "draft")
        assert dr["outcome"] == "ok" and dr["start"] == parse_ts("2026-01-01T03:50:00Z"), dr
        g1 = d["generations"][1]
        assert g1["outcome"] == "open" and g1["by_stage"].get("draft") == 600.0, g1
        assert write(run, d) > 0 and write(run, d) == 0   # idempotent: nothing changed, nothing appended
    print("timing selftest ok")
    return 0


def write_passes(root: Path, dirs: list[Path], state: Path) -> int:
    """One `write` pass over `dirs` (see "ended lineages" above for which run dirs it may write)."""
    t0 = time.time()
    started_ended = {p.name: ended_ns(p) for p in dirs}          # what had ended when this pass STARTED
    st = final_state(state)
    if st is None:   # first run with this rule: every lineage already ended is done, no pass at all
        st = {}
        state.parent.mkdir(parents=True, exist_ok=True)
        state.touch()
        for p in sorted((q for q in root.glob("lineage-*") if re.match(r"lineage-\d+$", q.name)),
                        key=lambda q: int(q.name.split("-")[1])):
            e = ended_ns(p)
            if e is not None:
                st[p.name] = {"lineage": p.name, "bootstrap": True, "pass_start": iso(t0), "ended_mtime": iso(e / 1e9),
                              "lines": 0, "at": iso(time.time())}
                record_final(state, st[p.name])
    for p in dirs:
        if p.name in st:
            print(f"{p.name}: ended, final pass done ({'bootstrap' if st[p.name].get('bootstrap') else st[p.name].get('pass_start')}); not read, not written")
            continue
        if not (p / "events.jsonl").exists():
            continue
        e0 = started_ended[p.name]
        d = derive(Run(p))
        if e0 is None and ended_ns(p) is not None:
            print(f"{p.name}: ended during this pass; nothing written (the next pass is its final one)")
            continue
        n = write(Run(p), d)
        if e0 is not None:
            record_final(state, {"lineage": p.name, "bootstrap": False, "pass_start": iso(t0), "ended_mtime": iso(e0 / 1e9),
                                 "lines": n, "at": iso(time.time())})
            print(f"{p.name}: final pass (ended): {n} line(s) appended to timing.jsonl; no write after this")
        else:
            print(f"{p.name}: {n} line(s) appended to timing.jsonl")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["show", "json", "write", "selftest"])
    ap.add_argument("--runs", default=str(RUNS))
    ap.add_argument("--lineage", type=int, action="append", help="lineage number(s); default: every runs/lineage-N")
    ap.add_argument("--state", default=str(STATE), help="the final-pass state file (one line per ended lineage)")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    root = Path(a.runs)
    dirs = [root / f"lineage-{n}" for n in a.lineage] if a.lineage else sorted(
        (p for p in root.glob("lineage-*") if re.match(r"lineage-\d+$", p.name)), key=lambda p: int(p.name.split("-")[1]))
    if a.cmd == "write":
        return write_passes(root, dirs, Path(a.state))
    ds = [derive(Run(p)) for p in dirs if (p / "events.jsonl").exists()]
    if a.cmd == "show":
        show(ds)
    elif a.cmd == "json":
        json.dump([{**d, "intervals": [{**iv, "start": iso(iv["start"]), "end": iso(iv["end"])} for iv in d["intervals"]]}
                   for d in ds], sys.stdout, indent=1, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
