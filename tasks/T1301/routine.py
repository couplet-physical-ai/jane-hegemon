"""T1301 (L13 chain 1A) teacher: the chain judge's chain (tasks.kit.chainjudge:Chain = family 9's make_chain, with stage-start
windows) of the kit families' own teachers: the drawer pull and push (kit 3), pick and place (kit 0), the hinged door
(kit 3, both directions), the in-hand turn (kit 7, T874's), the square-pin insertion (kit 1, T917's InsertFit) for each
probe, the push stick and the rake (kit 5), the bolt (kit 3 straight knob move, out and back), plus three small stage
teachers defined here:
- `Wait`: the program and the cool-down are judge state (no heat transfer in the lab); the work order states their
  bands (program 15-25 s, cool-down 8-12 s), so the teacher waits the band's top plus 1 s of real sim time (never
  skipped; a learned policy may wait less and is judged on the world).
- the disposition is the kit's pick and place to the TESTED cell: the teacher chain stops at its first failed stage, so
  a teacher run that reaches the disposition always had a valid run (a void-run branch to the receiving tray is a
  later item: it needs the chain to go on past a degrading stage).
- `Insert`: the kit's InsertFit (T917's teacher) unchanged; named here so the chain names one class per stage kind."""
from tasks.kit.chainjudge import make_chain
from tasks.kit.insertion_routine import InsertFit

Routine = make_chain()


