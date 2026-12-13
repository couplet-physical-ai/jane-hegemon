"""Wiping and cleaning for the task kit (D99 family 6): a wiper held in the gripper, pressed and slid over a marked area;
loose pieces swept off an area into a tray. Ground truth from the physics engine's contact reports and prop poses only.

Lab side (physical-ai-lab, `lab_commit` with robots/lab_autonomy/wipe_cover.py): the server op `world.wiped` turns the
contact points between a marked wiper and a marked surface, every physics step, into a contact patch and its normal
force, and accumulates them on a coverage grid (~5 mm cells) over the surface's marked regions. Measurement only; the
force-hold stroke (`force_moves.force_hold_move`, `press_and_slide` on the library's wire) lives in the controls layer.

Package keys (task.json):

    "wiping": {
      "wipers":  [{"item": "sponge", "pad_compliance": {"stiffness": 4000.0, "damping": 40.0}}],
      "surface": {"prim": "/World/Setting/stock_rack", "z": 0.786, "cell": 0.005,
                  "regions": {"area": {"center": [x, y], "half": [hx, hy]}, ...}},   # the surface prim's frame
      "pieces":  ["crumb_01", ...]}                                                     # sweep tasks: the loose pieces

1. Build (`author`, called by tasks.kit.build only when task.json has `wiping`): customData `exowatt:wipe` on each
   wiper body ({"role": "wiper"}) and on the surface prim ({"role": "surface", "regions", "cell", "z"}): the lab's gate
   reads them; PhysxContactReportAPI (threshold 0) on each wiper (reporting only); `pad_compliance` puts a PhysX
   compliant-contact material on the wiper's lowest collider (the pad): its contact acts as a spring of that stiffness
   (N/m) and damping (N s/m), as a foam pad compresses a few mm under the press, so a pad tilted a degree still lies
   flat on the surface (a rigid pad would touch along one edge). Everything else of the wiper keeps its material.
2. Teacher (`make_wipe()` -> `Wipe`, a PickPlace): the kit's pick of the wiper by its handle (the pole camera; the
   handle's top face is the item master `target.size` = handle footprint x the wiper's full height), then the raster:
   rows `pitch_m` apart across the area, each a force-hold stroke (`force_moves.force_hold_move`: a guarded approach,
   the press held at `force_n` on the low-passed wrist reading, the slide at `speed`, lift-off), the hand turned so
   the stroke runs across the fingers (the grip's stiff direction); then the kit's release puts the wiper back in its
   `place` region (its stand). routine_cfg `wipe`: {"region": {"center": [x, y], "half": [hx, hy]}, "surface_z",
   "by_condition": {cond: {"center", "half"}}, "axis": "y" | "x" (stroke direction, world), "pad": [lx, ly] (the pad's
   footprint, lx along the handle), "pitch_m" (default 0.8 x pad length), "over_m" (0.006: past each edge),
   "force_n" (8), "speed" (0.02), "hover_m" (0.015), "total_h" (the wiper's height, pad bottom to handle top)}.
   Sweep (`make_sweep()` -> `Sweep`): the same pick of a scraper or brush block, then straight strokes along
   `sweep.dir` at `sweep.contact_h` over the support, each from behind the area to past its edge over the tray, rows
   across the area (no force reading needed: a position-controlled stroke, as a hand brush is used).
3. Referee kinds (tasks.kit.gt dispatches here):
   - `wiped {surface, region, min_force_n, min_steps, min_coverage}`: the share of the region's cells that lay inside a
     contact patch of at least `min_force_n` for at least `min_steps` physics steps (world.wiped), >= min_coverage;
   - `pieces_in {objects | prefix, region, min_count | min_frac}`: how many of the pieces have their origin inside an
     oriented box (tasks.kit.gt's in_region), at least min_count (or min_frac of them);
   - `pieces_out {objects | prefix, region, max_count}`: at most max_count left inside the region.
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import math

WIPE_OP = "world.wiped"


# ------------------------------------------------------------------------------------------------ build (USD)
def author(stage, tj: dict) -> dict:
    """Marks, contact reports and the pad's compliant contact. Returns what it did (for the build log)."""
    from pxr import Sdf, Usd, UsdGeom, UsdPhysics, UsdShade   # noqa: PLC0415 - usd-core: PhysX schemas by name

    F = Sdf.ValueTypeNames.Float

    w = tj["wiping"]
    done = {"wipers": [], "surface": None, "pad": {}}
    for wd in w.get("wipers") or []:
        path = f"/World/Props/{wd['item']}"
        prim = stage.GetPrimAtPath(path)
        if not prim.IsValid():
            raise SystemExit(f"wiping: no wiper prim {path}")
        prim.SetCustomDataByKey("exowatt:wipe", {"role": "wiper"})
        prim.AddAppliedSchema("PhysxContactReportAPI")
        prim.CreateAttribute("physxContactReport:threshold", F, custom=True).Set(0.0)
        done["wipers"].append(path)
        pc = wd.get("pad_compliance")
        if pc:
            cols = [q for q in Usd.PrimRange(prim) if q.HasAPI(UsdPhysics.CollisionAPI)]
            if not cols:
                raise SystemExit(f"wiping: {path} has no collider")

            def zc(q):
                xf = UsdGeom.Xformable(q).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
                return float(xf.ExtractTranslation()[2])

            pad = min(cols, key=zc)
            mpath = f"/World/SettingLooks/phys_{wd['item']}_pad"
            mat = UsdShade.Material.Define(stage, mpath)
            pm = UsdPhysics.MaterialAPI.Apply(mat.GetPrim())
            pm.CreateStaticFrictionAttr(float(pc.get("mu_static", 0.7)))
            pm.CreateDynamicFrictionAttr(float(pc.get("mu_dynamic", 0.6)))
            pm.CreateRestitutionAttr(0.0)
            mp = mat.GetPrim()
            mp.AddAppliedSchema("PhysxMaterialAPI")
            mp.CreateAttribute("physxMaterial:compliantContactStiffness", F, custom=True).Set(float(pc["stiffness"]))
            mp.CreateAttribute("physxMaterial:compliantContactDamping", F, custom=True).Set(float(pc.get("damping", 0.0)))
            UsdShade.MaterialBindingAPI.Apply(pad).Bind(mat, UsdShade.Tokens.strongerThanDescendants, "physics")
            done["pad"][path] = {"collider": pad.GetPath().pathString, **pc}
    sv = w.get("surface")
    if sv:
        prim = stage.GetPrimAtPath(sv["prim"])
        if not prim.IsValid():
            raise SystemExit(f"wiping: no surface prim {sv['prim']}")
        mark = {"role": "surface", "cell": float(sv.get("cell", 0.005)),
                "regions": {k: {"center": [float(x) for x in v["center"]][:2], "half": [float(x) for x in v["half"]][:2]}
                            for k, v in (sv.get("regions") or {}).items()}}
        if sv.get("z") is not None:
            mark["z"] = float(sv["z"])
        prim.SetCustomDataByKey("exowatt:wipe", mark)
        done["surface"] = sv["prim"]
    return done


