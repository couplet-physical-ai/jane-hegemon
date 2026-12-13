#!/usr/bin/env python3
"""D90: train cells that are unreachable by construction are repaired at each boundary (lineage 8 on; train only).

    python3 scripts/trainrepair.py --lineage 7            # the dead cells of lineage 7's train block (L6 + L7 records)
    python3 scripts/trainrepair.py --lineage 7 --plan     # + the 7 -> 8 repair plan (lineage 8's train block)
        [--runs /data/jane-hegemon/runs] [--exams pack/exams] [--out /tmp/plan.json]

Read-only: it reads recorded episodes (spec.json, result.json, episode.log) under RUNS/lineage-{N-1,N}, the exams and
task packages; it writes only --out.

1. Dead (records). A train cell (task, condition, profile, seed) of the outgoing lineage m is unreachable by
   construction when every valid recorded episode of it in lineages m-1 and m failed with a construction-defect reason
   (D90_REASONS: `release_unreachable` in its episode.log), with at least D90_MIN_EPISODES such episodes from at least
   D90_MIN_LIBRARIES distinct libraries. Its slot (task, condition, profile, train rep r) is repaired in lineage n when
   no offline pose model applies to it (amendment 2: graduation already rotated the dead seed out, so a jam slot's
   incoming seed is judged by the pose screen alone, never replaced for its predecessor's record).
2. Pose screen (D90 amendment, Hegemon Nov 22). A jam cell's laid-out box pose is deterministic per (task, condition,
   seed) and computed offline by tasks.kit.layout (pure stdlib; it reproduces every recorded L6/L7 jam layout). Every
   incoming jam train seed whose box lands >= D90_SHORT_MM short of the dock centre (routine_cfg.place.center x) is
   predicted dead and its slot is repaired, unless a recorded success of the same (task, condition) in lineages
   m-1..m laid its box at least that short (amendment 2, Hegemon Nov 22 06:00Z: the reach edge is per dock; a held-out task's is
   about -3.3 mm and T490 succeeds short of its centre, so a seed inside a task's observed success range is never
   predicted dead).
3. Repair. The slot's lineage-n seed is replaced by a fresh seed of the same (task, condition, profile): offsets drawn in
   a fixed random order (D90_SEED) from the task's D90 page, the top page of its train range, which the graduation
   allocator never hands out (scripts/lineages.py graduation_plan reserves it), skipping D41's +16..+19 and every seed an
   earlier D90 repair used. A draw is accepted when its box lands >= D90_PAST_MM past the dock centre, or at least
   D90_FLOOR_MARGIN_MM past the task's success floor (jam conditions; other conditions: no pose screen). After D90_MAX_DRAWS rejected draws the slot is dropped without replacement.
   Every replacement is marked `teacher: pending`: the scripted-teacher learnability check (tasks.validate check 1)
   runs the episode in Isaac on a box, so it is never run here.
4. The exam carries it as `graduated.tasks[TID].train_repair = {"<cond>/<profile>": {"<rep>": {"seed": S | null, ...}}}`;
   stage/firsttime.py graduated_cells honours it once lineages/lineage-8/boundary.patch has landed (D81).
Never touched: dev, guard, held-out and first-time cells (only graduated tasks' train cells are read or changed).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
RUNS = Path(os.environ.get("JH_RUNS", str(ROOT / "runs")))

D90_FROM_LINEAGE = 8               # the 7 -> 8 boundary and every later one
D90_SEED = "D90-18ac744e90759323"  # fixed now (Nov 22), never changed
D90_REASONS = ("release_unreachable",)   # construction-defect failure reasons (a later decision may name more)
D90_MIN_EPISODES = 8
D90_MIN_LIBRARIES = 3
D90_MAX_DRAWS = 5
D90_SHORT_MM = 1.0                 # pose screen: a jam box laid >= 1.0 mm short of the dock centre is predicted dead
D90_PAST_MM = 1.0                  # a replacement jam seed must lay its box >= 1.0 mm past the dock centre
D90_FLOOR_MARGIN_MM = 0.5          # amendment 2: ... or >= 0.5 mm past the task's success floor (see success_floor)
RESERVED = (16, 19)                # D41 smoke/test offsets
TRAIN_RANGE = (940100, 940999)     # stage/exam.py SPLITS train
CELL_DIR = re.compile(r"^(T\d{3,4})-.+-s(\d{6})$")   # an episode dir: <TID>-<cond>-<profile>-s<seed>


def _ft():
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from stage import firsttime  # noqa: PLC0415  (stdlib only)
    return firsttime


def _kit_layout():
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tasks.kit import layout  # noqa: PLC0415  (stdlib only)
    return layout


def is_jam(cond: str) -> bool:
    return "jam" in str(cond)


# ------------------------------------------------------------------------------------------------ train cells
def train_cells(exam: dict) -> list[dict]:
    """The exam's graduated tasks' train cells (the day shifts' and rehearsals' known-task cells), each with its slot:
    {tid, condition, profile, rep, seed, offset}. A cell `train_repair` replaced carries its drawn seed; one it dropped
    is left out. P4a's own train cells are not graduated cells and are never repaired."""
    FT = _ft()
    g = (exam.get("graduated") or {}).get("tasks") or {}
    n = int((exam.get("seeds") or {}).get("train_reps") or 0)
    out = []
    for tid in sorted(g):
        spec = g[tid]
        win = (spec.get("offsets") or {}).get("train")
        if not win or n <= 0:
            continue
        lo, hi = int(win[0]), int(win[1])
        for c in spec["conditions"]:
            for p in spec["profiles"]:
                fix = (spec.get("train_repair") or {}).get(f"{c}/{p}") or {}
                for r in range(n):
                    if lo + r > hi:
                        break
                    seed = FT.seed_of("train", spec, f"{tid}/{c}/{p}", lo + r)
                    if str(r) in fix:
                        if (fix[str(r)] or {}).get("seed") is None:
                            continue
                        seed = int(fix[str(r)]["seed"])
                    out.append({"tid": tid, "condition": c, "profile": p, "rep": r, "seed": seed, "offset": lo + r})
    return out


