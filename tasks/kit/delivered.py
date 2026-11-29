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

SETTLE_S = 0.020
RATIO_MIN = 0.90
RATIO_OVER = 1.10
MIN_FORCE_N = 1.0
MIN_TORQUE_NM = 0.05
G = (0.0, 0.0, -9.81)
AXES = "xyz"
HAND_NOTE = "hand force included"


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
    "n": pairs, "fh": .., "t0h": .., "nh": ..}} for every body in ``owner`` (report actor -> body key). Impulses act on
    actor0 as +J and on actor1 as -J (PhysX: the normal points from shape 1 to shape 0). Normal points and friction
    anchors both count; no threshold. A pair whose two actors are the same body is internal (skipped). ``hand(actor)``
    -> True for the robot hand's bodies: a body's contacts with the hand go to fh / t0h (the hand's push, NOT subtracted
    from the delivered load). ``out["_miss"]``: headers on a recorded body whose friction anchors were absent (not the
    step's first full read)."""
    out: dict[Any, Any] = {"_miss": 0}
    inv_h = 1.0 / float(h)
    na = len(anchors) if anchors is not None else 0
    for hd in headers or ():
        a0, a1 = hd.actor0, hd.actor1
        k0, k1 = owner.get(a0), owner.get(a1)
        if (k0 is None and k1 is None) or k0 == k1:
            continue
        f = [0.0, 0.0, 0.0]
        t = [0.0, 0.0, 0.0]
        o, n = int(hd.contact_data_offset), int(hd.num_contact_data)
        pts = [data[i] for i in range(o, o + n)]
        fo, fn = int(getattr(hd, "friction_anchors_offset", 0) or 0), int(getattr(hd, "num_friction_anchors_data", 0) or 0)
        miss = bool(fn) and fo + fn > na
        if fn and not miss:
            pts += [anchors[i] for i in range(fo, fo + fn)]
        for d in pts:
            J = _v(d.impulse)
            x = _v(d.position)
            c = _cross(x, J)
            for i in range(3):
                f[i] += J[i]
                t[i] += c[i]
        f = _mul(f, inv_h)
        t = _mul(t, inv_h)
        for key, other, sg in ((k0, a1, 1.0), (k1, a0, -1.0)):
            if key is None:
                continue
            acc = out.setdefault(key, {"f": (0.0, 0.0, 0.0), "t0": (0.0, 0.0, 0.0), "n": 0,
                                       "fh": (0.0, 0.0, 0.0), "t0h": (0.0, 0.0, 0.0), "nh": 0, "miss": 0})
            hk = hand is not None and hand(other)
            fk, tk, nk = ("fh", "t0h", "nh") if hk else ("f", "t0", "n")
            acc[fk] = _add(acc[fk], _mul(f, sg))
            acc[tk] = _add(acc[tk], _mul(t, sg))
            if not hk or _norm(f) > 0.0:   # the hand counts as on the body only when it pushes (an impulse)
                acc[nk] += 1
            if miss:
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
                            "rows": {b: [] for b in self.bodies}, "drives": {}, "asleep": {}})

    # steps --------------------------------------------------------------------------------------------------------
    def add(self, states: dict, csum: dict, joints: dict | None = None, drives: dict | None = None,
            t: float | None = None, asleep: set | None = None) -> dict:
        """One physics step: ``states`` {body: BodyState after the step}, ``csum`` = contact_sums of that step,
        ``joints`` {body: (F_joint, tau_joint about its COM, world)} for articulation links, ``drives`` {name: reported
        drive force or torque (scalar)}, ``asleep`` the bodies PhysX has put to sleep (None: judged here, ``_asleep``).
        The first step of a body only primes its previous state; a sleeping body's step is counted, not read. Returns
        this step's {body: {"F", "tau", ...}}."""
        self.k += 1
        self.t = self.t + self.h if t is None else float(t)
        self.anchor_misses += int(csum.get("_miss", 0) or 0)
        ph = self.phases[-1]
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
                   "n": int(c.get("n", 0)), "Fj": fj}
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
        if st:
            out["stated"] = {k: [_r(x) for x in _v(v)] for k, v in st.items() if k in ("force", "torque")}
            out["delivered_ratio"] = ratios
            out["delivered_fault"] = bool(fault)
            out["delivered_over"] = bool(over)
            if fault:
                out["fault_components"] = fault
            if over:
                out["over_components"] = over
        return out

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
            res.append(p)
        return res

    def block(self, extra: dict | None = None) -> dict:
        """The probe row's ``delivered`` block (rows.jsonl): how it was read, and every phase's summary."""
        b = {"method": "momentum balance: m dv/dt - full-report contact impulses/h - m g [- articulation incoming joint "
                       "force]; solver write-back velocities after each step (tasks/kit/delivered.py)",
             "frame": "stage (world) axes; torques about each body's COM", "h_s": self.h,
             "rate_hz": _r(1.0 / self.h, 3), "settle_s": self.settle_s, "ratio_min": RATIO_MIN,
             "ratio_over": RATIO_OVER, "min_force_N": MIN_FORCE_N, "min_torque_Nm": MIN_TORQUE_NM,
             "steps": self.k, "anchor_misses": self.anchor_misses, "phases": self.summary()}
        b["delivered_fault"] = any(p["delivered_fault"] for p in b["phases"])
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
        states, joints = {}, {}
        if self.rv is not None:
            n = len(self.rigid)
            X = _np(self.rv.get_transforms()).reshape(n, 7)
            V = _np(self.rv.get_velocities()).reshape(n, 6)
            for i, b in enumerate(self.rigid):
                R = quat_xyzw_to_R(X[i, 3:7])
                com = _add(_v(X[i, :3]), _mv(R, _v(self.r_com[i])))
                I = world_inertia(R, self.r_Rcom[i], tuple(tuple(r) for r in self.r_I[i].tolist()))
                states[b] = BodyState(self.r_m[i], com, I, V[i, :3], V[i, 3:])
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
        return self.rec.add(states, csum, joints, drives, t)

    def block(self, extra: dict | None = None) -> dict:
        return self.rec.block({"read": self.info, **(extra or {})})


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
