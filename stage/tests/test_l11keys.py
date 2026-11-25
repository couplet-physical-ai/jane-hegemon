"""jh-l11-keycheck (Nov 25): stage/l11keys.py value checks. A lineage-11 exam is refused at conformance (and so at the
freeze) when a key holds a value the code would not read as written: night_counts' names (stage/round.py arm_nights reads
champion_g0, candidate, null), night_gate (pack/nightgate.ts nightGateFor), the lean sigma_n floor (D122 item 3),
night.resume_once (night/resume.py check_key, D125), candidates_tested 1, the regression allowance, from_gen and
champion_repeat.gate. The counts are checked for consistency, not one count (Hegemon 07:21Z: 12 / 14 or 14 / 16).

python3 -m unittest stage.tests.test_l11keys"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from unittest import mock

from stage import l11keys as LK

REPO = Path(__file__).resolve().parents[2]


def l11(n: int, min_baseline: int, min_candidate: int, sigma_n: float = 0.021, known_reps: int = 3) -> dict:
    """A lineage-11 key set: n candidate nights against n stored + 2 null (lean dev reps 3 unless said)."""
    return {
        "candidates_tested": 1,
        "night_counts": {"champion_g0": n, "candidate": n, "null": 2},
        "night_gate": {"sigma_n": sigma_n, "repeat_nights": "all", "min_baseline_nights": min_baseline,
                       "min_candidate_nights": min_candidate, "drift_void": False, "from_gen": 1},
        "champion_repeat": {"gate": True, "from_gen": 1, "lanes": "paired"},
        "null_candidate": {"from_gen": 1},
        "night": {"resume_once": {"min_last_wins": 5, "min_left_min": 30}},
        "shared_claims": {"stale_s": 600},
        "regression_gate": {"max_lost_per_28": 3},
        "dev_reps": {"default": known_reps, "regression": {"reps": 1, "scenarios": ["P4a/nominal/reg"]}},
    }


def all_rows(exam: dict) -> list[str]:
    """Every problem the conformance rows of l11keys report (the D122 key-set row and the from_gen row)."""
    out: list[str] = []
    for _name, want, fn in LK.host_checks(exam):
        if want == []:
            out += fn()
    return out


def with_(exam: dict, path: str, value) -> dict:
    """A copy of exam with dotted `path` set to value (value LK.DROP: the key removed)."""
    ex = copy.deepcopy(exam)
    *head, last = path.split(".")
    d = ex
    for k in head:
        d = d[k]
    if value is DROP:
        d.pop(last, None)
    else:
        d[last] = value
    return ex


DROP = object()


class PassingSets(unittest.TestCase):
    def test_12_12_2(self):
        ex = l11(12, 12, 10)
        self.assertEqual(LK.key_set_problems(ex), [])
        self.assertEqual(all_rows(ex), [])

    def test_14_14_2(self):
        ex = l11(14, 14, 12)
        self.assertEqual(LK.key_set_problems(ex), [])
        self.assertEqual(all_rows(ex), [])

    def test_full_reps_floor_020(self):
        self.assertEqual(all_rows(l11(12, 12, 10, sigma_n=0.020, known_reps=6)), [])

    def test_round_reads_the_counts(self):
        """The mirror: stage/round.py arm_nights reads exactly these names (and stops on 'champion')."""
        from stage import round as R  # noqa: PLC0415
        for n in (12, 14):
            ex = l11(n, n, n - 2)
            with mock.patch.object(R, "EXAM", ex), mock.patch.object(R, "null_round", lambda run, cid: cid == "g1-null"):
                self.assertEqual([R.arm_nights(Path("/nonexistent"), c) for c in ("g0-seed", "g1-abc", "g1-null")], [n, n, 2])
        bad = with_(l11(12, 12, 10), "night_counts", {"champion": 12, "candidate": 12, "null": 2})
        with mock.patch.object(R, "EXAM", bad), mock.patch.object(R, "null_round", lambda run, cid: False):
            with self.assertRaises(SystemExit):
                R.arm_nights(Path("/nonexistent"), "g0-seed")

    def test_lineages_1_to_10_untouched(self):
        for f in [REPO / "pack" / "exam.json"] + [REPO / "pack" / "exams" / f"lineage-{n}.json" for n in range(2, 11)]:
            ex = json.loads(f.read_text())
            self.assertEqual((LK.value_problems(ex), LK.key_set_problems(ex), LK.host_checks(ex)), ([], [], []), f.name)


class Refusals(unittest.TestCase):
    """One refusal per check; each message names the key."""

    def refused(self, ex: dict, needle: str):
        probs = all_rows(ex)
        self.assertTrue([p for p in probs if needle in p], f"{needle!r} not in {probs}")

    # 1. night_counts
    def test_champion_key(self):
        ex = with_(l11(12, 12, 10), "night_counts", {"champion": 12, "candidate": 12, "null": 2})
        self.refused(ex, "night_counts.champion: the code reads champion_g0")
        self.refused(ex, "night_counts.champion_g0 missing")

    def test_unknown_count_key(self):
        self.refused(with_(l11(12, 12, 10), "night_counts.baseline", 14), "night_counts.baseline: the code reads only")

    def test_counts_not_object(self):
        self.refused(with_(l11(12, 12, 10), "night_counts", [12, 12, 2]), "night_counts [12, 12, 2]: want an object")

    def test_counts_positive_integers(self):
        for v in (0, -1, 12.0, "12", True, None):
            self.refused(with_(l11(12, 12, 10), "night_counts.null", v), "night_counts.null")
            self.refused(with_(l11(12, 12, 10), "night_counts.candidate", v), "night_counts.candidate")

    def test_candidate_equals_champion_g0(self):
        self.refused(with_(l11(12, 12, 10), "night_counts.champion_g0", 10),
                     "night_counts.candidate 12 != night_counts.champion_g0 10")

    def test_candidate_range(self):
        for n in (9, 16):
            ex = with_(with_(l11(12, 10, 8), "night_counts.candidate", n), "night_counts.champion_g0", n)
            self.refused(ex, f"night_counts.candidate {n}: want 10 to 14")

    def test_null_two(self):
        self.refused(with_(l11(12, 12, 10), "night_counts.null", 3), "night_counts.null 3: want 2")

    # 2. night_gate
    def test_sigma_n_range(self):
        for v in (0.014, 0.051, "0.021", True, None):
            self.refused(with_(l11(12, 12, 10), "night_gate.sigma_n", v), "night_gate.sigma_n")

    def test_repeat_nights(self):
        for v in (DROP, 0, "some", 1.5):
            self.refused(with_(l11(12, 12, 10), "night_gate.repeat_nights", v), "night_gate.repeat_nights")
        self.assertEqual(all_rows(with_(l11(12, 12, 10), "night_gate.repeat_nights", 2)), [])   # the code takes k >= 1

    def test_min_nights_stated_positive(self):
        for k in ("min_baseline_nights", "min_candidate_nights"):
            for v in (DROP, 0, 10.5):
                self.refused(with_(l11(12, 12, 10), f"night_gate.{k}", v), f"night_gate.{k}")

    def test_min_baseline_le_baseline(self):
        self.refused(l11(12, 15, 10), "night_gate.min_baseline_nights 15: want <= champion_g0 + null = 14")
        self.assertEqual(all_rows(l11(12, 14, 10)), [])
        self.refused(l11(14, 17, 12), "night_gate.min_baseline_nights 17: want <= champion_g0 + null = 16")

    def test_min_candidate_le_candidate(self):
        self.refused(l11(12, 12, 13), "night_gate.min_candidate_nights 13: want <= candidate = 12")
        self.assertEqual(all_rows(l11(12, 12, 12)), [])

    def test_from_gen(self):
        self.refused(with_(l11(12, 12, 10), "night_gate.from_gen", 0), "night_gate.from_gen 0: want an integer >= 1")

    def test_drift_void_bool(self):
        self.refused(with_(l11(12, 12, 10), "night_gate.drift_void", "false"), "night_gate.drift_void 'false'")
        self.refused(with_(l11(12, 12, 10), "night_gate.drift_void", True), "night_gate.drift_void true needs")
        ok = with_(with_(l11(12, 12, 10), "night_gate.drift_void", True), "night_gate.max_baseline_drift", 0.01)
        self.assertEqual(all_rows(ok), [])
        self.assertEqual(all_rows(with_(l11(12, 12, 10), "night_gate.drift_void", DROP)), [])   # absent: false

    def test_unknown_gate_key(self):
        self.refused(with_(l11(12, 12, 10), "night_gate.min_baseline", 12), "night_gate.min_baseline: not read by the code")

    # 3. the lean floor
    def test_lean_floor(self):
        self.refused(l11(12, 12, 10, sigma_n=0.020, known_reps=3), "night_gate.sigma_n 0.02: want >= 0.021")
        self.refused(l11(12, 12, 10, sigma_n=0.019, known_reps=6), "night_gate.sigma_n 0.019: want >= 0.02")
        no_reps = with_(l11(12, 12, 10, sigma_n=0.020), "dev_reps", DROP)
        self.refused(no_reps, "want >= 0.021")   # known reps unreadable: the lean floor

    # 4. resume_once, candidates_tested, regression allowance, null / repeat from_gen, repeat gate
    def test_resume_once(self):
        self.refused(with_(l11(12, 12, 10), "night.resume_once.min_last_wins", 0), "night.resume_once.min_last_wins 0")
        for v in (0, 30.5, "30", -5):
            self.refused(with_(l11(12, 12, 10), "night.resume_once.min_left_min", v), "night.resume_once")
        self.refused(with_(l11(12, 12, 10), "night.resume_once.min_last_wins", "5"), "night.resume_once")

    def test_candidates_tested(self):
        for v in (2, 0, "1", True):
            self.refused(with_(l11(12, 12, 10), "candidates_tested", v), "candidates_tested")

    def test_max_lost_per_28(self):
        self.refused(with_(l11(12, 12, 10), "regression_gate.max_lost_per_28", 2), "regression_gate.max_lost_per_28 2")

    def test_null_from_gen(self):
        self.refused(with_(l11(12, 12, 10), "null_candidate.from_gen", 0), "null_candidate.from_gen 0")

    def test_repeat_gate_and_from_gen(self):
        for v in ("yes", 1, False, DROP):
            self.refused(with_(l11(12, 12, 10), "champion_repeat.gate", v), "champion_repeat.gate")
        self.refused(with_(l11(12, 12, 10), "champion_repeat.from_gen", 0), "champion_repeat.from_gen 0")


if __name__ == "__main__":
    unittest.main()
