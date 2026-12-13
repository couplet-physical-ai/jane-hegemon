"""stage/conformance.py (overseer, Nov 19): the exam-conformance check finds the lineage-4 lab bug (the frozen reader
without JH_LAB_COMMIT; lanes on cb81121), passes the fixed setup, and its gate fails closed once per generation."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from stage import conformance as C
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
EX4 = REPO / "pack" / "exams" / "lineage-4.json"


def no_compile_inputs(exam_path: Path) -> str | None:
    """Why the round's compile path (C.compiled_checks: stage/round.py run_cells, lanes stubbed) cannot run here, or
    None: it reads the exam's lab tree (JH_LAB_DIR, else JH_LAB_ROOT or /data/jane-hegemon/lab, /<lab_commit>) and
    the base library (JH_BASE_LIBRARY, else conformance's default /data/jane-hegemon/libs/jl-seed-f21cf688-hybrid-rs),
    which the devbox has and CI's container does not."""
    commit = str(json.loads(Path(exam_path).read_text()).get("lab_commit"))
    lab = Path(os.environ.get("JH_LAB_DIR") or Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab")) / commit)
    lib = Path(os.environ.get("JH_BASE_LIBRARY") or "/data/jane-hegemon/libs/jl-seed-f21cf688-hybrid-rs")
    miss = [str(p) for p in (lab, lib) if not p.is_dir()]
    if miss:
        return f"needs the lab tree and base library (/data): absent here: {', '.join(miss)}; runs on the devbox"
    return None
EXAM4 = WH.exam(4)


def host_row(rows, key):
    return next(r for r in rows if r["key"] == key)


@WH.skip_if_withheld(EX4, "the lineage-4 exam")
class Host(unittest.TestCase):
    def test_frozen_reader_without_the_env_is_caught(self):
        env = {k: v for k, v in os.environ.items() if k != "JH_LAB_COMMIT"}
        env["JH_EXAM"] = str(EX4)
        with mock.patch.dict(os.environ, env, clear=True):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        r = host_row(rows, "lab_commit (stage.exam.lab_commit, frozen)")
        self.assertEqual((r["want"], r["have"], r["ok"]), ("cce64b7", "cb81121", False))

    def test_fixed_env_passes_the_lab_rows(self):
        with mock.patch.dict(os.environ, {"JH_EXAM": str(EX4), "JH_LAB_COMMIT": "cce64b7"}):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        for k in ("lab_commit (stage.exam.lab_commit, frozen)", "night.library (stage.box install)",
                  "night.gpu_train (stage.box install)", "veil.reflex_key (veil.logs)", "JH_EXAM is lineage-4.json"):
            self.assertTrue(host_row(rows, k)["ok"], host_row(rows, k))

    def test_unset_jh_exam_is_caught(self):
        env = {k: v for k, v in os.environ.items() if k not in ("JH_EXAM", "JH_LAB_COMMIT")}
        with mock.patch.dict(os.environ, env, clear=True):
            rows = C.host_checks(EX4, EXAM4, Path("/tmp/x/lineage-4"))
        self.assertFalse(host_row(rows, "JH_EXAM is lineage-4.json")["ok"])


class PerCellRowIsHistory(unittest.TestCase):
    """Hegemon 14:42Z (lineage 10's start): the per_cell row (old task bundles left on a box: lineage 9's on jh-l1, other
    workers' on shared boxes) is HISTORY: it goes to CONFORMANCE-REVIEW and never holds the round; the live apparatus
    rows (READY / lab tree / running labs / dressing layer / boot) stay the only box rows that repair, drain or hold."""

    def test_per_cell_row_is_not_a_live_row(self):
        key = "task packages outside the running cells (task_packages per_cell)"
        rep = {"mismatches": [{"where": "jh-jh-l1-3", "key": key, "want": [], "have": ["jh/srcs/cecb91a8b/tasks/T533"]}]}
        self.assertEqual(C.live_rows(rep), [])
        self.assertEqual([m["key"] for m in C.history_rows(rep)], [key])
        self.assertNotIn(key, C.STATE_KEYS)


@WH.skip_if_withheld(EX4, "the lineage-4 exam")
class CoreVoidHook(unittest.TestCase):
    """D113 (Hegemon 14:22Z): lineage 10 never starts on a core without the void-generation hook while its exam has the
    champion-repeat gate (a host row: the boundary checklist blocks on a mismatch); no row without the key."""

    def core(self, d: Path, text: str) -> dict:
        (d / "core").mkdir(exist_ok=True)
        (d / "core" / "pack.ts").write_text(text)
        return {"HEGEMON_CORE": str(d / "core" / "cli.ts"), "JH_EXAM": str(EX4), "JH_LAB_COMMIT": "cce64b7"}

    def test_row_only_with_the_gate_key_and_it_reads_the_core(self):
        import tempfile
        gated = {**EXAM4, "champion_repeat": {"gate": True, "from_gen": 1}}
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, self.core(Path(td), "export const X = 1;\n")):
                self.assertFalse(any(r["key"] == C.CORE_VOID_KEY for r in C.host_checks(EX4, EXAM4, None)))
                self.assertFalse(host_row(C.host_checks(EX4, gated, None), C.CORE_VOID_KEY)["ok"])   # old core
            with mock.patch.dict(os.environ, self.core(Path(td), "export const VOID_GENERATION_HOOK = true;\n")):
                self.assertTrue(host_row(C.host_checks(EX4, gated, None), C.CORE_VOID_KEY)["ok"])
            with mock.patch.dict(os.environ, {"HEGEMON_CORE": str(Path(td) / "none" / "cli.ts")}):
                self.assertFalse(host_row(C.host_checks(EX4, gated, None), C.CORE_VOID_KEY)["ok"])  # unreadable: not ok


class BoxRows(unittest.TestCase):
    EXP = None

    @classmethod
    def setUpClass(cls):
        cls.EXP = C.expected(EXAM4)

    def rep(self, **kw):
        base = {"box": "b1", "ready_lab": "cce64b7", "lab_rev": "cce64b761a9e", "running_labs": ["cce64b7"], "lanes": 3,
                "lane_labs": {"cce64b7": 3}, "lane_srcs": {"c1": 3}, "hooks": {"floor.liberrors:make_hook": 5},
                "dressing": {"p4a-6bdcf7b1": 2}, "lighting": {"null": 2}, "camera": {"null": 5},
                "kit_restore": {"true": 3}, "kit_dressing": {"null": 3}, "task_sha_bad": [],
                "vla_record": {json.dumps({"hz": 15, "px": 96}, sort_keys=True): 2}, "dress_batch_missing": 0,
                "layer_id": "p4a-6bdcf7b1", "orphan_servers": []}
        return {**base, **kw}

    def test_conformant(self):
        rows = C.box_checks(self.rep(), self.EXP, "c1")
        self.assertEqual([r for r in rows if not r["ok"]], [])

    def test_lineage4_lab_bug(self):
        rows = C.box_checks(self.rep(ready_lab="cb81121", running_labs=["cb81121"], lane_labs={"cb81121": 3}),
                            self.EXP, "c1")
        self.assertEqual(sorted(r["key"] for r in rows if r["ok"] is False),
                         sorted(["READY.json lab_commit", "running episodes' lab", "lineage lanes' lab"]))

    def test_other_keys(self):
        bad = self.rep(hooks={"floor.hook:make_hook": 1}, dressing={"null": 1}, kit_restore={"false": 1},
                       lane_srcs={"c1": 2, "c2": 1}, layer_id="p4a-00000000", task_sha_bad=["T419"])
        keys = {r["key"] for r in C.box_checks(bad, self.EXP, "c1") if r["ok"] is False}
        self.assertTrue({"hooks", "P4a lab_dressing", "kit restore_branch", "lineage lanes' bundle",
                         "dressing layer id in the box bundle", "task.json sha (bundle = checkout)"} <= keys, keys)

    def test_unreachable_and_orphans_are_warnings(self):
        rows = C.box_checks({"box": "b2", "unreachable": "rc 255"}, self.EXP, "c1")
        self.assertEqual([r["ok"] for r in rows], [None])
        rows = C.box_checks(self.rep(orphan_servers=["jh-x-001:123"]), self.EXP, "c1")
        self.assertIn(None, [r["ok"] for r in rows])


class BoxScript(unittest.TestCase):
    """The probe script itself, against a fake ~/jh tree (no ssh)."""

    def test_reads_lane_scripts_and_plans(self):
        home = Path(tempfile.mkdtemp())
        try:
            (home / "jh/lab/cce64b7").mkdir(parents=True)
            (home / "jh/lab/cce64b7/REVISION.json").write_text(json.dumps({"repo_commit": "cce64b761a9e"}))
            (home / "jh/READY.json").write_text(json.dumps({"lab_commit": "cce64b7"}))
            lane = home / "jh/runs/jh-ab/jh-ab-001"
            lane.mkdir(parents=True)
            (lane / "lane.sh").write_text(
                "source ~/isaaclab3/env.sh; cd $HOME/jh/lab/cb81121 || exit 7; export PYTHONPATH=$HOME/jh/lab/cb81121:"
                "$HOME/jh/srcs/c22560438:$HOME/jh/libs\ntimeout 5100 python -u -m veil.dressing.batch --plan x\n")
            ep = {"task": "P4a", "lab_dressing": "p4a-6bdcf7b1", "hooks": ["floor.vla:make_hook"],
                  "jh": {"harness_dir": "/data/jane-hegemon/runs/lineage-4/gens/gen-1/c", "split": "train"},
                  "floor": {"vla_record": {"hz": 15, "px": 96, "cams": ["top"]}}}
            kit = {"task": "T419", "hooks": ["floor.liberrors:make_hook"], "jh": {"harness_dir": "/runs/lineage-4/x"},
                   "params": {"kit": {"tid": "T419", "restore_branch": True, "task_json_sha256": "bad"}}}
            other = {"task": "P4a", "hooks": ["floor.hook:make_hook"], "jh": {"harness_dir": "/runs/lineage-3/x"}}
            (lane / "plan.json").write_text(json.dumps({"episodes": [ep, kit, other]}))
            params = {"lab": "cce64b7", "since": time.time() - 3600, "marker": "/runs/lineage-4/", "src": None,
                      "dressing": None, "task_shas": {"T419": "good"}}
            p = subprocess.run(["timeout", "60", "python3", "-", json.dumps(params)], input=C.BOX_PY, text=True,
                               capture_output=True, env={**os.environ, "HOME": str(home)}, timeout=90)
            line = next(x for x in p.stdout.splitlines() if x.startswith("CONFORMANCE "))
            r = json.loads(line[len("CONFORMANCE "):])
            self.assertEqual(r["ready_lab"], "cce64b7")
            self.assertEqual(r["lanes"], 1)
            self.assertEqual(r["lane_labs"], {"cb81121": 1})
            self.assertEqual(r["lane_srcs"], {"c22560438": 1})
            self.assertEqual(r["dressing"], {"p4a-6bdcf7b1": 1})
            self.assertEqual(r["task_sha_bad"], ["T419"])
            self.assertEqual(r["vla_record"], {json.dumps({"hz": 15, "px": 96}, sort_keys=True): 1})
            rows = C.box_checks({"box": "fake", **r}, C.expected(EXAM4), "c22560438")
            self.assertIn("lineage lanes' lab", {x["key"] for x in rows if x["ok"] is False})
        finally:
            shutil.rmtree(home, ignore_errors=True)


class Gate(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, WH.lineage1_env())   # remediate() reads JH_EXAM, else pack/exam.json
        env.start()
        self.addCleanup(env.stop)
        self.tmp = Path(tempfile.mkdtemp())
        self.run_dir = self.tmp / "lineage-4"
        self.run_dir.mkdir()
        self.events = []
        self.logs = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ev(self, run, e):
        self.events.append(e)

    def rep(self, tag, mism):
        return {"ts": C.iso(), "tag": tag, "run": str(self.run_dir), "ok": not mism, "rows": [{"ok": True}], "boxes": 1,
                "lanes_seen": 2, "lanes_window": "x", "warnings": [], "mismatches": mism}

    LIVE = {"where": "b1", "key": "READY.json lab_commit", "want": "cce64b7", "have": "cb81121", "ok": False}
    HIST = {"where": "b1", "key": "lineage lanes' lab", "want": {"cce64b7": 2}, "have": {"cb81121": 2}, "ok": False}

    def gate(self, gen):
        return C.gate(self.run_dir, gen, log=self.logs.append, event=self.ev)

    def test_off_outside_lineage4_and_without_gen(self):
        self.assertIsNone(C.gate(self.tmp / "smoke-x", 1))
        self.assertIsNone(C.gate(self.run_dir, None))
        with mock.patch.dict(os.environ, {"JH_CONFORMANCE": "0"}):
            self.assertIsNone(C.gate(self.run_dir, 1))

    def test_once_per_generation(self):
        calls = []
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: (calls.append(t), self.rep(t, []))[1]):
            self.assertTrue(self.gate(2)["ok"])
            self.gate(2)
        self.assertEqual(calls, ["gen-2"])
        self.assertEqual([e["ok"] for e in self.events], [True])

    def test_repaired_live_mismatch_continues_and_records(self):
        reps = iter([self.rep("gen-3", [self.LIVE, self.HIST]), self.rep("gen-3-after-repair", [self.HIST])])
        boxes = [{"id": "i-1", "name": "b1"}]
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: next(reps)), \
                mock.patch.object(C, "campaign_boxes", return_value=boxes), \
                mock.patch.object(C, "repair_box", return_value={"box": "b1", "prepared": True}) as rb, \
                mock.patch.object(C, "drain_box") as db:
            rep = self.gate(3)
        self.assertTrue(rep["ok"])
        rb.assert_called_once()
        db.assert_not_called()
        self.assertFalse((self.run_dir / C.FAILED).exists())
        self.assertTrue((self.run_dir / "CONFORMANCE-REVIEW").exists())          # history: Hegemon reviews
        led = [json.loads(x) for x in (self.run_dir / "change-ledger.jsonl").read_text().splitlines()]
        self.assertEqual(led[-1]["kind"], "change-applied")
        self.assertIn("HISTORY", led[-1]["summary"])
        self.assertTrue(self.events[-1]["repaired"])
        base = json.loads((self.run_dir / "conformance" / "baseline.json").read_text())
        self.assertIn("auto-repair", base["why"])

    def test_drain_then_hold_when_repair_fails(self):
        reps = iter([self.rep("gen-4", [self.LIVE]), self.rep("a", [self.LIVE]), self.rep("b", [self.LIVE])])
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: next(reps)), \
                mock.patch.object(C, "campaign_boxes", return_value=[{"id": "i-1", "name": "b1"}]), \
                mock.patch.object(C, "repair_box", return_value={"box": "b1", "error": "x"}), \
                mock.patch.object(C, "drain_box", return_value="drained b1") as db:
            with self.assertRaises(RuntimeError):
                self.gate(4)
        db.assert_called_once()
        self.assertTrue((self.run_dir / C.FAILED).exists())
        self.assertTrue(self.events[-1]["held"])
        led = [json.loads(x) for x in (self.run_dir / "change-ledger.jsonl").read_text().splitlines()]
        self.assertEqual(led[-1]["kind"], "hold")
        with self.assertRaises(RuntimeError):   # the hold stays until Hegemon clears it
            self.gate(5)

    def test_unhold_rechecks_instead_of_reusing_the_held_report(self):
        """Lineage 9, Nov 24: after the cause was fixed and CONFORMANCE-FAILED removed, gate() raised the cached
        gen-0.json's HOLD again at every crash restart. A cached report that is not ok (or held) is archived and the
        check runs again; a cached OK report is still reused."""
        reps = iter([self.rep("gen-0", [self.LIVE]), self.rep("a", [self.LIVE]), self.rep("b", [self.LIVE])])
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: next(reps)), \
                mock.patch.object(C, "campaign_boxes", return_value=[{"id": "i-1", "name": "b1"}]), \
                mock.patch.object(C, "repair_box", return_value={"box": "b1", "error": "x"}), \
                mock.patch.object(C, "drain_box", return_value="drained b1"):
            with self.assertRaises(RuntimeError):
                self.gate(0)
        d = self.run_dir / "conformance"
        self.assertFalse(json.loads((d / "gen-0.json").read_text())["ok"])
        (d / "gen-0-after-repair.json").write_text("{}\n")   # remediate's re-probe report (check() writes it)
        (self.run_dir / C.FAILED).unlink()                    # Hegemon fixed the cause: un-held
        calls = []
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: (calls.append(t), self.rep(t, []))[1]):
            self.assertTrue(self.gate(0)["ok"])
            self.assertTrue(self.gate(0)["ok"])               # the fresh OK report is reused
        self.assertEqual(calls, ["gen-0"])
        self.assertTrue(json.loads((d / "gen-0.json").read_text())["ok"])
        self.assertEqual(len(list(d.glob("gen-0.held-*.json"))), 1)
        self.assertEqual(len(list(d.glob("gen-0-after-repair.held-*.json"))), 1)
        self.assertFalse((d / "gen-0-after-repair.json").exists())
        led = (self.run_dir / "change-ledger.jsonl").read_text()
        self.assertIn("un-held", led)

    def test_history_only_continues_without_repair(self):
        with mock.patch.object(C, "check", side_effect=lambda r, t, **k: self.rep(t, [self.HIST])), \
                mock.patch.object(C, "campaign_boxes", return_value=[]), \
                mock.patch.object(C, "repair_box") as rb:
            self.assertTrue(self.gate(6)["ok"])
        rb.assert_not_called()
        self.assertTrue((self.run_dir / "CONFORMANCE-REVIEW").exists())

    def test_host_env_repair_applies_to_every_round(self):
        WH.require_withheld(EX4, "the lineage-4 exam (the run is lineage-4: the repair reads its lab_commit)")
        host = {"where": "host", "key": "lab_commit (stage.exam.lab_commit, frozen)", "want": "cce64b7",
                "have": "cb81121", "ok": False}
        reps = iter([self.rep("gen-7", [host]), self.rep("gen-7-after-repair", [])])
        env = {k: v for k, v in os.environ.items() if k not in ("JH_LAB_COMMIT",)}
        from stage import round as R
        with mock.patch.object(R, "EXAM", R.EXAM), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(C, "check", side_effect=lambda r, t, **k: next(reps)), \
                mock.patch.object(C, "campaign_boxes", return_value=[]):
            self.assertTrue(self.gate(7)["ok"])
            self.assertEqual(os.environ.get("JH_LAB_COMMIT"), "cce64b7")
            os.environ.pop("JH_LAB_COMMIT")
            self.gate(7)                           # a second round of the generation reads the file: env repaired too
            self.assertEqual(os.environ.get("JH_LAB_COMMIT"), "cce64b7")
        self.assertTrue((self.run_dir / "CONFORMANCE-REVIEW").exists())

    def test_checker_error_is_loud_not_fatal(self):
        with mock.patch.object(C, "check", side_effect=ValueError("boom")):
            rep = self.gate(8)
        self.assertIsNone(rep["ok"])
        self.assertIn("CHECK ERROR", self.logs[0])
        self.assertFalse((self.run_dir / C.FAILED).exists())


