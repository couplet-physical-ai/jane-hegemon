"""stage/round.py base_library(): JH_BASE_LIBRARY (D35, a lineage seeded by the lineage driver) vs the default r1.

Lineages 1 and 2 never set JH_BASE_LIBRARY (scripts/lineage.sh sets it only when RUN/seed-library exists), so their
rounds keep starting from LIBS/base-r1, byte for byte the old code path."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import round as rnd


def make_pkg(d: Path, rs: list[str]) -> Path:
    (d / "library").mkdir(parents=True, exist_ok=True)
    (d / "models").mkdir(parents=True, exist_ok=True)
    (d / "library/__init__.py").write_text("")
    for r in rs:
        (d / "library" / f"{r}.py").write_text(f"# {r}\n")
        (d / "library" / f"test_{r}.py").write_text(f"# test {r}\n")
    (d / "models/hand_r1.json").write_text("{}")
    return d


class BaseLibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-baselib-"))
        self.libs = self.tmp / "libs"
        make_pkg(self.libs / "base-r1", ["r1"])
        self.env = {k: v for k, v in os.environ.items() if k != "JH_BASE_LIBRARY"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unset_is_the_old_base_r1(self):
        """Lineage 2 (no RUN/seed-library, so no JH_BASE_LIBRARY): the cached r1 package, unchanged."""
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(rnd, "LIBS", self.libs):
            self.assertEqual(rnd.base_library(), self.libs / "base-r1")
            self.assertTrue(rnd.library_module(rnd.base_library()).endswith(".library.r1"))

    def test_env_names_the_seed_library(self):
        seed = make_pkg(self.tmp / "runs/lineage-3/seed-library", ["r1", "r2"])
        with mock.patch.dict(os.environ, {**self.env, "JH_BASE_LIBRARY": str(seed)}, clear=True), \
                mock.patch.object(rnd, "LIBS", self.libs):
            self.assertEqual(rnd.base_library(), seed)
            self.assertTrue(rnd.library_module(rnd.base_library()).endswith(".library.r2"))
            self.assertEqual(rnd.files_sha(rnd.base_library()), rnd.files_sha(seed))

    def test_env_without_a_library_is_refused(self):
        empty = self.tmp / "empty"
        (empty / "library").mkdir(parents=True)
        (empty / "library/test_r1.py").write_text("")
        with mock.patch.dict(os.environ, {**self.env, "JH_BASE_LIBRARY": str(empty)}, clear=True):
            with self.assertRaises(SystemExit):
                rnd.base_library()

    def test_lineage_sh_sets_it_only_with_a_seed_library(self):
        """scripts/lineage.sh: JH_BASE_LIBRARY only inside `if [ -d "$RUN/seed-library" ]`."""
        sh = (Path(rnd.REPO) / "scripts/lineage.sh").read_text()
        i = sh.index('if [ -d "$RUN/seed-library" ]')
        j = sh.index("\nfi\n", i)
        occ = [m.start() for m in re.finditer("JH_BASE_LIBRARY", sh)]
        self.assertTrue(occ)
        self.assertTrue(all(i < o < j for o in occ), "JH_BASE_LIBRARY outside the seed-library guard")


if __name__ == "__main__":
    unittest.main()
