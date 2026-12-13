"""The task diversity ledger (D60): how varied the tasks Hegemon authors are, as effective numbers per axis.

    python3 -m tasks.diversity report [--write] [--json]   aggregates over (a) every task ever authored, (b) the tasks
                                                           that entered an exam, (c) the ready pool, and per authoring
                                                           batch; --write puts the section into lineages/FIRST-TIME.md
    python3 -m tasks.diversity check                        the ledger against the vocabulary and the task packages
    python3 -m tasks.diversity sync                         status from task.json `pool` and the exams, written back
    python3 -m tasks.diversity labels                       the public ledger's per-label counts (never the sealed part)
    python3 -m tasks.diversity lighting --step N [--gate]   the lighting mix of the READY Era-2 tasks (D99 note 9)
    python3 -m tasks.diversity reseal [--dry-run]           held-out entries to the sealed supplement and back (the
                                                           freeze runs it; counts only, exit 2 on a read/write problem)
    python3 -m tasks.diversity unsealed                     public entries without a package (exit 1 when any)

`tasks/diversity-ledger.json` holds authoring metadata only, one entry per task ever authored (the known task P4a
included): the actions its goal needs (`verbs`), the objects the robot acts on (`objects`: class, colour, material,
state), the kind of room (`scene_type`), the light (`lighting_label`), the kit recovery its challenge calls for
(`challenge_recovery`), its `status` and `lineage`, and its authoring `batch`. Every value of a controlled field comes
from the ledger's own `vocabulary`; a new value is added there first, with a one-line definition.

Held-out tasks have their entries ONLY in the sealed supplement (SEALED, dir 0700, never in the repo). The computation
merges both and outputs aggregate numbers only: no task id, title or label of a set that contains a sealed entry.

Leak rule: the numbers come from task specs (authoring metadata), never from a scored result, and they are aggregate
counts only. The effective number is night.diversity.effective_number (Hill q=1 = exp of the Shannon entropy of the
shares); each task weighs 1, a task with two verbs counts under both.

The contract (briefs/first-time-contract.md): every new task adds its ledger entry in the same commit as its package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from night.diversity import axis_counts, effective_number
from tasks import tid as TIDS

REPO = Path(__file__).resolve().parents[1]
LEDGER = REPO / "tasks" / "diversity-ledger.json"
SEALED = Path(os.environ.get("JH_DIVERSITY_SEALED", "/data/jane-hegemon/sealed/diversity/heldout.json"))
FIRST_TIME = REPO / "lineages" / "FIRST-TIME.md"
SCHEMA = "jane-hegemon.task-diversity/v1"
STATUSES = ("ready", "dropped", "pending", "in-exam", "graduated")
IN_EXAM = ("in-exam", "graduated")
TID = TIDS.TID_RE

# the axes: name -> what of an entry it reads. `task` is n by construction (each task weighs 1): reported, never the
# weakest. The steering axes are the rest.
AXES = {
    "task": lambda e: e["task"],
    "verb": lambda e: sorted(set(e.get("verbs") or [])),
    "object": lambda e: sorted({o["class"] for o in e.get("objects") or []}),
    "scene": lambda e: e.get("scene_type"),
    "lighting": lambda e: e.get("lighting_label"),
    "recovery": lambda e: e.get("challenge_recovery"),
}
STEER = ("verb", "object", "scene", "lighting", "recovery")
# The operator's target (D60): effective-number growth every lineage on every axis over the tasks that entered an exam
# (a target, not a gate). Per lineage, until the axis nears its vocabulary's size.
TARGET = {"verb": 1.0, "object": 2.0, "scene": 1.0, "lighting": 0.5, "recovery": 0.5}
MARK_O, MARK_C = "<!-- tasks.diversity: report -->", "<!-- /tasks.diversity: report -->"


# ------------------------------------------------------------------------------------------------ load
def load(path: Path = LEDGER) -> dict:
    d = json.loads(Path(path).read_text())
    if d.get("schema") != SCHEMA:
        raise ValueError(f"{path}: schema {d.get('schema')!r}, want {SCHEMA}")
    return d


def load_sealed(path: Path | None = None) -> list[dict] | None:
    """The held-out entries, or None when the supplement is not readable here (CI, another host)."""
    p = Path(path or SEALED)
    try:
        return list(json.loads(p.read_text()).get("tasks") or [])
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------------------------------------ check
def check(ledger: dict, tasks_dir: Path = REPO / "tasks", sealed: list[dict] | None = None) -> list[str]:
    """Problems: an entry with a value outside the vocabulary or a missing field, a duplicate, a task package without
    an entry, a sealed task with a public entry or package."""
    voc = ledger.get("vocabulary") or {}
    allowed = {k: set((voc.get(k) or {}).keys()) for k in ("verbs", "scene_type", "lighting_label",
                                                            "challenge_recovery", "batch")}
    out, seen = [], set()
    entries = list(ledger.get("tasks") or [])
    for e in entries + list(sealed or []):
        t = e.get("task", "?")
        if t in seen:
            out.append(f"{t}: two entries")
        seen.add(t)
        for k in ("task", "batch", "lineage", "status", "verbs", "objects", "scene_type", "lighting_label",
                  "challenge_recovery"):
            if e.get(k) in (None, "", []):
                out.append(f"{t}: {k} missing")
        if e.get("status") not in STATUSES:
            out.append(f"{t}: status {e.get('status')!r} not in {STATUSES}")
        for v in e.get("verbs") or []:
            if v not in allowed["verbs"]:
                out.append(f"{t}: verb {v!r} not in the vocabulary")
        for k in ("scene_type", "lighting_label", "challenge_recovery", "batch"):
            if e.get(k) is not None and e.get(k) not in allowed[k]:
                out.append(f"{t}: {k} {e.get(k)!r} not in the vocabulary")
        for o in e.get("objects") or []:
            miss = [k for k in ("class", "colour", "material", "state") if not o.get(k)]
            if miss:
                out.append(f"{t}: an object without {miss}")
    pkgs = sorted(p.parent.name for p in Path(tasks_dir).glob("T*/task.json") if TID.match(p.parent.name))
    public = {e.get("task") for e in entries}
    for t in pkgs:
        if t not in public:
            out.append(f"{t}: a task package without a ledger entry (add it in the same commit as the package)")
    for e in sealed or []:
        if e.get("task") in public or e.get("task") in pkgs:
            out.append("a sealed entry is also public (entry or package)")
    return out


# ------------------------------------------------------------------------------------------------ status
def exam_status(tid: str, exams: dict[int, dict]) -> tuple[str, int] | None:
    """('in-exam', N) when lineage N's exam has the task in its first_time block; ('graduated', M) when a later exam
    carries it among its known tasks (anywhere outside first_time); None when no exam has it."""
    entered = None
    for n in sorted(exams):
        ft = exams[n].get("first_time") or {}
        if tid in (ft.get("dev") or []) or tid in (ft.get("tasks") or {}):
            entered = entered or n
    if entered is None:
        return None
    for n in sorted(exams):
        if n > entered:
            rest = {k: v for k, v in exams[n].items() if k != "first_time"}
            if re.search(rf"\b{tid}\b", json.dumps(rest)):
                return "graduated", entered
    return "in-exam", entered


def derive_status(entry: dict, tasks_dir: Path, exams: dict[int, dict]) -> str:
    """An exam beats the package's pool; the package's `pool` (ready / dropped / pending) beats the ledger; without
    either the ledger's own status stays (lineage-3 tasks predate `pool`)."""
    t = entry["task"]
    if not TID.match(t):
        return entry["status"]
    ex = exam_status(t, exams)
    if ex:
        return ex[0]
    p = Path(tasks_dir) / t / "task.json"
    if p.exists():
        pool = json.loads(p.read_text()).get("pool")
        if pool in ("ready", "dropped", "pending"):
            return pool
    return entry["status"]


