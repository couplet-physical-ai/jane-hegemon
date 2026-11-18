"""D44 end to end, offline ($0): a sandbox repo with 6 synthetic first-time tasks (stage/tests/ftfakes.py) in the
lineage-3 exam -> scripts/freeze.sh (the Vault's first-time draw + the known held-out draw through a fake `aws` on
PATH and the real openssl; R and the tolerances into the exam, the rule's First-time section filled, the held-out
packages removed) -> the hegemon core with fake lanes: gen 0 -> gen 1 (scripted drafter; selection on O with both
parts) -> the final, which releases both held-out sets through the Vault (JH_FAKE_VAULT=1) and scores the
first-time-held-out tasks. Checks the records, events, dossier and rule at every step.

Needs the hegemon core with rule.parts (HEGEMON_CORE_DIR or ~/src/hegemon; d1fe296+) and the pinned lab tree the
exam digests (/data/jane-hegemon/lab/<commit>): skipped elsewhere (CI).

    timeout 900 python3 -m unittest scripts.tests.test_ft_e2e
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import testguard  # noqa: E402
testguard.install()
from stage import firsttime as FT  # noqa: E402
from stage import ftexam  # noqa: E402
from stage.tests import ftfakes  # noqa: E402

GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
       "GIT_TERMINAL_PROMPT": "0"}
CORE_DIR = Path(os.environ.get("HEGEMON_CORE_DIR", str(Path.home() / "src/hegemon")))
EXAM3 = json.loads((REPO / "pack/exams/lineage-3.json").read_text())
LAB = Path(f"/data/jane-hegemon/lab/{EXAM3['lab_commit']}")
HAVE = (CORE_DIR / "core/stats.ts").exists() and "export function partsGate" in (CORE_DIR / "core/stats.ts").read_text() \
    and LAB.is_dir() and shutil.which("node") and shutil.which("openssl")


def sh(cmd, cwd, env, timeout=600):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise AssertionError(f"{cmd[:3]} rc {p.returncode}\n{p.stdout[-3000:]}\n{p.stderr[-3000:]}")
    return p.stdout + p.stderr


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


@unittest.skipUnless(HAVE, "needs the hegemon core with rule.parts and the pinned lab tree")
class FirstTimeEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-ft-e2e-"))
        t = self.tmp
        files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True, text=True,
                               check=True, timeout=60).stdout.split("\n")
        self.src = t / "src"
        for f in filter(None, files):
            s = REPO / f
            if s.is_file() and "__pycache__" not in f:
                (self.src / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, self.src / f)
        for d in (self.src / "tasks").glob("T[0-9][0-9][0-9]"):   # the real packages (D47) give way to the fakes
            shutil.rmtree(d)
        self.tasks = ftfakes.make_tasks(self.src / "tasks", 6, first=301)
        e = unfreeze_lineage_3(self.src, EXAM3)                                  # lineage 3 as before its freeze
        e["first_time"] = ftfakes.ft_block(self.tasks)
        (self.src / "pack/exams/lineage-3.json").write_text(json.dumps(e, indent=1) + "\n")
        origin = t / "origin.git"
        env = {**os.environ, **GIT}
        sh(["git", "init", "-q", "--bare", "-b", "main", str(origin)], t, env)
        sh(["git", "init", "-q", "-b", "main"], self.src, env)
        sh(["git", "add", "-A"], self.src, env)
        sh(["git", "commit", "-q", "-m", "sandbox: lineage 3 with a fake first-time block"], self.src, env)
        sh(["git", "remote", "add", "origin", str(origin)], self.src, env)
        sh(["git", "push", "-q", "-u", "origin", "main"], self.src, env)
        (t / "hegemon").symlink_to(CORE_DIR)          # pack.ts imports ../../hegemon/core (the sibling layout)
        self.root = t / "root"
        (self.root / "runs").mkdir(parents=True)
        bin_ = t / "bin"
        bin_.mkdir()
        shutil.copy2(REPO / "scripts/tests/fakebin/aws", bin_ / "aws")
        self.env = {**env, "JH_ROOT": str(self.root), "PATH": f"{bin_}:{os.environ.get('PATH', '')}",
                    "FAKE_AWS_DIR": str(t / "aws"), "HEGEMON_CORE_DIR": str(CORE_DIR), "JH_FREEZE_MAX_USD": "100000",
                    "JH_SEED_DESC": "7", "JH_LIBS": str(t / "libs"), "JH_FAKE": "1", "JH_FAKE_VAULT": "1",
                    "JH_PYTHON": "python3", "PYTHONPATH": str(self.src), "JH_EXAM": str(self.src / "pack/exams/lineage-3.json"),
                    "JH_STAGE_DIR": str(t / "stage")}
        self.run_dir = self.root / "runs" / "lineage-3"

    def tearDown(self):
        if not os.environ.get("JH_KEEP_E2E"):
            shutil.rmtree(self.tmp, ignore_errors=True)

    def test_freeze_gens_final(self):
        # ---- freeze
        out = sh(["timeout", "900", "bash", "scripts/freeze.sh", "3"], self.src, self.env, timeout=960)
        self.assertIn("first-time plan, lineage 3: 4 dev task(s), 2 held-out (sealed); R ", out)
        self.assertRegex(out, r"lineage 3 frozen: exam [0-9a-f]{16}, .*first-time 4 dev \+ 2 sealed tasks, R \d+")
        e = json.loads((self.src / "pack/exams/lineage-3.json").read_text())
        b = e["first_time"]
        held = sorted(set(self.tasks) - set(b["dev"]))
        self.assertEqual(len(held), 2)
        for t in held:
            self.assertFalse((self.src / "tasks" / t).exists())                   # sealed: gone from the checkout
            self.assertNotIn(t, json.dumps(e))
        plan = b["plan"]
        self.assertEqual(plan["R"], b["reps"])
        self.assertLessEqual(plan["cost_frac"], 0.4)
        rule = (self.run_dir / "ADOPTION-RULE.md").read_text()
        self.assertIn("## First-time tasks", rule)
        self.assertIn(f"ΔF > −{plan['tol_f']}", rule)
        self.assertIn(f"ΔK > −{plan['tol_k']}", rule)
        self.assertIn(f"**R = {plan['R']}**", rule)
        self.assertNotIn("{{", rule)
        for t in held:
            self.assertNotIn(t, rule)
        tracked = sh(["git", "ls-files", "tasks"], self.src, self.env)
        self.assertEqual(sorted({p.split("/")[1] for p in tracked.split() if re.fullmatch(r"T\d{3}", p.split("/")[1])}),
                         sorted(b["dev"]))
        self.assertTrue((self.src / "tasks/kit").is_dir())                       # the kit stays
        digest = re.search(r"exam ([0-9a-f]{16})", out).group(1)
        # the digest is the same from a second checkout (relative paths, D29)
        other = self.tmp / "other"
        sh(["git", "clone", "-q", str(self.tmp / "origin.git"), str(other)], self.tmp, self.env)
        d2 = sh(["node", str(CORE_DIR / "core/cli.ts"), "domains", "--pack", "pack"], other,
                {**self.env, "JH_EXAM": str(other / "pack/exams/lineage-3.json")}).splitlines()[0]
        self.assertIn(f"exam {digest} ", d2)

        # ---- gen 0 -> gen 1 (fake lanes, scripted drafter)
        core = str(CORE_DIR / "core/cli.ts")
        log = sh(["timeout", "600", "node", core, "run", "--pack", str(self.src / "pack"), "--domain", "harness",
                  "--out", str(self.run_dir), "--generations", "1", "--candidates", "2", "--drafter", "scripted",
                  "--max-usd", "100000", "--bar", "0.95"], self.src, self.env, timeout=660)
        self.assertRegex(log, r"gen 0 seed: dev objective [0-9.]+ \(known [0-9.]+, first_time [0-9.]+\)", log[-3000:])
        st = json.loads((self.run_dir / "state.json").read_text())
        self.assertEqual({r.get("part") for r in st["championRuns"]}, {"known", "first_time"})
        rec = json.loads((self.run_dir / "gens/gen-1/record.json").read_text())
        evald = [c for c in rec["candidates"] if c.get("compare")]
        self.assertTrue(evald)
        for c in evald:
            self.assertEqual(set(c["compare"]["parts"]), {"known", "first_time"})
            for p in c["compare"]["parts"].values():
                self.assertEqual(set(p), {"cand", "champ", "delta", "ci90", "lower", "n"})
        dossier = "".join(p.read_text() for p in (self.run_dir / "gens").rglob("dossier*"))
        self.assertIn("First-time score F", dossier)
        for t in self.tasks:
            self.assertNotIn(t, dossier)
        evs = [json.loads(x) for x in (self.run_dir / "events.jsonl").read_text().splitlines()]
        ft = [x for x in evs if x.get("event") == "first-time"]
        self.assertTrue(ft and all(x["F"] is not None and x["K"] is not None for x in ft))
        self.assertFalse([x for x in ft if any(t in json.dumps(x) for t in self.tasks)])
        started = [x for x in evs if x.get("event") == "lineage-started"]
        if started:
            self.assertEqual(started[0]["first_time"]["dev_scenarios"], 16)
        # cold: no first-time cell in any day shift
        for day in self.run_dir.glob("rounds/*/arms/day*.json"):
            self.assertFalse([r for r in json.loads(day.read_text()) if FT.tid_of(r["scenario"])])

        # ---- the final: both held-out sets released by the Vault, once
        sh(["timeout", "600", "node", core, "final", "--pack", str(self.src / "pack"), "--domain", "harness",
            "--out", str(self.run_dir)], self.src, self.env, timeout=660)
        fin = json.loads((self.run_dir / "final.json").read_text())
        self.assertTrue({"dev_gain", "dev_parts", "heldout_score", "heldout_parts"} <= set(fin["criteria"]), fin["criteria"])
        self.assertIn("first_time", fin["arms"]["champ-heldout"]["parts"])
        self.assertIn("first_time", fin["comparisons"]["heldout"]["parts"])
        rel = json.loads((self.run_dir / "vault-ft-release.json").read_text())
        self.assertEqual(rel["heldout"], held)
        self.assertEqual(sorted(d.name for d in (self.run_dir / "heldout/tasks").iterdir()), held)
        cells = json.loads((self.run_dir / "heldout/ft-cells.json").read_text())
        self.assertEqual(len(cells), 8)
        self.assertTrue((self.run_dir / "vault-release.json").exists())          # the known held-out, the same pass
        # the released cells compile through the first-time compiler with the real release
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library/r1.py").write_text("# r1\n")
        cl = [{"scenario": tok, "rep": r, "seed": s} for tok, c in sorted(cells.items()) for r, s in enumerate(c["seeds"])]
        specs = ftexam.compile_ft_cells(cl[:3], "heldout", "final", False, library_pkg=lib, candidate="champ",
                                        release=self.run_dir / "heldout/ft-cells.json", base=ftfakes.fake_base_episode)
        self.assertEqual({s["floor"]["ft_task"] for s in specs} <= set(held), True)
        self.assertEqual(specs[0]["jh"]["scenario"], cl[0]["scenario"])           # rows keep the opaque token
        print(f"\nE2E: digest {digest}; R {plan['R']} SE_K {plan['se_k']} SE_F {plan['se_f']} tol_K {plan['tol_k']} "
              f"tol_F {plan['tol_f']}; final adopt {fin['adopt']}; criteria "
              + ", ".join(f"{k} {'pass' if v['pass'] else 'FAIL'}" for k, v in fin["criteria"].items()))


if __name__ == "__main__":
    unittest.main()
