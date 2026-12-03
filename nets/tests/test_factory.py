"""FACTORY v1 test suite: registry, cards, selector, train entry point.

  PYTHONPATH=<repo root> python3 -m unittest discover -s nets/tests

Pure standard library (jsonschema is used as a second validator when it is installed). Reads only the canonical
docs/reference/factory tree; everything it writes goes to a temp dir. Runs in well under 5 s.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from nets import _registry as R  # noqa: E402
from nets import cards as cardmod  # noqa: E402
from nets import select as sel  # noqa: E402
from nets import train_skill as ts  # noqa: E402

FACTORY = os.path.join(REPO, "docs", "reference", "factory")
ENV = dict(os.environ, PYTHONPATH=REPO + os.pathsep + os.environ.get("PYTHONPATH", ""))
ENV.pop("NETS_FACTORY_DIR", None)

# Held-out / forbidden vocabulary, stored only as sha256 prefixes so this file never spells it (the wall's term list
# plus the held-out object classes and sizes). Every 1-3 word n-gram of every card is hashed and checked.
FORBIDDEN_SHA20 = {
    '05dfc1365ca24cd8a9c7', '0a6f1f3677668b06d8fc', '10cb2768e5f16af11265', '13809668fb436386706f',
    '1e8782e224dceb80a69e', '281d938ad8c45e3b72c0', '347f2bdec9c01fbbe353', '35dd842417bba10e9c50',
    '3dc7089d175e3fa1640f', '3fabee47cd5e5252cd5a', '463643f4da3b7e8bee1b', '490a5e4c4055673feb47',
    '4c503ca67761e5c4aaec', '4dc80d620081fa0cdd5c', '531dba69a8a957613064', '5827d8b677972a2621c1',
    '5a93ff4f8aada009640b', '5f00368a6ad231c3c439', '633cb989ab4b479db304', '75a154f0e08621a23766',
    '7689b2b4e163bcd5fb83', '7e29075243ff2c8e1408', '7e62203bbafc2cfaa8ee', '7fc06322549d632b4808',
    '8ab9446204766a5fd5ec', 'ba3c735a53f06960b1dd', 'c3d40e73136c5188b04a', 'cb26f7ffd8ea142202d9',
    'cf559474164122820f12', 'daedbccb5bc96537f07b', 'e16524a2d9e115e58c30', 'e21a6b0cb193057e06ac',
    'e2b02e81b7f660b688b4', 'e45b6a8c13a8589e2477', 'eee4af37d71b33f804cd', 'f07fdd9065b738e425e4',
    'f7f1daa58efa2f4c8f2a', 'f80105efab6d863fd8fc', 'ff4a4df588a897030839'}
UPPER_WORD = re.compile(r"\b" + "S" + "ET" + r"\b")          # the suite's capitalised word, case-sensitive


def forbidden_hits(text):
    toks = re.findall(r"[a-z0-9_]+", text.lower())   # word chars, as the audit regex uses \b
    hits = set()
    for n in (1, 2, 3):
        for i in range(len(toks) - n + 1):
            for g in (" ".join(toks[i:i + n]), "".join(toks[i:i + n])):
                if hashlib.sha256(g.encode()).hexdigest()[:20] in FORBIDDEN_SHA20:
                    hits.add(i)
    if UPPER_WORD.search(text):
        hits.add(-1)
    return hits


def run(*args, cwd=REPO):
    return subprocess.run([sys.executable, "-m", *args], cwd=cwd, env=ENV, capture_output=True, text=True, timeout=60)


REG = R.load_registry(os.path.join(FACTORY, "REGISTRY.json"))
SCHEMA = R.load_schema(os.path.join(FACTORY, "registry.schema.json"))
ENTRIES = REG["entries"]
BY_ID = {e["net_id"]: e for e in ENTRIES}


def card_text(e):
    with open(os.path.join(FACTORY, e["card"]), encoding="utf-8") as f:
        return f.read()


class TestRegistry(unittest.TestCase):
    def test_paths_resolve_to_canonical_tree(self):
        self.assertEqual(os.path.realpath(R.factory_dir()), os.path.realpath(FACTORY))
        self.assertFalse(os.path.exists(os.path.join(REPO, "nets", "REGISTRY.json")), "no second registry in nets/")
        self.assertFalse(os.path.exists(os.path.join(REPO, "nets", "FACT-SHEET.md")), "no second fact sheet in nets/")

    def test_schema_valid(self):
        self.assertEqual(R.validate(REG, SCHEMA), [])
        try:
            import jsonschema
        except ImportError:
            return
        jsonschema.Draft202012Validator(SCHEMA).validate(REG)

    def test_validator_catches_violations(self):
        bad = json.loads(json.dumps(REG))
        e = next(x for x in bad["entries"] if x["evidence_class"] == "STANDIN_3AXIS_STAGE")
        e["debug_only"] = False
        bad["entries"][1]["checkpoint"]["sha256"] = "xyz"
        errs = R.validate(bad, SCHEMA)
        self.assertTrue(any("debug_only" in x for x in errs), errs)
        self.assertTrue(any("sha256" in x for x in errs), errs)

    def test_inventory_counts(self):
        a = REG["aggregate"]
        learned = [e for e in ENTRIES if e["kind"] == "learned_mlp"]
        self.assertEqual(len(ENTRIES), a["total_entries"])
        self.assertEqual(len(learned), a["learned_nets"])
        self.assertEqual(len(ENTRIES) - len(learned), a["compiled_reflexes"])
        self.assertGreaterEqual(len(ENTRIES), 34)
        self.assertEqual(len({e["net_id"] for e in ENTRIES}), len(ENTRIES))
        self.assertEqual(len({e["id"] for e in ENTRIES}), len(ENTRIES))
        self.assertEqual(sum(e["arch"]["params"] for e in learned), a["learned_params_total"])
        for e in learned:
            L = e["arch"]["layers"]
            self.assertEqual(sum(L[i] * L[i + 1] + L[i + 1] for i in range(len(L) - 1)), e["arch"]["params"], e["net_id"])
            self.assertEqual(e["net"]["sha256"], e["checkpoint"]["sha256"])

    def test_compiled_rows_are_reference_rows(self):
        for e in ENTRIES:
            self.assertEqual(e["row_class"] == "compiled_reference", e["kind"] == "compiled_rust_reflex", e["net_id"])

    def test_learned_physx_entries_are_valid_physx_cards(self):
        for e in ENTRIES:
            if e["kind"] == "learned_mlp" and e["evidence_class"] == "LAB_ARM_PHYSX_960HZ":
                self.assertEqual(e["engine"], "physx-960")
                self.assertEqual(e["judge"]["audit"]["status"], "pass", e["net_id"])
                self.assertEqual(e["judge"]["clean_repro"]["status"], "pass", e["net_id"])


class TestCards(unittest.TestCase):
    def test_every_entry_has_its_own_nonempty_card(self):
        files = {f for f in os.listdir(os.path.join(FACTORY, "cards", "nets")) if f.endswith(".md")}
        for e in ENTRIES:
            self.assertEqual(e["card"], f"cards/nets/{e['net_id']}.md")
            t = card_text(e)
            self.assertGreater(len(t), 1500, e["net_id"])
            self.assertIn(f"# Model card: `{e['net_id']}`", t)
            self.assertIn(e["checkpoint"]["sha256"], t, "weights / object sha256 on the card")
            self.assertIn("```", t, "exact train / build command block")
            for i, sec in enumerate(cardmod.SECTIONS, 1):
                self.assertIn(f"## {i}. {sec}", t, (e["net_id"], sec))
        self.assertEqual(files, {os.path.basename(e["card"]) for e in ENTRIES}, "one card per net, no orphans")

    def test_cards_carry_required_fields(self):
        for e in ENTRIES:
            t = card_text(e)
            self.assertIn(f"skill `{e['skill_id']}`", t)
            self.assertIn(e["recipe"]["train_command"].split("\n")[-1][:60], t)
            for k in ("audit", "frames", "clean_repro"):
                self.assertIn(f"**{e['judge'][k]['status']}**", t)
            self.assertIn(e["handoff"]["preconditions"], t)
            self.assertIn("Jane selector compatible", t)
            if e["kind"] == "learned_mlp":
                self.assertIn(f"**{e['arch']['params']:,}**", t, "exact parameter count")

    def test_standin_nets_debug_only_with_banner(self):
        for e in ENTRIES:
            t = card_text(e)
            if e["evidence_class"] == "STANDIN_3AXIS_STAGE":
                self.assertIs(e["debug_only"], True, e["net_id"])
                self.assertIs(e["select"]["debug_only"], True)
                self.assertIs(e["production_selectable"], False)
                self.assertEqual(e["claim_status"], "debug-only")
                self.assertIn(R.STANDIN_BANNER, t, e["net_id"])
                self.assertTrue(e["embodiment_id"].startswith("standin-"))
            else:
                self.assertIs(e["debug_only"], False, e["net_id"])
                self.assertNotIn(R.STANDIN_BANNER, t, e["net_id"])
        for path in {e["skill_card"] for e in ENTRIES if e["debug_only"]}:
            with open(os.path.join(FACTORY, path), encoding="utf-8") as f:
                self.assertIn(R.STANDIN_BANNER, f.read(), path)

    def test_no_card_mislabels_engine(self):
        for e in ENTRIES:
            t = card_text(e)
            m = re.search(r"\*\*Evidence class: `([A-Z0-9_]+)`\.\*\*", t)
            self.assertIsNotNone(m, e["net_id"])
            self.assertEqual(m.group(1), e["evidence_class"], e["net_id"])
            if e["evidence_class"] != "LAB_ARM_PHYSX_960HZ":
                self.assertNotIn("Evidence class: `LAB_ARM_PHYSX_960HZ`", t)
                self.assertNotIn("`physx-960`", t, e["net_id"])
                self.assertNotEqual(e["engine"], "physx-960")
            else:
                self.assertIn("`physx-960`", t)

    def test_no_forbidden_words_anywhere(self):
        for root, _, fs in os.walk(FACTORY):
            for f in fs:
                if f.endswith((".md", ".json")):
                    p = os.path.join(root, f)
                    with open(p, encoding="utf-8") as fh:
                        self.assertEqual(forbidden_hits(fh.read()), set(), p)
        with open(os.path.abspath(__file__), encoding="utf-8") as fh:
            self.assertEqual(forbidden_hits(fh.read().replace("\"S\" + \"ET\"", "")), set())

    def test_forbidden_check_works(self):
        word = bytes([101, 110, 118, 101, 108, 111, 112, 101]).decode()     # spelled by code points, never in text
        self.assertTrue(forbidden_hits(f"a {word} here"))
        self.assertFalse(forbidden_hits("the lab arm in PhysX 960 Hz"))

    def test_skill_cards_link_every_net(self):
        for path in {e["skill_card"] for e in ENTRIES}:
            with open(os.path.join(FACTORY, path), encoding="utf-8") as f:
                t = f.read()
            for e in ENTRIES:
                if e["skill_card"] == path:
                    self.assertIn(f"(nets/{e['net_id']}.md)", t, (path, e["net_id"]))

    def test_registry_md_links_every_card(self):
        with open(os.path.join(FACTORY, "REGISTRY.md"), encoding="utf-8") as f:
            t = f.read()
        for e in ENTRIES:
            self.assertIn(f"]({e['card']})", t, e["net_id"])

    def test_pipeline_and_fact_sheet(self):
        with open(os.path.join(FACTORY, "PIPELINE.md"), encoding="utf-8") as f:
            p = f.read()
        for s in ("D103", "Amendment 26", "ABI v1", "240 Hz SkillMux", "T-H1", "T-H2", "T-H3", "T-H4", "lab-l13",
                  "PhysX", "960 Hz", R.STANDIN_BANNER.split(" —")[0]):
            self.assertIn(s, p)
        with open(os.path.join(FACTORY, "FACT-SHEET.md"), encoding="utf-8") as f:
            t = f.read()
        a = REG["aggregate"]
        for s in (f"{a['total_entries']} over {a['skills']} skills", f"{a['learned_nets']} learned nets",
                  f"{a['compiled_reflexes']} compiled", f"{a['learned_params_total']:,}",
                  f"{a['train_wall_s_recorded_total']:,}", "<!-- HOOK:A5 begin -->", "<!-- HOOK:PLATES begin -->",
                  "0.227", "0.175", "0.216", "0.168", "75 / 100", R.STANDIN_BANNER):
            self.assertIn(s, t, s)
        for st in ("accepted", "preliminary", "debug-only", "awaiting PhysX"):
            self.assertIn(st, t)


class TestSelect(unittest.TestCase):
    def test_production_picks(self):
        self.assertEqual(sel.select("r1-arm-stop", registry=REG, engine="physx-960")["net_id"], "rust-trap-0.4")
        self.assertEqual(sel.select("r2-arm-cup-catch", registry=REG)["net_id"], "rust-cupcatch-0.5")
        self.assertEqual(sel.select("r1-arm-stop", registry=REG, embodiment="lab-arm")["net_id"], "rust-trap-0.4")

    def test_reference_rows_never_production(self):
        ids = {e["net_id"] for e in sel.candidates(REG)}
        self.assertNotIn("rust-oracle-1", ids)
        self.assertNotIn("fr-dyn-r1", ids)
        self.assertTrue(all(BY_ID[i]["production_selectable"] for i in ids))

    def test_debug_only_blocked_by_default(self):
        for sk in {e["skill_id"] for e in ENTRIES if e["debug_only"]}:
            with self.assertRaises(sel.DebugOnlyBlocked):
                sel.select(sk, registry=REG, include_ineligible=True)
        self.assertFalse(any(e["debug_only"] for e in sel.candidates(REG, include_ineligible=True)))

    def test_allow_debug_and_ranking(self):
        top = sel.select("r6a-standin-wall-rally", registry=REG, allow_debug=True, include_ineligible=True, latency_ms=0)
        self.assertEqual(top["net_id"], "wallta-s0")
        top = sel.select("r1-arm-stop", registry=REG, engine="mujoco", include_ineligible=True, latency_ms=0)
        self.assertEqual(top["net_id"], "r1l13-s0")
        rows = sel.candidates(REG, evidence_class="LAB_ARM_PHYSX_960HZ", include_ineligible=True)
        self.assertEqual({e["net_id"] for e in rows}, {"rust-oracle-1", "fr-dyn-r1", "rust-trap-0.4", "mlp-bc-oracle-s0-a5"})

    def test_cli(self):
        r = run("nets.select", "--skill", "r1-arm-stop", "--engine", "physx-960", "--best", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)[0]["net_id"], "rust-trap-0.4")
        r = run("nets.select", "--skill", "r5-standin-keepup", "--all")
        self.assertEqual(r.returncode, 3)
        self.assertIn("debug-only", r.stderr)
        r = run("nets.select", "--skill", "r5-standin-keepup", "--all", "--allow-debug")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("DEBUG ONLY", r.stdout)

    def test_runs_as_a_file_without_shadowing_stdlib(self):
        r = subprocess.run([sys.executable, os.path.join(REPO, "nets", "select.py"), "--skill", "r1-arm-stop",
                            "--best"], cwd=tempfile.gettempdir(), env=ENV, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("rust-trap-0.4", r.stdout)


class TestTrainSkill(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nets-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spec(self, **kw):
        s = ts.scaffold_spec("r4-arm-bat", "lab-arm-h1", "physx-960")
        s.update(kw)
        return s

    def test_list_skills_cli(self):
        r = run("nets.train_skill", "--list-skills", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(set(json.loads(r.stdout)), {e["skill_id"] for e in ENTRIES})

    def test_scaffold_validate_dry_run_cli(self):
        r = run("nets.train_skill", "--scaffold", "--skill", "r4-arm-bat", "--embodiment", "lab-arm-h1",
                "--engine", "physx-960", "--out", self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        spec = os.path.join(self.tmp, "r4-arm-bat", "skill_spec.json")
        self.assertTrue(os.path.getsize(spec) > 0)
        r = run("nets.train_skill", "--validate", spec, "--json")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(json.loads(r.stdout)["ok"])
        r = run("nets.train_skill", "--dry-run", "--spec", spec, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["evidence_class"], "LAB_ARM_PHYSX_960HZ")
        stages = " | ".join(s["stage"] for s in d["steps"])
        for want in ("teacher", "DAgger", "audit", "clean re-run", "ABI v1", "PhysX 960 Hz", "registry", "Jane selects",
                     "handoff"):
            self.assertIn(want, stages)
        self.assertTrue(any("train_ppo.py" in s["command"] for s in d["steps"]))
        r = run("nets.train_skill", "--scaffold", "--skill", "r4-arm-bat", "--embodiment", "lab-arm-h1",
                "--engine", "physx-960", "--out", self.tmp)
        self.assertNotEqual(r.returncode, 0, "scaffold never overwrites")

    def test_dry_run_standin_is_labelled(self):
        r = run("nets.train_skill", "--dry-run", "--skill", "r6a-standin-x", "--embodiment", "standin-3axis-paddle",
                "--engine", "mujoco")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(R.STANDIN_BANNER, r.stdout)
        self.assertNotIn("ABI v1 (obs", r.stdout)

    def test_d103_enforced(self):
        errs, _ = ts.validate_spec(self.spec(model_limits={"joint_limits": [1, 2]}))
        self.assertTrue(any(x.startswith("D103") and "model_limits" in x for x in errs), errs)
        s = self.spec()
        s["student"]["velocity_clamp"] = 3.0
        errs, _ = ts.validate_spec(s)
        self.assertTrue(any("D103" in x and "velocity_clamp" in x for x in errs), errs)
        s = self.spec(sim_limits={"estop_latch": True})
        self.assertTrue(any("D103" in x for x in ts.validate_spec(s)[0]))
        s = self.spec()
        s["controls_layer"]["joint_limit_margin_deg"] = 3     # allowed: the controls layer owns every bound
        self.assertEqual(ts.validate_spec(s)[0], [])

    def test_seed_separation_enforced(self):
        s = self.spec()
        s["seeds"]["train_stream"] = [979990, 980010]
        errs, _ = ts.validate_spec(s)
        self.assertTrue(any("Amendment 26" in x and "train_stream" in x for x in errs), errs)
        s = self.spec()
        s["seeds"]["gate"] = [20000, 20100]                    # spec gate inside its own dev stream
        self.assertTrue(any("Amendment 26" in x and "dev" in x for x in ts.validate_spec(s)[0]))
        s = self.spec()
        s["seeds"]["eval_stream"] = [982050, 982060]          # the T1350 held-out stream is always protected
        self.assertTrue(any("Amendment 26" in x for x in ts.validate_spec(s)[0]))
        r = subprocess.run([sys.executable, "-m", "nets.train_skill", "--validate", self._write(s)], cwd=REPO, env=ENV,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Amendment 26", r.stdout)

    def _write(self, spec):
        p = os.path.join(self.tmp, "spec.json")
        with open(p, "w") as f:
            json.dump(spec, f)
        return p

    def test_evidence_class_consistency(self):
        s = ts.scaffold_spec("r6a-x", "standin-3axis-paddle", "mujoco")
        s["evidence_class"] = "LAB_ARM_PHYSX_960HZ"
        self.assertTrue(any(x.startswith("evidence") for x in ts.validate_spec(s)[0]))
        s = ts.scaffold_spec("r6a-x", "standin-3axis-paddle", "mujoco")
        s["debug_only"] = False
        self.assertTrue(any("debug_only" in x for x in ts.validate_spec(s)[0]))
        s = ts.scaffold_spec("r6a-x", "standin-3axis-paddle", "physx-960")
        self.assertEqual(s["evidence_class"], "STANDIN_3AXIS_STAGE", "a stand-in is never PhysX 960 Hz")
        s = self.spec()
        s["student"]["tick_hz"] = 480
        self.assertTrue(any(x.startswith("abi") for x in ts.validate_spec(s)[0]))
        s = ts.scaffold_spec("r1-x", "lab-arm-6dof-blocker", "mujoco")
        self.assertEqual(s["evidence_class"], "LAB_ARM_MUJOCO")

    def test_smoke_cycle_end_to_end(self):
        spec, res, info = ts.smoke(os.path.join(self.tmp, "a"))
        _, _, again = ts.smoke(os.path.join(self.tmp, "b"))
        self.assertEqual(info["weights_sha256"], again["weights_sha256"], "deterministic")
        self.assertGreater(info["credit"], 0.0)
        self.assertEqual(info["teacher"], 1.0)
        fd = os.path.join(self.tmp, "factory")
        shutil.copytree(FACTORY, fd)
        e = ts.register(spec, res, fd)
        self.assertNotIn("NETS_FACTORY_DIR", os.environ, "register restores the environment")
        reg = R.load_registry(os.path.join(fd, "REGISTRY.json"))
        self.assertEqual(R.validate(reg, SCHEMA), [])
        self.assertEqual(len(reg["entries"]), len(ENTRIES) + 1)
        self.assertEqual(reg["aggregate"]["total_entries"], len(ENTRIES) + 1)
        self.assertTrue(os.path.getsize(os.path.join(fd, e["card"])) > 1000)
        with open(os.path.join(fd, "REGISTRY.md")) as f:
            self.assertIn(e["card"], f.read())
        self.assertNotIn(e["net_id"], {x["net_id"] for x in sel.candidates(reg)}, "toy never production")
        with self.assertRaises(ValueError):
            ts.register(spec, res, fd)                          # duplicate
        res2 = dict(res, net_id="r0smoke-s9", claim_status="accepted",
                    judge=dict(res["judge"], frames=dict(status="not on disk", detail="")))
        with self.assertRaises(ValueError):
            ts.register(spec, res2, fd)                         # accepted without all three checks

    def test_register_standin_forced_debug_only(self):
        spec, res, _ = ts.smoke(os.path.join(self.tmp, "a"))
        spec = ts.scaffold_spec("r6a-standin-wall-rally", "standin-3axis-paddle", "mujoco")
        spec["handoff"].update(preconditions="ball rebounding", exit_conditions="cap")
        res = dict(res, net_id="r6atoy-s0", eligible=True, claim_status="accepted",
                   skill_card="cards/r6a-wall-rally-standin.md")
        e = ts.build_entry(spec, res)
        self.assertTrue(e["debug_only"])
        self.assertFalse(e["production_selectable"])
        self.assertEqual(e["claim_status"], "debug-only")
        self.assertIn(R.STANDIN_BANNER, cardmod.render(e))

    def test_smoke_cli(self):
        r = run("nets.train_skill", "--smoke", "--out", self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
