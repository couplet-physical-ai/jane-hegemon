"""stage/neverheld.py prints COUNTS ONLY (D132 rule 1 + its 16:59Z correction, register entry D132-freezelog):
scripts/freeze.sh sends its output to runs/lineage-N/freeze.log (the driver copies that log's tail into BLOCKED), so no
first-time task id (dev, about-to-be-sealed, or a carried never-scored held-out one) may appear in it. The per-task
table goes only to --private FILE (mode 0600, never under ROOT/runs). Exit codes and verdicts are unchanged.
Synthetic ids only (T99xx); no real exam, run dir or sealed file is read."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import neverheld as NH

REPO = Path(__file__).resolve().parents[2]
IDS = ("T9901", "T9902", "T9903", "T9904")
ID_RE = re.compile(r"T99\d\d")


def hist(k_exams: dict[int, list]):
    """exam_history stand-in: {k: [(commit, subject, exam), ...]}."""
    return lambda _repo, k: tuple(k_exams.get(k, ()))


class Printing(unittest.TestCase):
    def setUp(self):
        NH.exam_history.cache_clear()
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        (self.d / "runs").mkdir()
        # lineage 12's exam: two dev / to-be-sealed first-time tasks, one carried
        self.exam = self.d / "lineage-12.json"
        self.exam.write_text(json.dumps({"first_time": {"tasks": {IDS[0]: {}, IDS[1]: {}, IDS[2]: {}}},
                                         "first_time_carry": {"tasks": {IDS[3]: {}}}}))

    def run_main(self, argv, history):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(NH, "exam_history", hist(history)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = NH.main(argv)
            except SystemExit as e:   # argparse errors
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def argv(self, *extra):
        return ["--exam", str(self.exam), "--lineage", "12", "--root", str(self.d), "--repo", str(self.d), *extra]

    # lineage 10 knew IDS[0] (graduated): a HIT; IDS[1] listed first-time in 11 with no final ... lineage 11 has not
    # ended (no run dir): "run dir absent" -> carried by the 11 -> 12 boundary (D44): not held
    HELD_HISTORY = {10: [("aaaaaaaa", "lineage 10 exam", {"graduated": {"tasks": {IDS[0]: {}}}})],
                    11: [("bbbbbbbb", "lineage 11 exam", {"first_time": {"tasks": {IDS[1]: {}}}})]}

    def test_hit_refuses_exit_2_with_counts_and_no_id(self):
        rc, out, err = self.run_main(self.argv(), self.HELD_HISTORY)
        self.assertEqual(rc, 2)
        self.assertIsNone(ID_RE.search(out + err), out + err)
        self.assertEqual(out.splitlines(), ["never-held check, lineage 12 (counts only, no id: D132):",
                                            "  4 first-time task(s): never held 2, carried, never scored 1, HELD 1"])
        self.assertIn("refused: 1 first-time task(s) held by an earlier lineage (ids not printed", err)

    def test_verdicts_unchanged(self):
        with mock.patch.object(NH, "exam_history", hist(self.HELD_HISTORY)):
            v = NH.verdicts(list(IDS), 12, self.d, self.d / "runs")
        self.assertEqual({t: r["verdict"] for t, r in v.items()},
                         {IDS[0]: "HELD", IDS[1]: "carried, never scored", IDS[2]: "never held", IDS[3]: "never held"})
        self.assertIn("known (graduated) in lineage 10 (aaaaaaaa)", v[IDS[0]]["where"])

    def test_pass_exit_0_no_id(self):
        rc, out, err = self.run_main(self.argv(), {})
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertIsNone(ID_RE.search(out), out)
        self.assertIn("never held 4, carried, never scored 0, HELD 0", out)

    def test_run_dir_witness_hit_names_no_id(self):
        """A run-dir witness (runs/lineage-K/heldout/tasks/<TID>) is a hit; its path carries the id: not printed."""
        (self.d / "runs" / "lineage-9" / "heldout" / "tasks" / IDS[2]).mkdir(parents=True)
        rc, out, err = self.run_main(self.argv(), {})
        self.assertEqual(rc, 2)
        self.assertIsNone(ID_RE.search(out + err), out + err)
        self.assertIn("HELD 1", out)

    def test_json_is_counts_only(self):
        rc, out, _err = self.run_main(self.argv("--json"), self.HELD_HISTORY)
        self.assertEqual(rc, 2)
        self.assertIsNone(ID_RE.search(out), out)
        self.assertEqual(json.loads(out), {"lineage": 12, "first_time": 4,
                                           "counts": {"never held": 2, "carried, never scored": 1, "HELD": 1}})

    def test_private_file_0600_has_the_table(self):
        p = self.d / "private" / "nh.json"
        p.parent.mkdir()
        p.write_text("old")
        os.chmod(p, 0o644)   # an existing file is narrowed to 0600 before it is written
        rc, out, err = self.run_main(self.argv("--private", str(p)), self.HELD_HISTORY)
        self.assertEqual(rc, 2)
        self.assertIsNone(ID_RE.search(out + err), out + err)
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        j = json.loads(p.read_text())
        self.assertEqual(j["lineage"], 12)
        self.assertTrue(j["verdicts"][IDS[0]]["held"])
        self.assertEqual(sorted(j["verdicts"]), sorted(IDS))
        self.assertIn(f"per-task table (ids): {p} (mode 0600)", out)
        q = self.d / "fresh.json"
        self.assertEqual(self.run_main(self.argv("--private", str(q)), {})[0], 0)
        self.assertEqual(stat.S_IMODE(q.stat().st_mode), 0o600)

    def test_private_never_under_runs(self):
        p = self.d / "runs" / "lineage-12" / "nh.json"
        p.parent.mkdir(parents=True)
        rc, _out, err = self.run_main(self.argv("--private", str(p)), self.HELD_HISTORY)
        self.assertEqual(rc, 2)
        self.assertFalse(p.exists())
        self.assertIn("never under ROOT/runs", err)
        self.assertIsNone(ID_RE.search(err), err)

    def test_history_error_still_refuses(self):
        def boom(_repo, _k):
            raise RuntimeError("git log pack/exams/lineage-1.json: fatal")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(NH, "exam_history", boom), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            self.assertEqual(NH.main(self.argv()), 2)
        self.assertIn("refused: never-held check could not read the exam history", err.getvalue())

    def test_below_lineage_11_not_applied(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(NH.main(["--exam", str(self.exam), "--lineage", "10"]), 0)
        self.assertIn("not applied", out.getvalue())

    def test_table_is_counts_only(self):
        """table() is what any log may carry: no id (the register's D132-freezelog proof calls it with T123)."""
        v = {"T123": {"verdict": "never held", "where": []}, IDS[0]: {"held": True, "verdict": "HELD",
                                                                     "where": [f"runs/lineage-9/heldout/tasks/{IDS[0]}"]}}
        s = "\n".join(NH.table(v))
        self.assertIsNone(re.search(r"T[0-9]{3}", s), s)
        self.assertEqual(NH.table(v), ["  2 first-time task(s): never held 1, carried, never scored 0, HELD 1"])

    def test_table_ids_only_for_era2_plan(self):
        """scripts/era2.py plan's own report (pre-draw, Hegemon's write worktree, not a run-dir log) asks for
        table_ids(): per task, with the id, as before."""
        v = {IDS[0]: {"held": True, "verdict": "HELD", "where": ["x"]}}
        self.assertEqual(NH.table_ids(v), [f"  {IDS[0]}: HELD: x"])
        from scripts import era2 as E2
        r = {"step": 4, "lineage": 12, "from": 11, "families": [5], "known_cap": 1, "ft_split": {}, "shortfall": None,
             "never_held": v}
        self.assertIn(f"    {IDS[0]}: HELD: x", E2.text_report(r).splitlines())

    def test_freeze_sh_calls_it_without_private_or_json(self):
        """The freeze's call (scripts/freeze.sh) writes no id anywhere: no --private, no per-task --json."""
        sh = (REPO / "scripts" / "freeze.sh").read_text()
        calls = [x for x in sh.splitlines() if "stage.neverheld" in x and "python3" in x]
        self.assertEqual(len(calls), 1, calls)
        self.assertNotIn("--private", calls[0])
        self.assertNotIn("--json", calls[0])


@unittest.skipUnless(shutil.which("git"), "needs git")
class RealGitHistory(unittest.TestCase):
    """End to end on a throwaway git repo (exam history read by git, as at the freeze), subprocess like freeze.sh."""

    def test_freeze_style_call_prints_no_id(self):
        NH.exam_history.cache_clear()
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(d)}
            ex = d / "repo" / "pack" / "exams"
            ex.mkdir(parents=True)
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q"], cwd=d / "repo", check=True, timeout=60, env=env)
            for k in range(1, 12):
                body = {"graduated": {"tasks": {IDS[0]: {}}}} if k == 10 else {}
                (ex / f"lineage-{k}.json").write_text(json.dumps(body))
            subprocess.run(git + ["add", "-A"], cwd=d / "repo", check=True, timeout=60, env=env)
            subprocess.run(git + ["commit", "-qm", "exams"], cwd=d / "repo", check=True, timeout=60, env=env)
            exam = d / "lineage-12.json"
            exam.write_text(json.dumps({"first_time": {"tasks": {IDS[0]: {}, IDS[2]: {}}}}))
            (d / "root" / "runs").mkdir(parents=True)
            r = subprocess.run(["python3", "-m", "stage.neverheld", "--exam", str(exam), "--lineage", "12",
                                "--root", str(d / "root"), "--repo", str(d / "repo")],
                               cwd=REPO, capture_output=True, text=True, timeout=300, env=env)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIsNone(ID_RE.search(r.stdout + r.stderr), r.stdout + r.stderr)
            self.assertIn("never held 1, carried, never scored 0, HELD 1", r.stdout)

    def test_multihop_d44_carry_never_scored_passes_and_gap_fails(self):
        NH.exam_history.cache_clear()
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(d)}
            ex = d / "repo" / "pack" / "exams"
            ex.mkdir(parents=True)
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
            subprocess.run(["git", "init", "-q"], cwd=d / "repo", check=True, timeout=60, env=env)
            # L10: IDS[0] & IDS[1] listed first_time (no final).
            (ex / "lineage-10.json").write_text(json.dumps({"first_time": {"tasks": {IDS[0]: {}, IDS[1]: {}}}}))
            subprocess.run(git + ["add", "-A"], cwd=d / "repo", check=True, timeout=60, env=env)
            subprocess.run(git + ["commit", "-qm", "L10 exam"], cwd=d / "repo", check=True, timeout=60, env=env)
            # L11: D44 carries IDS[0] in first_time_carry (IDS[1] NOT carried -> gap!).
            (ex / "lineage-11.json").write_text(json.dumps({"first_time_carry": {"tasks": {IDS[0]: {}}}}))
            subprocess.run(git + ["add", "-A"], cwd=d / "repo", check=True, timeout=60, env=env)
            subprocess.run(git + ["commit", "-qm", "1 never-scored held-out task(s) carried as first-time (D44)"],
                           cwd=d / "repo", check=True, timeout=60, env=env)
            # L12: both IDS[0] and IDS[1] listed first_time (no final).
            (ex / "lineage-12.json").write_text(json.dumps({"first_time": {"tasks": {IDS[0]: {}, IDS[1]: {}}}}))
            subprocess.run(git + ["add", "-A"], cwd=d / "repo", check=True, timeout=60, env=env)
            subprocess.run(git + ["commit", "-qm", "L12 exam"], cwd=d / "repo", check=True, timeout=60, env=env)
            for k in (10, 12):
                rd = d / "root" / "runs" / f"lineage-{k}"
                rd.mkdir(parents=True)
                (rd / "ended.json").write_text(json.dumps({"first_time": {"f_heldout": None}}))
            v = NH.verdicts([IDS[0], IDS[1]], 13, d / "repo", d / "root" / "runs")
            self.assertFalse(v[IDS[0]]["held"], v[IDS[0]])
            self.assertEqual(v[IDS[0]]["verdict"], "carried, never scored")
            self.assertTrue(v[IDS[1]]["held"], v[IDS[1]])
            self.assertEqual(v[IDS[1]]["verdict"], "HELD")


if __name__ == "__main__":
    unittest.main()
