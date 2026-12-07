"""L12 -> L13 gap (diag/l12-l13-gap-procedure.md step 3e): lineage 13's boundary patch (lineages/lineage-13/boundary.patch),
a fresh P4a dev seed page 969000-969999 (the dev offsets ran out with lineage 12; guard keeps +12..+15 of 968000). Written
in the gap, not pre-registered (its header says so). It applies to main's stage/exam.py (or, after the 12 -> 13
boundary, is applied), leaves lineage 5's and lineage 9's patches reading as applied, its pages are the driver's
SEED_PAGES, the new page is disjoint from every used seed, forbidden range and held-out range, and lineage 13's seeds
moved from lineage 12's exam (scripts/lineages.py next_owned_seeds, what scripts/era2.py plan --step 5 calls) compile
only with it.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_boundary_patch13.py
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


TL = _load("test_lineages_for_boundary_patch13", REPO / "scripts/tests/test_lineages.py")
L = TL.L
PATCH13 = REPO / "lineages/lineage-13/boundary.patch"
NEW = {"dev": ((969000, 969999),), "guard": ()}
OLD_DEV = ((963000, 963999), (964000, 964999), (966000, 966999), (967000, 967999))   # lineages 5 and 9's pages
OLD_GUARD = ((965000, 965999), (968000, 968999))
# a8e4642d (L14 freeze stack, STACK-MANIFEST cb59223c; Gate 3 R2-FA2-B / R2-FA2-B-A1 rev 3) appended lineage 14's practice
# train page to stage/exam.py directly below lineage 13's added lines, i.e. inside the 3 lines of trailing git context
# lineage 13's patch carries. The page is the intended change; it only means lineage 13's patch reverse-applies on main
# once these 3 lines are taken out of a copy (the driver checks a boundary patch only at its own boundary, 12 -> 13).
L14_TRAIN_LINES = (
    "# L14 Gate 3 (R2-FA2-B / R2-FA2-B-A1 rev 3): dedicated disjoint train page (941000-941999) for dynamics practice\n"
    "# orders, appended here below lineage 13's lines so earlier boundary patches still read as applied.\n"
    'SPLIT_PAGES = {**SPLIT_PAGES, "train": SPLIT_PAGES.get("train", ()) + ((941000, 941999),)}\n')
L14_TRAIN = ((941000, 941999),)


def reverse_check(cwd: Path, pf: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "apply", "--check", "--reverse", str(pf)], cwd=cwd, capture_output=True, text=True,
                          timeout=60)


def reverse_check_before_l14(stage_dir: Path, pf: Path) -> subprocess.CompletedProcess | None:
    """The reverse check on a copy of stage_dir's exam.py without a8e4642d's L14 train-page lines (None: not there)."""
    text = (stage_dir / "exam.py").read_text()
    if text.count(L14_TRAIN_LINES) != 1:
        return None
    d = Path(tempfile.mkdtemp(prefix="jh-bp13pre-"))
    try:
        (d / "stage").mkdir()
        (d / "stage/exam.py").write_text(text.replace(L14_TRAIN_LINES, ""))
        return reverse_check(d, pf)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def patched_exam(tmp: Path):
    """stage/exam.py with lineage 13's patch (a copy; already patched on main after the boundary: as it is)."""
    (tmp / "stage").mkdir(parents=True)
    shutil.copy2(REPO / "stage/exam.py", tmp / "stage/exam.py")
    fwd = subprocess.run(["git", "apply", "--check", str(PATCH13)], cwd=tmp, capture_output=True, text=True, timeout=60)
    if fwd.returncode == 0:
        subprocess.run(["git", "apply", str(PATCH13)], cwd=tmp, check=True, capture_output=True, timeout=60)
        applied = False
    else:   # after the 12 -> 13 boundary: main already has it
        rev = reverse_check(tmp, PATCH13)
        if rev.returncode:   # from a8e4642d on: lineage 14's train page sits in the patch's trailing context
            rev = reverse_check_before_l14(tmp / "stage", PATCH13) or rev
        if rev.returncode:
            raise AssertionError(f"lineage 13's patch neither applies nor is applied: {fwd.stderr}")
        applied = True
    return _load(f"exam_patched13_{id(tmp)}", tmp / "stage/exam.py"), applied


