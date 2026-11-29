"""THE delivered-load read-back of the kit (overseer 13:19Z / 13:44Z Nov 29; APPLIED-LOAD CHECK (b)): what force and
torque a body in a probe stage actually RECEIVED, per physics step, measured from the physics, never a command.

Why: SET probes printed COMMANDS as applied loads (a room-anchored turn drive against a held lock "applied" its 3 N m
cap and delivered ~0.1 N m; a PhysxForceAPI attribute was read back as "applied"). One shared read-back, from the
momentum balance of the body after every physics step (stage frame = the probe's world, SI units):

    F_ext   = m (v_k - v_{k-1}) / h  -  sum_c J_c / h  -  m g  [-  F_joint]
    tau_ext = (I_k w_k - I_{k-1} w_{k-1}) / h  -  sum_c (x_c - c) x J_c / h  [-  tau_joint]      (about the COM)

- v, w: the solver's WRITTEN-BACK centre-of-mass linear and angular velocity after the step (omni.physics.tensors
  rigid-body / articulation view, read after fetch_results; GPU or CPU solver alike); I = R I_com R^T, world axes;
  h = the scene's physics step (timeStepsPerSecond; any rate).
- J_c: every contact impulse on the body in that step from PhysX's FULL contact report (omni.physx
  get_full_contact_report: normal points AND friction anchors, no threshold; the lab's wrist F/T path, physical-ai-lab
  cd693aa robots/lab_autonomy/wrist_sense.py contact_sums: an impulse acts on actor0 as +J, on actor1 as -J). The
  friction anchors are filled only for the FIRST full report read of a step: ``IsaacDelivered.step`` must be the first
  contact-report read after each step (it counts a miss when the anchors are absent: ``anchor_misses``).
- F_joint / tau_joint: an ARTICULATION link's incoming joint force (get_link_incoming_joint_force, child joint frame,
  moved to the COM, world axes). A maximal joint (a D6 / revolute to the room or to another body) has no force read in
  omni.physx (Isaac Sim 6.2: no joint / constraint force call), so its load stays IN F_ext: that is how a room-anchored
  drive's delivered torque is measured (name the driven component as the stated load).
- What is left is the DELIVERED load: PhysxForceAPI forces / torques, maximal-joint drives and reactions, damping, and
  the robot hand's contacts when the probe names the hand's bodies (``hand``): those contacts are not subtracted, they are
  summed apart (``hand_force``) and the phase says "hand force included".
- Drive-side reading (an articulation DOF that applies the load): PhysX's projected joint force of the DOF
  (get_dof_projected_joint_forces) per step, never the drive's target or cap.
- A body PhysX has put to SLEEP is not simulated and reports no contact: its steps are counted (``asleep_steps``), not
  read (read, it would show a phantom +m g). A stated load whose sustained window is all asleep has no reading: a fault.
  A probe that reads a resting body under load may author physxRigidBody:sleepThreshold 0 on it (its own stage).

Per phase (``phase(name, stated=...)``): every body's sustained value = the per-component MEDIAN over the phase's steps
after the settle window (SETTLE_S, 20 ms), the peak (largest magnitude, signed), and for every stated component of at
least MIN_FORCE_N (1 N) / MIN_TORQUE_NM (0.05 N m) ``delivered_ratio`` = sustained / stated (signed: a load the wrong
way is negative). ``delivered_fault`` = some ratio < RATIO_MIN (0.90): an apparatus fault (the row is void, never a
pass); ``delivered_over`` = some ratio > RATIO_OVER (1.10): relabel the row with its delivered load.

MEASUREMENT ONLY: nothing here applies, limits, clamps or stops anything; it reads velocities, masses and the contact
report. The core (contact sums, step wrench, phases) is stdlib-only, so it is unit-tested anywhere
(tasks/kit/tests/test_delivered.py); ``IsaacDelivered`` is the Isaac adapter for a probe that steps PhysX itself (the
tasks/kit/*_phys.py style). How a probe turns it on, and the rows' ``delivered`` block: tasks/kit/insertion-authoring.md
"The delivered-load read-back". Box validation: tasks/kit/delivered_phys.py.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

try:
    from tasks.kit.contact_tally import pair_tally
except ImportError:   # loaded by file (the lab server's entry: kit_delivered): the tally beside it
    import importlib.util as _ilu
    import os as _os

    _sp = _ilu.spec_from_file_location("kit_contact_tally", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                                                        "contact_tally.py"))
    _m = _ilu.module_from_spec(_sp)
    _sp.loader.exec_module(_m)
    pair_tally = _m.pair_tally

SETTLE_S = 0.020
RATIO_MIN = 0.90
RATIO_OVER = 1.10
MIN_FORCE_N = 1.0
MIN_TORQUE_NM = 0.05
G = (0.0, 0.0, -9.81)
AXES = "xyz"
HAND_NOTE = "hand force included"
# the self-check's known-load balance tolerance (written Nov 29 16:45Z, before any row was judged by it)
BAL_REL = 0.02
BAL_FORCE_N = 0.05
BAL_TORQUE_NM = 0.01
DAMP_STIFF = 0.1   # a damping-only maximal-joint drive with c h / m (or I) above this shares a still body's load


# ------------------------------------------------------------------------------------------------- small 3-vector math
def _v(x) -> tuple:
    return (float(x[0]), float(x[1]), float(x[2]))


def _add(a, b) -> tuple:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b) -> tuple:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a, s: float) -> tuple:
    return (a[0] * s, a[1] * s, a[2] * s)


def _cross(a, b) -> tuple:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _mv(M, x) -> tuple:
    return tuple(M[i][0] * x[0] + M[i][1] * x[1] + M[i][2] * x[2] for i in range(3))


def _mm(A, B) -> tuple:
    return tuple(tuple(sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _T(A) -> tuple:
    return tuple(tuple(A[j][i] for j in range(3)) for i in range(3))


def _norm(a) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def quat_xyzw_to_R(q) -> tuple:
    """Rotation matrix of a quaternion (x, y, z, w): the tensor API's order."""
    x, y, z, w = (float(v) for v in q)
    n = w * w + x * x + y * y + z * z
    s = 2.0 / n if n > 0 else 0.0
    return ((1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w)),
            (s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w)),
            (s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y)))


def world_inertia(R_body, R_com, I_com) -> tuple:
    """I about the COM in world axes: Rc I_com Rc^T with Rc = R_body R_com (I_com in the body's mass frame)."""
    Rc = _mm(R_body, R_com)
    return _mm(_mm(Rc, I_com), _T(Rc))


