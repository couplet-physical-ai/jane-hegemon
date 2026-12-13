"""tasks.kit.dressing: the box-side mirror of a task's pinned dressing files (no network: a fake fetcher)."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tasks.kit import dressing as D
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[3]

FILES = {"Isaac/6.1/Isaac/Environments/Office/Props/SM_Box.usd": b"#usda 1.0\n",
         "Isaac/6.1/Isaac/Environments/Office/Materials/Textures/box_albedo.png": b"\x89PNG fake"}


class Ensure(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ft-dress-"))
        self.td = self.tmp / "T499"
        (self.td / "isaac").mkdir(parents=True)
        (self.td / "isaac" / "dressing.json").write_text(json.dumps({"files": [
            {"path": k, "sha256": hashlib.sha256(v).hexdigest(), "size": len(v)} for k, v in FILES.items()]}))
        self.root = self.tmp / "mirror"
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fetch(self, url, dest):
        self.calls.append(url)
        rel = url[len(D.ASSET_BASE) + 1:]
        dest.write_bytes(FILES[rel])

    def test_fetches_pins_and_links(self):
        self.assertTrue(D.ensure(self.td, fetch=self.fetch, root=self.root))
        self.assertEqual(len(self.calls), 2)
        link = self.td / "isaac" / "dressing"
        self.assertTrue(link.is_symlink())
        for k, v in FILES.items():
            self.assertEqual((link / k).read_bytes(), v)
        # a second episode on the same box fetches nothing
        self.assertTrue(D.ensure(self.td, fetch=self.fetch, root=self.root))
        self.assertEqual(len(self.calls), 2)

    def test_refetches_a_corrupt_file_and_fails_open(self):
        D.ensure(self.td, fetch=self.fetch, root=self.root)
        bad = self.root / next(iter(FILES))
        bad.write_bytes(b"truncated")
        self.assertTrue(D.ensure(self.td, fetch=self.fetch, root=self.root))
        self.assertEqual(len(self.calls), 3)

        def broken(url, dest):
            raise OSError("no route")
        bad.unlink()
        with mock.patch.object(D.time, "sleep", lambda s: None):
            self.assertFalse(D.ensure(self.td, fetch=broken, root=self.root))   # logged, the episode goes on

    def test_no_manifest_is_untouched(self):
        for tid in ("T302", "T306"):   # lineage 3's tasks: no local dressing, nothing written into their package
            td = REPO / "tasks" / tid
            self.assertFalse((td / D.MANIFEST).exists())
            self.assertFalse(json.loads((td / "task.json").read_text()).get("dressing_local", False))
            self.assertTrue(D.ensure(td, fetch=self.fetch, root=self.root))
            self.assertFalse((td / "isaac" / "dressing").exists())
        self.assertEqual(self.calls, [])

    def test_local_tasks_reference_the_mirror_not_https(self):
        for td in sorted((REPO / "tasks").glob("T4*")):
            t = json.loads((td / "task.json").read_text())
            if not t.get("dressing_local") or WH.subtest_skip(self, WH.isaac_reason(td, dressed_only=False), task=td.name):
                continue
            txt = (td / "isaac" / "setting.usda").read_text()
            self.assertNotIn("@https://", txt, td.name)
            man = json.loads((td / D.MANIFEST).read_text())
            refs = {ln.split("@./dressing/", 1)[1].split("@", 1)[0] for ln in txt.splitlines() if "@./dressing/" in ln}
            self.assertTrue(refs and refs <= {f["path"] for f in man["files"]}, td.name)


if __name__ == "__main__":
    unittest.main()