def load_exams(repo: Path = REPO) -> dict[int, dict]:
    out = {}
    for p in sorted((Path(repo) / "pack" / "exams").glob("lineage-*.json")):
        m = re.match(r"lineage-(\d+)\.json$", p.name)
        if m:
            out[int(m.group(1))] = json.loads(p.read_text())
    return out


def sync(ledger: dict, tasks_dir: Path = REPO / "tasks", exams: dict[int, dict] | None = None) -> list[str]:
    """Status of every public entry from its sources (in place). -> what changed."""
    exams = load_exams() if exams is None else exams
    changed = []
    for e in ledger.get("tasks") or []:
        st = derive_status(e, tasks_dir, exams)
        if st != e.get("status"):
            changed.append(f"{e['task']}: {e.get('status')} -> {st}")
            e["status"] = st
    return changed


# ------------------------------------------------------------------------------------------------ aggregates
def axes_of(entries: list[dict]) -> dict:
    """{axis: {"effective", "distinct"}} over the entries (each task weighs 1). Numbers only."""
    out = {}
    for name, get in AXES.items():
        c = axis_counts(entries, get)
        out[name] = {"effective": round(effective_number(c), 2), "distinct": len(c)}
    return out


def sets(public: list[dict], sealed: list[dict] | None) -> dict[str, list[dict]]:
    allt = public + list(sealed or [])
    return {"all": allt,
            "in_exam": [e for e in allt if e.get("status") in IN_EXAM],
            "ready": [e for e in allt if e.get("status") == "ready"]}


