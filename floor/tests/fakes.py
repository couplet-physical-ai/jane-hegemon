"""Fakes for the floor tests: no sim, no network, no key.

When physical-ai-lab is importable (PYTHONPATH=~/src/physical-ai-lab:~/src/physical-ai-lab/robots with numpy), the
REAL learning.novel.crystal.CrystalSupervisor is used (its own test module installs a fake lab_autonomy). Otherwise
(CI: no numpy, no physical-ai-lab) a small stub of the same interface stands in, so floor's own logic is still tested.
Set FLOOR_FORCE_STUB=1 to force the stub.
"""
from __future__ import annotations

import os
import sys
import types
from collections import Counter
from pathlib import Path

try:
    import numpy as np  # noqa: F401
    HAVE_NUMPY = True
except Exception:  # noqa: BLE001
    np = None
    HAVE_NUMPY = False

try:
    import PIL  # noqa: F401
    HAVE_PIL = True
except Exception:  # noqa: BLE001
    HAVE_PIL = False

TASK_TEXT = {"P4a": "move the white ceramic ball (densetone) from its sample dish into the alumina boat"}
ACCEPT_TEXT = {
    "ball": ("Its open gripper is lowered around the white ball, ready to close. Its own gripper-camera check says the "
             "ball still sits slightly off the aim after one side-step (`check`), and its program has no further "
             "correction. Decide from the images (mainly the gripper cameras) whether closing the gripper now would "
             "grip the ball.",
             "The ball is between the two finger pads: closing now grips it. Close here.",
             "The ball is not between the pads, or a pad is on top of it, or you cannot see it: stop this attempt as "
             "the program would."),
    "door_open": ("Its last stroke was meant to raise the furnace door fully (`check`).", "The door is up.",
                  "The door hangs down."),
    "door_close": ("Its last stroke was meant to lower the furnace door shut (`check`).", "The door is down.",
                   "A gap remains."),
}


class _Unconfigured:
    timeout_s = 4.0

    def ask(self, state, questions, assets=None):
        return {"ok": False, "error": "not_configured", "latency_ms": 0.0}