class Insert(InsertFit):
    """T917's InsertFit, with the bore's mouth found on the coupon where it lies (routine_cfg `host`: the coupon's
    region, size and this bore's offset along its long axis): the pole camera's blob of the coupon's size, its centre
    and long axis (the end nearest `host.axis_deg`, the direction the stage before set the marked end) give the mouth;
    the taught `fit.mouth` is only the fallback when no such blob is seen. Perception only, never the simulator's
    truth."""

    def run(self, ex) -> dict:
        h = self.rc.get("host")
        if h:
            self.ex = ex
            try:
                self._find_mouth(h)
            except Exception as e:   # noqa: BLE001 - the taught mouth stays
                self.note("host_mouth", ok=False, why=repr(e)[:200])
        v = super().run(ex)
        if not v.get("success") and self.rc.get("go_on"):
            # the card's S5 'degrades': a probe that will not seat is left and the job goes on (the judge reads the
            # world: that probe's S5 goal is lost); the teacher says so and carries on with the next stage
            self.note("go_on", reason=v.get("reason"))
            v = {**v, "success": True, "reason": "", "degraded": v.get("reason")}
        return v

    def run_step(self, action) -> dict:
        """routine_cfg `check_only` (1A as built, the ruled fallback: the coupon arrives instrumented): no pick and no
        insertion. The pole camera reads the probe's hub over its bore (InsertFit.verify_place); a hub standing proud
        is pressed home (press(): the closed hand straight down on the hub where the camera sees it), deeper each
        time, up to `fit.presses`. Perception only; the judge reads the world."""
        if not self.rc.get("check_only"):
            return super().run_step(action)
        import math   # noqa: PLC0415
        fc = self.fit_cfg()
        ok, top = self.verify_place()
        if ok:
            self.note("seat_ok", top=None if top is None else top.as_dict())
            return {"success": True, "reason": "", "arm": "right", "attempts": 1, "presses": 0}
        if top is None:
            return {"success": False, "reason": "no probe seen over its bore", "arm": "right", "attempts": 1}
        side = str(self.rc.get("check_arm", "right"))
        yaw = math.radians(float(fc.get("hand_yaw_deg", fc.get("mouth_yaw_deg", 0.0))))
        self.fit_yaw = yaw
        for k in range(int(fc.get("presses", 3))):
            r = self.press(side, yaw, None, over=float(fc.get("press_over_m", 0.0005)) + k * float(fc.get("press_step_m", 0.001)))
            self.park()
            ok, top = self.verify_place()
            self.note("check_press", k=k, ok=ok, step_ok=r.ok, reason=r.reason)
            if ok:
                return {"success": True, "reason": "", "arm": side, "attempts": 1, "presses": k + 1}
        return {"success": False, "reason": "the probe still stands proud after pressing", "arm": side, "attempts": 1}

    def _find_mouth(self, h: dict) -> None:
        import math   # noqa: PLC0415
        import numpy as np   # noqa: PLC0415
        reg = {"c": self.to_world([h["center"][0], h["center"][1], h["surface_z"]])[:2],
               "half": np.asarray(h["half"], float), "z": float(self.to_world([0.0, 0.0, h["surface_z"]])[2]), "key": "host"}
        cs = self.cuboids(self.read_fresh("top"), reg, "top")
        L, W = float(h["size"][0]), float(h["size"][1])
        cand = [c for c in cs if abs(c.major - L) < 0.025 and abs(c.minor - W) < 0.02]
        if not cand:
            self.note("host_mouth", ok=False, why="no blob of the coupon's size", seen=[c.as_dict() for c in cs])
            return
        c = max(cand, key=lambda q: q.cells)
        cw_ = self._wrist_host(reg, c, L, W)
        across = None
        if isinstance(cw_, tuple):   # the wrist saw the width whole but not the length: its across-axis position only
            across = cw_[1]
            cw_ = None
        if cw_ is not None:
            self.note("host_wrist", pole=c.as_dict(), wrist=cw_.as_dict())
            c = cw_
        a = math.radians(float(c.as_dict()["yaw_deg"]))
        want = math.radians(float(h.get("axis_deg", 90.0)))
        if math.cos(a - want) < 0:
            a += math.pi
        u = np.array([math.cos(a), math.sin(a)])        # the long axis, toward the marked end
        v = np.array([-u[1], u[0]])
        c0 = np.asarray(c.center[:2], float)
        if across is not None:
            # the guide plate's pole blob loses its near rim behind the funnels (k2 K3: minor 52 of 69 mm, centre 8 mm
            # off across the axis; the probe stood on the funnel's rim): the across position from the wrist's whole width
            d = float(np.dot(np.asarray(across.center[:2], float) - c0, v))
            self.note("host_across", pole=c.as_dict(), wrist=across.as_dict(), shift_mm=round(1e3 * d, 1))
            c0 = c0 + v * d
        cw = c0 + u * float(h["along"]) + v * float(h.get("across", 0.0))
        fit = dict(self.rc["fit"])
        m0 = list(fit["mouth"])
        w0 = self.to_world(m0)
        new = [m0[0] + float(cw[0] - w0[0]), m0[1] + float(cw[1] - w0[1]), m0[2]]
        if math.hypot(new[0] - m0[0], new[1] - m0[1]) > float(h.get("max_shift_m", 0.012)):
            self.note("host_mouth", ok=False, why="blob too far from the taught mouth", mouth=new)
            return
        fit["mouth"] = [round(v_, 5) for v_ in new]
        self.rc = {**self.rc, "fit": fit}
        if self.rc.get("aim_place_at_mouth"):
            # c1d S5 measurement (k8, sim truth, diagnosis only): the descent went to the TAUGHT place (the shelf's
            # mouth), the 'over the hole' correction then servoed the hand onto that taught pose, and the held
            # insertion started 3-6 mm off the bore along the row on all 6 probes (perceived mouth within 1.2 mm):
            # the place regions move with the perceived mouth, so descent, correction and insertion all aim at it
            dxy = [float(new[0] - m0[0]), float(new[1] - m0[1])]
            rc = dict(self.rc)
            for key in ("place", "place_check"):
                if key in rc:
                    r = dict(rc[key])
                    r["center"] = [round(r["center"][0] + dxy[0], 5), round(r["center"][1] + dxy[1], 5)]
                    rc[key] = r
            self.rc = rc
            for st in getattr(self, "steps", []) or []:
                for key in ("place", "place_check"):
                    if key in st:
                        st[key] = rc[key]
            if getattr(self, "steps", None):
                self.cur = self.steps[0]
        self.note("host_mouth", ok=True, taught=m0, mouth=fit["mouth"], blob=c.as_dict())

    def _wrist_host(self, reg, c, L, W):
        """The coupon's top face from the wrist camera straight above it (the pole camera's oblique view adds its side
        cells: x9 K3 put the mouth 4-6 mm off and the probe stood on the coupon's top beside its bore). None = not
        seen whole; the pole camera's blob stays."""
        import numpy as np   # noqa: PLC0415
        try:
            target = np.array([float(c.center[0]), float(c.center[1]), float(reg["z"])])
            height = float(self.rc.get("host_look_height", 0.30))
            for side in sorted(("left", "right"), key=lambda s_: abs(self.desc.arms[s_].base_pose[1] - target[1])):
                q0 = getattr(self.bench.refresh(), side).q
                poses = [self.tcp_for_cam_look(target, height, yaw) for yaw in np.radians([180, 150, 210, 120, 240, 90, 270, 0])]
                q, _ = self.ik_any(side, poses, q0, **self._ck(side))
                if q is None:
                    continue
                if not self.plan_and_go(side, q, label="look at the coupon").ok:
                    continue
                self.ex.settle(0.2)
                fr = self.read_fresh(f"wrist_{side[0]}")
                cs = self.cuboids(fr, reg, f"wrist_{side[0]}")
                self.park()
                # whole only: the wrist view clipped the 110 mm coupon to 100 mm (x11), which moves its centre
                cand = [x for x in cs if abs(x.major - L) < 0.005 and abs(x.minor - W) < 0.005]
                if cand:
                    return max(cand, key=lambda q_: q_.cells)
                wide = [x for x in cs if abs(x.minor - W) < 0.005 and L - 0.03 < x.major < L + 0.005]
                if wide and self.rc.get("host_across_from_wrist"):
                    return ("across", max(wide, key=lambda q_: q_.cells))
                self.note("host_wrist", ok=False, seen=[x.as_dict() for x in cs[:4]])
                return None
        except Exception as e:   # noqa: BLE001
            self.note("host_wrist", ok=False, why=repr(e)[:160])
        return None

    def _shift_mouth(self, xy_world) -> list:
        """Move the taught mouth (stage frame) so its world x-y is `xy_world`; -> the new mouth."""
        fit = dict(self.rc["fit"])
        m0 = list(fit["mouth"])
        w0 = self.to_world(m0)
        fit["mouth"] = [round(m0[0] + float(xy_world[0] - w0[0]), 5), round(m0[1] + float(xy_world[1] - w0[1]), 5), m0[2]]
        self.rc = {**self.rc, "fit": fit}
        return fit["mouth"]

    def press(self, side, yaw, it, over):
        """InsertFit.press, at the probe where the pole camera sees it now: the light coupon can slide on the shelf
        while the probe goes into its bore (box row w18: the probe was in its bore 12 mm proud and the coupon had
        moved 14 mm, so the press at the taught mouth came down beside the probe). The hand backs up out of the pole
        camera's view, the camera finds the probe's top near the mouth, and the press comes down on it (perception
        only; a technician looks where the probe stands before pushing it home)."""
        import numpy as np   # noqa: PLC0415
        f = self.fit()
        ck = self._free_ck(side)
        try:
            tcp = self.models[side].tcp_pose(np.asarray(getattr(self.bench.refresh(), side).q, float))
            self.linear(side, tcp.translated(dz=0.05), label="up for a look", ck=ck)
        except Exception as e:   # noqa: BLE001
            self.note("press_look", ok=False, why=repr(e)[:160])
        self.park()
        c = self.mouth_world()
        reg = {"c": c[:2], "half": np.asarray([0.04, 0.04]), "z": float(c[2]), "key": "fit"}
        cs = self.cuboids(self.read_fresh("top"), reg, "top")
        sec = float(max(f.part[:2]))
        want = self.seated_top_z()
        near = [x for x in cs if x.major <= sec + 0.008 and x.minor >= 0.5 * sec and float(x.center[2]) > float(c[2]) + 0.004
                and float(np.linalg.norm(x.center[:2] - c[:2])) < 0.025]
        proud = [x for x in near if float(x.center[2]) > want + 0.003]
        pick = max(proud, key=lambda x: float(x.center[2])) if proud else (
            min(near, key=lambda x: float(np.linalg.norm(x.center[:2] - c[:2]))) if near else None)
        self.note("press_look", ok=pick is not None, mouth=[round(float(v), 4) for v in c[:2]],
                  seen=None if pick is None else pick.as_dict(), n=len(near), host=self._host_seen())
        if pick is not None:
            self._shift_mouth(pick.center[:2])
        clear_tips = self.seated_top_z() + (f.depth + 0.010)
        pose = self._hand_pose(yaw, clear_tips)
        q0 = np.asarray(getattr(self.bench.refresh(), side).q, float)
        q = self.planners[side].ik(pose, q0, collision_kwargs=ck, restarts=4)
        if q is not None:
            self.plan_and_go(side, q, label="over the probe", ck=ck)
        return super().press(side, yaw, it, over)

    def _correct_xy(self, side, target, label, ck, tol=0.0007):
        if label == "held insertion":
            # the probe's foot is on the lead-in: the hand's offset from its command is the lead-in centring the probe
            # (x1-x7 K3: 2-3 mm toward +x +y every row); commanding it back pushed the probe off the bore and it toppled
            # over the coupon's end. Comply instead: the hand stays where the lead-in put it, then the loose release.
            import numpy as np   # noqa: PLC0415
            q = np.asarray(getattr(self.bench.refresh(), side).q, float)
            act = np.asarray(self.models[side].tcp_pose(q).position, float)
            err = np.asarray(target.position, float) - act
            self.note("xy_error", at=label, k=0, err_mm=[round(1e3 * float(v), 2) for v in err[:2]], comply=True)
            return -np.array([float(err[0]), float(err[1]), 0.0])
        off = super()._correct_xy(side, target, label, ck, tol)
        self.note("host_at", at=label, host=self._host_seen())   # where the coupon is now (box-row diagnosis of S5)
        return off

    def _host_seen(self):
        """The coupon's blob as the pole camera sees it (a note for the box rows: where the coupon is now)."""
        h = self.rc.get("host")
        if not h:
            return None
        try:
            import numpy as np   # noqa: PLC0415
            reg = {"c": self.to_world([h["center"][0], h["center"][1], h["surface_z"]])[:2],
                   "half": np.asarray(h["half"], float) + 0.02, "z": float(self.to_world([0.0, 0.0, h["surface_z"]])[2]),
                   "key": "host"}
            cs = self.cuboids(self.read_fresh("top"), reg, "top")
            L = float(h["size"][0])
            return [c.as_dict() for c in sorted(cs, key=lambda c: -c.cells)[:3]]
        except Exception as e:   # noqa: BLE001
            return repr(e)[:120]