# ------------------------------------------------------------------------------------------------- the contact report
def contact_sums(headers, data, anchors, owner: dict, h: float, hand=None) -> dict:
    """One step's FULL contact report -> {body key: {"f": sum J / h, "t0": sum x x J / h (about the world origin),
    "n": pairs, "fh": .., "t0h": .., "nh": .., "pts", "anc", "anchorless", "dup", "miss"}} for every body in ``owner``
    (report actor -> body key). The tally is tasks/kit/contact_tally.pair_tally (THE one tally, shared with the lab's
    wrist F/T): every point and anchor counted once; impulses act on actor0 as +J and on actor1 as -J (PhysX: the normal
    points from shape 1 to shape 0). Normal points and friction anchors both count; no threshold. A pair whose two
    actors are the same body is internal (skipped). ``hand(actor)`` -> True for the robot hand's bodies: a body's
    contacts with the hand go to fh / t0h (the hand's push, NOT subtracted from the delivered load). ``out["_miss"]``:
    headers on a recorded body whose friction anchors were absent (not the step's first full read); ``out["_dup"]``:
    points / anchors the report listed more than once (counted once)."""
    out: dict[Any, Any] = {"_miss": 0, "_dup": 0}
    inv_h = 1.0 / float(h)

    def mine(hd) -> bool:
        k0, k1 = owner.get(hd.actor0), owner.get(hd.actor1)
        return not ((k0 is None and k1 is None) or k0 == k1)

    for hd, J, xJ, info in pair_tally(headers, data, anchors, want=mine):
        a0, a1 = hd.actor0, hd.actor1
        k0, k1 = owner.get(a0), owner.get(a1)
        f = _mul(J, inv_h)
        t = _mul(xJ, inv_h)
        out["_dup"] += info["dup"]
        for key, other, sg in ((k0, a1, 1.0), (k1, a0, -1.0)):
            if key is None:
                continue
            acc = out.setdefault(key, {"f": (0.0, 0.0, 0.0), "t0": (0.0, 0.0, 0.0), "n": 0,
                                       "fh": (0.0, 0.0, 0.0), "t0h": (0.0, 0.0, 0.0), "nh": 0, "miss": 0,
                                       "pts": 0, "anc": 0, "anchorless": 0, "dup": 0})
            acc["pts"] += info["pts"]
            acc["anc"] += info["anc"]
            acc["dup"] += info["dup"]
            if info["anchorless"]:   # loaded normal points, no friction anchor: the friction of this pair is not in the read
                acc["anchorless"] += 1
            hk = hand is not None and hand(other)
            fk, tk, nk = ("fh", "t0h", "nh") if hk else ("f", "t0", "n")
            acc[fk] = _add(acc[fk], _mul(f, sg))
            acc[tk] = _add(acc[tk], _mul(t, sg))
            if not hk or _norm(f) > 0.0:   # the hand counts as on the body only when it pushes (an impulse)
                acc[nk] += 1
            if info["miss"]:
                acc["miss"] += 1
                out["_miss"] += 1
    return out


def step_wrench(m: float, v0, v1, L0, L1, h: float, g, f_contact, t_contact, f_joint=None, t_joint=None) -> tuple:
    """(F_ext, tau_ext) of one step: F = m (v1 - v0) / h - f_contact - m g - f_joint; tau = (L1 - L0) / h - t_contact -
    t_joint, with L = I_world w (the angular momentum about the COM, world axes) and every term world frame, torques
    about the COM."""
    F = _sub(_sub(_mul(_sub(v1, v0), m / h), f_contact), _mul(g, m))
    tau = _sub(_mul(_sub(L1, L0), 1.0 / h), t_contact)
    if f_joint is not None:
        F = _sub(F, f_joint)
    if t_joint is not None:
        tau = _sub(tau, t_joint)
    return F, tau


def _asleep(p, s, c: dict, joints, b) -> bool:
    """A free (non-articulated) body PhysX has put to sleep: no contact pair this step and its velocities exactly zero
    after it (an awake body under gravity changes velocity every step unless a contact or joint holds it). The step it
    falls asleep on (its last velocity zeroed, its contacts gone) is one of them, not a phantom m g."""
    if c.get("n") or c.get("nh") or (joints and b in joints):
        return False
    z = (0.0, 0.0, 0.0)
    return s.v == z and s.w == z


def _joint_moment(row: dict) -> tuple:
    """The moment about the COM of a single maximal joint's force (the force balance's remainder: delivered - hand -
    known applied) acting through its anchor ``rj``; zero without one."""
    rj = row.get("rj")
    if rj is None:
        return (0.0, 0.0, 0.0)
    return _cross(rj, _sub(_sub(row["F"], row["Fh"]), row["Fa"]))


class BodyState:
    """One body after a step: mass, world COM, world inertia about the COM, COM linear and angular velocity (world)."""

    __slots__ = ("m", "com", "I", "v", "w")

    def __init__(self, m, com, I, v, w):
        self.m, self.com, self.I, self.v, self.w = float(m), _v(com), tuple(_v(r) for r in I), _v(v), _v(w)

    @property
    def L(self) -> tuple:
        return _mv(self.I, self.w)


# ------------------------------------------------------------------------------------------------- per-step recorder
def _median(xs: list) -> float | None:
    xs = sorted(x for x in xs if x is not None and math.isfinite(x))
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def _peak(xs: list) -> float | None:
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return max(xs, key=abs) if xs else None


def _r(x, nd=4):
    return None if x is None else round(float(x), nd)


