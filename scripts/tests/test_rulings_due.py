"""Rulings due at a lineage (scripts/rulings_due.py, lineages/rulings-due.json; overseer's order Nov 25 2026).

    timeout 300 nice -n 19 python3 -m unittest discover -s scripts/tests -p test_rulings_due.py

Read-only on the repo: every case that changes something works on a copy in a temporary directory.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("rulings_due_t", REPO / "scripts" / "rulings_due.py")
RD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RD)
REG = REPO / "lineages" / "rulings-due.json"
LOG = REPO / "docs" / "decisions" / "index.md"
TID = re.compile(r"\bT\d{3,4}\b")


def entry(reg: dict, oid: str) -> dict:
    return next(o for o in reg["obligations"] if o["id"] == oid)


class Fixture(unittest.TestCase):
    """A tree shaped like today's main for the proofs that read files: the lineage-11 exam and this script."""

    def setUp(self):
        WH.require_withheld(REPO / "pack" / "exams" / "lineage-11.json", "the lineage-11 exam")
        self.tmp = Path(tempfile.mkdtemp(prefix="rulings-due-"))
        (self.tmp / "pack" / "exams").mkdir(parents=True)
        (self.tmp / "scripts").mkdir()
        shutil.copy(REPO / "pack" / "exams" / "lineage-11.json", self.tmp / "pack" / "exams" / "lineage-11.json")
        shutil.copy(REPO / "scripts" / "rulings_due.py", self.tmp / "scripts" / "rulings_due.py")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class D108Rule11b(Fixture):
    def test_fails_on_todays_main_then_passes_with_the_sandbox(self):
        o = entry(json.loads(REG.read_text()), "D108-11b")
        self.assertEqual(o["due"], 11)
        res, _ = RD.run_proof(o, 11, self.tmp)          # main today: no floor/epsandbox.py, no exam key
        self.assertEqual(res, "FAIL")
        (self.tmp / "floor").mkdir()
        (self.tmp / "floor" / "epsandbox.py").write_text("# sandbox\n")
        self.assertEqual(RD.run_proof(o, 11, self.tmp)[0], "FAIL")    # code alone is not enough: the exam must ask
        p = self.tmp / "pack" / "exams" / "lineage-11.json"
        e = json.loads(p.read_text())
        e["episode_sandbox"] = "bwrap"
        p.write_text(json.dumps(e))
        self.assertEqual(RD.run_proof(o, 11, self.tmp)[0], "OK")

    def test_fails_in_this_checkout_while_the_sandbox_is_not_on_main(self):
        if (REPO / "floor" / "epsandbox.py").exists():
            self.skipTest("the episode sandbox is in this checkout")
        o = entry(json.loads(REG.read_text()), "D108-11b")
        self.assertEqual(RD.run_proof(o, 11)[0], "FAIL")
        res = RD.check(11, "freeze", REG, LOG)
        self.assertFalse(res["ok"])
        self.assertIn(("D108-11b", "FAIL"), [(r["id"], r["result"]) for r in res["rows"]])


