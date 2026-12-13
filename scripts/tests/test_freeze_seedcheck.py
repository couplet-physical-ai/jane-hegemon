"""scripts/freeze.sh's seed-overlap step (D40) in a sandbox: a temp clone of the repo's freeze inputs with a local bare
origin, a fake run root (JH_ROOT) and a fake `aws` on PATH that records calls and fails (no network, no real Vault).

- lineage-3 exam + a run dir that used one of its dev seeds -> the freeze is refused before any Vault call (exit 3);
- the same with a clean run root -> the seed check passes, writes ROOT/seeds/used.json and goes on to the Vault;
- the lineage-2 exam (no seed_check) -> no seed check at all.

    timeout 300 python3 -m unittest scripts.tests.test_freeze_seedcheck
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import testguard  # noqa: E402 - the kill guard, as in every test package
testguard.install()

GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
       "GIT_TERMINAL_PROMPT": "0"}
COPY = ["scripts/freeze.sh", "stage", "vault", "pack/exam.json", "pack/exams", "sim/parity"]


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, timeout=60,
                          env={**os.environ, **GIT}).stdout



def unfreeze_lineage_3(src: Path, exam: dict | None = None) -> dict:
    """Lineage 3 was frozen on Nov 18 (51ef3eb): these tests freeze it again in a sandbox, so the sandbox gets the exam
    as it was before the freeze (no drawn first-time block, no held-out tokens file) and no lineage-3 Vault digests."""
    ex = src / "pack/exams/lineage-3.json"
    e = json.loads(ex.read_text()) if exam is None else json.loads(json.dumps(exam))
    e.pop("first_time", None)
    e["heldout_tokens_file"] = ""
    ex.write_text(json.dumps(e, indent=1) + "\n")
    for f in (src / "vault/digests").glob("lineage-3.*"):
        f.unlink()
    return e

class FreezeSeedCheck(unittest.TestCase):
    def setUp(self):
        WH.require_withheld([REPO / c for c in COPY if c.startswith("pack/")] + [WH.exam_file(3)],
                            "the frozen exams freeze.sh re-freezes here (pack/exam.json, the lineage-3 exam)")
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-freeze-"))
        t = self.tmp
        origin = t / "origin.git"
        git(t, "init", "-q", "--bare", "-b", "main", str(origin))
        src = t / "src"
        git(t, "clone", "-q", str(origin), str(src))
        ign = shutil.ignore_patterns("__pycache__", "tests", "*.pyc")
        for rel in COPY:
            s, d = REPO / rel, src / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            (shutil.copytree(s, d, ignore=ign) if s.is_dir() else shutil.copy2(s, d))
        # this test is the P4a seed check: the lineage-3 exam without its first-time block (D47; the first-time path
        # needs the core's rule.parts and the Vault, covered by scripts/tests/test_ft_e2e.py), as before its freeze
        unfreeze_lineage_3(src)
        git(src, "checkout", "-q", "-b", "main")
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", "freeze inputs")
        git(src, "push", "-q", "origin", "main")
        self.repo = t / "live"
        git(t, "clone", "-q", str(origin), str(self.repo))
        self.root = t / "root"
        (self.root / "runs").mkdir(parents=True)
        shim = t / "bin"
        shim.mkdir()
        self.aws_log = t / "aws.log"
        (shim / "aws").write_text(f"#!/usr/bin/env bash\necho \"$*\" >> {self.aws_log}\necho 'fake aws: no network' >&2\nexit 255\n")
        (shim / "aws").chmod(0o755)
        self.env = {**os.environ, **GIT, "JH_ROOT": str(self.root), "PATH": f"{shim}:{os.environ.get('PATH', '')}",
                    "HEGEMON_CORE_DIR": str(t / "no-core")}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def used(self, run: str, seeds: list[int]) -> None:
        d = self.root / "runs" / run / "rounds" / "g0" / "arms"
        d.mkdir(parents=True, exist_ok=True)
        (d / "dev-off.json").write_text(json.dumps([{"scenario": "P4a/nominal/reg", "rep": 0, "seed": s} for s in seeds]))

    def freeze(self, n: int) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "scripts/freeze.sh", str(n)], cwd=self.repo, env=self.env, capture_output=True,
                              text=True, timeout=240, stdin=subprocess.DEVNULL)

    def test_overlap_refuses_the_freeze_before_the_vault(self):
        self.used("dress-l3", [960000, 960001, 960004])          # 960004 = lineage 3's dev-off P4a/nominal/reg rep 0
        p = self.freeze(3)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("refusing: seed overlap", p.stderr)
        self.assertRegex(p.stdout, r"runs/dress-l3 +used +3 +overlap 1  <-- OVERLAP")
        self.assertIn("seed check: FAIL", p.stderr)
        self.assertFalse(self.aws_log.exists(), "no Vault call after a refused seed check")
        self.assertFalse((self.repo / "vault/digests/lineage-3.json").exists())
        used = json.loads((self.root / "seeds/used.json").read_text())
        self.assertEqual(used["sources"]["runs/dress-l3"]["seeds"], [960000, 960001, 960004])

    def test_clean_run_root_passes_and_goes_on_to_the_vault(self):
        self.used("dress-l3", [960000, 960001])
        self.used("lineage-3", [960004])                           # its own run dir (a re-run after start) is not history
        p = self.freeze(3)
        self.assertIn("seed check: PASS", p.stdout, p.stdout + p.stderr)
        self.assertTrue(self.aws_log.exists(), "after a clean seed check the Vault's ledger is checked")
        self.assertEqual(p.returncode, 3, p.stderr)                 # the fake aws fails the ledger check (no network)
        self.assertIn("Vault's seed ledger", p.stderr)
        used = json.loads((self.root / "seeds/used.json").read_text())
        self.assertNotIn("runs/lineage-3", used["sources"])
        self.assertIn(960000, used["union"])
        new = json.loads((self.root / "seeds/new-lineage-3.json").read_text())
        # dev-off (dev-on = rep-0 layouts) + guard + train: from a8e4642d (Gates 6+7 rev 3.2, R2-AS1 rev 2 / Gate 7 #3)
        # new-lineage-N.json is seedcheck's new_all, every prospective nonsealed number of the exam incl. train, so that
        # freeze.sh's `vault check-overlap --scope ledger` keeps the sealed Vault off the train numbers too
        self.assertEqual(len(new), 182 + 84 + 84)
        from stage import seedcheck as SC
        own = SC.exam_seeds(json.loads((self.repo / "pack/exams/lineage-3.json").read_text()))
        self.assertEqual(set(new), own["dev-off"] | own["dev-on"] | own["guard"] | own["train"])
        against = set(json.loads((self.root / "seeds/against-lineage-3.json").read_text()))
        self.assertTrue(set(new) <= against and set(used["union"]) <= against)

    def test_lineage2_exam_has_no_seed_check(self):
        self.used("dress-l3", [960004])
        p = self.freeze(2)
        self.assertNotIn("seed check", p.stdout + p.stderr)
        self.assertFalse((self.root / "seeds").exists())
        self.assertTrue(self.aws_log.exists(), "lineage 2 (already drawn) goes straight to the Vault's verify")
        self.assertNotIn("refusing: seed", p.stderr)


if __name__ == "__main__":
    unittest.main()
