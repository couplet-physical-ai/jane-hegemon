"""In-hand reorienting, lineage 10 (D99 family 7, era2-f7-s2): challenges whose decision reaches Jane.

Why a second module. In lineage 9's freeze smoke (Jane on) family 7's `v:facing` cells never reached Jane: FlipOver's
facing stop latched (`_flip_done`), so the re-run skipped the flip and failed with other words each attempt ("item not
seen at the pick spot", then "no arm reaches ..."); the fast layer answered every new failure class confidently, the
repeat trigger (floor/escalation.py, `repeat_family_after` 2: the same failure on two attempts in a row asks Jane even
when the fast layer is sure) never fired, and the restoring decision (REGRASP) came too late for a branch the routine
had already dropped. Lineage 9's tasks and inhand.py stay as frozen; the lineage-10 rule lives here.

The rule (every family can reuse it; the handoff carries the 15-line version):
1. The challenge stop is a check the routine makes BEFORE it moves, from what the pole camera sees (which way the part
   faces, which face is up, where it lies), and it stops with ONE fixed sentence.
2. The stop never latches: a re-run and a look-again reach the same check on the same unmoved scene and stop with the
   same sentence, so the failure repeats and the repeat trigger asks Jane at the second decision.
3. The sentence names the fact in plain words and none of the fast layer's failure keywords (no "grasp missed", "no
   arm reaches", "is lying on its side", "not seen at the pick", ...): it is an unknown cause, whose ladder is a plain
   retry then a look again, both of which reproduce the stop.
4. The recovery is restored by REGRASP only (not RETRY_STAGE, not REPLAN_TO_OBSERVED): no rung of the fast layer's
   unknown-cause ladder can run it by accident, so the success that follows is Jane's choice (or a library that
   learned it).
5. The recovery is a family motion (turn it end for end via a rest, turn it round where it stands), never a re-run.

Routines:
- `make_end_for_end()` -> EndForEnd: the kit's pivot (inhand.make_reorient_up: stand a lying box up, marked end on
  top, then the normal pick and place) as the mainline. routine_cfg `end_for_end` {say, end_yaw_deg, rest (region key,
  default "rest")}: when the box lies with its marked end the way no hand can pivot it from (the pivot's reach band),
  the routine stops with `say` (withheld: `kit:end_for_end`, REGRASP restores it). The recovery picks the lying box
  top-down, turns it end for end in the hand while carrying it and sets it down lying in the `rest` region with its
  marked end toward `end_yaw_deg` (stage frame), then pivots it up there.
- `make_flip_over_l10()` -> FlipOverL10: inhand.FlipOver whose withheld stops (kit:turn_round, kit:clear_landing)
  never latch, and whose turn_round is restored by REGRASP only (as before). Its `facing` stop sentence is
  routine_cfg flip `facing_say` (default below).
No limits anywhere.
"""
from __future__ import annotations

import math

FACING_SAY = "the printed side of the standing box faces the wrong way to tip it over from where it stands"


def _withheld(rt, branch: str, reason: str, want: tuple) -> bool:
    """The branch runs in the teacher, or in the mainline when the decision that started this attempt (or the next
    one) is in `want`; otherwise it is reported as withheld (every time it is reached: a re-run reports it again)."""
    if not rt.mainline:
        return True
    if rt.next_action in want:
        return True
    if (rt.kit or {}).get("restore_branch") and getattr(rt, "cur_action", None) in want:
        return True
    rt.withheld_fired.append({"id": f"kit:{branch}", "reason": reason})
    if rt.report_fn is not None:
        try:
            rt.report_fn(f"kit:{branch}", reason)
        except Exception:  # noqa: BLE001
            pass
    return False


