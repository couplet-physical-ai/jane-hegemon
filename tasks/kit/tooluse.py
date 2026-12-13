"""Tool use for the task kit (D99 family 5): a real tool the hand picks up by its handle and acts THROUGH.

The tool is an ordinary dynamic Orb item (`body = "dynamic"`), a rigid assembly of box colliders authored in scene.orb
with this module's builders. Nothing attaches it to the hand: the gripper's two pads hold its handle by contact and
friction, as they hold any item, and the effect on the world (the part moving) comes only from contact between the
tool's head and the part. No kinematic attachment, no joint between hand and tool, no limits anywhere.

Tools (faithfulness on the GPU world, Nov 23; numbers in tasks/README.md "Era 2 family 5"):
- **rake / pusher** (`rake()`): a flat aluminium shaft, a plastic head plate with two short tines at the far end and a
  wooden grip post standing on the near end. The post is the handle: 16 mm thick along the shaft, 44 mm across, 50 mm
  tall, so a top-down grasp closes ALONG the shaft. That grasp is the stability answer: a load on the head (the pull,
  the push, the tool's own weight) makes a moment about the axis across the shaft, which then lies in the pads' plane
  and is carried by the pads' normal forces (the post tilting between them has to push a finger open against the
  gripper's 23 N squeeze), not by the pads' torsional friction, which is what a grasp closing across the shaft has
  (era2-insert's pin turned in the grip under an edge load; the lab's caliper drooped 7-15 deg in its beam pinch). The
  pull's own force is along the closing axis, carried by the far pad's normal force (form closure).
- **tongs** (`tongs()`): two leaves joined at the back by a revolute joint with a return spring (a joint drive with
  stiffness), squeezed shut by the gripper on the leaves' pads. Builder + physics check only (tasks/kit/tooluse_phys.py);
  no teacher yet.
- **spatula** (`spatula()`): a thin blade (2 mm, chamfered front) on a handle post, for lifting a flat rigid part off
  the bench. Builder only; no teacher yet.
- **screwdriver**: needs a helical coupling of the screw (rotation <-> advance). Checked in tooluse_phys.py (PhysX's
  rack-and-pinion joint and the articulation mimic joint); see the README for the verdict.
- caliper (the lab's P3, gpu-campaign.md) and scissors (cutting is not simulable faithfully): not built (NO-GO).

routine_cfg (the teacher, `ToolUse`, a PickPlace):

    "target": the part {name, size [x, y, z], mass, mu, faces},
    "pick":   where the part is looked for (out of the arm's reach for "pull"),
    "place":  where it must end (the goal; out of reach for "push"); `place_check` optional,
    "tool": {"name": <the tool's Orb item>, "mode": "pull" | "push",
             "home": {"center": [x, y], "half": [hx, hy], "surface_z", "yaw_deg"}   # the tool's rest spot (looked over)
             "post": [across, along, top above the support] (the handle post as the pole camera sees it),
             "reach": post centre -> head plate centre along the shaft (m), "head_t": plate thickness, "head_w": width,
             "head_bottom": the head's lowest point below the post top (m),
             "grip_depth": 0.025, "clear_m": 0.008 (the head above the support during the stroke),
             "behind_m": 0.025 (the head set down this far beyond the part's face), "over_m": 0.0 (stroke past the goal),
             "lift_m": 0.06, "mass": the tool's mass, "goal_xy": [x, y] (the part's goal centre, stage)}
    "movable": [<the tool's name>, ...] (never in the collision map: perceived)

The teacher (and the mainline: the stroke is the task's own skill, never withheld): look at `pick` for the part; look
at the tool's rest and find the grip post (its top face); grasp it top-down closing along the shaft; lift; carry the
tool level to above the stroke's start (the head `behind_m` beyond the part's far face for a pull, short of its near
face for a push), turned to the stroke's direction (`stroke_yaw_deg`, default the rest's yaw); lower the head to
`clear_m` above the support; stroke straight along the shaft (pull: toward the robot; push: away) by the distance that
brings the part's centre to `goal_xy`; lift; carry the tool back over its rest; set it down; let go; look at `place`
for the part. One straight-line stroke, position controlled: no force threshold is used (the GPU finger pads chatter
2-5 N a frame). Every move with the tool is a straight line (the shaft and head are not in the planner's attached
model); the arm is chosen by offline IK of the grasp, the stroke's four poses and the set-down before anything moves.

Challenges (withheld in the mainline, restored by the supervisor's decision: `BRANCHES`; a plain re-run hits the same
stop, so a challenge cell is headroom only if the decision is the right one):
- `kit:find_tool` (REPLAN_TO_OBSERVED): the tool is not on its rest (layout: it lies elsewhere on the bench, turned)
  -> look over `tool.search`, grasp it where it lies, use it, and set it down on its rest;
- `kit:reach_behind` (REPLAN_TO_OBSERVED): something stands right behind the part (a pull) or right in front of it (a
  push), inside the room the head needs to be set down -> set the head down beyond that item and move both (the
  stroke lengthened by the gap between them).

Referee kinds (tasks.kit.gt dispatches here): `tool_home` = the tool back on its rest: its origin in `region`, its yaw
within `yaw_tol_deg` of `yaw_deg`, flat (tilt <= `max_tilt_deg`), at rest and released. The part's own checks are the
usual in_region / upright / at_rest / not_lifted (a part that was raked is never carried).
"""
from __future__ import annotations

