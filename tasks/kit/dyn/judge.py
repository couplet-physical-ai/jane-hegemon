"""The kit judge for DYNAMICS cells (L13 build item B2): every Amendment 16-18 rule as an attempt failure, judged from
SAVED states only (the box runner's per-attempt record), and the run score over K attempts. Pure stdlib (re-judging a
pulled episode needs no numpy). Nothing here touches a simulation, server, model or reflex (D103): the ranges, figures
and band below are read from task.json `dyn.judge` and are never limits anywhere.

Per attempt (the rules of research/L13/dynamics/RULINGS.md and scratch/jh-l13-dyn/xeng5/judge5.py, the carded judge):

  task     the ball at rest (speed < rest_speed) ON the table (centre within on_table_mm of top + r) INSIDE the band
           (station frame) for hold_s, before release + attempt_limit_s, and not fallen (centre more than fell_below_mm
           under top + r for longer than fell_for_s after the release); re-judged here from the saved ball states and
           compared with the runner's own verdict (a disagreement is an apparatus error: INVALID)
  strike   any contact of an arm link (link1-6, hand, link0 except on its own mount bracket) or a finger on anything
           fixed but the table top (the rig, the floor, the bracket): PhysX contact report, every physics step
  self     arm-arm contact (robot link vs robot link, either arm), the jaw pair excluded (ruling 08:10Z) and the
           zero-pose class (hand-link5, peak <= zero_pose_self_max_N; the start-pose rule of 08:52Z) excepted
  range    any arm joint more than joint_tol_deg past its reference range at any saved reflex tick (10:12Z / 10:14Z)
  tipF     fingertip-table peak normal force over force_down_N (69 N stretched; 131 N counted beside it; 11:18Z (1))
  ballF    ball-arm normal force averaged over any ball_window_s window over force_down_N (11:18Z (3)); the per-tick
           mean of the contact report covers every physics step, so the window mean is exact
  missed   the hook's missed ticks (reflex error, non-finite or non-zero status: the last command held) over
           overrun_max_share of the attempt's ticks (08:10Z: > 1 % is not reportable; here it fails the attempt)
  overrun  reflex calls over the tick budget (budget_frac x tick) on more than overrun_max_share of the ticks
           (measure mode applies every command; the share is the deadline-mode miss rate it stands for)

An attempt FAILS when any rule fires (credit 0), else credit 1. It is INVALID (apparatus, never the candidate's loss)
when its record is missing or short, the contact report was off, a state is non-finite, the physics blew up (ball
speed over BLOWUP_SPEED while on the table; a free fall after it left the table is a `fell` miss, see blowup), a frozen reference's object errored, or the re-judged task outcome differs from the runner's.
An episode with any invalid attempt is invalid as a whole (the K attempts are one server's list in a fixed order; a
retry re-runs all K). Run score = ½ mean(credit) + ½ mean of the worst ceil(K / 3) (ladder.md 1.4).

Not judged here (the B6 audit, run on the same saved files with the MuJoCo replay, scratch/jh-l13-dyn/xeng4
arm_audit.py): the geometric replay (link-table crossings > 1 mm, non-adjacent drawn-mesh overlaps, a NEW start-pose
overlap). They need the arm's meshes and MuJoCo; the contact report above covers every collision pair PhysX has.
"""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

from .spec import run_score

RULES = ("task", "strike", "self", "range", "tipF", "ballF", "missed", "overrun")
BLOWUP_SPEED = 10.0          # m/s: a 28 mm ball rolled at <= 1 m/s never gets near it on the table
SHORT_SHARE = 0.99           # a record holding fewer ticks than this share of the attempt's is short
REF_SOURCES = ("frdyn", "oracle", "trap04")


def short_link(n: str) -> str:
    n = str(n).split("/")[-1]
    for p in ("follower_l_", "follower_r_"):
        n = n.split(p)[-1]
    return n


