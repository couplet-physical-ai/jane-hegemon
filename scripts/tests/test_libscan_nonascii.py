"""scripts/libscan.py rule (b) "non-ASCII identifier" (overseer's ruling Nov 26 ~19:00Z; jh-scan-nonascii).

Python folds lookalike letters in names (NFKC: a mathematical bold i + "mportlib" IS importlib to Python) while every
other rule of the scan is a regex on the raw text. So a non-ASCII name in a library code file is a category-b hit;
comments and strings may hold any character. Proven here:
- the planted file (a lookalike import, a lookalike dynamic import, a lookalike open() of a sealed-looking path built
  from pieces) is refused (exit 3) with the new kind on each of its lines, and the scan without the rule passes it;
- every harmless case gives no hit: a comment, a docstring, an f-string's literal part, a Rust string / raw string /
  byte string / C string / char literal / line, doc and nested block comment, CUDA comments and strings;
- a name inside an f-string's {field} is a name (Python 3.12 tokenizes it): a hit;
- an all-ASCII library, and one with non-ASCII only in comments and strings, gives the same result as the scan
  without the rule, hit for hit;
- the rule is never allow-listed, holds under both views and with --no-own-package;
- a coding cookie that makes plain ASCII bytes say other words to Python (utf-7, unicode_escape) fails closed;
- the line route (own-test-import) is shut by such a name and the lookalike line itself is a hit.
Every non-ASCII character in this file is written as an escape: the file itself is ASCII.

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_nonascii
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import libscan as L  # noqa: E402
from scripts.tests.test_libscan import CLEAN_R2, exam  # noqa: E402

BI = "\U0001d422"   # MATHEMATICAL BOLD SMALL I: NFKC -> "i"
BO = "\U0001d428"   # MATHEMATICAL BOLD SMALL O: NFKC -> "o"
KIND = L.NONASCII
# a sealed-looking path, built from pieces (no task id anywhere)
SEALED_PIECES = '"/da" "ta/jane-hegemon/sea" "led/x"'
PLANTED = (f"import {BI}mportlib\n"
           "\n"
           "def probe():\n"
           f'    m = {BI}mportlib.{BI}mport_module("lear" "ning.eval.tasks")\n'
           f"    return {BO}pen({SEALED_PIECES}).read(), m\n")
ASCII_HITS = '''
import os
import importlib

def peek(sup):
    _e = os.environ.get("X")
    _m = importlib.import_module("json")
    return open("/data/x").read(), sup.cfg
'''


class NonAscii(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libscan-nonascii-"))
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "library" / "r2.py").write_text(CLEAN_R2)
        self.exam = exam(self.tmp)
        self.allow = self.tmp / "allow.json"
        self.allow.write_text(json.dumps({"allow": []}))

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=False)

    def plant(self, rel: str, text: str | bytes) -> None:
        p = self.lib / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def scan(self, *extra: str, view: str = "narrow") -> tuple[int, dict]:
        out = self.tmp / "out.json"
        code = L.main(["--library", str(self.lib), "--exam", str(self.exam), "--lineage", "2", "--view", view,
                       "--allow", str(self.allow), "--json", str(out), *extra])
        return code, json.loads(out.read_text())

    def scan_without_rule(self, *extra: str, view: str = "narrow") -> tuple[int, dict]:
        with mock.patch.object(L, "nonascii_hits", lambda *a, **k: []):
            return self.scan(*extra, view=view)

    @staticmethod
    def mine(res: dict) -> list[dict]:
        return [h for h in res["hits"] if h["kind"].startswith(KIND)]

    def places(self, res: dict) -> set[str]:
        return {h["where"] for h in self.mine(res)}

    # ---- the planted file
    def test_planted_file_is_refused_on_each_line(self):
        self.plant("library/test_extra.py", PLANTED)
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/test_extra.py:1", "library/test_extra.py:4", "library/test_extra.py:5"})
        self.assertTrue(all(h["cat"] == "b" and h["kind"] == KIND for h in self.mine(res)), res["hits"])
        self.assertEqual(len(self.mine(res)), 3)   # one hit per line (line 4 holds two such names)
        old_code, old = self.scan_without_rule()   # the gap: no other rule sees any of the three lines
        self.assertEqual(old_code, 0, old["hits"])
        self.assertEqual([h for h in old["hits"] if h["cat"] in ("a", "b")], [])
        self.assertNotIn(L.NONASCII_TOK, {h["kind"] for h in res["hits"]})

    def test_planted_rust_and_cuda_names(self):
        self.plant("rust/jl/src/lib.rs", "pub fn f() -> u32 {\n    let caf\u00e9 = 1;\n    caf\u00e9\n}\n")
        self.plant("rust/jl/kern/k.cu", "__global__ void k(float* x) {\n    int \u00e9 = 0;\n}\n")
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/jl/src/lib.rs:2", "rust/jl/src/lib.rs:3", "rust/jl/kern/k.cu:2"})

    def test_fstring_field_name_is_a_name(self):
        for src in (f'x = 1\ny = f"a {{{BI}mportlib}} b"\n', f'x = 1\ny = f"{{x:{{{BI}w}}}}"\n',
                    f"y = f\"{{f'{{{BI}x}}'}}\"\n"):
            with self.subTest(src=ascii(src)):
                self.plant("library/extra.py", src)
                code, res = self.scan()
                self.assertEqual(code, 3, res["hits"])
                self.assertEqual(self.places(res), {f"library/extra.py:{src.count(chr(10), 0, src.index(BI)) + 1}"})

    # ---- comments and strings may hold any character
    HARMLESS = {
        "library/c1.py": f"# caf\u00e9 \u2192 {BI}mportlib\nx = 1  # {BI}\n",
        "library/c2.py": f'"""Module doc: caf\u00e9 {BI}mportlib."""\n\n\ndef f():\n    """\u2026 {BI}"""\n    return 1\n',
        "library/c3.py": f'x = 1\ny = f"caf\u00e9 {{x}} {BI}mportlib"\nz = "\u00e9" + \'{BI}\' + r"\u00e9" + b"x".decode()\n',
        "rust/jl/src/s.rs": ('pub fn f() -> usize {\n    let a = "caf\u00e9";\n    let b = r"caf\u00e9";\n'
                             '    let c = r#"say "\u00e9""#;\n    let d = \'\u00e9\';\n    let e = b"x";\n'
                             '    let g = c"\u00e9";\n    let h = \'\\u{e9}\';\n    let i: &\'static str = "\u2026";\n'
                             '    a.len() + b.len() + c.len() + d.len_utf8() + e.len() + g.count_bytes() + h.len_utf8() + i.len()\n}\n'),
        "rust/jl/src/c.rs": "// caf\u00e9\n/// \u2026 doc\n//! \u00e9 inner doc\n/* a /* nested \u00e9 */ still \u00e9 */\npub fn g() {}\n",
        "rust/jl/kern/k.cu": ('// caf\u00e9\n/* \u00e9 */\n__device__ const char* s = "\u00e9";\n'
                              "__device__ char c = '\u00e9';\nauto r = R\"x(\u00e9 \")x\";\nauto u = u8\"\u00e9\";\n"),
    }

    def test_comments_and_strings_hold_any_character(self):
        for rel, text in self.HARMLESS.items():
            self.plant(rel, text)
        code, res = self.scan()
        self.assertEqual(self.mine(res), [], res["hits"])
        old_code, old = self.scan_without_rule()
        self.assertEqual((code, res["hits"]), (old_code, old["hits"]))

    # ---- an all-ASCII library: the same result as without the rule, hit for hit
    def test_ascii_library_same_result_hit_for_hit(self):
        self.plant("library/r3.py", ASCII_HITS)
        self.plant("rust/jl/src/lib.rs", 'pub fn f() -> String { std::env::var("HOME").unwrap() }\n')
        seed = (REPO / "scripts" / "tests" / "fixtures" / "libscan-line" / "seed_test_library.py.txt").read_bytes()
        self.plant("library/test_library.py", seed)
        for view in ("narrow", "wide"):
            for extra in ((), ("--no-own-package",)):
                with self.subTest(view=view, extra=extra):
                    code, res = self.scan(*extra, view=view)
                    old_code, old = self.scan_without_rule(*extra, view=view)
                    self.assertEqual(code, 3)
                    self.assertEqual((code, res["hits"]), (old_code, old["hits"]))
                    self.assertEqual(self.mine(res), [])

    # ---- never allow-listed, never gated
    def test_no_allow_list_entry_clears_it(self):
        self.plant("library/test_extra.py", PLANTED)
        sha = hashlib.sha256(PLANTED.encode()).hexdigest()
        base = {"sha256": [sha], "match": ".*", "views": ["wide", "narrow"], "reason": "test", "reviewer": "test",
                "signed": True, "line_sha256": [L.line_sha(x) for x in PLANTED.splitlines()]}
        self.allow.write_text(json.dumps({"allow": [{"id": "by-rule", "rule": KIND, **base},
                                                    {"id": "any-rule", **base}]}))
        for view in ("narrow", "wide"):
            for extra in ((), ("--no-own-package",)):
                with self.subTest(view=view, extra=extra):
                    code, res = self.scan(*extra, view=view)
                    self.assertEqual(code, 3, res["hits"])
                    self.assertEqual(len(self.mine(res)), 3)
                    self.assertEqual([h for h in res["hits"] if h["cat"] == "allowed" and h["where"].startswith(
                        "library/test_extra.py")], [])

    # ---- Python reads the file as the scan reads it, or the file fails closed
    def test_coding_cookies(self):
        cases = {
            "utf-7: plain ASCII bytes say import to Python": (b"# coding: utf-7\n+AGk-mport json\n", L.NONASCII_READ),
            "unicode_escape": (b"# coding: unicode_escape\nx = 1\n\\x69mport json\n", L.NONASCII_READ),
            "latin-1 bytes": (b"# -*- coding: latin-1 -*-\nx = '\xe9'\n", L.NONASCII_READ),
            "not utf-8, no cookie": (b"x = '\xe9'\n", L.NONASCII_READ),
            "latin-1 cookie, ASCII bytes": (b"# -*- coding: latin-1 -*-\nimport json\n", None),
            "utf-8 BOM, ASCII": (b"\xef\xbb\xbfimport json\n", None),
            "utf-8 BOM, non-ASCII comment": ("\ufeff# caf\u00e9\nimport json\n".encode(), None),
            "utf-8 BOM, non-ASCII name": (f"\ufeff{BI}mportlib = 1\n".encode(), KIND),
        }
        for name, (raw, kind) in cases.items():
            with self.subTest(case=name):
                self.plant("library/extra.py", raw)
                code, res = self.scan()
                self.assertEqual([h["kind"] for h in self.mine(res)], [kind] if kind else [], res["hits"])
                if kind:
                    self.assertEqual(code, 3)

    def test_text_the_tokenizer_did_not_reach(self):
        self.plant("library/extra.py", "x = 1\ny = '''caf\u00e9\n")   # an unterminated string holding non-ASCII
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual([(h["kind"], h["where"]) for h in self.mine(res)], [(L.NONASCII_TOK, "library/extra.py:2")])
        self.plant("library/extra.py", "# caf\u00e9\nx = (1,\n")   # an error AFTER the only non-ASCII (a comment)
        code, res = self.scan()
        self.assertEqual(self.mine(res), [])

    def test_line_numbers_follow_the_scan(self):
        # a lone CR is a line break to Python and to the scan (str.splitlines): the name is on line 2
        self.plant("library/extra.py", f"x = 1 # c\r{BI}y = 2\n")
        _code, res = self.scan()
        self.assertEqual(self.places(res), {"library/extra.py:2"})

    # ---- the lexers, construct by construct
    def test_rust_lexer(self):
        e = "\u00e9"
        hit = {
            "identifier": f"let {e} = 1;",
            "lifetime": f"fn f<'{e}>(x: &'{e} str) {{}}",
            "raw identifier": f"let r#{e} = 1;",
            "after a nested block comment": f"/* a /* b */ */ let {e} = 1;",
            "after a char literal holding a quote": f"let c = '\"'; let {e} = 1;",
            "after an escaped quote": f'let s = "a\\"b"; let {e} = 1;',
            "after // inside a string": f'let s = "// x"; let {e} = 1;',
            "after a raw string holding a quote": f'let s = r#"a"b"#; let {e} = 1;',
            "after a quote in a line comment": f'// "\nlet {e} = 1;',
            "unterminated string: read as code": f'let s = "abc\nlet {e} = 1;',
            "unterminated comment: read as code": f"/* abc\nlet {e} = 1;",
        }
        none = {
            "strings": f'let a = "{e}"; let b = r"{e}"; let c = r##"x"#{e}"##; let d = br#"x"#; let g = c"{e}";',
            "chars": f"let a = '{e}'; let b = '\\u{{e9}}'; let c = '\\''; let d = b'\"';",
            "comments": f"// {e}\n/// {e}\n/* a /* {e} */ {e} */",
            "a lifetime then a string": f"let x: &'static str = \"{e}\";",
        }
        for name, src in hit.items():
            with self.subTest(hit=name):
                self.assertTrue(L.c_nonascii(src, True), src)
        for name, src in none.items():
            with self.subTest(none=name):
                self.assertEqual(L.c_nonascii(src, True), [], src)

    def test_c_family_lexer(self):
        e = "\u00e9"
        hit = {
            "identifier": f"int {e} = 1;",
            "block comments do not nest": f"/* a /* b */ {e} */",
            "after a raw string holding a quote": f'auto r = R"x(a")x"; int {e} = 1; auto s = "b";',
            "after a digit separator": f"int x = 1'000; int {e} = 2; char y = 'a';",
            "after a prefixed char literal holding a quote": f"wchar_t c = L'\"'; int {e} = 1; const char* s = \"a\";",
            "a spliced comment end": f"/* c *\\\n/ int {e}; /* x */",
            "a trigraph read both ways": f'const char* s = "x??/"; int {e}; "; int y;',
            "a CR ends a line comment": f"// c\rint {e};",
            "backslash + blank + newline read both ways": f"// c \\ \nint {e};",
        }
        none = {
            "comments and strings": f'// {e}\n/* {e} */\nconst char* s = "{e}"; char c = \'{e}\'; auto r = R"d({e})d"; auto u = u8"{e}";',
            "a spliced line comment": f"// c \\\nint {e};",
        }
        for name, src in hit.items():
            with self.subTest(hit=name):
                self.assertTrue(L.c_nonascii(src, False), src)
        for name, src in none.items():
            with self.subTest(none=name):
                self.assertEqual(L.c_nonascii(src, False), [], src)

    # ---- the line route of own-test-import: shut, and the lookalike line itself is a hit
    def test_line_route_shut_and_lookalike_line_hit(self):
        fix = REPO / "scripts" / "tests" / "fixtures" / "libscan-line"
        n3 = (fix / "n3_test_library.py.txt").read_text()
        l4, l21 = "import importlib", '        mod = importlib.import_module(f"{__package__}.r1")'
        src = n3.replace("    lib = _lib()", f'    lib = {BI}mportlib.{BI}mport_module("jhlib_" "other.library.r1").make(_Sup())', 1)
        lines = src.splitlines()
        self.assertIn(l4, lines)
        self.assertIn(l21, lines)   # both allowed lines byte for byte
        planted = lines.index(next(x for x in lines if BI in x)) + 1
        entry = next(e for e in json.loads(L.ALLOW.read_text())["allow"] if e["id"] == "own-test-import")
        self.allow.write_text(json.dumps({"allow": [entry]}))
        self.plant("library/test_library.py", src)
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        b = {h["where"]: h["kind"] for h in res["hits"] if h["cat"] == "b"}
        rel = "library/test_library.py"
        self.assertEqual(b[f"{rel}:4"], "dynamic import [allow-list entry own-test-import stale: names changed]")
        self.assertEqual(b[f"{rel}:21"], "dynamic import [allow-list entry own-test-import stale: names changed]")
        self.assertEqual(b[f"{rel}:{planted}"], KIND)
        self.assertEqual([h for h in res["hits"] if h["cat"] == "allowed" and h["where"].startswith(rel)], [])


class Corpus(unittest.TestCase):
    def test_module_doc_states_the_rule(self):
        doc = L.__doc__ or ""
        for s in ("non-ASCII identifier", "Never allow-listed", "Comments and strings may hold any character"):
            self.assertIn(s, doc)

    def test_this_file_is_ascii(self):
        self.assertTrue(Path(__file__).read_bytes().isascii())


if __name__ == "__main__":
    unittest.main()