def _pp():
    from tasks.kit.routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)
    return PickPlace


class _Lazy(type):
    def __call__(cls, *a, **k):
        return cls.build()(*a, **k)


class Wait(metaclass=_Lazy):
    @staticmethod
    def build():
        PickPlace = _pp()

        class _Wait(PickPlace):
            def run(self, ex) -> dict:
                self.ex = ex
                self.events = []
                s = float(self.rc.get("wait_s", 10.0))
                self.note("wait", s=s, say=self.rc.get("say", ""))
                t0 = float(ex.t)
                while float(ex.t) - t0 < s:
                    ex.settle(min(1.0, s - (float(ex.t) - t0)) or 0.05)
                return {"success": True, "reason": "", "attempts": 1}
        return _Wait


class ShelfTurn(metaclass=_Lazy):
    """The kit's in-hand turn (tasks.kit.inhand:make_turn_yaw, T874's teacher) with one look after the set-down: the
    marked end's direction as the pole camera reads it, noted for the box rows (the judge's S4 marked-end goal had not
    passed on any row; this says whether the turn or the reading is off). Perception only."""
    @staticmethod
    def build():
        from tasks.kit.inhand import make_turn_yaw   # noqa: PLC0415
        import math   # noqa: PLC0415
        TurnYaw = make_turn_yaw()

        class _ShelfTurn(TurnYaw):
            def run_step(self, action) -> dict:
                v = super().run_step(action)
                try:
                    self._no_colour = True
                    try:
                        cs, it = self.look("place_check")
                    finally:
                        self._no_colour = False
                    if it is not None and self.tu_cfg():
                        mk = self.marked(it)
                        self.note("turn_after", item=it.as_dict(), end_dir_deg=round(math.degrees(mk["dir"]), 1),
                                  known=mk["known"], marked=mk["top"],
                                  off_deg=round(math.degrees(abs(self._wrap(mk["dir"] - self.end_yaw()))), 1))
                except Exception as e:   # noqa: BLE001
                    self.note("turn_after", ok=False, why=repr(e)[:160])
                return v
        return _ShelfTurn


