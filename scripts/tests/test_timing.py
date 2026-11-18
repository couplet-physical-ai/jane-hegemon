"""scripts/timing.py: generation timing from a run dir's records (synthetic run dirs only; no real run is read)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import timing as T  # noqa: E402


def ev(ts, event, **kw):
    return {"ts": ts, "event": event, **kw}


class Timing(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.run = Path(self.td.name) / "lineage-9"
        (self.run / "rounds" / "g1-a").mkdir(parents=True)
        (self.run / "gens" / "gen-1").mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def write(self, events, log="", spend=(), record=None):
        (self.run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        (self.run / "lineage.log").write_text(log)
        (self.run / "spend.jsonl").write_text("".join(json.dumps(r) + "\n" for r in spend))
        if record:
            (self.run / "gens" / "gen-1" / "record.json").write_text(json.dumps(record))

    def test_selftest(self):
        with mock.patch("builtins.print"):
            self.assertEqual(T.selftest(), 0)

    def test_restart_interrupts_arms_and_voids_nights(self):
        """A restart in a generation: the gap is a `restart` interval (inferred), the open night is `void` and counted as
        lost time, an open arm is `interrupted` (its lane job resumes, so it stays dev time), the failed draft is a
        failed attempt and never an ok one."""
        self.write([
            ev("2026-01-01T00:00:00Z", "lineage-started", gen=0),
            ev("2026-01-01T01:05:00Z", "generation-started", gen=1),
            ev("2026-01-01T01:05:00Z", "dream-started", gen=1, candidate="g1-a"),
            ev("2026-01-01T02:00:00Z", "arm-started", gen=1, candidate="g1-a", phase="dev-off", n=1),
            ev("2026-01-01T02:10:00Z", "dream-started", gen=1, candidate="g1-a"),
            ev("2026-01-01T03:00:00Z", "dream-finished", gen=1, candidate="g1-a"),
            ev("2026-01-01T03:00:00Z", "arm-started", gen=1, candidate="g1-a", phase="dev-off", n=1),
            ev("2026-01-01T03:30:00Z", "arm-complete", gen=1, candidate="g1-a", phase="dev-off", n=1),
        ], log=("2026-01-01T00:30:00Z gen 0 seed: dev objective 0.8\n"
                "2026-01-01T00:40:00Z lineages: restart lineage 9 (crash: x)\n"
                "2026-01-01T01:05:00Z gen 1 drafted: g1-a \"a\"\n"
                "2026-01-01T02:10:00Z lineages: restart lineage 9 (crash: y)\n"
                "2026-01-01T02:10:00Z gen 1 resumed: g1-a \"a\" (drafted before; not re-drafted)\n"),
            spend=[{"ts": "2026-01-01T00:35:00Z", "phase": "drafter", "usd": 0},
                   {"ts": "2026-01-01T01:05:00Z", "phase": "drafter", "usd": 0.5}],
            record={"at": "2026-01-01T03:31:00Z"})
        d = T.derive(T.Run(self.run))
        drafts = [iv for iv in d["intervals"] if iv["stage"] == "draft"]
        self.assertEqual([x["outcome"] for x in drafts], ["failed", "ok"])
        nights = [iv for iv in d["intervals"] if iv["stage"] == "night"]
        self.assertEqual([x["outcome"] for x in nights], ["void", "ok"])
        devs = [iv for iv in d["intervals"] if iv["stage"] == "dev"]
        self.assertEqual(sorted(x["outcome"] for x in devs), ["interrupted", "ok"])
        rs = [iv for iv in d["intervals"] if iv["stage"] == "restart"]
        self.assertEqual(len(rs), 2)
        self.assertTrue(all(r["provenance"] == "inferred" for r in rs))
        g1 = next(g for g in d["generations"] if g["gen"] == 1)
        self.assertEqual(g1["outcome"], "ok")
        self.assertIn("lost", g1["by_stage"])
        self.assertIn("restart", g1["by_stage"])
        self.assertIn("draft_failed", g1["where"])
        self.assertAlmostEqual(sum(s["wall_s"] for s in g1["segments"]), g1["wall_s"], delta=1)

    def test_records_have_stable_ids_and_provenance(self):
        self.write([ev("2026-01-01T00:00:00Z", "lineage-started", gen=0),
                    ev("2026-01-01T00:00:00Z", "arm-started", gen=0, candidate="g0-s", phase="day", n=1),
                    ev("2026-01-01T00:20:00Z", "arm-complete", gen=0, candidate="g0-s", phase="day", n=1)],
                   log="2026-01-01T00:30:00Z gen 0 seed: dev objective 0.8\n")
        a = T.records(T.derive(T.Run(self.run)))
        b = T.records(T.derive(T.Run(self.run)))
        self.assertEqual([r["key"] for r in a], [r["key"] for r in b])
        self.assertTrue(all("id" not in r for r in a))
        for r in a:
            self.assertIn(r["event"], ("stage-timing", "generation-timing"))
            self.assertIn(r.get("provenance"), ("event", "log", "inferred", "derived"))
        # appending: once, then nothing; a changed interval gets rev 2
        run = T.Run(self.run)
        self.assertGreater(T.write(run, T.derive(run)), 0)
        self.assertEqual(T.write(run, T.derive(run)), 0)
        with open(self.run / "lineage.log", "a") as f:
            f.write("2026-01-01T00:31:00Z boundary-restart: restarted lineage 9 after gen 0\n")
        run = T.Run(self.run)
        T.write(run, T.derive(run))
        revs = [json.loads(x).get("rev") for x in (self.run / "timing.jsonl").read_text().splitlines()]
        self.assertIn(2, revs)


class RoundTimingEvent(unittest.TestCase):
    def test_flag_gates_round_events(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from stage import round as R
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("JH_TIMING_EVENTS", None)
                R.timing_event(run, "stage-started", "day", "g1-a")
            self.assertFalse((run / "events.jsonl").exists())
            with mock.patch.dict(os.environ, {"JH_TIMING_EVENTS": "1", "JH_GEN": "1"}):
                R.timing_event(run, "stage-finished", "day", "g1-a", wall_s=3.0, night=None)
            e = json.loads((run / "events.jsonl").read_text())
            self.assertEqual((e["event"], e["stage"], e["candidate"], e["gen"], e["wall_s"]), ("stage-finished", "day", "g1-a", 1, 3.0))
            self.assertNotIn("night", e)


if __name__ == "__main__":
    unittest.main()