class Recorder:
    """The per-step delivered load of named bodies (and drive readings), and its per-phase summaries. Fed one step at a
    time (``add``) by an adapter (``IsaacDelivered``) or by a test with synthetic series. Measurement only."""

    def __init__(self, bodies: Iterable[str], h: float, g=G, settle_s: float = SETTLE_S, keep_series: bool = False):
        self.bodies = list(bodies)
        self.h = float(h)
        self.g = _v(g)
        self.settle_s = float(settle_s)
        self.keep_series = keep_series
        self.prev: dict[str, BodyState] = {}
        self.k = 0
        self.t = 0.0
        self.phases: list[dict] = []
        self.anchor_misses = 0
        self.series: list[dict] = []
        self.phase("start")

    # phases -------------------------------------------------------------------------------------------------------
    def phase(self, name: str, stated: dict | None = None, note: str | None = None) -> None:
        """A new phase from the next step on. ``stated`` = {body: {"force": [fx, fy, fz] N, "torque": [tx, ty, tz] N m}}
        (world frame): the load the probe SAYS it applies; drive names too ({drive: {"force": x}})."""
        self.phases.append({"name": str(name), "t0": self.t, "k0": self.k, "stated": stated or {}, "remark": note,
                            "rows": {b: [] for b in self.bodies}, "drives": {}, "asleep": {}, "saturated": 0,
                            "misses": 0})

    # steps --------------------------------------------------------------------------------------------------------
    def add(self, states: dict, csum: dict, joints: dict | None = None, drives: dict | None = None,
            t: float | None = None, asleep: set | None = None, applied: dict | None = None,
            known: dict | None = None, saturated: str | None = None) -> dict:
        """One physics step: ``states`` {body: BodyState after the step}, ``csum`` = contact_sums of that step,
        ``joints`` {body: (F_joint, tau_joint about its COM, world)} for articulation links, ``drives`` {name: reported
        drive force or torque (scalar)}, ``asleep`` the bodies PhysX has put to sleep (None: judged here, ``_asleep``).
        Self-check inputs: ``applied`` {body: (F, tau)} the KNOWN applied load of the step (PhysxForceAPI read from the
        stage, world, about the COM); ``known`` {body: (force mask, torque mask)}: the world components on which no
        unread load can act (no maximal joint can carry them), i.e. where delivered must equal ``applied``;
        ``saturated``: why this step's contact report may be truncated (a scene buffer limit reached), else None.
        The first step of a body only primes its previous state; a sleeping body's step is counted, not read. Returns
        this step's {body: {"F", "tau", ...}}."""
        self.k += 1
        self.t = self.t + self.h if t is None else float(t)
        self.anchor_misses += int(csum.get("_miss", 0) or 0)
        ph = self.phases[-1]
        ph["misses"] += int(csum.get("_miss", 0) or 0)
        if saturated:
            ph["saturated"] += 1
            ph["saturated_why"] = saturated
        out = {}
        for b in self.bodies:
            s = states.get(b)
            if s is None:
                continue
            p = self.prev.get(b)
            self.prev[b] = s
            if p is None:
                continue
            c = csum.get(b) or {}
            if (asleep is not None and b in asleep) or (asleep is None and _asleep(p, s, c, joints, b)):
                ph["asleep"][b] = ph["asleep"].get(b, 0) + 1   # PhysX put it to sleep: nothing acts, nothing to read
                continue
            fc = c.get("f", (0.0, 0.0, 0.0))
            # contact moments about the COM at the START of the step (the contact points are found there)
            tc = _sub(c.get("t0", (0.0, 0.0, 0.0)), _cross(p.com, fc))
            fh = c.get("fh", (0.0, 0.0, 0.0))
            th = _sub(c.get("t0h", (0.0, 0.0, 0.0)), _cross(p.com, fh))
            fj = tj = None
            if joints and b in joints:
                fj, tj = (_v(x) for x in joints[b])
            F, tau = step_wrench(s.m, p.v, s.v, p.L, s.L, self.h, self.g, fc, tc, fj, tj)
            row = {"t": self.t, "F": F, "tau": tau, "Fc": fc, "Fh": fh, "tauh": th, "nh": int(c.get("nh", 0)),
                   "n": int(c.get("n", 0)), "Fj": fj, "miss": int(c.get("miss", 0) or 0),
                   "anchorless": int(c.get("anchorless", 0) or 0), "pts": int(c.get("pts", 0) or 0),
                   "anc": int(c.get("anc", 0) or 0)}
            if applied is not None and known is not None and b in known and known[b] is not None:
                fa, ta = applied.get(b) or ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
                row["Fa"], row["Ta"] = _v(fa), _v(ta)
                row["km"] = (tuple(bool(x) for x in known[b][0]), tuple(bool(x) for x in known[b][1]))
                if len(known[b]) > 2 and known[b][2] is not None:
                    row["rj"] = _v(known[b][2])
                if len(known[b]) > 3 and known[b][3]:
                    row["jn"] = tuple(known[b][3])
            ph["rows"][b].append(row)
            out[b] = row
            if self.keep_series:
                self.series.append({"t": round(self.t, 6), "body": b, "F": [round(x, 5) for x in F],
                                    "tau": [round(x, 6) for x in tau], "Fc": [round(x, 5) for x in fc]})
        for name, val in (drives or {}).items():
            ph["drives"].setdefault(name, []).append((self.t, float(val)))
        return out

    # summaries ----------------------------------------------------------------------------------------------------
    def _body_summary(self, ph: dict, b: str) -> dict:
        rows = ph["rows"].get(b) or []
        t_cut = ph["t0"] + self.settle_s
        sus = [r for r in rows if r["t"] > t_cut + 1e-12]
        out: dict[str, Any] = {"steps": len(rows), "sustained_steps": len(sus)}
        if ph["asleep"].get(b):
            out["asleep_steps"] = ph["asleep"][b]   # steps PhysX had it asleep (not read: nothing acted on it)
        for key, unit in (("F", "force"), ("tau", "torque"), ("Fc", "contact_force"), ("Fh", "hand_force"),
                          ("tauh", "hand_torque")):
            med = [_median([r[key][i] for r in sus]) for i in range(3)] if sus else [None] * 3
            pk = [_peak([r[key][i] for r in rows]) for i in range(3)] if rows else [None] * 3
            out[unit] = {"sustained": [_r(x) for x in med], "peak": [_r(x) for x in pk]}
        js = [r["Fj"] for r in rows if r["Fj"] is not None]
        if js:
            out["joint_force"] = {"sustained": [_r(_median([j[i] for j in js])) for i in range(3)]}
        hand_steps = sum(1 for r in rows if r["nh"])
        out["hand_contact_steps"] = hand_steps
        if hand_steps:
            out["remark"] = HAND_NOTE
        jn = sorted({x for r in rows for x in r.get("jn", ())})
        if jn:
            out["joint_notes"] = jn
        reasons = self._self_check(ph, rows, sus, out)
        st = (ph["stated"] or {}).get(b) or {}
        ratios, fault, over = {}, [], []
        for unit, lo in (("force", MIN_FORCE_N), ("torque", MIN_TORQUE_NM)):
            sv = st.get(unit)
            if sv is None:
                continue
            sv = _v(sv)
            for i in range(3):
                if abs(sv[i]) < lo:
                    continue
                d = out[unit]["sustained"][i]
                name = f"{unit}_{AXES[i]}"
                r = None if d is None else d / sv[i]
                ratios[name] = _r(r)
                if r is None or r < RATIO_MIN:
                    fault.append(name)
                elif r > RATIO_OVER:
                    over.append(name)
        if reasons:   # UNRELIABLE outranks fault: no ratio, no fault, no relabel from a read that failed its own check
            out["delivered_unreliable"] = True
            out["unreliable_reasons"] = reasons
        if st:
            out["stated"] = {k: [_r(x) for x in _v(v)] for k, v in st.items() if k in ("force", "torque")}
            if reasons:
                out["delivered_ratio"] = None
                out["ratio_unreliable"] = ratios   # for diagnosis only: NOT a measurement
                out["delivered_fault"] = False
                out["delivered_over"] = False
                return out
            out["delivered_ratio"] = ratios
            out["delivered_fault"] = bool(fault)
            out["delivered_over"] = bool(over)
            if fault:
                out["fault_components"] = fault
            if over:
                out["over_components"] = over
        return out

    def _self_check(self, ph: dict, rows: list, sus: list, out: dict) -> list:
        """The read's own consistency over one phase (overseer ruling, Nov 29: a read that cannot be trusted on a
        contact-rich, jointed case must SAY so, never return a confident low number). Each failed check is a reason:
        (1) the contact report was truncated (a scene contact buffer limit reached on some step);
        (2) friction anchors absent (not the step's first full report read: ``anchor_misses``);
        (3) loaded contact headers without any friction anchor (that pair's friction is not in the read);
        (4) the KNOWN-LOAD BALANCE: on every world component no unread load can act on (no maximal joint can carry it:
            ``known``), delivered minus the hand's contacts must equal the known applied load (PhysxForceAPI read from
            the stage) within max(BAL_REL x |applied|, BAL_FORCE_N / BAL_TORQUE_NM) as a sustained median.
        A read that fails (4) is missing a load or a contact it cannot see, so its delivered value is not a measurement.
        Records ``self_check`` in ``out``; returns the reasons (empty = reliable)."""
        reasons, chk = [], {}
        if ph.get("saturated"):
            reasons.append(f"contact report truncated on {ph['saturated']} steps ({ph.get('saturated_why')})")
        miss = sum(r.get("miss", 0) for r in rows)
        chk["anchor_misses"] = miss
        if miss:
            reasons.append(f"friction anchors absent on {miss} contact headers (not the step's first full report read)")
        al = sum(r.get("anchorless", 0) for r in rows)
        chk["anchorless_headers"] = al
        if al:
            reasons.append(f"{al} loaded contact headers carried no friction anchor (their friction is not in the read)")
        if sus:
            chk["points"] = _median([r.get("pts", 0) for r in sus])
            chk["anchors"] = _median([r.get("anc", 0) for r in sus])
        rk = [r for r in sus if "km" in r]
        bal = {}
        if rk and len(rk) * 2 >= len(sus):
            for unit, key, hkey, akey, floor, mi in (("force", "F", "Fh", "Fa", BAL_FORCE_N, 0),
                                                     ("torque", "tau", "tauh", "Ta", BAL_TORQUE_NM, 1)):
                for i in range(3):
                    ks = [r for r in rk if r["km"][mi][i]]
                    if not ks or len(ks) * 2 < len(sus):
                        continue   # an unread load may act on this component over most of the window: no check
                    res = _median([r[key][i] - r[hkey][i] - r[akey][i] - (_joint_moment(r)[i] if mi else 0.0)
                                   for r in ks])
                    ap = _median([r[akey][i] for r in ks])
                    tol = max(BAL_REL * abs(ap), floor)
                    name = f"{unit}_{AXES[i]}"
                    bal[name] = {"applied": _r(ap), "residual": _r(res), "tol": _r(tol)}
                    if abs(res) > tol:
                        reasons.append(f"momentum balance does not close on {name}: delivered - known applied = "
                                       f"{res:+.4f} (applied {ap:+.4f}, tol {tol:.4f}): an unread load acts (a joint "
                                       "carrying what its drives and limits allow it not to, or a contact missing from "
                                       "the report)")
            chk["balance"] = bal or "no component free of unread loads"
        else:
            chk["balance"] = "n/a (no known-load mask: rigid bodies only)"
        out["self_check"] = chk
        return reasons

    def _drive_summary(self, ph: dict, name: str) -> dict:
        xs = ph["drives"].get(name) or []
        t_cut = ph["t0"] + self.settle_s
        sus = [v for t, v in xs if t > t_cut + 1e-12]
        out = {"steps": len(xs), "sustained": _r(_median(sus)), "peak": _r(_peak([v for _, v in xs]))}
        st = ((ph["stated"] or {}).get(name) or {}).get("force")
        if st is not None and abs(float(st)) >= MIN_TORQUE_NM and out["sustained"] is not None:
            r = out["sustained"] / float(st)
            out.update(stated=float(st), delivered_ratio=_r(r), delivered_fault=r < RATIO_MIN,
                       delivered_over=r > RATIO_OVER)
        return out

    def summary(self) -> list[dict]:
        res = []
        for i, ph in enumerate(self.phases):
            t1 = self.phases[i + 1]["t0"] if i + 1 < len(self.phases) else self.t
            if not any(ph["rows"][b] or ph["asleep"].get(b) for b in self.bodies) and not ph["drives"]:
                continue
            p = {"phase": ph["name"], "t0": _r(ph["t0"], 6), "t1": _r(t1, 6), "settle_s": self.settle_s,
                 "bodies": {b: self._body_summary(ph, b) for b in self.bodies if ph["rows"][b] or ph["asleep"].get(b)}}
            if ph["remark"]:
                p["remark"] = ph["remark"]
            if ph["drives"]:
                p["drives"] = {n: self._drive_summary(ph, n) for n in ph["drives"]}
            notes = sorted({x.get("remark") for x in p["bodies"].values() if x.get("remark")})
            if notes:
                p["hand"] = HAND_NOTE
            p["delivered_fault"] = any(x.get("delivered_fault") for x in [*p["bodies"].values(), *p.get("drives", {}).values()])
            p["delivered_unreliable"] = any(x.get("delivered_unreliable") for x in p["bodies"].values())
            if p["delivered_unreliable"]:
                p["unreliable_reasons"] = sorted({f"{b}: {r}" for b, x in p["bodies"].items()
                                                  for r in x.get("unreliable_reasons", [])})
            res.append(p)
        return res

    def block(self, extra: dict | None = None) -> dict:
        """The probe row's ``delivered`` block (rows.jsonl): how it was read, and every phase's summary."""
        b = {"method": "momentum balance: m dv/dt - full-report contact impulses/h - m g [- articulation incoming joint "
                       "force]; solver write-back velocities after each step (tasks/kit/delivered.py)",
             "frame": "stage (world) axes; torques about each body's COM", "h_s": self.h,
             "rate_hz": _r(1.0 / self.h, 3), "settle_s": self.settle_s, "ratio_min": RATIO_MIN,
             "ratio_over": RATIO_OVER, "min_force_N": MIN_FORCE_N, "min_torque_Nm": MIN_TORQUE_NM,
             "steps": self.k, "anchor_misses": self.anchor_misses, "phases": self.summary(),
             "self_check": {"balance_rel": BAL_REL, "balance_force_N": BAL_FORCE_N, "balance_torque_Nm": BAL_TORQUE_NM}}
        b["delivered_fault"] = any(p["delivered_fault"] for p in b["phases"])
        b["delivered_unreliable"] = any(p.get("delivered_unreliable") for p in b["phases"])
        if extra:
            b.update(extra)
        return b


