"""jh-genstage (2026-11-28): the lane batches' stage wrappers (veil.dressing / veil.lighting / data.multiscene) write into
the lab's per-run generated-stage dir.

Physical-ai-lab world-l12-gen gives learning.eval.batch a per-run stage dir, gen_dir(out, cond) =
learning/eval/_gen/<out.name>/<sha256(realpath(out))[:10]>/<cond>, so two runs whose --out dirs share a basename (two
worktree bundles, one lab tree, the same task + condition + seed) never write the same stage. The wrappers follow it
(veil.dressing.batch.gen_dir); on an older lab tree (no batch.gen_dir) they keep learning/eval/_gen/<out.name>/<cond>.
Either way the dir sits under _gen/<out.name> (a lineage lane's own _gen dir: cellpkg removes it, epsandbox binds it)."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path

from veil import dressing as VD
from veil.dressing import batch as DB


def _lab_gen_dir(out, cond):   # physical-ai-lab world-l12-gen learning/eval/batch.py gen_dir (bfa597d)
    tag = hashlib.sha256(os.path.realpath(os.path.expanduser(str(out))).encode()).hexdigest()[:10]
    return Path("learning/eval/_gen") / Path(out).name / tag / cond


EPISODE = "#usda 1.0\n(\n    defaultPrim = \"World\"\n)\n\ndef Xform \"World\"\n{\n}\n"


class GenDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-genstage-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_per_run_lab_tree(self):
        B = types.SimpleNamespace(REPO=str(self.tmp), gen_dir=_lab_gen_dir)
        a, b = self.tmp / "wt-a" / "out", self.tmp / "wt-b" / "out"
        ga, gb = DB.gen_dir(B, a, "nominal"), DB.gen_dir(B, b, "nominal")
        self.assertNotEqual(ga, gb)
        self.assertEqual(ga, self.tmp / _lab_gen_dir(a, "nominal"))
        for g in (ga, gb):
            self.assertEqual(g.relative_to(self.tmp).parts[:4], ("learning", "eval", "_gen", "out"))
        self.assertEqual(DB.gen_dir(B, a, "nominal"), ga)   # stable

    def test_older_lab_tree(self):
        B = types.SimpleNamespace(REPO=str(self.tmp))
        self.assertEqual(DB.gen_dir(B, self.tmp / "runs" / "lane-001", "nominal"),
                         self.tmp / "learning/eval/_gen/lane-001/nominal")

    def test_dressed_stages_of_two_runs_with_one_basename_differ(self):
        ep = self.tmp / "ep.usda"
        ep.write_text(EPISODE)
        B = types.SimpleNamespace(REPO=str(self.tmp), gen_dir=_lab_gen_dir,
                                  server_for=lambda s, out, task: (str(ep), {}))
        DB.install(B)
        s = {"seed": 960001, "lab_dressing": VD.layer_id("p4a")}
        sa, _ = B.server_for(s, self.tmp / "wt-a" / "out", None)
        sb, _ = B.server_for(s, self.tmp / "wt-b" / "out", None)
        self.assertNotEqual(sa, sb)
        self.assertTrue(Path(sa).is_file() and Path(sb).is_file())
        self.assertEqual(Path(sa).parent, self.tmp / _lab_gen_dir(self.tmp / "wt-a" / "out", "nominal"))


if __name__ == "__main__":
    unittest.main()
