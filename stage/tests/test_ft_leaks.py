"""D44 cold exposure, proved: first-time tasks and their sealed validation runs never reach Jane's day shifts, nights,
rehearsals, library, night workspace (bwrap), realtime memory, the drafter's dossier or a drafter-visible diagnostic.

Synthetic tasks only (stage/tests/ftfakes.py). The leak greps look for every first-time task id, its distinctive task
words (stage.firsttime.task_words) and the validation runs' ids and seeds."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stage import firsttime as FT
from stage import round as R
from stage.tests import ftfakes
from stage.tests.test_firsttime import frozen_exam

REPO = Path(__file__).resolve().parents[2]
VALIDATION_RUN_ID = "ftval-7c1e9a"
VALIDATION_SEED = 960017


def grep_tree(root: Path, needles: list[str], skip=lambda p: False) -> list[str]:
    hits = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or skip(p):
            continue
        text = p.read_text(errors="replace").lower()
        hits += [f"{p.relative_to(root)}: {n}" for n in needles if n.lower() in text]
    return hits


class ColdExposure(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ft-leaks-"))
        self.tasks = ftfakes.make_tasks(self.tmp / "tasks", 6)
        self.dev = sorted(self.tasks)[:4]
        self.e = frozen_exam(self.tasks, self.dev)
        self.words = sorted({w for t in self.tasks for w in FT.task_words(json.loads((self.tmp / "tasks" / t / "task.json").read_text()))})
        self.needles = sorted(self.tasks) + self.words
        # a sealed validation run of one task (what ft-tasks writes under sealed/ft-validate/<TID>/)
        v = self.tmp / "sealed" / "ft-validate" / self.dev[0] / VALIDATION_RUN_ID
        v.mkdir(parents=True)
        (v / "rows.json").write_text(json.dumps([{"scenario": f"{self.dev[0]}/nominal/reg", "seed": VALIDATION_SEED,
                                                  "run": VALIDATION_RUN_ID, "frame": "frame_000.png"}]))
        self.run = self.tmp / "runs" / "lineage-3"
        self.run.mkdir(parents=True)
        self.cand = self.tmp / "cand"
        shutil.copytree(REPO / "jane", self.cand, ignore=shutil.ignore_patterns("library", "models", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_round(self):
        with mock.patch.object(R, "EXAM", self.e), mock.patch.object(R, "LIBS", self.tmp / "libs"):
            st = R.do_round(self.run, "g0-seed", self.cand, True)
            scen = {"scenarios": R.known_scenarios("dev", self.e) + FT.dev_scenarios(self.e), "reps": 4}
            sf = self.tmp / "scen.json"
            sf.write_text(json.dumps(scen))
            rows = R.do_eval(self.run, "g0-seed", self.cand, "dev", "g0-dev", sf, True)
        return st, rows

    def test_round_day_night_library_are_cold(self):
        st, rows = self.fake_round()
        rd = self.run / "rounds" / "g0-seed"
        # the scored dev arms do carry the first-time cells (that is where F comes from) ...
        dev = json.loads((rd / "arms" / "dev-off.json").read_text())
        self.assertEqual(sum(1 for r in dev if FT.tid_of(r["scenario"])), len(FT.dev_off_cells(self.e)))
        self.assertEqual({r["part"] for r in rows}, {"known", "first_time"})
        # ... and nothing else of the round does: day shifts, nights, libraries, round.json
        day = json.loads((rd / "arms" / "day.json").read_text())
        self.assertTrue(day)
        self.assertFalse([r for r in day if FT.tid_of(r["scenario"])])
        skip = lambda p: p.parent.name == "arms" and p.name.startswith("dev-")  # noqa: E731
        self.assertEqual(grep_tree(rd, self.needles + [VALIDATION_RUN_ID, str(VALIDATION_SEED)], skip), [])
        for lib in st["library_outs"]:
            self.assertEqual(grep_tree(Path(lib), self.needles + [VALIDATION_RUN_ID, str(VALIDATION_SEED)]), [])
        # the first-time event: F, K, O and counts only
        evs = [json.loads(x) for x in (self.run / "events.jsonl").read_text().splitlines()]
        ft = [e for e in evs if e["event"] == "first-time"]
        self.assertEqual(len(ft), 1)
        self.assertEqual(set(ft[0]) >= {"F", "K", "O", "ft_scenarios", "ft_cells", "arm", "split"}, True)
        self.assertFalse(any(t in json.dumps(ft[0]) for t in self.tasks))

    def test_day_shifts_rehearsals_and_guard_refuse_first_time_cells(self):
        cell = FT.dev_off_cells(self.e)[0]
        with mock.patch.object(R, "EXAM", self.e):
            for split in ("train", "guard"):
                with self.assertRaises(ValueError):
                    R.run_cells(self.run, "c", "rehearse", split, [cell], self.tmp / "lib", False, None, True, self.tmp / "o")
                with self.assertRaises(ValueError):
                    R.run_cells(self.run, "c", "day", split, [{"scenario": "Ft3-0a1b2c3d", "rep": 0, "seed": 940100}],
                                self.tmp / "lib", True, None, True, self.tmp / "o")
            self.assertTrue(R.run_cells(self.run, "c", "dev-off", "dev", [cell], self.tmp / "lib", False, None, True,
                                        self.tmp / "o"))

    def test_the_night_takes_train_shifts_only(self):
        from veil import logs as VL  # noqa: PLC0415
        d = self.tmp / "shifts" / "day" / "x"
        d.mkdir(parents=True)
        s = VL.Shift(dir=d, result={}, spec={"floor": {"split": "dev"}}, scenario=f"{self.dev[0]}/nominal/reg",
                     seed=960000, rep=0)
        with self.assertRaises(VL.SplitError):
            VL.check_train(s)
        s2 = VL.Shift(dir=d, result={}, spec={"floor": {"split": "train"}}, scenario=f"{self.dev[0]}/nominal/reg",
                      seed=VALIDATION_SEED, rep=0)
        with self.assertRaises(VL.SplitError):               # a validation seed (dev range) never reaches a night
            VL.check_train(s2)

    def test_the_night_sandbox_cannot_see_sealed(self):
        from night import sandbox as SB  # noqa: PLC0415
        rt = self.tmp / "floor" / "rt" / "k"
        for d in ("py", "cpython", "lab", "phi", "net", "etc"):
            (rt / d).mkdir(parents=True, exist_ok=True)
        for f in ("hosts", "hosts-offline", "resolv.conf"):
            (rt / "etc" / f).write_text("")
        for f in ("passwd", "group"):
            (rt / f).write_text("")
        sb = SB.Sandbox(rt=rt, work=self.tmp / "floor" / "n-1" / "work", home=self.tmp / "floor" / "n-1" / "home",
                        uid=os.getuid(), gid=os.getgid())
        argv = sb.argv(["true"])
        self.assertFalse([a for a in argv if "/data/jane-hegemon" in a or "sealed" in a or "ft-validate" in a])
        for src in ("/data/jane-hegemon/sealed", "/data/jane-hegemon/sealed/ft-validate", "/data/jane-hegemon"):
            bad = SB.Sandbox(rt=rt, work=sb.work, home=sb.home, uid=sb.uid, gid=sb.gid, ro=[(Path(src), "/work/ref")])
            with self.assertRaises(SB.SandboxError):
                bad.argv(["true"])
        self.assertIn("/data/jane-hegemon", SB.FORBIDDEN)

    def test_realtime_keeps_no_memory_across_shifts(self):
        from floor import realtime as RT  # noqa: PLC0415
        calls = []

        class GW:
            def configured(self):
                return True

            def ask(self, system, text, images, **kw):
                calls.append((system, text))
                return {"ok": True, "text": '{"action": "RETRY_STAGE", "why": "x"}', "latency_ms": 1.0, "usd": 0.0}

        cwd = os.getcwd()
        os.chdir(self.tmp)
        before = sorted(p.name for p in self.tmp.iterdir())
        try:
            a = RT.Realtime({}, jane_dir=REPO / "jane", gateway=GW())
            a.ask("first shift: the cup slid off the left gripper", [], RT.DECIDE_ACTIONS, moment="decide")
            b = RT.Realtime({}, jane_dir=REPO / "jane", gateway=GW())   # the next shift: a new Realtime (a new process)
            b.ask("second shift: a question", [], RT.DECIDE_ACTIONS, moment="decide")
        finally:
            os.chdir(cwd)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], calls[1][0])                    # the same notes, nothing learned in between
        self.assertNotIn("first shift", calls[1][0] + calls[1][1])    # no history: one stateless call per moment
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before)   # no notes, caches or session files
        self.assertFalse(re.search(r"history|session|cache", " ".join(vars(b))))

    def test_diagnostics_never_name_a_first_time_task(self):
        st, rows = self.fake_round()
        ev = self.run / "evals"
        ev.mkdir()
        bad = [{**r, "score": 0.0} if r["part"] == "first_time" else r for r in rows]   # everyone fails first-time
        for tag in ("g0-dev", "g1-a-dev", "g1-b-dev"):
            (ev / f"{tag}.json").write_text(json.dumps(bad))
        (self.run / "state.json").write_text(json.dumps({"gen": 1, "examDigest": "x", "champion": {"id": "g0-seed"}}))
        ex = self.tmp / "exam.json"
        ex.write_text(json.dumps(self.e))
        p = subprocess.run(["timeout", "120", "python3", str(REPO / "pack" / "diagnostics.py"), str(self.run), "--emit"],
                           capture_output=True, text=True, env={**os.environ, "JH_EXAM": str(ex), "PYTHONPATH": str(REPO)})
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        files = list((self.run / "diagnostics").glob("*.json"))
        self.assertTrue(files)
        out = p.stdout + p.stderr + "".join(f.read_text() for f in files)
        self.assertIn("P4a/", out)                     # the detectors ran on the known part (they name its scenarios)
        self.assertFalse([n for n in self.needles if n.lower() in out.lower()], out[:2000])

    def test_no_jane_or_drafter_path_reads_sealed(self):
        hits = []
        for d in ("night", "floor", "veil", "jane", "pack"):
            for p in (REPO / d).rglob("*"):
                if p.is_file() and p.suffix in (".py", ".ts", ".md", ".json", ".txt") and "tests" not in p.parts \
                        and not re.fullmatch(r"ADOPTION-RULE\.lineage-\d+\.md", p.name):
                    # a lineage's adoption rule (operator record, generated by scripts/lineages.py from the previous
                    # one) names where validation evidence lives; neither Jane nor the drafter reads it
                    t = p.read_text(errors="replace")
                    if "ft-validate" in t or "/sealed" in t:
                        hits.append(str(p.relative_to(REPO)))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
