"""``mujoco`` backend: openyam_bench's server Backend contract on MuJoCo, for the P4a station built from OrbLang.

Same joint names, gains and semantics as the Isaac backend (openyam_bench/server/isaac.py, which the lab's eval
servers run): Anvil's MIT gains as the drive (arm kp/kd per joint; the gripper's motor gains through the rack pinion
on finger_joint1, finger_joint2 its mimic), position AND velocity targets (PhysX drive: kp (q* - q) + kd (dq* - dq)),
gravity compensation feed-forward (MuJoCo gravcomp = PhysX gravity-compensation forces), Anvil's closing feed-forward
on the gripper (openyam_bench.control.gripper.gripper_feedforward, the same function). Targets are applied exactly as
given: NO clamps, bounds, rate limits or e-stops (CONTRACT); the model has no joint ranges and no ctrl/force ranges.

One control tick = 1/240 s (description.control_hz = 240, as Isaac's physics_hz) = ContactModel.substeps MuJoCo steps.

Cameras: DEPTH ONLY by policy. The scripted routine perceives with depth from its own cameras (top + wrists), so
``read_camera(name, depth=True)`` renders a geometric depth image (MuJoCo's OpenGL renderer: EGL on GPU boxes, OSMesa
on CPU boxes; ``MUJOCO_GL``) and returns it with an all-zero placeholder ``rgb`` (the routine's deproject reads the
array's shape; nothing in its P4a path reads colours). ``read_camera(name, depth=False)`` raises Unsupported: RGB
frames for Jane, Jev or judges come from Isaac only (needs:[rgb] routes there). ``JH_MUJOCO_DEBUG_RGB=1`` enables a
debug-only RGB render for a human looking at a failure; rows record that it was on (exam runs never set it).

World API: the station's free bodies are props (``densetone``, ``sample_dish``; the boat is a machine, as in the
lab's Isaac stage where only /World/Props children with a rigid body root are props); ``world_spawn`` adds a body by
recompiling the model with MuJoCo's mjSpec (state preserved).
"""
from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass, field

import numpy as np

from openyam_bench.control.gripper import finger_gains, gripper_feedforward
from openyam_bench.geometry import Pose
from openyam_bench.server.backend import ArmCommand, Backend, JointReading, PropSpec, Unsupported
from openyam_bench.types import CameraFrame, PropState

from . import model as M

log = logging.getLogger("jh.sim.mujoco")

SIDE_PREFIX = {"left": "bench/left_arm/follower_l_", "right": "bench/right_arm/follower_r_"}
PROPS = {"densetone": M.BALL, "sample_dish": M.DISH}  # world props (Isaac: /World/Props children with a rigid root)
USD_BODY = {"/World/Props/densetone": M.BALL, "/World/Props/sample_dish": M.DISH,
            "/World/Props/alumina_boat_crucible/body": M.BOAT, "/World/Props/alumina_boat_crucible": M.BOAT}
MACHINES = {  # machine.list: id -> (body, affordance site prefix)
    "alumina_boat_crucible": (M.BOAT, "alumina_boat_crucible/", "body/"),
    "sample_dish": (M.DISH, "sample_dish/", ""),
    "bench_mobile_3": ("bench_mobile_3", None, "body/"),
}


def _xyzw(q_wxyz) -> np.ndarray:
    w, x, y, z = q_wxyz
    return np.array([x, y, z, w], float)


def _wxyz(q_xyzw) -> np.ndarray:
    x, y, z, w = q_xyzw
    return np.array([w, x, y, z], float)


