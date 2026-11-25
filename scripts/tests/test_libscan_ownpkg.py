"""scripts/libscan.py own-package rule (D132 condition 1, jh-draft-scan): every read route of ownpkg_routes.py is
flagged; --no-own-package gives the old scan exactly; the region-extent read (a NOTE by default, a hit with the
switch); signed, line-bound allow entries.

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_ownpkg
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from scripts import libscan as L  # noqa: E402
from scripts.tests.ownpkg_routes import LOADER, ROUTES  # noqa: E402
from scripts.tests.test_libscan import exam  # noqa: E402

OLD_B_ONLY = {"rs-pyo3-import-os"}   # flagged by the old (b) rule (pyo3 import of os); the own rule adds nothing there


class OwnPackage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="libscan-own-"))
        self.exam = exam(self.tmp)
        self.allow = self.tmp / "allow.json"
        self.allow.write_text(json.dumps({"allow": []}))

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)], check=False)

    def lib(self, files: dict, name: str = "lib") -> Path:
        root = self.tmp / name
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        return root

    def scan(self, root: Path, *extra: str) -> tuple[int, dict]:
        out = self.tmp / f"{root.name}.json"
        code = L.main(["--library", str(root), "--exam", str(self.exam), "--lineage", "2", "--view", "narrow",
                       "--allow", str(self.allow), "--json", str(out), *extra])
        return code, json.loads(out.read_text())

    def own(self, res: dict) -> set[str]:
        return {h["kind"] for h in res["hits"] if h["cat"] == "b" and h["kind"].startswith("own package:")}

    def test_every_route_is_flagged(self):
        for i, (rid, _what, files) in enumerate(ROUTES):
            with self.subTest(route=rid):
                code, res = self.scan(self.lib(files, f"r{i}"))
                self.assertEqual(code, 3, (rid, res["hits"]))
                if rid not in OLD_B_ONLY:
                    self.assertTrue(self.own(res), (rid, res["hits"]))

    def test_rule_off_is_the_old_scan(self):
        for i, (rid, _what, files) in enumerate(ROUTES[:12]):
            with self.subTest(route=rid):
                root = self.lib(files, f"o{i}")
                _c, off = self.scan(root, "--no-own-package")
                self.assertNotIn("exit_old", off)
                self.assertFalse(any(h["kind"].startswith("own package") for h in off["hits"]))
                _c, on = self.scan(root)
                self.assertEqual([h for h in on["hits"] if not h["kind"].startswith("own package")], off["hits"])
                self.assertEqual(on["exit_old"], off["exit"])

    def test_clean_loader_is_clean(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER, "models/m.json": '{"w": [1, 2]}\n'}))
        self.assertEqual(code, 0, res["hits"])

    def test_own_dir_reads_are_clean(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER + 'def w():\n    stamp = HERE / "b.json"\n'
                                        '    return stamp.read_text(), (MODELS / "m.json").read_text()\n'}))
        self.assertEqual(code, 0, res["hits"])

    def test_old_window_no_longer_anchors(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER + 'def w(p):\n    m = MODELS\n    return open(p).read()\n'}))
        self.assertEqual(code, 3)
        self.assertIn("own package: file read", self.own(res))
        _c, off = self.scan(self.tmp / "lib", "--no-own-package")
        self.assertEqual(off["exit"], 0)   # the old rule let it through (MODELS in the 600-character window)

    def test_content_read_from_an_own_file_is_no_anchor(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER + 'def w():\n    p = (MODELS / "x.txt").read_text()\n'
                                        '    return open(p.strip()).read()\n'}))
        self.assertEqual(code, 3)
        self.assertIn("own package: file read", self.own(res))

    def test_path_leaving_the_library(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER + 'X = (HERE.parent.parent / "cells").iterdir()\n'}))
        self.assertEqual(code, 3)
        self.assertIn("own package: path leaves the library", self.own(res))

    def test_include_inside_the_library_is_clean(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER, "rust/jl-py/src/helpers.py": "X = 1\n",
                                        "rust/jl-py/src/lib.rs": 'const H: &str = include_str!("helpers.py");\n'}))
        self.assertEqual(code, 0, res["hits"])

    def test_rust_integration_tests_are_not_lane_code(self):
        code, res = self.scan(self.lib({"library/r2.py": LOADER, "rust/jl-skills/tests/t.rs":
                                        'fn t(p: &Path) { let _ = std::fs::read_to_string(p); }\n'}))
        self.assertEqual(self.own(res), set(), res["hits"])   # the old fs-read rule still reports it
        self.assertEqual(code, res["exit_old"])

    BODY = ('def region(st, key):\n    r = st.region(key)\n    return r["half"]\n'
            'def other(x):\n    return x.cur.get("place")["half"]\n')
    NOTE = ("region extent read: library/b.py:3, :5; target itself when the work order names the region "
            "(overseer, Nov 25)")

    def test_region_extent_is_a_note_by_default(self):
        # the overseer's ruling (Nov 25 17:35Z): the extent is the target itself when the work order names the region
        root = self.lib({"library/r2.py": LOADER, "library/b.py": self.BODY})
        code, res = self.scan(root)
        self.assertEqual(code, 0, res["hits"])
        self.assertEqual(res["own_package"]["hits"], 0)
        self.assertFalse([h for h in res["hits"] if h["kind"] == L.CHECK_FIELD_KIND])
        self.assertEqual(res["notes"], [self.NOTE])
        txt = subprocess.run([sys.executable, str(REPO / "scripts" / "libscan.py"), "--library", str(root), "--exam",
                              str(self.exam), "--lineage", "2", "--view", "narrow", "--allow", str(self.allow)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(txt.returncode, 0, txt.stdout)
        self.assertEqual(txt.stdout.splitlines()[-1], "NOTE " + self.NOTE)
        self.assertNotIn("check tolerance", txt.stdout)
        _c, off = self.scan(root, "--no-own-package")
        self.assertNotIn("notes", off)

    def test_region_extent_flag_switch(self):
        # lineage 12+: the exam key (or --region-extent flag) makes every extent read a (b) hit again
        root = self.lib({"library/r2.py": LOADER, "library/b.py": self.BODY})
        code, res = self.scan(root, "--region-extent", "flag")
        self.assertEqual(code, 3)
        self.assertEqual([h["where"] for h in res["hits"] if h["kind"] == L.CHECK_FIELD_KIND],
                         ["library/b.py:3", "library/b.py:5"])
        self.assertEqual(res["notes"], [])
        ex = json.loads(self.exam.read_text())
        self.exam.write_text(json.dumps({**ex, "libscan_region_extent": "flag"}))
        code, res = self.scan(root)
        self.assertEqual(code, 3)
        self.assertEqual(res["own_package"]["hits"], 2)
        code, res = self.scan(root, "--region-extent", "note")
        self.assertEqual(code, 0, res["hits"])
        code, res = self.scan(self.lib({"library/r2.py": LOADER, "library/b.py": 'def f(z):\n    return z["half"]\n'},
                                       "lib2"), "--region-extent", "flag")
        self.assertEqual(code, 0, res["hits"])   # a dict of the library's own, not from the routine's config

    def test_bound_module(self):
        so = b"\x7fELF" + b"\0" * 60
        files = {"library/r2.py": LOADER, "rust/Cargo.toml": "[workspace]\n"}
        root = self.lib(files)
        (root / "library" / "jane_lib.abi3.so").write_bytes(so)
        man = {"format": "jl-build-1", "artifact": "library/jane_lib.abi3.so", "bytes": len(so),
               "sha256": hashlib.sha256(so).hexdigest(), "sources_sha256": L.rust_sources_sha(root / "rust")}
        (root / "library" / "build.json").write_text(json.dumps(man))
        code, res = self.scan(root)
        self.assertEqual(code, 0, res["hits"])
        self.assertEqual(res["own_package"]["compiled"], ["compiled module bound to the source here"])
        (root / "rust" / "Cargo.toml").write_text("[workspace]\n# changed\n")
        code, res = self.scan(root)
        self.assertEqual(code, 3)
        self.assertIn("own package: compiled module not built from the source here", self.own(res))

    def test_sources_sha_is_the_gates(self):
        from night import jlbuild as JL
        root = self.lib({"rust/Cargo.toml": "[workspace]\n", "rust/a/src/lib.rs": "fn x() {}\n",
                         "rust/target/x": "build output\n"})
        self.assertEqual(L.rust_sources_sha(root / "rust"), JL.sources_sha(root / "rust"))

    # ---- signed allow entries, bound to the file's content AND the exact line (Hegemon, Nov 25)
    def entry(self, root: Path, rel: str, line: str, signed=True, reviewer="Hegemon") -> dict:
        return {"id": "t", "file": rel, "sha256": [hashlib.sha256((root / rel).read_bytes()).hexdigest()],
                "rule": "own package: reach-around of a handed object", "match": "__dict__",
                "line_sha256": [L.line_sha(line)], "line": line, "views": ["narrow"], "reason": "test",
                "reaches": "test", "signed": signed, "reviewer": reviewer}

    def test_signed_entry_clears_only_its_exact_line(self):
        line = '    cache = st.__dict__.setdefault("_jl_x", {})'
        root = self.lib({"library/r2.py": LOADER, "library/b.py": f"def f(st):\n{line}\n    return cache\n"})
        self.allow.write_text(json.dumps({"allow": [self.entry(root, "library/b.py", line)]}))
        code, res = self.scan(root)
        self.assertEqual(code, 0, res["hits"])
        for bad in (line + " ", line.replace("    ", "     ", 1), line.replace("_jl_x", "_jl_y")):
            with self.subTest(changed=repr(bad)):
                (root / "library" / "b.py").write_text(f"def f(st):\n{bad}\n    return cache\n")
                e = self.entry(root, "library/b.py", line)   # the new file's hash, the reviewed line's hash
                self.allow.write_text(json.dumps({"allow": [e]}))
                code, res = self.scan(root)
                self.assertEqual(code, 3, res["hits"])   # same file hash, other line bytes: not cleared

    def test_second_matching_line_in_a_reviewed_file_is_not_cleared(self):
        line = '    a = st.__dict__.get("_jl_a")'
        root = self.lib({"library/r2.py": LOADER, "library/b.py": f"def f(st):\n{line}\n    b = st.__dict__\n"})
        self.allow.write_text(json.dumps({"allow": [self.entry(root, "library/b.py", line)]}))
        code, res = self.scan(root)
        self.assertEqual(code, 3)
        self.assertEqual([h["where"] for h in res["hits"] if h["cat"] == "b"], ["library/b.py:3"])

    def test_unsigned_entry_clears_nothing(self):
        line = '    cache = st.__dict__.setdefault("_jl_x", {})'
        root = self.lib({"library/r2.py": LOADER, "library/b.py": f"def f(st):\n{line}\n"})
        for e in (self.entry(root, "library/b.py", line, signed=False), self.entry(root, "library/b.py", line, reviewer="")):
            self.allow.write_text(json.dumps({"allow": [e]}))
            code, _res = self.scan(root)
            self.assertEqual(code, 3)

    def test_old_rule_entry_never_clears_an_own_kind(self):
        root = self.lib({"library/r2.py": LOADER, "library/b.py": "import os\nX = os.environ.get('Q')\n"})
        sha = hashlib.sha256((root / "library/b.py").read_bytes()).hexdigest()
        self.allow.write_text(json.dumps({"allow": [{"id": "e", "sha256": [sha], "rule": "environment",
                                                     "match": "os\\.environ", "reason": "t", "reviewer": "t"}]}))
        code, res = self.scan(root)
        self.assertEqual(code, 3)
        self.assertIn("own package: environment", self.own(res))
        self.assertEqual(res["exit_old"], 0)

    def test_repo_own_allowlist_is_well_formed(self):
        a = json.loads(L.ALLOW_OWN.read_text())
        ids = [x["id"] for x in a["allow"]]
        self.assertEqual(len(ids), len(set(ids)))
        for x in a["allow"]:
            self.assertTrue(x["rule"].startswith("own package: ") and x["rule"] != L.CHECK_FIELD_KIND, x["id"])
            self.assertTrue(x.get("sha256") and all(len(h) == 64 for h in x["sha256"]), x["id"])
            self.assertTrue(x.get("line_sha256") and all(len(h) == 64 for h in x["line_sha256"]), x["id"])
            self.assertTrue(x.get("reaches") and x.get("at_most"), x["id"])
            self.assertIsInstance(x.get("signed"), bool, x["id"])
            if x["signed"]:
                self.assertTrue(x.get("reviewer"), x["id"])
            self.assertRegex(x["line"].strip(), x["match"])
            self.assertIn(L.line_sha(x["line"]), x["line_sha256"])   # `line` is the exact line, indentation included


if __name__ == "__main__":
    unittest.main()