# ------------------------------------------------------------------------------------------------ raster (pure)
def raster(center, half, pad, axis: str = "y", pitch: float | None = None, over: float = 0.006):
    """Strokes covering the rectangle (world xy): [(start_xy, end_xy)], each the pad centre's path. The pad's footprint
    `pad` = (along the handle, across it); the stroke runs across the handle (`axis`), so a row's swath is pad[0] wide.
    Rows step across the other axis `pitch` apart (default 0.8 x the swath), the first and last flush with the edges
    (+ `over`); each stroke goes from `over` before one edge to `over` past the other, the pad's own half-length
    inside."""
    cx, cy = float(center[0]), float(center[1])
    hx, hy = float(half[0]), float(half[1])
    swath, depth = float(pad[0]), float(pad[1])
    along_h, across_h = (hy, hx) if axis == "y" else (hx, hy)
    pitch = float(pitch or 0.8 * swath)
    span = 2 * across_h + 2 * over - swath          # row-centre range across
    n = max(1, int(math.ceil(max(0.0, span) / pitch - 1e-9)) + 1)
    offs = [0.0] if n == 1 else [-span / 2 + span * k / (n - 1) for k in range(n)]
    a0, a1 = -along_h - over + depth / 2, along_h + over - depth / 2
    out = []
    for k, o in enumerate(offs):
        s, e = (a0, a1) if k % 2 == 0 else (a1, a0)   # boustrophedon
        if axis == "y":
            out.append(((cx + o, cy + s), (cx + o, cy + e)))
        else:
            out.append(((cx + s, cy + o), (cx + e, cy + o)))
    return out


