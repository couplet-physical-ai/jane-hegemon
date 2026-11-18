"""D44 at the lineage boundary (scripts/lineages.py), with fake lineages: graduation of a lineage's first-time tasks
into the next lineage's known set (fresh (task, seed) offsets), the carry of never-scored held-out tasks, the ready pool
(D52: tasks with "pool": "ready" join the next lineage's batch at the boundary), the start without a first-time block
when there are fewer than 4 (no holds, ever; the tasks carry over), and the F headline (FIRST-TIME.md row, STATUS).

    timeout 300 python3 -m unittest scripts.tests.test_graduation
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from scripts.tests.test_lineages import EXAM2, L, World_, git, stop_json
from stage import firsttime as FT
from stage.tests import ftfakes

FT_TABLE = """# First-time score across lineages

| lineage | first-time tasks (dev / held-out) | F dev, gen 0 (seed) | F dev, final champion | F held-out, final | target line | note |
|---|---|---|---|---|---|---|
| 1 | none | | | | | |
| 2 | pending (authoring, Nov 18) | | | | ≥ +0.10 over gen 0 | |
| 3 | | | | | | |
"""


def drawn_exam2(tasks: dict) -> dict:
    """Lineage 2's exam as if it had carried a drawn first_time block (T901-T904 dev, two sealed held-out, R 4)."""
    e = json.loads(json.dumps(EXAM2))
    dev = ["T901", "T902", "T903", "T904"]
    e["first_time"] = {**ftfakes.ft_block({t: tasks[t] for t in dev}), "dev": dev, "reps": 4, "heldout_reps": 4,
                       "heldout_tokens_file": "vault/digests/lineage-2.ft-tokens.json",
                       "split_draw": {"n": 6, "heldout": 2, "dev": 4, "seed_sha256": "ab" * 32, "vault": "x/y"},
                       "plan": {"R": 4, "tol_k": 0.03, "tol_f": 0.07, "tol_k_heldout": 0.03, "tol_f_heldout": 0.1}}
    return e


def ftrun(s: str, rep: int, score: float, part: str) -> dict:
    return {"scenarioId": s, "rep": rep, "runId": f"{s}#{rep}", "score": score, "valid": True, "part": part}


