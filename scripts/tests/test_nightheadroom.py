"""scripts/nightheadroom.py (D89 rule 1) on small synthetic run dirs: G, R, D, Δmax and the verdict per library_in
(champion and declared start libraries), "pending" for absent records, copied rows counted once, void rounds and later
generations' days ignored, and nothing written under runs/.

    timeout 300 python3 -m unittest discover -s scripts/tests -p test_nightheadroom.py
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("nightheadroom_under_test", REPO / "scripts" / "nightheadroom.py")
NH = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = NH
spec.loader.exec_module(NH)

SEED = "aaaaaaaa11112222"     # the lineage's seed library (16 hex; caches use the first 8)
CHOICE = "bbbbbbbb33334444"   # exam start_library choice "lib-b"
UNBUILT = "cccccccc55556666"  # choice "lib-c": pinned, but never rehearsed in this lineage


def jdump(p: Path, x) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(x))
    return p


class Rows:
    """Distinct run rows (a counter keeps two runs of one cell distinct; copies of one row stay identical)."""

    def __init__(self):
        self.n = 0

    def __call__(self, cell: str, ok: bool, phase: str = "rehearse", strict: bool = True, **kw) -> dict:
        self.n += 1
        scn, seed = cell.split("|")
        return {"scenario": scn, "seed": int(seed), "rep": 0, "phase": phase, "valid": True, "success": ok,
                "strict": strict if ok else False, "wall_s": float(self.n), **kw}


# the train pool: 6 P4a cells + 4 cells of T500 (graduated from lineage 1, so newly graduated in lineage 2) +
# 2 cells of T400 (graduated earlier)
P4A = [f"P4a/c{i}/reg|9{i:03d}" for i in range(6)]
T500 = [f"T500/v:x/{p}|8{i:03d}" for i, p in enumerate(("reg", "hard", "reg", "hard"))]
T400 = ["T400/nominal/reg|7000", "T400/nominal/hard|7001"]
POOL = P4A + T500 + T400


class NightHeadroomTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="nighthr-"))
        self.env = mock.patch.dict(os.environ, {"JH_ROOT": str(self.root)})
        self.env.start()
        self.run = self.root / "runs" / "lineage-2"
        self.exam = jdump(self.root / "exam-lineage-2.json", {
            "graduated": {"tasks": {"T500": {"from_lineage": 1}, "T400": {"from_lineage": 0}}},
            "start_library": {"choices": {
                "lib-b": {"jane_lib": "1" * 40, "library": "lib-b", "library_sha": CHOICE},
                "lib-c": {"jane_lib": "2" * 40, "library": "lib-c", "library_sha": UNBUILT}}}})
        jdump(self.run / "seed-library.json", {"library_sha": SEED[:8], "harness": "g0-jane-harness-seed"})
        jdump(self.run / "state.json", {"gen": 1, "seed": {"id": "g0-jane-harness-seed"},
                                        "champion": {"id": "g0-jane-harness-seed"}})
        self.row = Rows()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    # -------------------------------------------------------------------------------------------- builders
    def round(self, rid: str, start: str | None, day_done: set[str] | None = None):
        rd = self.run / "rounds" / rid
        st = {"cand": rid, "library_in": f"/libs/{start or 'seed'}"}
        if start:
            st["start_library"] = {"choice": start, "library": f"/libs/{start}",
                                   "library_sha": CHOICE if start == "lib-b" else UNBUILT}
        jdump(rd / "round.json", st)
        if day_done is not None:
            jdump(rd / "arms" / "day.json", [self.row(c, c in day_done, phase="day") for c in POOL])
        return rd

    def night(self, rd: Path, lib8: str, old: dict[str, bool], new: dict[str, bool], cache: bool = True,
              reruns: list[tuple[dict, dict]] = (), n: int = 1):
        """One rehearsal on library lib8: the cached old first pass `old`, the new arm `new`, optional repeats."""
        nd = rd / "night"
        jdump(nd / "night.json", {"library_sha_in": lib8, "shipped": False})
        cp = self.run / "shared" / f"rehearse-base-{lib8}.json"
        have = json.loads(cp.read_text()) if cp.exists() else {}
        olds = []
        for c, ok in old.items():
            key = c.replace("|", "#0#")
            if key not in have:
                have[key] = self.row(c, ok)
            olds.append(have[key])
        if cache:
            jdump(cp, have)
        cells = [{"scenario": c.split("|")[0], "seed": int(c.split("|")[1])} for c in old]
        rr = [{"old": [self.row(c, ok) for c, ok in o.items()], "new": [self.row(c, ok) for c, ok in w.items()]}
              for o, w in reruns]
        jdump(nd / "rehearsals" / f"rehearsal-{n}.json", {
            "cells": cells, "rows": {"old": olds, "new": [self.row(c, ok) for c, ok in new.items()], "reruns": rr},
            "score": {"orders": [{"old": "done" if old[c] else "not done"} for c in old]}})

    def run_check(self, gen: int, out: Path | None = None) -> tuple[dict, str]:
        out = out or self.root / "diag" / f"headroom-lineage-2-gen-{gen}.json"
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = NH.main(["--lineage", "2", "--gen", str(gen), "--exam", str(self.exam), "--out", str(out)])
        self.assertEqual(rc, 0)
        return json.loads(out.read_text()), buf.getvalue()

    def snapshot(self) -> dict:
        return {str(p.relative_to(self.run)): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in self.run.rglob("*") if p.is_file()}

    def lib(self, out: dict, sha8: str) -> dict:
        return next(e for e in out["libraries"] if e["library_in"] == sha8)

    # -------------------------------------------------------------------------------------------- tests
    def test_no_headroom_numbers(self):
        """Seed library: the floor completes every cell, the cached twin misses 2 P4a cells -> G 2; the twin does
        all 4 newly graduated T500 cells -> R 1.0; G < 8 and R >= 0.80 -> no headroom."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        old = {c: True for c in POOL}
        old[P4A[0]] = old[P4A[1]] = False
        self.night(rd, SEED[:8], old, dict(old))
        out, text = self.run_check(0)
        e = self.lib(out, SEED[:8])
        self.assertEqual(e["G"]["value"], 2)
        self.assertEqual(e["G"]["cells"], sorted([P4A[0], P4A[1]]))
        self.assertEqual((e["R"]["value"], e["R"]["done"], e["R"]["cells"]), (1.0, 4, 4))
        self.assertEqual(out["newly_graduated"], ["T500"])
        self.assertEqual(e["verdict"], "no headroom")
        self.assertIn("NO HEADROOM", text)
        self.assertEqual(len([ln for ln in text.splitlines() if ln.startswith("STATUS")]), 1)

    def test_headroom_by_R_and_by_G(self):
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        old = {c: True for c in POOL}
        for c in T500[:2]:
            old[c] = False                       # R 2/4 = 0.50 < 0.80, G 2 < 8
        self.night(rd, SEED[:8], old, dict(old))
        out, _ = self.run_check(0)
        e = self.lib(out, SEED[:8])
        self.assertEqual((e["G"]["value"], e["R"]["value"]), (2, 0.5))
        self.assertEqual(e["verdict"], "headroom")
        self.assertIn("R 0.50 < 0.80", e["why"])
        # G >= 8 alone is headroom even with R 1.0: a fresh lineage dir with 8 cached P4a/T400 misses
        shutil.rmtree(self.run / "rounds")
        shutil.rmtree(self.run / "shared")
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        old = {c: (c in T500) for c in POOL}       # 8 non-T500 cells not done on the twin, done on the floor
        self.night(rd, SEED[:8], old, dict(old))
        out, _ = self.run_check(0)
        e = self.lib(out, SEED[:8])
        self.assertEqual((e["G"]["value"], e["R"]["value"], e["verdict"]), (8, 1.0, "headroom"))

    def test_g_counts_only_floor_done_and_strict(self):
        """A day cell that was a disturbed station (success, strict False) is not done; an invalid twin row is no run."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL) - {P4A[2]})
        day = json.loads((rd / "arms" / "day.json").read_text())
        for r in day:
            if f"{r['scenario']}|{r['seed']}" == P4A[3]:
                r["strict"] = False            # disturbed station on the floor: not done
        jdump(rd / "arms" / "day.json", day)
        old = {c: c not in P4A[:4] for c in POOL}
        self.night(rd, SEED[:8], old, dict(old))
        cp = self.run / "shared" / f"rehearse-base-{SEED[:8]}.json"
        cache = json.loads(cp.read_text())
        cache[P4A[0].replace("|", "#0#")]["valid"] = False   # invalid baseline row: not a run, so no G cell
        jdump(cp, cache)
        out, _ = self.run_check(0)
        self.assertEqual(self.lib(out, SEED[:8])["G"]["cells"], [P4A[1]])

    def test_pending_without_rehearsal(self):
        """Gen 1: the champion (seed library, rehearsed) and a candidate declaring lib-c, which has a day but no
        rehearsal baseline in this lineage: its G and R are pending, never guessed; so is its verdict."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        self.night(rd, SEED[:8], {c: True for c in POOL}, {c: True for c in POOL})
        jdump(self.run / "gens" / "gen-1" / "record.json", {"gen": 1, "championBefore": "g0-jane-harness-seed"})
        cand = self.run / "gens" / "gen-1" / "cands" / "g1-0123456789abcdef"
        jdump(cand / "start-library.json", {"start": "lib-c"})
        self.round("g1-0123456789abcdef", "lib-c", day_done=set(POOL))
        out, text = self.run_check(1)
        self.assertEqual(sorted(e["library_in"] for e in out["libraries"]), sorted([SEED[:8], UNBUILT[:8]]))
        e = self.lib(out, UNBUILT[:8])
        self.assertEqual(e["name"], "lib-c")
        self.assertTrue(str(e["G"]["value"]).startswith("pending: no rehearsal baseline"))
        self.assertTrue(str(e["R"]["value"]).startswith("pending: no rehearsal baseline"))
        self.assertTrue(str(e["dmax"]["value"]).startswith("pending:"))
        self.assertEqual(e["verdict"], "pending")
        self.assertEqual(self.lib(out, SEED[:8])["verdict"], "no headroom")
        line = next(ln for ln in text.splitlines() if UNBUILT[:8] in ln)
        self.assertIn("G pending: no rehearsal baseline", line)
        self.assertIn("PENDING", line)

    def test_pending_without_day_or_graduates(self):
        """No day shift on the library yet: G pending; an exam with no task graduated from lineage N-1: R pending."""
        rd = self.round("g0-jane-harness-seed", None, day_done=None)
        self.night(rd, SEED[:8], {c: True for c in POOL}, {c: True for c in POOL})
        jdump(self.exam, {"graduated": {"tasks": {"T400": {"from_lineage": 0}}}})
        out, _ = self.run_check(0)
        e = self.lib(out, SEED[:8])
        self.assertTrue(e["G"]["value"].startswith("pending: no completed day shift"))
        self.assertTrue(e["R"]["value"].startswith("pending: no graduated task with from_lineage 1"))
        self.assertTrue(str(e["D"]["value"]).startswith("pending"))
        self.assertEqual(e["verdict"], "pending")

    def test_dead_cells_twin_only_and_copies_once(self):
        """D: >= 3 distinct twin runs, none done. The cached first pass is copied into the rehearsal file and the
        arm file: one run. A cell only the floor completed is still dead (listed beside D)."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL) - {P4A[4]})
        old = {c: c not in (P4A[4], P4A[5], T400[0]) for c in POOL}
        new = dict(old)
        # P4A[4]: cached fail + new fail + 1 repeat each side = 4 runs -> dead (and the floor did not do it)
        # P4A[5]: cached fail + new fail + repeat old fail = 3 runs -> dead (the floor did it)
        # T400[0]: cached fail + new fail = 2 runs (+ the cached row copied 2x more) -> not dead
        self.night(rd, SEED[:8], old, new,
                   reruns=[({P4A[4]: False, P4A[5]: False}, {P4A[4]: False})])
        x = json.loads((rd / "night" / "rehearsals" / "rehearsal-1.json").read_text())
        jdump(rd / "arms" / "rehearse-t-old.json", x["rows"]["old"])          # an exact copy, as stage/round.py
        jdump(rd / "night" / "rehearsals" / "rehearsal-2.json", x)              # a second rehearsal file reusing it
        out, _ = self.run_check(0)
        D = self.lib(out, SEED[:8])["D"]
        self.assertEqual(D["cells"], sorted([P4A[4], P4A[5]]))
        self.assertEqual(D["value"], 2)
        self.assertEqual(D["completed_by_a_day_shift"], [P4A[5]])
        self.assertEqual(D["of"], len(POOL))

    def test_dmax_matches_night_diag_model(self):
        """Δmax: cells library_in's rehearsals ever completed go to q 0.97; the rest keep p; per 84 over full sets."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        big = [f"P4a/big{i}/reg|6{i:03d}" for i in range(84)]
        old = {c: i >= 4 for i, c in enumerate(big)}
        new = {c: i >= 2 for i, c in enumerate(big)}     # big0, big1 never done; big2, big3 done by the new arm
        self.night(rd, SEED[:8], old, new)
        out, _ = self.run_check(0)
        dm = self.lib(out, SEED[:8])["dmax"]
        cell = {c: [int(old[c]), int(new[c])] for c in big}
        scen = {c.split("|")[0]: cell[c] for c in big}
        want = sum(max(0.0, 0.97 - NH.p_of(cell, scen, c)) for c in big if any(cell[c]))
        self.assertEqual(len(dm["full_sets"]), 1)
        self.assertAlmostEqual(dm["value"][0], round(want, 2), places=2)
        self.assertEqual(dm["value"][0], dm["value"][1])

    def test_void_rounds_and_later_gens_ignored(self):
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        self.night(rd, SEED[:8], {c: c != P4A[0] for c in POOL}, {c: True for c in POOL})
        # a voided round and a later generation's day that would change G must not count for gen 0
        v = self.round("g0-jane-harness-seed.void-x", None, day_done=set())
        self.night(v, SEED[:8], {c: False for c in POOL}, {c: False for c in POOL}, cache=False)
        later = self.round("g1-feedfacefeedface", None, day_done=set())
        os.utime(later / "arms" / "day.json", (4e9, 4e9))
        out, _ = self.run_check(0)
        e = self.lib(out, SEED[:8])
        self.assertEqual((e["G"]["value"], e["G"]["day"]), (1, "g0-jane-harness-seed"))
        self.assertEqual(e["D"]["value"], 0)

    def test_champion_and_declared_start_libraries(self):
        """Gen 1: the champion's library (seed) and each candidate's (declared lib-b, or none: the seed library)."""
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        self.night(rd, SEED[:8], {c: True for c in POOL}, {c: True for c in POOL})
        jdump(self.run / "gens" / "gen-1" / "record.json", {"gen": 1, "championBefore": "g0-jane-harness-seed"})
        cands = self.run / "gens" / "gen-1" / "cands"
        jdump(cands / "g1-1111111111111111" / "start-library.json", {"start": "lib-b"})
        jdump(cands / "g1-2222222222222222" / "candidate.json", {})
        rb = self.round("g1-1111111111111111", "lib-b", day_done=set(POOL))
        self.night(rb, CHOICE[:8], {c: True for c in POOL}, {c: True for c in POOL})
        out, text = self.run_check(1)
        self.assertEqual(out["champion"], "g0-jane-harness-seed")
        seed, b = self.lib(out, SEED[:8]), self.lib(out, CHOICE[:8])
        self.assertEqual(seed["from"], ["champion g0-jane-harness-seed", "g1-2222222222222222"])
        self.assertEqual((b["name"], b["from"]), ("lib-b", ["g1-1111111111111111"]))
        self.assertEqual(len([ln for ln in text.splitlines() if ln.startswith("STATUS")]), 2)

    def test_read_only_and_refuses_runs_out(self):
        rd = self.round("g0-jane-harness-seed", None, day_done=set(POOL))
        self.night(rd, SEED[:8], {c: True for c in POOL}, {c: True for c in POOL})
        before = self.snapshot()
        out_default = self.root / "diag" / "headroom-lineage-2-gen-0.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            NH.main(["--lineage", "2", "--gen", "0", "--exam", str(self.exam)])
        self.assertTrue(out_default.exists())
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            NH.main(["--lineage", "2", "--gen", "0", "--exam", str(self.exam),
                     "--out", str(self.run / "headroom.json")])
        self.assertFalse((self.run / "headroom.json").exists())
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
