"""The first-time split in the Vault (D44): draw, seal, release once, carry; fake AWS, stdlib only."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from stage.tests import ftfakes
from vault import core
from vault import firsttime as ftv
from vault.tests.test_vault import Base

EXAM3 = Path(__file__).resolve().parents[2] / "pack" / "exams" / "lineage-3.json"


class FirstTimeVault(Base):
    def setUp(self):
        super().setUp()
        self.tasks_dir = self.tmp / "tasks"
        self.tasks = ftfakes.make_tasks(self.tasks_dir, 6)
        e = json.loads(EXAM3.read_text())
        e["first_time"] = ftfakes.ft_block(self.tasks)
        self.exam = self.tmp / "lineage-t3.json"
        self.exam.write_text(json.dumps(e))

    def ft_draw(self, lineage="t3"):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            return self.cli("ft-draw", "--lineage", lineage, "--exam", str(self.exam), "--tasks-dir", str(self.tasks_dir))
        finally:
            os.chdir(cwd)

    def test_draw_seals_heldout_and_writes_the_exam(self):
        rc, out, err = self.ft_draw()
        self.assertEqual(rc, 0, err)
        e = json.loads(self.exam.read_text())["first_time"]
        self.assertEqual(len(e["dev"]), 4)                      # 6 tasks: max(2, round(2.4)) = 2 held out
        self.assertEqual(sorted(e["tasks"]), sorted(e["dev"]))  # the held-out tasks left the exam
        held = sorted(set(self.tasks) - set(e["dev"]))
        self.assertEqual(len(held), 2)
        for t in held:                                          # never named in the output, the digest or the tokens
            self.assertNotIn(t, out)
            for f in ("lineage-t3.ft.json", "lineage-t3.ft-tokens.json", "lineage-t3.log.jsonl"):
                p = self.dig / f
                if p.exists():
                    self.assertNotIn(t, p.read_text(), f)
        self.assertGreaterEqual(e["reps"], 2)
        self.assertEqual(e["plan"]["R"], e["reps"])
        self.assertAlmostEqual(e["plan"]["tol_f"], round(2.56 * e["plan"]["se_f"], 4), places=3)
        self.assertEqual(e["plan"]["se_k"], 0.0123)
        toks = json.loads((self.dig / "lineage-t3.ft-tokens.json").read_text())["tokens"]
        self.assertEqual(len(toks), 2 * 4)                      # 2 held-out tasks x (2 conditions x 2 profiles)
        self.assertTrue(all(t.startswith("Ft3-") for t in toks))
        sealed = json.loads(self.store.decrypt(self.world.secrets[ftv.secret_id("t3")],
                                               self.world.objects[ftv.blob_key("t3")][0]))
        self.assertEqual(sorted(sealed["packages"]), held)
        self.assertEqual(ftv.split_draw(sealed["tasks"], 2, sealed["split_seed"]), held)
        self.assertTrue(all(970000 <= s <= 979999 for c in sealed["cells"].values() for s in c["seeds"]))
        rc, _, err = self.ft_draw()                             # drawn once
        self.assertNotEqual(rc, 0)

    def test_refuses_fewer_than_four_tasks(self):
        e = json.loads(self.exam.read_text())
        e["first_time"]["tasks"] = dict(list(self.tasks.items())[:3])
        self.exam.write_text(json.dumps(e))
        rc, _, err = self.ft_draw()
        self.assertNotEqual(rc, 0)
        self.assertIn("at least 4", err)

    def test_release_once_inside_final_with_packages(self):
        self.draw("t3")                                          # the known held-out draw + rule registration
        rc, _, err = self.ft_draw()
        self.assertEqual(rc, 0, err)
        run = self.run_dir()
        rc, _, err = self.cli("ft-release", "--lineage", "t3", "--run", str(run))
        self.assertNotEqual(rc, 0)                               # no rule registered, no final
        old = time.time() - 60
        os.utime(run / "ADOPTION-RULE.md", (old, old))
        rc, _, err = self.cli("register-rule", "--lineage", "t3", "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 0, err)
        rc, _, err = self.cli("ft-release", "--lineage", "t3", "--run", str(run))
        self.assertNotEqual(rc, 0)
        self.assertIn("finalStarted", err)
        self.start_final(run)
        rc, out, err = self.cli("ft-release", "--lineage", "t3", "--run", str(run))
        self.assertEqual(rc, 0, err)
        cells = json.loads((run / "heldout" / "ft-cells.json").read_text())
        self.assertEqual(len(cells), 8)
        self.assertEqual(oct((run / "heldout" / "ft-cells.json").stat().st_mode & 0o777), "0o600")
        pk = sorted(d.name for d in (run / "heldout" / "tasks").iterdir())
        self.assertEqual(len(pk), 2)
        self.assertTrue((run / "heldout" / "tasks" / pk[0] / "task.json").exists())
        self.assertEqual(oct((run / "heldout" / "tasks").stat().st_mode & 0o777), "0o700")
        rec = json.loads((run / "vault-ft-release.json").read_text())
        self.assertEqual(rec["heldout"], pk)
        rc, _, err = self.cli("ft-release", "--lineage", "t3", "--run", str(run))
        self.assertNotEqual(rc, 0)                               # touched once

    def test_carry_never_scored_heldout(self):
        rc, _, err = self.ft_draw()
        self.assertEqual(rc, 0, err)
        e = json.loads(self.exam.read_text())["first_time"]
        held = sorted(set(self.tasks) - set(e["dev"]))
        dest = self.tmp / "carried"
        rc, out, err = self.cli("ft-carry", "--lineage", "t3", "--dest", str(dest))
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(d.name for d in dest.iterdir()), held)
        self.assertIn(",".join(held), out)
        run = self.run_dir()                                     # a carried split is never released afterwards
        self.start_final(run)
        rc, _, err = self.cli("ft-release", "--lineage", "t3", "--run", str(run))
        self.assertNotEqual(rc, 0)


FALLBACK = {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4,
            "fallback": {"min_tasks": 3, "min_dev": 1, "sealed_carried": "heldout"}}


class SealedCarryFallback(Base):
    """D72: lineage t3 drew 4 tasks (2 dev, 2 sealed held-out) and ended without a final; lineage t4 has 1 fresh task
    and the 2 carried tasks kept sealed (`sealed_carry`). The draw holds the carried ones out first, re-seals their
    packages from t3's blob as they were, never names them, and records the honest (wider) plan."""

    def setUp(self):
        super().setUp()
        self.tasks_dir = self.tmp / "tasks"
        self.tasks = ftfakes.make_tasks(self.tasks_dir, 5)          # T901-T904 for t3, T905 fresh for t4
        e = json.loads(EXAM3.read_text())
        e["first_time"] = ftfakes.ft_block({t: self.tasks[t] for t in ("T901", "T902", "T903", "T904")})
        self.exam3 = self.tmp / "lineage-t3.json"
        self.exam3.write_text(json.dumps(e))
        rc, _, err = self.draw_ft("t3", self.exam3)
        self.assertEqual(rc, 0, err)
        b3 = json.loads(self.exam3.read_text())["first_time"]
        self.held3 = sorted({"T901", "T902", "T903", "T904"} - set(b3["dev"]))
        for t in self.held3:                                        # freeze.sh git-rms them: gone from the checkout
            shutil.rmtree(self.tasks_dir / t)
        self.pkg3 = {t: p["sha256"] for t, p in self.sealed_ft("t3")["packages"].items()}
        e4 = json.loads(EXAM3.read_text())
        e4["first_time"] = {**ftfakes.ft_block({"T905": self.tasks["T905"]}), "draw": FALLBACK,
                            "sealed_carry": {"lineage": "t3", "tasks": 2}}
        self.exam4 = self.tmp / "lineage-t4.json"
        self.exam4.write_text(json.dumps(e4))

    def draw_ft(self, lineage, exam):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            return self.cli("ft-draw", "--lineage", lineage, "--exam", str(exam), "--tasks-dir", str(self.tasks_dir))
        finally:
            os.chdir(cwd)

    def sealed_ft(self, lineage):
        return json.loads(self.store.decrypt(self.world.secrets[ftv.secret_id(lineage)],
                                             self.world.objects[ftv.blob_key(lineage)][0]))

    def test_carried_sealed_are_the_heldout_and_the_fresh_one_is_dev(self):
        rc, out, err = self.draw_ft("t4", self.exam4)
        self.assertEqual(rc, 0, err)
        e = json.loads(self.exam4.read_text())
        b = e["first_time"]
        self.assertEqual(b["dev"], ["T905"])
        self.assertEqual(sorted(b["tasks"]), ["T905"])
        self.assertEqual(b["split_draw"]["heldout"], 2)
        self.assertEqual(b["split_draw"]["sealed_carried"], 2)
        self.assertEqual(b["split_draw"]["fallback"], "3-task (D72)")
        p = b["plan"]
        self.assertEqual(p["fallback"], "3-task (D72)")
        self.assertEqual(p["note"], "F dev rests on 1 task; generalization claims need held-out")
        self.assertEqual(p["k_f"], 4)                                # T905: 2 conditions x 2 profiles
        self.assertEqual(p["k_f_heldout"], 8)                        # the 2 carried tasks' scenarios, read in the Vault
        self.assertAlmostEqual(p["se_f"], round(0.215 / (p["R"] * 4) ** 0.5, 4), places=4)
        self.assertAlmostEqual(p["tol_f"], round(2.56 * 0.215 / (p["R"] * 4) ** 0.5, 4), places=3)
        s4 = self.sealed_ft("t4")
        self.assertEqual(sorted(s4["heldout"]), self.held3)          # held-out = the carried 2, whatever the seed
        self.assertEqual(s4["forced"], self.held3)
        self.assertEqual({t: q["sha256"] for t, q in s4["packages"].items()}, self.pkg3)   # the same sealed bytes
        self.assertEqual(ftv.split_draw(s4["tasks"], 2, s4["split_seed"], s4["forced"]), self.held3)
        toks = json.loads((self.dig / "lineage-t4.ft-tokens.json").read_text())["tokens"]
        self.assertEqual(len(toks), 8)
        # never named: the exam, stdout/stderr, the digests, the call log, the checkout
        for t in self.held3:
            self.assertNotIn(t, json.dumps(e))
            self.assertNotIn(t, out + err)
            for f in self.dig.iterdir():
                self.assertNotIn(t, f.read_text(), f.name)
            self.assertFalse((self.tasks_dir / t).exists())
        d3 = json.loads((self.dig / "lineage-t3.ft.json").read_text())
        self.assertEqual(d3["releases"][-1]["kind"], ftv.CARRIED_SEALED)
        self.assertEqual(d3["releases"][-1]["into_lineage"], "t4")
        self.assertEqual(d3["releases"][-1]["tasks"], 2)
        rc, _, err = self.cli("ft-verify", "--lineage", "t4")
        self.assertEqual(rc, 0, err)
        # t3 can never release or carry them now; t4's final releases them once
        run = self.run_dir(name="run3")
        self.start_final(run)
        self.assertNotEqual(self.cli("ft-release", "--lineage", "t3", "--run", str(run))[0], 0)
        self.assertNotEqual(self.cli("ft-carry", "--lineage", "t3", "--dest", str(self.tmp / "c"))[0], 0)
        self.assertFalse((self.tmp / "c").exists())

    def test_released_at_t4_final_with_the_carried_packages(self):
        rc, _, err = self.draw_ft("t4", self.exam4)
        self.assertEqual(rc, 0, err)
        self.draw("t4")                                              # the known held-out + the rule
        run = self.run_dir(name="run4")
        old = time.time() - 60
        os.utime(run / "ADOPTION-RULE.md", (old, old))
        self.assertEqual(self.cli("register-rule", "--lineage", "t4", "--rule", str(run / "ADOPTION-RULE.md"))[0], 0)
        self.start_final(run)
        rc, _, err = self.cli("ft-release", "--lineage", "t4", "--run", str(run))
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(d.name for d in (run / "heldout" / "tasks").iterdir()), self.held3)
        self.assertTrue(all((run / "heldout" / "tasks" / t / "task.json").is_file() for t in self.held3))

    def test_refused_without_the_fallback_key_or_with_a_wrong_count(self):
        e4 = json.loads(self.exam4.read_text())
        e4["first_time"]["draw"] = {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4}
        self.exam4.write_text(json.dumps(e4))
        rc, _, err = self.draw_ft("t4", self.exam4)
        self.assertNotEqual(rc, 0)
        self.assertIn("at least 4", err)
        e4["first_time"]["draw"] = FALLBACK
        e4["first_time"]["sealed_carry"] = {"lineage": "t3", "tasks": 3}
        self.exam4.write_text(json.dumps(e4))
        rc, _, err = self.draw_ft("t4", self.exam4)
        self.assertNotEqual(rc, 0)
        self.assertEqual(json.loads((self.dig / "lineage-t3.ft.json").read_text())["releases"], [])   # nothing recorded
        for t in self.held3:
            self.assertNotIn(t, err)

    def test_refused_when_the_carried_tasks_already_left_the_vault(self):
        rc, _, err = self.cli("ft-carry", "--lineage", "t3", "--dest", str(self.tmp / "out"))
        self.assertEqual(rc, 0, err)
        rc, _, err = self.draw_ft("t4", self.exam4)
        self.assertNotEqual(rc, 0)
        self.assertIn("cannot be carried sealed", err)
        self.assertFalse((self.dig / "lineage-t4.ft.json").exists())

    def test_three_fresh_and_one_sealed_plus_two_fresh(self):
        """The general rule: sealed carried first, then the seed draws the rest of max(2, round(0.4 n)); dev >= 1."""
        more = ftfakes.make_tasks(self.tmp / "more", 2, first=906)
        for t in more:
            shutil.copytree(self.tmp / "more" / t, self.tasks_dir / t)
        e4 = json.loads(self.exam4.read_text())
        e4["first_time"]["tasks"] = {"T905": self.tasks["T905"], **more}
        e4["first_time"].pop("sealed_carry")
        self.exam4.write_text(json.dumps(e4))
        rc, _, err = self.draw_ft("t4", self.exam4)                  # 3 fresh: 2 drawn held-out, 1 dev
        self.assertEqual(rc, 0, err)
        b = json.loads(self.exam4.read_text())["first_time"]
        self.assertEqual((b["split_draw"]["heldout"], len(b["dev"])), (2, 1))
        self.assertNotIn("sealed_carried", b["split_draw"])
        self.assertEqual(b["plan"]["fallback"], "3-task (D72)")
        sealed = ftv.sealed_carried("t3", "t5", 2, store=self.store, digests=self.dig_obj())
        one = dict(list(sealed.items())[:1])
        res = ftv.draw("t5", {"T906": more["T906"], "T907": more["T907"]}, self.tasks_dir,
                       lambda dev, held, specs: {"R": 2}, store=self.store, digests=self.dig_obj(),
                       draw_cfg=FALLBACK, sealed=one, sealed_from="t3")
        self.assertIn(next(iter(one)), res["heldout"])               # the sealed one is held out first
        self.assertEqual(res["heldout_tasks"], 2)
        self.assertEqual(len(res["dev"]), 1)

    def dig_obj(self):
        return core.Digests(self.dig)
