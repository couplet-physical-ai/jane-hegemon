"""The Veil for shift logs: pulled shift dirs -> the veiled shift-log folder Jane's crystallizer reads.

    from veil.logs import VeilWriter, WorkOrderMap, build_shiftlogs
    w = VeilWriter(workspace)                                 # every byte Jane gets goes through w (lint, redact, record)
    wos = WorkOrderMap(run_dir / "veil" / "work-orders.json")  # cell -> WO-1234, stable per lineage, kept outside
    out = build_shiftlogs(shift_dirs, w, wos, day=date.today())

What Jane gets (paths inside the workspace):

    shiftlogs/index.md               one line per work order: date, start, bench, outcome, attempts, who answered
    shiftlogs/digest.md              decision points clustered by failure kind x answer x what happened next
    shiftlogs/calls.jsonl            one row per question: kind, who answered (src l1 = fast layer, l2 = Jev), the
                                     answer, frames (`dir` + `log`, the layout learning.novel.judges.load_rows reads),
                                     sensors, caption, failure text, next attempt, how the order ended
    shiftlogs/WO-1234/order.json     the work order: station, what was asked, times, outcome, attempts, recoveries
    shiftlogs/WO-1234/shift.log      the routine's own notes, on the shift clock (exam key touch_record: also one
                                     `wrist push {...}` line per step and one `touch <move> {...}` line per force move)
    shiftlogs/WO-1234/frames/*.jpg   the logged camera frames (metadata stripped)

Mapping: cells (scenario + seed) -> work orders; shifts start at 07:00 (+ a slot per bench) on a real date and the
robot's clock runs from there; condition, profile and seed -> nothing; result fields -> the in-world outcome the lab
sees when it checks the bench: "done" (the ball is in the boat and nothing else moved), "disturbed station" (in the
boat, but a station moved), "not done". Every file passes veil.core.lint; a line (or JSON value) that does not is
redacted and recorded, never delivered raw. Train shifts only: anything else refuses the whole folder.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from veil.core import LEAK_KEYS, VeilError, lint, scrub_text, shift_slot

REDACTED = "[redacted]"
WORKSPACE = "/work"  # where the workspace sits inside Jane's sandbox
# paths and names from outside Jane's world (not words, so not in vocabulary.txt; checked on workspace bytes)
OUTSIDE = re.compile(r"/data/|/home/\w|/root/|physical-ai-lab|robo-novel|vla-bakeoff|\bs3://|\bPREREG|\bL3_BRIEF"
                     r"|learning/eval|learning/chaos|\bcrystal_frames\b|\bjev_calls\b|\bresult\.json\b",
                     re.IGNORECASE)
KEY_RENAME = {"episodes": "shifts", "episode": "shift", "n_episodes": "n_shifts"}
DROP_KEYS = frozenset(LEAK_KEYS | {"source", "usage", "hand_box", "t_submit", "jpg", "server_env", "params",
                                   "cond", "seed_kind", "split", "phase", "scenario", "profile", "cell_seed", "box",
                                   "host", "gpu", "harness_commit", "repo_commit", "stage_usd", "spec"})
TRAIN_RANGE = (940000, 940999)       # the static train pool (pack/CONTRACT.md)
TRAIN_EXTRA_RANGES = ((941000, 941999),)   # L14 Gate 3 (R2-FA2-B): dedicated dynamics practice train page
TRAIN_MIN_DEFAULT = 940100           # lineage 1 day shifts
DYN_ORDER_FIELDS = ("work_order", "action_latency_ms", "outcome", "run_score", "frames")   # R2-FA2 §4 fixed allowlist


class SplitError(VeilError):
    """A shift dir that is not a train-pool shift (dev, guard, held-out or a sealed range) reached the night."""


# ---------------------------------------------------------------------------------------------------- the writer
def hits(text: str) -> list[str]:
    """Every forbidden word (vocabulary) or outside-world path in text."""
    out = [h.word for h in lint(text)]
    out += [m.group(0) for m in OUTSIDE.finditer(text)]
    return out


@dataclass
class Violation:
    where: str
    words: list[str]
    action: str
    n: int = 1


@dataclass
class VeilWriter:
    """Writes Jane-facing files under `root` (= /work in the sandbox). Every path and byte is checked; a dirty line or
    value is redacted and recorded; a dirty path is refused. `allow` = phrases blanked before the check for a path
    prefix (veil/allow.txt style); `code_debt` = phrases allowed in .py files (names Jane must call, recorded)."""

    root: Path
    allow: dict = field(default_factory=dict)          # {path prefix: [phrases]}
    code_debt: tuple = ("learning.novel.judges",)
    violations: list = field(default_factory=list)
    debt: list = field(default_factory=list)
    written: int = 0
    inside: str = WORKSPACE   # the workspace as the agent names it: shift-log rows' `dir` (the local night: ".")

    def _allowed(self, rel: str, text: str, code: bool) -> str:
        if code:
            for p in self.code_debt:
                if p in text:
                    if not any(d["where"] == rel and d["phrase"] == p for d in self.debt):
                        self.debt.append({"where": rel, "phrase": p})
                    text = text.replace(p, "")
        for prefix, phrases in self.allow.items():
            if rel.startswith(prefix):
                for p in phrases:
                    text = re.sub(re.escape(p), "", text, flags=re.IGNORECASE)
        return text

    def _path(self, rel: str) -> Path | None:
        rel = rel.lstrip("/")
        h = hits(f"{WORKSPACE}/{rel}")
        if h or ".." in Path(rel).parts:
            self.violations.append(Violation(rel, sorted(set(h)) or [".."], "refused file (path)"))
            return None
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def clean_text(self, rel: str, text: str, code: bool = False) -> str:
        out, bad, words = [], 0, []
        for line in text.split("\n"):
            h = hits(self._allowed(rel, line, code))
            if h:
                bad += 1
                words += h
                lead = re.match(r"\s*", line).group(0)
                out.append(lead + ("# " if code else "") + REDACTED)
            else:
                out.append(line)
        if bad:
            self.violations.append(Violation(rel, sorted({w.lower() for w in words}), "redacted line", bad))
        res = "\n".join(out)
        if hits(self._allowed(rel, res, code)):  # cannot happen line by line; fail closed anyway
            raise VeilError(f"veil: {rel} still dirty after redaction")
        return res

    def text(self, rel: str, text: str, code: bool = False, mode: int | None = None) -> Path | None:
        p = self._path(rel)
        if p is None:
            return None
        p.write_text(self.clean_text(rel, text, code=code))
        if mode is not None:
            os.chmod(p, mode)
        self.written += 1
        return p

    def obj(self, rel: str, obj, keep: tuple = ()):
        """Veil a JSON-able object: rename / drop leaking keys, scrub strings, redact values that still hit. `keep` =
        keys our own builders set on purpose (e.g. `dir`, the shift folder inside the workspace)."""
        words: list[str] = []
        n = [0]

        def walk(o):
            if isinstance(o, dict):
                out = {}
                for k, v in o.items():
                    k2 = KEY_RENAME.get(k, k)
                    if (k in DROP_KEYS or k2 in DROP_KEYS) and k not in keep:
                        continue
                    if hits(str(k2)):
                        words.extend(hits(str(k2)))
                        n[0] += 1
                        continue
                    out[k2] = walk(v)
                return out
            if isinstance(o, (list, tuple)):
                return [walk(v) for v in o]
            if isinstance(o, str):
                s = scrub_text(o)
                h = hits(s)
                if h:
                    words.extend(h)
                    n[0] += 1
                    return REDACTED
                return s
            return o

        out = walk(obj)
        if n[0]:
            self.violations.append(Violation(rel, sorted({w.lower() for w in words}), "redacted value", n[0]))
        return out

    def json(self, rel: str, obj, indent: int | None = 1, keep: tuple = ()) -> Path | None:
        return self.text(rel, json.dumps(self.obj(rel, obj, keep), indent=indent, ensure_ascii=False, default=str) + "\n")

    def jsonl(self, rel: str, rows: list, keep: tuple = ()) -> Path | None:
        return self.text(rel, "".join(json.dumps(self.obj(rel, r, keep), ensure_ascii=False, default=str) + "\n"
                                      for r in rows))

    def jpeg(self, rel: str, data: bytes) -> Path | None:
        p = self._path(rel)
        if p is None:
            return None
        clean = strip_jpeg_metadata(data)
        if clean is None:
            self.violations.append(Violation(rel, ["not a jpeg"], "refused file (content)"))
            return None
        p.write_bytes(clean)
        self.written += 1
        return p

    def copy_text_file(self, rel: str, src: Path, code: bool = False) -> Path | None:
        return self.text(rel, Path(src).read_text(errors="replace"), code=code)

    def summary(self) -> dict:
        return {"files": self.written, "violations": [v.__dict__ for v in self.violations],
                "n_violations": sum(v.n for v in self.violations), "code_debt": self.debt}


def strip_jpeg_metadata(data: bytes) -> bytes | None:
    """Drop APPn (except APP0/JFIF and APP14/Adobe colour info) and COM segments: no EXIF, XMP or comments."""
    if data[:2] != b"\xff\xd8":
        return None
    out = bytearray(b"\xff\xd8")
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xD9:
            out += data[i:i + 2]
            return bytes(out)
        if marker == 0xDA:  # start of scan: the rest is image data
            out += data[i:]
            return bytes(out)
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            out += data[i:i + 2]
            i += 2
            continue
        seg_len = int.from_bytes(data[i + 2:i + 4], "big")
        seg = data[i:i + 2 + seg_len]
        drop = marker == 0xFE or (0xE1 <= marker <= 0xEF and marker != 0xEE)
        if not drop:
            out += seg
        i += 2 + seg_len
    return bytes(out)


# ---------------------------------------------------------------------------------------------------- work orders
class WorkOrderMap:
    """Cell key -> `WO-<4 digits>`, stable for a lineage. The file lives outside the workspace (the run dir); the
    numbers come from a keyed hash (salt in the file), so they say nothing about the cell."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _locked(self, fn):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(self.path) + ".lock", "a+") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            data = json.loads(self.path.read_text()) if self.path.exists() else {"salt": secrets.token_hex(16), "orders": {}}
            res, changed = fn(data)
            if changed:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
                os.chmod(tmp, 0o600)
                tmp.replace(self.path)
            return res

    def wo(self, key: str) -> str:
        def fn(data):
            orders = data["orders"]
            if key in orders:
                return orders[key], False
            used = set(orders.values())
            h = int(hmac.new(bytes.fromhex(data["salt"]), key.encode(), hashlib.sha256).hexdigest(), 16)
            n = 1000 + h % 9000
            while f"WO-{n}" in used:
                n = 1000 + (n - 999) % 9000
            orders[key] = f"WO-{n}"
            return orders[key], True
        return self._locked(fn)

    def key(self, wo: str) -> str | None:
        return self._locked(lambda d: (next((k for k, v in d["orders"].items() if v == wo), None), False))

    def all(self) -> dict:
        return self._locked(lambda d: (dict(d["orders"]), False))