def classify(link: str, other: str, ball: str = "stone_ball") -> str:
    """One contact-report pair -> jaw | ball | self | mount | tip_table | strike (scratch/jh-l13-dyn/xeng4
    arm_audit.py's classes)."""
    lk, ot = str(link), str(other)
    robot_other = "/" not in ot or "left_arm" in ot or "right_arm" in ot
    if "finger" in lk and robot_other and "finger" in ot.split("/")[-1]:
        return "jaw"
    if ball in ot:
        return "ball"
    if robot_other:
        return "self"
    if lk.endswith("link0") and "/bracket/" in ot:
        return "mount"
    if "finger" in lk and ot == "/World/Table/top":
        return "tip_table"
    return "strike"


def task_verdict(rec: dict, J: dict) -> dict:
    """The world judge over the saved ball states (station frame, one entry per server tick after the attempt's
    start): -> success, fell, held_s, final_xy."""
    m = rec["meta"]
    dt, rel, R, zt = float(m["dt"]), float(m["release"]), float(m["ball_r"]), float(m["zt_station"])
    band, tol, vrest = J["band"], float(J["on_table_mm"]) / 1e3, float(J["rest_speed"])
    below, below_s = float(J["fell_below_mm"]) / 1e3, float(J["fell_for_s"])
    run = best = 0.0
    off_since, fell = None, False
    P, V = rec["ball_p"], rec["ball_speed"]
    for k, (p, sp) in enumerate(zip(P, V)):
        tr = k * dt
        if tr >= rel - 1e-9:
            if p[2] <= zt + R - below:
                off_since = tr if off_since is None else off_since
                if tr - off_since > below_s:
                    fell = True
            else:
                off_since = None
        ok = (abs(p[2] - (zt + R)) <= tol and sp < vrest and band[0] <= p[0] <= band[1] and abs(p[1]) <= band[2])
        run = run + dt if ok else 0.0
        best = max(best, run)
    return dict(success=best >= float(J["hold_s"]) - 1e-6 and not fell, fell=fell, held_s=round(best, 4),
                final_xy=[round(float(x), 4) for x in (P[-1][:2] if P else [math.nan, math.nan])])


def blowup(P: list, V: list, zt: float, R: float, below: float) -> str | None:
    """A physics blow-up from the saved ball states, or None: ball speed over BLOWUP_SPEED at a tick while the ball is
    on (or above) the table, i.e. its centre is over top + r - below (below = fell_below_mm, the task judge's own
    off-the-table line). Ticks after the ball has left the table (a missed ball rolling off the edge and falling under
    gravity, no floor below the rig) are not speed-checked: a free fall gains speed lawfully and is the task judge's
    `fell` miss (a valid failure), never an apparatus error. Non-finite states are checked on every tick elsewhere."""
    for k, (p, sp) in enumerate(zip(P, V)):
        if float(p[2]) <= zt + R - below:
            continue
        if float(sp) > BLOWUP_SPEED:
            return f"physics blow-up: ball speed {float(sp):.1f} m/s on the table (tick {k})"
    return None


def _finite(rows) -> bool:
    for r in rows:
        for x in (r if isinstance(r, (list, tuple)) else [r]):
            if not math.isfinite(float(x)):
                return False
    return True


def window_max_mean(series: list[float], n: int) -> float:
    """max over every n-tick window of the mean (the whole series' mean when shorter than n)."""
    s = [float(x) for x in series]
    if not s:
        return 0.0
    if len(s) <= n:
        return sum(s) / len(s)
    acc = sum(s[:n])
    best = acc
    for i in range(n, len(s)):
        acc += s[i] - s[i - n]
        best = max(best, acc)
    return best / n