import math

# ------------------------------------------------------------------------------------------------ geometry (pure)
AL, ABS, WOOD, RUBBER, STEEL = 2700.0, 1050.0, 700.0, 1100.0, 7850.0


def _box(size, at, color, density=0.0, collide=True, cm=""):
    return {"size": [float(v) for v in size], "at": [float(v) for v in at], "color": color, "density": float(density),
            "collide": bool(collide), "cm": cm}


def mass_props(boxes: list[dict]) -> dict:
    """Mass, centre of mass and inertia (about the COM, part frame axes) of the boxes with a density."""
    m = sum(b["density"] * b["size"][0] * b["size"][1] * b["size"][2] for b in boxes)
    if m <= 0:
        raise ValueError("no mass")
    c = [sum(b["density"] * b["size"][0] * b["size"][1] * b["size"][2] * b["at"][k] for b in boxes) / m for k in range(3)]
    ixx = iyy = izz = ixy = ixz = iyz = 0.0
    for b in boxes:
        mi = b["density"] * b["size"][0] * b["size"][1] * b["size"][2]
        if mi <= 0:
            continue
        sx, sy, sz = b["size"]
        dx, dy, dz = (b["at"][k] - c[k] for k in range(3))
        ixx += mi * (sy * sy + sz * sz) / 12 + mi * (dy * dy + dz * dz)
        iyy += mi * (sx * sx + sz * sz) / 12 + mi * (dx * dx + dz * dz)
        izz += mi * (sx * sx + sy * sy) / 12 + mi * (dx * dx + dy * dy)
        ixy -= mi * dx * dy
        ixz -= mi * dx * dz
        iyz -= mi * dy * dz
    return {"mass": m, "com": c, "inertia": [ixx, iyy, izz, ixy, ixz, iyz]}


def rake(*, reach: float = 0.26, head_w: float = 0.12, head_h: float = 0.055, head_t: float = 0.004,
         shaft: tuple = (0.016, 0.008), post: tuple = (0.016, 0.044, 0.050), tine_l: float = 0.025, tine_h: float = 0.03,
         grip_color: str = "#c98a2e", metal: str = "#aeb3b8", head_color: str = "#2b2d30", tag: bool = True,
         tines: bool = True) -> dict:
    """A shelf rake / pusher in its own frame: x along the shaft toward the head, z up, origin on the support plane
    under the grip post's centre (the layout's `at` z = the support's top). Every part is a box (box-mesh looks).
    Returns {"boxes", "post_top", "reach", "head_t", "head_w", "head_bottom", "face_pull" (the head's inner face, x),
    "face_push" (its outer face, x), mass props}."""
    sw, st = shaft
    px, py, ph = post
    zs = head_h                       # the shaft's underside: the head plate and the foot stand it level
    tail = 0.03
    b = [
        _box([reach + tail, sw, st], [(reach - tail) / 2, 0, zs + st / 2], metal, AL * 0.35, cm="shaft (aluminium channel)"),
        _box([head_t, head_w, zs + st], [reach, 0, (zs + st) / 2], head_color, ABS, cm="head plate"),
        _box([0.03, 0.03, zs], [-tail / 2, 0, zs / 2], "#1c1c1c", RUBBER * 0.3, cm="foot (rubber, hollow)"),
        _box([px, py, ph], [0, 0, zs + st + ph / 2], grip_color, WOOD, cm="grip post (lacquered beech)"),
    ]
    if tines:   # two short tines inside the head plate's ends (a rake); without them, a flat pusher plate
        for sy in (-1, 1):   # inserted after the head plate: the tine at +y first
            b.insert(2, _box([tine_l, 0.004, tine_h], [reach - head_t / 2 - tine_l / 2, sy * (head_w / 2 - 0.002), tine_h / 2],
                             head_color, ABS, cm="tine"))
    if tag:   # a printed asset tag on the post's two broad faces and a scale on the shaft (looks only)
        for s in (1, -1):
            b.append(_box([0.0006, 0.034, 0.022], [s * (px / 2 + 0.0003), 0, zs + st + ph * 0.42], "#f2f0e8", collide=False,
                          cm="asset tag"))
            b.append(_box([0.0004, 0.026, 0.003], [s * (px / 2 + 0.0007), 0, zs + st + ph * 0.42 + 0.005], "#151515",
                          collide=False, cm=""))
            b.append(_box([0.0004, 0.018, 0.003], [s * (px / 2 + 0.0007), 0, zs + st + ph * 0.42 - 0.002], "#151515",
                          collide=False, cm=""))
        for k in range(8):
            b.append(_box([0.0012, 0.006 if k % 2 else 0.01, 0.0004], [0.04 + 0.025 * k, -sw / 2 + 0.003, zs + st + 0.0002],
                          "#151515", collide=False, cm="scale" if k == 0 else ""))
    g = {"boxes": b, "post_top": zs + st + ph, "reach": reach, "head_t": head_t, "head_w": head_w,
         "head_bottom": zs + st + ph, "face_pull": reach - head_t / 2, "face_push": reach + head_t / 2,
         "post": [py, px, zs + st + ph], "shaft_top": zs + st}
    g.update(mass_props(b))
    return g


