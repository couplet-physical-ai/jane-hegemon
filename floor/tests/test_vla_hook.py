"""floor/vla.py (D59): the hand skill's box hook. The decide wire (a library's `skill` field kept aside, the answer and
its timing unchanged), the invoke rule (give_up -> a retry carrying the skill, repeat, max_per_shift, a library's own
request), the chunk loop (rows streamed one executor frame at a time, interpolated, `execute` rows a chunk, nothing
clamped; stops on a capacity trip, at max_s, on a still chunk), fail-open abstains (MuJoCo, a load error, an error
mid-skill), the train-cell recording (refused off train; the supervisor's behaviour identical apart from the file),
and the Veil (Jane sees "hand" only). Fakes only: no sim, no GPU, no network."""
from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from floor.tests import fakes  # first: installs the crystal stub when physical-ai-lab is not importable
from floor.tests.fakes import HAVE_NUMPY, HAVE_PIL, FakeGateway, FakeJev, FakeLib, failed_attempt
from floor import escalation as E
from floor import liberrors as LE
from floor import vla as V
from veil.core import lint_obj
from vla import key as VK

np = fakes.np
TRAIN_SEED = 940123
KEY = VK.check_key({"encoder": {"name": "enc", "sha256": "0" * 64}, "record": {"train_cells": True}})


class StopArm:
    def __init__(self):
        self.stops = 0

    def stop(self):
        self.stops += 1


class VBench(fakes.Bench):
    """fakes.Bench + bench.act (the targets land on the next state read: a perfect servo) + arms with stop()."""

    def __init__(self):
        super().__init__()
        self.acts: list = []
        self.arms = {"left": StopArm(), "right": StopArm()}

    def act(self, a):
        a = [float(x) for x in a]
        self.acts.append(a)
        for i, side in enumerate(("left", "right")):
            arm = getattr(self.state, side)
            arm.gripper.position = a[7 * i]
            arm.q = a[7 * i + 1:7 * i + 7]


class VEx(fakes.Ex):
    def __init__(self, hook, ctx, trip_at=None):
        super().__init__(hook, ctx)
        self.n, self.trip_at = 0, trip_at

    def frame(self):
        out = super().frame()
        self.n += 1
        if self.trip_at is not None and self.n >= self.trip_at:
            return {"state": None, "trips": {"left": "capacity: torque"}}
        return out


class FakePolicy:
    cams = ["top", "wrist_l", "wrist_r"]
    px, horizon, execute, action_hz = 96, 16, 5, 15

    def __init__(self, rows=None, fail_at=None):
        self.rows, self.fail_at = rows, fail_at
        self.calls: list = []

    def chunk(self, images, state, instruction):
        self.calls.append({"cams": sorted(images), "shape": tuple(images["top"].shape), "state": list(state),
                           "instruction": instruction})
        if self.fail_at is not None and len(self.calls) >= self.fail_at:
            raise RuntimeError("cuda: out of memory")
        if self.rows is not None:
            return self.rows(len(self.calls), np.asarray(state, dtype=np.float32))
        return np.tile(np.asarray(state, np.float32) + 0.1 * len(self.calls), (16, 1))

    def last_ms(self):
        return 12.0 + len(self.calls)


def config(**kw):
    raw = {"scope": "recovery", "invoke": {"on": ["give_up"], "after_attempt": 2, "max_per_shift": 2,
                                           "goal": "work_order"}, "max_s": 20}
    for k, v in kw.items():
        if isinstance(v, dict):
            raw[k] = {**raw.get(k, {}), **v}
        else:
            raw[k] = v
    return VK.check_config(raw, KEY)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        V._POLICIES.clear()
        V._SHA_OK.clear()
        self.ckpt, self.enc = self.dir / "policy.pt", self.dir / "encoder.npz"
        self.ckpt.write_bytes(b"weights")
        self.enc.write_bytes(b"encoder")

    def tearDown(self):
        V._POLICIES.clear()
        V._SHA_OK.clear()
        self._tmp.cleanup()

    def vla_spec(self, **cfg):
        return {"ckpt": str(self.ckpt), "ckpt_sha256": hashlib.sha256(b"weights").hexdigest(),
                "encoder": str(self.enc), "encoder_sha256": hashlib.sha256(b"encoder").hexdigest(),
                "config": config(**cfg), "chunk": {"horizon": 16, "execute": 5, "action_hz": 15},
                "work_order": None, "goal_text": dict(VK.GOAL_TEXT)}

    def build(self, *, floor=None, jh=None, l2="off", lib=None, seed=fakes.SEED, faults=None, make=V.make_hook,
              trip_at=None, split=None, out=None):
        sp = fakes.spec(out or self.dir / "ep", l2=l2, seed=seed, faults=faults)
        sp["floor"].update(floor or {})
        if split:
            sp["floor"]["split"] = split
        if jh:
            sp["jh"] = jh
        h = make(sp)
        if lib is not None:
            h.lib = lib
        ctx = types.SimpleNamespace(t0=None, video=None, status="", hooks=[h])
        bench = VBench()
        stask = fakes.Routine()
        h.on_start(ctx, bench, stask)
        ex = VEx(h, ctx, trip_at=trip_at)
        bench.ex = ex
        if h.jev is not None:
            h.install_jev(FakeJev())
        if h.rt is not None:
            h.rt.gw = FakeGateway()
        h.before_policy(ctx, ex, stask)
        ctx.t0 = ex.t
        h.active = True
        return h, ctx, ex, bench

    def give_up(self, h, ex, reason="nothing between the fingers after the lift"):
        att = failed_attempt(h, reason=reason)
        return att, h._decide(ex, {"success": False, "reason": reason}, att)


