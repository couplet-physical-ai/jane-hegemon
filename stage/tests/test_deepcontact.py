"""Deep-first-contact lane audit (exam key `deep_contact_audit: "v1"`, stage/deepcontact.py; R21, jh-l12-offsetfloor).

Report-only: the key turns the lab's audit on (lane.sh export), the box-side digest copies the audit's server-log
lines, every row carries `deep_contact_audit`, the job writes a per-shift summary; nothing changes a score, a validity
or a retry, and without the key every lane script, digest and row is exactly as before.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from stage import blowupcheck as BC
from stage import deepcontact as DCA
from stage import lanes as L
from stage import round as R

FIX = Path(__file__).resolve().parent / "fixtures_blowup"
SERVER = ["[Info] [omni.kit.app] startup", "openyam-bench server: ws://127.0.0.1:9020 ready",
          '2026-11-28 20:01:02 [INFO] lab_robots.deep_contact: DEEP_FIRST_CONTACT {"t":3.1,"step":1490,"a":"bottle/loop",'
          '"b":"bottle/ring","sep_mm":-2.71,"implied_mps":1.301}',
          '2026-11-28 20:01:03 [INFO] lab_robots.deep_contact: DEEP_CONTACT_AUDIT {"on":true,"v":1,"deep_mm":-0.5,'
          '"steps":1920,"first_contacts":40,"deep":1,"deepest_mm":-2.71,"deepest_pair":["bottle/loop","bottle/ring"],'
          '"implied_mps_max":1.301,"cost_ms_per_step":0.21}']
AUDIT = {"on": True, "v": 1, "deep_mm": -0.5, "steps": 4000, "first_contacts": 52, "deep": 3, "deepest_mm": -1.8,
         "deepest_pair": ["Setting/table", "Props/cap"], "implied_mps_max": 0.864, "cost_ms_per_step": 0.19,
         "events": [[1.0, 480, "Props/cap", "Setting/table", -0.6], [2.0, 960, "Props/cap", "Setting/table", -1.8],
                    [3.0, 1440, "Props/cap", "Props/jar", -0.7]],
         "by_pair": {"Props/cap|Props/jar": [1, -0.7], "Props/cap|Setting/table": [2, -1.8]}}


def _ep(d: Path, name="p4a_ok", server=SERVER, audit=None, dca=True) -> Path:
    rec = json.loads((FIX / f"{name}.json").read_text())
    tr, res = copy.deepcopy(rec["trace"]), copy.deepcopy(rec["result"])
    if audit is not None:
        res["deep_contact_audit"] = audit
    ep = d / name
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "trace.json").write_text(json.dumps(tr))
    (ep / "result.json").write_text(json.dumps(res))
    if server is not None:
        (ep / "server_9020.log").write_text("\n".join(server) + "\n")
    ns: dict = {}
    exec(BC.DIGEST_PY, ns)   # noqa: S102 - the probe's own box-side function, as the probe runs it
    ns["jh_digest"](str(ep), ver=BC.DIGEST_V3, **({"dca": True} if dca else {}))
    return ep


class Key(unittest.TestCase):
    def test_values(self):
        self.assertIsNone(DCA.key({}))
        self.assertIsNone(DCA.key(None))
        self.assertEqual(DCA.key({"deep_contact_audit": "v1"}), "v1")
        self.assertEqual(DCA.key({"deep_contact_audit": "v2"}), "v2")   # v1 + the L12 lane rule (stage/deepflag.py)
        for bad in ("v3", 1, True, "V1"):
            with self.assertRaises(ValueError):
                DCA.key({"deep_contact_audit": bad})

    def test_job_keys_through_the_round(self):
        self.assertEqual(DCA.job_keys({}), {})
        self.assertEqual(R.exam_job_keys({"deep_contact_audit": "v1"}).get("deep_contact_audit"), "v1")
        self.assertNotIn("deep_contact_audit", R.exam_job_keys({"blowup_check": "v2"}))


class LaneScript(unittest.TestCase):
    LANE = {"name": "jh-x", "run": "/home/ubuntu/jh/runs/x", "port": 8790, "episode_timeout": 3600, "l2_on": False,
            "lab_commit": "cb81121", "expected_per_h": 10.0,
            "specs": [{"task": "T994", "policy": "scripted", "seed": 1, "cell_key": "T994-nominal-reg-s1"}]}

    def test_the_episode_sandbox_passes_the_env(self):
        """floor/epsandbox.py runs the episode under bwrap --clearenv with the lane's env minus DROP_ENV: the audit's
        env must not be dropped, or the episode would never ask the server for its counts."""
        from floor import epsandbox as EPS

        self.assertNotIn(DCA.ENV, EPS.DROP_ENV)

    def test_export_only_with_the_key(self):
        base = L.launch_script(self.LANE)
        self.assertNotIn("LAB_DEEP_CONTACT_AUDIT", base)
        on = L.launch_script({**self.LANE, **DCA.lane_keys({"deep_contact_audit": "v1"})})
        self.assertIn("\nexport LAB_DEEP_CONTACT_AUDIT=1\n", on)
        self.assertEqual(on.replace("\nexport LAB_DEEP_CONTACT_AUDIT=1", ""), base)   # nothing else changes
        self.assertEqual(DCA.lane_keys({}), {})


class Digest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_dca_copies_the_audit_lines(self):
        ep = _ep(self.tmp / "a")
        f = json.loads((ep / BC.DIGEST).read_text())["files"][0]
        self.assertEqual(f["deep"]["summaries"], 1)
        self.assertEqual(f["deep"]["events"], 1)
        self.assertEqual(f["deep"]["last_summary"]["deep"], 1)
        self.assertEqual(f["deep"]["first"][0]["sep_mm"], -2.71)

    def test_without_dca_the_digest_is_unchanged(self):
        a = json.loads((_ep(self.tmp / "a", dca=False) / BC.DIGEST).read_text())
        self.assertNotIn("deep", a["files"][0])
        b = json.loads((_ep(self.tmp / "b", server=SERVER[:2], dca=False) / BC.DIGEST).read_text())
        c = json.loads((_ep(self.tmp / "c", server=SERVER[:2], dca=True) / BC.DIGEST).read_text())
        c["files"][0].pop("deep")
        self.assertEqual(b, c)   # the same log digests the same apart from the audit's own field

    def test_the_probe_passes_dca(self):
        self.assertIn('jh_digest(d, ver=ln["digest"] if type(ln.get("digest")) is int else 2, **({"dca": True} if ln.get("dca") else {}))', L.PROBE)


class Row(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_from_result_first(self):
        ep = _ep(self.tmp / "a", audit=AUDIT)
        r = DCA.row(ep, json.loads((ep / "result.json").read_text()))
        self.assertEqual((r["source"], r["deep"], r["first_contacts"], r["deepest_mm"]), ("result", 3, 52, -1.8))
        self.assertEqual(list(r["pairs"]), ["Props/cap|Setting/table", "Props/cap|Props/jar"])   # deepest first
        self.assertEqual(len(r["events"]), 3)

    def test_server_log_when_the_episode_did_not_ask(self):
        ep = _ep(self.tmp / "a")
        r = DCA.row(ep, json.loads((ep / "result.json").read_text()))
        self.assertEqual((r["source"], r["deep"], r["deepest_mm"]), ("server_log", 1, -2.71))
        self.assertEqual(r["events"][0][2:], ["bottle/loop", "bottle/ring", -2.71])

    def test_missing_is_stated(self):
        ep = _ep(self.tmp / "a", server=SERVER[:2])
        self.assertIn("missing", DCA.row(ep, {}))

    def test_report_only_in_the_lane_row(self):
        """build_row never reads the audit: the same result with or without it scores identically."""
        rec = json.loads((FIX / "p4a_ok.json").read_text())
        spec = {"seed": 1, "cell_key": "P4a-nominal-reg-s1", "jh": {"scenario": "P4a/nominal/reg"}}
        a = L.build_row(spec, rec["result"], {"attempts": 1}, "invalid", None)
        b = L.build_row(spec, {**rec["result"], "deep_contact_audit": {**AUDIT, "deep": 999}}, {"attempts": 1}, "invalid", None)
        self.assertEqual(a, b)

    def test_job_save_writes_the_shift_summary_only_with_the_key(self):
        for job, want in (({"deep_contact_audit": "v1"}, True), ({}, False)):
            with tempfile.TemporaryDirectory() as td:
                stub = type("J", (), {})()
                stub.sdir, stub.id, stub.seq, stub.cells, stub.job = Path(td) / "_lanes", "j", 1, {}, job
                stub.rows = {"T994-nominal-reg-s1": {"cell_key": "T994-nominal-reg-s1",
                                                     "deep_contact_audit": DCA.row(_ep(Path(td), audit=AUDIT), None)}}
                L.JobRun.save(stub)
                self.assertTrue((stub.sdir / "state.json").exists())
                p = stub.sdir / DCA.SUMMARY_FILE
                self.assertEqual(p.exists(), want)
                if want:
                    self.assertEqual(json.loads(p.read_text())["deep"], 3)


class LaterDeep(unittest.TestCase):
    """Audit v2 (Hegemon 20:0xZ): later crossings below -0.5 mm of a pair already in contact, by pair kind."""
    V2 = {**AUDIT, "v": 2, "later_deep": 4, "later_deepest_mm": -2.7, "later_deepest_pair": ["Props/a", "Props/b"],
          "by_kind": {"prop-prop": {"first": 3, "first_deep": 1, "first_deepest_mm": -0.7, "later_deep": 1,
                                    "later_deepest_mm": -2.7, "deep_steps": 2},
                      "robot-prop": {"first": 9, "first_deep": 0, "first_deepest_mm": 0.0, "later_deep": 3,
                                     "later_deepest_mm": -0.8, "deep_steps": 40}},
          "later_events": [[2.5, 1200, "Props/a", "Props/b", -2.7, -0.3]]}
    LINE = ('2026-11-28 20:01:02 [INFO] lab_robots.deep_contact: DEEP_LATER_CONTACT {"t":2.5,"step":1200,"a":"Props/a",'
            '"b":"Props/b","kind":"prop-prop","sep_mm":-2.7,"prev_sep_mm":-0.3}')

    def test_row_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            ep = _ep(Path(td), audit=self.V2)
            r = DCA.row(ep, None)
            self.assertEqual((r["later_deep"], r["later_deepest_mm"], r["later_deepest_pair"]), (4, -2.7, ["Props/a", "Props/b"]))
            self.assertEqual(r["by_kind"]["robot-prop"]["later_deep"], 3)
            self.assertEqual(r["later_events"][0][4:], [-2.7, -0.3])
            s = DCA.shift_summary([{"cell_key": "T994-nominal-reg-s1", DCA.KEY: r},
                                   {"cell_key": "T994-nominal-reg-s2", DCA.KEY: r}])
            self.assertEqual((s["later_deep"], s["episodes_with_later_deep"], s["later_deepest_mm"]), (8, 2, -2.7))
            self.assertEqual(s["by_kind"]["prop-prop"], {"first": 6, "first_deep": 2, "first_deepest_mm": -0.7,
                                                         "later_deep": 2, "later_deepest_mm": -2.7})
            self.assertEqual(s["by_task"]["T994"]["later_deepest_pair"], ["Props/a", "Props/b"])

    def test_digest_counts_later_lines(self):
        with tempfile.TemporaryDirectory() as td:
            ep = _ep(Path(td), server=SERVER + [self.LINE])
            f = json.loads((ep / BC.DIGEST).read_text())["files"][0]
            self.assertEqual((f["deep"]["events"], f["deep"]["later_events"]), (1, 1))
            r = DCA.row(ep, {})
            self.assertEqual(r["source"], "server_log")
            self.assertEqual(r["later_events"][0][2:], ["Props/a", "Props/b", -2.7, -0.3])


class Summary(unittest.TestCase):
    def test_per_shift_and_per_task(self):
        rows = [{"cell_key": "T994-nominal-reg-s1", "deep_contact_audit": {"v": 1, "deep": 2, "first_contacts": 30,
                                                                           "deepest_mm": -1.2, "deepest_pair": ["a", "b"]}},
                {"cell_key": "T994-nominal-reg-s2", "deep_contact_audit": {"v": 1, "deep": 0, "first_contacts": 20,
                                                                           "deepest_mm": 0.0}},
                {"cell_key": "T932-nominal-hard-s3", "deep_contact_audit": {"v": 1, "missing": "no audit"}},
                {"cell_key": "T932-nominal-hard-s4"}]
        s = DCA.shift_summary(rows)
        self.assertEqual((s["episodes"], s["audited"], s["missing"], s["episodes_with_deep"], s["deep"]), (4, 2, 1, 1, 2))
        self.assertEqual(s["deepest_mm"], -1.2)
        self.assertEqual(s["by_task"]["T994"]["deepest_pair"], ["a", "b"])
        self.assertEqual(s["by_task"]["T932"]["audited"], 0)
        with tempfile.TemporaryDirectory() as td:
            p = DCA.write_summary(Path(td), rows)
            self.assertEqual(json.loads(p.read_text()), s)


if __name__ == "__main__":
    unittest.main()
