"""The prop watch of a non-kit floor cell (exam blowup_check -> stage/round.py exam_hooks -> "tasks.kit.propwatch:make_hook";
jh-l12-propwatch): the lab's own tasks (P4a, a lab-stage phase) have a lab GT monitor that writes only `p` / `st`; the hook
adds the kit watch's `w` (stage frame) and `wv` (PhysX speed) for every prop the world lists, after the lab's own entry,
read-only. A kit cell (its own watch) and an entry that already has `w` are untouched."""
from __future__ import annotations

import math
import types
import unittest

try:
    import numpy as np   # noqa: F401
    HAVE_NP = True
except ImportError:      # pragma: no cover
    HAVE_NP = False


def _bench(poses: dict, vel: dict | None = None):
    props = [types.SimpleNamespace(name=n, pose=types.SimpleNamespace(position=p), linear_velocity=(vel or {}).get(n, [0, 0, 0]))
             for n, p in poses.items()]
    return types.SimpleNamespace(world=types.SimpleNamespace(list=lambda: props))


class Ctx:
    """learning/eval/episode.py Ctx's shape: sample_gt(t) appends the lab's own 10 Hz entry to self.trace."""

    def __init__(self, gt=None):
        self.trace: list = []
        self.gt = gt

    def sample_gt(self, t):
        self.trace.append({"t": round(t, 3), "p": [0.45, 0.15, 0.04], "st": {"sample_dish": [0.44, 0.13, 0.02]}})


def _gt():
    import numpy as np
    S_W = np.eye(4)
    S_W[2, 3] = 0.842                 # robot (bench) frame -> stage frame: the cell's lift height
    return types.SimpleNamespace(S_W=S_W)


@unittest.skipUnless(HAVE_NP, "numpy")
class PropWatch(unittest.TestCase):
    def test_every_prop_in_the_stage_frame_after_the_labs_own_entry(self):
        from tasks.kit import propwatch as PW
        ctx = Ctx(_gt())
        h = PW.make_hook({"task": "P4a", "hooks": [PW.__name__ + ":make_hook"]})
        bench = _bench({"densetone": [0.45, 0.15, 0.04], "sample_dish": [0.44, 0.13, float("nan")]},
                       {"densetone": [3.0, 4.0, 0.0]})
        h.on_start(ctx, bench, types.SimpleNamespace())
        ctx.sample_gt(1.0)
        e = ctx.trace[-1]
        self.assertEqual(e["p"], [0.45, 0.15, 0.04])                       # the lab's own keys unchanged
        self.assertEqual(e["w"]["densetone"], [0.45, 0.15, 0.882])
        self.assertEqual(e["wv"], {"densetone": 5.0, "sample_dish": 0.0})
        self.assertTrue(math.isnan(e["w"]["sample_dish"][2]))              # non-finite kept as it is (the check reads it)
        self.assertEqual(h.samples, 1)

    def test_same_format_as_the_kit_watch(self):
        from tasks.kit import propwatch as PW
        from tasks.kit.register import _watch

        class Mon:
            S_W = _gt().S_W

            def sample(self, t, station_objects=()):
                return {"t": round(t, 3)}
        poses, vel = {"cap": [0.4, 0.1, -0.02123456], "jar": [0.5, 0.0, 0.1]}, {"cap": [0.3, 0.4, 0.0]}
        kit = _watch(Mon(), _bench(poses, vel), types.SimpleNamespace(_kit_watch=["cap", "jar"])).sample(1.0)
        ctx = Ctx(_gt())
        PW.make_hook({}).on_start(ctx, _bench(poses, vel), types.SimpleNamespace())
        ctx.sample_gt(1.0)
        self.assertEqual((ctx.trace[-1]["w"], ctx.trace[-1]["wv"]), (kit["w"], kit["wv"]))

    def test_a_failed_read_is_missing(self):
        from tasks.kit import propwatch as PW
        ok = {"v": True}

        def lst():
            if ok["v"]:
                return [types.SimpleNamespace(name="cap", pose=types.SimpleNamespace(position=[0, 0, 0]),
                                              linear_velocity=[0, 0, 0])]
            raise RuntimeError("server gone")
        ctx = Ctx(_gt())
        PW.make_hook({}).on_start(ctx, types.SimpleNamespace(world=types.SimpleNamespace(list=lst)), None)
        ctx.sample_gt(1.0)
        ok["v"] = False
        ctx.sample_gt(1.1)
        self.assertEqual((ctx.trace[-1]["w"], ctx.trace[-1]["wv"]), ({"cap": None}, {"cap": None}))

    def test_kit_cells_and_watched_entries_are_untouched(self):
        from tasks.kit import propwatch as PW
        ctx = Ctx(_gt())
        orig = ctx.sample_gt
        PW.make_hook({}).on_start(ctx, _bench({"cap": [0, 0, 0]}), types.SimpleNamespace(_kit_watch=["cap"]))
        self.assertEqual(ctx.sample_gt, orig)                               # a kit cell: its own watch
        ctx2 = Ctx(_gt())
        ctx2.sample_gt = lambda t: ctx2.trace.append({"t": t, "w": {"x": [1, 2, 3]}, "wv": {"x": 0.5}})
        PW.make_hook({}).on_start(ctx2, _bench({"cap": [0, 0, 0]}), types.SimpleNamespace())
        ctx2.sample_gt(1.0)
        self.assertEqual(ctx2.trace[-1]["w"], {"x": [1, 2, 3]})             # already watched: left as it is
        ctx3 = types.SimpleNamespace()                                      # no sampler (another runner): untouched
        PW.make_hook({}).on_start(ctx3, _bench({}), types.SimpleNamespace())
        self.assertFalse(hasattr(ctx3, "sample_gt"))
        ctx4 = Ctx(_gt())
        h = PW.make_hook({})
        h.on_start(ctx4, _bench({"cap": [0, 0, 0]}), types.SimpleNamespace())
        wrapped = ctx4.sample_gt
        h.on_start(ctx4, _bench({"cap": [0, 0, 0]}), types.SimpleNamespace())   # twice: wrapped once
        self.assertIs(ctx4.sample_gt, wrapped)

    def test_the_module_imports_with_the_stdlib_only(self):
        import ast
        from pathlib import Path
        src = Path(__file__).resolve().parents[1] / "propwatch.py"
        top = [n for n in ast.parse(src.read_text()).body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual([getattr(n, "module", None) or n.names[0].name for n in top], ["__future__"])


if __name__ == "__main__":
    unittest.main()