@dataclass
class _Arm:
    side: str
    qadr: np.ndarray = field(default_factory=lambda: np.zeros(6, int))
    vadr: np.ndarray = field(default_factory=lambda: np.zeros(6, int))
    act: np.ndarray = field(default_factory=lambda: np.zeros(6, int))
    g_qadr: int = 0
    g_vadr: int = 0
    g2_qadr: int = 0
    g2_vadr: int = 0
    g_act: int = 0
    kp: np.ndarray = field(default_factory=lambda: np.zeros(6))
    kd: np.ndarray = field(default_factory=lambda: np.zeros(6))
    grip_kp: float = 0.0
    grip_kd: float = 0.0
    hand_body: int = 0
    effort_mode: bool = False


class MuJoCoBackend(Backend):
    kind = "mujoco"
    capabilities = frozenset({"sim", "world", "depth", "effort", "velocity"})

    def __init__(self, description, *, scene_xml=None, params: dict | None = None, overrides: dict | None = None,
                 contact: M.ContactModel | None = None, physics_hz: float = 240.0, start_q: np.ndarray | None = None,
                 actuators: str = "ideal"):
        super().__init__(description)
        if actuators not in M.ACTUATORS:
            raise ValueError(f"actuators {actuators!r}: one of {M.ACTUATORS}")
        # D103, opt-in: "recorded" = the motors' recorded torque ceilings (model.RECORDED_CEILING) on the joints' total
        # actuator torque; the velocity target and the gripper's closing feed-forward then go into the actuator's
        # target (kp (q* + kd dq*/kp - q) = kp (q* - q) + kd dq*) so the ceiling bounds the motor's whole MIT torque, as
        # the lab's Isaac server does. "ideal" = exactly as before.
        self.actuators = actuators
        self.scene_xml, self.params, self.overrides = scene_xml, params, overrides
        self.contact = contact or M.ContactModel()
        description.control_hz = physics_hz
        if abs(self.contact.timestep * self.contact.substeps - 1.0 / physics_hz) > 1e-9:
            raise ValueError(f"timestep {self.contact.timestep} x {self.contact.substeps} != 1/{physics_hz}")
        self.start_q = start_q
        self._t = 0.0
        self._cmd: dict[str, ArmCommand] = {}
        self._arms: dict[str, _Arm] = {}
        self._renderer = None
        self._depth_cache: dict = {}
        self._spawned: list[dict] = []
        self._spawned_names: dict[str, str] = {}
        self.debug_rgb = os.environ.get("JH_MUJOCO_DEBUG_RGB") == "1"
        self.stats = {"steps": 0, "step_wall_s": 0.0, "renders": 0, "render_wall_s": 0.0, "rgb_refused": 0, "recompiles": 0}
        self.seed = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        import mujoco

        self._mj = mujoco
        t0 = time.monotonic()
        d = self.description
        # cameras at the description's optical frames: wrists in the hand link, the top camera in the bench world frame
        # (= the bracket body: Anvil's robot_mount), as the Isaac backend's _align_camera puts them
        self._cams = {}
        for name, cd in d.cameras.items():
            side = "l" if "_l_" in cd.mount else "r"
            mount = "bench/bracket/bracket" if cd.mount in ("world", "bracket", "") else f"bench/{'left' if side == 'l' else 'right'}_arm/follower_{side}_hand"
            Tm = Pose.from_list(cd.mount_pose).matrix if cd.mount_pose else np.eye(4)
            cd.width, cd.height = int(cd.width or 640), int(cd.height or 480)
            self._cams[name] = (mount, Tm, cd.width, cd.height, float(cd.hfov_deg))
        self._build()
        # bench frame = the bracket body in the lab (Isaac: _init_frame, the /World/Bench/bracket prim), cart DR included
        S = self._body_pose_lab("bench/bracket/bracket")
        self._stage_T_world, self._world_T_stage = S, np.linalg.inv(S)
        d.stage_from_world = Pose.from_matrix(S).to_list()
        self._init_arms()
        q0 = self.start_q
        for side in ("left", "right"):
            a = d.arms[side]
            self.set_joint_state(side, np.asarray(q0 if q0 is not None else a.home, float), float(a.home_gripper if q0 is None else 0.0))
        self._prop_initial = {n: self._body_pose_lab(b) for n, b in PROPS.items()}
        log.info("mujoco backend up in %.2f s: %s bodies, %s geoms, dt %.6f x %d, scene %s", time.monotonic() - t0, self.m.nbody,
                 self.m.ngeom, self.m.opt.timestep, self.contact.substeps, self.meta["scene_sha256"][:12])

    def _build(self, keep_state: bool = False) -> None:
        mj = self._mj
        b = M.build(self.scene_xml, self.params, self.overrides, self.contact, cameras=self._cams, extra_bodies=self._spawned,
                    actuators=self.actuators)
        old = (self.m, self.data) if keep_state else None
        self.built, self.m, self.meta = b, b.model, b.meta
        self.data = mj.MjData(self.m)
        if old is not None:  # copy the state of every joint that existed before (spawned bodies come last)
            m0, d0 = old
            self.data.qpos[:m0.nq] = d0.qpos
            self.data.qvel[:m0.nv] = d0.qvel
            self.data.ctrl[:m0.nu] = d0.ctrl
            self.data.qfrc_applied[:m0.nv] = d0.qfrc_applied
            self.data.time = d0.time
            self.stats["recompiles"] += 1
        else:
            # qpos0 = the compiled body poses (the episode's DR placements). NOT Orb's "initial" keyframe: it holds the
            # NOMINAL free-body poses and would undo the dish / boat / ball DR (the arms are set to home in start())
            mj.mj_resetData(self.m, self.data)
            self._qpos0 = self.data.qpos.copy()
        mj.mj_forward(self.m, self.data)
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
        self._depth_cache.clear()

    def _init_arms(self) -> None:
        mj, m = self._mj, self.m
        for side, pre in SIDE_PREFIX.items():
            a = _Arm(side)
            for k in range(6):
                j = mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, f"{pre}joint{k + 1}")
                a.qadr[k], a.vadr[k] = m.jnt_qposadr[j], m.jnt_dofadr[j]
                a.act[k] = mj.mj_name2id(m, mj.mjtObj.mjOBJ_ACTUATOR, f"{pre}joint{k + 1}")
            j1 = mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, f"{pre}finger_joint1")
            j2 = mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, f"{pre}finger_joint2")
            a.g_qadr, a.g_vadr = m.jnt_qposadr[j1], m.jnt_dofadr[j1]
            a.g2_qadr, a.g2_vadr = m.jnt_qposadr[j2], m.jnt_dofadr[j2]
            a.g_act = mj.mj_name2id(m, mj.mjtObj.mjOBJ_ACTUATOR, f"{pre}finger_joint1")
            a.hand_body = mj.mj_name2id(m, mj.mjtObj.mjOBJ_BODY, f"{pre}hand")
            dd = self.description.arms[side]
            a.kp, a.kd = np.asarray(dd.kp[:6], float), np.asarray(dd.kd[:6], float)
            a.grip_kp, a.grip_kd = finger_gains(dd.kp[6], dd.kd[6], dd.gripper.m_per_rad)
            # the drive = the description's gains (as Isaac's set_dof_gains), whatever the MJCF says
            for k in range(6):
                self._set_gains(a.act[k], a.kp[k], a.kd[k])
            self._set_gains(a.g_act, a.grip_kp, a.grip_kd)
            self._arms[side] = a
            hb = self._body_pose_lab(f"{pre}hand")
            log.info("%s arm: hand at lab %s", side, np.round(hb[:3, 3], 4).tolist())
        self._link0 = {s: self._to_world(self._body_pose_lab(f"{p}link0")) for s, p in SIDE_PREFIX.items()}
        for s in ("left", "right"):
            self.description.arms[s].base_pose = self._link0[s].to_list()

    def _set_gains(self, act: int, kp: float, kd: float) -> None:
        m = self.m
        m.actuator_gainprm[act, 0] = kp
        m.actuator_biasprm[act, 0:3] = [0.0, -kp, -kd]

    def close(self) -> None:
        if self._renderer is not None:
            try:
                self._renderer.close()
            except Exception:  # noqa: BLE001
                pass
            self._renderer = None

    # ------------------------------------------------------------------ frames
    def _body_pose_lab(self, body) -> np.ndarray:
        mj = self._mj
        i = body if isinstance(body, (int, np.integer)) else mj.mj_name2id(self.m, mj.mjtObj.mjOBJ_BODY, body)
        T = np.eye(4)
        T[:3, :3] = self.data.xmat[i].reshape(3, 3)
        T[:3, 3] = self.data.xpos[i]
        return T

    def _to_world(self, T_lab: np.ndarray) -> Pose:
        return Pose.from_matrix(self._world_T_stage @ T_lab)

    def _to_lab(self, pose: Pose) -> np.ndarray:
        return self._stage_T_world @ pose.matrix

    # ------------------------------------------------------------------ time / joints
    def now(self) -> float:
        return self._t

    def read(self) -> dict[str, JointReading]:
        d = self.data
        out = {}
        for side, a in self._arms.items():
            q = d.qpos[a.qadr].astype(float).copy()
            dq = d.qvel[a.vadr].astype(float).copy()
            # motor torque = drive + feed-forward (velocity target, gravity compensation): what the Isaac backend's
            # projected joint forces report (at rest ~ the gravity torque; robots/lab_autonomy/capacity.py)
            tau = (d.actuator_force[a.act] + d.qfrc_applied[a.vadr] + d.qfrc_gravcomp[a.vadr]).astype(float)
            gf = float(d.actuator_force[a.g_act] + d.qfrc_applied[a.g_vadr])
            if self.actuators == "recorded":   # the motor's torque as delivered (actuator + gravity comp., bounded)
                tau = (d.qfrc_actuator[a.vadr] + d.qfrc_applied[a.vadr]).astype(float)
                gf = float(d.qfrc_actuator[a.g_vadr] + d.qfrc_applied[a.g_vadr])
            gt = gf * self.description.arms[side].gripper.m_per_rad
            out[side] = JointReading(q, dq, tau, float(d.qpos[a.g_qadr]), float(d.qvel[a.g_vadr]), gt)
        return out

    def write(self, commands: dict[str, ArmCommand]) -> None:
        self._cmd = commands

    def _apply(self) -> None:
        d = self.data
        d.qfrc_applied[:] = 0.0
        for side, a in self._arms.items():
            c = self._cmd.get(side)
            if c is None:
                continue
            if c.mode == "effort" and c.tau is not None:
                if not a.effort_mode:
                    for k in range(6):
                        self._set_gains(a.act[k], 0.0, 0.0)
                    a.effort_mode = True
                d.ctrl[a.act] = d.qpos[a.qadr]
                if self.actuators == "recorded":   # commanded torque + gravity comp. within the ceiling
                    lim = np.array([M.RECORDED_CEILING[k + 1] for k in range(6)])
                    g = d.qfrc_gravcomp[a.vadr]
                    d.qfrc_applied[a.vadr] += np.clip(np.asarray(c.tau, float) + g, -lim, lim) - np.clip(g, -lim, lim)
                else:
                    d.qfrc_applied[a.vadr] += np.asarray(c.tau, float)
            else:
                if a.effort_mode:
                    for k in range(6):
                        self._set_gains(a.act[k], a.kp[k], a.kd[k])
                    a.effort_mode = False
                d.ctrl[a.act] = np.asarray(c.q, float)  # exactly as given
                if self.actuators == "recorded":   # the velocity target inside the actuator (bounded with it)
                    d.ctrl[a.act] += a.kd * np.asarray(c.dq, float) / a.kp
                else:
                    d.qfrc_applied[a.vadr] += a.kd * np.asarray(c.dq, float)  # PhysX drive velocity target: kd * dq*
            d.ctrl[a.g_act] = float(c.gripper_q)
            g = self.description.arms[side].gripper
            ff = gripper_feedforward(float(d.qpos[a.g_qadr]), float(c.gripper_q), float(c.gripper_torque), g.force_per_torque,
                                     g.error_threshold)
            if self.actuators == "recorded" and a.grip_kp > 0:
                d.ctrl[a.g_act] += ff / a.grip_kp
            else:
                d.qfrc_applied[a.g_vadr] += ff

    def tick(self) -> None:
        mj = self._mj
        self._apply()
        t0 = time.perf_counter()
        for _ in range(self.contact.substeps):
            mj.mj_step(self.m, self.data)
        self.stats["step_wall_s"] += time.perf_counter() - t0
        self.stats["steps"] += self.contact.substeps
        self._t += self.dt
        self._depth_cache.clear()
        if not np.isfinite(self.data.qpos).all():
            log.error("non-finite MuJoCo state at t=%.3f", self._t)

    def set_joint_state(self, side: str, q: np.ndarray, gripper_q: float) -> None:
        mj, d, a = self._mj, self.data, self._arms[side]
        d.qpos[a.qadr] = np.asarray(q, float)
        d.qpos[a.g_qadr] = d.qpos[a.g2_qadr] = float(gripper_q)
        d.qvel[a.vadr] = 0.0
        d.qvel[a.g_vadr] = d.qvel[a.g2_vadr] = 0.0
        d.ctrl[a.act] = np.asarray(q, float)
        d.ctrl[a.g_act] = float(gripper_q)
        mj.mj_forward(self.m, d)
        self._depth_cache.clear()

    def tcp_world(self, side: str, q: np.ndarray) -> Pose | None:
        return None  # model FK, as Isaac (its tcp_world is None too)

    # ------------------------------------------------------------------ cameras
    def render(self) -> None:
        """Nothing to do: cameras render on read (no RTX pipeline to pump)."""

    def _ensure_renderer(self):
        if self._renderer is None:
            mj = self._mj
            w = max(c[2] for c in self._cams.values())
            h = max(c[3] for c in self._cams.values())
            self._renderer = mj.Renderer(self.m, height=h, width=w)
            # what a camera sees: visual geoms (group 0-2) only; never sites (affordance frames are 1 cm marker
            # spheres in MuJoCo's default render: in a depth image they look like balls in the boat), never colliders
            opt = mj.MjvOption()
            opt.sitegroup[:] = 0
            opt.geomgroup[:] = [1, 1, 1, 0, 0, 0]
            for f in ("mjVIS_JOINT", "mjVIS_ACTUATOR", "mjVIS_CAMERA", "mjVIS_LIGHT", "mjVIS_COM", "mjVIS_CONTACTPOINT",
                      "mjVIS_CONTACTFORCE", "mjVIS_CONSTRAINT", "mjVIS_TENDON", "mjVIS_INERTIA", "mjVIS_PERTFORCE", "mjVIS_PERTOBJ"):
                opt.flags[getattr(mj.mjtVisFlag, f)] = 0
            self._scene_opt = opt
        return self._renderer

    def read_camera(self, name: str, depth: bool = False) -> CameraFrame:
        if name not in self._cams:
            raise KeyError(name)
        if not depth and not self.debug_rgb:
            self.stats["rgb_refused"] += 1
            raise Unsupported("mujoco renders no RGB for policies, Jane, Jev or judges (needs:[rgb] -> isaac); depth=True only")
        key = (name, bool(depth))
        if key in self._depth_cache:  # paused twin, same state: the same image (Isaac's FRESH_DISCARD re-reads cost nothing)
            return self._depth_cache[key]
        mount, T, w, h, _ = self._cams[name]
        r = self._ensure_renderer()
        t0 = time.perf_counter()
        cam = f"jh/{name}"
        dep = None
        if depth:
            r.enable_depth_rendering()
            r.update_scene(self.data, camera=cam, scene_option=self._scene_opt)
            dep = np.asarray(r.render(), dtype=np.float32)[:h, :w].copy()
            r.disable_depth_rendering()
            dep[dep >= 0.99 * 20.0] = np.inf  # beyond the far plane: no return (Isaac: inf)
        if self.debug_rgb and not depth:
            r.update_scene(self.data, camera=cam, scene_option=self._scene_opt)
            rgb = np.asarray(r.render(), dtype=np.uint8)[:h, :w].copy()
        else:
            rgb = np.zeros((h, w, 3), np.uint8)  # placeholder: depth-only backend
        self.stats["renders"] += 1
        self.stats["render_wall_s"] += time.perf_counter() - t0
        cid = self._mj.mj_name2id(self.m, self._mj.mjtObj.mjOBJ_CAMERA, cam)
        Tc = np.eye(4)
        Tc[:3, :3] = self.data.cam_xmat[cid].reshape(3, 3) @ np.diag([1.0, -1.0, -1.0])  # MuJoCo cam -> optical
        Tc[:3, 3] = self.data.cam_xpos[cid]
        fr = CameraFrame(name=name, t=self._t, rgb=rgb, depth=dep, K=self.description.cameras[name].intrinsics, pose=self._to_world(Tc))
        self._depth_cache[key] = fr
        return fr

    def add_camera(self, cd) -> None:
        raise Unsupported("mujoco: the robot's own cameras only (top, wrist_l, wrist_r); policy/referee views are Isaac's")

    # ------------------------------------------------------------------ world
    def _free_adr(self, body: str) -> tuple[int, int]:
        mj = self._mj
        b = mj.mj_name2id(self.m, mj.mjtObj.mjOBJ_BODY, body)
        if b < 0:
            raise KeyError(body)
        j = self.m.body_jntadr[b]
        if j < 0 or self.m.jnt_type[j] != mj.mjtJoint.mjJNT_FREE:
            raise LookupError(f"{body} is static")
        return int(self.m.jnt_qposadr[j]), int(self.m.jnt_dofadr[j])

    def body_state(self, body: str) -> PropState:
        mj = self._mj
        i = mj.mj_name2id(self.m, mj.mjtObj.mjOBJ_BODY, body)
        T = self._body_pose_lab(i)
        v = np.zeros(6)
        mj.mj_objectVelocity(self.m, self.data, mj.mjtObj.mjOBJ_BODY, i, v, 0)  # [ang, lin] at the body frame, world-aligned
        Rw = self._world_T_stage[:3, :3]
        return PropState(body, "body", self._to_world(T), Rw @ v[3:], Rw @ v[:3], {"body": body})

    def world_list(self) -> list[PropState]:
        out = []
        for name, body in {**PROPS, **self._spawned_names}.items():
            s = self.body_state(body)
            out.append(PropState(name, "usd" if name in PROPS else "box", s.pose, s.linear_velocity, s.angular_velocity,
                                 {"path": f"/World/Props/{name}", "body": body}))
        return out

    def world_spawn(self, spec: PropSpec) -> PropState:
        if spec.name in PROPS or spec.name in self._spawned_names:
            raise ValueError(f"prop {spec.name!r} exists")
        if spec.kind != "box":
            raise Unsupported(f"mujoco world_spawn: kind {spec.kind!r} not ported (box only)")
        T = self._to_lab(Pose.from_list(spec.pose))
        self._spawned.append({"name": f"spawn/{spec.name}", "size": list(spec.size), "pos": T[:3, 3].tolist(),
                              "quat": M._quat_of(T[:3, :3]).tolist(), "mass": float(spec.mass), "friction": float(spec.friction)})
        self._spawned_names[spec.name] = f"spawn/{spec.name}"
        self._build(keep_state=True)
        self._init_arms()
        return self.body_state(f"spawn/{spec.name}")

    def world_remove(self, name: str) -> None:
        if name not in self._spawned_names:
            raise Unsupported("mujoco world_remove: spawned props only")
        body = self._spawned_names.pop(name)
        self._spawned = [s for s in self._spawned if s["name"] != body]
        self._build(keep_state=True)
        self._init_arms()

    def world_set_pose(self, name: str, pose: Pose) -> None:
        body = PROPS.get(name) or self._spawned_names.get(name) or name
        self.set_body_pose_lab(body, self._to_lab(pose))

    def set_body_pose_lab(self, body: str, T: np.ndarray) -> None:
        qa, va = self._free_adr(body)
        d = self.data
        d.qpos[qa:qa + 3] = T[:3, 3]
        d.qpos[qa + 3:qa + 7] = M._quat_of(T[:3, :3])
        d.qvel[va:va + 6] = 0.0
        self._mj.mj_forward(self.m, d)
        self._depth_cache.clear()

    def set_body_velocity(self, body: str, linear_world=None, angular_world=None) -> dict:
        """An external bump (chaos): the free body's velocity, bench world frame, as PhysX set_velocities (COM linear,
        world angular). MuJoCo's free joint: linear of the body origin (world), angular in the body frame."""
        qa, va = self._free_adr(body)
        Rw = self._stage_T_world[:3, :3]
        lv = Rw @ np.asarray(linear_world if linear_world is not None else [0, 0, 0], float)
        av = Rw @ np.asarray(angular_world if angular_world is not None else [0, 0, 0], float)
        mj = self._mj
        i = mj.mj_name2id(self.m, mj.mjtObj.mjOBJ_BODY, body)
        R = self.data.xmat[i].reshape(3, 3)
        com = self.data.xipos[i] - self.data.xpos[i]
        self.data.qvel[va:va + 3] = lv - np.cross(av, com)  # origin velocity from the COM velocity
        self.data.qvel[va + 3:va + 6] = R.T @ av
        mj.mj_forward(self.m, self.data)
        return {"body": body, "linear_stage": lv.tolist(), "angular_stage": av.tolist()}

    def world_reset(self) -> None:
        for name, T in self._prop_initial.items():
            self.set_body_pose_lab(PROPS[name], T)

    # ------------------------------------------------------------------ machines (lab_autonomy.machines' machine.list)
    def machines(self) -> list[dict]:
        mj, m = self._mj, self.m
        out = []
        for mid, (body, site_prefix, key_prefix) in MACHINES.items():
            affs = {}
            if site_prefix:
                for s in range(m.nsite):
                    n = mj.mj_id2name(m, mj.mjtObj.mjOBJ_SITE, s) or ""
                    if n.startswith(site_prefix):
                        T = np.eye(4)
                        T[:3, :3] = self.data.site_xmat[s].reshape(3, 3)
                        T[:3, 3] = self.data.site_xpos[s]
                        affs[key_prefix + n[len(site_prefix):]] = {"T_world": (self._world_T_stage @ T).round(6).tolist()}
            else:  # static bench: its body frame (MuJoCo keeps it static; Isaac: a braked 117 kg body, drift ~0.2 mm)
                affs[key_prefix + "origin"] = {"T_world": (self._world_T_stage @ self._body_pose_lab(body)).round(6).tolist()}
            out.append({"id": mid, "root": body, "state": {}, "affordances": affs, "joints": {}})
        return out

    # ------------------------------------------------------------------ sim
    def reset(self, seed: int | None = None) -> None:
        self.seed = seed
        self.world_reset()

    def info(self) -> dict:
        return {"backend": "mujoco", "mujoco": self._mj.__version__, "scene_sha256": self.meta["scene_sha256"],
                "contact_model": self.meta["contact_model"], "applied": self.meta["applied"], "stats": dict(self.stats),
                "debug_rgb": self.debug_rgb, "gl": os.environ.get("MUJOCO_GL")}
