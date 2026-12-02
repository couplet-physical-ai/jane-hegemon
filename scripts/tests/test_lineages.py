"""scripts/lineages.py in a fake world: fake systemd units, fake lineage.sh / freeze.sh, real git (a local bare origin,
a live clone and the driver's scratch clone), temp run dirs. Covers STOP, crash (backoff, BLOCKED, hourly), a real
end without and with promotions (final, adoption: harness into jane/, the first shipped night library), the boundary
(exam + rule generation, a hand-written exam, D101: no budget), supersession and the log/rule helpers.

    timeout 300 python3 -m unittest discover -s scripts/tests
"""
from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import testguard  # noqa: E402 - the kill guard (no signal to pid <= 1 or our own group), as in every test package
testguard.install()
spec = importlib.util.spec_from_file_location("lineages", REPO / "scripts/lineages.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

TEMPLATE = (REPO / "pack/ADOPTION-RULE.lineage-2.md").read_text()
EXAM2 = json.loads((REPO / "pack/exams/lineage-2.json").read_text())
HARNESS = {"skills/realtime/SKILL.md": "realtime v1\n", "skills/crystallizer/SKILL.md": "crystallizer v1\n",
           "settings.json": "{\"escalation\": {}}\n", "skills/crystallizer/recipe.json": "{}\n"}
DIGEST3 = "abcdef0123456789"
GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
       "GIT_TERMINAL_PROMPT": "0"}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, **GIT}).stdout


def stop_json(reason: str, gen: int) -> str:
    return json.dumps({"stopped": reason, "gen": gen, "champion": "x", "promotions": [], "spend": {"usd": 1}},
                      indent=1) + "\n"


def lib(d: Path, rs: list[str]) -> Path:
    (d / "library").mkdir(parents=True, exist_ok=True)
    (d / "library/__init__.py").write_text("")
    for r in rs:
        (d / "library" / f"{r}.py").write_text(f"# {r}\n")
    return d


class FakeWorld(L.World):
    def __init__(self):
        super().__init__(dry=False, out=lambda m: None)
        self.t = 2_000_000_000.0          # far after any real mtime: logs are "settled"
        self.active: set[str] = set()
        self.show: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.digest = DIGEST3
        self.digest2 = "8f733e677d6e442c"
        self.templates = {"jh-archive-boundary@.path"}

    def now(self):
        return self.t

    def unit_active(self, unit):
        return (unit if unit.endswith(".service") else unit + ".service") in self.active

    def active_units(self, *patterns):
        return sorted(u for u in self.active if any(fnmatch.fnmatch(u, p) for p in patterns))

    def unit_show(self, unit):
        return self.show.get(unit, {})

    def unit_exists(self, unit):
        return unit in self.templates

    def sh(self, cmd, timeout, cwd=None, env=None, mutating=True):
        if cmd[:3] == ["systemctl", "--user", "reset-failed"] or cmd[:3] == ["systemctl", "--user", "enable"]:
            self.calls.append(("systemctl", *cmd[2:]))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return super().sh(cmd, timeout, cwd, {**(env or {}), **GIT}, mutating)

    def lineage_sh(self, args, timeout=60, env=None):
        self.calls.append(("lineage.sh", *args))
        self.lineage_env = dict(env or {})
        n = args[1]
        if args[0] == "start":
            self.active.add(f"jane-lineage-{n}.service")
            log = L.run_dir(int(n)) / "lineage.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "a") as f:
                f.write(f"started jane-lineage-{n} -> {L.run_dir(int(n))}\n")
        elif args[0] == "final":
            self.active.add(f"jane-lineage-{n}-final.service")
        return subprocess.CompletedProcess(args, 0, "", "")

    def old_bundle_purge(self, n, log):   # D108 rule 7: only for an exam with task_packages per_cell
        self.calls.append(("old-bundle-purge", n))
        return 0

    def sealed_purge(self, n, log):   # D108 rule 12 (lineages/lineage-10/sealed-purge.patch): every box clean
        self.calls.append(("sealed-purge", n))
        return int(getattr(self, "sealed_purge_rc", 0))

    def freeze(self, n, env, log):
        self.calls.append(("freeze", n, env.get("JH_FREEZE_MAX_USD")))
        rn = L.run_dir(n)
        rn.mkdir(parents=True, exist_ok=True)
        (rn / "ADOPTION-RULE.md").write_text(f"# Lineage {n}\nExam digest `{DIGEST3}` ... or 8 generations.\n")
        with open(log, "a") as f:
            f.write(f"lineage {n} frozen: exam {DIGEST3}, vault x/y (42 tokens x 4), rule 0123\n")
        return 0

    def core_digest(self, n):
        return self.digest if n != 2 else self.digest2

    def archive_sync(self, m):
        self.calls.append(("archive", m))
        return "archive sync started (fake)"


