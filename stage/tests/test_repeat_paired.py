"""era2-l11-interleave (exam champion_repeat.lanes = "paired", lineage 11+): the champion repeat's i-th re-scored night
starts only once i + 1 night dev arms of the generation's tested rounds have started (their lane dirs
rounds/<id>/shifts/dev-off[-nK], or a night that adopted the speculative pair), or once every one of those rounds has
ended; its arms run as ordinary arms (no lanes_first). Without `pair_with` in the scenarios file: today's code exactly
(every arm submitted at once, no release event, paired_started never read)."""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock


class PairedRelease(unittest.TestCase):
    def setUp(self):
        from stage import round as R
        self.R = R
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-paired-"))
        self.run, self.cand = self.tmp / "lineage-t", self.tmp / "cand"
        (self.cand / "skills" / "crystallizer").mkdir(parents=True)
        (self.cand / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        self.exam = {**R.EXAM, "nights": 3, "reps": 2, "conditions": ["nominal"], "profiles": ["reg"],
                     "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000, "guard_base": 961000},
                     "seed_scheme": {"kind": "per-cell", "stride": 20}, "dev_on_reps": [0]}
        self.calls: list = []
        self.lock = threading.Lock()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patched(self, body):
        R = self.R
        real = R.arm

        def arm(*a, **kw):
            with self.lock:
                self.calls.append((a[9] if len(a) > 9 else kw.get("cache_name"), kw.get("night"), kw.get("job_extra"),
                                   time.monotonic()))
            return real(*a, **kw)
        with mock.patch.object(R, "EXAM", self.exam), mock.patch.object(R, "LIBS", self.tmp / "libs"), \
                mock.patch.object(R, "arm", arm), mock.patch.object(R, "PAIR_POLL_S", 0.02):
            return body()

    def _spec(self, name, **kw):
        sf = self.tmp / f"{name}.json"
        sf.write_text(json.dumps({"scenarios": ["P4a/nominal/reg"], "reps": 2, **kw}))
        return sf

    def _start(self, rid, night):
        d = self.run / "rounds" / rid / "shifts" / ("dev-off" if night == 0 else f"dev-off-n{night}")
        d.mkdir(parents=True, exist_ok=True)

    def _events(self, kind):
        p = self.run / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines() if f'"{kind}"' in x] if p.exists() else []

    def test_paired_started_counts(self):
        R = self.R
        ids = ["g1-a", "g1-null"]
        self.assertEqual(R.paired_started(self.run, ids), (0, False))
        self._start("g1-a", 0)
        (self.run / "rounds" / "g1-a" / "shifts" / "spec-dev-off").mkdir(parents=True)   # speculative: not a night arm
        (self.run / "rounds" / "g1-a" / "shifts" / "dev-on").mkdir(parents=True)          # help-on arm: not counted
        (self.run / "rounds" / "g1-a" / "shifts" / "dev-off-nx").mkdir(parents=True)      # not a night name
        self.assertEqual(R.paired_started(self.run, ids), (1, False))
        self._start("g1-a", 3)
        self._start("g1-null", 1)
        self.assertEqual(R.paired_started(self.run, ids), (3, False))
        (self.run / "rounds" / "g1-null" / "spec").mkdir(parents=True)                   # a night adopted the pair
        (self.run / "rounds" / "g1-null" / "spec" / "spec.json").write_text(json.dumps({"state": "assigned", "night": 0}))
        self.assertEqual(R.paired_started(self.run, ids), (4, False))
        (self.run / "rounds" / "g1-a" / "round.json").write_text(json.dumps({"done": True}))
        self.assertEqual(R.paired_started(self.run, ids), (4, False))
        (self.run / "rounds" / "g1-null" / "start-library-error.json").write_text("{}")
        self.assertEqual(R.paired_started(self.run, ids), (4, True))
        self.assertEqual(R.paired_started(self.run, []), (0, False))

    def test_each_night_waits_for_its_partner(self):
        R = self.R
        out: dict = {}

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            self.calls.clear()
            t = threading.Thread(target=lambda: out.setdefault("rows", R.do_eval(
                self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat",
                self._spec("r", night_positions=[0, 1, 2], night_ids=[0, 1, 2], pair_with=["g1-cand", "g1-null"]), True)))
            t.start()
            seen = []
            for k in range(3):
                time.sleep(0.3)
                with self.lock:
                    seen.append(sorted({n for _, n, _, _ in self.calls}))
                self._start("g1-cand" if k < 2 else "g1-null", k)   # the k-th tested night arm starts
            t.join(30)
            self.assertFalse(t.is_alive())
            return seen
        seen = self._patched(body)
        self.assertEqual(seen, [[], [0], [0, 1]])   # night i only after i + 1 tested night arms started
        self.assertEqual(sorted({n for _, n, _, _ in self.calls}), [0, 1, 2])
        self.assertTrue(all(x is None for _, _, x, _ in self.calls))   # ordinary arms: no lanes_first job key
        names = sorted(c for c, _, _, _ in self.calls)
        self.assertEqual(names, sorted(["g1-champ-repeat-off", "g1-champ-repeat-off-n1", "g1-champ-repeat-off-n2",
                                        "g1-champ-repeat-on", "g1-champ-repeat-on-n1", "g1-champ-repeat-on-n2"]))
        ev = self._events("repeat-paired-release")
        self.assertEqual([(e["night"], e["arms_started"]) for e in ev], [(0, 1), (1, 2), (2, 3)])
        self.assertTrue(out["rows"] and all(len(r["metrics"]["night_scores"]) == 3 for r in out["rows"]))

    def test_rounds_ended_release_the_rest(self):
        R = self.R

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            self.calls.clear()
            self._start("g1-cand", 0)
            res: dict = {}
            t = threading.Thread(target=lambda: res.setdefault("rows", R.do_eval(
                self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat",
                self._spec("r", night_positions=[0, 1, 2], night_ids=[0, 1, 2], pair_with=["g1-cand"]), True)))
            t.start()
            time.sleep(0.4)
            with self.lock:
                first = sorted({n for _, n, _, _ in self.calls})
            # a night rig-voided or a round that failed: its arm never starts; the round's end releases every night
            (self.run / "rounds" / "g1-cand" / "round.json").write_text(json.dumps({"done": True}))
            t.join(30)
            self.assertFalse(t.is_alive())
            return first, res["rows"]
        first, rows = self._patched(body)
        self.assertEqual(first, [0])
        self.assertEqual(sorted({n for _, n, _, _ in self.calls}), [0, 1, 2])
        self.assertTrue(rows)
        ev = self._events("repeat-paired-release")
        # night 0 is released by its started arm, before the round ends; nights 1 and 2 are released by the round's
        # end, each by its own waiting thread, so their order is the threads' (PairedRelease promises no order)
        got = [(e["night"], e["rounds_ended"]) for e in ev]
        self.assertEqual(got[0], (0, False))
        self.assertEqual(sorted(got[1:]), [(1, True), (2, True)])

    def test_refused_inputs(self):
        R = self.R

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            for bad in ([], "g1-cand", [""], [3]):
                with self.assertRaises(SystemExit):
                    R.do_eval(self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat", self._spec("b", pair_with=bad), True)
            with self.assertRaises(SystemExit):   # paired and first together: refused
                R.do_eval(self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat", self._spec("c", pair_with=["g1-x"]), True,
                          lanes_first=True)
        self._patched(body)

    def test_without_pair_with_today(self):
        """No pair_with: every arm is submitted at once with no partner on disk, no release event, and paired_started is
        never read; --lanes-first still sets the job key."""
        R = self.R

        def body():
            R.do_round(self.run, "g0-seed", self.cand, True)
            self.calls.clear()
            with mock.patch.object(R, "paired_started", side_effect=AssertionError("read without the key")):
                rows = R.do_eval(self.run, "g0-seed", self.cand, "dev", "g1-champ-repeat", self._spec("n"), True)
                first = R.do_eval(self.run, "g0-seed", self.cand, "dev", "g2-champ-repeat", self._spec("f"), True,
                                  lanes_first=True)
            return rows, first
        rows, first = self._patched(body)
        self.assertTrue(rows and first)
        self.assertEqual(sorted({n for c, n, _, _ in self.calls if c.startswith("g1-")}), [0, 1, 2])
        self.assertTrue(all(x is None for c, _, x, _ in self.calls if c.startswith("g1-")))
        self.assertTrue(all(x == {"lanes_first": True} for c, _, x, _ in self.calls if c.startswith("g2-")))
        self.assertEqual(self._events("repeat-paired-release"), [])


if __name__ == "__main__":
    unittest.main()
