"""R2-FA3-7-A2 fallback B: a static-only lineage 14 exam (no `dynamics` key) passes the L14 template guard
(stage/nonsealed_draw.py validate_lineage_template_keys) ONLY with the exact marker
`"dynamics_dropped": "R2-FA3-7-A2 fallback B"` (stage/l14static.py); otherwise it keeps refusing. End to end on a
synthetic root (no Vault, no network): --dry-count, the one --execute draw and stage/seedcheck.py (global +
--require-seed-check) accept the static-only template, and the drawn exam keeps the marker and no dynamics key.

    timeout 600 python3 -m unittest stage.tests.test_l14_static_only
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from stage import dyncells as DC
from stage import l14static as L14S
from stage import nonsealed_draw as NSD
from stage import seedcheck as SC
from stage import testguard
from stage import toplines as TL

testguard.install()
REPO = Path(__file__).resolve().parents[2]
MARK = {L14S.MARKER_KEY: L14S.MARKER_VALUE}


def l14_dynamics_template(l13: dict, reserved: Path) -> dict:
    """The R2-AS4 L14 template (PLAN-EXEC 1.1 recipe, without the practice block) on lineage 13's exam."""
    src = copy.deepcopy(l13)
    src["static_heldout_ref"] = {"lineage": 13}
    src["dynamics"]["tasks"]["T1350"]["guard_profiles"] = ["reg"]
    src["dynamics"]["heldout_draw"] = True
    src["dynamics"]["heldout_reps"] = 16
    src["first_time"]["repeated_dev"] = True
    src["global_seed_check"] = True
    src["seed_check"] = True
    src["reserved_seed_files"] = [str(reserved)]
    return src


def static_only(src: dict, marker: bool = True) -> dict:
    out = {k: v for k, v in copy.deepcopy(src).items() if k != "dynamics"}
    return {**out, **(MARK if marker else {})}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-l14static-"))
        self.reserved = self.tmp / "reserved.json"
        self.reserved.write_text(json.dumps({"schema": "jane-hegemon.reserved-seeds/v1", "entries": [
            {"task": "T1450", "group": "synthetic", "seeds": [941000, 941001]}]}) + "\n")
        self.l13 = json.loads((REPO / "pack/exams/lineage-13.json").read_text())
        self.dyn = l14_dynamics_template(self.l13, self.reserved)
        self.static = static_only(self.dyn)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Marker(Base):
    def test_state(self):
        self.assertEqual(L14S.state(self.dyn), "dynamics")
        self.assertEqual(L14S.state(static_only(self.dyn, marker=False)), "dynamics")
        self.assertEqual(L14S.state(self.static), "static-only")
        self.assertTrue(L14S.static_only(self.static))
        for bad in ({**self.static, L14S.MARKER_KEY: "fallback B"}, {**self.static, L14S.MARKER_KEY: True},
                    {**self.static, L14S.MARKER_KEY: ""}, {**self.dyn, **MARK},
                    {**self.static, "dynamics": {}}, {**self.static, "dynamics": None}):
            with self.assertRaises(ValueError):
                L14S.state(bad)
            self.assertFalse(L14S.static_only(bad))

    def test_cli(self):
        p = self.tmp / "e.json"
        for exam, rc, out in ((self.static, 0, "static-only"), (self.dyn, 0, "dynamics"), ({**self.dyn, **MARK}, 2, "")):
            p.write_text(json.dumps(exam))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(L14S.main([str(p)]), rc)
            self.assertEqual(buf.getvalue().strip(), out)

    def test_static_only_exam_has_no_dynamics_cells(self):
        self.assertFalse(DC.on(self.static))
        self.assertFalse(TL.on(self.static))
        self.assertEqual(DC.train_cells(self.static), [])