class World_(unittest.TestCase):
    """A run root with lineage 2 frozen and started, an origin with its exam and rule template."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jh-lineages-"))
        t = self.tmp
        self.origin = t / "origin.git"
        git(t, "init", "-q", "--bare", "-b", "main", str(self.origin))
        seedrepo = t / "seedrepo"
        git(t, "clone", "-q", str(self.origin), str(seedrepo))
        (seedrepo / "pack/exams").mkdir(parents=True)
        (seedrepo / "pack/exams/lineage-2.json").write_text(json.dumps(EXAM2, indent=1) + "\n")
        (seedrepo / "pack/ADOPTION-RULE.lineage-2.md").write_text(TEMPLATE)
        for f, c in HARNESS.items():
            (seedrepo / "jane" / f).parent.mkdir(parents=True, exist_ok=True)
            (seedrepo / "jane" / f).write_text(c)
        (seedrepo / "lineages/lineage-2").mkdir(parents=True)
        (seedrepo / "lineages/lineage-2/STATUS.md").write_text("# Lineage 2 — status\n\nstarted.\n")
        git(seedrepo, "checkout", "-q", "-b", "main")
        git(seedrepo, "add", "-A")
        git(seedrepo, "commit", "-q", "-m", "init")
        git(seedrepo, "push", "-q", "origin", "main")
        self.live = t / "live"
        git(t, "clone", "-q", str(self.origin), str(self.live))
        self.runs, self.libs = t / "runs", t / "libs"
        self.base = lib(self.libs / "base-r1", ["r1"])
        self.patch = mock.patch.multiple(L, RUNS=self.runs, DRIVER_DIR=t / "driver", LIVE=self.live,
                                         SCRATCH=t / "scratch", REMOTE=str(self.origin), LIBS=self.libs,
                                         ARCHIVE_DIR=t / "archive", REF_RESULTS=t / "refresults")
        self.patch.start()
        # the boundary checklist (D104/D106) runs the real pack / stage code, which this fake live checkout lacks:
        # off here (tested in test_d104_boundary.py), as an operator would turn it off
        self.env = mock.patch.dict(os.environ, {**GIT, "JH_BOUNDARY_CHECKLIST": "0"})
        self.env.start()
        self.w = FakeWorld()
        self.d = L.Driver(self.w)
        self.r2 = self.make_lineage(2, gen=2)

    def tearDown(self):
        self.patch.stop()
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_lineage(self, n: int, gen: int, promotions=None, log: str = "") -> Path:
        r = self.runs / f"lineage-{n}"
        r.mkdir(parents=True, exist_ok=True)
        (r / "ADOPTION-RULE.md").write_text(TEMPLATE.replace("{{EXAM_DIGEST}}", "8f733e677d6e442c"))
        seed_dir = r / "seed"
        champ = {"id": "g0-jane-harness-seed", "label": "seed", "dir": str(seed_dir), "files": HARNESS, "sinceGen": 0}
        st = {"gen": gen, "examDigest": "8f733e677d6e442c", "promotions": promotions or [], "streak": 0,
              "seed": {**champ, "devRuns": [], "guardRuns": []}, "champion": champ}
        (r / "state.json").write_text(json.dumps(st))
        rd = r / "rounds/g0-jane-harness-seed"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.base), "library_outs": [str(self.base)]}))
        (r / "lineage.log").write_text(log or "2026-11-17T15:52:50Z gen 0 seed: dev objective 0.857\n")
        (r / "spend.jsonl").write_text(json.dumps({"usd": 100.0, "phase": "evaluate"}) + "\n")
        return r

    def driver_json(self, n: int) -> dict:
        return json.loads((self.runs / f"lineage-{n}/driver.json").read_text())

    def last_md(self) -> str:
        return (self.tmp / "driver/LAST.md").read_text()

    def origin_file(self, path: str) -> str | None:
        r = subprocess.run(["git", "--git-dir", str(self.origin), "show", f"main:{path}"], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None

    def starts(self) -> list[tuple]:
        return [c for c in self.w.calls if c[:2] == ("lineage.sh", "start")]


class StopAndRunning(World_):
    def test_running_unit_is_waited_on_and_its_args_recorded(self):
        self.w.active.add("jane-lineage-2.service")
        self.w.show["jane-lineage-2"] = {
            "InvocationID": "abc", "WorkingDirectory": str(self.live),
            "ExecStart": "{ path=/usr/local/bin/node ; argv[]=/usr/local/bin/node cli.ts run --pack p --generations 7 "
                         "--candidates 3 --drafter bedrock --max-usd 5000 --bar 0.95 ; ignore_errors=no }"}
        self.d.tick()
        self.assertIn("lineage 2: running", self.last_md())
        dj = self.driver_json(2)
        self.assertEqual(dj["args"]["max_usd"], 5000.0)
        self.assertEqual(dj["checkout"], str(self.live))
        self.assertEqual(self.w.calls, [])

    def test_stop_file_means_do_nothing(self):
        (self.r2 / "STOP").write_text("boundary restart\n")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("STOP file: boundary restart", 1))
        for _ in range(3):
            self.d.tick()
            self.w.t += 3600
        self.assertTrue((self.r2 / "STOP").exists())
        self.assertEqual(self.w.calls, [])
        self.assertIn("stopped by STOP", self.last_md())
        self.assertFalse((self.r2 / "ended.json").exists())

    def test_helper_unit_owns_the_restart(self):
        self.w.active.add("jane-lineage-2-boundary.service")
        self.d.tick()
        self.assertIn("helper unit active", self.last_md())
        self.assertEqual(self.w.calls, [])

    def test_stop_lifted_waits_for_its_owner_then_resumes(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("STOP file: boundary restart", 2))
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertIn("grace", self.last_md())
        self.w.t += L.STOP_LIFTED_GRACE_S + 1
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)
        self.assertIn("--generations", self.starts()[0])
        self.assertEqual(self.starts()[0][self.starts()[0].index("--generations") + 1], "6")

    def test_lifted_stop_after_a_crash_waits_for_its_owner_then_uses_the_recorded_budget(self):
        (self.r2 / "STOP").write_text("D28 rollout\n")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write("hegemon: stage.round round exited null\n")
        with open(self.r2 / "change-ledger.jsonl", "a") as f:
            f.write(json.dumps({"kind": "change-applied", "subject": "max-usd", "side": "teacher",
                                "summary": "Felipe raised budget: lineage-2 spend cap --max-usd 3000 -> 5000"}) + "\n")
        self.d.tick()
        self.assertIn("stopped by STOP", self.last_md())
        (self.r2 / "STOP").unlink()                      # its owner lifts it to restart by hand
        self.d.tick()
        self.w.t += 600
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertIn("grace", self.last_md())
        self.w.t += 301
        self.d.tick()
        s = self.starts()
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0][s[0].index("--max-usd") + 1], "5000")
        self.assertNotIn("stop_seen", self.driver_json(2))

    def test_superseded_lineage_is_ignored(self):
        r1 = self.make_lineage(1, gen=2)
        (r1 / "STOP").write_text("STOPPED for good: superseded\n")
        self.assertEqual(L.active_lineage(), ("active", 2))


class ComponentsLedger(World_):
    """D62: lineages/components.json + COMPONENTS.md are rebuilt (node pack/components.ts from the live checkout) when
    a candidate, verdict or screen lands, once per change; never without the script; never fatal."""
    FAKE = ('import { writeFileSync } from "node:fs";\n'
            'const a = process.argv; const get = (k: string) => a[a.indexOf(k) + 1];\n'
            'writeFileSync(get("--json"), JSON.stringify({ decision: "D62", at: get("--at"), runs: get("--runs") }) + "\\n");\n'
            'writeFileSync(get("--md"), "# Component ledger (D62)\\n");\n')

    def setUp(self):
        super().setUp()
        self.w.active.add("jane-lineage-2.service")
        c = self.r2 / "gens/gen-1/cands/g1-x"
        c.mkdir(parents=True)
        (c / "candidate.json").write_text(json.dumps({"id": "g1-x", "label": "x"}))

    def commits(self) -> int:
        return int(subprocess.run(["git", "--git-dir", str(self.origin), "rev-list", "--count", "main"],
                                  capture_output=True, text=True).stdout.strip() or 0)

    def test_without_the_script_nothing_is_pushed(self):
        before = self.commits()
        self.d.tick()
        self.assertIsNone(self.origin_file("lineages/components.json"))
        self.assertEqual(self.commits(), before)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_rebuilt_once_per_change(self):
        (self.live / "pack").mkdir(exist_ok=True)
        (self.live / "pack/components.ts").write_text(self.FAKE)
        self.d.tick()
        led = json.loads(self.origin_file("lineages/components.json") or "{}")
        self.assertEqual(led.get("decision"), "D62")
        self.assertEqual(led.get("runs"), str(self.runs))
        self.assertEqual(self.origin_file("lineages/COMPONENTS.md"), "# Component ledger (D62)\n")
        self.assertEqual(self.driver_json(2)["components_key"], L.components_key(self.runs))
        n = self.commits()
        self.d.tick()                       # nothing new under runs/: no commit
        self.assertEqual(self.commits(), n)
        (self.r2 / "gens/gen-1/record.json").write_text(json.dumps({"gen": 1, "candidates": []}))
        self.w.t += 60
        self.d.tick()                       # a verdict landed: rebuilt
        self.assertEqual(self.commits(), n + 1)
        self.assertEqual(json.loads(self.origin_file("lineages/components.json"))["at"], L.iso(self.w.t))

    def test_a_failing_build_is_not_fatal(self):
        (self.live / "pack").mkdir(exist_ok=True)
        (self.live / "pack/components.ts").write_text("throw new Error('boom');\n")
        self.d.tick()
        self.assertIn("lineage 2: running", self.last_md())
        self.assertNotIn("components_key", self.driver_json(2))


class Crashes(World_):
    def crash(self, msg="hegemon: stage.round round exited null"):
        self.w.active.discard("jane-lineage-2.service")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(msg + "\n")

    def test_crash_restarts_with_the_remaining_generations_and_backs_off(self):
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95}}))
        self.crash()
        self.d.tick()
        s = self.starts()
        self.assertEqual(len(s), 1)
        self.assertEqual(list(s[0][2:]), ["2", "--generations", "6", "--candidates", "3", "--max-usd", "5000",
                                          "--bar", "0.95"])
        self.assertIn(("systemctl", "reset-failed", "jane-lineage-2"), self.w.calls)
        # the second crash backs off 60 s
        self.crash()
        self.w.t += 30
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)
        self.assertIn("backoff", self.last_md())
        self.w.t += 31
        self.d.tick()
        self.assertEqual(len(self.starts()), 2)
        ev = [json.loads(x) for x in (self.r2 / "events.jsonl").read_text().splitlines()]
        self.assertTrue(all(e["event"] == "note" and e["lineage"] == "lineage-2" for e in ev))

    def test_crash_restart_keeps_the_box_bundle_pin(self):
        """A restart reuses the running unit's JH_SRC_REF (its box bundle), never the live checkout's moved HEAD."""
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95}}))
        self.w.active.add("jane-lineage-2.service")
        self.w.show["jane-lineage-2"] = {
            "InvocationID": "inv-pin", "ExecStart": "{ path=/usr/bin/node ; argv[]=node core/cli.ts run --pack p --generations 8 }",
            "WorkingDirectory": str(L.LIVE), "Environment": "JH_EXAM=/x/lineage-2.json JH_SRC_REF=edc81cd6f2c93c06 PATH=/usr/bin"}
        self.d.tick()                                                   # running: captured
        self.assertEqual(self.driver_json(2)["src_ref"], "edc81cd6f2c93c06")
        self.crash()
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)
        self.assertEqual(self.w.lineage_env, {"JH_SRC_REF": "edc81cd6f2c93c06"})

    def test_five_crashes_in_two_hours_block_then_retry_hourly(self):
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95}}))
        for _ in range(5):
            self.crash()
            self.d.tick()
            self.w.t += 600
        self.assertEqual(len(self.starts()), 5)
        self.crash()
        self.d.tick()
        self.assertTrue((self.r2 / "BLOCKED").exists())
        self.assertIn("hegemon: stage.round", (self.r2 / "BLOCKED").read_text())
        self.assertTrue(self.last_md().startswith("BLOCKED: "))
        self.assertEqual(len(self.starts()), 5)
        self.w.t += 1200
        self.d.tick()
        self.assertEqual(len(self.starts()), 5)
        self.w.t += 3600
        self.d.tick()
        self.assertEqual(len(self.starts()), 6)

    def test_exam_drift_or_another_checkout_blocks_the_restart(self):
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95}}))
        self.w.digest2 = "5095234215021ed5"            # e.g. the same commit in another directory
        self.crash()
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertTrue(self.last_md().startswith("BLOCKED: "))
        self.assertIn("not restarting", self.last_md())
        self.w.digest2 = "8f733e677d6e442c"
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95},
                                                         "checkout": "/data/jane-hegemon/wt/elsewhere"}))
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertIn("not the live checkout", self.last_md())

    def test_stop_line_before_the_restart_marker_is_stale(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("plateau: 3 generations without a promotion", 2))
            f.write("2026-11-17T20:00:00Z boundary-restart: restarted at the boundary\n")
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 5000.0, "bar": 0.95}}))
        self.d.tick()
        self.assertFalse((self.r2 / "ended.json").exists())
        self.assertEqual(len(self.starts()), 1)


class RealEnd(World_):
    def end_with(self, reason: str):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json(reason, 4))

    def test_d108_rule12_a_box_with_a_sealed_task_left_blocks_the_start(self):
        """lineages/lineage-10/sealed-purge.patch: after the freeze, purge-packages --sealed-of + --verify over every
        running box; rc != 0 blocks the start (retried hourly), rc 0 lets it start."""
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.w.sealed_purge_rc = 1
        self.d.tick()
        self.assertIn(("sealed-purge", 3), self.w.calls)
        self.assertEqual(self.starts(), [])
        self.assertIn("D108 rule 12", self.last_md())
        self.w.sealed_purge_rc = 0
        self.w.t += 3700
        self.d.tick()
        self.assertEqual(list(self.starts()[-1][1:3]), ["start", "3"])
        self.assertNotIn(("old-bundle-purge", 3), self.w.calls)   # lineage 3's exam has no task_packages key

    def test_d108_rule12_the_purge_names_sealed_all_for_remove_and_verify(self):
        """Hegemon 20:58Z (a): the freeze hook's purge covers every sealed task (purge-packages --sealed-all <the frozen
        exam>, stage.cellpkg.sealed_all), never only the new exam's (--sealed-of): the remove run, then --verify; a dry
        tick only says it."""
        cmds = []

        class Rec(L.World):
            def now(self):
                return 2_000_000_000.0

            def sh(self, cmd, timeout, cwd=None, env=None, mutating=True):
                cmds.append((cmd, mutating))
                return subprocess.CompletedProcess(cmd, 0, "", "")

        log = self.tmp / "freeze.log"
        self.assertEqual(L.World.sealed_purge(Rec(dry=False, out=lambda m: None), 10, log), 0)
        exam = str(L.LIVE / "pack/exams/lineage-10.json")
        base = ["python3", "-m", "stage", "purge-packages", "--all", "--sealed-all", exam]
        self.assertEqual(cmds, [(base, True), (base + ["--verify"], False)])
        self.assertFalse(any("--sealed-of" in c for c, _ in cmds))
        said = []
        self.assertEqual(L.World.sealed_purge(Rec(dry=True, out=said.append), 10, log), 0)
        self.assertEqual(len(cmds), 2)   # nothing run on a dry tick
        self.assertIn(f"purge-packages --all --sealed-all {exam} (then --verify)", said[0])

    def test_d108_rule7_per_cell_exam_purges_old_bundles_once_before_the_start(self):
        """An exam with task_packages per_cell: the jh-l1 old-bundle purge (no --keep-want) runs once after the freeze,
        before the start; its rc never blocks."""
        repo = self.tmp / "hegemon-wt"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps({**EXAM2, "task_packages": "per_cell"}, indent=1) + "\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "hand-written lineage-3 exam, per-cell packages")
        git(repo, "push", "-q", "origin", "HEAD:main")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual(self.w.calls.count(("old-bundle-purge", 3)), 1)
        self.assertEqual(list(self.starts()[-1][1:3]), ["start", "3"])

    def test_plateau_without_promotion_ends_and_starts_the_next_lineage(self):
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        ended = json.loads((self.r2 / "ended.json").read_text())
        self.assertFalse(ended["adopted"])
        self.assertEqual(ended["reason"], "plateau: 3 generations without a promotion")
        self.assertEqual(ended["spend_usd"], 100.0)
        led = (self.r2 / "change-ledger.jsonl").read_text()
        self.assertIn('"lineage-not-adopted"', led)
        evs = [json.loads(x)["event"] for x in (self.r2 / "events.jsonl").read_text().splitlines()]
        self.assertEqual(evs, ["lineage-not-adopted", "stop", "note"])
        self.assertEqual([c for c in self.w.calls if c[0] == "lineage.sh"], [])   # no final without a promotion
        # the boundary
        self.d.tick()
        self.assertIn("## Ended", self.origin_file("lineages/lineage-2/STATUS.md"))
        exam3 = json.loads(self.origin_file("pack/exams/lineage-3.json"))
        self.assertEqual(exam3["heldout_tokens_file"], "")
        self.assertEqual({k: v for k, v in exam3.items() if k not in ("_doc", "heldout_tokens_file")},
                         {k: v for k, v in EXAM2.items() if k not in ("_doc", "heldout_tokens_file")})
        rule3 = self.origin_file("pack/ADOPTION-RULE.lineage-3.md")
        self.assertIn("# Lineage 3 adoption rule", rule3)
        self.assertIn("instrument unchanged", rule3)
        self.assertNotIn("--max-usd", rule3)                       # D101: no budget in a generated rule
        self.assertNotIn("**Budget:**", rule3)
        self.assertIn("No budget (D101)", rule3)
        self.assertIn("{{EXAM_DIGEST}}", rule3)
        r3 = self.runs / "lineage-3"
        self.assertEqual(L.files_sha(r3 / "seed-library"), L.files_sha(self.base))
        self.assertEqual(self.w.calls[[c[0] for c in self.w.calls].index("freeze")], ("freeze", 3, L.NO_MAX_USD))
        s = self.starts()
        self.assertEqual(list(s[-1][1:]), ["start", "3", "--generations", "8", "--candidates", "3", "--bar", "0.95"])
        self.assertIn(("archive", 2), self.w.calls)
        self.assertIn(("systemctl", "enable", "--now", "jh-archive-boundary@lineage-3.path"), self.w.calls)
        dj3 = self.driver_json(3)
        self.assertEqual(dj3["checkout"], str(self.live))
        self.assertEqual(dj3["examDigest"], DIGEST3)
        st3 = self.origin_file("lineages/lineage-3/STATUS.md")
        self.assertIn(str(self.live), st3)
        self.assertIn(DIGEST3, st3)
        self.assertEqual(L.active_lineage(), ("active", 3))
        # lineage 3 is running now: the next tick waits
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)

    def test_promotion_runs_the_final_then_adopts_the_champion_and_its_first_shipped_night(self):
        champ_files = {**HARNESS, "settings.json": "{\"escalation\": {\"escalate_below\": 0.4}}\n"}
        st = json.loads((self.r2 / "state.json").read_text())
        st["promotions"] = [{"gen": 3, "id": "g3-aaa", "label": "better"}]
        st["champion"] = {"id": "g3-aaa", "label": "better", "dir": "x", "files": champ_files, "sinceGen": 3}
        (self.r2 / "state.json").write_text(json.dumps(st))
        n0 = lib(self.libs / "rounds/lineage-2/g3-aaa", ["r1"])          # night 0 kept r1
        n1 = lib(self.libs / "rounds/lineage-2/g3-aaa.n1", ["r1", "r2"])  # night 1 shipped r2
        rd = self.r2 / "rounds/g3-aaa"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(self.base), "library_outs": [str(n0), str(n1)]}))
        self.end_with("plateau: 3 generations without a promotion")
        dj = json.loads((self.r2 / "driver.json").read_text()) if (self.r2 / "driver.json").exists() else {}
        (self.r2 / "driver.json").write_text(json.dumps({**dj, "src_ref": "edc81cd6f2c93c06"}))
        self.d.tick()
        self.assertEqual([c for c in self.w.calls if c[0] == "lineage.sh"], [("lineage.sh", "final", "2")])
        self.assertEqual(self.w.lineage_env, {"JH_SRC_REF": "edc81cd6f2c93c06"})   # the lineage's pin, not the HEAD
        self.assertFalse((self.r2 / "ended.json").exists())
        self.d.tick()                                   # final running: wait
        self.assertIn("final running", self.last_md())
        self.w.active.discard("jane-lineage-2-final.service")
        (self.r2 / "final.json").write_text(json.dumps({"adopt": True, "criteria": {"dev_gain": {"pass": True, "detail": "+"}}}))
        self.d.tick()
        ended = json.loads((self.r2 / "ended.json").read_text())
        self.assertTrue(ended["adopted"])
        self.assertNotIn('"lineage-not-adopted"', (self.r2 / "change-ledger.jsonl").read_text()
                         if (self.r2 / "change-ledger.jsonl").exists() else "")
        self.d.tick()                                   # boundary
        self.assertEqual(self.origin_file("jane/settings.json"), champ_files["settings.json"])
        seed = json.loads((self.runs / "lineage-3/seed-library.json").read_text())
        self.assertEqual(seed["night"], 1)
        self.assertEqual(seed["library_sha"], L.files_sha(n1))
        self.assertEqual(L.files_sha(self.runs / "lineage-3/seed-library"), L.files_sha(n1))
        self.assertIn("g3-aaa", self.origin_file("pack/ADOPTION-RULE.lineage-3.md"))
        self.assertIn("night 1", self.origin_file("pack/ADOPTION-RULE.lineage-3.md"))
        self.assertEqual(len(self.starts()), 1)

    def test_d78_a_hybrid_champion_is_adopted_its_start_library_consumed(self):
        """D78: a champion carrying start-library.json is adoptable; the file never reaches jane/, and the seed library
        is its round's library (library_in = the chosen package when no night shipped)."""
        champ_files = {**HARNESS, "start-library.json": "{\"start\": \"hybrid-rs\"}\n"}
        st = json.loads((self.r2 / "state.json").read_text())
        st["promotions"] = [{"gen": 1, "id": "g1-hyb", "label": "hybrid-start-library"}]
        st["champion"] = {"id": "g1-hyb", "label": "hybrid-start-library", "dir": "x", "files": champ_files, "sinceGen": 1}
        (self.r2 / "state.json").write_text(json.dumps(st))
        pkg = lib(self.libs / "jl-seed-f21cf688-hybrid-rs", ["r1"])
        (pkg / "library" / "r1.py").write_text("# the hybrid loader\n")
        n0 = self.libs / "rounds/lineage-2/g1-hyb"
        shutil.copytree(pkg, n0)                                       # no night shipped: library_outs = library_in
        rd = self.r2 / "rounds/g1-hyb"
        rd.mkdir(parents=True)
        (rd / "round.json").write_text(json.dumps({"library_in": str(pkg), "library_outs": [str(n0)]}))
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.w.active.discard("jane-lineage-2-final.service")
        (self.r2 / "final.json").write_text(json.dumps({"adopt": True, "criteria": {"dev_gain": {"pass": True, "detail": "+"}}}))
        self.d.tick()
        self.d.tick()                                                  # boundary
        self.assertFalse((self.r2 / "BLOCKED").exists(), (self.r2 / "BLOCKED").read_text() if (self.r2 / "BLOCKED").exists() else "")
        self.assertIsNone(self.origin_file("jane/start-library.json"))
        seed = json.loads((self.runs / "lineage-3/seed-library.json").read_text())
        self.assertEqual(seed["library_sha"], L.files_sha(pkg))
        self.assertEqual(len(self.starts()), 1)

    def test_final_crash_is_resumed(self):
        st = json.loads((self.r2 / "state.json").read_text())
        st["promotions"] = [{"gen": 3, "id": "g3-aaa", "label": "better"}]
        (self.r2 / "state.json").write_text(json.dumps(st))
        self.end_with("bar 0.95 met on dev")
        self.d.tick()
        self.w.active.discard("jane-lineage-2-final.service")   # exited without final.json
        self.w.t += 5
        self.d.tick()                                            # backoff (60 s after the first failure)
        self.assertEqual(len([c for c in self.w.calls if c[:2] == ("lineage.sh", "final")]), 1)
        self.w.t += 60
        self.d.tick()
        finals = [c for c in self.w.calls if c[:2] == ("lineage.sh", "final")]
        self.assertEqual(len(finals), 2)

    def test_hand_written_exam_wins_and_the_rule_lists_the_diff(self):
        repo = self.tmp / "hegemon-wt"
        git(self.tmp, "clone", "-q", str(self.origin), str(repo))
        exam3 = {**EXAM2, "_doc": "lineage 3: blow-ups are apparatus", "blowup": "invalid", "reps": 5,
                 "heldout_tokens_file": ""}
        (repo / "pack/exams/lineage-3.json").write_text(json.dumps(exam3, indent=1) + "\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "hand-written lineage-3 exam")
        git(repo, "push", "-q", "origin", "HEAD:main")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual(json.loads(self.origin_file("pack/exams/lineage-3.json")), exam3)
        rule3 = self.origin_file("pack/ADOPTION-RULE.lineage-3.md")
        self.assertIn("`blowup` added: `\"invalid\"`", rule3)
        self.assertIn("`reps`: `4` → `5`", rule3)
        self.assertIn("blow-ups are apparatus", rule3)

    def test_the_cores_own_budget_stop_resumes_without_max_usd(self):
        """D101: the core's --max-usd stop is no end: the lineage resumes, without --max-usd, and nothing blocks."""
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 4512.0, "bar": 0.95}}))
        self.end_with("budget: $4600 >= $4512")
        self.d.tick()
        self.assertFalse((self.r2 / "ended.json").exists())
        self.assertFalse((self.runs / "BLOCKED-budget").exists())
        s = self.starts()
        self.assertEqual(len(s), 1)
        self.assertNotIn("--max-usd", s[0])
        self.assertIsNone(self.driver_json(2)["args"]["max_usd"])
        self.assertFalse(self.last_md().startswith("BLOCKED"))

    def test_hold_file_holds_the_boundary_until_removed(self):
        hold = self.tmp / "driver" / "HOLD-boundary"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text("lineage 3 exam: night defer gate landing\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.assertEqual(self.starts(), [])
        self.assertIn("held by HOLD-boundary (expires in 120 min): lineage 3 exam: night defer gate landing", self.last_md())
        self.assertFalse(self.last_md().startswith("BLOCKED"))
        self.assertIn("expires in", self.last_md())
        hold.unlink()
        for _ in range(4):
            self.d.tick()
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])

    def test_hold_expires_two_hours_after_the_lineage_ended(self):
        """Never stop: an unremoved hold lapses HOLD_MAX_S after lineage m ended and the boundary runs without it."""
        hold = self.tmp / "driver" / "HOLD-boundary"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text("lineage 3 exam: night defer gate landing\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.w.t += L.HOLD_MAX_S - 60
        self.d.tick()
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.w.t += 120
        for _ in range(4):
            self.d.tick()
        self.assertFalse(hold.exists())
        self.assertTrue(list((self.tmp / "driver").glob("HOLD-boundary.expired-*")))
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        rows = [r for r in led if r.get("subject") == "boundary-hold"]
        self.assertEqual(len(rows), 2)
        self.assertIn("held: lineage 3 exam: night defer gate landing", rows[0]["summary"])
        self.assertIn("hold expired, starting lineage 3 without what it waited for (lineage 3 exam: night defer gate "
                      "landing)", rows[1]["summary"])
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        self.assertTrue(self.starts())

    def test_hold_with_max_h_lasts_that_long_and_is_noted_once(self):
        hold = self.tmp / "driver" / "HOLD-boundary"
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text("lineage 3 first-time tasks: authoring and validation\nmax_h: 10\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.w.t += 9.5 * 3600
        self.d.tick()
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])
        self.assertIn("(expires in 30 min): lineage 3 first-time tasks: authoring and validation", self.last_md())
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        held = [r for r in led if r.get("subject") == "boundary-hold"]
        self.assertEqual(len(held), 1)
        self.assertIn("boundary 2 -> 3 held: lineage 3 first-time tasks: authoring and validation; the hold expires",
                      held[0]["summary"])
        self.assertIn("(10 h after lineage 2 ended)", held[0]["summary"])
        self.w.t += 3600
        for _ in range(4):
            self.d.tick()
        self.assertEqual([c[1] for c in self.w.calls if c[0] == "freeze"], [3])
        led = [json.loads(x) for x in (self.r2 / "change-ledger.jsonl").read_text().splitlines()]
        self.assertEqual(len([r for r in led if r.get("subject") == "boundary-hold"]), 2)

    def test_hold_lifetime_is_capped(self):
        p = self.tmp / "h"
        p.write_text("x\nmax_h: 99\n")
        self.assertEqual(L.read_hold(p), ("x", L.HOLD_CEIL_S))
        p.write_text("why\n")
        self.assertEqual(L.read_hold(p), ("why", L.HOLD_MAX_S))

    def test_dirty_live_checkout_blocks_the_boundary(self):
        (self.live / "jane/settings.json").write_text("local edit\n")
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertTrue(self.last_md().startswith("BLOCKED: "))
        self.assertIn("dirty", self.last_md())
        self.assertEqual([c for c in self.w.calls if c[0] == "freeze"], [])

    def test_seed_overlap_refused_freeze_blocks_and_does_not_start(self):
        """D40: freeze.sh exits 3 when stage/seedcheck.py (or the Vault's overlap check) finds a used seed: the driver
        writes BLOCKED with the freeze log's tail, starts nothing and retries only after the hourly gate."""
        def refused(n, env, log):
            self.w.calls.append(("freeze", n, env.get("JH_FREEZE_MAX_USD")))
            with open(log, "a") as f:
                f.write("  runs/dress-l3  used 27  overlap 1  <-- OVERLAP\nseed check: FAIL (1 source(s) overlap lineage 3's "
                        "dev/guard seeds)\nrefusing: seed overlap or seed-check failure (stage/seedcheck.py); lineage 3 "
                        "is not frozen\n")
            return 3
        self.w.freeze = refused
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual(self.starts(), [])
        md = self.last_md()
        self.assertTrue(md.startswith("BLOCKED: "), md)
        self.assertIn("scripts/freeze.sh 3 failed (rc 3)", md)
        self.assertIn("seed overlap", md)
        b = self.driver_json(2)["boundary"]
        self.assertEqual(b["freeze_rc"], 3)
        self.assertNotIn("frozen", b)
        n_freeze = len([c for c in self.w.calls if c[0] == "freeze"])
        self.d.tick()                                   # within the hour: no new freeze attempt
        self.assertEqual(len([c for c in self.w.calls if c[0] == "freeze"]), n_freeze)

    def test_digest_mismatch_does_not_start(self):
        self.w.digest = "0000000000000000"
        self.end_with("plateau: 3 generations without a promotion")
        self.d.tick()
        self.d.tick()
        self.assertEqual(self.starts(), [])
        self.assertIn("digest mismatch", self.last_md())


