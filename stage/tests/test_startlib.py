"""D78: a candidate's start library (stage/startlib.py) and its wiring into the round driver (stage/round.py).

Without the exam key, or without the candidate's start-library.json, the round is exactly the old one (library_in = the
seed library, the same day cache key, nothing written). With both, the day, the nights (library_in and their rehearsal
baseline), the speculative dev pair and every dev arm start from the chosen package, whose files must match the exam's
pin; a choice that does not resolve fails the round before any lane starts, recorded, never falling back to the seed."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import round as R
from stage import startlib as SL

REPO = Path(__file__).resolve().parents[2]
JL = "5079e1d8cdda80a056474e719cb9345d70acd2c4"
RUST = {"lang": "rust", "toolchain": "1.99.0"}


def exam_file(n: int) -> dict:
    return json.loads((REPO / "pack" / "exams" / f"lineage-{n}.json").read_text())


def make_pkg(libs: Path, jane_lib: str = JL, library: str = "hybrid-rs", body: str = "# hybrid loader\n") -> Path:
    d = Path(libs) / f"jl-seed-{jane_lib[:8]}-{library}"
    (d / "library").mkdir(parents=True, exist_ok=True)
    (d / "models").mkdir(parents=True, exist_ok=True)
    (d / "library" / "__init__.py").write_text("")
    (d / "library" / "r1.py").write_text(body)
    (d / "models" / "hand_r1.json").write_text("{}")
    return d


def key(sha: str = "", jane_lib: str = JL) -> dict:
    return {"choices": {"hybrid-rs": {"jane_lib": jane_lib, "library": "hybrid-rs", "library_sha": sha}},
            "required": {"choice": "hybrid-rs", "gen": 1}}


class Key(unittest.TestCase):
    def test_lineage_4_carries_the_d78_key(self):
        k = SL.key_of(exam_file(4))
        self.assertEqual(set(k), {"choices", "required"})
        self.assertEqual(k["required"], {"choice": "hybrid-rs", "gen": 1})
        rec = k["choices"]["hybrid-rs"]
        self.assertEqual(rec["library"], "hybrid-rs")
        self.assertTrue(rec["library_sha"] == "" or SL.HEX16.match(rec["library_sha"]))

    def test_lineage_5_carries_the_d82_key(self):
        """D82: lineage 5 lists hybrid-rs as lineage 4 pinned it and hybrid-rs-2 (the same library name, another jane-lib
        commit: another package), and requires hybrid-rs-2 in generation 1."""
        k = SL.key_of(exam_file(5))
        self.assertEqual(set(k), {"choices", "required"})
        self.assertEqual(list(k["choices"]), ["hybrid-rs", "hybrid-rs-2"])
        self.assertEqual(k["choices"]["hybrid-rs"], SL.key_of(exam_file(4))["choices"]["hybrid-rs"])
        self.assertEqual(k["required"], {"choice": "hybrid-rs-2", "gen": 1})
        rec = k["choices"]["hybrid-rs-2"]
        self.assertEqual(rec, {"jane_lib": "083a1035264f06fa9f5040da2a3f04e11d58181d", "library": "hybrid-rs",
                               "library_sha": "f881c6c47fa3d3c6"})
        dirs = {c: SL.package_dir(r, Path("/libs")).name for c, r in k["choices"].items()}
        self.assertEqual(dirs, {"hybrid-rs": "jl-seed-f21cf688-hybrid-rs", "hybrid-rs-2": "jl-seed-083a1035-hybrid-rs"})
        self.assertTrue(SL.rust_night(exam_file(5)))

    def test_two_choices_of_one_library_resolve_to_their_own_packages(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-sl2-"))
        try:
            a = make_pkg(tmp, JL, body="# hybrid, first\n")
            b = make_pkg(tmp, "083a1035264f06fa9f5040da2a3f04e11d58181d", body="# hybrid, fixed\n")
            sa, sb = SL.files_sha_full(a)[:16], SL.files_sha_full(b)[:16]
            e = {"night": {"library": RUST}, "start_library": {
                "choices": {"hybrid-rs": {"jane_lib": JL, "library": "hybrid-rs", "library_sha": sa},
                            "hybrid-rs-2": {"jane_lib": "083a1035264f06fa9f5040da2a3f04e11d58181d",
                                            "library": "hybrid-rs", "library_sha": sb}},
                "required": {"choice": "hybrid-rs-2", "gen": 1}}}
            self.assertEqual(SL.resolve_choice(e, "hybrid-rs", tmp), a)
            self.assertEqual(SL.resolve_choice(e, "hybrid-rs-2", tmp), b)
            cand = tmp / "cand"
            cand.mkdir()
            (cand / SL.FILE).write_text('{"start": "hybrid-rs-2"}\n')
            self.assertEqual(SL.start_library(e, cand, tmp), ("hybrid-rs-2", b))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipUnless((Path("/data/jane-hegemon/libs") / "jl-seed-083a1035-hybrid-rs").is_dir(),
                         "the built packages are on the devbox")
    def test_lineage_5_choices_resolve_on_the_devbox(self):
        libs = Path("/data/jane-hegemon/libs")
        for c in ("hybrid-rs", "hybrid-rs-2"):
            self.assertTrue(SL.resolve_choice(exam_file(5), c, libs).is_dir(), c)

    def test_lineages_2_3_have_none(self):
        for n in (2, 3):
            self.assertIsNone(SL.key_of(exam_file(n)), f"lineage {n}")

    def test_schema(self):
        SL.check_key(key())                                     # not yet built
        SL.check_key(key("0123456789abcdef"))                   # pinned
        SL.check_key({"choices": key()["choices"]})             # no required candidate
        bad = [
            {},
            {"choices": {}},
            {**key(), "extra": 1},
            key("0123456789abcde"),                             # 15 hex
            key("0123456789ABCDEF"),                            # upper case
            key("0123456789abcdef", jane_lib="pending"),        # a pin without its commit
            key(jane_lib="xyz"),
            {"choices": {"seed": key()["choices"]["hybrid-rs"]}},
            {"choices": {"hybrid-rs": {**key()["choices"]["hybrid-rs"], "box": "x"}}},
            {**key(), "required": {"choice": "other", "gen": 1}},
            {**key(), "required": {"choice": "hybrid-rs", "gen": 0}},
            {**key(), "required": {"choice": "hybrid-rs", "gen": True}},
        ]
        for k in bad:
            with self.assertRaises(SL.StartLibraryError, msg=json.dumps(k)):
                SL.check_key(k)

    def test_file(self):
        self.assertEqual(SL.parse_file('{"start": "hybrid-rs"}'), "hybrid-rs")
        for t in ("{", '{"start": 1}', '{"start": "a", "x": 1}', '["hybrid-rs"]'):
            with self.assertRaises(SL.StartLibraryError):
                SL.parse_file(t)


class Resolve(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-startlib-"))
        self.libs = self.tmp / "libs"
        self.pkg = make_pkg(self.libs)
        self.sha = SL.files_sha_full(self.pkg)[:16]
        self.exam = {"night": {"library": RUST}, "start_library": key(self.sha)}
        self.cand = self.tmp / "cand"
        self.cand.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_package_resolves_by_its_pin(self):
        self.assertEqual(SL.resolve_choice(self.exam, "hybrid-rs", self.libs), self.pkg)
        # the same bytes as stage/round.py files_sha (the sha every library event carries)
        self.assertEqual(SL.files_sha_full(self.pkg)[:8], R.files_sha(self.pkg))

    def test_no_file_is_the_seed(self):
        self.assertIsNone(SL.start_library(self.exam, self.cand, self.libs))
        self.assertIsNone(SL.start_library({}, self.cand, self.libs))
        self.assertIsNone(SL.start_library({}, None, self.libs))

    def test_file_selects_the_package(self):
        (self.cand / SL.FILE).write_text('{"start": "hybrid-rs"}\n')
        self.assertEqual(SL.start_library(self.exam, self.cand, self.libs), ("hybrid-rs", self.pkg))

    def test_fail_closed(self):
        (self.cand / SL.FILE).write_text('{"start": "hybrid-rs"}\n')
        cases = {
            "no exam key": {"night": {"library": RUST}},
            "not a choice": {**self.exam, "start_library": {"choices": {"other-rs": key(self.sha)["choices"]["hybrid-rs"]}}},
            "not yet built": {**self.exam, "start_library": key("")},
            "no Rust night": {"start_library": key(self.sha)},
            "pin mismatch": {**self.exam, "start_library": key("0" * 16)},
        }
        for why, e in cases.items():
            with self.assertRaises(SL.StartLibraryError, msg=why):
                SL.start_library(e, self.cand, self.libs)
        (self.pkg / "library" / "r1.py").write_text("# changed after the pin\n")
        with self.assertRaisesRegex(SL.StartLibraryError, "changed since the pin"):
            SL.start_library(self.exam, self.cand, self.libs)
        shutil.rmtree(self.pkg)
        with self.assertRaisesRegex(SL.StartLibraryError, "missing"):
            SL.start_library(self.exam, self.cand, self.libs)

    def test_cli(self):
        from contextlib import redirect_stderr, redirect_stdout
        import io
        ef = self.tmp / "exam.json"
        ef.write_text(json.dumps(self.exam))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(SL.main(["resolve", "--choice", "hybrid-rs", "--exam", str(ef), "--libs", str(self.libs)]), 0)
        self.assertEqual(out.getvalue().strip(), str(self.pkg))
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(SL.main(["resolve", "--choice", "nope", "--exam", str(ef), "--libs", str(self.libs)]), 2)
        self.assertIn("not one of the exam's choices", err.getvalue())


def small_exam(extra: dict) -> dict:
    return {**R.EXAM, "nights": 2, "reps": 1, "conditions": ["nominal", "v1:nudge_ball"], "profiles": ["reg"],
            "guard_profiles": ["reg"], "seeds": {"train_base": 940100, "train_reps": 1, "dev_base": 960000,
                                                 "guard_base": 961000},
            "seed_scheme": {"kind": "per-cell", "stride": 20}, **extra}


class RoundWiring(unittest.TestCase):
    """do_round --fake: the library every phase of the round starts from."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-startlib-round-"))
        self.libs = self.tmp / "libs"
        self.pkg = make_pkg(self.libs)
        self.sha = SL.files_sha_full(self.pkg)[:16]
        self.env = mock.patch.dict(os.environ, {"JH_FAKE_NIGHT_SHIP": ""})   # nights keep library_in: D64 + D28 paths
        self.env.start()
        for f in ("JH_DEV_PER_NIGHT", "JH_GUARD_WITH_DEV", "JH_NIGHT_SLOTS", "JH_DEV_SPECULATE", "JH_TIMING_EVENTS"):
            os.environ.pop(f, None)
        self.patches = [mock.patch.object(R, "LIBS", self.libs)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cand(self, name: str, start: str | None) -> Path:
        c = self.tmp / name
        (c / "skills" / "crystallizer").mkdir(parents=True, exist_ok=True)
        (c / "skills" / "crystallizer" / "recipe.json").write_text("{}")
        (c / "settings.json").write_text('{"escalation": {}}\n')
        if start is not None:
            (c / SL.FILE).write_text(json.dumps({"start": start}) + "\n")
        return c

    def run_round(self, exam: dict, run: Path, cid: str, cand: Path) -> dict:
        with mock.patch.object(R, "EXAM", exam):
            return R.do_round(run, cid, cand, True)

    @staticmethod
    def events(run: Path) -> list[dict]:
        p = run / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_no_key_no_file_is_the_old_round(self):
        for extra in ({}, {"night": {"library": RUST}, "start_library": key(self.sha)}):
            run = self.tmp / f"run-{len(extra)}"
            st = self.run_round(small_exam(extra), run, "g1-a", self.cand(f"a{len(extra)}", None))
            self.assertEqual(st["library_in"], str(self.libs / "fake-base"))
            self.assertNotIn("start_library", st)
            evs = self.events(run)
            self.assertFalse(any(e.get("event") in ("start-library", "round-failed") for e in evs))
            dreams = [e["library_sha"] for e in evs if e.get("event") == "dream-started"]
            self.assertEqual(dreams, [R.files_sha(self.libs / "fake-base")] * 2)

    def test_chosen_package_is_the_round_start(self):
        exam = small_exam({"night": {"library": RUST}, "start_library": key(self.sha)})
        run = self.tmp / "run"
        cand = self.cand("hyb", "hybrid-rs")
        seed_cand = self.cand("plain", None)
        st = self.run_round(exam, run, "g1-hyb", cand)
        self.assertEqual(st["library_in"], str(self.pkg))
        self.assertEqual(st["start_library"], {"choice": "hybrid-rs", "library": str(self.pkg), "library_sha": self.sha})
        ev = [e for e in self.events(run) if e.get("event") == "start-library"]
        self.assertEqual([(e["candidate"], e["choice"]) for e in ev], [("g1-hyb", "hybrid-rs")])
        dreams = [e["library_sha"] for e in self.events(run) if e.get("event") == "dream-started"]
        self.assertEqual(dreams, [R.files_sha(self.pkg)] * 2)
        # the nights start from it (fake nights that keep library_in leave its files)
        for lib in st["library_outs"]:
            self.assertEqual(R.files_sha(Path(lib)), R.files_sha(self.pkg))
        # the day cache: never the seed library's (the same day-time harness otherwise)
        shutil.copy2(cand / "settings.json", seed_cand / "settings.json")
        k_seed = R.day_key(seed_cand, self.libs / "fake-base")
        k_hyb = R.day_key(cand, self.pkg, {}, "hybrid-rs")
        self.assertNotEqual(k_seed, k_hyb)
        self.assertNotEqual(R.day_key(cand, self.pkg), k_hyb)
        self.assertTrue((run / "shared" / f"day-{k_hyb}.json").exists())
        # without a start library the key is the old one, byte for byte
        self.assertEqual(R.day_key(seed_cand, self.libs / "fake-base"), R.day_key(seed_cand, self.libs / "fake-base", None, None))

    def test_speculative_dev_pair_starts_from_it(self):
        exam = small_exam({"night": {"library": RUST}, "start_library": key(self.sha)})
        run = self.tmp / "run-spec"
        os.environ["JH_DEV_SPECULATE"] = "1"
        st = self.run_round(exam, run, "g1-hyb", self.cand("hyb", "hybrid-rs"))
        self.assertTrue(st.get("done"))
        spec = [e for e in self.events(run) if e.get("event") == "dev-speculate"]
        self.assertTrue(spec, "the D64 pair ran")
        self.assertTrue(all(e.get("library_sha") in (None, R.files_sha(self.pkg)) for e in spec), spec)

    def test_refused_choice_fails_before_any_lane(self):
        exam = small_exam({"night": {"library": RUST}, "start_library": key("0" * 16)})   # the package differs
        run = self.tmp / "run-bad"
        with self.assertRaises(SystemExit):
            self.run_round(exam, run, "g1-bad", self.cand("bad", "hybrid-rs"))
        rd = run / "rounds" / "g1-bad"
        self.assertIn("changed since the pin", json.loads((rd / "round.json").read_text())["start_library_error"])
        self.assertTrue((rd / "start-library-error.json").exists())
        self.assertFalse((rd / "arms").exists(), "no arm ran")
        self.assertFalse((run / "shared").exists(), "no day ran")
        ev = [e["event"] for e in self.events(run)]
        self.assertIn("round-failed", ev)
        self.assertNotIn("arm-started", ev)
        # a file without the exam key: refused, never the seed
        with self.assertRaises(SystemExit):
            self.run_round(small_exam({}), self.tmp / "run-nokey", "g1-x", self.cand("x", "hybrid-rs"))


if __name__ == "__main__":
    unittest.main()
