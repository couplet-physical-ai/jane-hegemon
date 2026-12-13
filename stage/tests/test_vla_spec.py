"""D59: the exam key `vla` reaches the cells through stage/round.py exam_hooks -> stage/vlaspec.py. Without the key
(lineages 2, 3 and 4 as frozen) exam_hooks gives exactly what it gave before; with the key and no VLA candidate,
dev / guard / held-out specs are byte-identical and train specs differ only by floor.vla_record and the hook; with a
skill every cell carries floor.vla and the job installs the checkpoint and encoder (sha256-checked) on its boxes.
Real compiled specs (stage.exam.compile_cells with the fake plan builder), fake ssh / rsync; no network."""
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
from stage import vlaspec as VS
from stage.tests.test_exam import FAM, fake_plan
from vla import key as VK
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
# lineage 4 pre-registers the key (D59): "without" = its exam minus `vla`; the file's key is pinned in pack/test/vla.test.ts
EXAMS = {n: WH.derive(lambda e: {k: v for k, v in e.items() if k != "vla"}, WH.exam(n))
         for n in (2, 3, 4)}
if not isinstance(EXAMS[4], WH.Withheld):
    EXAMS[4]["night"].pop("library", None)   # D56: lineage 4 runs Rust nights (night.library, Nov 19); these tests use Python fixtures: the "without" baseline drops it
L4_FILE = WH.exam(4)
ENC = hashlib.sha256(b"encoder").hexdigest()
CKPT = hashlib.sha256(b"weights").hexdigest()
VLA_KEY = {"encoder": {"name": "siglip-b16-distill-v1", "sha256": ENC}, "record": {"train_cells": True}}


def with_key(e: dict, **kw) -> dict:
    return {**copy.deepcopy(e), "vla": {**copy.deepcopy(VLA_KEY), **kw}}


def old_exam_hooks(e: dict, specs: list[dict]) -> list[dict]:
    """exam_hooks as it was before D59 (the vla step replaced by the identity)."""
    with mock.patch.object(VS, "apply", lambda exam_, specs_, skill=None: specs_):
        return R.exam_hooks(e, specs)


