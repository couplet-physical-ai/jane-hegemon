"""floor.hook: the box-side runtime hook for one cell (pack/CONTRACT.md, "Episode spec additions").

    "hooks": ["floor.hook:make_hook"],
    "jev": {"mode": "jev"},
    "crystal": {"library": "<pkg>.library.r2", "l2": "on" | "off", "log_frames": true, ...},
    "floor": {"scenario": "P4a/v2:stall_long/hard", "profile": "hard", "cell_seed": 960001,
              "realtime": {"on": true, "settings": {...jane/settings.json...}, "jane_dir": optional candidate dir},
              "faults": {...compiled profile, floor/faults.py...}, "split": "dev", "phase": "dev-on",
              "shift_id": "<opaque>"}

FloorSupervisor subclasses learning.novel.crystal.CrystalSupervisor (L1 library first, Jev when L1 is not confident)
and adds, without touching the robot, the sim or their models:

- seeded L2 path faults on every Jev call (sync `self.jev.ask` and the async monitor client `self.aj`): drawn latency
  replaces the measured one (the robot waits the drawn latency), outage windows and 429 bursts skip the real call;
- hard-profile sensing faults on what the supervisor hands to L1 / L2 (`_frames()`, `_sensors()`);
- Jane realtime (Opus 5.5 `high`, floor/realtime.py) after Jev on a decision point (Jev gave up, Jev's p below
  `escalate_below`, Jev errored or was out) and on an inline accept (Jev's p_go_on inside `accept_band`); never on
  the monitor. Every Jane-facing byte is scrubbed and linted (veil.core); a violation skips Jane (fail closed) and
  Jev's answer stands. Jane errors / timeouts fail open to Jev's answer. The robot waits Jane's wall latency.

With crystal.l2 = "off" nothing calls Jev or Jane and nothing is injected on L2 (sensing faults still apply: they
are the world). Results: hook_results["crystal"] (CrystalSupervisor's accounting; llm_calls counts Jev + Jane, both
also reported apart) and hook_results["floor"] (a companion reporter registered in on_start).
"""
from __future__ import annotations

import logging

from learning.novel import crystal as C
from veil.core import scrub_text

from . import faults as F
from . import realtime as R

S = C.S
log = logging.getLogger("jane.floor")

# other owners' seed blocks (pack/CONTRACT.md): bake-off held-outs, the validation pool, proof
RESERVED_SEEDS = ((900000, 929999), (930000, 930999), (950000, 959999))


def make_hook(spec: dict):
    return FloorSupervisor(spec)


def check_seed(seed) -> None:
    try:
        s = int(seed)
    except (TypeError, ValueError):
        return
    for lo, hi in RESERVED_SEEDS:
        if lo <= s <= hi:
            raise ValueError(f"floor: seed {s} lies in a reserved block {lo}-{hi}; refusing to run")


def pct(xs: list, q: float):
    """numpy-style linear percentile (stdlib)."""
    v = sorted(float(x) for x in xs)
    if not v:
        return None
    k = (len(v) - 1) * q / 100.0
    i = int(k)
    j = min(i + 1, len(v) - 1)
    return round(v[i] + (v[j] - v[i]) * (k - i), 1)


class _FloorReport:
    """Companion hook so the episode row carries hook_results["floor"] next to hook_results["crystal"]."""

    name = "floor"

    def __init__(self, sup: "FloorSupervisor"):
        self.sup = sup

    def after_policy(self, ctx, ex, stask) -> dict:
        return self.sup.floor_summary(ex)


