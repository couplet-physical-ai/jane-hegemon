"""scripts/dossier_check.py (D133): the first-time leak check.

Synthetic cases (a throwaway exam, tasks dir and run dir) and, where the devbox has them, the real lineage-11 leak:
the gen-1 dossier, the voided and the deferred candidate (they must fire) and the seed, the null candidate and the
fixed diagnosis (they must not). The sealed case is planted IN MEMORY from the sealed packages read out of git
history; no sealed word is written, printed or put in an assertion message.

    timeout 600 python3 -m unittest scripts.tests.test_dossier_check
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import dossier_check as D  # noqa: E402

RUN11 = Path("/data/jane-hegemon/runs/lineage-11")
EXAM11 = REPO / "pack" / "exams" / "lineage-11.json"
VOIDED = "g1-189d7ae3b18e99b4"
DEFERRED = "g1-b8535f681b537c21"
NULL = "g1-9df0f27eba88b39c"
LEAK_GENS = re.compile(r"g[01]-")   # rounds/<round>: the generations up to the leak (gen 1)


def tid(n: int) -> str:
    return "T" + str(n)   # built at run time: no task id is written in this file


class Synthetic(unittest.TestCase):
    """A first-time dev task whose stop sentence is "the sprocket widget hangs crosswise on its spindle, a half
    notch off"; a known task that says "sprocket" and "half notch" too; a train log that holds "the widget" and
    "half notch" (allowed); a seed that says "spindle first" (allowed)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.ft, self.known = tid(901), tid(902)
        (t / "tasks" / "kit").mkdir(parents=True)
        for k, title, say in ((self.ft, "Hang the sprocket widget on the spindle",
                               "the sprocket widget hangs crosswise on its spindle, a half notch off"),
                              (self.known, "Put the sprocket gear in the tray", "the gear sits a half notch off")):
            d = t / "tasks" / k
            d.mkdir()
            (d / "task.json").write_text(json.dumps({"title": title, "goal": "done", "objects": ["a thing"],
                                                     "challenges": [{"condition": "v:crosswise", "what": say}],
                                                     "validation": {"dropped": "teacher notes the lab keeps"}}))
            (d / "routine.py").write_text(f"SAY = {say!r}\n\ndef f():\n    return StepResult(False, {say!r})\n")
        self.exam = t / "exam.json"
        self.exam.write_text(json.dumps({"first_time": {"dev": [self.ft]}, "graduated": {"tasks": {self.known: {}}}}))
        logs = t / "run" / "rounds" / "g0-x" / "night" / "workspace" / "shiftlogs" / "WO-1"
        logs.mkdir(parents=True)
        (logs / "shift.log").write_text("the widget was placed; a half notch turn was made\n")
        (t / "run" / "seed" / "skills").mkdir(parents=True)
        (t / "run" / "seed" / "skills" / "SKILL.md").write_text("Look at the spindle first.\n")
        self.run_dir = t / "run"
        os.environ["JH_TASKS_DIR"] = str(t / "tasks")
        self.ts = D.build(self.exam, self.run_dir, t / "cache", repo=t)

    def tearDown(self):
        os.environ.pop("JH_TASKS_DIR", None)
        self.tmp.cleanup()

    def test_paraphrase_fires(self):
        hits = self.ts.hits("x.md", "intro line\nwhen the item hangs crosswise on its spindle, turn it\n")
        self.assertEqual([(h["line"], h["task"]) for h in hits], [(2, "F1")])
        self.assertIn("hang crosswise", hits[0]["terms"])

    def test_skip_word_paraphrase_needs_company(self):
        # "sprocket ... spindle" alone (a skipped word, weak) does not fire; with a second term of the task it does
        self.assertEqual(self.ts.hits("x.md", "a sprocket on the spindle\n"), [])
        self.assertTrue(self.ts.hits("x.md", "a sprocket on the spindle; a widget on the spindle\n"))

    def test_allowed_by_train_logs_and_seed(self):
        self.assertEqual(self.ts.hits("x.md", "the widget, a half notch, the spindle first\n"), [])

    def test_ordinary_words_do_not_fire(self):
        self.assertEqual(self.ts.hits("x.md", "the routine stops; the item is off; retry the step\n"), [])

    def test_bookkeeping_fields_are_not_task_text(self):
        self.assertEqual(self.ts.hits("x.md", "the lab keeps teacher notes\n"), [])

    def test_known_task_text_alone_does_not_allow(self):
        ts = D.build(self.exam, None, None, repo=Path(self.tmp.name))   # no run dir: no train logs, no seed
        self.assertTrue(ts.hits("x.md", "a half notch off\n"))

    def test_scenario_ids(self):
        # a known scenario id in a dev table is blanked; the first-time task's own id is a hit (masked)
        self.assertEqual(self.ts.hits("x.md", f"| {self.known}/v:crosswise/hard | 6 | 1.00 |\n"), [])
        h = self.ts.hits("x.md", f"| {self.ft}/v:crosswise/hard | 6 |\n")
        self.assertEqual([x["line"] for x in h], [1])
        self.assertNotIn(self.ft, json.dumps(h))

    def test_sealed_hit_names_nothing(self):
        ts = D.build(self.exam, self.run_dir, None, repo=Path(self.tmp.name),
                     sealed_extra=["the cobalt flange rests sideways inside the hopper"])
        hits = ts.hits("x.md", "ok\nnote: the cobalt flange rests sideways\n")
        self.assertEqual(hits, [{"path": "x.md", "line": 2, "kind": "sealed"}])

    def test_cli_exit_codes(self):
        t = Path(self.tmp.name)
        clean, dirty = t / "clean.md", t / "dirty.md"
        clean.write_text("nothing here\n")
        dirty.write_text("it hangs crosswise on its spindle\n")
        base = ["--exam", str(self.exam), "--run", str(self.run_dir)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(D.main(base + [str(clean)]), 0)
            self.assertEqual(D.main(base + [str(dirty)]), 3)
            self.assertEqual(D.main(base + [str(t / "missing.md")]), 1)
            self.assertEqual(D.main(["--exam", str(t / "nope.json"), str(clean)]), 1)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(D.main(base + ["--json", str(dirty)]), 3)
        self.assertEqual(json.loads(out.getvalue())["hits"][0]["task"], "F1")

    def test_candidate_json_label_and_rationale(self):
        c = Path(self.tmp.name) / "cand"
        c.mkdir()
        (c / "candidate.json").write_text(json.dumps({"id": "g1-x", "label": "fix-it",
                                                      "rationale": "Turn it when it hangs crosswise on its spindle."}))
        hits = [h for n, txt in D.inputs([str(c)]) for h in self.ts.hits(n, txt)]
        self.assertEqual(len(hits), 1)


@unittest.skipUnless(RUN11.is_dir() and (RUN11 / "gens" / "gen-1" / "dossier.md").exists()
                     and D.sealed_ids_of("pack/exams/lineage-11.json", set(), REPO)[1], "needs the devbox's lineage-11 run")
class Lineage11Leak(unittest.TestCase):
    ts: D.TermSet

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ.pop("JH_TASKS_DIR", None)
        # The allowed side as it stood when the leak's candidates were drafted and queued: the train logs of the
        # rounds of generations 0 and 1. Lineage 11 ran on into generation 2 after these cases were written, and the
        # check allows by design any term in ANY round's train logs (in Jane's reach from then on), so against the
        # whole run a term of a leaked line that a generation-2 train log happens to hold no longer counts.
        every = D.train_sets
        with mock.patch.object(D, "train_sets", lambda run: [p for p in every(run) if LEAK_GENS.match(p.parts[-4])]):
            cls.ts = D.build(EXAM11, RUN11, Path(cls.tmp.name) / "cache")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def lines(self, path: Path) -> set[int]:
        return {h["line"] for n, t in D.inputs([str(path)]) for h in self.ts.hits(n, t)}

    def test_term_set(self):
        s = self.ts.stats
        self.assertEqual((s["dev_tasks"], s["sealed_tasks"]), (9, 7))
        self.assertGreater(s["train_sets"], 0)

    def test_fires_on_the_dossier_at_the_leak_only(self):
        self.assertEqual(self.lines(RUN11 / "gens" / "gen-1" / "dossier.md"), {1291, 1292})

    def test_fires_on_the_voided_candidate(self):
        self.assertEqual(self.lines(RUN11 / "gens" / "gen-1" / "cands" / VOIDED / "skills" / "crystallizer" / "SKILL.md"), {230})

    def test_fires_on_the_deferred_candidate(self):
        got = self.lines(RUN11 / "gens" / "gen-1" / "cands" / DEFERRED / "skills" / "crystallizer" / "SKILL.md")
        self.assertIn(262, got)
        self.assertEqual(got, {261, 262})

    def test_quarter_turn_alone_fires(self):
        self.assertTrue(self.ts.hits("x.md", "turn the box a quarter turn first\n"))

    def test_clean_seed_null_and_fixed_diagnosis(self):
        for p in (RUN11 / "seed", RUN11 / "gens" / "gen-1" / "cands" / NULL, REPO / "lineages" / "diagnosis.md"):
            self.assertEqual(self.lines(p), set(), str(p))

    def test_planted_sealed_phrase(self):
        """A sealed task's own phrase, built in memory from its package (never written or printed), fires as a
        sealed hit that carries no word of it."""
        dev = set(json.loads(EXAM11.read_text())["first_time"]["dev"])
        pkgs = D.sealed_packages("pack/exams/lineage-11.json", dev, REPO)
        self.assertEqual(len(pkgs), 7)
        planted = None
        for tj, rt in pkgs:
            for text in D.task_text(tj, rt):
                for c in D.clauses(text):
                    ws = [w for w, _, _ in c]
                    for i in range(len(ws) - 2):
                        g = ws[i:i + 3]
                        if all(D.stem(w) == w for w in g) and any(" ".join(g) in s for s in self.ts.sealed) \
                                and not any(" ".join(g) in d for d in self.ts.dev.values()):
                            planted = " ".join(g)
                            break
                    if planted:
                        break
                if planted:
                    break
            if planted:
                break
        self.assertTrue(planted is not None, "no sealed 3-gram to plant")
        hits = self.ts.hits("planted.md", "a clean first line\nthe night saw " + str(planted) + " today\n")
        sealed = [h for h in hits if h["kind"] == "sealed"]
        self.assertTrue(sealed and sealed[0]["line"] == 2, "the planted sealed phrase did not fire")
        self.assertTrue(all(set(h) == {"path", "line", "kind"} for h in sealed), "a sealed hit carries more than a location")


if __name__ == "__main__":
    unittest.main()
