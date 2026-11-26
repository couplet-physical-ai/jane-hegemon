"""scripts/libscan.py: one more category-b refusal and two fixes (overseer's ruling Nov 26 ~20:35Z; jh-scan-four).

1. folder the scan skips: a target / .git / node_modules folder at any depth, other than the Cargo workspace's build
   folder rust/target (and Python source inside rust/target) is a (b) hit;
2. compiled Python without its source, the archive part: a data archive (.npz, .pt, .safetensors) with no code entry
   passes; code in any archive, a nested zip, an archive that cannot be listed, is encrypted or whose local headers
   disagree with its directory stays a refusal; any other archive stays a refusal as built;
3. a code file over the 50 MB cap is a (b) hit instead of an info line.
Each: the planted case gives exit 3 with the kind; harmless near-misses give no hit; a library without any of them
gives the same result as the scan without the rule, hit for hit. Fixtures use made-up names only (no task id).

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_four
"""
from __future__ import annotations

import io
import os
import struct
import unittest
import zipfile
from unittest import mock

from scripts.tests.test_libscan_three import ASCII_HITS, Base, L  # noqa: F401


# ------------------------------------------------------------------------------------------------ 1. skipped folders
class SkippedFolders(Base):
    KIND = L.SKIPDIR
    RULE = "skipdir_hits"

    def test_planted_library_target_py_is_refused(self):
        self.plant("library/target/x.py", ASCII_HITS)
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/target:1"})
        self.assertTrue(all(h["cat"] == "b" for h in self.mine(res)))
        old_code, old = self.scan_without_rule()   # the gap: files() never reads target/
        self.assertEqual(old_code, 0, old["hits"])

    def test_every_name_on_the_skip_list_at_any_depth(self):
        self.plant("library/node_modules/m.py", "X = 1\n")
        self.plant("models/deep/.git/config", "x\n")
        self.plant("rust/jl-core/target/debug/x.d", "x\n")   # a per-crate target: not the workspace's
        self.plant("target/y.py", "Y = 1\n")
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"library/node_modules:1", "models/deep/.git:1",
                                            "rust/jl-core/target:1", "target:1"})

    def test_python_source_inside_the_build_folder_is_refused(self):
        self.plant("rust/target/release/build/out/gen.py", "X = 1\n")
        self.plant("rust/target/release/stub.PYI", "X: int\n")
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/target/release/build/out/gen.py:1", "rust/target/release/stub.PYI:1"})

    def test_near_misses_no_hit(self):
        self.plant("rust/target/release/.fingerprint/x/lib-x.json", "{}\n")   # the build folder as cargo leaves it
        self.plant("rust/target/release/deps/x.d", "x\n")
        self.plant("rust/target/CACHEDIR.TAG", "Signature: x\n")
        self.plant("library/target", "a file named target\n")
        self.plant("library/targets/t.json", "{}\n")
        self.plant("library/__pycache__/r2.cpython-312.pyc", b"x")   # with its source r2.py: as before
        self.plant(".pytest_cache/v/cache/lastfailed", "{}\n")
        self.assertEqual(self.mine(self.scan()[1]), [])
        for view in ("narrow", "wide"):
            for extra in ((), ("--no-own-package",)):
                code, res = self.scan(*extra, view=view)
                old_code, old = self.scan_without_rule(*extra, view=view)
                self.assertEqual(self.mine(res), [], (view, extra))
                self.assertEqual((code, res["hits"]), (old_code, old["hits"]), (view, extra))

    def test_linked_folder_is_the_link_rules(self):
        (self.lib / "models").mkdir(exist_ok=True)
        os.symlink("../models", self.lib / "library" / "target")
        code, res = self.scan()
        self.assertEqual(code, 3)
        self.assertEqual(self.mine(res), [])
        self.assertIn("library/target:1", {h["where"] for h in res["hits"] if h["kind"] == L.LINK})

    def test_never_allow_listed_and_on_without_own_package(self):
        self.plant("library/node_modules/m.py", "X = 1\n")
        self.assert_never_allowed("library/node_modules")

    def test_untouched_library_same_as_without(self):
        self.assert_same_as_without()


# ------------------------------------------------------------------------------------------------ 2. data archives
def npy(descr: str = "<f8", shape: tuple = (3,), body: bytes = b"\0" * 24) -> bytes:
    """An .npy file written by hand (format 1.0): magic, version, header length, the header dict, the data."""
    h = repr({"descr": descr, "fortran_order": False, "shape": shape}).encode("latin1")
    h += b" " * (63 - (10 + len(h)) % 64) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(h)) + h + body


