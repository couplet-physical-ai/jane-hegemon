"""D81: a lineage's pre-registered boundary patch (lineages/lineage-N/boundary.patch, a `git diff` of frozen files) applied
by scripts/lineages.py at the N-1 -> N boundary (Driver.boundary_patch), and lineage 5's own patch: it applies to main,
touches only the frozen compiler, and its seed pages are the driver's SEED_PAGES.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_boundary_patch.py
"""
from __future__ import annotations

import importlib.util
import json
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


TL = _load("test_lineages_for_boundary_patch", REPO / "scripts/tests/test_lineages.py")
L = TL.L
PATCH5 = REPO / "lineages/lineage-5/boundary.patch"
LINEAGE5_PAGES = {"dev": (963000, 964000), "guard": (965000,)}   # D81

FROZEN_V1 = "RANGE = (1, 9)\n\n\ndef ok(x):\n    return RANGE[0] <= x <= RANGE[1]\n"
FROZEN_V2 = "RANGE = (1, 9)\nPAGES = ((20, 29),)\n\n\ndef ok(x):\n    return RANGE[0] <= x <= RANGE[1] or any(a <= x <= b for a, b in PAGES)\n"


def make_patch(old: str, new: str, rel: str = "stage/frozen.py", header: str = "D99: widen the range") -> str:
    d = Path(tempfile.mkdtemp(prefix="jh-bp-"))
    try:
        TL.git(d, "init", "-q")
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(old)
        TL.git(d, "add", "-A")
        TL.git(d, "commit", "-q", "-m", "x")
        (d / rel).write_text(new)
        return (header + "\n\nfree text git apply ignores\n\n" if header else "") + TL.git(d, "diff")
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Lineage5Patch(unittest.TestCase):
    """The committed lineages/lineage-5/boundary.patch against this checkout."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-bp5-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def patched_exam_module(self):
        """stage/exam.py with lineage 5's patch (a copy; already patched on main: as it is)."""
        text = PATCH5.read_text()
        self.assertEqual(L.patch_files(text), ["stage/exam.py"])
        d = self.tmp / "repo"
        (d / "stage").mkdir(parents=True)
        shutil.copy2(REPO / "stage/exam.py", d / "stage/exam.py")
        TL.git(d, "init", "-q")
        fwd = subprocess.run(["git", "apply", "--check", str(PATCH5)], cwd=d, capture_output=True, text=True)
        if fwd.returncode == 0:
            subprocess.run(["git", "apply", str(PATCH5)], cwd=d, check=True, capture_output=True)
            applied = False
        else:   # after the 4 -> 5 boundary: main already has it
            rev = subprocess.run(["git", "apply", "--check", "--reverse", str(PATCH5)], cwd=d, capture_output=True, text=True)
            self.assertEqual(rev.returncode, 0, f"the patch neither applies nor is applied: {fwd.stderr}")
            applied = True
        return _load(f"exam_patched_{id(self)}", d / "stage/exam.py"), applied

    def test_applies_and_touches_only_the_frozen_compiler(self):
        X, _ = self.patched_exam_module()
        pack = (REPO / "pack/pack.ts").read_text()
        self.assertIn('"stage/exam.py"', pack[pack.index("export function frozenFiles"):])
        self.assertIn("D81", L.patch_summary(PATCH5.read_text()))
        self.assertEqual(X.SPLITS, _load("exam_now", REPO / "stage/exam.py").SPLITS)   # the old ranges are kept

    def test_its_pages_are_the_drivers_seed_pages(self):
        X, _ = self.patched_exam_module()
        for split, starts in L.SEED_PAGES.items():
            self.assertEqual(starts[0], X.SPLITS[split][0])
            # lineage 5's pages lead the driver's list (later boundary patches append theirs: lineage 9's, D99 note 2)
            pages = [lo for lo, _hi in X.SPLIT_PAGES.get(split, ())]
            self.assertEqual(pages[:len(LINEAGE5_PAGES[split])], list(LINEAGE5_PAGES[split]))
            self.assertEqual(list(starts[1:len(LINEAGE5_PAGES[split]) + 1]), list(LINEAGE5_PAGES[split]))
            for lo, hi in X.SPLIT_PAGES.get(split, ()):
                self.assertEqual(hi - lo + 1, L.PAGE_SIZE)
                for a, b, _why in X.FORBIDDEN:
                    self.assertFalse(a <= hi and lo <= b)
                for name, (a, b) in X.SPLITS.items():
                    self.assertFalse(a <= hi and lo <= b, name)

    def test_lineage5_seeds_need_it_and_pass_it(self):
        X, applied = self.patched_exam_module()
        from stage import exam as now
        from stage import seedcheck
        e5 = json.loads((REPO / "pack/exams/lineage-5.json").read_text())
        s = seedcheck.exam_seeds(e5)
        self.assertEqual(len(s["dev-off"]), 182)
        self.assertEqual(min(s["dev-off"]), 963000)
        self.assertLessEqual(max(s["dev-off"]), 963999)
        self.assertTrue(s["dev-on"] <= s["dev-off"])
        for split, key in (("dev", "dev-off"), ("guard", "guard")):
            for seed in s[key]:
                X.check_seed(seed, split)
        if not applied:   # main before the boundary: the frozen compiler still refuses them
            with self.assertRaises(now.Refused):
                now.check_seed(963000, "dev")
        for k in range(2, 5):   # never an earlier lineage's dev / guard layout
            ek = seedcheck.exam_seeds(json.loads((REPO / f"pack/exams/lineage-{k}.json").read_text()))
            self.assertFalse((s["dev-off"] | s["guard"]) & (ek["dev-off"] | ek["guard"] | ek["train"]), k)


