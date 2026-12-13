"""D104 (Nov 24): the 8 -> 9 boundary was not re-enterable after the Vault's first-time split, and the re-freeze was
done by hand. scripts/lineages.py now:

- skips every exam-building step of a boundary (graduation, era-2 rotation and trim, the pool join, D90, the carry)
  once lineage n's exam is final (`exam_final` in lineage m's boundary block, or lineage n's own Vault draw is on
  origin/main): a re-entered boundary does the live sync, the checklist, the freeze and the start, nothing else.
  Regression on lineage 9's REAL boundary state (fixtures/d104: lineage 8's driver.json boundary block, lineage 9's
  driver.json and events of the voided start, the seed override; the frozen exam pack/exams/lineage-9.json and
  vault/digests/lineage-9.ft.json from this checkout; no sealed data);
- `lineages.py refreeze N --why TEXT` does D104's hand procedure (void dir, popped freeze fields, the freeze; the
  driver starts it);
- a pack restart at generation 0 (`{"gen": 0}`) fires on state.json while no g1-* round exists;
- the boundary checklist: generation 1's required candidates from the pack itself, and the exam-conformance host rows
  (a mismatch: no start).

    timeout 600 python3 -m unittest scripts.tests.test_d104_boundary
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from unittest import mock

from scripts.tests import test_lineages as TL
from scripts.tests.test_lineages import L, git
from ci import withheld as WH

REPO = Path(__file__).resolve().parents[2]
FIX = Path(__file__).resolve().parent / "fixtures" / "d104"
EXAM8 = WH.read_text("pack/exams/lineage-8.json")
EXAM9 = WH.read_text("pack/exams/lineage-9.json")      # frozen: the Vault-split exam lineage 9 runs on


def missing_real(*need: str) -> str | None:
    """Checklist's real-pack tests read the machine, not fixtures: `node` + the hegemon core (L.CORE, ~/src/hegemon),
    /data/jane-hegemon/{libs,lab} and ~/src/physical-ai-lab. Why not here (CI's container has none of them), or None."""
    have = {"node": shutil.which("node") is not None, "core": L.CORE.exists(),
            "libs": Path("/data/jane-hegemon/libs").is_dir(), "lab": Path("/data/jane-hegemon/lab").is_dir(),
            "labsrc": Path(os.environ.get("JH_LAB_SRC", str(Path.home() / "src/physical-ai-lab"))).is_dir()}
    names = {"node": "node", "core": f"the hegemon core ({L.CORE})", "libs": "/data/jane-hegemon/libs",
             "lab": "the lab tree /data/jane-hegemon/lab", "labsrc": "~/src/physical-ai-lab"}
    miss = [names[k] for k in need if not have[k]]
    return f"needs {', '.join(miss)} (absent here); runs on the devbox" if miss else None


FT9 = WH.read_text("vault/digests/lineage-9.ft.json")
RULE9 = (REPO / "pack/ADOPTION-RULE.lineage-9.md").read_text()
SEED_HARNESS = {"settings.json": "{}\n", "skills/crystallizer/SKILL.md": "---\nlibrary: rust\n---\nc\n",
                "skills/crystallizer/recipe.json": "{}\n", "skills/realtime/SKILL.md": "rt\n"}


D104_WITHHELD = (["pack/exams/lineage-8.json", "pack/exams/lineage-9.json", "vault/digests/lineage-9.ft.json"],
                 "lineage 8's and 9's exams and lineage 9's Vault digest")


@WH.skip_if_withheld(*D104_WITHHELD)
class D104World(TL.World_):
    """Lineage 8 ended (not adopted, D99 step), lineage 9 frozen at the 8 -> 9 boundary from lineage 9's real records."""

    started9 = False

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.r2)
        repo = self.tmp / "push"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        for rel, txt in (("pack/exams/lineage-8.json", EXAM8), ("pack/exams/lineage-9.json", EXAM9),
                         ("vault/digests/lineage-9.ft.json", FT9), ("pack/ADOPTION-RULE.lineage-9.md", RULE9)):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(txt)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "lineage 9 exam (split), its Vault digest and rule")
        git(repo, "push", "-q", "origin", "HEAD:main")
        self.head0 = git(repo, "rev-parse", "HEAD").strip()
        self.r8, self.r9 = self.runs / "lineage-8", self.runs / "lineage-9"
        self.r8.mkdir(parents=True)
        (self.r8 / "ADOPTION-RULE.md").write_text("# Lineage 8\nExam digest `d87bbb958f745d2d`\n")
        (self.r8 / "ended.json").write_text(json.dumps({"reason": "D99 era-2 step end rule", "adopted": False}))
        (self.r8 / "lineage.log").write_text("x\n")
        (self.r8 / "state.json").write_text(json.dumps({"gen": 1, "champion": {"id": "g0-jane-harness-seed"}}))
        self.r9.mkdir(parents=True)
        lib = TL.lib(self.r9 / "seed-library", ["r1"])
        for rel, txt in SEED_HARNESS.items():
            (self.r9 / "seed-harness" / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.r9 / "seed-harness" / rel).write_text(txt)
        seed = json.loads((FIX / "lineage-9-seed-library.json").read_text())
        seed.update({"library_sha": L.files_sha(lib), "harness_dir": str(self.r9 / "seed-harness"),
                     "harness_files_sha": L.harness_sha(SEED_HARNESS)})
        (self.r9 / "seed-library.json").write_text(json.dumps(seed))
        d8 = json.loads((FIX / "lineage-8-driver.json").read_text())
        d8["boundary"]["seed"] = seed
        (self.r8 / "driver.json").write_text(json.dumps(d8))
        d9 = json.loads((FIX / "lineage-9-driver.json").read_text())
        d9["seed"] = seed
        d9["checkout"] = str(self.live)
        (self.r9 / "driver.json").write_text(json.dumps(d9))
        (self.r9 / "freeze.log").write_text("lineage 9 frozen: exam d3766f028fd28e10, vault x/y, rule 0\n")
        (self.r9 / "change-ledger.jsonl").write_text('{"kind": "change-applied", "subject": "boundary-patch"}\n')
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIX / "seed-override-lineage-9.json", L.DRIVER_DIR / "seed-override-lineage-9.json")
        if self.started9:   # lineage 9 started (the voided start of D104, 05:14:53Z)
            (self.r9 / "ADOPTION-RULE.md").write_text(RULE9)
            shutil.copy(FIX / "lineage-9-events.jsonl", self.r9 / "events.jsonl")
            (self.r9 / "lineage.log").write_text("2026-11-24T05:14:53Z lineages: start lineage 9\n")
            (self.r9 / "rounds/g0-jane-harness-seed").mkdir(parents=True)
            (self.r9 / "rounds/g0-jane-harness-seed/round.log").write_text("r\n")
            (self.r9 / "conformance").mkdir()
            (self.r9 / "conformance/gen-0.json").write_text("{}\n")
            (self.r9 / "seed").mkdir()
            (self.r9 / "seed/candidate.json").write_text("{}\n")
            for f in ("capacity.json", "timing.jsonl", ".lineage-started"):
                (self.r9 / f).write_text("{}\n")
        self.started = []
        self.d.start_steps = lambda n: self.started.append(n) or f"lineage {n}: started"
        self.said = []
        self.w.out = self.said.append
        self.grads = []
        orig = self.d.graduate
        self.d.graduate = lambda *a: self.grads.append(a[:2]) or orig(*a)

    def origin_head(self) -> str:
        return subprocess.run(["git", "--git-dir", str(self.origin), "rev-parse", "main"], capture_output=True,
                              text=True).stdout.strip()

    def freezes(self) -> list:
        return [c for c in self.w.calls if c[0] == "freeze"]