def weakest(axes: dict) -> str:
    """The steering axis with the lowest effective number (ties: the fewest distinct values, then STEER order)."""
    return min(STEER, key=lambda a: (axes[a]["effective"], axes[a]["distinct"], STEER.index(a)))


def report(ledger: dict, sealed: list[dict] | None) -> dict:
    """The aggregates (numbers only; safe to publish): per set, per batch, the weakest axis, the target."""
    public = list(ledger.get("tasks") or [])
    ss = sets(public, sealed)
    out_sets = {k: {"n": len(v), "axes": axes_of(v)} for k, v in ss.items()}
    batches = {}
    for b in ledger.get("batch_order") or []:
        es = [e for e in ss["all"] if e.get("batch") == b]
        batches[b] = {"n": len(es), "axes": axes_of(es)}
    w_exam = weakest(out_sets["in_exam"]["axes"]) if ss["in_exam"] else None
    w_all = weakest(out_sets["all"]["axes"]) if ss["all"] else None
    body = {"sets": out_sets, "batches": batches, "sealed_merged": sealed is not None,
            "weakest": {"in_exam": w_exam, "all": w_all, "ready": weakest(out_sets["ready"]["axes"]) if ss["ready"] else None},
            "target_per_lineage": TARGET}
    body["sha"] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    return body


def event(rep: dict) -> dict:
    """The console's `task-diversity` event (docs/observability): aggregate effective numbers per axis."""
    def flat(s):
        return {"n": s["n"], "axes": {a: v["effective"] for a, v in s["axes"].items()},
                "distinct": {a: v["distinct"] for a, v in s["axes"].items()}}
    return {"event": "task-diversity", "side": "system", "actor": "lineages", "ledgerSha": rep["sha"],
            "sets": {k: flat(v) for k, v in rep["sets"].items()},
            "batches": {k: flat(v) for k, v in rep["batches"].items()},
            "weakest": rep["weakest"], "target": rep["target_per_lineage"], "sealedMerged": rep["sealed_merged"],
            "summary": (f"task diversity (effective number) over tasks in exams: "
                        + ", ".join(f"{a} {rep['sets']['in_exam']['axes'][a]['effective']:g}" for a in STEER)
                        + f"; weakest {rep['weakest']['in_exam']}")}


# ------------------------------------------------------------------------------------------------ the markdown
def _row(label: str, s: dict) -> str:
    if not s["n"]:
        return f"| {label} | 0 | " + " | ".join("none yet" for _ in AXES) + " |"
    return (f"| {label} | {s['n']} | "
            + " | ".join(f"{s['axes'][a]['effective']:.2f} ({s['axes'][a]['distinct']})" for a in AXES) + " |")


