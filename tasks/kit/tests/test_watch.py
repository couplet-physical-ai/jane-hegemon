"""The kit's per-prop watch (lineage 12+, exam blowup_check -> params.kit.watch; tasks/kit/register.py _watch): the GT
monitor's 10 Hz trace entry also carries every layout prop's stage-frame position as `w`, which stage/blowupcheck.py
reads for speed, off-table and non-finite. Without the key the monitor is untouched."""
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


class Mon:
    def __init__(self):
        import numpy as np
        self.S_W = np.eye(4)
        self.S_W[2, 3] = 0.842        # bench frame -> stage frame: the cell's lift height

    def sample(self, t, station_objects=()):
        return {"t": round(t, 3)}


@unittest.skipUnless(HAVE_NP, "numpy")
class Watch(unittest.TestCase):
    def test_records_every_prop_in_the_stage_frame(self):
        from tasks.kit.register import _watch
        st = types.SimpleNamespace(_kit_watch=["cap", "gone", "jar"])
        m = _watch(Mon(), _bench({"cap": [0.4, 0.1, -0.02], "jar": [0.5, 0.0, float("nan")]},
                                 {"cap": [3.0, 4.0, 0.0]}), st)
        e = m.sample(1.0)
        self.assertEqual(e["t"], 1.0)
        self.assertEqual(e["w"]["cap"], [0.4, 0.1, 0.822])
        self.assertEqual(e["wv"]["cap"], 5.0)            # the PhysX linear speed, m/s (a flung body)
        self.assertEqual(e["wv"]["jar"], 0.0)
        self.assertIsNone(e["w"]["gone"])                 # a prop the server cannot place: missing, never invented
        self.assertIsNone(e["wv"]["gone"])
        self.assertTrue(math.isnan(e["w"]["jar"][2]))     # a non-finite pose is kept as it is (the check reads it)

    def test_a_failed_read_is_missing(self):
        from tasks.kit.register import _watch

        def boom():
            raise RuntimeError("server gone")
        b = types.SimpleNamespace(world=types.SimpleNamespace(list=boom))
        e = _watch(Mon(), b, types.SimpleNamespace(_kit_watch=["cap"])).sample(2.0)
        self.assertEqual((e["w"], e["wv"]), ({"cap": None}, {"cap": None}))

    def test_without_the_key_the_monitor_is_untouched(self):
        from tasks.kit.register import _watch
        mon = Mon()
        orig = mon.sample
        self.assertIs(_watch(mon, _bench({}), types.SimpleNamespace()), mon)
        self.assertEqual(mon.sample, orig)
        self.assertIsNone(_watch(None, _bench({}), types.SimpleNamespace(_kit_watch=["x"])))
        self.assertIs(_watch(mon, _bench({}), None), mon)


if __name__ == "__main__":
    unittest.main()