class ReenteredBoundary(D104World):
    """Lineage 9 frozen once, its freeze fields popped and its run dir's ADOPTION-RULE.md absent (the re-freeze state)."""

    def setUp(self):
        super().setUp()
        d8 = json.loads((self.r8 / "driver.json").read_text())
        for k in L.REFREEZE_POP:
            d8["boundary"].pop(k, None)
        (self.r8 / "driver.json").write_text(json.dumps(d8))

    def test_lineage_9s_real_state_does_live_sync_freeze_start_only(self):
        self.assertEqual(L.active_lineage(), ("boundary", 8))
        self.d.tick()
        out = "\n".join(self.said)
        self.assertIn("lineage 9's exam is final (the Vault's first-time draw of lineage 9 is in it", out)
        self.assertEqual(self.grads, [])                                   # graduation, rotation, trim, pool, D90, carry
        for never in ("join its batch", "first_time_carry", "D90 at the", "ready pool joins by family", "WOULD commit"):
            self.assertNotIn(never, out)
        self.assertEqual(self.origin_head(), self.head0)                   # nothing committed or pushed
        self.assertEqual(self.origin_file("pack/exams/lineage-9.json"), EXAM9)
        self.assertEqual(git(self.live, "rev-parse", "HEAD").strip(), self.head0)   # the live sync
        self.assertEqual(len(self.freezes()), 1)
        self.assertEqual(self.started, [9])
        self.assertIn("boundary checklist 8 -> 9: OFF", out)
        b = json.loads((self.r8 / "driver.json").read_text())["boundary"]
        self.assertEqual(b["freeze_rc"], 0)
        self.assertEqual(b["live_commit"], self.head0[:7])
        self.assertNotIn("exam_final", b)                                   # skipped steps record nothing new

    def test_a_checklist_that_cannot_run_stops_the_freeze(self):
        """Hegemon 06:41Z: a checklist row that cannot run says FAILED TO RUN and, at a real boundary, stops the freeze
        (this fake live checkout has no pack or stage code to run)."""
        with mock.patch.dict(os.environ, {"JH_BOUNDARY_CHECKLIST": "1"}):
            self.d.tick()
        out = "\n".join(self.said)
        self.assertIn("CHECKLIST FAILED TO RUN: generation 1 required candidates of lineage 9", out)
        self.assertEqual(self.freezes(), [])
        self.assertEqual(self.started, [])
        self.assertIn("FAILED TO RUN", self.last_md())

    def test_dry_tick_says_the_same(self):
        git(self.live, "fetch", "-q", "origin")   # a dry run reads origin/main without a scratch clone
        self.w.dry = True
        self.d.tick()
        out = "\n".join(self.said)
        self.assertIn("lineage 9's exam is final", out)
        self.assertNotIn("join its batch", out)
        self.assertIn("(dry run) would freeze and start lineage 9", out)

    def test_without_any_record_of_the_draw_the_exam_steps_run(self):
        """The negative control: no Vault files of lineage 9, no split_draw, no exam_final -> graduate() runs."""
        repo = self.tmp / "push"
        git(repo, "rm", "-q", "vault/digests/lineage-9.ft.json")
        e = json.loads(EXAM9)
        e["first_time"].pop("split_draw")
        (repo / "pack/exams/lineage-9.json").write_text(json.dumps(e, indent=1) + "\n")
        git(repo, "commit", "-qam", "undrawn")
        git(repo, "push", "-q", "origin", "HEAD:main")
        self.d.graduate = lambda *a: self.grads.append(a[:2]) or a[3]   # spy only
        self.d.tick()
        self.assertEqual(self.grads, [(8, 9)])
        self.assertIn("exam_final", json.loads((self.r8 / "driver.json").read_text())["boundary"])

    def test_exam_final_record_alone_skips(self):
        d8 = json.loads((self.r8 / "driver.json").read_text())
        d8["boundary"]["exam_final"] = {"at": "2026-11-24T04:52:30Z"}
        (self.r8 / "driver.json").write_text(json.dumps(d8))
        self.assertTrue(self.d.exam_final(9, {"first_time": {}}, d8["boundary"]))

    def test_a_generated_exam_copying_lineage_ms_draw_is_not_final(self):
        e = json.loads(EXAM9)
        e["first_time"]["heldout_tokens_file"] = "vault/digests/lineage-8.ft-tokens.json"
        with mock.patch.object(self.d, "show_main", return_value=None):
            self.assertIsNone(self.d.exam_final(9, e, {}))
        self.assertIsNone(self.d.exam_final(9, None, {"exam_final": {"at": "x"}}))

    def test_pinned_drawn_exam_is_final_and_a_mismatch_blocks(self):
        """L14: driver/EXAM-FINAL-lineage-n.sha256 = the drawn exam's sha on origin/main -> final; else BLOCKED."""
        e = json.loads(EXAM9)
        e["first_time"]["heldout_tokens_file"] = "vault/digests/lineage-8.ft-tokens.json"
        txt = json.dumps(e, indent=1) + "\n"
        pin = L.DRIVER_DIR / "EXAM-FINAL-lineage-9.sha256"
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        pin.write_text(hashlib.sha256(txt.encode()).hexdigest() + "  pack/exams/lineage-9.json\n")
        try:
            with mock.patch.object(self.d, "show_main", return_value=txt):
                self.assertIn("pinned drawn exam", self.d.exam_final(9, e, {}))
            with mock.patch.object(self.d, "show_main", return_value=txt + " "):
                with self.assertRaises(L.Blocked):
                    self.d.exam_final(9, e, {})
            with mock.patch.object(self.d, "show_main", return_value=None):
                with self.assertRaises(L.Blocked):
                    self.d.exam_final(9, e, {})
        finally:
            pin.unlink()
        with mock.patch.object(self.d, "show_main", return_value=None):
            self.assertIsNone(self.d.exam_final(9, e, {}))   # no pin: unchanged behaviour


