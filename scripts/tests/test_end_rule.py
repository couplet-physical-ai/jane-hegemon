"""D80 (overseer, Nov 19): lineage 4's pre-registered end rule at gen 2 (scripts/lineages.py Driver.end_rule).

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_end_rule.py
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TL = _load("test_lineages_for_end_rule", REPO / "scripts/tests/test_lineages.py")
L = TL.L


class EndRule(TL.World_):
    def setUp(self):
        super().setUp()
        self.stops = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        self.run4 = self.runs / "lineage-4"
        (self.run4 / "gens" / "gen-2").mkdir(parents=True)
        self.hyb = self.tmp / "libs" / "hybrid"
        (self.hyb / "library").mkdir(parents=True)
        (self.hyb / "library" / "build.json").write_text("{}")
        rule = {"gen": 2, "soft_gates": ["first-time L2-on success"], "note": "D80",
                "seeds": [{"library": str(self.hyb), "library_sha": "c501d0ad31204fbb", "lowerO": 0.112, "label": "hybrid-rs"}],
                "harness_patch": {"skills/crystallizer/SKILL.md": "/x/SKILL.md"}}
        (L.DRIVER_DIR).mkdir(parents=True, exist_ok=True)
        (L.DRIVER_DIR / "end-rule-lineage-4.json").write_text(json.dumps(rule))

    def cands(self, *effects):
        cs = [{"id": f"g2-{i}", "label": f"c{i}", "lineage": 4, "gen": 2, "effect": {"status": "measured", **e}}
              for i, e in enumerate(effects)]
        (self.run4 / "components.json").write_text(json.dumps({"candidates": cs, "components": []}))
        return cs

    def verdict(self, winner=None):
        (self.run4 / "gens" / "gen-2" / "record.json").write_text(json.dumps({"gen": 2, "winner": winner}))

    def test_nothing_before_the_verdict(self):
        self.cands({"lowerO": 0.1, "gates": ["first-time L2-on success"]})
        self.assertIsNone(self.d.end_rule(4, {}, "jane-lineage-4"))
        self.assertEqual(self.stops, [])

    def test_promotion_continues(self):
        self.cands({"lowerO": 0.1, "gates": []})
        self.verdict("g2-0")
        d = {}
        self.assertIsNone(self.d.end_rule(4, d, "jane-lineage-4"))
        self.assertIn("continues", d["end_rule"]["result"])
        self.assertFalse(L.override_path(5).exists())

    def test_not_met_continues(self):
        self.cands({"lowerO": -0.01, "gates": ["first-time L2-on success"]},
                   {"lowerO": 0.1, "gates": ["K non-inferiority", "first-time L2-on success"]})
        self.verdict()
        d = {}
        self.assertIsNone(self.d.end_rule(4, d, "jane-lineage-4"))
        self.assertIn("continues", d["end_rule"]["result"])
        self.assertEqual(self.stops, [])

    def test_restart_on_continue_voids_only_a_draft(self):
        rp = L.DRIVER_DIR / "end-rule-lineage-4.json"
        rule = json.loads(rp.read_text())
        rp.write_text(json.dumps({**rule, "restart_on_continue": True}))
        self.cands({"lowerO": -0.01, "gates": ["first-time L2-on success"]})
        self.verdict()
        g3 = self.run4 / "gens" / "gen-3"
        g3.mkdir(parents=True)
        (g3 / "dossier.md").write_text("x")
        d = {}
        out = self.d.end_rule(4, d, "jane-lineage-4")
        self.assertIn("restarted for the live pack", out)
        self.assertEqual(self.stops, ["jane-lineage-4"])
        self.assertFalse(g3.exists())
        self.assertEqual(len(list((self.run4 / "gens").glob("gen-3.void-pack-*"))), 1)
        self.assertIn("operator-rerun", (self.run4 / "change-ledger.jsonl").read_text())
        # rounds already started: no restart
        self.stops.clear()
        (self.run4 / "rounds" / "g3-abc").mkdir(parents=True)
        self.assertIsNone(self.d.end_rule(4, {}, "jane-lineage-4"))
        self.assertEqual(self.stops, [])

    def test_night_remote_env_on_every_start(self):
        """Remote nights: driver/night-remote-lineage-<n>.json enabled -> JH_NIGHT_REMOTE=1 on each (re)start; absent,
        disabled or unreadable -> nothing (devbox nights)."""
        self.assertEqual(self.d.night_env(4), {})
        f = L.DRIVER_DIR / "night-remote-lineage-4.json"
        f.write_text(json.dumps({"enabled": True}))
        self.assertEqual(self.d.night_env(4), {"JH_NIGHT_REMOTE": "1", "JH_NIGHT_CAMPAIGN": "jh-night"})
        f.write_text(json.dumps({"enabled": True, "from_gen": 4}))   # gen 3's verdict not there yet: not yet
        self.assertEqual(self.d.night_env(4), {})
        (self.run4 / "capacity.json").write_text(json.dumps({"nights_max": 2, "nights_max_plan": 6}))
        g3 = self.run4 / "gens" / "gen-3"
        g3.mkdir(parents=True)
        (g3 / "record.json").write_text("{}")
        self.assertEqual(self.d.night_env(4)["JH_NIGHT_REMOTE"], "1")
        self.assertEqual(json.loads((self.run4 / "capacity.json").read_text())["nights_max"], 6)
        f.write_text(json.dumps({"enabled": False}))
        self.assertEqual(self.d.night_env(4), {})
        f.write_text("{not json")
        self.assertEqual(self.d.night_env(4), {})

    def test_pack_restart_request_once_at_the_verdict(self):
        """Nov 20 (D62 declared combinations): driver/pack-restart-lineage-<n>.json restarts the lineage once at gen's
        verdict so the next generation drafts with the live pack and core; nothing before the verdict, never twice."""
        (L.DRIVER_DIR / "end-rule-lineage-4.json").unlink()
        (L.DRIVER_DIR / "pack-restart-lineage-4.json").write_text(json.dumps({"gen": 2, "why": "D62 combines"}))
        d = {}
        self.assertIsNone(self.d.pack_restart(4, d, "jane-lineage-4"))      # no verdict yet
        self.verdict()
        g3 = self.run4 / "gens" / "gen-3"
        g3.mkdir(parents=True)
        (g3 / "dossier.md").write_text("x")
        out = self.d.pack_restart(4, d, "jane-lineage-4")
        self.assertIn("restarted for the live pack", out)
        self.assertEqual(self.stops, ["jane-lineage-4"])
        self.assertFalse(g3.exists())
        self.assertEqual(d["pack_restart"]["gen"], 2)
        self.assertIn("restart", d["pack_restart"])
        self.stops.clear()
        self.assertIsNone(self.d.pack_restart(4, d, "jane-lineage-4"))      # once
        self.assertEqual(self.stops, [])
        # rounds already started: recorded, no restart
        d2 = {}
        (self.run4 / "rounds" / "g3-abc").mkdir(parents=True)
        self.assertIsNone(self.d.pack_restart(4, d2, "jane-lineage-4"))
        self.assertIn("skipped", d2["pack_restart"]["restart"])
        self.assertEqual(self.stops, [])

    def test_fires_and_picks_the_higher_lower_bound(self):
        self.cands({"lowerO": 0.09, "gates": ["first-time L2-on success"]})
        self.verdict()
        lib2 = self.tmp / "libs" / "g2night"
        (lib2 / "library").mkdir(parents=True)
        (lib2 / "library" / "x").write_text("y")
        rd = self.run4 / "rounds" / "g2-0"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.hyb), "library_outs": [str(lib2), str(lib2)],
                                                   "nights": [{"shipped": True}, {"shipped": False}]}))
        d = {}
        out = self.d.end_rule(4, d, "jane-lineage-4")
        self.assertIn("D80 end rule fired", out)
        ov = json.loads(L.override_path(5).read_text())
        self.assertEqual(ov["library"], str(self.hyb))          # hybrid +0.112 beats the candidate's +0.09
        self.assertEqual(ov["requires_exam_key"], "night.library")
        self.assertIn("harness_patch", ov)
        self.assertTrue((self.run4 / "END-REQUEST").read_text().startswith("D80 end rule"))
        self.assertEqual(self.stops, ["jane-lineage-4"])
        self.assertIsNone(self.d.end_rule(4, d, "jane-lineage-4"))   # once
        # a candidate with the higher lower bound wins, with its shipped night library
        L.override_path(5).unlink()
        self.cands({"lowerO": 0.13, "gates": ["first-time L2-on success"]})
        self.assertIsNotNone(self.d.end_rule(4, {}, "jane-lineage-4"))
        self.assertEqual(json.loads(L.override_path(5).read_text())["library"], str(lib2))


class RetainedEndRule(TL.World_):
    """D84 (overseer, Nov 20): lineage 5 ends at gen 2's verdict when gen 2 retains the champion; lineage 6 starts on
    the champion (its harness + its first shipped night library)."""

    def setUp(self):
        super().setUp()
        self.stops = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        self.run5 = self.runs / "lineage-5"
        (self.run5 / "gens" / "gen-2").mkdir(parents=True)
        libs = self.tmp / "libs"
        self.lib_in, self.n0, self.n1 = libs / "seed", libs / "g0", libs / "g0.n1"
        for i, lib in enumerate((self.lib_in, self.n0, self.n1)):
            (lib / "library").mkdir(parents=True)
            (lib / "library" / "build.json").write_text(json.dumps({"v": i}))
        rd = self.run5 / "rounds" / "g0-jane-harness-seed"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.lib_in),
                                                   "library_outs": [str(self.n0), str(self.n1)]}))
        self.files = {"skills/realtime/SKILL.md": "rt\n", "skills/crystallizer/SKILL.md": "---\nlibrary: rust\n---\nc\n",
                      "skills/crystallizer/recipe.json": "{}", "settings.json": "{}"}
        (self.run5 / "state.json").write_text(json.dumps({"gen": 2, "champion": {
            "id": "g0-jane-harness-seed", "label": "seed", "files": self.files}}))
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        (L.DRIVER_DIR / "end-rule-lineage-5.json").write_text(json.dumps(
            {"gen": 2, "mode": "retained", "note": "D84", "restart_on_continue": False}))

    def verdict(self, winner=None):
        (self.run5 / "gens" / "gen-2" / "record.json").write_text(json.dumps({"gen": 2, "winner": winner}))

    def test_nothing_before_the_verdict(self):
        self.assertIsNone(self.d.end_rule(5, {}, "jane-lineage-5"))
        self.assertEqual(self.stops, [])

    def test_a_promotion_continues(self):
        self.verdict("g2-x")
        d = {}
        self.assertIsNone(self.d.end_rule(5, d, "jane-lineage-5"))
        self.assertIn("continues", d["end_rule"]["result"])
        self.assertFalse(L.override_path(6).exists())
        self.assertEqual(self.stops, [])

    def test_retained_ends_and_seeds_the_next_lineage_on_the_champion(self):
        self.verdict(None)
        d = {}
        out = self.d.end_rule(5, d, "jane-lineage-5")
        self.assertIn("D84 end rule fired at gen 2", out)
        self.assertEqual(self.stops, ["jane-lineage-5"])
        self.assertTrue((self.run5 / "END-REQUEST").exists())
        ov = json.loads(L.override_path(6).read_text())
        self.assertEqual(ov["library"], str(self.n0))                       # the first night that shipped
        self.assertEqual(ov["library_sha"], L.files_sha_full(self.n0)[:16])
        self.assertEqual(ov["requires_exam_key"], L.RUST_KEY)
        self.assertEqual(set(ov), L.OVERRIDE_FIELDS)
        for rel, src in ov["harness_patch"].items():
            self.assertEqual(Path(src).read_text(), self.files[rel])
        self.assertEqual(d["end_rule"]["result"], "fired")
        self.assertIn("D84", (self.run5 / "change-ledger.jsonl").read_text())
        self.assertIsNone(self.d.end_rule(5, d, "jane-lineage-5"))          # fires once
        self.assertEqual(self.stops, ["jane-lineage-5"])

    def test_no_night_shipped_takes_the_round_input_library(self):
        rd = self.run5 / "rounds" / "g0-jane-harness-seed"
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.lib_in), "library_outs": [str(self.lib_in)]}))
        self.verdict(None)
        self.d.end_rule(5, {}, "jane-lineage-5")
        self.assertEqual(json.loads(L.override_path(6).read_text())["library"], str(self.lib_in))

    def test_no_library_does_not_fire(self):
        (self.run5 / "rounds" / "g0-jane-harness-seed" / "round.json").write_text(json.dumps({"library_in": "/nope"}))
        self.verdict(None)
        d = {}
        self.assertIsNone(self.d.end_rule(5, d, "jane-lineage-5"))
        self.assertIn("not fired", d["end_rule"]["result"])
        self.assertEqual(self.stops, [])
        self.assertFalse(L.override_path(6).exists())


class Verdicts(TL.World_):
    def test_classes(self):
        run = self.runs / "lineage-4"
        for g, winner in ((1, None), (2, "g2-a"), (3, None)):
            (run / "gens" / f"gen-{g}").mkdir(parents=True)
            (run / "gens" / f"gen-{g}" / "record.json").write_text(json.dumps({"gen": g, "winner": winner, "at": "x",
                "candidates": [{"id": f"g{g}-a", "label": "a", "passed": winner is not None,
                                "compare": {"objective": {"delta": 0.1, "lower": 0.09 if g < 3 else -0.01}}}]}))
        (run / "components.json").write_text(json.dumps({"candidates": [
            {"id": "g1-a", "effect": {"dO": 0.123, "lowerO": 0.112, "ciO": [0.109, 0.137], "dK": 0.007, "dF": 0.24,
                                      "gates": ["first-time L2-on success"]}},
            {"id": "g3-a", "effect": {"dO": 0.01, "lowerO": -0.01, "gates": ["first-time L2-on success"]}}]}))
        rows = L.verdict_rows(run)
        self.assertEqual([r["class"] for r in rows], ["significant, gate-blocked", "promoted", "retained"])
        self.assertIn("ΔO +0.123 (CI90 +0.109..+0.137)", rows[0]["line"])
        self.assertEqual(rows[0]["candidates"][0]["class"], "significant, gate-blocked")


if __name__ == "__main__":
    unittest.main()