def cell_key(scenario: str, seed: int) -> str:
    return f"{scenario}#{int(seed)}"


# ---------------------------------------------------------------------------------------------------- shifts
@dataclass
class Shift:
    dir: Path
    result: dict
    spec: dict
    scenario: str
    seed: int
    rep: int | None

    @property
    def key(self) -> str:
        return cell_key(self.scenario, self.seed)

    @property
    def cell(self) -> dict:
        return {"scenario": self.scenario, "seed": self.seed, "rep": self.rep}

    @property
    def task(self) -> str:
        return str(self.result.get("task") or self.scenario.split("/")[0])


def shift_dirs(roots: list) -> list[Path]:
    out = []
    for r in roots:
        r = Path(r)
        if (r / "result.json").exists():
            out.append(r)
        elif r.exists():
            out += [p.parent for p in r.glob("**/result.json")]
    return sorted(set(out))


def load_shift(d: Path) -> Shift | None:
    try:
        r = json.loads((d / "result.json").read_text())
    except (OSError, ValueError):
        return None
    spec = {}
    if (d / "spec.json").exists():
        try:
            spec = json.loads((d / "spec.json").read_text())
        except ValueError:
            spec = {}
    floor = spec.get("floor") or r.get("floor") or {}
    jh = spec.get("jh") or {}
    dyn_p = (spec.get("params") or {}).get("dyn") or {}
    seed = floor.get("cell_seed", jh.get("seed", r.get("seed", dyn_p.get("seed"))))
    scen = floor.get("scenario") or jh.get("scenario") or spec.get("scenario") or r.get("scenario")
    if not scen:
        if dyn_p.get("tid") and dyn_p.get("condition") and dyn_p.get("profile"):
            scen = f"{dyn_p['tid']}/{dyn_p['condition']}/{dyn_p['profile']}"
        else:
            cond = str(r.get("condition") or "nominal")
            scen = f"{r.get('task', 'P4a')}/{cond}"
    if seed is None:
        return None
    rep = floor.get("rep") if floor.get("rep") is not None else jh.get("rep", dyn_p.get("rep"))
    return Shift(d, r, spec, str(scen), int(seed), rep)


