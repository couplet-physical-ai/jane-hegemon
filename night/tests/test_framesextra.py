"""night.frames_extra (D68): the key, stations/ in the workspace (Veil writer), and the GPU job's stations area."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from night import framesextra as FX
from night import trainset as TS
from night.run import night_rule
from veil.core import lint
from veil.logs import VeilWriter
from ci import withheld as WH

L4 = WH.exam(4)
L4_REAL = WH.derive(lambda L4: json.loads(json.dumps(L4)), L4)
if not isinstance(L4, WH.Withheld):
    L4["night"].pop("frames_extra", None)   # the "without the key" baseline (lineage 4 carries it since Hegemon added it, Nov 19)


class Key(unittest.TestCase):
    def test_check_key(self):
        k = FX.check_key({"set": "a" * 64})
        self.assertEqual(k, {"set": "a" * 64, "labels": ["hand"], "max_frames": 4000, "max_room_share": 0.5})
        for bad in ({"set": "a" * 63}, {"set": "a" * 64, "labels": ["smell"]}, {"set": "a" * 64, "max_frames": 5},
                    {"set": "a" * 64, "max_room_share": 0.9}, {"set": "a" * 64, "extra": 1}, []):
            with self.assertRaises(ValueError):
                FX.check_key(bad)

    def test_night_rule_carries_it_and_nothing_changes_without_it(self):
        base = dict(L4["night"])
        self.assertNotIn("frames_extra", night_rule(base))
        r = night_rule({**base, "frames_extra": {"set": "b" * 64, "labels": ["hand"]}})
        self.assertEqual(r["frames_extra"]["set"], "b" * 64)
        with self.assertRaises(ValueError):
            night_rule({**base, "frames_extra": {"set": "nope"}})

    def test_readme_is_veil_clean(self):
        k = FX.check_key({"set": "c" * 64, "labels": ["hand", "where"]})
        self.assertEqual(lint(FX.readme(k)), [])
        from collections import Counter
        self.assertEqual(lint(FX.readme_area(k, 10, 3, Counter({"kitchen": 4, "workshop": 6}))), [])


class Stations(unittest.TestCase):
    def setUp(self):
        from data.multiscene.tests.fixture import make_set
        self.tmp = Path(tempfile.mkdtemp())
        self.set_dir, self.sha = make_set(self.tmp)
        self.work = self.tmp / "work"
        self.work.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_populate_and_the_job_bundle(self):
        key = FX.check_key({"set": self.sha, "labels": ["hand"], "max_frames": 100})
        w = VeilWriter(self.work)
        rec = FX.populate(w, key, L4, set_dir=self.set_dir)
        self.assertEqual(rec["rows"], 24)
        self.assertEqual(rec["stations"], 2)
        self.assertEqual(w.violations, [])
        labels = [json.loads(x) for x in (self.work / "stations" / "labels.jsonl").read_text().splitlines()]
        self.assertEqual({x["hand"] for x in labels}, {"yes", "no"})
        text = (self.work / "stations" / "labels.jsonl").read_text() + (self.work / "stations" / "README.md").read_text()
        self.assertEqual(lint(text), [])
        for word in ("T401", "T406", "880", "seed", "scenario", "nominal"):
            self.assertNotIn(word, text)
        # a GPU job bundle carrying stations/: accepted against the morning snapshot, refused when changed or unsnapped
        b = self.tmp / "bundle"
        for d in ("shiftlogs", "lib", "jobs/j1"):
            (b / "work" / d).mkdir(parents=True)
        (b / "work" / "jobs" / "j1" / "train.py").write_text("print(1)\n")
        shutil.copytree(self.work / "stations", b / "work" / "stations")
        snap = {"orders": {}, "files": {}, "frames": [], "stations": FX.snapshot_entry(rec)}
        man = TS.build_manifest(b, snap, L4, "j1")
        self.assertEqual(man["counts"]["station-frame"], 72)
        TS.verify(b, man)
        with self.assertRaises(TS.LeakError):
            TS.build_manifest(b, {k: v for k, v in snap.items() if k != "stations"}, L4, "j1")
        f = sorted((b / "work" / "stations").rglob("*.jpg"))[0]
        f.write_bytes(f.read_bytes() + b"\0")
        with self.assertRaises(TS.LeakError):
            TS.build_manifest(b, snap, L4, "j1")

    def test_a_wrong_set_is_refused(self):
        key = FX.check_key({"set": "d" * 64})
        from data.multiscene.leak import LeakError
        with self.assertRaises(LeakError):
            FX.populate(VeilWriter(self.work), key, L4, set_dir=self.set_dir)



class Sandbox(unittest.TestCase):
    def test_stations_bind_read_only(self):
        from night import gpu as G
        jd, rt = f"{G.BOX_ROOT}/jobs/x1", f"{G.BOX_ROOT}/rt/k1"
        a = G.sandbox_argv(rt, jd, "j1", 60, [], {}, stations=True)
        G.check_sandbox_argv(a, jd, rt)
        i = a.index(f"{jd}/work/stations")
        self.assertEqual((a[i - 1], a[i + 1]), ("--ro-bind", "/work/stations"))
        self.assertNotIn(f"{jd}/work/stations", G.sandbox_argv(rt, jd, "j1", 60, [], {}))


if __name__ == "__main__":
    unittest.main()
