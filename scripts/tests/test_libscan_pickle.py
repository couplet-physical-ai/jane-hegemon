"""scripts/libscan.py: a pickle in the library is a category-b refusal (overseer's rulings Nov 26 ~20:38Z and ~20:40Z;
jh-scan-four, its own commit so it can be taken or dropped alone).

Unpickling runs code wherever the file sits, so: a file named .pkl / .pickle / .joblib (any case, x.pkl.gz too), any
file starting with pickle protocol bytes (0x80 0x02-0x05), an .npy with an object field or an unreadable header, a
compressed stream of a pickle, an archive with a pickle entry (data.pkl of a torch .pt) or an object .npy entry, and a
non-zip .pt are hits. Checked by bytes only: nothing is unpickled. Plain numeric .npz, a real .safetensors, ELF files
and text files are no hit. Fixtures use made-up names only (no task id).

    timeout 300 nice -n 19 python3 -m unittest scripts.tests.test_libscan_pickle
"""
from __future__ import annotations

import bz2
import gzip
import lzma
import pickle
import struct
import unittest
from unittest import mock

from scripts.tests.test_libscan_four import npy, safetensors, zipped
from scripts.tests.test_libscan_three import Base, L

PKL2 = pickle.dumps({"w": [1.0, 2.0]}, protocol=2)   # written here, never loaded from a library
PKL5 = pickle.dumps([1, 2], protocol=5)


def npyd(descr, shape: tuple = (1,), body: bytes = b"\0" * 16) -> bytes:
    """An .npy (format 1.0) whose descr may be a structured list, written by hand."""
    h = repr({"descr": descr, "fortran_order": False, "shape": shape}).encode("latin1")
    h += b" " * (63 - (10 + len(h)) % 64) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(h)) + h + body


def torch_like_pt() -> bytes:
    """The layout torch.save writes (a zip: archive/data.pkl, archive/data/0, archive/version), without torch."""
    return zipped({"archive/data.pkl": PKL2, "archive/data/0": b"\0" * 16, "archive/version": b"3\n"})