def is_dyn_shift(s: Shift) -> bool:
    """True when a pulled shift dir is a dynamics episode (kind 'dynamics' or result.dyn dict)."""
    return str(s.spec.get("kind") or "") == "dynamics" or isinstance(s.result.get("dyn"), dict)


def check_train(s: Shift, train_min: int = TRAIN_MIN_DEFAULT) -> None:
    """Fail closed on anything that is not a train-pool shift."""
    lo, hi = TRAIN_RANGE
    in_base = max(lo, int(train_min)) <= s.seed <= hi
    in_dyn_extra = is_dyn_shift(s) and any(a <= s.seed <= b for a, b in TRAIN_EXTRA_RANGES)
    if not (in_base or in_dyn_extra):
        raise SplitError(f"shift {s.dir.name}: not a train shift (seed outside the train pool)")
    floor = (s.spec.get("floor") or {})
    jh = (s.spec.get("jh") or {})
    if floor.get("split") not in (None, "train"):
        raise SplitError(f"shift {s.dir.name}: split {floor.get('split')!r} never reaches the night")
    if jh.get("split") not in (None, "train"):
        raise SplitError(f"shift {s.dir.name}: split {jh.get('split')!r} never reaches the night")
    low = str(s.dir).lower()
    for bad in ("heldout", "held-out", "holdout", "/dev-", "/dev/", "/guard", "learning/chaos", "/results/"):
        if bad in low:
            raise SplitError(f"shift dir {s.dir} is not train material")


def _dyn_latency_ms(s: Shift) -> int:
    """Veiled action-latency setting in milliseconds (public runtime config only, never task id or judge internals)."""
    dyn_p = (s.spec.get("params") or {}).get("dyn") or {}
    lat = dyn_p.get("latency_s")
    if lat is not None:
        return round(float(lat) * 1000)
    parts = s.scenario.split("/")
    cond = parts[1] if len(parts) > 1 else "nominal"
    return {"v:lat0": 0, "nominal": 10, "v:lat20": 20}.get(cond, 10)


def _one_dyn_shift(s: Shift, name: str, wo: str, bench: int, clock: ShiftClock, w: VeilWriter, rel: str,
                   max_frames: int) -> dict:
    """Veil one dynamics practice shift (R2-FA2 §4 fixed allowlist): ONLY work_order, action_latency_ms, outcome,
    run_score, and stripped camera frames. Never copies raw episode.log, att*.json.gz, arm/*.npz, rows.jsonl,
    judge internals, or ball ground truth."""
    r = s.result
    d = r.get("dyn") if isinstance(r.get("dyn"), dict) else {}
    raw_score = r.get("score") if r.get("score") is not None else d.get("run_score")
    run_score = round(float(raw_score), 4) if raw_score is not None else 0.0
    out = "passed" if bool(r.get("success")) else "failed"
    lat_ms = _dyn_latency_ms(s)
    frames: list[str] = []
    for fdir_name in ("dyn_frames", "crystal_frames"):
        fd = s.dir / fdir_name
        if fd.is_dir():
            per_att: Counter = Counter()
            for p in sorted(fd.glob("*.jpg"))[:max_frames]:
                if len(frames) >= max_frames:
                    break
                m_att = re.match(r"^a(\d+)_", p.name)
                att_idx = int(m_att.group(1)) if m_att else 0
                f_idx = per_att[att_idx]
                per_att[att_idx] += 1
                dst_name = f"a{att_idx}_{f_idx}.jpg"
                if w.jpeg(f"{rel}/frames/{dst_name}", p.read_bytes()) is not None:
                    frames.append(f"frames/{dst_name}")
    order = {
        "work_order": name,
        "action_latency_ms": lat_ms,
        "outcome": out,
        "run_score": run_score,
        "frames": frames,
    }
    assert tuple(order.keys()) == DYN_ORDER_FIELDS
    w.json(f"{rel}/order.json", order)
    t_end = float(r.get("wall_s") or 0.0)
    return {"wo": wo, "name": name, "cell": s.cell, "key": s.key, "outcome": out, "bench": bench,
            "date": clock.start.date().isoformat(), "start": clock.at(0), "end": clock.at(t_end),
            "attempts": 0, "questions": {}, "dir": str(s.dir), "kind": "dynamics",
            "action_latency_ms": lat_ms, "run_score": run_score, "frames": len(frames)}


