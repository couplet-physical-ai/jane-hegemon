"""Lineage 11 on (Hegemon, Nov 25; jh-l11-planfix): `era2.py plan` takes withdrawn and reserve tasks out of every pool
BEFORE any draw (the pick-and-place known draw, the first-time and direct-known draws), so a withdrawn task never holds
a place another task would have had (in lineage 11 a withdrawn task held a family's place and its re-issue never
entered).
A `--reserve` task (D127 rulings 6, 11) is withdrawn the same way, recorded in era2.reserve with `retention: true`,
and a READY one still counts toward a NEW family's entry minimum. Lineage 10 (n <= 10) is byte for byte as before:
compared with scripts/era2.py at BASE (the commit before the change), loaded from git.

    timeout 900 python3 -m unittest scripts.tests.test_l11_planfix
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests import test_era2 as T2
from stage import families as FAM
from stage.tests import ftfakes
from ci import withheld as WH

E2, L = T2.E2, T2.L

REPO = Path(__file__).resolve().parents[2]
BASE = "51ca73b6"   # origin/main before jh-l11-planfix: scripts/era2.py as lineage 10's exam was planned
SAT = "saturated: won every cell (test)"


def _before():
    """scripts/era2.py at BASE as a module (None when the commit is not in this clone)."""
    try:
        src = subprocess.run(["git", "show", f"{BASE}:scripts/era2.py"], cwd=REPO, capture_output=True, text=True,
                             timeout=60, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    d = Path(tempfile.mkdtemp(prefix="era2-before-")) / "scripts"
    d.mkdir()
    (d / "era2.py").write_text(src)
    spec = importlib.util.spec_from_file_location("jh_era2_before", d / "era2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.REPO = E2.REPO   # every repo default as the module under test has it (seed_pages, frozen_compiler, ...)
    for f in vars(mod).values():
        if callable(f) and getattr(f, "__defaults__", None):
            f.__defaults__ = tuple(E2.REPO if x == d.parent else x for x in f.__defaults__)
    return mod


OLD = _before()


def dump(out: dict) -> str:
    return json.dumps(out, indent=1, sort_keys=True, default=str)


class World:
    """Lineage10Freeze's world (lineage m = 9's exam: 6 pick-and-place known T401-T406, families 1 and 3 entered;
    new family 5 with T801 direct-known and T802-T804 first-time; T802, T803 reach Jane, T804 does not), plus T805, a
    fourth family-5 first-time task that reaches Jane. Family 5's first-time target is 3: the seeded room-balanced
    draw (D88) takes three of the four."""

    def make(self, d: Path, reissue: tuple[str, str] | None = None):
        ex, td, ledger, tg, used = T2.Lineage10Freeze().world(d)
        ftfakes.make_tasks(td, 1, first=805)
        tj = json.loads((td / "T805" / "task.json").read_text())
        c = tj["conditions"][1]
        (td / "T805" / "task.json").write_text(json.dumps({
            **tj, "family": 5, "origin": "first-time", "pool": "ready", "room": "room-x5", "authored_for": 5,
            "jane_smoke": {"lab": "0c2757a", c: "n 4: won with Jane calls 2, won with 0 calls 2, lost with calls 0, "
                                                "lost with 0 calls 0"}}))
        ledger["tasks"].append({"task": "T805", "lighting_label": "normal"})
        if reissue:   # (re-issue, parent): the re-issue's task.json names its parent
            t, p = reissue
            tj = json.loads((td / t / "task.json").read_text())
            (td / t / "task.json").write_text(json.dumps({**tj, "derived_from": {"task": p, "why": "re-issue"}}))
        return ex, td, ledger, tg, used

    def plan(self, mod, n: int, d: Path, reissue=None, **kw):
        ex, td, ledger, tg, used = self.make(d, reissue)
        tg = {**tg, **kw.pop("targets", {})}
        return mod.plan_step(n - 8, n, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                             allow_short="D107 rule 2: test", **kw)


def fam_ft(e: dict, f: int) -> list[str]:
    return sorted(t for t, sp in ((e.get("first_time") or {}).get("tasks") or {}).items() if sp.get("family") == f)


class WithdrawnBeforeTheDraw(World, unittest.TestCase):
    def test_i_withdrawn_ready_task_is_never_drawn_and_the_next_takes_its_place(self):
        """A withdrawn task w was drawn; its re-issue u (derived_from w) was not."""
        fam5 = ["T802", "T803", "T804", "T805"]
        with tempfile.TemporaryDirectory() as d:
            for n in (10, 11):
                base = fam_ft(self.plan(E2, n, Path(d) / f"a{n}")["exam"], 5)   # the draw without a withdrawal
                self.assertEqual(len(base), 3)
                (u,) = sorted(set(fam5) - set(base))
                w = base[0]
                wd = {w: f"re-issued as {u}"}
                out = self.plan(E2, n, Path(d) / f"b{n}", reissue=(u, w), withdrawn=dict(wd))
                e, r = out["exam"], out["report"]
                self.assertEqual(e["era2"]["withdrawn"], wd)
                self.assertNotIn(w, E2.exam_ids(e))
                if n == 11:   # lineage 11 on: u takes the place, w is nowhere, apply_cuts finds nothing to withdraw
                    self.assertEqual(fam_ft(e, 5), sorted(set(base) - {w} | {u}))
                    self.assertNotIn(w, e["era2"]["reserve"])
                    self.assertEqual(r["cut_applied"]["withdrawn"], [])
                    self.assertNotIn("withdrawn_after_draw", r)
                else:         # lineage 10 (D124: its draw is kept): w holds the place and apply_cuts removes it
                    self.assertEqual(fam_ft(e, 5), sorted(set(base) - {w}))
                    self.assertEqual(r["cut_applied"]["withdrawn"], [w])
                    self.assertIn("withdrawn", e["era2"]["reserve"][w]["why"])

    def test_keep0_withdrawn_known_task_never_holds_a_pick_and_place_place(self):
        """Hegemon 10:39Z (A): in lineage 11 four withdrawn known tasks held places in the pick-and-place known draw
        and two others were retired for them. With k0 = 3 of the 6 candidates T401-T406."""
        with tempfile.TemporaryDirectory() as d:
            tg = {"0": {"known": 4, "first_time": 3}}
            base = self.plan(E2, 11, Path(d) / "a", targets=tg)["report"]["per_family"]["0"]["graduated_kept"]
            self.assertEqual(len(base), 3)
            w = base[0]
            out = self.plan(E2, 11, Path(d) / "b", targets=tg, withdrawn={w: SAT})
            e, r = out["exam"], out["report"]
            kept = r["per_family"]["0"]["graduated_kept"]
            self.assertEqual(len(kept), 3)                                 # three places, none held by the withdrawn
            self.assertNotIn(w, kept)
            self.assertNotIn(w, e["graduated"]["tasks"])
            self.assertEqual(sorted(t for t in e["graduated"]["tasks"] if t.startswith("T40")), kept)
            self.assertEqual(e["era2"]["reserve"][w], {"family": 0, "out_at": 11, "why": f"withdrawn: {SAT}",
                                                       "left": "graduated"})
            self.assertEqual(r["cut_applied"]["withdrawn"], [])
            txt = E2.text_report(r)
            self.assertIn(f"graduated pick-and-place kept: {', '.join(kept)}", txt)
            self.assertIn("reserve entries made at step 3 (who leaves the exam and why):", txt)
            self.assertIn(f"    {w}: withdrawn: {SAT}", txt)
            for t in sorted({f"T40{i}" for i in range(1, 7)} - set(kept) - {w}):   # the rest: the retirement
                self.assertIn("pick-and-place retirement", e["era2"]["reserve"][t]["why"])
            base10 = self.plan(E2, 10, Path(d) / "c", targets=tg)["report"]["per_family"]["0"]["graduated_kept"]
            old = self.plan(E2, 10, Path(d) / "e", targets=tg, withdrawn={base10[0]: SAT})["exam"]
            self.assertEqual(sorted(t for t in old["graduated"]["tasks"] if t.startswith("T40")),
                             sorted(set(base10) - {base10[0]}))            # lineage 10: the place is lost

    def test_iv_reid_of_a_withdrawn_admitted_task_still_counts_as_its_parent(self):
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = T2.ReIdLighting().world(Path(d))
            out = E2.plan_step(3, 11, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                               withdrawn={"T603": "replaced by T705 (D127)"})
            e, r = out["exam"], out["report"]
            self.assertEqual(r["reid"], {"T705": "re-id of T603 (lighting: counted as its parent)"})
            self.assertIn("T705", e["graduated"]["tasks"])
            self.assertEqual(r["held_new"]["3"]["waiting"], ["T701", "T702"])
            self.assertNotIn("T603", E2.exam_ids(e))


@unittest.skipIf(OLD is None, f"scripts/era2.py at {BASE} not in this clone")
class ByteForByte(World, unittest.TestCase):
    def test_ii_without_withdraw_the_plan_is_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            for n in (10, 11):
                new = self.plan(E2, n, Path(d) / f"n{n}")
                old = self.plan(OLD, n, Path(d) / f"o{n}")
                self.assertEqual(dump(new["exam"]), dump(old["exam"]))
                extra = {"reserve_made", "retention", "kept_out_by_m"} if n >= 11 else set()   # lineage 11 on: printed, not planned
                self.assertEqual(set(new["report"]) - set(old["report"]), extra)
                self.assertEqual(dump({k: v for k, v in new["report"].items() if k not in extra}), dump(old["report"]))
                if n == 10:
                    self.assertEqual(E2.text_report(new["report"]), OLD.text_report(old["report"]))

    def test_iii_lineage_10_with_a_withdrawn_list_is_as_before(self):
        wd = {"T803": "re-issued as T805", "T401": SAT, "T402": SAT, "T607": "D99 note 24", "T602": SAT}
        with tempfile.TemporaryDirectory() as d:
            for tg in ({}, {"0": {"known": 4, "first_time": 3}}):
                new = self.plan(E2, 10, Path(d) / f"n{len(tg)}", withdrawn=dict(wd), targets=tg)
                old = self.plan(OLD, 10, Path(d) / f"o{len(tg)}", withdrawn=dict(wd), targets=tg)
                self.assertEqual(dump(new), dump(old))
                self.assertEqual(E2.text_report(new["report"]), OLD.text_report(old["report"]))
                if not tg:
                    self.assertEqual(new["report"]["cut_applied"]["withdrawn"], ["T401", "T402"])   # exercised


class Reserve(World, unittest.TestCase):
    """Hegemon (Nov 25): a task on the reserve list is never drawn into dev, guard or held-out but counts toward its
    family's entry minimum; a withdrawn task counts for nothing. Family 5 (new) with T805 withdrawn: T801 direct-known;
    T802, T803 reach Jane, T804 does not (D99 note 26), so the first-time minimum of 2 counts T802 and T803."""

    def test_v_reserve_task_counts_for_the_entry_minimum_and_is_never_drawn(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.plan(E2, 11, Path(d), reserved={"T803": SAT}, withdrawn={"T805": "w"})
            e, r = out["exam"], out["report"]
            self.assertIn(5, e["families"])
            self.assertEqual(r["entry_by_reserve"], {"5": ["T803"]})
            self.assertNotIn("T803", E2.exam_ids(e))
            self.assertEqual(fam_ft(e, 5), ["T802", "T804"])
            self.assertEqual(e["era2"]["reserve"]["T803"], {"family": 5, "out_at": 11, "why": f"reserve: {SAT}",
                                                            "retention": True})
            self.assertEqual(e["era2"]["withdrawn"]["T803"], SAT)
            self.assertEqual(r["retention"], ["T803"])
            txt = E2.text_report(r)
            self.assertIn("family 5: meets its entry minimum only with reserve task(s) T803", txt)
            self.assertIn("retention list (era2.reserve retention true; scored at generation 0 and the sealed final, "
                          "D127 ruling 11): T803", txt)

    def test_vi_withdrawn_task_does_not_count(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.plan(E2, 11, Path(d), withdrawn={"T803": "re-issued", "T805": "w"})
            e, r = out["exam"], out["report"]
            self.assertNotIn(5, e["families"])
            self.assertEqual((r["held"]["5"]["direct"], r["held"]["5"]["first_time"]), (1, 1))
            self.assertNotIn("reserve", r["held"]["5"])
            self.assertNotIn("entry_by_reserve", r)
            self.assertEqual(r["retention"], [])

    def test_reserve_is_never_drawn_and_counts_only_for_a_new_family(self):
        with tempfile.TemporaryDirectory() as d:   # family 3 is entered (lineage m's): no credit, never drawn
            out = self.plan(E2, 11, Path(d), reserved={"T701": SAT, "T602": SAT})
            e, r = out["exam"], out["report"]
            self.assertNotIn("T701", E2.exam_ids(e))
            self.assertNotIn("entry_by_reserve", r)
            self.assertEqual(r["retention"], ["T602", "T701"])
            self.assertEqual(e["era2"]["reserve"]["T602"]["family"], 3)
            self.assertEqual(e["era2"]["reserve"]["T602"]["left"], "graduated")

    def test_driver_readers_take_a_retention_entry_unchanged(self):
        """The driver's readers of era2.reserve, read-only and unchanged (scripts/lineages.py exam_kept_out, D124;
        scripts/era2.py rotate_graduation, trim_first_time, apply_cuts), the freeze's checks (stage/l11keys.py
        value_problems / key_set_problems, stage/families.py check_exam, stage/conformance.py expected)."""
        from stage import conformance as CF
        from stage import l11keys as LK
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.make(Path(d))
            out = E2.plan_step(3, 11, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                               allow_short="D107 rule 2: test", reserved={"T602": SAT, "T803": SAT},
                               withdrawn={"T607": "D99 note 24"})
            e = out["exam"]
            self.assertEqual(L.exam_kept_out(e, 11)["T602"][:15], "era2.withdrawn ")
            self.assertEqual(sorted(t for t in L.exam_kept_out(e, 12) if t in ("T602", "T803", "T607")),
                             ["T602", "T607", "T803"])
            self.assertEqual(FAM.check_exam(e), [])
            self.assertEqual(LK.value_problems(e), [])
            self.assertEqual(LK.key_set_problems(e), [])
            self.assertIn("lab_commit", CF.expected(e))
            # the driver's graduation (as Lineage10Freeze's test): T602, lineage m's known task, never comes back, and
            # its retention entry survives rotation, the cuts and the trim as the plan wrote it
            grad = {"graduated": {"tasks": {**{t: dict(sp) for t, sp in ex["graduated"]["tasks"].items()},
                                            **{t: {**ex["first_time"]["tasks"][t], "from_lineage": 9,
                                                   "was": "first-time-dev"} for t in ("T604", "T605")}}}}
            pkgs = {t: json.loads((td / t / "task.json").read_text()) for t in ("T606", "T607")}
            carried = {t: {**L._task_spec(pkgs[t]), "family": {"T606": 3, "T607": 1}[t]} for t in pkgs}
            merged = L.merge_graduation(e, grad, carried, ex)
            rot, _ = E2.rotate_graduation(ex, e, merged, grad, 11)
            fin, _ = E2.trim_first_time(e, rot, 11)
            self.assertNotIn("T602", E2.exam_ids(fin))
            self.assertNotIn("T803", E2.exam_ids(fin))
            self.assertEqual(fin["era2"]["reserve"]["T602"], e["era2"]["reserve"]["T602"])
            self.assertTrue(fin["era2"]["reserve"]["T602"]["retention"])
            self.assertEqual(FAM.check_exam(fin), [])
            self.assertEqual(E2.apply_cuts(fin, 11)[0], fin)
            # a retention entry for a task that a carry path still lists: apply_cuts removes it and keeps the entry
            again = json.loads(json.dumps(fin))
            again["first_time"]["tasks"]["T803"] = {"conditions": ["nominal"], "family": 5}
            cut, info = E2.apply_cuts(again, 11)
            self.assertNotIn("T803", cut["first_time"]["tasks"])
            self.assertEqual(cut["era2"]["reserve"]["T803"], e["era2"]["reserve"]["T803"])

    def test_cli_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.make(Path(d))
            (td / "diversity-ledger.json").write_text(json.dumps(ledger))
            exams = Path(d) / "pack" / "exams"
            exams.mkdir(parents=True)
            (exams / "lineage-9.json").write_text(json.dumps(ex))
            (exams / "lineage-10.json").write_text(json.dumps(ex))
            from stage import neverheld as NH
            with mock.patch.object(E2, "REPO", Path(d)), mock.patch.object(E2, "used_ids", lambda *_a: used), \
                    mock.patch.object(NH, "verdicts", lambda *_a, **_k: {}):
                a10 = ["plan", "--step", "2", "--tasks-dir", str(td), "--targets", json.dumps(tg), "--lanes", "70"]
                a11 = ["plan", "--step", "3", "--tasks-dir", str(td), "--targets", json.dumps(tg), "--lanes", "70"]
                self.assertEqual(E2.main(a10 + ["--reserve", "T803:x"]), 2)                       # lineage 10: refused
                self.assertEqual(E2.main(a11 + ["--reserve", "T803:x", "--withdraw", "T803:y"]), 2)  # both: refused
                self.assertEqual(E2.main(a11 + ["--reserve", "T803"]), 2)                          # no reason
                self.assertEqual(E2.main(a11 + ["--reserve", "T803:x", "--withdraw", "T802:y"]), 0)
            self.assertFalse((exams / "lineage-11.json").exists())
        with self.assertRaises(ValueError):
            E2.plan_step(2, 10, ex, td, ledger, used, reserved={"T803": "x"})
        with self.assertRaises(ValueError):
            E2.plan_step(2, 10, ex, td, ledger, used, asserted=["T802"])


if __name__ == "__main__":
    unittest.main()


REAL_RUNS = Path("/data/jane-hegemon/runs")


def _has(commit: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=REPO, capture_output=True,
                          timeout=30).returncode == 0


class KeptOutByLineageM(World, unittest.TestCase):
    """Hegemon (Nov 25): lineage m's exam keeps out (scripts/lineages.py exam_kept_out: era2.withdrawn, era2.reserve
    out at or before n) and its graduated tasks never join a draw; --first-time asserts a task's place."""

    def test_lineage_m_reserve_and_withdrawn_never_drawn(self):
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.make(Path(d))
            base = fam_ft(E2.plan_step(3, 11, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                                       allow_short="t")["exam"], 5)
            w = base[0]
            other = next(t for t in base if t != w)
            ex["era2"]["reserve"] = {w: {"family": 5, "out_at": 10, "why": "rotated out (test)"}}
            ex["era2"]["withdrawn"] = {"T701": "test"}
            out = E2.plan_step(3, 11, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                               allow_short="t", asserted=[w, other])
            e, r = out["exam"], out["report"]
            self.assertEqual(r["kept_out_by_m"], {w: "lineage 10's exam keeps it out: era2.reserve (out_at 10)",
                                                  "T701": "lineage 10's exam keeps it out: era2.withdrawn (test)"})
            self.assertNotIn(w, E2.exam_ids(e))
            self.assertNotIn("T701", E2.exam_ids(e))
            self.assertEqual(fam_ft(e, 5), sorted(set(["T802", "T803", "T804", "T805"]) - {w}))
            self.assertEqual(r["asserted_refused"], {w: "lineage 10's exam keeps it out: era2.reserve (out_at 10)"})
            self.assertIn(other, r["asserted_first_time"])
            txt = E2.text_report(r)
            self.assertIn(f"  {w}: out of every draw (lineage 10's exam keeps it out: era2.reserve (out_at 10))", txt)
            self.assertIn(f"  REFUSED --first-time {w}:", txt)
            # a reserve entry out after n is not kept out (the driver's rule, mirrored by calling it)
            ex["era2"]["reserve"] = {w: {"family": 5, "out_at": 12, "why": "later"}}
            r2 = E2.plan_step(3, 11, ex, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                              allow_short="t")["report"]
            self.assertNotIn(w, r2["kept_out_by_m"])

    @WH.skip_if_withheld("pack/exams/lineage-10.json", "the lineage-10 exam")
    def test_real_lineage_10_keeps_its_reserve_task_out_as_the_driver_does(self):
        ex = WH.exam(10)
        ko = L.exam_kept_out(ex, 11)
        self.assertEqual(ko["T004"], "era2.reserve (out_at 10)")
        with tempfile.TemporaryDirectory() as d:   # a fixture task READY in the pool with T004's real reserve entry:
            _e, td, ledger, tg, used = self.make(Path(d))   # never drawn, a hand-listing refuses
            ftfakes.make_tasks(td, 1, first=585)
            tj = json.loads((td / "T585" / "task.json").read_text())
            (td / "T585" / "task.json").write_text(json.dumps({**tj, "pool": "ready", "room": "r585"}))
            ex2 = json.loads(json.dumps(_e))
            ex2["era2"]["reserve"] = {"T585": ex["era2"]["reserve"]["T004"]}
            out = E2.plan_step(3, 11, ex2, td, ledger, used, lanes=70, targets=tg, world_labs=["0c2757a"],
                               allow_short="t", asserted=["T585"])
            self.assertNotIn("T585", E2.exam_ids(out["exam"]))
            self.assertIn("T585", out["report"]["kept_out_by_m"])
            self.assertEqual(out["report"]["asserted_refused"]["T585"],
                             "lineage 10's exam keeps it out: era2.reserve (out_at 10)")

    def test_cli_first_time_refuses(self):
        from stage import neverheld as NH
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.make(Path(d))
            ex["era2"]["reserve"] = {"T803": {"family": 5, "out_at": 10, "why": "rotated out (test)"}}
            (td / "diversity-ledger.json").write_text(json.dumps(ledger))
            exams = Path(d) / "pack" / "exams"
            exams.mkdir(parents=True)
            (exams / "lineage-10.json").write_text(json.dumps(ex))
            with mock.patch.object(E2, "REPO", Path(d)), mock.patch.object(E2, "used_ids", lambda *_a: used), \
                    mock.patch.object(NH, "verdicts", lambda *_a, **_k: {}):
                a11 = ["plan", "--step", "3", "--tasks-dir", str(td), "--targets", json.dumps(tg), "--lanes", "70"]
                self.assertEqual(E2.main(a11 + ["--first-time", "T803"]), 2)
                self.assertEqual(E2.main(a11 + ["--first-time", "T802"]), 0)
                self.assertEqual(E2.main(a11 + ["--first-time", "T999"]), 2)   # not in the first-time set
                with mock.patch.object(NH, "verdicts", lambda *_a, **_k: {"T802": {"held": True, "verdict": "HELD",
                                                                                   "where": ["test"]}}):
                    self.assertEqual(E2.main(a11), 2)                              # the never-held check refuses
                a10 = ["plan", "--step", "2", "--tasks-dir", str(td), "--targets", json.dumps(tg), "--lanes", "70"]
                (exams / "lineage-9.json").write_text(json.dumps(ex))
                self.assertEqual(E2.main(a10 + ["--first-time", "T802"]), 2)      # lineage 10: refused


