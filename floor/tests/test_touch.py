"""floor/touch.py (Era 2 wrist reading + force moves for the library) and stage/touchspec.py (the `era` exam key).

    python -m unittest floor.tests.test_touch -v          (stdlib; the lab's force_moves is faked)
"""
from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path

from floor import touch as T
from stage import touchspec as TS

REPO = Path(__file__).resolve().parents[2]


class _Rd:
    def __init__(self, f):
        self.force = list(f)
        self.torque = Vec([0.0, 0.1, 0.0])
        self.force_std = [0.01, 0.01, 0.01]


class Vec(list):
    def __sub__(self, o):
        return Vec([a - b for a, b in zip(self, o)])

    def __rmul__(self, k):
        return Vec([k * a for a in self])

    def __mul__(self, k):
        return Vec([k * a for a in self])


class _Sensor:
    def __init__(self, fail=False):
        self.fail, self.bias, self.bias_torque, self.reads = fail, {}, {}, 0

    def read(self, side):
        if self.fail:
            raise RuntimeError("[unknown_op] unknown op 'wrist.read'")
        self.reads += 1
        return _Rd([0.0, 0.0, -9.0])

    def tare(self, ex, side, frames=6):
        self.bias[side] = Vec([0.0, 0.0, -9.0])
        self.bias_torque[side] = Vec([0.0, 0.0, 0.0])
        return self.bias[side]

    def contact_of(self, side, rd):
        return Vec([a - b for a, b in zip(rd.force, self.bias.get(side, [0, 0, 0]))])


class _Res:
    def __init__(self, ok=True, reason="", info=None):
        self.ok, self.reason, self.t_start, self.t_end = ok, reason, 1.0, 2.5
        self.info = info or {}


def _fake_fm(fail=False):
    fm = types.ModuleType("lab_autonomy.force_moves")
    calls = []
    sensor = _Sensor(fail)
    fm.sensor_for = lambda ex: sensor
    fm.guarded_move = lambda ex, arm, d, **kw: (calls.append(("guarded", arm, d, kw)) or
                                                 _Res(True, "", {"contact": True, "force": 3.2, "trace": [[0, 0, 0]]}))
    fm.force_hold_move = lambda ex, arm, n, s, **kw: (calls.append(("hold", arm, n, s, kw)) or
                                                       _Res(True, "", {"force_mean": 5.01, "trace": [[0, 1, 2, 3, 5.0]],
                                                                       "approach": {"x": 1}}))
    fm.spiral_search = lambda ex, arm, a, **kw: (calls.append(("spiral", arm, a, kw)) or
                                                  _Res(False, "spiral ended without the part sinking", {"found": False}))
    return fm, calls, sensor


class TouchTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: sys.modules.get(k) for k in ("lab_autonomy", "lab_autonomy.force_moves")}

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def _install(self, fail=False):
        fm, calls, sensor = _fake_fm(fail)
        pkg = types.ModuleType("lab_autonomy")
        pkg.force_moves = fm
        sys.modules["lab_autonomy"] = pkg
        sys.modules["lab_autonomy.force_moves"] = fm
        return calls, sensor

    def _ctx(self):
        class Sup:
            def _sensors(self):
                return {"left_gripper_opening_mm": 40.0}

        sup = Sup()
        return types.SimpleNamespace(hooks=[sup]), sup

    def test_hook_wires_sensors_and_moves(self):
        calls, sensor = self._install()
        ctx, sup = self._ctx()
        h = T.make_hook({})
        ctx.hooks.append(h)
        h.on_start(ctx, None, None)
        h.before_policy(ctx, object(), None)
        self.assertIs(sup.touch, h.touch)
        s = sup._sensors()
        self.assertEqual(s["left_gripper_opening_mm"], 40.0)
        self.assertEqual(s["left_wrist_force_n"], [0.0, 0.0, 0.0])
        self.assertIn("right_wrist_torque_nm", s)
        r = sup.touch.move_until_contact("l", [0, 0, -1], force_n=3)
        self.assertTrue(r["ok"])
        self.assertNotIn("trace", r)
        self.assertEqual(calls[0][:3], ("guarded", "left", [0, 0, -1]))
        r = sup.touch.press_and_slide("right", [0, 0, 1], [0.05, 0, 0], force_n=5, with_trace=True)
        self.assertEqual(r["trace"], [[0, 1, 2, 3, 5.0]])
        self.assertNotIn("approach", r)
        r = sup.touch.call({"op": "spiral_search", "arm": "left", "axis": [0, 0, -1], "force_n": 4})
        self.assertEqual(r["kind"], "spiral_search")
        self.assertFalse(r["ok"])
        self.assertEqual(sup.touch.call({"op": "teleport"})["kind"], "error")
        res = h.after_policy(ctx, None, None)
        self.assertTrue(res["ready"] and res["wired"])
        self.assertEqual(res["calls"]["move_until_contact"], 1)
        json.dumps(res)

    def test_fails_open_without_the_reading(self):
        self._install(fail=True)
        ctx, sup = self._ctx()
        h = T.make_hook({})
        ctx.hooks.append(h)
        h.before_policy(ctx, object(), None)
        self.assertEqual(sup._sensors(), {"left_gripper_opening_mm": 40.0})   # untouched
        self.assertEqual(sup.touch.move_until_contact("left", [0, 0, -1]), {"ok": False, "reason": "no wrist reading"})
        self.assertFalse(h.after_policy(ctx, None, None)["ready"])

    def test_bad_arm_is_an_answer_not_a_raise(self):
        self._install()
        t = T.Touch(object())
        self.assertFalse(t.wrist_force("middle")["ok"])