def outcome(r: dict) -> str:
    succ = r.get("success_referee", r.get("success", r.get("success_gt")))
    strict = r.get("success_referee_strict", r.get("success_strict"))
    if not succ:
        return "not done"
    if strict is False:
        return "disturbed station"
    return "done"


WHO = {"l1": "fast layer", "l2": "Jev", "l2j": "you", "jane": "you", "realtime": "you", "you": "you"}


def who(c: dict) -> str:
    if c.get("realtime") or c.get("by") in ("jane", "realtime"):
        return "you"
    return WHO.get(str(c.get("src", "l2")).lower(), "Jev")


def failure_kind(reason: str) -> str:
    """The routine's own failure text, numbers stripped (the clustering key Jane sees)."""
    r = scrub_text(str(reason or "")).lower()
    r = re.sub(r"[-+]?\d+(\.\d+)?", "#", r)
    r = re.sub(r"\s+", " ", r).strip()
    return r[:70] or "(no reason)"


@dataclass
class ShiftClock:
    start: dt.datetime
    lead: float = 0.0   # D110 ruling 3 (exam veil.shift_times "staggered"): the order was open this long before t=0

    def opened(self) -> str:
        """When the order was opened: `lead` seconds before the robot's own t=0 (its first motion, its log)."""
        return (self.start - dt.timedelta(seconds=self.lead)).strftime("%H:%M:%S")

    def at(self, t) -> str | None:
        if t is None:
            return None
        try:
            return (self.start + dt.timedelta(seconds=float(t))).strftime("%H:%M:%S")
        except (TypeError, ValueError, OverflowError):
            return None


ROW_KEYS = ("kind", "src", "ok", "latency_ms", "stage", "sensors", "choice", "probs", "confidence", "hand", "failure",
            "reflex", "rule", "go_on", "p_go_on", "check", "id", "history", "l1", "log", "why", "jev", "jev_p")
_FLOOR_WO = re.compile(r"^WO-[A-Za-z0-9]{1,6}$")
_LOG_LINE = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)[,.]\d+ (\S+) (.*)$")
_T = re.compile(r"^\[t=([\d.]+)\]\s*(.*)$")
_LOGGERS = {"lab_autonomy.transfer": "routine", "lab_autonomy.resume": "routine", "lab_autonomy.executor": "routine",
            "lab_autonomy.perception": "routine", "lab_autonomy.planner": "routine",
            "novel.crystal": "library", "learning.novel.crystal": "library",
            # exam key touch_record (floor/touch.py, lineage 12+): each force move and each step's wrist push
            "floor.touchlog": "touch", "floor.wristlog": "wrist"}


def shift_log(text: str, clock: ShiftClock) -> str:
    """The routine's own notes (and the library's warnings) on the shift clock; setup chatter dropped."""
    out, last = [], clock.at(0)
    for line in text.splitlines():
        m = _LOG_LINE.match(line)
        if not m:
            continue
        logger, msg = m.group(3), m.group(4)
        name = _LOGGERS.get(logger) or ("library" if logger.startswith("novel.") else None)
        if name is None:
            continue
        mt = _T.match(msg)
        if mt:
            last = clock.at(mt.group(1)) or last
            msg = mt.group(2)
        elif name == "routine":
            continue  # untimed routine lines are start-up chatter (environment loading)
        out.append(f"{last} {name} {scrub_text(msg)}")
    return "\n".join(out) + ("\n" if out else "")


DEFAULT_ASK = "Pick up the white ball from the dish, then place the ball in the alumina boat"

SHIFT_TIMES = ("grid", "staggered")


def exam_shift_times(path: str | os.PathLike | None = None) -> str:
    """D110 ruling 3: the lineage exam's `veil.shift_times` (JH_EXAM, else pack/exam.json). "grid" (absent, lineages
    1-9): every order starts on its slot's exact minute, as before. "staggered" (lineage 10+): see stagger()."""
    p = Path(path or os.environ.get("JH_EXAM") or Path(__file__).resolve().parents[1] / "pack" / "exam.json")
    try:
        v = (json.loads(p.read_text()).get("veil") or {}).get("shift_times", "grid")
    except (OSError, ValueError):
        return "grid"
    if v not in SHIFT_TIMES:
        raise VeilError(f"exam veil.shift_times {v!r}: one of {', '.join(SHIFT_TIMES)}")
    return v