def cell_key(c: dict) -> str:
    return f"{c['tid']}/{c['condition']}/{c['profile']}|{c['seed']}"


# ------------------------------------------------------------------------------------------------ records
def scan(runs: Path, lineages: list[int], wanted: set[tuple[str, int]]) -> dict[tuple, list[dict]]:
    """Recorded episodes of the wanted (task, seed) cells under runs/lineage-k: {(tid, cond, profile, seed): [episode]},
    deduplicated by real path (links are not followed). An episode: its lineage, library, valid, success, the
    D90_REASONS its episode.log names. A dir without a result.json is not a recorded episode."""
    out: dict[tuple, list[dict]] = {}
    seen: set[str] = set()
    for k in lineages:
        base = runs / f"lineage-{k}"
        if not base.is_dir():
            continue
        for d, dirs, files in os.walk(base):
            m = CELL_DIR.match(os.path.basename(d))
            if "spec.json" not in files or not m:
                continue
            dirs[:] = []
            if (m.group(1), int(m.group(2))) not in wanted:
                continue
            real = os.path.realpath(d)
            if real in seen or "result.json" not in files:
                continue
            seen.add(real)
            try:
                spec = json.loads(Path(d, "spec.json").read_text())
                res = json.loads(Path(d, "result.json").read_text())
            except (OSError, ValueError):
                continue
            kit = (spec.get("params") or {}).get("kit") or {}
            key = (kit.get("tid") or spec.get("task"), kit.get("condition") or spec.get("ft_condition"),
                   kit.get("profile") or spec.get("ft_profile"), int(kit.get("seed") or spec.get("seed") or 0))
            if (key[0], key[3]) not in wanted:
                continue
            reasons = set()
            lp = Path(d, "episode.log")
            if lp.exists():
                with open(lp, errors="replace") as f:
                    for line in f:
                        reasons |= {r for r in D90_REASONS if r in line}
            out.setdefault(key, []).append({
                "lineage": k, "dir": os.path.relpath(d, runs), "library": (spec.get("crystal") or {}).get("library"),
                "valid": bool(res.get("valid", True)), "success": bool(res.get("success")),
                "failure_mode": res.get("failure_mode"), "reasons": sorted(reasons)})
    return out