class StubCrystal:
    """The parts of CrystalSupervisor (+ JevSupervisor) that floor.hook builds on, condensed from physical-ai-lab
    learning/novel/crystal.py and learning/vla/jev/supervisor.py (L2 decide / accept paths, accounting)."""

    name = "crystal"

    def __init__(self, spec: dict):
        self.spec = spec
        self.ccfg = {"library": "learning.novel.library.r0", "l2": "on", "log_frames": True, **(spec.get("crystal") or {})}
        self.cfg = {"cams": ["top", "wrist_l", "wrist_r"], "period_s": 1 / 3, "give_up_gate": 0.7, "accept_gate": 0.5,
                    "accept_ids": ["door_topup", "T1.recentre_iterate", "B.recentre_iterate"], **(spec.get("jev") or {})}
        self.task = spec.get("task")
        self.out = Path(spec.get("out") or ".")
        self.jev = _Unconfigured() if self.ccfg["l2"] == "on" else None
        self.aj = object() if self.jev is not None else None
        self.ctx = self.stask = self.ex = self.bench = None
        self.calls, self.attempts, self.events = [], [], []
        self.q, self.ev = Counter(), Counter()
        self.stats = {"decisions": 0, "accept_asks": 0, "accepted": 0, "pause_s": 0.0}
        self.active, self.t_first, self.n_logged = False, None, 0
        self.lib = None            # the empty library (r0): decide answers nothing; tests set a FakeLib
        self._pending_reflex, self._skip_back_off = None, False
        self.back_offs = 0

    def _l2(self):
        return self.ccfg["l2"] == "on" and self.jev is not None

    def _caption(self, ex):
        return (ex.capture.overlay or {}).get("caption", "")

    def _log_frames(self, frames, tag):
        if not self.ccfg["log_frames"] or not frames:
            return []
        self.n_logged += 1
        return [f"crystal_frames/{self.n_logged:05d}_{tag}_{c}.jpg" for c in frames]

    def on_start(self, ctx, bench, stask):
        self.ctx, self.bench, self.stask = ctx, bench, stask

    def before_policy(self, ctx, ex, stask):
        self.ex = ex
        return {}

    def on_frame(self, ctx, ex, t):
        if self.t_first is None:
            self.t_first = float(t)
        return None

    def _frames(self):
        names = set(self.bench.cameras.names)
        return {c: self.bench.cameras[c].read(encoding="raw").rgb for c in self.cfg["cams"] if c in names}

    def _sensors(self):
        out = {}
        for sd in ("left", "right"):
            g = getattr(self.bench.state, sd).gripper
            out[f"{sd}_gripper_opening_mm"] = round(2e3 * float(g.position), 1)
            out[f"{sd}_gripper_effort"] = round(float(g.effort), 2)
            out[f"{sd}_gripper_closed_on_object"] = bool(g.grasped)
            out[f"{sd}_arm_moving"] = False
        return out

    def _event(self, ex, action, reason, *, frames, boxes=None, extra=None, t=None):
        self.events.append({"t": ex.t, "action": action, "reason": reason, **(extra or {})})

    def _timed(self, fn, *a, **k):   # crystal.py: every library call goes through it; an error is "no answer"
        try:
            return fn(*a, **k)
        except Exception:  # noqa: BLE001
            return None

    def _monitor(self, ex, t):   # crystal.py's library-first monitor, condensed (no async Jev, nothing applied)
        if self.lib is None:
            return None
        j = self._timed(self.lib.monitor, self._frames(), self._sensors(), self._caption(ex) or "(starting)")
        if j is not None and (j.get("confident") or not self._l2()):
            self.q["monitor:l1"] += 1
            return "l1"
        if self._l2():
            self.q["monitor:l2"] += 1
            return "l2"
        return None

    def _decide(self, ex, verdict, att):
        r = None
        if self.lib is not None:
            frames, sensors, stage = self._frames(), self._sensors(), self._caption(ex)
            r = self._timed(self.lib.decide, self.task, verdict, att, [], sensors, frames, stage)
        if r is not None and (r.get("confident", True) or not self._l2()):   # crystal.py's L1 branch, condensed
            self.stats["decisions"] += 1
            self.q["decide:l1"] += 1
            self.ev["decide:l1"] += 1
            act = {"action": r["action"], "p": r.get("p"), "reflex": r.get("reflex"), "src": "l1"}
            self.calls.append({"kind": "decide", "src": "l1", "t_apply": round(float(ex.t), 3), "ok": True,
                               "failure": att["reason"], "choice": act["action"], "reflex": r.get("reflex"),
                               "latency_ms": 0.02, "log": self._log_frames(frames, "d1"), "sensors": sensors,
                               "stage": stage})
            self._event(ex, act["action"].lower().replace("_", " "), f"L1 reflex {r.get('reflex')}", frames=None,
                        extra={"failure": att["reason"][:160], "src": "l1"})
            if callable(r.get("pre")):
                self._run_reflex(r["pre"], ex, att, "reflex_pre")
            self._pending_reflex = (r.get("run"), att) if callable(r.get("run")) else None
            self._skip_back_off = bool(r.get("skip_back_off"))
            return act
        if not self._l2():
            self.q["decide:l1"] += 1
            self.ev["decide:l1"] += 1
            self.calls.append({"kind": "decide", "src": "l1", "ok": True, "choice": "GIVE_UP"})
            return {"action": "GIVE_UP", "p": None, "reflex": "default:give_up", "src": "l1"}
        self.q["decide:l2"] += 1
        self.ev["decide:l2"] += 1
        self.stats["decisions"] += 1
        self._frames()
        state = {"task": TASK_TEXT.get(self.task), "stage": self._caption(ex), "sensors": self._sensors(),
                 "failure": att["reason"]}
        res = self.jev.ask(state, {"next": {}, "hand": {}}, {})
        ex.settle(max(float(res.get("latency_ms", 0.0)) / 1000.0, 1 / 30))
        rec = {"kind": "decide", "src": "l2", "t_apply": ex.t, "ok": res.get("ok"),
               "latency_ms": res.get("latency_ms", 0.0), "failure": att["reason"]}
        act = {"action": "RETRY_STAGE", "p": None, "why": "jev unavailable: fail open to one retry"}
        if res.get("ok"):
            a = (res.get("answers") or {}).get("next") or {}
            probs = a.get("probabilities") or {}
            ch = a.get("choice") or "RETRY_STAGE"
            p = float(probs.get(ch, a.get("confidence") or 0.0))
            if ch == "GIVE_UP" and p < float(self.cfg["give_up_gate"]):
                rest = {k: float(v) for k, v in probs.items() if k != "GIVE_UP"}
                ch = max(rest, key=rest.get) if rest else "RETRY_STAGE"
                p = rest.get(ch, 0.0)
            act = {"action": ch, "p": round(p, 3), "probs": probs, "hand": None}
            rec.update(choice=ch, probs=probs)
        else:
            rec["error"] = res.get("error")
        self.calls.append(rec)
        act["src"] = "l2"
        return act

    def _run_reflex(self, fn, ex, att, key):
        try:
            out = fn(self, ex)
            att[key] = out if isinstance(out, (dict, str, list, bool, int, float)) or out is None else str(out)
        except Exception as e:  # noqa: BLE001
            att[key] = f"error {e!r}"

    def _back_off(self, ex):
        if self._skip_back_off:
            self._skip_back_off = False
        else:
            self.back_offs += 1
        pr, self._pending_reflex = self._pending_reflex, None
        if pr is not None:
            self._run_reflex(pr[0], ex, pr[1], "reflex_run")

    def _accept(self, wid, reason, sensors=None):
        if wid not in self.cfg["accept_ids"] or self.ex is None:
            return False
        ex = self.ex
        if not self._l2():
            self.q["accept:l1"] += 1
            self.calls.append({"kind": "accept", "src": "l1", "id": wid, "ok": True, "go_on": False})
            return False
        self.q["accept:l2"] += 1
        self.ev["accept:l2"] += 1
        self.stats["accept_asks"] += 1
        res = self.jev.ask({"check": reason}, {"go_on": {}}, {})
        ex.settle(max(float(res.get("latency_ms", 0.0)) / 1000.0, 1 / 30))
        ok, p = False, None
        if res.get("ok"):
            a = (res.get("answers") or {}).get("go_on") or {}
            p = float((a.get("probabilities") or {}).get("GO_ON", 0.0))
            ok = a.get("choice") == "GO_ON" and p >= float(self.cfg["accept_gate"])
        self.calls.append({"kind": "accept", "src": "l2", "id": wid, "ok": res.get("ok"),
                           "latency_ms": res.get("latency_ms", 0.0), "p_go_on": p, "go_on": ok})
        if ok:
            self.stats["accepted"] += 1
        return ok

    def after_policy(self, ctx, ex, stask):
        self.active = False
        q_l2 = sum(v for k, v in self.q.items() if k.endswith(":l2"))
        return {"paradigm": "crystal", "questions": dict(self.q), "events": dict(self.ev), "llm_calls": q_l2,
                "calls": len(self.calls), **self.stats}


