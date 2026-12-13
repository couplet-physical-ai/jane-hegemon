"""T861: the kit's wipe teacher (tasks/kit/wiping.py: pick the bench wiper by its handle, raster the taped area at a
5 N press held on the wrist reading, put it back in its tray), with this task's own challenges, kept in this file (no
kit change):

- square_up (routine_cfg wipe.square {yaw_deg, tol_deg, say}): before it takes the wiper, the routine reads from the
  pole camera which way the handle runs. Held as it should be, the fingers close across the stroke (the grip's stiff
  direction); with the handle crosswise to that (more than tol_deg off) the strokes would run along the finger pads and
  twist the pad in the hand (a held-out task's first layout: a 20 deg hand yaw ended in the controls layer's contact stop). The
  routine stops with ONE fixed sentence (`say`, "where" filled in) BEFORE it moves; the stop never latches, so a plain
  retry and a fresh look reach the same check on the same unmoved scene and stop the same way (tasks/kit/inhand2.py's
  rule). Withheld in the mainline as kit:square_up, restored by REGRASP only (not on the fast layer's unknown-cause
  ladder RETRY_STAGE -> REPLAN_TO_OBSERVED -> GIVE_UP). The recovery: take the wiper by its handle and set it down
  where it stood, turned square (release at item yaw `yaw_deg`, the hand turned by the yaw the handle sat at in the
  fingers), then the normal job.
- find_tool (routine_cfg wipe.find, as in a held-out task): the wiper is looked for in its tray first; when it is not there the
  routine stops with "the bench wiper is not in its tray" (withheld as kit:find_tool, restored by REPLAN_TO_OBSERVED or
  REGRASP); restored, it looks in the caddy beside the tray (routine_cfg `search`). Once found there the routine keeps
  looking there (the find is remembered; the lift-out stop is not).
- find_auto (routine_cfg wipe.find_auto, T861; Hegemon 06:08Z): when the tray is empty the routine itself looks in the
  caddy (no stop, no decision), so v:in_caddy holds ONE decision (lift_out). (A two-stop cell, find then lift-out, uses up
  the episode's attempts before the repeat trigger can reach Jane: such a two-stop condition was cut.)
- lift_out (routine_cfg wipe.deep {rim_h, hold_m, short_m}): found in the caddy, the routine reads from the pole camera how
  much of the handle shows above the caddy's rim (the handle top over the caddy floor minus the rim's taught height);
  under the normal hold (hold_m) the fingers would come down on the rim (they reach 13 mm out from each side of the
  handle, the caddy leaves 22 mm), so it stops with ONE fixed sentence before it moves (no latch). Withheld as
  kit:lift_out, restored by REGRASP only. The recovery: take the wiper by the top of its handle (short_m), lift it out,
  set it square in its tray (`turn` region, item yaw `yaw_deg`), then the normal job from the tray.
Explicit keys routine_cfg.wipe.square / wipe.find; nothing reads the world's variant.
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace."""
import math

from tasks.kit.wiping import make_wipe

FIND_RESTORE = ("REPLAN_TO_OBSERVED", "REGRASP")
SQUARE_RESTORE = ("REGRASP",)
SAY = "the wiper lies crosswise {where}: held like that, its pad would twist between the fingers on every stroke"
DEEP_SAY = "only the top of the wiper's handle shows above the caddy's rim: at its normal hold the fingers would come down on the rim"
LIFT_RESTORE = ("REGRASP",)


def _wrap_half(a: float) -> float:
    """An axis direction difference folded to [-pi/2, pi/2) (a handle has no front)."""
    return (a + math.pi / 2) % math.pi - math.pi / 2