def overlaps(a: int, b: int, lo: int, hi: int) -> bool:
    return a <= hi and lo <= b


def inside(s) -> bool:
    return any(lo <= int(s) <= hi for v in NEW.values() for lo, hi in v)


class Patch13(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-bp13-"))
        self.X, self.applied = patched_exam(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_applies_to_main_and_touches_only_the_frozen_compiler(self):
        text = PATCH13.read_text()
        self.assertEqual(L.patch_files(text), ["stage/exam.py"])
        self.assertIn("L12 -> L13 gap", L.patch_summary(text))
        self.assertIn("NOT pre-registered", text.split("\ndiff --git ", 1)[0])   # written in the gap: said so
        now = _load("exam_now13", REPO / "stage/exam.py")
        self.assertEqual(self.X.SPLITS, now.SPLITS)                  # the old ranges are kept
        self.assertEqual(self.X.FORBIDDEN, now.FORBIDDEN)
        self.assertEqual(self.X.SEALED, now.SEALED)
        if not self.applied:   # main before the boundary: lineage 9's pages only, the new one refused
            self.assertEqual(now.SPLIT_PAGES, {"dev": OLD_DEV, "guard": OLD_GUARD})
            with self.assertRaises(now.Refused):
                now.check_seed(969000, "dev")
        self.assertEqual({k: v for k, v in self.X.SPLIT_PAGES.items() if k != "train"},
                         {"dev": OLD_DEV + NEW["dev"], "guard": OLD_GUARD})
        # the only other page: lineage 14's practice train page (a8e4642d), once it is on main
        l14 = L14_TRAIN_LINES in (REPO / "stage/exam.py").read_text()
        self.assertEqual(self.X.SPLIT_PAGES.get("train", ()), L14_TRAIN if l14 else ())

    def test_earlier_boundary_patches_still_read_as_applied(self):
        # the driver and their tests detect an applied patch by its reverse: lineage 13's lines must not disturb lineage
        # 5's or lineage 9's (stage/exam.py) or lineage 8's (stage/firsttime.py)
        d = self.tmp / "all"
        shutil.copytree(REPO / "stage", d / "stage", ignore=shutil.ignore_patterns("__pycache__", "tests"))
        shutil.copy2(self.tmp / "stage/exam.py", d / "stage/exam.py")
        for k in (5, 8, 9, 13):
            pf = REPO / f"lineages/lineage-{k}/boundary.patch"
            r = reverse_check(d, pf)
            if r.returncode and k == 13:   # a8e4642d's L14 train-page lines in lineage 13's context: without them
                r = reverse_check_before_l14(d / "stage", pf) or r
            self.assertEqual(r.returncode, 0, f"lineage {k}: {r.stderr}")

    def test_its_pages_are_the_drivers_seed_pages(self):
        for split, starts in L.SEED_PAGES.items():
            self.assertEqual(starts[0], self.X.SPLITS[split][0])
            self.assertEqual([lo for lo, _hi in self.X.SPLIT_PAGES[split]], list(starts[1:]))
            for lo, hi in self.X.SPLIT_PAGES[split]:
                self.assertEqual(hi - lo + 1, L.PAGE_SIZE)

    def test_new_page_is_disjoint_from_every_range(self):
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
            for a, b in OLD_DEV + OLD_GUARD:
                self.assertFalse(overlaps(a, b, lo, hi))
            self.X.check_seed(lo, "dev")
            self.X.check_seed(hi, "dev")
            with self.assertRaises(self.X.Refused):                  # a dev page compiles for dev only
                self.X.check_seed(lo, "guard")

    def test_new_page_holds_no_used_seed(self):
        from stage import seedcheck as SC
        for label, p in SC.earlier_exams(REPO, 13):                   # every earlier lineage's exam, all splits
            for k, v in SC.exam_seeds(json.loads(p.read_text())).items():
                self.assertFalse([s for s in v if inside(s)], f"{label} {k}")
        root = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "seeds"
        used = root / "used.json"
        if used.is_file():                                            # the freeze's union (absent in CI's sim root)
            u = json.loads(used.read_text())
            hit = sorted({int(s) for s in u.get("union") or [] if inside(s)})
            if int(u.get("for_lineage") or 0) <= 13:                  # the union lineage 13 is frozen against: none
                self.assertEqual(len(hit), 0, "used seed(s) in lineage 13's dev page")   # a count, never the seeds
            else:   # a later freeze's union holds what the exams from lineage 13 on drew from the page; nothing else
                own = set()
                for n in range(13, int(u["for_lineage"])):
                    ex = json.loads((REPO / f"pack/exams/lineage-{n}.json").read_text())
                    own |= {int(s) for v in SC.exam_seeds(ex).values() for s in v if inside(s)}
                self.assertEqual(len([s for s in hit if s not in own]), 0,
                                 "used seed(s) in lineage 13's dev page that no exam from lineage 13 on drew")


class Lineage13Seeds(unittest.TestCase):
    """Lineage 13's seeds moved from lineage 12's exam (next_owned_seeds: era2.py plan's seeds step)."""

    @classmethod
    def setUpClass(cls):
        cls.E2 = _load("era2_for_bp13", REPO / "scripts/era2.py")
        cls.exam12 = json.loads((REPO / "pack/exams/lineage-12.json").read_text())
        cls.exam13 = {**json.loads(json.dumps(cls.exam12)), **L.next_owned_seeds(cls.exam12)}

    def test_dev_and_guard_seeds_resolve_inside_the_pages(self):
        from stage import seedcheck as SC
        e = self.exam13
        self.assertEqual((e["seeds"]["dev_base"], e["seeds"]["guard_base"]), (969000, 968012))
        self.assertEqual(e["seed_scheme"]["owned"], {"dev": [0, 5], "guard": [12, 15]})
        s = SC.exam_seeds(e)
        dev, guard = s["dev-off"] | s["dev-on"], s["guard"]
        self.assertTrue(dev and guard)
        self.assertTrue(all(969000 <= x <= 969999 and 0 <= x % 20 <= 5 for x in dev), len(dev))
        self.assertTrue(all(968000 <= x <= 968999 and 12 <= x % 20 <= 15 for x in guard), len(guard))
        tmp = Path(tempfile.mkdtemp(prefix="jh-bp13s-"))
        try:
            X, _ = patched_exam(tmp)
            for x in dev:
                X.check_seed(x, "dev")
            for x in guard:
                X.check_seed(x, "guard")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        sp = self.E2.seed_pages(13, e)
        self.assertEqual((sp["dev"]["page"], sp["guard"]["page"]), (969000, 968000))
        self.assertNotIn("REFUSED", sp["dev"]["by"] + sp["guard"]["by"])
        self.assertEqual(sp["guard"]["by"], "main")

    def test_never_an_earlier_lineages_layout(self):
        from stage import seedcheck as SC
        s = SC.exam_seeds(self.exam13)
        mine = s["dev-off"] | s["dev-on"] | s["guard"]
        self.assertFalse(s["dev-off"] & s["guard"])
        for label, p in SC.earlier_exams(REPO, 13):
            ek = SC.exam_seeds(json.loads(p.read_text()))
            self.assertFalse(mine & (ek["dev-off"] | ek["dev-on"] | ek["guard"] | ek["train"]), label)

    def test_a_missing_patch_is_reported_as_refused(self):
        if self.E2.frozen_compiler(13)[1] is None:   # after the boundary: main compiles them itself
            self.skipTest("lineage 13's patch is applied on main")
        tmp = Path(tempfile.mkdtemp(prefix="jh-bp13r-"))
        try:
            (tmp / "stage").mkdir()
            shutil.copy2(REPO / "stage/exam.py", tmp / "stage/exam.py")
            sp = self.E2.seed_pages(13, self.exam13, repo=tmp)   # a repo with no lineages/lineage-13/boundary.patch
            self.assertTrue(sp["dev"]["by"].startswith("REFUSED"), sp["dev"]["by"][:80])
            self.assertEqual(sp["guard"]["by"], "main")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_guard_runs_out_at_lineage_14(self):
        with self.assertRaises(L.Blocked):
            L.next_owned_seeds(self.exam13)


if __name__ == "__main__":
    unittest.main()