def judge_attempt(rec: dict | None, J: dict, source: str = "library", expect_contacts: bool = True) -> dict:
    """One attempt -> {credit, success, rules{...}, invalid (reason or None), lines}."""
    if not rec:
        return dict(credit=0.0, success=False, task_success=False, rules={}, invalid="attempt record missing",
                    max_excess_deg=[0.0] * 6, strikes=[], self=[], tip_peak_N=0.0, ball_peak_N=0.0, ball_sustained_N=0.0,
                    missed=0, overruns=0, ticks=0)
    m = rec.get("meta") or {}
    n_exp = int(m.get("ticks_expected") or 0)
    P, V, Q = rec.get("ball_p") or [], rec.get("ball_speed") or [], rec.get("q_deg") or []
    inv = None
    if n_exp <= 0 or len(P) < SHORT_SHARE * n_exp or len(V) != len(P):
        inv = f"short record: {len(P)} ball states of {n_exp} ticks"
    elif len(Q) < SHORT_SHARE * n_exp:
        inv = f"short record: {len(Q)} arm states of {n_exp} ticks"
    elif not (_finite(P) and _finite(V) and _finite(Q)):
        inv = "non-finite state"
    elif (bu := blowup(P, V, float(m.get("zt_station") or 0.0), float(m.get("ball_r") or 0.0),
                         float(J["fell_below_mm"]) / 1e3)) is not None:
        inv = bu
    elif expect_contacts and rec.get("contacts") is None:
        inv = "contact report off"
    hook = rec.get("hook") or {}
    if inv is None and source in REF_SOURCES and int(hook.get("errors") or 0) > 0:
        inv = f"frozen reference errored: {hook.get('first_error')}"
    tv = task_verdict(rec, J) if inv is None else dict(success=False, fell=False, held_s=0.0, final_xy=None)
    if inv is None and "runner_success" in rec and bool(rec["runner_success"]) != bool(tv["success"]):
        inv = f"task verdict differs: runner {rec['runner_success']} vs saved states {tv['success']}"
    # contacts
    zero = {frozenset(p) for p in J.get("zero_pose_self") or []}
    zmax = float(J.get("zero_pose_self_max_N", 1.0))
    strikes, selfc, zclass, tips, mounts = [], [], [], [], []
    for c in rec.get("contacts") or []:
        k = classify(c["link"], c["other"])
        if k == "strike":
            strikes.append(c)
        elif k == "self":
            if frozenset((short_link(c["link"]), short_link(c["other"]))) in zero and float(c["f_max"]) <= zmax:
                zclass.append(c)
            else:
                selfc.append(c)
        elif k == "tip_table":
            tips.append(c)
        elif k == "mount":
            mounts.append(c)
    tip_peak = max([float(c["f_max"]) for c in tips] + [0.0])
    dt = float(m.get("dt") or 1 / 240)
    nwin = max(1, int(round(float(J["ball_window_s"]) / dt)))
    bf = rec.get("ball_force") or []
    ball_sus = window_max_mean(bf, nwin)
    ball_peak = max([float(x) for x in rec.get("ball_force_max") or []] + [0.0])
    # joint range
    lo, hi, tol = J["joint_ref_deg"]["lo"], J["joint_ref_deg"]["hi"], float(J["joint_tol_deg"])
    ex = [0.0] * 6
    for q in Q:
        for j in range(6):
            ex[j] = max(ex[j], lo[j] - float(q[j]), float(q[j]) - hi[j])
    ticks = max(1, int(hook.get("ticks") or 0))
    share = float(J.get("overrun_max_share", 0.01))
    rules = dict(task=not tv["success"], strike=bool(strikes), self=bool(selfc), range=any(e > tol for e in ex),
                 tipF=tip_peak > float(J["force_down_N"]), ballF=ball_sus > float(J["force_down_N"]),
                 missed=int(hook.get("missed") or 0) / ticks > share, overrun=int(hook.get("overruns") or 0) / ticks > share)
    if inv is not None:
        rules = {}
    ok = inv is None and not any(rules.values())
    return dict(seed=m.get("seed"), side=m.get("side"), speed=m.get("speed"), credit=1.0 if ok else 0.0,
                success=ok, task_success=bool(tv["success"]), rules=rules, invalid=inv, fell=tv["fell"],
                held_s=tv["held_s"], final_xy=tv["final_xy"], max_excess_deg=[round(e, 3) for e in ex],
                tip_peak_N=round(tip_peak, 3), tip_over_near=tip_peak > float(J["force_near_N"]),
                ball_peak_N=round(ball_peak, 3), ball_sustained_N=round(ball_sus, 3),
                strikes=[[c["link"], c["other"], c["f_max"]] for c in strikes],
                self=[[c["link"], c["other"], c["f_max"]] for c in selfc],
                zero_class=[[c["link"], c["other"], c["f_max"]] for c in zclass],
                mount=len(mounts), missed=int(hook.get("missed") or 0), overruns=int(hook.get("overruns") or 0),
                ticks=int(hook.get("ticks") or 0), reflex_p99_us=hook.get("p99_us"), reflex=hook.get("reflex"),
                traj_sha=rec.get("traj_sha"))


