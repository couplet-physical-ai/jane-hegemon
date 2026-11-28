"""tasks.diversity reseal (D60): the freeze moves held-out tasks' entries to the sealed supplement and a returned
package's entry back, idempotently, atomically, fail closed, counts only. Temp copies only: JH_DIVERSITY_SEALED and
--sealed always point at a temp file here, never at the real supplement."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tasks import diversity as TD

REPO = Path(__file__).resolve().parents[2]


def entry(t, title=None, status="ready"):
    return {"task": t, "title": title or f"Zq title of {t}", "batch": "L4 batch 1", "lineage": 4, "status": status,
            "verbs": ["place"], "objects": [{"class": "cup", "colour": "grey", "material": "plastic", "state": "rigid"}],
            "scene_type": "kitchen", "lighting_label": "dim", "challenge_recovery": "look_again", "source": "test"}


class Reseal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-reseal-"))
        self.addCleanup(self._rm)
        self.tasks = self.tmp / "tasks"
        self.tasks.mkdir()
        self.ledger = self.tasks / "diversity-ledger.json"
        self.sealed = self.tmp / "sealed" / "diversity" / "heldout.json"
        self.env = {**os.environ, "JH_DIVERSITY_SEALED": str(self.sealed)}

    def _rm(self):
        for p in sorted(self.tmp.rglob("*"), reverse=True):
            with contextlib.suppress(OSError):
                if p.is_dir():
                    os.chmod(p, 0o700)
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pkg(self, t):
        (self.tasks / t).mkdir(exist_ok=True)
        (self.tasks / t / "task.json").write_text(json.dumps({"id": t, "pool": "ready"}))

    def write(self, public, sealed=None):
        led = {"schema": TD.SCHEMA, "_doc": "x", "batch_order": ["L4 batch 1"], "vocabulary": {}, "tasks": public}
        self.ledger.write_text(TD._dump(led))
        if sealed is not None:
            self.sealed.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.sealed.write_text(json.dumps({"schema": TD.SCHEMA, "note": "keep me", "tasks": sealed}))

    def run_cli(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = TD.main(["reseal", "--tasks-dir", str(self.tasks), "--ledger", str(self.ledger),
                          "--sealed", str(self.sealed), *extra])
        return rc, out.getvalue() + err.getvalue()

    def pub_ids(self):
        return [e["task"] for e in json.loads(self.ledger.read_text())["tasks"]]

    def sea(self):
        return json.loads(self.sealed.read_text())

    def test_moves_packageless_entry_to_sealed(self):
        self.pkg("T901")
        self.write([entry("P4a"), entry("T901"), entry("T902")])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.pub_ids(), ["P4a", "T901"])
        self.assertEqual([e["task"] for e in self.sea()["tasks"]], ["T902"])
        self.assertEqual(self.sea()["tasks"][0], entry("T902"))
        self.assertIn("1 moved to sealed, 0 moved back", out)
        self.assertEqual(TD.unsealed_public(json.loads(self.ledger.read_text()), self.tasks), 0)

    def test_brings_back_returned_package(self):
        self.pkg("T901")
        self.pkg("T903")
        self.write([entry("P4a"), entry("T901")], [entry("T903"), entry("T904")])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.pub_ids(), ["P4a", "T901", "T903"])
        self.assertEqual([e["task"] for e in self.sea()["tasks"]], ["T904"])
        self.assertEqual(self.sea()["note"], "keep me")          # other keys of the supplement kept
        self.assertIn("0 moved to sealed, 1 moved back", out)

    def test_duplicate_dropped_and_differing_counted(self):
        self.pkg("T901")
        self.pkg("T903")
        self.write([entry("T901"), entry("T903")], [entry("T901"), entry("T903", title="Zq other title"), entry("T905")])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        pub = json.loads(self.ledger.read_text())["tasks"]
        self.assertEqual([e["task"] for e in pub], ["T901", "T903"])
        self.assertEqual(pub[1], entry("T903"))                   # the public entry is kept
        self.assertEqual([e["task"] for e in self.sea()["tasks"]], ["T905"])
        self.assertIn("2 duplicate(s) dropped (1 differing)", out)

    def test_public_copy_of_a_sealed_task_dropped(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902", title="Zq stale")], [entry("T902")])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.pub_ids(), ["T901"])
        self.assertEqual(self.sea()["tasks"], [entry("T902")])   # the sealed copy is kept
        self.assertIn("1 duplicate(s) dropped (1 differing)", out)

    def test_idempotent(self):
        self.pkg("T901")
        self.pkg("T903")
        self.write([entry("P4a"), entry("T901"), entry("T902")], [entry("T903")])
        self.assertEqual(self.run_cli()[0], 0)
        led1, sea1 = self.ledger.read_bytes(), self.sealed.read_bytes()
        m1 = (self.ledger.stat().st_mtime_ns, self.sealed.stat().st_mtime_ns)
        rc, out = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertIn("0 moved to sealed, 0 moved back, 0 duplicate(s) dropped (0 differing); nothing to write", out)
        self.assertEqual((self.ledger.read_bytes(), self.sealed.read_bytes()), (led1, sea1))
        self.assertEqual((self.ledger.stat().st_mtime_ns, self.sealed.stat().st_mtime_ns), m1)

    def test_format_is_syncs(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902", title="Ünïcode")])
        self.run_cli()
        d = json.loads(self.ledger.read_text())
        self.assertEqual(self.ledger.read_text(), json.dumps(d, indent=1, ensure_ascii=False) + "\n")
        self.assertEqual(list(d), ["schema", "_doc", "batch_order", "vocabulary", "tasks"])

    def test_dry_run_writes_nothing(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")])
        before = self.ledger.read_bytes()
        rc, out = self.run_cli("--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("1 moved to sealed", out)
        self.assertIn("dry run, nothing written", out)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertFalse(self.sealed.exists())
        self.assertFalse(self.sealed.parent.exists())

    def test_output_names_no_task(self):
        self.pkg("T901")
        self.pkg("T903")
        self.write([entry("T901"), entry("T902", title="Zq secret title")], [entry("T903", title="Zq back title")])
        for extra in (("--dry-run",), ()):
            rc, out = self.run_cli(*extra)
            self.assertEqual(rc, 0)
            self.assertIsNone(re.search(r"T\d{3}|Zq|kitchen|cup|place", out), out)

    def test_bad_json_exit_2(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")])
        good = self.ledger.read_bytes()
        self.sealed.parent.mkdir(parents=True, mode=0o700)
        self.sealed.write_text("{not json T999")
        rc, out = self.run_cli()
        self.assertEqual(rc, 2)
        self.assertNotIn("T999", out)
        self.assertEqual(self.ledger.read_bytes(), good)          # nothing moved
        self.ledger.write_text("{broken")
        self.sealed.unlink()
        self.assertEqual(self.run_cli()[0], 2)
        self.ledger.write_text(json.dumps({"schema": "other", "tasks": []}))
        self.assertEqual(self.run_cli()[0], 2)

    def test_no_package_dir_exit_2(self):
        # a wrong --tasks-dir would seal every entry: refused
        self.write([entry("T901")])
        rc, _ = self.run_cli()
        self.assertEqual(rc, 2)
        self.assertEqual(self.pub_ids(), ["T901"])

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_unwritable_sealed_dir_exit_2(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")], [])
        before = self.ledger.read_bytes()
        os.chmod(self.sealed.parent, 0o500)
        rc, out = self.run_cli()
        self.assertEqual(rc, 2, out)
        self.assertIn("refusing", out)
        self.assertEqual(self.ledger.read_bytes(), before)        # the public ledger keeps the entry (not lost)
        self.assertEqual(self.sea()["tasks"], [])
        self.assertEqual([p.name for p in self.sealed.parent.iterdir()], ["heldout.json"])   # no temp left

    def test_parent_is_a_file_exit_2(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")])
        self.sealed.parent.parent.mkdir(parents=True)
        self.sealed.parent.write_text("")
        self.assertEqual(self.run_cli()[0], 2)

    def test_p4a_untouched(self):
        self.pkg("T901")
        self.write([entry("P4a"), entry("T901")], [entry("P4b")])
        rc, out = self.run_cli()
        self.assertEqual(rc, 0)
        self.assertEqual(self.pub_ids(), ["P4a", "T901"])        # no package in tasks/, still public
        self.assertEqual(self.sea()["tasks"], [entry("P4b")])
        self.assertIn("nothing to write", out)
        self.assertEqual(TD.unsealed_public(json.loads(self.ledger.read_text()), self.tasks), 0)

    def test_modes(self):
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")])
        os.chmod(self.ledger, 0o644)
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(stat.S_IMODE(self.sealed.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.sealed.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.ledger.stat().st_mode), 0o644)   # the public file keeps its mode
        self.assertEqual(self.sealed.stat().st_uid, os.getuid())
        self.assertEqual(self.sea()["schema"], TD.SCHEMA)
        # a too-open existing dir is tightened, never widened
        os.chmod(self.sealed.parent, 0o755)
        self.write(json.loads(self.ledger.read_text())["tasks"] + [entry("T906")])
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(stat.S_IMODE(self.sealed.parent.stat().st_mode), 0o700)

    def test_unsealed_public(self):
        self.pkg("T901")
        led = {"tasks": [entry("P4a"), entry("T901"), entry("T902"), entry("T903")]}
        self.assertEqual(TD.unsealed_public(led, self.tasks), 2)
        self.assertEqual(TD.unsealed_public({"tasks": []}, self.tasks), 0)

    def test_cli_subprocess_env_and_unsealed(self):
        # as the freeze runs it (a module run; JH_DIVERSITY_SEALED points at the temp supplement)
        self.pkg("T901")
        self.write([entry("T901"), entry("T902")])
        base = [sys.executable, "-m", "tasks.diversity"]
        paths = ["--tasks-dir", str(self.tasks), "--ledger", str(self.ledger)]
        r = subprocess.run(base + ["unsealed"] + paths, cwd=REPO, env=self.env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(": 1", r.stdout)
        r = subprocess.run(base + ["reseal"] + paths, cwd=REPO, env=self.env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([e["task"] for e in self.sea()["tasks"]], ["T902"])
        r = subprocess.run(base + ["unsealed"] + paths, cwd=REPO, env=self.env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("T90", r.stdout + r.stderr)


class FreezeScript(unittest.TestCase):
    """scripts/freeze.sh: the reseal runs after the held-out packages leave the checkout, before the exam digest, and
    the moved ledger is staged into the "Vault digest" commit; the post-check follows that commit."""

    def test_order(self):
        s = (REPO / "scripts" / "freeze.sh").read_text()
        code = "\n".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("#"))
        i_rm = code.index('git rm -rq --ignore-unmatch "tasks/$t"')
        i_reseal = code.index("timeout 120 python3 -m tasks.diversity reseal ||")
        i_add = code.index("git add tasks/diversity-ledger.json")
        i_digest = code.index("DIGEST=$(digest)")
        i_commit = code.index('git commit -qm "lineage $N: Vault digest')
        i_post = code.index("python3 -m tasks.diversity unsealed")
        self.assertLess(i_rm, i_reseal)
        self.assertLess(i_reseal, i_add)
        self.assertLess(i_add, i_digest)
        self.assertLess(i_digest, i_commit)
        self.assertLess(i_commit, i_post)
        self.assertLess(i_post, code.index("D2=$(digest)"))
        # fail closed: a failed reseal or post-check refuses with exit 2
        self.assertRegex(code[i_reseal:i_add], r"\|\| \{ echo \"refusing: diversity-ledger reseal failed\" >&2; exit 2; \}")
        self.assertIn("exit 2", code[i_post:i_post + 300])
        # both only with a first_time block: inside `if [ "$FT" = 1 ]`
        ft_open = code.rindex('if [ "$FT" = 1 ]; then', 0, i_reseal)
        self.assertNotIn("\nfi\n", code[ft_open:i_reseal])
        post_open = code.rindex('if [ "$FT" = 1 ]; then', 0, i_post)
        self.assertGreater(post_open, i_commit)


if __name__ == "__main__":
    unittest.main()