def _make():
    import numpy as np   # noqa: PLC0415 - box side

    Wipe = make_wipe()

    class Routine(Wipe):
        def withhold(self, report) -> list[str]:
            out = super().withhold(report)
            if self.wcfg().get("find") and "kit:find_tool" not in out:
                out.append("kit:find_tool")
            if self.sq_cfg() and "kit:square_up" not in out:
                out.append("kit:square_up")
            if self.deep_cfg() and "kit:lift_out" not in out:
                out.append("kit:lift_out")
            return out

        def sq_cfg(self) -> dict:
            s = self.wcfg().get("square")
            return dict(s) if isinstance(s, dict) else {}

        def _gate(self, branch: str, reason: str, want: tuple) -> bool:
            if not self.mainline:
                return True
            if self.next_action in want or ((self.kit or {}).get("restore_branch")
                                            and getattr(self, "cur_action", None) in want):
                return True
            self.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn(f"kit:{branch}", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "find_tool":
                return self._gate(branch, reason, FIND_RESTORE)
            if branch == "square_up":
                return self._gate(branch, reason, SQUARE_RESTORE)
            if branch == "lift_out":
                return self._gate(branch, reason, LIFT_RESTORE)
            return super()._allowed(branch, reason)

        def region(self, key: str, widen: float = 0.0) -> dict:
            if key == "pick" and getattr(self, "_search", False):
                r = super().region("search", widen)
                r["key"] = "pick"
                return r
            if key == "turn" and getattr(self, "_turn_at", None) is not None:
                c, z = self._turn_at
                h = [float(v) for v in (self.rc.get("turn") or {}).get("half", [0.01, 0.01])]
                return {"c": np.asarray(c, float), "half": np.asarray(h, float) + widen, "z": float(z), "key": "turn"}
            return super().region(key, widen)

        def deep_cfg(self) -> dict:
            d = self.wcfg().get("deep")
            return dict(d) if isinstance(d, dict) else {}

        def grip_depth(self, it) -> float:
            short = getattr(self, "_short", None)
            if short is not None:
                return float(short)
            return super().grip_depth(it)

        def lift_out(self, it):
            """None when enough of the handle shows (or the lift-out worked); else the stop's StepResult."""
            from lab_autonomy.executor import StepResult   # noqa: PLC0415
            dp = self.deep_cfg()
            show = float(it.height) - float(dp.get("rim_h", 0.0))
            hold = float(dp.get("hold_m", 0.016))
            self.note("rim_check", item=it.as_dict(), shows_m=round(show, 4), hold_m=hold)
            if show >= hold + 0.003:
                return None
            why = str(dp.get("say") or DEEP_SAY)
            if not self._allowed("lift_out", why):
                return StepResult(False, why)
            self.caption("lift the wiper out of the caddy by the top of its handle")
            self._short = float(dp.get("short_m", 0.007))
            self._turn_at = None
            try:
                r = self.move_aside(it, key="turn")
            finally:
                self._short = None
            self.note("lift_out", ok=r.ok, reason=r.reason)
            if r.ok:
                self._found_off_tray = False
                self._search = False
            return None if r.ok else r

        def handle_off(self, it) -> float:
            """How far the handle's long axis is turned from the way it should run (rad, folded)."""
            yaw0 = it.yaw if it.major >= it.minor else it.yaw + math.pi / 2
            want = math.radians(float(self.sq_cfg().get("yaw_deg", 0.0))) + self._stage_yaw()
            return _wrap_half(yaw0 - want)

        def square_up(self, it, where: str):
            """None when the handle runs the right way (or the turn worked); else the stop's StepResult."""
            from lab_autonomy.executor import StepResult   # noqa: PLC0415
            sq = self.sq_cfg()
            off = self.handle_off(it)
            tol = math.radians(float(sq.get("tol_deg", 45.0)))
            self.note("square_check", item=it.as_dict(), off_deg=round(math.degrees(off), 1), where=where)
            if abs(off) <= tol:
                return None
            why = str(sq.get("say") or SAY).format(where=where)
            if not self._allowed("square_up", why):
                return StepResult(False, why)
            self.caption("set the wiper square where it sits")
            self._turn_at = (np.asarray(it.center[:2], float), float(it.center[2] - it.height))
            try:
                r = self.move_aside(it, key="turn")
            finally:
                self._turn_at = None
            self.note("square_up", ok=r.ok, reason=r.reason)
            return None if r.ok else r

        def run_step(self, action) -> dict:
            self._search = bool(getattr(self, "_found_off_tray", False))
            w = self.wcfg()
            if w.get("find_auto") and not self._search and not getattr(self, "_aside", False):
                self.caption("look for the wiper in its tray")
                _cs, it = self.look("pick")
                if it is None:   # the routine's own second place to look (no stop, no decision)
                    self.note("wiper_missing", where="tray")
                    self._search = True
                    self.caption("look in the caddy for the wiper")
            if w.get("find") and not self._search and not getattr(self, "_aside", False):
                self.caption("look for the wiper in its tray")
                _cs, it = self.look("pick")
                if it is None:
                    why = "the bench wiper is not in its tray"
                    self.note("wiper_missing", where="tray")
                    if not self._allowed("find_tool", why):
                        return {"success": False, "reason": why, "attempts": 1}
                    self._search = True
                    self.caption("look in the caddy for the wiper")
            if self._search and self.deep_cfg() and not getattr(self, "_aside", False):
                _cs, it = self.look("pick")
                if it is not None:
                    self._found_off_tray = True
                    r = self.lift_out(it)
                    if r is not None:
                        return {"success": False, "reason": r.reason, "attempts": 1}
            if self.sq_cfg() and not getattr(self, "_aside", False):
                _cs, it = self.look("pick")
                if it is not None:
                    if self._search:
                        self._found_off_tray = True
                    r = self.square_up(it, "in the caddy" if self._search else "in its tray")
                    if r is not None:
                        return {"success": False, "reason": r.reason, "attempts": 1}
            return super().run_step(action)

    return Routine


def __getattr__(name):   # tasks.T861.routine:Routine (lazy: the lab tree only on the box)
    if name == "Routine":
        cls = _make()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
