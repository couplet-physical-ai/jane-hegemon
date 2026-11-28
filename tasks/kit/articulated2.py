"""Articulated, lineage 11 (D99 family 3, era2-l11h-f3): challenges whose decision reaches Jane.

Why a second module. Lineage 10's library settles every challenge of the family on the fast layer's ladder: a door's
swing cleared (`kit:unstack`) and a latch drawn (`kit:unlatch`, `kit:hold`) are all restored by REPLAN_TO_OBSERVED,
which is a rung of the ladder (RETRY_STAGE -> REPLAN_TO_OBSERVED -> GIVE_UP) for any failure text, so lineage 10's seed
wins the family's first-time part at 0.97 with help off. tasks/kit/articulated.py stays exactly as it is (lineage 9's
and 10's tasks import it); the lineage-11 challenges live here and follow tasks/kit/inhand2.py's rule:

1. The challenge stop is a check the routine makes BEFORE it moves, from what the pole camera sees (where the other
   door's handle is, where the catch's knob is), and it stops with ONE fixed sentence (routine_cfg `say`).
2. The stop never latches: a re-run and a look-again reach the same check on the same unmoved scene and stop with the
   same sentence, so the failure repeats (the repeat trigger asks Jane at the second decision when help is on).
3. The sentence names the fact in plain words and none of the fast layer's failure keywords: an unknown cause, whose
   ladder is a plain retry then a look again, both of which reproduce the stop.
4. The recovery is restored by REGRASP only (not RETRY_STAGE, not REPLAN_TO_OBSERVED).
5. The recovery is a family motion (swing the other door open first; hold the catch drawn with the second hand while
   the first pulls), never a re-run.

Routines:
- `make_door_first()` -> DoorFirst: the hinge teacher (articulated.make_hinged, the swing-a-cabinet-door-open task's)
  with one check before the door is touched: routine_cfg `first` = another door whose edge laps over this one's (a pair
  of cabinet doors, the second leaf's lapping strip in front of the first leaf's free edge). When the pole camera sees
  that door's handle turned less than `free_deg` from its closed pose, the routine stops with `say` (withheld:
  `kit:<branch>`, default `kit:other_door`, REGRASP restores it). The recovery swings that door open on its own hinge
  (the same hinge teacher, its own `hinged` dict, `goal_deg`), then the routine swings the main door as usual (its own
  clear-the-swing branch, kit:unstack, keeps its REPLAN_TO_OBSERVED restore).
- `make_hold_l11()` -> HoldL11: articulated.make_sequence's teacher whose latch branch `hold_back` (a spring catch held
  drawn with one hand while the other pulls) is restored by REGRASP only (the step-1 `hold` branch also takes
  REPLAN_TO_OBSERVED and stays as it was for the hold-the-spring-catch drawer tasks).
No limits anywhere: nothing clamps a joint, a speed, a force or the workspace.
"""
from __future__ import annotations

import math

from .inhand2 import _withheld


def make_door_first():
    from .articulated import make_hinged   # noqa: PLC0415 - box side

    Hinged = make_hinged()

    class DoorFirst(Hinged):
        """A door of a pair whose other leaf laps over its edge: that leaf is swung open first (see the module doc).

        routine_cfg "first": {"branch": "other_door", "say": <the stop sentence>, "free_deg": 35 (the other door's opening
        from which this door's edge is clear of its lapping strip), "caption": <the recovery's caption>,
        "target": {the other door's handle bar, as routine_cfg target}, "pick": {the region its handle is looked for in},
        "hinged": {the other door's hinge, as routine_cfg hinged; goal_deg = how far the recovery opens it}}"""

        def fc(self):
            fc = self.rc.get("first")
            return fc if isinstance(fc, dict) else None

        def first_branch(self) -> str:
            return str((self.fc() or {}).get("branch") or "other_door")

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            if self.fc() is not None and f"kit:{self.first_branch()}" not in ids:
                ids.append(f"kit:{self.first_branch()}")
            return ids

        def _allowed(self, branch: str, reason: str) -> bool:
            if self.fc() is not None and branch == self.first_branch():
                return _withheld(self, branch, reason, ("REGRASP",))
            return super()._allowed(branch, reason)

        def _set_cur(self, st: dict) -> tuple:
            import numpy as np   # noqa: PLC0415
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

        def first_angle(self):
            """The other door's opening (rad) from its seen handle, or None when its handle is not seen."""
            saved = self._set_cur(self.fc())
            try:
                cs, it = self.look("pick")
                if it is None:
                    self.note("first_seen", seen=False)
                    return None
                ang = self.angle_of(it)
                self.note("first_seen", item=it.as_dict(), angle_deg=round(math.degrees(ang), 1),
                          free_deg=float(self.fc().get("free_deg", 35.0)))
                return ang
            finally:
                self._restore_cur(saved)

        def run_step(self, action) -> dict:
            fc = self.fc()
            if fc is None or self.cur is fc:
                return super().run_step(action)
            free = math.radians(float(fc.get("free_deg", 35.0)))
            ang = self.first_angle()
            if ang is not None and ang < free:
                why = str(fc["say"])
                # withheld in the mainline: the routine does not swing the other door and stops (no latch: the next
                # attempt reaches this same check on the same scene and stops the same way)
                if not self._allowed(self.first_branch(), why):
                    return {"success": False, "reason": why, "attempts": 0, "withheld_fired": list(self.withheld_fired)}
                saved = self._set_cur(fc)
                try:
                    self.caption(str(fc.get("caption") or "swing the other door open first"))
                    v = super().run_step(action)
                finally:
                    self._restore_cur(saved)
                self.note("first_done", ok=bool(v.get("success")), reason=v.get("reason"))
                self.park()
                if not v.get("success"):
                    a2 = self.first_angle()   # turned short of its goal but clear of this door's edge: go on
                    if a2 is None or a2 < free:
                        return v
            return super().run_step(action)

    return DoorFirst


def make_hold_l11():
    from .articulated import make_sequence   # noqa: PLC0415 - box side

    Sequence = make_sequence()

    class HoldL11(Sequence):
        """Sequence whose latch branch `hold_back` (hold a spring catch drawn with the second hand) only REGRASP restores."""

        LATCH_WANT = {**Sequence.LATCH_WANT, "hold_back": ("REGRASP",)}

    return HoldL11


def __getattr__(name):   # tasks.kit.articulated2:DoorFirst / HoldL11 (lazy: the lab tree only on the box)
    mk = {"DoorFirst": make_door_first, "HoldL11": make_hold_l11}.get(name)
    if mk is not None:
        cls = mk()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