class Lineage12Probes(Fixture):
    """jh-l12-rulingsdue (Nov 29): the sandbox may come from the operator file; D99 note 7 counts only tasks authored
    for lineage 12 or later; the wave fit reads the capacity plan's nights_max."""

    def probe(self, *args, env=None, cwd=None):
        e = dict(os.environ, **(env or {}))
        e.pop("JH_RULINGS_DUE_ACTIVE", None)
        return subprocess.run([sys.executable, "scripts/rulings_due.py", "probe", *args], cwd=cwd or self.tmp, env=e,
                              capture_output=True, text=True, timeout=120)

    def test_sandbox_by_the_operator_file_for_the_exam_real_path(self):
        o = entry(json.loads(REG.read_text()), "D108-11b")
        (self.tmp / "floor").mkdir()
        (self.tmp / "floor" / "epsandbox.py").write_text("# sandbox\n")
        exam = self.tmp / "pack" / "exams" / "lineage-11.json"
        iso = self.tmp / "cell-isolation.json"
        iso.write_text(json.dumps({"/elsewhere/pack/exams/lineage-11.json": {"episode_sandbox": "bwrap"}}))
        with unittest.mock.patch.dict(os.environ, {"JH_CELL_ISOLATION_FILE": str(iso)}):
            self.assertEqual(RD.run_proof(o, 11, self.tmp)[0], "FAIL")       # another path's entry does not count
            iso.write_text(json.dumps({os.path.realpath(exam): {"episode_sandbox": "bwrap"}}))
            self.assertEqual(RD.run_proof(o, 11, self.tmp)[0], "OK")
            iso.write_text(json.dumps({os.path.realpath(exam): {"episode_sandbox": "off"}}))
            self.assertEqual(RD.run_proof(o, 11, self.tmp)[0], "FAIL")
        r = self.probe("isolation", str(exam), "task_package_text", env={"JH_CELL_ISOLATION_FILE": str(iso)})
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_ft_routines_counts_only_tasks_authored_for_12_on(self):
        exam = self.tmp / "pack" / "exams" / "lineage-12.json"
        exam.write_text(json.dumps({"first_time": {"tasks": {"T0001": {}, "T0002": {}}}}))
        shim = '"""doc"""\nfrom tasks.kit.routine import PickPlace\n\n\nclass Routine(PickPlace):\n    pass\n'
        own = shim + "\n\ndef extra():\n    return 1\n"
        for t, af, code in (("T0001", 10, own), ("T0002", 12, shim)):
            (self.tmp / "tasks" / t).mkdir(parents=True)
            (self.tmp / "tasks" / t / "task.json").write_text(json.dumps({"authored_for": af}))
            (self.tmp / "tasks" / t / "routine.py").write_text(code)
        r = self.probe("ft-routines", str(exam), "12")
        self.assertEqual(r.returncode, 0, r.stdout)       # the ramp task keeps its routine; the new one is a shim
        self.assertIn("authored for lineage 12+: 1, with routine code of their own: 0", r.stdout)
        (self.tmp / "tasks" / "T0002" / "routine.py").write_text(own)
        r = self.probe("ft-routines", str(exam), "12")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIsNone(TID.search(r.stdout))

    def test_wave_fit_reads_nights_max_of_the_capacity_plan(self):
        r = self.probe("wave-fit", "11", cwd=REPO)        # lineage 11: nights_max 3 on its own measured model fits
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("nights_max 3", r.stdout)
        r = self.probe("wave-fit", "99", cwd=REPO)
        self.assertEqual(r.returncode, 1)


