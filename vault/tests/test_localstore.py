"""LocalStore (JH_VAULT_STORE=local:<dir>, the single-machine demo): the Vault's whole protocol on files, with the real
openssl when it is installed (else a toy cipher through the same runner). Stdlib only, no network."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from vault import cli, core
from vault.store import (LOCAL_SSE, AwsError, LocalStore, Proc, Refused, Store, default_rand, default_store,
                         encrypted_at_rest, real_runner)

SCEN = ["P4a/nominal/reg", "P4a/v1:pose_far/reg"]
RULE = "# Demo adoption rule\n\nPre-registered before gen 0.\n"


def _openssl_ok() -> bool:
    try:
        return subprocess.run(["openssl", "version"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def toy_runner(argv, stdin=None, secret=None):
    """openssl stand-in (no openssl on the machine): keyed XOR with a tag, fails on the wrong key."""
    import hashlib
    assert argv[:2] == ["timeout", "60"] and argv[2] == "openssl", argv
    tag = hashlib.sha256(secret).digest()[:16]
    data = stdin or b""
    if "-d" in argv:
        if not data.startswith(b"TOY" + tag):
            return Proc(1, b"", b"bad decrypt")
        return Proc(0, bytes(b ^ 0x33 for b in data[19:]), b"")
    return Proc(0, b"TOY" + tag + bytes(b ^ 0x33 for b in data), b"")


RUNNER = real_runner if _openssl_ok() else toy_runner


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vault-local-"))
        self.root = self.tmp / "store"
        self.store = LocalStore(self.root, RUNNER)
        self.dig = self.tmp / "digests"
        self.scen = self.tmp / "scen.txt"
        self.scen.write_text("\n".join(SCEN) + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *argv, store=None, rand=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--digests", str(self.dig), *argv], store=store or self.store, rand=rand)
        return rc, out.getvalue(), err.getvalue()


class TestObjects(Base):
    def test_put_create_only_if_match_and_modes(self):
        self.assertIsNone(self.store.head("a/b.enc"))
        self.store.put("a/b.enc", b"one")
        h = self.store.head("a/b.enc")
        self.assertEqual(h["ContentLength"], 3)
        self.assertTrue(encrypted_at_rest(h))
        self.assertEqual(stat.S_IMODE(os.stat(self.root / "objects" / "a" / "b.enc").st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.root).st_mode), 0o700)
        with self.assertRaises(AwsError) as cm:
            self.store.put("a/b.enc", b"two")
        self.assertEqual(cm.exception.code, "PreconditionFailed")
        body, etag = self.store.get("a/b.enc")
        self.assertEqual((body, etag), (b"one", h["ETag"]))
        with self.assertRaises(AwsError) as cm:
            self.store.put("a/b.enc", b"two", if_match='"stale"')
        self.assertEqual(cm.exception.code, "PreconditionFailed")
        self.store.put("a/b.enc", b"two", if_match=etag)
        self.assertEqual(self.store.get("a/b.enc")[0], b"two")
        with self.assertRaises(AwsError) as cm:
            self.store.get("missing")
        self.assertEqual(cm.exception.code, "NoSuchKey")
        self.assertFalse(list((self.root / "objects" / "a").glob(".tmp-*")), "no temp file left behind")

    def test_a_loosened_mode_is_not_encrypted_at_rest(self):
        self.store.put("k", b"x")
        os.chmod(self.root / "objects" / "k", 0o644)
        self.assertFalse(encrypted_at_rest(self.store.head("k")))

    def test_secrets_once_and_path_escapes_refused(self):
        self.assertFalse(self.store.secret_exists("jane-hegemon/vault/lineage-d1"))
        self.store.create_secret("jane-hegemon/vault/lineage-d1", "abc", "desc")
        self.assertTrue(self.store.secret_exists("jane-hegemon/vault/lineage-d1"))
        self.assertEqual(self.store.get_secret("jane-hegemon/vault/lineage-d1"), "abc")
        with self.assertRaises(AwsError) as cm:
            self.store.create_secret("jane-hegemon/vault/lineage-d1", "zzz", "desc")
        self.assertEqual(cm.exception.code, "ResourceExistsException")
        self.assertEqual(self.store.get_secret("jane-hegemon/vault/lineage-d1"), "abc")
        with self.assertRaises(AwsError):
            self.store.get_secret("nope")
        for bad in ("../x", "a/../../x", "", "/"):
            with self.assertRaises(Refused):
                self.store.head(bad)

    def test_s3_heads_are_still_checked_as_sse_kms(self):
        self.assertTrue(encrypted_at_rest({"ServerSideEncryption": "aws:kms"}))
        self.assertFalse(encrypted_at_rest({"ServerSideEncryption": "AES256"}))
        self.assertFalse(encrypted_at_rest(None))
        self.assertEqual(LocalStore.uri("p/k"), "local://vault/p/k")

    def test_encrypt_round_trip_wrong_key_fails(self):
        c = self.store.encrypt("ab" * 32, b"plain")
        self.assertNotIn(b"plain", c)
        self.assertEqual(self.store.decrypt("ab" * 32, c), b"plain")
        with self.assertRaises(Exception):
            self.store.decrypt("cd" * 32, c)


class TestFactory(unittest.TestCase):
    def test_env_selects_the_store(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"JH_VAULT_STORE": f"local:{d}/s"}):
                s = default_store()
                self.assertIsInstance(s, LocalStore)
                self.assertTrue(Path(d, "s", "objects").is_dir())
            with mock.patch.dict(os.environ, {"JH_VAULT_STORE": ""}):
                self.assertIs(type(default_store()), Store)
            with mock.patch.dict(os.environ, {"JH_VAULT_STORE": "s3://x"}):
                with self.assertRaises(Refused):
                    default_store()

    def test_seeded_rand_repeats(self):
        with mock.patch.dict(os.environ, {"JH_VAULT_SEED": "7"}):
            a, b = default_rand(), default_rand()
            self.assertEqual(a(16), b(16))
        with mock.patch.dict(os.environ, {"JH_VAULT_SEED": ""}):
            self.assertIsNone(default_rand())
        with mock.patch.dict(os.environ, {"JH_VAULT_SEED": "x"}):
            with self.assertRaises(Refused):
                default_rand()


class TestProtocol(Base):
    def run_dir(self) -> Path:
        run = self.tmp / "runs" / "demo-1"
        run.mkdir(parents=True)
        (run / "state.json").write_text(json.dumps({"gen": 1}))
        (run / "ADOPTION-RULE.md").write_text(RULE)
        old = time.time() - 60
        os.utime(run / "ADOPTION-RULE.md", (old, old))
        return run

    def test_draw_register_release_once_verify(self):
        rc, out, err = self.cli("draw", "--lineage", "demo1", "--scenarios", str(self.scen), "--reps", "2")
        self.assertEqual(rc, 0, err)
        d = json.loads((self.dig / "lineage-demo1.json").read_text())
        self.assertEqual((len(d["tokens"]), d["n_cells"]), (2, 4))
        self.assertTrue(d["s3_uri"].startswith("local://vault/"))
        self.assertEqual(self.cli("verify", "--lineage", "demo1")[0], 0)
        self.assertNotEqual(self.cli("draw", "--lineage", "demo1", "--scenarios", str(self.scen), "--reps", "2")[0], 0)
        run = self.run_dir()
        rc, _, err = self.cli("register-rule", "--lineage", "demo1", "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 0, err)
        self.assertNotEqual(self.cli("release", "--lineage", "demo1", "--run", str(run))[0], 0, "no final started")
        time.sleep(0.002)
        st = json.loads((run / "state.json").read_text())
        st["finalStarted"] = core.iso(core.now())
        (run / "state.json").write_text(json.dumps(st))
        rc, out, err = self.cli("release", "--lineage", "demo1", "--run", str(run))
        self.assertEqual(rc, 0, err)
        cells = json.loads((run / "heldout" / "cells.json").read_text())
        self.assertEqual(sorted(cells), sorted(d["tokens"]))
        seeds = [s for c in cells.values() for s in c["seeds"]]
        self.assertTrue(all(970000 <= s <= 979999 for s in seeds) and len(set(seeds)) == 4)
        self.assertEqual(sorted(c["scenario"] for c in cells.values()), sorted(SCEN))
        self.assertTrue((self.root / "objects" / "jane-hegemon" / "vault" / "lineage-demo1" / "heldout.spend.json").is_file())
        rc, _, err = self.cli("release", "--lineage", "demo1", "--run", str(run))
        self.assertNotEqual(rc, 0)
        self.assertIn("already", err)
        # the digest carries no seed, salt or key
        blob = json.dumps(d)
        self.assertFalse(any(str(s) in blob for s in seeds))

    def test_seeded_draws_repeat_and_env_reaches_the_cli(self):
        with mock.patch.dict(os.environ, {"JH_VAULT_SEED": "11", "JH_VAULT_STORE": f"local:{self.tmp}/s1",
                                          "JH_VAULT_DIGESTS": str(self.tmp / "d1")}):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(["draw", "--lineage", "x", "--scenarios", str(self.scen), "--reps", "1"]), 0,
                                 err.getvalue())
        with mock.patch.dict(os.environ, {"JH_VAULT_SEED": "11", "JH_VAULT_STORE": f"local:{self.tmp}/s2",
                                          "JH_VAULT_DIGESTS": str(self.tmp / "d2")}):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["draw", "--lineage", "x", "--scenarios", str(self.scen), "--reps", "1"]), 0)
        a = json.loads((self.tmp / "d1" / "lineage-x.json").read_text())
        b = json.loads((self.tmp / "d2" / "lineage-x.json").read_text())
        self.assertEqual(a["tokens"], b["tokens"])

        def cells(root):   # the sealed mapping (drawn_at differs between the two draws; tokens and seeds do not)
            s = LocalStore(root, RUNNER)
            return json.loads(s.decrypt(s.get_secret(core.secret_id("x")), s.get(core.blob_key("x"))[0]))["cells"]
        self.assertEqual(cells(self.tmp / "s1"), cells(self.tmp / "s2"))


if __name__ == "__main__":
    unittest.main()
