"""floor/view.py (D108 rule 3): the narrow view of the cell the library is given. Stdlib only: the lab's crystal is
faked here; floor.tests.test_view_lab runs the same channels against the real lab (crystal + supervisor) in the lab
venv.

    python -m unittest floor.tests.test_view -v
"""
from __future__ import annotations

import json
import sys
import types
import unittest

from floor import view as V


class Sup:
    """The supervisor fields a library could reach (as learning.novel.crystal's CrystalSupervisor has them)."""

    def __init__(self, task="T533", view="narrow"):
        self.task = task
        self.ccfg = {"library": "x.r2", "l2": "off", **({"view": view} if view else {})}
        self.cfg = {"retry_tasks": ["P4a", task]}
        self.spec = {"task": task, "floor": {"work_order": "WO"}}
        self.stask = types.SimpleNamespace(name="routine")
        self.bench = "bench"
        self.wide = None
        self.out = "/tmp/out"


class Kind(unittest.TestCase):
    def test_tokens(self):
        self.assertEqual(V.kind_of("P4a"), "P4a")
        self.assertEqual(V.kind_of("P4c"), "P4c")
        for t in ("T000", "T001", "T002", "", None, "Z000"):
            self.assertEqual(V.kind_of(t), "kit", t)

    def test_narrow(self):
        self.assertTrue(V.narrow({"crystal": {"view": "narrow"}}))
        self.assertTrue(V.narrow({"view": "narrow", "l2": "on"}))
        self.assertFalse(V.narrow({"crystal": {"l2": "on"}}))
        self.assertFalse(V.narrow(None))


class CellViewChannels(unittest.TestCase):
    """One test per closed channel: the view answers only its own attributes."""

    def setUp(self):
        self.sup = Sup()
        self.v = V.cell_view(self.sup)

    def test_task_is_the_kind_not_the_id(self):
        self.assertEqual(self.v.task, "kit")
        self.assertEqual(V.cell_view(Sup("P4a")).task, "P4a")
        self.assertNotIn("T533", repr(self.v))

    def test_supervisor_settings_closed(self):
        for name in ("cfg", "spec", "out", "ctx", "ex", "lib", "calls", "attempts", "jev", "ft_tid", "work_order",
                     "__dict__", "_sup", "sup"):
            with self.assertRaises(AttributeError) as cm:
                getattr(self.v, name)
            self.assertNotIn("T533", str(cm.exception))
            self.assertFalse(hasattr(self.v, name))

    def test_no_attribute_holds_the_supervisor(self):
        # the view has no instance dict and no slot: the supervisor is only in closures (introspection = libscan's)
        self.assertFalse(hasattr(self.v, "__dict__"))
        for name in dir(self.v):
            if name.startswith("__"):
                continue
            try:
                val = getattr(self.v, name)
            except AttributeError:
                continue
            self.assertIsNot(val, self.sup, name)
            self.assertNotEqual(val, self.sup.cfg, name)

    def test_view_attributes_pass_through(self):
        self.assertIs(self.v.stask, self.sup.stask)
        self.assertEqual(self.v.bench, "bench")
        self.assertEqual(self.v.ccfg, {"library": "x.r2", "l2": "off"})   # without `view`
        self.v.ccfg["l2"] = "on"
        self.assertEqual(self.sup.ccfg["l2"], "off")                       # a copy
        self.assertFalse(hasattr(self.v, "touch"))                          # the supervisor has none yet
        self.sup.touch = "touch"                                            # floor.touch sets it at before_policy
        self.assertEqual(self.v.touch, "touch")

    def test_wide_reads_and_writes_through(self):
        self.v.wide = ("pick", "place")
        self.assertEqual(self.sup.wide, ("pick", "place"))
        self.assertEqual(self.v.wide, ("pick", "place"))
        with self.assertRaises(AttributeError):
            self.v.task = "T999"
        with self.assertRaises(AttributeError):
            self.v.cfg = {}
        self.assertEqual(self.sup.task, "T533")


class Lib:
    """A library that records what it was handed."""

    def __init__(self):
        self.seen = []
        self.version = "r9"

    def decide(self, task, verdict, att, hist, sensors, frames, stage):
        self.seen.append(("decide", task))
        return {"action": "RETRY_STAGE", "confident": True, "reflex": "x",
                "run": lambda sup, ex=None: self.seen.append(("run", sup, ex)) or "ran",
                "pre": lambda sup, ex=None: self.seen.append(("pre", sup, ex))}

    def default_decide(self, task, verdict, att):
        self.seen.append(("default_decide", task))
        return {"action": "GIVE_UP", "reflex": "default:give_up"}

    def accept(self, wid, reason, sensors, frames, stage):
        return {"go_on": True, "p": 0.9, "confident": True, "rule": "r",
                "run": lambda sup, ex=None: self.seen.append(("accept_run", sup, ex)) or True}

    def monitor(self, frames, sensors, stage):
        return None


