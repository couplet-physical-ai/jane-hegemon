"""Articulated props for the task kit (D99 family 3: drawers, hinged lids and doors), authored through the Orb scene.

An articulated prop is an ordinary Orb item (`body = "dynamic"`) that the kit joins to the room with ONE PhysX joint at
build time. The geometry, the colliders, the mass and the materials stay in scene.orb; this module adds only the
mechanism, from task.json:

    "articulated": [{
        "id": "notions_drawer",          # the machine id machine.list reports (lab_autonomy.machines)
        "body": "drawer",                # the Orb item that moves: /World/Props/<body>
        "joint": "slide",                # the joint's name (gt_cfg "joint" checks name it)
        "type": "prismatic" | "revolute",
        "anchor": [x, y, z],             # stage frame, m: a point on the joint axis with the body at its authored pose
        "dir": [dx, dy, dz],             # stage frame: the axis. Prismatic: + = the opening travel. Revolute: the hinge
                                         # axis, right-handed (+ turns the lid / door open)
        "damping": 30.0,                 # SI (N s/m, or N m s/rad): the runner's or the hinge's drag
        "spring": {"stiffness": k, "target": q},   # optional, SI: a real return spring or lid stay (default none)
        "affordances": {"handle": [x, y, z]},       # stage frame at the authored pose: aff_<name> frames on the body
        "note": "what is modelled and what is estimated"}]

1. Build (`author`, called by tasks.kit.build only when task.json has `articulated`): a PhysicsPrismaticJoint or
   PhysicsRevoluteJoint `/World/Props/<body>/<joint>` from the world (body0 empty) to the body; the joint frame's +X is
   `dir`, so the joint coordinate is the opening (0 at the authored pose); a DriveAPI with stiffness 0 (or the spring's)
   and the damping: the drag of a real runner or hinge pin. The body's root carries `customData.exowatt = {id,
   state_api}`, so lab_autonomy.machines' plugin lists it like any lab machine (machine.list: its joint coordinate and
   its affordance frames, live). **No joint limits**: the stops are collision geometry in scene.orb (a drawer's front
   overlapping the carcass, a stop tab on its back panel meeting the carcass' front rail; a lid resting on its rim), as
   in lab-equip's steel cabinets (physical-ai-lab assets/equipment/cabinet_short_1: "no joint limits anywhere").
   Detents and latches are not modelled yet (they need a mechanism or a behaviour script; see the authoring notes).
2. Episode (`joint_overs`, called by tasks.kit.stage only when the layout carries `joints`): a condition may change a
   joint's damping or spring (`layout.conditions.<cond>.joints = {"<body>/<joint>": {"damping": 120}}`: a loaded or
   stiff drawer). A start opening is plain layout: the body's `at` moved along `dir` (the joint lets it sit there).
3. Routine (`Articulated`, the scripted teacher): the pole camera finds the handle (a bar the size of `target.size`)
   in the `pick` region; one arm grasps it top-down, the fingers closing across the bar; the arm pulls straight along
   `articulated.dir` until the handle is `goal_m` (+ `over_m`) out from its taught closed position; the hand opens, goes
   straight up, the arms park, and the pole camera checks the handle's new position. No force sensing is used (the
   wrist force/torque work is era2-force's): the pull is a position-controlled straight line, and the drawer's drag is
   small against the arm's capacity (checked with `load_kg` as the capacity check's payload).
4. Referee: gt kind "joint" (tasks.kit.gt: the joint coordinate from machine.list, in [min, max]).
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import json
import math

DEG = math.pi / 180.0


# ------------------------------------------------------------------------------------------------ frame math (pure)
def joint_frame(direction):
    """3x3 rotation whose +X is `direction` (normalised); +Z as close to world up as possible."""
    import numpy as np   # noqa: PLC0415 - build side (the Orb venv) and the box; the stage text below is stdlib only
    x = np.asarray(direction, float)
    x = x / np.linalg.norm(x)
    up = np.array([0.0, 0.0, 1.0]) if abs(x[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    z = up - np.dot(up, x) * x
    z /= np.linalg.norm(z)
    y = np.cross(z, x)
    return np.stack([x, y, z], axis=1)


def quat_wxyz(R) -> tuple[float, float, float, float]:
    import numpy as np   # noqa: PLC0415
    R = np.asarray(R, float)
    t = float(np.trace(R))
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = (0.25 * s, (R[2, 1] - R[1, 2]) / s, (R[0, 2] - R[2, 0]) / s, (R[1, 0] - R[0, 1]) / s)
    else:
        i = int(np.argmax(np.diag(R)))
        if i == 0:
            s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2
            q = ((R[2, 1] - R[1, 2]) / s, 0.25 * s, (R[0, 1] + R[1, 0]) / s, (R[0, 2] + R[2, 0]) / s)
        elif i == 1:
            s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2
            q = ((R[0, 2] - R[2, 0]) / s, (R[0, 1] + R[1, 0]) / s, 0.25 * s, (R[1, 2] + R[2, 1]) / s)
        else:
            s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2
            q = ((R[1, 0] - R[0, 1]) / s, (R[0, 2] + R[2, 0]) / s, (R[1, 2] + R[2, 1]) / s, 0.25 * s)
    q = np.asarray(q, float)
    q /= np.linalg.norm(q)
    if q[0] < 0:
        q = -q
    return tuple(float(v) for v in q)


def joint_locals(spec: dict, T_body) -> dict:
    """The joint's local frames: body0 = the world (localPos0 = the anchor, localRot0 = the joint frame), body1 = the
    body at its authored pose T_body (4x4, stage frame)."""
    import numpy as np   # noqa: PLC0415
    T = np.asarray(T_body, float)
    R = joint_frame(spec["dir"])
    a = np.asarray(spec["anchor"], float)
    Rb, pb = T[:3, :3], T[:3, 3]
    return {"pos0": a, "rot0": quat_wxyz(R), "pos1": Rb.T @ (a - pb), "rot1": quat_wxyz(Rb.T @ R)}


def to_usd_drive(spec: dict, damping=None, stiffness=None, target=None) -> dict:
    """SI drive numbers -> the USD drive attributes (a revolute joint's angular drive is per degree in USD)."""
    rev = spec["type"] == "revolute"
    sp = spec.get("spring") or {}
    k = float(sp.get("stiffness", 0.0) if stiffness is None else stiffness)
    c = float(spec.get("damping", 0.0) if damping is None else damping)
    q = float(sp.get("target", 0.0) if target is None else target)
    if rev:   # N m / rad -> N m / deg; N m s / rad -> N m s / deg; rad -> deg
        return {"kind": "angular", "stiffness": k * DEG, "damping": c * DEG, "target": q / DEG}
    return {"kind": "linear", "stiffness": k, "damping": c, "target": q}


def specs(task: dict) -> dict:
    """{"<body>/<joint>": spec} of a task's articulated props."""
    out = {}
    for s in task.get("articulated") or []:
        if s.get("type") not in ("prismatic", "revolute"):
            raise ValueError(f"{task.get('id')}: articulated {s.get('id')!r}: type must be prismatic or revolute")
        if "limit" in s or "lower" in s or "upper" in s:
            raise ValueError(f"{task.get('id')}: articulated {s.get('id')!r}: no joint limits (stops are geometry)")
        out[f"{s['body']}/{s['joint']}"] = s
    return out


# ------------------------------------------------------------------------------------------------ build (pxr)
def author(stage, task: dict) -> list[str]:
    """tasks.kit.build: join each articulated body to the world (see the module doc). Returns the joint paths."""
    import numpy as np   # noqa: PLC0415
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

    done = []
    for key, s in specs(task).items():
        bpath = f"/World/Props/{s['body']}"
        body = stage.GetPrimAtPath(bpath)
        if not body or not body.HasAPI(UsdPhysics.RigidBodyAPI):
            raise SystemExit(f"articulated {s['id']}: {bpath} is not a dynamic body (Orb body = \"dynamic\")")
        T = np.array(UsdGeom.Xformable(body).ComputeLocalToWorldTransform(Usd.TimeCode.Default())).T
        L = joint_locals(s, T)
        jpath = f"{bpath}/{s['joint']}"
        if s["type"] == "prismatic":
            J = UsdPhysics.PrismaticJoint.Define(stage, jpath)
        else:
            J = UsdPhysics.RevoluteJoint.Define(stage, jpath)
        J.CreateAxisAttr("X")
        J.CreateBody1Rel().SetTargets([Sdf.Path(bpath)])
        J.CreateLocalPos0Attr(Gf.Vec3f(*(float(v) for v in L["pos0"])))
        J.CreateLocalRot0Attr(Gf.Quatf(L["rot0"][0], *L["rot0"][1:]))
        J.CreateLocalPos1Attr(Gf.Vec3f(*(float(v) for v in L["pos1"])))
        J.CreateLocalRot1Attr(Gf.Quatf(L["rot1"][0], *L["rot1"][1:]))
        d = to_usd_drive(s)
        drv = UsdPhysics.DriveAPI.Apply(J.GetPrim(), d["kind"])
        drv.CreateTypeAttr("force")
        drv.CreateStiffnessAttr(float(d["stiffness"]))
        drv.CreateDampingAttr(float(d["damping"]))
        drv.CreateTargetPositionAttr(float(d["target"]))
        drv.CreateTargetVelocityAttr(0.0)
        J.GetPrim().SetCustomDataByKey("exowatt", {
            "units": "m" if s["type"] == "prismatic" else "rad",
            "damping_si": float(s.get("damping", 0.0)), "stiffness_si": float((s.get("spring") or {}).get("stiffness", 0.0)),
            "notes": str(s.get("note") or "no joint limits: the stops are the prop's own collision geometry")})
        Tinv = np.linalg.inv(T)
        for name, p in sorted((s.get("affordances") or {}).items()):
            loc = (Tinv @ np.array([*map(float, p), 1.0]))[:3]
            aff = UsdGeom.Xform.Define(stage, f"{bpath}/aff_{name}")
            aff.AddTranslateOp().Set(Gf.Vec3d(*(float(v) for v in loc)))
            aff.GetPrim().SetCustomDataByKey("affordance", {"kind": name})
        api = {f"joint {s['joint']}": f"{s['type']} joint coordinate ({'m' if s['type'] == 'prismatic' else 'rad'}), "
                                      f"0 = as authored, + = open"}
        body.SetCustomDataByKey("exowatt", {"id": s["id"], "state_api": json.dumps(api)})
        done.append(jpath)
    return done


# ------------------------------------------------------------------------------------------------ episode stage (text)
def joint_overs(task: dict, joints: dict) -> dict:
    """tasks.kit.stage: {body: the nested `over "<joint>"` text} for a layout's joint changes (SI numbers)."""
    sp = specs(task)
    out: dict = {}
    for key, ch in sorted((joints or {}).items()):
        if key not in sp:
            raise ValueError(f"{task.get('id')}: layout joints {key!r}: no such articulated joint ({sorted(sp)})")
        s = sp[key]
        if any(k not in ("damping", "stiffness", "target") for k in ch):
            raise ValueError(f"{task.get('id')}: layout joints {key!r}: only damping, stiffness, target ({sorted(ch)})")
        d = to_usd_drive(s, ch.get("damping"), ch.get("stiffness"), ch.get("target"))
        lines = [f"                float drive:{d['kind']}:physics:{k} = {round(float(d[k if k != 'target' else 'target']), 9)}"
                 for k in ("damping", "stiffness") if k in ch]
        if "target" in ch:
            lines.append(f"                float drive:{d['kind']}:physics:targetPosition = {round(float(d['target']), 9)}")
        body, joint = key.split("/", 1)
        out[body] = out.get(body, "") + (f'            over "{joint}"\n            {{\n' + "\n".join(lines)
                                          + "\n            }\n")
    return out


# ------------------------------------------------------------------------------------------------ the teacher
def _routine_base():
    from .routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)
    return PickPlace


