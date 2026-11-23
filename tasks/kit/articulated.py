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
                   from the hinge out along the closed leaf's direction "leaf_dir" [dx, dy] stage)}"""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415
    PickPlace = _routine_base()
    from .routine import Cuboid   # noqa: PLC0415

    class Hinged(PickPlace):
        def hc(self) -> dict:
            return self.rc["hinged"]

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
            return ["kit:look_again", "kit:regrasp"]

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
                    arc.append(pk)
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
            self.linear(side, tcp.translated(dz=up), label="retreat from handle", ck=ck_d)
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


def __getattr__(name):   # tasks.kit.articulated:Articulated / Hinged (lazy: the lab tree only on the box)
    if name == "Articulated":
        cls = make_articulated()
        globals()["Articulated"] = cls
        return cls
    if name == "Hinged":
        cls = make_hinged()
        globals()["Hinged"] = cls
        return cls
    raise AttributeError(name)
