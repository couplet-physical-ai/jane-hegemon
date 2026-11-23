"""scripts/era2_margin_watch.py: the D102 margin tripwire's decision function and log tailing."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("era2_margin_watch", HERE.parent / "era2_margin_watch.py")
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)

NOW = 1_800_000_000.0


def status(lanes_per_box, ts=NOW - 60, extra=()):
    boxes = [{"id": f"i-l{i}", "campaign": "jh-l1", "state": "running", "ready": True, "lanes": n}
             for i, n in enumerate(lanes_per_box)]
    boxes += [{"id": "i-stopped", "campaign": "jh-l1", "state": "stopped", "ready": False, "lanes": 6},
              {"id": "i-notready", "campaign": "jh-l1", "state": "running", "ready": False, "lanes": 6},
              {"id": "i-final", "campaign": "jh-era2-final", "state": "running", "ready": True, "lanes": 6,
               "region": "us-east-1"},
              {"id": "i-pool", "campaign": "jh-era2-pool", "state": "running", "ready": True, "lanes": 8}, *extra]
    return {"ts": ts, "boxes": boxes}


CAP = {"od_floor": 70}


class Decide(unittest.TestCase):
    def test_ok_at_80_lanes(self):
        trip, why = W.decide(status([6] * 12 + [4, 4]), CAP, "", "", NOW)
        self.assertFalse(trip, why)

    def test_boundary_floor_plus_6(self):
        self.assertFalse(W.decide(status([6] * 11 + [4, 4, 2]), CAP, "", "", NOW)[0])   # 76: ok
        trip, why = W.decide(status([6] * 11 + [4, 4, 1]), CAP, "", "", NOW)               # 75: trip
        self.assertTrue(trip)
        self.assertIn("75 < floor 70 + 6", why)

    def test_only_running_ready_jh_l1_lanes_count(self):
        self.assertEqual(W.live_lanes(status([6, 6])), 12)

    def test_quota_refusal_in_new_log_trips(self):
        for line in ("[21:40:01Z]   us-east-2a g7.8xlarge: VcpuLimitExceeded (quota) You have requested more vCPU",
                     "[21:40:01Z]   us-east-1b g7.8xlarge: MaxSpotInstanceCountExceeded (quota) Max spot",
                     "  us-west-2c g7.8xlarge: Client.VcpuLimitExceeded (quota) x"):
            with self.subTest(line=line):
                trip, why = W.decide(status([6] * 14), CAP, "launch jh-jh-l1-17: ...\n" + line + "\n", "", NOW)
                self.assertTrue(trip)
                self.assertIn("refused for quota", why)
        self.assertTrue(W.decide(status([6] * 14), CAP, "", "- last action: x VcpuLimitExceeded y", NOW)[0])

    def test_capacity_errors_do_not_trip(self):
        log = "  us-east-1d g7.8xlarge: InsufficientInstanceCapacity (capacity) no capacity\nup: ok\n"
        self.assertFalse(W.decide(status([6] * 14), CAP, log, "", NOW)[0])

    def test_stale_status_or_missing_floor_trips(self):
        self.assertTrue(W.decide(status([6] * 14, ts=NOW - 21 * 60), CAP, "", "", NOW)[0])
        self.assertTrue(W.decide(status([6] * 14), {}, "", "", NOW)[0])

    def test_only_final_campaign_boxes_are_targets(self):
        self.assertEqual([b["id"] for b in W.final_boxes(status([6]))], ["i-final"])


class Tail(unittest.TestCase):
    def test_read_new_only_returns_appended_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "warm.log"
            p.write_text("old VcpuLimitExceeded\n")
            off = {}
            self.assertEqual(W.read_new(p, off), "")          # first run: history is not news
            with open(p, "a") as f:
                f.write("new line\n")
            self.assertEqual(W.read_new(p, off), "new line\n")
            self.assertEqual(W.read_new(p, off), "")


class Source(unittest.TestCase):
    def test_terminates_only_by_id_after_tag_check(self):
        src = (HERE.parent / "era2_margin_watch.py").read_text()
        self.assertIn('tags.get("exowatt:lane-pool") != CAMPAIGN', src)
        self.assertEqual(src.count('"terminate-instances"'), 2)       # the call and the journal line
        for word in ("pkill", "killall", "run-instances", "stop-instances", "service-quotas"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