class RetiredBudget(World_):
    """D101 (no budget): an old spend-tracker RUN/STOP `budget: ...` or runs/BLOCKED-budget ends and blocks nothing;
    LAST.md carries no spend or runway line; a boundary starts the next lineage with no spend file at all."""
    TXT = ("budget: honest total $4612.30 of $5000 crossed $4600 (scripts/spend.py 2033-05-18T03:33:20Z); "
           "the generation in flight finishes, then the lineage ends")

    def test_an_old_budget_stop_on_a_running_lineage_is_set_aside(self):
        self.w.active.add("jane-lineage-2.service")
        (self.r2 / "STOP").write_text(self.TXT + "\n")
        self.d.tick()
        self.assertFalse((self.r2 / "STOP").exists())
        kept = list(self.r2.glob("STOP.retired-budget-*"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text().strip(), self.TXT)
        self.assertIn('"subject": "budget"', (self.r2 / "change-ledger.jsonl").read_text())
        self.assertNotIn("STOP armed", self.last_md())
        self.assertFalse((self.r2 / "ended.json").exists())

    def test_an_old_budget_stop_after_the_core_stopped_resumes_it(self):
        (self.r2 / "driver.json").write_text(json.dumps({"args": {"candidates": 3, "max_usd": 4512.0, "bar": 0.95}}))
        (self.r2 / "STOP").write_text(self.TXT + "\n")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("STOP file: " + self.TXT, 4))
        self.d.tick()                                       # set aside: no end, no block
        self.assertFalse((self.r2 / "STOP").exists())
        self.assertFalse((self.r2 / "ended.json").exists())
        self.d.tick()                                       # resumed at once (no owner to wait for), its recorded args
        s = self.starts()
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0][s[0].index("--max-usd") + 1], "4512")
        self.assertFalse((self.r2 / "ended.json").exists())
        self.assertFalse((self.runs / "BLOCKED-budget").exists())
        self.assertFalse(self.last_md().startswith("BLOCKED"))

    def test_an_old_blocked_budget_file_blocks_nothing(self):
        (self.runs / "BLOCKED-budget").write_text("2026-11-20T00:00:00Z lineage 7 ended on the honest budget stop\n")
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)              # lineage 3 started
        self.assertFalse(self.last_md().startswith("BLOCKED"))

    def test_an_old_ended_json_with_budget_stop_still_starts_the_next(self):
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        ended = json.loads((self.r2 / "ended.json").read_text())
        (self.r2 / "ended.json").write_text(json.dumps({**ended, "budget_stop": True}))
        self.d.tick()
        self.assertEqual(len(self.starts()), 1)

    def test_boundary_starts_the_next_lineage_with_no_spend_file(self):
        self.assertFalse((self.tmp / "spend").exists())
        with open(self.r2 / "lineage.log", "a") as f:
            f.write(stop_json("plateau: 3 generations without a promotion", 4))
        self.d.tick()
        self.d.tick()
        s = self.starts()
        self.assertEqual(len(s), 1)
        self.assertNotIn("--max-usd", s[0])
        self.assertNotIn("max_usd", (self.driver_json(3).get("planned") or {}))
        self.assertIsNone(self.driver_json(3)["args"]["max_usd"])
        st3 = self.origin_file("lineages/lineage-3/STATUS.md") or ""
        self.assertNotIn("Budget", st3)
        self.assertNotIn("Spend", self.origin_file("lineages/lineage-2/STATUS.md"))

    def test_last_md_has_no_spend_or_runway_line(self):
        (self.tmp / "spend").mkdir()
        (self.tmp / "spend/total.json").write_text(json.dumps(
            {"as_of": L.iso(self.w.t - 300), "total": 4123.45, "budget": 5000.0, "remaining": 876.55, "stop_at": 4600.0,
             "runway": {"line": "7.5 days at $44/h"}}))
        (self.tmp / "spend/ALERT-8000").write_text("x\n")
        self.w.active.add("jane-lineage-2.service")
        self.d.tick()
        md = self.last_md()
        for word in ("spend", "runway", "ALERT", "budget", "$"):
            self.assertNotIn(word, md)

    def test_last_md_shows_the_archive(self):
        self.w.active.add("jane-lineage-2.service")
        a = self.tmp / "archive"
        self.d.tick()
        self.assertIn("- archive: no sync recorded yet", self.last_md())
        a.mkdir()
        (a / "INDEX.json").write_text(json.dumps({"updated": "2026-11-17T21:04:16Z"}))
        self.d.tick()
        self.assertIn("- archive: ok, last sync 2026-11-17T21:04:16Z (INDEX.json)", self.last_md())
        (a / "archive.log").write_text("[2026-11-17T21:02:35Z] sync done reason=timer failures=0\n"
                                       "[2026-11-17T21:04:13Z] sync start reason=restore-index\n"
                                       "[2026-11-17T21:04:17Z] sync done reason=restore-index only=findings failures=0\n")
        self.d.tick()
        self.assertIn("- archive: ok, last sync 2026-11-17T21:04:17Z (reason=restore-index only=findings failures=0)",
                      self.last_md())
        (a / "STALLED").write_text("2026-11-17T22:00:00Z\n")
        self.d.tick()
        self.assertIn("- archive: auth failing since 2026-11-17T22:00:00Z", self.last_md())
        self.assertTrue(self.last_md().startswith("# Lineage driver"))
        (a / "STALLED-1H").write_text("stalled since 2026-11-17T22:00:00Z (61 min)\n")
        self.d.tick()
        self.assertTrue(self.last_md().startswith(
            "STALLED: archive sync cannot authenticate for over 1 h (since 2026-11-17T22:00:00Z); needs "
            "`aws sso login --profile exowatt-sso`\n"))
        self.assertIn("lineage 2: running", self.last_md())
        # a BLOCKED driver keeps line 1; STALLED follows
        self.d.last_md("x", blocked="something real")
        lines = self.last_md().splitlines()
        self.assertTrue(lines[0].startswith("BLOCKED: something real"))
        self.assertTrue(lines[1].startswith("STALLED: archive sync"))


