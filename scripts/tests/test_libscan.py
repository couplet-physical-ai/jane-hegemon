"""scripts/libscan.py (D108 rule 1): planted hits in a throwaway library package, one per channel, and a clean one.

    timeout 300 python3 -m unittest scripts.tests.test_libscan
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import libscan as L  # noqa: E402

CLEAN_R2 = '''
from pathlib import Path
HERE = Path(__file__).resolve().parent

def procedure(sup):
    task = getattr(sup, "task", None)
    return task if isinstance(task, str) else None

def make(sup):
    if procedure(sup) == "P4a":
        return ("r1", sup)
    return ("generic", sup)

def settings():
    return (HERE / "jane_lib.build.json").read_text()
'''


def exam(tmp: Path) -> Path:
    e = {"task": "P4a", "conditions": ["nominal"], "profiles": ["reg"], "reps": 1,
         "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 966000, "guard_base": 965012},
         "graduated": {"tasks": {"T461": {"conditions": ["nominal"], "profiles": ["reg"], "backend": {"nominal": "isaac"},
                                          "offsets": {"dev": 0, "guard": 0, "train": 0}}}},
         "first_time": {"tasks": {"T990": {"conditions": ["nominal"], "profiles": ["reg"]}}, "dev": ["T990"],
                        "reps": 1}}
    p = tmp / "lineage-2.json"
    p.write_text(json.dumps(e))
    return p


class Scan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libscan-test-"))
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "library" / "r2.py").write_text(CLEAN_R2)
        self.exam = exam(self.tmp)
        self.allow = self.tmp / "allow.json"
        self.allow.write_text(json.dumps({"allow": [
            {"id": "procedure-p4a", "file": "library/r2.py", "sha256": [hashlib.sha256(CLEAN_R2.encode()).hexdigest()],
             "rule": "the task id (sup.task)", "match": r'task = getattr\(sup, "task", None\)$', "views": ["wide"],
             "reason": "test", "reviewer": "test"}]}))

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=False)

    def run_scan(self, *extra, view=None) -> tuple[int, dict]:
        out = self.tmp / "out.json"
        args = ["--library", str(self.lib), "--exam", str(self.exam), "--lineage", "2", "--allow", str(self.allow),
                "--json", str(out), *extra]
        if view:
            args += ["--view", view]
        code = L.main(args)
        return code, json.loads(out.read_text())

    def plant(self, rel: str, text: str) -> None:
        p = self.lib / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))

    def kinds(self, res: dict, cat: str) -> set[str]:
        return {h["kind"] for h in res["hits"] if h["cat"] == cat}

    def test_clean_library(self):
        code, res = self.run_scan()
        self.assertEqual(code, 0, res)
        self.assertEqual(self.kinds(res, "a") | self.kinds(res, "b") | self.kinds(res, "c"), set())

    def test_first_time_dev_id_literal(self):
        self.plant("library/extra.py", 'NOTE = "the T990 order"\n')
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertIn("first-time dev id T990", self.kinds(res, "a"))

    def test_unknown_id_is_masked(self):
        self.plant("rust/jl-skills/src/x.rs", 'const X: &str = "T977";\n')
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        hit = next(h for h in res["hits"] if h["cat"] == "a")
        self.assertTrue(hit["kind"].startswith("an id not known at lineage 2"), hit)
        self.assertNotIn("T977", json.dumps(res))
        self.assertIn("<masked>", hit["text"])

    def test_known_id_in_a_test_is_info(self):
        self.plant("rust/jl-skills/tests/decide.rs", 'let t = TaskId::new("T461");\n')
        code, res = self.run_scan()
        self.assertEqual(code, 0, res)
        self.assertIn("T461", res["known_ids"])

    def test_heldout_seed_and_token(self):
        self.plant("library/data.json", '{"s": 973311, "k": "F9-0309d0ca"}\n')
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertTrue({"a number in the held-out seed block", "a held-out token"} <= self.kinds(res, "a"))
        self.assertNotIn("973311", json.dumps(res))

    def test_tasks_table_read(self):
        self.plant("library/spy.py", "from learning.eval.tasks import TASKS\nids = list(TASKS)\n")
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertIn("task table TASKS", self.kinds(res, "b"))

    def test_retry_tasks_and_supervisor_cfg(self):
        self.plant("library/spy.py", "def f(sup):\n    return sup.cfg['retry_tasks']\n")
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        b = self.kinds(res, "b")
        self.assertIn("retry_tasks", b)
        self.assertIn("supervisor settings", b)

    def test_env_read(self):
        self.plant("library/spy.py", "import os\nX = os.environ.get('JH_EXAM')\n")
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertIn("environment", self.kinds(res, "b"))

    def test_rust_env_and_fs(self):
        self.plant("rust/jl-skills/src/spy.rs", 'fn f() { let p = std::env::var("JH_TASKS_DIRS"); '
                                                 'let t = std::fs::read_to_string("/data/x/tasks/T990/task.json"); }\n')
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertTrue({"environment", "fs read", "absolute path"} <= self.kinds(res, "b"))

    def test_routine_package_fields(self):
        self.plant("library/spy.py", "def f(sup):\n    st = sup.stask\n    return st.meta['id']\n")
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        self.assertIn("routine package fields", self.kinds(res, "b"))

    def test_introspection_and_pyo3_import(self):
        self.plant("library/spy.py", "def f(sup):\n    return sup.look.__self__\n")
        self.plant("rust/jl-py/src/spy.rs", 'let m = py.import("floor.escalation")?;\n')
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        b = self.kinds(res, "b")
        self.assertIn("introspection", b)
        self.assertIn("pyo3 import of floor.escalation", b)

    def test_keyed_on_id_is_judged(self):
        self.plant("library/keyed.py", 'def f(task):\n    if task == "T461":\n        return 1\n')
        code, res = self.run_scan()
        self.assertEqual(code, 4)
        self.assertIn("task compare", self.kinds(res, "c"))

    def test_p4a_and_kit_tests_are_not_keyed(self):
        self.plant("library/keyed.py", 'def f(task):\n    return task == "P4a" or task == "kit"\n')
        code, res = self.run_scan()
        self.assertEqual(code, 0, res)

    def test_narrow_view_task_is_the_kind(self):
        self.allow.write_text(json.dumps({"allow": []}))
        code, _ = self.run_scan(view="wide")
        self.assertEqual(code, 3)   # sup.task is the id under the wide view, not allowlisted here
        code, res = self.run_scan(view="narrow")
        self.assertEqual(code, 0, res)

    def test_outside_view_attribute(self):
        self.plant("library/spy.py", "def f(sup):\n    return sup.ft_tid, getattr(sup, 'withheld_ids', None)\n")
        code, res = self.run_scan(view="narrow")
        self.assertEqual(code, 3)
        b = self.kinds(res, "b")
        self.assertTrue(any("outside the narrow view" in k for k in b), b)

    # ---- the allow-list is bound to file content (overseer, Nov 24 08:08Z)
    def test_same_name_changed_content_is_a_hit(self):
        self.plant("library/r2.py", CLEAN_R2 + "\n# a later edit\n")
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        kinds = self.kinds(res, "b")
        self.assertTrue(any("allow-list entry procedure-p4a stale: file changed" in k for k in kinds), kinds)

    def test_new_name_reviewed_content_is_clear(self):
        for n in ("r3.py", "r7.py"):   # a night ships its loader as r<N+1>.py, byte-identical
            self.plant(f"library/{n}", CLEAN_R2)
        code, res = self.run_scan()
        self.assertEqual(code, 0, res)
        self.assertEqual(sum(1 for h in res["hits"] if h["cat"] == "allowed"), 3)

    def test_reviewed_line_in_a_changed_file_is_re_reported(self):
        self.plant("library/r3.py", CLEAN_R2.replace("return (\"generic\", sup)", "return (\"generic\", sup, 1)"))
        code, res = self.run_scan()
        self.assertEqual(code, 3)
        hit = next(h for h in res["hits"] if h["cat"] == "b")
        self.assertTrue(hit["where"].startswith("library/r3.py:"), hit)
        self.assertIn("stale: file changed", hit["kind"])

    def test_loader_changed_is_listed(self):
        self.plant("library/r3.py", CLEAN_R2.replace("HERE = ", "HERE  = "))
        code, res = self.run_scan()
        self.assertEqual(code, 3)   # its reviewed sup.task line is re-reported (other content), and it is listed
        ch = [h for h in res["hits"] if h["kind"].startswith("loader changed")]
        self.assertEqual(len(ch), 1)
        self.assertIn("r3.py vs r2.py: 2 lines differ", ch[0]["kind"])

    def test_loader_identical_to_the_base_is_not_listed(self):
        base = self.tmp / "base"
        (base / "library").mkdir(parents=True)
        (base / "library" / "r2.py").write_text(CLEAN_R2)
        self.plant("library/r3.py", CLEAN_R2)
        code, res = self.run_scan("--base", str(base))
        self.assertEqual(code, 0, res)
        (base / "library" / "r2.py").write_text(CLEAN_R2 + "\n")
        code, res = self.run_scan("--base", str(base))
        self.assertEqual(code, 4)   # this package's loaders are the reviewed content; the base's differs: judged
        self.assertTrue(any("input library" in h["kind"] for h in res["hits"]), res["hits"])

    def test_repo_allowlist_is_well_formed(self):
        a = json.loads(L.ALLOW.read_text())
        ids = [x["id"] for x in a["allow"]]
        self.assertEqual(len(ids), len(set(ids)))
        for x in a["allow"]:
            self.assertTrue(x.get("reason"), x["id"])
            self.assertTrue(x.get("reviewer"), x["id"])
            self.assertTrue(x.get("sha256") and all(len(h) == 64 for h in x["sha256"]), x["id"])
            self.assertTrue(set(x.get("views") or []) <= {"wide", "narrow"}, x["id"])
        wide = L.load_allow(L.ALLOW, "wide")
        narrow = L.load_allow(L.ALLOW, "narrow")
        self.assertLess(len(narrow), len(wide))   # the narrow view needs fewer exceptions

    @unittest.skipUnless(os.environ.get("JH_REAL_LIBS") == "1", "set JH_REAL_LIBS=1 to scan lineage 9's libraries")
    def test_lineage9_libraries_clean(self):
        code = L.main(["--run", "/data/jane-hegemon/runs/lineage-9", "--exam", str(REPO / "pack/exams/lineage-9.json")])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