def section(rep: dict, ledger: dict) -> str:
    """lineages/FIRST-TIME.md's "Task diversity" section (aggregate numbers only)."""
    voc = ledger.get("vocabulary") or {}
    w = rep["weakest"]["in_exam"] or rep["weakest"]["all"]
    head = "| set | tasks | " + " | ".join(AXES) + " |\n|---|---|" + "---|" * len(AXES)
    rows = [_row("(a) every task ever authored", rep["sets"]["all"]),
            _row("(b) tasks that entered an exam (in-exam or graduated, held-out included)", rep["sets"]["in_exam"]),
            _row("(c) the ready pool", rep["sets"]["ready"])]
    rows += [_row(f"batch: {b}", s) for b, s in rep["batches"].items()]
    sizes = {"verb": len(voc.get("verbs") or {}), "scene": len(voc.get("scene_type") or {}),
             "lighting": len(voc.get("lighting_label") or {}), "recovery": len(voc.get("challenge_recovery") or {})}
    tgt = ", ".join(f"{a} +{v:g}" for a, v in TARGET.items())
    sealed = "" if rep["sealed_merged"] else (" **The sealed supplement was not readable where this was written: (a), "
                                              "(b) and the L3 batch lack the held-out tasks.**")
    return f"""{MARK_O}
## Task diversity (effective number per axis)

Written by `python3 -m tasks.diversity report --write` (also run by the lineage driver, `scripts/lineages.py`, when the
ledger changes; D60). Each cell: the **effective number** (Hill q=1 = exp of the Shannon entropy of the shares: k equally
common values give k) and, in brackets, the number of distinct values. Computed from the task specs' authoring metadata
in `tasks/diversity-ledger.json` plus the sealed held-out supplement, never from a scored result; aggregate numbers only.
Each task weighs 1 (`task` is therefore the task count); a task needing two verbs counts under both; `object` counts
the classes of the objects the robot acts on. Vocabulary sizes: verb {sizes['verb']}, scene {sizes['scene']}, lighting
{sizes['lighting']}, recovery {sizes['recovery']}.{sealed}

{head}
{chr(10).join(rows)}

**Weakest axis** over the tasks in exams: **{w}** (over every task authored: {rep['weakest']['all']}; over the
ready pool: {rep['weakest']['ready']}).

**Target (a target, not a gate):** the effective number over the tasks that entered an exam grows every lineage on every
axis, per lineage:
{tgt},
until an axis nears its vocabulary's size. Why these numbers: a lineage adds at least 4 tasks to
the exam set; one verb, scene or object class new to the set, carried by a quarter of a batch, adds about +1 to that
axis's effective number at the current set size; lighting (4 labels) and recovery (5 kit recoveries) have small
vocabularies, so +0.5 a lineage reaches their ceiling in about five lineages instead of one.

**Steering rule:** every authoring batch names the weakest axis above in its brief and authors toward it (at least half
of the batch adds a value on that axis that is rare or absent in the tasks that entered an exam), and its yield row
reports the axis it targeted.
{MARK_C}
"""


def write_section(text: str, sec: str) -> str:
    if MARK_O in text and MARK_C in text:
        i, j = text.index(MARK_O), text.index(MARK_C) + len(MARK_C)
        return text[:i] + sec.rstrip("\n") + text[j:]
    return text.rstrip("\n") + "\n\n" + sec


# ------------------------------------------------------------------------------------------------ lighting mix
# D99 note 9 (lighting is not a way around the realism canary): over the Era-2 tasks that would enter a step's exam
# (READY, by family). Rule A: `dim` is at most half overall. Rule B: each family with READY tasks has at least one
# that is not `dim`. Rule C (step 2 on): each such family has at least one `bright` or `variable` task.
# Step 1 reports only (never blocks); step 2 and later gate (scripts/era2.py plan: B/C hold the family, A the step).
LIT = ("bright", "variable")
LABELS_LIT = ("normal", "dim", "bright", "variable")