class Refreeze(D104World):
    """D104's state at 05:16Z: lineage 9 frozen at 05:14:53Z and started, its unit stopped before any result."""

    started9 = True

    def test_refreeze_voids_the_start_pops_the_freeze_fields_freezes_and_leaves_the_start(self):
        self.assertEqual(L.active_lineage(), ("active", 9))
        rc = self.d.refreeze(9, "D104: start_library.required removed", tag="d104")
        self.assertEqual(rc, 0, "\n".join(self.said))
        void = self.r9 / "_void-d104"
        for name in ("lineage.log", "rounds", "conformance", "seed", "capacity.json", "timing.jsonl",
                     ".lineage-started", "events.jsonl", "driver.json"):
            self.assertTrue((void / name).exists(), name)
        self.assertEqual(json.loads((void / "driver.json").read_text())["examDigest"], "d3766f028fd28e10")
        self.assertEqual(len((void / "events.jsonl").read_text().splitlines()), 9)
        self.assertTrue((void / "ADOPTION-RULE.md").exists())
        for name in ("change-ledger.jsonl", "freeze.log", "seed-library", "seed-library.json", "seed-harness"):
            self.assertTrue((self.r9 / name).exists(), name)
        self.assertFalse((self.r9 / "lineage.log").exists())
        evs = [json.loads(x) for x in (self.r9 / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e["ts"] for e in evs], ["2026-11-24T04:52:15Z"] * 2)   # the pre-freeze seed records
        d9 = json.loads((self.r9 / "driver.json").read_text())
        self.assertEqual(sorted(d9), sorted(L.REFREEZE_KEEP))
        self.assertTrue((self.r8 / "driver.json.void-d104").exists())
        self.assertEqual(json.loads((self.r8 / "driver.json.void-d104").read_text())["boundary"]["frozen"],
                         "2026-11-24T05:14:53Z")
        self.assertEqual(len(self.freezes()), 1)                             # the boundary's own freeze, once
        self.assertEqual(self.started, [])                                   # the driver starts it
        self.assertEqual(self.origin_head(), self.head0)
        self.assertEqual(self.grads, [])
        self.assertIn("refreeze", (self.r9 / "change-ledger.jsonl").read_text())
        b = json.loads((self.r8 / "driver.json").read_text())["boundary"]
        self.assertEqual(b["freeze_rc"], 0)
        self.assertEqual(b["freeze_attempts"], 2)
        # the driver's next tick: lineage 9 frozen, not started -> start
        self.assertEqual(L.active_lineage(), ("active", 9))
        self.d.tick()
        self.assertEqual(self.started, [9])

    def test_dry_run_moves_nothing(self):
        git(self.live, "fetch", "-q", "origin")
        self.w.dry = True
        before = sorted(p.name for p in self.r9.iterdir())
        self.assertEqual(self.d.refreeze(9, "why", tag="dry"), 0)
        self.assertEqual(sorted(p.name for p in self.r9.iterdir()), before)
        self.assertIn("WOULD move", "\n".join(self.said))
        self.assertIn("(dry run: lineage 9 would now be frozen", "\n".join(self.said))   # (FakeWorld.freeze ignores dry)

    def test_refused_while_the_unit_is_active(self):
        self.w.active.add("jane-lineage-9.service")
        self.assertEqual(self.d.refreeze(9, "why"), 2)
        self.assertIn("REFUSED", "\n".join(self.said))
        self.assertTrue((self.r9 / "lineage.log").exists())
        self.assertEqual(self.freezes(), [])

    def test_refused_with_a_generation_verdict(self):
        (self.r9 / "gens/gen-1").mkdir(parents=True)
        (self.r9 / "gens/gen-1/record.json").write_text("{}")
        self.assertEqual(self.d.refreeze(9, "why"), 2)
        self.assertIn("generation verdicts", "\n".join(self.said))

    def test_refused_when_the_previous_lineage_has_not_ended(self):
        (self.r8 / "ended.json").unlink()
        self.assertEqual(self.d.refreeze(9, "why"), 2)

    def test_refused_while_the_tick_lock_is_held(self):
        with open(L.DRIVER_DIR / "tick.lock", "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            orig = L.tick_lock
            with mock.patch.object(L, "tick_lock", lambda wait_s=0, enabled=True: orig(0.5, enabled)):
                self.assertEqual(self.d.refreeze(9, "why"), 2)
        self.assertIn("tick lock", "\n".join(self.said))
        self.assertTrue((self.r9 / "lineage.log").exists())

    def test_cli_needs_why(self):
        with open(os.devnull, "w") as null, self.assertRaises(SystemExit), contextlib.redirect_stderr(null):
            L.main(["refreeze", "9"])


class PackRestartGen0(TL.World_):
    """driver/pack-restart-lineage-<n>.json {"gen": 0}: at state.json (gen 0 complete), before gen 1's first round."""

    def setUp(self):
        super().setUp()
        self.stops = []
        orig = self.w.sh

        def sh(cmd, timeout, cwd=None, env=None, mutating=True):
            if cmd[:3] == ["systemctl", "--user", "stop"]:
                self.stops.append(cmd[3])
                self.w.active.discard(cmd[3] + ".service")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return orig(cmd, timeout, cwd, env, mutating)
        self.w.sh = sh
        self.w.active.add("jane-lineage-2.service")
        self.st = self.r2 / "state.json"
        self.st_text = self.st.read_text().replace('"gen": 2', '"gen": 0')
        self.st.unlink()                                  # gen 0 still measuring: the core has written no state yet
        L.DRIVER_DIR.mkdir(parents=True, exist_ok=True)
        (L.DRIVER_DIR / "pack-restart-lineage-2.json").write_text(json.dumps({"gen": 0, "why": "D105 pack code"}))

    def test_waits_for_state_json_then_restarts_once_moving_the_gen1_draft(self):
        self.d.tick()
        self.assertEqual(self.stops, [])
        self.st.write_text(self.st_text)                  # gen 0 done; the core drafts gen 1 at once
        g1 = self.r2 / "gens/gen-1"
        g1.mkdir(parents=True)
        (g1 / "dossier.md").write_text("d\n")
        self.d.tick()
        self.assertEqual(self.stops, ["jane-lineage-2"])
        self.assertFalse(g1.exists())
        self.assertEqual(len(list((self.r2 / "gens").glob("gen-1.void-pack-*"))), 1)
        dj = self.driver_json(2)
        self.assertEqual(dj["pack_restart"]["gen"], 0)
        self.assertIn("generation 1", (self.r2 / "change-ledger.jsonl").read_text())
        self.w.active.add("jane-lineage-2.service")      # restarted; never again
        self.d.tick()
        self.assertEqual(self.stops, ["jane-lineage-2"])

    def test_skipped_when_gen1_rounds_already_started(self):
        self.st.write_text(self.st_text)
        (self.r2 / "rounds/g1-abc").mkdir(parents=True)
        self.d.tick()
        self.assertEqual(self.stops, [])
        self.assertIn("skipped", self.driver_json(2)["pack_restart"]["restart"])

    def test_dry_run_moves_nothing(self):
        self.st.write_text(self.st_text)
        g1 = self.r2 / "gens/gen-1"
        g1.mkdir(parents=True)
        self.w.dry = True
        self.d.pack_restart(2, {}, "jane-lineage-2")
        self.assertTrue(g1.exists())


@WH.skip_if_withheld(*D104_WITHHELD)
class Checklist(TL.World_):
    """Generation 1's required candidates (the pack's own requiredDrafts) and the conformance host rows."""

    def setUp(self):
        super().setUp()
        self.on = mock.patch.dict(os.environ, {"JH_BOUNDARY_CHECKLIST": "1"})
        self.on.start()

    def tearDown(self):
        self.on.stop()   # before World_'s own environment patch (patch.dict restores a snapshot)
        super().tearDown()

    def test_descent_follows_the_records_of_d104(self):
        """Lineage 9's seed `4e311201` = the touch graft on lineage 8's seed `21ad94f6` = lineage 7's champion's night
        library, whose round started from hybrid-rs-2 (`f881c6c4`): it descends from hybrid-rs-2, not from hybrid-rs."""
        runs, libs = self.tmp / "druns", self.tmp / "dlibs"
        pkg = libs / "jl-seed-083a1035-hybrid-rs"
        night = libs / "rounds/lineage-7/g1-338a"
        touch = libs / "jl-touch-21ad94f6"
        for p in (pkg, night, touch):
            p.mkdir(parents=True)
        rd = runs / "lineage-7/rounds/g1-338a"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(pkg), "library_outs": [str(night)],
                                                   "start_library": {"library": str(pkg), "library_sha": "f881c6c47fa3d3c6"}}))
        (runs / "lineage-8/seed-library").mkdir(parents=True)
        (runs / "lineage-8/seed-library.json").write_text(json.dumps({"library": str(night), "library_sha": "21ad94f6"}))
        seed = {"library": str(touch), "library_sha": "4e311201",
                "touch": {"base": str(runs / "lineage-8/seed-library"), "base_sha": "21ad94f6"}}
        anc = L.library_ancestry(seed, runs)
        self.assertIn(str(pkg), [p for p, _ in anc])
        ex = json.loads(EXAM8)
        ch = ex["start_library"]["choices"]
        self.assertTrue(L.descends_from(anc, ch["hybrid-rs-2"]))
        self.assertFalse(L.descends_from(anc, ch["hybrid-rs"]))
        lines = L.required_lines([{"label": "hybrid-start-library-2", "start": "hybrid-rs-2", "changed": ["start-library.json"]}],
                                 ex, seed, runs)
        self.assertIn("start library hybrid-rs-2 `f881c6c4`", lines[1])
        self.assertIn("DESCENDS from it", lines[1])
        self.assertEqual(L.required_lines([], ex, seed, runs), ["generation 1 required candidates: none"])

    def test_the_pack_itself_answers(self):
        """The real pack: lineage 8's exam requires hybrid-rs-2 at generation 1 for a champion without it (D104's
        cause); lineage 9's exam (D104: required removed) requires nothing."""
        why = missing_real("node", "core", "libs", "labsrc")
        if why:
            self.skipTest(why)
        seed = {"harness_dir": None}
        for exam, want in (("lineage-8.json", ["hybrid-rs-2"]), ("lineage-9.json", [])):
            got, err = self.d.gen1_required(9, REPO, REPO / "pack/exams" / exam, seed)
            self.assertIsNotNone(got, err)
            self.assertEqual([x["start"] for x in got], want)

    def test_conformance_host_rows_of_lineage_9(self):
        why = missing_real("libs", "lab", "labsrc")
        if why:
            self.skipTest(why)
        # the compiled rows read lineage 9's own lab tree (stage/exam.py lab_dir: JH_LAB_ROOT/<lab_commit>), not just any
        # lab root: b069f37 went with the Dec 4 22:28Z /data cleanup (council/ops.log), which kept 4 newer trees
        lab9 = WH.exam(9).get("lab_commit") or ""
        lab_root = Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab"))
        if not (lab_root / lab9 / "learning/chaos/v2/suite_cells.json").is_file():
            self.skipTest(f"needs the lab tree {lab_root}/{lab9} (lineage 9's lab_commit; JH_LAB_ROOT may point at one)")
        rows, err = self.d.conformance_rows(9, REPO, REPO / "pack/exams/lineage-9.json")
        self.assertIsNotNone(rows, err)
        self.assertTrue(any(r["key"].startswith("compiled hooks") for r in rows))
        self.assertEqual([r["key"] for r in rows if not r["ok"]], [])
        # D106: the night's use-time checks with the real sets the exam names (the 06:23Z stop: frames_extra LeakError)
        use = {r["key"].split(" (")[0]: r for r in rows if r["where"] == "use-time"}
        self.assertEqual(sorted(use), ["night.frames_extra", "night.gpu_train trainset", "vla key",
                                       "vlm data multiscene_set"])
        self.assertIn("left out", use["night.frames_extra"]["have"])

    def test_a_night_stop_is_a_mismatch(self):
        """The use-time snippet turns the night's own LeakError into a failing row, an ImportError into 'not run'."""
        snip = L.USETIME_PY.replace("from night import framesextra as FX",
                                    "from data.multiscene import leak as ML0; raise ML0.LeakError('P4a/v2:x/reg: not a known scenario')")
        snip = snip.replace("from vla import key as VK", "import no_such_module_jh")
        r = subprocess.run(["python3", "-c", snip, str(REPO / "pack/exams/lineage-9.json")], cwd=REPO, capture_output=True,
                           text=True, timeout=300, env={**os.environ, "PYTHONPATH": str(REPO),
                                                        "JH_EXAM": str(REPO / "pack/exams/lineage-9.json")})
        rows = json.loads(r.stdout.split("JH-USETIME ", 1)[1])
        by = {x["key"].split(" (")[0]: x for x in rows}
        self.assertIs(by["night.frames_extra"]["ok"], False)
        self.assertIn("LeakError", by["night.frames_extra"]["have"])
        self.assertIsNone(by["vla key"]["ok"])

    def test_a_mismatch_blocks_the_start_and_a_dry_run_says_so(self):
        bad = [{"where": "host", "key": "compiled hooks within the exam's", "want": True, "have": False, "ok": False}]
        with mock.patch.object(self.d, "conformance_rows", return_value=(bad, "")):
            with self.assertRaises(L.Blocked) as cm:
                self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the start")
            self.assertIn("not started into it", str(cm.exception))
            said = []
            self.w.out = said.append
            self.w.dry = True
            self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the freeze")
            self.assertTrue(any(s.startswith("CONFORMANCE: ") for s in said))

    def test_a_check_that_cannot_run_blocks_and_a_dry_run_says_so(self):
        with mock.patch.object(self.d, "conformance_rows", return_value=(None, "rc 1: ImportError")):
            with self.assertRaises(L.Blocked) as cm:
                self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the start")
            self.assertIn("FAILED TO RUN", str(cm.exception))
        unrun = [{"where": "use-time", "key": "vla key", "want": "ok", "have": "ImportError", "ok": None}]
        with mock.patch.object(self.d, "conformance_rows", return_value=(unrun, "")):
            with self.assertRaises(L.Blocked):
                self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the start")
            said = []
            self.w.out = said.append
            self.w.dry = True
            self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the freeze")
            self.assertTrue(any(s.startswith("CHECKLIST FAILED TO RUN") for s in said))
        for var in ("JH_CONFORMANCE", "JH_BOUNDARY_CHECKLIST"):
            with mock.patch.dict(os.environ, {var: "0"}), \
                    mock.patch.object(self.d, "conformance_rows", side_effect=AssertionError("not called")):
                self.d.conformance_gate(9, REPO, REPO / "pack/exams/lineage-9.json", "before the start")

    def test_the_pack_answers_from_a_checkout_without_a_hegemon_sibling(self):
        """06:41Z: in /data/jane-hegemon/driver-checkout the pack's ../../hegemon/core import did not resolve."""
        why = missing_real("node", "core", "libs", "labsrc")
        if why:
            self.skipTest(why)
        lone = self.tmp / "nosibling" / "jh"   # a real pack/ (so node's realpath stays here), the rest linked
        lone.mkdir(parents=True)
        shutil.copytree(REPO / "pack", lone / "pack", ignore=shutil.ignore_patterns("test", "node_modules"))
        for p in REPO.iterdir():
            if p.name not in ("pack", ".git"):
                (lone / p.name).symlink_to(p)
        self.assertFalse((lone.parent.parent / "hegemon").exists())
        got, err = self.d.gen1_required(9, lone, REPO / "pack/exams/lineage-8.json", {"harness_dir": None})
        self.assertIsNotNone(got, err)
        self.assertEqual([x["start"] for x in got], ["hybrid-rs-2"])