class SkillLib(FakeLib):
    """A library whose decide asks for the skill itself (jl-py's RunSkill rendering)."""

    def __init__(self, goal="place", delay_s=0.0, **kw):
        super().__init__(**kw)
        self.goal, self.delay, self.answers = goal, delay_s, []

    def decide(self, task, verdict, att, history, sensors, frames, stage):
        if self.delay:
            time.sleep(self.delay)
        r = super().decide(task, verdict, att, history, sensors, frames, stage)
        r["skill"] = {"name": "vla", "goal": self.goal}
        self.answers.append(r)
        return r


# ---------------------------------------------------------------------------------------------- the decide wire
class DecideWire(Base):
    def test_no_vla_keys_is_the_escalation_hook(self):
        out = {}
        for make in (E.make_hook, LE.make_hook, V.make_hook):
            h, ctx, ex, bench = self.build(make=make, lib=FakeLib(action="RETRY_STAGE", run=False))
            att, act = self.give_up(h, ex)
            res = h.after_policy(ctx, ex, None)
            self.assertNotIn("vla", res)
            out[make] = json.dumps((act, {k: v for k, v in res.items() if "ms" not in k}), sort_keys=True, default=str)
        self.assertEqual(out[E.make_hook], out[V.make_hook])
        self.assertEqual(out[LE.make_hook], out[V.make_hook])

    def test_library_error_counter_kept(self):
        """floor.vla replaces floor.liberrors under night.library: the library's error counter stays on the record."""
        lib = FakeLib(action="RETRY_STAGE", run=False)
        lib.take_errors = lambda: {"checker_nan": 2}
        h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()}, lib=lib)
        res = h.after_policy(ctx, ex, None)
        self.assertEqual((res["l1_errors"], res["l1_errors_total"]), ({"checker_nan": 2}, 2))

    def test_library_skill_field_kept_aside_answer_unchanged(self):
        lib = SkillLib(goal="place", delay_s=0.02, action="REGRASP", run=False)
        with mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()}, lib=lib)
            att, act = self.give_up(h, ex)
        self.assertEqual(lib.n, 1)                                        # asked once
        self.assertEqual(lib.answers[0]["skill"], {"name": "vla", "goal": "place"})   # the answer itself untouched
        self.assertEqual(act["action"], "REGRASP")                        # the library's own step stands
        self.assertEqual(act["src"], "l1")
        self.assertEqual(act["skill"], {"name": "hand", "goal": "place"})
        self.assertEqual(act["skill_by"], "library")
        self.assertEqual(h.vstats["library_requests"], 1)
        self.assertEqual(len(h.decide_ms), 1)
        self.assertGreaterEqual(h.decide_ms[0], 20.0)                     # the library's time, measured as before
        self.assertLess(h.decide_ms[0], 1000.0)
        # the same decision without the skill key in the spec: identical apart from the skill fields
        V._POLICIES.clear()
        h2, _, ex2, _ = self.build(make=E.make_hook, lib=SkillLib(goal="place", action="REGRASP", run=False))
        _, act2 = self.give_up(h2, ex2)
        self.assertEqual({k: v for k, v in act.items() if k not in ("skill", "skill_by")}, act2)

    def test_give_up_becomes_a_retry_carrying_the_skill(self):
        pol = FakePolicy(rows=lambda n, s: np.tile(s, (16, 1))) if HAVE_NUMPY else FakePolicy()
        with mock.patch.object(V, "load_policy", lambda c, e, d: pol):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()})
            att, act = self.give_up(h, ex)
            self.assertEqual(act["action"], "RETRY_STAGE")
            self.assertTrue(act["given_up"])
            self.assertEqual(act["skill"], {"name": "hand", "goal": "work_order"})
            self.assertEqual(act["skill_by"], "give_up")
            ran = []
            with mock.patch.object(V.VlaSupervisor, "_run_skill", lambda self, ex, goal: ran.append(goal) or {"skill": "hand"}):
                h._back_off(ex)                       # the recovery slot: after the back-off
            self.assertEqual(ran, ["work_order"])
            self.assertEqual(att["skill"], {"skill": "hand"})
            h._back_off(ex)                           # nothing pending any more
            self.assertEqual(ran, ["work_order"])

    def test_max_per_shift(self):
        with mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()), \
                mock.patch.object(V.VlaSupervisor, "_run_skill",
                                  lambda self, ex, goal: self.vstats.__setitem__("invocations", self.vstats["invocations"] + 1) or {}):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec(invoke={"max_per_shift": 1})})
            _, a1 = self.give_up(h, ex)
            h._back_off(ex)
            _, a2 = self.give_up(h, ex)
        self.assertEqual(a1["action"], "RETRY_STAGE")
        self.assertEqual(a2["action"], "GIVE_UP")
        self.assertNotIn("skill", a2)

    def test_repeat_rule(self):
        lib = FakeLib(action="RETRY_STAGE", run=False)
        with mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec(invoke={"on": ["repeat"], "after_attempt": 2})},
                                           lib=lib)
            _, a1 = self.give_up(h, ex)
            self.assertNotIn("skill", a1)
            _, a2 = self.give_up(h, ex)
        self.assertEqual((a2["action"], a2["skill"]["goal"], a2["skill_by"]), ("RETRY_STAGE", "work_order", "repeat"))
        # repeat alone never turns a give-up into a retry
        with mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec(invoke={"on": ["repeat"], "after_attempt": 1})})
            _, a = self.give_up(h, ex)
        self.assertEqual(a["action"], "GIVE_UP")

    def test_mujoco_abstains(self):
        with mock.patch.object(V, "load_policy", lambda c, e, d: self.fail("never loaded on MuJoCo")):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()}, jh={"backend": "mujoco"})
            _, act = self.give_up(h, ex)
            self.assertEqual(act["action"], "GIVE_UP")
            self.assertNotIn("skill", act)
            res = h.after_policy(ctx, ex, None)
        self.assertEqual(res["vla"]["abstains"], 1)
        self.assertEqual(res["vla"]["invocations"], 0)

    def test_load_error_or_bad_sha_abstains(self):
        def boom(c, e, d):
            raise RuntimeError("no GPU")
        with mock.patch.object(V, "load_policy", boom):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()})
            _, act = self.give_up(h, ex)
        self.assertEqual(act["action"], "GIVE_UP")
        self.assertEqual(h.vstats["abstains"], 1)
        V._POLICIES.clear()
        V._SHA_OK.clear()
        self.ckpt.write_bytes(b"other weights")
        with mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()})
            h.vspec["ckpt_sha256"] = hashlib.sha256(b"weights").hexdigest()
            _, act = self.give_up(h, ex)
        self.assertEqual(act["action"], "GIVE_UP")
        self.assertEqual(h.vstats["abstains"], 1)

    def test_scope_attempt_runs_once_after_the_loop(self):
        def loop(self, orig_run, ex, *a, **k):   # the frozen attempt loop, condensed: two failures, then give up
            for _ in range(2):
                att = failed_attempt(self)
                act = self._decide(ex, {"success": False, "reason": att["reason"]}, att)
                att["jev_next"] = act
                if act["action"] == "GIVE_UP":
                    break
                self._back_off(ex)
            return {"success": False}

        ran = []
        with mock.patch.object(E.RepeatFloorSupervisor, "supervised_run", loop, create=True), \
                mock.patch.object(V, "load_policy", lambda c, e, d: FakePolicy()), \
                mock.patch.object(V.VlaSupervisor, "_run_skill", lambda self, ex, goal: ran.append(goal) or {"skill": "hand"}):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec(scope="attempt")})
            v = h.supervised_run(None, ex)
        self.assertEqual(v, {"success": False})
        self.assertEqual(ran, ["work_order"])
        self.assertEqual(h.attempts[0]["jev_next"]["action"], "GIVE_UP")   # the decision itself is untouched
        self.assertEqual(h.attempts[-1]["skill"], {"skill": "hand"})


