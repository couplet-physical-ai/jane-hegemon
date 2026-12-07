"""D99 implementation note 2: lineage 9's pre-registered boundary patch (lineages/lineage-9/boundary.patch), fresh P4a
seed pages for Era 2 step 1 (dev 966000-967999, guard 968000-968999). It applies to main's stage/exam.py (or, after the
8 -> 9 boundary, is applied), its pages are the driver's SEED_PAGES, they are disjoint from every used seed, forbidden
range and held-out range, and scripts/era2.py plan --step 1 resolves lineage 9's dev / guard seeds inside them.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_boundary_patch9.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TL = _load("test_lineages_for_boundary_patch9", REPO / "scripts/tests/test_lineages.py")
L = TL.L
PATCH9 = REPO / "lineages/lineage-9/boundary.patch"
NEW = {"dev": ((966000, 966999), (967000, 967999)), "guard": ((968000, 968999),)}


def patched_exam(tmp: Path):
    """stage/exam.py with lineage 9's patch (a copy; already patched on main after the boundary: as it is)."""
    (tmp / "stage").mkdir(parents=True)
    shutil.copy2(REPO / "stage/exam.py", tmp / "stage/exam.py")
    fwd = subprocess.run(["git", "apply", "--check", str(PATCH9)], cwd=tmp, capture_output=True, text=True, timeout=60)
    if fwd.returncode == 0:
        subprocess.run(["git", "apply", str(PATCH9)], cwd=tmp, check=True, capture_output=True, timeout=60)
        applied = False
    else:   # after the 8 -> 9 boundary: main already has it
        rev = subprocess.run(["git", "apply", "--check", "--reverse", str(PATCH9)], cwd=tmp, capture_output=True,
                             text=True, timeout=60)
        if rev.returncode:
            raise AssertionError(f"lineage 9's patch neither applies nor is applied: {fwd.stderr}")
        applied = True
    return _load(f"exam_patched9_{id(tmp)}", tmp / "stage/exam.py"), applied


def overlaps(a: int, b: int, lo: int, hi: int) -> bool:
    return a <= hi and lo <= b