@unittest.skipUnless(REAL_RUNS.is_dir() and _has("8e33ef78") and _has("e9f500cf"), "needs the real runs and history")
class NeverHeld(unittest.TestCase):
    """The never-held check (stage/neverheld.py; overseer + Hegemon, Nov 25) on the real exam history and run dirs
    (task ids from exam files and run-dir NAMES only)."""

    def v(self, tids, runs=REAL_RUNS):
        from stage import neverheld as NH
        return NH.verdicts(tids, 11, REPO, runs)

    def test_a_released_task_refuses_and_carried_tasks_pass_with_their_record(self):
        v = self.v(["T004", "T028", "T562", "T552", "T040", "T044"])
        self.assertTrue(v["T004"]["held"])
        self.assertIn("sealed in lineage 9, released by its final (runs/lineage-9/heldout/tasks/T004)",
                      v["T004"]["where"])
        for t in ("T028", "T040", "T044"):
            self.assertFalse(v[t]["held"], v[t])
            self.assertEqual(v[t]["verdict"], "carried, never scored")
            w = v[t]["where"][0]
            self.assertIn("listed first-time in lineage 8 (92d39fe6)", w)
            self.assertIn("lineage 8 ran no final (runs/lineage-8/ended.json", w)
            self.assertIn("carried as never-scored at 8e33ef78", w)
            self.assertIn("lineage(s) 9, 10 only carried it", w)
        for t in ("T562", "T552"):
            self.assertEqual(v[t]["verdict"], "never held")

    def test_a_lineage_10_sealed_task(self):
        if (REAL_RUNS / "lineage-10" / "ended.json").exists():
            self.skipTest("lineage 10 has ended")
        self.assertTrue(self.v(["T016"])["T016"]["held"])                 # today: lineage 10 has not ended
        with tempfile.TemporaryDirectory() as d:
            runs = Path(d)
            for k in (8, 9):   # names and ended.json only, as the check reads them
                (runs / f"lineage-{k}").mkdir()
                shutil.copy(REAL_RUNS / f"lineage-{k}" / "ended.json", runs / f"lineage-{k}" / "ended.json")
            (runs / "lineage-10").mkdir()
            (runs / "lineage-10" / "ended.json").write_text(json.dumps(
                {"lineage": 10, "first_time": {"f_heldout": None}, "final": "no final, the held-out stays sealed"}))
            v = self.v(["T016"], runs)["T016"]
            self.assertFalse(v["held"], v)                                # retained: a never-scored D44 carry
            self.assertIn("carried by the 10 -> 11 boundary (D44", v["where"][0])
            (runs / "lineage-10" / "ended.json").write_text(json.dumps(
                {"lineage": 10, "first_time": {"f_heldout": 0.9}, "final": "ADOPTED"}))
            (runs / "lineage-10" / "final.json").write_text("{}")
            self.assertTrue(self.v(["T016"], runs)["T016"]["held"])       # promoted: scored at the final


