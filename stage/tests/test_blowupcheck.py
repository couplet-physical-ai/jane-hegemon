"""The lane path's fail-loud blow-up check (lineage 12+, exam key `blowup_check`; stage/blowupcheck.py, stage/lanes.py).

Recorded examples: two lineage-11 lane episodes, trimmed (fixtures_blowup/: a P4a cell that is clean, and T984
nominal reg s960000, whose 22 g red tube ends on the floor in every repeat), and the server-log line the SET backpack
runs printed when their PhysX state went non-finite (diag/silent-freeze-scan.md). Each defect is put into a copy of a
recorded episode and must make it INVALID; the clean one must pass; a check that cannot run is apparatus.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from stage import blowupcheck as BC
from stage import lanes as L

FIX = Path(__file__).resolve().parent / "fixtures_blowup"
# recorded (silent-freeze-scan.md, jh-set-backpack F2c / O4p / O2b): one line per invalid body per frame
WARN_LINE = ("2026-11-27T19:27:36Z [Warning] [omni.physx.plugin] Invalid PhysX transform detected for "
             "/World/Era2/pouch/zip/L000 (position or orientation is not finite)")
SERVER_OK = ["[Info] [omni.kit.app] startup", "openyam-bench server: ws://127.0.0.1:9020 ready",
             "[Warning] [omni.hydra] Mesh /World/Setting/x has no normals"]


def _ep(d: Path, name: str, server: list[str] | None = SERVER_OK, mutate=None) -> Path:
    rec = json.loads((FIX / f"{name}.json").read_text())
    tr, res = copy.deepcopy(rec["trace"]), copy.deepcopy(rec["result"])
    if mutate:
        mutate(tr, res)
    ep = d / name
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "trace.json").write_text(json.dumps(tr))
    (ep / "result.json").write_text(json.dumps(res))
    if server is not None:
        (ep / "server_9020.log").write_text("\n".join(server) + "\n")
    ns: dict = {}
    exec(BC.DIGEST_PY, ns)          # noqa: S102 - the probe's own box-side function, as the probe runs it
    ns["jh_digest"](str(ep))
    return ep


class Digest(unittest.TestCase):
    def test_counts_the_whole_log_and_stays_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            lines = SERVER_OK + [f"[Info] step {i}" for i in range(50_000)] + [WARN_LINE] * 20_000 + ["[Error] [omni.physx] x"]
            ep = _ep(Path(d), "p4a_ok", lines)
            dg = json.loads((ep / BC.DIGEST).read_text())
            f = dg["files"][0]
            self.assertEqual((f["warn"], f["errors"], f["lines"]), (20_000, 1, len(lines)))
            self.assertEqual(len(f["warn_first"]), 10)
            self.assertLessEqual(len((ep / BC.DIGEST).read_text()), BC.DIGEST_MAX_BYTES)
            self.assertFalse((ep / "server_9020.log.tmp").exists())
            # written once: a second probe pass leaves it as it is
            before = (ep / BC.DIGEST).read_text()
            (ep / "server_9020.log").write_text("changed\n")
            ns: dict = {}
            exec(BC.DIGEST_PY, ns)   # noqa: S102
            ns["jh_digest"](str(ep))
            self.assertEqual((ep / BC.DIGEST).read_text(), before)

    def test_no_digest_before_the_result(self):
        with tempfile.TemporaryDirectory() as d:
            ep = Path(d) / "x"
            ep.mkdir()
            (ep / "server_1.log").write_text(WARN_LINE + "\n")
            ns: dict = {}
            exec(BC.DIGEST_PY, ns)   # noqa: S102
            ns["jh_digest"](str(ep))
            self.assertFalse((ep / BC.DIGEST).exists())

    def test_the_probe_carries_the_digest(self):
        self.assertIn("def jh_digest", L.PROBE)
        compile(L.PROBE.replace("QJSON", repr("{}")), "probe", "exec")
        self.assertNotIn("server_log_digest", " ".join(L.PULL_EXCLUDE))   # pulled with the episode, the log itself not


class Scan(unittest.TestCase):
    def test_recorded_clean_episode_passes(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok"))
            self.assertEqual(s["verdict"], "ok", s)
            self.assertEqual(s["m"]["physx_invalid_lines"], 0)
            self.assertLess(s["m"]["max_body_speed_mps"], BC.SPEED_MPS)

    def test_invalid_physx_transform_line(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", SERVER_OK + [WARN_LINE] * 3))
            self.assertEqual(s["verdict"], "blowup")
            self.assertIn("3 'Invalid PhysX transform' line(s)", s["why"][0])

    def test_recorded_tube_off_the_table(self):
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "t984_tube_on_floor"))
            self.assertEqual(s["verdict"], "blowup")
            self.assertEqual(s["why"], ["snap:tube_red off the table (from 0.816 m to 0.010 m above the floor)"])

    def test_non_finite_pose(self):
        def nan(tr, res):
            tr["trace"][5]["p"] = [float("nan"), 0.1, 0.0]
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=nan))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any("non-finite" in w for w in s["why"]))

    def test_body_thrown(self):
        def throw(tr, res):
            a = tr["trace"][10]
            b = tr["trace"][11]
            b["st"] = dict(b["st"])
            k = sorted(b["st"])[0]
            b["st"][k] = [a["st"][k][0] + 0.6 * (b["t"] - a["t"]) * 10, a["st"][k][1], a["st"][k][2]]
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=throw))
            self.assertEqual(s["verdict"], "blowup")
            self.assertTrue(any("m/s between two 10 Hz samples" in w for w in s["why"]), s["why"])

    def test_robot_frozen(self):
        def freeze(tr, res):
            ex = tr["exec"]
            for i in range(10, 45):      # 35 frames at 30 Hz = 1.13 s, every reading repeated
                ex[i] = {**ex[10], "t": ex[i]["t"]}
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=freeze))
            self.assertEqual(s["verdict"], "blowup")
            self.assertGreaterEqual(s["m"]["robot_frozen_s"], 1.0)

    def test_watch_prop_off_table_below_floor_and_far(self):
        def watch(tr, res):
            for i, e in enumerate(tr["trace"]):
                e["w"] = {"cap": [0.5, 0.0, 0.80 if i < 20 else 0.03], "bolt": [0.5, 0.1, 0.80 if i < 20 else -0.2],
                          "jar": [0.5 + (3.5 if i > 30 else 0.0) * i / 40, 0.2, 0.80]}
        with tempfile.TemporaryDirectory() as d:
            s = BC.scan(_ep(Path(d), "p4a_ok", mutate=watch))
            w = " | ".join(s["why"])
            self.assertIn("w:cap off the table", w)
            self.assertIn("w:bolt below the floor", w)
            self.assertIn("w:jar", w)

    def test_dropped_on_the_floor_from_the_floor_is_not_off_the_table(self):
        def floor_ball(tr, res):      # P4a's ball_on_floor: the ball starts on the floor
            for e in tr["trace"]:
                e["w"] = {"ball": [0.3, 0.0, 0.03]}
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(BC.scan(_ep(Path(d), "p4a_ok", mutate=floor_ball))["verdict"], "ok")

    def test_cannot_run_is_apparatus(self):
        with tempfile.TemporaryDirectory() as d:
            ep = _ep(Path(d), "p4a_ok", server=None)          # no server log at all
            s = BC.scan(ep)
            self.assertEqual(s["verdict"], "apparatus")
            (ep / BC.DIGEST).unlink()
            self.assertEqual(BC.scan(ep)["why"], ["no server-log digest"])
            self.assertEqual(BC.scan(ep, backend="mujoco")["verdict"], "ok")   # MuJoCo: no PhysX log to read

    def test_key(self):
        self.assertIsNone(BC.key({}))
        self.assertEqual(BC.key({"blowup_check": "v1"}), "v1")
        with self.assertRaises(ValueError):
            BC.key({"blowup_check": "on"})


class Rows(unittest.TestCase):
    SPEC = {"seed": 960000, "cell_key": "T984/nominal/reg#0", "jh": {"scenario": "T984/nominal/reg", "rep": 0}}

    def test_without_the_key_rows_are_unchanged(self):
        res = {"valid": True, "success": False, "failure_mode": "gt_fail:x", "lane_boot": "paused", "boot_steps": 0}
        row = L.build_row(self.SPEC, res, {}, "invalid", "paused")
        self.assertNotIn("blowup_check", row)
        self.assertTrue(row["valid"])
        self.assertIsNone(row["invalid_reason"])

    def test_blowup_is_invalid_never_a_score(self):
        res = {"valid": True, "success": True, "lane_boot": "paused", "boot_steps": 0}
        scan = {"verdict": "blowup", "why": ["w:cap off the table"], "m": {}}
        row = L.build_row(self.SPEC, res, {"blowup_scan": scan}, "invalid", "paused")
        self.assertFalse(row["valid"])
        self.assertFalse(row["success"])
        self.assertEqual(row["invalid_reason"], L.BLOWUP_INVALID)          # final: no retry (blowup "invalid")
        self.assertEqual(row["blowup_check"], scan)
        ok = L.build_row(self.SPEC, res, {"blowup_scan": {"verdict": "ok", "why": [], "m": {}}}, "invalid", "paused")
        self.assertTrue(ok["valid"] and ok["success"])
        self.assertEqual(ok["blowup_check"]["verdict"], "ok")

    def test_check_that_cannot_run_is_retried_apparatus(self):
        res = {"valid": True, "success": True, "lane_boot": "paused", "boot_steps": 0}
        scan = {"verdict": "apparatus", "why": ["no server-log digest"], "m": {}}
        row = L.build_row(self.SPEC, res, {"blowup_scan": scan}, "invalid", "paused")
        self.assertFalse(row["valid"])
        self.assertTrue(row["invalid_reason"].startswith(L.BLOWUP_CHECK_INVALID))
        self.assertNotEqual(row["invalid_reason"], L.BLOWUP_INVALID)

    def test_round_keys(self):
        from stage import round as R
        self.assertNotIn("blowup_check", R.exam_job_keys({"blowup": "invalid"}))
        self.assertEqual(R.exam_job_keys({"blowup": "invalid", "blowup_check": "v1"})["blowup_check"], "v1")


if __name__ == "__main__":
    unittest.main()
