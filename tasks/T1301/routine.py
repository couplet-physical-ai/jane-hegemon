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
        return super().run(ex)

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
        a = math.radians(float(c.as_dict()["yaw_deg"]))
        want = math.radians(float(h.get("axis_deg", 90.0)))
        if math.cos(a - want) < 0:
            a += math.pi
        u = np.array([math.cos(a), math.sin(a)])        # the long axis, toward the marked end
        v = np.array([-u[1], u[0]])
        cw = np.asarray(c.center[:2], float) + u * float(h["along"]) + v * float(h.get("across", 0.0))
        fit = dict(self.rc["fit"])
        m0 = list(fit["mouth"])
        w0 = self.to_world(m0)
        new = [m0[0] + float(cw[0] - w0[0]), m0[1] + float(cw[1] - w0[1]), m0[2]]
        if math.hypot(new[0] - m0[0], new[1] - m0[1]) > float(h.get("max_shift_m", 0.012)):
            self.note("host_mouth", ok=False, why="blob too far from the taught mouth", mouth=new)
            return
        fit["mouth"] = [round(v_, 5) for v_ in new]
        self.rc = {**self.rc, "fit": fit}
        self.note("host_mouth", ok=True, taught=m0, mouth=fit["mouth"], blob=c.as_dict())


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
