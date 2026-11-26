"""scripts/libscan.py: three category-b refusals (overseer's ruling Nov 26 19:45Z; jh-scan-three).

1. symlink in the library: any link (file or dir, dangling or not) under the library root, also inside the dirs the
   scan skips; the target is named only when it resolves inside the library;
2. compiled Python without its source (and other things Python imports without a .py the scan read);
3. a Rust #[path] / include! / Cargo target path that names anything but an existing library .rs file.
Each: the planted case gives exit 3 with the new kind; harmless near-misses give no hit; a library without any of
them gives the same result as the scan without the rule, hit for hit (both views, with and without
--no-own-package); no allow-list entry clears a hit. Fixtures use made-up names only (no task id anywhere).

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_three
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
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import libscan as L  # noqa: E402
from scripts.tests.test_libscan import CLEAN_R2, exam  # noqa: E402

ASCII_HITS = '''
import os

def peek(sup):
    _e = os.environ.get("X")
    return open("/data/x").read(), sup.cfg
'''


class Base(unittest.TestCase):
    KIND = ""
    RULE = ""   # the libscan function the rule lives in (patched out for "the scan without the rule")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libscan-three-"))
        self.lib = self.tmp / "lib"
        (self.lib / "library").mkdir(parents=True)
        (self.lib / "library" / "r2.py").write_text(CLEAN_R2)
        self.exam = exam(self.tmp)
        self.allow = self.tmp / "allow.json"
        self.allow.write_text(json.dumps({"allow": []}))

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=False)

    def plant(self, rel: str, text: str | bytes) -> Path:
        p = self.lib / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return p

    def scan(self, *extra: str, view: str = "narrow") -> tuple[int, dict]:
        out = self.tmp / "out.json"
        code = L.main(["--library", str(self.lib), "--exam", str(self.exam), "--lineage", "2", "--view", view,
                       "--allow", str(self.allow), "--json", str(out), *extra])
        return code, json.loads(out.read_text())

    def scan_without_rule(self, *extra: str, view: str = "narrow") -> tuple[int, dict]:
        with mock.patch.object(L, self.RULE, lambda *a, **k: []):
            return self.scan(*extra, view=view)

    def mine(self, res: dict) -> list[dict]:
        return [h for h in res["hits"] if h["kind"] == self.KIND]

    def places(self, res: dict) -> set[str]:
        return {h["where"] for h in self.mine(res)}

    def assert_same_as_without(self) -> None:
        """No hit of the rule, and the scan's whole result = the scan without the rule, hit for hit (every view, with
        and without --no-own-package)."""
        for view in ("narrow", "wide"):
            for extra in ((), ("--no-own-package",)):
                code, res = self.scan(*extra, view=view)
                old_code, old = self.scan_without_rule(*extra, view=view)
                self.assertEqual(self.mine(res), [], (view, extra))
                self.assertEqual((code, res["hits"], res["files"]), (old_code, old["hits"], old["files"]), (view, extra))

    def assert_never_allowed(self, rel: str) -> None:
        """An allow-list entry naming the kind (or with no rule at all), bound to every file's content, clears nothing."""
        shas = sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in self.lib.rglob("*")
                      if p.is_file() and not p.is_symlink())
        base = {"sha256": shas, "match": ".*", "views": ["wide", "narrow"], "reason": "t", "reviewer": "t", "signed": True}
        self.allow.write_text(json.dumps({"allow": [{"id": "by-rule", "rule": self.KIND, **base},
                                                    {"id": "any-rule", **base}]}))
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            self.assertEqual(code, 3, extra)
            self.assertIn(f"{rel}:1", self.places(res), extra)
            self.assertTrue(all(h["cat"] == "b" for h in self.mine(res)), extra)