def verdict(eps: list[dict]) -> dict:
    """D90 rule 1 on one cell's recorded episodes."""
    valid = [e for e in eps if e["valid"]]
    bad = [e for e in valid if not e["success"] and e["reasons"]]
    libs = sorted({e["library"] for e in bad if e["library"]})
    dead = bool(valid) and len(bad) == len(valid) and len(bad) >= D90_MIN_EPISODES and len(libs) >= D90_MIN_LIBRARIES
    return {"valid": len(valid), "done": sum(e["success"] for e in valid), "defect": len(bad), "libraries": len(libs),
            "reasons": sorted({r for e in bad for r in e["reasons"]}), "dead": dead}


def dead_cells(exam_m: dict, m: int, runs: Path = RUNS) -> tuple[list[dict], dict]:
    """Lineage m's train cells that are unreachable by construction (records of lineages m-1 and m). -> (dead cells,
    per-cell verdicts of every train cell with a record)."""
    cells = train_cells(exam_m)
    recs = scan(runs, [m - 1, m], {(c["tid"], c["seed"]) for c in cells})
    verdicts, dead = {}, []
    for c in cells:
        v = verdict(recs.get((c["tid"], c["condition"], c["profile"], c["seed"]), []))
        if v["valid"]:
            verdicts[cell_key(c)] = v
        if v["dead"]:
            dead.append({**c, **v})
    return dead, verdicts


# ------------------------------------------------------------------------------------------------ pose screen
def pose_dx_mm(task: dict | None, cond: str, seed: int) -> float | None:
    """The jam box's laid-out x minus the dock centre x, in mm (negative: short of the dock), computed offline exactly as
    the episode lays it out (tasks.kit.layout); None without the task package or a target/place in its routine_cfg."""
    if not task or not is_jam(cond):
        return None
    rc = task.get("routine_cfg") or {}
    try:
        target, dock = rc["target"]["name"], float(rc["place"]["center"][0])
        x = float(_kit_layout()(task, cond, int(seed))["items"][target]["at"][0])
    except (KeyError, TypeError, IndexError, ValueError):
        return None
    return round((x - dock) * 1000.0, 2)


def success_floor(runs: Path, lineages: list[int], tids: set[str], load_task) -> dict[tuple[str, str], float]:
    """Amendment 2: {(tid, jam condition): the shortest pose (mm from the dock centre) of any valid successful recorded
    episode of it in the given lineages}, any seed, any arm. A seed laid inside that range is reachable by evidence."""
    out: dict[tuple[str, str], float] = {}
    seen: set[str] = set()
    for k in lineages:
        base = runs / f"lineage-{k}"
        if not base.is_dir():
            continue
        for d, dirs, files in os.walk(base):
            m = CELL_DIR.match(os.path.basename(d))
            if "spec.json" not in files or not m:
                continue
            dirs[:] = []
            if m.group(1) not in tids or "result.json" not in files:
                continue
            real = os.path.realpath(d)
            if real in seen:
                continue
            seen.add(real)
            try:
                spec = json.loads(Path(d, "spec.json").read_text())
                res = json.loads(Path(d, "result.json").read_text())
            except (OSError, ValueError):
                continue
            if not (res.get("success") and res.get("valid", True)):
                continue
            kit = (spec.get("params") or {}).get("kit") or {}
            tid = kit.get("tid") or spec.get("task")
            cond = kit.get("condition") or spec.get("ft_condition") or ""
            if tid not in tids or not is_jam(cond):
                continue
            try:
                task = load_task(tid)
            except Exception:  # noqa: BLE001 - no package: no floor
                task = None
            dx = pose_dx_mm(task, cond, int(kit.get("seed") or spec.get("seed") or 0))
            if dx is not None and dx < out.get((tid, cond), float("inf")):
                out[(tid, cond)] = dx
    return out


