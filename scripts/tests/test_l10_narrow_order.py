"""D108 rule 3's night order (the veil/logs.py hunk of lineages/lineage-10/boundary.patch): a shift whose spec says
`crystal.view == "narrow"` (exam key library_view) names its station by the task's station label and its procedure by
the kind token; every other shift's order.json is byte for byte what it was. Runs before the boundary (the hunk applied
to a scratch copy of veil/) and after it (the repo's veil/logs.py).

    timeout 120 python3 -m unittest scripts.tests.test_l10_narrow_order
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PATCH = REPO / "lineages" / "lineage-10" / "boundary.patch"


def patched_logs():
    """veil.logs with the boundary hunk: the repo's own when already applied, else a scratch copy of veil/ patched."""
    if "def narrow_station" in (REPO / "veil" / "logs.py").read_text():
        import veil.logs as L
        return L, None
    tmp = Path(tempfile.mkdtemp(prefix="l10-order-"))
    shutil.copytree(REPO / "veil", tmp / "veil", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    r = subprocess.run(["git", "apply", "--include=veil/logs.py", str(PATCH)], cwd=tmp, capture_output=True,
                       text=True, timeout=60)
    if r.returncode:
        raise AssertionError(f"the veil/logs.py hunk does not apply: {r.stderr[-400:]}")
    pkg = types.ModuleType("veil_l10")
    pkg.__path__ = [str(tmp / "veil")]
    sys.modules["veil_l10"] = pkg
    spec = importlib.util.spec_from_file_location("veil_l10.logs", tmp / "veil" / "logs.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["veil_l10.logs"] = mod
    spec.loader.exec_module(mod)
    return mod, tmp


def shift(L, task: str, view: str | None, station: str | None = "Exowatt Austin materials sample cold room, shelf B"):
    spec = {"task": task, "crystal": {"library": "x.r2", **({"view": view} if view else {})}}
    if station is not None:
        spec["ft_station"] = station
    return L.Shift(dir=Path("/nonexistent"), result={"task": task}, spec=spec, scenario=f"{task}/v:taken/reg",
                   seed=940150, rep=0)


class NarrowOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.L, cls.tmp = patched_logs()

    @classmethod
    def tearDownClass(cls):
        if cls.tmp:
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_kit_task_label_and_kind(self):
        st, proc = self.L.narrow_station(shift(self.L, "T981", "narrow"), "Miami lab", 2)
        self.assertEqual(st, "Miami lab, bench 2, Exowatt Austin materials sample cold room, shelf B")
        self.assertEqual(proc, "kit")
        self.assertNotIn("T981", st + proc)

    def test_p4a_unchanged(self):
        self.assertEqual(self.L.narrow_station(shift(self.L, "P4a", "narrow"), "Miami lab", 2),
                         ("Miami lab, bench 2, P4a station", "P4a"))

    def test_label_missing_or_naming_the_task_falls_back(self):
        for lab_ in (None, "", "T981 station", "the t981 bench"):
            st, proc = self.L.narrow_station(shift(self.L, "T981", "narrow", lab_), "Miami lab", 2)
            self.assertEqual(st, "Miami lab, bench 2, the work cell", lab_)
            self.assertEqual(proc, "kit")

    def test_order_json_only_changes_under_the_view(self):
        src = Path(self.L.__file__).read_text()
        self.assertIn('if (s.spec.get("crystal") or {}).get("view") == "narrow":', src)
        self.assertIn('station, procedure = f"{lab}, bench {bench}, {s.task} station", s.task', src)


if __name__ == "__main__":
    unittest.main()