class TouchSpecTest(unittest.TestCase):
    def test_no_key_same_list(self):
        specs = [{"hooks": ["floor.liberrors:make_hook"], "floor": {}}]
        self.assertIs(TS.apply({}, specs), specs)
        self.assertIs(TS.apply({"era": 1}, specs), specs)

    def test_era2_appends_once(self):
        specs = [{"hooks": ["floor.vlm:make_hook"], "floor": {}}, {"hooks": []}]
        out = TS.apply({"era": 2}, specs)
        self.assertEqual(out[0]["hooks"], ["floor.vlm:make_hook", TS.TOUCH_HOOK])
        self.assertEqual(out[1], {"hooks": []})
        self.assertEqual(TS.apply({"era": 2}, out)[0]["hooks"], out[0]["hooks"])

    def test_touch_record_key(self):
        """Lineage 12+: `touch_record: true` puts touch.record on every floor cell (next to a hard cell's faults);
        absent, false or not exactly true: the specs are as before."""
        specs = [{"hooks": [], "floor": {"profile": "reg"}}, {"hooks": []}]
        base = TS.apply({"era": 2}, json.loads(json.dumps(specs)))
        for bad in (False, "true", 1):
            self.assertEqual(TS.apply({"era": 2, "touch_record": bad}, json.loads(json.dumps(specs))), base)
        out = TS.apply({"era": 2, "touch_record": True}, json.loads(json.dumps(specs)))
        self.assertEqual(out[0]["touch"], {"record": True})
        self.assertEqual(out[1], {"hooks": []})
        self.assertIs(TS.apply({"touch_record": True}, specs), specs)   # Era 1: untouched
        exam = {"era": 2, "touch_record": True, "sense_touch": {"hard": {"noise_n": 0.2}}}
        hard = TS.apply(exam, [{"hooks": [], "floor": {"profile": "hard"}}])[0]["touch"]
        self.assertTrue(hard["record"])
        self.assertEqual(hard["faults"]["noise_n"], 0.2)

    def test_round_exam_hooks_lineage8_untouched(self):
        from stage import round as R
        exam = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())
        self.assertNotIn("era", exam)
        specs = [{"task": "P4a", "hooks": ["floor.hook:make_hook"], "floor": {"scenario": "x"}}]
        out = R.exam_hooks(exam, json.loads(json.dumps(specs)))
        self.assertNotIn(TS.TOUCH_HOOK, out[0]["hooks"])
        out2 = R.exam_hooks({**exam, "era": 2}, json.loads(json.dumps(specs)))
        self.assertEqual(out2[0]["hooks"][-1], TS.TOUCH_HOOK)


class VeilTest(unittest.TestCase):
    def test_names_and_doc_pass_the_veil(self):
        from veil import core
        names = " ".join(T.OPS) + " " + " ".join(f"{a}_wrist_force_n {a}_wrist_torque_nm {a}_last_touch {a}_peak"
                                                 for a in T.ARMS) + " " + " ".join(T.MOVES.values()) + " push touch wrist"
        self.assertEqual(core.lint(names), [])
        doc = (REPO / "docs" / "concepts" / "touch.md").read_text()
        api = doc.split("<!-- jane -->")[1].split("<!-- /jane -->")[0]
        self.assertEqual(core.lint(api), [])


if __name__ == "__main__":
    unittest.main()