# ------------------------------------------------------------------------------------------------ repair
def d90_page(spec: dict) -> int:
    """The task's D90 page of train seeds: the top page of its train range (never handed out by graduation_plan)."""
    return _ft().max_page(spec, "train")


def d90_seed(spec: dict, tid: str, cond: str, prof: str, offset: int) -> int:
    return _ft().seed_of("train", {**spec, "pages": {**(spec.get("pages") or {}), "train": d90_page(spec)}},
                         f"{tid}/{cond}/{prof}", offset)


def prior_repair_seeds(exams: list[dict]) -> set[tuple[str, int]]:
    """(task, seed) of every seed an earlier exam's D90 repair drew (never drawn again)."""
    out = set()
    for e in exams:
        for tid, spec in ((e.get("graduated") or {}).get("tasks") or {}).items():
            for slots in (spec.get("train_repair") or {}).values():
                for s in slots.values():
                    for d in (s or {}).get("draws") or []:
                        out.add((tid, int(d["seed"])))
    return out


def draw(n: int, tid: str, spec: dict, cond: str, prof: str, rep: int, task: dict | None,
         used: set[tuple[str, int]], floor: float | None = None) -> dict:
    """Up to D90_MAX_DRAWS fresh seeds for one slot, in D90_SEED's fixed order; the first that passes the pose screen
    (jam: box >= D90_PAST_MM past the dock centre) wins. -> {seed | None, draws, pose_screen}."""
    offs = [o for o in range(20) if not RESERVED[0] <= o <= RESERVED[1]]
    random.Random(f"{D90_SEED}|{n}|{tid}/{cond}/{prof}|{rep}").shuffle(offs)
    draws = []
    for o in offs:
        if len(draws) >= D90_MAX_DRAWS:
            break
        s = d90_seed(spec, tid, cond, prof, o)
        if (tid, s) in used or not TRAIN_RANGE[0] <= s <= TRAIN_RANGE[1]:
            continue
        dx = pose_dx_mm(task, cond, s)
        ok = (dx is not None and (dx >= D90_PAST_MM or (floor is not None and dx >= floor + D90_FLOOR_MARGIN_MM))
              ) if is_jam(cond) and task else True
        draws.append({"seed": s, "offset": o, "page": d90_page(spec), "pose_dx_mm": dx, "ok": ok})
        used.add((tid, s))
        if ok:
            return {"seed": s, "draws": draws,
                    "pose_screen": "pass" if dx is not None else "n/a (not a jam cell or no task package)"}
    return {"seed": None, "draws": draws, "pose_screen": "no draw passed"}