@WH.skip_if_withheld(["pack/exams/lineage-8.json", "pack/exams/lineage-9.json"], "the lineage-8 and lineage-9 exams")
class TouchHook(unittest.TestCase):
    """D99: an Era-2 exam adds floor.touch:make_hook to every floor cell (stage/touchspec.py); expected() allows it
    (lineage 9's gen-0 gate held on 'compiled hooks within the exam's'). An Era-1 exam is unchanged."""
    EX8 = REPO / "pack" / "exams" / "lineage-8.json"
    EX9 = REPO / "pack" / "exams" / "lineage-9.json"

    def test_era2_allows_touch_and_compiled_hooks_pass(self):
        exp = C.expected(json.loads(self.EX9.read_text()))
        self.assertIn("floor.touch:make_hook", exp["hooks_allowed"])
        why = no_compile_inputs(self.EX9)      # the expected() half above ran everywhere
        if why:
            self.skipTest(why)
        code = ("import json; from stage import conformance as CF; p,e=CF.load_exam(%r); x=CF.expected(e); "
                "print(json.dumps([(n, w == f()) for n,w,f in CF.compiled_checks(e,x)]))" % str(self.EX9))
        out = subprocess.run(["python3", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=300,
                             env={**os.environ, "JH_EXAM": str(self.EX9)}, check=True).stdout
        rows = dict(json.loads(out.strip().splitlines()[-1]))
        self.assertTrue(rows["compiled hooks within the exam's"])

    def test_era1_unchanged(self):
        exp = C.expected(json.loads(self.EX8.read_text()))
        self.assertNotIn("floor.touch:make_hook", exp["hooks_allowed"])
        self.assertEqual(exp["hooks_allowed"], ["floor.liberrors:make_hook", "floor.vla:make_hook", "floor.vlm:make_hook"])


WORLD_L10 = {"finger_pads": "compliant", "actuators": "recorded", "LAB_RESQUEEZE": "1"}


def fake_lab(root: Path, pads: str, act: str | None, resq: str | None) -> Path:
    """A lab tree with the cell's default world variants and the executor's LAB_RESQUEEZE default (as lab 0c2757a /
    b069f37 write them)."""
    (root / "robots/lab_autonomy").mkdir(parents=True)
    (root / "robots/openyam_cell.usda").write_text(
        "#usda 1.0\n(\n)\ndef Xform \"cell\" (\n    variants = {\n"
        + (f'        string actuators = "{act}"\n' if act else "")
        + f'        string finger_pads = "{pads}"\n    }}\n)\n{{\n    variantSet "finger_pads" = {{\n'
          '        "rigid" { }\n        "compliant" { }\n    }\n}\n')
    (root / "robots/lab_autonomy/executor.py").write_text(
        f'import os\nRESQUEEZE = os.environ.get("LAB_RESQUEEZE", "{resq}") == "1"\n' if resq else "import os\n")
    return root


@WH.skip_if_withheld("pack/exams/lineage-9.json", "the lineage-9 exam")
class World(unittest.TestCase):
    """Lineage 10's world (lab world-l10 0c2757a: compliant pads, recorded actuators, LAB_RESQUEEZE default 1): with
    `world_marker.values` in the exam, a lab tree with the old defaults, LAB_RESQUEEZE=0 in a lane or a running server,
    or a task asking an old world value is a mismatch at generation 0's gate. Without the key (lineages 1-9): no rows."""
    EX9 = REPO / "pack" / "exams" / "lineage-9.json"

    def exam10(self):
        e = json.loads(self.EX9.read_text())
        return {**e, "lab_commit": "0c2757a", "world_marker": {"id": "world-l10", "values": dict(WORLD_L10)}}

    def test_no_key_no_rows(self):
        exp = C.expected(json.loads(self.EX9.read_text()))
        self.assertIsNone(exp["world"])
        rows = C.box_checks({"box": "b", "ready_lab": "b069f37", "lab_rev": "b069f37aa", "running_labs": [], "lanes": 0,
                             "world_lab": {"finger_pads": "rigid"}}, exp, None)
        self.assertFalse([r for r in rows if "world" in r["key"] or "RESQUEEZE" in r["key"]])

    def test_lab_world_reads_the_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(C.lab_world(fake_lab(Path(d) / "new", "compliant", "recorded", "1")), WORLD_L10)
            old = C.lab_world(fake_lab(Path(d) / "old", "rigid", None, None))
            self.assertEqual((old["finger_pads"], old["actuators"]), ("rigid", None))
            self.assertTrue(old["LAB_RESQUEEZE"].startswith("0"))
        real = Path("/data/jane-hegemon/lab/0c2757a")
        if real.is_dir():   # the real world-l10 tree on the devbox
            self.assertEqual(C.lab_world(real), WORLD_L10)

    def test_box_rows(self):
        exp = C.expected(self.exam10())
        self.assertEqual(exp["world"], WORLD_L10)
        base = {"box": "b", "ready_lab": "0c2757a", "lab_rev": "0c2757a8575", "running_labs": ["0c2757a"], "lanes": 2,
                "lane_labs": {"0c2757a": 2}, "lane_srcs": {"s": 2}, "hooks": {}, "camera": {"null": 2},
                "world_lab": dict(WORLD_L10), "world_env": {"unset": 3}, "world_lane_env": {"unset": 2},
                "world_kit": {}}
        bad = lambda r: {x["key"] for x in C.box_checks(r, exp, "s") if x["ok"] is False}   # noqa: E731
        self.assertEqual(bad(base), set())
        self.assertEqual(bad({**base, "world_lab": {"finger_pads": "rigid", "actuators": None, "LAB_RESQUEEZE": "0"}}),
                         {"lab tree world defaults (finger_pads, actuators, LAB_RESQUEEZE)"})
        self.assertEqual(bad({**base, "world_env": {"unset": 2, "0": 1}}), {"running servers' LAB_RESQUEEZE"})
        self.assertEqual(bad({**base, "world_lane_env": {"0": 1, "unset": 1}}), {"lineage lanes' LAB_RESQUEEZE (lane.sh)"})
        self.assertEqual(bad({**base, "world_kit": {"finger_pads=rigid": 4}}),
                         {"lineage lanes' task world keys (kit finger_pads / actuators / resqueeze)"})
        self.assertEqual(bad({**base, "world_kit": {"finger_pads=compliant": 4, "resqueeze=True": 4}}), set())
        # a box on the wrong lab commit: the lab rows catch it as before
        self.assertIn("READY.json lab_commit", bad({**base, "ready_lab": "b069f37"}))

    def test_host_rows(self):
        exam = self.exam10()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(C, "LAB_ROOT", Path(d)):
            fake_lab(Path(d) / "0c2757a", "rigid", "ideal", "0")
            with mock.patch.dict(os.environ, {"LAB_RESQUEEZE": "0"}):
                rows = []
                exp = C.expected(exam)
                lab = exp["lab_commit"]
                have = {k: v for k, v in C.lab_world(C.LAB_ROOT / lab).items() if k in C.WORLD_KEYS}
                self.assertNotEqual(have, exp["world"])
                self.assertFalse(os.environ.get("LAB_RESQUEEZE") in (None, exp["world"]["LAB_RESQUEEZE"]))
        self.assertEqual(C.task_world_problems(exam, WORLD_L10), [])
        with mock.patch.object(C, "REPO", Path(tempfile.mkdtemp())) as r:
            try:
                tid = sorted(exam["graduated"]["tasks"])[0]
                (r / "tasks" / tid).mkdir(parents=True)
                (r / "tasks" / tid / "task.json").write_text(json.dumps({"finger_pads": "rigid", "resqueeze": False}))
                self.assertEqual(C.task_world_problems(exam, WORLD_L10), [f"{tid} finger_pads=rigid", f"{tid} resqueeze=False"])
            finally:
                shutil.rmtree(r, ignore_errors=True)

    def test_box_script_reads_world(self):
        home = Path(tempfile.mkdtemp())
        try:
            fake_lab(home / "jh/lab/0c2757a", "rigid", "ideal", "1")
            (home / "jh/READY.json").write_text(json.dumps({"lab_commit": "0c2757a"}))
            lane = home / "jh/runs/jh-ab/jh-ab-001"
            lane.mkdir(parents=True)
            (lane / "lane.sh").write_text("export LAB_RESQUEEZE=0; cd $HOME/jh/lab/0c2757a || exit 7\n")
            ep = {"task": "T949", "jh": {"harness_dir": "/runs/lineage-10/x"},
                  "params": {"kit": {"tid": "T949", "finger_pads": "rigid"}}}
            (lane / "plan.json").write_text(json.dumps({"episodes": [ep]}))
            params = {"lab": "0c2757a", "since": time.time() - 3600, "marker": "/runs/lineage-10/", "src": None,
                      "dressing": None, "task_shas": {}, "world": WORLD_L10}
            p = subprocess.run(["timeout", "60", "python3", "-", json.dumps(params)], input=C.BOX_PY, text=True,
                               capture_output=True, env={**os.environ, "HOME": str(home)}, timeout=90)
            r = json.loads(next(x for x in p.stdout.splitlines() if x.startswith("CONFORMANCE "))[len("CONFORMANCE "):])
            self.assertEqual(r["world_lab"], {"finger_pads": "rigid", "actuators": "ideal", "LAB_RESQUEEZE": "1"})
            self.assertEqual(r["world_lane_env"], {"0": 1})
            self.assertEqual(r["world_kit"], {"finger_pads=rigid": 1})
            exp = C.expected({**self.exam10()})
            keys = {x["key"] for x in C.box_checks({"box": "fake", **r}, exp, None) if x["ok"] is False}
            self.assertTrue({"lab tree world defaults (finger_pads, actuators, LAB_RESQUEEZE)",
                             "lineage lanes' LAB_RESQUEEZE (lane.sh)",
                             "lineage lanes' task world keys (kit finger_pads / actuators / resqueeze)"} <= keys, keys)
        finally:
            shutil.rmtree(home, ignore_errors=True)


@WH.skip_if_withheld("pack/exams/lineage-9.json", "the lineage-9 exam")
class LibraryView(unittest.TestCase):
    """D108 rule 3: exam `library_view: "narrow"` (stage/viewspec.py). The host's compiled cells and every lineage lane
    on a box must run the exam's view: a lane running the wide view under a narrow exam fails generation 0's gate."""
    EX9 = REPO / "pack" / "exams" / "lineage-9.json"

    def compiled(self, exam_path: Path) -> dict:
        why = no_compile_inputs(exam_path)
        if why:
            self.skipTest(why)
        code = ("import json; from stage import conformance as CF; p,e=CF.load_exam(%r); x=CF.expected(e); "
                "print(json.dumps([(n, w == f()) for n,w,f in CF.compiled_checks(e,x)]))" % str(exam_path))
        out = subprocess.run(["python3", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=300,
                             env={**os.environ, "JH_EXAM": str(exam_path)}, check=True).stdout
        return dict(json.loads(out.strip().splitlines()[-1]))

    def test_lineage9_is_wide_and_unchanged(self):
        exp = C.expected(json.loads(self.EX9.read_text()))
        self.assertNotIn("library_view", exp)   # without the key: exactly the rows and values of before
        self.assertNotIn("floor.view:make_hook", exp["hooks_allowed"])
        rows = self.compiled(self.EX9)
        self.assertNotIn("compiled library view", rows)
        self.assertTrue(rows["compiled hooks within the exam's"])

    def test_narrow_exam_compiles_narrow(self):
        e = json.loads(self.EX9.read_text())
        e["library_view"] = "narrow"
        d = Path(tempfile.mkdtemp())
        try:
            p = d / "lineage-10.json"
            p.write_text(json.dumps(e))
            self.assertIn("floor.view:make_hook", C.expected(e)["hooks_allowed"])
            rows = self.compiled(p)
            self.assertTrue(rows["compiled library view"])
            self.assertTrue(rows["compiled hooks within the exam's"])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_box_row(self):
        e = json.loads(self.EX9.read_text())
        e["library_view"] = "narrow"
        exp = C.expected(e)
        base = {"box": "b", "ready_lab": exp["lab_commit"], "lab_rev": exp["lab_commit"], "running_labs": [],
                "lanes": 2, "lane_labs": {exp["lab_commit"]: 2}, "hooks": {}}
        bad = {r["key"] for r in C.box_checks({**base, "library_view": {"wide": 1, "narrow": 3}}, exp, None)
               if r["ok"] is False}
        self.assertIn("lineage lanes' library view", bad)
        ok = {r["key"] for r in C.box_checks({**base, "library_view": {"narrow": 4}}, exp, None) if r["ok"] is False}
        self.assertNotIn("lineage lanes' library view", ok)
        exp9 = C.expected(json.loads(self.EX9.read_text()))
        keys = {r["key"] for r in C.box_checks({**base, "lane_labs": {exp9["lab_commit"]: 2}}, exp9, None)}
        self.assertNotIn("lineage lanes' library view", keys)   # lineage 9: no row unless a lane reports a view
        bad9 = {r["key"] for r in C.box_checks({**base, "lane_labs": {exp9["lab_commit"]: 2},
                                                 "library_view": {"narrow": 1}}, exp9, None) if r["ok"] is False}
        self.assertIn("lineage lanes' library view", bad9)

    def test_probe_counts_views(self):
        home = Path(tempfile.mkdtemp())
        try:
            (home / "jh").mkdir()
            (home / "jh/READY.json").write_text(json.dumps({"lab_commit": "0c2757a"}))
            lane = home / "jh/runs/jh-x/jh-x-001"
            lane.mkdir(parents=True)
            (lane / "lane.sh").write_text("cd $HOME/jh/lab/0c2757a || exit 7\n")
            jh = {"harness_dir": "/runs/lineage-10/x"}
            eps = [{"task": "T959", "jh": jh, "hooks": ["floor.view:make_hook", "floor.liberrors:make_hook"],
                    "crystal": {"library": "x", "view": "narrow"}},
                   {"task": "P4a", "jh": jh, "hooks": ["floor.vla:make_hook"], "crystal": {"library": "x"}}]
            (lane / "plan.json").write_text(json.dumps({"episodes": eps}))
            params = {"lab": "0c2757a", "since": time.time() - 3600, "marker": "/runs/lineage-10/", "src": None,
                      "dressing": None, "task_shas": {}}
            p = subprocess.run(["timeout", "60", "python3", "-", json.dumps(params)], input=C.BOX_PY, text=True,
                               capture_output=True, env={**os.environ, "HOME": str(home)}, timeout=90)
            r = json.loads(next(x for x in p.stdout.splitlines() if x.startswith("CONFORMANCE "))[len("CONFORMANCE "):])
            self.assertEqual(r["library_view"], {"narrow": 1, "wide": 1})
        finally:
            shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class CampaignBoxesBooked(unittest.TestCase):
    """A runner on booked lanes (scripts/rehearse.py JH_REHEARSE_BOXES) probes only its booked boxes, not every box of a
    shared campaign (jh-l12-rehearse, Nov 29: conformance-g0-boxes read set-2/4/6 of jh-era2-set beside booked set-1)."""

    def test_only_booked_boxes_under_a_rehearsal(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            boxes = [{"id": i, "name": n, "campaign": "jh-era2-set", "state": "running", "ready": True}
                     for i, n in (("i-a", "set-1"), ("i-b", "set-2"), ("i-c", "set-4"))]
            boxes.append({"id": "i-d", "name": "f3", "campaign": "jh-era2-f3", "state": "running", "ready": True})
            (td / "status.json").write_text(json.dumps({"boxes": boxes}))
            run = td / "run"
            run.mkdir()
            (run / "capacity.json").write_text(json.dumps({"campaign": "jh-era2-set"}))
            out = td / "out"
            out.mkdir()
            (out / "REHEARSAL.json").write_text("{}")
            with mock.patch.object(C, "FLEET_STATUS", td / "status.json"):
                with mock.patch.dict(os.environ, {"JH_REHEARSE_BOXES": "", "JH_REFERENCE_ARM_BOXES": ""}):
                    self.assertEqual([b["id"] for b in C.campaign_boxes(run)], ["i-a", "i-b", "i-c"])   # a lineage: unchanged
                with mock.patch.dict(os.environ, {"JH_REHEARSE_BOXES": "i-a:8", "JH_REHEARSE_OUT": str(out),
                                                  "JH_REFERENCE_ARM_BOXES": ""}):
                    self.assertEqual([b["id"] for b in C.campaign_boxes(run)], ["i-a"])
