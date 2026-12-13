"""D124 (Hegemon, Nov 24 20:11Z): no exam step of the driver admits a task an exam keeps out: `era2.withdrawn`, or an
`era2.reserve` entry out at or before the lineage. At the 9 -> 10 boundary lineage 9's held-out task (T943 in these
fixtures) was scored at the final, released into tasks/ with pool "ready", graduated, withdrawn to the reserve by the
cuts, and then re-admitted by the D52 ready-pool join (86f837c9). The pool, join and carry tests fail on the code
before D124 (main effce81b); the graduation test guards the path that already held (apply_cuts in rotate_graduation /
trim_first_time).

    timeout 300 python3 -m unittest scripts.tests.test_d124
"""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lineages as L  # noqa: E402

SPEC1 = {"conditions": ["nominal", "v:short"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:short": "isaac"},
         "family": 1}


def era2_exam(n: int, **era2) -> dict:
    """A minimal era-2 exam of lineage n: families 0 and 1, first-time target 3 each, one listed first-time task in
    family 1 (so family 1 needs 2 more from the pool)."""
    return {"era": 2, "families": [0, 1], "task": "P4a", "task_family": 0, "conditions": ["nominal"],
            "profiles": ["reg"], "reps": 2,
            "graduated": {"tasks": {"T533": {"conditions": ["nominal"], "profiles": ["reg"], "family": 0}}},
            "first_time": {"tasks": {"T946": dict(SPEC1)}, "dev_on_reps": [0]},
            "era2": {"targets": {"0": {"known": 7, "first_time": 3}, "1": {"known": 5, "first_time": 3}}, **era2}}


class Pool(unittest.TestCase):
    """The ready pool (lineages.py ready_pool) and its join (ft_enough) on a fake origin/main."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-d124-"))
        self.tasks = {t: {"id": t, "pool": "ready", "family": 1, "conditions": SPEC1["conditions"],
                          "profiles": SPEC1["profiles"], "backend": SPEC1["backend"], "setting": f"Room {t}: x"}
                      for t in ("T943", "T944", "T950", "T960")}
        self.exams: dict[int, dict] = {}
        d = L.Driver.__new__(L.Driver)
        d.w = types.SimpleNamespace(
            dry=False, now=lambda: 1_764_000_000,
            git=lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=" ".join(f"tasks/{t}" for t in self.tasks)),
            append=lambda p, s: None, write=lambda p, s: None, remove=lambda p: None)
        d.scratch_repo = lambda: Path("/nonexistent")
        d.show_main = self.show_main
        d.say = lambda *a, **k: None
        d.event = lambda *a, **k: None
        d.did = lambda *a, **k: None
        self.commits: list[tuple[str, dict]] = []

        def commit_push(msg, fn):
            repo = self.tmp / "repo"
            (repo / "pack/exams").mkdir(parents=True, exist_ok=True)
            fn(repo)
            self.commits.append((msg, json.loads(next((repo / "pack/exams").glob("*.json")).read_text())))
        d.commit_push = commit_push
        d.write_json_file = lambda repo, path, obj: (repo / path).write_text(json.dumps(obj))
        self.d = d
        self.patches = [mock.patch.object(L, "DRIVER_DIR", self.tmp / "driver"),
                        mock.patch.object(L, "run_dir", lambda n: self.tmp / f"lineage-{n}"),
                        mock.patch.object(L, "d83_admits", lambda tj, led: (True, "")),
                        mock.patch.object(L, "task_authored_for", lambda tj, led: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def show_main(self, path: str):
        if path.startswith("pack/exams/lineage-"):
            k = int(path.split("lineage-")[1].split(".")[0])
            return json.dumps(self.exams[k]) if k in self.exams else None
        if path.startswith("tasks/T") and path.endswith("/task.json"):
            t = path.split("/")[1]
            return json.dumps(self.tasks[t]) if t in self.tasks else None
        return "{}"

    def test_the_pool_never_offers_a_withdrawn_or_reserved_task(self):
        """exam n's withdrawn task (also in its reserve, out_at n), an earlier exam's reserve entry (out_at 9) and an
        earlier exam's withdrawn task never enter the pool; a reserve entry out after lineage n does not keep a task out;
        a plain ready task does join."""
        self.exams[9] = era2_exam(9, reserve={"T944": {"family": 1, "out_at": 9, "why": "D99 known cap"}},
                                  withdrawn={"T960": "withdrawn at lineage 9"})
        exam10 = era2_exam(10, withdrawn={"T943": "D99 note 24"},
                           reserve={"T943": {"family": 1, "out_at": 10, "why": "withdrawn: D99 note 24", "left": "graduated"}})
        pool = self.d.ready_pool(10, exam10)
        self.assertNotIn("T943", pool)
        self.assertNotIn("T944", pool)
        self.assertNotIn("T960", pool)
        self.assertEqual(sorted(pool), ["T950"])
        self.assertEqual(sorted(self.d.pool_kept_out), ["T943", "T944", "T960"])
        later = era2_exam(10, reserve={"T950": {"family": 1, "out_at": 11, "why": "a later lineage's rotation"}})
        self.assertIn("T950", self.d.ready_pool(10, later))   # out_at 11 > 10: not kept out of lineage 10

    def test_the_join_does_not_readmit_a_withdrawn_task(self):
        """The 9 -> 10 boundary as it ran: the graduation's cuts put T943 in era2.reserve (out_at 10); the only other
        family-1 ready task is a released held-out one; the D52 join must not commit T943 into first_time.tasks."""
        self.exams[9] = era2_exam(9)
        del self.tasks["T944"], self.tasks["T950"], self.tasks["T960"]
        merged = era2_exam(10, withdrawn={"T943": "D99 note 24"},
                           reserve={"T943": {"family": 1, "out_at": 10, "why": "withdrawn: D99 note 24", "left": "graduated"}})
        b: dict = {}
        out = self.d.ft_enough(9, 10, merged, carried={}, b=b)
        committed = [set(((e.get("first_time") or {}).get("tasks") or {})) | set(((e.get("first_time_carry") or {}).get("tasks") or {}))
                     for _, e in self.commits]
        self.assertFalse(any("T943" in c for c in committed), [m for m, _ in self.commits])
        self.assertNotIn("T943", ((out.get("first_time") or {}).get("tasks") or {}))
        self.assertNotIn("T943", ((out.get("first_time_carry") or {}).get("tasks") or {}))
        self.assertNotIn("pool", b)

    def test_a_carried_withdrawn_task_leaves_the_batch(self):
        """The carry paths (D50: a lineage without a first-time block; D44: never-scored held-out tasks) merge tasks into
        first_time.tasks before ft_enough: a withdrawn or reserved one leaves (committed), a reserve entry records it."""
        self.exams[9] = era2_exam(9)
        self.tasks.clear()
        merged = era2_exam(10, withdrawn={"T943": "D99 note 24"},
                           reserve={"T944": {"family": 1, "out_at": 10, "why": "D99 known cap"}})
        merged["first_time"]["tasks"].update({"T943": dict(SPEC1), "T944": dict(SPEC1)})
        merged["first_time_carry"] = {"tasks": {"T943": dict(SPEC1)}, "since_lineage": 10}
        out = self.d.ft_enough(9, 10, merged, carried={"T943": dict(SPEC1)}, b={})
        names = set(((out.get("first_time") or {}).get("tasks") or {})) | set(((out.get("first_time_carry") or {}).get("tasks") or {}))
        self.assertFalse(names & {"T943", "T944"}, names)
        self.assertEqual(out["era2"]["reserve"]["T943"]["out_at"], 10)
        self.assertTrue(any("T943" in m for m, _ in self.commits))
        for _, e in self.commits:
            self.assertNotIn("T943", (e.get("first_time") or {}).get("tasks") or {})

    def test_graduation_and_trim_keep_a_withdrawn_task_out(self):
        """The graduation path (scripts/era2.py rotate_graduation + trim_first_time, both through apply_cuts): a withdrawn
        graduating or carried task ends in era2.reserve, never in the known or first-time set."""
        E = L._e2mod()
        exam_m = era2_exam(9)
        exam_n = era2_exam(10, withdrawn={"T943": "D99 note 24"})
        merged = json.loads(json.dumps(exam_n))
        merged["graduated"]["tasks"]["T943"] = {**SPEC1, "was": "first-time held-out"}
        grad = {"graduated": {"tasks": {"T943": {**SPEC1, "was": "first-time held-out"}}}}
        rot, _ = E.rotate_graduation(exam_m, exam_n, merged, grad, 10)
        rot["first_time"]["tasks"]["T943"] = dict(SPEC1)   # as a carried task would be merged
        fin, _ = E.trim_first_time(exam_n, rot, 10)
        self.assertNotIn("T943", fin["graduated"]["tasks"])
        self.assertNotIn("T943", fin["first_time"]["tasks"])
        self.assertNotIn("T943", (fin.get("first_time_carry") or {}).get("tasks") or {})
        self.assertEqual(fin["era2"]["reserve"]["T943"]["out_at"], 10)

    def test_a_pre_final_graduation_plan_says_it_is_provisional(self):
        """The second hole (D124): lineage 10's boundary model of 17:19Z called graduation_plan(9) before lineage 9's final;
        it modelled the 4 held-out tasks as carried sealed, the final scored them and the boundary graduated them (84 more
        known cells, a released withdrawn task in the ready pool). A plan made before lineage m has ended says so loudly;
        at the boundary (ended.json) it does not."""
        import shutil
        from scripts.tests.test_graduation import drawn_exam2
        from stage.tests import ftfakes
        tasks = ftfakes.make_tasks(self.tmp / "pkgs", 6)
        exam_m = drawn_exam2(tasks)
        run = self.tmp / "lineage-2"
        run.mkdir()
        g = L.graduation_plan(2, exam_m, run)
        self.assertTrue(g["carry"])
        self.assertIn("PROVISIONAL", g.get("provisional", ""))
        self.assertIn("ready-pool join is not modelled", g["provisional"])
        (run / "ended.json").write_text("{}")
        g = L.graduation_plan(2, exam_m, run)
        self.assertTrue(g["carry"])
        self.assertNotIn("provisional", g)   # at the boundary: a real carry (no final), no caveat
        shutil.rmtree(self.tmp / "pkgs")

    def test_kept_out_helpers(self):
        e = era2_exam(10, withdrawn={"T1": "x"}, reserve={"T2": {"out_at": 10}, "T3": {"out_at": 11}, "T4": {}})
        self.assertEqual(sorted(L.exam_kept_out(e, 10)), ["T1", "T2", "T4"])
        self.assertEqual(L.exam_kept_out({}, 10), {})
        same, gone = L.drop_kept_out(era2_exam(10), 10)
        self.assertEqual(gone, {})


if __name__ == "__main__":
    unittest.main()