def plan(m: int, n: int, exam_m: dict, exam_n: dict, load_task, runs: Path = RUNS,
         prior: set[tuple[str, int]] | None = None) -> dict:
    """D90 at the m -> n boundary: the dead cells of lineage m's train block (records), the pose screen of lineage n's
    jam train cells, the repaired slots and lineage n's exam with `train_repair`. Deterministic; reads only."""
    dead, verdicts = dead_cells(exam_m, m, runs)
    g_n = (exam_n.get("graduated") or {}).get("tasks") or {}
    incoming = {(c["tid"], c["condition"], c["profile"], c["rep"]): c for c in train_cells(exam_n)}
    tasks: dict[str, dict | None] = {}

    def task(tid):
        if tid not in tasks:
            try:
                tasks[tid] = load_task(tid)
            except Exception:  # noqa: BLE001 - no package: the pose screen is n/a for it
                tasks[tid] = None
        return tasks[tid]

    why: dict[tuple, list[str]] = {}
    unmapped, rotated = [], []
    for c in dead:
        slot = (c["tid"], c["condition"], c["profile"], c["rep"])
        if slot in incoming and pose_dx_mm(task(c["tid"]), c["condition"], incoming[slot]["seed"]) is not None:
            rotated.append(cell_key(c))   # amendment 2: graduation rotated the dead seed out; the incoming seed has an
            continue                      # offline pose, so the pose screen alone judges it
        if slot in incoming:
            why.setdefault(slot, []).append(
                f"dead in lineage {m}'s train block: {cell_key(c)} {c['defect']}/{c['valid']} valid episodes "
                f"{'/'.join(c['reasons'])}, {c['libraries']} libraries (lineages {m - 1}-{m})")
        else:
            unmapped.append(cell_key(c))
    screen = []
    floors = success_floor(runs, [m - 1, m], {c["tid"] for c in incoming.values() if is_jam(c["condition"])}, task)
    for slot, c in sorted(incoming.items()):
        if not is_jam(c["condition"]):
            continue
        dx = pose_dx_mm(task(c["tid"]), c["condition"], c["seed"])
        fl = floors.get((c["tid"], c["condition"]))
        flagged = dx is not None and dx <= -D90_SHORT_MM and (fl is None or dx < fl)
        screen.append({"cell": cell_key(c), "rep": c["rep"], "pose_dx_mm": dx, "success_floor_mm": fl,
                       "flagged": flagged})
        if flagged:
            why.setdefault(slot, []).append(f"pose screen: {cell_key(c)} lays its box {-dx:.1f} mm short of the dock "
                                            f"centre (>= {D90_SHORT_MM} mm short, and shorter than any recorded "
                                            f"success{'' if fl is None else f' ({fl:+.1f} mm)'}: predicted dead)")
    used = set(prior or ()) | {(c["tid"], c["seed"]) for c in incoming.values()}
    repairs = []
    for slot in sorted(why):
        tid, cond, prof, rep = slot
        was = incoming[slot]
        d = draw(n, tid, g_n[tid], cond, prof, rep, task(tid), used, floors.get((tid, cond)))
        repairs.append({"tid": tid, "condition": cond, "profile": prof, "rep": rep, "was": was["seed"],
                        "was_offset": was["offset"], "why": why[slot], "seed": d["seed"],
                        "status": "replaced" if d["seed"] is not None else "dropped", "draws": d["draws"],
                        "pose_screen": d["pose_screen"],
                        "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)"
                        if d["seed"] is not None else None})
    return {"rule": "D90", "boundary": f"{m} -> {n}", "seed": D90_SEED, "dead": dead, "unmapped_dead": unmapped,
            "rotated_dead": rotated,
            "screen": screen, "repairs": repairs, "exam": apply(exam_n, repairs), "verdicts": verdicts}


def apply(exam_n: dict, repairs: list[dict]) -> dict:
    """exam_n with each repaired slot in `graduated.tasks[TID].train_repair` (a copy; nothing else changes)."""
    if not repairs:
        return exam_n
    e = json.loads(json.dumps(exam_n))
    g = e["graduated"]["tasks"]
    for r in repairs:
        tr = g[r["tid"]].setdefault("train_repair", {})
        tr.setdefault(f"{r['condition']}/{r['profile']}", {})[str(r["rep"])] = {
            "seed": r["seed"], "was": r["was"], "status": r["status"], "why": r["why"], "draws": r["draws"],
            "pose_screen": r["pose_screen"], "teacher": r["teacher"], "rule": "D90"}
    return e


def summary(p: dict) -> str:
    rep = [r for r in p["repairs"] if r["status"] == "replaced"]
    drop = [r for r in p["repairs"] if r["status"] == "dropped"]
    flagged = [s for s in p["screen"] if s["flagged"]]
    slot = lambda r: f"{r['tid']}/{r['condition']}/{r['profile']} rep {r['rep']}"   # noqa: E731
    return (f"D90 at the {p['boundary']} boundary: {len(p['dead'])} train cell(s) unreachable by construction in the "
            f"outgoing train block ({', '.join(cell_key(c) for c in p['dead']) or 'none'}); pose screen flags "
            f"{len(flagged)} of {len(p['screen'])} incoming jam train seed(s); {len(rep)} slot(s) replaced ("
            + "; ".join(f"{slot(r)} {r['was']} -> {r['seed']}" for r in rep) + f"), {len(drop)} dropped ("
            + "; ".join(f"{slot(r)} {r['was']}" for r in drop) + "); replacements: pose-screened, teacher check "
            "pending (box); train cells only")