def _u(name: str, tag: str) -> float:
    """A number in [0, 1) drawn from the order's own id: the same on every render of the same night."""
    return int(hashlib.sha256(f"{name}|{tag}".encode()).hexdigest()[:13], 16) / float(1 << 52)


def robot_s(s: "Shift") -> float:
    """How long the robot worked on the order (its log's t=0 to its last attempt's end): the order's `end`."""
    r = s.result
    hr = r.get("hook_results") or {}
    atts = (hr.get("crystal") or hr.get("jev") or {}).get("attempts") or []
    try:
        return float(max([a.get("t1") or 0 for a in atts] + [r.get("policy_end_s") or 0]))
    except (TypeError, ValueError):
        return 0.0


def stagger(items: list[tuple[str, int, dt.datetime, float]]) -> dict[str, tuple[dt.datetime, float]]:
    """D110 ruling 3: plausible lab times for one night's orders, as a lab's own log would show the same work.
    items = [(name, bench, slot start, robot seconds)] -> {name: (the robot's t=0, lead seconds)}.

    Per bench, in slot order (ties by a number drawn from the name): the order is opened 15 s to 8 min after its
    slot's minute (never on the exact grid; whole seconds, so no shown duration changes), and never before the
    bench's previous order has ended plus a gap of 12 s to 2 min; the robot starts `lead` = 4 to 42 s after the order is opened. So no two
    orders on one bench overlap or share a second, and the first attempt is not always one second after the start.
    Everything inside an order (its attempts, calls, log lines, how long each took) moves by the same amount."""
    out: dict[str, tuple[dt.datetime, float]] = {}
    by_bench: dict[int, list] = defaultdict(list)
    for name, bench, start, dur in items:
        by_bench[bench].append((start, _u(name, "order"), name, max(0.0, float(dur or 0))))
    for bench, rows in by_bench.items():
        prev_end = None
        for start, _, name, dur in sorted(rows):
            opened = start + dt.timedelta(seconds=15 + int(465 * _u(name, "offset")))
            if prev_end is not None:   # whole seconds: every time inside the order moves by a whole number of seconds,
                after = prev_end + dt.timedelta(seconds=12 + int(108 * _u(name, "gap")))   # so no shown duration changes
                opened = max(opened, after + dt.timedelta(microseconds=-after.microsecond % 1_000_000))
            lead = float(4 + int(38 * _u(name, "lead")))
            t0 = opened + dt.timedelta(seconds=lead)
            out[name] = (t0, lead)
            prev_end = t0 + dt.timedelta(seconds=dur)
    return out


def build_shiftlogs(roots: list, w: VeilWriter, wos: WorkOrderMap, *, day: dt.date | None = None,
                    subdir: str = "shiftlogs", lab: str = "Miami lab", benches: int = 1, slot_min: int = 0,
                    first_start: str = "07:00", train_min: int = TRAIN_MIN_DEFAULT, max_frames: int = 400,
                    reflex_key: str | None = None, shift_times: str | None = None) -> dict:
    """Veil every shift under `roots` into `<workspace>/<subdir>/`. -> {orders: [{wo, name, cell, outcome, ...}], ...}
    Raises SplitError (before writing anything) if any shift is not train material.

    Work order ids: the one Jane saw during the shift (hook_results.floor.work_order, set by floor/realtime from the
    shift id) when there is one, else the lineage map. Clock and station follow floor/realtime (07:00 + the robot's
    elapsed time, bench 2) so the night never contradicts what Jane was told during the day; `benches` / `slot_min`
    stagger shifts when no floor block exists. `reflex_key` (exam `veil.reflex_key`, lineage 3+): the reflex record's
    `variant` key is renamed to it in order.json instead of dropped."""
    day = day or dt.date.today()
    shifts = [s for s in (load_shift(d) for d in shift_dirs(roots)) if s is not None]
    for s in shifts:
        check_train(s, train_min)
    shifts = [s for s in shifts if s.result.get("valid", True)]

    def wo_of(s: Shift) -> str:
        fwo = ((s.result.get("hook_results") or {}).get("floor") or {}).get("work_order")
        if isinstance(fwo, str) and _FLOOR_WO.match(fwo) and not lint(fwo):
            return fwo
        return wos.wo(s.key)

    keyed = sorted(((wo_of(s), s) for s in shifts), key=lambda x: (x[1].key, str(x[1].dir)))
    h0, m0 = (int(x) for x in first_start.split(":"))
    seen: Counter = Counter()
    orders, all_rows = [], []
    plan = []
    for i, (wo, s) in enumerate(keyed):
        seen[wo] += 1
        name = wo if seen[wo] == 1 else f"{wo}-{seen[wo]}"
        if _FLOOR_WO.match(wo):  # the slot Jane was told during the day (floor/realtime, veil.core.shift_slot)
            bench, hhmm = shift_slot(wo)
            start = dt.datetime.combine(day, dt.time(*(int(x) for x in hhmm.split(":"))))
        else:
            bench, slot = (2, 0) if benches <= 1 else (1 + i % benches, i // benches)
            start = dt.datetime.combine(day, dt.time(h0, m0)) + dt.timedelta(minutes=slot * slot_min)
        plan.append((wo, s, name, bench, start))
    times = (shift_times or exam_shift_times()) == "staggered"   # D110 ruling 3; "grid": as before, byte for byte
    when = stagger([(name, bench, start, robot_s(s)) for _, s, name, bench, start in plan]) if times else {}
    for wo, s, name, bench, start in plan:
        clock = ShiftClock(*when[name]) if name in when else ShiftClock(start)
        orders.append(_one_shift(s, name, wo, bench, clock, w, f"{subdir}/{name}", lab, max_frames, all_rows, reflex_key))
    w.jsonl(f"{subdir}/calls.jsonl", all_rows, keep=("dir",))
    w.text(f"{subdir}/digest.md", digest(orders, all_rows, day))
    w.text(f"{subdir}/index.md", index(orders, day))
    return {"orders": orders, "rows": len(all_rows), "day": day.isoformat()}


# Keys our own builders never copy into the workspace (fixed at the source, so the Veil's redaction stays a backstop).
# `variant` is the reflex record's own key in the r1 library (`{"variant": v, ...}`). The Veil used to drop it as a hit
# (8 veil-violation events a night). Dropping it here keeps the workspace byte-identical to what the nights saw, so this
# is not an instrument change. Renaming it to `plan` (the name Jane's reading copy of r1 already uses, veil/reading.py)
# shows Jane a value earlier nights never had, a lineage-boundary change: the exam's `veil.reflex_key` (lineage 3+, D31).
RECORD_DROP = frozenset({"variant"})
RECORD_KEY = "variant"          # the reflex record key the exam's `veil.reflex_key` renames (lineage 3+, D31)


def exam_reflex_key(path: str | os.PathLike | None = None) -> str | None:
    """The lineage exam's `veil.reflex_key` (JH_EXAM, else pack/exam.json): the name Jane sees for the reflex record's
    `variant` key in order.json. None (lineages 1-2): the key is dropped. A name on the Veil's list is refused."""
    p = Path(path or os.environ.get("JH_EXAM") or Path(__file__).resolve().parents[1] / "pack" / "exam.json")
    try:
        key = (json.loads(p.read_text()).get("veil") or {}).get("reflex_key")
    except (OSError, ValueError):
        return None
    if key is None:
        return None
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z_]{0,30}", key) or lint(key, where="veil.reflex_key"):
        raise VeilError(f"exam veil.reflex_key {key!r}: not a plain lowercase name, or on the Veil's list")
    return key