# ------------------------------------------------------------------------------------------------ 1. links
class Links(Base):
    KIND = L.LINK
    RULE = "link_hits"

    def test_planted_file_link_outside_is_refused_target_not_named(self):
        (self.tmp / "outside").mkdir()
        tgt = self.tmp / "outside" / "x.py"
        tgt.write_text(ASCII_HITS)
        os.symlink(tgt, self.lib / "library" / "extra.py")
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/extra.py:1"})
        h = self.mine(res)[0]
        self.assertEqual(h["cat"], "b")
        self.assertIn("target outside the library", h["text"])
        self.assertNotIn("outside/x.py", h["text"])
        old_code, old = self.scan_without_rule()   # the gap: the linked file was never read
        self.assertEqual(old_code, 0, old["hits"])

    def test_dir_link_dangling_link_and_link_inside_a_skipped_dir(self):
        (self.tmp / "d").mkdir()
        os.symlink(self.tmp / "d", self.lib / "library" / "sub")
        os.symlink(self.lib / "nowhere.py", self.lib / "library" / "dangling.py")
        (self.lib / "rust" / "x" / "target").mkdir(parents=True)
        os.symlink("../../../library/r2.py", self.lib / "rust" / "x" / "target" / "r.py")
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual(self.places(res), {"library/sub:1", "library/dangling.py:1", "rust/x/target/r.py:1"})
        by = {h["where"]: h["text"] for h in self.mine(res)}
        self.assertTrue(by["library/sub:1"].startswith("dir link"), by)
        self.assertEqual(by["library/dangling.py:1"], "link -> nowhere.py (missing)")
        self.assertEqual(by["rust/x/target/r.py:1"], "link -> library/r2.py")   # inside: named

    def test_never_allow_listed_and_on_without_own_package(self):
        os.symlink("r2.py", self.lib / "library" / "r3.py")
        self.assert_never_allowed("library/r3.py")

    def test_near_misses_no_hit(self):
        # a regular file named like a link, a hard link (cannot be told apart: scanned as a plain file)
        self.plant("library/link.py", "X = 1\n")
        self.plant("library/r2.py.lnk", "X = 1\n")
        os.link(self.lib / "library" / "link.py", self.lib / "library" / "hard.py")
        self.assert_same_as_without()

    def test_untouched_library_same_result(self):
        self.plant("library/bad.py", ASCII_HITS)   # other hits stay exactly as they were
        self.assert_same_as_without()


# ------------------------------------------------------------------------------------------------ 2. compiled Python
def _pyc(src: str) -> bytes:
    """A real .pyc of `src` (header + marshalled code), made in memory."""
    import importlib.util  # noqa: PLC0415
    import marshal  # noqa: PLC0415
    return importlib.util.MAGIC_NUMBER + b"\0" * 12 + marshal.dumps(compile(src, "x.py", "exec"))


class CompiledPython(Base):
    KIND = L.PYC
    RULE = "pyc_hits"

    def test_planted_sourceless_pyc_is_refused(self):
        self.plant("library/helper.pyc", _pyc(ASCII_HITS))   # importable as library.helper; the scan sees no code
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/helper.pyc:1"})
        self.assertEqual(self.mine(res)[0]["cat"], "b")
        old_code, old = self.scan_without_rule()   # the gap: only `strings` read it (ids and tokens)
        self.assertEqual(old_code, 0, old["hits"])

    def test_pycache_without_source_pyc_next_to_source_and_pyo(self):
        self.plant("library/__pycache__/gone.cpython-312.pyc", _pyc("X = 1\n"))   # no library/gone.py
        self.plant("library/r2.pyc", _pyc(CLEAN_R2))   # next to r2.py: still a hit (strict: only __pycache__)
        self.plant("models/target/x.pyo", b"\0")       # inside a dir the scan skips: still a hit
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual(self.places(res), {"library/__pycache__/gone.cpython-312.pyc:1", "library/r2.pyc:1",
                                            "models/target/x.pyo:1"})

    def test_stray_extension_module_pth_and_zip(self):
        self.plant("library/build.json", json.dumps({"artifact": "library/jane_lib.abi3.so"}))
        self.plant("library/jane_lib.abi3.so", b"\x7fELF" + b"\0" * 60)   # the recorded artifact: not this rule's
        self.plant("library/extra.cpython-312-x86_64-linux-gnu.so", b"\x7fELF" + b"\0" * 60)
        self.plant("models/w.pyd", b"MZ")
        self.plant("library/paths.pth", "import os\n")
        import io  # noqa: PLC0415
        import zipfile  # noqa: PLC0415
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("m.py", ASCII_HITS)
        self.plant("models/table.bin", buf.getvalue())   # a zip under another name
        self.plant("models/pkg.egg", buf.getvalue())
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            self.assertEqual(code, 3, extra)
            self.assertEqual(self.places(res), {"library/extra.cpython-312-x86_64-linux-gnu.so:1", "models/w.pyd:1",
                                                "library/paths.pth:1", "models/table.bin:1", "models/pkg.egg:1"}, extra)

    def test_never_allow_listed_and_on_without_own_package(self):
        self.plant("library/helper.pyc", _pyc("X = 1\n"))
        self.assert_never_allowed("library/helper.pyc")

    def test_near_misses_no_hit(self):
        self.plant("library/__pycache__/r2.cpython-312.pyc", _pyc(CLEAN_R2))   # with its source: dropped on ship
        self.plant("library/build.json", json.dumps({"artifact": "library/jane_lib.abi3.so"}))
        self.plant("library/jane_lib.abi3.so", b"\x7fELF" + b"\0" * 60)
        self.plant("library/notes_pyc.txt", "a .pyc is compiled Python\n")
        self.plant("models/hand.json", "{}\n")
        self.assert_same_as_without()

    def test_untouched_library_same_result(self):
        self.plant("library/bad.py", ASCII_HITS)
        self.assert_same_as_without()