def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def make_end_for_end():
    import numpy as np   # noqa: PLC0415 - box side
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    from .inhand import make_reorient_up   # noqa: PLC0415
    from .routine import PAD_X, TIP_BELOW_TCP, _pose, _rot_down   # noqa: PLC0415

    Base = make_reorient_up()

    class EndForEnd(Base):
        """Stand a lying box up marked end on top (the pivot, mainline); turned the wrong way: end for end via a rest."""

        def ef_cfg(self) -> dict:
            ef = self.rc.get("end_for_end")
            return dict(ef) if isinstance(ef, dict) else {}

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return ids + (["kit:end_for_end"] if self.ef_cfg() else [])

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "end_for_end":
                return _withheld(self, branch, reason, ("REGRASP",))
            return super()._allowed(branch, reason)

        def reorient(self, ly: dict, cs: list):
            ef = self.ef_cfg()
            if not ef:
                return super().reorient(ly, cs)
            c = ly["cuboid"]
            self.obstacles = self.items_only([o for o in cs if o is not c and np.linalg.norm(o.center[:2] - c.center[:2]) > 0.02])
            p = self.reorient_plan(ly)
            u = np.asarray(ly["axis"], float)
            self.note("end_for_end_check", item=c.as_dict(), top=ly["top"], marked_dir_deg=round(math.degrees(math.atan2(u[1], u[0])), 1),
                      pivot=None if p is None else p["side"])
            if p is not None:
                return super().reorient(ly, cs)
            why = str(ef.get("say") or "the box lies with its marked end the wrong way to stand it up from here")
            if not self._allowed("end_for_end", why):
                return StepResult(False, why)
            r = self.turn_end_for_end(ly, cs)
            self.note("end_for_end", ok=r.ok, reason=r.reason)
            if not r.ok:
                return r
            cs2, _ = self.look("pick")
            ly2 = self.lying(cs2)
            if ly2 is None:
                return StepResult(False, "the box is not lying where it was set down")
            return super().reorient(ly2, cs2)

        # ------------------------------------------------------------ the recovery: end for end via the rest
        def turn_end_for_end(self, ly: dict, cs: list):
            ef = self.ef_cfg()
            c = ly["cuboid"]
            u = np.asarray(ly["axis"], float)
            want = math.radians(float(ef.get("end_yaw_deg", 0.0))) + self._stage_yaw()
            self._e4e_turn = _wrap(want - math.atan2(u[1], u[0]))
            key = str(ef.get("rest", "rest"))
            self.obstacles = self.items_only([o for o in cs if o is not c and np.linalg.norm(o.center[:2] - c.center[:2]) > 0.02])
            try:
                side, gp = self.choose_arm(c, key=key)
                self.note("end_for_end_plan", side=side, turn_deg=round(math.degrees(self._e4e_turn), 1))
                if side is None:
                    return StepResult(False, "the lying box cannot be picked up and set down turned end for end")
                self.caption("turn the box end for end on the way to the rest", cam=f"wrist_{side[0]}")
                r = self.pick_item_step(side, c, gp)
                if not r.ok:
                    self.held = None
                    self.park()
                    return r
                r = self.place_item_step(side, c, key)
                if not r.ok:
                    self.ex.gripper(side, self.open_q(c), max_time=0.8)
                    self.held = None
                self.park()
                return r
            finally:
                self._e4e_turn = None

        def choose_arm(self, it, flip: bool = False, key: str = "place"):
            if getattr(self, "_e4e_turn", None) is None or key == "place":
                return super().choose_arm(it, flip, key)
            sides = sorted(("left", "right"), key=lambda s: abs(self.desc.arms[s].base_pose[1] - it.center[1]))
            for side in sides:
                for fl in (flip, not flip):
                    gp = self.plan_grasp(side, it, fl)
                    if gp is None:
                        continue
                    self._e4e_gyaw = float(gp[4])
                    self._attach(it, self.grip_depth(it))
                    rp = self.plan_release(side, it, gp[1], key)
                    self.held = None
                    if rp is not None:
                        return side, gp
                    self.note("release_unreachable", side=side, flip=fl, key=key)
            return None, None

        def release_poses(self, it, key: str = "place"):
            if getattr(self, "_e4e_turn", None) is None or key == "place":
                return super().release_poses(it, key)
            reg = self.region(key)
            clear = float((self.cur.get(key) or self.rc[key]).get("drop_clear", 0.012))
            g = self.grip_depth(it)
            z_tips = reg["z"] + clear + it.height - g
            dx = min(0.03, float(reg["half"][0]))
            dy = min(0.03, float(reg["half"][1]))
            spots = [reg["c"]] + [reg["c"] + np.array(d) for d in ((dx, 0.0), (-dx, 0.0), (0.0, dy), (0.0, -dy))]
            y0 = float(getattr(self, "_e4e_gyaw", 0.0)) + float(self._e4e_turn)
            out = []
            for s in spots:
                for tw in (0.0, math.radians(8), -math.radians(8)):
                    R = _rot_down(y0 + tw)
                    p = np.array([s[0], s[1], z_tips + TIP_BELOW_TCP]) - R[:, 0] * PAD_X
                    out.append((_pose(R, p), y0 + tw))
            return out

    return EndForEnd


def make_flip_over_l10():
    from .inhand import make_flip_over   # noqa: PLC0415

    Base = make_flip_over()

    class FlipOverL10(Base):
        """FlipOver whose challenge stops never latch (see the module doc)."""

        def lay_down(self, st, cs):
            r, stop = super().lay_down(st, cs)
            if stop and r.reason == "the label faces a way the box cannot be tipped over from here":
                from lab_autonomy.executor import StepResult   # noqa: PLC0415
                r = StepResult(False, str(self.fl_cfg().get("facing_say") or FACING_SAY))
            return r, stop

        def run_step(self, action) -> dict:
            if getattr(self, "_flip_done", False):
                return super(Base, self).run_step(action)
            tries = 1 if self.mainline else int(self.rc.get("retries", 2))
            self._flipping = True
            try:
                for k in range(tries):
                    cs, it = self.look("pick")
                    if it is not None:
                        break
                    st = self.standing(cs)
                    if st is None:
                        break
                    r, stop = self.lay_down(st, cs)
                    if stop:   # withheld: no latch, the next attempt reaches this same check and stops the same way
                        return {"success": False, "reason": r.reason, "attempts": k + 1,
                                "withheld_fired": list(self.withheld_fired)}
                    if not r.ok:
                        self.note("flip_failed", reason=r.reason, attempt=k + 1)
                        self.held = None
            finally:
                self._flipping = False
            self._flip_done = True
            return super(Base, self).run_step(action)

    return FlipOverL10


def __getattr__(name):   # tasks.kit.inhand2:EndForEnd / FlipOverL10 (lazy: the lab tree only on the box)
    mk = {"EndForEnd": make_end_for_end, "FlipOverL10": make_flip_over_l10}.get(name)
    if mk is not None:
        cls = mk()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
