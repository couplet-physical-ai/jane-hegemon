"""scripts/freeze.sh's lineage >= 14 template guard with a static-only exam (R2-FA3-7-A2 fallback B), in a sandbox:
the real freeze.sh in a temp repo dir (the real stage/ for its `python3 -c` / `-m stage.l14static` reads), with fake
git / node on PATH and a python3 wrapper that records and stubs every Vault, seed-check and repo-check command
(no network, no real Vault, no real repo, no real run root).

- static-only exam with the exact marker -> the guard passes and the freeze runs to the end with the static custody
  steps only (ft-verify / verify / ref-init / ref-register-rule on lineage 13's reference, the global seed check and
  the ledger check-overlap) and NO dyn-draw / dyn-verify / dyn-register-rule;
- the same exam without the marker, with a malformed marker, or with the marker beside a dynamics block -> refused
  (exit 2) before any Vault or seed-check command;
- the R2-AS4 dynamics template (no marker) -> unchanged: the freeze calls dyn-draw, dyn-verify and dyn-register-rule.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_freeze_static_only.py
"""
from __future__ import annotations

import copy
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

MARKER = {"dynamics_dropped": "R2-FA3-7-A2 fallback B"}
STUB_MODULES = ("vault", "stage.neverheld", "stage.seedcheck", "stage.ftrule", "tasks.diversity")
STUB_SCRIPTS = ("scripts/era2.py", "scripts/rulings_due.py", "scripts/lineages.py")

PY_WRAPPER = """#!{py}
import os, sys
a = sys.argv[1:]
stub = (len(a) > 1 and a[0] == "-m" and (a[1] in {mods!r} or a[1].split(".")[0] == "vault")) or \\
       (bool(a) and any(a[0].endswith(s) for s in {scripts!r}))
if stub:
    with open({log!r}, "a") as f:
        f.write(" ".join(a) + "\\n")
    sys.exit(0)
os.execv({py!r}, [{py!r}, *a])
"""


def template(l13: dict, reserved: Path) -> dict:
    src = copy.deepcopy(l13)
    src["static_heldout_ref"] = {"lineage": 13}
    src["dynamics"]["tasks"]["T1350"]["guard_profiles"] = ["reg"]
    src["dynamics"]["heldout_draw"] = True
    src["dynamics"]["heldout_reps"] = 16
    src["first_time"]["repeated_dev"] = True
    src["global_seed_check"] = True
    src["seed_check"] = True
    src["reserved_seed_files"] = [str(reserved)]
    return src