def zipped(entries: dict[str, bytes], encrypt_first: bool = False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in entries.items():
            z.writestr(n, b)
    raw = bytearray(buf.getvalue())
    if encrypt_first:   # set the encrypted flag on the first entry, in the local header and in the directory
        raw[6] |= 1
        cd = raw.rfind(b"PK\x01\x02")
        while raw.rfind(b"PK\x01\x02", 0, cd) != -1:
            cd = raw.rfind(b"PK\x01\x02", 0, cd)
        raw[cd + 8] |= 1
    return bytes(raw)


def safetensors() -> bytes:
    hdr = b'{"w":{"dtype":"F32","shape":[2],"data_offsets":[0,8]}}'
    return struct.pack("<Q", len(hdr)) + hdr + b"\0" * 8


class DataArchives(Base):
    KIND = L.PYC
    RULE = "pyc_hits"

    def test_clean_data_archives_pass_now_and_were_refused_before(self):
        self.plant("models/w.npz", zipped({"w.npy": npy(), "b.npy": npy()}))
        self.plant("models/m.pt", zipped({"m/data/0": b"\0" * 16, "m/version": b"3\n"}))
        self.plant("models/z.safetensors", zipped({"w.npy": npy()}))   # a zip renamed: judged by its content
        self.plant("models/real.safetensors", safetensors())
        code, res = self.scan("--no-own-package")
        self.assertEqual(self.mine(res), [], res["hits"])
        self.assertIn(code, (0, 4))
        with mock.patch.object(L, "data_archive_why", lambda p: "a zip archive (zipimport imports from any zip)"):
            old_code, old = self.scan("--no-own-package")   # the rule as built at 225d4c09: every zip is a hit
        self.assertEqual(old_code, 3)
        self.assertEqual(self.places(old), {"models/w.npz:1", "models/m.pt:1", "models/z.safetensors:1"})

    def test_npz_and_safetensors_pass_in_the_default_view_pt_stays_the_own_package_rules(self):
        self.plant("models/w.npz", zipped({"w.npy": npy()}))
        self.plant("models/real.safetensors", safetensors())
        code, res = self.scan()
        self.assertEqual(self.mine(res), [])
        self.assertEqual([h for h in res["hits"] if h["cat"] in ("a", "b")], [])
        self.plant("models/m.pt", zipped({"m/version": b"3\n"}))
        code, res = self.scan()
        self.assertEqual(self.mine(res), [])
        self.assertEqual(code, 3)   # D132: a .pt is "own package: pickled file" in the default view, as before
        self.assertIn("models/m.pt:1", {h["where"] for h in res["hits"] if h["kind"].startswith("own package: pickled")})

    def test_code_entries_in_a_data_archive_are_refused(self):
        cases = {"models/a.npz": {"w.npy": npy(), "pkg/mod.PY": b"X = 1\n"},
                 "models/b.pt": {"m/data/0": b"\0", "deep/x/y.pyc": b"\0"},
                 "models/c.safetensors": {"lib.cpython-312-x86_64-linux-gnu.so": b"\x7fELF"},
                 "models/d.npz": {"x.pyd": b"\0"}, "models/e.npz": {"site.pth": b"import os\n"},
                 "models/f.npz": {"x.pyo": b"\0"}}
        for rel, entries in cases.items():
            self.plant(rel, zipped(entries))
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3)
        self.assertEqual(self.places(res), {f"{r}:1" for r in cases})
        self.assertTrue(all("code entry" in h["text"] for h in self.mine(res)), self.mine(res))

    def test_nested_encrypted_duplicate_unlistable_mismatched_fail_closed(self):
        self.plant("models/n.npz", zipped({"w.npy": npy(), "inner.npy": zipped({"m.py": b"X = 1\n"})}))   # zip by bytes
        self.plant("models/n2.npz", zipped({"w.egg": b"not a zip"}))   # an archive by name
        self.plant("models/enc.npz", zipped({"w.npy": npy()}, encrypt_first=True))
        dup = zipped({"w.npy": npy(), "x.npy": npy()}).replace(b"x.npy", b"w.npy")
        self.plant("models/dup.npz", dup)
        bad = bytearray(zipped({"w.npy": npy()}))
        bad[30:35] = b"q.npy"   # the local header's name differs from the directory's
        self.plant("models/mis.npz", bytes(bad))
        trunc = zipped({"w.npy": npy() * 50})
        self.plant("models/cut.pt", trunc[:200] + trunc[-22:])   # directory intact, entry data cut short
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3)
        why = {h["where"]: h["text"] for h in self.mine(res)}
        self.assertIn("nested zip", why["models/n.npz:1"])
        self.assertIn("nested archive", why["models/n2.npz:1"])
        self.assertIn("encrypted", why["models/enc.npz:1"])
        self.assertIn("duplicate", why["models/dup.npz:1"])
        self.assertIn("cannot be listed", why["models/mis.npz:1"])
        self.assertIn("models/cut.pt:1", why)

    def test_other_suffixes_stay_refused(self):
        z = zipped({"w.npy": npy()})
        for rel in ("models/w.bin", "models/w", "models/w.zip", "models/w.npy", "models/w.whl"):
            self.plant(rel, z)
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3)
        self.assertEqual(self.places(res), {"models/w.bin:1", "models/w:1", "models/w.zip:1", "models/w.npy:1",
                                            "models/w.whl:1"})

    def test_untouched_library_same_as_without(self):
        self.assert_same_as_without()