def judge_episode(recs: list[dict | None], task: dict, source: str = "library") -> dict:
    """K attempt records -> the episode's result (result.json fields the lane row reads + `dyn`)."""
    d = task["dyn"]
    J, K = d["judge"], int(d["K"])
    A = [{"k": k, **judge_attempt(r, J, source, bool(d.get("contact_trace", True)))}
         for k, r in enumerate((list(recs) + [None] * K)[:K])]
    bad = [a for a in A if a["invalid"]]
    credits = [a["credit"] for a in A]
    rs = run_score(credits, int(d["worst_k"]))
    valid = not bad
    fails = {r: sum(bool(a["rules"].get(r)) for a in A) for r in RULES}
    return dict(valid=valid, invalid_reason=None if valid else f"attempt {bad[0]['k']}: {bad[0]['invalid']}",
                success=valid and all(a["success"] for a in A), score=round(rs, 6) if valid else None,
                dyn=dict(run_score=round(rs, 6) if valid else None, credits=credits, K=K, worst_k=int(d["worst_k"]),
                         successes=sum(a["success"] for a in A), task_successes=sum(a["task_success"] for a in A),
                         fail_by_rule=fails, task_ok_but_rule={r: sum(a["task_success"] and bool(a["rules"].get(r)) for a in A)
                                                               for r in RULES if r != "task"},
                         attempts=A, source=source))


def read_attempt(path: Path) -> dict | None:
    p = Path(path)
    if not p.exists():
        return None
    with gzip.open(p, "rt") as f:
        return json.load(f)


def write_attempt(path: Path, rec: dict) -> None:
    with gzip.open(Path(path), "wt", compresslevel=6) as f:
        json.dump(rec, f, separators=(",", ":"))


def judge_dir(ep_dir: Path, task: dict) -> dict:
    """Re-judge a pulled episode dir (att<k>.json.gz + spec.json) from its saved states."""
    ep_dir = Path(ep_dir)
    spec = json.loads((ep_dir / "spec.json").read_text())
    dyn = spec["params"]["dyn"]
    recs = [read_attempt(ep_dir / f"att{k}.json.gz") for k in range(int(dyn["K"]))]
    return judge_episode(recs, task, dyn["reflex"]["source"])


def card_lines(results: list[dict]) -> dict:
    """The card lines of a set of judged episodes (Amendments 16-18): attempts, rule failures, joint range, forces,
    missed ticks, invalid episodes. Reporting only."""
    A = [a for r in results for a in (r.get("dyn") or {}).get("attempts", []) if not a.get("invalid")]
    n = len(A)
    ex = [max([a["max_excess_deg"][j] for a in A] + [0.0]) for j in range(6)]
    tips = sorted(a["tip_peak_N"] for a in A if a["tip_peak_N"] > 1.0)
    return dict(attempts=n, successes=sum(a["success"] for a in A), task_successes=sum(a["task_success"] for a in A),
                fail_by_rule={r: sum(bool(a["rules"].get(r)) for a in A) for r in RULES},
                joint_range=dict(inside=sum(not a["rules"].get("range") for a in A), of=n, max_excess_deg=ex),
                strikes=sum(bool(a["strikes"]) for a in A), self=sum(bool(a["self"]) for a in A),
                tip=dict(touching=len(tips), median=tips[len(tips) // 2] if tips else 0.0, max=tips[-1] if tips else 0.0),
                ball_sustained_max_N=max([a["ball_sustained_N"] for a in A] + [0.0]),
                ball_peak_max_N=max([a["ball_peak_N"] for a in A] + [0.0]),
                missed=sum(a["missed"] for a in A), ticks=sum(a["ticks"] for a in A),
                overruns=sum(a["overruns"] for a in A),
                invalid_episodes=sum(not r.get("valid") for r in results), episodes=len(results),
                run_scores=[r["dyn"]["run_score"] for r in results if r.get("valid")])
