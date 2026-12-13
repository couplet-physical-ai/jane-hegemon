"""Vault unit tests: fake AWS + openssl through the injectable runner; stdlib only, no network."""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import shutil
import stat
import tempfile
import time
import unittest
from pathlib import Path

from vault import cli, core
from vault.store import BUCKET, LEDGER_KEY, LEDGER_SECRET, Refused, Store
from vault.tests.fakes import FakeWorld

SCEN = ["P4a/nominal/reg", "P4a/v2:stall_long/hard", "P4a/v1:pose_far/reg", "P4a/v2:pose_far/hard"]
RULE = "# Lineage t adoption rule\n\nPre-registered. Adopt only if the lower bound > 0.\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vault-test-"))
        self.world = FakeWorld()
        self.store = Store(self.world)
        self.dig = self.tmp / "digests"
        self.scen_file = self.tmp / "scenarios.txt"
        self.scen_file.write_text("# held-out specs\n" + "\n".join(SCEN) + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--digests", str(self.dig), *argv], store=self.store)
        return rc, out.getvalue(), err.getvalue()

    def draw(self, lineage="t1", reps=3):
        rc, out, err = self.cli("draw", "--lineage", lineage, "--scenarios", str(self.scen_file), "--reps", str(reps))
        self.assertEqual(rc, 0, err)
        return out

    def sealed(self, lineage="t1") -> dict:
        body = self.world.objects[core.blob_key(lineage)][0]
        return json.loads(self.store.decrypt(self.world.secrets[core.secret_id(lineage)], body))

    def seeds(self, lineage="t1") -> list[int]:
        return [s for c in self.sealed(lineage)["cells"].values() for s in c["seeds"]]

    def digest(self, lineage="t1") -> dict:
        return json.loads((self.dig / f"lineage-{lineage}.json").read_text())

    def run_dir(self, final_started=True, name="run"):
        run = self.tmp / name
        run.mkdir()
        (run / "state.json").write_text(json.dumps({"gen": 3}))
        (run / "ADOPTION-RULE.md").write_text(RULE)
        return run

    def start_final(self, run):
        time.sleep(0.002)
        st = json.loads((run / "state.json").read_text())
        st["finalStarted"] = core.iso(core.now())
        (run / "state.json").write_text(json.dumps(st))

    def ready(self, lineage="t1"):
        """Drawn + rule registered + final started: release must succeed."""
        self.draw(lineage)
        run = self.run_dir()
        old = time.time() - 60
        os.utime(run / "ADOPTION-RULE.md", (old, old))
        rc, _, err = self.cli("register-rule", "--lineage", lineage, "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 0, err)
        self.start_final(run)
        return run

    def assert_no_seeds(self, text: str, seeds):
        for s in seeds:
            self.assertNotIn(str(s), text)


class TestPlan(Base):
    def test_tokens_deterministic_seeds_secret(self):
        salt = bytes(range(16))
        r1, r2 = iter([salt] + [os.urandom(4) for _ in range(100)]), iter([salt] + [os.urandom(4) for _ in range(100)])
        p1 = core.plan("7", SCEN, 3, set(), lambda n: next(r1), "t")
        p2 = core.plan("7", SCEN, 3, set(), lambda n: next(r2), "t")
        self.assertEqual(sorted(p1["cells"]), sorted(p2["cells"]))           # same salt -> same tokens
        self.assertNotEqual([c["seeds"] for c in p1["cells"].values()],      # seeds come from urandom only
                            [c["seeds"] for c in p2["cells"].values()])
        for tok in p1["cells"]:
            self.assertRegex(tok, r"^H7-[0-9a-f]{8}$")
        self.assertEqual(core.make_token("7", salt.hex(), SCEN[0]), [t for t, c in p1["cells"].items()
                                                                     if c["scenario"] == SCEN[0]][0])
        # Without the salt the token is not the plain hash of the scenario.
        self.assertNotEqual(core.make_token("7", "", SCEN[0]), core.make_token("7", salt.hex(), SCEN[0]))
        other = core.plan("7", SCEN, 3, set(), os.urandom, "t")             # fresh salt -> fresh tokens
        self.assertFalse(set(other["cells"]) & set(p1["cells"]))

    def test_seed_range_distinct_and_unbiased_sampling(self):
        p = core.plan("x", SCEN, 5, set(), os.urandom, "t")
        seeds = [s for c in p["cells"].values() for s in c["seeds"]]
        self.assertEqual(len(seeds), len(set(seeds)))
        self.assertTrue(all(970000 <= s <= 979999 for s in seeds))
        core.check_seeds(seeds)
        # values above the rejection limit are skipped, not folded
        vals = iter([(0xFFFFFFFF).to_bytes(4, "big"), (12345).to_bytes(4, "big")])
        self.assertEqual(core.draw_seed(lambda n: next(vals), set()), 970000 + 12345 % 10000)

    def test_used_seeds_avoided_and_exhaustion(self):
        used = set(range(970000, 979990))
        p = core.plan("x", SCEN[:2], 3, used, os.urandom, "t")
        seeds = [s for c in p["cells"].values() for s in c["seeds"]]
        self.assertTrue(all(s >= 979990 for s in seeds))
        with self.assertRaises(Refused):
            core.plan("x", SCEN, 3, used, os.urandom, "t")

    def test_scenario_validation(self):
        for bad in ["P1/nominal/reg", "P4a/v2:physics/reg", "P4a/v2:compound/hard", "P4a/v2:restart_arm/reg",
                    "P4a/nominal/soft", "P4a/v3:x/reg", "P4a/nominal"]:
            with self.assertRaises(Refused, msg=bad):
                core.check_scenario(bad)
        dup = self.tmp / "dup.txt"
        dup.write_text("P4a/nominal/reg\nP4a/nominal/reg\n")
        with self.assertRaises(Refused):
            core.read_scenarios(dup)
        js = self.tmp / "s.json"
        js.write_text(json.dumps(SCEN))
        self.assertEqual(core.read_scenarios(js), SCEN)


class TestDraw(Base):
    def test_draw_seals_and_digest_carries_no_secrets(self):
        out = self.draw()
        seeds = self.seeds()
        sealed = self.sealed()
        d = self.digest()
        self.assertEqual(set(d), {"lineage", "tokens", "reps", "n_cells", "scenario_count", "plaintext_sha256",
                                  "ciphertext_sha256", "s3_uri", "secret_id", "drawn_at", "cipher",
                                  "rule_registrations", "releases"})
        self.assertEqual(d["tokens"], sorted(sealed["cells"]))
        self.assertEqual((d["reps"], d["scenario_count"], d["n_cells"]), (3, 4, 12))
        self.assertEqual(d["s3_uri"], f"s3://{BUCKET}/jane-hegemon/vault/lineage-t1/heldout.enc")
        self.assertEqual(d["secret_id"], "jane-hegemon/vault/lineage-t1")
        self.assertEqual(self.world.objects[core.blob_key("t1")][2], "aws:kms")
        self.assertEqual(json.loads((self.dig / "lineage-t1.tokens.json").read_text()),
                         {"lineage": "t1", "reps": 3, "tokens": d["tokens"]})      # pack.ts reads .tokens
        self.assertEqual(core.sha256(core.canonical(sealed)), d["plaintext_sha256"])
        self.assertIn("salt", sealed)            # the plaintext hash is salted
        # nothing in the repo files, stdout or argv names a seed, the salt, a key or a condition
        repo_text = "".join(p.read_text() for p in self.dig.iterdir()) + out + self.world.argv_text()
        self.assert_no_seeds(repo_text, seeds)
        self.assertNotIn(sealed["salt"], repo_text)
        for key in self.world.secrets.values():
            self.assertNotIn(key, repo_text)
        for s in SCEN:
            self.assertNotIn(s.split("/")[1], "".join(p.read_text() for p in self.dig.glob("*.json")))
        # keys travel only through pipe fds: never argv (checked above) and never stdin
        for key in self.world.secrets.values():
            for stdin in self.world.stdins:
                self.assertNotIn(key.encode(), stdin)
        self.assertEqual(sum(1 for c in self.world.calls if "create-secret" in c), 2)   # ledger + lineage

    def test_seeds_never_reused_across_lineages_ledger_sealed(self):
        self.draw("a")
        self.draw("b")
        a, b = set(self.seeds("a")), set(self.seeds("b"))
        self.assertFalse(a & b)
        body = self.world.objects[LEDGER_KEY][0]
        self.assert_no_seeds(body.decode("latin-1"), a | b)          # ledger is ciphertext at rest
        ledger = json.loads(self.store.decrypt(self.world.secrets[LEDGER_SECRET], body))
        self.assertEqual(set(ledger["used"]["a"]), a)
        self.assertEqual(set(ledger["used"]["b"]), b)

    def test_ledger_forces_distinct_seeds_even_with_a_repeating_source(self):
        cyc = itertools.cycle([bytes(16), *(i.to_bytes(4, "big") for i in range(30))])
        rand = lambda n: (next(cyc) * 8)[:n]  # noqa: E731
        for lin in ("a", "b"):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(["--digests", str(self.dig), "draw", "--lineage", lin, "--scenarios",
                               str(self.scen_file), "--reps", "2"], store=self.store, rand=rand)
            self.assertEqual(rc, 0, err.getvalue())
        self.assertFalse(set(self.seeds("a")) & set(self.seeds("b")))

    def test_draw_once(self):
        self.draw("t1")
        rc, _, err = self.cli("draw", "--lineage", "t1", "--scenarios", str(self.scen_file))
        self.assertEqual(rc, 2)
        self.assertIn("drawn once", err)
        # even with the digest gone, the secret / blob / ledger refuse a second draw
        for p in self.dig.glob("lineage-t1*.json"):
            p.unlink()
        rc, _, err = self.cli("draw", "--lineage", "t1", "--scenarios", str(self.scen_file))
        self.assertEqual(rc, 2, err)

    def test_concurrent_ledger_write_refused(self):
        self.draw("a")
        self.world.fail_put = "PreconditionFailed"
        rc, _, err = self.cli("draw", "--lineage", "b", "--scenarios", str(self.scen_file))
        self.assertEqual(rc, 2)
        self.assertIn("concurrent", err)
        self.assertNotIn(core.secret_id("b"), self.world.secrets)

    def test_sso_expired_stops(self):
        self.world.sso_expired = True
        rc, _, err = self.cli("draw", "--lineage", "t1", "--scenarios", str(self.scen_file))
        self.assertEqual(rc, 3)
        self.assertIn("SSO", err)
        self.assertFalse((self.dig / "lineage-t1.json").exists())

    def test_bad_lineage_refused(self):
        rc, _, _ = self.cli("draw", "--lineage", "../x", "--scenarios", str(self.scen_file))
        self.assertEqual(rc, 2)


class TestRegisterRule(Base):
    def test_records_sha_mtime_ts(self):
        self.draw()
        run = self.run_dir()
        rc, out, err = self.cli("register-rule", "--lineage", "t1", "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 0, err)
        reg = self.digest()["rule_registrations"][-1]
        self.assertEqual(reg["sha256"], core.sha256(RULE.encode()))
        self.assertEqual(reg["mtime_ns"], (run / "ADOPTION-RULE.md").stat().st_mtime_ns)
        self.assertLessEqual(reg["mtime_ns"], reg["ts_ns"])
        self.assertEqual(reg["run"], str(run.resolve()))

    def test_refuses_after_final(self):
        self.draw()
        run = self.run_dir()
        (run / "final.json").write_text("{}")
        rc, _, err = self.cli("register-rule", "--lineage", "t1", "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 2)
        self.assertIn("final.json", err)
        self.assertEqual(self.digest()["rule_registrations"], [])

    def test_refuses_after_final_started_and_template(self):
        self.draw()
        run = self.run_dir()
        self.start_final(run)
        rc, _, err = self.cli("register-rule", "--lineage", "t1", "--rule", str(run / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 2)
        self.assertIn("final already started", err)
        run2 = self.run_dir(name="run2")
        (run2 / "ADOPTION-RULE.md").write_text("# Lineage `<N>` adoption rule (TEMPLATE)\n")
        rc, _, err = self.cli("register-rule", "--lineage", "t1", "--rule", str(run2 / "ADOPTION-RULE.md"))
        self.assertEqual(rc, 2)
        self.assertIn("template", err)


class TestRelease(Base):
    def test_release_once_writes_cells_with_modes(self):
        run = self.ready()
        seeds = self.seeds()
        rc, out, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 0, err)
        self.assert_no_seeds(out + err, seeds)
        self.assertIn("4 tokens, 12 cells", out)
        held = run / "heldout"
        self.assertEqual(stat.S_IMODE(held.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((held / "cells.json").stat().st_mode), 0o600)
        cells = json.loads((held / "cells.json").read_text())
        sealed = self.sealed()["cells"]
        self.assertEqual(cells, {t: {"scenario": c["scenario"], "seeds": c["seeds"]} for t, c in sealed.items()})
        self.assertEqual(sorted(c["scenario"] for c in cells.values()), sorted(SCEN))
        self.assertTrue((run / "vault-release.json").exists())
        self.assertEqual(len(self.digest()["releases"]), 1)
        log = [json.loads(ln) for ln in (self.dig / "lineage-t1.log.jsonl").read_text().splitlines()]
        self.assertEqual([e["cmd"] for e in log], ["draw", "register-rule", "release"])
        self.assert_no_seeds((self.dig / "lineage-t1.log.jsonl").read_text() + (run / "vault-release.json").read_text()
                             + json.dumps(self.digest()), seeds)

    def _refused(self, run, needle):
        rc, out, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 2, out + err)
        self.assertIn(needle, err)
        self.assertFalse((run / "heldout" / "cells.json").exists())
        log = (self.dig / "lineage-t1.log.jsonl").read_text().splitlines()
        self.assertFalse(json.loads(log[-1])["ok"])

    def test_refuses_without_final_started(self):
        self.draw()
        run = self.run_dir()
        old = time.time() - 60
        os.utime(run / "ADOPTION-RULE.md", (old, old))
        self.cli("register-rule", "--lineage", "t1", "--rule", str(run / "ADOPTION-RULE.md"))
        self._refused(run, "finalStarted")
        self.assertEqual(self.digest()["releases"], [])

    def test_refuses_changed_rule(self):
        run = self.ready()
        p = run / "ADOPTION-RULE.md"
        st = p.stat()
        p.write_text(RULE + "\nAlso adopt if it was close.\n")
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))             # same mtime, other bytes
        self._refused(run, "changed since it was registered")

    def test_refuses_rule_mtime_after_registration(self):
        run = self.ready()
        p = run / "ADOPTION-RULE.md"
        future = time.time() + 5
        os.utime(p, (future, future))                                 # same bytes, touched later
        self._refused(run, "modified after it was registered")

    def test_refuses_second_release(self):
        run = self.ready()
        rc, _, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 0, err)
        rc, _, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 2)
        self.assertIn("already released", err)
        # a second run dir with the marker gone is still refused by the digest's release log
        (run / "vault-release.json").unlink()
        rc, _, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 2)
        self.assertIn("already released", err)

    def test_refuses_marker_only(self):
        run = self.ready()
        (run / "vault-release.json").write_text("{}")
        self._refused(run, "already released")

    def test_refuses_when_final_json_exists(self):
        run = self.ready()
        (run / "final.json").write_text("{}")
        self._refused(run, "final.json")

    def test_refuses_without_registration_or_rule(self):
        self.draw()
        run = self.run_dir()
        self.start_final(run)
        self._refused(run, "no ADOPTION-RULE.md registered")

    def test_refuses_other_run_dir(self):
        run = self.ready()
        other = self.run_dir(name="other")
        shutil.copy2(run / "ADOPTION-RULE.md", other / "ADOPTION-RULE.md")
        shutil.copy2(run / "state.json", other / "state.json")
        self._refused(other, "belongs to run")

    def test_tampered_blob_records_nothing(self):
        run = self.ready()
        body, etag, sse = self.world.objects[core.blob_key("t1")]
        self.world.objects[core.blob_key("t1")] = (body + b"x", etag, sse)
        rc, _, err = self.cli("release", "--lineage", "t1", "--run", str(run))
        self.assertEqual(rc, 4, err)
        self.assertEqual(self.digest()["releases"], [])
        self.assertFalse((run / "vault-release.json").exists())


