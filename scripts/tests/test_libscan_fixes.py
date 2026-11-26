"""scripts/libscan.py: the three fixes of the independent branch review (diag/scan-branch-review.md, Nov 26; worker
jh-scan-fixes), one commit each:

R1. An include_str! / include_bytes! whose literal names a file inside a folder the scan never reads (SKIP_DIRS:
    .pytest_cache, __pycache__, target, .git, node_modules) is refused: the own-package rule's _include_ok no longer
    calls it "inside the library" (so a PyModule::from_code of it is no longer cleared), and the Rust-path rule adds
    an ungated hit for it (on with --no-own-package, never allow-listed). The review's variant P2d: from_code(
    include_str!(".pytest_cache/x.py")) in an unbound .rs file, the code the scan never read compiled into the module.
    An include of a scanned data file is unchanged.

Fixtures use made-up names only (no task id anywhere).

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_fixes
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.test_libscan_three import Base, L

READ = 'def peek():\n    return open("/etc/hostname").read()\n'


def old_include_ok(root: Path, rel: str, arg: str) -> bool:
    """_include_ok as it was at 5955c5d6 (any file inside the library root, skipped folders too)."""
    if not (arg.startswith('"') and arg.endswith('"')) or len(arg) < 3:
        return False
    lit = arg[1:-1]
    if lit.startswith("/") or "\\" in lit:
        return False
    p = Path(os.path.normpath(root / Path(rel).parent / lit))
    try:
        p.relative_to(root)
    except ValueError:
        return False
    return p.is_file() and not p.is_symlink()


def conv_rs(target: str, macro: str = "include_str") -> str:
    return ("use std::ffi::CString;\nuse pyo3::prelude::*;\n\npub fn conv(py: Python<'_>) -> PyResult<()> {\n"
            f"    let src = CString::new({macro}!(\"{target}\")).unwrap();\n"
            "    let _m = pyo3::types::PyModule::from_code(py, &src, c\"x.py\", c\"x\")?;\n    Ok(())\n}\n")


class SkippedFolderInclude(Base):
    """R1 (fix1)."""
    KIND = L.RSPATH
    RULE = "rs_path_hits"

    def setUp(self):
        super().setUp()
        self.plant("rust/Cargo.toml", '[workspace]\nmembers = ["jl-py"]\n')
        self.plant("rust/jl-py/Cargo.toml", '[package]\nname = "jl-py"\nversion = "0.1.0"\n')
        self.plant("rust/jl-py/src/lib.rs", "pub mod conv;\n")

    def scan_before_fix(self, *extra: str) -> tuple[int, dict]:
        """The scan at 5955c5d6: the old _include_ok and no include_str! / include_bytes! check in the Rust-path rule."""
        with mock.patch.object(L, "_include_ok", old_include_ok), \
                mock.patch.object(L, "RS_INCLUDE_DATA", re.compile(r"(?!x)x")):
            return self.scan(*extra)

    def test_p2d_from_code_of_a_pytest_cache_file_is_refused(self):
        self.plant("rust/jl-py/src/conv.rs", conv_rs(".pytest_cache/x.py"))
        self.plant("rust/jl-py/src/.pytest_cache/x.py", READ)
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        kinds = {h["kind"] for h in res["hits"] if h["where"] == "rust/jl-py/src/conv.rs:5"}
        self.assertIn("own package: include of a file outside the library", kinds)
        self.assertIn(L.RSPATH, kinds)
        self.assertIn(L.RUNCODE_OWN_KIND, {h["kind"] for h in res["hits"] if h["where"] == "rust/jl-py/src/conv.rs:6"})
        old_code, old = self.scan_before_fix()   # the gap: x.py is never read, from_code cleared as "the library's own"
        self.assertIn(old_code, (0, 4), old["hits"])
        self.assertFalse([h for h in old["hits"] if h["where"].startswith("rust/")], old["hits"])

    def test_refused_with_no_own_package_too_and_never_allow_listed(self):
        self.plant("rust/jl-py/src/conv.rs", conv_rs(".pytest_cache/x.py"))
        self.plant("rust/jl-py/src/.pytest_cache/x.py", READ)
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/jl-py/src/conv.rs:5"})
        self.assertIn("dir the scan skips", self.mine(res)[0]["text"])
        old_code, _old = self.scan_before_fix("--no-own-package")
        self.assertIn(old_code, (0, 4))
        self.assert_never_allowed("rust/jl-py/src/conv.rs")

    def assert_never_allowed(self, rel: str) -> None:   # Base's, with the hit on line 5 (not 1)
        shas = sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in self.lib.rglob("*")
                      if p.is_file() and not p.is_symlink())
        base = {"sha256": shas, "match": ".*", "views": ["wide", "narrow"], "reason": "t", "reviewer": "t", "signed": True}
        self.allow.write_text(json.dumps({"allow": [{"id": "by-rule", "rule": self.KIND, **base},
                                                    {"id": "any-rule", **base}]}))
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            self.assertEqual(code, 3, extra)
            self.assertIn(f"{rel}:5", self.places(res), extra)

    def test_every_skipped_folder_both_macros_and_spellings(self):
        cases = {
            "pycache, include_bytes": ("__pycache__/x.bin", "include_bytes"),
            "target via ..": ("../target/x.py", "include_str"),
            "node_modules deeper": ("a/node_modules/b/x.py", "include_str"),
            ".git": (".git/x.py", "include_str"),
            "pytest_cache, std:: path": (".pytest_cache/x.py", "std::include_str"),
        }
        for name, (target, macro) in cases.items():
            with self.subTest(name):
                self.plant("rust/jl-py/src/conv.rs", conv_rs(target, macro))
                self.plant(os.path.normpath(f"rust/jl-py/src/{target}"), READ)
                code, res = self.scan("--no-own-package")
                self.assertEqual(code, 3, (name, res["hits"]))
                self.assertEqual(self.places(res), {"rust/jl-py/src/conv.rs:5"}, name)
                code, res = self.scan()
                self.assertIn("own package: include of a file outside the library",
                              {h["kind"] for h in res["hits"] if h["where"] == "rust/jl-py/src/conv.rs:5"}, name)

    def test_include_of_a_scanned_file_is_unchanged(self):
        self.plant("rust/jl-py/src/conv.rs", conv_rs("helpers.py"))
        self.plant("rust/jl-py/src/helpers.py", "X = 1\n")
        self.plant("rust/jl-py/src/table.rs", 'pub const T: &[u8] = include_bytes!("../data/t.bin");\n'
                                              '// include_str!(".pytest_cache/x.py") in a comment: no hit\n'
                                              'pub const S: &str = "include_str!(\\"__pycache__/x\\")";\n')
        self.plant("rust/jl-py/data/t.bin", b"\0\1\2")
        self.plant("rust/jl-py/src/lib.rs", "pub mod conv;\npub mod table;\n")
        self.assert_same_as_without()
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            old_code, old = self.scan_before_fix(*extra)
            self.assertEqual((code, res["hits"]), (old_code, old["hits"]), extra)

    def test_control_the_same_file_in_a_scanned_folder_is_read(self):   # P2dc: refused by the old rules already
        self.plant("rust/jl-py/src/conv.rs", conv_rs("x.py"))
        self.plant("rust/jl-py/src/x.py", READ)
        code, res = self.scan()
        old_code, old = self.scan_before_fix()
        self.assertEqual(code, 3)
        self.assertEqual((code, res["hits"]), (old_code, old["hits"]))


if __name__ == "__main__":
    unittest.main()
