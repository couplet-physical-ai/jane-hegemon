"""Lineage 10's boundary patch (lineages/lineage-10/boundary.patch, D81; lineages/lineage-10/BOUNDARY.md): it still
applies to this checkout (or is already applied), it touches vlm/ (the l10-vlm-cells diff) and veil/logs.py (D108
rule 3's night order, scripts.tests.test_l10_narrow_order) only, and none of the
lineage-10 look/feed work is in it (D99 notes 21, 23: the imx678 feed, the camera paragraph, canary v3, render levels
are not in lineage 10). A main change that breaks the patch fails here, not at 01:00Z.

    timeout 120 python3 -m unittest scripts.tests.test_l10_boundary
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
L10 = REPO / "lineages" / "lineage-10"
PATCH = L10 / "boundary.patch"
NOT_IN_L10 = ("floor/escalation.py", "veil/camera3.py", "veil/canary.py", "jane/AGENT.md", "stage/round.py")


def files(text: str) -> list[str]:
    return sorted({m.group(2) for m in re.finditer(r"(?m)^diff --git a/(\S+) b/(\S+)$", text)})


class L10Boundary(unittest.TestCase):
    def test_patch_applies_or_is_applied(self):
        fwd = subprocess.run(["git", "apply", "--check", str(PATCH)], cwd=REPO, capture_output=True, text=True,
                             timeout=60)
        rev = subprocess.run(["git", "apply", "--check", "--reverse", str(PATCH)], cwd=REPO, capture_output=True,
                             text=True, timeout=60)
        self.assertTrue(fwd.returncode == 0 or rev.returncode == 0,
                        f"lineages/lineage-10/boundary.patch neither applies nor is applied: {fwd.stderr[-400:]}")

    def test_patch_is_the_vlm_cells_change_and_the_narrow_order(self):
        # the l10-vlm-cells diff (vlm/) + D108 rule 3's night order (veil/logs.py, jh-id-close: the station by its
        # label, the procedure by the kind token, for a shift whose spec says crystal.view narrow)
        fs = files(PATCH.read_text())
        # + D110's frozen files (veil/allow.txt, veil/vocabulary.txt and more of veil/logs.py), folded in by era2-freeze-l10
        self.assertEqual(fs, ["veil/allow.txt", "veil/logs.py", "veil/vocabulary.txt", "vlm/data.py", "vlm/manifest.py",
                              "vlm/tests/test_archived_cells.py"])
        self.assertFalse(set(fs) & set(NOT_IN_L10))

    def test_no_other_file_is_named_boundary_patch_material(self):
        # the driver applies only lineages/lineage-10/boundary.patch; the parked look/feed patches keep other names
        self.assertTrue((L10 / "feed-imx678.patch").is_file())
        self.assertTrue((L10 / "feed-imx678.patch").read_text().startswith("NOT in lineage 10"))
        for p in L10.glob("*.patch"):
            # D110's veil-scrub.patch is folded into boundary.patch (the driver applies only that file)
            self.assertNotEqual(p.name, "veil-scrub.patch")
            if p.name != "boundary.patch":
                self.assertFalse(set(files(p.read_text())) & set(files(PATCH.read_text())), p.name)


if __name__ == "__main__":
    unittest.main()