def make_articulated():
    """The routine class (built lazily: tasks.kit.routine needs the lab tree)."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    PickPlace = _routine_base()

    class Articulated(PickPlace):
        """Open a drawer by its handle bar (see the module doc). routine_cfg:
            "target": {"name": <the moving body>, "size": [bar length, bar depth, bar top above the pick support],
                       "mass", "mu", "faces": [2]},
            "pick": the region the handle is looked for in (every start opening + the goal),
            "articulated": {"dir": [dx, dy] (stage, the opening direction), "closed_xy": [x, y] (taught: the handle
                            bar's centre when closed), "goal_m" (the opening to reach), "over_m" (0.012: pulled past
                            it, the arm's give), "tol_m" (0.015: the check's tolerance), "load_kg" (2.0: the capacity
                            check's payload for the pull), "retreat_m" (0.08)}"""

        def ac(self) -> dict:
            return self.rc["articulated"]

        def _dir(self):
            d = np.asarray(self.ac()["dir"][:2], float)
            d3 = self.world_T_stage[:3, :3] @ np.array([d[0], d[1], 0.0])
            return d3 / np.linalg.norm(d3)

        def opening_of(self, it) -> float:
            """How far the seen handle is out from its taught closed position, along the opening direction (m)."""
            c = self.to_world([*self.ac()["closed_xy"][:2], 0.0])
            return float(np.dot(np.array([it.center[0] - c[0], it.center[1] - c[1], 0.0]), self._dir()))

        def withhold(self, report) -> list[str]:
            self.mainline, self.report_fn = True, report
            return ["kit:look_again", "kit:regrasp"]

        def pull_plan(self, side: str, it, need: float):
            """A top-down grasp of the bar whose straight pull of `need` m is reachable: (grasp plan, pull pose)."""
            ck = {**self._ck(side), "ignore_env": "fingers"}
            ck.pop("dynamic", None)
            u = self._dir()
            for flip in (False, True):
                gp = self.plan_grasp(side, it, flip)
                if gp is None:
                    continue
                pose = gp[0]
                end = pose.translated(dx=float(u[0] * need), dy=float(u[1] * need))
                q_end = self.planners[side].ik(end, gp[1], collision_kwargs=ck, restarts=3)
                if q_end is not None:
                    return gp, end
                self.note("pull_unreachable", side=side, flip=flip, need=round(need, 3))
            return None, None

        def pull_step(self, side: str, it, gp, end) -> StepResult:
            pose, q, pre, qp, yaw = gp
            oq = self.open_q(it)
            self.caption("handle: approach", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, oq, max_time=0.8)
            r = self.plan_and_go(side, qp, label="pre-grasp handle", ck=self._ck(side, finger_q=oq))
            if not r.ok:
                return r
            ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_d.pop("dynamic", None)
            r = self.linear(side, pose, label="descend to handle", ck=ck_d)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            half = self.true_width(it) / 2
            self.caption("handle: close")
            gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=self._grip_torque(), max_time=2.5,
                                 speed=0.02)
            self.note("close_handle", side=side, finger=round(float(gr.info.get("position", 0.0)), 4), expect=round(half, 4))
            self.caption("pull")
            ck_p = {**self._ck(side), "ignore_env": "fingers"}
            ck_p.pop("dynamic", None)
            r = self.linear(side, end, label="pull", ck=ck_p, payload=float(self.ac().get("load_kg", 2.0)))
            self.ex.settle(0.3)
            self.caption("release")
            self.ex.gripper(side, oq, max_time=0.8)
            self.ex.settle(0.3)
            up = float(self.ac().get("retreat_m", 0.08))
            ck_r = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_r.pop("dynamic", None)
            tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
            self.linear(side, tcp.translated(dz=up), label="retreat from handle", ck=ck_r)
            return r

        def _grip_torque(self) -> float:
            from lab_autonomy.capacity import GRIPPER   # noqa: PLC0415
            return GRIPPER.feedforward_torque

        def run_step(self, action) -> dict:
            ac = self.ac()
            goal, over, tol = float(ac["goal_m"]), float(ac.get("over_m", 0.012)), float(ac.get("tol_m", 0.015))
            retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                cs, it = self.look("pick")
                if it is None:
                    verdict["reason"] = "handle not seen by the pole camera"
                    if not self._allowed("look_again", verdict["reason"]):
                        break
                    cs, it = self.look("pick", widen=float(self.rc.get("wide_m", 0.04)))
                    if it is None:
                        break
                out = self.opening_of(it)
                self.note("handle_seen", attempt=attempt, item=it.as_dict(), opening=round(out, 4))
                if out >= goal - tol:
                    verdict = {"success": True, "reason": "", "attempts": attempt, "opening": round(out, 4)}
                    break
                need = goal + over - out
                self.obstacles = []
                side, gp, end = None, None, None
                for s in sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1])):
                    gp, end = self.pull_plan(s, it, need)
                    if gp is not None:
                        side = s
                        break
                if side is None:
                    verdict["reason"] = "no arm reaches the handle and the pull"
                    break
                verdict["arm"] = side
                r = self.pull_step(side, it, gp, end)
                self.park()
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.note("pull_failed", reason=r.reason)
                    if attempt < retries and self._allowed("regrasp", r.reason):
                        continue
                    break
                cs, it2 = self.look("pick")
                got = self.opening_of(it2) if it2 is not None else None
                self.note("verify_opening", opening=None if got is None else round(got, 4), goal=goal)
                if got is not None and got >= goal - tol:
                    verdict = {"success": True, "reason": "", "arm": side, "attempts": attempt, "opening": round(got, 4)}
                    break
                verdict["reason"] = "the drawer is not open far enough (pole camera)"
                if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                    continue
                break
            return verdict

    return Articulated


