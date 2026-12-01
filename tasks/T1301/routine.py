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
    pass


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
