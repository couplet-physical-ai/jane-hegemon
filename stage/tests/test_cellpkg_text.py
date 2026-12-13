"""Package text on the box (stage/cellpkg.py, exam key `task_package_text: stripped`): comments and docstrings out of a
per-cell package's Python, full-line comments out of scene.orb, record / note fields out of task.json.

Without the key the lane's package tar is byte-for-byte what it was. With the key or the override
(JH_TASK_PACKAGE_TEXT=stripped, or the operator file entry for the exam) the box copy is stripped, and for every
lineage-11 known (graduated) task: the stripped Python has the same syntax tree as the original with its docstrings
emptied (so the code that runs is the same), the stripped task.json is the original minus TASK_JSON_DROP and still
loads, scene.orb keeps every non-comment line in place (and no box-side code reads scene.orb).
"""
from __future__ import annotations

import ast
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tasks.kit as K
from stage import cellpkg as CP
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
L11 = REPO / "pack" / "exams" / "lineage-11.json"


def has_origin_main() -> bool:
    """True in a git checkout with origin/main (the devbox); False in the CI container (/src, no .git)."""
    try:
        return subprocess.run(["timeout", "30", "git", "-C", str(REPO), "rev-parse", "--verify", "-q", "origin/main"],
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def known_l11() -> list[str]:
    return sorted(WH.load_exam(11)["graduated"]["tasks"])


def no_docstrings(tree: ast.AST) -> str:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            b = node.body[0]
            if isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant) \
                    and isinstance(b.value.value, str):
                b.value.value = ""
    return ast.dump(tree, include_attributes=False)


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cptext-"))
        self.env = mock.patch.dict(os.environ, {CP.ISOLATION_FILE_ENV: str(self.tmp / "cell-isolation.json")})
        self.env.start()
        for k in (CP.TEXT_ENV, "JH_EXAM"):
            os.environ.pop(k, None)
        CP._TGZ.clear()

    def tearDown(self):
        self.env.stop()
        CP._TGZ.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def exam(self, key: bool) -> Path:
        ex = WH.load_exam(11)
        if key:
            ex[CP.TEXT_KEY] = CP.STRIPPED
        p = self.tmp / "exam.json"
        p.write_text(json.dumps(ex))
        os.environ["JH_EXAM"] = str(p)
        return p


class Key(Env):
    def test_modes(self):
        self.assertIsNone(CP.text_mode({}))
        self.assertEqual(CP.text_mode({CP.TEXT_KEY: "stripped"}), "stripped")
        for bad in ("on", True, ""):
            with self.assertRaises(CP.CellPkgError):
                CP.text_mode({CP.TEXT_KEY: bad})

    def test_lineage11_has_no_key(self):
        self.assertNotIn(CP.TEXT_KEY, WH.load_exam(11))
        self.exam(False)
        self.assertFalse(CP.text_on())

    def test_key_env_and_file(self):
        p = self.exam(False)
        os.environ[CP.TEXT_ENV] = "stripped"
        self.assertTrue(CP.text_on())
        os.environ[CP.TEXT_ENV] = "no"
        with self.assertRaises(CP.CellPkgError):
            CP.text_on()
        os.environ.pop(CP.TEXT_ENV)
        f = Path(os.environ[CP.ISOLATION_FILE_ENV])
        f.write_text(json.dumps({os.path.realpath(p): {CP.TEXT_KEY: "stripped"}}))
        self.assertTrue(CP.text_on())
        f.write_text(json.dumps({"/other.json": {CP.TEXT_KEY: "stripped"}}))
        self.assertFalse(CP.text_on())
        self.exam(True)
        self.assertTrue(CP.text_on())


def fake_pkg(root: Path, tid: str = "T101") -> Path:
    d = root / tid
    (d / "isaac").mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"id": tid, "conditions": ["nominal"], "profiles": list(K.PROFILES),
                                             "work_order": "Seat the pin.", "notes": "copied from T999's room",
                                             "validation": {"held": "T0902"}, "layout": {"a": 1.5}}, indent=1))
    (d / "routine.py").write_text('"""Routine for T101 (the room of T999)."""\n# from T999\nX = "kept literal"  # T997\n\n\n'
                                  'def f():\n    """doc T996"""\n    return X\n')
    (d / "scene.orb").write_text("# T101 from T999's room\nitem a {\n  size = 1  # inline kept\n}\n#   T995\n")
    (d / "isaac" / "setting.usda").write_text('#usda 1.0\n( doc = "T101 setting" )\n')
    return d


