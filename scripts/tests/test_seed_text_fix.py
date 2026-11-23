"""D73 seed-text fix: from lineage 4 on, the seed harness's crystallizer skill carries the reworded digital-twin sentence
(veil-unprompted: "the light is always right" primed the comparison the live frames then fail), whichever seed it is."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_lineages as TL  # noqa: E402 - the fake world (installs the kill guard)
import test_seed_override as TSO  # noqa: E402

L, REPO = TL.L, TL.REPO
OLD = "The digital twin is clean: the lenses are never smudged, nothing lags, the light is always right."
KEY = "skills/crystallizer/SKILL.md"


class Fixes(unittest.TestCase):
    def test_both_repo_skills_carry_the_old_sentence_and_get_fixed_from_lineage_4(self):
        # the Python skill as lineage 7's seed had it (pack/test/fixtures: jane/ at 709f3ab^) and the Rust skill
        for rel in ("pack/test/fixtures/jane-l7-seed/skills/crystallizer/SKILL.md", "jane/skills/crystallizer/rust/SKILL.md"):
            t = (REPO / rel).read_text()
            self.assertEqual(L.seed_text_fixes(3, {KEY: t}), {}, rel)
            new = L.seed_text_fixes(4, {KEY: t})[KEY]
            self.assertNotIn("always right", new)
            self.assertNotIn("lenses are never smudged", new)
            self.assertIn("tidy copy of the bench kept for rehearsals", new)
            self.assertIn("The floor is messier. A routine that only just wins", new)
            pat, repl = L.SEED_TEXT_FIXES[0][1], L.SEED_TEXT_FIXES[0][2]
            m = pat.search(t)
            self.assertEqual(new, t[:m.start()] + repl + t[m.end():])        # only the one sentence changes
            self.assertEqual(L.seed_text_fixes(5, {KEY: new}), {})          # idempotent: fixed text stays

    def test_an_adopted_seed_already_carries_the_fix(self):
        # lineage 7's adoption (709f3ab) wrote a D73-fixed seed's champion into jane/: nothing left to change
        t = (REPO / "jane/skills/crystallizer/SKILL.md").read_text()
        if "tidy copy of the bench kept for rehearsals" in t:
            self.assertEqual(L.seed_text_fixes(9, {KEY: t}), {})

    def test_a_rewritten_sentence_is_left_alone(self):
        self.assertEqual(L.seed_text_fixes(4, {KEY: "crystallizer v1\nThe twin is fine.\n"}), {})
        self.assertEqual(L.seed_text_fixes(4, {}), {})

    def test_no_veil_words_beyond_the_allowed_digital_twin(self):
        sys.path.insert(0, str(REPO))
        from veil.core import ensure_clean
        for _, _, repl in L.SEED_TEXT_FIXES:
            ensure_clean(repl.replace("digital twin", "bench copy"), where="D73 seed-text fix")


class SeedStep(TSO.Override):
    """The boundary's seed step writes the fix into runs/lineage-n/seed-harness (+ patch) when the seed's skill has the
    old sentence: the Python carry-over (jane/ on main) and the Rust override (its harness patch) alike."""

    def setUp(self):
        self._from = L.SEED_TEXT_FIX_FROM
        L.SEED_TEXT_FIX_FROM = 3        # the fake world's boundary is 2 -> 3
        super().setUp()

    def tearDown(self):
        L.SEED_TEXT_FIX_FROM = self._from
        super().tearDown()

    def test_rust_override_patch_gets_the_fix(self):
        (Path(self.patch_files[KEY])).write_text(TSO.RUST_SKILL + "\n" + OLD + " The\nfloor is messier.\n")
        self.exam3_with_key()
        self.write_override()
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        r3 = self.runs / "lineage-3"
        got = (r3 / "seed-harness" / KEY).read_text()
        self.assertNotIn("always right", got)
        self.assertIn("tidy copy of the bench", got)
        self.assertEqual((r3 / "seed-harness-patch" / KEY).read_text(), got)
        self.assertIn("seed-text fix D73", json.loads((r3 / "seed-library.json").read_text())["desc"])

    def test_without_the_sentence_nothing_changes(self):
        self.end2()
        self.d.tick()
        self.d.tick()
        r3 = self.runs / "lineage-3"
        self.assertFalse((r3 / "seed-harness").exists())   # the fake jane/ has no such sentence
        self.assertNotIn("D73", json.loads((r3 / "seed-library.json").read_text())["desc"])

