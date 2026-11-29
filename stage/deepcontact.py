"""Deep-first-contact lane audit (exam key `deep_contact_audit: "v1"`; R21, overseer 19:1xZ Nov 28; jh-l12-offsetfloor).
REPORT-ONLY: it never changes a score, a validity, a retry or an invalid reason.

Why (briefs/set-session3.md R21): on the lab's GPU pipeline swept CCD engages only above ~2.6-3.1 mm of motion per
480 Hz step and speculative CCD has no effect, so an approach faster than (pair distance = the sum of both shapes'
contact offsets) x 480 Hz is first seen by PhysX already inside the other shape. Where a collider's offset cannot be
both under its clearance (R19) and over its approach travel, every run is audited for deep first contacts: "a prop pair
first reported below -0.5 mm: n per row".

How: with the key the lane exports LAB_DEEP_CONTACT_AUDIT=1 (lane.sh, both the server and the episode inherit it), so
the lab (physical-ai-lab branch world-l12-offset, robots/lab_autonomy/deep_contact.py) reads PhysX's contact report
after every physics step and counts, per episode, every prop pair's FIRST reported contact (prop-prop, robot-prop,
prop-setting) whose smallest separation is below -0.5 mm (first-deep), and every LATER crossing below -0.5 mm of a pair
already in contact (later-deep onsets: Hegemon 20:0xZ, the box-box edge-edge wrong-normal class), by pair kind
(robot-prop, prop-prop, prop-setting), with the deepest of each. The episode writes the answer into result.json
`deep_contact_audit`; the server also logs `DEEP_CONTACT_AUDIT {json}` (cumulative, every 480 steps and at the end)
and `DEEP_FIRST_CONTACT {json}` (each deep event, the first 50) lines, which the lane probe's box-side server-log digest
(stage/blowupcheck.py DIGEST_PY, `dca=True`) copies into server_log_digest.json `deep` before the pull (the server log
itself is never pulled). The runner puts `deep_contact_audit` into every row (row()) and the job writes a per-shift
summary `deep_contact_audit.json` beside its state (shift_summary()).

`deep_contact_audit: "v2"` (L12 lane rule, overseer 07:23Z Nov 29; jh-l12-flagrule): everything above, plus the rule
of stage/deepflag.py on every pulled episode: FLAGGED (scored as usual) / INVALID `deep_contact_jump: <pair>` (retried
like any INVALID) in the row's `deep_flag`, a per-shift `deep_contact_flags.json`, and per arm / per night reports in
the round (rounds/<cand>/arms/<arm>.deep-flags.json, deep-flags-night<k>.json). v1 stays report-only.

Without the key: no lane line, no digest field, no row field, no summary file: every job exactly as before.
Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path

KEY = "deep_contact_audit"
KEY_VALUES = ("v1", "v2")   # v2 = v1 + the L12 lane rule "deep-contact FLAG vs INVALID" (stage/deepflag.py)
ENV = "LAB_DEEP_CONTACT_AUDIT"          # = physical-ai-lab robots/lab_autonomy/deep_contact.py ENV
DEEP_MM = -0.5                          # = deep_contact.py DEEP_M (m) x 1000
SUMMARY_FILE = "deep_contact_audit.json"
DIGEST = "server_log_digest.json"       # = stage/blowupcheck.py DIGEST
ROW_EVENTS = 10                          # events kept per row (the episode's result.json keeps up to 50)
ROW_PAIRS = 10                           # pairs kept per row, deepest first


def key(exam_or_job: dict | None) -> str | None:
    """The exam's / job's `deep_contact_audit` ("v1"), None when absent. Any other value fails closed."""
    v = (exam_or_job or {}).get(KEY)
    if v is None:
        return None
    if not isinstance(v, str) or v not in KEY_VALUES:
        raise ValueError(f"{KEY} {v!r}: want one of {list(KEY_VALUES)} or absent")
    return v


def job_keys(exam: dict) -> dict:
    """stage/round.py exam_job_keys: {"deep_contact_audit": "v1"} with the key, else {} (the job unchanged)."""
    k = key(exam)
    return {KEY: k} if k else {}


def lane_keys(job: dict) -> dict:
    """stage/lanes.py: the lane field under the job key ({} without it: the lane exactly as before)."""
    return {KEY: key(job)} if key(job) else {}


def lane_line(lane: dict) -> str:
    """The lane.sh line that turns the lab's audit on for the lane's server and episodes; "" without the key."""
    return f"\nexport {ENV}=1" if key(lane) else ""


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _from_result(res: dict | None) -> dict | None:
    a = (res or {}).get(KEY)
    return a if isinstance(a, dict) and a.get("on") else None


def _from_digest(ep_dir: Path) -> dict | None:
    try:
        dg = json.loads((Path(ep_dir) / DIGEST).read_text())
    except (OSError, ValueError):
        return None
    best = None
    n_events, first, n_later, later = 0, [], 0, []
    for f in dg.get("files") or []:
        d = f.get("deep") or {}
        s = d.get("last_summary")
        if isinstance(s, dict) and (best is None or int(s.get("steps") or 0) >= int(best.get("steps") or 0)):
            best = s
        n_events += int(d.get("events") or 0)
        first += list(d.get("first") or [])
        n_later += int(d.get("later_events") or 0)
        later += list(d.get("later_first") or [])
    if best is None and not n_events and not n_later:
        return None
    out = dict(best or {"on": True, "v": 1})
    out["log_event_lines"] = n_events
    out["log_later_lines"] = n_later
    if first and "events" not in out:
        out["events"] = [[e.get("t"), e.get("step"), e.get("a"), e.get("b"), e.get("sep_mm")] for e in first
                         if isinstance(e, dict)]
    if later and "later_events" not in out:
        out["later_events"] = [[e.get("t"), e.get("step"), e.get("a"), e.get("b"), e.get("sep_mm"), e.get("prev_sep_mm")]
                               for e in later if isinstance(e, dict)]
    return out


def row(ep_dir: Path, res: dict | None) -> dict:
    """The row's `deep_contact_audit`: the episode's own answer (result.json) when it has one, else the server log's
    last cumulative line (digest), else a stated gap. Report-only."""
    if res is None:   # the pulled episode's own result.json
        try:
            res = json.loads((Path(ep_dir) / "result.json").read_text())
        except (OSError, ValueError):
            res = None
    src, a = "result", _from_result(res)
    if a is None:
        src, a = "server_log", _from_digest(Path(ep_dir))
    if a is None:
        return {"v": 1, "missing": "no audit in result.json nor in the server-log digest (audit off in the lab tree?)"}
    pairs = sorted(((k, v) for k, v in (a.get("by_pair") or {}).items() if isinstance(v, (list, tuple)) and len(v) >= 2),
                   key=lambda kv: (_num(kv[1][1]) if _num(kv[1][1]) is not None else 0.0))
    out = {"v": 1, "source": src, "deep_mm": DEEP_MM,
           "first_contacts": int(a.get("first_contacts") or 0), "deep": int(a.get("deep") or 0),
           "deepest_mm": _num(a.get("deepest_mm")) if _num(a.get("deepest_mm")) is not None else 0.0,
           "deepest_pair": a.get("deepest_pair"), "steps": int(a.get("steps") or 0)}
    if "later_deep" in a:   # lab audit v2: later crossings below -0.5 mm of a pair already in contact, by pair kind
        out["later_deep"] = int(a.get("later_deep") or 0)
        out["later_deepest_mm"] = _num(a.get("later_deepest_mm")) if _num(a.get("later_deepest_mm")) is not None else 0.0
        out["later_deepest_pair"] = a.get("later_deepest_pair")
    if isinstance(a.get("by_kind"), dict):
        out["by_kind"] = {k: dict(v) for k, v in sorted(a["by_kind"].items()) if isinstance(v, dict)}
    if _num(a.get("implied_mps_max")) is not None:
        out["implied_mps_max"] = _num(a.get("implied_mps_max"))
    if _num(a.get("cost_ms_per_step")) is not None:
        out["cost_ms_per_step"] = _num(a.get("cost_ms_per_step"))
    if pairs:
        out["pairs"] = {k: list(v[:2]) for k, v in pairs[:ROW_PAIRS]}
    if a.get("events"):
        out["events"] = list(a["events"])[:ROW_EVENTS]
    if a.get("later_events"):
        out["later_events"] = list(a["later_events"])[:ROW_EVENTS]
    if a.get("errors"):
        out["errors"] = a["errors"]
    return out


def shift_summary(rows: list[dict]) -> dict:
    """Per shift (one lanes job): episodes, with an audit, with >= 1 deep first contact, total deep, deepest; and per
    task the same plus its deepest pair. Report-only."""
    out = {"v": 1, "deep_mm": DEEP_MM, "episodes": 0, "audited": 0, "missing": 0, "episodes_with_deep": 0, "deep": 0,
           "first_contacts": 0, "deepest_mm": 0.0, "episodes_with_later_deep": 0, "later_deep": 0, "later_deepest_mm": 0.0,
           "by_kind": {}, "by_task": {}}
    for r in rows or []:
        a = (r or {}).get(KEY)
        out["episodes"] += 1
        if not isinstance(a, dict):
            continue
        task = str(r.get("task") or (r.get("cell_key") or "?").split("/")[0].split("-")[0])
        t = out["by_task"].setdefault(task, {"audited": 0, "episodes_with_deep": 0, "deep": 0, "deepest_mm": 0.0,
                                             "deepest_pair": None, "later_deep": 0, "later_deepest_mm": 0.0,
                                             "later_deepest_pair": None})
        if a.get("missing"):
            out["missing"] += 1
            continue
        out["audited"] += 1
        t["audited"] += 1
        d = int(a.get("deep") or 0)
        out["deep"] += d
        out["first_contacts"] += int(a.get("first_contacts") or 0)
        t["deep"] += d
        if d:
            out["episodes_with_deep"] += 1
            t["episodes_with_deep"] += 1
        dm = _num(a.get("deepest_mm"))
        if dm is not None and dm < out["deepest_mm"]:
            out["deepest_mm"] = dm
        if dm is not None and dm < t["deepest_mm"]:
            t["deepest_mm"], t["deepest_pair"] = dm, a.get("deepest_pair")
        ld = int(a.get("later_deep") or 0)
        out["later_deep"] += ld
        t["later_deep"] += ld
        if ld:
            out["episodes_with_later_deep"] += 1
        lm = _num(a.get("later_deepest_mm"))
        if lm is not None and lm < out["later_deepest_mm"]:
            out["later_deepest_mm"] = lm
        if lm is not None and lm < t["later_deepest_mm"]:
            t["later_deepest_mm"], t["later_deepest_pair"] = lm, a.get("later_deepest_pair")
        for kind, kv in (a.get("by_kind") or {}).items():
            if not isinstance(kv, dict):
                continue
            o = out["by_kind"].setdefault(kind, {"first": 0, "first_deep": 0, "first_deepest_mm": 0.0, "later_deep": 0,
                                                 "later_deepest_mm": 0.0})
            for c in ("first", "first_deep", "later_deep"):
                o[c] += int(kv.get(c) or 0)
            for c in ("first_deepest_mm", "later_deepest_mm"):
                v = _num(kv.get(c))
                if v is not None and v < o[c]:
                    o[c] = v
    out["by_task"] = dict(sorted(out["by_task"].items()))
    out["by_kind"] = dict(sorted(out["by_kind"].items()))
    return out


def write_summary(sdir: Path, rows: list[dict]) -> Path:
    p = Path(sdir) / SUMMARY_FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(shift_summary(rows), indent=1))
    tmp.replace(p)
    return p
