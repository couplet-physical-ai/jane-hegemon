"""D59: Jane's shift logs show the hand skill as "hand" (the step that carried it, what it did), and a shift's
recording (vla_rec/, train cells, floor/vla.py) never enters her workspace. Shifts without the skill render as
before."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from veil.core import lint
from veil.logs import VeilWriter, WorkOrderMap, build_shiftlogs


class HandSkillLogs(unittest.TestCase):
    def build(self, skill: bool):
        from veil.tests import fixtures as F
        tmp = Path(tempfile.mkdtemp())
        clean_log = "".join(x + "\n" for x in F.LOG.splitlines() if "sim_t" not in x)
        with mock.patch.object(F, "LOG", clean_log):
            d = F.make_shift(tmp / "in", "P4a/nominal/reg", 940100, floor_wo="WO-7311")
        res = json.loads((d / "result.json").read_text())
        nxt = {"action": "RETRY_STAGE", "reflex": "default:give_up", "src": "l1"}
        a1 = {"n": 1, "t0": 1.0, "t1": 4.0, "success": False, "reason": "nothing between the fingers after the lift"}
        if skill:
            nxt.update(skill={"name": "hand", "goal": "regrasp"}, skill_by="give_up", given_up=True)
            a1["skill"] = {"skill": "hand", "goal": "regrasp", "chunks": 7, "ms_p50": 41.0, "ms_p95": 58.5, "s": 2.3,
                           "end": "done"}
        a1["jev_next"] = nxt
        res["hook_results"]["crystal"]["attempts"] = [a1, {"n": 2, "t0": 9.0, "t1": 20.0, "success": True, "reason": ""}]
        (d / "result.json").write_text(json.dumps(res))
        (d / "vla_rec").mkdir()
        (d / "vla_rec" / "episode.npz").write_bytes(b'{"scenario": "P4a/nominal/reg", "seed": 940100, "split": "train"}')
        w = VeilWriter(tmp / "ws")
        build_shiftlogs([tmp / "in"], w, WorkOrderMap(tmp / "wo.json"), day=dt.date(2026, 11, 17))
        self.assertEqual([(v.where, v.words) for v in w.violations], [])
        ws = tmp / "ws"
        order = json.loads(next(ws.rglob("order.json")).read_text())
        return ws, order

    def test_skill_shows_as_hand(self):
        ws, order = self.build(True)
        a = order["attempts"][0]
        self.assertEqual(a["next_step"]["skill"], {"name": "hand", "goal": "regrasp"})
        self.assertEqual(a["hand_skill"], {"goal": "regrasp", "chunks": 7, "s": 2.3, "ms_p50": 41.0, "ms_p95": 58.5,
                                           "end": "done"})
        self.assertEqual(lint(json.dumps(order)), [])

    def test_recording_never_enters_the_workspace(self):
        for skill in (True, False):
            ws, _ = self.build(skill)
            names = [p.name for p in ws.rglob("*")]
            self.assertFalse([n for n in names if "vla" in n or n.endswith(".npz")], names)
            for p in ws.rglob("*"):
                if p.is_file():
                    self.assertNotIn(b"940100", p.read_bytes(), p)

    def test_without_the_skill_as_before(self):
        ws, order = self.build(False)
        a = order["attempts"][0]
        self.assertNotIn("hand_skill", a)
        self.assertNotIn("skill", a["next_step"])


if __name__ == "__main__":
    unittest.main()