class Strip(Env):
    def test_strip_text(self):
        d = fake_pkg(self.tmp)
        r = CP.strip_text("routine.py", (d / "routine.py").read_bytes()).decode()
        for gone in ("T999", "T997", "T996"):
            self.assertNotIn(gone, r)
        self.assertIn('X = "kept literal"', r)
        compile(r, "routine.py", "exec")
        o = CP.strip_text("scene.orb", (d / "scene.orb").read_bytes()).decode()
        self.assertEqual(o.split("\n"), ["", "item a {", "  size = 1  # inline kept", "}", "", ""])
        t = json.loads(CP.strip_text("task.json", (d / "task.json").read_bytes()))
        self.assertNotIn("notes", t)
        self.assertNotIn("validation", t)
        self.assertEqual(t["work_order"], "Seat the pin.")
        self.assertEqual(t["layout"], {"a": 1.5})
        u = (d / "isaac" / "setting.usda").read_bytes()
        self.assertEqual(CP.strip_text("isaac/setting.usda", u), u)
        self.assertEqual(CP.strip_text("isaac/task.json", b'{"notes": 1}'), b'{"notes": 1}')   # only the top task.json

    def test_no_key_tar_is_unchanged_and_key_tar_is_stripped(self):
        d = fake_pkg(self.tmp)
        allowed = {"T101": d}
        plain, shas, raw = CP.package_tgz(["T101"], allowed)
        CP._TGZ.clear()
        self.assertEqual(CP.package_tgz(["T101"], allowed, strip=False)[0], plain)
        st, shas2, raw2 = CP.package_tgz(["T101"], allowed, strip=True)
        self.assertEqual(shas, shas2)   # the devbox-side sha stays the original's (cellpkg-sent.jsonl, compiled cells)
        self.assertEqual(raw, raw2)
        with tarfile.open(fileobj=io.BytesIO(plain)) as a, tarfile.open(fileobj=io.BytesIO(st)) as b:
            self.assertEqual(sorted(a.getnames()), sorted(b.getnames()))
            self.assertEqual(a.extractfile("T101/routine.py").read(), (d / "routine.py").read_bytes())
            self.assertNotIn(b"T999", b.extractfile("T101/routine.py").read())
            self.assertNotIn(b"T999", b.extractfile("T101/task.json").read())
            self.assertNotIn(b"T999", b.extractfile("T101/scene.orb").read())
            self.assertTrue(all(m.mode & 0o077 == 0 for m in b.getmembers()))
            self.assertEqual({m.name: m.mode for m in a.getmembers()}, {m.name: m.mode for m in b.getmembers()})

    def test_put_strips_only_under_the_key(self):
        d = fake_pkg(self.tmp)
        sent: list = []
        box = mock.Mock()
        box.name = "b"
        spec = {"task": "T101", "batch_module": "tasks.kit.batch", "params": {"kit": {"tid": "T101"}}}
        # The test's own sealed set (made-up id T999, named in the fake package's comments): put() under the key refuses
        # without one, and the real one comes from git history (absent in the CI container; covered by SealedCheck).
        with mock.patch.object(CP, "_ssh_bytes", lambda box, remote, data, t: sent.append(data) or (0, "ok", "")), \
                mock.patch.object(CP, "sealed_all", return_value=["T999"]):
            self.exam(False)
            r0 = CP.put(box, "lane-1", [spec], allowed={"T101": d})
            self.exam(True)
            CP._TGZ.clear()
            r1 = CP.put(box, "lane-1", [spec], allowed={"T101": d})
        self.assertNotIn("text", r0)
        self.assertEqual(r1["text"], "stripped")
        with tarfile.open(fileobj=io.BytesIO(sent[0])) as a, tarfile.open(fileobj=io.BytesIO(sent[1])) as b:
            self.assertIn(b"T999", a.extractfile("T101/routine.py").read())
            self.assertNotIn(b"T999", b.extractfile("T101/routine.py").read())


