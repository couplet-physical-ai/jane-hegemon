"""The driver half of --hold (Hegemon + overseer, Nov 25): scripts/lineages.py exam_kept_out returns every era2.held task
of the lineage it is asked about (and nothing for another lineage); drop_kept_out takes such a task out of lineage n's
first-time batch into first_time_carry ("wait, unseen"), never the reserve. So a held task is out of lineage 11 and
back as a candidate at lineage 12: a READY one through the ready-pool join, a Vault carry (D44) through
first_time_carry. Lineage 10's exam has no era2.held: both functions give what they gave before (compared with the
functions at BASE, read from git).

    timeout 600 python3 -m unittest scripts.tests.test_l11_hold_driver
"""
import ast
import json
import subprocess
import unittest
from pathlib import Path

from unittest import mock

from scripts.tests import test_d124 as D
from scripts.tests import test_lineages as TL

L = D.L
REPO = Path(__file__).resolve().parents[2]
BASE = "890acc44"   # origin/main before the driver half
HOLD = {"lineage": 11, "why": "for lineage 12 (test)", "never_scored": True}


def _base_fns():
    """exam_kept_out and drop_kept_out as at BASE (None when the commit is not in this clone)."""
    try:
        src = subprocess.run(["git", "show", f"{BASE}:scripts/lineages.py"], cwd=REPO, capture_output=True, text=True,
                             timeout=60, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    tree = ast.parse(src)
    body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("exam_kept_out", "drop_kept_out")]
    ns: dict = {"json": json}
    exec(compile(ast.Module(body=body, type_ignores=[]), "lineages@base", "exec"), ns)   # noqa: S102 - our own code
    return ns


OLD = _base_fns()


class HeldDriver(D.Pool):
    def test_kept_out_names_a_held_task_for_its_lineage_only(self):
        e = D.era2_exam(11, held={"T950": HOLD})
        self.assertEqual(L.exam_kept_out(e, 11), {"T950": "era2.held (lineage 11: for lineage 12 (test))"})
        self.assertEqual(L.exam_kept_out(e, 12), {})
        self.assertEqual(L.exam_kept_out(e, 10), {})

    def test_a_held_ready_task_is_out_of_lineage_11_and_back_at_12(self):
        self.exams[10] = D.era2_exam(10)
        exam11 = D.era2_exam(11, held={"T950": HOLD})
        self.assertNotIn("T950", self.d.ready_pool(11, exam11))
        self.assertIn("T950", self.d.pool_kept_out)
        b: dict = {}
        out = self.d.ft_enough(10, 11, exam11, carried={}, b=b)   # the D52 join at the 10 -> 11 boundary
        for _, c in self.commits:
            self.assertNotIn("T950", (c.get("first_time") or {}).get("tasks") or {})
        self.assertNotIn("T950", (out.get("first_time") or {}).get("tasks") or {})
        self.assertNotIn("T950", (out.get("era2") or {}).get("reserve") or {})
        self.assertNotIn("T950", (out.get("era2") or {}).get("withdrawn") or {})
        self.exams[11] = out                                       # lineage 12: the join re-admits it
        self.commits.clear()
        self.assertIn("T950", self.d.ready_pool(12, D.era2_exam(12)))

    def test_a_held_vault_carry_waits_in_first_time_carry_and_comes_back(self):
        """A never-scored sealed task the Vault hands over at the 10 -> 11 boundary (D44) arrives in first_time.tasks;
        held for lineage 11 it is parked (first_time_carry), never the reserve; lineage 12 does not lose it."""
        self.exams[10] = D.era2_exam(10)
        self.tasks.clear()
        exam11 = D.era2_exam(11, held={"T549": HOLD})
        exam11["first_time"]["tasks"].update({t: dict(D.SPEC1) for t in ("T921", "T922", "T923")})   # >= 4: no D52 lapse
        exam11["era2"]["targets"]["1"]["first_time"] = 4
        merged = json.loads(json.dumps(exam11))
        merged["first_time"]["tasks"]["T549"] = dict(D.SPEC1)     # merge_graduation's D44 carry
        out = self.d.ft_enough(10, 11, merged, carried={"T549": dict(D.SPEC1)}, b={})
        self.assertNotIn("T549", out["first_time"]["tasks"])
        self.assertIn("T549", out["first_time_carry"]["tasks"])
        self.assertIn("wait, unseen", out["first_time_carry"]["why"])
        self.assertNotIn("T549", (out.get("era2") or {}).get("reserve") or {})
        # the same carry through the driver's rotation and trim (scripts/era2.py apply_cuts parks it first)
        E = L._e2mod()
        rot, _ = E.rotate_graduation(D.era2_exam(10), exam11, merged, None, 11)
        fin, _ = E.trim_first_time(exam11, rot, 11)
        self.assertNotIn("T549", fin["first_time"]["tasks"])
        self.assertIn("T549", fin["first_time_carry"]["tasks"])
        again, gone = L.drop_kept_out(fin, 11)                     # already parked: not "gone", nothing changes
        self.assertEqual(gone, {})
        self.assertEqual(again, fin)
        # lineage 12: the ordinary carry path (first_time_carry -> first_time); nothing keeps it out
        exam12 = D.era2_exam(12)
        m12 = json.loads(json.dumps(exam12))
        m12["first_time"]["tasks"]["T549"] = dict(D.SPEC1)
        rot12, _ = E.rotate_graduation(fin, exam12, m12, None, 12)   # lineage 11's reserve merged forward
        self.assertNotIn("T549", rot12["era2"]["reserve"])
        kept12, gone12 = L.drop_kept_out(rot12, 12)
        self.assertEqual(gone12, {})
        self.assertIn("T549", kept12["first_time"]["tasks"])
        self.assertNotIn("T549", L.exam_kept_out(fin, 12))

    def test_withdrawn_and_reserve_unchanged_beside_a_hold(self):
        e = D.era2_exam(11, withdrawn={"T915": "x"}, held={"T549": HOLD})
        e["first_time"]["tasks"].update({"T915": dict(D.SPEC1), "T549": dict(D.SPEC1)})
        out, gone = L.drop_kept_out(e, 11)
        self.assertEqual(sorted(gone), ["T549", "T915"])
        self.assertIn("T915", out["era2"]["reserve"])
        self.assertNotIn("T549", out["era2"]["reserve"])
        self.assertIn("T549", out["first_time_carry"]["tasks"])
        self.assertNotIn("T915", out["first_time_carry"]["tasks"])


