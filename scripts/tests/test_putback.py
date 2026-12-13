"""D127 ruling 11 (docs/decisions/index.md, lineage 11's freeze, and the 11:18Z Nov 29 rulings): lineage 11's
retention list (era2.reserve entries with `retention: true`) is scored on the seed and on the last champion, help off;
"a fall of more than 0.05 puts the fallen tasks back in lineage 12's known set". The champion run
(era2/retention-l11/champion) found one: T978 (family 7; 1.000 -> 0.917). `era2.py plan --put-back TID:why`:

- the task leaves the reserve and enters the known set as exam n's own graduated task (pinned by the boundary's
  rotation), with its full condition list from tasks/<TID>/task.json less any D111 --conditions cut, its profiles,
  and (task, seed) windows by the boundary's graduation rule (scripts/lineages.py graduation_plan; tested equal here)
  after the last windows it used (T978: lineage 10's first-time dev, +0..+5 -> dev [6, 8], guard [0, 3], train [0, 1]);
- on top of the family's known target ("puts back"): every draw, the carried set and the shortfall are as without it;
- recorded in era2.put_back; rotate_graduation drops lineage m's reserve entry at the boundary (else lineage 11's
  retention entry rides into lineage 12's reserve beside the known task, and the 12 -> 13 rotation drops it again);
- refused for a task that is not a retention reserve entry of lineage m's exam, and before lineage 12.

    timeout 900 python3 -m unittest scripts.tests.test_putback
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))
import lineages as L  # noqa: E402

E = L._e2mod()
EXAMS = REPO / "pack" / "exams"
WHY = "D127 r11: champion retention fell 0.083 (era2/retention-l11/champion)"
T978_CONDS = ["nominal", "v:facing", "v:facing_left"]


def jl(p: Path) -> dict:
    if p.parent == EXAMS:
        WH.require_withheld(p, f"the {p.stem} exam")
    return json.loads(p.read_text())


def plan12(**kw) -> dict:
    """Lineage 12's step-4 plan from the committed lineage-11 exam (exam.md section 7's arguments, no lab pin)."""
    ex11 = jl(EXAMS / "lineage-11.json")
    ledger = jl(REPO / "tasks" / "diversity-ledger.json")
    return E.plan_step(4, 12, ex11, REPO / "tasks", ledger, E.used_ids(EXAMS, 11),
                       targets=ex11["era2"]["targets"], world_labs=["cd693aa"], exams_dir=EXAMS, **kw)


def strip(out: dict, tids=("T978",)) -> dict:
    """A plan without what --put-back adds: the task's graduated spec, era2.put_back and the _doc."""
    e = json.loads(json.dumps(out["exam"]))
    for t in tids:
        e["graduated"]["tasks"].pop(t, None)
    e["era2"].pop("put_back", None)
    e.pop("_doc", None)
    return e


class PlanPutBack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        WH.require_withheld(EXAMS / "lineage-11.json", "the lineage-11 exam")
        if not (REPO / "tasks" / "T978" / "task.json").is_file():
            raise unittest.SkipTest("no tasks/T978 in this checkout")
        cls.base = plan12()
        cls.pb = plan12(put_back={"T978": WHY})

    def test_t978_moves_from_reserve_to_known(self):
        ex11 = jl(EXAMS / "lineage-11.json")
        self.assertTrue(ex11["era2"]["reserve"]["T978"]["retention"])             # lineage 11's retention list
        e = self.pb["exam"]
        sp = e["graduated"]["tasks"]["T978"]
        self.assertEqual(sp["conditions"], T978_CONDS)                            # full list, task.json order
        self.assertEqual(sp["profiles"], ["reg", "hard"])
        self.assertEqual(sp["family"], 7)
        self.assertEqual(sp["offsets"], {"dev": [6, 8], "guard": [0, 3], "train": [0, 1]})
        self.assertNotIn("pages", sp)
        self.assertEqual((sp["from_lineage"], sp["was"]), (10, "put-back"))
        self.assertNotIn("origin", sp)                                            # not a direct-known task
        self.assertEqual(e["era2"]["put_back"], {"T978": WHY})
        self.assertNotIn("T978", e["era2"]["reserve"])
        self.assertNotIn("T978", (e.get("first_time") or {}).get("tasks") or {})
        self.assertNotIn("T978", e["era2"].get("withdrawn") or {})
        self.assertIn("T978", e["_doc"])
        r = self.pb["report"]["put_back"]["T978"]
        self.assertEqual(r["history"], {"kind": "first-time-dev", "lineage": 10})
        self.assertEqual(r["conditions"], T978_CONDS)
        self.assertEqual(r["known_after_boundary"]["over_cap"], False)
        self.assertEqual(self.pb["report"]["per_family"]["7"]["put_back"], ["T978"])
        self.assertEqual(self.pb["report"]["problems"], [])
        self.assertEqual(E.FAM.check_exam(e), [])

    def test_everything_else_as_without_it(self):
        """On top of the target: the same draws, carried set, shortfall and exam, T978 and the bookkeeping aside."""
        self.assertEqual(json.dumps(strip(self.pb), sort_keys=True), json.dumps(strip(self.base), sort_keys=True))
        self.assertNotIn("put_back", self.base["exam"]["era2"])
        self.assertNotIn("T978", self.base["exam"]["graduated"]["tasks"])
        b, p = self.base["report"], self.pb["report"]
        self.assertEqual(p["shortfall"], b["shortfall"])
        for f, v in b["per_family"].items():
            self.assertEqual({k: x for k, x in p["per_family"][f].items() if k != "put_back"}, v)
        self.assertEqual(p["ready"], b["ready"])
        self.assertTrue(p["ready"])

    def test_cut_applies(self):
        table = {"conds": {"T978": {"v:facing": "cut: no win on cd693aa (test)", "nominal": "win",
                                    "v:facing_left": "win"}}, "counts": {}, "undecided": "keep"}
        out = plan12(put_back={"T978": WHY}, cuts_table=table)
        sp = out["exam"]["graduated"]["tasks"]["T978"]
        self.assertEqual(sp["conditions"], ["nominal", "v:facing_left"])
        self.assertIn("v:facing", out["exam"]["era2"]["conditions_cut"]["T978"])
        self.assertEqual(out["report"]["put_back"]["T978"]["conditions"], ["nominal", "v:facing_left"])

    def test_every_condition_cut_is_a_problem(self):
        table = {"conds": {"T978": {c: "cut: no win (test)" for c in T978_CONDS}}, "counts": {}, "undecided": "keep"}
        out = plan12(put_back={"T978": WHY}, cuts_table=table)
        self.assertNotIn("T978", out["exam"]["graduated"]["tasks"])
        self.assertIn("lost", out["report"]["put_back"]["T978"])
        self.assertTrue(any(p.startswith("put back T978") for p in out["report"]["problems"]))


