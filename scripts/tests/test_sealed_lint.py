"""D132 ruling 8, the freeze's half (register L12-sealedlint (ii)): `scripts/era2.py check-ready --exam ...` from lineage
12 on refuses a box package or lane-bundle file whose text names a sealed task, with COUNTS only (never an id), and
scripts/freeze.sh runs it (--sealed-lint-only) before the Vault draw. Synthetic ids only (T9xx; the sealed set is given
or mocked): the real sealed set is never read here (stage.cellpkg.sealed_all is always mocked).

    timeout 300 python3 -m unittest scripts.tests.test_sealed_lint
"""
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
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import era2 as E2          # noqa: E402
from scripts import era2_check as EC    # noqa: E402
from stage import cellpkg as CP         # noqa: E402

SEALED = "T950"                          # the synthetic sealed task
ID_RE = re.compile(r"T9\d\d")


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class World(unittest.TestCase):
    """A throwaway checkout: the bundle's own dirs and three packages (T901 known, T902 / T903 first-time)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        r = self.repo = Path(self.td.name) / "repo"
        for f, t in {"floor/gate.py": "x = 1\n", "veil/words.py": "W = ['ok']\n", "jane/AGENT.md": "agent\n",
                     "jane/settings.json": "{}\n", "vlm/__init__.py": "", "vlm/key.py": "K = 1\n",
                     "tasks/__init__.py": "", "tasks/kit/base.py": "def f():\n    return 1\n",
                     "tasks/kit/tests/test_base.py": "def test():\n    pass\n", "tasks/kit/NOTES.md": "notes\n"}.items():
            write(r / f, t)
        for t in ("T901", "T902", "T903"):
            self.package(t)
        self.exam = {"graduated": {"tasks": {"T901": {}}}, "first_time": {"tasks": {"T902": {}, "T903": {}}}}
        self.exam_path = r / "pack" / "exams" / "lineage-12.json"
        write(self.exam_path, json.dumps(self.exam))
        env = {k: v for k, v in os.environ.items() if k != CP.TEXT_ENV}
        env[CP.ISOLATION_FILE_ENV] = str(Path(self.td.name) / "no-cell-isolation.json")
        env["JH_ROOT"] = str(Path(self.td.name) / "root")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def package(self, t: str, task: dict | None = None, routine: str = "class Routine:\n    pass\n") -> None:
        write(self.repo / "tasks" / t / "task.json", json.dumps({"id": t, "title": "move a cup", **(task or {})}))
        write(self.repo / "tasks" / t / "routine.py", routine)
        write(self.repo / "tasks" / t / "scene.orb", "# scene\nbox 1 2 3\n")

    def lint(self, exam=None, sealed=frozenset({SEALED}), **kw):
        return EC.sealed_text_lint(exam or self.exam, self.exam_path, self.repo / "tasks", self.repo, set(sealed), **kw)

    def strip_on(self):
        e = dict(self.exam, task_package_text="stripped")
        return e


class Lint(World):
    def test_clean(self):
        r = self.lint()
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["sealed"], r["packages"], r["packages_absent"], r["package_files"]), (1, 3, 0, 9))
        self.assertGreater(r["bundle_files"], 5)
        self.assertEqual(r["text"], "as is")

    def test_package_note_raw_hit_stripped_clean(self):
        self.package("T902", {"notes": f"room adapted from {SEALED}"})
        r = self.lint()
        self.assertFalse(r["ok"])
        self.assertEqual(r["hits"]["package"], {"files": 1, "lines": 1})
        self.assertEqual(r["hits"]["bundle"], {"files": 0, "lines": 0})
        r = self.lint(self.strip_on())            # task_package_text stripped: the note field leaves the box copy
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["text"], "stripped")

    def test_comment_vs_string_literal(self):
        self.package("T903", routine=f"class Routine:\n    # like {SEALED}\n    pass\n")
        self.assertFalse(self.lint()["ok"])
        self.assertTrue(self.lint(self.strip_on())["ok"])           # the comment is stripped
        self.package("T903", routine=f"class Routine:\n    NAME = '{SEALED}'\n")
        self.assertFalse(self.lint(self.strip_on())["ok"])          # a string literal stays: still on the box

    def test_operator_file_turns_strip_on(self):
        self.package("T902", {"notes": f"from {SEALED}"})
        f = Path(os.environ[CP.ISOLATION_FILE_ENV])
        f.write_text(json.dumps({os.path.realpath(self.exam_path): {"task_package_text": "stripped"}}))
        self.assertTrue(self.lint()["ok"])

    def test_own_id_is_no_hit_another_first_time_is(self):
        """Before the draw every first-time task is in the sealed set: a package may name itself, not another one."""
        before_draw = {SEALED, "T902", "T903"}
        self.package("T902", routine="class Routine:\n    ME = 'T902'\n")
        self.assertTrue(self.lint(sealed=before_draw)["ok"])
        self.package("T902", routine="class Routine:\n    OTHER = 'T903'\n")
        r = self.lint(sealed=before_draw)
        self.assertFalse(r["ok"])
        self.assertEqual(r["hits"]["package"]["lines"], 1)

    def test_bundle_file_hit_and_kit_tests_off_the_box_under_per_cell(self):
        write(self.repo / "tasks" / "kit" / "tests" / "test_base.py", f"IDS = ['{SEALED}']\n")
        write(self.repo / "tasks" / "kit" / "NOTES.md", f"seen on {SEALED}\n")
        r = self.lint()
        self.assertEqual(r["hits"]["bundle"], {"files": 2, "lines": 2})      # no key: the bundle carries both
        e = dict(self.exam, task_packages="per_cell")
        self.assertTrue(self.lint(e)["ok"])                                   # under the key both stay off the box
        write(self.repo / "floor" / "gate.py", f"x = 1  # {SEALED}\n")
        r = self.lint(e)
        self.assertEqual(r["hits"]["bundle"], {"files": 1, "lines": 1})      # bundle files ship as is

    def test_absent_package_counted_not_read(self):
        e = dict(self.exam, graduated={"tasks": {"T901": {}, "T909": {}}})
        r = self.lint(e)
        self.assertEqual((r["packages"], r["packages_absent"]), (3, 1))

    def test_empty_sealed_set_refuses(self):
        r = self.lint(sealed=set())
        self.assertFalse(r["ok"])
        self.assertIn("no sealed set", r["error"])

    def test_unreadable_sealed_set_refuses_without_text(self):
        def boom(_p=None):
            raise CP.CellPkgError(f"sealed ids: 1 malformed ({SEALED})")
        with mock.patch.object(CP, "sealed_all", boom):
            r = EC.sealed_text_lint(self.exam, self.exam_path, self.repo / "tasks", self.repo)
        self.assertFalse(r["ok"])
        self.assertIsNone(ID_RE.search(json.dumps(r)), r)

    def test_record_and_text_carry_no_id(self):
        self.package("T902", {"notes": f"from {SEALED}"}, routine="class Routine:\n    OTHER = 'T903'\n")
        write(self.repo / "veil" / "words.py", f"W = ['{SEALED}']\n")
        r = self.lint(sealed={SEALED, "T902", "T903"})
        self.assertFalse(r["ok"])
        s = json.dumps(r) + EC.sealed_lint_text(r, 12)
        self.assertIsNone(ID_RE.search(s), s)
        self.assertIn("package files 2 (2 lines), bundle files 1 (1 lines) -> FAIL", s)

    def test_private_locations_0600_labels_not_ids(self):
        self.package("T901", {"notes": f"from {SEALED}"})
        write(self.repo / "floor" / "gate.py", f"x = 1\ny = 2  # {SEALED}\n")
        p = Path(self.td.name) / "priv.json"
        r = self.lint(private=p)
        self.assertFalse(r["ok"])
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        j = json.loads(p.read_text())
        self.assertNotIn(SEALED, p.read_text())
        self.assertIn({"kind": "bundle", "file": "floor/gate.py", "line": 2, "ids": "A"}, j["hits"])
        self.assertTrue(any(h["kind"] == "package" and h["file"] == "tasks/T901/task.json" for h in j["hits"]))


class CheckReadyCli(World):
    """`scripts/era2.py check-ready`: the lint joins the result from lineage 12 on (lineage 11's post-push check is
    unchanged); --sealed-lint-only (freeze.sh) runs only the lint; exit 0 clean, 1 a hit."""

    def run_cli(self, *extra, sealed=(SEALED,), exam_path=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(CP, "sealed_all", lambda _p=None: list(sealed)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = E2.main(["check-ready", "--exam", str(exam_path or self.exam_path), "--tasks-dir",
                          str(self.repo / "tasks"), *extra])
        return rc, out.getvalue(), err.getvalue()

    def test_lint_only_pass_and_fail(self):
        rc, out, _ = self.run_cli("--sealed-lint-only")
        self.assertEqual(rc, 0, out)
        self.assertIn("check-ready: PASS", out)
        self.package("T903", {"notes": f"from {SEALED}"})
        rc, out, err = self.run_cli("--sealed-lint-only")
        self.assertEqual(rc, 1, out)
        self.assertIn("check-ready: FAIL", out)
        self.assertIsNone(ID_RE.search(out + err), out + err)
        rc, out, _ = self.run_cli("--sealed-lint-only", "--json")
        self.assertEqual(rc, 1)
        self.assertIsNone(ID_RE.search(out), out)
        self.assertEqual(json.loads(out)["sealed_lint"]["hits"]["package"], {"files": 1, "lines": 1})

    def test_lint_only_below_12_refuses(self):
        p11 = self.repo / "pack" / "exams" / "lineage-11.json"
        write(p11, json.dumps(self.exam))
        rc, out, _ = self.run_cli("--sealed-lint-only", exam_path=p11)
        self.assertEqual(rc, 1, out)
        self.assertIn("needs --exam of lineage >= 12", out)
        rc, out, _ = self.run_cli("--sealed-lint-only", "--lineage", "12", exam_path=p11)
        self.assertEqual(rc, 0, out)

    def test_lineage_11_full_check_has_no_lint(self):
        p11 = self.repo / "pack" / "exams" / "lineage-11.json"
        write(p11, json.dumps(self.exam))
        called = []
        with mock.patch.object(EC, "sealed_text_lint", lambda *a, **k: called.append(1)), \
                mock.patch.object(EC, "compile_task", lambda *a, **k: {"cells": 0, "specs": 0, "stages": 0, "errors": []}), \
                mock.patch.object(E2, "supersede_problems", lambda *a: []):
            res = EC.check_ready(self.repo / "tasks", self.exam, "abc", None, build=False, exam_path=p11)
        self.assertEqual(called, [])
        self.assertNotIn("sealed_lint", res)
        self.assertTrue(res["ok"])

    def test_lineage_12_full_check_joins_the_lint(self):
        self.package("T903", {"notes": f"from {SEALED}"})
        with mock.patch.object(CP, "sealed_all", lambda _p=None: [SEALED]), \
                mock.patch.object(EC, "compile_task", lambda *a, **k: {"cells": 0, "specs": 0, "stages": 0, "errors": []}), \
                mock.patch.object(E2, "supersede_problems", lambda *a: []):
            res = EC.check_ready(self.repo / "tasks", self.exam, "abc", None, build=False, exam_path=self.exam_path)
        self.assertFalse(res["ok"])
        t = EC.text(res)
        self.assertIn("sealed-text lint (D132 r8, lineage 12)", t)
        self.assertIn("check-ready: FAIL", t)
        self.assertIsNone(ID_RE.search(t.replace("T901", "").replace("T902", "").replace("T903", "")), t)

    def test_private_refused_under_runs(self):
        runs = Path(os.environ["JH_ROOT"]) / "runs" / "lineage-12"
        runs.mkdir(parents=True)
        rc, _out, err = self.run_cli("--sealed-lint-only", "--sealed-private", str(runs / "x.json"))
        self.assertEqual(rc, 2)
        self.assertIn("never under $JH_ROOT/runs", err)
        self.assertFalse((runs / "x.json").exists())


class FreezeWiring(unittest.TestCase):
    """scripts/freeze.sh: the lint block (lineage 12 on) runs before both Vault draws, refuses with exit 2."""

    SH = (REPO / "scripts" / "freeze.sh").read_text()

    def block(self) -> str:
        lines = self.SH.splitlines()
        i = next(k for k, x in enumerate(lines) if x.startswith("# D132 ruling 8"))
        j = next(k for k in range(i, len(lines)) if lines[k] == "fi")
        return "\n".join(lines[i:j + 1])

    def test_before_the_draws(self):
        at = self.SH.index("# D132 ruling 8")
        self.assertLess(at, self.SH.index("python3 -m vault ft-draw"))
        self.assertLess(at, self.SH.index("python3 -m vault draw"))
        self.assertIn("--sealed-lint-only", self.block())
        self.assertNotIn("--sealed-private", self.block().split("||")[0])   # the freeze writes no locations file

    def run_block(self, n: int, stub_rc: int) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "scripts").mkdir()
            (Path(d) / "scripts" / "era2.py").write_text(
                f"import sys\nprint('stub', ' '.join(sys.argv[1:]))\nsys.exit({stub_rc})\n")
            sh = f"set -euo pipefail\nN={n}\nJH_EXAM={d}/lineage-{n}.json\ncd {d}\n{self.block()}\necho reached-the-draw\n"
            p = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, timeout=60)
            return p.returncode, p.stdout + p.stderr

    def test_refuses_passes_and_skips_below_12(self):
        rc, out = self.run_block(12, 1)
        self.assertEqual(rc, 2, out)
        self.assertIn("refusing: a box package or lane-bundle file names a sealed task", out)
        self.assertNotIn("reached-the-draw", out)
        rc, out = self.run_block(12, 0)
        self.assertEqual(rc, 0, out)
        self.assertIn("stub check-ready --exam", out)
        self.assertIn("--lineage 12 --sealed-lint-only", out)
        rc, out = self.run_block(11, 1)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("stub", out)


if __name__ == "__main__":
    unittest.main()
