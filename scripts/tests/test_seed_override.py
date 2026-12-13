"""D56: the operator's seed override (driver/seed-override-lineage-N.json) at a boundary of scripts/lineages.py, in the
fake world of test_lineages.py (real git, fake units, fake freeze/lineage.sh): used only with the exam's key and a
matching library sha; ignored (and logged) otherwise; Rust nights on a Python seed block; a harness patch reaches
runs/lineage-N/seed-harness/ (the core's JH_SEED_HARNESS) and is carried on; lineages without any of it unchanged.

    timeout 300 python3 -m unittest scripts.tests.test_seed_override
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_lineages as TL  # noqa: E402 - the fake world (installs the kill guard)

L, REPO = TL.L, TL.REPO
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from night import jlbuild as JL  # noqa: E402

RUST_SKILL = "---\nname: crystallizer\ndescription: the Rust one\nlibrary: rust\n---\n\n# Crystallizer (Rust)\n"
RUST_RECIPE = "{\"night_max_min\": 120, \"max_rehearsals\": 3}\n"


def rust_lib(d: Path, tag: str = "a") -> Path:
    """A built Rust library dir as night.jlbuild writes it (loader, module, build.json, rust/, models/)."""
    (d / "library").mkdir(parents=True)
    (d / "rust" / "jl-core" / "src").mkdir(parents=True)
    (d / "models").mkdir()
    (d / "library" / "__init__.py").write_text("")
    (d / "library" / "r1.py").write_text("from . import jane_lib\n\n\ndef make(sup):\n    return jane_lib.make(sup)\n")
    (d / "library" / "jane_lib.abi3.so").write_bytes(b"\x7fELF fake " + tag.encode())
    (d / "rust" / "Cargo.toml").write_text("[workspace]\nmembers = [\"jl-core\"]\n")
    (d / "rust" / "jl-core" / "src" / "lib.rs").write_text(f"// {tag}\n")
    (d / "models" / "hand.json").write_text("{}\n")
    so = d / "library" / "jane_lib.abi3.so"
    m = {"format": JL.MANIFEST_FORMAT, "module": "jane_lib", "artifact": "library/jane_lib.abi3.so",
         "sha256": JL.sha256_file(so), "bytes": so.stat().st_size, "sources_sha256": JL.sources_sha(d / "rust"),
         "gates": {"build": {"ok": True}, "clippy": {"ok": True}, "replay": {"ok": True}}}
    (d / "library" / "build.json").write_text(json.dumps(m, indent=1) + "\n")
    return d


class Override(TL.World_):
    def setUp(self):
        super().setUp()
        self.rlib = rust_lib(self.tmp / "libs" / "jl-seed-x")
        pd = self.tmp / "patch"
        pd.mkdir()
        (pd / "SKILL.md").write_text(RUST_SKILL)
        (pd / "recipe.json").write_text(RUST_RECIPE)
        self.patch_files = {"skills/crystallizer/SKILL.md": str(pd / "SKILL.md"),
                            "skills/crystallizer/recipe.json": str(pd / "recipe.json")}

    # ---- helpers
    def end2(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(TL.stop_json("plateau: 3 generations without a promotion", 4))

    def exam3_with_key(self, key=True):
        repo = self.tmp / "hegemon-wt"
        if not repo.exists():
            TL.git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        e = {**TL.EXAM2, "heldout_tokens_file": "", "_doc": "lineage 3 (test): Rust nights"}
        if key:
            e["night"] = {"library": {"lang": "rust"}}
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps(e, indent=1) + "\n")
        TL.git(repo, "add", "-A")
        TL.git(repo, "commit", "-q", "-m", "hand-written lineage-3 exam")
        TL.git(repo, "push", "-q", "origin", "HEAD:main")
        return e

    def write_override(self, **kw):
        doc = {"library": str(self.rlib), "library_sha": L.files_sha(self.rlib), "harness_patch": self.patch_files,
               "requires_exam_key": "night.library", "label": "generic-rs seed (jane-lib abc12345)",
               "desc": "jl-seed generic-rs from jane-lib abc12345", "by": "hegemon", **kw}
        p = self.tmp / "driver" / "seed-override-lineage-3.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, indent=1) + "\n")
        return doc

    def events3(self) -> list[dict]:
        p = self.runs / "lineage-3" / "events.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def boundary(self):
        self.end2()
        self.d.tick()       # lineage 2 ends
        self.d.tick()       # the boundary (freeze + start, or BLOCKED)

    # ---- the four cases
    def test_override_used_with_the_key_and_a_matching_sha(self):
        self.exam3_with_key()
        doc = self.write_override()
        self.boundary()
        r3 = self.runs / "lineage-3"
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        seed = json.loads((r3 / "seed-library.json").read_text())
        self.assertEqual(seed["path"], "override")
        self.assertEqual(seed["library"], str(self.rlib))
        self.assertEqual(seed["library_sha"], L.files_sha(self.rlib))
        self.assertEqual(L.files_sha(r3 / "seed-library"), L.files_sha(self.rlib))
        self.assertEqual(seed["label"], doc["label"])
        self.assertTrue(seed["override"]["used"])
        self.assertIn(doc["desc"], seed["desc"])
        # the harness the core seeds from: jane/ on main with the two crystallizer files replaced
        hd = r3 / "seed-harness"
        self.assertEqual((hd / "skills/crystallizer/SKILL.md").read_text(), RUST_SKILL)
        self.assertEqual((hd / "skills/crystallizer/recipe.json").read_text(), RUST_RECIPE)
        self.assertEqual((hd / "skills/realtime/SKILL.md").read_text(), TL.HARNESS["skills/realtime/SKILL.md"])
        self.assertEqual((hd / "settings.json").read_text(), TL.HARNESS["settings.json"])
        self.assertEqual(sorted(p.relative_to(r3 / "seed-harness-patch").as_posix()
                                for p in (r3 / "seed-harness-patch").rglob("*") if p.is_file()), sorted(self.patch_files))
        # jane/ on main is untouched (the running lineage reads it)
        self.assertEqual(self.origin_file("jane/skills/crystallizer/SKILL.md"), TL.HARNESS["skills/crystallizer/SKILL.md"])
        # the event, the freeze's seed line, the start, the STATUS
        ev = [e for e in self.events3() if e["event"] == "seed-chosen"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["path"], "override")
        self.assertEqual(ev[0]["harness_patch"], sorted(self.patch_files))
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        self.assertEqual(len(self.starts()), 1)
        self.assertIn(doc["desc"], self.origin_file("lineages/lineage-3/STATUS.md"))
        self.assertIn(doc["desc"], self.origin_file("pack/ADOPTION-RULE.lineage-3.md"))

    def test_override_ignored_without_the_key(self):
        self.write_override()
        self.boundary()
        r3 = self.runs / "lineage-3"
        seed = json.loads((r3 / "seed-library.json").read_text())
        self.assertEqual(seed["path"], "carry-over")
        self.assertEqual(L.files_sha(r3 / "seed-library"), L.files_sha(self.base))
        self.assertFalse(seed["override"]["used"])
        self.assertIn("lineage 3's exam does not carry `night.library`", seed["override"]["reasons"])
        self.assertFalse((r3 / "seed-harness").exists())
        ev = [e for e in self.events3() if e["event"] == "seed-chosen"]
        self.assertEqual(ev[0]["path"], "carry-over")
        self.assertFalse(ev[0]["override"]["used"])
        self.assertEqual(len(self.starts()), 1)   # D52: the normal carry-over, never blocked

    def test_sha_mismatch_is_ignored_and_logged_and_the_key_then_blocks(self):
        self.exam3_with_key()
        self.write_override(library_sha="deadbeef")
        self.boundary()
        md = self.last_md()
        self.assertTrue(md.startswith("BLOCKED: "), md)
        self.assertIn("library sha mismatch", md)
        self.assertIn("seed-override-lineage-3.json", md)
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.assertEqual(self.starts(), [])
        self.assertTrue(any("IGNORED" in x and "library sha mismatch" in x for x in self.d.log_lines))
        ev = [e for e in self.events3() if e["event"] == "seed-blocked"]
        self.assertTrue(ev and "library sha mismatch" in ev[0]["summary"])

    def test_key_without_override_blocks_the_start(self):
        self.exam3_with_key()
        self.boundary()
        md = self.last_md()
        self.assertTrue(md.startswith("BLOCKED: "), md)
        self.assertIn("carries `night.library` (Rust nights) but its seed is not Rust", md)
        self.assertIn("there is no seed override", md)
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.assertEqual(self.starts(), [])
        self.assertFalse((self.runs / "lineage-3" / "seed-library.json").exists())
        # the operator writes a valid override: the next try (after the hourly gate) seeds from it and starts
        self.write_override()
        self.w.t += L.BLOCKED_RETRY_S + 1
        self.d.tick()
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        self.assertEqual(len(self.starts()), 1)
        self.assertEqual(json.loads((self.runs / "lineage-3/seed-library.json").read_text())["path"], "override")

    # ---- more
    def test_rust_library_without_a_valid_manifest_is_not_used(self):
        self.exam3_with_key()
        (self.rlib / "library" / "jane_lib.abi3.so").write_bytes(b"changed")
        self.write_override()
        self.boundary()
        self.assertIn("is not a checked Rust library", self.last_md())
        self.assertEqual(self.starts(), [])

    def test_override_without_the_rust_skill_is_not_used(self):
        self.exam3_with_key()
        self.write_override(harness_patch={})
        self.boundary()
        self.assertIn("harness_patch carries no Rust crystallizer skill", self.last_md())
        self.assertEqual(self.starts(), [])

    def test_a_carried_rust_seed_needs_no_new_override(self):
        """Lineage 2 itself ran on a seed override (Rust library + patch), was not adopted: lineage 3 carries both on."""
        (self.r2 / "seed-library").mkdir()
        rust_lib(self.r2 / "seed-library-src")
        import shutil
        shutil.rmtree(self.r2 / "seed-library")
        shutil.copytree(self.r2 / "seed-library-src", self.r2 / "seed-library")
        pd = self.r2 / "seed-harness-patch" / "skills" / "crystallizer"
        pd.mkdir(parents=True)
        (pd / "SKILL.md").write_text(RUST_SKILL)
        self.exam3_with_key()
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        r3 = self.runs / "lineage-3"
        seed = json.loads((r3 / "seed-library.json").read_text())
        self.assertEqual(seed["path"], "carry-over")
        self.assertEqual(L.files_sha(r3 / "seed-library"), L.files_sha(self.r2 / "seed-library"))
        self.assertEqual((r3 / "seed-harness/skills/crystallizer/SKILL.md").read_text(), RUST_SKILL)
        self.assertEqual((r3 / "seed-harness/skills/crystallizer/recipe.json").read_text(),
                         TL.HARNESS["skills/crystallizer/recipe.json"])
        self.assertIn("lineage 2's seed harness patch", seed["desc"])
        self.assertEqual(len(self.starts()), 1)

    def test_rust_seed_without_the_key_blocks(self):
        rust_lib(self.r2 / "seed-library")
        self.boundary()
        self.assertIn("has no `night.library` (Python nights) but its seed is Rust", self.last_md())
        self.assertEqual(self.starts(), [])

    def test_key_added_after_the_seed_step_is_caught_at_the_start(self):
        """The freeze hashes an exam that gained the key after the seed step: the start decides the seed again (the
        override is valid by then) instead of running Rust nights on the Python seed."""
        real_freeze = self.w.freeze

        def freeze(n, env, log):
            e = self.exam3_with_key()
            self.write_override()
            TL.git(self.live, "pull", "-q", "--ff-only", "origin", "main")
            self.assertTrue(e["night"])
            return real_freeze(n, env, log)
        self.w.freeze = freeze
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        seed = json.loads((self.runs / "lineage-3/seed-library.json").read_text())
        self.assertEqual(seed["path"], "override")
        self.assertEqual(self.driver_json(3)["seed"]["path"], "override")
        self.assertEqual(len(self.starts()), 1)
        notes = [e for e in self.events3() if e["event"] == "note" and "seed decided again" in e.get("summary", "")]
        self.assertEqual(len(notes), 1)


class Unchanged(TL.World_):
    """Lineages 2 and 3 as before: no override, no key, a Python seed -> the same seed, no seed harness, no new env."""

    def test_carry_over_as_before(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(TL.stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        self.d.tick()
        r3 = self.runs / "lineage-3"
        seed = json.loads((r3 / "seed-library.json").read_text())
        self.assertEqual(seed["desc"], f"lineage 2's seed harness (jane/ on main), library `{L.files_sha(self.base)}` "
                                       f"(lineage 2 was not adopted, so its seed library; from `{self.base}`)")
        self.assertEqual({k: seed[k] for k in ("library", "night", "from_lineage", "adopted", "label")},
                         {"library": str(self.base), "night": None, "from_lineage": 2, "adopted": False,
                          "label": "Jane r1 library + current harness"})
        self.assertEqual(seed["path"], "carry-over")
        self.assertNotIn("override", seed)
        self.assertFalse((r3 / "seed-harness").exists())
        self.assertFalse((r3 / "seed-harness-patch").exists())
        self.assertEqual(len(self.starts()), 1)

    def test_lineage_sh_sets_seed_harness_only_when_the_dir_exists(self):
        sh = (REPO / "scripts/lineage.sh").read_text()
        self.assertIn('if [ -d "$RUN/seed-harness" ]; then\n  ENVS+=(--setenv=JH_SEED_HARNESS="$RUN/seed-harness")\nfi', sh)
        for n in (2, 3):   # the real run dirs of lineages 2 and 3 have no seed harness: lineage.sh sets nothing new
            self.assertFalse(Path(f"/data/jane-hegemon/runs/lineage-{n}/seed-harness").exists())

    def test_lineage_sh_env_in_a_dry_bash(self):
        """lineage.sh's env block run in bash with a temp RUN: JH_SEED_HARNESS only with RUN/seed-harness."""
        sh = (REPO / "scripts/lineage.sh").read_text()
        block = sh[sh.index("if [ -d \"$RUN/seed-library\" ]"):sh.index("case $cmd in")]
        for with_dir in (False, True):
            run = self.tmp / f"run-{with_dir}"
            (run / "seed-library").mkdir(parents=True)
            (run / "seed-library.json").write_text(json.dumps({"label": "x"}))
            if with_dir:
                (run / "seed-harness").mkdir()
            script = f'RUN={run}\nENVS=()\n{block}\nprintf "%s\\n" "${{ENVS[@]}}"\n'
            out = subprocess.run(["timeout", "30", "bash", "-c", script], capture_output=True, text=True,
                                 env={**os.environ}).stdout.split()
            self.assertEqual(any(x.startswith("--setenv=JH_SEED_HARNESS=") for x in out), with_dir)
            self.assertIn(f"--setenv=JH_BASE_LIBRARY={run}/seed-library", out)


if __name__ == "__main__":
    unittest.main()
