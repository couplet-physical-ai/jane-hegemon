"""scripts/libscan.py: one more category-b refusal and two fixes (overseer's ruling Nov 26 ~20:35Z; jh-scan-four).

1. folder the scan skips: a target / .git / node_modules folder at any depth, other than the Cargo workspace's build
   folder rust/target (and Python source inside rust/target) is a (b) hit;
2. compiled Python without its source, the archive part: a data archive (.npz, .pt, .safetensors) with no code entry
   passes; code in any archive, a nested zip, an archive that cannot be listed, is encrypted or whose local headers
   disagree with its directory stays a refusal; any other archive stays a refusal as built;
3. a code file over the 50 MB cap is a (b) hit instead of an info line.
Each: the planted case gives exit 3 with the kind; harmless near-misses give no hit; a library without any of them
gives the same result as the scan without the rule, hit for hit. Fixtures use made-up names only (no task id).

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_four
"""
from __future__ import annotations

import os
import unittest

from scripts.tests.test_libscan_three import ASCII_HITS, Base, L  # noqa: F401


# ------------------------------------------------------------------------------------------------ 1. skipped folders
class SkippedFolders(Base):
    KIND = L.SKIPDIR
    RULE = "skipdir_hits"

    def test_planted_library_target_py_is_refused(self):
        self.plant("library/target/x.py", ASCII_HITS)
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/target:1"})
        self.assertTrue(all(h["cat"] == "b" for h in self.mine(res)))
        old_code, old = self.scan_without_rule()   # the gap: files() never reads target/
        self.assertEqual(old_code, 0, old["hits"])

    def test_every_name_on_the_skip_list_at_any_depth(self):
        self.plant("library/node_modules/m.py", "X = 1\n")
        self.plant("models/deep/.git/config", "x\n")
        self.plant("rust/jl-core/target/debug/x.d", "x\n")   # a per-crate target: not the workspace's
        self.plant("target/y.py", "Y = 1\n")
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/node_modules:1", "models/deep/.git:1",
                                            "rust/jl-core/target:1", "target:1"})

    def test_python_source_inside_the_build_folder_is_refused(self):
        self.plant("rust/target/release/build/out/gen.py", "X = 1\n")
        self.plant("rust/target/release/stub.PYI", "X: int\n")
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/target/release/build/out/gen.py:1", "rust/target/release/stub.PYI:1"})

    def test_near_misses_no_hit(self):
        self.plant("rust/target/release/.fingerprint/x/lib-x.json", "{}\n")   # the build folder as cargo leaves it
        self.plant("rust/target/release/deps/x.d", "x\n")
        self.plant("rust/target/CACHEDIR.TAG", "Signature: x\n")
        self.plant("library/target", "a file named target\n")
        self.plant("library/targets/t.json", "{}\n")
        self.plant("library/__pycache__/r2.cpython-312.pyc", b"x")   # with its source r2.py: as before
        self.plant(".pytest_cache/v/cache/lastfailed", "{}\n")
        self.assertEqual(self.mine(self.scan()[1]), [])
        for view in ("narrow", "wide"):
            for extra in ((), ("--no-own-package",)):
                code, res = self.scan(*extra, view=view)
                old_code, old = self.scan_without_rule(*extra, view=view)
                self.assertEqual(self.mine(res), [], (view, extra))
                self.assertEqual((code, res["hits"]), (old_code, old["hits"]), (view, extra))

    def test_linked_folder_is_the_link_rules(self):
        (self.lib / "models").mkdir(exist_ok=True)
        os.symlink("../models", self.lib / "library" / "target")
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual(self.mine(res), [])
        self.assertIn("library/target:1", {h["where"] for h in res["hits"] if h["kind"] == L.LINK})

    def test_never_allow_listed_and_on_without_own_package(self):
        self.plant("library/node_modules/m.py", "X = 1\n")
        self.assert_never_allowed("library/node_modules")

    def test_untouched_library_same_as_without(self):
        self.assert_same_as_without()


if __name__ == "__main__":
    unittest.main()