class EnvCheck(unittest.TestCase):
    """K1: the --env-check reads the process env, a manager env dump and a unit's Environment= line."""

    def run_check(self, args, env):
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.dict("os.environ", env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = L14S.main(["--env-check", *args])
        return rc, out.getvalue(), err.getvalue()

    def test_parse_both_shapes(self):
        self.assertEqual(L14S.parse_env_text("A=1\nB=x y\n"), {"A": "1", "B": "x y"})
        self.assertEqual(L14S.parse_env_text('Environment=A=1 "B=x y" JH_DYN_HELDOUT_TOKENS=\n'),
                         {"A": "1", "B": "x y", "JH_DYN_HELDOUT_TOKENS": ""})

    def test_clean_and_hits(self):
        with tempfile.TemporaryDirectory() as d:
            mgr, unit = Path(d) / "mgr", Path(d) / "unit"
            mgr.write_text("PATH=/usr/bin\nHOME=/h\n")
            unit.write_text("Environment=JH_EXAM=/x/lineage-14.json PATH=/usr/bin\n")
            rc, out, _ = self.run_check(["--manager-env", str(mgr), "--unit-env", str(unit)], {"PATH": "/usr/bin"})
            self.assertEqual((rc, out.strip()), (0, "env-clean"))
            for env, m, u, where in (({"JH_DYN_HELDOUT_TOKENS": ""}, "", "", "process"),
                                     ({}, "JH_DYN_HELDOUT_TOKENS=/t.json\n", "", "manager-env"),
                                     ({}, "", "Environment=JH_DYN_HELDOUT_TOKENS=/t.json\n", "unit-env"),
                                     ({"X": "/a/rehearsal-dyn-heldout-tokens.synthetic.json"}, "", "", "process"),
                                     ({}, "Y=/r/vault/digests/lineage-14.dyn-tokens.json\n", "", "manager-env")):
                mgr.write_text(m)
                unit.write_text(u)
                rc, _, err = self.run_check(["--manager-env", str(mgr), "--unit-env", str(unit)], env)
                self.assertEqual(rc, 3, (env, m, u))
                self.assertIn(where, err)
            rc, _, err = self.run_check(["--manager-env", str(Path(d) / "missing")], {})
            self.assertEqual(rc, 3)
            rc, _, _ = self.run_check(["--bogus"], {})
            self.assertEqual(rc, 2)


class TemplateGuard(Base):
    def test_static_only_with_marker_passes(self):
        s = NSD.validate_lineage_template_keys(self.static, 14)
        self.assertTrue(s["enforced"])
        self.assertFalse(s["dynamics_heldout_draw"])
        self.assertEqual(s[L14S.MARKER_KEY], L14S.MARKER_VALUE)

    def test_static_only_without_marker_refuses(self):
        with self.assertRaisesRegex(ValueError, r"dynamics\.heldout_draw=true"):
            NSD.validate_lineage_template_keys(static_only(self.dyn, marker=False), 14)

    def test_malformed_marker_refuses(self):
        for v in ("R2-FA3-7-A2 fallback b", "fallback B", 1, None):
            with self.assertRaisesRegex(ValueError, "not the exact marker"):
                NSD.validate_lineage_template_keys({**self.static, L14S.MARKER_KEY: v}, 14)

    def test_marker_beside_a_dynamics_block_refuses(self):
        for exam in ({**self.dyn, **MARK}, {**self.static, "dynamics": {"tasks": {}}}):
            with self.assertRaisesRegex(ValueError, "still has a 'dynamics' block"):
                NSD.validate_lineage_template_keys(exam, 14)

    def test_marker_never_waives_the_other_l14_keys(self):
        for k in ("static_heldout_ref", "global_seed_check", "reserved_seed_files"):
            with self.assertRaisesRegex(ValueError, "missing required L14"):
                NSD.validate_lineage_template_keys({x: v for x, v in self.static.items() if x != k}, 14)

    def test_dynamics_template_unchanged(self):
        s = NSD.validate_lineage_template_keys(self.dyn, 14)
        self.assertTrue(s["dynamics_heldout_draw"])
        self.assertNotIn(L14S.MARKER_KEY, s)
        bare = copy.deepcopy(self.dyn)
        bare["dynamics"].pop("heldout_draw")
        with self.assertRaisesRegex(ValueError, r"dynamics\.heldout_draw=true"):
            NSD.validate_lineage_template_keys(bare, 14)

    def test_below_14_not_enforced(self):
        s = NSD.validate_lineage_template_keys(static_only(self.dyn, marker=False), 13)
        self.assertFalse(s["enforced"])


class SyntheticRootDrawAndSeedcheck(Base):
    """The one nonsealed draw and the freeze seed check on a synthetic root (as l14-prep/freeze-stack)."""

    def root(self, name: str) -> Path:
        root = self.tmp / name / "root"
        (root / "runs").mkdir(parents=True)
        (root / "pilots/as2").mkdir(parents=True)
        (root / "pilots/fa3").mkdir(parents=True)
        (root / "pilots/as2/splits.json").write_text(json.dumps({"pilot": "as2-synth", "splits": {"dev": [
            {"scenario": "P4a/nominal/reg", "seed": 969900}]}}) + "\n")
        (root / "pilots/fa3/transfer_panel.json").write_text(json.dumps({"pilot": "fa3-synth", "cells": [
            {"scenario": "T461/nominal/reg", "seed": 969920}]}) + "\n")
        return root

    def dry(self, src: dict, name: str):
        d = self.tmp / name
        root = self.root(name)
        sp, pf = d / "src.json", d / "dry.json"
        sp.write_text(json.dumps(src, indent=1) + "\n")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                rc = NSD.main(["--dry-count", "--source-exam", str(sp), "--root", str(root), "--repo", str(REPO),
                               "--lineage", "14", "--preflight-receipt", str(pf)])
            except (ValueError, SystemExit) as err:
                rc = f"raised {type(err).__name__}: {err}"
        return d, root, sp, pf, rc

    def test_static_only_dry_draw_seedcheck(self):
        d, root, sp, pf, rc = self.dry(self.static, "static")
        self.assertEqual(rc, 0)
        rec = json.loads(pf.read_text())
        rtk = rec["required_template_keys"]
        self.assertTrue(rtk["enforced"])
        self.assertEqual(rtk[L14S.MARKER_KEY], L14S.MARKER_VALUE)
        self.assertEqual(rec["eligible_placements"]["dynamics"], {})
        ex = d / "l14.json"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_ex = NSD.main(["--execute", "--source-exam", str(sp), "--root", str(root), "--repo", str(REPO),
                              "--lineage", "14", "--preflight-receipt", str(pf), "--exam-out", str(ex),
                              "--receipt-out", str(d / "teacher.json"), "--summary-out", str(d / "summary.json")])
        self.assertEqual(rc_ex, 0)
        drawn = json.loads(ex.read_text())
        self.assertNotIn("dynamics", drawn)
        self.assertEqual(L14S.state(drawn), "static-only")
        summ = json.loads((d / "summary.json").read_text())
        self.assertEqual((summ.get("dynamics_dev_cells", 0), summ.get("dynamics_guard_cells", 0)), (0, 0))
        # only the draw's own keys moved (evaluation layouts + its two flags); every other key is as it was
        moved = sorted(k for k in set(drawn) | set(self.static) if drawn.get(k) != self.static.get(k))
        self.assertEqual(moved, ["first_time", "graduated", "preserve_static_train", "seed_scheme", "seeds"])
        res = SC.check(ex, 14, root, REPO, global_inventory=True)
        self.assertEqual(res["problems"], [])
        self.assertEqual(sum(res["overlaps"].values()), 0)
        self.assertEqual(sum(res["ft"]["overlaps"].values()), 0)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_cli = SC.main(["--exam", str(ex), "--lineage", "14", "--root", str(root), "--global-inventory",
                              "--require-seed-check", "--no-cache"])
        self.assertEqual(rc_cli, 0)

    def test_static_only_without_marker_dry_count_refuses(self):
        *_, rc = self.dry(static_only(self.dyn, marker=False), "nomarker")
        self.assertNotEqual(rc, 0)
        self.assertIn("dynamics.heldout_draw=true", str(rc))

    def test_marker_beside_dynamics_dry_count_refuses(self):
        *_, rc = self.dry({**self.dyn, **MARK}, "both")
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
