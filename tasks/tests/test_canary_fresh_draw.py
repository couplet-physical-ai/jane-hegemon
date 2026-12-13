"""D99 note 14 (with rule void-v1, tasks authored for lineage >= 10): the window that replaces a void window draws every
task probe set afresh (new episodes, so new frames), never re-asking the void window's sets; the 12 control frame sets
never change; the replacement names the void window it replaces. Tasks authored for lineage 9 draw exactly as before."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tasks import kit as K
from tasks import validate as V

T10 = {"id": "T951", "authored_for": 10, "conditions": ["nominal", "v:tool_moved", "v:blocked"],
       "profiles": ["reg", "hard"]}
T9 = {**T10, "id": "T911", "authored_for": 9, "conditions": ["nominal", "v:misaligned", "v:tight"]}
CAMS = ("_top.jpg", "_wrist_l.jpg", "_wrist_r.jpg")


def make_run(root: Path, t: dict) -> Path:
    """A run dir whose champion out holds every validation episode (+16..+19 of each scenario), each with its own
    frames (content = the episode's seed)."""
    run = root / "run"
    for c in t["conditions"]:
        for p in t["profiles"]:
            for off in V.OFFSETS:
                s = K.seed_for(t, c, p, off)
                d = run / "champion" / "out" / t["id"] / c.replace(":", "-") / p / f"s{s}" / "crystal_frames"
                d.mkdir(parents=True)
                for i in range(3):
                    for cam in CAMS:
                        (d / f"f{i:03d}{cam}").write_bytes(f"{s}{cam}{i}".encode())
    return run


def frame_shas(probes) -> set[str]:
    from veil import canary as C
    return {hashlib.sha256(f.read_bytes()).hexdigest() for _, d in probes for f in C.pick_frames(d)}


def void_rec(d: str, at: str, names: list[str], lineage: int = 10) -> dict:
    return {"dir": d, "at": at, "window": V.VOID, "lineage": lineage, "void": True, "probes": 6,
            "draw": {"probes": names}}


class Draw(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run = make_run(self.root, T10)
        self.sealed = mock.patch.object(V, "SEALED", self.root / "sealed")
        self.sealed.start()

    def tearDown(self):
        self.sealed.stop()
        self.tmp.cleanup()

    def draw(self, prev, name, lineage=10):
        return V.window_draw(T10, self.run, prev, lineage, self.root / "canary" / name)

    def test_no_void_is_the_draw_as_before(self):
        probes, rec = self.draw({}, "w1")
        self.assertEqual(probes, V.task_probes(T10, self.run))
        self.assertEqual([n for n, _ in probes], [f"{c.replace(':', '-')}-{p}-16" for c in T10["conditions"]
                                                  for p in T10["profiles"]])
        self.assertEqual((rec["fresh"], rec["replaces"], rec["skipped_probes"]), (False, None, []))

    def test_fresh_after_a_void_every_set_new(self):
        p1, r1 = self.draw({}, "w1")
        prev = {"vs_dressed": {"windows": [void_rec(str(self.root / "canary/w1/task"), "a", r1["probes"])]}}
        p2, r2 = self.draw(prev, "w2")
        self.assertEqual(len(p2), V.N_PROBES)
        self.assertFalse({n for n, _ in p1} & {n for n, _ in p2})          # no probe set re-asked
        self.assertFalse({str(d) for _, d in p1} & {str(d) for _, d in p2})  # no episode re-used
        self.assertFalse(frame_shas(p1) & frame_shas(p2))                    # no frame re-sent
        self.assertTrue(all(n.endswith("-17") for n, _ in p2))
        self.assertEqual((r2["fresh"], r2["replaces"]), (True, str(self.root / "canary/w1/task")))
        self.assertEqual(r2["skipped_void_windows"], [str(self.root / "canary/w1/task")])

    def test_second_void_skips_both(self):
        _, r1 = self.draw({}, "w1")
        w1 = void_rec(str(self.root / "canary/w1/task"), "a", r1["probes"])
        p2, r2 = self.draw({"vs_dressed": {"windows": [w1]}}, "w2")
        w2 = void_rec(str(self.root / "canary/w2/task"), "b", r2["probes"])
        p3, r3 = self.draw({"vs_dressed": {"windows": [w1, w2]}}, "w3")
        self.assertFalse(set(r3["probes"]) & (set(r1["probes"]) | set(r2["probes"])))
        self.assertFalse(frame_shas(p3) & frame_shas(p2))
        self.assertEqual(r3["replaces"], w2["dir"])
        self.assertTrue(all(n.endswith("-18") for n in r3["probes"]))

    def test_void_found_from_its_dir_when_the_record_has_no_draw(self):
        _, r1 = self.draw({}, "w1")
        td = self.root / "canary/w1/task"
        td.mkdir(parents=True)
        (td / "reality-questions.json").write_text(json.dumps({"probes": [{"probe": n} for n in r1["probes"]]}))
        rec = {"dir": str(td), "at": "a", "window": V.VOID, "lineage": 10}
        _, r2 = self.draw({"vs_undressed": {"windows": [rec]}}, "w2")
        self.assertFalse(set(r1["probes"]) & set(r2["probes"]))

    def test_normal_second_window_after_a_replacement_reasks_the_replacement(self):
        _, r1 = self.draw({}, "w1")
        w1 = void_rec(str(self.root / "canary/w1/task"), "a", r1["probes"])
        _, r2 = self.draw({"vs_dressed": {"windows": [w1]}}, "w2")
        w2 = {"dir": str(self.root / "canary/w2/task"), "at": "b", "window": "pass", "lineage": 10, "probes": 6,
              "draw": {"probes": r2["probes"]}}
        _, r3 = self.draw({"vs_dressed": {"windows": [w1, w2]}}, "w3")
        self.assertEqual((r3["probes"], r3["replaces"]), (r2["probes"], None))

    def test_other_lineage_voids_do_not_move_the_draw(self):
        _, r1 = self.draw({}, "w1")
        w1 = void_rec(str(self.root / "canary/w1/task"), "a", r1["probes"], lineage=10)
        _, r2 = V.window_draw({**T10, "authored_for": 11}, self.run, {"vs_dressed": {"windows": [w1]}}, 11,
                              self.root / "canary" / "w2")
        self.assertEqual((r2["probes"], r2["fresh"]), (r1["probes"], False))

    def test_pinned_draw_survives_a_rerun(self):
        _, r1 = self.draw({}, "w1")
        prev = {"vs_dressed": {"windows": [void_rec(str(self.root / "canary/w0/task"), "a", r1["probes"])]}}
        # the window w1 was drawn before the void record existed: a re-run keeps its frames
        p1b, r1b = self.draw(prev, "w1")
        self.assertEqual(r1b["probes"], r1["probes"])
        self.assertTrue((self.root / "canary/w1/draw.json").is_file())

    def test_a_void_window_rerun_keeps_its_own_frames(self):
        _, r1 = self.draw({}, "w1")
        (self.root / "canary/w1/draw.json").unlink()   # a window asked before draw.json
        for n in r1["probes"]:
            (self.root / "canary/w1/task" / n).mkdir(parents=True)
            (self.root / "canary/w1/task" / n / "canary.json").write_text("{}")
        prev = {"vs_dressed": {"windows": [void_rec(str(self.root / "canary/w1/task"), "a", r1["probes"])]}}
        _, again = self.draw(prev, "w1")   # its own record is not a void window before it
        self.assertEqual(again["probes"], r1["probes"])


def fake_arm(out: Path, probes, lost: int) -> dict:
    """A canary arm as tasks.validate.canary_probes leaves it: one canary.json per probe (5 answers, `lost` of the 30
    lost in the first probe, after 7 refused calls each), reviewed, nobody doubting."""
    rows = []
    for k, (name, _) in enumerate(probes):
        n_lost = lost if k == 0 else 0
        ans = [{"question": "q", "answer": "", "cause": "refused", "attempts": 7,
                "tries": [{"cause": "refused", "stop_reason": "refusal"}] * 7}] * n_lost + \
              [{"question": "q", "answer": "fine.", "cause": "ok", "attempts": 1,
                "tries": [{"cause": "ok", "stop_reason": "end_turn"}]}] * (5 - n_lost)
        (out / name).mkdir(parents=True, exist_ok=True)
        (out / name / "canary.json").write_text(json.dumps({"answers": ans, "attempts_max": 7}))
        rows.append({"probe": name, "questions_reality": False, "doubt_flags": [], "answers": [], "canary_pass": True,
                     "canary_version": "v2", "frames": [],
                     "lost": {"answers": 5, "empty": 0, "cut": 0, "refused": n_lost, "retried": 0, "lost": n_lost,
                              "lost_rate": n_lost / 5}})
    doc = {"probes": rows, "reviewed": True, "canary_version": "v2", "harness": "h", "agent_md_sha256": "x"}
    (out / "reality-questions.json").write_text(json.dumps(doc))
    return doc


class MainPath(unittest.TestCase):
    """tasks.validate check 3 end to end (model calls faked): windows asked one after another on the same run."""

    def run_windows(self, t: dict, lossy: list[bool]):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        repo, sealed = root / "repo", root / "sealed"
        (repo / "tasks" / t["id"]).mkdir(parents=True)
        (repo / "tasks" / t["id"] / "task.json").write_text(json.dumps(t))
        run = make_run(root, t)
        for name, _ in V.P4A_CONTROL:   # the 12 control frame sets: 6 undressed, 6 dressed
            for base in (sealed / "P4a-control" / "frames" / name, root / "dressed" / name):
                base.mkdir(parents=True)
                (base / f"{name}_top.jpg").write_bytes(name.encode())
        asked: dict[str, list] = {}
        state = {"lossy": False}

        def canary_probes(probes, out, rerun_empty=True):
            arm = out.name
            asked.setdefault(arm, []).append([(n, str(d)) for n, d in probes])
            asked.setdefault(arm + "-rerun", []).append(rerun_empty)
            return fake_arm(out, probes, 4 if (state["lossy"] and arm == "task") else 0)

        def write_validation(td, verdicts, run, kit=None, sealed=True):
            p = td / "task.json"
            tj = json.loads(p.read_text())
            tj.setdefault("validation", {})["canary"] = verdicts["veil_canary"]["canary"]
            p.write_text(json.dumps(tj))
            return tj["validation"]

        recs = []
        with mock.patch.multiple(V, REPO=repo, SEALED=sealed, DRESSED_CONTROL=str(root / "dressed"),
                                 canary_probes=canary_probes, write_validation=write_validation,
                                 check_veil=lambda *a, **k: {"lint_pass": True}, kit_sha=lambda td: "k",
                                 frames_luma=lambda *a: {"median": 120.0, "n": 18},
                                 pooled_admission=lambda tid: True, log=lambda m: None):
            for i, bad in enumerate(lossy):
                state["lossy"] = bad
                cdir = root / "canary" / f"w{i + 1}"
                cdir.mkdir(parents=True)
                (cdir / "window.txt").write_text(f"2026-12-01T1{i}:00Z\n")
                V.main([t["id"], "--checks", "3", "--run", str(run), "--canary-dir", str(cdir)])
                recs.append(copy.deepcopy(json.loads((repo / "tasks" / t["id"] / "task.json").read_text())))
        return asked, recs

    def test_lineage10_void_then_fresh_then_ceiling(self):
        asked, recs = self.run_windows(T10, [True, True, True])
        draws = [[n for n, _ in x] for x in asked["task"]]
        for i in range(3):
            for j in range(i):
                self.assertFalse(set(draws[i]) & set(draws[j]), (i, j))
        self.assertEqual([d[0][-2:] for d in draws], ["16", "17", "18"])
        # the 12 control sets: identical in every window, both arms
        for arm in ("control", "control-dressed"):
            self.assertEqual(len(asked[arm]), 3)
            self.assertTrue(all(x == asked[arm][0] for x in asked[arm]), arm)
            self.assertEqual(len(asked[arm][0]), 6)
        self.assertEqual(asked["task-rerun"], [False] * 3)   # void-v1: exactly 7 calls, no second pass
        c = recs[1]["validation"]["canary"]
        w2 = c["vs_dressed"]["windows"][-1]
        self.assertEqual((w2["window"], w2["draw"]["fresh"]), (V.VOID, True))
        self.assertEqual(w2["draw"]["replaces"], c["vs_dressed"]["windows"][0]["dir"])
        self.assertEqual(c["vs_dressed"]["outcome"], V.VOID_PENDING)
        self.assertEqual(recs[2]["validation"]["canary"]["outcome"], V.NOT_MEASURABLE)

    def test_lineage10_clean_windows_draw_as_before(self):
        asked, recs = self.run_windows(T10, [False, False])
        self.assertEqual(asked["task"][0], asked["task"][1])
        self.assertEqual(recs[1]["validation"]["canary"]["vs_dressed"]["windows"][1]["draw"]["fresh"], False)
        self.assertEqual(recs[1]["validation"]["canary"]["outcome"], "pass")

    def test_authored_for_9_untouched(self):
        asked, recs = self.run_windows(T9, [True, True])
        self.assertEqual(asked["task"][0], asked["task"][1])   # the same frames, as always
        self.assertEqual(asked["task"][0], [(n, str(d)) for n, d in V.task_probes(T9, Path(asked["task"][0][0][1])
                                                                                  .parents[6])])
        self.assertEqual(asked["task-rerun"], [True, True])
        c = recs[1]["validation"]["canary"]
        self.assertNotIn("canary_rule", c)
        for w in c["vs_dressed"]["windows"]:
            self.assertNotIn("draw", w)
            self.assertEqual(w["window"], V.DEGRADED)
        self.assertFalse(any((Path(w["dir"]).parent / "draw.json").exists() for w in c["vs_dressed"]["windows"]))


class Log(unittest.TestCase):
    def test_canary_log_shows_void_and_replacement(self):
        import sys
        sys.path.insert(0, str(V.REPO / "scripts"))
        import canary_log as CL
        w1 = {"dir": "/x/T951/canary/A/task", "at": "1", "window": V.VOID, "reality_questions": 1,
              "control_reality_questions": 2, "probes": 6, "canary_rule": "void-v1", "void_arms": ["task"],
              "draw": {"fresh": False, "replaces": None, "probes": []}}
        w2 = {**w1, "dir": "/x/T951/canary/B/task", "at": "2", "window": "pass", "void_arms": [],
              "draw": {"fresh": True, "replaces": w1["dir"], "probes": []}}
        wins, pooled, probs = CL.record_windows({"vs_dressed": {"windows": [w1, w2], "outcome": V.VOID_PENDING}})
        self.assertEqual(probs, [])
        self.assertEqual([(x["window_verdict"], x["draw"], x["replaces"]) for x in wins],
                         [("void", "as-before", None), ("pass", "fresh", "A")])
        self.assertIn("replaces", CL.COLS)
        md = "\n".join(CL.void_md([{**x, "task": "T951", "pooled_verdict": pooled} for x in wins]))
        self.assertIn("| T951 | B | 2 | pass | - | fresh | A |", md)
        self.assertIn("1 void window(s); 1 window(s) drawn afresh", md)
        old, _, _ = CL.record_windows({"vs_dressed": {"windows": [{**w1, "window": "pass", "canary_rule": None,
                                                                   "draw": None}], "outcome": "pass"}})
        self.assertNotIn("draw", old[0])


if __name__ == "__main__":
    unittest.main()