# ---------------------------------------------------------------------------------------------- the chunk loop
@unittest.skipUnless(HAVE_NUMPY and HAVE_PIL, "needs numpy + PIL")
class ChunkLoop(Base):
    def run_skill(self, pol, trip_at=None, **cfg):
        with mock.patch.object(V, "load_policy", lambda c, e, d: pol):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec(**cfg)}, trip_at=trip_at)
            att, act = self.give_up(h, ex)
            n0 = ex.n
            h._back_off(ex)
            res = h.after_policy(ctx, ex, None)
        return h, ex, bench, att, res, ex.n - n0

    def test_rows_streamed_interpolated_execute_per_chunk_no_clamp(self):
        def rows(n, s):
            if n == 3:
                return np.tile(s, (16, 1))                   # still: finished
            r = np.tile(s, (16, 1)).astype(np.float32)
            for i in range(16):
                r[i, 1:7] += 0.2 * (i + 1)                   # left arm joints
            r[:, 8] = 50.0 if n == 1 else r[:, 8]            # a wild right joint1 target: streamed as given
            return r
        pol = FakePolicy(rows=rows)
        h, ex, bench, att, res, frames = self.run_skill(pol)
        rec = att["skill"]
        self.assertEqual((rec["skill"], rec["goal"], rec["chunks"], rec["end"]), ("hand", "work_order", 3, "done"))
        self.assertEqual(len(bench.acts), 2 * 5 * 2)         # 2 moving chunks x 5 rows x 2 frames (15 Hz rows)
        self.assertEqual(frames, 20)
        a = np.asarray(bench.acts)
        # chunk 1 from the start state (zeros, fingers 0.012): half-way, then the row
        self.assertAlmostEqual(a[0, 1], 0.1, places=5)
        self.assertAlmostEqual(a[1, 1], 0.2, places=5)
        self.assertAlmostEqual(a[1, 8], 50.0, places=4)      # never clamped
        self.assertAlmostEqual(a[0, 8], 25.0, places=4)
        self.assertAlmostEqual(a[9, 1], 1.0, places=5)       # the 5th row; rows 6-16 never executed
        self.assertAlmostEqual(a[0, 0], 0.012, places=6)
        # chunk 2 starts from the last commanded row (the state, here) and reads the new state
        self.assertAlmostEqual(pol.calls[1]["state"][1], 1.0, places=5)
        self.assertEqual(pol.calls[0]["cams"], ["top", "wrist_l", "wrist_r"])
        self.assertEqual(pol.calls[0]["shape"], (96, 96, 3))
        self.assertEqual(pol.calls[0]["instruction"], fakes.TASK_TEXT["P4a"])
        self.assertEqual(bench.arms["left"].stops, 1)
        self.assertEqual(bench.arms["right"].stops, 1)
        v = res["vla"]
        self.assertEqual((v["invocations"], v["chunks"], v["abstains"], v["errors"]), (1, 3, 0, 0))
        self.assertEqual((v["chunk_ms_p50"], rec["ms_p50"]), (14.0, 14.0))

    def test_goal_instruction(self):
        pol = FakePolicy(rows=lambda n, s: np.tile(s, (16, 1)))
        lib = SkillLib(goal="regrasp", action="RETRY_STAGE", run=False)
        with mock.patch.object(V, "load_policy", lambda c, e, d: pol):
            h, ctx, ex, bench = self.build(floor={"vla": self.vla_spec()}, lib=lib)
            att, act = self.give_up(h, ex)
            h._back_off(ex)
        want = VK.instruction(fakes.TASK_TEXT["P4a"], "regrasp")
        self.assertEqual(pol.calls[0]["instruction"], want)
        for g in VK.GOALS:
            self.assertEqual(V.instruction("Put the part in the tray.", g, VK.GOAL_TEXT),
                             VK.instruction("Put the part in the tray.", g))

    def test_stops_on_a_capacity_trip(self):
        pol = FakePolicy()                                 # always moving
        with mock.patch.object(V, "load_policy", lambda c, e, d: pol):
            h2, ctx, ex2, bench2 = self.build(floor={"vla": self.vla_spec()})
            att2, _ = self.give_up(h2, ex2)
            ex2.trip_at = ex2.n + 3
            h2._back_off(ex2)
        self.assertEqual(att2["skill"]["end"], "stopped")
        self.assertEqual(len(bench2.acts), 3)
        self.assertEqual(bench2.arms["left"].stops, 1)

    def test_stops_at_max_s(self):
        pol = FakePolicy()                                 # always moving
        h, ex, bench, att, res, frames = self.run_skill(pol, max_s=2)
        self.assertEqual(att["skill"]["end"], "time")
        self.assertIn(frames, (60, 61))                    # 2 s of 30 Hz frames, robot time
        self.assertAlmostEqual(att["skill"]["s"], 2.0, places=1)

    def test_error_mid_skill_fails_open(self):
        pol = FakePolicy(fail_at=2)
        h, ex, bench, att, res, frames = self.run_skill(pol)
        self.assertEqual(att["skill"]["end"], "error")
        self.assertEqual(att["skill"]["chunks"], 1)
        self.assertEqual(res["vla"]["errors"], 1)
        self.assertEqual(bench.arms["left"].stops, 1)       # the arms still hold

    def test_veil_clean(self):
        pol = FakePolicy(rows=lambda n, s: np.tile(s, (16, 1)) if n > 1 else np.tile(s + 0.05, (16, 1)))
        h, ex, bench, att, res, frames = self.run_skill(pol)
        mine = [e for e in h.events if e["action"] == "hand skill"]
        self.assertEqual(len(mine), 1)
        act = {k: v for k, v in h._last_act.items() if k in ("skill", "skill_by", "action")}
        jane_sees = {"events": mine, "record": att["skill"], "decision": act}
        self.assertEqual(lint_obj(jane_sees), [])
        self.assertIn("hand skill", [e["action"] for e in h.events])
        self.assertEqual(att["skill"]["skill"], "hand")
        self.assertEqual(h.vrecords, [att["skill"]])