class KnownTasks(Env):
    """Every lineage-11 known task: the stripped package runs the same code and loads the same task."""

    def test_same_code_same_task(self):
        n_py = 0
        for tid in known_l11():
            d = REPO / "tasks" / tid
            self.assertTrue((d / "task.json").is_file(), tid)
            for p in sorted(d.rglob("*.py")):
                if "__pycache__" in p.parts:
                    continue
                src = p.read_text()
                out = CP.strip_text(p.relative_to(d).as_posix(), src.encode()).decode()
                self.assertEqual(no_docstrings(ast.parse(out)), no_docstrings(ast.parse(src)), str(p))
                n_py += 1
            orig = json.loads((d / "task.json").read_text())
            st = json.loads(CP.strip_text("task.json", (d / "task.json").read_bytes()))
            self.assertEqual(st, {k: v for k, v in orig.items() if k not in CP.TASK_JSON_DROP}, tid)
            for k in ("id", "conditions", "profiles", "work_order", "station_label", "layout", "routine_cfg", "gt_cfg",
                      "station_objects", "horizon_s", "episode_timeout_s", "scene_sha256", "routine", "gt"):
                self.assertEqual(st.get(k), orig.get(k), (tid, k))
            orb = (d / "scene.orb").read_text().split("\n")
            so = CP.strip_text("scene.orb", (d / "scene.orb").read_bytes()).decode().split("\n")
            self.assertEqual(len(orb), len(so))
            self.assertEqual(so, ["" if x.lstrip().startswith("#") else x for x in orb], tid)
            tmp = self.tmp / tid
            tmp.mkdir()
            (tmp / "task.json").write_text(json.dumps(st))
            self.assertEqual(K.load(tmp)["id"], tid)
        self.assertGreater(n_py, 30)

    def test_no_box_code_reads_dropped_fields_or_scene_orb(self):
        import re
        alt = "|".join(CP.TASK_JSON_DROP)
        pat = re.compile(r"""\[\s*["'](%s)["']\s*\]|\.get\(\s*["'](%s)["']""" % (alt, alt))
        known = {"tasks/kit/articulated.py:157",   # s.get("note"): a joint spec's own note inside task.json "articulated"
                 "floor/realtime.py:390",   # floor's own skip counter "notes"
                 "tasks/kit/realism/level6.py:205", "tasks/kit/realism/level6.py:308",   # devbox build tool, variant_of
                 "tasks/kit/realism/level6.py:309",
                 "tasks/kit/colourfix.py:47",   # devbox build tool (lineage 12 colour fix): the task's pool
                 "tasks/kit/labdev/probes/make_probe_pkg.py:51"}   # devbox tool (lot L3's device probe package)
        hits = []
        for root in ("tasks/kit", "floor", "veil"):
            for p in sorted((REPO / root).rglob("*.py")):
                if "tests" in p.parts:
                    continue
                for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                    code = line.split("#", 1)[0]
                    if pat.search(code) or ("scene.orb" in code and ("open(" in code or "read_" in code)):
                        hits.append(f"{p.relative_to(REPO)}:{i}")
        self.assertEqual(sorted(set(hits) - known), [])


if __name__ == "__main__":
    unittest.main()


class SealedCheck(Env):
    def test_check_labels_and_own_id(self):
        d = fake_pkg(self.tmp)
        plain, _, _ = CP.package_tgz(["T101"], {"T101": d})
        bad = CP.sealed_text_check(plain, {"T999", "T101"})
        self.assertTrue(bad)
        self.assertTrue(all("T999" not in b and b.endswith("id B") for b in bad), bad)   # T101 = A (its own: ignored)
        st, _, _ = CP.package_tgz(["T101"], {"T101": d}, strip=True)
        self.assertEqual(CP.sealed_text_check(st, {"T999", "T0902", "T997", "T996", "T995"}), [])

    def test_put_fails_closed_on_a_sealed_id_left_after_stripping(self):
        d = fake_pkg(self.tmp)
        (d / "task.json").write_text(json.dumps({**json.loads((d / "task.json").read_text()), "work_order": "as T999"}))
        self.exam(True)
        box = mock.Mock()
        box.name = "b"
        spec = {"task": "T101", "batch_module": "tasks.kit.batch", "params": {"kit": {"tid": "T101"}}}
        with mock.patch.object(CP, "sealed_all", return_value=["T999"]), \
                mock.patch.object(CP, "_ssh_bytes", side_effect=AssertionError("sent")):
            with self.assertRaises(CP.CellPkgError) as cm:
                CP.put(box, "lane-1", [spec], allowed={"T101": d})
        self.assertIn("T101/task.json", str(cm.exception))
        self.assertNotIn("T999", str(cm.exception))

    @unittest.skipUnless(has_origin_main(), "no git repository with origin/main (CI container): the lineage-11 sealed set "
                         "is read from the exam's committed revisions, so NOT checked here: that lineage 11's box "
                         "packages name no sealed task once stripped (checked on the devbox)")
    def test_lineage11_box_packages_are_clean_once_stripped(self):
        from stage import firsttime as FT
        WH.require_withheld(L11, "the lineage-11 exam")
        os.environ["JH_EXAM"] = str(L11)
        sealed = set(CP.sealed_all(str(L11))) | set(CP.sealed_tids(exam_path=str(L11)))
        tids = sorted(FT.bundle_tids(WH.load_exam(11), None))
        plain = stripped = 0
        for t in tids:
            d = REPO / "tasks" / t
            plain += len(CP.sealed_text_check(CP.package_tgz([t], {t: d})[0], sealed))
            stripped += len(CP.sealed_text_check(CP.package_tgz([t], {t: d}, strip=True)[0], sealed))
        self.assertGreater(plain, 0)      # the text residue the filter removes (comments, docstrings, note fields)
        self.assertEqual(stripped, 0)
