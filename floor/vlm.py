"""floor.vlm: the look skill's box hook (lineage 4+, exam key `vlm`, D61; docs/concepts/vlm-skill.md).

    "hooks": ["floor.vlm:make_hook"]     (stage/vlmspec.py swaps it in, only under the exam key `vlm` with a skill)

LookSupervisor subclasses floor.vla's supervisor (the shared hook chain: floor.escalation -> floor.liberrors ->
floor.vla -> floor.vlm; each is exactly its parent without its own spec key). Without `floor.vlm` in the spec it is
that supervisor exactly. With it ({"base", "base_sha256", "adapter", "adapter_sha256", "config", "serve", "enabled"},
compiled by stage/vlmspec.py from the candidate's trained skill):

- **In front of Jev (inline).** Crystal times every library call (`_timed`: monitor, hold, accept, decide). When the
  library's answer to a question of a `settle.kinds` kind is unsure (floor.escalation.l1_unsure: what L2 on would hand
  to Jev), and the question is enabled (the tuned model beat the base on held-back train shifts) and inline, the look
  skill is asked the same question on the same frames. At p >= `settle.min_p` its answer replaces the library's,
  marked confident, so crystal applies it as the fast layer's and Jev is not asked. Below it, the library's answer
  stands (L2 on: Jev is asked as before; L2 off: the library's unsure answer applies). With L2 off it acts only when
  `settle.l2_off` is "replace_unsure". Its time is added to that call's `l1_ms` entry: the 50 ms p95 gate holds it.
- **Background.** Every `serve.background_every`-th monitor call, after the call, the background questions are asked on
  the same frames and cached with the frame time; nothing waits for them (`look_ms_bg`, not `l1_ms`).
- **Library reads.** `sup.look(question, fresh=False)` -> {"choice", "p", "probs", "age_s"} or None: the cached answer
  (a dict read), or with fresh=True a synchronous ask on the frames of the call in progress (inside the library's own
  timed call). `label` answers are Veil-linted (a hit is dropped).
- **Abstains** (the decision stays the library's; counted): no frames (MuJoCo cells), a question not enabled, a frame
  or question the skill cannot answer (ValueError: no top camera). Never fail the shift.
- **Unavailable** (D76): the skill did not load (`load_error`) or a call failed for any other reason (`unavailable`:
  no server, a dropped connection, a CUDA error, out of GPU memory). The decision then stays the library's for that
  call, and the shift's record says so; stage/lanes.py makes such a cell invalid (apparatus) and retries it, so a VLM
  candidate is never scored on cells that ran without its skill.
- **One look server per box** (D76, spec `floor.vlm.server` {"socket"}, set by stage/vlmspec.py): the episode asks
  the box's look server (floor/lookserve.py: one copy of the model for every lane) instead of loading its own copy;
  it connects when the shift starts (`loaded` true/false in the record, before any decision). Without `server` the
  model is loaded in this process at the first question, as before.

Fail open for the robot, closed for the measurement.

Jane sees "look" as the plan (the decide answer's reflex `look`) and nothing else. hook_results["crystal"]["vlm"]
carries the accounting. Imports without numpy or torch (CI's floor tests): the model comes from floor.vlmnet, lazily.
"""
from __future__ import annotations

import hashlib
import logging
import time

from . import escalation as E
from . import hook as H
from . import vla as V

log = logging.getLogger("jane.floor")

JANE_NAME = "look"            # vlm/key.py JANE_NAME: what Jane sees
FN_KIND = ("monitor", "hold", "accept", "decide")
KIND_SETTLE = {"monitor": "monitor", "hold": "hand", "accept": "accept", "decide": "decide"}   # crystal kind -> settle.kinds
KIND_Q = {"monitor": "monitor", "hold": "hand", "accept": "go_on", "decide": "next"}

_LOOKS: dict = {}             # (base, adapter) -> Look, per process
_LOAD_ERR: dict = {}


def make_hook(spec: dict):
    return LookSupervisor(spec)


def load_look(base: str, adapter: str, adapter_sha256: str, device: str = "cuda", px: int = 256):
    """floor.vlmnet.load (worker `model`), cached per process; tests replace this function. The base and the adapter
    are the dirs the box install unpacked from their sha256-checked tarballs (stage/box.py install_skill): the
    adapter's files sit under adapter/ there, the base snapshot in one subdir (vlmnet.snapshot_dir finds it)."""
    import os  # noqa: PLC0415
    from . import vlmnet  # noqa: PLC0415 - torch only on the box
    if os.path.isdir(os.path.join(adapter, "adapter")):
        adapter = os.path.join(adapter, "adapter")
    return vlmnet.load(base, adapter, device=device, px=px)