def _mm(dx: float | None) -> str:
    return "dx n/a" if dx is None else f"dx {dx:+.1f} mm"


def report(p: dict) -> str:
    L = [summary(p), "", "Dead cells (outgoing train block, records):"]
    for c in p["dead"]:
        L.append(f"  {cell_key(c):28s} rep {c['rep']}  {c['defect']}/{c['valid']} valid {'/'.join(c['reasons'])}, "
                 f"{c['libraries']} libraries, done {c['done']}")
    if p["unmapped_dead"]:
        L.append(f"  (no incoming slot: {', '.join(p['unmapped_dead'])})")
    L.append("Pose screen (incoming jam train seeds; dx = box x - dock centre x):")
    for s in p["screen"]:
        L.append(f"  {s['cell']:28s} rep {s['rep']}  {_mm(s['pose_dx_mm'])}")
        if s["flagged"]:
            L[-1] += "  FLAGGED"
    L.append("Repairs:")
    for r in p["repairs"]:
        tried = ", ".join(f"+{d['offset']}:{d['seed']}({_mm(d['pose_dx_mm'])}{'' if d['ok'] else ' rejected'})"
                          for d in r["draws"])
        L.append(f"  {r['tid']}/{r['condition']}/{r['profile']} rep {r['rep']}: {r['was']} (+{r['was_offset']}) -> "
                 f"{r['seed'] if r['seed'] is not None else 'DROPPED'}  draws [{tried}]  teacher "
                 f"{'pending' if r['teacher'] else '-'}")
        for w in r["why"]:
            L.append(f"      why: {w}")
    return "\n".join(L)


# ------------------------------------------------------------------------------------------------ CLI
def _load_task_from(roots: list[Path]):
    def load(tid: str) -> dict | None:
        for r in roots:
            p = r / tid / "task.json"
            if p.is_file():
                return json.loads(p.read_text())
        return None
    return load


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lineage", type=int, required=True, help="the outgoing lineage m (records of m-1 and m)")
    ap.add_argument("--plan", action="store_true", help="also the m -> m+1 repair plan (lineage m+1's train block)")
    ap.add_argument("--runs", default=str(RUNS))
    ap.add_argument("--exams", default=str(REPO / "pack" / "exams"))
    ap.add_argument("--out", help="write the plan / dead cells as JSON here")
    a = ap.parse_args(argv)
    m, n, exams = a.lineage, a.lineage + 1, Path(a.exams)
    exam_m = json.loads((exams / f"lineage-{m}.json").read_text())
    if not a.plan:
        dead, _ = dead_cells(exam_m, m, Path(a.runs))
        print(f"D90: {len(dead)} train cell(s) of lineage {m} unreachable by construction (records of lineages "
              f"{m - 1}-{m}):")
        for c in dead:
            print(f"  {cell_key(c):28s} rep {c['rep']}  {c['defect']}/{c['valid']} valid {'/'.join(c['reasons'])}, "
                  f"{c['libraries']} libraries")
        if a.out:
            Path(a.out).write_text(json.dumps(dead, indent=1) + "\n")
        return 0
    if (exams / f"lineage-{n}.json").is_file():
        exam_n = json.loads((exams / f"lineage-{n}.json").read_text())
    else:   # the boundary's own graduation, dry: lineage m's graduated tasks on their next windows
        sys.path.insert(0, str(REPO / "scripts"))
        import lineages as LN  # noqa: PLC0415
        grad = LN.graduation_plan(m, exam_m, Path(a.runs) / f"lineage-{m}")
        exam_n = LN.merge_graduation(LN.generated_exam(m, n, exam_m, 0.0), grad, {}, exam_m) if grad else exam_m
    prior = prior_repair_seeds([json.loads(p.read_text()) for p in sorted(exams.glob("lineage-*.json"))
                                if int(p.stem.split("-")[1]) < n])
    p = plan(m, n, exam_m, exam_n, _load_task_from([REPO / "tasks"]), Path(a.runs), prior)
    print(report(p))
    if a.out:
        Path(a.out).write_text(json.dumps({k: v for k, v in p.items() if k != "exam"}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