# ------------------------------------------------------------------------------------------------ referee
def wiped_ok(bench, c: dict) -> tuple[bool, dict]:
    r = bench._l.run(bench.aio._t.request(WIPE_OP, surface=c["surface"], region=c["region"],
                                          min_force_n=float(c.get("min_force_n", 2.0)), min_steps=int(c.get("min_steps", 3))))
    if not r.get("wipe_scene"):
        return False, {"why": "no wipe scene on this server"}
    reg = r["surfaces"][c["surface"]]["regions"][c["region"]]
    return float(reg["coverage"]) >= float(c.get("min_coverage", 0.85)), {"coverage": round(float(reg["coverage"]), 4),
                                                                         "max_force_n": round(float(reg["max_force_n"]), 2)}


def piece_names(bench, c: dict) -> list[str]:
    if c.get("objects"):
        return list(c["objects"])
    pre = c["prefix"]
    return sorted(x.name for x in bench.world.list() if x.name.startswith(pre))


def count_in(bench, S_W, c: dict) -> tuple[int, int]:
    """(pieces inside c["region"], pieces) by their origins, stage frame."""
    import numpy as np   # noqa: PLC0415

    from .gt import _in_region, _stage_pose   # noqa: PLC0415
    names = piece_names(bench, c)
    k = 0
    for n in names:
        T, _ = _stage_pose(bench, S_W, n)
        k += bool(_in_region(np.asarray(T)[:3, 3], c["region"]))
    return k, len(names)


