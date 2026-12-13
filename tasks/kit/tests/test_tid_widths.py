"""4-digit task ids (L13 suite, T1000-T1999) in the kit: the loader (tasks.kit.TID_RE / load / task_dirs; the same
TID_RE line as lots L1 and L2) and colourfix (scope glob, built_as doc). T1301 accepted; a T994-style id as before."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import tasks.kit as K
from tasks.kit import colourfix as CF


def _pkg(root: Path, tid: str, **extra) -> Path:
    d = root / tid
    d.mkdir()
    (d / "task.json").write_text(json.dumps({"id": tid, "conditions": ["nominal"], "profiles": ["reg", "hard"], **extra}))
    return d


class KitLoader(unittest.TestCase):
    def test_tid_re_line(self):
        self.assertEqual(K.TID_RE.pattern, r"^T\d{3,4}$")
        for s in ("T1301", "T994"):
            self.assertTrue(K.TID_RE.match(s), s)
        for s in ("T12", "T12345", "P4a"):
            self.assertIsNone(K.TID_RE.match(s), s)

    def test_load_and_task_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for t in ("T994", "T1301"):
                self.assertEqual(K.load(_pkg(root, t))["id"], t)
            bad = root / "T12345"
            bad.mkdir()
            (bad / "task.json").write_text(json.dumps({"id": "T12345", "conditions": ["nominal"], "profiles": ["reg", "hard"]}))
            with self.assertRaises(ValueError):
                K.load(bad)
            self.assertEqual([p.name for p in K.task_dirs(root)], ["T1301", "T994"])   # plain string order


class ColourFix(unittest.TestCase):
    def test_scope_glob_and_built_as(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for t in ("T994", "T1301"):
                p = _pkg(root, t, pool="ready")
                s = CF.setting_path(p)
                s.parent.mkdir(parents=True, exist_ok=True)
                s.write_text("#usda 1.0\n")
                (p / "isaac" / "realism.usda").write_text(f'#usda 1.0\n(\n    doc = "{t} kit realism level 2"\n)\n')
                self.assertEqual(CF.built_as(p), t)
            self.assertEqual(CF.scope_tids(root), ["T1301", "T994"])


if __name__ == "__main__":
    unittest.main()