def _reflex_record(v, rename: str | None = None):
    if not isinstance(v, dict):
        return v
    if not rename:
        return {k: x for k, x in v.items() if k not in RECORD_DROP}
    out = {}
    for k, x in v.items():   # renamed in place (key order kept), as Jane's reading copy of r1 shows it (veil/reading.py)
        if k != RECORD_KEY:
            out[k] = x
        elif rename not in v:
            out[rename] = x
    return out


def _one_shift(s: Shift, name: str, wo: str, bench: int, clock: ShiftClock, w: VeilWriter, rel: str, lab: str,
               max_frames: int, all_rows: list, reflex_key: str | None = None) -> dict:
    if is_dyn_shift(s):
        return _one_dyn_shift(s, name, wo, bench, clock, w, rel, max_frames)
    r = s.result
    hr = r.get("hook_results") or {}
    h = hr.get("crystal") or hr.get("jev") or {}
    fl = hr.get("floor") or {}
    out = outcome(r)
    atts = h.get("attempts") or []
    # frames
    frames_ok = set()
    fd = s.dir / "crystal_frames"
    if fd.is_dir():
        for p in sorted(fd.glob("*.jpg"))[:max_frames]:
            if w.jpeg(f"{rel}/frames/{p.name}", p.read_bytes()) is not None:
                frames_ok.add(p.name)
    # rows
    calls = []
    cf = s.dir / "jev_calls.jsonl"
    if cf.exists():
        for line in cf.read_text().splitlines():
            if line.strip():
                try:
                    calls.append(json.loads(line))
                except ValueError:
                    continue
    n_dec = 0
    first = None   # the row of the current decision point's own answer (the fast layer's or Jev's)
    asked = Counter()
    for c in calls:
        row = {k: c[k] for k in ROW_KEYS if k in c}
        if "sensors" not in row and "all_sensors" in c:
            row["sensors"] = c["all_sensors"]
        row["src"] = str(c.get("src", "l2"))
        row["who"] = who(c)
        row["time"] = clock.at(c.get("t_obs", c.get("t_apply")))
        row["work_order"] = name
        row["dir"] = f"{w.inside}/{rel}"
        row["log"] = [f"frames/{Path(p).name}" for p in c.get("log") or [] if Path(p).name in frames_ok]
        if c.get("kind") == "decide":
            # lineage 3+ (floor.escalation, D36): a record with `asked_after` is Jane asked again on the decision point
            # of the decide row before it, so it shares that row's next attempt, and an answer she changed is marked
            # `replaced_by` (it was not the step taken). Records without the key (lineages 1-2): one decision point per
            # decide row, as always.
            again = bool(c.get("asked_after")) and first is not None
            if not again:
                n_dec += 1
            nxt = atts[n_dec] if n_dec < len(atts) else None
            row["next_attempt"] = None if nxt is None else {"done": bool(nxt.get("success")),
                                                            "reason": nxt.get("reason") or ""}
            row["failure_kind"] = failure_kind(c.get("failure", ""))
            if not again:
                first = row
            elif c.get("ok") and c.get("choice") and c.get("choice") != first.get("choice"):
                first["replaced_by"] = row["who"]
        if c.get("kind") == "accept":
            row["check_kind"] = failure_kind(c.get("check", ""))[:50]
        row["order_outcome"] = out
        asked[(str(c.get("kind")), row["who"])] += 1
        all_rows.append(row)
    # the routine's own notes
    if (s.dir / "episode.log").exists():
        w.text(f"{rel}/shift.log", shift_log((s.dir / "episode.log").read_text(errors="replace"), clock))
    # the work order
    t_end = max([a.get("t1") or 0 for a in atts] + [r.get("policy_end_s") or 0])
    attempts = []
    for a in atts:
        jn = a.get("jev_next") or {}
        item = {"n": a.get("n"), "start": clock.at(a.get("t0")), "end": clock.at(a.get("t1")),
                "done": bool(a.get("success")), "reason": a.get("reason") or ""}
        if jn:
            item["next_step"] = {"action": jn.get("action"), "by": WHO.get(str(jn.get("src", "l2")), "Jev"),
                                 "reflex": jn.get("reflex")}
            if isinstance(jn.get("skill"), dict):   # D59 (floor.vla): the step carried the hand skill
                item["next_step"]["skill"] = {"name": "hand", "goal": jn["skill"].get("goal")}
        if isinstance(a.get("skill"), dict):   # D59: what the hand skill did (moves, times, how it ended)
            item["hand_skill"] = {k: a["skill"].get(k) for k in ("goal", "chunks", "s", "ms_p50", "ms_p95", "end")}
        for k, k2 in (("vary", "parameter_change"), ("reflex_pre", "recovery_before_back_off"),
                      ("reflex_run", "recovery"), ("back_off", "back_off")):
            if a.get(k) is not None:
                item[k2] = _reflex_record(a[k], reflex_key)
        attempts.append(item)
    params = (s.spec.get("params") or {})
    help_ = defaultdict(dict)
    for (kind, by), n in sorted(asked.items()):
        help_[kind][by] = n
    station, procedure = f"{lab}, bench {bench}, {s.task} station", s.task
    if (s.spec.get("crystal") or {}).get("view") == "narrow":   # D108 rule 3 (exam library_view, lineage 10+)
        station, procedure = narrow_station(s, lab, bench)
    order = {"work_order": name, "station": station, "procedure": procedure,
             "asked": params.get("prompt") or DEFAULT_ASK, "date": clock.start.date().isoformat(),
             "start": clock.at(0), "end": clock.at(t_end), "outcome": out,
             "routine_says": r.get("robot_reason") or ("done" if r.get("success_robot") else ""),
             "attempts": attempts, "questions": dict(help_), "library": h.get("library")}
    if fl.get("realtime_calls") is not None:
        order["calls_to_you"] = fl.get("realtime_calls")
    summary = fl.get("summary") or fl.get("shift_summary")
    if summary:
        order["shift_summary"] = summary
    if clock.lead:   # D110 ruling 3: the order opens before the robot's first motion (stagger)
        order["start"] = clock.opened()
    lib_err = library_errors(h)
    if lib_err is not None:   # D56 (lineage 4+): the library's own error counter; absent before (order.json unchanged)
        order["library_errors"] = lib_err
    w.json(f"{rel}/order.json", order)
    return {"wo": wo, "name": name, "cell": s.cell, "key": s.key, "outcome": out, "bench": bench,
            "date": order["date"], "start": order["start"], "end": order["end"], "attempts": len(atts),
            "questions": dict(help_), "dir": str(s.dir),
            **({"library_errors": lib_err} if lib_err is not None else {})}


