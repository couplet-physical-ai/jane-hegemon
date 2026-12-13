"""In-hand reorienting, lineage 11 (D99 family 7, era2-l11h-f7): two decisions beyond the carton turn.

Lineage 10's seed library restores every family-7 challenge it met in lineage 10 (end for end via a rest, the relay)
and not the carton turn of the lay-the-carton-down-label-up tasks (kit:turn_round). These routines add two more
decisions of the same honest kind (inhand2's rule, verbatim: a check made before any motion from what the pole camera
sees, one fixed sentence with no numbers and none of the fast layer's failure keywords, never latched, restored by
REGRASP only) whose recovery turns the item about another axis than the carton turn's vertical one:

- `make_lay_flat_turn()` -> LayFlatTurn: inhand.TurnYaw (pick the box lying flat, turn it about the vertical in the
  hand, set it flat in its place with its marked end the given way) whose box may be found standing upright on one of
  its ends (someone stood it up). The turn needs it lying flat, so the mainline stops (`kit:lay_flat`, routine_cfg
  `lay_flat` {say}); the recovery tips it over onto one of its two big faces where it stands (FlipOver's tip pivot:
  grasped top-down across its width at its top, turned about its bottom edge past balance, let go: gravity lays it
  flat), toward whichever side keeps it on the deck's pick region and off the place; then the turn as usual. The box
  carries its print on both big faces and its marked end as a sleeve, so either face up is right (gt face_up `either`).
- `make_turn_over()` -> TurnOver: inhand2.FlipOverL10 (lay a printed carton label up in its tray) whose carton may be
  found lying flat with its label face DOWN. A plain pick and place would set it in the tray label down, so the
  mainline stops (`kit:turn_over`, routine_cfg `turn_over` {say}); the recovery turns it over end over end where it
  lies: FlipOver's two pivots (stand it up on one end by the kit's pivot about the other end's bottom edge, then tip it
  on over the same way: it lands label up, L + h further along), then the usual pick and place. Its standing-tip
  direction is known from the first pivot's geometry (the label faces the raised end's way), so no luminance split is
  read in this branch.

Both recoveries are real contact (pivots against the support, gravity finishes each turn; nothing attached or moved by
script). No limits anywhere.
"""
from __future__ import annotations

from .inhand2 import _withheld

LAY_FLAT_SAY = "the box stands upright on one of its ends instead of lying flat on the deck"
TURN_OVER_SAY = "the carton lies with its printed label face down on the deck"

_FLIP_PARTS = ("fl_cfg", "_dims", "standing", "pivot_plan", "tip_plan", "lie_ok", "do_pivot")


def make_lay_flat_turn():
    import numpy as np   # noqa: PLC0415 - box side
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    from .inhand import make_flip_over, make_turn_yaw   # noqa: PLC0415

    TY = make_turn_yaw()
    FO = make_flip_over()

    class LayFlatTurn(TY):
        """TurnYaw; found standing on an end, it is tipped over flat first (withheld: kit:lay_flat, REGRASP only)."""

        def lf_cfg(self) -> dict:
            lf = self.rc.get("lay_flat")
            return dict(lf) if isinstance(lf, dict) else {}

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return ids + (["kit:lay_flat"] if self.lf_cfg() else [])

        def tip_choice(self, st):
            """The tip direction: along the standing footprint's thinner axis (the box falls onto a big face), either
            way, the first whose pivot plans and whose landing stays on the pick region and off the place.
            -> (plan, u, lying centre xy) or (None, None, None)."""
            zsup = float(st.extra.get("support_z", st.center[2] - st.height))
            a = st.yaw if st.major >= st.minor else st.yaw + np.pi / 2   # the wider footprint axis (the width w)
            n = np.array([-np.sin(a), np.cos(a), 0.0])                   # the thinner one (the thickness h)
            sxy = np.asarray(st.center[:2], float)
            tried = []
            self.pivot_why = []
            L, w, h = self._dims()
            pc = np.asarray(self.region("pick")["c"], float)
            land = lambda v: sxy - v[:2] * (h / 2 + L / 2)   # noqa: E731 - where it lies after the tip
            for u in sorted((n, -n), key=lambda v: float(np.linalg.norm(land(v) - pc))):   # nearer the pick centre first
                p, lxy = self.tip_plan(sxy, zsup, u)
                if p is None:
                    tried.append("tip")
                    continue
                if not self.lie_ok(lxy, u):
                    tried.append("landing")
                    continue
                return p, u, lxy
            self.note("lay_flat_unreachable", tried=tried, why=list(self.pivot_why))
            return None, None, None

        def lay_flat(self, st, cs) -> StepResult:
            p, u, lxy = self.tip_choice(st)
            self.note("lay_flat_plan", item=st.as_dict(), plan=None if p is None else {
                "side": p["side"], "u": [round(float(v), 3) for v in u], "lie_xy": [round(float(v), 4) for v in lxy]})
            if p is None:
                return StepResult(False, "the standing box cannot be tipped over flat from where it stands")
            self.caption("grasp it at the top and tip it over flat", cam=f"wrist_{p['side'][0]}")
            return self.do_pivot(p, cs, st.center, "tip over")

        def run_step(self, action) -> dict:
            if self.lf_cfg():
                cs, it = self.look("pick")
                st = self.standing(cs) if it is None else None
                if st is not None:   # standing on an end: no turn from there (withheld; never latched: a re-run and
                    # a look again reach this same check on the same unmoved scene and stop the same way)
                    why = str(self.lf_cfg().get("say") or LAY_FLAT_SAY)
                    self.note("lay_flat_check", item=st.as_dict())
                    if not _withheld(self, "lay_flat", why, ("REGRASP",)):
                        return {"success": False, "reason": why, "attempts": 1, "withheld_fired": list(self.withheld_fired)}
                    r = self.lay_flat(st, cs)
                    self.note("lay_flat", ok=r.ok, reason=r.reason)
                    self.held = None
                    if not r.ok:
                        return {"success": False, "reason": r.reason, "attempts": 1}
            return super().run_step(action)

    for k in _FLIP_PARTS:   # FlipOver's pivot geometry, as plain functions (no zero-argument super() in any of them)
        setattr(LayFlatTurn, k, FO.__dict__[k])
    return LayFlatTurn