def _install_stub() -> None:
    for k in [k for k in sys.modules if k == "learning" or k.startswith("learning.")]:
        del sys.modules[k]
    mods = {}
    for name in ("learning", "learning.novel", "learning.vla", "learning.vla.jev"):
        m = types.ModuleType(name)
        m.__path__ = []
        mods[name] = m
    sup = types.ModuleType("learning.vla.jev.supervisor")
    sup.TASK_TEXT = TASK_TEXT
    sup._ACCEPT_TEXT = ACCEPT_TEXT
    sup.ACCEPT_KIND = {"door_topup": "door", "T1.recentre_iterate": "ball", "B.recentre_iterate": "ball"}

    def accept_kind(wid, reason):
        k = sup.ACCEPT_KIND.get(wid, "door")
        if k == "door":
            return "door_open" if str(reason).lstrip().lower().startswith("open") else "door_close"
        return k

    sup.accept_kind = accept_kind
    cr = types.ModuleType("learning.novel.crystal")
    cr.S, cr.CrystalSupervisor, cr.Library = sup, StubCrystal, object
    mods["learning.vla.jev.supervisor"] = sup
    mods["learning.novel.crystal"] = cr
    mods["learning"].novel, mods["learning"].vla = mods["learning.novel"], mods["learning.vla"]
    mods["learning.novel"].crystal = cr
    mods["learning.vla"].jev = mods["learning.vla.jev"]
    mods["learning.vla.jev"].supervisor = sup
    sys.modules.update(mods)