class LibViewChannels(unittest.TestCase):
    def setUp(self):
        self.sup = Sup()
        self.v = V.cell_view(self.sup)
        self.lib = Lib()
        self.lv = V.LibView(self.lib, self.v, self.v.task)

    def test_decide_gets_the_kind(self):
        r = self.lv.decide("T533", {}, {}, [], {}, {}, "stage")
        self.assertEqual(self.lib.seen[0], ("decide", "kit"))
        self.assertEqual(r["action"], "RETRY_STAGE")
        self.lv.default_decide("T533", {}, {})
        self.assertEqual(self.lib.seen[-1], ("default_decide", "kit"))

    def test_recovery_code_gets_the_view_not_the_supervisor(self):
        r = self.lv.decide("T533", {}, {}, [], {}, {}, "stage")
        self.assertEqual(r["run"](self.sup, "ex"), "ran")
        r["pre"](self.sup, "ex")
        a = self.lv.accept("door_topup", "why", {}, {}, "s")
        self.assertTrue(a["run"](self.sup, "ex"))
        handed = [x[1] for x in self.lib.seen if x[0] in ("run", "pre", "accept_run")]
        self.assertEqual(len(handed), 3)
        self.assertTrue(all(h is self.v for h in handed))
        self.assertTrue(all(x[2] == "ex" for x in self.lib.seen if x[0] in ("run", "pre", "accept_run")))

    def test_everything_else_passes_through(self):
        self.assertEqual(self.lv.version, "r9")
        self.assertIsNone(self.lv.monitor({}, {}, "s"))
        self.assertEqual(self.lv.monitor, self.lv.monitor)   # floor.escalation's fn == getattr(self.lib, kind)
        self.assertEqual(self.lv.decide, self.lv.decide)
        self.assertFalse(hasattr(self.lv, "take_errors"))


class Install(unittest.TestCase):
    """install() wraps a crystal module's load_library; a supervisor without view = narrow loads exactly as before."""

    def setUp(self):
        self.saved = {k: sys.modules.get(k) for k in ("learning", "learning.novel", "learning.novel.crystal")}
        self.made = []
        crystal = types.ModuleType("learning.novel.crystal")

        def load_library(name, sup):
            self.made.append(sup)
            return Lib()

        crystal.load_library = load_library
        pkg, novel = types.ModuleType("learning"), types.ModuleType("learning.novel")
        pkg.novel, novel.crystal = novel, crystal
        sys.modules.update({"learning": pkg, "learning.novel": novel, "learning.novel.crystal": crystal})
        self.crystal = crystal
        V._STATE.update(installed=False, libraries=0)

    def tearDown(self):
        for k, m in self.saved.items():
            if m is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = m
        V._STATE.update(installed=False, libraries=0)

    def test_hook_off_without_the_key(self):
        h = V.make_hook({"task": "T533", "crystal": {"library": "x"}})
        self.assertFalse(getattr(self.crystal.load_library, "_view", False))
        self.assertEqual(h.after_policy(None, None, None), {"view": "wide"})

    def test_hook_on_wraps_load_library(self):
        h = V.make_hook({"task": "T533", "crystal": {"library": "x", "view": "narrow"}})
        self.assertTrue(self.crystal.load_library._view)
        lib = self.crystal.load_library("x", Sup())
        self.assertIsInstance(lib, V.LibView)
        self.assertEqual(self.made[-1].task, "kit")
        self.assertFalse(hasattr(self.made[-1], "cfg"))
        out = h.after_policy(None, None, None)
        self.assertEqual(out, {"view": "narrow", "kind": "kit", "libraries": 1})
        json.dumps(out)
        # a supervisor whose settings do not say narrow loads unwrapped (one process = one spec; belt and braces)
        plain = Sup(view=None)
        lib2 = self.crystal.load_library("x", plain)
        self.assertIs(self.made[-1], plain)
        self.assertNotIsInstance(lib2, V.LibView)
        V.make_hook({"task": "T533", "crystal": {"view": "narrow"}})   # idempotent
        self.assertTrue(self.crystal.load_library._view)


if __name__ == "__main__":
    unittest.main()