def make_turn_over():
    import numpy as np   # noqa: PLC0415 - box side
    from lab_autonomy.executor import StepResult   # noqa: PLC0415

    from .inhand2 import make_flip_over_l10   # noqa: PLC0415

    Base = make_flip_over_l10()

    class TurnOver(Base):
        """FlipOverL10; found lying label face down, it is turned over end over end first (withheld: kit:turn_over)."""

        def to_cfg(self) -> dict:
            to = self.rc.get("turn_over")
            return dict(to) if isinstance(to, dict) else {}

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return ids + (["kit:turn_over"] if self.to_cfg() else [])

        def turn_over(self, it, cs) -> StepResult:
            plan = self.flip_plan(it)
            self.note("turn_over_plan", item=it.as_dict(), plan=None if plan is None else {
                "u": [round(float(v), 3) for v in plan["u"]], "stand_arm": plan["p1"]["side"], "tip_arm": plan["p2"]["side"],
                "stand_xy": [round(float(v), 4) for v in plan["stand_xy"]], "lie_xy": [round(float(v), 4) for v in plan["lie_xy"]]})
            if plan is None:
                return StepResult(False, "the carton cannot be turned over end over end where it lies")
            self.caption("stand the carton up on one end", cam=f"wrist_{plan['p1']['side'][0]}")
            r = self.do_pivot(plan["p1"], cs, it.center, "stand up")
            if not r.ok:
                return r
            # the raised end's way is where the label faces once it stands (the face that lay down turns toward +u)
            return self.tip_from_standing(np.asarray(plan["u"], float), plan["stand_xy"], plan["zsup"])

        def run_step(self, action) -> dict:
            if self.to_cfg() and not getattr(self, "_flip_done", False):
                cs, it = self.look("pick")
                if it is not None and self.face_state(it) == "plain":   # label face down (never latched)
                    why = str(self.to_cfg().get("say") or TURN_OVER_SAY)
                    if not _withheld(self, "turn_over", why, ("REGRASP",)):
                        return {"success": False, "reason": why, "attempts": 1, "withheld_fired": list(self.withheld_fired)}
                    self._flipping = True
                    try:
                        r = self.turn_over(it, cs)
                    finally:
                        self._flipping = False
                    self.note("turn_over", ok=r.ok, reason=r.reason)
                    self.held = None
                    if not r.ok:
                        self.note("flip_failed", reason=r.reason, attempt=1)
            return super().run_step(action)

    return TurnOver


def __getattr__(name):   # tasks.kit.inhand3:LayFlatTurn / TurnOver (lazy: the lab tree only on the box)
    mk = {"LayFlatTurn": make_lay_flat_turn, "TurnOver": make_turn_over}.get(name)
    if mk is not None:
        cls = mk()
        globals()[name] = cls
        return cls
    raise AttributeError(name)