# ------------------------------------------------------------------------------------------------- the Isaac adapter
def _np(x):
    import numpy as np   # noqa: PLC0415 - the box env's numpy (the core above is stdlib only)

    if hasattr(x, "numpy"):
        x = x.numpy()
    elif hasattr(x, "cpu"):
        x = x.cpu().numpy()
    return np.asarray(x, dtype=np.float64)


def scene_rate(stage) -> tuple[float, tuple]:
    """(physics step h in s, gravity vector) of the stage's PhysicsScene (USD: -inf / unset magnitude = 9.81)."""
    from pxr import UsdPhysics   # noqa: PLC0415

    sc = next((q for q in stage.Traverse() if q.IsA(UsdPhysics.Scene)), None)
    hz, gd, gm = 60.0, (0.0, 0.0, -1.0), 9.81
    if sc is not None:
        a = sc.GetAttribute("physxScene:timeStepsPerSecond")
        if a and a.Get():
            hz = float(a.Get())
        s = UsdPhysics.Scene(sc)
        gd = tuple(s.GetGravityDirectionAttr().Get() or gd)
        m = s.GetGravityMagnitudeAttr().Get()
        gm = 9.81 if m is None or not math.isfinite(m) or m < 0 else float(m)
    return 1.0 / hz, _mul(_v(gd), gm)


