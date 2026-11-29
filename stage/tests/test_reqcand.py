"""D134 item 5 (exam key required_candidate): stage/reqcand.py, the conformance row that verifies the frozen required
candidate's directory against its key (every SHA256SUMS line, the combined sha256, the insert file) and that its
generation tests it against the null (null_candidate, candidates_tested 1, era2_step reaches it). No key, no row
(lineages 1-11).

python3 -m unittest stage.tests.test_reqcand"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from stage import reqcand as RQ

REPO = Path(__file__).resolve().parents[2]
SECTIONS = {"a-section.md": "## A\n\nText.\n", "b-section.md": "- b: one.\n", "c-rule.md": "6. **C.** Rule.\n"}


def frozen(d: Path, sections: dict | None = None, insert: str = "- jane/x.md: a-section.md ...\n") -> str:
    sections = SECTIONS if sections is None else sections
    d.mkdir(parents=True, exist_ok=True)
    texts = {**sections, "INSERT.md": insert}
    for n, t in texts.items():
        (d / n).write_text(t)
    (d / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(t.encode()).hexdigest()}  {n}\n" for n, t in texts.items()))
    (d / "FROZEN.txt").write_text("FROZEN (test)\n")
    return hashlib.sha256("".join(texts.values()).encode()).hexdigest()


def exam(d: Path, sha: str, **kw) -> dict:
    return {"null_candidate": {"from_gen": 1}, "candidates_tested": 1, "era2_step": {"n": 4, "end_after_gen": 1},
            "required_candidate": {"gen": 1, "dir": str(d), "sha256": sha, "insert": "INSERT.md"}, **kw}


class NoKey(unittest.TestCase):
    def test_lineages_1_to_11_have_no_key_and_no_row(self):
        for p in sorted((REPO / "pack" / "exams").glob("lineage-*.json")):
            if int(p.stem.split("-")[1]) >= 12:   # lineage 12 carries the key (D134 item 5)
                continue
            e = json.loads(p.read_text())
            self.assertIsNone(RQ.key_of(e), p.name)
            self.assertEqual(RQ.problems(e), [], p.name)
            self.assertEqual(RQ.host_checks(e), [], p.name)


class Key(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name) / "candidate"
        self.sha = frozen(self.d)

    def tearDown(self):
        self.t.cleanup()

    def test_matching_directory_passes_and_the_row_says_so(self):
        e = exam(self.d, self.sha)
        self.assertEqual(RQ.problems(e), [])
        rows = RQ.host_checks(e)
        self.assertEqual(len(rows), 1)
        name, want, fn = rows[0]
        self.assertIn("required_candidate", name)
        self.assertEqual((want, fn()), ([], []))

    def test_relative_dir_is_under_jh_root(self):
        e = exam(Path("candidate"), self.sha)
        self.assertEqual(RQ.problems(e, root=self.t.name), [])
        self.assertEqual(RQ.cand_dir(e["required_candidate"], "/r"), Path("/r/candidate"))

    def test_sha_mismatch_and_changed_file_refuse(self):
        self.assertTrue(any("exam key says" in p for p in RQ.problems(exam(self.d, "0" * 64))))
        (self.d / "c-rule.md").write_text(SECTIONS["c-rule.md"] + " ")
        self.assertTrue(any("the frozen text changed" in p for p in RQ.problems(exam(self.d, self.sha))))

    def test_insert_must_be_frozen_and_dir_present(self):
        e = exam(self.d, self.sha)
        e["required_candidate"]["insert"] = "OTHER.md"
        self.assertTrue(any("not one of the frozen files" in p for p in RQ.problems(e)))
        self.assertTrue(any("is missing" in p for p in RQ.problems(exam(self.d / "nope", self.sha))))

    def test_rides_with_d122_and_a_lineage_that_reaches_it(self):
        self.assertTrue(any("no null candidate" in p for p in RQ.problems(exam(self.d, self.sha, null_candidate=None))))
        self.assertTrue(any("no null candidate" in p for p in RQ.problems(exam(self.d, self.sha, null_candidate={"from_gen": 2}))))
        self.assertTrue(any("want 1" in p for p in RQ.problems(exam(self.d, self.sha, candidates_tested=2))))
        e = exam(self.d, self.sha)
        e["required_candidate"]["gen"] = 2
        e["null_candidate"] = {"from_gen": 1}
        self.assertTrue(any("ends before it" in p for p in RQ.problems(e)))

    def test_malformed_key(self):
        good = exam(self.d, self.sha)["required_candidate"]
        for bad in (True, [], {**good, "gen": 0}, {**good, "gen": True}, {**good, "sha256": "x"}, {**good, "insert": "a/b"},
                    {**good, "label": "x"}, {**good, "dir": ""}):
            with self.subTest(bad=bad):
                self.assertEqual(len(RQ.problems({"required_candidate": bad})), 1)
                with self.assertRaises(ValueError):
                    RQ.key_of({"required_candidate": bad})


class RealCandidate(unittest.TestCase):
    D = Path("/data/jane-hegemon/research/L12/candidate")

    @unittest.skipUnless(D.is_dir(), "needs /data/jane-hegemon/research/L12/candidate (devbox only)")
    def test_the_frozen_l12_candidate_matches_its_combined_sha(self):
        sha, order, probs = RQ.combined(self.D)
        self.assertEqual(probs, [])
        self.assertEqual(order, ["crystallizer-section.md", "realtime-section.md", "realtime-rule.md", "INSERT.md"])
        self.assertEqual(sha, "39931767f69eee4fad0ebec3197ed993081a47994c28ca7066d3a557a2a9bece")


if __name__ == "__main__":
    unittest.main()