class Patch9(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-bp9-"))
        self.X, self.applied = patched_exam(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_applies_to_main_and_touches_only_the_frozen_compiler(self):
        text = PATCH9.read_text()
        self.assertEqual(L.patch_files(text), ["stage/exam.py"])
        self.assertIn("D99", L.patch_summary(text))
        now = _load("exam_now9", REPO / "stage/exam.py")
        self.assertEqual(self.X.SPLITS, now.SPLITS)                  # the old ranges are kept
        self.assertEqual(self.X.FORBIDDEN, now.FORBIDDEN)
        self.assertEqual(self.X.SEALED, now.SEALED)
        if not self.applied:   # main before the boundary: only the D81 pages, the new ones refused
            self.assertEqual(now.SPLIT_PAGES, {"dev": ((963000, 963999), (964000, 964999)), "guard": ((965000, 965999),)})
            with self.assertRaises(now.Refused):
                now.check_seed(966000, "dev")
        for split, pages in now.SPLIT_PAGES.items():               # every old page is kept, the new ones appended
            self.assertEqual(self.X.SPLIT_PAGES[split][:len(pages)], pages)
        # lineage 9's pages (a later boundary patch appends after them: lineage 13's dev 969000); the dev and guard
        # splits only: a8e4642d (L14 Gate 3) adds a "train" split page 941000-941999, outside lineage 9's range
        self.assertEqual({k: tuple(p for p in v if 966000 <= p[0] <= 968000) for k, v in self.X.SPLIT_PAGES.items()
                          if k in NEW}, NEW)
        self.assertFalse([p for p in self.X.SPLIT_PAGES.get("train", ()) if 966000 <= p[0] <= 968999])

    def test_earlier_boundary_patches_still_read_as_applied(self):
        # the driver and D81's tests detect an applied patch by its reverse; lineage 9's must not disturb lineage 5's
        # (stage/exam.py) or lineage 8's (stage/firsttime.py) lines
        d = self.tmp / "both"
        shutil.copytree(REPO / "stage", d / "stage", ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shutil.copy2(self.tmp / "stage/exam.py", d / "stage/exam.py")
        for k in (5, 8):
            pf = REPO / f"lineages/lineage-{k}/boundary.patch"
            r = subprocess.run(["git", "apply", "--check", "--reverse", str(pf)], cwd=d, capture_output=True, text=True,
                               timeout=60)
            self.assertEqual(r.returncode, 0, f"lineage {k}: {r.stderr}")

    def test_its_pages_are_the_drivers_seed_pages(self):
        # lineage 9's pages are the driver's list up to them; later boundary patches append theirs (lineage 13's dev
        # 969000, tests/test_boundary_patch13.py), which main's compiler takes only once their patch is applied
        for split, starts in L.SEED_PAGES.items():
            self.assertEqual(starts[0], self.X.SPLITS[split][0])
            pages = [lo for lo, _hi in self.X.SPLIT_PAGES[split]]
            self.assertEqual(pages[:len(starts) - 1], list(starts[1:len(pages) + 1]))
        self.assertEqual([p for p in L.SEED_PAGES["dev"] if p <= 967000][-2:], [966000, 967000])
        self.assertEqual(L.SEED_PAGES["guard"][-1], 968000)

    def test_new_pages_are_disjoint_from_every_range(self):
        from stage import seedcheck as SC
        pages = [p for v in NEW.values() for p in v]
        for lo, hi in pages:
            self.assertEqual(hi - lo + 1, L.PAGE_SIZE)
            for a, b, why in self.X.FORBIDDEN:
                self.assertFalse(overlaps(a, b, lo, hi), why)
            for name, (a, b) in self.X.SPLITS.items():                # train, dev, guard, parity, held-out
                self.assertFalse(overlaps(a, b, lo, hi), name)
            self.assertFalse(overlaps(*self.X.SEALED, lo, hi))        # robo-novel's sealed block
            for what, a, b in SC.RANGES:                              # incl. the Vault's held-out block 970000-979999
                self.assertFalse(overlaps(a, b, lo, hi), what)
            self.assertFalse(overlaps(970000, 979999, lo, hi))
            for split, old in (("dev", ((963000, 963999), (964000, 964999))), ("guard", ((965000, 965999),))):
                for a, b in old:
                    self.assertFalse(overlaps(a, b, lo, hi), split)
        for i, (lo, hi) in enumerate(pages):                          # and from each other
            for a, b in pages[i + 1:]:
                self.assertFalse(overlaps(a, b, lo, hi))
        for split, ps in NEW.items():                                 # each split's own pages compile for it only
            other = "guard" if split == "dev" else "dev"
            for lo, hi in ps:
                self.X.check_seed(lo, split)
                self.X.check_seed(hi, split)
                with self.assertRaises(self.X.Refused):
                    self.X.check_seed(lo, other)

    def test_new_pages_hold_no_used_seed(self):
        from stage import seedcheck as SC
        inside = lambda s: any(lo <= int(s) <= hi for v in NEW.values() for lo, hi in v)   # noqa: E731
        for label, p in SC.earlier_exams(REPO, 9):                    # every earlier lineage's exam, all splits
            for k, v in SC.exam_seeds(json.loads(p.read_text())).items():
                self.assertFalse([s for s in v if inside(s)], f"{label} {k}")
        used = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "seeds" / "used.json"
        if used.is_file():                                            # the freeze's union (absent in CI's sim root)
            u = json.loads(used.read_text())
            hit = sorted({int(s) for s in u.get("union") or [] if inside(s)})
            if int(u.get("for_lineage") or 0) <= 9:                   # the union lineage 9 was frozen against: none
                self.assertFalse(hit)
            else:
                # A later freeze's union holds what the exams from lineage 9 on drew from these pages, as it should:
                # they stay the driver's SEED_PAGES and each exam scores its own offsets of every stride
                # (seed_scheme.owned: lineage 10 dev 6-11 / guard 0-3 next to lineage 9's dev 0-5 / guard 12-15).
                # Nothing else may be in them. Lineage 10's freeze (20:48:59Z Nov 24): exactly lineage 9's own 47;
                # lineage 11's (21:49Z Nov 25, sources incl. "lineage-10 exam" and "runs/lineage-10"): lineage 9's
                # and lineage 10's own, disjoint.
                own = set()
                for n in range(9, int(u["for_lineage"])):
                    ex = json.loads((REPO / f"pack/exams/lineage-{n}.json").read_text())
                    own |= {int(s) for v in SC.exam_seeds(ex).values() for s in v if inside(s)}
                # Also allow recorded offline probe runs (e.g. runs/probe-l13) that drew their own disjoint seeds
                # inside the L12 dev page and were already recorded in used.json so no future exam reuses them.
                for k, v in (u.get("sources") or {}).items():
                    if str(k).startswith("runs/probe-"):
                        ss = v.get("seeds") if isinstance(v, dict) else (v if isinstance(v, list) else [])
                        own |= {int(s) for s in ss if inside(s)}
                stray = [s for s in hit if s not in own]      # a count in the message, never the seeds
                self.assertEqual(len(stray), 0, f"used seed(s) in lineage 9's pages that no exam from lineage 9 to "
                                                f"{int(u['for_lineage']) - 1} drew")


class Step1Seeds(unittest.TestCase):
    """The dry-run exam of Era 2 step 1 (scripts/era2.py plan --step 1 from lineage 8's exam)."""

    @classmethod
    def setUpClass(cls):
        cls.E2 = _load("era2_for_bp9", REPO / "scripts/era2.py")
        exams = REPO / "pack/exams"
        exam8 = json.loads((exams / "lineage-8.json").read_text())
        ledger = json.loads((REPO / "tasks/diversity-ledger.json").read_text())
        cls.out = cls.E2.plan_step(1, 9, exam8, REPO / "tasks", ledger, cls.E2.used_ids(exams, 8))
        cls.exam8 = exam8

    def test_dev_and_guard_seeds_resolve_inside_the_pages(self):
        from stage import seedcheck as SC
        e, r = self.out["exam"], self.out["report"]
        self.assertEqual(r["seeds"], "moved to fresh offsets")
        self.assertEqual((e["seeds"]["dev_base"], e["seeds"]["guard_base"]), (966000, 965012))
        self.assertEqual(e["seed_scheme"]["owned"], {"dev": [0, 5], "guard": [12, 15]})
        s = SC.exam_seeds(e)
        dev, guard = s["dev-off"] | s["dev-on"], s["guard"]
        self.assertTrue(dev and guard)
        self.assertTrue(all(966000 <= x <= 966999 and 0 <= x % 20 <= 5 for x in dev), sorted(dev))
        self.assertTrue(all(965000 <= x <= 965999 and 12 <= x % 20 <= 15 for x in guard), sorted(guard))
        tmp = Path(tempfile.mkdtemp(prefix="jh-bp9s-"))
        try:
            X, _ = patched_exam(tmp)
            for x in dev:
                X.check_seed(x, "dev")
            for x in guard:
                X.check_seed(x, "guard")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        sp = r["seed_pages"]
        self.assertEqual((sp["dev"]["page"], sp["guard"]["page"]), (966000, 965000))
        self.assertNotIn("REFUSED", sp["dev"]["by"] + sp["guard"]["by"])
        self.assertEqual(sp["guard"]["by"], "main")
        self.assertFalse([p for p in r["problems"] if "seeds" in p])

    def test_never_an_earlier_lineages_layout(self):
        from stage import seedcheck as SC
        s = SC.exam_seeds(self.out["exam"])
        mine = s["dev-off"] | s["dev-on"] | s["guard"]
        self.assertFalse(s["dev-off"] & s["guard"])
        for label, p in SC.earlier_exams(REPO, 9):
            ek = SC.exam_seeds(json.loads(p.read_text()))
            self.assertFalse(mine & (ek["dev-off"] | ek["dev-on"] | ek["guard"] | ek["train"]), label)

    def test_a_missing_patch_is_reported_as_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-bp9r-"))
        try:
            (tmp / "stage").mkdir()
            shutil.copy2(REPO / "stage/exam.py", tmp / "stage/exam.py")
            if self.E2.frozen_compiler(9)[1] is None:   # after the boundary: main compiles them itself
                self.skipTest("lineage 9's patch is applied on main")
            sp = self.E2.seed_pages(9, self.out["exam"], repo=tmp)   # a repo with no lineages/lineage-9/boundary.patch
            self.assertTrue(sp["dev"]["by"].startswith("REFUSED"), sp["dev"])
            self.assertEqual(sp["guard"]["by"], "main")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