def tongs(*, length: float = 0.16, leaf_w: float = 0.012, leaf_t: float = 0.003, open_deg: float = 12.0,
          pad: tuple = (0.03, 0.006), color: str = "#b9bec4") -> dict:
    """Spring tongs as two leaves (separate dynamic bodies) joined at the back: each leaf in its own frame, x from the
    hinge to the tip, origin at the hinge. Returns {"leaf": boxes, "hinge_gap", "open_deg", mass props of one leaf}.
    The hinge is a revolute joint with a return spring (tooluse_phys.py checks it on the GPU world); the gripper
    squeezes the leaves' grip pads (`pad` = [length along the leaf, thickness]) to close the tips."""
    b = [_box([length, leaf_w, leaf_t], [length / 2, 0, 0], color, STEEL, cm="leaf (stainless strip)"),
         _box([pad[0], leaf_w, pad[1]], [length * 0.45, 0, pad[1] / 2 + leaf_t / 2], "#2b2d30", RUBBER, cm="grip pad"),
         _box([0.008, leaf_w, 0.004], [length - 0.004, 0, -0.002 - leaf_t / 2], color, STEEL, cm="tip")]
    g = {"leaf": b, "length": length, "open_deg": open_deg, "hinge_gap": leaf_t}
    g.update(mass_props(b))
    return g


def spatula(*, blade: tuple = (0.10, 0.07, 0.002), neck: float = 0.10, post: tuple = (0.016, 0.044, 0.05),
            chamfer_l: float = 0.012, color: str = "#c3c7cb") -> dict:
    """A spatula in its own frame: x toward the blade's front edge, origin on the support under the grip post. The
    blade lies flat on the support; its front `chamfer_l` is a thinner step (1 mm) that slides under a flat part."""
    bl, bw, bt = blade
    px, py, ph = post
    nh = 0.03
    b = [_box([bl - chamfer_l, bw, bt], [neck + (bl - chamfer_l) / 2, 0, bt / 2], color, STEEL, cm="blade"),
         _box([chamfer_l, bw, bt / 2], [neck + bl - chamfer_l / 2, 0, bt / 4], color, STEEL, cm="blade front (thin)"),
         _box([neck, 0.012, 0.004], [neck / 2, 0, nh], color, STEEL, cm="neck"),
         _box([0.006, 0.012, nh], [neck - 0.003, 0, nh / 2], color, STEEL, cm="neck step"),
         _box([0.03, 0.03, nh], [0, 0, nh / 2], "#1c1c1c", RUBBER * 0.3, cm="foot"),
         _box([px, py, ph], [0, 0, nh + 0.002 + ph / 2], "#2f5f8a", WOOD, cm="grip post")]
    g = {"boxes": b, "post_top": nh + 0.002 + ph, "blade": [bl, bw, bt], "neck": neck, "post": [py, px, nh + 0.002 + ph]}
    g.update(mass_props(b))
    return g


def orb_part(name: str, g: dict, *, mu: tuple = (0.6, 0.5), restitution: float = 0.05, comment: str = "",
             boxes_key: str = "boxes") -> str:
    """The Orb `part` text of a tool (visual + collision boxes, mass, COM and inertia from the boxes)."""
    I = g["inertia"]
    c = g["com"]
    out = [f"# {comment}" if comment else f"# {name}",
           f'part "{name}" {{',
           f"  mass = {g['mass']:.4f} kg  com = [{c[0]:.5f}, {c[1]:.5f}, {c[2]:.5f}] m  inertia = [{I[0]:.7f}, {I[1]:.7f}, "
           f"{I[2]:.7f}, {I[3]:.7f}, {I[4]:.7f}, {I[5]:.7f}] kg*m2",
           f"  mu_static = {mu[0]}  mu_dynamic = {mu[1]}  restitution = {restitution}"]
    for b in g[boxes_key]:
        s, a = b["size"], b["at"]
        v = (f'  visual "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m '
             f'color = "{b["color"]}" }}' + (f"   # {b['cm']}" if b["cm"] else ""))
        out.append(v)
        if b["collide"]:
            out.append(f'  collision "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, '
                       f'{a[2]:.4f}] m }}')
    out.append("}")
    return "\n".join(out) + "\n"