class Held(World, unittest.TestCase):
    """--hold (Hegemon + overseer, Nov 25): held for THIS lineage only (era2.held): out of every draw, counts for
    nothing, never in era2.withdrawn or era2.reserve; apply_cuts parks a held carried task in first_time_carry (its
    sealed_carry record untouched). The driver half (scripts/lineages.py exam_kept_out / drop_kept_out) follows after
    lineage 10's verdict."""

    def test_held_ready_task_never_drawn_and_never_withdrawn(self):
        with tempfile.TemporaryDirectory() as d:
            base = fam_ft(self.plan(E2, 11, Path(d) / "a")["exam"], 5)
            (u,) = sorted({"T802", "T803", "T804", "T805"} - set(base))
            w = base[0]
            out = self.plan(E2, 11, Path(d) / "b", held={w: "for lineage 12 (test)"})
            e, r = out["exam"], out["report"]
            self.assertEqual(fam_ft(e, 5), sorted(set(base) - {w} | {u}))
            self.assertNotIn(w, E2.exam_ids(e))
            self.assertNotIn(w, e["era2"].get("withdrawn") or {})
            self.assertNotIn(w, e["era2"]["reserve"])
            self.assertEqual(e["era2"]["held"], {w: {"lineage": 11, "why": "for lineage 12 (test)", "never_scored": True}})
            self.assertEqual(r["held_tasks"], {w: "for lineage 12 (test)"})
            self.assertIn(f"held for lineage 11 only (era2.held;", E2.text_report(r))
            self.assertEqual(FAM.check_exam(e), [])
            from stage import l11keys as LK
            self.assertEqual(LK.value_problems(e), [])
            self.assertEqual(LK.key_set_problems(e), [])

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as d:
            ex, td, ledger, tg, used = self.make(Path(d))
            for kw in ({"withdrawn": {"T803": "x"}}, {"reserved": {"T803": "x"}}, {"asserted": ["T803"]}):
                with self.assertRaises(ValueError):
                    E2.plan_step(3, 11, ex, td, ledger, used, held={"T803": "h"}, **kw)
            with self.assertRaises(ValueError):   # lineage m's known task is not a first-time candidate
                E2.plan_step(3, 11, ex, td, ledger, used, held={"T401": "h"})
            with self.assertRaises(ValueError):
                E2.plan_step(2, 10, ex, td, ledger, used, held={"T803": "h"})
            (td / "diversity-ledger.json").write_text(json.dumps(ledger))
            exams = Path(d) / "pack" / "exams"
            exams.mkdir(parents=True)
            (exams / "lineage-9.json").write_text(json.dumps(ex))
            (exams / "lineage-10.json").write_text(json.dumps(ex))
            from stage import neverheld as NH
            with mock.patch.object(E2, "REPO", Path(d)), mock.patch.object(E2, "used_ids", lambda *_a: used), \
                    mock.patch.object(NH, "verdicts", lambda *_a, **_k: {}):
                a = ["--tasks-dir", str(td), "--targets", json.dumps(tg), "--lanes", "70"]
                self.assertEqual(E2.main(["plan", "--step", "2"] + a + ["--hold", "T803:h"]), 2)
                for other in (["--withdraw", "T803:w"], ["--reserve", "T803:r"], ["--first-time", "T803"]):
                    self.assertEqual(E2.main(["plan", "--step", "3"] + a + ["--hold", "T803:h"] + other), 2)
                self.assertEqual(E2.main(["plan", "--step", "3"] + a + ["--hold", "T803"]), 2)
                self.assertEqual(E2.main(["plan", "--step", "3"] + a + ["--hold", "T803:h"]), 0)
            self.assertFalse((exams / "lineage-11.json").exists())

    def test_apply_cuts_parks_a_held_carry_and_trim_never_takes_it(self):
        """A Vault carry (D44) arriving at the 10 -> 11 boundary in first_time.tasks: held for lineage 11, it waits in
        first_time_carry, never the reserve, before the trim counts the family; another lineage's hold is inert."""
        spec = {"conditions": ["nominal", "v:a"], "profiles": ["reg", "hard"], "family": 5}
        e = {"era": 2, "families": [0, 5], "era2": {"reserve": {}, "targets": {"5": {"known": 5, "first_time": 1}},
                                                     "held": {"T450": {"lineage": 11, "why": "retained branch",
                                                                       "never_scored": True}}},
             "first_time": {"tasks": {"T450": dict(spec), "T850": dict(spec)}, "dev": ["T450", "T850"],
                            "sealed_carry": {"lineage": 10, "tasks": 2}}}
        out, info = E2.apply_cuts(e, 11)
        self.assertEqual(sorted(out["first_time"]["tasks"]), ["T850"])
        self.assertEqual(out["first_time"]["dev"], ["T850"])
        self.assertEqual(out["first_time"]["sealed_carry"], {"lineage": 10, "tasks": 2})
        self.assertEqual(out["first_time_carry"]["tasks"], {"T450": spec})
        self.assertIn("wait, unseen", out["first_time_carry"]["why"])
        self.assertNotIn("T450", out["era2"]["reserve"])
        self.assertEqual(info["held"], ["T450"])
        self.assertEqual(E2.apply_cuts(out, 11)[0], out)                       # idempotent
        self.assertEqual(E2.apply_cuts(e, 12)[0]["first_time"]["tasks"], e["first_time"]["tasks"])   # lineage 12: inert
        exam_n = {**e, "first_time": {"tasks": {"T850": dict(spec)}}}
        fin, tinfo = E2.trim_first_time(exam_n, e, 11)                         # T450 newer? it is parked before the trim
        self.assertEqual(sorted(fin["first_time"]["tasks"]), ["T850"])
        self.assertIn("T450", fin["first_time_carry"]["tasks"])
        self.assertNotIn("T450", fin["era2"]["reserve"])