# ------------------------------------------------------------------------------------------------ the hinge teacher (pure)
def hinge_angle(axis_pt, axis, closed, seen) -> float:
    """Signed angle (rad, right-handed about `axis`) that turns the closed handle position into the seen one, both
    projected on the plane normal to the hinge axis through `axis_pt` (all in one frame)."""
    import numpy as np   # noqa: PLC0415
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    v0 = np.asarray(closed, float) - np.asarray(axis_pt, float)
    v1 = np.asarray(seen, float) - np.asarray(axis_pt, float)
    v0 = v0 - np.dot(v0, a) * a
    v1 = v1 - np.dot(v1, a) * a
    return float(math.atan2(float(np.dot(a, np.cross(v0, v1))), float(np.dot(v0, v1))))


def turn_about(T, axis_pt, axis, th):
    """A 4x4 pose turned by `th` (rad) about the line through `axis_pt` along `axis` (Rodrigues)."""
    import numpy as np   # noqa: PLC0415
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    R = np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)
    B = np.asarray(axis_pt, float)
    T = np.asarray(T, float)
    out = np.eye(4)
    out[:3, :3] = R @ T[:3, :3]
    out[:3, 3] = B + R @ (T[:3, 3] - B)
    return out


def in_sweep(pts, axis_pt, axis, leaf_dir, a0: float, a1: float, reach: float) -> bool:
    """Any of `pts` (xyz) inside the sector a leaf of length `reach` sweeps about the hinge axis between openings a0
    and a1 (rad, either order); `leaf_dir` = the closed leaf's direction from the axis (all in one frame)."""
    import numpy as np   # noqa: PLC0415
    lo, hi = min(a0, a1), max(a0, a1)
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    B = np.asarray(axis_pt, float)
    ref = B + np.asarray(leaf_dir, float)
    for p in pts:
        v = np.asarray(p, float) - B
        v = v - np.dot(v, a) * a
        if float(np.linalg.norm(v)) > reach or float(np.linalg.norm(v)) < 1e-6:
            continue
        ang = hinge_angle(B, a, ref, np.asarray(p, float))
        if lo - 1e-9 <= ang <= hi + 1e-9:
            return True
    return False


