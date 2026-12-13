"""D99 note 4: the touch wire grafted onto an evolved library package (scripts/jltouch.py) and the driver's step
(scripts/lineages.py Driver.touch_graft): an era-2 exam's seed is the boundary's chosen library + the graft; no graft,
no freeze (BLOCKED, LAST.md, an event); an Era-1 exam's seed is untouched.

    timeout 600 python3 -m unittest scripts.tests.test_jltouch
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_lineages as TL  # noqa: E402 - the fake world (installs the kill guard)
import test_seed_override as SO  # noqa: E402

L, REPO = TL.L, TL.REPO
sys.path.insert(0, str(REPO / "scripts"))
import jltouch as T  # noqa: E402

BRIDGE = '''import json


def handle(sup, text: str) -> str:
    return json.dumps(call(sup, json.loads(text)))


def call(sup, req: dict) -> dict:
    op = str(req.get("op", ""))
    fn = _OPS.get(op)
    if fn is None:
        return {"kind": "error", "reason": f"unknown request {op}"}
    return fn(sup, sup.stask, req)


_OPS = {}
'''
HYBRID = Path("/data/jane-hegemon/libs/jl-seed-083a1035-hybrid-rs")


class Bridge(unittest.TestCase):
    def test_the_route_goes_right_after_the_op_line(self):
        out = T.bridge_grafted(BRIDGE)
        self.assertIn(T.CALL_ANCHOR + T.BRIDGE_LINES + "    fn = _OPS.get(op)\n", out)
        self.assertEqual(out.replace(T.BRIDGE_LINES, ""), BRIDGE)
        ns: dict = {}
        exec(compile(out, "bridge.py", "exec"), ns)   # noqa: S102 - the grafted text, run on fakes
        sup = type("Sup", (), {"stask": None})()
        self.assertEqual(ns["call"](sup, {"op": "zero_wrist", "arm": "left"}),
                         {"kind": "zero_wrist", "ok": False, "reason": "no wrist reading"})
        sup.touch = type("Touch", (), {"call": staticmethod(lambda req: {"kind": req["op"], "ok": True})})()
        self.assertEqual(ns["call"](sup, {"op": "spiral_search", "arm": "left", "axis": [0, 0, -1]}),
                         {"kind": "spiral_search", "ok": True})
        self.assertEqual(ns["call"](sup, {"op": "touch"})["kind"], "error")

    def test_refused_without_the_anchor_or_twice(self):
        for text, why in ((BRIDGE.replace("def call(sup, req: dict) -> dict:", "def call(sup, req):"), "0 `def call"),
                          (BRIDGE + "\n" + BRIDGE, "2 `def call"),
                          (BRIDGE.replace('    op = str(req.get("op", ""))\n', '    op = req["op"]\n'), "does not open"),
                          (T.bridge_grafted(BRIDGE), "already routes")):
            with self.assertRaises(T.Refused) as c:
                T.bridge_grafted(text)
            self.assertIn(why, str(c.exception))


def fake_package(d: Path, bridge: str = BRIDGE, core: str = "pub mod a;\n") -> Path:
    (d / "library").mkdir(parents=True)
    (d / "rust" / "jl-core" / "src").mkdir(parents=True)
    (d / "models").mkdir()
    (d / "library" / "__init__.py").write_text("")
    (d / "library" / "bridge.py").write_text(bridge)
    (d / "rust" / "Cargo.toml").write_text("[workspace]\nmembers = [\"jl-core\"]\n")
    (d / "rust" / "jl-core" / "src" / "lib.rs").write_text(core)
    (d / "models" / "hand.json").write_text("{}\n")
    return d


MINI_PATCH = """--- a/jl-core/src/lib.rs
+++ b/jl-core/src/lib.rs
@@ -1 +1,2 @@
 pub mod a;