class VlaSpec(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vla-"))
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
        self.train = comp("train", "day", 940100, True)
        self.dev = comp("dev", "dev-on", 960010, True)
        self.guard = comp("guard", "guard", 961008, False)
        self.heldout = [{**s, "floor": {**s["floor"], "split": "heldout"}, "jh": {**s["jh"], "split": "heldout"}}
                        for s in comp("dev", "final", 960020, False)]
        self.ft = copy.deepcopy(self.dev[0])
        self.ft["floor"].update({"scenario": "T301/nominal/reg", "ft_task": "T301", "work_order": "Put the part away."})
        self.all = self.train + self.dev + self.guard + self.heldout + [self.ft]
        self.ckpt, self.enc = self.tmp / "policy.pt", self.tmp / "encoder.npz"
        self.ckpt.write_bytes(b"weights")
        self.enc.write_bytes(b"encoder")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def skill(self, **cfg) -> dict:
        key = VK.exam_key(with_key(EXAMS[4]))
        return {"ckpt_sha256": CKPT, "ckpt_local": str(self.ckpt), "encoder_sha256": ENC,
                "encoder_local": str(self.enc), "config": VK.check_config(cfg, key)}

    # -------------------------------------------------------------------------------- no key: as before
    def test_no_key_exam_hooks_as_before(self):
        for n, e in EXAMS.items():
            self.assertNotIn("vla", e, n)          # lineages 2-3 carry no key; lineage 4 without its key
            before = json.dumps(old_exam_hooks(e, copy.deepcopy(self.all)), sort_keys=True)
            after = R.exam_hooks(e, copy.deepcopy(self.all))
            self.assertEqual(json.dumps(after, sort_keys=True), before, n)
            self.assertFalse(any("vla" in s["floor"] or "vla_record" in s["floor"] for s in after))
            self.assertFalse(any(VS.VLA_HOOK in s["hooks"] for s in after))
            specs = copy.deepcopy(self.all)
            self.assertIs(VS.apply(e, specs), specs)
            self.assertIs(VS.apply(e, specs, None), specs)
        # lineage 2: exactly the compiled specs
        self.assertEqual(json.dumps(R.exam_hooks(EXAMS[2], copy.deepcopy(self.all)), sort_keys=True),
                         json.dumps(self.all, sort_keys=True))

    def test_key_without_recording_or_skill_changes_nothing(self):
        e = with_key(EXAMS[4], record={"train_cells": False})
        self.assertEqual(json.dumps(R.exam_hooks(e, copy.deepcopy(self.all)), sort_keys=True),
                         json.dumps(old_exam_hooks(EXAMS[4], copy.deepcopy(self.all)), sort_keys=True))

    # -------------------------------------------------------------------------------- key, no VLA candidate
    def test_key_no_candidate_only_train_specs_record(self):
        e = with_key(EXAMS[4])
        before = old_exam_hooks(EXAMS[4], copy.deepcopy(self.all))
        after = R.exam_hooks(e, copy.deepcopy(self.all))
        self.assertEqual(len(after), len(before))
        for s0, s in zip(before, after):
            split = s0["floor"]["split"]
            if split != "train":
                self.assertEqual(json.dumps(s, sort_keys=True), json.dumps(s0, sort_keys=True), split)
                continue
            self.assertEqual(s["floor"]["vla_record"], {"hz": 15, "px": 96, "cams": ["top", "wrist_l", "wrist_r"],
                                                        "source": "shifts"})
            self.assertEqual(s0["hooks"], [R.REPEAT_HOOK])
            self.assertEqual(s["hooks"], [VS.VLA_HOOK])
            rest = {**s, "hooks": s0["hooks"], "floor": {k: v for k, v in s["floor"].items() if k != "vla_record"}}
            self.assertEqual(json.dumps(rest, sort_keys=True), json.dumps(s0, sort_keys=True))
        self.assertEqual(sum(VS.VLA_HOOK in s["hooks"] for s in after), len(self.train))
        self.assertEqual(B.job_mods({"cells": after}), ["floor.escalation", "floor.vla"] if any(
            R.REPEAT_HOOK in s["hooks"] for s in after) else ["floor.vla"])
        # the key's own record settings reach the cell
        e2 = with_key(EXAMS[4], record={"train_cells": True, "hz": 10, "px": 128})
        s = R.exam_hooks(e2, copy.deepcopy(self.train))[0]
        self.assertEqual((s["floor"]["vla_record"]["hz"], s["floor"]["vla_record"]["px"]), (10, 128))

    def test_lineage2_hook_swapped_too(self):
        """Without the escalation trigger the base hook (floor.hook) is what floor.vla replaces."""
        e = with_key(EXAMS[2])
        out = R.exam_hooks(e, copy.deepcopy(self.train))
        self.assertEqual([s["hooks"] for s in out], [[VS.VLA_HOOK]] * len(self.train))

    def test_library_errors_hook_swapped_too(self):
        """Exam night.library (D56: the hook is floor.liberrors): floor.vla, its subclass, takes its place."""
        e = with_key({**EXAMS[4], "night": {**EXAMS[4].get("night", {}), "library": {"lang": "rust"}}})
        out = R.exam_hooks(e, copy.deepcopy(self.all))
        self.assertEqual({tuple(s["hooks"]) for s in out if s["floor"]["split"] == "train"}, {(VS.VLA_HOOK,)})
        self.assertEqual({tuple(s["hooks"]) for s in out if s["floor"]["split"] != "train"}, {(R.LIBERR_HOOK,)})
        self.assertEqual(B.job_mods({"cells": out}), ["floor.liberrors", "floor.vla"])

    def test_input_specs_not_mutated(self):
        specs = copy.deepcopy(self.all)
        snap = json.dumps(specs, sort_keys=True)
        R.exam_hooks(with_key(EXAMS[4]), specs, skill=self.skill())
        self.assertEqual(json.dumps(specs, sort_keys=True), snap)

    # -------------------------------------------------------------------------------- key + skill
    def test_skill_reaches_every_cell(self):
        e = with_key(EXAMS[4])
        sk = self.skill(scope="attempt")
        out = R.exam_hooks(e, copy.deepcopy(self.all), skill=sk)
        for s in out:
            v = s["floor"]["vla"]
            self.assertEqual(s["hooks"], [VS.VLA_HOOK])
            self.assertEqual(v["ckpt"], f"{exam.BOX_HOME}/jh/vla/{CKPT[:8]}/policy.pt")
            self.assertEqual(v["encoder"], f"{exam.BOX_HOME}/jh/vla/{ENC[:8]}/encoder.npz")
            self.assertEqual((v["ckpt_sha256"], v["encoder_sha256"]), (CKPT, ENC))
            self.assertEqual(v["config"]["scope"], "attempt")
            self.assertEqual(v["chunk"], {"horizon": 16, "execute": 5, "action_hz": 15})
            self.assertEqual(v["goal_text"], VK.GOAL_TEXT)
            self.assertEqual("vla_record" in s["floor"], s["floor"]["split"] == "train")
        self.assertEqual(out[-1]["floor"]["vla"]["work_order"], "Put the part away.")   # first-time: its own
        self.assertIsNone(out[0]["floor"]["vla"]["work_order"])                         # P4a: the task text
        js = VS.job_skill(sk)
        self.assertEqual(js["files"], [
            {"local": str(self.ckpt), "sha256": CKPT, "box": out[0]["floor"]["vla"]["ckpt"]},
            {"local": str(self.enc), "sha256": ENC, "box": out[0]["floor"]["vla"]["encoder"]}])
        # a skill never appears without the exam key
        self.assertIs(VS.apply(EXAMS[4], self.all, sk), self.all)

    def test_skill_spec(self):
        e = with_key(EXAMS[4])
        run = self.tmp / "run"
        rd = run / "rounds" / "g1-c2"
        rd.mkdir(parents=True)
        self.assertIsNone(VS.skill_spec(run, "g1-c2", None, e))          # not a VLA candidate
        rec = {"ckpt_sha256": CKPT, "ckpt_local": str(self.ckpt), "encoder_sha256": ENC,
               "encoder_local": str(self.enc), "config": {"scope": "recovery", "max_s": 12}}
        (rd / "vla.json").write_text(json.dumps(rec))
        sk = VS.skill_spec(run, "g1-c2", None, e)
        self.assertEqual(sk["config"]["max_s"], 12.0)
        self.assertEqual(sk["config"]["invoke"], VK.CONFIG_DEFAULTS["invoke"])   # normalised
        cand = self.tmp / "cand"
        (cand / "vla").mkdir(parents=True)
        (cand / "vla" / "config.json").write_text(json.dumps({"max_s": 12, "scope": "recovery"}))
        self.assertEqual(VS.skill_spec(run, "g1-c2", cand, e), sk)
        (cand / "vla" / "config.json").write_text(json.dumps({"max_s": 13}))
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", cand, e)                          # trained for another config
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", None, EXAMS[4])                   # no key
        bad = with_key(EXAMS[4], encoder={"name": "x", "sha256": "1" * 64})
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", None, bad)                        # not the exam's encoder
        (rd / "vla.json").write_text(json.dumps({**rec, "ckpt_local": str(self.tmp / "gone.pt")}))
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", None, e)
        (rd / "vla.json").write_text(json.dumps({"ok": True, "fake": True, "config": rec["config"]}))
        self.assertIsNone(VS.skill_spec(run, "g1-c2", None, e))          # a fake round: no model
        (rd / "vla.json").write_text(json.dumps({**rec, "ok": False}))
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", None, e)
        (rd / "vla.json").write_text(json.dumps(rec))
        (rd / "vla-invalid.json").write_text("{}")
        with self.assertRaises(ValueError):
            VS.skill_spec(run, "g1-c2", None, e)                          # an invalid candidate never runs

    def test_run_cells_forwards_the_skill(self):
        """run_cells(skill=...) -> exam_hooks gets it and the job carries vla_skill; skill=None: no key in the job."""
        seen = {}
        cells = [{"scenario": "P4a/nominal/reg", "rep": 0, "seed": 960010}]
        for sk in (None, self.skill()):
            with mock.patch.object(R, "EXAM", with_key(EXAMS[4])), \
                    mock.patch("stage.exam.compile_cells", lambda **kw: copy.deepcopy(self.dev[:1])), \
                    mock.patch.object(L, "run_job", lambda job: seen.__setitem__("job", job) or []), \
                    mock.patch.object(R, "ctx", lambda: {"lab_commit": "x"}):
                R.run_cells(self.tmp / "run", "g1-c1", "dev-on", "dev", cells, self.tmp / "lib", True, None, False,
                            self.tmp / "out", skill=sk)
            job = seen["job"]
            if sk is None:
                self.assertNotIn("vla_skill", job)
                self.assertNotIn("vla", job["cells"][0]["floor"])
            else:
                self.assertEqual(job["vla_skill"], VS.job_skill(sk))
                self.assertIn("vla", job["cells"][0]["floor"])


class InstallSkill(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-vlai-"))
        self._fleet = mock.patch.dict("os.environ", {"FLEET_DIR": str(self.tmp / "fleet")})   # ssh known_hosts.d
        self._fleet.start()
        self.addCleanup(self._fleet.stop)
        self.calls = []
        self.have = set()
        self.ok = True

        def ssh(box, remote, timeout, stdin):
            self.calls.append(("ssh", remote, stdin))
            if remote.startswith("test -f "):
                return (0, "have\n", "") if remote.split()[2].rsplit("/", 1)[0] in self.have else (1, "", "")
            if "sha256sum" in remote:
                return (0, "SKILL_OK\n", "") if self.ok else (1, "policy.pt: FAILED\n", "")
            return 0, "ok\n", ""

        def rsync(argv, timeout):
            self.calls.append(("rsync", argv[-2], argv[-1]))
            return 0
        B.set_ssh_runner(ssh)
        B.set_rsync_runner(rsync)
        self.box = B.Box(id="i-0vla", ip="10.9.9.8", name="jh-lane-1")
        (self.tmp / "policy.pt").write_bytes(b"weights")
        (self.tmp / "encoder.npz").write_bytes(b"encoder")
        sk = {"ckpt_sha256": CKPT, "ckpt_local": str(self.tmp / "policy.pt"), "encoder_sha256": ENC,
              "encoder_local": str(self.tmp / "encoder.npz"), "config": {}}
        self.job_skill = VS.job_skill(sk)

    def tearDown(self):
        B.set_ssh_runner(None)
        B.set_rsync_runner(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_checks_every_file_on_the_box(self):
        with mock.patch.dict("os.environ", {"JH_STAGE_DIR": str(self.tmp / "stage")}):
            paths = B.install_skill(self.box, self.job_skill)
        self.assertEqual(paths, [f["box"] for f in self.job_skill["files"]])
        sums = [c for c in self.calls if c[0] == "ssh" and "sha256sum" in c[1]]
        self.assertEqual([c[2] for c in sums], [f"{CKPT}  policy.pt\n", f"{ENC}  encoder.npz\n"])
        self.assertIn(f"cd ~/jh/vla/{CKPT[:8]}", sums[0][1])
        rs = [c for c in self.calls if c[0] == "rsync"]
        self.assertEqual([c[1] for c in rs], [str(self.tmp / "policy.pt"), str(self.tmp / "encoder.npz")])
        self.assertTrue(rs[0][2].endswith(f":jh/vla/{CKPT[:8]}/policy.pt"))
        # the rsync comes before the check, the check before .jh-complete
        i_r = self.calls.index(rs[0])
        i_s = self.calls.index(sums[0])
        i_d = next(i for i, c in enumerate(self.calls) if c[0] == "ssh" and ".jh-complete" in (c[2] or "")
                   and CKPT[:8] in (c[2] or ""))
        self.assertLess(i_r, i_s)
        self.assertLess(i_s, i_d)

    def test_idempotent_and_fail_closed(self):
        self.have = {f"~/jh/vla/{CKPT[:8]}", f"~/jh/vla/{ENC[:8]}"}
        with mock.patch.dict("os.environ", {"JH_STAGE_DIR": str(self.tmp / "stage")}):
            B.install_skill(self.box, self.job_skill)
            self.assertFalse(any(c[0] == "rsync" for c in self.calls))
            self.have, self.ok = set(), False
            with self.assertRaises(RuntimeError):
                B.install_skill(self.box, self.job_skill)
            bad = {"files": [{**self.job_skill["files"][0], "box": "/home/ubuntu/jh/vla/deadbeef/policy.pt"}]}
            with self.assertRaises(RuntimeError):
                B.install_skill(self.box, bad)

    def test_job_mods(self):
        self.assertIn("floor.vla", B.JOB_MODS)
        self.assertIn("floor.vla", B.BUNDLE_MODS)
        self.assertEqual(B.job_mods({"cells": [{"hooks": ["floor.vla:make_hook"]}]}), ["floor.vla"])
        self.assertEqual(B.job_mods({"cells": [{"hooks": ["floor.hook:make_hook"]}]}), [])

    def test_lanes_install_the_skill_only_when_the_job_carries_it(self):
        ops = L.BoxOps()
        probe = {"ready": {"ready": True, "lab_commit": "c0", "gpu": "L4"}, "srcs": {"cX": {"lab_commit": "c0"}},
                 "hydrated": True}
        got = []
        with mock.patch.object(L.FleetView, "box_obj", lambda b: self.box), \
                mock.patch.object(B, "job_import_problem", lambda ready, job: None), \
                mock.patch.object(B, "install_library", lambda box, p: got.append(("lib", str(p)))), \
                mock.patch.object(B, "install_harness", lambda box, p: got.append(("harness", str(p)))), \
                mock.patch.object(B, "install_skill", lambda box, s: got.append(("skill", len(s["files"])))):
            job = {"lab_commit": "c0", "src_content": "cX", "library_pkg": "/x/lib", "harness_dir": ""}
            self.assertTrue(ops.ensure_ready({"id": "i-0vla"}, job, probe))
            self.assertEqual([g[0] for g in got], ["lib", "harness"])
            got.clear()
            self.assertTrue(ops.ensure_ready({"id": "i-0vla"}, {**job, "vla_skill": self.job_skill}, probe))
            self.assertEqual(got, [("skill", 2)])
            got.clear()
            self.assertTrue(ops.ensure_ready({"id": "i-0vla"}, {**job, "vla_skill": self.job_skill}, probe))
            self.assertEqual(got, [])                                      # once per box and skill

    def test_recordings_come_back_with_the_cell(self):
        self.assertFalse(any(p.startswith("vla") for p in L.PULL_EXCLUDE))


if __name__ == "__main__":
    unittest.main()
