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