class TestEntryPoint(unittest.TestCase):
    def test_main_module_is_importable(self):
        # stage/round.py does `from vault.__main__ import main`; importing must not run the CLI.
        import importlib
        mod = importlib.import_module("vault.__main__")
        self.assertIs(mod.main, cli.main)


class TestVerify(Base):
    def test_verify_ok_missing_tampered(self):
        self.draw()
        rc, out, err = self.cli("verify", "--lineage", "t1")
        self.assertEqual(rc, 0, err)
        self.assertIn("4 tokens, 12 cells", out)
        self.assertFalse(any("get-secret-value" in c for c in self.world.calls[-4:]))   # no decryption
        self.assertFalse(any(c[2] == "openssl" for c in self.world.calls[-4:]))
        body, etag, sse = self.world.objects[core.blob_key("t1")]
        self.world.objects[core.blob_key("t1")] = (body[:-1], etag, sse)
        rc, _, err = self.cli("verify", "--lineage", "t1")
        self.assertEqual(rc, 4)
        del self.world.objects[core.blob_key("t1")]
        rc, _, err = self.cli("verify", "--lineage", "t1")
        self.assertEqual(rc, 4)
        self.assertIn("missing", err)

    def test_verify_unknown_lineage(self):
        rc, _, err = self.cli("verify", "--lineage", "nope")
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()


