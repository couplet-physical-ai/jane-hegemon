"""D122 addendum item 2, Hegemon's wait rule (Nov 24; worker era2-l11-wait-rule; lineage 11+, exam gpu_kinds only): the
driver's side. (1) LAST.md shows a `GPU:` line from RUN/GPU-KIND-WAITING (the lanes scheduler's alert file: a kind with no
box alive, preparing or launching for gpu_kinds.max_wait_min while its scored cells wait), no hold. (2) The warm pool
restores a missing GPU kind FIRST, by type (`fleet up --type <its types>`), when its cells wait with no box of it or it
has fewer boxes up than $FLEET_DIR/launch-types.json plans for its types; the lane-count top-up (the type ladder starts
g7.8xlarge first, never the missing 6000) waits while a kind restore is in flight. Without gpu_kinds in the exam (every
lineage before 11): the warm pool and LAST.md exactly as before.

    timeout 300 python3 -m unittest scripts.tests.test_gpu_kind_driver
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.tests.test_capacity_plan import EXAM4, TL  # noqa: E402

L = TL.L
M45, M60 = "NVIDIA RTX PRO 4500 Blackwell Server Edition", "NVIDIA RTX PRO 6000 Blackwell Server Edition"
GK = {"kinds": {"4500": {"types": ["g7.8xlarge"], "model": M45}, "6000": {"types": ["g7e.4xlarge"], "model": M60}},
      "default": "4500", "share": {"6000": 0.12}, "salt": "lineage-11", "rehearsal": {}, "max_wait_min": 120}
LINE = ("gpu kind 6000: no box alive, preparing or launching since 2026-11-25T01:00:00.000Z (130 min absent); 40 scored "
        "cells waiting in 3 arm job(s); last checked 2026-11-25T03:10:00.000Z; never moved to another kind; ends at "
        "gpu_kinds.void_after_min (D122 addendum item 2)")


class GpuKindDriver(TL.World_):
    def setUp(self):
        super().setUp()
        self.fleet = self.tmp / "fleet"
        self.fleet.mkdir(parents=True, exist_ok=True)
        self.p2 = mock.patch.multiple(L, FLEET_DIR=self.fleet)
        self.p2.start()
        ex = self.live / "pack/exams"
        ex.mkdir(parents=True, exist_ok=True)
        (ex / "lineage-4.json").write_text(json.dumps(EXAM4))                 # no gpu_kinds: lineages 1-10's shape
        (ex / "lineage-11.json").write_text(json.dumps({**EXAM4, "gpu_kinds": GK}))
        self.ups: list[tuple] = []
        self.kups: list[tuple] = []
        self.w.warm_up = lambda n, camp, lanes, od=None: self.ups.append((n, camp, lanes) + ((od,) if od else ())) or "ok"
        self.w.warm_up_types = lambda n, camp, lanes, types, kind: self.kups.append((n, camp, lanes, tuple(types), kind)) \
            or "started (fake)"
        for n in (4, 11):
            (self.runs / f"lineage-{n}").mkdir(parents=True, exist_ok=True)
            (self.runs / f"lineage-{n}/capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 80}))

    def tearDown(self):
        self.p2.stop()
        super().tearDown()

    def status(self, n45: int, n60: int, more: list[dict] | None = None) -> None:
        boxes = [{"id": f"a{i}", "campaign": "jh-l1", "type": "g7.8xlarge", "state": "running", "ready": True, "lanes": 6}
                 for i in range(n45)]
        boxes += [{"id": f"e{i}", "campaign": "jh-l1", "type": "g7e.4xlarge", "state": "running", "ready": True, "lanes": 4}
                  for i in range(n60)]
        (self.fleet / "status.json").write_text(json.dumps({"ts": self.w.now(), "boxes": boxes + (more or [])}))

    def launch_types(self, plan: dict | None = {"g7e.4xlarge": 2}) -> None:   # noqa: B006
        lt = {"jh-l1": ["g7.8xlarge"]}
        if plan is not None:
            lt["plan"] = {"jh-l1": plan}
        (self.fleet / "launch-types.json").write_text(json.dumps(lt))

    def waiting(self, n: int, kind: str = "6000") -> None:
        (self.runs / f"lineage-{n}/GPU-KIND-WAITING.json").write_text(json.dumps(
            {f"job#{kind}": {"kind": kind, "since": self.w.now() - 8000, "absent_s": 7800, "cells": 40,
                             "checked": self.w.now()}}))

    # (1) LAST.md ------------------------------------------------------------------------------------------------
    def test_last_md_shows_the_gpu_line_without_a_hold(self):
        self.assertEqual(L.gpu_kind_lines(), [])
        r11 = self.runs / "lineage-11"
        (r11 / "GPU-KIND-WAITING").write_text(LINE + "\n")
        self.d.last_md("lineage 11: running, gen 2 (1 verdict written)")
        md = self.last_md()
        self.assertIn(f"GPU: lineage-11 {LINE}", md)
        self.assertFalse(md.startswith("BLOCKED"))
        self.assertFalse((self.tmp / "driver/BLOCKED").exists())
        self.assertIn("- state: lineage 11: running", md)
        (r11 / "GPU-KIND-WAITING").unlink()                    # the lanes removed it: the kind is back
        self.d.last_md("lineage 11: running")
        self.assertNotIn("GPU:", self.last_md())
        (r11 / "GPU-KIND-WAITING").write_text(LINE + "\n")
        (r11 / "ended.json").write_text("{}")                  # an ended lineage's leftover file is no news
        self.assertEqual(L.gpu_kind_lines(), [])

    # (2) the warm pool --------------------------------------------------------------------------------------------
    def test_a_lost_6000_box_is_restored_by_type_first(self):
        """One of two planned 6000 boxes gone: 76 of 80 lanes. Before: one `fleet up --lanes 80` down the ladder, which
        starts a g7.8xlarge (4500) and never the 6000. Now: `fleet up --type g7e.4xlarge` for the one missing box."""
        self.launch_types()
        self.status(12, 1)
        d: dict = {}
        self.d.keep_warm(11, d)
        self.assertEqual(self.kups, [(11, "jh-l1", 72 + 4 + 4, ("g7e.4xlarge",), "6000")])
        self.assertEqual(self.ups, [])                         # the lane-count top-up waits for the kind
        ev = [json.loads(x) for x in (self.runs / "lineage-11/events.jsonl").read_text().splitlines()]
        self.assertEqual([(e["event"], e.get("kind"), e.get("missing")) for e in ev], [("warm-pool", "6000", 1)])
        self.d.keep_warm(11, d)                                # throttled per kind (WARM_EVERY_S): no 2nd restore,
        self.assertEqual((len(self.kups), self.ups), (1, [(11, "jh-l1", 80)]))   # and the finished one holds no top-up
        self.ups.clear()
        self.w.t += L.WARM_EVERY_S + 1
        self.status(12, 2)                                     # restored: the plain warm pool again
        self.d.keep_warm(11, d)
        self.assertEqual(len(self.kups), 1)
        self.assertEqual(self.ups, [])                         # 80 of 80: nothing to top up
        self.assertNotIn("6000", d["warm"].get("kind_up", {}))

    def test_a_failed_kind_restore_does_not_starve_the_lane_top_up(self):
        """L14 Dec 8: the 5th g7e.4xlarge start failed (InsufficientInstanceCapacity) every 30 min and the kind restore
        counted as busy every tick, so the 126-lane top-up never ran. A finished restore with the kind still short:
        no new restore inside WARM_EVERY_S, and the lane-count top-up runs in the same tick."""
        self.launch_types()
        self.status(5, 1)                                      # 30 + 4 = 34 of 80 lanes, one 6000 box short
        d: dict = {"warm": {"kind_up": {"6000": L.iso(self.w.now() - 60)}}}   # the restore ran a minute ago, failed
        self.d.keep_warm(11, d)
        self.assertEqual(self.kups, [])
        self.assertEqual(self.ups, [(11, "jh-l1", 80)])
        self.w.active.add("jh-warm-lineage-11-kind-6000.service")   # a restore actually in flight still holds it
        self.ups.clear()
        d["warm"].pop("last_up", None)
        self.d.keep_warm(11, d)
        self.assertEqual((self.kups, self.ups), ([], []))

    def test_waiting_cells_restore_a_kind_without_a_plan(self):
        self.launch_types(plan=None)
        self.status(12, 0)
        self.waiting(11)
        self.d.keep_warm(11, {})
        self.assertEqual(self.kups, [(11, "jh-l1", 72 + 4, ("g7e.4xlarge",), "6000")])
        self.assertEqual(self.ups, [])

    def test_a_booting_box_of_the_kind_counts_and_nothing_more_is_launched(self):
        self.launch_types()
        self.status(12, 1, more=[{"id": "e9", "campaign": "jh-l1", "type": "g7e.4xlarge", "state": "pending",
                                  "ready": False, "lanes": 4}])
        self.waiting(11)
        self.d.keep_warm(11, {})
        self.assertEqual(self.kups, [])

    def test_a_kind_restore_in_flight_holds_the_lane_top_up(self):
        self.launch_types()
        self.status(12, 1)
        self.w.active.add("jh-warm-lineage-11-kind-6000.service")
        self.d.keep_warm(11, {})
        self.assertEqual((self.kups, self.ups), ([], []))

    def test_without_gpu_kinds_the_warm_pool_is_unchanged(self):
        """Lineages 1-10 (no gpu_kinds in the exam): the lane-count top-up exactly as before, even with a plan, a
        missing 6000 box and a waiting file present."""
        self.launch_types()
        self.status(12, 1)
        self.waiting(4)
        self.d.keep_warm(4, {})
        self.assertEqual(self.kups, [])
        self.assertEqual(self.ups, [(4, "jh-l1", 80)])


if __name__ == "__main__":
    unittest.main()