def _try_real() -> bool:
    if os.environ.get("FLOOR_FORCE_STUB") == "1" or not HAVE_NUMPY:
        return False
    try:
        from learning.vla.jev import test_supervisor  # noqa: F401 - installs the fake lab_autonomy first
        from learning.novel import crystal  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


REAL = _try_real()
if not REAL:
    _install_stub()

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------------------------------- world fakes
class Grip:
    def __init__(self):
        self.position, self.effort, self.grasped = 0.012, 0.5, True


class Arm:
    def __init__(self):
        self.q = [0.0] * 6
        self.dq = np.zeros(6) if HAVE_NUMPY else [0.0] * 6
        self.gripper = Grip()


class _Img:
    """A frame stand-in without numpy (CI): carries the frame index it was read at."""

    def __init__(self, k):
        self.k = k

    def copy(self):
        return _Img(self.k)

    def __eq__(self, o):
        return isinstance(o, _Img) and o.k == self.k


class Cam:
    """Each read returns a frame whose content encodes the sim frame index (so a frozen frame is detectable)."""

    def __init__(self, bench, i):
        self.bench, self.i = bench, i

    def read(self, encoding="raw"):
        ex = self.bench.ex
        k = int(round((ex.t if ex is not None else 0.0) * 30))
        if not HAVE_NUMPY:
            return types.SimpleNamespace(rgb=_Img(k))
        rgb = np.zeros((260, 416, 3), np.uint8)
        rgb[..., 0] = (k * 7 + self.i * 50) % 256
        rgb[:, ::8, 1] = 200  # some edges for blur / JPEG to act on
        rgb[::8, :, 2] = 120
        return types.SimpleNamespace(rgb=rgb)


class Cams(dict):
    @property
    def names(self):
        return list(self)


class Bench:
    def __init__(self):
        self.ex = None
        self.state = types.SimpleNamespace(left=Arm(), right=Arm())
        self.cameras = Cams(top=Cam(self, 0), wrist_l=Cam(self, 1), wrist_r=Cam(self, 2))

    def refresh(self):
        return self.state


class Ex:
    def __init__(self, hook, ctx, caption="carry: ball to the boat"):
        self.t, self.hook, self.ctx = 0.0, hook, ctx
        self.capture = types.SimpleNamespace(overlay={"caption": caption})

    def frame(self):
        self.t += 1 / 30
        self.hook.on_frame(self.ctx, self, self.t)
        return {"state": None, "trips": {}}

    def settle(self, s):
        for _ in range(max(1, int(round(s * 30)))):
            self.frame()


class Routine:
    def __init__(self):
        self.n = 0

    def run(self, ex):
        self.n += 1
        return {"success": True}