class FloorSupervisor(C.CrystalSupervisor):
    name = "crystal"  # mine.py / score.py read hook_results["crystal"]

    def __init__(self, spec: dict):
        f = dict(spec.get("floor") or {})
        check_seed(spec.get("seed"))
        check_seed(f.get("cell_seed"))
        self.fcfg = f
        self.faults = F.Faults(f.get("scenario") or "", f.get("cell_seed", spec.get("seed")), f.get("faults"))
        self._frozen: dict = {}
        self._warned: set = set()
        self._fcache: tuple | None = None   # (policy time, faulted frames): one fault pass per sim instant
        # the bench cameras' sensor model (veil/camera.py, leak R3): on unless the spec turns it off explicitly
        self.camera_model = (f.get("camera") or {}).get("model", "usb-v1") if isinstance(f.get("camera", {}), dict) else None
        self._cam_key = f"{f.get('scenario') or ''}|{f.get('cell_seed', spec.get('seed'))}"
        self.floor_out = None
        super().__init__(spec)
        rt = f.get("realtime") or {}
        self.rt = None
        if rt.get("on") and self.ccfg["l2"] == "on":
            settings = rt.get("settings") or {}
            self.rt = R.Realtime(settings, jane_dir=rt.get("jane_dir") or settings.get("jane_dir"))
        self.work_order = R.work_order_id(f.get("shift_id"))
        self.reporter = _FloorReport(self)
        self.jane_records: list[dict] = []
        self.install_jev(self.jev)

    # ------------------------------------------------------------------ L2 path faults
    def install_jev(self, inner) -> None:
        """Wrap a Jev client (the real one, or a test fake) with this cell's faults; also rebuilds the async client.
        None (L2 off) stays None: nothing to call, nothing to inject."""
        if inner is None or isinstance(inner, F.FaultyJev):
            if inner is None:
                self.jev = self.aj = None
            return
        self.jev = F.FaultyJev(inner, self.faults, self._t_rel)
        self.aj = F.FaultyAsyncJev(self.jev)

    def _t_rel(self, t=None) -> float:
        """Policy time (sim s since the policy clock started): the clock every fault window is defined on."""
        if t is None:
            t = float(self.ex.t) if self.ex is not None else 0.0
        t0 = getattr(self.ctx, "t0", None) if self.ctx is not None else None
        if t0 is None:
            t0 = self.t_first or 0.0
        return float(t) - float(t0)

    # ------------------------------------------------------------------ sensing faults
    def on_frame(self, ctx, ex, t):
        if self.active and self.faults.sense_on:
            try:
                self._freeze_capture(float(t))
            except Exception as e:  # noqa: BLE001 - a fault layer never stops the robot
                log.debug("freeze capture: %r", e)
        return super().on_frame(ctx, ex, t)

    def _freeze_capture(self, t: float) -> None:
        """At the first frame of a freeze window, keep that camera's frame: the supervisor sees it until the window ends."""
        tr = self._t_rel(t)
        names = set(self.bench.cameras.names)
        for c in self.cfg["cams"]:
            w = self.faults.freeze(c, tr)
            if w is None:
                self._frozen.pop(c, None)
            elif c in names and (self._frozen.get(c) or (None,))[0] != w[0]:
                rgb = self.bench.cameras[c].read(encoding="raw").rgb
                rgb = self._camera({c: rgb}, tr).get(c, rgb)  # the frozen frame went through the same camera
                self._frozen[c] = (w[0], getattr(rgb, "copy", lambda: rgb)(), w[1])

    def _camera(self, frames: dict, tr: float) -> dict:
        """The sensor model on raw frames (before any sensing fault): one consistent camera for every consumer."""
        if not self.camera_model or not frames:
            return frames
        from veil.camera import apply as cam_apply  # noqa: PLC0415 - numpy/PIL only on the box

        idx = int(round(tr * 30))
        out = {}
        for c, rgb in frames.items():
            try:
                out[c] = cam_apply(rgb, c, self._cam_key, idx)
            except Exception as e:  # noqa: BLE001 - the frame passes through, reported once
                if ("cam", c) not in self._warned:
                    self._warned.add(("cam", c))
                    log.warning("camera model on %s failed: %r", c, e)
                out[c] = rgb
        return out

    def _frames(self) -> dict:
        tr = self._t_rel()
        if self._fcache is not None and self._fcache[0] == tr:  # L1 and L2 read the same instant twice per tick
            return dict(self._fcache[1])
        frames = self._camera(super()._frames(), tr)
        if not self.faults.sense_on or not frames:
            self._fcache = (tr, frames)
            return dict(frames)
        out = {}
        for c, rgb in frames.items():
            t_img = tr
            w = self.faults.freeze(c, tr)
            if w is not None:
                fz = self._frozen.get(c)
                if fz is None or fz[0] != w[0]:  # the window began before a frame could be kept: freeze from here
                    fz = self._frozen[c] = (w[0], rgb, w[1])
                rgb, t_img = fz[1], fz[2]  # the same stale frame, the same artefacts
                self.faults.sense_stats["freeze"] += 1
            try:
                out[c] = self.faults.frame(c, rgb, t_img)
            except Exception as e:  # noqa: BLE001 - reported once per camera, the frame passes through
                if c not in self._warned:
                    self._warned.add(c)
                    log.warning("sensing fault on %s failed: %r", c, e)
                out[c] = rgb
        self._fcache = (tr, out)
        return dict(out)

    def _sensors(self) -> dict:
        s = super()._sensors()
        return self.faults.sensors(s, self._t_rel()) if self.faults.sense_on else s

    # ------------------------------------------------------------------ Jane realtime: decision point
    def _decide(self, ex, verdict: dict, att: dict) -> dict:
        n0 = len(self.calls)
        act = super()._decide(ex, verdict, att)
        if self.rt is None or act.get("src") != "l2" or not self._l2():
            return act
        rec = self.calls[-1] if len(self.calls) > n0 else {}
        ok = bool(rec.get("ok"))
        jev = {"ok": ok, "action": act.get("action") if ok else None, "p": act.get("p") if ok else None,
               "probs": act.get("probs") or rec.get("probs"), "confidence": act.get("p") if ok else None,
               "hand": act.get("hand"), "error": rec.get("error")}
        why = R.decide_trigger(self.rt.s, ok, act.get("action"), act.get("p"))
        if why is None:
            return act
        return self._jane_decide(ex, att, act, jev, why)

    def _jane_decide(self, ex, att: dict, act: dict, jev: dict, why: str) -> dict:
        frames, sensors, stage = self._frames(), self._touch_keys(ex, self._sensors()), scrub_text(self._caption(ex))
        images = self._images(frames)
        try:
            text = R.decide_message(work_order=self.work_order, task=self.task,
                                    task_text=S.TASK_TEXT.get(self.task, self.task), elapsed_s=self._t_rel(),
                                    stage=stage, failure=scrub_text(att.get("reason") or ""),
                                    history=R.history_rows(self.attempts[:-1]), sensors=sensors, jev=jev, reason=why,
                                    cams=[c for c, _ in images])
        except Exception as e:  # noqa: BLE001 - fail open to Jev
            log.warning("jane decide message failed: %r", e)
            return act
        res = self._ask_jane(ex, text, images, R.DECIDE_ACTIONS, "decide")
        rec = self._jane_record(ex, "decide", res, frames, sensors, stage, trigger=why,
                                jev={k: jev.get(k) for k in ("ok", "action", "p", "error")},
                                failure=scrub_text(str(att.get("reason") or ""))[:300])
        if not res.get("ok"):
            return act
        rec["choice"] = res["action"]
        self._event(ex, res["action"].lower().replace("_", " "), "Jane: " + (res.get("why") or "")[:120], frames=None,
                    extra={"src": "l2j", "jev": jev.get("action"), "failure": str(att.get("reason") or "")[:160]})
        return {**act, "action": res["action"], "p": None, "src": "l2j", "why": res.get("why"),
                "jev": {"action": act.get("action"), "p": act.get("p")}}

    # ------------------------------------------------------------------ Jane realtime: inline accept
    def _accept(self, wid: str, reason: str, sensors: dict | None = None) -> bool:
        n0, q0 = len(self.calls), self.q["accept:l2"]
        ok = super()._accept(wid, reason, sensors)
        if self.rt is None or self.ex is None or self.q["accept:l2"] == q0 or len(self.calls) <= n0:
            return ok
        rec = self.calls[-1]
        p = rec.get("p_go_on")
        why = R.accept_trigger(self.rt.s, bool(rec.get("ok")), p)
        if why is None:
            return ok
        ex = self.ex
        frames, stage = self._frames(), scrub_text(self._caption(ex))
        sens = self._touch_keys(ex, {**self._sensors(), **(sensors or {})})
        images = self._images(frames)
        jev = {"action": "GO_ON" if ok else "STOP", "p": p}
        try:
            text = R.accept_message(work_order=self.work_order, task=self.task,
                                    task_text=S.TASK_TEXT.get(self.task, self.task), elapsed_s=self._t_rel(),
                                    stage=stage, check=scrub_text(str(reason or "")[:200]),
                                    question=S._ACCEPT_TEXT[S.accept_kind(wid, reason)], sensors=sens, jev=jev,
                                    cams=[c for c, _ in images])
        except Exception as e:  # noqa: BLE001
            log.warning("jane accept message failed: %r", e)
            return ok
        res = self._ask_jane(ex, text, images, R.ACCEPT_ACTIONS, "accept")
        out = self._jane_record(ex, "accept", res, frames, sens, stage, trigger=why, jev=jev, id=wid,
                                check=scrub_text(str(reason or "")[:200]))
        if not res.get("ok"):
            return ok
        go = res["action"] == "GO_ON"
        out["go_on"] = go
        if go != ok:
            self.stats["accepted"] = self.stats.get("accepted", 0) + (1 if go else -1)
        self._event(ex, "go on" if go else "stop", "Jane: " + (res.get("why") or "")[:120], frames=None,
                    extra={"src": "l2j", "jev_p": p})
        return go

    # ------------------------------------------------------------------ Jane plumbing
    def _touch_keys(self, ex, sensors: dict) -> dict:
        """Exam key touch_record (floor/touch.py): Jane's realtime calls also carry the latest touch move per arm
        (`<arm>_last_touch`: the move, whether it finished, seconds since, its physics block). Nothing otherwise."""
        t = getattr(self, "touch", None)
        if t is None or not getattr(t, "last", None):
            return sensors
        try:
            from floor.touch import last_touch_keys  # noqa: PLC0415
            return {**sensors, **last_touch_keys(t, float(ex.t))}
        except Exception:  # noqa: BLE001 - the sensors as they were
            return sensors

    def _images(self, frames: dict) -> list:
        try:
            return R.encode_images(frames, int(self.rt.s["image_side"]), int(self.rt.s["max_images"]))
        except Exception as e:  # noqa: BLE001 - text-only beats no help
            if "images" not in self._warned:
                self._warned.add("images")
                log.warning("jane images failed: %r", e)
            return []

    def _ask_jane(self, ex, text: str, images: list, allowed, moment: str) -> dict:
        try:
            res = self.rt.ask(text, images, allowed, moment=moment)
        except Exception as e:  # noqa: BLE001 - fail open (the Veil check raised or anything else)
            log.warning("jane %s failed: %r", moment, e)
            res = {"sent": False, "ok": False, "error": f"{type(e).__name__}", "latency_ms": 0.0, "usd": 0.0,
                   "skipped": "error"}
        if res.get("sent"):
            self.q[f"{moment}:l2j"] += 1
            # latency-faithful: the robot holds while Jane thinks, exactly like a Jev decide
            ex.settle(max(float(res.get("latency_ms") or 0.0) / 1000.0, 1 / 30))
        res["_text"] = text if res.get("sent") else None
        return res

    def _jane_record(self, ex, kind: str, res: dict, frames: dict, sensors: dict, stage: str, **extra) -> dict:
        rec = {"kind": kind, "src": "l2j", "t_apply": round(float(ex.t), 3), "ok": bool(res.get("ok")),
               "sent": bool(res.get("sent")), "latency_ms": round(float(res.get("latency_ms") or 0.0), 1),
               "usd": round(float(res.get("usd") or 0.0), 6), "usd_source": res.get("usd_source"),
               "usage": res.get("usage"), "choice": res.get("action"), "why": res.get("why"),
               "parsed": res.get("parsed"), "stage": stage, "sensors": sensors, **extra}
        if res.get("skipped"):  # the words of a Veil hit stay in hook_results["floor"], never in the call log
            rec["skipped"] = res["skipped"]
        if res.get("error"):
            rec["error"] = str(res["error"])[:300]
        if res.get("sent"):
            rec["prompt"] = res.get("_text")
            rec["log"] = self._log_frames(frames, "j" + kind[0])  # what Jane saw, for the night's mining
        self.calls.append(rec)
        self.jane_records.append(rec)
        return rec

    # ------------------------------------------------------------------ outputs
    def on_start(self, ctx, bench, stask) -> None:
        super().on_start(ctx, bench, stask)
        hooks = getattr(ctx, "hooks", None)
        if isinstance(hooks, list) and not any(h is self.reporter for h in hooks):
            hooks.append(self.reporter)

    def after_policy(self, ctx, ex, stask) -> dict:
        out = super().after_policy(ctx, ex, stask)
        n_jane = self.rt.n_calls if self.rt is not None else 0
        out["llm_calls_jev"] = int(out.get("llm_calls") or 0)
        out["llm_calls_jane"] = n_jane
        out["llm_calls"] = out["llm_calls_jev"] + n_jane
        out["floor"] = self.floor_summary(ex)
        return out

    def floor_summary(self, ex=None) -> dict:
        if self.floor_out is not None:
            return self.floor_out
        rt = self.rt
        ms = [r["latency_ms"] for r in self.jane_records if r.get("sent")]
        t_end = self._t_rel(float(ex.t)) if ex is not None else None
        applied = dict(self.faults.sense_stats)
        if t_end is not None and self.faults.l2_on and self.jev is not None:
            o, r = self.faults.l2["outage"], self.faults.l2["r429"]
            applied["outage_windows"] = self.faults.windows_until(
                "outage", float(o.get("rate_per_min") or 0) / 60.0, o.get("dur_s"), t_end)[:50]
            applied["r429_windows"] = self.faults.windows_until(
                "r429", float(r.get("rate_per_min") or 0) / 60.0, r.get("burst"), t_end)[:50]
        out = {"work_order": self.work_order, "profile": self.fcfg.get("profile"), "fault_digest": self.faults.digest,
               "l2": self.ccfg["l2"], "realtime_on": rt is not None,
               "realtime_calls": rt.n_calls if rt else 0,
               "realtime_ok": sum(1 for r in self.jane_records if r.get("ok")),
               "realtime_by_kind": {k: sum(1 for r in self.jane_records if r.get("sent") and r["kind"] == k)
                                    for k in ("decide", "accept")},
               "realtime_ms_p50": pct(ms, 50), "realtime_ms_p95": pct(ms, 95),
               "realtime_usd": round(rt.usd, 6) if rt else 0.0,
               "realtime_skipped": dict(rt.skips) if rt else {},
               "realtime_effort_param": rt.gw.effort_param if rt else None,
               "realtime_notes_error": rt.system_error if rt else None,
               "jev_injected": dict(self.faults.stats), "jev_real_errors": dict(self.faults.real),
               "faults_applied": applied,
               "veil_violations": len(rt.violations) if rt else 0,
               "veil_violation_words": sorted({w for v in (rt.violations if rt else []) for w in v["words"]})}
        if ex is not None:
            self.floor_out = out
        return out