# ------------------------------------------------------------------------------------------------ teachers (box side)
def make_wipe():
    import numpy as np   # noqa: PLC0415

    from lab_autonomy.executor import StepResult   # noqa: PLC0415
    from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down   # noqa: PLC0415

    from .routine import PickPlace   # noqa: PLC0415

    class Wipe(PickPlace):
        """Pick the wiper, raster the area at the commanded press, put it back (module doc)."""

        def wcfg(self) -> dict:
            return dict(self.rc.get("wipe") or {})

        def wipe_region(self) -> dict:
            w = self.wcfg()
            reg = dict(w["region"])
            bc = (w.get("by_condition") or {}).get((self.kit or {}).get("condition"))
            if bc:
                reg.update(bc)
            return reg

        def wipe_strokes(self):
            w = self.wcfg()
            reg = self.wipe_region()
            c = self.to_world([reg["center"][0], reg["center"][1], float(w["surface_z"])])
            return raster(c[:2], reg["half"], w["pad"], w.get("axis", "y"), w.get("pitch_m"), float(w.get("over_m", 0.006))), float(c[2])

        def _hand_at(self, xy, z_pad_bottom: float, yaw: float, it):
            """The hand straight down at `yaw` with the wiper's pad centre at xy and the pad bottom at z."""
            w = self.wcfg()
            g = self.grip_depth(it)
            tips = z_pad_bottom + float(w["total_h"]) - g
            R = _rot_down(yaw)
            p = np.array([xy[0], xy[1], tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
            return _pose(R, p)

        def wipe(self, side: str, it) -> StepResult:
            from lab_autonomy import force_moves as FM   # noqa: PLC0415

            w = self.wcfg()
            _, z_s = self.wipe_strokes()
            hover = float(w.get("hover_m", 0.015))
            pad = [float(v) for v in w["pad"]]
            axis = w.get("axis", "y")
            ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
            ck.pop("dynamic", None)
            q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
            # hand yaws: the grasp's (the pad as it stood) and its half turn, then a quarter turn either way (the pad's
            # other side across the stroke: a narrower swath, more rows). The raster follows the pad's actual
            # footprint: the pad's long axis (along the handle) lies at the item's seen yaw turned by (yaw - grasp yaw).
            g0 = getattr(self, "_grasp_yaw", None)
            it_yaw = float(getattr(it, "yaw", 0.0) or 0.0)
            if g0 is None:
                g0, it_yaw = 0.0, 0.0
            reg = self.wipe_region()
            c = self.to_world([reg["center"][0], reg["center"][1], float(w["surface_z"])])
            plan = None
            for dy in (0.0, math.pi, math.pi / 2, -math.pi / 2):
                y = g0 + dy
                a_ = it_yaw + dy                                   # the pad's long axis, world
                across = abs(math.cos(a_)) if axis == "y" else abs(math.sin(a_))   # its share across the stroke
                swath = across * pad[0] + (1 - across) * pad[1]
                depth = (1 - across) * pad[0] + across * pad[1]
                strokes = raster(c[:2], reg["half"], (swath, depth), axis, w.get("pitch_m"), float(w.get("over_m", 0.006)))
                ends = [strokes[0][0], strokes[0][1], strokes[-1][0], strokes[-1][1]]
                if all(self.planners[side].ik(self._hand_at(e, z_s + hover, y, it), q_now, collision_kwargs=ck, restarts=3)
                       is not None for e in ends):
                    plan = (y, strokes, round(swath, 4))
                    break
            if plan is None:
                return StepResult(False, "no arm pose over the area to wipe")
            yaw, strokes, swath = plan
            self.note("wipe_plan", hand_yaw_deg=round(math.degrees(yaw), 1), swath=swath, rows=len(strokes))
            rec = []
            sensor = FM.sensor_for(self.ex)
            cur = None
            for k, (a, b) in enumerate(strokes):
                self.caption(f"wipe: stroke {k + 1} of {len(strokes)}", cam=f"wrist_{side[0]}")
                ok, why = False, "no approach over the area to wipe"
                order = [yaw, yaw + math.pi] if cur is None else [cur, cur + math.pi]
                for yy in order:   # the pad is symmetric under a half turn: the other hand yaw when one has no path
                    pose = self._hand_at(a, z_s + hover, yy, it)
                    if cur is not None and abs(yy - cur) < 1e-9:   # straight over from the last row's lift-off
                        r = self.linear(side, pose, holding=True, label="down to the area", ck=ck, stroke=True)
                        if r.ok:
                            ok = True
                            break
                        why = r.reason
                        continue
                    q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
                    qp = self.planners[side].ik(pose.translated(dz=0.05), q_now, collision_kwargs=self._ck(side, holding=True), restarts=4)
                    if qp is None:
                        continue
                    r = self.plan_and_go(side, qp, holding=True, label="over the area")
                    if not r.ok:
                        why = r.reason
                        continue
                    r = self.linear(side, pose, holding=True, label="down to the area", ck=ck, stroke=True)
                    if r.ok:
                        ok, cur = True, yy
                        break
                    why = r.reason
                if not ok:
                    return StepResult(False, why)
                if cur is None:
                    cur = yaw
                self.ex.settle(0.3)
                d = np.array([b[0] - a[0], b[1] - a[1], 0.0])
                # the pad lags the commanded slide (the arm yields to the pad's friction: a wiping task at 8 N, 20-40 mm short at
                # the far end of a row): the command runs `tail_m` past the row's end
                Ld = float(np.linalg.norm(d))
                if Ld > 1e-9:
                    d = d * (Ld + float(w.get("tail_m", 0.035))) / Ld
                # max_depth: the commanded press runs ~2-3 mm into the compliant pad but 20-40 mm past the first touch
                # (the arm's joint servo yields under the press; a wiping task: 21 mm for 7.7 N at x 0.46, > 30 mm at x 0.52)
                res = FM.force_hold_move(self.ex, side, (0.0, 0.0, 1.0), d, force=float(w.get("force_n", 8.0)),
                                         speed=float(w.get("speed", 0.02)), approach_travel=hover + 0.03,
                                         lift=hover, tare=True, sensor=sensor, max_depth=float(w.get("max_depth", 0.07)))
                info = {kk: (round(float(v), 3) if isinstance(v, float) else v) for kk, v in res.info.items()
                        if kk in ("force_mean", "force_std", "force_min", "force_max", "touch_frac", "settle", "depth")}
                rec.append({"ok": res.ok, "reason": res.reason, **info})
                self.note("wipe_stroke", k=k, ok=res.ok, reason=res.reason, **info)
                if not res.ok:
                    return StepResult(False, f"stroke {k + 1}: {res.reason}")
                q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
                up = self.models[side].tcp_pose(q_now).translated(dz=0.02)
                self.linear(side, up, holding=True, label="lift off", ck=ck, stroke=True)
            self.wipe_record = rec
            return StepResult(True, "", info={"strokes": rec})

        # ---- the area must be clear first (routine_cfg wipe.clear: something left standing in it is set aside)
        def withhold(self, report) -> list[str]:
            out = super().withhold(report)
            if self.wcfg().get("clear") and "kit:clear_area" not in out:
                out.append("kit:clear_area")
            return out

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch != "clear_area":
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            want = ("REPLAN_TO_OBSERVED",)
            if self.next_action in want or ((self.kit or {}).get("restore_branch") and getattr(self, "cur_action", None) in want):
                return True
            self.withheld_fired.append({"id": "kit:clear_area", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn("kit:clear_area", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def move_aside(self, b, key: str = "aside"):
            self._aside = True
            try:
                return super().move_aside(b, key)
            finally:
                self._aside = False

        def clear_area(self):
            """The pole camera over the area: anything standing in it (taller than `clear_min_h`, 2 cm) is set down in
            the `aside` region first, then the area is looked at again (twice at most). None = clear; otherwise the
            step fails: the wipe never runs over something standing in the area (it would push it off as it goes)."""
            w = self.wcfg()
            for _ in range(3):
                cs, _c = self.look("area")
                things = [c for c in self.items_only(cs) if c.height > float(w.get("clear_min_h", 0.02))]
                self.note("area_look", things=[c.as_dict() for c in things])
                if not things:
                    return None
                why = "something is standing in the area to wipe"
                if not self._allowed("clear_area", why):
                    return StepResult(False, why)
                r = self.move_aside(max(things, key=lambda c: c.cells))
                if not r.ok:
                    return r
            return StepResult(False, "the area is still not clear")

        def pick_item_step(self, side: str, it, gp):
            if not getattr(self, "_aside", False):
                self._grasp_yaw = float(gp[4])   # the wiper keeps the orientation it had on its stand
            if self.wcfg().get("clear") and not getattr(self, "_aside", False):
                r = self.clear_area()
                if r is not None:
                    return r
            return super().pick_item_step(side, it, gp)

        def place_item_step(self, side: str, it, key: str = "place"):
            if getattr(self, "_aside", False):   # setting a blocking item aside: no wipe
                return super().place_item_step(side, it, key)
            r = self.wipe(side, it)
            if not r.ok:
                return r
            return super().place_item_step(side, it, key)

    return Wipe


def make_sweep():
    import numpy as np   # noqa: PLC0415

    from lab_autonomy.executor import StepResult   # noqa: PLC0415
    from lab_autonomy.transfer import PAD_X, TIP_BELOW_TCP, _pose, _rot_down   # noqa: PLC0415

    from .routine import PickPlace   # noqa: PLC0415

    class Sweep(PickPlace):
        """Pick the scraper, push the pieces off the area into the tray in straight strokes, put it back."""

        def scfg(self) -> dict:
            return dict(self.rc.get("sweep") or {})

        def _hand_at(self, xy, z_blade_bottom: float, yaw: float, it):
            s = self.scfg()
            tips = z_blade_bottom + float(s["total_h"]) - self.grip_depth(it)
            R = _rot_down(yaw)
            p = np.array([xy[0], xy[1], tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
            return _pose(R, p)

        def sweep(self, side: str, it) -> StepResult:
            s = self.scfg()
            z0 = float(self.to_world([0, 0, float(s["surface_z"])])[2])
            zb = z0 + float(s.get("contact_h", 0.002))
            g0 = getattr(self, "_grasp_yaw", None)   # the blade keeps the orientation it had on its stand
            yaws = [g0, g0 + math.pi] if g0 is not None else [float(math.radians(a)) for a in s.get("yaw_deg", [0.0, 180.0])]
            ck = {**self._ck(side, holding=True), "ignore_env": "fingers"}
            ck.pop("dynamic", None)
            rows = (s.get("by_condition") or {}).get((self.kit or {}).get("condition")) or s["rows"]   # [[start, end], ...]
            # stage xy of the blade centre
            q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
            yaw = None
            for y in yaws:
                if all(self.planners[side].ik(self._hand_at(self.to_world([*p, 0])[:2], zb, y, it), q_now, collision_kwargs=ck,
                                              restarts=3) is not None for p in (rows[0][0], rows[0][1])):
                    yaw = y
                    break
            if yaw is None:
                return StepResult(False, "no arm pose along the sweep")
            self._sweep_yaw, self._sweep_zb, self._sweep_ck = yaw, zb, ck
            return self.run_rows(side, it, rows, yaw, zb, ck)

        # ---- pieces left on the area after the sweep: look and sweep again through them (withheld: kit:resweep)
        def withhold(self, report) -> list[str]:
            out = super().withhold(report)
            if "kit:resweep" not in out:
                out.append("kit:resweep")
            return out

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch != "resweep":
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            want = ("REPLAN_TO_OBSERVED",)
            if self.next_action in want or ((self.kit or {}).get("restore_branch") and getattr(self, "cur_action", None) in want):
                return True
            self.withheld_fired.append({"id": "kit:resweep", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn("kit:resweep", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def remaining(self) -> list:
            """Pieces the pole camera still sees lying in the `spill` region: points 3-15 mm over the support, on a
            heightmap of HM_RES cells, connected groups of >= `min_cells` (3); their centres (world xy)."""
            from scipy import ndimage   # noqa: PLC0415

            from lab_autonomy import perception as P   # noqa: PLC0415
            s = self.scfg()
            reg = self.region("spill")
            pts, _ = P.deproject(self.read_fresh("top"))
            c, h, z0 = reg["c"], reg["half"], reg["z"]
            m = (np.abs(pts[:, 0] - c[0]) < h[0]) & (np.abs(pts[:, 1] - c[1]) < h[1]) & (pts[:, 2] > z0 + float(s.get("min_h", 0.003))) \
                & (pts[:, 2] < z0 + 0.015)
            q = pts[m]
            if not len(q):
                return []
            lo = c - h
            n = np.ceil(2 * h / self.HM_RES).astype(int) + 1
            k = np.clip(np.floor((q[:, :2] - lo) / self.HM_RES).astype(int), 0, n - 1)
            occ = np.zeros(n, bool)
            occ[k[:, 0], k[:, 1]] = True
            lab, nl = ndimage.label(occ, structure=np.ones((3, 3)))
            out = []
            for i in range(1, nl + 1):
                cells = np.argwhere(lab == i)
                if len(cells) >= int(s.get("min_cells", 3)):
                    out.append(lo + (cells.mean(axis=0) + 0.5) * self.HM_RES)
            self.note("pieces_seen", n=len(out), at=[[round(float(v), 3) for v in p] for p in out])
            return out

        def resweep_rows(self, seen) -> list:
            """Lanes through the pieces still seen (world xy): grouped along the blade's width (`lane_m`, blade width -
            2 cm), each stroke from `behind_m` (2.5 cm) behind the rearmost piece of its lane to the rows' common end."""
            s = self.scfg()
            lane = float(s.get("lane_m", 0.11))
            end_y = float(self.to_world([*s["rows"][0][1], 0])[1])
            xs = sorted(seen, key=lambda p: p[0])
            rows = []
            while xs:
                x0 = xs[0][0]
                grp = [p for p in xs if p[0] <= x0 + lane]
                xs = [p for p in xs if p[0] > x0 + lane]
                xc = (min(p[0] for p in grp) + max(p[0] for p in grp)) / 2
                y_back = max(p[1] for p in grp) + float(s.get("behind_m", 0.025))
                # the stroke ends over the pan: its end x kept within the pan's mouth (`end_x`, stage x range); the lane
                # itself is kept within `lane_x` (default end_x +- 2 cm: the blade's half width still covers the pieces
                # beside it, and the arm reaches it; a sweeping task, v:strays: a lane at x 0.525 had no approach)
                ex_rng = s.get("end_x")
                xs_, xe = xc, xc
                if ex_rng:
                    lo_, hi_ = sorted(float(self.to_world([v, 0.0, 0.0])[0]) for v in ex_rng)
                    xe = min(max(xc, lo_), hi_)
                    ln = s.get("lane_x")
                    llo, lhi = (sorted(float(self.to_world([v, 0.0, 0.0])[0]) for v in ln) if ln else (lo_ - 0.02, hi_ + 0.02))
                    xs_ = min(max(xc, llo), lhi)
                    xe = min(max(xs_, lo_), hi_)
                rows.append([[xs_, y_back], [xe, end_y]])
            return rows[:4]

        def run_rows(self, side: str, it, rows, yaw: float, zb: float, ck: dict, world: bool = False) -> StepResult:
            q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
            for k, (a, b) in enumerate(rows):
                a_w = np.asarray(a, float) if world else self.to_world([*a, 0])[:2]
                b_w = np.asarray(b, float) if world else self.to_world([*b, 0])[:2]
                self.caption(f"sweep: stroke {k + 1} of {len(rows)}", cam=f"wrist_{side[0]}")
                qp = None
                for yy in (yaw, yaw + math.pi):   # the blade is symmetric under a half turn
                    pre = self._hand_at(a_w, zb + 0.04, yy, it)
                    qp = self.planners[side].ik(pre, q_now, collision_kwargs=self._ck(side, holding=True), restarts=6)
                    if qp is not None:
                        yaw = yy
                        break
                if qp is None:
                    return StepResult(False, f"no approach for sweep stroke {k + 1}")
                r = self.plan_and_go(side, qp, holding=True, label="behind the pieces")
                if not r.ok:
                    return r
                r = self.linear(side, self._hand_at(a_w, zb, yaw, it), holding=True, label="blade down", ck=ck, stroke=True)
                if not r.ok:
                    return r
                # the push itself at the contact caps (slow): a stroke-speed push throws 0.15 g pieces over the pan's
                # walls (a sweeping task's smoke: 4 of 30 beans ended on the floor, 2 over the back wall). With `lip_y` (stage y of the
                # pan's front lip) the blade runs `contact_h` over the deck up to the lip (low enough that no piece
                # wedges under its edge: a wedged 0.15 g bean is shot off the bench) and `contact_h_pan` over the pan's
                # floor after it
                sc = self.scfg()
                fast = bool(sc.get("fast_push", False))
                if sc.get("lip_y") is not None:
                    ly = float(self.to_world([0.0, float(sc["lip_y"]), 0.0])[1])
                    f = (ly - a_w[1]) / (b_w[1] - a_w[1]) if abs(b_w[1] - a_w[1]) > 1e-9 else 1.0
                    f = min(max(f, 0.0), 1.0)
                    m_w = a_w + f * (b_w - a_w)
                    zp = zb - float(sc.get("contact_h", 0.003)) + float(sc.get("contact_h_pan", 0.003))
                    r = self.linear(side, self._hand_at(m_w, zb, yaw, it), holding=True, label="sweep", ck=ck, stroke=fast)
                    if r.ok:
                        r = self.linear(side, self._hand_at(b_w, zp, yaw, it), holding=True, label="sweep into the pan", ck=ck,
                                        stroke=fast)
                else:
                    r = self.linear(side, self._hand_at(b_w, zb, yaw, it), holding=True, label="sweep", ck=ck, stroke=fast)
                self.note("sweep_stroke", k=k, ok=r.ok, reason=r.reason, world=world)
                q_now = np.asarray(getattr(self.bench.refresh(), side).q, float)
                self.linear(side, self.models[side].tcp_pose(q_now).translated(dz=0.04), holding=True, label="lift", ck=ck,
                            stroke=True)
            return StepResult(True, "")

        def move_aside(self, b, key: str = "aside"):
            self._aside = True
            try:
                return super().move_aside(b, key)
            finally:
                self._aside = False

        def pick_item_step(self, side: str, it, gp):
            if not getattr(self, "_aside", False):
                self._grasp_yaw = float(gp[4])
            return super().pick_item_step(side, it, gp)

        def place_item_step(self, side: str, it, key: str = "place"):
            if getattr(self, "_aside", False):
                return super().place_item_step(side, it, key)
            r = self.sweep(side, it)
            if not r.ok:
                return r
            if "spill" in self.rc:
                for _ in range(int(self.scfg().get("resweeps", 2))):
                    seen = self.remaining()
                    if not seen:
                        break
                    why = f"{len(seen)} loose pieces are still lying on the deck after the sweep"
                    if not self._allowed("resweep", why):
                        rp = super().place_item_step(side, it, key)   # the scraper back on its stand, then stop
                        return StepResult(False, why if rp.ok else rp.reason)
                    rows = self.resweep_rows(seen)
                    self.note("resweep", rows=[[[round(float(v), 3) for v in a], [round(float(v), 3) for v in b]] for a, b in rows])
                    r = self.run_rows(side, it, rows, self._sweep_yaw, self._sweep_zb, self._sweep_ck, world=True)
                    if not r.ok:
                        return r
            return super().place_item_step(side, it, key)

    return Sweep


def __getattr__(name):   # tasks.kit.wiping:Wipe / :Sweep (lazy: the lab tree only on the box)
    if name in ("Wipe", "Sweep"):
        cls = make_wipe() if name == "Wipe" else make_sweep()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