# ------------------------------------------------------------------------------------------------ 3. big code files
class BigCodeFiles(Base):
    KIND = L.BIGCODE
    RULE = "big_code"

    def sparse(self, rel: str, size: int = 50_000_001) -> None:
        q = self.lib / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        with open(q, "wb") as f:   # a sparse file: the size without the bytes (the scan must not read it)
            f.write(b"// x\n")
            f.truncate(size)

    def info_skipped(self) -> set[str]:   # info lines are not in the JSON: the scan function itself
        res = L.scan(self.lib, L.load_exam(self.exam, 2), [], "narrow")
        return {h.where for h in res["hits"] if h.cat == "info" and h.kind == "skipped (too large)"}

    def scan_without_rule(self, *extra: str, view: str = "narrow") -> tuple[int, dict]:
        with mock.patch.object(L, "big_code", lambda rel: False):
            return self.scan(*extra, view=view)

    def test_planted_big_rust_file_is_refused(self):
        self.sparse("rust/jl-core/src/big.rs")
        code, res = self.scan()
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"rust/jl-core/src/big.rs:1"})
        self.assertTrue(all(h["cat"] == "b" for h in self.mine(res)))
        old_code, old = self.scan_without_rule()   # the gap: an info line, exit 0
        self.assertEqual(old_code, 0, old["hits"])
        with mock.patch.object(L, "big_code", lambda rel: False):
            self.assertIn("rust/jl-core/src/big.rs", self.info_skipped())

    def test_every_code_suffix_and_the_cargo_files(self):
        rels = ["library/big.py", "rust/x/build.rs", "tools/big.sh", "library/big.pyi", "rust/jl-gpu/kernels/k.cu",
                "library/noext", "rust/x/Cargo.toml", "rust/rust-toolchain.toml", "rust/.cargo/config.toml"]
        for r in rels:
            self.sparse(r)
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3)
        self.assertTrue({f"{r}:1" for r in rels} <= self.places(res), self.places(res))

    def test_data_over_the_cap_and_code_at_the_cap_no_hit(self):
        self.sparse("models/big.json")
        self.sparse("models/big.md")
        code, res = self.scan("--no-own-package")
        self.assertEqual(self.mine(res), [])
        self.assertEqual(self.info_skipped(), {"models/big.json", "models/big.md"})   # the info line, as before
        (self.lib / "models" / "big.json").unlink()
        (self.lib / "models" / "big.md").unlink()
        self.plant("library/at_cap.py", "X = 1\n" + "#" * 994)   # exactly at the (lowered) cap: read as before
        with mock.patch.object(L, "TEXT_CAP", 1000):
            self.assertEqual((self.lib / "library" / "at_cap.py").stat().st_size, 1000)
            self.assertEqual(self.mine(self.scan("--no-own-package")[1]), [])
            self.plant("library/at_cap.py", "X = 1\n" + "#" * 995)   # one byte over
            self.assertEqual(self.places(self.scan("--no-own-package")[1]), {"library/at_cap.py:1"})

    def test_never_allow_listed_and_on_without_own_package(self):
        self.sparse("library/big.py")
        allow_all = {"sha256": [], "match": ".*", "views": ["wide", "narrow"], "reason": "t", "reviewer": "t",
                     "signed": True}
        import json   # noqa: PLC0415
        self.allow.write_text(json.dumps({"allow": [{"id": "by-rule", "rule": self.KIND, **allow_all},
                                                    {"id": "any", **allow_all}]}))
        for extra in ((), ("--no-own-package",)):
            code, res = self.scan(*extra)
            self.assertEqual(code, 3, extra)
            self.assertEqual(self.places(res), {"library/big.py:1"}, extra)

    def test_untouched_library_same_as_without(self):
        self.assert_same_as_without()


if __name__ == "__main__":
    unittest.main()
