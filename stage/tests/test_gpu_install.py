"""D53: with the exam key night.gpu_train (lineage 4+), install_library checks the library's size cap and every
checkpoint against its sha256 in models/checkpoints.json, before the rsync here and with sha256sum on the box after it.
Without the key (lineages 1-3) the box sees exactly the calls it always did. Fake ssh / rsync; no network."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from night import gpu as GT
from stage import box as B
from stage import exam as X

REPO = Path(__file__).resolve().parents[2]
L3 = json.loads((REPO / "pack" / "exams" / "lineage-3.json").read_text())
L4 = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
L4["night"].pop("gpu_train", None)   # lineage 4 pre-registers the key (D53); the tests add it where they need it
KEY = {"max_usd_per_night": 2.5, "max_min": 60, "max_library_mb": 1}


class GpuInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-gpui-"))
        self.calls = []
        self.box_ok = True

        def ssh(box, remote, timeout, stdin):
            self.calls.append(("ssh", remote, stdin))
            if remote.startswith("test -f "):
                return 1, "", ""
            if "sha256sum" in remote:
                return (0, "CKPT_OK\n", "") if self.box_ok else (1, "head.pt: FAILED\n", "")
            return 0, "ok\n", ""

        def rsync(argv, timeout):
            self.calls.append(("rsync", argv[-2], argv[-1]))
            return 0
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(rsync)
        self.box = B.Box(id="i-0gpu", ip="10.9.9.7", name="jh-gpu-1")
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "models").mkdir()
        (lib / "library" / "r2.py").write_text("# r2\n")
        (lib / "models" / "head_r2.pt").write_bytes(b"\x80\x02w")
        self.lib = lib

    def tearDown(self):
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def install(self, exam):
        with mock.patch.object(X, "exam_json", return_value=exam):
            return B.install_library(self.box, self.lib)

    def test_without_the_key_the_calls_are_as_before(self):
        for e in (L3, L4):
            self.calls.clear()
            prefix = self.install(e)
            kinds = [(c[0], c[1].split()[0] if c[0] == "ssh" else "") for c in self.calls]
            # before D53: test -f, mkdir (bash), rsync, complete (bash); nothing else, no sha256sum
            self.assertEqual([k for k, _ in kinds], ["ssh", "ssh", "rsync", "ssh"])
            self.assertTrue(self.calls[0][1].startswith("test -f ~/jh/libs/" + prefix))
            self.assertFalse(any("sha256sum" in str(c) for c in self.calls))

    def test_with_the_key_checkpoints_are_verified_here_and_on_the_box(self):
        GT.ref_checkpoints(self.lib, None)
        e = {**L4, "night": {**L4["night"], "gpu_train": KEY}}
        self.install(e)
        sums = [c for c in self.calls if c[0] == "ssh" and "sha256sum" in c[1]]
        self.assertEqual(len(sums), 1)
        self.assertIn("models/head_r2.pt", sums[0][2])
        i_rsync = next(i for i, c in enumerate(self.calls) if c[0] == "rsync")
        i_sum = self.calls.index(sums[0])
        done = lambda c: c[0] == "ssh" and c[1] == "bash -s" and "> .jh-complete" in (c[2] or "")  # noqa: E731
        i_done = next(i for i, c in enumerate(self.calls) if done(c))
        self.assertLess(i_rsync, i_sum)
        self.assertLess(i_sum, i_done)
        # the box's copy does not match: never marked complete
        self.calls.clear()
        self.box_ok = False
        with self.assertRaises(RuntimeError):
            self.install(e)
        self.assertFalse(any(done(c) for c in self.calls))

    def test_with_the_key_a_bad_library_is_never_sent(self):
        e = {**L4, "night": {**L4["night"], "gpu_train": KEY}}
        with self.assertRaises(RuntimeError):     # a checkpoint without models/checkpoints.json
            self.install(e)
        GT.ref_checkpoints(self.lib, None)
        (self.lib / "models" / "head_r2.pt").write_bytes(b"other")
        self.calls.clear()
        with self.assertRaises(RuntimeError):     # tampered after the night shipped it
            self.install(e)
        (self.lib / "models" / "head_r2.pt").write_bytes(b"\x80\x02w")
        (self.lib / "models" / "big.bin").write_bytes(b"\0" * 1_500_000)
        GT.ref_checkpoints(self.lib, None)
        with self.assertRaises(RuntimeError):     # over the 1 MB cap of this key
            self.install(e)
        self.assertFalse(any(c[0] == "rsync" for c in self.calls))


if __name__ == "__main__":
    unittest.main()