class HearthPush(metaclass=_Lazy):
    """The kit's tool use (tasks.kit.tooluse:make_tooluse) for the push into the hearth, its check widened to what the
    pole camera can see in there: under the furnace's roof only the coupon's near end shows through the door opening
    (x1 / x2 K6 rows: a 52 x 12 mm sliver at the coupon's height, the kit's whole-item match failed and the teacher
    pushed again; the judge had the coupon in the hearth). Accepted as pushed in: no coupon left on the shelf and a
    blob at the coupon's height with its centre inside the place region. Perception only; the judge reads the world."""
    @staticmethod
    def build():
        from tasks.kit.tooluse import make_tooluse   # noqa: PLC0415
        ToolUse = make_tooluse()

        class _HearthPush(ToolUse):
            def _door_strip_clear(self) -> bool:
                """Nothing at the coupon's height in the door's plane (the loading plate and sill between the shelf and
                the hearth): a coupon left there stops the door (x13 K6 seed 17: the near-end match took the probe hubs
                at x 0.61 for the coupon, which lay tipped across the sill and held the door at 9 deg)."""
                r = self.tc().get("door_strip") or self.cur.get("door_strip")
                if not r:
                    return True
                try:
                    fr = self.read_fresh("top")
                    reg = self._region_of(r, "door_strip")
                    cs = [c for c in self.cuboids(fr, reg, "top") if c.height >= 0.015 and c.cells >= 8]
                except Exception as e:   # noqa: BLE001
                    self.note("door_strip", ok=False, why=repr(e)[:160])
                    return False
                self.note("door_strip", ok=not cs, seen=[c.as_dict() for c in cs[:3]])
                return not cs

            def verify_place(self):
                ok, got = super().verify_place()
                if ok:
                    return (ok, got) if self._door_strip_clear() else (False, None)
                try:
                    cs, it = self.look("pick")
                    if it is not None:
                        return False, None
                    fr = self.read_fresh("top")
                    reg = self.region("place")
                    cs = self.cuboids(fr, reg, "top")
                    h0 = float(self.size[2])
                    near = [c for c in cs if 0.040 <= c.height <= h0 + 0.006 and c.cells >= 12
                            and abs(float(c.center[0]) - float(reg["c"][0])) <= float(reg["half"][0])
                            and abs(float(c.center[1]) - float(reg["c"][1])) <= float(reg["half"][1])]
                    self.note("hearth_check", ok=bool(near), seen=[c.as_dict() for c in near[:3]])
                    if near and self._door_strip_clear():
                        return True, max(near, key=lambda c: c.cells)
                except Exception as e:   # noqa: BLE001
                    self.note("hearth_check", ok=False, why=repr(e)[:160])
                return False, None
        return _HearthPush