STATION_FALLBACK = "the work cell"   # floor.escalation FT_STATION_FALLBACK


def narrow_station(s: Shift, lab: str, bench: int) -> tuple[str, str]:
    """D108 rule 3 (exam `library_view: "narrow"`, the cell's spec `crystal.view`): the order names its station by the
    station's label and its procedure by the kind token the library is given (floor/view.py): a lab procedure keeps
    its name (P4a: "P4a station", procedure "P4a"), every kit task is procedure "kit" at "<lab>, bench N, <label>",
    the label being the task's own station_label (spec ft_station) when it passes the Veil and does not name the
    task, else "the work cell". Never the task id."""
    if re.fullmatch(r"P\d[a-z]?", s.task):
        return f"{lab}, bench {bench}, {s.task} station", s.task
    label = str(s.spec.get("ft_station") or "").strip()
    if not label or lint(label, where="station label") or re.search(rf"(?<![A-Za-z0-9]){re.escape(s.task)}(?![0-9])",
                                                                   label, re.IGNORECASE):
        label = STATION_FALLBACK
    return f"{lab}, bench {bench}, {label}", "kit"


def library_errors(h: dict) -> dict | None:
    """{total, by_kind} from the hook's l1_errors (floor.liberrors, D56), or None when the shift has no count (every
    library without take_errors). A kind name the Veil would not pass is counted as "other"."""
    errs = h.get("l1_errors")
    if not isinstance(errs, dict):
        return None
    by: Counter = Counter()
    for k, v in errs.items():
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            by[str(k) if not hits(str(k)) and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", str(k)) else "other"] += v
    return {"total": int(sum(by.values())), "by_kind": dict(sorted(by.items()))}


def _errors_line(orders: list[dict]) -> list[str]:
    """index/digest: the library's error totals over the orders that carry a count (none carry one: no line)."""
    counted = [o for o in orders if o.get("library_errors") is not None]
    if not counted:
        return []
    by: Counter = Counter()
    for o in counted:
        by.update(o["library_errors"]["by_kind"])
    tot = sum(by.values())
    worst = sorted((o for o in counted if o["library_errors"]["total"]), key=lambda o: -o["library_errors"]["total"])
    return [f"library errors (calls the library absorbed and counted instead of answering): {tot} over "
            f"{len(counted)} orders" + (": " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())) if tot else "")
            + ("; most in " + ", ".join(f"{o['name']} {o['library_errors']['total']}" for o in worst[:3]) if worst else "")]


