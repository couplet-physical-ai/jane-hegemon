"""The decision replay of a compiled library (lineage 4+, exam `night.library`, D56): the ship gate's third step.

    python3 jlreplay.py --lib /work/lib --logs /work/shiftlogs --out replay.json [--p95-ms 50] [--max-points 1500]

Loads the library exactly as the robot's supervisor does (`library.rK.make(sup)`, the newest rK shim of `lib/`, which
imports the built extension), one copy per work order as on the floor, where every shift's supervisor makes its own
with `sup.task` = the order's procedure (the work order's `order.json` "procedure", the task the shift ran; a library
may pick its task module by it), and puts every logged question of the night's own shift logs (`calls.jsonl`: monitor,
hold, accept, decide; plus default_decide on every decide row) to it, with the frames logged for that question (the
shift log's JPEGs), its sensors, caption, failure text and history. It passes when:

- every call returns (an exception, a crash of the extension or a hang is a failure);
- every answer has the supervisor's shape (monitor: probs over CONTINUE/PAUSE/ABORT_STAGE in [0, 1] summing to 1,
  hand in [0, 1], confident a bool; hold: hand + confident; accept: go_on bool, p in [0, 1], confident; decide: an
  action the routine knows, confident a bool; default_decide always an answer);
- it is repeatable: a second copy of the library (make(sup) again, per work order), asked the first --again questions
  in the same order, gives the same answers, numbers within 1e-4 (the library may keep state across calls, so the check replays
  the same sequence rather than asking one question twice);
- the decision hooks' p95 per call (decide, default_decide, accept: the code paths) is at most --p95-ms. The checker
  hooks (monitor, hold) run a network that on the robot runs on its GPU; here they run on this machine's CPU, so their
  times are reported, not held to the bound (the rehearsal measures the robot's real p95 on every shift).

Run by the night's build job (night/jlbuild.py) inside its sandbox, stdlib + numpy + PIL only. Writes a JSON report;
exit 0 = pass, 1 = fail, 2 = could not run. Its texts are in shop-floor words (Jane reads the summary).
"""
from __future__ import annotations

import argparse
import importlib
import json
import math
import re
import sys
import time
import traceback
import types
from pathlib import Path

ACTIONS = {"RETRY_STAGE", "REGRASP", "REPLAN_TO_OBSERVED", "WAIT_CLEAR", "GIVE_UP"}
PROBS = {"CONTINUE", "PAUSE", "ABORT_STAGE"}
CAMS = (("_wrist_l", "wrist_l"), ("_wrist_r", "wrist_r"), ("_top", "top"))
KINDS = ("monitor", "hold", "accept", "decide")
DECISION_KINDS = ("decide", "default_decide", "accept")


def newest_shim(lib: Path) -> str | None:
    vs = sorted(int(m.group(1)) for p in (lib / "library").glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name)))
    return f"r{vs[-1]}" if vs else None


def load_frames(row: dict, logs: Path, cache: dict) -> dict:
    if not row.get("log"):
        return {}
    import numpy as np
    from PIL import Image

    out = {}
    d = Path(str(row.get("dir") or ""))
    base = logs / d.name if d.name else logs
    for rel in row.get("log") or []:
        stem = Path(rel).stem
        cam = next((c for suf, c in CAMS if stem.endswith(suf)), None)
        if cam is None:
            continue
        p = base / rel
        key = str(p)
        if key not in cache:
            try:
                with Image.open(p) as im:
                    cache[key] = np.asarray(im.convert("RGB"), dtype=np.uint8)
            except OSError:
                cache[key] = None
        if cache[key] is not None:
            out[cam] = cache[key]
    return out