class IsaacDelivered:
    """The recorder in a probe that steps PhysX itself (simulate / fetch_results; tasks/kit/*_phys.py style).

        dl = IsaacDelivered(stage, ["/World/part"], hand=("/World/Bench/left_arm",), drives={"turn": ("/World/rig", 0)})
        dl.prepare()                                  # before attach_stage: the contact report on the bodies
        simi.attach_stage(stage_id)                   # the views attach at the first step() (articulations are in
        dl.phase("press", stated={"/World/part": {"force": [0, 0, -20]}})   # the scene only after a step)
        for k in range(n): simi.simulate(h, k * h); simi.fetch_results(); dl.step()   # the step's FIRST report read
        row["delivered"] = dl.block()

    ``bodies``: rigid-body prim paths (a body that is an articulation link is read through its articulation view and its
    incoming joint force is removed). ``hand``: path prefixes of the robot hand's bodies (their contacts are the hand's
    push: "hand force included"). ``drives``: {name: (articulation root path, dof index)} read as PhysX's projected joint
    force. Reporting schema only (PhysxContactReportAPI threshold 0, /physics/disableContactProcessing False): the
    physics is unchanged."""

    def __init__(self, stage, bodies: Iterable[str], hand: Iterable[str] = (), drives: dict | None = None,
                 settle_s: float = SETTLE_S, frontend: str = "numpy", keep_series: bool = False):
        self.stage = stage
        self.bodies = [str(b) for b in bodies]
        self.hand = tuple(str(x).rstrip("/") for x in hand)
        self.drives = dict(drives or {})
        self.frontend = frontend
        self.h, self.g = scene_rate(stage)
        self.rec = Recorder(self.bodies, self.h, self.g, settle_s, keep_series)
        self.info: dict[str, Any] = {"bodies": self.bodies, "hand": list(self.hand), "frontend": frontend,
                                     "rate_hz": round(1.0 / self.h, 3)}
        self._hand_cache: dict = {}
        self.errors = 0
        self.sv = None
        self.fapi, self.mj, self.limits = {}, {}, {}
        import os   # noqa: PLC0415

        self.diag = {} if os.environ.get("DELIVERED_DIAG") else None

    # before play -------------------------------------------------------------------------------------------------
    def prepare(self) -> dict:
        from pxr import PhysxSchema   # noqa: PLC0415

        added = 0
        for b in self.bodies:
            p = self.stage.GetPrimAtPath(b)
            if not p or not p.IsValid():
                raise KeyError(f"delivered: no prim {b}")
            if not p.HasAPI(PhysxSchema.PhysxContactReportAPI):
                PhysxSchema.PhysxContactReportAPI.Apply(p).CreateThresholdAttr().Set(0.0)
                added += 1
        import carb   # noqa: PLC0415

        s = carb.settings.get_settings()
        self.info["disableContactProcessing_was"] = s.get("/physics/disableContactProcessing")
        s.set_bool("/physics/disableContactProcessing", False)
        self.info["report_api_added"] = added
        return self.info

    # after attach --------------------------------------------------------------------------------------------------
    def attach(self, stage_id: int | None = None) -> None:
        import omni.physics.tensors as T   # noqa: PLC0415
        import omni.usd   # noqa: PLC0415
        from pxr import PhysicsSchemaTools, UsdPhysics   # noqa: PLC0415

        sid = omni.usd.get_context().get_stage_id() if stage_id is None else stage_id
        self.sv = T.create_simulation_view(self.frontend, stage_id=sid)
        self.sv.set_subspace_roots("/")
        self.owner = {PhysicsSchemaTools.sdfPathToInt(b): b for b in self.bodies}
        self._to_path = PhysicsSchemaTools.intToSdfPath
        self.rigid, self.links = [], {}
        for b in self.bodies:
            root = self._articulation_root(b, UsdPhysics)
            if root is None:
                self.rigid.append(b)
            else:
                self.links.setdefault(root, []).append(b)
        self.rv = self.sv.create_rigid_body_view(self.rigid) if self.rigid else None
        if self.rv is not None:
            n = len(self.rigid)
            self.r_m = _np(self.rv.get_masses()).reshape(n)
            coms = _np(self.rv.get_coms()).reshape(n, 7)
            self.r_com = coms[:, :3]
            self.r_Rcom = [quat_xyzw_to_R(q) for q in coms[:, 3:7]]
            self.r_I = _np(self.rv.get_inertias()).reshape(n, 3, 3)
        self.av = {}
        for root, bs in self.links.items():
            v = self.sv.create_articulation_view(root)
            if getattr(v, "_backend", True) is None:
                raise RuntimeError(f"delivered: no articulation at {root} (attach after the first physics step)")
            names = list(v.shared_metatype.link_names)
            idx = [names.index(b.split("/")[-1]) for b in bs]
            L = len(names)
            coms = _np(v.get_coms()).reshape(-1, L, 7)[0]
            self.av[root] = {"view": v, "bodies": bs, "idx": idx, "L": L, "m": _np(v.get_masses()).reshape(-1, L)[0],
                             "com": coms[:, :3], "Rcom": [quat_xyzw_to_R(q) for q in coms[:, 3:7]],
                             "I": _np(v.get_inertias()).reshape(-1, L, 3, 3)[0],
                             "jframe": {b: self._child_joint_frame(b, UsdPhysics) for b in bs}}
        self.dv = {}
        for name, (root, dof) in self.drives.items():
            self.dv[name] = (self.sv.create_articulation_view(root), int(dof))
        self.info["rigid"] = list(self.rigid)
        self.info["articulated"] = {r: a["bodies"] for r, a in self.av.items()}
        self.info["drives"] = {n: [r, int(d)] for n, (r, d) in self.drives.items()}
        self._prepare_self_check(UsdPhysics)

    # the self-check's inputs ------------------------------------------------------------------------------------
    def _prepare_self_check(self, UsdPhysics) -> None:
        """Per rigid body: its PhysxForceAPI attributes (the KNOWN applied load) and the maximal joints on it (what
        they can carry is judged per step, ``_known``); the scene's GPU contact buffer limits (truncation)."""
        st = self.stage
        self.fapi, self.mj = {}, {b: [] for b in self.rigid}
        for b in self.rigid:
            p = st.GetPrimAtPath(b)
            if "PhysxForceAPI" in [str(x) for x in p.GetAppliedSchemas()]:
                self.fapi[b] = {k: p.GetAttribute(f"physxForce:{k}") for k in
                                ("force", "torque", "mode", "worldFrameEnabled", "forceEnabled")}
        for q in st.Traverse():
            if not q.IsA(UsdPhysics.Joint):
                continue
            j = UsdPhysics.Joint(q)
            t0 = [str(x) for x in j.GetBody0Rel().GetTargets()]
            t1 = [str(x) for x in j.GetBody1Rel().GetTargets()]
            for side, tg in ((1, t1), (0, t0)):
                if tg and tg[0] in self.mj:
                    lp = (j.GetLocalPos1Attr() if side else j.GetLocalPos0Attr()).Get() or (0.0, 0.0, 0.0)
                    lr = (j.GetLocalRot1Attr() if side else j.GetLocalRot0Attr()).Get()
                    qr = (0.0, 0.0, 0.0, 1.0) if lr is None else (lr.GetImaginary()[0], lr.GetImaginary()[1],
                                                                    lr.GetImaginary()[2], lr.GetReal())
                    attrs = {a.GetName(): a for a in q.GetAttributes()
                             if a.GetName().startswith(("drive:", "limit:")) or a.GetName() == "physics:jointEnabled"}
                    self.mj[tg[0]].append({"path": str(q.GetPath()), "d6": q.GetTypeName() == "PhysicsJoint",
                                           "pos": _v(lp), "R": quat_xyzw_to_R(qr), "attrs": attrs})
        sc = next((q for q in st.Traverse() if q.IsA(UsdPhysics.Scene)), None)
        lim = {}
        if sc is not None:
            gpu = sc.GetAttribute("physxScene:enableGPUDynamics")
            if gpu and gpu.Get():
                for k, n in (("points", "physxScene:gpuMaxRigidContactCount"), ("pairs", "physxScene:gpuMaxRigidPatchCount")):
                    a = sc.GetAttribute(n)
                    if a and a.Get():
                        lim[k] = int(a.Get())
        self.limits = lim
        self.info["self_check"] = {"force_api": sorted(self.fapi), "limits": lim,
                                   "maximal_joints": {b: [j["path"] for j in js] for b, js in self.mj.items() if js}}

    def _applied(self, b: str, s: "BodyState", R) -> tuple:
        """The PhysxForceAPI load on ``b`` this step (world, at the COM): 'force' mode as authored, 'acceleration' mode
        x m (force) / x I (torque); body-frame values rotated to the world; forceEnabled false = none."""
        a = self.fapi.get(b)
        z = (0.0, 0.0, 0.0)
        if a is None:
            return z, z
        g = {k: (v.Get() if v else None) for k, v in a.items()}
        if g["forceEnabled"] is False:
            return z, z
        F, T = _v(g["force"] or z), _v(g["torque"] or z)
        if not g["worldFrameEnabled"]:
            F, T = _mv(R, F), _mv(R, T)
        if str(g["mode"] or "acceleration") == "acceleration":
            F, T = _mul(F, s.m), _mv(s.I, T)
        return F, T

    def _known(self, b: str, s: "BodyState", R, x0) -> tuple | None:
        """(force mask, torque mask[, r]): the world components no maximal joint on ``b`` can load this step. A
        disabled joint carries nothing. A D6 (generic joint): a locked / limited DOF, or a drive with stiffness, carries
        along / about its axis; a damping-only drive counts only above 1/10 of the balance floor at the body's speed. A
        force DOF acts through the joint's anchor: with ONE anchor (r from the COM) its force is the force balance's
        remainder and its moment r x F is accounted for in the torque balance, so only rotational DOFs mask torque
        components; with several anchors a force DOF masks the torque components its line of action reaches. Any other
        joint type may load everything."""
        Fc, Tc, anchors, notes = [], [], [], set()
        for j in self.mj.get(b, ()):
            A = j["attrs"]
            en = A.get("physics:jointEnabled")
            if en is not None and en.Get() is False:
                continue
            if not j["d6"]:
                return (False, False, False), (False, False, False)
            Rf = _mm(R, j["R"])
            r = _sub(_add(x0, _mv(R, j["pos"])), s.com)
            for k, dof in enumerate(("transX", "transY", "transZ", "rotX", "rotY", "rotZ")):
                ax = (Rf[0][k % 3], Rf[1][k % 3], Rf[2][k % 3])
                lo, hi = A.get(f"limit:{dof}:physics:low"), A.get(f"limit:{dof}:physics:high")
                carries = lo is not None and hi is not None and lo.Get() is not None and hi.Get() is not None
                kst, dmp = A.get(f"drive:{dof}:physics:stiffness"), A.get(f"drive:{dof}:physics:damping")
                kv = float(kst.Get() or 0.0) if kst is not None else 0.0
                dv = float(dmp.Get() or 0.0) if dmp is not None else 0.0
                if kv > 0.0:
                    carries = True
                elif dv > 0.0:
                    # a damping-only drive: in PhysX's TGS solve it acts on the iteration velocities, so when c h / m
                    # (c h / I about its axis) is not small it is a near-rigid velocity lock that shares a still body's
                    # load (the padlock key's D6 twist damping: c h / I ~ 1e2 took 56 % of a 3 N m torque at 720 Hz)
                    if k < 3:
                        stiff = dv * self.h / max(s.m, 1e-12)
                        carries = carries or stiff > DAMP_STIFF or dv * abs(sum(ax[i] * s.v[i] for i in range(3))) > BAL_FORCE_N / 10
                    else:   # USD angular damping is per degree/s
                        ia = sum(ax[i] * _mv(s.I, ax)[i] for i in range(3))
                        stiff = dv * 180.0 / math.pi * self.h / max(ia, 1e-15)
                        carries = carries or stiff > DAMP_STIFF or \
                            dv * 180.0 / math.pi * abs(sum(ax[i] * s.w[i] for i in range(3))) > BAL_TORQUE_NM / 10
                    if stiff > DAMP_STIFF:
                        notes.add(f"{j['path']} {dof}: damping-only drive is solver-stiff on this body (c h / "
                                  f"{'m' if k < 3 else 'I'} = {stiff:.3g}): it can take load while the body is still, and "
                                  "the delivered load includes what it takes")
                if carries:
                    (Fc if k < 3 else Tc).append((ax, r))
                    if k < 3:
                        anchors.append(r)
        fm = tuple(all(abs(ax[i]) < 1e-3 for ax, _ in Fc) for i in range(3))
        one = bool(anchors) and all(_norm(_sub(x, anchors[0])) < 1e-9 for x in anchors)
        if one:   # one joint anchor: its force is the force balance's remainder, its moment r x F is accounted for
            tm = tuple(all(abs(ax[i]) < 1e-3 for ax, _ in Tc) for i in range(3))
            return fm, tm, anchors[0], tuple(sorted(notes))
        tm = tuple(all(abs(ax[i]) < 1e-3 for ax, _ in Tc) and all(abs(_cross(r, ax)[i]) < 1e-5 for ax, r in Fc)
                   for i in range(3))
        return (fm, tm, None, tuple(sorted(notes))) if notes else (fm, tm)

    def _articulation_root(self, path: str, UsdPhysics) -> str | None:
        p = self.stage.GetPrimAtPath(path)
        q = p
        while q and q.IsValid() and str(q.GetPath()) != "/":
            if q.HasAPI(UsdPhysics.ArticulationRootAPI):
                return str(q.GetPath())
            q = q.GetParent()
        return None

    def _child_joint_frame(self, body: str, UsdPhysics):
        """(localPos1, localRot1 as R) of the joint whose body1 is ``body`` (its incoming joint), or None."""
        from pxr import Usd   # noqa: PLC0415

        for p in Usd.PrimRange(self.stage.GetPseudoRoot()):
            if not p.IsA(UsdPhysics.Joint):
                continue
            j = UsdPhysics.Joint(p)
            t1 = [str(x) for x in j.GetBody1Rel().GetTargets()]
            if t1 == [body]:
                pos = j.GetLocalPos1Attr().Get() or (0.0, 0.0, 0.0)
                rot = j.GetLocalRot1Attr().Get()
                q = (0.0, 0.0, 0.0, 1.0) if rot is None else (rot.GetImaginary()[0], rot.GetImaginary()[1],
                                                               rot.GetImaginary()[2], rot.GetReal())
                return _v(pos), quat_xyzw_to_R(q)
        return None

    def _is_hand(self, actor) -> bool:
        if not self.hand:
            return False
        h = self._hand_cache.get(actor)
        if h is None:
            p = str(self._to_path(actor))
            h = self._hand_cache[actor] = any(p == x or p.startswith(x + "/") for x in self.hand)
        return h

    def phase(self, name: str, stated: dict | None = None, note: str | None = None) -> None:
        self.rec.phase(name, stated, note)

    def set_rate(self, h: float) -> None:
        """The physics step when the caller knows it better than the stage's attribute (the lab server: physics_dt)."""
        self.h = float(h)
        self.rec.h = self.h
        self.info["rate_hz"] = round(1.0 / self.h, 3)

    # after every physics step --------------------------------------------------------------------------------------
    def step(self, t: float | None = None, report: tuple | None = None) -> dict:
        """After fetch_results: the step's full contact report (FIRST read; or ``report`` = that read, when the caller
        made it and shares it), the bodies' write-back state."""
        if report is None:
            from omni.physx import get_physx_simulation_interface   # noqa: PLC0415

            report = get_physx_simulation_interface().get_full_contact_report()
        headers, data, anchors = report
        if self.sv is None:   # after the report read: the anchors stay this step's
            self.attach()
        csum = contact_sums(headers, data, anchors, self.owner, self.h, self._is_hand if self.hand else None)
        if self.diag is not None:
            self._diag_pairs(headers, data, anchors)
        states, joints, applied, known = {}, {}, {}, {}
        if self.rv is not None:
            n = len(self.rigid)
            X = _np(self.rv.get_transforms()).reshape(n, 7)
            V = _np(self.rv.get_velocities()).reshape(n, 6)
            for i, b in enumerate(self.rigid):
                R = quat_xyzw_to_R(X[i, 3:7])
                com = _add(_v(X[i, :3]), _mv(R, _v(self.r_com[i])))
                I = world_inertia(R, self.r_Rcom[i], tuple(tuple(r) for r in self.r_I[i].tolist()))
                states[b] = BodyState(self.r_m[i], com, I, V[i, :3], V[i, 3:])
                applied[b] = self._applied(b, states[b], R)
                known[b] = self._known(b, states[b], R, _v(X[i, :3]))
        for root, a in self.av.items():
            v, L = a["view"], a["L"]
            X = _np(v.get_link_transforms()).reshape(-1, L, 7)[0]
            V = _np(v.get_link_velocities()).reshape(-1, L, 6)[0]
            W = _np(v.get_link_incoming_joint_force()).reshape(-1, L, 6)[0]
            for b, i in zip(a["bodies"], a["idx"]):
                R = quat_xyzw_to_R(X[i, 3:7])
                com = _add(_v(X[i, :3]), _mv(R, _v(a["com"][i])))
                I = world_inertia(R, a["Rcom"][i], tuple(tuple(r) for r in a["I"][i].tolist()))
                states[b] = BodyState(a["m"][i], com, I, V[i, :3], V[i, 3:])
                jf = a["jframe"].get(b)
                if jf is not None:   # the incoming joint's wrench: child joint frame, about the joint origin
                    pj, Rj = jf
                    Rw = _mm(R, Rj)
                    Fw = _mv(Rw, _v(W[i, :3]))
                    Tw = _mv(Rw, _v(W[i, 3:]))
                    xj = _add(_v(X[i, :3]), _mv(R, pj))
                    joints[b] = (Fw, _add(Tw, _cross(_sub(xj, com), Fw)))
        drives = {}
        for name, (v, dof) in self.dv.items():
            drives[name] = float(_np(v.get_dof_projected_joint_forces()).reshape(-1)[dof])
        sat = None
        if self.limits.get("points") and len(data) >= self.limits["points"]:
            sat = f"{len(data)} contact points >= gpuMaxRigidContactCount {self.limits['points']}"
        elif self.limits.get("pairs") and len(headers) >= self.limits["pairs"]:
            sat = f"{len(headers)} contact pairs >= gpuMaxRigidPatchCount {self.limits['pairs']}"
        return self.rec.add(states, csum, joints, drives, t, applied=applied, known=known, saturated=sat)

    def _diag_pairs(self, headers, data, anchors) -> None:
        """Diagnostic (DELIVERED_DIAG=1): per phase, per recorded body, per shape pair: summed contact moment about the
        body's COM at the step's start (normal points and anchors apart), points, anchors, separations."""
        ph = self.rec.phases[-1]["name"]
        na = len(anchors) if anchors is not None else 0
        # duplicates in the report this step (headers of the recorded bodies): the same shape pair twice, data ranges
        # shared / overlapping between headers, identical points (position + impulse) in two headers of one actor pair
        dd = self.diag.setdefault("_dups", {}).setdefault(ph, {"steps": 0, "headers": 0, "same_pair": 0,
                                                                "range_overlap": 0, "anchor_overlap": 0,
                                                                "same_points": 0, "points": 0, "max_per_pair": 0})
        dd["steps"] += 1
        seen_pair, seen_rng, seen_arng, seen_pts = {}, [], [], {}
        for hd in headers or ():
            if self.owner.get(hd.actor0) is None and self.owner.get(hd.actor1) is None:
                continue
            dd["headers"] += 1
            pk = (hd.collider0, hd.collider1)
            seen_pair[pk] = seen_pair.get(pk, 0) + 1
            if seen_pair[pk] > 1:
                dd["same_pair"] += 1
            dd["max_per_pair"] = max(dd["max_per_pair"], seen_pair[pk])
            o, n = int(hd.contact_data_offset), int(hd.num_contact_data)
            if n and any(o < e and s < o + n for s, e in seen_rng):
                dd["range_overlap"] += 1
            seen_rng.append((o, o + n))
            fo, fn = int(hd.friction_anchors_offset or 0), int(hd.num_friction_anchors_data or 0)
            if fn and any(fo < e and s < fo + fn for s, e in seen_arng):
                dd["anchor_overlap"] += 1
            seen_arng.append((fo, fo + fn))
            ap = (min(hd.actor0, hd.actor1), max(hd.actor0, hd.actor1))
            sp = seen_pts.setdefault(ap, set())
            # the RAW tally (every listed point and anchor, no dedupe) of the recorded body, for comparison
            for actor, sg in ((hd.actor0, 1.0), (hd.actor1, -1.0)):
                bk = self.owner.get(actor)
                if bk is None or hd.actor0 == hd.actor1:
                    continue
                raw = dd.setdefault("raw_f", {}).setdefault(bk, [0.0, 0.0, 0.0])
                rng = [data[i] for i in range(o, o + n)]
                if fn and fo + fn <= na:
                    rng += [anchors[i] for i in range(fo, fo + fn)]
                for q in rng:
                    for c in range(3):
                        raw[c] += sg * float(q.impulse[c]) / self.h
            for i in range(o, o + n):
                d = data[i]
                key = (tuple(round(float(v), 9) for v in d.position), tuple(round(float(v), 12) for v in d.impulse))
                dd["points"] += 1
                if key in sp:
                    dd["same_points"] += 1
                sp.add(key)
        for hd in headers or ():
            for actor, other, oc, sg in ((hd.actor0, hd.actor1, hd.collider1, 1.0), (hd.actor1, hd.actor0, hd.collider0, -1.0)):
                b = self.owner.get(actor)
                if b is None or actor == other or b not in self.rec.prev:
                    continue
                c = self.rec.prev[b].com
                mc = hd.collider0 if sg > 0 else hd.collider1
                key = f"{'/'.join(str(self._to_path(mc)).split('/')[-1:])}|{'/'.join(str(self._to_path(oc)).split('/')[-2:])}"
                d = self.diag.setdefault(ph, {}).setdefault(b, {}).setdefault(key, {
                    "steps": 0, "n": 0, "fn": 0, "Mn": [0.0, 0.0, 0.0], "Ma": [0.0, 0.0, 0.0], "Fn": [0.0, 0.0, 0.0],
                    "Fa": [0.0, 0.0, 0.0], "sep_min": None, "sep_max": None, "pos_sep_J": 0.0, "type": None})
                d["steps"] += 1
                d["type"] = int(getattr(hd, "type", -1))
                o, n = int(hd.contact_data_offset), int(hd.num_contact_data)
                fo, fn = int(hd.friction_anchors_offset or 0), int(hd.num_friction_anchors_data or 0)
                d["n"] += n
                d["fn"] += fn
                for src, rng, mk, fk in ((data, range(o, o + n), "Mn", "Fn"),
                                         (anchors, range(fo, fo + fn) if fo + fn <= na else range(0), "Ma", "Fa")):
                    for i in rng:
                        p = src[i]
                        J = _mul(_v(p.impulse), sg / self.h)
                        x = _v(p.position)
                        m = _cross(_sub(x, c), J)
                        d[mk] = list(_add(d[mk], m))
                        d[fk] = list(_add(d[fk], J))
                        if mk == "Mn":
                            s = float(p.separation)
                            d["sep_min"] = s if d["sep_min"] is None else min(d["sep_min"], s)
                            d["sep_max"] = s if d["sep_max"] is None else max(d["sep_max"], s)
                            if s > 0:
                                d["pos_sep_J"] += _norm(J)

    def block(self, extra: dict | None = None) -> dict:
        b = self.rec.block({"read": self.info, **(extra or {})})
        if self.diag is not None:   # per-step means over each phase
            out = {"_dups": self.diag.get("_dups", {})}
            for ph, bodies in self.diag.items():
                if ph == "_dups":
                    continue
                for bd, pairs in bodies.items():
                    for k, d in pairs.items():
                        s = max(1, d["steps"])
                        out.setdefault(ph, {}).setdefault(bd, {})[k] = {
                            "steps": d["steps"], "n": round(d["n"] / s, 2), "fn": round(d["fn"] / s, 2),
                            "Mn": [round(v / s, 5) for v in d["Mn"]], "Ma": [round(v / s, 5) for v in d["Ma"]],
                            "Fn": [round(v / s, 4) for v in d["Fn"]], "Fa": [round(v / s, 4) for v in d["Fa"]],
                            "sep_min_mm": None if d["sep_min"] is None else round(d["sep_min"] * 1e3, 4),
                            "sep_max_mm": None if d["sep_max"] is None else round(d["sep_max"] * 1e3, 4),
                            "pos_sep_J": round(d["pos_sep_J"] / s, 4), "type": d["type"]}
            b["diag_pairs"] = out
        return b


