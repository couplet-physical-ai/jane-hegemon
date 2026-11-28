"""Fail-loud blow-up check on the lane path (lineage 12+, exam key `blowup_check: "v1"`; overseer rulings Nov 27:
"Blow-ups are INVALID, including silent ones").

Why: the lab's own check (learning/eval/episode.py sim_blowup) reads the ROBOT's executor frames only, and the runner
never saw the Isaac server log (stage/lanes.py PULL_EXCLUDE drops server_*.log, and the box run dir is deleted at
cleanup), so a blow-up of a prop (a 0.57 g strap link, a 14 g cap thrown with its bottle) scored as an ordinary valid
success or failure (diag/lineage-physx-warn-scan.md, diag/pad-contact-existing.md, diag/silent-freeze-scan.md: when the
PhysX state goes non-finite omni.physx stops writing those bodies' transforms, so their poses look FROZEN, not NaN, and
the only certain mark is the server log's "Invalid PhysX transform detected" line, one per body per frame).

What makes an episode INVALID (never a scored failure or success; with the exam's `blowup: "invalid"` the cell is
final, no retry, as for the lab's own sim_blowup):
1. the Isaac server log has any "Invalid PhysX transform" line (box-side digest `server_log_digest.json`, written into
   the episode dir by the lane probe before the pull: counts over the whole log, the first hits, a short head and tail;
   bounded to DIGEST_MAX_BYTES of text, never the log itself);
2. a non-finite number (NaN / Infinity) in trace.json or result.json;
3. the robot frozen: every joint q, torque and finger reading of both arms bit-identical for FREEZE_S or longer (a
   stepping simulation never repeats them; L9-L11's longest run: 0.5 s);
4. any tracked body faster than SPEED_MPS between two 10 Hz samples (the task object `p`, the stations `st`, and the
   kit's per-prop watch `w`, tasks/kit/register.py); L9-L11's fastest: 3.42 m/s, a ball dropped 0.5-0.6 m;
5. any prop off the table: it started at least OFF_TABLE_FROM_M above the floor and is later within ON_FLOOR_M of it,
   or below the floor, or more than FAR_M from where it started (snap0 / snap1, the watch, the referee's final poses);
   a body that moved more than FAR_M (drift_mm) the same;
6. (Hegemon 01:3xZ Nov 28, from an analogue author's silent blow-ups: no warning line, the part tipped but stayed on the
   table) on the robot's own 30 Hz executor frames: (a) an arm joint J1-J5 faster than JOINT_SPEED_RAD_S between two
   consecutive frames, or the wrist roll J6 faster than WRIST_ROLL_RAD_S (planned moves reach ~7.2 rad/s on J6, so it
   has its own bound); (b) a finger reading past fully closed (below FINGER_PAST_CLOSED_M); (c) a joint torque reading
   more than TAU_SPIKE_X times the drive's recorded ceiling (TAU_CEILING_NM: 28 N m J1-J3, 10 N m J4-J6), or a
   capacity trip (the controls layer's monitor) reporting |dq| of CAP_TRIP_DQ_RAD_S or more;
7. any prop flung: the kit's watch (tasks/kit/register.py, lineage 12) records each prop's PhysX linear speed at every
   10 Hz sample (`wv`), so a body thrown at a release that lands back on the table is still caught by criterion 4.
An episode whose check cannot run (no digest, no server log) is apparatus-invalid and retried, never scored.
No limit is put on any robot or simulator: this only reads what the episode recorded.
Stdlib only.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

KEY_VALUES = ("v1",)
DIGEST = "server_log_digest.json"
WARN = "Invalid PhysX transform"
DIGEST_MAX_BYTES = 64_000          # the digest's text (hits + head + tail) at most this; counts cover the whole log
SPEED_MPS = 5.0
FREEZE_S = 1.0
FAR_M = 3.0
OFF_TABLE_FROM_M = 0.30            # a prop this far above the floor at the start was on a table, shelf or bench
ON_FLOOR_M = 0.12                  # ... and this close to the floor later is off it
BELOW_FLOOR_M = 0.05               # below the floor by more than this: through it
FLOOR_ROBOT_Z = -0.842             # the floor in the robot (bench) frame: the OpenYAM cell at lift_height "max" (0.842 m)
FLOOR_STAGE_Z = 0.0                # the floor in a kit task's stage frame (Orb: Z up, floor at 0)
EXEC_KEYS = ("left_q", "right_q", "left_g", "right_g", "left_tau", "right_tau")
JOINT_SPEED_RAD_S = 6.0            # J1-J5 between two consecutive 30 Hz executor frames (L11 planned max 4.4)
WRIST_ROLL_RAD_S = 20.94           # J6: its motor's no-load speed (planned wrist rolls reach 12.9 rad/s in L11, smoothly)
JOINT_DV_RAD_S = 8.0               # any joint: its velocity changing this much between two consecutive frame pairs (an
                                   # unramped jump or a one-frame glitch; planned moves ramp by ~3.6 rad/s a frame)
FINGER_PAST_CLOSED_M = -0.015      # the finger reading (m; 0.044 open) below this: past fully closed. A close on nothing
                                   # reads -11 to -12.x mm in the compliant-pad world (L11: fist presses, drawer pushes)
TAU_CEILING_NM = (28.0, 28.0, 28.0, 10.0, 10.0, 10.0)   # the drives' recorded maxForce (world-l10 actuators "recorded")
TAU_SPIKE_X = 3.0                  # a torque reading this many times the ceiling: a solver spike, not the motor
CAP_TRIP_DQ_RAD_S = 15.0           # a capacity trip reporting this joint speed (|dq| ~20 rad/s in the observed ones)
FRAME_DT_MAX_S = 0.05              # consecutive executor frames are 1/30 s apart; a larger gap is a reset, not a jump
CAP_TRIP = re.compile(r"capacity trip on joint(\d): \|tau\| ([\d.]+) N\*m \(peak [\d.]+\), \|dq\| ([\d.]+) rad/s")


def key(exam_or_job: dict) -> str | None:
    """The exam's / job's `blowup_check` ("v1"), None when absent (lineages 1-11: nothing changes). Other values fail."""
    v = (exam_or_job or {}).get("blowup_check")
    if v is None:
        return None
    if v not in KEY_VALUES:
        raise ValueError(f"blowup_check {v!r}: want one of {list(KEY_VALUES)} or absent")
    return str(v)


# ------------------------------------------------------------------------------------------- box side (the probe)
# Inline python for the lane probe (stage/lanes.py PROBE): `digest(epdir)` writes DIGEST once per finished episode.
DIGEST_PY = r'''
def jh_digest(d, warn="Invalid PhysX transform", cap=64000):
    import glob, json, os, re
    p = d + "/server_log_digest.json"
    if os.path.exists(p) or not os.path.exists(d + "/result.json"):
        return
    out = {"v": 1, "files": []}
    err = re.compile(r"\[(Error|Fatal)\]", re.I)
    for f in sorted(glob.glob(d + "/server_*.log")):
        r = {"name": os.path.basename(f), "bytes": os.path.getsize(f), "lines": 0, "warn": 0, "warn_first": [],
             "errors": 0, "error_first": [], "head": [], "tail": []}
        tail = []
        with open(f, "rb") as fh:
            for raw in fh:
                r["lines"] += 1
                s = raw.decode("utf-8", "replace").rstrip("\n")[:300]
                if len(r["head"]) < 30:
                    r["head"].append(s)
                tail.append(s)
                if len(tail) > 60:
                    tail.pop(0)
                if warn in s:
                    r["warn"] += 1
                    if len(r["warn_first"]) < 10:
                        r["warn_first"].append([r["lines"], s])
                elif err.search(s):
                    r["errors"] += 1
                    if len(r["error_first"]) < 10:
                        r["error_first"].append([r["lines"], s])
        r["tail"] = tail
        out["files"].append(r)
    txt = json.dumps(out)
    while len(txt) > cap and any(x["head"] or x["tail"] for x in out["files"]):
        for x in out["files"]:
            x["head"], x["tail"] = x["head"][: len(x["head"]) // 2], x["tail"][len(x["tail"]) // 2:]
        out["trimmed"] = True
        txt = json.dumps(out)
    tmp = p + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(txt)
    os.replace(tmp, p)
'''


# ------------------------------------------------------------------------------------------- runner side
def _read(p: Path) -> str | None:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return None


def _xyz(v) -> list | None:
    if isinstance(v, (list, tuple)) and len(v) >= 3 and all(isinstance(x, (int, float)) for x in v[:3]):
        return [float(x) for x in v[:3]]
    return None


def _series(trace: list) -> dict:
    """{body: [(t, xyz, frame)]} from the 10 Hz trace: `p` (task object, robot frame), `st` (stations, robot frame),
    `w` (the kit's prop watch, stage frame)."""
    out: dict = {}
    for e in trace or []:
        t = e.get("t")
        if not isinstance(t, (int, float)):
            continue
        p = _xyz(e.get("p"))
        if p:
            out.setdefault("p:task_object", []).append((float(t), p, "robot"))
        for src, fr in (("st", "robot"), ("w", "stage")):
            for n, v in (e.get(src) or {}).items():
                q = _xyz(v)
                if q:
                    out.setdefault(f"{src}:{n}", []).append((float(t), q, fr))
    return out


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None


def robot_measures(ex: list) -> dict:
    """Criterion 6 on the executor frames: the fastest J1-J5 and J6 step, the lowest finger reading, the largest torque
    reading over the recorded ceiling, each with its arm, joint and time."""
    m = {"joint_speed_max": [0.0, None, None, None], "wrist_roll_speed_max": [0.0, None, None],
         "joint_dv_max": [0.0, None, None, None],
         "finger_min_m": [None, None, None], "tau_ceiling_ratio_max": [0.0, None, None, None]}
    for side in ("left", "right"):
        vs: list = []                    # [(t, [v_j or None] * 6)] per consecutive frame pair (None across a gap)
        for a, b in zip(ex, ex[1:]):
            dt = b["t"] - a["t"]
            q0, q1 = a.get(f"{side}_q"), b.get(f"{side}_q")
            row = [None] * 6
            if 0 < dt <= FRAME_DT_MAX_S and isinstance(q0, list) and isinstance(q1, list):
                for j, (x, y) in enumerate(zip(q0[:6], q1[:6])):
                    x, y = _num(x), _num(y)
                    if x is not None and y is not None:
                        row[j] = (y - x) / dt
            vs.append((b["t"], row))
        for k, (t, row) in enumerate(vs):
            for j, sv in enumerate(row):
                if sv is None:
                    continue
                v = abs(sv)
                if j < 5 and v > m["joint_speed_max"][0]:
                    m["joint_speed_max"] = [round(v, 3), side, j + 1, round(t, 3)]
                elif j == 5 and v > m["wrist_roll_speed_max"][0]:
                    m["wrist_roll_speed_max"] = [round(v, 3), side, round(t, 3)]
                prev = vs[k - 1][1][j] if k > 0 else None
                if prev is not None and abs(sv - prev) > m["joint_dv_max"][0]:
                    m["joint_dv_max"] = [round(abs(sv - prev), 3), side, j + 1, round(t, 3)]
    for f in ex:
        for side in ("left", "right"):
            g = _num(f.get(f"{side}_g"))
            if g is not None and (m["finger_min_m"][0] is None or g < m["finger_min_m"][0]):
                m["finger_min_m"] = [round(g, 5), side, round(f["t"], 3)]
            tau = f.get(f"{side}_tau")
            if isinstance(tau, list):
                for j, (x, c) in enumerate(zip(tau, TAU_CEILING_NM)):
                    x = _num(x)
                    if x is not None and abs(x) / c > m["tau_ceiling_ratio_max"][0]:
                        m["tau_ceiling_ratio_max"] = [round(abs(x) / c, 3), side, j + 1, round(f["t"], 3)]
    return m


def robot_problems(m: dict) -> list[str]:
    out = []
    v, side, j, t = m["joint_speed_max"]
    if v > JOINT_SPEED_RAD_S:
        out.append(f"{side} J{j} at {v:.1f} rad/s between two executor frames (t {t} s; bound {JOINT_SPEED_RAD_S})")
    v, side, t = m["wrist_roll_speed_max"]
    if v > WRIST_ROLL_RAD_S:
        out.append(f"{side} wrist roll J6 at {v:.1f} rad/s (t {t} s; bound {WRIST_ROLL_RAD_S})")
    v, side, j, t = m["joint_dv_max"]
    if v > JOINT_DV_RAD_S:
        out.append(f"{side} J{j} jumped: its velocity changed by {v:.1f} rad/s in one 1/30 s frame (t {t} s)")
    g, side, t = m["finger_min_m"]
    if g is not None and g < FINGER_PAST_CLOSED_M:
        out.append(f"{side} finger reading {1000 * g:.1f} mm, past fully closed (t {t} s)")
    r, side, j, t = m["tau_ceiling_ratio_max"]
    if r > TAU_SPIKE_X:
        out.append(f"{side} J{j} torque reading {r:.1f} x its recorded ceiling {TAU_CEILING_NM[j - 1]:g} N m (t {t} s)")
    return out


def _floor(frame: str) -> float:
    return FLOOR_ROBOT_Z if frame == "robot" else FLOOR_STAGE_Z


def _place_problems(name: str, pts: list, frame: str) -> list[str]:
    """Off the table / through the floor / thrown far, for one body's positions in time order (first = start)."""
    if not pts:
        return []
    fl = _floor(frame)
    z0 = pts[0][2]
    out = []
    lo = min(p[2] for p in pts)
    if lo < fl - BELOW_FLOOR_M:
        out.append(f"{name} below the floor ({lo - fl:+.3f} m)")
    elif z0 - fl >= OFF_TABLE_FROM_M and lo - fl <= ON_FLOOR_M:
        out.append(f"{name} off the table (from {z0 - fl:.3f} m to {lo - fl:.3f} m above the floor)")
    far = max(math.dist(p[:2], pts[0][:2]) for p in pts)
    if far > FAR_M:
        out.append(f"{name} {far:.2f} m from where it started")
    return out


def scan(ep_dir: Path, res: dict | None = None, backend: str | None = "isaac") -> dict:
    """Check one pulled episode dir. -> {"verdict": "ok" | "blowup" | "apparatus", "why": [...], "m": {measures}}.
    "blowup": the episode is invalid (BLOWUP); "apparatus": the check could not run (invalid, retried)."""
    d = Path(ep_dir)
    why: list[str] = []
    m: dict = {}
    app: list[str] = []
    # 1. the server log, through the box-side digest (not on MuJoCo: no PhysX)
    if backend != "mujoco":
        dg = None
        raw = _read(d / DIGEST)
        if raw is None:
            app.append("no server-log digest")
        else:
            try:
                dg = json.loads(raw)
            except ValueError:
                app.append("unreadable server-log digest")
        if dg is not None:
            files = dg.get("files") or []
            m["server_logs"] = len(files)
            m["physx_invalid_lines"] = sum(int(f.get("warn") or 0) for f in files)
            m["server_error_lines"] = sum(int(f.get("errors") or 0) for f in files)
            if not files:
                app.append("no server log in the episode dir")
            if m["physx_invalid_lines"]:
                first = next((f["warn_first"][0] for f in files if f.get("warn_first")), [None, ""])
                why.append(f"{m['physx_invalid_lines']} 'Invalid PhysX transform' line(s) in the server log, first at "
                           f"line {first[0]}: {str(first[1])[:160]}")
    # 2. non-finite numbers
    nf = [0]

    def _const(tok):            # json's NaN / Infinity / -Infinity tokens (numbers only, never text inside a string)
        nf[0] += 1
        return float(tok.replace("Infinity", "inf"))

    tr: dict = {}
    ttxt = _read(d / "trace.json")
    if ttxt:
        try:
            tr = json.loads(ttxt, parse_constant=_const)
        except ValueError:
            app.append("unreadable trace.json")
    rtxt = _read(d / "result.json")
    if rtxt:
        try:
            r2 = json.loads(rtxt, parse_constant=_const)
            res = r2 if res is None else res
        except ValueError:
            pass
    res = res or {}
    m["nonfinite_tokens"] = nf[0]
    if nf[0]:
        why.append(f"{nf[0]} non-finite number(s) in trace.json / result.json")
    # 3. the robot frozen
    ex = [f for f in (tr.get("exec") or []) if isinstance(f, dict) and isinstance(f.get("t"), (int, float))]
    best, start = 0.0, None
    for a, b in zip(ex, ex[1:]):
        if all(b.get(k) == a.get(k) for k in EXEC_KEYS) and any(a.get(k) is not None for k in EXEC_KEYS):
            start = a["t"] if start is None else start
            best = max(best, b["t"] - start)
        else:
            start = None
    m["robot_frozen_s"] = round(best, 3)
    if best >= FREEZE_S:
        why.append(f"robot frozen for {best:.2f} s (every joint, torque and finger reading bit-identical)")
    rm = robot_measures(ex)              # 6. the robot's own frames
    m.update(rm)
    why += robot_problems(rm)
    trips = [(int(j), float(tq), float(dq)) for j, tq, dq in CAP_TRIP.findall(" ".join(
        (_read(d / n) or "")[:2_000_000] for n in ("result.json", "episode.log")))]
    m["capacity_trip_dq_max"] = max([dq for _, _, dq in trips] or [0.0])
    for j, tq, dq in trips:
        if dq >= CAP_TRIP_DQ_RAD_S:
            why.append(f"capacity trip on J{j} at |dq| {dq:.1f} rad/s (|tau| {tq:.1f} N m)")
            break
    # 4. speeds and 5. places, per tracked body
    ser = _series(tr.get("trace") or [])
    vmax, vbody = 0.0, None
    for name, pts in ser.items():
        for (t0, a, _), (t1, b, _) in zip(pts, pts[1:]):
            dt = t1 - t0
            if dt >= 0.02:
                v = math.dist(a, b) / dt
                if v > vmax:
                    vmax, vbody = v, name
        why += _place_problems(name, [p for _, p, _ in pts], pts[0][2])
    for e in tr.get("trace") or []:          # 7. the watch's PhysX linear speed per prop (lineage 12 kit watch)
        for n, v in (e.get("wv") or {}).items():
            v = _num(v)
            if v is not None and v > vmax:
                vmax, vbody = v, f"wv:{n} (PhysX speed at t {e.get('t')} s)"
    m["max_body_speed_mps"] = round(vmax, 3)
    if vmax > SPEED_MPS:
        why.append(f"{vbody} at {vmax:.2f} m/s between two 10 Hz samples")
    s0 = ((tr.get("snap0") or {}).get("props")) or {}
    s1 = ((tr.get("snap1") or {}).get("props")) or {}
    for n, a in s0.items():
        a, b = _xyz(a), _xyz(s1.get(n))
        if a and b and f"w:{n}" not in ser:
            why += _place_problems(f"snap:{n}", [a, b], "robot")
    dr = [(n, v) for n, v in (res.get("drift_mm") or {}).items() if isinstance(v, (int, float))]
    m["max_drift_mm"] = max([v for _, v in dr] or [0.0])
    for n, v in dr:
        if v > 1000 * FAR_M:
            why.append(f"{n} moved {v / 1000:.2f} m (drift_mm)")
    why = list(dict.fromkeys(why))
    verdict = "blowup" if why else ("apparatus" if app else "ok")
    return {"verdict": verdict, "why": why or app, "m": m}