class HubPick(metaclass=_Lazy):
    """The kit's pick and place for a probe standing in the coupon, picked by its hub's colour: the pole camera sees a
    20 mm hub top obliquely and the kit's 8 mm edge split cuts it into two 20 x 8 mm slivers (x4 K10 seed 17: every hub
    'partial', none matched), so blobs at the probe's height within its diagonal are one hub (InsertFit.pick_item's
    rule), its colour their cells' mean; then the kit's colour pick (routine_cfg colours) chooses the probe. Perception
    only."""
    @staticmethod
    def build():
        import numpy as np   # noqa: PLC0415
        from tasks.kit.routine import Cuboid   # noqa: PLC0415
        PickPlace = _pp()

        class _HubPick(PickPlace):
            def pick_item(self, cs):
                hgt = float(self.size[2])
                tol = max(0.006, min(0.018, 0.2 * hgt))
                cand = [c for c in cs if abs(c.height - hgt) <= tol and c.major <= max(self.size[:2]) + 0.01]
                diag = float(np.hypot(self.size[0], self.size[1]))
                used, merged = set(), []
                for c in sorted(cand, key=lambda q: -q.cells):
                    if id(c) in used:
                        continue
                    grp = [d for d in cand if id(d) not in used and np.linalg.norm(d.center[:2] - c.center[:2]) <= 0.7 * diag]
                    for d in grp:
                        used.add(id(d))
                    w = np.asarray([d.cells for d in grp], float)
                    cen = np.average(np.asarray([d.center for d in grp], float), axis=0, weights=w)
                    rgbs = [(d.extra.get("rgb"), d.cells) for d in grp if d.extra.get("rgb") is not None]
                    ex = {**c.extra, "merged": len(grp)}
                    if rgbs:
                        ex["rgb"] = [round(float(v), 1) for v in np.average(np.asarray([r for r, _ in rgbs], float), axis=0,
                                                                              weights=[n for _, n in rgbs])]
                    cen[2] = max(float(d.center[2]) for d in grp)
                    merged.append(Cuboid(cen, float(max(self.size[:2])), float(min(self.size[:2])), max(d.height for d in grp),
                                         c.yaw, int(w.sum()), region=c.region, extra=ex))
                if merged:
                    self.note("hub_merged", hubs=[m.as_dict() | {"rgb": m.extra.get("rgb")} for m in merged])
                if merged and self.rc.get("pick_row_first"):
                    # the probes come out in row order (red, yellow, blue: -y to +y along the coupon, marked end +y):
                    # the hub nearest -y is always the next one (y8 K10 +17: the red hub read rgb 241/161/124 and was
                    # classed yellow, so the red stage found no red probe; the colour stays in the note as a check)
                    pick = min(merged, key=lambda m: float(m.center[1]))
                    self.note("hub_row_pick", c=[round(float(v), 4) for v in pick.center[:2]], rgb=pick.extra.get("rgb"))
                    return pick
                ids = {id(c) for c in cand}
                rest = [c for c in cs if id(c) not in ids]
                return super().pick_item(merged + rest)

            def look(self, key: str, *, widen: float = 0.0):
                """routine_cfg `wrist_refine`: the pick look, then the wrist camera straight above the found hub (the
                pole camera sees the hub obliquely: y10 K10 +17, the blue hub's centre 3.4 mm off in x; the closing
                fingers pushed the probe over in its 0.75 mm bore, it jammed and the whole coupon came up with it).
                The pole camera's cuboids stay the obstacles; a wrist hub more than 15 mm from the pole's is not used."""
                cs, it = super().look(key, widen=widen)
                if key != "pick" or it is None or not self.rc.get("wrist_refine") or getattr(self, "_in_wrist", False):
                    return cs, it
                self._in_wrist, res0 = True, self.HM_RES
                try:
                    self.HM_RES = float(self.rc.get("wrist_hm_res", 0.001))
                    _, it2 = self.wrist_look("pick", 0.0, near=it.center)
                finally:
                    self.HM_RES, self._in_wrist = res0, False
                if it2 is not None and float(np.linalg.norm(it2.center[:2] - it.center[:2])) < 0.015:
                    self.note("hub_wrist_refine", pole=it.as_dict(), wrist=it2.as_dict())
                    return cs, it2
                self.note("hub_wrist_refine", pole=it.as_dict(), wrist=None if it2 is None else it2.as_dict(), used=False)
                return cs, it
        return _HubPick