# ---------------------------------------------------------------------------------------------- the recording
@unittest.skipUnless(HAVE_NUMPY and HAVE_PIL, "needs numpy + PIL")
class Recording(Base):
    REC = {"vla_record": {"hz": 15, "px": 96, "cams": ["top", "wrist_l", "wrist_r"], "source": "shifts"}}

    def drive(self, h, ctx, ex, n=60):
        for _ in range(n // 2):
            ex.frame()
        att, act = self.give_up(h, ex)
        h._back_off(ex)
        for _ in range(n - n // 2):
            ex.frame()
        return h.after_policy(ctx, ex, None), act

    def test_train_cell_writes_the_episode(self):
        from floor import vlaio

        h, ctx, ex, bench = self.build(floor=self.REC, seed=TRAIN_SEED, split="train")
        res, _ = self.drive(h, ctx, ex)
        info = res["vla"]["record"]
        self.assertEqual((info["status"], info["rows"], info["file"]), ("on", 30, "vla_rec/episode.npz"))
        ep = vlaio.read_episode(self.dir / "ep" / "vla_rec" / "episode.npz")
        self.assertEqual(ep["state"].shape, (30, 14))
        np.testing.assert_array_equal(ep["action"][:-1], ep["state"][1:])
        np.testing.assert_array_equal(ep["action"][-1], ep["state"][-1])
        m = ep["meta"]
        self.assertEqual((m["split"], m["task"], m["seed"], m["hz"], m["px"], m["source"]),
                         ("train", "P4a", TRAIN_SEED, 15, 96, "shifts"))
        self.assertEqual(m["instruction"], fakes.TASK_TEXT["P4a"])
        self.assertEqual(m["scene"], "bench")
        self.assertEqual(m["condition"], "v2:stall_long")
        self.assertEqual(vlaio.decode(ep, "top", 0).shape, (96, 96, 3))
        self.assertAlmostEqual(float(ep["state"][0, 0]), 0.012, places=6)

    def test_refused_off_train(self):
        for split, seed in (("dev", fakes.SEED), ("guard", 961020), ("train", fakes.SEED)):
            h, ctx, ex, bench = self.build(floor=self.REC, seed=seed, split=split, out=self.dir / f"ep-{split}-{seed}")
            res, _ = self.drive(h, ctx, ex)
            self.assertEqual(res["vla"]["record"]["status"], "refused")
            self.assertFalse((self.dir / f"ep-{split}-{seed}" / "vla_rec").exists())

    def test_mujoco_records_nothing(self):
        h, ctx, ex, bench = self.build(floor=self.REC, seed=TRAIN_SEED, split="train", jh={"backend": "mujoco"})
        res, _ = self.drive(h, ctx, ex)
        self.assertEqual(res["vla"]["record"]["status"], "no images")
        self.assertFalse((self.dir / "ep" / "vla_rec").exists())

    def test_behaviour_identical_apart_from_the_file(self):
        """Hard profile (sensing faults on): the escalation hook and the recording hook give the same decisions,
        events, calls, attempts and fault counters; only hook_results["crystal"]["vla"] and the file are new."""
        outs = {}
        for name, make, fl in (("esc", E.make_hook, {}), ("vla", V.make_hook, self.REC)):
            h, ctx, ex, bench = self.build(floor=fl, seed=TRAIN_SEED, split="train", faults=fakes.HARD, make=make,
                                           out=self.dir / name, lib=FakeLib(action="RETRY_STAGE", run=False))
            for _ in range(30):
                ex.frame()
                h._frames()            # a supervisor read every frame (as the monitor does)
            res, act = self.drive(h, ctx, ex)
            res = copy.deepcopy(res)
            res.pop("vla", None)
            outs[name] = json.dumps({"res": {k: v for k, v in res.items() if "ms" not in k}, "act": act,
                                     "events": h.events, "calls": h.calls, "attempts": h.attempts,
                                     "sense": h.faults.sense_stats, "frozen": sorted(h._frozen)},
                                    sort_keys=True, default=str)
        self.assertEqual(outs["esc"], outs["vla"])
        self.assertIn('"jpeg": ', outs["vla"])
        self.assertTrue((self.dir / "vla" / "vla_rec" / "episode.npz").exists())
        self.assertFalse((self.dir / "esc" / "vla_rec").exists())


class RealNetwork(Base):
    """The hook with the real network (floor/vlanet.py, a tiny random checkpoint + the fake encoder asset): the
    runtime API end to end on a fake bench. Needs torch (the box's venv); skipped elsewhere."""

    def setUp(self):
        super().setUp()
        try:
            import torch  # noqa: F401
        except Exception:  # noqa: BLE001
            self.skipTest("no torch")
        from floor import vlanet as N
        from vla import encoder as EN
        from vla.tests.test_net import SMALL, WORDS
        self.enc = self.dir / "enc.pt"
        enc_sha = EN.fake(str(self.enc), WORDS, seed=1)
        torch.manual_seed(0)
        net = N.build(N.default_cfg(**SMALL), N.load_encoder(str(self.enc))).eval()
        norm = {"state": {"center": [0.0] * 14, "scale": [1.0] * 14},
                "action": {"center": [0.0] * 14, "scale": [1.0] * 14}}
        self.ckpt = self.dir / "policy.pt"
        ck_sha = N.save_checkpoint(str(self.ckpt), net, net.state_dict(), norm, enc_sha,
                                   {"horizon": 16, "execute": 5, "action_hz": 15}, {"steps": 0})
        self.shas = (ck_sha, enc_sha)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"

    def test_chunk_loop_with_the_real_policy(self):
        spec = {**self.vla_spec(max_s=3), "ckpt_sha256": self.shas[0], "encoder_sha256": self.shas[1],
                "device": self.device}
        h, ctx, ex, bench = self.build(floor={"vla": spec})
        att, act = self.give_up(h, ex)
        self.assertEqual(act["action"], "RETRY_STAGE")
        h._back_off(ex)
        rec = att["skill"]
        self.assertIn(rec["end"], ("time", "done", "stopped"))
        self.assertGreaterEqual(rec["chunks"], 1)
        self.assertGreater(len(bench.acts), 0)
        self.assertLessEqual(rec["s"], 3.04)
        self.assertTrue(all(len(a) == 14 for a in bench.acts))
        self.assertGreater(rec["ms_p50"], 0.0)
        res = h.after_policy(ctx, ex, None)
        self.assertEqual(res["vla"]["errors"], 0)
        self.assertEqual(res["vla"]["abstains"], 0)
        print(f"real policy on {self.device}: {rec}")


class Imports(unittest.TestCase):
    def test_module_imports_without_numpy_or_torch(self):
        import ast

        src = Path(V.__file__).read_text()
        top = [n for n in ast.parse(src).body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {a.name for n in top for a in n.names} | {getattr(n, "module", None) for n in top}
        self.assertFalse({"numpy", "torch", "PIL"} & names)


if __name__ == "__main__":
    unittest.main()
