"""tasks.kit.chaingate (lot L0b): the chain headroom rule and the start-gap report over reference rows: synthetic rows
judged by the real chain judge (tasks.kit.chainjudge on the L0 test chain), and lot L1's real T1301 box rows
(runs/suite-l13/c1, read-only; skipped where absent). Also tasks.validate.results: a failed stage-start check voids
the teacher batch's row."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tasks.kit import chaingate as G
from tasks.kit import chainjudge as C
from tasks.kit.tests.test_chainjudge import job, run, task

REAL = Path("/data/jane-hegemon/runs/suite-l13/c1")
# pinned to the cells this test was written for (lot L1's first box rows, 19:45-20:24Z Dec 1): the run dir keeps
# growing (later runners already mark a failed start invalid on the box), so the whole dir is not a fixed input
REAL_CELLS = ("smoke1", "smoke2", "smoke4")
REAL_TASK = Path("/data/jane-hegemon/wt/jh-l13-suite-c1/tasks/T1301/task.json")


def res(gt: dict, seed: int, valid=True) -> dict:
    return {"seed": seed, "valid": valid, "invalid_reason": "" if valid else "sim_blowup", "success": gt["success"],
            "gt": gt}


def full_rows(n_ok: int, n_door: int, n_block: int) -> list[dict]:
    """full-chain cells judged by chainjudge: n_ok complete; n_door with the door opened mid-program (S4 fails,
    degrades); n_block with the rake never home (S8, credit only) and the rack never reached (S6 fails)."""
    out, s = [], 960000
    for _ in range(n_ok):
        out.append(res(run(task(), job()), s)); s += 1
    for _ in range(n_door):
        out.append(res(run(task(), job(door_early=10.0)), s)); s += 1
    for _ in range(n_block):
        tr = job()
        for x in tr:
            if x["t"] >= 22:
                x["obj"]["block"] = [0.9, 0.9, 0.8, 0, 0, 0, 1]
        out.append(res(run(task(), tr, end={"on_rack": [["on_rack", False]], "rake_home": [["home", True]]}), s)); s += 1
    return out


def seg_rows(n_ok: int, n_bad: int, n_invalid: int = 0) -> list[dict]:
    """start:K5 cells (stages S5..S8): n_ok complete, n_bad with the rack missed, n_invalid with the door open at boot."""
    out, s = [], 961000
    kit = {"tid": "T999", "seed": 0, "condition": "start:K5"}
    for i in range(n_ok + n_bad + n_invalid):
        kit = {**kit, "seed": s}
        if i < n_ok:
            r = run(task(), job(start_k5=True), kit=kit)
        elif i < n_ok + n_bad:
            r = run(task(), job(start_k5=True), kit=kit, end={"on_rack": [["on_rack", False]], "rake_home": [["home", True]]})
        else:
            r = run(task(), job(start_k5=True, door_at_start=1.5), kit=kit)
        out.append(res(r, s)); s += 1
    return out


class Headroom(unittest.TestCase):
    def test_a_hard_chain_passes(self):
        rows = full_rows(1, 1, 2) + seg_rows(2, 2)
        h = G.headroom(rows)
        self.assertEqual(h["full"]["n"], 4)
        self.assertEqual(h["full"]["chain_success"], 0.25)
        self.assertEqual(h["segments"]["start:K5"]["n"], 4)
        self.assertTrue(h["ok"], h["why"])

    def test_an_easy_chain_fails_on_chain_success(self):
        h = G.headroom(full_rows(4, 0, 1) + seg_rows(1, 3))
        self.assertFalse(h["ok"])
        self.assertIn("chain success 0.8 > 0.6", h["why"])

    def test_an_easy_segment_fails_even_when_the_chain_is_hard(self):
        h = G.headroom(full_rows(0, 2, 2) + seg_rows(4, 0))
        self.assertTrue(h["full"]["ok"])
        self.assertFalse(h["segments"]["start:K5"]["ok"])
        self.assertIn("segment start:K5 (S5-S8) reference credit 1.0 > 0.8", h["why"])

    def test_invalid_rows_never_count(self):
        rows = full_rows(1, 0, 3) + seg_rows(1, 3, n_invalid=4)
        rows.append({**full_rows(1, 0, 0)[0], "valid": False, "invalid_reason": "sim_blowup at 3 s"})
        h = G.headroom(rows)
        self.assertEqual(h["invalid"], 5)
        self.assertEqual(h["full"]["n"], 4)
        self.assertEqual(h["segments"]["start:K5"]["n"], 4)

    def test_nothing_to_read_is_not_a_pass(self):
        self.assertFalse(G.headroom([])["ok"])
        self.assertIn("no valid segment", G.headroom(full_rows(0, 1, 0))["why"])

    def test_lane_rows_read_too(self):
        rows = [{"seed": r["seed"], "valid": True, "subgoals": {"stages": r["gt"]["subgoals"]["stages"]}}
                for r in full_rows(1, 2, 1)]
        self.assertEqual(G.headroom(rows)["full"]["n"], 4)


class StartGap(unittest.TestCase):
    def test_gap_from_full_chains(self):
        # full chains: 4 reach S4's end (the door-early ones degrade S4 but S5.. still latch); of the 4 that passed S4
        # (2 ok + 2 rack-missed) the S5..S8 stages all pass in 2: conditional 0.5; segment success 3/4 -> gap 0.25
        rows = full_rows(2, 1, 2) + seg_rows(3, 1)
        g = G.start_gap(rows)
        k5 = g["starts"]["start:K5"]
        self.assertEqual(k5["prev"], "S4")
        self.assertEqual(k5["cond_n"], 4)
        self.assertEqual(k5["cond_success"], 0.5)
        self.assertEqual(k5["success"], 0.75)
        self.assertEqual(k5["gap"], 0.25)
        self.assertFalse(k5["ok"])
        self.assertFalse(g["ok"])

    def test_small_gap_passes(self):
        g = G.start_gap(full_rows(2, 0, 2) + seg_rows(1, 1))
        self.assertEqual(g["starts"]["start:K5"]["gap"], 0.0)
        self.assertTrue(g["ok"])

    def test_undecidable_without_full_chains(self):
        g = G.start_gap(seg_rows(2, 0))
        self.assertIsNone(g["ok"])
        self.assertIn("cannot be shown", g["starts"]["start:K5"]["why"])

    def test_pose_gap_against_real_end_states(self):
        t = task()
        g = G.start_gap(full_rows(2, 0, 0) + seg_rows(1, 0), task=t)
        pose = g["starts"]["start:K5"]["pose"]
        self.assertEqual(pose["n"], 2)
        # authored K5 block (0.65, 0, 0.85) = where the full chains left it at S4's end
        self.assertEqual(pose["objects"]["block"]["max_mm"], 0.0)
        self.assertEqual(pose["objects"]["rake"]["max_mm"], 0.0)

    def test_cli_on_a_dir(self):
        for rows, gap_rc, head_rc in ((full_rows(2, 0, 2) + seg_rows(1, 1), 0, 0),     # 0.5 chain success: headroom
                                      (full_rows(4, 0, 0) + seg_rows(1, 1), 0, 1)):    # 1.0: no headroom
            with tempfile.TemporaryDirectory() as d:
                for i, r in enumerate(rows):
                    p = Path(d) / f"c{i}"
                    p.mkdir()
                    (p / "result.json").write_text(json.dumps(r))
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(G.main(["startgap", d]), gap_rc)
                    self.assertEqual(G.main(["headroom", d]), head_rc)
                self.assertIn('"segments"', out.getvalue())


@unittest.skipUnless(REAL.is_dir(), "lot L1's T1301 box rows are not on this machine")
class RealRows(unittest.TestCase):
    """Lot L1's first T1301 box rows (read-only test data): every row has a stage block; the one row whose start check
    failed (smoke2 start:K10, the door not shut by the settle) is invalid; segment cells are grouped by their start."""

    def setUp(self):
        self.rows = G.load([str(REAL / c) for c in REAL_CELLS if (REAL / c).is_dir()])
        if not self.rows:
            self.skipTest("no result.json yet")

    def test_every_row_is_a_chain_row(self):
        cs = [G.cell(r) for r in self.rows]
        self.assertTrue(all(c is not None for c in cs))
        self.assertTrue(all(c["condition"].startswith("start:K") or c["condition"] == "full" for c in cs))

    def test_failed_start_is_invalid_in_both_readers(self):
        from tasks import validate as V
        bad = [r for r in self.rows if (r["gt"].get("start_check") or {}).get("valid") is False]
        self.assertTrue(all(r.get("valid") is True for r in bad))   # what the box row said
        self.assertTrue(all(not G.cell(r)["valid"] for r in bad))
        with tempfile.TemporaryDirectory() as d:
            for i, r in enumerate(self.rows):
                (Path(d) / f"{i}").mkdir()
                (Path(d) / f"{i}" / "result.json").write_text(json.dumps(r))
            vr = V.results(Path(d))
        self.assertEqual(sum(1 for x in vr if not x["valid"]), len(bad))
        self.assertTrue(all("stage start not satisfied" in x["mode"] for x in vr if not x["valid"]))

    def test_headroom_and_gap_read_them(self):
        h = G.headroom(self.rows)
        self.assertTrue(h["segments"])
        self.assertTrue(all(g["n"] >= 1 for g in h["segments"].values()))
        t = json.loads(REAL_TASK.read_text()) if REAL_TASK.is_file() else None
        g = G.start_gap(self.rows, task=t)
        self.assertTrue(g["starts"])
        if t is not None:
            ids = [s["id"] for s in C.stage_list(t)]
            for k, s in g["starts"].items():   # a head segment (start:K1, stages 1..j) has no previous stage
                self.assertEqual(s["prev"], ids[s["start"] - 2] if s["start"] >= 2 else None, k)


class ValidateResults(unittest.TestCase):
    def test_a_failed_start_check_voids_the_teacher_row(self):
        from tasks import validate as V
        rows = seg_rows(1, 0, n_invalid=1)
        with tempfile.TemporaryDirectory() as d:
            for i, r in enumerate(rows):
                (Path(d) / f"{i}").mkdir()
                (Path(d) / f"{i}" / "result.json").write_text(json.dumps(r))
            vr = V.results(Path(d))
        self.assertEqual([x["valid"] for x in vr], [True, False])
        self.assertEqual(vr[0]["mode"], rows[0].get("failure_mode"))


if __name__ == "__main__":
    unittest.main()