def make_hinged():
    """The hinge teacher's routine class (built lazily: tasks.kit.routine needs the lab tree).

    A hinged door or lid is turned by its handle along its own arc: the pole camera finds the handle bar, one arm grasps
    it top-down (the fingers closing across the bar, as for a drawer), and the grasp pose is then turned about the hinge
    axis in straight-line steps of `step_deg` (the hand turns with the door, so the bar keeps its pose in the fingers
    and nothing fights the hinge), to `goal_deg` (+ `over_deg`, the arm's give) from the closed pose; the hand opens,
    goes straight up, the arms park round the door's new pose, and the pole camera reads the handle's new position as
    an angle about the hinge. A turn the arm cannot finish in one grasp goes as far as it reaches; the next attempt
    grasps the handle where it is and turns the rest (the teacher's regrasp; withheld in the mainline). The same
    routine closes a door (`goal_deg` below the seen angle: the turn goes the other way, `over_deg` into the stop).
    No force sensing: a position-controlled arc; the hinge's drag is small against the arm (`load_kg` = the capacity
    check's payload). No limits anywhere.

    routine_cfg:
        "target": {"name": <the door body>, "size": [bar length, bar depth, bar top above the pick support], "mass",
                   "mu", "faces": [2]},
        "pick": the region the handle is looked for in (every pose it can have between the start and the goal),
        "hinged": {"axis_pt": [x, y, z] (stage: a point on the hinge axis), "axis": [dx, dy, dz] (stage, right-handed,
                   + opens: the articulated spec's dir), "closed": [x, y, z] (taught: the handle bar's top centre when
                   closed), "goal_deg", "over_deg" (3), "tol_deg" (6), "step_deg" (6), "min_turn_deg" (8: a shorter
                   reachable turn is not tried), "arms" (["left", "right"]: the arms that may hold the handle, e.g.
                   only the one on the door's outer side), "load_kg" (2.0), "retreat_m" (0.08),
                   "door": {"width", "height", "thick", "bottom_z"} (optional: the leaf as an obstacle for the park,
                   from the hinge out along the closed leaf's direction "leaf_dir" [dx, dy] stage),
                   "clear": {"min_h": 0.02, "pad_m": 0.02, "grip_depth": 0.03} (opt-in, the challenge kit:unstack: an
                   item standing in the leaf's sweep between the seen angle and the goal is set down in the `aside`
                   region first (PickPlace.move_aside; its size from routine_cfg item_sizes); the mainline stops with
                   "something stands in the door's swing")}"""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415
    PickPlace = _routine_base()
    from .routine import Cuboid   # noqa: PLC0415

    class Hinged(PickPlace):
        def hc(self) -> dict:
            """The current step's hinge (routine_cfg steps[i].hinged: several doors in turn), else routine_cfg hinged."""
            return self.cur.get("hinged") or self.rc["hinged"]

        def run(self, ex) -> dict:
            """PickPlace.run for doors: every step in turn; a step whose door already stands within its goal is done at
            its first look (run_step), so a second run after a failed one picks up where the first stopped."""
            from lab_autonomy.transfer import Scene   # noqa: PLC0415
            self.ex = ex
            self.events = []
            self.scene = Scene()
            self.obstacles, self.held = [], None
            self.placed = {}
            self._gains = None
            action, self.next_action = self.next_action, None
            self.cur_action = action
            self.park()
            verdict = {"success": False, "reason": "", "attempts": 0}
            for i in range(len(self.steps)):
                self.use_step(i)
                if len(self.steps) > 1:
                    self.caption(f"next: {self.cur.get('say') or 'the next door'}")
                verdict = self.run_step(action)
                verdict["step"] = i
                action = None
                if not verdict.get("success"):
                    break
            verdict["withheld_fired"] = list(self.withheld_fired)
            return verdict

        def _axis(self):
            a = self.world_T_stage[:3, :3] @ np.asarray(self.hc()["axis"], float)
            return a / np.linalg.norm(a)

        def _axis_pt(self):
            return self.to_world(self.hc()["axis_pt"])

        def angle_of(self, it) -> float:
            """The door's opening (rad) from the seen handle: its top centre against the taught closed one."""
            return hinge_angle(self._axis_pt(), self._axis(), self.to_world(self.hc()["closed"]), it.center)

        def withhold(self, report) -> list[str]:
            self.mainline, self.report_fn = True, report
            return ["kit:look_again", "kit:regrasp"] + (["kit:unstack"] if self.any_clear() else [])

        def any_clear(self) -> bool:
            return any((st.get("hinged") or self.rc.get("hinged") or {}).get("clear") is not None for st in self.steps)

        def grip_depth(self, it) -> float:
            if it.extra.get("blocker"):   # an item moved out of the swing: a box's grasp, not the handle's
                return float(min(float((self.hc().get("clear") or {}).get("grip_depth", 0.03)), 0.6 * it.height))
            return super().grip_depth(it)

        def swing_blockers(self, cs, it, a0: float, a1: float) -> list:
            """Perceived items standing in the leaf's sweep between openings a0 and a1 (not the handle, not the leaf)."""
            cl = self.hc().get("clear")
            d = self.hc().get("door")
            if cl is None or not d:
                return []
            u0 = self.world_T_stage[:3, :3] @ np.asarray([*d["leaf_dir"][:2], 0.0], float)
            reach = float(d["width"]) + float(cl.get("pad_m", 0.02))
            pad = math.radians(float(cl.get("pad_deg", 4.0)))
            lo, hi = (a0, a1 + pad) if a1 >= a0 else (a1 - pad, a0)
            out = []
            for c in self.items_only(cs):
                if it is not None and np.linalg.norm(c.center[:2] - it.center[:2]) < 0.02:
                    continue
                if c.height < float(cl.get("min_h", 0.02)) or (c.minor < 0.03 and c.height > 0.12):   # low / the leaf
                    continue
                e1 = np.array([math.cos(c.yaw), math.sin(c.yaw), 0.0]) * c.major / 2
                e2 = np.array([-math.sin(c.yaw), math.cos(c.yaw), 0.0]) * c.minor / 2
                pts = [c.center + s1 * e1 + s2 * e2 for s1 in (-1, 0, 1) for s2 in (-1, 0, 1)]
                if in_sweep(pts, self._axis_pt(), self._axis(), u0 / np.linalg.norm(u0), lo, hi, reach):
                    out.append(c)
            return sorted(out, key=lambda c: -c.height)

        def clear_swing(self, b, cs) -> StepResult:
            """Set an item standing in the door's swing down in the `aside` region (the teacher's recovery)."""
            b.extra["blocker"] = True
            self.obstacles = self.items_only([o for o in cs if o is not b and np.linalg.norm(o.center[:2] - b.center[:2]) > 0.02])
            self.note("clear_swing", item=b.as_dict())
            self.caption("something stands in the door's swing: set it aside first")
            r = self.move_aside(b, key="aside")
            self.obstacles = []
            return r

        def leaf(self, ang: float):
            """The door leaf at opening `ang` as a perceived-style cuboid (world), for the park's collision check."""
            d = self.hc().get("door")
            if not d:
                return None
            u0 = self.world_T_stage[:3, :3] @ np.asarray([*d["leaf_dir"][:2], 0.0], float)
            T = np.eye(4)
            T[:3, 3] = u0 / np.linalg.norm(u0)
            u = turn_about(T, np.zeros(3), self._axis(), ang)[:3, 3]
            top = float(self.to_world([0.0, 0.0, float(d["bottom_z"]) + float(d["height"])])[2])
            c = self._axis_pt()[:2] + u[:2] * float(d["width"]) / 2
            return Cuboid(np.array([c[0], c[1], top]), float(d["width"]), float(d["thick"]), float(d["height"]),
                          float(math.atan2(u[1], u[0])), 999, region="door")

        def outer_ok(self, side: str, ang: float) -> bool:
            """The arm holding the handle stays on the door's outer side: its base at least `side_margin_m` in front of
            the leaf's plane at opening `ang` (an arm on the inner side would reach through the leaf). Always true
            without `outer` (the closed leaf's outer face normal, stage xy)."""
            hc = self.hc()
            if not hc.get("outer"):
                return True
            n0 = self.world_T_stage[:3, :3] @ np.asarray([*hc["outer"][:2], 0.0], float)
            T = np.eye(4)
            T[:3, 3] = n0 / np.linalg.norm(n0)
            n = turn_about(T, np.zeros(3), self._axis(), ang)[:3, 3]
            base = np.asarray(self.desc.arms[side].base_pose[:2], float)
            return float(np.dot(base - self._axis_pt()[:2], n[:2])) >= float(hc.get("side_margin_m", 0.05))

        def swing_plan(self, side: str, it, delta: float, ang: float = 0.0):
            """The grasp with the longest reachable turn (up to `delta` rad from opening `ang`): (gp, arc poses,
            reached rad) or None."""
            hc = self.hc()
            step = math.radians(float(hc.get("step_deg", 6.0)))
            n = max(1, int(math.ceil(abs(delta) / step)))
            ck = {**self._ck(side, finger_q=self.open_q(it)), "ignore_env": "fingers"}
            ck.pop("dynamic", None)
            B, a = self._axis_pt(), self._axis()
            best = None
            if not self.outer_ok(side, ang):
                self.note("swing_plan", side=side, inner_side=True, angle_deg=round(math.degrees(ang), 1))
                return None
            for flip in (False, True):
                gp = self.plan_grasp(side, it, flip)
                if gp is None:
                    self.note("swing_plan", side=side, flip=flip, grasp=False)
                    continue
                q, arc = gp[1], []
                for k in range(1, n + 1):
                    if not self.outer_ok(side, ang + delta * k / n):
                        break
                    pk = self._about(gp[0], B, a, delta * k / n)
                    q = self.planners[side].ik(pk, q, collision_kwargs=ck, restarts=4)
                    if q is None:
                        break
                    arc.append((pk, q))
                up = float(hc.get("retreat_m", 0.08))
                while arc:   # the hand must be able to back straight up off the handle where the turn ends (the
                    # straight line itself, as `linear` will run it)
                    pk, qk = arc[-1]
                    if any(self.planners[side].cartesian(qk, pk.translated(dz=dz), step=0.004, **ck) is not None
                           for dz in (up, 0.05)):
                        break
                    arc.pop()
                arc = [p for p, _ in arc]
                got = delta * len(arc) / n
                self.note("swing_plan", side=side, flip=flip, steps=len(arc), of=n, reached_deg=round(math.degrees(got), 1))
                if best is None or abs(got) > abs(best[2]) + 1e-9:
                    best = (gp, arc, got)
                if len(arc) == n:
                    break
            return best

        def swing_step(self, side: str, it, gp, arc) -> StepResult:
            pose, q, pre, qp, yaw = gp
            oq = self.open_q(it)
            self.caption("handle: approach", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, oq, max_time=0.8)
            r = self.plan_and_go(side, qp, label="pre-grasp handle", ck=self._ck(side, finger_q=oq))
            if not r.ok:
                return r
            ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_d.pop("dynamic", None)
            r = self.linear(side, pose, label="descend to handle", ck=ck_d)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            half = self.true_width(it) / 2
            self.caption("handle: close")
            gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=self._grip_torque(), max_time=2.5,
                                 speed=0.02)
            pos = float(gr.info.get("position", 0.0))
            self.note("close_handle", side=side, finger=round(pos, 4), expect=round(half, 4))
            if pos < half - self.GRIP_PRELOAD - 0.002:
                self.ex.gripper(side, oq, max_time=0.6)
                self.linear(side, pre, label="retreat (missed)", ck=ck_d)
                return StepResult(False, f"grasp missed: fingers closed to {2e3 * pos:.0f} mm (handle {2e3 * half:.0f} mm)")
            self.caption("swing the door on its hinge")
            load = float(self.hc().get("load_kg", 2.0))
            r = StepResult(True, "")
            for k, pk in enumerate(arc):
                r = self.linear(side, pk, label=f"swing {k + 1}/{len(arc)}", ck=ck_d, payload=load)
                if not r.ok:
                    break
            self.ex.settle(0.3)
            self.caption("release")
            self.ex.gripper(side, oq, max_time=0.8)
            self.ex.settle(0.3)
            up = float(self.hc().get("retreat_m", 0.08))
            tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
            for dz in (up, 0.05):
                if self.linear(side, tcp.translated(dz=dz), label="retreat from handle", ck=ck_d).ok:
                    break
            return r

        def _grip_torque(self) -> float:
            from lab_autonomy.capacity import GRIPPER   # noqa: PLC0415
            return GRIPPER.feedforward_torque

        def run_step(self, action) -> dict:
            hc = self.hc()
            goal = math.radians(float(hc["goal_deg"]))
            over = math.radians(float(hc.get("over_deg", 3.0)))
            tol = math.radians(float(hc.get("tol_deg", 6.0)))
            tol_hi = math.radians(float(hc.get("tol_hi_deg", hc.get("tol_deg", 6.0))))
            min_turn = math.radians(float(hc.get("min_turn_deg", 8.0)))
            arms = list(hc.get("arms") or ("left", "right"))
            retries = 1 if self.mainline else int(self.cfg.get("retries", 3))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                cs, it = self.look("pick")
                if it is None:
                    verdict["reason"] = "handle not seen by the pole camera"
                    if not self._allowed("look_again", verdict["reason"]):
                        break
                    cs, it = self.wrist_look("pick", float(self.rc.get("wide_m", 0.04)))
                    if it is None:
                        break
                ang = self.angle_of(it)
                self.note("handle_seen", attempt=attempt, item=it.as_dict(), angle_deg=round(math.degrees(ang), 1))
                if goal - tol <= ang <= goal + tol_hi:
                    verdict = {"success": True, "reason": "", "attempts": attempt, "angle_deg": round(math.degrees(ang), 1)}
                    break
                sgn = 1.0 if goal > ang else -1.0
                delta = goal + sgn * over - ang
                bl = self.swing_blockers(cs, it, ang, ang + delta)
                if bl:
                    self.note("swing_blocked", items=[b.as_dict() for b in bl], from_deg=round(math.degrees(ang), 1),
                              to_deg=round(math.degrees(ang + delta), 1))
                    verdict["reason"] = "something stands in the door's swing"
                    if not self._allowed("unstack", verdict["reason"]):
                        break
                    r = self.clear_swing(bl[0], cs)
                    self.park()
                    if not r.ok:
                        verdict["reason"] = f"could not set aside what stands in the door's swing: {r.reason}"
                        if attempt < retries:
                            continue
                        break
                    cs, it = self.look("pick")
                    if it is None:
                        verdict["reason"] = "handle not seen by the pole camera"
                        if attempt < retries:
                            continue
                        break
                    ang = self.angle_of(it)
                    sgn = 1.0 if goal > ang else -1.0
                    delta = goal + sgn * over - ang
                    if self.swing_blockers(cs, it, ang, ang + delta):
                        if attempt < retries:
                            continue
                        break
                self.obstacles = []
                best = None
                for s in sorted(arms, key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1])):
                    p = self.swing_plan(s, it, delta, ang)
                    if p is not None and (best is None or abs(p[2]) > abs(best[1][2]) + 1e-9):
                        best = (s, p)
                    if best is not None and len(best[1][1]) and abs(best[1][2]) >= abs(delta) - 1e-6:
                        break
                if best is None or abs(best[1][2]) < min(min_turn, abs(delta)) - 1e-6:
                    verdict["reason"] = "no arm reaches the handle and its turn about the hinge"
                    break
                side, (gp, arc, got) = best
                verdict["arm"] = side
                self.note("swing", side=side, from_deg=round(math.degrees(ang), 1), turn_deg=round(math.degrees(got), 1),
                          want_deg=round(math.degrees(delta), 1))
                r = self.swing_step(side, it, gp, arc)
                lf = self.leaf(ang + got)
                self.obstacles = [lf] if lf is not None else []
                self.park()
                self.obstacles = []
                if any(float(np.max(np.abs(np.asarray(getattr(self.bench.refresh(), s).q) - self.home))) > 0.05
                       for s in ("left", "right")):
                    self.note("park_again", why="an arm is not home (the leaf's margin)")
                    self.park()
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.note("swing_failed", reason=r.reason)
                    if attempt < retries and self._allowed("regrasp", r.reason):
                        continue
                    break
                cs, it2 = self.look("pick")
                got_ang = self.angle_of(it2) if it2 is not None else None
                self.note("verify_angle", angle_deg=None if got_ang is None else round(math.degrees(got_ang), 1),
                          goal_deg=round(math.degrees(goal), 1))
                if got_ang is not None and goal - tol <= got_ang <= goal + tol_hi:
                    verdict = {"success": True, "reason": "", "arm": side, "attempts": attempt,
                               "angle_deg": round(math.degrees(got_ang), 1)}
                    break
                verdict["reason"] = ("the door is not turned far enough on its hinge (pole camera)" if got_ang is not None
                                     else "handle not seen after the turn")
                if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                    continue
                break
            return verdict

    return Hinged


