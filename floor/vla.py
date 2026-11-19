"""floor.vla: the hand skill's box hook (lineage 4+, exam key `vla`, D59; docs/concepts/vla-skill.md).

    "hooks": ["floor.vla:make_hook"]     (stage/vlaspec.py swaps it in, only under the exam key `vla`)

VlaSupervisor subclasses floor.liberrors' supervisor (floor.escalation's, plus the library error counter, which adds
nothing for a library without take_errors). Without `floor.vla_record` and `floor.vla` in the spec it is that
supervisor exactly. It adds two things, each driven by one spec key (compiled by stage/vlaspec.py):

`floor.vla_record` = {"hz": 15, "px": 96, "cams": [...], "source": "shifts"}: train cells only (refused unless
floor.split is "train" and the seed is a train seed). At every `30 / hz`-th executor frame of the policy clock it reads
the cameras through the same path Jane's and Jev's frames take (`_frames()`: the camera model, then the profile's
sensing faults; its fault counters are left as they were) and the bench14 joint state (`refresh()`, a read), and at
the end writes `vla_rec/episode.npz` (floor.vlaio) in the cell's output dir: action[k] = state[k+1]. Camera and state
reads only: no extra steps, nothing commanded. MuJoCo cells have no images: nothing is recorded there.

`floor.vla` = {"ckpt", "ckpt_sha256", "encoder", "encoder_sha256", "config", "chunk", "work_order", "goal_text"}
(+ optional "device", default "cuda"):
- the library's decide answer is read where crystal times it (`_timed`): a `skill` field ({"name": "vla", "goal"})
  is kept aside and the answer goes on unchanged (so `l1_ms` and the decision gate are the library's alone);
- after the final decision (L1, Jev, Jane or the default) the config's `invoke` rule applies: `give_up` -> the
  decision becomes RETRY_STAGE carrying the skill; `repeat` -> at attempt >= after_attempt the retry carries it; at
  most `max_per_shift` invocations; a library's own request (its answer was the one taken) is honoured whatever the
  rule says and counts like any other;
- `scope: recovery`: the skill runs in crystal's recovery slot (after the back-off and any pending recovery code,
  right before the next attempt). `scope: attempt`: once, after the attempt loop ended without success;
- the skill: floor.vlanet.load_policy(ckpt, encoder, "cuda") (cached per process, the checkpoint checked against its
  sha256 once). Per chunk: cameras (the same path) + state, `chunk()`, then the first `execute` rows streamed with
  `bench.act` + `ex.frame()`, one executor frame at a time, linearly interpolated from the last commanded target to
  each row (the learning.eval vla_client recipe). It ends on a capacity trip (the executor's own monitor, the only
  safety: no clamps, bounds or rate limits here), at `max_s` of robot time, or when a chunk is still (every row within
  1 mm finger / 0.01 rad of the current state). Then both arms hold (`arm.stop()`, as the executor stops an arm) and
  the routine's next attempt starts with its own park + observe;
- MuJoCo cells (no camera images) and any load error: abstain, the decision stays as it was (fail open). An error
  while the skill moves ends it ("error"); the retry goes on as a plain retry.

Jane sees only "the hand skill": the decision's `skill` {"name": "hand", "goal"}, the attempt's record {"skill":
"hand", "goal", "chunks", "ms_p50", "ms_p95", "s", "end"} and one event "hand skill". hook_results["crystal"]["vla"]
carries the accounting (invocations, chunks, chunk and decide ms p50/p95, abstains, the recording).

Imports without numpy or torch (CI's floor tests): both are imported lazily.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

from . import hook as H
from . import liberrors as LE

log = logging.getLogger("jane.floor")

JANE_NAME = "hand"           # vla/key.py JANE_NAME: what Jane sees
WIRE_NAME = "vla"            # vla/key.py SKILL_NAME: the skill's id on the decide wire
GOALS = ("work_order", "regrasp", "reorient", "place")
FINGER_IDX = (0, 7)          # bench14: per arm finger_joint1 first, then joint1..6; left then right
STILL_FINGER_M = 0.001
STILL_JOINT_RAD = 0.01
EXECUTOR_HZ = 30
TRAIN_SEEDS = (940100, 940999)   # the train split's seeds: nothing else is ever recorded
REC_DIR = "vla_rec"

_POLICIES: dict = {}         # (ckpt, encoder) -> Policy, per process
_SHA_OK: set = set()


def make_hook(spec: dict):
    return VlaSupervisor(spec)


def _np():
    import numpy as np  # noqa: PLC0415
    return np


def load_policy(ckpt: str, encoder: str, device: str = "cuda"):
    """floor.vlanet.load_policy (worker `model`); tests replace this function."""
    from . import vlanet  # noqa: PLC0415 - torch only on the box
    return vlanet.load_policy(ckpt, encoder, device)


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def instruction(work_order: str, goal: str, goal_text: dict | None) -> str:
    """vla.key.instruction with the goal phrases carried in the spec (the box bundle has floor/, not vla/)."""
    pre = (goal_text or {}).get(goal) or ""
    return f"{pre} {work_order}".strip() if pre else work_order


def still(rows, state, finger_m: float = STILL_FINGER_M, joint_rad: float = STILL_JOINT_RAD) -> bool:
    """Every row of the chunk within `finger_m` (fingers) / `joint_rad` (joints) of the current state: finished."""
    np = _np()
    d = np.abs(np.asarray(rows, dtype=np.float64) - np.asarray(state, dtype=np.float64)[None, :])
    if d.size == 0:
        return True
    tol = np.full(d.shape[1], joint_rad)
    tol[list(FINGER_IDX)] = finger_m
    return bool(np.all(d <= tol[None, :]))


def interp(seed, rows, frames_per_row: int) -> list:
    """The per-frame targets of `rows`: linear in joint space from `seed`, landing on each row at its last frame
    (learning/eval/vla_client.py). Nothing clamped."""
    np = _np()
    out = []
    prev = np.asarray(seed, dtype=np.float64)
    for r in rows:
        r = np.asarray(r, dtype=np.float64)
        for k in range(frames_per_row):
            out.append(prev + (r - prev) * ((k + 1) / frames_per_row))
        prev = r
    return out


def _seed_ok_for_record(seed) -> bool:
    try:
        s = int(seed)
    except (TypeError, ValueError):
        return False
    return TRAIN_SEEDS[0] <= s <= TRAIN_SEEDS[1]   # stage/exam.py SPLITS["train"]


def condition_of(scenario: str) -> str:
    parts = str(scenario or "").split("/")
    return parts[1] if len(parts) >= 3 else ""


class SkillAbstain(Exception):
    """The skill cannot run in this cell (no images, no model): the decision stays as it was."""


class VlaSupervisor(LE.LibErrorsFloorSupervisor):
    def __init__(self, spec: dict):
        super().__init__(spec)
        f = spec.get("floor") or {}
        self.vspec = f.get("vla") or None
        self.backend = str((spec.get("jh") or {}).get("backend") or spec.get("backend") or "isaac")
        self.vstats = {"invocations": 0, "chunks": 0, "abstains": 0, "errors": 0, "library_requests": 0}
        self.vrecords: list[dict] = []
        self.chunk_ms: list[float] = []
        self.decide_ms: list[float] = []
        self._lib_skill = None       # the library's request at the decision in progress
        self._skill_pending = None   # (goal, att) for the recovery slot
        self._attempt_want = None    # scope attempt: (goal, why)
        self._skill_on = False
        self._last_act = None
        cfg = (self.vspec or {}).get("config") or {}
        self.vcfg = {"scope": cfg.get("scope", "recovery"), "max_s": float(cfg.get("max_s", 20)),
                     "invoke": {"on": ["give_up"], "after_attempt": 2, "max_per_shift": 2, "goal": "work_order",
                                **(cfg.get("invoke") or {})}}
        # the recording (train cells only)
        self.rcfg = f.get("vla_record") or None
        self.rec = None
        self.rec_status = None
        if self.rcfg:
            seed = f.get("cell_seed", spec.get("seed"))
            if f.get("split") != "train" or not _seed_ok_for_record(seed):
                self.rec_status = "refused"
                log.warning("hand recording refused: not a train cell")
            elif self.backend == "mujoco":
                self.rec_status = "no images"
            else:
                hz = max(1, int(self.rcfg.get("hz", 15)))
                self.rec = {"every": max(1, int(round(EXECUTOR_HZ / hz))), "hz": hz, "px": int(self.rcfg.get("px", 96)),
                            "cams": list(self.rcfg.get("cams") or ["top", "wrist_l", "wrist_r"]), "n": 0,
                            "state": [], "images": {}, "dropped": 0}
                self.rec["images"] = {c: [] for c in self.rec["cams"]}
                self.rec_status = "on"
        self._spec = spec

    # ------------------------------------------------------------------ the recording
    def on_frame(self, ctx, ex, t):
        out = super().on_frame(ctx, ex, t)
        if self.rec is not None and (self.active or self._skill_on):
            r = self.rec
            r["n"] += 1
            if (r["n"] - 1) % r["every"] == 0:
                try:
                    self._record_row()
                except Exception as e:  # noqa: BLE001 - recording never touches the robot
                    r["dropped"] += 1
                    if "rec" not in self._warned:
                        self._warned.add("rec")
                        log.warning("hand recording row failed: %r", e)
        return out

    def _quiet_frames(self) -> dict:
        """_frames() with no trace in the supervisor: its fault counters, frame cache, frozen frames and camera error
        count are left as they were (a recording or skill read is not a supervisor read; the next supervisor read at
        the same instant computes the same frames, deterministically, and counts them as it always did)."""
        snap = dict(self.faults.sense_stats)
        fcache, frozen = self._fcache, dict(self._frozen)
        cam2 = self.__dict__.get("cam2_errors")
        try:
            return self._frames()
        finally:
            self.faults.sense_stats.clear()
            self.faults.sense_stats.update(snap)
            self._fcache = fcache
            self._frozen.clear()
            self._frozen.update(frozen)
            if cam2 is None:
                self.__dict__.pop("cam2_errors", None)
            else:
                self.__dict__["cam2_errors"] = cam2

    def _state14(self) -> list:
        st = self.bench.refresh()
        out = []
        for side in ("left", "right"):
            a = getattr(st, side)
            out.append(float(a.gripper.position))
            out += [float(x) for x in list(a.q)[:6]]
        return out

    def _record_row(self) -> None:
        from . import vlaio  # noqa: PLC0415 - numpy / PIL only on the box

        r = self.rec
        frames = self._quiet_frames()
        if any(c not in frames for c in r["cams"]):
            r["dropped"] += 1
            return
        imgs = {c: vlaio.encode_jpeg(vlaio.resize(frames[c], r["px"])) for c in r["cams"]}
        r["state"].append(self._state14())
        for c in r["cams"]:
            r["images"][c].append(imgs[c])

    def _write_recording(self) -> dict:
        r = self.rec
        info = {"status": self.rec_status, "rows": len(r["state"]) if r else 0, "dropped": r["dropped"] if r else 0}
        if r is None or len(r["state"]) < 2:
            return info
        from . import vlaio  # noqa: PLC0415

        np = _np()
        st = np.asarray(r["state"], dtype=np.float32)
        act = np.vstack([st[1:], st[-1:]])
        f = self.fcfg
        meta = {"source": self.rcfg.get("source", "shifts"), "task": self.task, "scenario": f.get("scenario"),
                "seed": f.get("cell_seed", self._spec.get("seed")), "split": "train",
                "instruction": self._work_order_text(), "verb": None, "object": None,
                "scene": self._spec.get("lab_dressing") or "bench", "lighting": self._spec.get("lab_lighting"),
                "condition": condition_of(f.get("scenario")), "profile": f.get("profile"), "phase": f.get("phase"),
                "hz": r["hz"], "px": r["px"], "success": None, "origin": self._spec.get("cell_key"),
                "skill_invocations": self.vstats["invocations"]}
        path = vlaio.write_episode(self.out / REC_DIR / "episode.npz", meta, st, act, r["images"],
                                   list(range(len(st))))
        info["file"] = f"{REC_DIR}/{path.name}"
        return info

    # ------------------------------------------------------------------ the decide wire
    def _timed(self, fn, *a, **k):
        is_dec = self.vspec is not None and fn == getattr(self.lib, "decide", None)
        if not is_dec:
            return super()._timed(fn, *a, **k)
        n0 = len(getattr(self, "l1_ms", None) or [])
        t0 = time.perf_counter()
        r = super()._timed(fn, *a, **k)
        ms = getattr(self, "l1_ms", None)
        self.decide_ms.append(float(ms[-1]) if ms and len(ms) > n0 else 1e3 * (time.perf_counter() - t0))
        try:
            sk = r.get("skill") if isinstance(r, dict) else None
            if isinstance(sk, dict) and sk.get("name") == WIRE_NAME:
                g = sk.get("goal")
                self._lib_skill = g if g in GOALS else self.vcfg["invoke"]["goal"]
        except Exception:  # noqa: BLE001 - reading the answer never changes it
            pass
        return r

    def _decide(self, ex, verdict: dict, att: dict) -> dict:
        self._lib_skill = None
        act = super()._decide(ex, verdict, att)
        if self.vspec is None:
            return act
        try:
            act = self._invoke(act, att)
        except Exception as e:  # noqa: BLE001 - fail open: the decision as it was
            log.warning("hand skill invoke failed: %r", e)
            self.vstats["errors"] += 1
        self._last_act = act
        return act

    def _invoke(self, act: dict, att: dict) -> dict:
        inv = self.vcfg["invoke"]
        lib = self._lib_skill if act.get("src") == "l1" else None
        self._lib_skill = None
        if lib is not None:
            self.vstats["library_requests"] += 1
        action = act.get("action")
        if lib is not None:
            goal, why = lib, "library"
        elif action == "GIVE_UP" and "give_up" in inv["on"]:
            goal, why = inv["goal"], "give_up"
        elif action != "GIVE_UP" and "repeat" in inv["on"] and int(att.get("n") or 0) >= int(inv["after_attempt"]):
            goal, why = inv["goal"], "repeat"
        else:
            return act
        if self.vcfg["scope"] == "attempt":   # the decision is untouched; the skill runs after the loop
            if why == "library" and self._attempt_want is None:
                self._attempt_want = (goal, why)
            return act
        if self.vstats["invocations"] + (self._skill_pending is not None) >= int(inv["max_per_shift"]):
            return act
        try:
            self._ready()
        except SkillAbstain as e:
            self.vstats["abstains"] += 1
            log.info("hand skill abstains: %s", e)
            return act
        self._skill_pending = (goal, att)
        new = {**act, "skill": {"name": JANE_NAME, "goal": goal}, "skill_by": why}
        if action == "GIVE_UP":
            new["action"] = "RETRY_STAGE"
            new["given_up"] = True
        return new

    # ------------------------------------------------------------------ where the skill runs
    def _back_off(self, ex) -> None:
        pend, self._skill_pending = self._skill_pending, None
        super()._back_off(ex)
        if pend is not None:
            goal, att = pend
            att["skill"] = self._run_skill(ex, goal)

    def supervised_run(self, orig_run, ex, *a, **k) -> dict:
        verdict = super().supervised_run(orig_run, ex, *a, **k)
        if self.vspec is None or self.vcfg["scope"] != "attempt" or verdict.get("success") or not self.attempts:
            return verdict
        try:
            want = self._attempt_want or self._attempt_trigger()
            if want is None or self.vstats["invocations"] >= int(self.vcfg["invoke"]["max_per_shift"]):
                return verdict
            try:
                self._ready()
            except SkillAbstain as e:
                self.vstats["abstains"] += 1
                log.info("hand skill abstains: %s", e)
                return verdict
            self.attempts[-1]["skill"] = self._run_skill(ex, want[0])
        except Exception as e:  # noqa: BLE001 - the shift ends as it would have
            log.warning("hand skill (attempt) failed: %r", e)
            self.vstats["errors"] += 1
        return verdict

    def _attempt_trigger(self):
        inv = self.vcfg["invoke"]
        last = self.attempts[-1].get("jev_next") or {}
        if last.get("action") == "GIVE_UP":
            return (inv["goal"], "give_up") if "give_up" in inv["on"] else None
        if "repeat" in inv["on"] and len(self.attempts) >= int(inv["after_attempt"]):
            return inv["goal"], "repeat"
        return None

    # ------------------------------------------------------------------ the skill
    def _ready(self):
        """The policy, or SkillAbstain: MuJoCo cells (no images), a camera the model needs missing, a load error."""
        if self.backend == "mujoco":
            raise SkillAbstain("no camera images in this cell")
        v = self.vspec
        try:
            names = set(self.bench.cameras.names)
        except Exception:  # noqa: BLE001
            names = set()
        key = (str(v.get("ckpt")), str(v.get("encoder")))
        pol = _POLICIES.get(key)
        if pol is None:
            try:
                ck, en = os.path.expanduser(key[0]), os.path.expanduser(key[1])
                for p, want in ((ck, v.get("ckpt_sha256")), (en, v.get("encoder_sha256"))):
                    if want and (p, want) not in _SHA_OK:
                        if file_sha256(p) != want:
                            raise SkillAbstain(f"{Path(p).name} does not match its sha256")
                        _SHA_OK.add((p, want))
                pol = load_policy(ck, en, str(v.get("device") or "cuda"))
            except SkillAbstain:
                raise
            except Exception as e:  # noqa: BLE001
                raise SkillAbstain(f"model load: {type(e).__name__}: {e}") from e
            _POLICIES[key] = pol
        missing = [c for c in getattr(pol, "cams", ["top"]) if c not in names]
        if missing:
            raise SkillAbstain(f"cameras {missing} not on this bench")
        return pol

    def _work_order_text(self) -> str:
        wo = (self.vspec or {}).get("work_order")
        return str(wo) if wo else str(H.S.TASK_TEXT.get(self.task, self.task) or "")

    def _skill_images(self, pol) -> dict:
        from . import vlaio  # noqa: PLC0415

        frames = self._quiet_frames()
        px = int(getattr(pol, "px", 96))
        out = {}
        for c in pol.cams:
            if c not in frames:
                raise SkillAbstain(f"camera {c} gave no frame")
            out[c] = vlaio.resize(frames[c], px)
        return out

    def _run_skill(self, ex, goal: str) -> dict:
        np = _np()
        v = self.vspec
        ch = v.get("chunk") or {}
        rec = {"skill": JANE_NAME, "goal": goal, "chunks": 0, "ms_p50": None, "ms_p95": None, "s": 0.0, "end": None}
        t0 = float(ex.t)
        rec["t"] = round(t0, 2)
        ms: list[float] = []
        self.vstats["invocations"] += 1
        self._skill_on = True
        end = "time"
        try:
            pol = self._ready()
            execute = int(ch.get("execute") or getattr(pol, "execute", 5))
            hz = float(ch.get("action_hz") or getattr(pol, "action_hz", 15))
            fpr = max(1, int(round(EXECUTOR_HZ / hz)))
            text = instruction(self._work_order_text(), goal, v.get("goal_text"))
            max_s = float(self.vcfg["max_s"])
            seed = None
            done = False
            while not done:
                if float(ex.t) - t0 >= max_s:
                    end = "time"
                    break
                images = self._skill_images(pol)
                state = np.asarray(self._state14(), dtype=np.float32)
                rows = np.asarray(pol.chunk(images, state, text), dtype=np.float32)
                ms.append(float(pol.last_ms()))
                rec["chunks"] += 1
                self.vstats["chunks"] += 1
                if still(rows, state):
                    end = "done"
                    break
                for a in interp(state if seed is None else seed, rows[:execute], fpr):
                    self.bench.act(a)
                    f = ex.frame()
                    if isinstance(f, dict) and f.get("trips"):
                        end, done = "stopped", True
                        break
                    if float(ex.t) - t0 >= max_s:
                        end, done = "time", True
                        break
                seed = rows[min(execute, len(rows)) - 1]
        except SkillAbstain as e:
            end = "unavailable"
            self.vstats["abstains"] += 1
            log.info("hand skill abstains while running: %s", e)
        except Exception as e:  # noqa: BLE001 - the retry goes on as a plain retry
            end = "error"
            self.vstats["errors"] += 1
            log.warning("hand skill failed: %r", e)
        finally:
            self._skill_on = False
            self._hold_arms()
        self.chunk_ms += ms
        rec.update(ms_p50=H.pct(ms, 50), ms_p95=H.pct(ms, 95), s=round(float(ex.t) - t0, 2), end=end)
        self.vrecords.append(rec)
        self._event(ex, "hand skill", f"{goal.replace('_', ' ')}: {rec['chunks']} moves in {rec['s']} s, {end}",
                    frames=None, extra={"src": JANE_NAME, "chunks": rec["chunks"], "s": rec["s"], "end": end})
        return rec

    def _hold_arms(self) -> None:
        """Both arms hold where they are (arm.stop(): the controller holds the measured position, as the executor
        stops an arm); the routine's next motion starts from there."""
        for side in ("left", "right"):
            try:
                self.bench.arms[side].stop()
            except Exception as e:  # noqa: BLE001
                log.debug("arm %s stop: %r", side, e)

    # ------------------------------------------------------------------ outputs
    def after_policy(self, ctx, ex, stask) -> dict:
        out = super().after_policy(ctx, ex, stask)
        if self.vspec is None and self.rcfg is None:
            return out
        block = {**self.vstats, "chunk_ms_p50": H.pct(self.chunk_ms, 50), "chunk_ms_p95": H.pct(self.chunk_ms, 95),
                 "decide_ms_p50": H.pct(self.decide_ms, 50), "decide_ms_p95": H.pct(self.decide_ms, 95),
                 "chunk_ms": [round(x, 2) for x in self.chunk_ms[:400]],
                 "decide_ms": [round(x, 3) for x in self.decide_ms[:400]],
                 "skill_on": self.vspec is not None, "runs": self.vrecords}
        if self.rcfg is not None:
            try:
                block["record"] = self._write_recording()
            except Exception as e:  # noqa: BLE001
                log.warning("hand recording write failed: %r", e)
                block["record"] = {"status": "error", "error": repr(e)[:200]}
            self.rec = None
        out["vla"] = block
        return out