class FinalScanGate(World_):
    """D132 condition 3 (jh-scan-final; overseer Nov 25): from lineage FINAL_SCAN_FROM (11) on, the final starts only
    with a passing RUN/final-scan.json or with RUN/final-scan-waived.json. A refusal is a Blocked: the tick sleeps
    POLL_S, the lineage stays open (no ended.json, no boundary) and nothing is started. Before lineage 11, and with a
    passing record, the final starts exactly as before (the same lineage.sh call, the same env)."""
    REF = "edc81cd6f2c93c06"

    def to_final(self, n: int, champion: str = "g3-aaa") -> Path:
        """jh-final-gate-bind: the state's champion is the promoted g3-aaa (its round's one night library on disk);
        the seed ("start") is make_lineage's g0 with self.base. champion="g0-jane-harness-seed": the seed retained."""
        r = self.make_lineage(n, gen=3, promotions=[{"gen": 3, "id": "g3-aaa", "label": "better"}])
        if champion != "g0-jane-harness-seed":
            champ = lib(self.libs / f"rounds/lineage-{n}/{champion}", ["r1", "r2"])
            (r / "rounds" / champion).mkdir(parents=True, exist_ok=True)
            (r / "rounds" / champion / "round.json").write_text(json.dumps({"library_in": str(self.base),
                                                                            "library_outs": [str(champ)]}))
            st = json.loads((r / "state.json").read_text())
            st["champion"] = {"id": champion, "label": "better", "dir": str(r / "gens/gen-3/cands" / champion)}
            (r / "state.json").write_text(json.dumps(st))
        with open(r / "lineage.log", "a") as f:
            f.write(stop_json("bar 0.95 met on dev", 4))
        (r / "driver.json").write_text(json.dumps({"src_ref": self.REF}))
        self.assertEqual(L.active_lineage(), ("active", n))
        return r

    def finals(self) -> list[tuple]:
        return [c for c in self.w.calls if c[:2] == ("lineage.sh", "final")]

    @staticmethod
    def row(d: Path, **row) -> dict:
        return {"library": str(d), "files_sha": L.files_sha(d), "exit": 4,
                "own_package": {"hits": 0, "first": [], "compiled": None}, **row}

    def record(self, r: Path, **row) -> Path:
        """A passing record of what the final loads: the champion's library (row's overrides go to it) and the
        start's (self.base, the seed's night library)."""
        champ = lib(self.libs / f"rounds/lineage-{r.name[8:]}/g3-aaa", ["r1", "r2"])
        (r / "final-scan.json").write_text(json.dumps({"libraries": [self.row(champ, **row), self.row(self.base)],
                                                       "passes": True}))
        return champ

    def assert_started_as_before(self, r: Path, n: int) -> None:
        self.assertEqual(self.finals(), [("lineage.sh", "final", str(n))])
        self.assertEqual(self.w.lineage_env, {"JH_SRC_REF": self.REF})
        self.assertIn(f"lineages: start final of lineage {n} (bar 0.95 met on dev)", (r / "final.log").read_text())
        dj = json.loads((r / "driver.json").read_text())
        self.assertEqual((len(dj["final_starts"]), dj["end_reason"]), (1, "bar 0.95 met on dev"))
        self.assertIn('"event": "stop"', (r / "events.jsonl").read_text())
        self.assertFalse((r / "ended.json").exists())

    def assert_refused(self, r: Path, n: int, why: str) -> None:
        for _ in range(3):   # every tick: refused again, sleeps POLL_S (no hot loop), nothing started or ended
            self.assertEqual(self.d.tick(), L.POLL_S)
        self.assertEqual(self.finals(), [])
        self.assertEqual([c for c in self.w.calls if c[0] in ("freeze", "archive") or c[:2] == ("lineage.sh", "start")], [])
        self.assertIn(f"lineage {n}: final not started: {why}", (r / "BLOCKED").read_text())
        self.assertIn("final not started", self.last_md())
        self.assertFalse((r / "ended.json").exists())
        self.assertFalse((r / "final.log").exists())
        self.assertNotIn("final_starts", json.loads((r / "driver.json").read_text()))
        self.assertNotIn('"event": "stop"', (r / "events.jsonl").read_text() if (r / "events.jsonl").exists() else "")
        self.assertEqual(L.active_lineage(), ("active", n))   # the lineage stays open: no boundary

    def test_constant(self):
        self.assertEqual(L.FINAL_SCAN_FROM, 11)

    def test_lineage_10_without_a_record_starts_as_before(self):
        r = self.to_final(10)
        self.d.tick()
        self.assert_started_as_before(r, 10)
        self.assertFalse((r / "BLOCKED").exists())

    def test_lineage_11_and_12_without_a_record_are_refused(self):
        for n in (11, 12):
            with self.subTest(lineage=n):
                if n == 12:
                    shutil.rmtree(self.runs / "lineage-11")
                r = self.to_final(n)
                self.assert_refused(r, n, "no RUN/final-scan.json")

    def test_lineage_11_with_a_passing_record_starts_as_before(self):
        r = self.to_final(11)
        self.record(r)
        self.d.tick()
        self.assert_started_as_before(r, 11)

    def test_refused_then_a_passing_record_starts_it_and_clears_the_marker(self):
        r = self.to_final(11)
        self.assert_refused(r, 11, "no RUN/final-scan.json")
        self.record(r)
        self.d.tick()
        self.assert_started_as_before(r, 11)
        self.assertFalse((r / "BLOCKED").exists())

    def test_failing_records_are_refused(self):
        cases = [({"exit": 3, "own_package": {"hits": 2, "compiled": None}}, "has hits (exit 3)"),
                 ({"exit": 4, "own_package": {"hits": 1, "compiled": None}}, "has hits (exit 4)"),
                 ({"exit": 2}, "has hits (exit 2)"),
                 ({"files_sha": "00000000"}, "changed since its scan"),
                 ({"library": str(self.tmp / "gone")}, "is gone"),
                 ({"own_package": {"hits": 0, "compiled": ["compiled module not built from the source here"]}},
                  "compiled module not bound to its scanned source")]
        for i, (row, why) in enumerate(cases):
            with self.subTest(why=why):
                if i:
                    shutil.rmtree(self.runs / "lineage-11")
                    self.w.calls.clear()
                r = self.to_final(11)
                self.record(r, **row)
                self.assert_refused(r, 11, f"final-scan.json: ")
                self.assertIn(why, (r / "BLOCKED").read_text())

    def test_a_build_json_needs_the_bound_module(self):
        r = self.to_final(11)
        champ = self.record(r)
        (champ / "library" / "build.json").write_text("{}\n")
        self.record(r)   # files_sha now includes build.json; compiled None with a build.json: not bound
        self.assert_refused(r, 11, "final-scan.json: ")
        self.assertIn("compiled module not bound", (r / "BLOCKED").read_text())
        self.record(r, own_package={"hits": 0, "compiled": ["compiled module bound to the source here"]})
        self.d.tick()
        self.assert_started_as_before(r, 11)

    def test_waived_starts_as_before(self):
        r = self.to_final(11)
        (r / "final-scan-waived.json").write_text(json.dumps({"by": "overseer", "why": "own-cell restriction"}))
        self.d.tick()
        self.assert_started_as_before(r, 11)

    # jh-final-gate-bind (Hegemon's review): the record must cover the libraries the final LOADS, by files_sha
    def write_record(self, r: Path, *dirs: Path) -> None:
        (r / "final-scan.json").write_text(json.dumps({"libraries": [self.row(d) for d in dirs], "passes": True}))

    def test_a_record_of_the_start_library_alone_is_refused_when_the_champion_differs(self):
        r = self.to_final(11)
        self.write_record(r, self.base)
        self.assert_refused(r, 11, "final-scan.json: the champion library of night 0 (files_sha ")
        self.assertIn("is not in the record", (r / "BLOCKED").read_text())

    def test_a_record_of_the_champion_alone_is_refused_the_final_also_loads_the_start(self):
        r = self.to_final(11)
        self.write_record(r, self.libs / "rounds/lineage-11/g3-aaa")
        self.assert_refused(r, 11, "final-scan.json: the start library of night 0 (files_sha ")

    def test_a_record_of_champion_and_start_starts_as_before(self):
        r = self.to_final(11)
        self.write_record(r, self.base, self.libs / "rounds/lineage-11/g3-aaa")
        self.d.tick()
        self.assert_started_as_before(r, 11)
        self.assertFalse((r / "BLOCKED").exists())

    def test_matched_by_content_not_path(self):
        r = self.to_final(11)
        copy = self.tmp / "scanned-copy"
        shutil.copytree(self.libs / "rounds/lineage-11/g3-aaa", copy)
        self.write_record(r, self.base, copy)   # the same files elsewhere: the same files_sha, so it is covered
        self.d.tick()
        self.assert_started_as_before(r, 11)

    def test_champion_is_the_start_library_a_record_of_it_starts(self):
        r = self.to_final(11, champion="g0-jane-harness-seed")
        self.assertEqual(L.final_libraries(r), [("champion", 0, self.base), ("start", 0, self.base)])
        self.write_record(r, self.base)
        self.d.tick()
        self.assert_started_as_before(r, 11)

    def test_voided_nights_are_not_loaded(self):
        r = self.to_final(11)
        n1 = lib(self.libs / "rounds/lineage-11/g3-aaa.n1", ["r9"])
        rj = r / "rounds/g3-aaa/round.json"
        rj.write_text(json.dumps({"library_outs": [str(self.libs / "rounds/lineage-11/g3-aaa"), str(n1)]}))
        self.record(r)
        self.assert_refused(r, 11, "final-scan.json: the champion library of night 1 (files_sha ")
        (r / "rounds/g3-aaa/night-void.json").write_text(json.dumps({"nights": {"1": {"reason": "rig"}}}))
        self.assertEqual([(ro, k) for ro, k, _ in L.final_libraries(r)], [("champion", 0), ("start", 0)])
        self.d.tick()
        self.assert_started_as_before(r, 11)

    def test_cannot_determine_the_finals_libraries_is_refused(self):
        def no_round(r):
            (r / "rounds/g3-aaa/round.json").unlink()

        def no_outs(r):
            (r / "rounds/g3-aaa/round.json").write_text(json.dumps({"library_in": str(self.base), "library_outs": []}))

        def no_seed_id(r):
            st = json.loads((r / "state.json").read_text())
            st["seed"].pop("id")
            (r / "state.json").write_text(json.dumps(st))

        def bad_void(r):
            (r / "rounds/g3-aaa/night-void.json").write_text(json.dumps({"nights": [1]}))

        def gone(r):
            shutil.rmtree(self.base)

        for i, (how, why) in enumerate([(no_round, ""), (no_outs, ""), (no_seed_id, ""), (bad_void, ""),
                                         (gone, " (the start library of night 0 is gone)")]):
            with self.subTest(how=how.__name__):
                if i:
                    shutil.rmtree(self.runs / "lineage-11")
                    self.w.calls.clear()
                r = self.to_final(11)
                self.record(r) if how is not gone else self.write_record(r, self.libs / "rounds/lineage-11/g3-aaa")
                how(r)
                self.assert_refused(r, 11, "cannot determine the final's libraries" + why)