class NoGeneratedExam(TL.World_):
    """Overseer (Nov 25): from lineage 11 on (HAND_EXAM_FROM; here patched to 3, the test world's next lineage) a
    boundary without pack/exams/lineage-n.json on origin/main never starts lineage n on a generated copy of lineage m's
    exam, also when the hold lapses: BLOCKED (LAST.md, driver/BLOCKED, an event), nothing committed, no unit started;
    with the exam on main the boundary proceeds."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(TL.L, "HAND_EXAM_FROM", 3)   # the module object the test world drives
        p.start()
        self.addCleanup(p.stop)

    end_with = TL.RealEnd.end_with

    def lapse(self):
        hold = self.tmp / "driver" / "HOLD-boundary"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text("lineage 3 exam: being frozen\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.w.t += TL.L.HOLD_MAX_S + 60
        for _ in range(3):
            self.d.tick()

    def test_lapse_without_an_exam_blocks_and_writes_nothing(self):
        self.lapse()
        self.assertIsNone(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.assertEqual(self.starts(), [])
        self.assertTrue(self.last_md().startswith("BLOCKED: boundary 2 -> 3: no pack/exams/lineage-3.json on origin/main"))
        self.assertTrue((self.tmp / "driver" / "BLOCKED").exists())
        ev = [json.loads(x) for x in (self.r2 / "events.jsonl").read_text().splitlines()]
        self.assertTrue(any(e.get("subject") == "boundary-no-exam" for e in ev))

    def test_lapse_with_the_exam_on_main_proceeds(self):
        repo = self.tmp / "work"
        TL.git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps(TL.EXAM2, indent=1) + "\n")
        TL.git(repo, "add", "-A")
        TL.git(repo, "commit", "-q", "-m", "hand-written lineage-3 exam")
        TL.git(repo, "push", "-q", "origin", "HEAD:main")
        self.lapse()
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        self.assertTrue(self.starts())


@unittest.skipIf(OLD is None, f"scripts/lineages.py at {BASE} not in this clone")
class InertForLineage10(unittest.TestCase):
    def test_real_lineage_10_and_d124_fixtures_as_before(self):
        exams = [json.loads((REPO / "pack/exams/lineage-10.json").read_text()),
                 D.era2_exam(10, withdrawn={"T1": "x"}, reserve={"T2": {"out_at": 10}, "T3": {"out_at": 11}, "T4": {}})]
        ex2 = D.era2_exam(10, withdrawn={"T915": "x"}, reserve={"T580": {"family": 1, "out_at": 10, "why": "cap"}})
        ex2["first_time"]["tasks"].update({"T915": dict(D.SPEC1), "T580": dict(D.SPEC1)})
        ex2["first_time_carry"] = {"tasks": {"T915": dict(D.SPEC1)}, "since_lineage": 10}
        exams.append(ex2)
        for e in exams:
            for n in (10, 11):
                self.assertEqual(L.exam_kept_out(e, n), OLD["exam_kept_out"](e, n))
                self.assertEqual(json.dumps(L.drop_kept_out(e, n), sort_keys=True),
                                 json.dumps(OLD["drop_kept_out"](e, n), sort_keys=True))
        self.assertNotIn("held", (exams[0].get("era2") or {}))


if __name__ == "__main__":
    unittest.main()
