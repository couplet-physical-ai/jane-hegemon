"""scripts/demo.py and scripts/demo_check.py without MuJoCo, node or a network: the children's environment, the local
freeze (Vault draw + rule registration through the local store), the summary, and the structure checks on a synthetic
finished run. The end-to-end run itself is scripts/demo.py (CI: .github/workflows/demo-smoke.yml)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"jh_{name}", REPO / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


demo = load("demo")
check = load("demo_check")


def _openssl() -> bool:
    try:
        return subprocess.run(["openssl", "version"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class TestEnv(unittest.TestCase):
    def test_offline_env_switches_every_transport_and_carries_no_key(self):
        a = Namespace(offline=True)
        with mock.patch.dict(os.environ, {"JANE_LLM_API_KEY": "sk-secret", "JH_GATEWAY_KEY": "k", "JH_VAULT_SEED": "",
                                          "JH_FAKE": "1"}):
            env = demo.child_env(a, Path("/o"), Path("/lab"), Path("/core/cli.ts"), Path("/x/demo-smoke.json"), 4)
        for k, v in {"JH_LANES": "local", "JH_LOCAL_LANES": "4", "JH_NIGHT_ISOLATION": "local", "JH_LOCAL_REUSE": "1",
                     "JANE_LLM_API": "scripted", "JANE_NIGHT_AGENT": "scripted", "JH_VAULT_STORE": "local:/o/vault-store",
                     "JH_VAULT_DIGESTS": "/o/vault", "JH_BOX_HOME": "/o/box", "JH_LAB_DIR": "/lab",
                     "HEGEMON_CORE": "/core/cli.ts", "JH_EXAM": "/x/demo-smoke.json", "JH_CONFORMANCE": "0",
                     "JH_HELDOUT_TOKENS": "/o/vault/lineage-1.tokens.json"}.items():
            self.assertEqual(env[k], v, k)
        self.assertTrue(env["JH_VAULT_SEED"])
        self.assertNotIn("JANE_LLM_API_KEY", env)
        self.assertNotIn("JH_GATEWAY_KEY", env)
        self.assertNotIn("JH_FAKE", env, "the demo is the real path")
        self.assertNotIn("JH_FLOOR_ROOT", env, "local nights default to <run>/night-floor")

    def test_live_env_keeps_the_endpoint_and_no_vault_seed(self):
        a = Namespace(offline=False)
        with mock.patch.dict(os.environ, {"JANE_LLM_API": "openai", "JANE_LLM_API_KEY": "sk-x", "JH_VAULT_SEED": "",
                                          "JANE_NIGHT_AGENT": ""}):
            env = demo.child_env(a, Path("/o"), Path("/lab"), Path("/c"), Path("/e.json"), 2)
        self.assertEqual((env["JANE_LLM_API"], env["JANE_LLM_API_KEY"]), ("openai", "sk-x"))
        self.assertEqual((env["JANE_NIGHT_AGENT"], env["JH_NIGHT_ISOLATION"]), ("builtin", "local"))
        self.assertFalse(env.get("JH_VAULT_SEED"))
        with mock.patch.dict(os.environ, {"JANE_LLM_API": "anthropic", "JANE_NIGHT_AGENT": "pi"}):
            self.assertEqual(demo.child_env(a, Path("/o"), Path("/l"), Path("/c"), Path("/e"), 2)["JANE_NIGHT_AGENT"], "pi")


@unittest.skipUnless(_openssl(), "openssl missing")
class TestFreeze(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="demo-freeze-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_draw_rule_and_registration_once(self):
        out, rd = self.tmp / "out", self.tmp / "out" / "runs" / "demo-1"
        a = Namespace(offline=True, preset="smoke")
        exam = REPO / "pack" / "exams" / "demo-smoke.json"
        env = demo.child_env(a, out, self.tmp / "lab", self.tmp / "core.ts", exam, 2)
        with mock.patch.object(demo, "exam_digest", return_value="0123456789abcdef"):
            f1 = demo.freeze(a, out, rd, exam, self.tmp / "core.ts", self.tmp / "lab", env, out / "logs")
            f2 = demo.freeze(a, out, rd, exam, self.tmp / "core.ts", self.tmp / "lab", env, out / "logs")
        self.assertEqual(f1, f2)
        self.assertEqual((f1["tokens"], f1["reps"]), (1, 1))
        rule = (rd / "ADOPTION-RULE.md").read_text()
        self.assertNotIn("{{", rule)
        self.assertIn("0123456789abcdef", rule)
        d = json.loads((out / "vault" / "lineage-1.json").read_text())
        self.assertEqual(len(d["rule_registrations"]), 1, "registered once, also on a second freeze")
        self.assertTrue(d["s3_uri"].startswith("local://"))
        self.assertTrue((out / "vault-store" / "objects").is_dir())
        self.assertLess((rd / "ADOPTION-RULE.md").stat().st_mtime, time.time())


def finished_run(root: Path, *, tests_ok: bool = True, invalid: str | None = None) -> Path:
    """A synthetic finished demo run with the shape scripts/demo.py leaves."""
    rd = root / "runs" / "demo-1"
    for d in ("gens/gen-1", "evals", "rounds/g0-seed/night", "rounds/g0-seed/arms", "rounds/g1-c/night/night"):
        (rd / d).mkdir(parents=True, exist_ok=True)
    (rd / "ended.json").write_text(json.dumps({"night": "scripted"}))
    (rd / "DEMO-SUMMARY.md").write_text("# Demo\n" + "x" * 300)
    (rd / "state.json").write_text(json.dumps({"gen": 1, "seed": {"id": "g0-seed"}, "champion": {"id": "g0-seed"}}))
    (rd / "gens/gen-1/record.json").write_text(json.dumps({"gen": 1, "championBefore": "g0-seed", "winner": None,
                                                         "at": "2026-12-13T00:00:00Z", "candidates": [
                                                             {"id": "g1-c", "passed": False, "gate": ["lower <= 0"],
                                                              "compare": {"objective": {"lower": 0}}}]}))
    for n in ("g0-dev", "g0-guard"):
        (rd / "evals" / f"{n}.json").write_text(json.dumps([{"scenarioId": "P4a/nominal/reg", "valid": True, "score": 1}]))
    night = {"shipped": True, "library_out": "/x", "tests": {"ok": tests_ok}, "rehearsal": {"wins": 1, "losses": 0}}
    (rd / "rounds/g0-seed/night/night.json").write_text(json.dumps(night))
    (rd / "final.json").write_text(json.dumps({"adopt": False}))
    rows = [{"cell_key": "P4a-nominal-reg-s960010", "valid": invalid is None, "invalid_reason": invalid}]
    (rd / "rounds/g0-seed/arms/dev-off.json").write_text(json.dumps(rows))
    evs = [{"event": "lineage-started"}, {"event": "dream-finished"},
           {"event": "shift-scored", "backend": "mujoco", "box": "local", "valid": True}]
    (rd / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
    return rd


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="demo-check-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_finished_run_passes(self):
        self.assertEqual(check.check(finished_run(self.tmp)), [])
        self.assertIn("tests.ok", "\n".join(check.check(finished_run(self.tmp / "b", tests_ok=False))))
        # a live night that shipped nothing (no library written, no code gate) passes with its ship reason
        rd = finished_run(self.tmp / "c")
        (rd / "ended.json").write_text(json.dumps({"night": "builtin"}))
        nj = rd / "rounds/g0-seed/night/night.json"
        nj.write_text(json.dumps({"shipped": False, "library_out": "/x", "tests": None,
                                  "ship_reason": "no completed rehearsal"}))
        self.assertEqual(check.check(rd), [])
        nj.write_text(json.dumps({"shipped": False, "library_out": "/x", "tests": None}))
        self.assertIn("no ship_reason", "\n".join(check.check(rd)))

    def test_each_structure_problem_is_named(self):
        rd = finished_run(self.tmp)
        (rd / "rounds/g0-seed/night/night.json").write_text(json.dumps({"shipped": False, "library_out": "/x",
                                                                       "tests": {"ok": False}}))
        (rd / "final.json").write_text(json.dumps({"adopt": "no"}))
        (rd / "evals/g0-guard.json").write_text(json.dumps([{"valid": False}, {"valid": True}]))
        st = json.loads((rd / "state.json").read_text())
        (rd / "state.json").write_text(json.dumps({**st, "gen": 0}))
        bad = "\n".join(check.check(rd))
        for want in ("tests.ok", "adopt is not a boolean", "g0-guard.json: 1/2 valid", "gen is 0"):
            self.assertIn(want, bad)

    def test_apparatus_invalid_rows_fail_budget_cuts_do_not(self):
        self.assertIn("invalid: no result (rc=1)",
                      "\n".join(check.check(finished_run(self.tmp / "a", invalid="no result (rc=1)"))))
        self.assertEqual(check.check(finished_run(self.tmp / "b", invalid="tail cutoff: unfinished 1300 s")), [])
        rd = finished_run(self.tmp / "c")
        (rd / "events.jsonl").write_text(json.dumps({"event": "shift-scored", "backend": "isaac"}) + "\n")
        bad = "\n".join(check.check(rd))
        self.assertIn("no lineage-started", bad)
        self.assertIn("local MuJoCo lane", bad)

    def test_cli_exit_codes(self):
        rd = finished_run(self.tmp)
        p = subprocess.run([sys.executable, str(REPO / "scripts" / "demo_check.py"), str(rd)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        (rd / "final.json").unlink()
        p = subprocess.run([sys.executable, str(REPO / "scripts" / "demo_check.py"), str(rd)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn("final.json missing", p.stdout)


class TestSummary(unittest.TestCase):
    def test_summary_of_a_synthetic_run(self):
        with tempfile.TemporaryDirectory() as d:
            rd = finished_run(Path(d))
            a = Namespace(offline=True, preset="smoke", lanes=4, candidates=1)
            facts = {"cpus": 4, "machine": "x86_64", "python": "3.12", "node": "v22.18.0", "gl": "osmesa",
                     "scene_sha256": "4ef1f048297e", "lab": {"commit": "abc"}, "core": {"commit": "def"}}
            s = demo.summarize(a, rd, facts, {"freeze": 1.0, "gen 0 + gen 1 (core run)": 300.0}, {"tokens": 1, "reps": 1,
                               "rule_sha256": "f" * 64}, {"drafter": "scripted"}, 360.0)
        for want in ("preset `smoke`", "6.0 min", "| 1 | `g1-c` |", "Adopt: **False**", "MuJoCo episodes scored: 1"):
            self.assertIn(want, s)


if __name__ == "__main__":
    unittest.main()