class GuidePlace(metaclass=_Lazy):
    """The kit's pick and place for the probe-seating guide plate (card change, Dec 2: a drilled ceramic jig with a
    funnel over each bore, laid on the coupon's top before S5): before the pick the pole camera finds the coupon on the
    shelf (routine_cfg `host`: region, size; the blob of the coupon's size, its centre and long axis), and the plate goes
    down there, its long axis along the coupon's (its skirt then locates it on the coupon). Perception only; the taught
    place is the fallback when no coupon-sized blob is seen."""
    @staticmethod
    def build():
        PickPlace = _pp()

        class _GuidePlace(PickPlace):
            def run(self, ex) -> dict:
                h = self.rc.get("host")
                if h:
                    self.ex = ex
                    try:
                        self._aim(h)
                    except Exception as e:   # noqa: BLE001 - the taught place stays
                        self.note("guide_aim", ok=False, why=repr(e)[:200])
                return super().run(ex)

            def _aim(self, h: dict) -> None:
                import numpy as np   # noqa: PLC0415
                reg = {"c": self.to_world([h["center"][0], h["center"][1], h["surface_z"]])[:2],
                       "half": np.asarray(h["half"], float), "z": float(self.to_world([0.0, 0.0, h["surface_z"]])[2]),
                       "key": "host"}
                cs = self.cuboids(self.read_fresh("top"), reg, "top")
                L, W = float(h["size"][0]), float(h["size"][1])
                cand = [c for c in cs if abs(c.major - L) < 0.02 and abs(c.minor - W) < 0.015]
                if not cand:
                    self.note("guide_aim", ok=False, why="no blob of the coupon's size", seen=[c.as_dict() for c in cs[:4]])
                    return
                c = max(cand, key=lambda q: q.cells)
                yaw = float(c.as_dict()["yaw_deg"])
                rc = dict(self.rc)
                for key in ("place", "place_check"):
                    r = dict(rc[key])
                    w0 = self.to_world([r["center"][0], r["center"][1], r["surface_z"]])
                    r["center"] = [round(r["center"][0] + float(c.center[0] - w0[0]), 5),
                                   round(r["center"][1] + float(c.center[1] - w0[1]), 5)]
                    if key == "place":
                        r["item_yaw_deg"] = [round(yaw, 2)]
                    rc[key] = r
                if np.hypot(*(np.asarray(rc["place"]["center"]) - np.asarray(self.rc["place"]["center"]))) > float(
                        h.get("max_shift_m", 0.03)):
                    self.note("guide_aim", ok=False, why="coupon too far from the taught place", blob=c.as_dict())
                    return
                self.rc = rc
                for st in self.steps:   # the step dicts carry their own copies of the regions (PickPlace.region reads them)
                    for key in ("place", "place_check"):
                        if key in st:
                            st[key] = rc[key]
                self.cur = self.steps[0]
                self.note("guide_aim", ok=True, place=rc["place"]["center"], yaw_deg=yaw, blob=c.as_dict())
        return _GuidePlace