def make_sequence():
    """A teacher of several steps in order (routine_cfg "steps", era2-f3-ft): a step with its own "articulated" dict
    moves a handle or a knob along a straight line (a bolt drawn back, a drawer pulled open, or with "close": true
    pushed back to `goal_m` of its taught closed position); any other step is the kit's pick and place (its target,
    pick, place). Every step finds its part with the pole camera in its own `pick` region. A step already done (the
    handle seen where the step leaves it, the item seen in its place) is not done twice. Position-controlled moves
    only (no force sensing, no search); the mechanism's stops are geometry.
    Two hands: a step with "hold": true keeps its grasp at the end of its move (a spring catch held drawn back); the
    next steps use the other arm, the held arm is never parked, and the hold is let go after the last step (or when a
    step fails). A held step is checked by the move itself (the hand over the knob hides it from the pole camera)."""
    import math   # noqa: PLC0415

    import numpy as np   # noqa: PLC0415

    from .routine import PickPlace   # noqa: PLC0415

    Articulated = make_articulated()

    class Sequence(Articulated):
        def ac(self) -> dict:
            return self.cur.get("articulated") or self.rc["articulated"]

        def withhold(self, report) -> list[str]:
            ids = PickPlace.withhold(self, report)
            for st in self.steps:
                b = (st.get("latch") or {}).get("branch")
                if b and f"kit:{b}" not in ids:
                    ids.append(f"kit:{b}")
            return ids

        # the family's own recoveries (withheld in the mainline like the kit's): the decision that restores each
        LATCH_WANT = {"unlatch": ("REPLAN_TO_OBSERVED",),          # draw the bolt that holds it shut, then pull
                      "hold": ("REGRASP", "REPLAN_TO_OBSERVED")}     # hold the catch drawn with the second hand

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch not in self.LATCH_WANT:
                return PickPlace._allowed(self, branch, reason)
            if not self.mainline:
                return True
            want = self.LATCH_WANT[branch]
            if self.next_action in want:
                return True
            if (self.kit or {}).get("restore_branch") and getattr(self, "cur_action", None) in want:
                return True
            self.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn(f"kit:{branch}", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def _set_cur(self, st: dict) -> tuple:
            """Make `st` the current step (its item and regions, as use_step does); returns what to restore."""
            saved = (self.cur, self.size, getattr(self, "mass", None), getattr(self, "mu", None), dict(self.cfg["densetone"]))
            self.cur = st
            tg = st["target"]
            self.size = np.asarray([float(v) for v in tg["size"]], float)
            self.mass, self.mu = float(tg["mass"]), float(tg.get("mu", 0.5))
            self.cfg["densetone"] = {**self.cfg["densetone"], "prop": tg["name"], "mass": self.mass, "mu": self.mu,
                                     "diameter": float(min(self.size[:2]))}
            return saved

        def _restore_cur(self, saved: tuple) -> None:
            self.cur, self.size, self.mass, self.mu, self.cfg["densetone"] = saved

        def latch_engaged(self, lt: dict):
            """The step's latch (a bolt or a spring catch): True when the pole camera sees its knob short of `free_m` drawn
            (it holds the drawer shut), False when drawn clear, None when the knob is not seen."""
            saved = self._set_cur(lt)
            try:
                cs, it = self.look("pick")
                if it is None:
                    return None
                out = self.opening_of(it)
                self.note("latch_seen", item=it.as_dict(), drawn=round(out, 4), free_m=float(lt["free_m"]))
                return out < float(lt["free_m"])
            finally:
                self._restore_cur(saved)

        def latch_step(self, lt: dict, action) -> dict:
            saved = self._set_cur(lt)
            try:
                self.caption(lt.get("say") or "the latch first")
                return self.run_step(action)
            finally:
                self._restore_cur(saved)

        def _move_done(self, out: float) -> bool:
            ac = self.ac()
            goal, tol = float(ac["goal_m"]), float(ac.get("tol_m", 0.015))
            return out <= goal + tol if ac.get("close") else out >= goal - tol

        def _need(self, out: float) -> float:
            """The signed straight move along `dir` (negative: back toward the closed position)."""
            ac = self.ac()
            goal = float(ac["goal_m"])
            if ac.get("close"):
                return goal + float(ac.get("short_m", 0.003)) - out
            return goal + float(ac.get("over_m", 0.012)) - out

        def park(self) -> None:
            hold = getattr(self, "holding", None)
            if not hold:
                return Articulated.park(self)
            self.caption("observe: pole camera", cam="top")
            for side in ("left", "right"):
                if side == hold["side"]:
                    continue
                q = np.asarray(getattr(self.bench.refresh(), side).q)
                if np.max(np.abs(q - self.home)) > 0.02:
                    self.plan_and_go(side, self.home, label=f"park {side}")
            return None

        def let_go(self) -> None:
            """Open the held hand, straight up, park it."""
            hold = getattr(self, "holding", None)
            if not hold:
                return
            side = hold["side"]
            self.caption("let go of the held part", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, hold["open_q"], max_time=0.8)
            self.ex.settle(0.3)
            ck_r = {**self._ck(side, finger_q=hold["open_q"]), "ignore_env": "fingers"}
            ck_r.pop("dynamic", None)
            tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
            self.linear(side, tcp.translated(dz=float(hold.get("retreat_m", 0.08))), label="retreat from the held part", ck=ck_r)
            self.holding = None
            self.park()

        def hold_step(self, side: str, it, gp, end):
            """pull_step without the release: grasp, move along the line, keep the grasp."""
            from lab_autonomy.executor import StepResult   # noqa: PLC0415
            pose, q, pre, qp, yaw = gp
            oq = self.open_q(it)
            self.caption("knob: approach", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, oq, max_time=0.8)
            r = self.plan_and_go(side, qp, label="pre-grasp knob", ck=self._ck(side, finger_q=oq))
            if not r.ok:
                return r
            ck_d = {**self._ck(side, finger_q=oq), "ignore_env": "fingers"}
            ck_d.pop("dynamic", None)
            r = self.linear(side, pose, label="descend to knob", ck=ck_d)
            if not r.ok:
                return r
            self.ex.settle(0.1)
            half = self.true_width(it) / 2
            self.caption("knob: close")
            gr = self.ex.gripper(side, max(0.0, half - self.GRIP_PRELOAD), torque=self._grip_torque(), max_time=2.5,
                                 speed=0.02)
            self.note("close_knob", side=side, finger=round(float(gr.info.get("position", 0.0)), 4), expect=round(half, 4))
            self.caption("draw and hold")
            ck_p = {**self._ck(side), "ignore_env": "fingers"}
            ck_p.pop("dynamic", None)
            r = self.linear(side, end, label="draw and hold", ck=ck_p, payload=float(self.ac().get("load_kg", 1.0)))
            self.holding = {"side": side, "open_q": oq, "retreat_m": float(self.ac().get("retreat_m", 0.08))}
            if not r.ok:
                return r
            g = float(getattr(self.bench.refresh(), side).gripper.position)
            if g < half - self.GRIP_PRELOAD - 0.004:
                return StepResult(False, f"the knob slipped out of the fingers (fingers {2e3 * g:.0f} mm)")
            return r

        def step_done(self):
            if "articulated" in self.cur:
                cs, it = self.look("pick")
                if it is None:
                    return False, None
                return self._move_done(self.opening_of(it)), it
            return self.verify_place()

        def run(self, ex) -> dict:
            from lab_autonomy.transfer import Scene   # noqa: PLC0415
            self.ex = ex
            self.events = []
            self.scene = Scene()
            self.obstacles, self.held = [], None
            self.placed = {}
            self._gains = None
            action, self.next_action = self.next_action, None
            self.cur_action = action
            self.holding = None
            self.park()
            verdict = {"success": True, "reason": "", "attempts": 0}
            for i in range(len(self.steps)):
                self.use_step(i)
                done, got = self.step_done()
                if done and not (self.cur.get("articulated") or {}).get("hold"):
                    if got is not None and "articulated" not in self.cur:
                        self.placed[self.cur["target"]["name"]] = got
                    self.note("step_done_before", step=i, item=self.cur["target"]["name"])
                    continue
                self.caption(f"next: {self.cur.get('say') or 'the next step'}")
                verdict = self.run_step(action)
                verdict["step"] = i
                action = None
                if not verdict.get("success"):
                    break
            self.let_go()
            verdict["withheld_fired"] = list(self.withheld_fired)
            return verdict

        def run_step(self, action) -> dict:
            if "articulated" not in self.cur:
                return PickPlace.run_step(self, action)
            lt = self.cur.get("latch")
            if lt is not None and not getattr(self, "holding", None):
                # a latch holds the drawer shut: draw it first (or hold it drawn with one hand while the other pulls);
                # withheld in the mainline: the robot does not notice and stops
                if self.latch_engaged(lt):
                    if not self._allowed(lt["branch"], lt["why"]):
                        return {"success": False, "reason": lt["why"], "attempts": 0}
                    v = self.latch_step(lt, action)
                    self.note("latch_done", ok=bool(v.get("success")), reason=v.get("reason"))
                    if not v.get("success"):
                        return v
            ac = self.ac()
            retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                cs, it = self.look("pick")
                if it is None:
                    verdict["reason"] = "handle not seen by the pole camera"
                    if not self._allowed("look_again", verdict["reason"]):
                        break
                    cs, it = self.look("pick", widen=float(self.rc.get("wide_m", 0.04)))
                    if it is None:
                        break
                out = self.opening_of(it)
                self.note("handle_seen", attempt=attempt, item=it.as_dict(), opening=round(out, 4), close=bool(ac.get("close")))
                if self._move_done(out):
                    verdict = {"success": True, "reason": "", "attempts": attempt, "opening": round(out, 4)}
                    break
                need = self._need(out)
                self.obstacles = []
                side, gp, end = None, None, None
                held = (getattr(self, "holding", None) or {}).get("side")
                for s in sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1])):
                    if s == held:
                        continue
                    gp, end = self.pull_plan(s, it, need)
                    if gp is not None:
                        side = s
                        break
                if side is None:
                    verdict["reason"] = "no arm reaches the handle and the move"
                    break
                verdict["arm"] = side
                if ac.get("hold"):
                    r = self.hold_step(side, it, gp, end)
                    if r.ok:
                        verdict = {"success": True, "reason": "", "arm": side, "attempts": attempt, "held": True,
                                   "opening": round(out + math.copysign(abs(need), need), 4)}
                        break
                    self.let_go()
                    verdict["reason"] = r.reason
                    self.note("move_failed", reason=r.reason)
                    if attempt < retries and self._allowed("regrasp", r.reason):
                        continue
                    break
                r = self.pull_step(side, it, gp, end)
                self.park()
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.note("move_failed", reason=r.reason)
                    if attempt < retries and self._allowed("regrasp", r.reason):
                        continue
                    break
                cs, it2 = self.look("pick")
                got = self.opening_of(it2) if it2 is not None else None
                self.note("verify_opening", opening=None if got is None else round(got, 4), goal=float(ac["goal_m"]))
                if got is not None and self._move_done(got):
                    verdict = {"success": True, "reason": "", "arm": side, "attempts": attempt, "opening": round(got, 4)}
                    break
                verdict["reason"] = "the handle is not where the step leaves it (pole camera)"
                if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                    continue
                break
            return verdict

    return Sequence


def __getattr__(name):   # tasks.kit.articulated:Articulated / Hinged (lazy: the lab tree only on the box)
    if name == "Articulated":
        cls = make_articulated()
        globals()["Articulated"] = cls
        return cls
    if name == "Hinged":
        cls = make_hinged()
        globals()["Hinged"] = cls
        return cls
    if name == "Sequence":
        cls = make_sequence()
        globals()["Sequence"] = cls
        return cls
    raise AttributeError(name)
