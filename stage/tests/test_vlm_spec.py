"""D61: the look skill reaches the cells through stage/round.py exam_hooks -> stage/vlmspec.py. Without the exam key `vlm`
or without a look skill, exam_hooks gives exactly what it gave before (lineages 2, 3, 4; with the `vla` key and
recording too); with a skill every cell carries floor.vlm and the hook floor.vlm (swapping floor.vla's), and the job
installs the base and the adapter (sha256-checked, tarballs unpacked) on its boxes. Real compiled specs (fake plan
builder), fake ssh / rsync; no network."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import box as B
from stage import exam
from stage import lanes as L
from stage import round as R
from stage import vlmspec as MS
from stage.tests.test_exam import FAM, fake_plan
from vlm import key as K
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EXAMS = {n: WH.derive(lambda e: {k: v for k, v in e.items() if k != "vlm"}, WH.exam(n))
         for n in (2, 3, 4)}
BASE = hashlib.sha256(b"base").hexdigest()
ADAPTER = hashlib.sha256(b"adapter").hexdigest()
VLM_KEY = {"base": {"name": "qwen3.5-2b", "hf": "Qwen/Qwen3.5-2B", "revision": "c" * 40, "sha256": BASE}}


def with_key(e: dict) -> dict:
    return {**copy.deepcopy(e), "vlm": copy.deepcopy(VLM_KEY)}


class VlmSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vlm-"))
        lab = self.tmp / "lab"
        (lab / "learning/chaos/v2").mkdir(parents=True)
        cells = [{"family": f, "scenario": s, "task": "P4a", "seeds": [910000]} for s, f in FAM.items()]
        (lab / "learning/chaos/v2/suite_cells.json").write_text(json.dumps({"meta": {}, "cells": cells}))
        lib = self.tmp / "lib"
        (lib / "library").mkdir(parents=True)
        (lib / "library/__init__.py").write_text("")
        (lib / "library/r1.py").write_text("# r1\n")
        cs = lambda base: [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": base},           # noqa: E731
                           {"scenario": "P4a/v2:stall_long/hard", "rep": 1, "seed": base + 1}]
        comp = lambda split, phase, base, l2: exam.compile_cells(cs(base), split, phase, l2, lab=lab,  # noqa: E731
                                                                 plan=fake_plan, library_pkg=lib)
        self.all = comp("train", "day", 940100, True) + comp("dev", "dev-on", 960010, True) + comp("guard", "guard", 961008, False)
        self.base, self.adapter = self.tmp / f"{BASE}.tar", self.tmp / "adapter.tar"
        self.base.write_bytes(b"base")
        self.adapter.write_bytes(b"adapter")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def look(self, **cfg) -> dict:
        key = K.exam_key(with_key(EXAMS[4]))
        return {"adapter_sha256": ADAPTER, "adapter_local": str(self.adapter), "base_sha256": BASE,
                "base_local": str(self.base), "config": K.check_config(cfg, key), "enabled": ["next", "where"]}

    def test_no_key_or_no_look_exam_hooks_as_before(self):
        for n in (2, 3, 4):
            for e in (EXAMS[n], with_key(EXAMS[n])):
                before = R.exam_hooks(EXAMS[n], copy.deepcopy(self.all))
                self.assertEqual(json.dumps(R.exam_hooks(e, copy.deepcopy(self.all)), sort_keys=True),
                                 json.dumps(before, sort_keys=True), n)
                self.assertEqual(json.dumps(R.exam_hooks(e, copy.deepcopy(self.all), look=None), sort_keys=True),
                                 json.dumps(before, sort_keys=True), n)
        self.assertIs(MS.apply(EXAMS[4], self.all, self.look()), self.all)     # a look never appears without the key
        self.assertIs(MS.apply(with_key(EXAMS[4]), self.all, None), self.all)

    def test_look_reaches_every_cell(self):
        e = with_key(EXAMS[4])
        lk = self.look(settle={"min_p": 0.9})
        out = R.exam_hooks(e, copy.deepcopy(self.all), look=lk)
        for s in out:
            v = s["floor"]["vlm"]
            self.assertEqual(s["hooks"], [MS.VLM_HOOK])
            self.assertEqual(v["base"], f"{exam.BOX_HOME}/jh/vlm/{BASE[:8]}/x")
            self.assertEqual(v["adapter"], f"{exam.BOX_HOME}/jh/vlm/{ADAPTER[:8]}/x")
            self.assertEqual((v["base_sha256"], v["adapter_sha256"]), (BASE, ADAPTER))
            self.assertEqual(v["config"]["settle"]["min_p"], 0.9)
            self.assertEqual(v["serve"]["inline"], ["monitor", "hand", "next", "go_on"])
            self.assertEqual(v["enabled"], ["next", "where"])
        jl = MS.job_look(lk)
        self.assertEqual(jl["files"], [
            {"local": str(self.base), "sha256": BASE, "box": f"{exam.BOX_HOME}/jh/vlm/{BASE[:8]}/{BASE}.tar", "extract": True},
            {"local": str(self.adapter), "sha256": ADAPTER, "box": f"{exam.BOX_HOME}/jh/vlm/{ADAPTER[:8]}/adapter.tar",
             "extract": True}])

    def test_vla_hook_swapped_too(self):
        vla = copy.deepcopy(self.all)
        for s in vla:
            s["hooks"] = ["floor.vla:make_hook"]
        out = MS.apply(with_key(EXAMS[4]), vla, self.look())
        self.assertTrue(all(s["hooks"] == [MS.VLM_HOOK] for s in out))
        self.assertTrue(all(s["hooks"] == ["floor.vla:make_hook"] for s in vla))   # input not mutated

    def test_skill_spec(self):
        e = with_key(EXAMS[4])
        run, cand = self.tmp / "run", self.tmp / "cand"
        rd = run / "rounds" / "g1-c"
        rd.mkdir(parents=True)
        self.assertIsNone(MS.skill_spec(run, "g1-c", None, e))
        rec = {"ok": True, "ckpt_sha256": ADAPTER, "ckpt_local": str(self.adapter), "base_sha256": BASE,
               "base_local": str(self.base), "config": {}, "enabled": ["next", "nope"]}
        (rd / "vlm.json").write_text(json.dumps(rec))
        lk = MS.skill_spec(run, "g1-c", None, e)
        self.assertEqual((lk["adapter_sha256"], lk["enabled"]), (ADAPTER, ["next"]))
        (cand / "vlm").mkdir(parents=True)
        (cand / "vlm" / "config.json").write_text(json.dumps({"settle": {"min_p": 0.99}}))
        with self.assertRaises(ValueError):
            MS.skill_spec(run, "g1-c", cand, e)                                 # trained for another config
        for bad in ({**rec, "base_sha256": "d" * 64}, {**rec, "ckpt_local": str(self.tmp / "missing")},
                    {**rec, "ok": False}, {k: v for k, v in rec.items() if k != "config"}):
            (rd / "vlm.json").write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                MS.skill_spec(run, "g1-c", None, e)
        with self.assertRaises(ValueError):
            MS.skill_spec(run, "g1-c", None, EXAMS[4])                          # no key
        (rd / "vlm.json").write_text(json.dumps({**rec, "fake": True}))
        self.assertIsNone(MS.skill_spec(run, "g1-c", None, e))
        (rd / "vlm-invalid.json").write_text("{}")
        with self.assertRaises(ValueError):
            MS.skill_spec(run, "g1-c", None, e)

    def test_run_cells_forwards_the_look(self):
        seen = {}
        cells = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960010}]
        for lk in (None, self.look()):
            with mock.patch.object(R, "EXAM", with_key(EXAMS[4])), \
                    mock.patch("stage.exam.compile_cells", lambda **kw: copy.deepcopy(self.all[2:3])), \
                    mock.patch.object(L, "run_job", lambda job: seen.__setitem__("job", job) or []), \
                    mock.patch.object(R, "ctx", lambda: {"lab_commit": "x"}):
                R.run_cells(self.tmp / "run", "g1-c1", "dev-on", "dev", cells, self.tmp / "lib", True, None, False,
                            self.tmp / "out", look=lk)
            job = seen["job"]
            if lk is None:
                self.assertNotIn("vlm_skill", job)
                self.assertNotIn("vlm", job["cells"][0]["floor"])
            else:
                self.assertEqual(job["vlm_skill"], MS.job_look(lk))
                self.assertIn("vlm", job["cells"][0]["floor"])

    def test_round_registers_the_skill_job(self):
        self.assertEqual(R.SKILL_JOBS["vlm"], ("vlm", "vlm/config.json", "vlm.job"))


class InstallLook(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vlmi-"))
        self._fleet = mock.patch.dict("os.environ", {"FLEET_DIR": str(self.tmp / "fleet")})   # ssh known_hosts.d
        self._fleet.start()
        self.addCleanup(self._fleet.stop)
        self.calls = []

        def ssh(box, remote, timeout, stdin):
            self.calls.append(("ssh", remote, stdin))
            if remote.startswith("test -f "):
                return 1, "", ""
            if "sha256sum" in remote:
                return 0, "SKILL_OK\n", ""
            if "tar -tvf" in (stdin or remote):
                return 0, "XOK\n", ""
            if "uv pip install" in (stdin or remote):
                return 0, "VLMDEPS_OK\n", ""
            return 0, "ok\n", ""

        B.set_ssh_runner(ssh)
        self.wheels = mock.patch.object(B, "VLM_WHEELS", self.tmp / "wheels")   # none: as in CI
        self.wheels.start()
        self.addCleanup(self.wheels.stop)
        B.set_rsync_runner(lambda argv, timeout: self.calls.append(("rsync", argv[-2], argv[-1])) or 0)
        self.box = B.Box(id="i-0vlm", ip="10.9.9.7", name="jh-lane-2")
        (self.tmp / "adapter.tar").write_bytes(b"adapter")
        self.job = {"files": [{"local": str(self.tmp / "adapter.tar"), "sha256": ADAPTER,
                               "box": f"{exam.BOX_HOME}/jh/vlm/{ADAPTER[:8]}/adapter.tar", "extract": True}]}

    def tearDown(self):
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tarball_checked_then_unpacked_then_complete(self):
        with mock.patch.dict("os.environ", {"JH_STAGE_DIR": str(self.tmp / "stage")}):
            B.install_skill(self.box, self.job)
        text = [(c[1] or "") + (c[2] or "") for c in self.calls if c[0] == "ssh"]
        i_sum = next(i for i, t in enumerate(text) if "sha256sum" in t)
        i_x = next(i for i, t in enumerate(text) if "tar -tvf" in t)
        i_done = next(i for i, t in enumerate(text) if f"> ~/jh/vlm/{ADAPTER[:8]}/.jh-complete" in t)
        self.assertLess(i_sum, i_x)
        self.assertLess(i_x, i_done)
        self.assertIn("--no-same-owner", text[i_x])
        self.assertIn(f"jh/vlm/{ADAPTER[:8]}", text[i_x])

    def test_the_lane_bundle_carries_the_prompt_module(self):
        """D61 fix (found by the D67 smoke): floor/vlmnet.py needs vlm/key.py; the lane bundle (SRC_PATHS) has it, so a
        lane with only the bundle on its path imports it (else every look skill load fails on 'LETTERS')."""
        import subprocess
        import sys
        out, _ = B.build_src(src_dir=B.REPO, out=self.tmp / "bundle")
        self.assertTrue((out / "vlm" / "key.py").is_file())
        self.assertFalse((out / "vlm" / "night.py").exists())     # only what the hook needs
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path[:0] = [sys.argv[1]]; from floor import vlmnet; "
                            "print(vlmnet.K is not None and len(vlmnet.K.LETTERS) > 0)", str(out)],
                           cwd=str(self.tmp), capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(r.stdout.strip(), "True", r.stderr[-500:])

    def test_look_runtime_wheels_on_the_lane_pydeps(self):
        """D67: the lanes' Isaac venv has no peft / accelerate / fla; install_skill puts the vendored wheels in
        ~/jh/pydeps (no deps: torch and transformers untouched), once per wheel set."""
        self.assertEqual(B.install_vlm_deps(self.box), "")          # no wheels on this host: nothing, no calls
        self.assertEqual(self.calls, [])
        (self.tmp / "wheels").mkdir()
        for w in ("peft-0.21.3-py3-none-any.whl", "accelerate-1.16.0-py3-none-any.whl"):
            (self.tmp / "wheels" / w).write_bytes(b"w")
        with mock.patch.dict("os.environ", {"JH_STAGE_DIR": str(self.tmp / "stage")}):
            B.install_skill(self.box, self.job)
        text = [(c[1] or "") + (c[2] or "") for c in self.calls if c[0] == "ssh"]
        pip = next(t for t in text if "uv pip install" in t)
        self.assertIn("--no-deps", pip)
        self.assertIn("--target ~/jh/pydeps", pip)
        self.assertIn("$HOME/jh/vlmwheels/peft-0.21.3-py3-none-any.whl", pip)
        self.assertNotIn("'~", pip)                                     # a quoted ~ is never expanded
        self.assertIn(("rsync", f"{self.tmp / 'wheels'}/", "jh/vlmwheels/"),
                      [(c[0], c[1], c[2].split(":", 1)[-1]) for c in self.calls if c[0] == "rsync"])
        self.assertLess(text.index(pip), next(i for i, t in enumerate(text) if "sha256sum" in t))
        # a VLA skill never gets them
        self.calls.clear()
        vla = {"files": [{**self.job["files"][0], "box": f"{exam.BOX_HOME}/jh/vla/{ADAPTER[:8]}/adapter.tar"}]}
        with mock.patch.dict("os.environ", {"JH_STAGE_DIR": str(self.tmp / "stage")}):
            B.install_skill(self.box, vla)
        self.assertFalse(any("uv pip install" in ((c[1] or "") + (c[2] or "")) for c in self.calls if c[0] == "ssh"))

    def test_job_mods_and_lanes(self):
        self.assertIn("floor.vlm", B.JOB_MODS)
        self.assertEqual(B.job_mods({"cells": [{"hooks": ["floor.vlm:make_hook"]}]}), ["floor.vlm"])
        ops = L.BoxOps()
        probe = {"ready": {"ready": True, "lab_commit": "c0", "gpu": "L4"}, "srcs": {"cX": {"lab_commit": "c0"}},
                 "hydrated": True}
        got = []
        with mock.patch.object(L.FleetView, "box_obj", lambda b: self.box), \
                mock.patch.object(B, "job_import_problem", lambda ready, job: None), \
                mock.patch.object(B, "install_library", lambda box, p: None), \
                mock.patch.object(B, "install_harness", lambda box, p: None), \
                mock.patch.object(B, "install_skill", lambda box, s: got.append(len(s["files"]))):
            job = {"lab_commit": "c0", "src_content": "cX", "library_pkg": "/x/lib", "harness_dir": ""}
            self.assertTrue(ops.ensure_ready({"id": "i-0vlm"}, {**job, "vlm_skill": self.job}, probe))
            self.assertTrue(ops.ensure_ready({"id": "i-0vlm"}, {**job, "vlm_skill": self.job}, probe))
        self.assertEqual(got, [1])


if __name__ == "__main__":
    unittest.main()