+pub mod touch;
--- /dev/null
+++ b/jl-core/src/touch.rs
@@ -0,0 +1 @@
+//! touch
"""


class Graft(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jltouch-"))
        self.patch_file = self.tmp / "wire.patch"
        self.patch_file.write_text(MINI_PATCH)
        self.p = mock.patch.object(T, "PATCH", self.patch_file)
        self.p.start()
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        (self.logs / "calls.jsonl").write_text("{}\n")
        self.gates: list = []

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gate(self, lib, logs, exam_file, work, log_to):
        self.gates.append((Path(lib), json.loads(Path(exam_file).read_text())["night"]["library"]))
        (Path(lib) / "library" / "build.json").write_text(json.dumps({"fake": True}))
        return {"ok": True, "failed": None, "text": "code checks passed (fake)"}

    def run_graft(self, seed, out, **kw):
        manifest = {"module": "jane_lib", "sha256": "ab" * 32, "bytes": 1}
        with mock.patch.object(T.S, "refuse_veil"), mock.patch.object(T.S, "refuse_drift"), \
                mock.patch("night.jlbuild.check_manifest", return_value=manifest):
            return T.graft(seed, out, self.logs, gate_fn=self.gate, **kw)

    def test_the_wire_is_grafted_gated_and_recorded_the_seed_untouched(self):
        seed = fake_package(self.tmp / "seed")
        before = L.files_sha_full(seed)
        self.assertEqual(T.check(seed), {"seed": str(seed.resolve()), "ok": True, "present": False, "problems": []})
        out = self.tmp / "libs" / "jl-touch-x"
        m = self.run_graft(seed, out)
        self.assertEqual(L.files_sha_full(seed), before)
        self.assertTrue((out / T.MARK).is_file())
        self.assertIn("pub mod touch;", (out / "rust/jl-core/src/lib.rs").read_text())
        self.assertIn("sup.touch.call", (out / "library/bridge.py").read_text())
        self.assertEqual(T.has_wire(out), {"rust": True, "bridge": True})
        self.assertEqual(len(self.gates), 1)
        self.assertEqual(self.gates[0][1]["clippy"], "max-1")
        man = json.loads(out.with_name("jl-touch-x.json").read_text())
        self.assertEqual(man["format"], T.FORMAT)
        self.assertEqual(man["base"]["library_sha256"], before)
        self.assertEqual(man["library_sha256"], L.files_sha_full(out))
        self.assertEqual(man["wire"]["patched"], ["jl-core/src/lib.rs", "jl-core/src/touch.rs"])
        self.assertFalse(man["ok"])   # not box-verified
        self.assertIn("not box-verified", man["note"])
        self.assertEqual(m["library_sha"], man["library_sha"])
        # a package that carries the wire needs none
        self.assertEqual(T.check(out)["present"], True)
        self.assertTrue(self.run_graft(out, self.tmp / "libs" / "again")["present"])
        self.assertFalse((self.tmp / "libs" / "again").exists())
        with self.assertRaises(T.Refused):
            self.run_graft(seed, out)   # exists: --force only

    def test_refused_when_the_patch_or_the_bridge_does_not_apply(self):
        seed = fake_package(self.tmp / "seed", core="pub mod b;\n")
        c = T.check(seed)
        self.assertFalse(c["ok"])
        self.assertIn("does not apply", c["problems"][0])
        with self.assertRaises(T.Refused) as e:
            self.run_graft(seed, self.tmp / "out")
        self.assertIn("the wire patch does not apply", str(e.exception))
        seed2 = fake_package(self.tmp / "seed2", bridge=BRIDGE.replace('    op = str(req.get("op", ""))\n', ""))
        with self.assertRaises(T.Refused) as e:
            self.run_graft(seed2, self.tmp / "out2")
        self.assertIn("call() does not open", str(e.exception))
        self.assertEqual(self.gates, [])
        self.assertFalse((self.tmp / "out").exists() or (self.tmp / "out2").exists())
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".jltouch")], [])

    def test_the_gate_refusing_is_a_refusal(self):
        seed = fake_package(self.tmp / "seed")
        with mock.patch.object(self, "gate", return_value={"ok": False, "failed": "clippy", "text": "2 findings"}), \
                self.assertRaises(T.Refused) as e:
            self.run_graft(seed, self.tmp / "out")
        self.assertIn("clippy: 2 findings", str(e.exception))
        self.assertFalse((self.tmp / "out").exists())

    def test_identity_compares_every_answer(self):
        a = {"answers": [[0, "monitor", {"p": 0.5}], [1, "decide", None], [1, "default_decide", {"action": "GIVE_UP"}]],
             "rows": 2, "rows_with_wrist": 2}
        self.assertEqual(T.compare(a, json.loads(json.dumps(a)))["identical"], 3)
        self.assertTrue(T.compare(a, a)["ok"])
        b = json.loads(json.dumps(a))
        b["answers"][1][2] = {"action": "REGRASP"}
        c = T.compare(a, b)
        self.assertFalse(c["ok"])
        self.assertEqual((c["identical"], c["differ"], c["by_kind"]["decide"]), (2, 1, [0, 1]))
        self.assertFalse(T.compare({"answers": []}, {"answers": []})["ok"])

    @unittest.skipUnless((HYBRID / "rust" / "jl-core").is_dir(), "the hybrid-rs-2 package is not on this machine")
    def test_the_real_wire_applies_to_jane_lib_083a1035(self):
        self.p.stop()
        try:
            with tempfile.TemporaryDirectory() as t:
                rust = Path(t) / "rust"
                for c in ("jl-core", "jl-py"):
                    shutil.copytree(HYBRID / "rust" / c, rust / c)
                out = T.apply_patch(rust, dry=True)
            self.assertIn("jl-core/src/touch.rs", out)
            self.assertIn("jl-py/src/conv.rs", out)
            T.bridge_grafted((HYBRID / "library" / "bridge.py").read_text())
        finally:
            self.p.start()


class DriverHook(TL.World_):
    """The boundary into an era-2 exam (lineage 3 here): the seed library is grafted (scripts/jltouch.py, faked as
    the driver's command), reused when already grafted, used as is when it carries the wire; a failed graft blocks."""

    # test_seed_override's helpers (not its tests)
    end2, write_override, events3, boundary = (SO.Override.end2, SO.Override.write_override, SO.Override.events3,
                                               SO.Override.boundary)

    def setUp(self):
        super().setUp()
        self.rlib = SO.rust_lib(self.tmp / "libs" / "jl-seed-x")
        pd = self.tmp / "patch"
        pd.mkdir()
        (pd / "SKILL.md").write_text(SO.RUST_SKILL)
        (pd / "recipe.json").write_text(SO.RUST_RECIPE)
        self.patch_files = {"skills/crystallizer/SKILL.md": str(pd / "SKILL.md"),
                            "skills/crystallizer/recipe.json": str(pd / "recipe.json")}
        (self.rlib / "library" / "bridge.py").write_text(BRIDGE)
        self.grafts: list = []
        self.graft_ok = True
        real_sh = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if len(cmd) > 2 and str(cmd[1]).endswith("jltouch.py") and cmd[2] == "graft":
                return self.fake_graft(cmd)
            return real_sh(cmd, timeout, cwd, env, mutating)

        self.w.sh = sh

    def fake_graft(self, cmd):
        a = dict(zip(cmd[3::2], cmd[4::2]))
        self.grafts.append(a)
        if not self.graft_ok:
            return subprocess.CompletedProcess(cmd, 3, "", "REFUSED: the wire patch does not apply to this rust/ tree: "
                                                           "1 out of 2 hunks FAILED -- jl-py/src/conv.rs")
        seed, out = Path(a["--seed"]), Path(a["--out"])
        shutil.copytree(seed, out)
        (out / T.MARK).write_text("//! touch\n")
        bp = out / "library" / "bridge.py"
        bp.write_text(T.bridge_grafted(bp.read_text()))
        exam = json.loads(Path(a["--exam"]).read_text())
        man = {"format": T.FORMAT, "base": {"dir": str(seed), "library_sha256": L.files_sha_full(seed)},
               "library_sha": L.files_sha_full(out)[:8], "library_sha256": L.files_sha_full(out),
               "build_id": "touch-fake", "gate": {"ok": True}, "ok": False, "exam_era": exam.get("era")}
        out.with_name(out.name + ".json").write_text(json.dumps(man))
        return subprocess.CompletedProcess(cmd, 0, "{}", "")

    def exam3_era(self, era=2):
        repo = self.tmp / "hegemon-wt"
        if not repo.exists():
            TL.git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        else:   # the driver may have pushed since (the boundary's commits)
            TL.git(repo, "pull", "-q", "--rebase", "origin", "main")
        e = {**TL.EXAM2, "heldout_tokens_file": "", "_doc": "lineage 3 (test): Rust nights, era 2",
             "night": {"library": {"lang": "rust"}}}
        if era:
            e["era"] = era
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps(e, indent=1) + "\n")
        TL.git(repo, "add", "-A")
        TL.git(repo, "commit", "-q", "-m", "hand-written lineage-3 exam")
        TL.git(repo, "push", "-q", "origin", "HEAD:main")
        return e

    def test_an_era2_seed_is_the_chosen_library_plus_the_graft(self):
        self.exam3_era(2)
        self.write_override()
        base = L.files_sha_full(self.rlib)
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        self.assertEqual(len(self.grafts), 1)
        out = self.libs / f"jl-touch-{base[:8]}"
        self.assertEqual(self.grafts[0]["--seed"], str(self.rlib))
        self.assertEqual(self.grafts[0]["--out"], str(out))
        r3 = self.runs / "lineage-3"
        seed = json.loads((r3 / "seed-library.json").read_text())
        self.assertEqual(seed["library"], str(out))
        self.assertEqual(L.files_sha(r3 / "seed-library"), L.files_sha(out))
        self.assertTrue((r3 / "seed-library" / T.MARK).is_file())
        self.assertEqual(seed["touch"]["base_sha"], base[:8])
        self.assertFalse(seed["touch"]["verified"])
        self.assertIn("touch wire grafted onto", seed["desc"])
        self.assertTrue(seed["label"].endswith("+ touch wire"))
        self.assertEqual(seed["basis"]["touch"], T.WIRE_SHA[:12])
        self.assertIn("TOUCH: lineage 3's seed", self.last_md())
        self.assertIn("jltouch.py verify", self.last_md())
        st = json.loads((self.tmp / "driver" / "touch-graft-lineage-3.json").read_text())
        self.assertEqual(st["status"], "gate-only")
        self.assertTrue(any("D99 note 4" in e.get("summary", "") for e in self.events3()))
        self.assertTrue(self.starts())

    def test_a_verified_graft_is_reused_and_leaves_last_md_quiet(self):
        self.exam3_era(2)
        self.write_override()
        base = L.files_sha_full(self.rlib)
        out = self.libs / f"jl-touch-{base[:8]}"
        self.fake_graft(["python3", "jltouch.py", "graft", "--seed", str(self.rlib), "--out", str(out), "--exam",
                         str(self.write_exam_file())])
        mp = out.with_name(out.name + ".json")
        man = json.loads(mp.read_text())
        man.update(ok=True, box={"name": "jh-box"}, identity={"ok": True, "logs": {
            "x": {"as_logged": {"identical": 10, "n": 10}, "with_wrist_keys": {"identical": 10, "n": 10}}}})
        mp.write_text(json.dumps(man))
        self.grafts.clear()
        self.boundary()
        self.assertEqual(self.grafts, [])
        seed = json.loads((self.runs / "lineage-3" / "seed-library.json").read_text())
        self.assertEqual(seed["library"], str(out))
        self.assertTrue(seed["touch"]["verified"] and seed["touch"]["reused"])
        self.assertIn("identity 20/20 answers identical", seed["desc"])
        self.assertNotIn("TOUCH:", self.last_md())

    def write_exam_file(self) -> Path:
        p = self.tmp / "exam3.json"
        p.write_text(json.dumps({"era": 2}))
        return p

    def test_no_graft_no_era2_freeze(self):
        self.exam3_era(2)
        self.write_override()
        self.graft_ok = False
        self.boundary()
        last = self.last_md()
        self.assertTrue(last.startswith("BLOCKED: lineage 3's exam is era 2 (D99 note 4)"), last)
        self.assertIn("hunks FAILED -- jl-py/src/conv.rs", last)
        self.assertIn("No Era-2 freeze without it", last)
        self.assertFalse([c for c in self.w.calls if c[0] == "freeze"])
        self.assertFalse(self.starts())
        self.assertTrue(any(e.get("event") == "seed-blocked" for e in self.events3()))
        st = json.loads((self.tmp / "driver" / "touch-graft-lineage-3.json").read_text())
        self.assertEqual(st["status"], "failed")
        self.assertIn("TOUCH:", last)

    def test_a_library_with_the_wire_is_used_as_is(self):
        self.exam3_era(2)
        (self.rlib / T.MARK).write_text("//! touch\n")
        bp = self.rlib / "library" / "bridge.py"
        bp.write_text(T.bridge_grafted(bp.read_text()))
        bj = self.rlib / "library" / "build.json"
        bj.write_text(json.dumps({**json.loads(bj.read_text()), "sources_sha256": SO.JL.sources_sha(self.rlib / "rust")}))
        self.write_override()
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        self.assertEqual(self.grafts, [])
        seed = json.loads((self.runs / "lineage-3" / "seed-library.json").read_text())
        self.assertEqual(seed["library"], str(self.rlib))
        self.assertTrue(seed["touch"]["present"])

    def test_era_added_after_the_seed_step_is_caught_at_the_start(self):
        """The freeze hashes an exam that gained `era: 2` after the seed step: the start decides the seed again, and
        the seed becomes the graft."""
        self.exam3_era(None)
        self.write_override()
        real_freeze = self.w.freeze

        def freeze(n, env, log):
            self.exam3_era(2)
            TL.git(self.live, "pull", "-q", "--ff-only", "origin", "main")
            return real_freeze(n, env, log)
        self.w.freeze = freeze
        self.boundary()
        self.assertFalse(self.last_md().startswith("BLOCKED"), self.last_md())
        self.assertEqual(len(self.grafts), 1)
        r3 = self.runs / "lineage-3"
        self.assertTrue((r3 / "seed-library" / T.MARK).is_file())
        self.assertEqual(self.driver_json(3)["seed"]["touch"]["base_sha"], L.files_sha_full(self.rlib)[:8])
        notes = [e for e in self.events3() if e["event"] == "note" and "era 2 without the touch wire" in
                 e.get("summary", "")]
        self.assertEqual(len(notes), 1)
        self.assertEqual(len(self.starts()), 1)

    def test_an_era1_exam_is_untouched(self):
        self.exam3_era(None)
        self.write_override()
        self.boundary()
        self.assertEqual(self.grafts, [])
        seed = json.loads((self.runs / "lineage-3" / "seed-library.json").read_text())
        self.assertEqual(seed["library"], str(self.rlib))
        self.assertNotIn("touch", seed)
        self.assertNotIn("touch", seed["basis"])
        self.assertFalse((self.tmp / "driver" / "touch-graft-lineage-3.json").exists())
        self.assertNotIn("TOUCH", self.last_md())


if __name__ == "__main__":
    unittest.main()