def lighting_mix(step: int, tasks: dict[str, list[tuple[str, str]]]) -> dict:
    """tasks: {family: [(task id, lighting_label), ...]} (the READY Era-2 tasks per family). -> {step, gate,
    per_family: {family: {label: n}}, overall: {label: n}, n, violations: [{rule, family, tasks, message}]}.
    `gate` is False at step 1 (report only)."""
    per, overall, viol = {}, {}, []
    for f in sorted(tasks, key=str):
        c: dict[str, int] = {}
        for _t, lb in tasks[f]:
            c[lb or "?"] = c.get(lb or "?", 0) + 1
            overall[lb or "?"] = overall.get(lb or "?", 0) + 1
        per[str(f)] = dict(sorted(c.items()))
    n = sum(overall.values())
    dim = sorted(t for f in tasks for t, lb in tasks[f] if lb == "dim")
    if n and 2 * len(dim) > n:
        viol.append({"rule": "A", "family": None, "tasks": dim,
                     "message": f"rule A: {len(dim)} of {n} READY Era-2 tasks are dim (at most half): {', '.join(dim)}"})
    for f in sorted(tasks, key=str):
        ts = [(t, lb) for t, lb in tasks[f] if lb in LABELS_LIT]
        if not ts:   # no labelled task (no ledger entry: `check` flags the package) -> counted, no B/C verdict
            continue
        ids = sorted(t for t, _ in ts)
        if all(lb == "dim" for _t, lb in ts):
            viol.append({"rule": "B", "family": str(f), "tasks": ids,
                         "message": f"rule B: family {f} has no READY task that is not dim ({', '.join(ids)})"})
        if step >= 2 and not any(lb in LIT for _t, lb in ts):
            viol.append({"rule": "C", "family": str(f), "tasks": ids,
                         "message": f"rule C: family {f} has no bright or variable task ({', '.join(ids)})"})
    return {"step": step, "gate": step >= 2, "n": n, "overall": dict(sorted(overall.items())), "per_family": per,
            "violations": viol}


def lighting_text(mix: dict) -> list[str]:
    """The plan's lines for the mix (one overall line, one per family, one per violation)."""
    def fmt(c):
        return ", ".join(f"{k} {v}" for k, v in c.items()) or "none"
    head = (f"  lighting mix (D99 note 9; {'gate' if mix['gate'] else 'report only at step 1'}): {mix['n']} READY Era-2 "
            f"tasks: {fmt(mix['overall'])}")
    out = [head] + [f"    family {f}: {fmt(c)}" for f, c in mix["per_family"].items()]
    out += [f"    {'GATE' if mix['gate'] else 'note'}: {v['message']}" for v in mix["violations"]]
    return out


def ready_era2(ledger: dict) -> dict[str, list[tuple[str, str]]]:
    """The public ledger's READY Era-2 tasks (an entry with a `family` string) by family."""
    out: dict[str, list[tuple[str, str]]] = {}
    for e in ledger.get("tasks") or []:
        if e.get("family") and e.get("status") == "ready":
            out.setdefault(str(e["family"]), []).append((e["task"], e.get("lighting_label") or "?"))
    return out


# ------------------------------------------------------------------------------------------------ reseal
# A TID entry belongs where its package is: a package in tasks/ -> the public ledger; no package (the freeze `git rm`s
# the held-out ones) -> the sealed supplement only. P4a (the known task, not a TID; no package in tasks/) never moves.
def _has_package(tasks_dir: Path, t) -> bool:
    return (Path(tasks_dir) / str(t) / "task.json").is_file()


def _moves(t) -> bool:
    return isinstance(t, str) and bool(TID.match(t))


def unsealed_public(ledger: dict, tasks_dir: Path = REPO / "tasks") -> int:
    """The number of public TID entries without a package in tasks_dir (a held-out entry left public). Count only."""
    return sum(1 for e in ledger.get("tasks") or []
               if _moves(e.get("task")) and not _has_package(tasks_dir, e["task"]))