class Graduation(World_):
    def setUp(self):
        super().setUp()
        self.tasks = ftfakes.make_tasks(self.tmp / "pkgs", 6)
        e2 = drawn_exam2(self.tasks)
        repo = self.tmp / "seedrepo"
        (repo / "pack/exams/lineage-2.json").write_text(json.dumps(e2, indent=1) + "\n")
        (repo / "lineages/FIRST-TIME.md").write_text(FT_TABLE)
        for t in e2["first_time"]["dev"]:
            shutil.copytree(self.tmp / "pkgs" / t, repo / "tasks" / t)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "lineage 2 with a drawn first-time block")
        git(repo, "push", "-q", "origin", "main")
        git(self.live, "pull", "-q", "origin", "main")
        self.e2 = e2
        ev = self.r2 / "evals"
        ev.mkdir()
        (ev / "g0-dev.json").write_text(json.dumps([ftrun("P4a/nominal/reg", 0, 1, "known"),
                                                    ftrun("T901/nominal/reg", 0, 0, "first_time"),
                                                    ftrun("T902/nominal/reg", 0, 1, "first_time")]))
        st = json.loads((self.r2 / "state.json").read_text())
        st["championRuns"] = [ftrun("T901/nominal/reg", 0, 1, "first_time"), ftrun("T902/nominal/reg", 0, 1, "first_time")]
        (self.r2 / "state.json").write_text(json.dumps(st))
        self.carried = []
        w = self.w

        def carry(m, stage):
            for t in ("T905", "T906"):
                shutil.copytree(self.tmp / "pkgs" / t, stage / "tasks" / t)
            (stage / "digests").mkdir(parents=True, exist_ok=True)
            (stage / "digests" / f"lineage-{m}.ft.json").write_text('{"releases": [{"kind": "carried"}]}\n')
            self.carried.append(m)
            return ["T905", "T906"]
        w.vault_ft_carry = carry

    def end_with(self, reason: str):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json(reason, 4))

    def test_plan_offsets_and_merge(self):
        rm = self.r2
        rel = rm / "heldout" / "tasks"
        shutil.copytree(self.tmp / "pkgs" / "T905", rel / "T905")
        (rm / "vault-ft-release.json").write_text("{}")
        g = L.graduation_plan(2, self.e2, rm)
        t = g["graduated"]["tasks"]
        self.assertEqual(sorted(t), ["T901", "T902", "T903", "T904", "T905"])
        self.assertEqual(t["T901"]["offsets"], {"dev": [4, 7], "guard": [0, 3], "train": [0, 1]})   # dev reps 4 (lineage 2)
        self.assertEqual(t["T905"]["offsets"]["dev"], [0, 3])          # scored held-out: the dev range was never used
        self.assertFalse(g["carry"])
        e3 = L.merge_graduation(L.generated_exam(2, 3, self.e2, 0), g, {}, self.e2)
        self.assertNotIn("first_time", e3)                               # lineage 2's draw is not lineage 3's
        cells = FT.graduated_cells(e3, "dev", FT.graduated_scenarios(e3), lambda s: 4)
        old = FT.keyed_seeds(FT.dev_off_cells(self.e2))
        self.assertFalse(FT.keyed_seeds(cells) & old)                  # fresh (task, seed) layouts
        self.assertFalse([c for c in cells if FT.is_validation_offset(c["seed"])])
        # the next boundary moves them again; out of offsets -> Blocked
        new = ftfakes.make_tasks(self.tmp / "pk3", 4, first=301)
        e3["first_time"] = {**ftfakes.ft_block(new), "dev": sorted(new), "reps": 4, "split_draw": {"heldout": 0}}
        g4 = L.graduation_plan(3, e3, self.tmp / "nowhere")
        self.assertEqual(g4["graduated"]["tasks"]["T301"]["offsets"]["dev"], [4, 7])
        self.assertEqual(g4["graduated"]["tasks"]["T901"]["offsets"]["dev"], [8, 11])
        e = json.loads(json.dumps(e3))
        e["graduated"]["tasks"]["T901"]["offsets"]["dev"] = [12, 15]
        with self.assertRaises(L.Blocked):
            L.graduation_plan(3, e, self.tmp / "nowhere")

    def test_scored_heldout_graduates_and_no_fresh_batch_starts_without(self):
        st = json.loads((self.r2 / "state.json").read_text())
        st["promotions"] = [{"gen": 1, "id": "g1-a", "label": "x"}]
        (self.r2 / "state.json").write_text(json.dumps(st))
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()                                                   # final starts
        self.w.active.discard("jane-lineage-2-final.service")
        rel = self.r2 / "heldout" / "tasks"
        for t in ("T905", "T906"):
            shutil.copytree(self.tmp / "pkgs" / t, rel / t)
        (self.r2 / "vault-ft-release.json").write_text("{}")
        (self.r2 / "final.json").write_text(json.dumps({"adopt": False, "criteria": {}, "arms": {
            "champ-heldout": {"parts": {"first_time": 0.4, "known": 0.9}}, "seed-heldout": {"parts": {"first_time": 0.3}}}}))
        self.d.tick()                                                   # ended
        ended = json.loads((self.r2 / "ended.json").read_text())
        self.assertEqual(ended["first_time"]["f_heldout"], 0.4)
        for _ in range(3):
            self.d.tick()                                               # boundary: graduates, never waits, starts
        status = self.origin_file("lineages/lineage-2/STATUS.md")
        ended_part = status[status.index("## Ended"):]
        self.assertLess(ended_part.index("First-time score F"), ended_part.index("**Stop**"))   # leads with F
        self.assertIn("held-out 0.400 vs the seed 0.300", ended_part)
        self.assertIn("target ≥ 0.90", ended_part)
        row = [ln for ln in self.origin_file("lineages/FIRST-TIME.md").splitlines() if ln.startswith("| 2 |")][0]
        self.assertIn("4 / 2 (R 4)", row)
        self.assertIn("0.400 (seed 0.300)", row)
        self.assertIn("≥ +0.10 over gen 0", row)                       # the target column is kept
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual(sorted(e3["graduated"]["tasks"]), ["T901", "T902", "T903", "T904", "T905", "T906"])
        self.assertNotIn("first_time", e3)
        self.assertNotIn("first_time_carry", e3)                        # nothing to carry
        self.assertIsNotNone(self.origin_file("tasks/T905/task.json"))  # released packages are known tasks now
        self.assertEqual(self.carried, [])
        self.assertNotIn("BLOCKED", self.last_md())
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])   # no hold: frozen and started
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        rows = [r["summary"] for r in led if r.get("subject") == "first-time"]
        self.assertEqual(len(rows), 1)
        self.assertIn("lineage 3 starts without a first-time block: 0 first-time task(s)", rows[0])

    def test_ready_pool_joins_the_batch(self):
        """D52: tasks on main with "pool": "ready" that no exam names join the next lineage's batch at the boundary;
        a task without the mark, a task an earlier exam names and a non-task dir are left alone."""
        repo = self.tmp / "hegemon"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        fresh = ftfakes.make_tasks(repo / "tasks", 3, first=301)
        for t in ("T301", "T302"):
            tj = json.loads((repo / "tasks" / t / "task.json").read_text())
            (repo / "tasks" / t / "task.json").write_text(json.dumps({**tj, "pool": "ready"}))
        tj = json.loads((repo / "tasks/T303/task.json").read_text())
        (repo / "tasks/T303/task.json").write_text(json.dumps({**tj, "pool": "dropped"}))
        shutil.copytree(repo / "tasks/T301", repo / "tasks/T901", dirs_exist_ok=True)   # T901: named by lineage 2's exam
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "the task worker: two ready, one dropped")
        git(repo, "push", "-q", "origin", "main")
        self.end_with("plateau: 3 generations without a promotion")    # no final: T905/T906 carried
        for _ in range(4):
            self.d.tick()
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual(sorted(e3["first_time"]["tasks"]), ["T301", "T302", "T905", "T906"])
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        self.assertEqual(sorted(fresh), ["T301", "T302", "T303"])

    def test_never_scored_heldout_is_carried(self):
        repo = self.tmp / "hegemon"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        for t in ftfakes.make_tasks(repo / "tasks", 2, first=301):
            tj = json.loads((repo / "tasks" / t / "task.json").read_text())
            (repo / "tasks" / t / "task.json").write_text(json.dumps({**tj, "pool": "ready"}))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "two ready tasks")
        git(repo, "push", "-q", "origin", "main")
        self.end_with("plateau: 3 generations without a promotion")    # no promotion: no final, held-out never scored
        self.d.tick()
        self.d.tick()
        self.assertEqual(self.carried, [2])
        e3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual(sorted(e3["first_time"]["tasks"]), ["T301", "T302", "T905", "T906"])   # 2 carried + 2 ready
        self.assertNotIn("se_k", e3["first_time"].get("power") or {})
        self.assertEqual(sorted(e3["graduated"]["tasks"]), ["T901", "T902", "T903", "T904"])
        self.assertIsNotNone(self.origin_file("tasks/T905/task.json"))
        self.assertIn("carried", self.origin_file("vault/digests/lineage-2.ft.json"))
        self.d.tick()
        self.assertEqual(self.carried, [2])                            # carried once
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])

    def test_short_batch_starts_at_once_without_and_carries_over(self):
        """D52 (no holds): 2 carried + 1 ready < 4 -> lineage 3 starts at once without a first-time block; the 3 tasks
        join lineage 4's batch at the next boundary."""
        repo = self.tmp / "hegemon"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        ftfakes.make_tasks(repo / "tasks", 1, first=301)
        tj = json.loads((repo / "tasks/T301/task.json").read_text())
        (repo / "tasks/T301/task.json").write_text(json.dumps({**tj, "pool": "ready"}))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "one ready task so far")
        git(repo, "push", "-q", "origin", "main")
        self.end_with("plateau: 3 generations without a promotion")    # no final: T905/T906 carried
        for _ in range(4):
            self.d.tick()
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        e3m = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertNotIn("first_time", e3m)
        self.assertEqual(sorted(e3m["first_time_carry"]["tasks"]), ["T301", "T905", "T906"])
        self.assertEqual(e3m["first_time_carry"]["since_lineage"], 3)
        self.assertEqual(sorted(e3m["graduated"]["tasks"]), ["T901", "T902", "T903", "T904"])
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        rows = [r["summary"] for r in led if r.get("subject") == "first-time"]
        self.assertEqual(len(rows), 1)
        self.assertIn("lineage 3 starts without a first-time block: 3 first-time task(s) (1 fresh, 2 carried)", rows[0])
        self.assertIn("carry over to lineage 4", rows[0])
        self.assertEqual(self.carried, [2])
        # the next boundary (3 -> 4): lineage 3 drew nothing, so nothing graduates; its carry-over joins lineage 4's batch
        dev = self.d
        self.assertIsNone(L.graduation_plan(3, e3m, self.tmp / "nowhere"))
        b: dict = {}
        e4 = L.generated_exam(3, 4, e3m, 0)
        self.assertIn("first_time_carry", e4)                          # the generated copy carries it ...
        dev.commit_push = lambda msg, mutate: None
        dev.ready_pool = lambda n, exam: {}
        e4["first_time"] = ftfakes.ft_block(ftfakes.make_tasks(self.tmp / "pk4", 1, first=401))
        merged = dev.graduate(3, 4, e3m, e4, b)
        self.assertNotIn("first_time_carry", merged)                   # ... and graduate() merges it, never copies it
        self.assertEqual(sorted(merged["first_time"]["tasks"]), ["T301", "T401", "T905", "T906"])
        self.assertEqual(b["carry_over"]["tasks"], ["T301", "T905", "T906"])

    def test_every_generation_updates_f(self):
        self.w.active.add("jane-lineage-2.service")
        self.d.tick()
        st = self.origin_file("lineages/lineage-2/STATUS.md")
        self.assertIn("First-time score F", st)
        self.assertIn("F dev **1.000**", st)                           # champion
        self.assertIn("gen-0 F dev 0.500", st)                         # the seed at gen 0
        row = [ln for ln in self.origin_file("lineages/FIRST-TIME.md").splitlines() if ln.startswith("| 2 |")][0]
        self.assertIn("| 0.500 |", row)
        n = len(subprocess.run(["git", "--git-dir", str(self.origin), "log", "--oneline"], capture_output=True, text=True).stdout.splitlines())
        self.d.tick()                                                   # the same generation: nothing new
        self.assertEqual(n, len(subprocess.run(["git", "--git-dir", str(self.origin), "log", "--oneline"], capture_output=True,
                                               text=True).stdout.splitlines()))


if __name__ == "__main__":
    unittest.main()