class Pickles(Base):
    KIND = L.PICKLE
    RULE = "pickle_hits"

    def test_planted_archive_cases_are_refused_and_passed_without_the_rule(self):
        self.plant("models/m.pt", torch_like_pt())   # clean of code: commit 2 passes it (no code entry)
        self.plant("models/o.npz", zipped({"w.npy": npy(), "o.npy": npy("|O", (2,), PKL2)}))
        self.plant("models/s.npz", zipped({"w.npy": npy(), "x.pkl": b"(lp0\n."}))   # a protocol-0 pickle, by name
        self.plant("models/h.npz", zipped({"w.npy": npy(), "h": PKL5}))   # by its first bytes
        self.plant("models/bad.npz", zipped({"w.npy": npy()[:9] + b"\xff" * 40}))   # header cannot be parsed
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3, res["hits"])
        self.assertEqual(self.places(res), {"models/m.pt:1", "models/o.npz:1", "models/s.npz:1", "models/h.npz:1",
                                            "models/bad.npz:1"})
        self.assertTrue(all(h["cat"] == "b" for h in self.mine(res)))
        old_code, old = self.scan_without_rule("--no-own-package")   # the commit before: data archives pass
        self.assertIn(old_code, (0, 4), old["hits"])

    def test_planted_loose_cases_are_refused(self):
        self.plant("models/a.PKL", b"(lp0\n.")
        self.plant("models/b.pickle", b"x")
        self.plant("models/c.joblib", b"x")
        self.plant("models/d.pkl.gz", gzip.compress(PKL2))
        self.plant("models/table.bin", PKL2)   # any name, by its first bytes
        self.plant("library/notes", PKL5)
        self.plant("models/o.npy", npy("|O", (2,), PKL2))
        self.plant("models/st.npy", npyd([("a", "<f8"), ("b", "|O")]))
        self.plant("models/bad.npy", b"\x93NUMPY\x01\x00\x10\x00{'descr': <<<<}\n")
        self.plant("models/fake.npy", b"not an npy")
        self.plant("models/old.pt", b"\x80\x02\x8a\x0al\xfc\x9cF\xf9 j\xa8P\x19.")   # legacy torch: a pickle
        self.plant("models/old2.ckpt", b"some legacy bytes")
        self.plant("models/w.gz", gzip.compress(PKL2))
        self.plant("models/w.bz2", bz2.compress(PKL5))
        self.plant("models/w.xz", lzma.compress(PKL2))
        self.plant("target/deep/x.bin", PKL2)   # in a folder the scan skips: still read here
        code, res = self.scan("--no-own-package")
        self.assertEqual(code, 3)
        want = {"models/a.PKL", "models/b.pickle", "models/c.joblib", "models/d.pkl.gz", "models/table.bin",
                "library/notes", "models/o.npy", "models/st.npy", "models/bad.npy", "models/fake.npy", "models/old.pt",
                "models/old2.ckpt", "models/w.gz", "models/w.bz2", "models/w.xz", "target/deep/x.bin"}
        self.assertEqual(self.places(res), {f"{r}:1" for r in want})

    def test_structured_object_dtype_header(self):
        self.assertTrue(L._npy_object([("a", "<f8"), ("b", "|O")]))
        self.assertTrue(L._npy_object([("a", [("x", "|O")])]))
        self.assertFalse(L._npy_object([("a", "<f8"), (("t", "b"), "<i4", (2,))]))
        self.assertIsNone(L._npy_object(("<f8", (2,))))
        self.assertIsNone(L._npy_object([]))
        for d in ("<f8", "|u1", "<U5", "|S3", "<M8[ns]", "<m8[s]", "|b1", "<c16", "|V8"):
            self.assertFalse(L._npy_object(d), d)

    def test_near_misses_no_hit(self):
        self.plant("models/w.npz", zipped({"w.npy": npy(), "b.npy": npy("<i4", (2, 3), b"\0" * 24),
                                           "s.npy": npyd([("a", "<f8"), ("b", "<i4")])}))
        self.plant("models/plain.npy", npy())
        h2 = repr({"descr": "<f4", "fortran_order": False, "shape": (1,)}).encode() + b"\n"
        self.plant("models/v2.npy", b"\x93NUMPY\x02\x00" + struct.pack("<I", len(h2)) + h2 + b"\0" * 4)
        self.plant("models/real.safetensors", safetensors())
        hdr = b'{"w":{"dtype":"F32","shape":[2],"data_offsets":[0,8]}}'.ljust(640)   # u64 640: bytes 80 02 ...
        self.plant("models/b640.safetensors", struct.pack("<Q", len(hdr)) + hdr + b"\0" * 8)
        self.plant("library/jane_lib.abi3.so", b"\x7fELF" + b"\x80\x02" * 30)
        self.plant("models/notes.json", '{"a": [1, 2]}\n')
        self.plant("library/r3.py", "X = (1, 2)\nY = ']'\n")
        self.plant("models/t.txt", "(lp0\nI1\na.")   # protocol-0 shaped text without a pickle name: not told
        self.plant("models/data.gz", gzip.compress(b'{"a": 1}'))
        self.plant("models/site.pth", "import os\n")   # text: the compiled-Python rule's, not a pickle
        self.assertEqual(self.mine(self.scan("--no-own-package")[1]), [])
        self.assert_same_as_without()

    def test_never_allow_listed_and_on_without_own_package(self):
        self.plant("models/table.bin", PKL2)
        self.assert_never_allowed("models/table.bin")

    def test_reads_bytes_only_never_unpickles(self):
        self.plant("models/table.bin", PKL2)
        self.plant("models/o.npz", zipped({"o.npy": npy("|O", (2,), PKL2)}))
        with mock.patch.object(pickle, "load", side_effect=AssertionError("unpickled")), \
                mock.patch.object(pickle, "loads", side_effect=AssertionError("unpickled")):
            code, res = self.scan("--no-own-package")
        self.assertEqual(self.places(res), {"models/table.bin:1", "models/o.npz:1"})

    def test_untouched_library_same_as_without(self):
        self.assert_same_as_without()


if __name__ == "__main__":
    unittest.main()
