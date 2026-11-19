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

    def test_speculative_dev_never_hides_the_night(self):
        """D64: a speculative dev arm that runs during the critical candidate's night is its own stage; the night stays
        the night on the critical path, and the adopted arm's part after the night counts as dev."""
        self.write([
            ev("2026-01-01T00:00:00Z", "lineage-started", gen=0),
            ev("2026-01-01T01:00:00Z", "generation-started", gen=1),
            ev("2026-01-01T01:00:00Z", "dream-started", gen=1, candidate="g1-a"),
            ev("2026-01-01T01:00:00Z", "arm-started", gen=1, candidate="g1-a", phase="dev-off", arm="spec-dev-off", n=1),
            ev("2026-01-01T03:00:00Z", "dream-finished", gen=1, candidate="g1-a"),
            ev("2026-01-01T03:10:00Z", "arm-complete", gen=1, candidate="g1-a", phase="dev-off", arm="spec-dev-off", n=1),
        ], log=("2026-01-01T00:30:00Z gen 0 seed: dev objective 0.8\n"
                "2026-01-01T01:00:00Z gen 1 drafted: g1-a \"a\"\n"), record={"at": "2026-01-01T03:11:00Z"})
        d = T.derive(T.Run(self.run))
        self.assertEqual([iv["stage"] for iv in d["intervals"] if iv["stage"] in ("dev", "speculative")], ["speculative"])
        g1 = next(g for g in d["generations"] if g["gen"] == 1)
        self.assertAlmostEqual(g1["by_stage"].get("night", 0), 7200, delta=5)
        self.assertAlmostEqual(g1["by_stage"].get("dev", 0), 600, delta=5)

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


class Capacity(unittest.TestCase):
    def test_log_derived_incident_from_the_fleet_mutation_log_and_the_starved_overlap(self):
        """Lineage 3 gen 1's shape: two campaign boxes stopped inside the generation (an idle sweep), restored by
        two starts of other campaign boxes; the incident overlaps the night, and that overlap is the starved part.
        A stop of another campaign, or a failed start, changes nothing."""
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "runs" / "lineage-3"
            fleet = Path(td) / "fleet"
            (run / "gens" / "gen-1").mkdir(parents=True)
            fleet.mkdir()
            evs = [ev("2026-01-01T00:00:00Z", "lineage-started", gen=0),
                   ev("2026-01-01T02:00:00Z", "dream-started", gen=1, candidate="g1-a"),
                   ev("2026-01-01T04:00:00Z", "dream-finished", gen=1, candidate="g1-a")]
            (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
            (run / "lineage.log").write_text("2026-01-01T00:30:00Z gen 0 seed: dev objective 0.8\n")
            (run / "capacity.json").write_text(json.dumps({"campaign": "jh-l1", "planned_lanes": 48}))
            t = T.parse_ts("2026-01-01T01:00:00Z")
            muts = [{"ts": t, "op": "ec2 stop-instances", "ids": ["i-8"], "why": "controller-owned, campaign jh-l1", "rc": 0},
                    {"ts": t + 300, "op": "ec2 stop-instances", "ids": ["i-9"], "why": "controller-owned, campaign jh-l1", "rc": 0},
                    {"ts": t + 600, "op": "ec2 stop-instances", "ids": ["i-x"], "why": "controller-owned, campaign other", "rc": 0},
                    {"ts": t + 3 * 3600, "op": "ec2 start-instances", "ids": ["i-2"], "why": "controller-owned, campaign jh-l1", "rc": 254},
                    {"ts": t + 3 * 3600 + 10, "op": "ec2 start-instances", "ids": ["i-3"], "why": "controller-owned, campaign jh-l1", "rc": 0},
                    {"ts": t + 3 * 3600 + 20, "op": "ec2 start-instances", "ids": ["i-4"], "why": "controller-owned, campaign jh-l1", "rc": 0}]
            (fleet / "mutations.jsonl").write_text("".join(json.dumps(m) + "\n" for m in muts))
            (fleet / "state.json").write_text(json.dumps({"boxes": {"i-8": {"name": "jh-l1-8", "lanes": 6}, "i-9": {"name": "jh-l1-9", "lanes": 6}}}))
            with mock.patch.dict(os.environ, {"JH_FLEET_DIR": str(fleet)}):
                d = T.derive(T.Run(run))
            caps = [iv for iv in d["intervals"] if iv["stage"] == "capacity"]
            self.assertEqual(len(caps), 1)
            c = caps[0]
            self.assertEqual((c["provenance"], c["start"], c["end"], c["lanes_down"], c["boxes_down"], c["gen"]),
                             ("log", t, t + 3 * 3600 + 20, 12, ["jh-l1-8", "jh-l1-9"], 1))
            g1 = next(g for g in d["generations"] if g["gen"] == 1)
            self.assertEqual(len(g1["capacity"]), 1)
            self.assertEqual(g1["starved_by_stage"], {"night": 7200.0})
            self.assertNotIn("capacity", g1["by_stage"])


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
