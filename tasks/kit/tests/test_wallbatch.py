"""tasks/kit/wallbatch.py (L12 boundary, exam key episode_wall): an episode run cut by its wall cap (the real
`timeout` binary, exit 124), by the run's own TimeoutExpired, or by the lane's stall watchdog is written as a TIMED-OUT
result in its own dir; an episode that wrote its own result, ended otherwise, or any other command is untouched."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tasks.kit import wallbatch as W


def _ep(root: Path) -> Path:
    d = root / "run" / "T965" / "nominal" / "scripted" / "s940100"
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps({"task": "T965", "policy": "scripted", "seed": 940100}))
    return d / "spec.json"


def _argv(spec: Path, cap: int = 2, module: str = "learning.eval.episode") -> list[str]:
    return ["timeout", str(cap), sys.executable, "-m", module, "--spec", str(spec)]


class Parse(unittest.TestCase):
    def test_episode_spec(self):
        p = Path("/x/spec.json")
        self.assertEqual(W.episode_spec(_argv(p, 14520)), (p, 14520))
        self.assertEqual(W.episode_spec(_argv(p, 9720, "tasks.kit.episode")), (p, 9720))
        self.assertIsNone(W.episode_spec(["nvidia-smi", "--query-gpu=memory.free"]))
        self.assertIsNone(W.episode_spec(_argv(p, 5, "learning.eval.other")))
        self.assertIsNone(W.episode_spec("timeout 5 python -m learning.eval.episode --spec x"))

    def test_main_refuses_unknown_inner(self):
        with self.assertRaises(SystemExit):
            W.main(["--inner", "os", "--plan", "x"])
        with self.assertRaises(SystemExit):
            W.main(["--plan", "x"])


class Mark(unittest.TestCase):
    def test_fake_runs(self):
        with tempfile.TemporaryDirectory() as t:
            spec = _ep(Path(t))
            res = spec.parent / "result.json"
            ok = W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, 0))
            ok(_argv(spec, 60))
            self.assertFalse(res.exists())                       # ended on its own, no result: the batch decides
            cut = W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, 124))
            cut(_argv(spec, 60))
            r = json.loads(res.read_text())
            self.assertEqual((r["valid"], r["timed_out"], r["wall_cap_s"], r["exit"], r["task"]), (False, True, 60, 124, "T965"))
            # no episode.log at all: no sim time, the accounting is incomplete -> unattributed (treated as apparatus)
            self.assertEqual(r["timed_out_cause"], "unattributed")
            self.assertTrue(r["invalid_reason"].startswith(
                "timed out (unattributed; treated as apparatus): the episode's wall cap 60 s cut it"), r["invalid_reason"])
            self.assertNotIn("infra", r["invalid_reason"])      # the lab batch returns it as final (no re-run in place)
            res.write_text('{"valid": true}')
            cut(_argv(spec, 60))
            self.assertEqual(json.loads(res.read_text()), {"valid": True})   # its own result is never touched
            calls = []
            other = W.wrap(lambda argv, *a, **k: calls.append(argv) or subprocess.CompletedProcess(argv, 124))
            other(["nvidia-smi"])
            self.assertEqual(calls, [["nvidia-smi"]])

    def test_timeout_expired_and_stall(self):
        with tempfile.TemporaryDirectory() as t:
            spec = _ep(Path(t))
            res = spec.parent / "result.json"

            def boom(argv, *a, **k):
                raise subprocess.TimeoutExpired(argv, 62)
            with self.assertRaises(subprocess.TimeoutExpired):
                W.wrap(boom)(_argv(spec, 60))
            self.assertTrue(json.loads(res.read_text())["timed_out"])
            res.unlink()
            # the stall watchdog: lane.sh TERMs the episode's `timeout` (exit -15) and writes $L/STALLS
            (Path(t) / "run" / "STALLS").write_text(f"2026-11-28T12:00:00Z stall 2460s: killing episode pid 4242 ({spec})\n")
            W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, -15))(_argv(spec, 14520))
            r = json.loads(res.read_text())
            self.assertTrue(r["invalid_reason"].startswith("timed out (apparatus): the lane's stall watchdog cut it"), r)
            self.assertEqual(r["timed_out_cause"], "apparatus")
            res.unlink()
            # a crash (exit 1) without a watchdog line for THIS spec: untouched
            (Path(t) / "run" / "STALLS").write_text("2026-11-28T12:00:00Z stall 2460s: killing episode pid 1 (/other/spec.json)\n")
            W.wrap(lambda argv, *a, **k: subprocess.CompletedProcess(argv, -15))(_argv(spec, 14520))
            self.assertFalse(res.exists())

    def test_real_timeout_binary_cuts_and_is_marked(self):
        """The real coreutils `timeout` around a stand-in episode module that outlives its 1 s cap (exit 124)."""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            pkg = root / "py" / "learning" / "eval"
            pkg.mkdir(parents=True)
            for d in (root / "py" / "learning", pkg):
                (d / "__init__.py").write_text("")
            (pkg / "episode.py").write_text("import time\ntime.sleep(30)\n")
            spec = _ep(root)
            run = W.wrap(subprocess.run)
            p = run(["timeout", "1", sys.executable, "-m", "learning.eval.episode", "--spec", str(spec)],
                    cwd=str(root / "py"), timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 124)
            r = json.loads((spec.parent / "result.json").read_text())
            self.assertEqual((r["valid"], r["timed_out"], r["wall_cap_s"]), (False, True, 1))
            self.assertGreaterEqual(r["wall_s"], 0.9)

    def test_install_is_idempotent(self):
        orig = subprocess.run
        try:
            W.install()
            first = subprocess.run
            W.install()
            self.assertIs(subprocess.run, first)
            self.assertTrue(getattr(subprocess.run, "_jh_wallcap", False))
        finally:
            subprocess.run = orig


HOOKED = {"task": "T965", "policy": "scripted", "seed": 940100, "hooks": ["floor.hook:make_hook"]}


def _cut_dir(root: Path, spec: dict, sim_t: float | None, plan_ms: list[float] = (), calls: list[dict] | None = None,
             server_mode: str | None = None, last: str | None = None) -> Path:
    """A synthetic episode dir as a cut leaves it: spec.json, episode.log (wall stamps, [t=] on the lab's lines, planner
    plan_ms), maybe jev_calls.jsonl and the server's log; no result.json, no trace.json."""
    d = root / "run" / str(spec.get("task")) / "s1"
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps(spec))
    lines = ["2026-11-28 12:00:00,000 lab_autonomy.collision environment_from_usd: 39 colliders",
             "2026-11-28 12:00:01,000 lab_autonomy.transfer environment + planners ready in 1.5 s"]
    for i, ms in enumerate(plan_ms):
        lines.append(f"2026-11-28 12:{1 + i % 50:02d}:00,000 lab_autonomy.transfer [t={0.5 + i}] plan {{'label': 'x', "
                     f"'plan_ms': {ms}, 'capacity_ok': True}}")
    if sim_t is not None:
        lines.append(f"2026-11-28 15:00:00,000 lab_autonomy.transfer [t={sim_t}] linear {{'label': 'lift'}}")
    if last:
        lines.append(last)
    (d / "episode.log").write_text("\n".join(lines) + "\n")
    if calls is not None:
        (d / "jev_calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    if server_mode:
        (d / "server_9100.log").write_text(f"2026-11-28 11:59:00,000 openyam_bench.server INFO openyam-bench server: "
                                           f"backend=isaac mode={server_mode} ws://0.0.0.0:9100\n")
    return d / "spec.json"


class Split(unittest.TestCase):
    """The overseer's split (Nov 28 ~11:45Z) of a cut episode by its own time accounting (stage/wallcap.py)."""

    def test_constants_match_stage_wallcap(self):
        from stage import wallcap as WC
        self.assertEqual((W.R_APP, W.SETUP_S, W.CAUSE_PREFIX), (WC.R_APP, WC.SETUP_S, WC.CAUSE_PREFIX))
        self.assertTrue(all(v.startswith(W.TIMED_OUT + " (") for v in W.CAUSE_PREFIX.values()))

    def _mark(self, spec_path: Path, wall: float = 14520.0, rc: int | None = 124, env: dict | None = None) -> dict:
        from unittest import mock
        with mock.patch.dict("os.environ", env or {}, clear=False):
            if not env:
                import os
                os.environ.pop("LAB_BOOT", None)
            W.mark(spec_path, 14520, rc, wall)
        return json.loads((spec_path.parent / "result.json").read_text())

    def test_policy_heavy_is_a_scored_failure(self):
        # 100 sim s reached; Jane / Jev decide calls blocked 12,000 s; async monitor rows (the sim stepped on) and an
        # injected outage (no real call) are not counted. apparatus = 14520 - 12000 - 3 - 1.5 = 2515.5 <= 85 + 100 x 30.37
        calls = [{"kind": "decide", "src": "l2j", "latency_ms": 6_000_000.0}, {"kind": "decide", "src": "l2", "latency_ms": 5_000_000.0},
                 {"kind": "monitor", "src": "l1", "latency_ms": 1000.0}, {"kind": "hold", "src": "l2", "latency_ms": 999_000.0},
                 {"kind": "monitor", "src": "l2", "latency_ms": 9_000_000.0}, {"kind": "monitor", "latency_ms": 9_000_000.0},
                 {"kind": "decide", "src": "l2", "latency_ms": 9_000_000.0, "injected": "outage"}]
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 100.0, plan_ms=[1000.0, 2000.0], calls=calls, server_mode="paused")
            r = self._mark(sp, env={"LAB_BOOT": "paused"})
        self.assertEqual(r["timed_out_cause"], "policy")
        self.assertEqual((r["valid"], r["success"], r["failure_mode"], r["invalid_reason"]), (True, False, "timed_out_policy", None))
        self.assertEqual((r["policy_s"], r["sim_reached_s"], r["apparatus_s"], r["allowance_s"]), (12004.5, 100.0, 2515.5, 3122.0))
        self.assertTrue(r["timed_out_reason"].startswith("timed out (policy): the episode's wall cap 14520 s cut it"))
        self.assertEqual((r["lane_boot"], r["boot_steps"]), ("paused", 0))   # the boot from the lane and its server log
        self.assertTrue(r["accounting"]["complete"])
        self.assertIn("2 async monitor, 1 injected", " ".join(r["accounting"]["sources"]["policy"]))
        self.assertIn("undercount", r["accounting"]["sources"]["not_counted"])

    def test_failed_call_time_is_not_policy(self):
        # Hegemon Nov 28: a failed call (ok false / an error: an outage or a timeout, real or injected - the lab's
        # records cannot tell) is not the policy's compute. Same as the policy-heavy cell, but the 6,000 s Jane call
        # failed: policy 6004.5 s, apparatus 8515.5 > 3122 allowance -> apparatus (retried), never a scored failure.
        calls = [{"kind": "decide", "src": "l2j", "latency_ms": 6_000_000.0, "ok": False, "error": "TimeoutError"},
                 {"kind": "decide", "src": "l2", "latency_ms": 5_000_000.0}, {"kind": "monitor", "src": "l1", "latency_ms": 1000.0},
                 {"kind": "hold", "src": "l2", "latency_ms": 999_000.0}]
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 100.0, plan_ms=[1000.0, 2000.0], calls=calls, server_mode="paused")
            r = self._mark(sp, env={"LAB_BOOT": "paused"})
        self.assertNotEqual(r["timed_out_cause"], "policy")
        self.assertEqual(r["policy_s"], 6004.5)
        self.assertFalse(r["valid"])

    def test_slow_sim_is_apparatus(self):
        # 300 sim s in 14,520 s wall with 60 s of policy: 14458.5 s apparatus > 85 + 300 x 30.37 = 9196
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 300.0, plan_ms=[500.0], calls=[{"kind": "decide", "src": "l2j", "latency_ms": 60_000.0}])
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["valid"], r["failure_mode"]), ("apparatus", False, "timed_out"))
        self.assertTrue(r["invalid_reason"].startswith("timed out (apparatus): the episode's wall cap 14520 s cut it"))
        self.assertIn("slower than its measured worst rate", r["invalid_reason"])
        self.assertNotIn("lane_boot", r)

    def test_missing_call_log_is_unattributed(self):
        # a hooked episode cut during its policy: jev_calls.jsonl is written only when the policy ends -> incomplete,
        # even though the numbers alone would say "policy" (5 sim s, tiny apparatus allowance) or "apparatus"
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 5.0, plan_ms=[100.0])
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["valid"]), ("unattributed", False))
        self.assertTrue(r["invalid_reason"].startswith("timed out (unattributed; treated as apparatus): "))
        self.assertIn("call log(s) missing: jev_calls.jsonl", r["invalid_reason"])
        self.assertEqual(r["accounting"]["gaps"], ["call log(s) missing: jev_calls.jsonl"])
        # no sim time logged, and a policy kind whose call logs are not known: both incomplete
        with tempfile.TemporaryDirectory() as t:
            r = self._mark(_cut_dir(Path(t), {"task": "T1", "policy": "scripted"}, None))
            self.assertEqual((r["timed_out_cause"], r["accounting"]["gaps"]), ("unattributed", ["no sim time in episode.log"]))
        with tempfile.TemporaryDirectory() as t:
            r = self._mark(_cut_dir(Path(t), {"task": "T1", "policy": "vla"}, 50.0))
            self.assertEqual(r["timed_out_cause"], "unattributed")
            self.assertIn("policy kind 'vla'", r["invalid_reason"])
        # an unhooked scripted episode needs no call log: complete on its sim time and planner lines
        with tempfile.TemporaryDirectory() as t:
            r = self._mark(_cut_dir(Path(t), {"task": "T1", "policy": "scripted"}, 400.0, plan_ms=[10.0]))
            self.assertEqual(r["timed_out_cause"], "apparatus")   # 14,508.5 > 85 + 400 x 30.37 = 12,233

    def test_watchdog_stall(self):
        last = "2026-11-28 13:00:00,000 lab_autonomy.transfer [t=42.0] close {'side': 'left'}"
        with tempfile.TemporaryDirectory() as t:
            # the library's own bookkeeping rows carry no latency: never a call in flight
            sp = _cut_dir(Path(t), HOOKED, 40.0, calls=[{"kind": "decide", "src": "l2j", "latency_ms": 900.0},
                                                        {"kind": "hold", "src": "l1", "ok": True, "hand": 0.1},
                                                        {"kind": "accept", "src": "l1", "id": "w1", "ok": True}], last=last)
            (Path(t) / "run" / "STALLS").write_text(f"2026-11-28T14:00:00Z stall 2460s: killing episode pid 7 ({sp})\n")
            r = self._mark(sp, wall=6000.0, rc=-15)
            self.assertEqual((r["timed_out_cause"], r["valid"]), ("apparatus", False))
            self.assertTrue(r["invalid_reason"].startswith("timed out (apparatus): the lane's stall watchdog cut it"))
            self.assertEqual(r["accounting"]["last_log_line"], last)
            self.assertIn("[t=42.0] close", r["invalid_reason"])
            # a call log showing a policy call in flight (a row marked in_flight): the policy's, the call named
            (sp.parent / "result.json").unlink()
            (sp.parent / "jev_calls.jsonl").write_text(json.dumps({"kind": "decide", "src": "l2j", "t_obs": 41.9,
                                                                   "in_flight": True}) + "\n")
            r = self._mark(sp, wall=6000.0, rc=-15)
            self.assertEqual((r["timed_out_cause"], r["valid"], r["failure_mode"]), ("policy", True, "timed_out_policy"))
            self.assertIn("in flight (jev_calls.jsonl: decide l2j from sim t 41.9)", r["timed_out_reason"])

    def test_boot_from_the_server_log(self):
        with tempfile.TemporaryDirectory() as t:
            d = _cut_dir(Path(t), HOOKED, 1.0, server_mode="paused").parent
            from unittest import mock
            with mock.patch.dict("os.environ", {"LAB_BOOT": "paused"}):
                self.assertEqual(W._boot(d)["boot_steps"], 0)
                (d / "server_9100.log").write_text("openyam-bench server: backend=isaac mode=realtime ws://x\n")
                self.assertEqual((W._boot(d)["lane_boot"], W._boot(d)["boot_steps"]), ("paused", None))
                (d / "server_9100.log").unlink()
                self.assertIsNone(W._boot(d)["boot_steps"])
            with mock.patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("LAB_BOOT", None)
                self.assertEqual(W._boot(d), {})