class Coverage(unittest.TestCase):
    def test_todays_log_is_fully_covered_and_the_register_is_clean(self):
        reg, errs = RD.load_register(REG)
        self.assertEqual(errs, [])
        self.assertEqual(RD.uncovered(LOG.read_text(), reg), [])

    def test_a_new_mandatory_sentence_is_uncovered_and_fails_the_check(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "index.md"
            log.write_text(LOG.read_text() + "\n## D999: a test ruling (overseer)\n\n- **Rule.** The lane image "
                           "check is mandatory at lineage 13. Nothing else changes.\n")
            reg = json.loads(REG.read_text())
            unc = RD.uncovered(log.read_text(), reg)
            self.assertEqual(len(unc), 1)
            self.assertIn("mandatory at lineage 13", unc[0][1])
            res = RD.check(12, "freeze", REG, log, run=False)
            self.assertFalse(res["ok"])
            self.assertEqual(res["counts"]["uncovered"], 1)
            # covered once the register gets an entry quoting it
            reg["ignore"].append({"quote": "The lane image check is mandatory at lineage 13.", "reason": "test",
                                  "reviewed": {"by": "test"}})
            self.assertEqual(RD.uncovered(log.read_text(), reg), [])

    def test_every_due_phrase_of_the_brief_is_scanned(self):
        for s in ("X is mandatory at lineage 14.", "It returns at lineage 14.", "T is held for lineage 14.",
                  "Do it by the lineage-14 freeze.", "It must not slip.", "Purge at the next boundary.",
                  "Run it before any sealed final.", "At lineage 14 the key ships.", "From lineage 14 on, X."):
            self.assertTrue(RD.DUE_RE.search(s), s)


class Gate(unittest.TestCase):
    def reg(self, d, obligations, ignore=()):
        p = Path(d) / "reg.json"
        p.write_text(json.dumps({"obligations": obligations, "ignore": list(ignore)}))
        return p

    def ob(self, oid, due, proof, **kw):
        o = {"id": oid, "source": {"ref": "t"}, "quote": "a quote long enough to count here", "who": "t", "due": due,
             "proof": proof, "status": {"state": "x"}, "signed": None}
        o.update(kw)
        return o

    def test_manual_passes_only_with_a_dated_signoff(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.md"
            log.write_text("# log\n")
            m = self.ob("m1", 11, {"kind": "manual", "show": "the listing"})
            self.assertFalse(RD.check(11, "freeze", self.reg(d, [m]), log)["ok"])
            m["signed"] = {"by": "Hegemon", "at": "2026-11-26", "evidence": "listing read 10:00Z"}
            res = RD.check(11, "freeze", self.reg(d, [m]), log)
            self.assertTrue(res["ok"], res)
            m["signed"] = {"by": "Hegemon", "evidence": "no date"}
            self.assertFalse(RD.check(11, "freeze", self.reg(d, [m]), log)["ok"])

    def test_selection_due_standing_and_superseded(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.md"
            log.write_text("# log\n")
            ok = {"kind": "cmd", "cmd": "timeout 5 true"}
            bad = {"kind": "cmd", "cmd": "timeout 5 false"}
            obs = [self.ob("future", 13, bad), self.ob("final", "before every final", bad),
                   self.ob("old", 9, ok), self.ob("freeze", "every freeze", ok),
                   self.ob("gone", 10, bad, status={"state": "superseded", "superseded_by": "Dx"})]
            res = RD.check(12, "freeze", self.reg(d, obs), log)
            self.assertEqual(sorted(r["id"] for r in res["rows"]), ["freeze", "old"])
            self.assertTrue(res["ok"])
            res = RD.check(12, "final", self.reg(d, obs), log)
            self.assertIn("final", [r["id"] for r in res["rows"]])
            self.assertFalse(res["ok"])

    def test_closed_is_only_for_a_dated_once_entry_with_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.md"
            log.write_text("# log\n")
            bad = {"kind": "manual", "show": "x"}
            old = self.ob("old", 4, bad, scope="once", status={"state": "closed", "reason": "historical: lapsed"})
            res = RD.check(12, "freeze", self.reg(d, [old]), log)
            self.assertEqual(res["rows"], [])
            self.assertTrue(res["ok"], res)
            for o in (self.ob("st", "every freeze", bad, scope="from", status={"state": "closed", "reason": "r"}),
                      self.ob("fr", 9, bad, scope="from", status={"state": "closed", "reason": "r"}),
                      self.ob("nr", 4, bad, scope="once", status={"state": "closed"}),
                      self.ob("sp", 4, bad, scope="once", status={"state": "superseded"})):
                res = RD.check(12, "freeze", self.reg(d, [o]), log)
                self.assertFalse(res["ok"], o["id"])
                self.assertTrue(res["errors"], o["id"])

    def test_a_standing_signoff_holds_only_for_the_lineage_it_names(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.md"
            log.write_text("# log\n")
            sg = {"by": "Hegemon", "at": "2026-11-29", "evidence": "suites green on the exam commit"}
            st = self.ob("st", "every freeze", {"kind": "manual", "show": "x"}, scope="from", signed=dict(sg))
            once = self.ob("once", 10, {"kind": "manual", "show": "x"}, scope="once", signed=dict(sg))
            self.assertFalse(RD.check(12, "freeze", self.reg(d, [st]), log)["ok"])     # no lineage named
            st["signed"]["lineage"] = 12
            self.assertTrue(RD.check(12, "freeze", self.reg(d, [st]), log)["ok"])
            self.assertFalse(RD.check(13, "freeze", self.reg(d, [st]), log)["ok"])    # not carried to 13
            self.assertTrue(RD.check(13, "freeze", self.reg(d, [once]), log)["ok"])  # a dated once-entry holds

    def test_after_draw_entries_are_asked_after_the_draw_not_at_the_freeze(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.md"
            log.write_text("# log\n")
            m = {"kind": "manual", "show": "the purge listing after the draw"}
            obs = [self.ob("purge", "every freeze", m, phase="after-draw"), self.ob("pre", 12, {"kind": "cmd", "cmd": "timeout 5 true"})]
            res = RD.check(12, "freeze", self.reg(d, obs), log)
            self.assertEqual([r["id"] for r in res["rows"]], ["pre"])
            self.assertTrue(res["ok"])
            res = RD.check(12, "after-draw", self.reg(d, obs), log)
            self.assertEqual([r["id"] for r in res["rows"]], ["purge"])
            self.assertFalse(res["ok"])                       # unsigned manual
        reg = json.loads(REG.read_text())
        self.assertEqual(entry(reg, "L12-purgedraw").get("phase"), "after-draw")

    def test_proof_lint_refuses_unbounded_and_writing_commands(self):
        with tempfile.TemporaryDirectory() as d:
            for c in ("true", "timeout 5 echo x > out.txt", "timeout 5 rm -f x", "timeout 5 git push origin x",
                      "timeout 5 sed -i s/a/b/ f", "timeout 5 systemctl --user restart x"):
                _, errs = RD.load_register(self.reg(d, [self.ob("c", 11, {"kind": "cmd", "cmd": c})]))
                self.assertTrue(errs, c)
            _, errs = RD.load_register(self.reg(d, [self.ob("c", 11, {"kind": "cmd",
                                                                      "cmd": "timeout 5 grep -q x f 2>/dev/null"})]))
            self.assertEqual(errs, [])

    def test_register_proofs_pass_the_lint(self):
        _, errs = RD.load_register(REG)
        self.assertEqual(errs, [])
        for o in json.loads(REG.read_text())["obligations"]:
            p = o["proof"]
            if isinstance(p, dict) and p.get("kind") == "cmd":
                self.assertRegex(p["cmd"], r"^\s*timeout \d+", o["id"])


class NoTaskIdPrinted(unittest.TestCase):
    def test_no_task_id_in_the_register_or_the_output(self):
        self.assertIsNone(TID.search(REG.read_text()), "a task id is written in the register")
        env = dict(os.environ)
        env.pop("JH_RULINGS_DUE_ACTIVE", None)
        for n in ("11", "12"):
            r = subprocess.run([sys.executable, str(REPO / "scripts" / "rulings_due.py"), "--lineage", n, "--json"],
                               cwd=REPO, env=env, capture_output=True, text=True, timeout=600)
            self.assertIn(r.returncode, (0, 1))
            self.assertIsNone(TID.search(r.stdout + r.stderr), f"lineage {n}: a task id was printed")
            json.loads(r.stdout)

    def test_reentry_is_refused(self):
        env = dict(os.environ, JH_RULINGS_DUE_ACTIVE="1")
        r = subprocess.run([sys.executable, str(REPO / "scripts" / "rulings_due.py"), "--lineage", "11"],
                           cwd=REPO, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("re-entry", r.stderr)


if __name__ == "__main__":
    unittest.main()