def plan_reseal(public: list[dict], sealed: list[dict], tasks_dir: Path) -> tuple[list[dict], list[dict], dict]:
    """-> (new public entries, new sealed entries, counts). Pure. A public TID entry without a package moves to the
    sealed supplement (appended); a sealed TID entry whose package is present moves back (appended to the public
    entries). Two copies of one task: the copy on the side the task belongs to is kept, the other dropped (counted;
    `differing` when the two are not equal). Order is kept otherwise, so a no-op plan returns the inputs' order."""
    n = {"moved_to_sealed": 0, "moved_back": 0, "duplicates_dropped": 0, "differing": 0}
    sealed_by: dict[str, dict] = {}
    for e in sealed:
        sealed_by.setdefault(e.get("task"), e)
    public_by: dict[str, dict] = {}
    for e in public:
        public_by.setdefault(e.get("task"), e)

    def dup(kept: dict, dropped: dict) -> None:
        n["duplicates_dropped"] += 1
        n["differing"] += kept != dropped

    new_pub, to_sealed, sealed_ids = [], [], set(sealed_by)
    for e in public:
        t = e.get("task")
        if _moves(t) and not _has_package(tasks_dir, t):
            if t in sealed_ids:
                dup(sealed_by[t], e)
            else:
                to_sealed.append(e)
                sealed_ids.add(t)
                n["moved_to_sealed"] += 1
        else:
            new_pub.append(e)
    kept_pub = {e.get("task"): e for e in new_pub}
    new_sea, back = [], []
    for e in sealed:
        t = e.get("task")
        if _moves(t) and _has_package(tasks_dir, t):
            if t in kept_pub:
                dup(kept_pub[t], e)
            else:
                back.append(e)
                kept_pub[t] = e
                n["moved_back"] += 1
        else:
            new_sea.append(e)
    return new_pub + back, new_sea + to_sealed, n


def _dump(d: dict) -> str:
    """Exactly the format `sync` writes (diff-minimal)."""
    return json.dumps(d, indent=1, ensure_ascii=False) + "\n"


def _atomic_write(path: Path, text: str, mode: int) -> None:
    """temp file in the same dir (owned by the caller, `mode` from its creation), fsync, rename over `path`."""
    import tempfile
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _fail(what: str, ex: BaseException) -> int:
    # the leak rule: no content of either file in a message (the exception class only, never its text)
    print(f"refusing: {what} ({type(ex).__name__}); nothing moved", file=sys.stderr)
    return 2


def reseal_cli(ledger_path: Path, sealed_path: Path, tasks_dir: Path, dry_run: bool = False) -> int:
    """The `reseal` command: fail closed (exit 2) on any read/write problem; prints counts only."""
    try:
        led = load(ledger_path)
        if not isinstance(led.get("tasks"), list):
            raise ValueError("tasks is not a list")
    except (OSError, ValueError) as ex:
        return _fail("the public ledger could not be read", ex)
    if not Path(tasks_dir).is_dir() or not any(Path(tasks_dir).glob("T*/task.json")):
        # a wrong tasks dir would seal every public entry
        print("refusing: no task package under the tasks dir; nothing moved", file=sys.stderr)
        return 2
    doc = None
    try:
        if sealed_path.exists():
            doc = json.loads(sealed_path.read_text())
            if not isinstance(doc, dict) or not isinstance(doc.get("tasks", []), list):
                raise ValueError("not a supplement")
    except (OSError, ValueError) as ex:
        return _fail("the sealed supplement could not be read", ex)
    sealed = list((doc or {}).get("tasks") or [])
    public = list(led["tasks"])
    new_pub, new_sea, n = plan_reseal(public, sealed, tasks_dir)
    pub_changed, sea_changed = new_pub != public, new_sea != sealed
    line = (f"reseal: {n['moved_to_sealed']} moved to sealed, {n['moved_back']} moved back, "
            f"{n['duplicates_dropped']} duplicate(s) dropped ({n['differing']} differing)")
    if dry_run or not (pub_changed or sea_changed):
        print(line + ("; dry run, nothing written" if dry_run else "; nothing to write"))
        return 0
    try:
        if sea_changed:
            d = sealed_path.parent
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            m = d.stat().st_mode & 0o777
            if m & 0o077:
                os.chmod(d, m & 0o700)   # tighten only (never widen what the owner set)
            out = dict(doc) if doc is not None else {"schema": SCHEMA, "tasks": []}
            # the entries moving back stay sealed until the public ledger has them: a crash in between leaves a
            # duplicate (the next reseal drops it), never a lost entry
            gained = [e for e in new_sea if e not in sealed]
            interim = sealed + gained
            if interim != sealed:
                out["tasks"] = interim
                _atomic_write(sealed_path, _dump(out), 0o600)
        if pub_changed:
            mode = ledger_path.stat().st_mode & 0o777
            _atomic_write(ledger_path, _dump({**led, "tasks": new_pub}), mode)
        if sea_changed and new_sea != interim:
            out["tasks"] = new_sea
            _atomic_write(sealed_path, _dump(out), 0o600)
    except OSError as ex:
        return _fail("a ledger file could not be written", ex)
    print(line + "; written")
    return 0