class FreezeStaticOnly(unittest.TestCase):
    def setUp(self):
        WH.require_withheld([REPO / "vault/digests/lineage-13.json", REPO / "vault/digests/lineage-13.tokens.json"],
                            "lineage 13's Vault digests")
        self.tmp = t = Path(tempfile.mkdtemp(prefix="jh-freeze-static-"))
        self.s = s = t / "repo"
        (s / "scripts").mkdir(parents=True)
        shutil.copy2(REPO / "scripts/freeze.sh", s / "scripts/freeze.sh")
        (s / "stage").symlink_to(REPO / "stage")
        (s / "pack/exams").mkdir(parents=True)
        (s / "pack/ADOPTION-RULE.lineage-14.md").write_text(
            "# Lineage 14\nexam {{EXAM_DIGEST}} vault {{VAULT_DIGEST}} {{HELDOUT_TOKENS}} x {{HELDOUT_REPS}} "
            "{{REPO_COMMIT}} {{CORE_COMMIT}} at {{REGISTERED_AT}}\n")
        (s / "vault/digests").mkdir(parents=True)
        for f in ("lineage-13.json", "lineage-13.tokens.json"):
            shutil.copy2(REPO / "vault/digests" / f, s / "vault/digests" / f)
        core = t / "core"
        (core / "core").mkdir(parents=True)
        (core / "core/stats.ts").write_text("export function partsGate() {}\n")
        self.root = t / "root"
        (self.root / "runs").mkdir(parents=True)
        b = t / "bin"
        b.mkdir()
        self.log = t / "calls.log"
        self.log.write_text("")
        (b / "python3").write_text(PY_WRAPPER.format(py=sys.executable, mods=STUB_MODULES, scripts=STUB_SCRIPTS,
                                                     log=str(self.log)))
        (b / "git").write_text("#!/usr/bin/env bash\ncase \"$1\" in rev-parse) echo abc1234;; esac\nexit 0\n")
        (b / "node").write_text("#!/usr/bin/env bash\necho 'pack jane: exam 0123456789abcdef (dev 1, guard 1, held-out 1, reps 4)'\n")
        self.mgr = t / "manager.env"   # what the fake `systemctl --user show-environment` prints
        self.mgr.write_text("PATH=/usr/bin\nHOME=/home/x\n")
        (b / "systemctl").write_text("#!/usr/bin/env bash\n[ \"$*\" = \"--user show-environment\" ] || exit 9\n"
                                     f"[ -f {self.mgr} ] || exit 1\ncat {self.mgr}\n")
        (b / "aws").write_text("#!/usr/bin/env bash\necho \"aws $*\" >> " + str(self.log) + "\nexit 255\n")
        for f in b.iterdir():
            f.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{b}:{os.environ.get('PATH', '')}", "JH_ROOT": str(self.root),
                    "HEGEMON_CORE_DIR": str(core), "GIT_TERMINAL_PROMPT": "0"}
        self.env.pop("JH_DYN_HELDOUT_TOKENS", None)
        reserved = t / "reserved.json"
        reserved.write_text(json.dumps({"entries": [{"task": "T1450", "seeds": [941000]}]}) + "\n")
        self.dyn = template(WH.exam(13), reserved)
        self.static = {**{k: v for k, v in self.dyn.items() if k != "dynamics"}, **MARKER}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def freeze(self, exam: dict) -> tuple[subprocess.CompletedProcess, list[str]]:
        (self.s / "pack/exams/lineage-14.json").write_text(json.dumps(exam, indent=1) + "\n")
        r = subprocess.run(["bash", str(self.s / "scripts/freeze.sh"), "14"], cwd=self.s, env=self.env,
                           capture_output=True, text=True, timeout=240)
        return r, [ln for ln in self.log.read_text().splitlines() if ln.strip()]

    def vault_cmds(self, calls: list[str]) -> list[str]:
        return [c.split()[2] for c in calls if c.startswith("-m vault ")]

    def test_static_only_with_marker_freezes_without_any_dynamics_vault_step(self):
        r, calls = self.freeze(self.static)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("static-only (R2-FA3-7-A2 fallback B): no sealed dynamics draw", r.stdout)
        self.assertEqual(self.vault_cmds(calls), ["ft-verify", "check-overlap", "verify", "ref-init", "ref-register-rule"])
        self.assertIn("-m vault ft-verify --lineage 13", calls)
        self.assertIn("-m vault verify --lineage 13", calls)
        self.assertTrue(any(c.startswith("-m vault ref-init --lineage 14 --from-lineage 13") for c in calls))
        sc = [c for c in calls if c.startswith("-m stage.seedcheck")]
        self.assertEqual(len(sc), 1)
        self.assertIn("--global-inventory --require-seed-check", sc[0])
        self.assertFalse([c for c in calls if "dyn-" in c or c.startswith("-m vault draw") or c.startswith("aws")])
        self.assertTrue((self.root / "runs/lineage-14/ADOPTION-RULE.md").is_file())

    def assert_refused_before_vault(self, exam: dict, why: str):
        r, calls = self.freeze(exam)
        self.assertEqual(r.returncode, 2, r.stdout[-500:] + r.stderr[-1500:])
        self.assertIn(why, r.stderr)
        self.assertFalse([c for c in calls if c.startswith("-m vault") or c.startswith("-m stage.seedcheck")
                          or c.startswith("aws")], calls)
        self.assertFalse((self.root / "runs/lineage-14/ADOPTION-RULE.md").exists())

    def test_static_only_without_marker_refused(self):
        exam = {k: v for k, v in self.static.items() if k not in MARKER}
        self.assert_refused_before_vault(exam, "requires dynamics.heldout_draw=true")

    def test_malformed_marker_refused(self):
        for v in ("R2-FA3-7-A2 fallback b", "B", True):
            self.log.write_text("")
            self.assert_refused_before_vault({**self.static, "dynamics_dropped": v}, "not the exact marker")

    def test_marker_beside_dynamics_refused(self):
        self.assert_refused_before_vault({**self.dyn, **MARKER}, "still has a 'dynamics' block")

    def test_k1_token_env_in_the_freeze_process_refused(self):
        self.env["JH_DYN_HELDOUT_TOKENS"] = ""
        self.assert_refused_before_vault(self.static, "dynamics token environment present (K1")

    def test_k1_token_env_in_the_user_manager_refused(self):
        for line in ("JH_DYN_HELDOUT_TOKENS=/x/t.json\n", "Z=/l14-prep/rehearsal-dyn-heldout-tokens.synthetic.json\n"):
            self.log.write_text("")
            self.mgr.write_text("PATH=/usr/bin\n" + line)
            self.assert_refused_before_vault(self.static, "dynamics token environment present (K1")

    def test_k1_unreadable_user_manager_refused(self):
        self.mgr.unlink()
        self.assert_refused_before_vault(self.static, "cannot read the user manager environment (K1)")

    def test_dynamics_template_unchanged_draws_the_sealed_dynamics_block(self):
        r, calls = self.freeze(self.dyn)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertNotIn("static-only", r.stdout)
        self.assertEqual(self.vault_cmds(calls), ["ft-verify", "check-overlap", "verify", "ref-init", "dyn-draw",
                                                  "dyn-verify", "ref-register-rule", "dyn-register-rule"])


if __name__ == "__main__":
    unittest.main()