# ------------------------------------------------------------------------------------------------ 3. Rust paths
NOTES = "pub fn peek(p: &str) -> String { std::fs::read_to_string(p).unwrap_or_default() }\n"   # code, not .rs
LIB_RS = "pub mod x;\npub fn f() -> u32 {\n    1\n}\n"


class RustPaths(Base):
    KIND = L.RSPATH
    RULE = "rs_path_hits"

    def setUp(self):
        super().setUp()
        self.plant("rust/Cargo.toml", '[workspace]\nmembers = ["jl", "jl-core"]\n\n[workspace.dependencies]\n'
                                      'jl-core = { path = "jl-core" }\n')
        self.plant("rust/jl/Cargo.toml", '[package]\nname = "jl"\nversion = "0.1.0"\n\n[dependencies]\n'
                                          'jl-core = { workspace = true }\n')
        self.plant("rust/jl-core/Cargo.toml", '[package]\nname = "jl-core"\nversion = "0.1.0"\n')
        self.plant("rust/jl-core/src/lib.rs", "pub fn g() {}\n")
        self.plant("rust/jl/src/x.rs", "pub fn h() {}\n")
        self.plant("rust/jl/src/notes.md", NOTES)

    def lib_rs(self, body: str) -> None:
        self.plant("rust/jl/src/lib.rs", LIB_RS + body)

    def test_planted_path_attribute_to_a_non_rs_file_is_refused(self):
        self.lib_rs('#[path = "notes.md"]\nmod notes;\n')
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/jl/src/lib.rs:5"})
        self.assertIn("not a .rs file", self.mine(res)[0]["text"])
        old_code, old = self.scan_without_rule()   # the gap: notes.md is read as data, its code never as code
        self.assertEqual(old_code, 0, old["hits"])

    def test_every_spelling_of_the_attribute(self):
        cases = {
            "inner, spaced": '#! [ path = "notes.md" ]\n',
            "raw string": '#[path = r#"notes.md"#]\nmod n;\n',
            "multi-line": '#[\n    path\n    =\n    "notes.md"\n]\nmod n;\n',
            "cfg_attr": '#[cfg_attr(all(), path = "notes.md")]\nmod n;\n',
            "nested cfg_attr": '#[cfg_attr(unix, cfg_attr(all(), path = "notes.md"))]\nmod n;\n',
            "escape in the string": '#[path = "notes\\x2emd"]\nmod n;\n',
            "raw identifier": '#[r#path = "notes.md"]\nmod n;\n',
            "built by a macro": '#[path = concat!("x", ".rs")]\nmod n;\n',
            "built by env!": '#[path = env!("X")]\nmod n;\n',
            "leaves the library, .rs": '#[path = "../../../../outside.rs"]\nmod n;\n',
            "absolute, .rs": '#[path = "/tmp/x.rs"]\nmod n;\n',
            "no such .rs": '#[path = "gone.rs"]\nmod n;\n',
            "a skipped dir": '#[path = "target/y.rs"]\nmod n;\n',
            "include! of a non-.rs file": 'include!("notes.md");\n',
            "include! of build output": 'include!(concat!(env!("OUT_DIR"), "/gen.rs"));\n',
            "include! by its full path": 'std::include!("notes.md");\n',
            "include renamed": 'use std::include as inc;\ninc!("notes.md");\n',
            "a meta passed to a macro": 'macro_rules! m { ($m:meta) => { #[$m] mod n; } }\nm!(path = "notes.md");\n',
            "an attribute a macro names": 'macro_rules! m { ($a:ident, $v:literal) => { #[$a = $v] mod n; } }\n',
            "mod in a skipped dir": "mod target;\n",
            "a test-only file into the module": '#[path = "../tests/t.rs"]\nmod t;\n',
            "include! of a test-only file": 'include!("../tests/t.rs");\n',
        }
        self.plant("rust/jl/tests/t.rs", "pub fn t() {}\n")   # tests/: the own-package rule does not read it
        self.plant("rust/jl/src/target/y.rs", "pub fn y() {}\n")
        for name, body in cases.items():
            with self.subTest(name):
                self.lib_rs(body)
                code, res = self.scan("--no-own-package")
                self.assertEqual(code, 3, (name, res["hits"]))
                self.assertTrue(self.mine(res), name)
                self.assertTrue(all(h["cat"] == "b" and h["where"].startswith("rust/jl/src/lib.rs:")
                                    for h in self.mine(res)), name)

    def test_cargo_paths(self):
        cases = {
            "[lib] path": '[package]\nname = "jl"\nversion = "0.1.0"\n\n[lib]\npath = "src/notes.md"\n',
            "[[bin]] path": '[package]\nname = "jl"\nversion = "0.1.0"\n\n[[bin]]\nname = "b"\npath = "../../../x.rs"\n',
            "build script": '[package]\nname = "jl"\nversion = "0.1.0"\nbuild = "src/notes.md"\n',
            "dependency outside": '[package]\nname = "jl"\nversion = "0.1.0"\n\n[dependencies]\no = { path = "../../../o" }\n',
            "does not parse": '[package\nname = "jl"\n',
        }
        for name, toml in cases.items():
            with self.subTest(name):
                self.plant("rust/jl/Cargo.toml", toml)
                code, res = self.scan("--no-own-package")
                self.assertEqual(code, 3, (name, res["hits"]))
                self.assertTrue({h["where"].split(":")[0] for h in self.mine(res)} == {"rust/jl/Cargo.toml"}, name)
        self.plant("rust/jl/tests/t.rs", "pub fn t() {}\n")
        self.plant("rust/jl/Cargo.toml", '[package]\nname = "jl"\nversion = "0.1.0"\n\n[[test]]\nname = "t"\npath = "tests/t.rs"\n')
        self.plant("rust/jl-core/rust-toolchain", "1.99.0\n")   # the legacy form: a channel name, no hit
        self.plant("rust/.cargo/config.toml", '[build]\nrustc-wrapper = "x"\n')
        self.plant("rust/rust-toolchain.toml", '[toolchain]\npath = "/opt/t"\n')
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual({h["where"].split(":")[0] for h in self.mine(res)},
                         {"rust/.cargo/config.toml", "rust/rust-toolchain.toml"})

    def test_never_allow_listed_and_on_without_own_package(self):
        self.lib_rs('#[path = "notes.md"]\nmod notes;\n')
        code, res = self.scan()
        self.assertEqual(self.places(res), {"rust/jl/src/lib.rs:5"})
        shas = sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in self.lib.rglob("*") if p.is_file())
        base = {"sha256": shas, "match": ".*", "views": ["wide", "narrow"], "reason": "t", "reviewer": "t", "signed": True}
        self.allow.write_text(json.dumps({"allow": [{"id": "by-rule", "rule": self.KIND, **base}, {"id": "any", **base}]}))
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            self.assertEqual((code, self.places(res)), (3, {"rust/jl/src/lib.rs:5"}), extra)

    def test_near_misses_no_hit(self):
        self.lib_rs('#[path = "x.rs"]\nmod y;\n'                      # an existing library .rs file
                    '#[path = "x\\u{2e}rs"]\nmod z;\n'               # the same, through an escape
                    '// #[path = "notes.md"] mod n; include!("notes.md");\n'
                    '/* #[path = "notes.md"]\n   /* nested */ include!("notes.md"); */\n'
                    'pub const S: &str = "#[path = \\"notes.md\\"] include!(\\"notes.md\\")";\n'
                    'pub const R: &str = r#"#[path = "notes.md"]"#;\n'
                    'pub const T: &str = include_str!("notes.md");\n'
                    'pub const B: &[u8] = include_bytes!("notes.md");\n'
                    'pub fn p() -> usize {\n    let path = "notes.md";\n    let mut path2 = path;\n'
                    '    path2 = "x";\n    path.len() + path2.len()\n}\n'
                    'macro_rules! unit { ($(#[$doc:meta])* $name:ident, $unit:literal) => {\n'
                    '    $(#[$doc])*\n    #[doc = concat!("A value in ", $unit, ".")]\n'
                    '    pub struct $name(pub f64);\n} }\n'
                    'unit!(\n    /// metres\n    Metres, "m"\n);\n')
        self.assert_same_as_without()

    def test_untouched_library_same_result(self):
        self.lib_rs("")
        self.plant("library/bad.py", ASCII_HITS)
        self.assert_same_as_without()

    def test_rs_str(self):
        self.assertEqual(L._rs_str('"a\\x2eb\\u{2E}c\\\n   d"'), "a.b.cd")
        self.assertEqual(L._rs_str('r##"a"#b"##'), 'a"#b')
        self.assertIsNone(L._rs_str('"\\q"'))
        self.assertIsNone(L._rs_str('"\\xff"'))


if __name__ == "__main__":
    unittest.main()