def _prob(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0.0 <= x <= 1.0


def shape_problem(kind: str, ans) -> str | None:
    """None if the answer has the supervisor's shape, else what is wrong (shop-floor words)."""
    if kind == "default_decide":
        if not isinstance(ans, dict):
            return "no fallback answer"
    elif ans is None:
        return None
    if not isinstance(ans, dict):
        return f"answer is a {type(ans).__name__}, not a dict"
    if kind == "monitor":
        pr = ans.get("probs")
        if not isinstance(pr, dict) or set(pr) - PROBS or not pr:
            return f"probs {pr!r} not over CONTINUE / PAUSE / ABORT_STAGE"
        if not all(_prob(v) for v in pr.values()) or abs(sum(pr.values()) - 1.0) > 1e-3:
            return f"probs {pr!r} not in [0, 1] summing to 1"
        if ans.get("hand") is not None and not _prob(ans.get("hand")):
            return f"hand {ans.get('hand')!r} not in [0, 1]"
        if not isinstance(ans.get("confident"), bool):
            return "confident is not true/false"
    elif kind == "hold":
        if ans.get("hand") is not None and not _prob(ans.get("hand")):
            return f"hand {ans.get('hand')!r} not in [0, 1]"
        if not isinstance(ans.get("confident"), bool):
            return "confident is not true/false"
    elif kind == "accept":
        if not isinstance(ans.get("go_on"), bool):
            return "go_on is not true/false"
        if ans.get("p") is not None and not _prob(ans.get("p")):
            return f"p {ans.get('p')!r} not in [0, 1]"
        if "confident" in ans and not isinstance(ans.get("confident"), bool):
            return "confident is not true/false"
    elif kind in ("decide", "default_decide"):
        if ans.get("action") not in ACTIONS:
            return f"action {ans.get('action')!r} is not one the routine knows"
        if "confident" in ans and not isinstance(ans.get("confident"), bool):
            return "confident is not true/false"
        for k in ("run", "pre"):
            if ans.get(k) is not None and not callable(ans.get(k)):
                return f"{k} is not callable"
    return None


def comparable(ans):
    """An answer without its callables (for the asked-twice check)."""
    if isinstance(ans, dict):
        return {k: (comparable(v) if not callable(v) else "<callable>") for k, v in sorted(ans.items())}
    if isinstance(ans, float):
        return round(ans, 9)
    if isinstance(ans, (list, tuple)):
        return [comparable(v) for v in ans]
    return ans


_FAILED = object()


def same(x, y, tol: float = 1e-4) -> bool:
    """Equal answers, numbers within tol (a checker's float arithmetic may differ in the last digits between copies)."""
    if isinstance(x, dict) and isinstance(y, dict):
        return x.keys() == y.keys() and all(same(x[k], y[k], tol) for k in x)
    if isinstance(x, list) and isinstance(y, list):
        return len(x) == len(y) and all(same(a, b, tol) for a, b in zip(x, y))
    if isinstance(x, float) and isinstance(y, float):
        return abs(x - y) <= tol
    return x == y


def order_task(logs: Path, wo: str, cache: dict) -> str:
    if wo not in cache:
        try:
            cache[wo] = str(json.loads((logs / wo / "order.json").read_text()).get("procedure") or "")
        except (OSError, ValueError):
            cache[wo] = ""
    return cache[wo]


def floor_sup(task: str) -> types.SimpleNamespace:
    """The supervisor fields a library may read at make(sup), as one shift's supervisor has them: the order's task."""
    return types.SimpleNamespace(ccfg={}, stask=None, bench=None, task=task, cfg={})


class Copies:
    """One library per work order, made on its first question with the order's task (floor.hook: a supervisor per
    shift, `sup.task` = the shift's task), let go after its order's last question (as a shift's ends with its
    process; a library may hold its checkers' weights, so only the orders in flight are kept). A make() that raises is
    a load failure (LoadError)."""

    def __init__(self, m, logs: Path, tcache: dict, rows: list):
        self.m, self.logs, self.tcache, self.libs = m, logs, tcache, {}
        self.last = {str(r.get("work_order") or ""): i for i, r in enumerate(rows)}

    def done(self, i: int, wo: str) -> bool:
        """After row i: True when it was its order's last question (the copy is let go; drop your references)."""
        if self.last.get(wo) == i:
            self.libs.pop(wo, None)
            return True
        return False

    def get(self, wo: str):
        if wo not in self.libs:
            task = order_task(self.logs, wo, self.tcache)
            try:
                self.libs[wo] = self.m.make(floor_sup(task))
            except BaseException as e:  # noqa: BLE001 - the library would not load on the robot either
                raise LoadError(f"{type(e).__name__}: {e}", wo, task, traceback.format_exc()[-3000:]) from e
        return self.libs[wo]


class LoadError(Exception):
    def __init__(self, what: str, wo: str, task: str, trace: str):
        super().__init__(what)
        self.what, self.wo, self.task, self.trace = what, wo, task, trace


def call_args(row: dict, task: str, frames: dict):
    sensors = row.get("all_sensors") or row.get("sensors") or {}
    stage = row.get("stage") or ""
    kind = row["kind"]
    if kind in ("monitor", "hold"):
        return (frames, sensors, stage)
    if kind == "accept":
        return (str(row.get("id") or ""), str(row.get("check") or ""), sensors, frames, stage)
    hist = row.get("history") if isinstance(row.get("history"), list) else []
    att = {"n": len(hist) + 1, "reason": str(row.get("failure") or ""), "success": False}
    return (task, {"ok": False, "reason": att["reason"]}, att, hist, sensors, frames, stage)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lib", required=True)
    ap.add_argument("--logs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--p95-ms", type=float, default=50.0)
    ap.add_argument("--max-points", type=int, default=1500)
    ap.add_argument("--again", type=int, default=250)
    a = ap.parse_args(argv)
    lib, logs, out = Path(a.lib), Path(a.logs), Path(a.out)
    rep = {"ok": False, "points": 0, "by_kind": {}, "failures": [], "n_failures": 0, "ms": {}, "changed": {},
           "twice_checked": 0, "p95_ms_max": a.p95_ms}

    def finish(code: int) -> int:
        out.write_text(json.dumps(rep, indent=1, default=str))
        return code

    mod = newest_shim(lib)
    if mod is None:
        rep["summary"] = "no library/rK.py in the library"
        return finish(1)
    sys.path.insert(0, str(lib))
    try:
        m = importlib.import_module(f"library.{mod}")
    except BaseException as e:  # noqa: BLE001 - the library would not load on the robot either
        rep["summary"] = f"library.{mod} does not load: {type(e).__name__}: {e}"[:600]
        rep["trace"] = traceback.format_exc()[-3000:]
        return finish(1)

    def load_failed(e: LoadError) -> int:
        rep["summary"] = (f"library.{mod} does not load for {e.wo or 'an order'} (procedure {e.task or '-'}): "
                          f"{e.what}")[:600]
        rep["trace"] = e.trace
        return finish(1)
    rows = []
    try:
        with open(logs / "calls.jsonl") as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get("kind") in KINDS:
                        rows.append(r)
    except (OSError, ValueError) as e:
        rep["summary"] = f"shift logs unreadable: {e}"
        return finish(2)
    if len(rows) > a.max_points:   # keep every decide/accept/hold; thin the monitor rows evenly; keep the log's order
        mon = [i for i, r in enumerate(rows) if r["kind"] == "monitor"]
        keep = max(0, a.max_points - (len(rows) - len(mon)))
        step = max(1, math.ceil(len(mon) / max(1, keep)))
        drop = set(mon) - set(mon[::step][:keep])
        rows = [r for i, r in enumerate(rows) if i not in drop]
    fcache, tcache, ms = {}, {}, {}
    copies = Copies(m, logs, tcache, rows)
    rep["tasks"] = {}   # procedure -> logged questions put to a copy made for it
    first = []   # (row index, kind, comparable answer) of the first --again rows, for the second copy
    for i, row in enumerate(rows):
        kind = row["kind"]
        wo = str(row.get("work_order") or "")
        task = order_task(logs, wo, tcache)
        try:
            L = copies.get(wo)
        except LoadError as e:
            return load_failed(e)
        if "version" not in rep:
            rep["version"] = getattr(L, "version", None)
            if rep["version"] != mod:   # reported, not failed: the shift results then carry another name than the loader's
                rep["notes"] = [f"make() gives version {rep['version']!r}, not {mod!r} (the loader's name)"]
        rep["tasks"][task] = rep["tasks"].get(task, 0) + 1
        frames = load_frames(row, logs, fcache)
        args = call_args(row, task, frames)
        calls = [(kind, getattr(L, kind), args)]
        if kind == "decide":
            calls.append(("default_decide", L.default_decide, args[:3]))
        for k, fn, ar in calls:
            t0 = time.perf_counter()
            try:
                ans = fn(*ar)
                err = None
            except BaseException as e:  # noqa: BLE001 - a raise (or a crash surfacing as one) fails the gate
                ans, err = None, f"raised {type(e).__name__}: {str(e)[:200]}"
            dt = 1e3 * (time.perf_counter() - t0)
            ms.setdefault(k, []).append(dt)
            bk = rep["by_kind"].setdefault(k, {"asked": 0, "answered": 0, "none": 0})
            bk["asked"] += 1
            if err is None:
                err = shape_problem(k, ans)
            if i < a.again:
                first.append((i, k, comparable(ans) if err is None else _FAILED))
            if err is not None:
                rep["n_failures"] += 1
                if len(rep["failures"]) < 25:
                    rep["failures"].append({"kind": k, "work_order": wo, "time": row.get("time"),
                                            "caption": (row.get("stage") or "")[:80],
                                            "failure_text": (row.get("failure") or row.get("check") or "")[:120],
                                            "what": err})
                continue
            if ans is None:
                bk["none"] += 1
            else:
                bk["answered"] += 1
                if k in ("decide", "monitor") and row.get("choice"):
                    got = ans.get("action") if k == "decide" else max(ans["probs"], key=ans["probs"].get)
                    ch = rep["changed"].setdefault(k, {"compared": 0, "different": 0})
                    ch["compared"] += 1
                    ch["different"] += int(got != row.get("choice"))
        rep["points"] = i + 1
        if copies.done(i, wo):
            L = calls = fn = ans = None
    if first:   # repeatability: a second copy per order, the same questions in the same order
        copies2 = Copies(m, logs, tcache, rows[:a.again])
        j = 0
        for i, row in enumerate(rows[:a.again]):
            wo = str(row.get("work_order") or "")
            try:
                L2 = copies2.get(wo)
            except LoadError as e:
                rep["n_failures"] += 1
                rep["failures"].append({"kind": "make", "work_order": wo,
                                        "what": f"a second copy does not load: {e.what}"[:300]})
                break
            args = call_args(row, order_task(logs, wo, tcache), load_frames(row, logs, fcache))
            calls = [(row["kind"], getattr(L2, row["kind"]), args)]
            if row["kind"] == "decide":
                calls.append(("default_decide", L2.default_decide, args[:3]))
            for k, fn, ar in calls:
                want = first[j][2] if j < len(first) else _FAILED
                j += 1
                if want is _FAILED:   # already a failure of the first copy
                    continue
                try:
                    got = comparable(fn(*ar))
                    err = None if same(got, want) else (
                        "a second copy of the library, asked the same questions in the same order, answered this one "
                        f"differently ({json.dumps(want, default=str)[:160]} then {json.dumps(got, default=str)[:160]})")
                except BaseException as e:  # noqa: BLE001
                    err = f"raised {type(e).__name__} in a second copy: {str(e)[:200]}"
                rep["twice_checked"] += 1
                if err is not None:
                    rep["n_failures"] += 1
                    if len(rep["failures"]) < 25:
                        rep["failures"].append({"kind": k, "work_order": wo, "time": row.get("time"),
                                                "caption": (row.get("stage") or "")[:80],
                                                "failure_text": (row.get("failure") or row.get("check") or "")[:120],
                                                "what": err})
            if copies2.done(i, wo):
                L2 = calls = fn = None
    allms = sorted(x for v in ms.values() for x in v)

    def pct(xs, q):
        return round(xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))], 3) if xs else None

    dec = sorted(x for k, v in ms.items() if k in DECISION_KINDS for x in v)
    rep["ms"] = {"p50": pct(allms, 0.5), "p95": pct(allms, 0.95), "max": round(allms[-1], 3) if allms else None,
                 "decision_p95": pct(dec, 0.95), **{f"{k}_p95": pct(sorted(v), 0.95) for k, v in ms.items()}}
    slow = rep["ms"]["decision_p95"] is not None and rep["ms"]["decision_p95"] > a.p95_ms
    rep["ok"] = not rep["failures"] and not slow and rep["points"] > 0
    n = sum(v["asked"] for v in rep["by_kind"].values())
    if rep["points"] == 0:
        rep["summary"] = "no logged questions to put to the library"
    elif rep["failures"]:
        f0 = rep["failures"][0]
        where = f" ({f0.get('work_order')} {f0.get('time')}, {f0.get('caption')!r})" if f0.get("work_order") else ""
        rep["summary"] = (f"{rep['n_failures']} of {n} logged questions failed; first: {f0['kind']}{where}: "
                          f"{f0['what']}")
    elif slow:
        rep["summary"] = (f"too slow: the decisions' p95 is {rep['ms']['decision_p95']:.1f} ms per question over "
                          f"{len(dec)} logged decisions (at most {a.p95_ms:g} ms)")
    else:
        dp = rep["ms"]["decision_p95"]
        given = ", ".join(f"{k} {v['answered']}/{v['asked']}" for k, v in rep["by_kind"].items() if k != "monitor")
        rep["summary"] = (f"all {n} logged questions answered in shape ({given} with an answer, the rest no answer), "
                          f"decisions p95 "
                          f"{'-' if dp is None else f'{dp:.2f}'} ms (checkers here on the CPU: p95 "
                          f"{rep['ms']['p95']:.1f} ms over all), {rep['twice_checked']} answers repeated by a second copy")
    return finish(0 if rep["ok"] else 1)


if __name__ == "__main__":
    sys.exit(main())
