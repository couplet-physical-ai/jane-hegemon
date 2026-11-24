"""data/multiscene: the seed block, the pool re-check, the plan / row checks and the set build (stdlib only; the box
hook's geometry with numpy when it is there)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from data import multiscene as MS
from data.multiscene import build as MB
from data.multiscene import leak as L

REPO = MS.REPO
L4 = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"

try:
    import numpy  # noqa: F401
    HAVE_NP = True
except ImportError:
    HAVE_NP = False


def all_kit_seeds() -> set[int]:
    return {MS.kit_seed(f"T{n}", c, p, o) for n in range(400, 450) for c in range(5) for p in MS.PROFILES for o in range(20)}


class SeedBlock(unittest.TestCase):
    def test_every_block_seed_is_legal(self):
        seeds = all_kit_seeds()
        self.assertEqual(len(seeds), 50 * 5 * 2 * 20)          # one seed per slot, no overlap between tasks
        self.assertTrue(all(MS.SEED_LO <= s <= MS.SEED_HI for s in seeds))
        for s in list(seeds)[::97]:
            self.assertIsNone(L.kit_seed_problem(s))

    def test_disjoint_from_every_other_seed_we_or_the_lab_use(self):
        from stage import exam as EX
        from stage import firsttime as FT
        from tasks import kit as K
        from vault import core as VC
        seeds = all_kit_seeds()
        for lo, hi in EX.SPLITS.values():
            self.assertFalse(any(lo <= s <= hi for s in seeds), (lo, hi))
        for lo, hi, _ in EX.FORBIDDEN:
            self.assertFalse(any(lo <= s <= hi for s in seeds), (lo, hi))
        self.assertFalse(any(VC.SEED_LO <= s <= VC.SEED_HI for s in seeds))
        for base in FT.BASES.values():
            self.assertFalse(any(base <= s < base + 1000 for s in seeds), base)
        # the kit's validation seeds (D41 offsets 16..19) and every compiled seed of every authored task, all offsets
        kit = set()
        for tj in sorted((REPO / "tasks").glob("T*/task.json")):
            t = json.loads(tj.read_text())
            for c in t["conditions"]:
                for p in t["profiles"]:
                    for o in range(20):
                        for base in (960000, *FT.BASES.values()):
                            kit.add(K.seed_for(t, c, p, o, base=base))
        self.assertTrue(kit)
        self.assertFalse(seeds & kit)
        # the lab's archive recordings (the hand skill's audited archive)
        arc = {int(e["seed"]) for e in json.loads((REPO / "vla" / "archive.json").read_text())["episodes"]}
        self.assertFalse(seeds & arc)
        # every lineage exam's own train / dev / guard bases sit in the splits checked above
        for p in sorted((REPO / "pack" / "exams").glob("lineage-*.json")):
            e = json.loads(p.read_text())
            for k, v in (e.get("seeds") or {}).items():
                if k.endswith("_base"):
                    self.assertFalse(MS.SEED_LO <= int(v) <= MS.SEED_HI, (p.name, k))

    def test_outside_the_block_is_refused(self):
        self.assertIn("outside", L.kit_seed_problem(879999))
        self.assertIn("outside", L.kit_seed_problem(960016))
        self.assertIn("outside", L.kit_seed_problem(970001))
        with self.assertRaises(ValueError):
            MS.kit_seed("T450", 0, "reg", 0)
        with self.assertRaises(ValueError):
            MS.kit_seed("T401", 0, "reg", 20)

    def test_p4a_seeds_are_train_cells_off_the_lineage_offsets(self):
        for c in ("nominal", "v2:hand_block_path", "v1:light_change"):
            for o in MS.P4A_OFFSETS:
                s = MS.p4a_seed(L4, c, "reg", o)
                self.assertIsNone(L.p4a_seed_problem(f"P4a/{c}/reg", s, L4), (c, o, s))
            for o in (0, 1, 16, 19):
                with self.assertRaises(ValueError):
                    MS.p4a_seed(L4, c, "reg", o)
        s0 = MS.p4a_seed(L4, "nominal", "reg", 2) - 2
        self.assertIn("offset", L.p4a_seed_problem("P4a/nominal/reg", s0, L4))
        self.assertIsNotNone(L.p4a_seed_problem("P4a/nominal/reg", 960012, L4))


def fake_tasks(root: Path, exams: Path) -> None:
    pools = {"T401": "dropped", "T402": "ready", "T403": None, "T404": "pending", "T405": "dropped", "T406": "dropped"}
    for t, pool in pools.items():
        d = root / t
        d.mkdir(parents=True)
        j = {"id": t, "conditions": ["nominal"], "profiles": ["reg"], "work_order": f"Move the item for {t} to the tray."}
        if pool:
            j["pool"] = pool
        (d / "task.json").write_text(json.dumps(j))
    exams.mkdir(parents=True)
    (exams / "lineage-9.json").write_text(json.dumps({"first_time": {"tasks": {"T405": {}}, "dev": ["T405"]}}))


class Pools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake_tasks(self.tmp / "tasks", self.tmp / "exams")

    def test_only_dropped_and_unnamed(self):
        s = L.sources(self.tmp / "tasks", self.tmp / "exams")
        self.assertEqual(sorted(s["kit"]), ["T401", "T406"])
        self.assertIn("ready", s["refused"]["T402"])
        self.assertIn("no pool", s["refused"]["T403"])
        self.assertIn("pending", s["refused"]["T404"])
        self.assertIn("exam", s["refused"]["T405"])

    def test_real_tree_never_admits_ready_or_lineage_tasks(self):
        s = L.sources()
        for t, d in s["kit"].items():
            self.assertEqual(json.loads((Path(d) / "task.json").read_text())["pool"], "dropped", t)
        for t in ("T301", "T302", "T305", "T306"):       # lineage 3's first-time tasks: no pool field, never a source
            self.assertNotIn(t, s["kit"])
        for tj in sorted((REPO / "tasks").glob("T*/task.json")):   # whatever is not dropped right now is refused
            if json.loads(tj.read_text()).get("pool") != "dropped":
                self.assertNotIn(tj.parent.name, s["kit"])

    def test_sealed_root_refused(self):
        with self.assertRaises(L.LeakError):
            L.sources(Path("/data/jane-hegemon/sealed/ft-validate"))

    def test_check_plan(self):
        kit = L.sources(self.tmp / "tasks", self.tmp / "exams")["kit"]
        ok = {"task": "T401", "seed": MS.kit_seed("T401", 0, "reg", 0), "ms": {"scenario": "T401/nominal/reg"}}
        L.check_plan([ok], L4, self.tmp / "tasks") if kit else None
        for bad in ({**ok, "task": "T402", "ms": {"scenario": "T402/nominal/reg"}},
                    {**ok, "seed": 960016},
                    {**ok, "ms": {"scenario": "T401/nominal/reg"}, "stage": "/data/jane-hegemon/sealed/x.usda"}):
            with self.assertRaises(L.LeakError):
                L.check_plan([bad], L4, self.tmp / "tasks")

    def test_admitted_rows_leave_out_a_task_that_left_the_pool(self):
        rows = [{"task": "T401", "scenario": "T401/nominal/reg", "seed": MS.kit_seed("T401", 0, "reg", 1)},
                {"task": "T402", "scenario": "T402/nominal/reg", "seed": MS.kit_seed("T402", 0, "reg", 1)}]
        keep, gone = L.admitted_rows(rows, L4, self.tmp / "tasks")
        self.assertEqual([r["task"] for r in keep], ["T401"])
        self.assertEqual(sum(gone.values()), 1)
        with self.assertRaises(L.LeakError):
            L.admitted_rows([{**rows[0], "seed": 960001}], L4, self.tmp / "tasks")


L8 = json.loads((REPO / "pack" / "exams" / "lineage-8.json").read_text())
L9 = json.loads((REPO / "pack" / "exams" / "lineage-9.json").read_text())
REAL_SET = "bda3a832da8dc6ba7900f2a2230b31233911f465fbc250aedc4a024c1941f6b7"   # D68's hand set, lineages 4-9


def p4a_rows(exam: dict, conds, offsets=(2, 9, 15)) -> list[dict]:
    return [{"task": "P4a", "scenario": f"P4a/{c}/{p}", "seed": MS.p4a_seed(exam, c, p, o), "k": o, "id": f"{c}-{p}-{o}"}
            for c in conds for p in MS.PROFILES for o in offsets]


class CutConditions(unittest.TestCase):
    """D106: a P4a row of a condition the exam cut (Era 2 step 1: 21 -> 6) is left out at use time, counted, never a
    LeakError and never used; its seed checks still run; every other problem is still a LeakError."""
    CUT = ("v1:light_change", "v2:hand_steal_relocate", "v2:hand_block_path")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake_tasks(self.tmp / "tasks", self.tmp / "exams")
        self.kit = [{"task": "T401", "scenario": "T401/nominal/reg", "seed": MS.kit_seed("T401", 0, "reg", 3)}]
        self.rows = p4a_rows(L8, ("nominal",) + self.CUT) + self.kit   # built against lineage 8's 21 conditions

    def test_cut_conditions_are_left_out_and_counted(self):
        for c in self.CUT:
            self.assertNotIn(c, L9["conditions"])
            self.assertTrue(L.cut_condition(f"P4a/{c}/reg", L9))
            self.assertFalse(L.cut_condition(f"P4a/{c}/reg", L8))
        self.assertFalse(L.cut_condition("P4a/nominal/hard", L9))
        self.assertFalse(L.cut_condition("T401/v1:light_change/reg", L9))
        keep, gone = L.admitted_rows(self.rows, L9, self.tmp / "tasks")
        self.assertEqual(gone, {L.CUT_CONDITION: 3 * 2 * len(self.CUT)})
        self.assertEqual(sorted({r["scenario"].split("/")[1] for r in keep if r["task"] == "P4a"}), ["nominal"])
        self.assertEqual(len(keep), 6 + 1)
        with self.assertRaises(L.LeakError):     # building a set stays strict: check_rows still refuses them
            L.check_rows(self.rows, L9, self.tmp / "tasks")

    def test_every_other_problem_is_still_a_leak_error(self):
        from stage import exam as EX
        flo = EX.FORBIDDEN[0][0]
        for c in self.CUT + ("nominal",):
            good = p4a_rows(L8, (c,), (2,))[0]
            base = good["seed"] - 2
            for bad in ({**good, "seed": L9["seeds"]["dev_base"]},         # a dev seed
                        {**good, "seed": 960012},                          # the dev split
                        {**good, "seed": L9["seeds"]["guard_base"]},       # a guard seed
                        {**good, "seed": flo},                             # a forbidden block
                        {**good, "seed": base},                            # a lineage train-cell offset (0)
                        {**good, "seed": base + 17},                       # the D41 reserve (16..19)
                        {**good, "scenario": f"P4a@x/{c}/reg"},            # a sealed token
                        {**good, "scenario": f"P4a/{c}"}):                 # not task/condition/profile
                with self.assertRaises(L.LeakError, msg=(c, bad["seed"], bad["scenario"])):
                    L.admitted_rows([bad], L9, self.tmp / "tasks")
        with self.assertRaises(L.LeakError):     # a first-time task in a cut condition's clothes
            L.admitted_rows([{"task": "P4a", "scenario": "T911/v1:light_change/reg", "seed": self.rows[0]["seed"]}], L9,
                            self.tmp / "tasks")
        with self.assertRaises(L.LeakError):     # a kept condition's seed off its own block (lineage 9 reordered)
            L.admitted_rows(p4a_rows(L8, ("v1:pose_far",), (2,)), L9, self.tmp / "tasks")
        with self.assertRaises(L.LeakError):     # a kit seed outside the block
            L.admitted_rows([{**self.kit[0], "seed": 960001}], L9, self.tmp / "tasks")

    def test_lineage_8_is_unchanged(self):
        keep, gone = L.admitted_rows(self.rows, L8, self.tmp / "tasks")
        self.assertEqual(gone, {})
        self.assertEqual(json.dumps(keep, sort_keys=True), json.dumps(self.rows, sort_keys=True))

    @unittest.skipUnless((MS.ROOT / "sets" / REAL_SET[:16] / "rows.jsonl").is_file(), "the real set is not on this box")
    def test_the_real_set_against_lineage_9(self):
        from night import framesextra as FX
        d = MB.find_set(REAL_SET)
        _, rows = MB.load_set(d, verify_files=False)
        keep8, gone8 = L.admitted_rows(rows, L8)
        self.assertEqual((len(keep8), gone8), (len(rows), {}))
        keep, gone = L.admitted_rows(rows, L9)
        self.assertEqual(set(gone), {L.CUT_CONDITION})
        self.assertEqual(len(keep) + gone[L.CUT_CONDITION], len(rows))
        self.assertEqual({r["scenario"].split("/")[1] for r in keep if r["task"] == "P4a"} - set(L9["conditions"]), set())
        picked = FX.pick(keep, FX.check_key(L9["night"]["frames_extra"]))
        self.assertGreaterEqual(len(picked), 1000)
        self.assertEqual({r["labels"]["hand"] for r in picked}, {"yes", "no"})


def write_episode(raw: Path, task: str, cond: str, seed: int, n: int, hand_every: int = 3) -> dict:
    d = raw / "b0" / "out" / task / cond.replace(":", "_") / "scripted" / f"s{seed}"
    (d / "ms" / "frames").mkdir(parents=True)
    (d / "result.json").write_text(json.dumps({"task": task, "seed": seed, "success": True}))
    lines = []
    for k in range(n):
        fr = {}
        for cam in ("top", "wrist_l", "wrist_r"):
            name = f"{k:05d}_{cam}.jpg"
            (d / "ms" / "frames" / name).write_bytes(JPEG + f"{task}{seed}{k}{cam}".encode())
            fr[cam] = f"frames/{name}"
        lines.append(json.dumps({"k": k, "t": k / 3, "frames": fr, "hand": "yes" if k % hand_every == 0 else "no",
                                 "where": "source", "placed": "no", "stage": "grasp: approach", "step": "grasp"}))
    (d / "ms" / "labels.jsonl").write_text("\n".join(lines) + "\n")
    return {"task": task, "seed": seed, "ms": {"scenario": f"{task}/{cond}/reg", "hand": {"visits": 2}}}


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake_tasks(self.tmp / "tasks", self.tmp / "exams")
        self.raw = self.tmp / "raw"
        self.into = self.tmp / "sets"

    def _plan(self, specs):
        (self.raw / "plan-b0.json").write_text(json.dumps({"episodes": specs}))

    def test_build_manifest_and_use_time_check(self):
        specs = [write_episode(self.raw, "T401", "nominal", MS.kit_seed("T401", 0, "reg", 0), 6),
                 write_episode(self.raw, "T406", "nominal", MS.kit_seed("T406", 0, "reg", 0), 6)]
        self._plan(specs)
        res = MB.build([self.raw], self.into, L4, embed=False, tasks_root=self.tmp / "tasks")
        self.assertEqual(res["rows"], 12)
        d = Path(res["set"])
        man, rows = MB.load_set(d)
        self.assertEqual(MB.set_sha(d), res["manifest_sha256"])
        self.assertLessEqual(man["diversity"]["max_scene_share"], 0.5)
        self.assertEqual(sorted(man["sources"]["kit"]), ["T401", "T406"])
        self.assertTrue(all(r["work_order"].startswith("Move the item") for r in rows))
        self.assertEqual(len([f for f in man["files"] if f.startswith("frames/")]), 36)
        c = MB.check(d, L4, self.tmp / "tasks")
        self.assertEqual(c["admitted"], 12)
        # a frame changed after the build: the set no longer loads
        f = d / rows[0]["frames"]["top"]
        f.write_bytes(f.read_bytes() + b"x")
        with self.assertRaises(L.LeakError):
            MB.load_set(d)

    def test_refuses_a_ready_task_and_one_room_sets(self):
        specs = [write_episode(self.raw, "T402", "nominal", MS.kit_seed("T402", 0, "reg", 0), 4)]
        self._plan(specs)
        with self.assertRaises(L.LeakError):
            MB.build([self.raw], self.into, L4, embed=False, tasks_root=self.tmp / "tasks")
        raw2 = self.tmp / "raw2"
        self.raw = raw2
        self._plan([write_episode(raw2, "T401", "nominal", MS.kit_seed("T401", 0, "reg", 0), 4)])
        with self.assertRaises(L.LeakError):     # one room = 100 % of the rows
            MB.build([raw2], self.into, L4, embed=False, tasks_root=self.tmp / "tasks")


@unittest.skipUnless(HAVE_NP, "numpy")
class Geometry(unittest.TestCase):
    def test_plan_visit_keeps_clear_of_the_tcps(self):
        import numpy as np

        from data.multiscene import rec as R
        rng = np.random.default_rng(0)
        anchor = np.array([0.4, 0.3, 0.85])
        tcp = anchor + np.array([0.0, 0.0, 0.1])
        p = R.plan_visit(anchor, [1, 0, 0], [0, 1, 0], rng, [tcp])
        self.assertIsNotNone(p)
        self.assertGreaterEqual(float(np.linalg.norm(np.array(p["hover"]) - tcp)), 0.15)
        rows = p["rows"]
        self.assertEqual(rows[0][1:4], list(R.PARK))
        self.assertEqual(rows[-1][1:4], list(R.PARK))
        self.assertTrue(all(b[0] > a[0] for a, b in zip(rows, rows[1:])))

    def test_visible_frac_and_label(self):
        import numpy as np

        from data.multiscene import rec as R
        K = np.array([[100.0, 0, 50], [0, 100.0, 50], [0, 0, 1]])
        T = np.eye(4)
        pts = np.array([[0, 0, 1.0], [0.1, 0, 1.0], [0, 0, -1.0], [5, 0, 1.0]])
        n, f = R.visible_frac(pts, T, K, 100, 100)
        self.assertEqual((n, f), (2, 0.5))
        dep = np.full((100, 100), 0.5)
        n, _ = R.visible_frac(pts, T, K, 100, 100, dep)
        self.assertEqual(n, 0)
        self.assertEqual(R.hand_label(20, 0.3, 0.1, 8), "yes")
        self.assertEqual(R.hand_label(0, 0.0, 0.1, 8), "no")
        self.assertIsNone(R.hand_label(3, 0.02, 0.1, 8))

    def test_kit_where(self):
        import numpy as np

        from data.multiscene import rec as R
        regs = {"target": [{"center": [1.0, 0.0, 0.8], "half": [0.05, 0.05, 0.03]}]}
        start = np.array([0.0, 0.0, 0.8])
        self.assertEqual(R.kit_where(start, start, 0.0, 0.5, regs, {}, True, 0.0), ("source", "no"))
        self.assertEqual(R.kit_where(np.array([0.5, 0, 0.9]), start, 0.1, 0.02, regs, {}, True, 50.0), ("gripper", "no"))
        self.assertEqual(R.kit_where(np.array([1.0, 0, 0.8]), start, 0.0, 0.5, regs, {}, True, 1.0), ("target", "yes"))
        self.assertEqual(R.kit_where(np.array([0.5, 0.5, 0.8]), start, 0.0, 0.5, regs, {}, True, 0.0), ("bench", "no"))
        self.assertEqual(R.kit_where(np.array([0.5, 0.5, 0.8]), start, 0.0, 0.5, regs, {}, False, 0.0)[0], "unseen")

    def test_step_word(self):
        from data.multiscene import rec as R
        self.assertEqual(R.step_word("grasp: approach"), "reach")
        self.assertEqual(R.step_word("transport"), "carry")
        self.assertEqual(R.step_word("release"), "release")
        self.assertIsNone(R.step_word(""))


if __name__ == "__main__":
    unittest.main()