class Refused(unittest.TestCase):
    def setUp(self):
        WH.require_withheld(EXAMS / "lineage-11.json", "the lineage-11 exam")

    def test_not_a_retention_reserve_entry(self):
        ex11 = jl(EXAMS / "lineage-11.json")
        known = sorted(ex11["graduated"]["tasks"])[0]
        no_ret = [t for t, r in ex11["era2"]["reserve"].items() if not (isinstance(r, dict) and r.get("retention"))]
        for t in [known, "T999"] + no_ret[:2]:
            with self.subTest(t=t), self.assertRaisesRegex(ValueError, "not a retention reserve entry"):
                plan12(put_back={t: WHY})

    def test_before_lineage_12(self):
        ex10 = jl(EXAMS / "lineage-10.json")
        with self.assertRaisesRegex(ValueError, "put back: lineage 11 < 12"):
            E.plan_step(3, 11, ex10, REPO / "tasks", {}, set(), targets=ex10["era2"]["targets"], put_back={"T978": WHY})

    def test_with_another_flag(self):
        with self.assertRaisesRegex(ValueError, "put back and withdrawn"):
            plan12(put_back={"T978": WHY}, withdrawn={"T978": "x"})

    def test_cli(self):
        t = json.dumps(jl(EXAMS / "lineage-11.json")["era2"]["targets"])
        for arg, want in (("T872:x", "not a retention reserve entry"), ("T978", "want TID:why")):
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                rc = E.main(["plan", "--step", "4", "--targets", t, "--put-back", arg])
            self.assertEqual(rc, 2)
            self.assertIn(want, err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = E.main(["plan", "--step", "3", "--put-back", f"T978:{WHY}"])
        self.assertEqual((rc, "lineage 12 on" in err.getvalue()), (2, True))


class Windows(unittest.TestCase):
    """put_back_windows is graduation_plan's own window rule (an empty run dir: nothing released is read)."""

    def test_first_time_dev_equal_graduation_plan(self):
        ex10 = jl(EXAMS / "lineage-10.json")
        with tempfile.TemporaryDirectory() as d:
            g = L.graduation_plan(10, ex10, Path(d))["graduated"]["tasks"]
        R = int(ex10["first_time"]["reps"])
        for t in ex10["first_time"]["dev"]:
            sp = L._task_spec(ex10["first_time"]["tasks"][t])
            got = E.put_back_windows(sp, {"dev": R}, {}, ex10, 11)
            self.assertEqual(got, {k: g[t][k] for k in ("offsets", "pages") if k in g[t]}, t)

    def test_known_equal_graduation_plan(self):
        for m in (10, 11):
            ex = jl(EXAMS / f"lineage-{m}.json")
            with tempfile.TemporaryDirectory() as d:
                g = L.graduation_plan(m, ex, Path(d))["graduated"]["tasks"]
            for t, sp in ex["graduated"]["tasks"].items():
                start = {s: int(v[1]) + 1 for s, v in (sp.get("offsets") or {}).items()}
                got = E.put_back_windows(sp, start, sp.get("pages"), ex, m + 1)
                self.assertEqual(got, {k: g[t][k] for k in ("offsets", "pages") if k in g[t]}, f"{m} {t}")

    def test_t978_history(self):
        WH.require_withheld([EXAMS / "lineage-10.json", EXAMS / "lineage-11.json"], "the lineage-10 and lineage-11 exams")
        h = E.put_back_history("T978", 11, EXAMS)
        self.assertEqual((h["kind"], h["lineage"], h["start"]), ("first-time-dev", 10, {"dev": 6}))
        known = sorted(jl(EXAMS / "lineage-11.json")["graduated"]["tasks"])[0]
        self.assertEqual(E.put_back_history(known, 11, EXAMS)["kind"], "known")
        self.assertEqual(E.put_back_history("T999", 11, EXAMS)["kind"], "none")


SPEC7 = {"conditions": T978_CONDS, "profiles": ["reg", "hard"], "family": 7}


def ex(n: int, **era2) -> dict:
    return {"era": 2, "families": [0, 7], "task": "P4a", "task_family": 0, "conditions": ["nominal"], "profiles": ["reg"],
            "reps": 2, "graduated": {"tasks": {}}, "first_time": {"tasks": {}},
            "era2": {"targets": {"0": {"known": 7, "first_time": 3}, "7": {"known": 7, "first_time": 3}},
                     "known_cap": 2, **era2}}


class Boundary(unittest.TestCase):
    """The driver's rotation (scripts/era2.py rotate_graduation, called by scripts/lineages.py Driver.era2_rotate)."""

    RSV = {"T978": {"family": 7, "out_at": 11, "why": "reserve: saturated (test)", "retention": True},
           "T979": {"family": 7, "out_at": 11, "why": "reserve: saturated (test)", "retention": True}}

    def test_put_back_leaves_the_reserve_and_stays_known(self):
        m = ex(11, reserve=dict(self.RSV), withdrawn={"T978": "x", "T979": "x"})
        n = ex(12, put_back={"T978": WHY})
        n["graduated"]["tasks"]["T978"] = {**SPEC7, "from_lineage": 10, "was": "put-back",
                                           "offsets": {"dev": [6, 8], "guard": [0, 3], "train": [0, 1]}}
        merged = json.loads(json.dumps(n))
        merged["graduated"]["tasks"].update({"T872": {**SPEC7, "from_lineage": 11}, "T873": {**SPEC7, "from_lineage": 11}})
        rot, info = E.rotate_graduation(m, n, merged, None, 12)
        self.assertIn("T978", rot["graduated"]["tasks"])
        self.assertEqual(rot["graduated"]["tasks"]["T978"], n["graduated"]["tasks"]["T978"])
        self.assertNotIn("T978", rot["era2"]["reserve"])
        self.assertIn("T979", rot["era2"]["reserve"])                   # the rest of lineage 11's list rides on
        self.assertTrue(rot["era2"]["reserve"]["T979"]["retention"])
        self.assertEqual(info["retired"], ["T872"])                     # cap 2 here: the exam's own is pinned
        # 12 -> 13 (nothing hand-listed in exam 13): T978 is known and in no reserve, so it stays
        e13 = ex(13)
        m13 = json.loads(json.dumps(e13))
        m13["graduated"]["tasks"] = dict(rot["graduated"]["tasks"])
        rot13, _ = E.rotate_graduation(rot, e13, m13, None, 13)
        self.assertIn("T978", rot13["graduated"]["tasks"])

    def test_put_back_emptied_by_d111_keeps_its_reserve_entry(self):
        """A put-back task the plan's D111 cuts emptied is not exam n's own: its reserve entry (exam n's) stays."""
        m = ex(11, reserve=dict(self.RSV))
        d111 = {"family": 7, "out_at": 12, "why": "D111: no condition with a recorded win is left", "left": "graduated"}
        n = ex(12, put_back={"T978": WHY}, reserve={"T978": d111})
        rot, _ = E.rotate_graduation(m, n, json.loads(json.dumps(n)), None, 12)
        self.assertNotIn("T978", rot["graduated"]["tasks"])
        self.assertEqual(rot["era2"]["reserve"]["T978"], d111)

    def test_without_put_back_as_before(self):
        """No era2.put_back: lineage m's reserve is carried as it always was (a reserve task never comes back)."""
        m = ex(11, reserve=dict(self.RSV))
        n = ex(12)
        merged = json.loads(json.dumps(n))
        merged["graduated"]["tasks"]["T978"] = {**SPEC7, "from_lineage": 10}
        rot, _ = E.rotate_graduation(m, n, merged, None, 12)
        self.assertNotIn("T978", rot["graduated"]["tasks"])
        self.assertEqual(rot["era2"]["reserve"]["T978"], self.RSV["T978"])


if __name__ == "__main__":
    unittest.main()