def resolve(stage, names: Iterable[str]) -> list[str]:
    """Prim paths of the bodies: a path ("/...") as given; a NAME = the rigid body named so, else the first rigid body
    at or below a prim named so (a prop's name in the lab's world list). Unknown names raise (never guessed)."""
    from pxr import Usd, UsdPhysics   # noqa: PLC0415

    out = []
    for n in names:
        if str(n).startswith("/"):
            out.append(str(n))
            continue
        hit = None
        for p in stage.Traverse():
            if p.GetName() != n:
                continue
            hit = next((str(q.GetPath()) for q in Usd.PrimRange(p) if q.HasAPI(UsdPhysics.RigidBodyAPI)), None)
            if hit:
                break
        if hit is None:
            raise KeyError(f"delivered: no rigid body named {n!r} in the stage")
        out.append(hit)
    return out


# ------------------------------------------------------------------------------------------------- the probe hook
def add_args(ap) -> None:
    """A probe's command line: ``--delivered BODY[,BODY]`` turns the read-back on for those prim paths;
    ``--delivered-hand PREFIX[,PREFIX]`` names the robot hand's bodies; ``--delivered-settle-ms`` the settle window."""
    ap.add_argument("--delivered", default=None, help="prim paths of the bodies whose delivered load is recorded (comma list)")
    ap.add_argument("--delivered-hand", default="", help="path prefixes of the robot hand's bodies (their contacts are the hand's push)")
    ap.add_argument("--delivered-settle-ms", type=float, default=SETTLE_S * 1e3)


def bodies_arg(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def from_args(a, stage, drives: dict | None = None) -> IsaacDelivered | None:
    """The probe's recorder from ``add_args``'s options (None without ``--delivered``)."""
    b = bodies_arg(getattr(a, "delivered", None))
    if not b:
        return None
    return IsaacDelivered(stage, b, hand=bodies_arg(getattr(a, "delivered_hand", "")), drives=drives,
                          settle_s=float(getattr(a, "delivered_settle_ms", SETTLE_S * 1e3)) / 1e3)