def connect_look(server: dict, adapter: str, adapter_sha256: str, px: int = 256):
    """D76: the cell's look skill through the box's look server (floor/lookserve.py), cached per process; tests replace
    this function. Raises floor.lookserve.LookUnavailable when no server answers."""
    from . import lookserve  # noqa: PLC0415 - stdlib only at import
    return lookserve.connect(server, adapter, adapter_sha256, px)


def _lint_ok(text: str) -> bool:
    try:
        from veil.core import lint  # noqa: PLC0415
        return not lint(str(text), where="look label")
    except Exception:  # noqa: BLE001 - no lint, no text
        return False


class LookSupervisor(V.VlaSupervisor):
    def __init__(self, spec: dict):
        super().__init__(spec)
        self.lspec = (spec.get("floor") or {}).get("vlm") or None
        cfg = (self.lspec or {}).get("config") or {}
        st = cfg.get("settle") or {}
        sv = (self.lspec or {}).get("serve") or {}
        self.lcfg = {"kinds": list(st.get("kinds", ["monitor", "hand", "decide", "accept"])),
                     "min_p": float(st.get("min_p", 0.85)), "l2_off": st.get("l2_off", "replace_unsure"),
                     "inline": list(sv.get("inline", [])), "background": list(sv.get("background", [])),
                     "every": max(1, int(sv.get("background_every", 3))),
                     "enabled": set((self.lspec or {}).get("enabled") or []),
                     "cams": list(((cfg.get("model") or {}).get("cams")) or ["top", "wrist_l", "wrist_r"])}
        self.lstats = {"asked": 0, "settled": 0, "unsure": 0, "abstain": 0, "errors": 0, "bg_asked": 0,
                       "lib_reads": 0, "lib_fresh": 0, "filtered": 0,
                       "by_kind": {k: [0, 0] for k in FN_KIND}}   # [asked, settled]
        self.look_ms: list[float] = []
        self.look_ms_bg: list[float] = []
        self.look_cache: dict = {}
        self._look = None
        self._look_err = None
        self._unavail = None       # the first call that failed for a reason other than its input (D76)
        self._n_mon = 0
        self._frames_now = None    # the frames of the library call in progress (for sup.look(fresh=True))

    # ------------------------------------------------------------------ the model
    def _model(self):
        if self._look is not None or self._look_err is not None:
            return self._look
        sp = self.lspec
        key = (sp["base"], sp["adapter"])
        if key in _LOOKS:
            self._look = _LOOKS[key]
        elif key in _LOAD_ERR:
            self._look_err = _LOAD_ERR[key]
        else:
            try:
                px = int(((sp.get("config") or {}).get("model") or {}).get("image_px") or 256)   # as it was trained
                if sp.get("server"):    # D76: the box's look server (one model copy for every lane)
                    self._look = _LOOKS[key] = connect_look(sp["server"], sp["adapter"], sp.get("adapter_sha256", ""), px)
                else:
                    self._look = _LOOKS[key] = load_look(sp["base"], sp["adapter"], sp.get("adapter_sha256", ""), px=px)
            except Exception as e:  # noqa: BLE001 - abstain for the shift, counted
                self._look_err = _LOAD_ERR[key] = f"{type(e).__name__}: {e}"[:300]
                log.warning("look skill load failed: %s", self._look_err)
        return self._look

    def _ctx(self, kind: str, a: tuple) -> dict:
        try:
            from learning.vla.jev import supervisor as S  # noqa: PLC0415 - the lab tree, on the box
            task = S.TASK_TEXT.get(self.task, self.task)
        except Exception:  # noqa: BLE001
            task = ""
        if kind == "monitor" or kind == "hold":   # (frames, sensors, stage)
            return {"task": task, "stage": a[2] if len(a) > 2 else ""}
        if kind == "accept":                      # (wid, reason, sensors, frames, stage)
            return {"task": task, "stage": a[4] if len(a) > 4 else "", "check": a[1] if len(a) > 1 else ""}
        att = a[2] if len(a) > 2 and isinstance(a[2], dict) else {}   # (task, verdict, att, hist, sensors, frames, stage)
        return {"task": task, "stage": a[6] if len(a) > 6 else "", "failure": str(att.get("reason") or "")}

    @staticmethod
    def _frames_of(kind: str, a: tuple):
        i = {"monitor": 0, "hold": 0, "accept": 3, "decide": 5}[kind]
        return a[i] if len(a) > i else None

    def _ask(self, qs: list[tuple[str, dict]], frames: dict, bg: bool = False) -> list[dict] | None:
        """Ask questions on one set of frames; None = abstain (no frames, no model, an error)."""
        if not frames:
            self.lstats["abstain"] += 1
            return None
        m = self._model()
        if m is None:
            self.lstats["abstain"] += 1
            return None
        cams = [c for c in self.lcfg["cams"] if c in frames] or sorted(frames)[:1]
        kw = {"prio": 1} if bg and getattr(m, "remote", False) else {}   # the server answers inline asks first
        t0 = time.perf_counter()
        try:
            out = m.ask_many(qs, {c: frames[c] for c in cams}, cams=cams, **kw)
        except Exception as e:  # noqa: BLE001 - abstain, counted
            self.lstats["errors"] += 1
            if not isinstance(e, ValueError) and self._unavail is None:   # not its input: the skill was not there
                self._unavail = f"{type(e).__name__}: {e}"[:300]
            log.warning("look skill ask failed: %r", e)
            return None
        ms = 1e3 * (time.perf_counter() - t0)
        (self.look_ms_bg if bg else self.look_ms).append(ms)
        for r in out:
            r.setdefault("ms", ms)
        return out

    # ------------------------------------------------------------------ in front of Jev (inline)
    def on_start(self, ctx, bench, stask) -> None:
        super().on_start(ctx, bench, stask)
        if self.lspec is not None and self.lspec.get("server"):   # D76: connect before any decision (logged)
            self._model()

    def _timed(self, fn, *a, **k):
        if self.lspec is None:
            return super()._timed(fn, *a, **k)
        kind = next((x for x in FN_KIND if fn == getattr(self.lib, x, None)), None)
        if kind is not None:
            self._frames_now = self._frames_of(kind, a)
        r = super()._timed(fn, *a, **k)
        if kind is None:
            return r
        try:
            r = self._settle(kind, a, r)
            if kind == "monitor":
                self._n_mon += 1
                if self.lcfg["background"] and self._n_mon % self.lcfg["every"] == 0:
                    self._background(a)
        except Exception as e:  # noqa: BLE001 - fail open: the library's answer as it was
            self.lstats["errors"] += 1
            log.warning("look skill: %r", e)
        return r

    def _settle(self, kind: str, a: tuple, r):
        q = KIND_Q[kind]
        if (KIND_SETTLE[kind] not in self.lcfg["kinds"] or q not in self.lcfg["inline"] or q not in self.lcfg["enabled"]
                or not E.l1_unsure(kind, r)):
            return r
        if not self._l2() and self.lcfg["l2_off"] != "replace_unsure":
            return r
        frames = self._frames_of(kind, a)
        ctx = self._ctx(kind, a)
        qs = [(q, ctx)]   # one question per inline ask: 2B, 3 cams, 1 question p95 37 ms on the lane GPU; 2: 59 ms
        self.lstats["asked"] += 1
        self.lstats["by_kind"][kind][0] += 1
        out = self._ask(qs, frames)
        if out is None:
            return r
        ms = out[0].get("ms", 0.0)
        ms_list = getattr(self, "l1_ms", None)
        if ms_list:   # the inline rule: the question took the library's time plus the look's (the 50 ms gate)
            ms_list[-1] = float(ms_list[-1]) + float(ms)
        a0 = out[0]
        if float(a0.get("p") or 0.0) < self.lcfg["min_p"]:
            self.lstats["unsure"] += 1
            return r
        new = self._answer(kind, a0, out[1] if len(out) > 1 else None, r)
        if new is None:
            return r
        self.lstats["settled"] += 1
        self.lstats["by_kind"][kind][1] += 1
        return new

    @staticmethod
    def _answer(kind: str, a0: dict, hand: dict | None, r) -> dict | None:
        """The look answer in the library's own answer shape, confident."""
        ch, p, probs = a0.get("choice"), float(a0.get("p") or 0.0), dict(a0.get("probs") or {})
        if kind == "monitor":
            if set(probs) != {"CONTINUE", "PAUSE", "ABORT_STAGE"}:
                return None
            hp = (hand or {}).get("probs", {}).get("yes")
            if hp is None:
                hp = r.get("hand") if isinstance(r, dict) and r.get("hand") is not None else probs.get("PAUSE", 0.0)
            return {"probs": probs, "hand": float(hp), "confident": True, "rule": JANE_NAME}
        if kind == "hold":
            return {"hand": float(probs.get("yes", 0.0)), "confident": True, "rule": JANE_NAME}
        if kind == "accept":
            return {"go_on": ch == "GO_ON", "p": float(probs.get("GO_ON", 0.0)), "confident": True, "rule": JANE_NAME}
        if ch not in ("RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", "GIVE_UP"):
            return None
        return {"action": ch, "p": p, "confident": True, "reflex": JANE_NAME}

    # ------------------------------------------------------------------ background + library reads
    def _background(self, a: tuple) -> None:
        frames = self._frames_of("monitor", a)
        qs = [(q, self._ctx("monitor", a)) for q in self.lcfg["background"]
              if q != "label" and (q in self.lcfg["enabled"] or q in ("obstacle",))]
        if not qs:
            return
        self.lstats["bg_asked"] += 1
        out = self._ask(qs, frames, bg=True)
        t = float(getattr(getattr(self, "ex", None), "t", 0.0) or 0.0)
        for (q, _), o in zip(qs, out or []):
            self.look_cache[q] = {"choice": o.get("choice"), "p": o.get("p"), "probs": o.get("probs"), "t": t}

    def look(self, question: str, fresh: bool = False) -> dict | None:
        """For libraries: the look skill's answer to a typed question (vlm/key.py QUESTIONS) about the frames of the
        call in progress (fresh=True: asked now, inside the caller's timed call) or the latest cached one (the
        background questions). None: no skill in this cell, the question is not answered here, or it abstained."""
        if self.lspec is None:
            return None
        try:
            t = float(getattr(getattr(self, "ex", None), "t", 0.0) or 0.0)
            if not fresh:
                self.lstats["lib_reads"] += 1
                c = self.look_cache.get(question)
                return None if c is None else {**c, "age_s": round(max(0.0, t - c["t"]), 3)}
            self.lstats["lib_fresh"] += 1
            if question == "label":
                return self._label()
            if question not in self.lcfg["enabled"]:
                return None
            out = self._ask([(question, {"stage": self._caption(self.ex) if getattr(self, "ex", None) else ""})],
                            self._frames_now or {})
            if not out:
                return None
            o = out[0]
            self.look_cache[question] = {"choice": o.get("choice"), "p": o.get("p"), "probs": o.get("probs"), "t": t}
            return {**self.look_cache[question], "age_s": 0.0}
        except Exception as e:  # noqa: BLE001 - a library read never raises
            self.lstats["errors"] += 1
            if not isinstance(e, ValueError) and self._unavail is None:   # D76: e.g. the server gone mid-shift
                self._unavail = f"{type(e).__name__}: {e}"[:300]
            log.warning("look read: %r", e)
            return None

    def _label(self) -> dict | None:
        m = self._model()
        if m is None or not self._frames_now:
            return None
        text = str(m.label(self._frames_now) or "").strip()
        if not text or not _lint_ok(text):
            self.lstats["filtered"] += 1 if text else 0
            return None
        return {"choice": text[:80], "p": None, "probs": None, "age_s": 0.0}

    # ------------------------------------------------------------------ outputs
    def after_policy(self, ctx, ex, stask) -> dict:
        out = super().after_policy(ctx, ex, stask)
        if self.lspec is None:
            return out
        out["vlm"] = {**self.lstats, "by_kind": {k: list(v) for k, v in self.lstats["by_kind"].items()},
                      "look_ms_p50": H.pct(self.look_ms, 50), "look_ms_p95": H.pct(self.look_ms, 95),
                      "look_ms_bg_p50": H.pct(self.look_ms_bg, 50), "look_ms_bg_p95": H.pct(self.look_ms_bg, 95),
                      "look_ms": [round(x, 2) for x in self.look_ms[:400]], "load_error": self._look_err,
                      "unavailable": self._unavail, "loaded": None if self._look is None and self._look_err is None
                      else self._look is not None, "via": "server" if self.lspec.get("server") else "process",
                      "server_pid": getattr(self._look, "server_pid", None),
                      "adapter": (self.lspec.get("adapter_sha256") or "")[:12], "enabled": sorted(self.lcfg["enabled"])}
        return out


def adapter_sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()