class FakeJev:
    """Scripted Jev. decide: (choice, probs) or an error; accept: p_go_on; monitor: CONTINUE; hold: no hand."""

    timeout_s = 4.0

    def __init__(self, decide=("RETRY_STAGE", {"RETRY_STAGE": 0.8, "GIVE_UP": 0.1}), accept_p=0.8, error=None,
                 lat_ms=333.0):
        self.decide, self.accept_p, self.error, self.lat = decide, accept_p, error, lat_ms
        self.n = Counter()
        self.configured = True

    def ask(self, state, questions, assets=None):
        q = set(questions)
        kind = "decide" if "next" in q else "accept" if "go_on" in q else "monitor" if "action" in q else "hold"
        self.n[kind] += 1
        if self.error:
            return {"ok": False, "error": self.error, "latency_ms": self.lat}
        if kind == "decide":
            ch, probs = self.decide
            return {"ok": True, "latency_ms": self.lat, "answers": {"next": {"choice": ch, "probabilities": probs},
                                                                    "hand": {"noul": 0.05}}}
        if kind == "accept":
            p = self.accept_p
            return {"ok": True, "latency_ms": self.lat, "answers": {"go_on": {
                "choice": "GO_ON" if p >= 0.5 else "STOP", "probabilities": {"GO_ON": p, "STOP": 1 - p}}}}
        if kind == "monitor":
            return {"ok": True, "latency_ms": self.lat, "answers": {
                "action": {"choice": "CONTINUE", "probabilities": {"CONTINUE": 0.95}}, "hand": {"noul": 0.05}}}
        return {"ok": True, "latency_ms": self.lat, "answers": {"hand": {"noul": 0.05}}}


class FakeLib:
    """A library whose decide answers every failure with one confident step (the L1 path), with an optional recovery
    `run` (after the back-off), a `pre` motion (before it) and skip_back_off. Records what its reflexes ran."""

    version = "r9"

    def __init__(self, action="RETRY_STAGE", reflex="r9:approach:sweep", confident=True, run=True, pre=False,
                 skip_back_off=False):
        self.action, self.reflex, self.confident = action, reflex, confident
        self.run, self.pre, self.skip = run, pre, skip_back_off
        self.n, self.ran = 0, []

    def decide(self, task, verdict, att, history, sensors, frames, stage):
        self.n += 1
        n = att.get("n")
        r = {"action": self.action, "reflex": self.reflex, "confident": self.confident}
        if self.run:
            r["run"] = lambda sup, ex, n=n: self.ran.append(("run", n)) or {"plan": "sweep"}
        if self.pre:
            r["pre"] = lambda sup, ex, n=n: self.ran.append(("pre", n)) or {"plan": "lift"}
        if self.skip:
            r["skip_back_off"] = True
        return r

    # the rest of the Library interface: no answer
    def monitor(self, frames, sensors, stage):
        return None

    def hold(self, frames, sensors, stage):
        return None

    def accept(self, wid, reason, sensors, frames, stage):
        return None

    def default_decide(self, task, verdict, att):
        return {"action": "GIVE_UP", "reflex": "default:give_up"}


class FakeGateway:
    """Stands in for floor.realtime.Gateway: records every request; replies with `reply` (or fails with `error`)."""

    effort_param = "reasoning_effort"

    def __init__(self, reply='{"action": "REGRASP", "why": "the ball sits on the bench beside the dish"}',
                 error=None, lat_ms=6400.0, usd=0.042):
        self.reply, self.error, self.lat, self.usd = reply, error, lat_ms, usd
        self.requests: list[dict] = []

    def ask(self, system, text, images, *, timeout_s=45.0, max_tokens=8000):
        self.requests.append({"system": system, "text": text, "images": images, "timeout_s": timeout_s})
        if self.error:
            return {"ok": False, "error": self.error, "latency_ms": self.lat, "usd": 0.0}
        return {"ok": True, "text": self.reply, "latency_ms": self.lat, "usd": self.usd, "usd_source": "header",
                "usage": {"prompt_tokens": 5000, "completion_tokens": 300, "total_tokens": 5300},
                "effort_param": self.effort_param}