# ------------------------------------------------------------------------------------------------ CLI
def labels(ledger: dict) -> dict:
    """Per-label counts of the PUBLIC ledger only (never merged with the sealed supplement)."""
    es = list(ledger.get("tasks") or [])
    return {a: dict(sorted(axis_counts(es, g).items(), key=lambda kv: -kv[1])) for a, g in AXES.items() if a != "task"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tasks.diversity", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("report", "check", "sync", "labels", "lighting", "reseal", "unsealed"))
    ap.add_argument("--step", type=int, default=1, help="lighting: the Era-2 step (1 reports only; 2+ gates)")
    ap.add_argument("--gate", action="store_true", help="lighting: exit 1 on a violation at a gating step")
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--sealed", default=None, help="the sealed supplement (default: SEALED; JH_DIVERSITY_SEALED)")
    ap.add_argument("--write", action="store_true", help="report: write the section into lineages/FIRST-TIME.md")
    ap.add_argument("--first-time", default=str(FIRST_TIME))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--tasks-dir", default=None, help="reseal / unsealed: the task packages (default: the ledger's dir)")
    ap.add_argument("--dry-run", action="store_true", help="reseal: counts only, nothing written")
    a = ap.parse_args(argv)
    tasks_dir = Path(a.tasks_dir) if a.tasks_dir else Path(a.ledger).parent
    if a.cmd == "reseal":
        return reseal_cli(Path(a.ledger), Path(a.sealed) if a.sealed else SEALED, tasks_dir, a.dry_run)
    if a.cmd == "unsealed":
        try:
            k = unsealed_public(load(Path(a.ledger)), tasks_dir)
        except (OSError, ValueError) as ex:
            return _fail("the public ledger could not be read", ex)
        print(f"unsealed public entries (a public entry without its package): {k}")
        return 1 if k else 0
    led = load(Path(a.ledger))
    sealed = load_sealed(Path(a.sealed) if a.sealed else None)
    if a.cmd == "check":
        probs = check(led, Path(a.ledger).parent, sealed)
        print("\n".join(probs) if probs else f"ok: {len(led['tasks'])} public entries"
              + (f" + {len(sealed)} sealed" if sealed is not None else " (sealed supplement not readable here)"))
        return 1 if probs else 0
    if a.cmd == "sync":
        ch = sync(led, Path(a.ledger).parent)
        if ch:
            Path(a.ledger).write_text(json.dumps(led, indent=1, ensure_ascii=False) + "\n")
        print("\n".join(ch) if ch else "in sync")
        return 0
    if a.cmd == "labels":
        print(json.dumps(labels(led), indent=1))
        return 0
    if a.cmd == "lighting":
        mix = lighting_mix(a.step, ready_era2(led))
        print(json.dumps(mix, indent=1) if a.json else "\n".join(lighting_text(mix)))
        return 1 if (a.gate and mix["gate"] and mix["violations"]) else 0
    rep = report(led, sealed)
    if a.write:
        p = Path(a.first_time)
        p.write_text(write_section(p.read_text(), section(rep, led)))
    print(json.dumps(rep, indent=1) if a.json else section(rep, led))
    return 0


if __name__ == "__main__":
    sys.exit(main())