class DriverPatch(TL.World_):
    """The boundary 2 -> 3 with lineages/lineage-3/boundary.patch on origin/main."""

    def push(self, files: dict[str, str], msg: str) -> None:
        repo = self.tmp / "hegemon"
        if not repo.exists():
            TL.git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        TL.git(repo, "pull", "-q", "origin", "main")
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        TL.git(repo, "add", "-A")
        TL.git(repo, "commit", "-q", "-m", msg)
        TL.git(repo, "push", "-q", "origin", "HEAD:main")

    def end(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(TL.stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()

    def log(self) -> list[str]:
        return subprocess.run(["git", "--git-dir", str(self.origin), "log", "--format=%s", "main"], capture_output=True,
                              text=True).stdout.splitlines()

    def freezes(self) -> list:
        return [c for c in self.w.calls if c[0] == "freeze"]

    def test_applied_once_at_the_boundary_before_the_exam_and_the_freeze(self):
        self.push({"stage/frozen.py": FROZEN_V1}, "the frozen file")
        self.push({"lineages/lineage-3/boundary.patch": make_patch(FROZEN_V1, FROZEN_V2)}, "pre-registered patch")
        self.end()
        self.assertEqual(self.origin_file("stage/frozen.py"), FROZEN_V1)   # lineage 2 ended; the boundary not yet run
        self.d.tick()
        self.assertEqual(self.origin_file("stage/frozen.py"), FROZEN_V2)
        log = self.log()
        msg = "lineage 3 boundary patch (D99: widen the range)"
        self.assertEqual(log.count(msg), 1)
        self.assertLess(log.index(next(m for m in log if m.startswith("lineage 3 exam"))), log.index(msg))   # newest first
        self.assertEqual(TL.git(self.live, "show", "HEAD:stage/frozen.py"), FROZEN_V2)   # pulled before the freeze
        self.assertEqual(len(self.freezes()), 1)
        bp = self.driver_json(2)["boundary"]["boundary_patch"]
        self.assertEqual((bp["result"], bp["files"]), ("applied", ["stage/frozen.py"]))
        led = [json.loads(x) for x in (self.runs / "lineage-3/change-ledger.jsonl").read_text().splitlines()]
        row = [r for r in led if r.get("subject") == "boundary-patch"]
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0]["kind"], "change-applied")
        self.assertIn("applied on origin/main at the 2 -> 3 boundary", row[0]["summary"])
        self.assertIn("boundary patch lineages/lineage-3/boundary.patch", (self.r2 / "events.jsonl").read_text())
        self.d.tick()
        self.assertEqual(self.log().count(msg), 1)                         # once

    def test_already_applied_is_a_no_op(self):
        self.push({"stage/frozen.py": FROZEN_V2,
                   "lineages/lineage-3/boundary.patch": make_patch(FROZEN_V1, FROZEN_V2)}, "patch already on main")
        n = len(self.log())
        self.end()
        self.d.tick()
        self.assertFalse([m for m in self.log()[: len(self.log()) - n] if "boundary patch" in m])
        self.assertEqual(self.driver_json(2)["boundary"]["boundary_patch"]["result"], "already applied")
        self.assertEqual(len(self.freezes()), 1)

    def test_a_patch_that_does_not_apply_blocks_loudly(self):
        self.push({"stage/frozen.py": FROZEN_V1.replace("(1, 9)", "(1, 8)"),
                   "lineages/lineage-3/boundary.patch": make_patch(FROZEN_V1, FROZEN_V2)}, "drifted file")
        self.end()
        self.d.tick()
        self.assertIn("boundary patch lineages/lineage-3/boundary.patch (D99: widen the range) does not apply",
                      self.last_md())
        self.assertEqual(self.freezes(), [])
        self.assertIsNone(self.origin_file("pack/exams/lineage-3.json"))   # nothing of lineage 3 written past it
        self.assertEqual(self.starts(), [])

    def test_a_patch_of_an_exam_file_is_refused(self):
        self.push({"lineages/lineage-3/boundary.patch": make_patch("{}\n", "{\"x\": 1}\n", rel="pack/exams/lineage-2.json")},
                  "bad patch")
        self.end()
        self.d.tick()
        self.assertIn("touches ['pack/exams/lineage-2.json']", self.last_md())
        self.assertEqual(self.freezes(), [])

    def test_no_patch_file_changes_nothing(self):
        self.end()
        self.d.tick()
        self.assertNotIn("boundary_patch", self.driver_json(2)["boundary"])
        self.assertEqual(len(self.freezes()), 1)


if __name__ == "__main__":
    unittest.main()