def _clock(d: Path, cut_wall: float, beats: list[tuple[float, float]], calls: list[dict] = (), torn: bool = False) -> None:
    """A live policy clock (floor/policyclock.py) as a cut leaves it: the start line placed so the cut (now) falls at
    `cut_wall` on the clock, heartbeats (t_wall, t_sim), call lines."""
    import time
    lines = [{"t_wall": 0.0, "t_sim": None, "kind": "start", "t_epoch": round(time.time() - cut_wall, 3)},
             {"t_wall": 20.0, "t_sim": 0.5, "kind": "policy_start"}]
    lines += [{"t_wall": 30.0 + i, "t_sim": 1.0 + i, **c} for i, c in enumerate(calls)]
    lines += [{"t_wall": w, "t_sim": s, "kind": "heartbeat"} for w, s in beats]
    txt = "".join(json.dumps(x) + "\n" for x in lines) + ('{"t_wall": 14519.9, "t_sim": 9' if torn else "")
    (d / W.CLOCK_FILE).write_text(txt)


class LiveClock(unittest.TestCase):
    """jh-l12-policy-clock: the accounting reads the live policy clock first (fresh = a heartbeat within 60 s of the
    cut), then the end-of-policy call logs; the per-scene rate rides in the spec (`wall_rate`)."""

    def _mark(self, sp: Path, wall: float = 14520.0) -> dict:
        import os
        os.environ.pop("LAB_BOOT", None)
        W.mark(sp, 14520, 124, wall)
        return json.loads((sp.parent / "result.json").read_text())

    def test_constants_match(self):
        from floor import policyclock as PC
        from stage import wallcap as WC
        self.assertEqual((W.CLOCK_FILE, W.CLOCK_FRESH_S), (WC.CLOCK_FILE, WC.CLOCK_FRESH_S))
        self.assertEqual((PC.CLOCK_FILE, PC.HEARTBEAT_S), (WC.CLOCK_FILE, WC.HEARTBEAT_S))
        self.assertLess(WC.HEARTBEAT_S * 1.5, WC.CLOCK_FRESH_S + 1e-9)   # one missed beat is still fresh

    def test_policy_heavy_clock_is_a_scored_failure(self):
        # cut during the policy: no jev_calls.jsonl, but the clock is fresh (heartbeat 10 s before the cut) and shows
        # 12,000 s blocked on Jane / Jev; the heartbeat's sim time (100 s) is later than episode.log's last [t=] (60 s)
        calls = [{"kind": "decide", "src": "l2j", "latency_ms": 7_000_000.0}, {"kind": "decide", "src": "l2", "latency_ms": 5_000_000.0},
                 {"kind": "monitor", "src": "l2", "latency_ms": 9_000_000.0}, {"kind": "decide", "src": "l2", "latency_ms": 1e7, "injected": "r429"}]
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 60.0, plan_ms=[1000.0])
            _clock(sp.parent, 14520.0, [(14480.0, 99.0), (14510.0, 100.0)], calls)
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["valid"], r["failure_mode"]), ("policy", True, "timed_out_policy"))
        self.assertEqual((r["policy_s"], r["sim_reached_s"], r["allowance_s"]), (12002.5, 100.0, 3122.0))
        self.assertIn("policy_clock.jsonl: last heartbeat 10.0 s before the cut (used)", r["accounting"]["sources"]["clock"])
        self.assertIn("policy_clock.jsonl: 12000.0 s over 2 blocking row(s); not counted: 1 async monitor, 1 injected",
                      " ".join(r["accounting"]["sources"]["policy"]))
        self.assertIn("rate: global", r["timed_out_reason"])
        self.assertEqual((r["rate"], r["r_app"]), ("global", W.R_APP))

    def test_slow_sim_clock_is_apparatus(self):
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 290.0, plan_ms=[500.0])
            _clock(sp.parent, 14520.0, [(14500.0, 300.0)], [{"kind": "decide", "src": "l1", "latency_ms": 3.0}], torn=True)
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["valid"]), ("apparatus", False))
        self.assertTrue(r["accounting"]["complete"])
        self.assertEqual(r["sim_reached_s"], 300.0)
        self.assertIn("slower than its measured worst rate", r["invalid_reason"])

    def test_clock_stale_before_the_cut(self):
        # the last heartbeat 4,000 s before the cut (the process wedged): not used; without the end-of-policy log the
        # cut is unattributed, the gap names the stale clock
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 60.0, plan_ms=[100.0])
            _clock(sp.parent, 14520.0, [(10520.0, 50.0)], [{"kind": "decide", "src": "l2j", "latency_ms": 9e6}])
            r = self._mark(sp)
            self.assertEqual((r["timed_out_cause"], r["valid"]), ("unattributed", False))
            self.assertIn("call log(s) missing: jev_calls.jsonl (policy_clock.jsonl: last heartbeat 4000.0 s before the cut: stale)",
                          r["invalid_reason"])
            self.assertIn("(stale: not used)", r["accounting"]["sources"]["clock"])
            # the policy had ended (its end-of-policy log is there): the old path, complete
            (sp.parent / "result.json").unlink()
            (sp.parent / "jev_calls.jsonl").write_text(json.dumps({"kind": "decide", "src": "l2j", "latency_ms": 60_000.0}) + "\n")
            r = self._mark(sp)
            self.assertTrue(r["accounting"]["complete"])
            self.assertEqual((r["timed_out_cause"], r["policy_s"]), ("apparatus", 61.6))
        # a clock without a heartbeat (cut in the first 30 s) or without its start line is never fresh
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            _clock(d, 25.0, [])
            self.assertEqual((W.read_clock(d, __import__("time").time())["fresh"],
                              W.read_clock(d, __import__("time").time())["why"]), (False, "policy_clock.jsonl: no heartbeat"))
            (d / W.CLOCK_FILE).write_text(json.dumps({"t_wall": 5.0, "kind": "heartbeat"}) + "\n")
            self.assertFalse(W.read_clock(d, 0.0)["fresh"])

    def test_no_clock_is_the_old_accounting(self):
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), HOOKED, 5.0, plan_ms=[100.0])
            self.assertIsNone(W.read_clock(sp.parent, 0.0))
            r = self._mark(sp)
        self.assertEqual(r["accounting"]["gaps"], ["call log(s) missing: jev_calls.jsonl"])
        self.assertEqual(r["accounting"]["sources"]["clock"], "no policy_clock.jsonl")

    def test_scene_rate_from_the_spec(self):
        # 100 sim s, 2,000 s policy: apparatus 12,518.5 s. Global rate: allowance 3,122 -> apparatus. A scene whose
        # measured rate is 130 s per sim s: allowance 13,085 -> policy. The row says which rate it used.
        calls = [{"kind": "decide", "src": "l2j", "latency_ms": 2_000_000.0}]
        with tempfile.TemporaryDirectory() as t:
            spec = {**HOOKED, "wall_rate": {"r_app": 130.0, "rate": "scene T965"}}
            sp = _cut_dir(Path(t), spec, 100.0, plan_ms=[], calls=calls)
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["rate"], r["r_app"], r["allowance_s"]), ("policy", "scene T965", 130.0, 13085.0))
        self.assertIn("rate: scene T965", r["timed_out_reason"])
        with tempfile.TemporaryDirectory() as t:
            sp = _cut_dir(Path(t), {**HOOKED, "wall_rate": {"r_app": "bad"}}, 100.0, plan_ms=[], calls=calls)
            r = self._mark(sp)
        self.assertEqual((r["timed_out_cause"], r["rate"], r["allowance_s"]), ("apparatus", "global", 3122.0))
        self.assertIn("rate: global", r["invalid_reason"])


if __name__ == "__main__":
    unittest.main()