def weight_moment(g: dict) -> float:
    """The tool's own weight moment about the grip post's axis (N m): what the grip carries with the tool held level."""
    return 9.81 * g["mass"] * abs(g["com"][0])


# ------------------------------------------------------------------------------------------------ referee kind
def tool_home_ok(T, ps, c: dict, released: bool) -> bool:
    """gt kind `tool_home`: T = the tool's 4x4 stage pose, ps = its server state (velocities)."""
    import numpy as np   # noqa: PLC0415 - box side
    reg = c["region"]
    p = np.asarray(T, float)[:3, 3]
    cx, cy = reg["center"][:2]
    hx, hy = reg["half"][:2]
    if abs(p[0] - cx) > hx or abs(p[1] - cy) > hy:
        return False
    if len(reg["center"]) > 2 and len(reg["half"]) > 2 and abs(p[2] - reg["center"][2]) > reg["half"][2]:
        return False
    R = np.asarray(T, float)[:3, :3]
    if float(R[2, 2]) < math.cos(math.radians(float(c.get("max_tilt_deg", 10)))):
        return False
    yaw = math.atan2(R[1, 0], R[0, 0])
    d = (yaw - math.radians(float(c.get("yaw_deg", 0.0))) + math.pi) % (2 * math.pi) - math.pi
    if abs(d) > math.radians(float(c.get("yaw_tol_deg", 15))):
        return False
    if float(np.linalg.norm(ps.linear_velocity)) >= float(c.get("max_v", 0.02)) or \
            float(np.linalg.norm(ps.angular_velocity)) >= float(c.get("max_w", 0.5)):
        return False
    return bool(released)


# ------------------------------------------------------------------------------------------------ the teacher
BRANCHES = {   # withheld challenge branches of a tool task -> the supervisor decisions that restore them
    "find_tool": ("REPLAN_TO_OBSERVED",),     # the tool is not on its rest: look over the bench for it, take it there
    "reach_behind": ("REPLAN_TO_OBSERVED",),  # no room for the head at the part's face: set it beyond what stands there
}