SETTINGS = {"escalate_below": 0.55, "on_give_up": True, "on_error": True, "accept_band": [0.35, 0.65],
            "max_calls_per_shift": 6, "timeout_s": 45, "max_images": 3, "image_side": 512, "max_tokens": 8000}
HARD = {"l2": {"latency_ms": {"p50": 120, "p95": 210, "floor": 96, "tail_p": 0.08, "tail_ms": [400, 1500]},
               "outage": {"rate_per_min": 1.0, "dur_s": [0.8, 1.2]}, "r429": {"rate_per_min": 0.5, "burst": [1, 3]}},
        "sense": {"jpeg_q": [35, 60], "blur_px": [0.5, 1.2], "freeze_p_per_s": 0.02, "freeze_s": [0.5, 1.5],
                  "grip_noise_mm": 0.6, "grip_bias_mm": 1.0, "effort_noise": 0.05}}
REG = {"l2": {"latency_ms": {"p50": 120, "p95": 210, "floor": 96, "tail_p": 0.0, "tail_ms": [400, 1500]},
              "outage": {"rate_per_min": 0.0, "dur_s": [0.8, 1.2]}, "r429": {"rate_per_min": 0.0, "burst": [1, 3]}},
       "sense": {"jpeg_q": None, "blur_px": None, "freeze_p_per_s": 0.0, "freeze_s": [0.5, 1.5],
                 "grip_noise_mm": 0.0, "grip_bias_mm": 0.0, "effort_noise": 0.0}}
SCENARIO = "P4a/v2:stall_long/hard"
SEED = 960001  # dev block (never 900000-959999 in tests)


def spec(out, *, l2="on", rt_on=True, faults=None, settings=None, seed=SEED, scenario=SCENARIO,
         shift_id="lane3/dev-on/cell-0007"):
    return {"task": "P4a", "seed": seed, "out": str(out), "policy": "scripted", "hooks": ["floor.hook:make_hook"],
            "jev": {"mode": "jev", "period_s": 0.2},
            "crystal": {"library": "learning.novel.library.r0", "l2": l2, "log_frames": True, "log_side": 64},
            "floor": {"scenario": scenario, "profile": scenario.rsplit("/", 1)[-1], "cell_seed": seed,
                      "realtime": {"on": rt_on, "settings": {"escalation": dict(settings or SETTINGS)}},
                      "faults": REG if faults is None else faults, "split": "dev", "phase": "dev-on",
                      "shift_id": shift_id}}


def build(out, *, jev=None, gateway=None, caption="carry: ball to the boat", make=None, lib=None, **kw):
    """-> (hook, ctx, ex, bench). Policy clock started, Jev (fake) wrapped with the cell's faults, gateway faked.
    `make`: the hook factory (default floor.hook.make_hook; floor.escalation.make_hook for lineage 3+).
    `lib`: a library object (FakeLib) in place of the empty r0."""
    from floor import hook as H

    h = (make or H.make_hook)(spec(out, **kw))
    if lib is not None:
        h.lib = lib
    ctx = types.SimpleNamespace(t0=None, video=None, status="", hooks=[h])
    bench = Bench()
    stask = Routine()
    h.on_start(ctx, bench, stask)
    ex = Ex(h, ctx, caption=caption)
    bench.ex = ex
    if h.jev is not None:
        h.install_jev(jev or FakeJev())
    if h.rt is not None:
        h.rt.gw = gateway or FakeGateway()
    h.before_policy(ctx, ex, stask)
    ctx.t0 = ex.t
    h.active = True
    return h, ctx, ex, bench


def failed_attempt(h, reason="withheld:T1.retry_after_pick_fail: nothing between the fingers after the lift"):
    att = {"n": len(h.attempts) + 1, "t0": 0.0, "t1": 1.0, "success": False, "reason": reason,
           "withheld_fired": [{"id": "T1.retry_after_pick_fail", "reason": reason}]}
    h.attempts.append(att)
    return att