class Helpers(unittest.TestCase):
    def test_classify_log(self):
        base = "2026 gen 0\n"
        self.assertEqual(L.classify_log(base + stop_json("plateau: 3 x", 4)), ("stop", "plateau: 3 x"))
        self.assertEqual(L.classify_log(base + stop_json("plateau: 3 x", 4) + "hegemon: boom\n")[0], "crash")
        self.assertEqual(L.classify_log(base + "hegemon: boom\n" + stop_json("ran 7 generation(s)", 8)),
                         ("stop", "ran 7 generation(s)"))
        self.assertEqual(L.classify_log(base + stop_json("bar 0.95 met on dev", 4)
                                        + "2026-11-17T20:00:00Z lineages: restart lineage 2 (crash)\n"),
                         ("crash", "exited without a stop line (killed, OOM or a start failure)"))
        text = stop_json("plateau: 3 x", 4)
        self.assertEqual(L.classify_log(text, len(text))[0], "crash")
        self.assertTrue(not L.is_real_end("budget: $1 >= $1") and not L.is_real_end("STOP file: x"))   # D101

    def test_rule_helpers(self):
        self.assertEqual(L.rule_generations(TEMPLATE), 8)
        self.assertEqual(L.rule_digest("Exam digest `8f733e677d6e442c` (pack"), "8f733e677d6e442c")
        self.assertEqual(L.parse_execstart("{ argv[]=node cli.ts run --generations 7 --candidates 3 --max-usd 5000 "
                                           "--bar 0.95 ; x }"),
                         {"generations": 7, "candidates": 3, "max_usd": 5000.0, "bar": 0.95})

    def test_generated_rule_renumbers_and_regenerates_its_intro(self):
        r3 = L.generated_rule(TEMPLATE, 2, 3, EXAM2, EXAM2, "S3")
        self.assertNotIn("Lineage 2 repairs", r3)
        self.assertNotIn("--max-usd", r3)                         # D101: lineage 2's `--max-usd 3000 (...)` is dropped
        self.assertIn("`STOP` file, plateau 3 generations", r3)
        self.assertIn("Lineage 1 showed one night", r3)            # history is not renumbered
        self.assertIn("pack/exams/lineage-3.json", r3)
        for k in ("REGISTERED_AT", "EXAM_DIGEST", "VAULT_DIGEST", "HELDOUT_TOKENS", "HELDOUT_REPS", "REPO_COMMIT",
                  "CORE_COMMIT"):
            self.assertIn("{{%s}}" % k, r3)
        r4 = L.generated_rule(r3, 3, 4, EXAM2, {**EXAM2, "nights": 3}, "S4")
        self.assertEqual(r4.count(L.INTRO_OPEN), 1)
        self.assertNotIn("S3", r4)
        self.assertIn("`nights`: `2` → `3`", r4)
        self.assertNotIn("--max-usd", r4)
        self.assertIn("# Lineage 4 adoption rule", r4)

    def test_files_sha_matches_stage_round(self):
        import sys
        sys.path.insert(0, str(REPO))
        from stage import round as rnd
        d = Path(tempfile.mkdtemp(prefix="jh-sha-"))
        try:
            lib(d, ["r1", "r2"])
            self.assertEqual(L.files_sha(d), rnd.files_sha(d))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class GeneratedExamSeeds(unittest.TestCase):
    """A generated next-lineage exam takes the next unused seed offsets (D40), so the freeze's seed check passes."""

    def test_lineage3_to_4_moves_offsets_and_cells_are_fresh(self):
        sys.path.insert(0, str(REPO))
        from stage.round import cells_for
        e3 = json.loads((REPO / "pack/exams/lineage-3.json").read_text())
        e4 = L.generated_exam(3, 4, e3, 0.0)
        self.assertEqual(e4["seed_scheme"]["owned"], {"dev": [10, 15], "guard": [8, 11]})
        self.assertEqual((e4["seeds"]["dev_base"], e4["seeds"]["guard_base"]), (960010, 961008))
        self.assertEqual(e4["heldout_tokens_file"], "")
        scen = [f"{e3['task']}/{c}/{p}" for c in e3["conditions"] for p in e3["profiles"]]
        for split, reps in (("dev", range(6)), ("guard", range(4))):
            s3 = {c["seed"] for c in cells_for(split, scen, list(reps), e3)}
            s4 = {c["seed"] for c in cells_for(split, scen, list(reps), e4)}
            self.assertEqual(len(s3), len(s4))
            self.assertFalse(s3 & s4, split)

    def test_runs_out_of_offsets_moves_to_the_next_page_then_blocks(self):
        """D81: dev +16..+21 does not fit a stride of 20, so the next page (963000, 964000; guard 965000) from +0; D99
        note 2 (lineage 9's boundary patch): dev 966000, 967000, guard 968000; when no page is left: Blocked."""
        e3 = json.loads((REPO / "pack/exams/lineage-3.json").read_text())
        e4 = L.generated_exam(3, 4, e3, 0.0)
        e5 = L.generated_exam(4, 5, e4, 0.0)
        self.assertEqual((e5["seeds"]["dev_base"], e5["seeds"]["guard_base"]), (963000, 961012))
        self.assertEqual(e5["seed_scheme"]["owned"], {"dev": [0, 5], "guard": [12, 15]})
        e6 = L.generated_exam(5, 6, e5, 0.0)
        self.assertEqual((e6["seeds"]["dev_base"], e6["seeds"]["guard_base"]), (963006, 965000))
        self.assertEqual(e6["seed_scheme"]["owned"], {"dev": [6, 11], "guard": [0, 3]})
        e7 = L.generated_exam(6, 7, e6, 0.0)
        self.assertEqual((e7["seeds"]["dev_base"], e7["seeds"]["guard_base"]), (964000, 965004))
        e8 = L.generated_exam(7, 8, e7, 0.0)
        e9 = L.generated_exam(8, 9, e8, 0.0)   # D99 note 2's pages
        self.assertEqual((e9["seeds"]["dev_base"], e9["seeds"]["guard_base"]), (966000, 965012))
        self.assertEqual(e9["seed_scheme"]["owned"], {"dev": [0, 5], "guard": [12, 15]})
        e10 = L.generated_exam(9, 10, e9, 0.0)
        self.assertEqual((e10["seeds"]["dev_base"], e10["seeds"]["guard_base"]), (966006, 968000))
        e11 = L.generated_exam(10, 11, e10, 0.0)
        e12 = L.generated_exam(11, 12, e11, 0.0)
        self.assertEqual((e12["seeds"]["dev_base"], e12["seeds"]["guard_base"]), (967006, 968008))
        e13 = L.generated_exam(12, 13, e12, 0.0)   # the L12 -> L13 gap's page (lineages/lineage-13/boundary.patch)
        self.assertEqual((e13["seeds"]["dev_base"], e13["seeds"]["guard_base"]), (969000, 968012))
        self.assertEqual(e13["seed_scheme"]["owned"], {"dev": [0, 5], "guard": [12, 15]})
        with self.assertRaises(L.Blocked):     # guard: no page after 968000
            L.generated_exam(13, 14, e13, 0.0)
        sys.path.insert(0, str(REPO))
        from stage.round import cells_for
        scen = [f"{e3['task']}/{c}/{p}" for c in e3["conditions"] for p in e3["profiles"]]
        seen: set[int] = set()
        for e in (e3, e4, e5, e6, e7, e8, e9, e10, e11, e12, e13):   # every lineage's dev layouts: fresh, in one page
            s = {c["seed"] for c in cells_for("dev", scen, list(range(6)), e)}
            self.assertEqual(len(s), 42 * 6)
            self.assertFalse(s & seen)
            self.assertEqual(len({x // L.PAGE_SIZE for x in s}), 1)
            seen |= s

    def test_allocator_skips_the_reserved_smoke_offsets(self):
        self.assertEqual(L.next_window(10, 6, 20), (10, 15))
        self.assertEqual(L.next_window(12, 4, 20), (12, 15))
        self.assertIsNone(L.next_window(16, 6, 20))           # +16..+19 reserved, +20.. past the stride
        self.assertEqual(L.next_window(16, 6, 40), (20, 25))  # a widened scheme jumps over the reserved offsets
        self.assertEqual(L.next_window(14, 4, 40), (20, 23))  # a window that would straddle them moves past them
        e3 = json.loads((REPO / "pack/exams/lineage-3.json").read_text())
        e4 = L.generated_exam(3, 4, e3, 0.0)
        g4 = dict(e4, seed_scheme=dict(e4["seed_scheme"], owned={"guard": [8, 11]}))
        self.assertEqual(L.next_owned_seeds(g4)["seed_scheme"]["owned"]["guard"], [12, 15])
        g5 = dict(e4, seed_scheme=dict(e4["seed_scheme"], owned={"guard": [12, 15]}))
        nxt = L.next_owned_seeds(g5)                          # guard +16..+19 reserved: the next page (D81)
        self.assertEqual((nxt["seeds"]["guard_base"], nxt["seed_scheme"]["owned"]["guard"]), (965000, [0, 3]))
        g9 = dict(e4, seeds=dict(e4["seeds"], guard_base=965012),
                  seed_scheme=dict(e4["seed_scheme"], owned={"guard": [12, 15]}))
        nxt = L.next_owned_seeds(g9)                          # D99 note 2: lineage 9's guard page
        self.assertEqual((nxt["seeds"]["guard_base"], nxt["seed_scheme"]["owned"]["guard"]), (968000, [0, 3]))
        g13 = dict(e4, seeds=dict(e4["seeds"], guard_base=968012),
                   seed_scheme=dict(e4["seed_scheme"], owned={"guard": [12, 15]}))
        with self.assertRaises(L.Blocked):                   # and after the last guard page: Blocked
            L.next_owned_seeds(g13)

    def test_reserved_offsets_match_the_seed_check(self):
        sys.path.insert(0, str(REPO))
        from stage import seedcheck
        self.assertEqual(sorted(L.RESERVED_OFFSETS), sorted(seedcheck.RESERVED_OFFSETS.values()))

    def test_lineage2_exam_copied_with_the_same_seeds(self):
        e2 = json.loads((REPO / "pack/exams/lineage-2.json").read_text())
        e = L.generated_exam(2, 3, e2, 0.0)
        self.assertEqual(e["seeds"], e2["seeds"])
        self.assertEqual(e.get("seed_scheme"), e2.get("seed_scheme"))


if __name__ == "__main__":
    unittest.main()