def index(orders: list[dict], day: dt.date) -> str:
    errs = any(o.get("library_errors") is not None for o in orders)   # D56: one more column, only with a count
    L = [f"# Shift logs, {day.isoformat()}", "",
         f"{len(orders)} work orders: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(o['outcome'] for o in orders).items())),
         *_errors_line(orders),
         "", "| work order | bench | start | end | outcome | attempts | questions (who answered) |"
         + (" library errors |" if errs else ""), "|---|---|---|---|---|---|---|" + ("---|" if errs else "")]
    for o in sorted(orders, key=lambda o: (o["start"] or "", o["bench"])):
        q = Counter()
        for kind, d in o["questions"].items():
            for by, n in d.items():
                q[by] += n
        le = o.get("library_errors")
        if o.get("kind") == "dynamics":
            outcome_cell = f"{o['outcome']} (score {o['run_score']:g})"
            att_cell = "-"
            q_cell = f"roll-stop ({o['action_latency_ms']}ms latency)"
        else:
            outcome_cell = o["outcome"]
            att_cell = str(o["attempts"])
            q_cell = ", ".join(f"{k} {v}" for k, v in sorted(q.items()))
        L.append(f"| {o['name']} | {o['bench']} | {o['start']} | {o['end']} | {outcome_cell} | {att_cell} | "
                 + q_cell + " |"
                 + ((f" {le['total']} |" if le is not None else " - |") if errs else ""))
    return "\n".join(L) + "\n"


def digest(orders: list[dict], rows: list[dict], day: dt.date) -> str:
    """Decision points grouped by failure kind x answer x what happened on the next attempt (cf. learning.novel.mine)."""
    tot = Counter(o["outcome"] for o in orders)
    L = [f"# Shift-log digest, {day.isoformat()}", "",
         f"work orders {len(orders)}: " + ", ".join(f"{k} {v}" for k, v in sorted(tot.items())), *_errors_line(orders),
         "", "## Questions by kind and who answered", ""]
    q = Counter((r.get("kind"), r.get("who")) for r in rows)
    L += [f"- {k}: {by} {n}" for (k, by), n in sorted(q.items(), key=lambda x: (str(x[0][0]), str(x[0][1])))]
    clusters: dict = defaultdict(lambda: defaultdict(Counter))
    for r in rows:
        if r.get("kind") != "decide" or r.get("replaced_by"):   # a replaced answer did not decide the next attempt
            continue
        fk = r.get("failure_kind") or "(no reason)"
        ans = f"{r.get('who')}:{r.get('choice') or '?'}"
        c = clusters[fk][ans]
        c["n"] += 1
        c["next_ok"] += bool((r.get("next_attempt") or {}).get("done"))
        c["order_done"] += r.get("order_outcome") == "done"
    L += ["", "## Decision points: failure kind -> answer -> next attempt worked / order done", "",
          "| failure kind | n | answers (next attempt worked / order done) |", "|---|---|---|"]
    for fk, d in sorted(clusters.items(), key=lambda x: -sum(c["n"] for c in x[1].values())):
        n = sum(c["n"] for c in d.values())
        parts = [f"{a} {c['n']} ({c['next_ok']}/{c['order_done']})" for a, c in sorted(d.items(), key=lambda x: -x[1]["n"])]
        L.append(f"| {fk} | {n} | {', '.join(parts)} |")
    acc: dict = defaultdict(Counter)
    for r in rows:
        if r.get("kind") == "accept":
            k = (r.get("id") or "?", r.get("check_kind") or "")
            acc[k][f"{r.get('who')}:{'GO_ON' if r.get('go_on') else 'STOP'}"] += 1
            acc[k]["order_done"] += r.get("order_outcome") == "done"
    L += ["", "## Good-enough checks: check -> answers (order done)", "", "| check | kind | answers | order done |",
          "|---|---|---|---|"]
    for (cid, ck), c in sorted(acc.items()):
        ans = ", ".join(f"{k} {v}" for k, v in sorted(c.items()) if k != "order_done")
        L.append(f"| {cid} | {ck} | {ans} | {c['order_done']} |")
    mon = Counter()
    for r in rows:
        if r.get("kind") in ("monitor", "hold"):
            mon[(r.get("kind"), r.get("who"), r.get("choice") or ("hand" if (r.get("hand") or 0) >= 0.65 else "clear"))] += 1
    L += ["", "## Watching the work area: kind, who, answer", ""]
    L += [f"- {k} / {by} / {ans}: {n}" for (k, by, ans), n in sorted(mon.items(), key=lambda x: tuple(map(str, x[0])))]
    bad = [o for o in orders if o.get("kind") != "dynamics" and o["outcome"] != "done"]
    if bad:
        L += ["", "## Orders not done or with a disturbed station", ""]
        L += [f"- {o['name']} ({o['outcome']}), {o['attempts']} attempt(s)" for o in sorted(bad, key=lambda o: o["name"])]
    dyn_orders = [o for o in orders if o.get("kind") == "dynamics"]
    if dyn_orders:
        L += ["", "## Roll-stop work orders", ""]
        L += [f"- {o['name']} ({o['action_latency_ms']}ms latency): {o['outcome']}, run score {o['run_score']:g}"
              for o in sorted(dyn_orders, key=lambda o: o["name"])]
    return "\n".join(L) + "\n"
