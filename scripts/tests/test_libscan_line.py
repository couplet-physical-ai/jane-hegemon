"""scripts/libscan.py line binding (overseer ruling Nov 26 17:45Z, guarded form 17:47Z; jh-scan-line): the allow-list
entry `own-test-import` binds to path + exact line text + the file's names, not to the whole file's hash.

Proven here with the shipped entry (scripts/libscan-allow.json) on byte copies of the seed's library/test_library.py
and of the two night drafts the draft scan refused (lineage 11 g1 nights 3 and 6; fixtures/libscan-line):
- the night 3 / night 6 drafts: the two unchanged import lines clear (no a/b hit), as `own-test-import (line)`;
- the seed file: cleared by its content hash exactly as before;
- planted reads in the same file are still refused (exit 3): (i) a task-table / sealed-path read, (ii) an own-package
  read of another module's file or frames, (iii) a new dynamic import line, (iv) an allowed line with one character
  changed, (v) the allowed lines kept byte for byte but their meaning changed by another line (rebinding
  `__package__`, `globals()[...]`, a monkeypatch, a moved line): no rule flags those lines themselves (shown by a
  control scan), the names guard refuses them;
- every other entry (no `bind`) and every malformed binding behaves exactly as before.

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_line
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import libscan as L  # noqa: E402
from scripts.tests.test_libscan import exam  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "libscan-line"
SEED = (FIX / "seed_test_library.py.txt").read_bytes()
N3 = (FIX / "n3_test_library.py.txt").read_bytes()
N6 = (FIX / "n6_test_library.py.txt").read_bytes()
L4 = "import importlib"
L21 = '        mod = importlib.import_module(f"{__package__}.r1")'
REL = "library/test_library.py"


def repo_entry() -> dict:
    return next(e for e in json.loads(L.ALLOW.read_text())["allow"] if e["id"] == "own-test-import")


def edit(src: bytes, old: str, new: str, count: int = 1) -> bytes:
    s = src.decode()
    assert s.count(old) >= 1, old
    return s.replace(old, new, count).encode()


class LineBinding(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libscan-line-"))
        self.exam = exam(self.tmp)
        self.allow = self.tmp / "allow.json"
        self.use([repo_entry()])

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=False)

    def use(self, entries: list[dict]) -> None:
        self.allow.write_text(json.dumps({"allow": entries}))

    def scan(self, content: bytes, rel: str = REL, view: str = "narrow") -> tuple[int, dict]:
        root = self.tmp / "lib"
        subprocess.run(["rm", "-rf", str(root)], check=False)
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        out = self.tmp / "out.json"
        code = L.main(["--library", str(root), "--exam", str(self.exam), "--lineage", "2", "--view", view,
                       "--allow", str(self.allow), "--json", str(out)])
        return code, json.loads(out.read_text())

    @staticmethod
    def hits(res: dict, cat: str) -> list[dict]:
        return [h for h in res["hits"] if h["cat"] == cat]

    def where(self, res: dict, cat: str) -> set[str]:
        return {h["where"] for h in self.hits(res, cat)}

    def file_bound(self, content: bytes) -> dict:
        """The shipped entry without its line binding, bound to `content` by hash: what plain line binding (or a
        reviewer re-hashing the file) would clear. A control: it shows which hits the rules alone still give."""
        e = {k: v for k, v in repo_entry().items() if k not in ("bind", "path", "lines", "names_sha256")}
        return {**e, "sha256": [hashlib.sha256(content).hexdigest()]}

    # ---- the shipped entry and its fixtures
    def test_entry_is_bound_to_the_reviewed_file(self):
        e = repo_entry()
        self.assertIn(hashlib.sha256(SEED).hexdigest(), e["sha256"])   # the fixture is the reviewed file, byte for byte
        self.assertEqual(e["bind"], "line")
        self.assertEqual(e["path"], REL)
        self.assertEqual(e["lines"], [L4, L21])
        lines = SEED.decode().splitlines()
        self.assertEqual((lines[3], lines[20]), (L4, L21))
        self.assertEqual(e["names_sha256"], [L.py_names(SEED)])
        self.assertTrue(e["line_reviewer"].startswith("hegemon (overseer ruling Nov 26 17:45Z"), e["line_reviewer"])
        self.assertTrue(e["line_reason"])

    def test_drafts_add_and_rebind_no_name(self):
        self.assertEqual(L.py_names(N3), L.py_names(SEED))
        self.assertEqual(L.py_names(N6), L.py_names(SEED))
        self.assertNotEqual(N3, SEED)
        self.assertNotEqual(N6, SEED)

    # ---- (a) the two refused drafts pass with no false hit
    def test_night3_and_night6_drafts_pass(self):
        for name, src in (("n3", N3), ("n6", N6)):
            with self.subTest(night=name):
                code, res = self.scan(src)
                self.assertEqual(code, 0, res["hits"])
                self.assertEqual(self.hits(res, "a") + self.hits(res, "b"), [])
                cleared = {h["where"]: h["allow"] for h in self.hits(res, "allowed")}
                self.assertEqual(cleared, {f"{REL}:4": "own-test-import (line)", f"{REL}:21": "own-test-import (line)"})

    def test_drafts_were_refused_by_the_file_binding(self):
        self.use([{k: v for k, v in repo_entry().items() if k != "bind"}])   # main's entry: no line route
        for src in (N3, N6):
            code, res = self.scan(src)
            self.assertEqual(code, 3)
            self.assertEqual(self.where(res, "b"), {f"{REL}:4", f"{REL}:21"})
            self.assertTrue(all(h["kind"] == "dynamic import [allow-list entry own-test-import stale: file changed]"
                                for h in self.hits(res, "b")), res["hits"])

    def test_seed_file_clears_by_content_as_before(self):
        for view in ("narrow", "wide"):
            code, res = self.scan(SEED, view=view)
            self.assertEqual(code, 0, res["hits"])
            self.assertEqual({h["allow"] for h in self.hits(res, "allowed")}, {"own-test-import"})

    def test_line_route_is_bound_to_the_path(self):
        for rel in ("library/test_other.py", "library/sub/test_library.py", "test_library.py"):
            with self.subTest(rel=rel):
                code, res = self.scan(N3, rel=rel)
                self.assertEqual(code, 3)
                self.assertTrue(all("stale: file changed" in h["kind"] for h in self.hits(res, "b")), res["hits"])

    # ---- (b) planted reads in that same file are still refused
    def assert_refused(self, src: bytes, planted_kind: str | None = None, guard: bool = False) -> dict:
        code, res = self.scan(src)
        self.assertEqual(code, 3, res["hits"])
        kinds = {h["kind"] for h in self.hits(res, "a") + self.hits(res, "b")}
        if planted_kind:
            self.assertTrue(any(k.startswith(planted_kind) for k in kinds), kinds)
        if guard:   # the allowed lines are kept byte for byte: the names guard refuses them
            stale = sorted(h["text"] for h in self.hits(res, "b") if h["kind"].endswith("stale: names changed]"))
            self.assertEqual(stale, [L4, L21.strip()], res["hits"])
        return res

    def test_i_task_table_and_sealed_path_reads(self):
        body = "    for n in range(12):\n"
        self.assert_refused(edit(N3, body, "    from learning.eval.tasks import TASKS\n    _all = list(TASKS)\n" + body),
                            "task table TASKS", guard=True)
        self.assert_refused(edit(N3, body, '    _p = open("/data/jane-hegemon/sealed/ft-validate/x/task.json")\n'
                                 + body), "absolute path", guard=True)
        self.assert_refused(edit(N3, body, '    _p = Path("tasks/x/task.json").read_text()\n' + body),
                            "own package: file read", guard=True)

    def test_ii_own_package_reads(self):
        self.assert_refused(edit(N3, "    return mod.make(_Sup())", "    _src = open(mod.__file__).read()\n"
                                 "    return mod.make(_Sup())"), "own package: another module's file", guard=True)
        self.assert_refused(edit(N3, "    lib = _lib()", "    lib = _lib()\n    _g = lib.decide.__func__.__globals__"),
                            "introspection", guard=True)
        self.assert_refused(edit(N3, "    lib = _lib()", "    lib = _lib()\n    _m = lib.stask.meta"),
                            "own package: routine package field", guard=True)

    def test_iii_new_dynamic_import_line(self):
        # a new import line with its own target (a new binding as well)
        self.assert_refused(edit(N3, "    lib = _lib()", '    lib = _lib()\n    _o = importlib.import_module("lab" + "_x")'),
                            "dynamic import", guard=True)
        # the allowed call again, without a new name: names unchanged, the line is not an allowed line
        res = self.assert_refused(edit(N3, "    lib = _lib()", '    lib = _lib()\n    importlib.import_module(f"{__package__}.r1")'))
        self.assertEqual(self.where(res, "b"), {f"{REL}:35"})
        self.assertIn("stale: line changed", self.hits(res, "b")[0]["kind"])
        self.assertEqual(self.where(res, "allowed"), {f"{REL}:4", f"{REL}:21"})

    def test_iv_allowed_line_with_one_character_changed(self):
        for old, new in ((L21, L21.replace(".r1", ".r2")), (L21, L21.replace("        ", "         ", 1)),
                         (L21, L21 + " "), (L21, L21.replace("mod =", "mod=")), (L4 + "\n", L4 + " \n"),
                         (L4 + "\n", "import  importlib\n"), (L4 + "\n", "import importlib;\n")):
            with self.subTest(changed=repr(new)):
                code, res = self.scan(edit(N3, old, new))
                self.assertEqual(code, 3, res["hits"])
                changed = 21 if old == L21 else 4
                self.assertIn(f"{REL}:{changed}", self.where(res, "b"))

    def test_v_meaning_changed_by_another_line(self):
        variants = {
            "module-level __package__": edit(N3, "import pytest\n", 'import pytest\n\n__package__ = "jhlib_other.library"\n'),
            "globals() write": edit(N3, "def _lib():\n", 'def _lib():\n    globals()["__package__"] = "jhlib_other.library"\n'),
            "global statement": edit(N3, "def _lib():\n", 'def _lib():\n    global __package__\n    __package__ = "x.y"\n'),
            "monkeypatch": edit(edit(N3, "def test_decide_answers(reason):",
                                     "def test_decide_answers(reason, monkeypatch):"),
                                "    lib = _lib()", '    monkeypatch.setitem(globals(), "__package__", "jhlib_other.library")\n'
                                "    lib = _lib()"),
            "line moved to another function": edit(N3, "def _lib():\n", "def _lib():\n    return _lib2()\n\n\ndef _lib2():\n"),
            "any other rebinding (the class handed to make)": edit(N3, "    stask = _Routine()", "    stask = _Routine\n    events = list"),
        }
        for name, src in variants.items():
            with self.subTest(variant=name):
                lines = src.decode().splitlines()
                self.assertIn(L4, lines)
                self.assertIn(L21, lines)   # both allowed lines kept byte for byte
                self.assertNotEqual(L.py_names(src), L.py_names(SEED))
                self.use([self.file_bound(src)])   # control: with those lines cleared, the rules see nothing
                code, res = self.scan(src)
                self.assertIn(code, (0, 4), (name, res["hits"]))
                self.use([repo_entry()])
                self.assert_refused(src, guard=True)

    def test_v_lookalike_letters_in_names_shut_the_route(self):
        """Review (Nov 26): Python reads a name written with lookalike letters (a mathematical bold i + "mportlib") as
        the plain name, so the file's names show nothing new and no text rule matches the line. A file with any
        non-ASCII name never takes the line route. A non-ASCII comment or string does not shut it."""
        bi = "\U0001d422"
        variants = {
            "redirected loader": edit(N3, "    lib = _lib()", f'    lib = {bi}mportlib.{bi}mport_module("jhlib_" "other.library.r1").make(_Sup())'),
            "new dynamic import": edit(N3, "    lib = _lib()", f'    lib = _lib()\n    {bi}mportlib.{bi}mport_module("lear" "ning.eval.tasks")'),
            "relative to __package__": edit(N3, "    lib = _lib()", f'    lib = {bi}mportlib.{bi}mport_module(f"{{__package__}}" ".r2").make(_Sup())'),
        }
        for name, src in variants.items():
            with self.subTest(variant=name):
                lines = src.decode().splitlines()
                self.assertIn(L4, lines)
                self.assertIn(L21, lines)   # both allowed lines kept byte for byte
                self.assertIsNone(L.py_names(src))
                code, res = self.scan(src)
                self.assertEqual(code, 3, res["hits"])
                planted = {f"{REL}:{i}" for i, x in enumerate(lines, 1) if bi in x}
                self.assertEqual(self.where(res, "b"), {f"{REL}:4", f"{REL}:21"} | planted)
                self.assertEqual({h["where"] for h in self.hits(res, "b") if h["kind"] == L.NONASCII}, planted)
                self.assertTrue(all(h["kind"].endswith("stale: names changed]") for h in self.hits(res, "b")
                                    if h["where"] in (f"{REL}:4", f"{REL}:21")), res["hits"])
        for name, src in (("comment", edit(N3, "import pytest\n", "import pytest\n# caf\u00e9, \U0001d422\n")),
                          ("string", edit(N3, "import pytest\n", 'import pytest\n_NOTE = "caf\u00e9 \U0001d422"\n'))):
            with self.subTest(harmless=name):
                self.assertIsNotNone(L.py_names(src))

    # ---- what the guard lets through and what it shuts
    def test_data_and_expression_edits_keep_the_route(self):
        for name, src in (
                ("a new test case string", edit(N3, '    "something nobody wrote down",\n',
                                                  '    "something nobody wrote down",\n    "a new reason",\n')),
                ("a changed docstring and comments", edit(N6, '""\n', '"""The library\'s own test."""\n# note\n')),
                ("a changed expression with existing names", edit(N6, "for n in range(12):", "for n in range(14):"))):
            with self.subTest(edit=name):
                self.assertEqual(L.py_names(src), L.py_names(SEED))
                code, res = self.scan(src)
                self.assertEqual(code, 0, res["hits"])

    def test_any_new_binding_or_identifier_shuts_the_route(self):
        for name, src in (
                ("a new local", edit(N3, "    lib = _lib()", "    lib = _lib()\n    seen = 0")),
                ("a new test function", N3 + b"\n\ndef test_more():\n    assert _lib() is not None\n"),
                ("a new identifier, no binding", edit(N3, "    lib = _lib()", "    lib = _lib()\n    print(lib)")),
                ("a new decorator keyword", edit(N3, '@pytest.mark.parametrize("reason", [',
                                                 '@pytest.mark.parametrize("reason", indirect=False, argvalues=['))):
            with self.subTest(edit=name):
                self.assertNotEqual(L.py_names(src), L.py_names(SEED))
                self.assert_refused(src, guard=True)

    # ---- the guard's fail-closed cases and the default
    def test_odd_line_breaks_cookie_or_parse_error_shut_the_route(self):
        for name, src in (("crlf", N3.replace(b"\n", b"\r\n")), ("form feed", edit(N3, "\nclass _Sup:", "\n\x0c\nclass _Sup:")),
                          ("u2028 in a comment", edit(N3, "# r5:", "# r5:\u2028")),
                          ("coding cookie", b"# -*- coding: utf-8 -*-\n" + N3),
                          ("latin-1 bytes", N3.replace(b"no answer", b"no answ\xe9r")),
                          ("does not parse", edit(N3, "    for n in range(12):", "    for n in range(12)"))):
            with self.subTest(case=name):
                self.assertIsNone(L.py_names(src))
                code, res = self.scan(src)
                self.assertEqual(code, 3, res["hits"])

    def test_malformed_line_binding_opens_nothing(self):
        e = repo_entry()
        for drop in ("names_sha256", "lines", "path", "line_reviewer", "line_reason"):
            with self.subTest(missing=drop):
                self.use([{k: v for k, v in e.items() if k != drop}])
                code, res = self.scan(N3)
                self.assertEqual(code, 3)
                self.assertTrue(all("stale: file changed" in h["kind"] for h in self.hits(res, "b")), res["hits"])
        for bad in ({"path": "library/test_library.rs"}, {"names_sha256": ["0" * 63]}, {"lines": []},
                    {"lines": ["   "]}, {"bind": "lines"}):
            with self.subTest(bad=bad):
                self.use([{**e, **bad}])
                code, _res = self.scan(N3)
                self.assertEqual(code, 3)

    def test_other_rules_and_own_kinds_never_take_the_line_route(self):
        # an own-package kind on a line-bound text is never cleared by the old-rule entry (allowed_own has no line route)
        src = edit(N3, "    lib = _lib()", "    lib = _lib()\n    _x = sys.modules")
        e = {**repo_entry(), "rule": None, "match": "sys", "lines": ["    _x = sys.modules"],
             "names_sha256": [L.py_names(src)]}
        self.use([e])
        code, res = self.scan(src)
        self.assertEqual(code, 3)
        self.assertIn(f"{REL}:35", {h["where"] for h in self.hits(res, "allowed") if h["kind"] == "dynamic import"})
        own = [h for h in self.hits(res, "b") if h["kind"].startswith("own package:")]
        self.assertEqual({h["where"] for h in own}, {f"{REL}:35"}, res["hits"])

    def test_names_cli(self):
        p = self.tmp / "t.py"
        p.write_bytes(N6)
        r = subprocess.run([sys.executable, str(REPO / "scripts" / "libscan.py"), "--names", str(p)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split()[0], repo_entry()["names_sha256"][0])

    def test_repo_line_bound_entries_are_well_formed(self):
        bound = [e for e in json.loads(L.ALLOW.read_text())["allow"] if "bind" in e]
        # only own-test-import is bound by line (diag/scan-line-binding.md: the other 14 stay file-bound)
        self.assertEqual([e["id"] for e in bound], ["own-test-import"])
        for e in bound:
            self.assertIsNotNone(L.line_binding(e), e["id"])
            for ln in e["lines"]:
                self.assertRegex(ln.strip(), e["match"])
        for e in json.loads(L.ALLOW_OWN.read_text())["allow"]:
            self.assertNotIn("bind", e)   # own-package entries keep their signed content + line binding

    @unittest.skipUnless(os.environ.get("JH_REAL_LIBS") == "1"
                         and Path("/data/jane-hegemon/runs/lineage-11/rounds").is_dir(),
                         "set JH_REAL_LIBS=1 to scan lineage 11's real night 3 / night 6 workspace libraries")
    def test_real_drafts_exit_4(self):
        for n in ("n3", "n6"):
            lib = f"/data/jane-hegemon/runs/lineage-11/rounds/g1-189d7ae3b18e99b4.{n}/night/workspace/lib"
            out = self.tmp / f"{n}.json"
            code = L.main(["--library", lib, "--exam", str(REPO / "pack/exams/lineage-11.json"), "--json", str(out)])
            res = json.loads(out.read_text())
            self.assertEqual(code, 4, res["hits"])
            self.assertEqual([h for h in res["hits"] if h["cat"] in ("a", "b")], [])


if __name__ == "__main__":
    unittest.main()
