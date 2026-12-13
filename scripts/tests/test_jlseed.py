"""scripts/jlseed.py on a fake jane-lib repo (real git, a fake gate and box): layout per library, the exclusions, the
checker by sha256, the Veil refusal (with the reason), the manifest, refusal on a failed gate, and the override the
lineage driver accepts.

    timeout 300 python3 -m unittest scripts.tests.test_jlseed
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import testguard  # noqa: E402

testguard.install()
spec = importlib.util.spec_from_file_location("jlseed", REPO / "scripts/jlseed.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
from night import jlbuild as JL  # noqa: E402

GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
       "GIT_TERMINAL_PROMPT": "0"}
BACKBONE = b"fake backbone weights"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, **GIT}).stdout


def fake_jane_lib(d: Path, test_dir: str = "fixtures") -> str:
    """A jane-lib-shaped repo; returns the commit sha."""
    from night.tests.test_jl import JANE_LIB_LINTS
    files = {
        "Cargo.toml": "[workspace]\nmembers = [\"jl-core\", \"jl-py\"]\n\n" + JANE_LIB_LINTS,
        "Cargo.lock": "# lock\nversion = 4\n",
        "clippy.toml": JL.CLIPPY_PROFILES["max-1"]["clippy_toml"],
        "rust-toolchain.toml": "[toolchain]\nchannel = \"1.99.0\"\n",
        "README.md": "# jane-lib\n",
        "CLAUDE.md": "# notes for the repo's developers\n",
        ".gitignore": "target/\n",
        ".woodpecker/ci.yaml": "steps: []\n",
        "jl-core/Cargo.toml": "[package]\nname = \"jl-core\"\n",
        "jl-core/src/lib.rs": "//! core\npub fn x() {}\n",
        "jl-py/Cargo.toml": "[package]\nname = \"jl-py\"\n[lib]\nname = \"jane_lib\"\n",
        "jl-py/src/lib.rs": "//! shim\n",
        f"jl-skills/tests/{test_dir}/cases.json": "[]\n",
        "jl-skills/tests/geometry.rs": f"// reads tests/{test_dir}/cases.json\nfn main() {{}}\n",
        "jl-r1/package/r1.py": "def make(sup):\n    return None\n",
        "jl-r1/package/assemble.py": f"BACKBONE_SHA256 = \"{hashlib.sha256(BACKBONE).hexdigest()}\"\n",
        "python/bridge.py": "def handle(sup, text):\n    return text\n",
        "python/package/generic_rs.py": "from . import bridge, jane_lib\n\n\ndef make(sup):\n    return None\n",
        "python/package/hybrid_rs.py": "from . import bridge, jane_lib\n\n\ndef make(sup):\n    return sup.task\n",
        "python/package/test_library.py": "def test_x():\n    pass\n",
        "python/jl_generic/__init__.py": "",
        "models/hand_r1.json": "{\"coef\": [], \"intercept\": 0.0}\n",
        "ops/fetch-backbone.py": f"OUT_SHA256 = \"{hashlib.sha256(BACKBONE).hexdigest()}\"\n",
        "ops/ci.sh": "echo ci\n",
        "tools/export_backbone.py": "pass\n",
        "docs/design-generic.md": "# design\n",
        "scripts/x.sh": "true\n",
    }
    for rel, text in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    if not (d / ".git").exists():
        git(d, "init", "-q", "-b", "main")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "jane-lib")
    return git(d, "rev-parse", "HEAD").strip()


def fake_gate(ok: bool = True, module: str = "jane_lib"):
    """A stand-in for jlbuild stage + gate --install: writes the module and build.json the way install_artifact does."""
    calls = []

    def g(lib: Path, logs: Path, exam_file: Path, work: Path, log_to: Path) -> dict:
        calls.append({"lib": str(lib), "logs": str(logs), "work": str(work), "exam": json.loads(exam_file.read_text())})
        if not ok:
            return {"ok": False, "failed": "clippy", "text": "the code does not pass the lab's code checks: 3 finding(s)"}
        so = lib / "library" / f"{module}.abi3.so"
        so.write_bytes(b"\x7fELF built " + lib.name.encode())
        key = JL.check_key({"lang": "rust"})
        res = {"ok": True, "module": module, "artifact": str(so), "glibc_max": "2.28",
               "sources_sha256": JL.sources_sha(lib / "rust"),
               "steps": [{"step": s, "ok": True, "wall_s": 1.0} for s in ("build", "clippy", "replay")],
               "replay": {"ok": True, "summary": "all 10 logged questions answered in shape", "points": 10,
                          "ms": {"p95": 1.0}}}
        tmp = lib / "built.so"
        shutil.copyfile(so, tmp)
        so.unlink()
        res["artifact"] = str(tmp)
        JL.install_artifact(lib, res, key)
        tmp.unlink()
        return {**res, "rc": 0, "runtime": "/data/floor/rt/rust-x", "stage_s": 1.0, "gate_s": 2.0}
    g.calls = calls
    return g


class JLSeed(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-jlseed-"))
        self.repo = self.tmp / "jane-lib"
        self.repo.mkdir()
        self.sha = fake_jane_lib(self.repo)
        self.backbone = self.tmp / "resnet18.safetensors"
        self.backbone.write_bytes(BACKBONE)
        self.logs = self.tmp / "shiftlogs"
        self.logs.mkdir()
        (self.logs / "calls.jsonl").write_text("{}\n")
        self.out = self.tmp / "libs"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, library="generic-rs", **kw):
        kw.setdefault("gate_fn", fake_gate())
        return S.build(self.repo, self.sha, library, self.out, self.logs, None, self.backbone, fetch=False, **kw)

    def test_generic_rs_layout_manifest_and_patch(self):
        g = fake_gate()
        m = self.build(gate_fn=g)
        d = Path(m["dir"])
        self.assertEqual(d.name, f"jl-seed-{self.sha[:8]}-generic-rs")
        self.assertEqual(sorted(p.name for p in (d / "library").iterdir()),
                         ["__init__.py", "bridge.py", "build.json", "jane_lib.abi3.so", "r1.py", "test_library.py"])
        self.assertEqual((d / "library/r1.py").read_text(), (self.repo / "python/package/generic_rs.py").read_text())
        self.assertEqual(sorted(p.name for p in (d / "models").iterdir()), ["hand.json", "resnet18.safetensors"])
        self.assertEqual(m["checkpoints"]["models/resnet18.safetensors"], hashlib.sha256(BACKBONE).hexdigest())
        top = sorted(p.name for p in (d / "rust").iterdir())
        self.assertEqual(top, ["Cargo.lock", "Cargo.toml", "README.md", "clippy.toml", "jl-core", "jl-py", "jl-r1",
                               "jl-skills", "rust-toolchain.toml"])
        for gone in ("ops", "tools", "python", "docs", "scripts", "models", "CLAUDE.md", ".woodpecker", ".gitignore"):
            self.assertIn(gone, m["excluded_from_rust"])
        # the manifest: jane-lib sha, choice, build id, module sha256, checkpoints, gate results
        self.assertEqual(m["jane_lib"]["sha"], self.sha)
        self.assertFalse(m["jane_lib"]["on_origin"])          # a local commit: said so
        self.assertIn("not on origin/main", m["note"])
        self.assertEqual(m["library"], "generic-rs")
        so = d / "library/jane_lib.abi3.so"
        self.assertEqual(m["module"]["sha256"], hashlib.sha256(so.read_bytes()).hexdigest())
        self.assertEqual(m["build_id"], f"generic-rs-{self.sha[:8]}-{m['module']['sha256'][:12]}")
        self.assertTrue(m["gate"]["ok"])
        self.assertEqual(m["library_sha"], S.files_sha_full(d)[:8])
        self.assertTrue(m["ok"])
        self.assertEqual(json.loads(Path(str(d) + ".json").read_text())["build_id"], m["build_id"])
        JL.check_manifest(d, JL.check_key({"lang": "rust"}))
        # the harness patch: the Rust crystallizer skill, next to the library (never inside it)
        hd = Path(str(d) + ".harness")
        self.assertTrue(JL.is_rust_skill((hd / "skills/crystallizer/SKILL.md").read_text()))
        self.assertEqual((hd / "skills/crystallizer/recipe.json").read_text(),
                         (REPO / "jane/skills/crystallizer/rust/recipe.json").read_text())
        # the gate ran on the assembled dir, the train logs, a sandbox dir without Veil words
        self.assertEqual(g.calls[0]["logs"], str(self.logs))
        self.assertEqual(g.calls[0]["exam"]["night"]["library"]["lang"], "rust")
        self.assertNotIn("seed", g.calls[0]["work"])
        self.assertFalse([p for p in self.out.iterdir() if p.name.startswith(".jlseed-")])   # no temp dir left

    def test_r1_rs_layout(self):
        m = self.build("r1-rs")
        d = Path(m["dir"])
        self.assertEqual(sorted(p.name for p in (d / "library").iterdir()),
                         ["__init__.py", "build.json", "jane_lib.abi3.so", "r1.py"])
        self.assertEqual((d / "library/r1.py").read_text(), (self.repo / "jl-r1/package/r1.py").read_text())
        self.assertEqual(sorted(p.name for p in (d / "models").iterdir()), ["hand_r1.json", "resnet18.safetensors"])

    def test_hybrid_rs_layout(self):
        """D78: the hybrid loader in the supervisor's slot, generic-rs's bridge and test, the head under both names."""
        m = self.build("hybrid-rs")
        d = Path(m["dir"])
        self.assertEqual(d.name, f"jl-seed-{self.sha[:8]}-hybrid-rs")
        self.assertEqual(sorted(p.name for p in (d / "library").iterdir()),
                         ["__init__.py", "bridge.py", "build.json", "jane_lib.abi3.so", "r1.py", "test_library.py"])
        self.assertEqual((d / "library/r1.py").read_text(), (self.repo / "python/package/hybrid_rs.py").read_text())
        self.assertEqual((d / "library/bridge.py").read_text(), (self.repo / "python/bridge.py").read_text())
        self.assertEqual(sorted(p.name for p in (d / "models").iterdir()),
                         ["hand.json", "hand_r1.json", "resnet18.safetensors"])
        self.assertEqual((d / "models/hand.json").read_bytes(), (self.repo / "models/hand_r1.json").read_bytes())
        self.assertEqual((d / "models/hand_r1.json").read_bytes(), (self.repo / "models/hand_r1.json").read_bytes())
        self.assertEqual(m["checkpoints"]["models/hand.json"], m["checkpoints"]["models/hand_r1.json"])
        self.assertEqual(m["loaders"]["library/r1.py"], "python/package/hybrid_rs.py")
        self.assertEqual(m["library"], "hybrid-rs")
        self.assertEqual(m["build_id"], f"hybrid-rs-{self.sha[:8]}-{m['module']['sha256'][:12]}")
        self.assertTrue(m["ok"])
        JL.check_manifest(d, JL.check_key({"lang": "rust"}))

    def test_hybrid_rs_needs_the_hybrid_loader(self):
        (self.repo / "python/package/hybrid_rs.py").unlink()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "no hybrid loader")
        self.sha = git(self.repo, "rev-parse", "HEAD").strip()
        g = fake_gate()
        with self.assertRaises(S.Refused) as cm:
            self.build("hybrid-rs", gate_fn=g)
        self.assertIn("python/package/hybrid_rs.py (the hybrid-rs loader)", str(cm.exception))
        self.assertEqual(g.calls, [])
        self.build("generic-rs")   # the other libraries of the same commit still build

    def test_veil_refusal_names_the_file_and_word(self):
        shutil.rmtree(self.repo / "jl-skills/tests/fixtures")
        self.sha = fake_jane_lib(self.repo, test_dir="data")
        (self.repo / "jl-skills/tests/geometry.rs").write_text(
            "fn p() -> &'static str { \"jl-skills/tests/data/cases.json\" }\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "a Veil word")
        self.sha = git(self.repo, "rev-parse", "HEAD").strip()
        g = fake_gate()
        with self.assertRaises(S.Refused) as cm:
            self.build(gate_fn=g)
        msg = str(cm.exception)
        self.assertIn("fails the Veil runtime preparation", msg)
        self.assertIn("rust/jl-skills/tests/geometry.rs: /data/", msg)
        self.assertEqual(g.calls, [])                       # refused before any build
        self.assertFalse(list(self.out.glob("jl-seed-*")))
        r = S.check(self.repo, self.sha, "generic-rs", self.backbone, fetch=False)
        self.assertFalse(r["ok"])
        self.assertEqual(r["problems"], {"rust/jl-skills/tests/geometry.rs": ["/data/"]})

    def test_lint_drift_is_refused(self):
        (self.repo / "clippy.toml").write_text(JL.CLIPPY_PROFILES["max-1"]["clippy_toml"].replace(
            '"jl_core::Metres"', '"Metres", "jl_core::Metres"'))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "a bare name")
        self.sha = git(self.repo, "rev-parse", "HEAD").strip()
        g = fake_gate()
        with self.assertRaises(S.Refused) as cm:
            self.build(gate_fn=g)
        self.assertIn("drift from the lab's clippy profile max-1", str(cm.exception))
        self.assertIn("arithmetic-side-effects-allowed", str(cm.exception))
        self.assertEqual(g.calls, [])
        r = S.check(self.repo, self.sha, "generic-rs", self.backbone, fetch=False)
        self.assertFalse(r["ok"])
        self.assertEqual(r["problems"], {})
        self.assertEqual(len(r["lint_drift"]), 1)

    def test_backbone_sha_must_match_the_pin(self):
        self.backbone.write_bytes(b"other weights")
        with self.assertRaises(S.Refused) as cm:
            self.build()
        self.assertIn("the jane-lib commit pins", str(cm.exception))

    def test_failed_gate_is_refused_and_leaves_nothing(self):
        with self.assertRaises(S.Refused) as cm:
            self.build(gate_fn=fake_gate(ok=False))
        self.assertIn("code gate refused", str(cm.exception))
        self.assertIn("clippy", str(cm.exception))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_existing_seed_needs_force(self):
        self.build()
        with self.assertRaises(S.Refused):
            self.build()
        self.build(force=True)

    def test_box_check_failure_marks_the_seed_not_ok(self):
        m = self.build(box="i-0123", verify_fn=lambda d, b, logs, key: {"box": b, "ok": False, "import": "boom"})
        self.assertFalse(m["ok"])
        with self.assertRaises(S.Refused):
            S.override(4, Path(m["dir"]), "hegemon", driver_dir=self.tmp / "driver")
        m = self.build(box="i-0123", force=True,
                       verify_fn=lambda d, b, logs, key: {"box": b, "ok": True, "type": "c7a.xlarge"})
        self.assertTrue(m["ok"])

    def test_override_is_what_the_driver_accepts(self):
        m = self.build()
        p = S.override(4, Path(m["dir"]), "hegemon", driver_dir=self.tmp / "driver")
        self.assertEqual(p.name, "seed-override-lineage-4.json")
        doc = json.loads(p.read_text())
        L = S.lineages_module()
        self.assertEqual(set(doc), L.OVERRIDE_FIELDS)
        self.assertEqual(doc["requires_exam_key"], "night.library")
        self.assertTrue(L.files_sha_full(Path(doc["library"])).startswith(doc["library_sha"]))
        self.assertIsNone(L.rust_library_problem(Path(doc["library"])))
        self.assertTrue(L.is_rust_skill(Path(doc["harness_patch"]["skills/crystallizer/SKILL.md"]).read_text()))
        self.assertIn(m["build_id"], doc["desc"])
        # the driver's own check, in its fake world: used with the key, ignored without it
        drv = L.Driver(L.World(dry=True, out=lambda s: None))
        L.DRIVER_DIR, saved = self.tmp / "driver", L.DRIVER_DIR
        try:
            ok = drv.read_override(4, {"night": {"library": {"lang": "rust"}}})
            self.assertTrue(ok["use"], ok["reasons"])
            no = drv.read_override(4, {"night": {}})
            self.assertFalse(no["use"])
            # a library changed after the build: refused by jlseed and by the driver
            (Path(doc["library"]) / "models/hand.json").write_text("{}\n")
            self.assertFalse(drv.read_override(4, {"night": {"library": {"lang": "rust"}}})["use"])
            with self.assertRaises(S.Refused):
                S.override(4, Path(m["dir"]), "hegemon", driver_dir=self.tmp / "driver")
        finally:
            L.DRIVER_DIR = saved

    def test_unknown_library_and_missing_logs(self):
        with self.assertRaises(S.Refused):
            self.build("python")
        (self.logs / "calls.jsonl").unlink()
        with self.assertRaises(S.Refused):
            self.build()


if __name__ == "__main__":
    unittest.main()