def make_tooluse():
    """The routine class (built lazily: tasks.kit.routine needs the lab tree)."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    from .routine import Cuboid, PickPlace   # noqa: PLC0415

    class ToolUse(PickPlace):
        """Bring a part in (or send it out) with a hand tool (see the module doc). The tool stroke is the mainline
        (never withheld: the work order asks for it); its challenges are withheld branches (BRANCHES)."""

        # ---------------------------------------------------------------- config
        def tc(self) -> dict:
            return self.rc["tool"]

        def withhold(self, report) -> list[str]:
            return super().withhold(report) + [f"kit:{b}" for b in BRANCHES]

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch not in BRANCHES:
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            want = BRANCHES[branch]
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

        def true_width(self, it) -> float:
            w = getattr(self, "_tool_width", None)
            return float(w) if w is not None else super().true_width(it)

        def _region_of(self, r: dict, key: str, widen: float = 0.0) -> dict:
            c = self.to_world([r["center"][0], r["center"][1], r["surface_z"]])
            return {"c": c[:2], "half": np.asarray(r["half"], float) + widen, "z": float(c[2]), "key": key}

        def _as_tool(self):
            """Make the tool's grip post the current 'item' (size, mass, friction) for perception and the grasp."""
            t = self.tc()
            post = [float(v) for v in t["post"]]
            self._saved = (self.cur, self.size, getattr(self, "mass", None), getattr(self, "mu", None))
            self.cur = {**self.cur, "target": {"name": t["name"], "size": post, "mass": float(t.get("mass", 0.15)),
                                               "mu": float(t.get("mu", 0.6)), "faces": [2]},
                        "grip_depth": float(t.get("grip_depth", 0.025)), "lift_m": float(t.get("lift_m", 0.06))}
            self.size = np.asarray(post, float)
            self.mass, self.mu = float(t.get("mass", 0.15)), float(t.get("mu", 0.6))

        def _as_part(self):
            if getattr(self, "_saved", None) is not None:
                self.cur, self.size, m, mu = self._saved
                if m is not None:
                    self.mass, self.mu = m, mu
                self._saved = None

        def _stage_dir(self, yaw_deg: float):
            d = self.world_T_stage[:3, :3] @ np.array([math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg)), 0.0])
            return d / np.linalg.norm(d)

        @staticmethod
        def _T(p, u) -> np.ndarray:
            """The tool frame G (world): origin = the post top's centre, x = u (toward the head), z up."""
            T = np.eye(4)
            T[:3, 0] = [u[0], u[1], 0.0]
            T[:3, 1] = [-u[1], u[0], 0.0]
            T[:3, 2] = [0.0, 0.0, 1.0]
            T[:3, 3] = p
            return T

        def tcp_for(self, T_G, T_tcp_G):
            from openyam_bench.geometry import Pose   # noqa: PLC0415
            return Pose.from_matrix(T_G @ np.linalg.inv(T_tcp_G))

        def _tcp_now(self, side: str):
            return self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))

        def _ck_tool(self, side: str, finger_q=None) -> dict:
            ck = {**self._ck(side, finger_q=finger_q), "ignore_env": "fingers"}
            ck.pop("dynamic", None)
            return ck

        # ---------------------------------------------------------------- perception of the tool
        def _post_in(self, reg: dict) -> Cuboid | None:
            self._as_tool()
            try:
                cs = self.cuboids(self.read_fresh("top"), reg, "top")
                return self.pick_item(cs)
            finally:
                self._as_part()

        def find_tool(self) -> tuple[Cuboid | None, np.ndarray | None, str]:
            """The pole camera over the tool's rest: the grip post's top face -> (post, head direction u, why). Not on
            its rest -> the challenge `find_tool` (withheld in the mainline): the look over `tool.search`."""
            t = self.tc()
            it = self._post_in(self._region_of(t["home"], "tool_home"))
            if it is None:
                why = "the tool is not on its rest"
                if not self._allowed("find_tool", why):
                    return None, None, why
                if t.get("search"):
                    it = self._post_in(self._region_of(t["search"], "tool_search"))
                if it is None:
                    return None, None, "the tool is not found on the bench (pole camera)"
            ax = it.yaw if it.major >= it.minor else it.yaw + math.pi / 2     # the post's long top edge: across the shaft
            u0 = self._stage_dir(float(t["home"].get("yaw_deg", 0.0)))
            cands = [np.array([math.cos(ax + s), math.sin(ax + s), 0.0]) for s in (math.pi / 2, -math.pi / 2)]
            u = max(cands, key=lambda v: float(np.dot(v, u0)))
            self.note("tool_seen", post=it.as_dict(), head_dir_deg=round(math.degrees(math.atan2(u[1], u[0])), 1))
            return it, u, ""

        # ---------------------------------------------------------------- the stroke plan
        def _ext_along(self, c: Cuboid, u) -> float:
            a = c.yaw - math.atan2(u[1], u[0])
            return 0.5 * (abs(math.cos(a)) * c.major + abs(math.sin(a)) * c.minor)

        def behind_blocker(self, part: Cuboid, u, others: list) -> Cuboid | None:
            """An item standing inside the room the head needs at the part's contact face, across the head's width: for a
            pull beyond the part's far face, for a push in front of its near face (between the robot and the part)."""
            t = self.tc()
            push = t.get("mode", "pull") == "push"
            sg = -1.0 if push else 1.0
            uu = np.array([u[0], u[1]]) * sg                # the direction from the part to where the head goes down
            perp = np.array([-u[1], u[0]])
            face = float(np.dot(part.center[:2], uu)) + self._ext_along(part, u)
            room = float(t.get("behind_m", 0.025)) + float(t.get("head_t", 0.004)) + 0.012
            best = None
            for o in others:
                s_o = float(np.dot(o.center[:2], uu))
                near = s_o - self._ext_along(o, u)
                lat = abs(float(np.dot(o.center[:2] - part.center[:2], perp)))
                if near < face + room and s_o > face - 0.01 and lat < 0.5 * float(t.get("head_w", 0.12)) + 0.5 * min(o.major, o.minor):
                    if best is None or s_o > float(np.dot(best.center[:2], uu)):
                        best = o
            return best

        def stroke_plan(self, part: Cuboid, u, far_item: Cuboid | None = None) -> dict:
            """(above, down, end, end_up) tool frames G (world) of the stroke that brings the part's centre to goal_xy.
            With `far_item` (the reach_behind branch) the head goes down beyond that item and pushes it into the part:
            the head travels `behind` + the gap between the two + the part's own distance."""
            t = self.tc()
            mode = t.get("mode", "pull")
            sg = -1.0 if mode == "push" else 1.0
            uu = np.array([u[0], u[1]])
            ud = uu * sg                                     # from the part toward the head's set-down side
            perp = np.array([-u[1], u[0]])
            c = np.asarray(part.center[:2], float)
            ext = max(self._ext_along(part, u), 0.5 * float(min(self.size[:2])))
            gxy = self.to_world([t["goal_xy"][0], t["goal_xy"][1], 0.0])[:2]
            sup = float(part.extra.get("support_z", part.center[2] - part.height))
            ptop = float(t["post"][2])
            behind, over = float(t.get("behind_m", 0.025)), float(t.get("over_m", 0.0))
            lat = float(np.dot(c, perp))
            tall = float(part.height)
            pface = float(np.dot(c, ud)) + ext               # the part's contact face (along ud)
            hface, gap = pface, 0.0
            if far_item is not None:
                so = float(np.dot(far_item.center[:2], ud))
                eo = self._ext_along(far_item, u)
                hface, gap = so + eo, max(0.0, (so - eo) - pface)
                tall = max(tall, float(far_item.height))
            d = float(np.dot(c - gxy, ud))                   # how far the part must go (toward -ud)
            travel = behind + gap + d + over
            s_face = (hface + behind) * sg                   # the head's working face, along uu
            s_end = s_face - travel * sg
            face = float(t["face_push"] if mode == "push" else t["face_pull"])
            z_down = sup + float(t.get("clear_m", 0.008)) + ptop
            z_up = sup + tall + 0.025 + ptop

            def G(s_f, z):
                p2 = (s_f - face) * uu + lat * perp
                return self._T(np.array([p2[0], p2[1], z]), u)
            return {"above": G(s_face, z_up), "down": G(s_face, z_down), "end": G(s_end, z_down),
                    "end_up": G(s_end, max(z_up, z_down + float(t.get("lift_m", 0.06)))), "travel": travel, "mode": mode}

        def plan_tool(self, post: Cuboid, T_G0, plan: dict, T_set, part: Cuboid):
            """The arm (nearest the part first) with a grasp of the post AND IK for the stroke's four poses and the
            set-down, each seeded from the last (offline, before anything moves) -> (side, grasp plan, T_tcp_G)."""
            for s in sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - part.center[1])):
                g = self.plan_grasp(s, post)
                if g is None:
                    self.note("tool_grasp_unreachable", side=s)
                    continue
                Ttg = np.linalg.inv(g[0].matrix) @ T_G0
                ok, q = True, g[1]
                for key in ("above", "down", "end", "end_up", "set"):
                    T_k = T_set if key == "set" else plan[key]
                    q = self.planners[s].ik(self.tcp_for(T_k, Ttg), q, collision_kwargs=self._ck_tool(s), restarts=3)
                    if q is None:
                        self.note("tool_stroke_unreachable", side=s, at=key)
                        ok = False
                        break
                if ok:
                    return s, g, Ttg
            return None, None, None

        # ---------------------------------------------------------------- the tool job
        def tool_job(self, part: Cuboid, others: list) -> StepResult:
            t = self.tc()
            u_s = self._stage_dir(float(t.get("stroke_yaw_deg", t["home"].get("yaw_deg", 0.0))))
            far_item = self.behind_blocker(part, u_s, others)
            if far_item is not None:
                why = ("something stands right " + ("in front of" if t.get("mode") == "push" else "behind") +
                       " the part: no room to set the tool's head down there")
                self.note("behind_blocked", item=far_item.as_dict())
                if not self._allowed("reach_behind", why):
                    return StepResult(False, why)
            post, u, why = self.find_tool()
            if post is None:
                return StepResult(False, why)
            T_G0 = self._T(np.asarray(post.center, float), u)       # the tool as it lies (post top centre, head dir)
            plan = self.stroke_plan(part, u_s, far_item)
            self.note("stroke_plan", mode=plan["mode"], travel=round(plan["travel"], 4), behind=far_item is not None,
                      start=np.round(plan["down"][:3, 3], 4).tolist(), end=np.round(plan["end"][:3, 3], 4).tolist())
            pay = float(t.get("mass", 0.15)) + float(self.cur["target"].get("mass", 0.15)) * (2.0 if far_item is not None else 1.0)
            h = t["home"]
            hz = self.to_world([h["center"][0], h["center"][1], h["surface_z"] + float(t["post"][2]) + 0.004])
            T_set = self._T(hz, self._stage_dir(float(h.get("yaw_deg", 0.0))))
            self._as_tool()
            self._tool_width = float(t["post"][1])
            try:
                side, gp, Ttg = self.plan_tool(post, T_G0, plan, T_set, part)
                if side is None:
                    return StepResult(False, "no arm reaches the tool's handle and the whole stroke")
                self.obstacles = []
                r = self.pick_item_step(side, post, gp)
                if not r.ok:
                    self.park()
                    return StepResult(False, f"tool: {r.reason}")
                self.held = None   # the shaft and head are not in the attached model: every move below is a straight line
                ck = self._ck_tool(side)
                if t.get("probe"):
                    self.grip_probe(side, Ttg, plan, ck, pay)
                cur = self._tcp_now(side)
                above = self.tcp_for(plan["above"], Ttg)
                if above.position[2] > cur.position[2] + 0.005:   # carry level: up first, then across, then down
                    r = self.linear(side, cur.translated(dz=float(above.position[2] - cur.position[2])), label="tool: up",
                                    ck=ck, stroke=True, payload=pay)
                    if not r.ok:
                        return self._abort_tool(side, r.reason)
                self.caption("tool: carry to the stroke")
                r = self.linear(side, above, label="tool: carry", ck=ck, stroke=True, payload=pay)
                if not r.ok:
                    return self._abort_tool(side, r.reason)
                self.caption("tool: head down")
                r = self.linear(side, self.tcp_for(plan["down"], Ttg), label="tool: head down", ck=ck, payload=pay)
                if not r.ok:
                    return self._abort_tool(side, r.reason)
                self.ex.settle(0.2)
                self.caption("tool: " + plan["mode"])
                r = self.linear(side, self.tcp_for(plan["end"], Ttg), label="tool: stroke", ck=ck, stroke=True, payload=pay)
                stroke_ok, stroke_why = r.ok, r.reason
                self.note("stroke", ok=r.ok, reason=r.reason)
                self.ex.settle(0.2)
                if t.get("probe"):
                    self.probe_slip(side, "after_stroke")
                r2 = self.linear(side, self.tcp_for(plan["end_up"], Ttg), label="tool: lift", ck=ck, stroke=True, payload=pay)
                if not r2.ok:
                    self.linear(side, self._tcp_now(side).translated(dz=0.04), label="tool: lift (short)", ck=ck, payload=pay)
                rr = self.return_tool(side, T_set, Ttg, pay)
                if not stroke_ok:
                    return StepResult(False, f"tool stroke: {stroke_why}")
                if not rr.ok:
                    return StepResult(False, f"tool return: {rr.reason}")
                return StepResult(True, "")
            finally:
                self._tool_width = None
                self._as_part()

        def return_tool(self, side: str, T_set, Ttg, pay: float) -> StepResult:
            """Carry the tool back over its rest at the height it is at, set it down there (4 mm up), let go."""
            t = self.tc()
            ck = self._ck_tool(side)
            cur = self._tcp_now(side)
            T_hi = T_set.copy()
            T_hi[2, 3] += float(t.get("lift_m", 0.06))
            hi = self.tcp_for(T_hi, Ttg)
            if cur.position[2] > hi.position[2]:
                hi = hi.translated(dz=float(cur.position[2] - hi.position[2]))
            self.caption("tool: back to its rest")
            r = self.linear(side, hi, label="tool: carry back", ck=ck, stroke=True, payload=pay)
            if not r.ok:
                q = self.planners[side].ik(hi, np.asarray(getattr(self.bench.refresh(), side).q, float), collision_kwargs=ck,
                                           restarts=4)
                r = self.plan_and_go(side, q, label="tool: carry back (planned)", ck=ck) if q is not None else r
                if not r.ok:
                    return self._abort_tool(side, r.reason)
            r = self.linear(side, self.tcp_for(T_set, Ttg), label="tool: set down", ck=ck, payload=pay)
            self.ex.settle(0.2)
            oq = float(min(0.05, float(t["post"][1]) / 2 + 0.012))
            self.ex.gripper(side, oq, max_time=0.8)
            self.ex.settle(0.3)
            self.linear(side, self._tcp_now(side).translated(dz=0.08), label="tool: retreat", ck=self._ck_tool(side, oq))
            self.park()
            return r

        def _abort_tool(self, side: str, why: str) -> StepResult:
            """A move with the tool failed: let go where the hand is (the tool drops onto what is under it)."""
            self.note("tool_abort", reason=why)
            self.ex.gripper(side, float(min(0.05, float(self.tc()["post"][1]) / 2 + 0.012)), max_time=0.8)
            self.ex.settle(0.3)
            self.park()
            return StepResult(False, why)

        # ---------------------------------------------------------------- grip probe (measurement only, never a teacher)
        def probe_slip(self, side: str, tag: str) -> dict:
            """MEASUREMENT ONLY (routine_cfg tool.probe, a probe package; never in a validated task): the tool's turn in
            the grip since the grasp (simulator pose of the tool vs the hand's FK) and the wrist load."""
            from openyam_bench.geometry import Pose   # noqa: PLC0415
            t = self.tc()
            st = self.bench.refresh()
            ps = self.bench.world[t["name"]]
            Tt = Pose.from_list(ps.pose.to_list()).matrix
            Th = self._tcp_now(side).matrix
            Rrel = np.linalg.inv(Th[:3, :3]) @ np.asarray(Tt, float)[:3, :3]
            if getattr(self, "_R0", None) is None:
                self._R0 = Rrel
            dR = np.linalg.inv(self._R0) @ Rrel
            ang = math.degrees(math.acos(max(-1.0, min(1.0, (float(np.trace(dR)) - 1) / 2))))
            F = None
            try:
                from lab_autonomy.force_moves import sensor_for   # noqa: PLC0415
                sens = sensor_for(self.ex)
                acc = []
                for _ in range(10):
                    self.ex.frame()
                    acc.append(sens.contact(self.ex, side))
                F = np.mean(acc, axis=0).round(3).tolist()
            except Exception as e:  # noqa: BLE001
                F = f"no reading: {e!r}"[:80]
            row = {"tag": tag, "slip_deg": round(ang, 2), "wrist_N": F, "finger": round(float(getattr(st, side).gripper.position), 4)}
            self.note("grip_probe", **row)
            return row

        def grip_probe(self, side: str, Ttg, plan: dict, ck: dict, pay: float) -> None:
            """MEASUREMENT ONLY: tare in the air, then press the head down onto the support in 1 mm steps (tip load) and
            record the slip angle per step; stop past 20 degrees or 25 steps; lift back."""
            t = self.tc()
            pr = t["probe"]
            self._R0 = None
            try:
                from lab_autonomy.force_moves import sensor_for   # noqa: PLC0415
                sensor_for(self.ex).tare(self.ex, side)
            except Exception:  # noqa: BLE001
                pass
            self.probe_slip(side, "held")
            T_p = plan["down"].copy()
            T_p[:3, 3] += np.array([*(-0.08 * plan["down"][:2, 0]), 0.0])   # 8 cm short of the stroke's start
            T_p[2, 3] += 0.010 - float(t.get("clear_m", 0.008))                 # head 10 mm above the support
            pose0 = self.tcp_for(T_p, Ttg)
            r = self.linear(side, pose0.translated(dz=0.05), label="probe: above", ck=ck, stroke=True, payload=pay)
            r = self.linear(side, pose0, label="probe: start", ck=ck, payload=pay)
            if not r.ok:
                self.note("grip_probe_skip", reason=r.reason)
                return
            for k in range(1, int(pr.get("steps", 25)) + 1):
                rk = self.linear(side, pose0.translated(dz=-0.001 * k), label=f"probe: press {k} mm", ck=ck, payload=pay)
                self.ex.settle(0.3)
                row = self.probe_slip(side, f"press_{k}mm")
                if not rk.ok or row["slip_deg"] > 20.0:
                    break
            self.linear(side, self._tcp_now(side).translated(dz=0.06), label="probe: up", ck=ck, payload=pay)
            self.probe_slip(side, "after_press")

        # ---------------------------------------------------------------- the step
        def run_step(self, action) -> dict:
            retries = 1 if self.mainline else int(self.cfg.get("retries", 2))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                cs, it = self.look("pick")
                if it is None:
                    done, _ = self.verify_place()
                    if done and attempt > 1:
                        verdict = {"success": True, "reason": "", "attempts": attempt}
                        break
                    why = "the part is not seen where it should be"
                    if not self._allowed("look_again", why):
                        verdict["reason"] = why
                        break
                    cs, it = self.look("pick", widen=float(self.rc.get("wide_m", 0.06)))
                    if it is None:
                        verdict["reason"] = "the part is not found (pole camera)"
                        break
                others = self.items_only([c for c in cs if c is not it and np.linalg.norm(c.center[:2] - it.center[:2]) > 0.02])
                self.note("plan_task", attempt=attempt, item=it.as_dict(), others=[o.as_dict() for o in others])
                r = self.tool_job(it, others)
                self.park()
                if not r.ok:
                    verdict["reason"] = r.reason
                    self.note("tool_failed", reason=r.reason)
                    if attempt < retries and self._allowed("regrasp", r.reason):
                        continue
                    break
                ok, got = self.verify_place()
                self.note("verify", ok=ok, item=None if got is None else got.as_dict())
                if ok:
                    verdict = {"success": True, "reason": "", "attempts": attempt}
                    break
                verdict["reason"] = "the part is not in its place (pole camera)"
                if attempt < retries and self._allowed("regrasp", verdict["reason"]):
                    continue
                break
            return verdict

    return ToolUse


def __getattr__(name):   # tasks.kit.tooluse:ToolUse (lazy: the lab tree only on the box)
    if name == "ToolUse":
        cls = make_tooluse()
        globals()["ToolUse"] = cls
        return cls
    raise AttributeError(name)
