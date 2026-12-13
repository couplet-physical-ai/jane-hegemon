"""D122 items 1-2 (lineage 11+; worker era2-l11-gate): per-arm night counts (exam `night_counts`), the null candidate's
round (rounds/<id>/null-candidate.json: its own day key, never "no change"), and the night-box slot cap (exam
`night_slots.per_box`). Without the keys / the marker every round is exactly as before."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class ArmNights(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-arm-nights-"))
        self.run_dir = self.tmp / "lineage-t"
        (self.run_dir / "rounds").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _mark_null(self, cid):
        (self.run_dir / "rounds" / cid).mkdir(parents=True, exist_ok=True)
        (self.run_dir / "rounds" / cid / "null-candidate.json").write_text("{}")

    def test_without_the_key_every_arm_has_n_nights(self):
        from stage import round as R
        self._mark_null("g1-n")
        with mock.patch.object(R, "EXAM", {**R.EXAM, "nights": 2}):
            self.assertEqual([R.arm_nights(self.run_dir, c) for c in ("g0-s", "g1-c", "g1-n")], [2, 2, 2])

    def test_per_arm_counts(self):
        from stage import round as R
        self._mark_null("g1-n")
        ex = {**R.EXAM, "nights": 10, "night_counts": {"candidate": 10, "champion_g0": 9, "null": 2}}
        with mock.patch.object(R, "EXAM", ex):
            self.assertEqual([R.arm_nights(self.run_dir, c) for c in ("g0-s", "g1-c", "g1-n")], [9, 10, 2])
        with mock.patch.object(R, "EXAM", {**ex, "night_counts": {"candidate": 10}}), self.assertRaises(SystemExit):
            R.arm_nights(self.run_dir, "g1-n")
        with mock.patch.object(R, "EXAM", {**ex, "night_counts": {"candidate": 0, "champion_g0": 1, "null": 1}}), \
                self.assertRaises(SystemExit):
            R.arm_nights(self.run_dir, "g1-c")

    def test_null_day_key_is_its_own(self):
        from stage import round as R
        cand, lib = self.tmp / "cand", self.tmp / "lib"
        (cand / "skills" / "realtime").mkdir(parents=True)
        lib.mkdir()
        k0 = R.day_key(cand, lib)
        self.assertEqual(R.day_key(cand, lib, None, None, None), k0)   # no salt: the key every round had
        self.assertNotEqual(R.day_key(cand, lib, None, None, "g1-n"), k0)
        self.assertNotEqual(R.day_key(cand, lib, None, None, "g2-n"), R.day_key(cand, lib, None, None, "g1-n"))

    def test_null_round_never_no_change(self):
        from stage import round as R
        self._mark_null("g1-n")
        rd = self.run_dir / "rounds" / "g1-n"
        with mock.patch.object(R, "no_change", lambda *a: {"reason": "x", "champion": "c", "libraries": []}):
            self.assertIsNone(R.no_change_marker(self.run_dir, rd, "g1-n", self.tmp, []))
            self.assertFalse((rd / "no-change.json").exists())
            self.assertTrue(R.d28_settled(self.run_dir, "g1-n", self.tmp, self.tmp))
            other = self.run_dir / "rounds" / "g1-c"
            other.mkdir()
            self.assertEqual(R.no_change_marker(self.run_dir, other, "g1-c", self.tmp, [])["reason"], "x")   # unchanged

    def test_fake_round_with_counts(self):
        from stage import round as R
        cand = self.tmp / "cand"
        (cand / "skills" / "crystallizer").mkdir(parents=True)
        (cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        self._mark_null("g1-n")
        exam = {**R.EXAM, "nights": 3, "reps": 1, "conditions": ["nominal"], "profiles": ["reg"],
                "night_counts": {"candidate": 3, "champion_g0": 3, "null": 2},
                "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
        shared = []
        real = R.arm

        def arm(*a, **kw):
            if kw.get("shared"):
                shared.append((a[1], kw["shared"]))
            return real(*a, **kw)
        with mock.patch.object(R, "EXAM", exam), mock.patch.object(R, "LIBS", self.tmp / "libs"), mock.patch.object(R, "arm", arm):
            a = R.do_round(self.run_dir, "g1-c", cand, True)
            b = R.do_round(self.run_dir, "g1-n", cand, True)
        self.assertEqual((len(a["library_outs"]), len(b["library_outs"])), (3, 2))
        self.assertNotIn("no_change", b)
        days = dict(shared)
        self.assertNotEqual(days["g1-c"], days["g1-n"])   # same files, its own day


class NightBoxCap(unittest.TestCase):
    def test_cap(self):
        from stage import round as R
        tmp = Path(tempfile.mkdtemp(prefix="jh-night-cap-"))
        try:
            (tmp / "capacity.json").write_text(json.dumps({"nights_max": 32}))
            env = {k: v for k, v in os.environ.items() if k not in ("JH_NIGHT_SLICE",)}
            with mock.patch.dict(os.environ, {**env, "JH_NIGHT_REMOTE": "1"}, clear=True):
                with mock.patch.object(R, "EXAM", {**R.EXAM}):
                    self.assertEqual(R.night_cap(tmp), 32)   # no key: the capacity plan alone, as before
                # era2-l11-gate-fix (review item 13): the fleet count itself, never mocked: the fleet state file
                # (FLEET_DIR) holds two running arm64 boxes of the night campaign, plus boxes that must not count (another
                # campaign, an amd64 type, stopped, inactive, no ip)
                fleet = tmp / "fleet"
                fleet.mkdir()
                box = lambda i, **kw: {"campaign": "jh-night", "state": "running", "ip": f"10.0.0.{i}", "type": "m8g.4xlarge",  # noqa: E731
                                       "active": True, **kw}
                boxes = {"i-1": box(1), "i-2": box(2), "i-3": box(3, campaign="jh-l1"), "i-4": box(4, type="m7i.4xlarge"),
                         "i-5": box(5, state="stopped"), "i-6": box(6, active=False), "i-7": box(7, ip="")}
                (fleet / "state.json").write_text(json.dumps({"boxes": boxes}))
                with mock.patch.dict(os.environ, {"FLEET_DIR": str(fleet), "JH_NIGHT_CAMPAIGN": "jh-night"}):
                    self.assertEqual(R.night_boxes(), 2)
                    with mock.patch.object(R, "EXAM", {**R.EXAM, "night_slots": {"per_box": 6}}):
                        self.assertEqual(R.night_cap(tmp), 12)
                    (fleet / "state.json").write_text(json.dumps({"boxes": {"i-3": boxes["i-3"]}}))
                    self.assertEqual(R.night_boxes(), 0)
                    with mock.patch.object(R, "EXAM", {**R.EXAM, "night_slots": {"per_box": 6}}):
                        self.assertEqual(R.night_cap(tmp), 6)   # a lost box queues nights, never stops them
                    (fleet / "state.json").write_text("{not json")
                    with mock.patch.object(R, "EXAM", {**R.EXAM, "night_slots": {"per_box": 6}}):
                        self.assertEqual(R.night_cap(tmp), 6)   # unreadable: one box (errs low, never high)
            with mock.patch.dict(os.environ, {**env, "JH_NIGHT_REMOTE": "0"}, clear=True), \
                    mock.patch.object(R, "EXAM", {**R.EXAM, "night_slots": {"per_box": 6}}):
                self.assertEqual(R.night_cap(tmp), 32)   # no remote nights: the key does not apply
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