class TestOverlap(Base):
    """D40: freeze compares sealed seeds with the used set inside the Vault (counts only), and the draw avoids them."""

    def write(self, name, seeds):
        p = self.tmp / name
        p.write_text(json.dumps(sorted(seeds)))
        return p

    def test_check_overlap_counts_only(self):
        self.draw("t3")
        sealed = self.seeds("t3")
        clean = self.write("clean.json", [960004, 961004, 940100])
        rc, out, err = self.cli("check-overlap", "--lineage", "t3", "--against", str(clean))
        self.assertEqual(rc, 0, err)
        self.assertIn(f"0 of {len(sealed)} sealed seeds", out)
        self.assertIn("PASS", out)
        bad = self.write("bad.json", [960004, sealed[0], sealed[1]])
        rc, out, err = self.cli("check-overlap", "--lineage", "t3", "--against", str(bad))
        self.assertEqual(rc, 2)
        self.assertIn(f"overlap: 2 of {len(sealed)} sealed seeds", err)
        self.assertIn("FAIL", err)
        self.assert_no_seeds(out + err + (self.dig / "lineage-t3.log.jsonl").read_text(), sealed)
        # used.json format (an object with `union`) is accepted
        used = self.tmp / "used.json"
        used.write_text(json.dumps({"union": [960004], "sources": {}}))
        self.assertEqual(self.cli("check-overlap", "--lineage", "t3", "--against", str(used))[0], 0)

    def test_check_overlap_ledger_scope_and_undrawn(self):
        self.draw("a")
        a = self.seeds("a")
        f = self.write("new.json", [960004, 961004])
        rc, _, err = self.cli("check-overlap", "--lineage", "b", "--against", str(f))
        self.assertEqual(rc, 2)
        self.assertIn("has not drawn", err)
        rc, out, err = self.cli("check-overlap", "--lineage", "b", "--scope", "ledger", "--against", str(f))
        self.assertEqual(rc, 0, err)
        self.assertIn(f"0 of {len(a)} sealed seeds", out)
        g = self.write("hit.json", [a[2]])
        rc, _, err = self.cli("check-overlap", "--lineage", "b", "--scope", "ledger", "--against", str(g))
        self.assertEqual(rc, 2)
        self.assertNotIn(str(a[2]), err)

    def test_draw_avoids_used_seeds(self):
        # a source that would draw 970000 + i for i = 0.. avoids the used ones
        cyc = itertools.cycle([bytes(16), *(i.to_bytes(4, "big") for i in range(60))])
        rand = lambda n: (next(cyc) * 8)[:n]  # noqa: E731
        avoid = self.write("avoid.json", [970000 + i for i in range(0, 60, 2)] + [960004])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--digests", str(self.dig), "draw", "--lineage", "t9", "--scenarios", str(self.scen_file),
                           "--reps", "2", "--avoid", str(avoid)], store=self.store, rand=rand)
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("30 used held-out-block seeds avoided", out.getvalue())
        self.assertFalse(set(self.seeds("t9")) & set(json.loads(avoid.read_text())))
        log = (self.dig / "lineage-t9.log.jsonl").read_text()
        self.assertIn('"avoided": 30', log)
        self.assert_no_seeds(log, self.seeds("t9"))

    def test_bad_seed_list_refused(self):
        self.draw("t3")
        p = self.tmp / "bad.json"
        p.write_text('{"x": 1}')
        self.assertEqual(self.cli("check-overlap", "--lineage", "t3", "--against", str(p))[0], 2)
