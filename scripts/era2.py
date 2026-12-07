#!/usr/bin/env python3
"""D99 Era 2, the loop side: the step-exam writer Hegemon runs at a boundary, and the driver's Era-2 helpers.

    python3 scripts/era2.py plan --step 1 [--lineage 9] [--from pack/exams/lineage-8.json] [--lanes 80]
                                 [--max-hours 10] [--write]
        Dry run by default: prints the plan (which pick-and-place conditions and graduated tasks are kept, the Era-2
        tasks per family, the first-time set, the shortfalls, dev cells per library and the estimated wall time). With
        --write it writes pack/exams/lineage-<lineage>.json (never over an existing file). Hegemon runs it at the
        8 -> 9 boundary, after the Era-2 tasks are READY; the driver then graduates into it (the known cap and the
        rotation, scripts/lineages.py Driver.graduate) and the freeze draws the family-stratified split.
    python3 scripts/era2.py era1 --lineage 8 --exam pack/exams/lineage-9.json [--runs /data/jane-hegemon/runs]
        The Era-1 line on lineage 8's champion rows, on exactly the retained pick-and-place scenarios of the given exam
        (the exact comparison D99 asks for).

The plan (D99 + addendum 1; every size a parameter, never a constant of the loop):
- pick-and-place: the base task (P4a) cut to `p4a_conditions` (6) conditions: nominal plus the others in a seeded order
  (ERA2_SEED), alternating v1 / v2, never chosen by a score; `known - 1` (6) graduated pick-and-place tasks kept from
  lineage m's graduated and first-time-dev tasks (they graduate at the boundary), room- and verb-balanced (D88's room
  key, the diversity ledger's first verb) in a seeded order; every other one goes to the rotation reserve
  (exam era2.reserve, never re-entering on its own); `first_time` (3) pick-and-place first-time tasks from the ready
  pool, room-balanced (D88's selection);
- every other family of the step: READY tasks (task.json `family`, `pool: "ready"`); a task marked
  `"origin": "era2-direct"` goes into the known set straight away (fresh offsets +0.., no first-time history), one
  marked `"origin": "first-time"` into the first-time set; unmarked ones fill the first-time set first, then the known
  set, in a seeded order; what is missing is reported as the step's shortfall (D99: never faked, the step waits);
  a NEW family (not 0, not in lineage m's families) enters only with >= 1 direct-known + 2 first-time READY tasks
  (D99 note 5 ruling 3, stage/families.py ENTRY_MIN), else it is held to the next step (reported); the exam is
  ready with >= STEP_MIN_FAMILIES (2) qualifying new families, and --write refuses (exit 3) when it is not;
- the exam: lineage m's with `era: 2`, `families`, `task_family: 0`, `era2_step` {n, end_after_gen: 1}, `era2`
  {known_cap, ft_split, targets, reserve}, `sense_touch` (the wrist sensor's faults per profile, compiled from
  stage/variants/touch.toml: reg none, hard as the cameras and gripper sensors are), the base task's seeds moved to fresh offsets (next_owned_seeds; when no page
  is left it says so: a boundary patch must widen the frozen pages first) and its regression scenarios cut to the kept
  conditions;
- the wall time: dev cells per library (known L2 off + on, first-time dev at the plan's R) x 5.45 Isaac lane-min a cell
  (scripts/capacity_plan.py ISAAC_CELL_MIN) x 2 libraries / lanes. Above --max-hours a library pair, the dev reps are
  cut first (coverage before precision, addendum 1), down to 2; the cut is recorded in the exam (era2.reps_cut). A
  wall-time rule, never a cost rule (D101): the report also gives `lanes_for_full_reps`, the lane count that runs the
  full reps within --max-hours a library pair (adding lanes is the answer D101 prefers to cutting reps). --lanes
  defaults to lanes_target of the step lineage's capacity plan (lineages/lineage-<n>/capacity-plan.json or the newest
  earlier one; lineage 9: 80, D101 addendum 1);
- the training keys' dollar terms (D101 addendum 1, ruling 2): night.gpu_train.max_usd_per_night,
  night.vlm_refresh.max_usd, vla.train.max_usd_per_candidate and vlm.train.max_usd_per_candidate are set to the top of
  each validator's allowed range (era2.dollar_terms records old, new and bound), so only the time terms (max_min,
  max_job_min, max_gpu_min, max_minutes; copied unchanged) bind.
- the lighting mix (D99 note 9; tasks.diversity.lighting_mix) of the READY Era-2 tasks of the step's families: step 1
  reports it (report `lighting_mix`, never blocking); step 2 and later hold a family for rule B (no READY task that is
  not dim) or C (no bright or variable task) and refuse the step for rule A (dim over half). A family that is ALREADY
  in lineage m's exam is never dropped by a hold: only its new tasks wait (its known tasks stay known, its first-time
  dev tasks graduate, its carried sealed tasks stay first-time; the driver's graduation brings them in). From step 2
  no dim task joins a family whose dim share (its carried tasks + the new ones) would go over half (D99 note 25).
- the short step (D107 rule 2, D99 note 25; lineage 10's freeze): `--allow-short --why TEXT` writes an exam that is not
  `ready` (fewer qualifying new families than the minimum) and lets a family that misses ONLY rule C (no bright or
  variable task) take its new tasks that are not dim; it never lowers a family's own bar (1 direct-known + 2
  first-time READY, a task not dim, a condition that reaches Jane). Recorded in the exam: `era2.short_step` {why,
  qualifying, held} and `era2.lighting_missed` {family: rule C message}.
- what counts toward a NEW family's minimum (D99 note 26): only a task with at least one challenge condition won after
  a Jane call in its Jane-on record (task.json `jane_smoke`) on the lineage's world (`--world-labs`). A task without
  one may join a family that qualifies without it, as an extra; it is listed in `era2.reflex_only` ("won by the
  library's reflex, no decision by Jane").
- D111 (no condition without a recorded win): `--conditions FILE` (section B's l10-conditions.json) cuts conditions as
  exam entries (`era2.conditions_cut` {TID: {condition: why}}); the cut is applied to the plan's tasks and again by
  the driver after its graduation and rotation (rotate_graduation, trim_first_time), so a carried task's cut survives
  the graduation's fresh spec. Task files are never edited. `--withdraw TID:why` (`era2.withdrawn`) keeps a task out
  of the exam whatever the graduation or the Vault's carry brings (T915, D99 note 24). Lineage 11 on (KEEP_OUT_FROM): a
  withdrawn task is out of every draw of the plan before it runs (the pick-and-place known draw, the first-time and
  direct-known draws) and counts for nothing; `--reserve TID:why` (D127 rulings 6 and 11) withdraws a task the same way
  and records it in era2.reserve with `retention: true`; a READY reserve task still counts toward a NEW family's entry
  minimum (Hegemon, Nov 25). Lineage 11 on, what lineage m's exam keeps out (scripts/lineages.py exam_kept_out: its
  era2.withdrawn and era2.reserve out at or before n) and its graduated tasks never join a draw (a past lineage's
  sealed task is a token in its exam file, so `used` misses it: T580); `--first-time TID` asserts a task's place
  after the draw (exit 2 if it is kept out, withdrawn, reserved or not there).
- D127 ruling 11 (lineage 12 on, PUT_BACK_FROM): `--put-back TID:why` puts a task of lineage m's retention list
  (era2.reserve, `retention: true`) whose retention score fell by more than 0.05 back into the known set: exam n's own
  graduated task (pinned by the boundary's rotation), its full condition list from tasks/<TID>/task.json (a D111
  --conditions cut applies as to any task), its profiles, and (task, seed) windows by the boundary's graduation rule
  (scripts/lineages.py graduation_plan, with lineage m's widths) after the last windows it used (put_back_windows).
  ON TOP of the family's known target ("puts back": the draws, the carried set and the shortfall are as without it);
  recorded in era2.put_back {TID: why}; rotate_graduation drops lineage m's reserve entry at the boundary. Refused
  (exit 2) for a task that is not a retention reserve entry of lineage m's exam.
- D108 rule 10: a first-time task whose id is in a frames set the exam names (night.frames_extra, vlm multiscene) or
  in D108's pool list is an exam problem.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from stage import families as FAM  # noqa: E402
from tasks import tid as TIDS  # noqa: E402
from stage import firsttime as FT  # noqa: E402
from floor import touchfaults as TF  # noqa: E402
from tasks import diversity as DIV  # noqa: E402

ERA2_SEED = "D99-era2-a1c5e7d2"   # fixed before any Era-2 task exists (Nov 23); never changed
DEFAULT_P4A_CONDITIONS = 6        # D99 addendum 1
ISAAC_CELL_MIN = 5.45             # scripts/capacity_plan.py (lineage 3 gen 0)
DEFAULT_LANES = 70                # without any pre-registered capacity plan (plan_lanes)
MIN_DEV_REPS = 2
SPEED_FROM = 4                    # scripts/lineages.py: capacity plans exist from lineage 4
# lineage 11 on (Hegemon, Nov 25; jh-l11-planfix): a withdrawn or reserve task leaves the plan's pools BEFORE any draw, so
# it never holds a place a draw would give another task (lineage 10's frozen exam keeps its draw: D124)
KEEP_OUT_FROM = 11
# D127 ruling 11: lineage 11's retention list is scored on the seed and the last champion; a fall of more than 0.05 puts
# the fallen tasks back in lineage 12's known set (--put-back; era2.put_back)
PUT_BACK_FROM = 12
# D101 addendum 1, ruling 2: the dollar term of each exam key a step exam carries sits at the top of the key's allowed
# range (read from its validator, never edited here), so only the key's time terms bind. (block path, dollar field,
# validator module, its KEY_BOUNDS entry, the time terms copied unchanged)
DOLLAR_TERMS = ((("night", "gpu_train"), "max_usd_per_night", "night.trainset", "max_usd_per_night",
                 ("max_min", "max_job_min")),
                (("night", "vlm_refresh"), "max_usd", "vlm.night", "max_usd", ("max_min",)),
                (("vla", "train"), "max_usd_per_candidate", "vla.key", "train.max_usd_per_candidate", ("max_gpu_min",)),
                (("vlm", "train"), "max_usd_per_candidate", "vlm.key", "train.max_usd_per_candidate", ("max_minutes",)))
DOLLAR_DOC = "D101 addendum 1: only the time term binds"
NO_BOUND_FACTOR = 20              # a key whose validator has no upper bound: 20x the old value
# D99 note 7 (overseer): printed under every Era-2 family score (STATUS, the held-out-by-family line) and in the step
# exam's _doc. Humans only: never in Jane's workspace or the dossier (pack.ts reads neither STATUS nor the exam's _doc).
FAMILY_SCORE_NOTE = ("A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane "
                     "inventing the motion (D99 notes 6-7).")


def _lineages():
    mod = sys.modules.get("lineages")
    if mod is None:
        spec = importlib.util.spec_from_file_location("lineages", Path(__file__).resolve().with_name("lineages.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["lineages"] = mod
        spec.loader.exec_module(mod)
    return mod


def plan_lanes(n: int, repo: Path = REPO) -> int:
    """The default lane count of lineage n's plan: lanes_target of its pre-registered capacity plan
    (lineages/lineage-n/capacity-plan.json, else the newest earlier lineage's, as scripts/lineages.py pre_capacity_plan
    reads it; D101 addendum 1: lineage 9's floor = target 80), else the plan's computed lanes are not known here:
    DEFAULT_LANES."""
    for k in range(n, SPEED_FROM - 1, -1):
        p = repo / f"lineages/lineage-{k}/capacity-plan.json"
        if p.exists():
            od = (jload(p, {}) or {}).get("on_demand") or {}
            return int(od.get("lanes_target") or DEFAULT_LANES)
    return DEFAULT_LANES


def raise_dollar_terms(e: dict) -> dict:
    """D101 addendum 1, ruling 2 (from lineage 9's exam): each dollar term of DOLLAR_TERMS present in exam e is set to
    the top of its validator's allowed range (NO_BOUND_FACTOR x the old value without an upper bound); the time terms
    are untouched. The note goes next to the key where its validator takes a `_doc` (night.vlm_refresh; vla and vlm at
    the block's top) and, for every key, under era2.dollar_terms. Mutates e. -> {path: {from, to, bound, time}}."""
    out: dict = {}
    for (top, blk), f, mod, bk, times in DOLLAR_TERMS:
        b = (e.get(top) or {}).get(blk)
        if not isinstance(b, dict) or f not in b:
            continue
        bounds = importlib.import_module(mod).KEY_BOUNDS[bk]
        hi = bounds[1] if len(bounds) > 1 else None
        old = b[f]
        new = float(hi) if hi is not None else float(old) * NO_BOUND_FACTOR
        b[f] = new
        path = f"{top}.{blk}.{f}"
        out[path] = {"from": old, "to": new, "bound": [bounds[0], hi],
                     "time": {t: b[t] for t in times if t in b},
                     "_doc": DOLLAR_DOC + ("" if hi is not None else f" (no upper bound: {NO_BOUND_FACTOR}x the old value)")}
        if blk == "vlm_refresh":
            b["_doc"] = f"{DOLLAR_DOC}: max_usd {old} -> {new} (the top of vlm/night.py's range); max_min binds."
        elif top in ("vla", "vlm"):
            e[top]["_doc"] = (str(e[top].get("_doc") or "") + f" {DOLLAR_DOC}: train.{f} {old} -> {new} (the top of "
                              f"{mod.replace('.', '/')}.py's range); train.{'/'.join(times)} binds.").strip()
    if out:
        e.setdefault("era2", {})["dollar_terms"] = {"_doc": f"{DOLLAR_DOC}: each key's dollar term is at the top of its "
                                                            "validator's allowed range; its time terms are lineage m's.",
                                                    **out}
    return out


def jload(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------------------------------------ driver helpers
def step_rule(exam: dict | None) -> dict | None:
    """An era-2 step exam's end rule, in the shape of the D84 end-rule files: {gen, mode: "era2-step", note}."""
    s = FAM.step(exam)
    if not s:
        return None
    return {"gen": int(s["end_after_gen"]), "mode": "era2-step",
            "note": f"D99 era 2 step {s['n']}: the lineage ends at gen {s['end_after_gen']}'s verdict (final if promoted)"}


def champion_dev_runs(run: Path, gen: int) -> list[dict] | None:
    """The dev runs of the champion after generation `gen`'s verdict: the winner's dev arm when it promoted, else the
    champion it kept (g0-dev for the seed, else its latest re-evaluation g<k>-champ, k <= gen)."""
    rec = jload(run / "gens" / f"gen-{gen}" / "record.json", {}) or {}
    ev = run / "evals"
    if rec.get("winner"):
        return jload(ev / f"g{gen}-{rec['winner']}-dev.json")
    champ = str(rec.get("championBefore") or "")
    if gen == 0 or champ.startswith("g0-"):
        return jload(ev / "g0-dev.json")
    for k in range(gen, 0, -1):
        r = jload(ev / f"g{k}-champ.json")
        if r is not None:
            return r
    return jload(ev / "g0-dev.json")


def verdict_fields(run: Path, exam: dict | None, gen: int) -> dict:
    """The `generation-verdict` event's additive Era-2 fields (aggregates only), {} for an Era-1 exam or no rows."""
    if not FAM.era2(exam):
        return {}
    try:
        runs = champion_dev_runs(run, gen)
        s = FAM.summary(runs or [], exam) if runs else None
    except Exception:  # noqa: BLE001 - reporting only
        return {}
    return {"era": 2, "era2": s["headline"], "family_mean_O": s["family_mean_O"], "families": s["families"],
            "era1": s["era1"], **({"chains": s["chains"]} if s.get("chains") else {})} if s else {}


def _x(v) -> str:
    return "-" if v is None else f"{float(v):.3f}"


def direct_ref(repo: Path, n: int) -> dict[str, dict]:
    """D99 note 5 ruling 1's headroom report: per family, the mean D83 reference score of lineage n's direct-known
    tasks (exam graduated.tasks with origin era2-direct; each task.json validation.reference.mean). Aggregates only
    ({"<f>": {"mean", "tasks", "scored"}}); {} when the exam or the packages are not readable. Never raises."""
    try:
        exam = jload(Path(repo) / "pack" / "exams" / f"lineage-{n}.json")
        out: dict[str, dict] = {}
        for tid, spec in sorted((((exam or {}).get("graduated") or {}).get("tasks") or {}).items()):
            if not FAM.is_direct(spec):
                continue
            f = str(FAM.spec_family(spec) or 0)
            rec = ((jload(Path(repo) / "tasks" / tid / "task.json", {}) or {}).get("validation") or {}).get("reference")
            d = out.setdefault(f, {"tasks": 0, "means": []})
            d["tasks"] += 1
            if isinstance(rec, dict) and not rec.get("fake") and isinstance(rec.get("mean"), (int, float)):
                d["means"].append(float(rec["mean"]))
        return {f: {"mean": round(sum(d["means"]) / len(d["means"]), 4) if d["means"] else None, "tasks": d["tasks"],
                    "scored": len(d["means"])} for f, d in sorted(out.items(), key=lambda kv: int(kv[0]))}
    except Exception:   # noqa: BLE001 - reporting never raises in a tick
        return {}


def _dref(d: dict | None) -> str:
    if not d:
        return "-"
    return f"{_x(d.get('mean'))} ({d.get('scored', 0)}/{d.get('tasks', 0)})"


def status_block(s: dict, ref: dict | None = None, prev: dict | None = None, direct: dict | None = None) -> str:
    """STATUS.md's Era-2 lines: the headline, the family table (with F_ref per family when the D83 arm reported it, and
    the direct-known tasks' mean reference score per family: `direct_ref`, D99 note 5) and the Era-1 line (and the
    previous lineage's rows on the same scenarios)."""
    h = s["headline"]
    rf = (ref or {}).get("per_family") or {}
    dr = direct or {}
    rows = "".join(f"| {v['name']} | {_x(v['K'])} | {_x(v['F'])} | {_x(v['O'])} | "
                   f"{_x((rf.get(f) or {}).get('f_ref'))} | {_dref(dr.get(f))} | {v['k_scenarios']} | {v['f_scenarios']} |\n"
                   for f, v in s["families"].items())
    e1 = s.get("era1") or {}
    prev_txt = (f"; lineage {prev['lineage']}'s champion on the same {prev['scenarios']} scenarios: K {_x(prev['K'])}"
                if prev and prev.get("K") is not None else "")
    return (f"- **Era 2** (D99): O {_x(h['O'])} (K {_x(h['K'])}, F {_x(h['F'])}); family mean O "
            f"{_x(s.get('family_mean_O'))}. Families are reporting, not gates.\n\n"
            "| family | K | F | O | F_ref (D83) | direct-known reference mean (scored/tasks; admitted <= 0.90) | known "
            "scenarios | first-time scenarios |\n|---|---|---|---|---|---|---|---|\n"
            + rows + f"\n{FAMILY_SCORE_NOTE}\n\n- **Era-1 line** (pick-and-place only, the {e1.get('scenarios', 0)} retained scenarios): "
            f"K {_x(e1.get('K'))}{prev_txt}.\n" + (chains_block(s["chains"]) if s.get("chains") else ""))


def chains_block(c: dict) -> str:
    """STATUS.md's L13 stage-kit lines (report-only; stage/families.py chains): the chain aggregates and, per style
    of work, the share of stages passed. Only when the champion's dev runs carry stage credit."""
    sty = "".join(f"| {k} | {v['stages']} | {_x(v['passed'])} |\n" for k, v in (c.get("by_style") or {}).items())
    return (f"\n- **Long chains** (L13 chain judge): stage credit {_x(c.get('stage_credit'))}, chain success "
            f"{_x(c.get('chain_success'))}, run score {_x(c.get('run_score'))} ({c.get('full_cells', 0)} full-chain cells); "
            f"hot contacts per cell {_x(c.get('hot_contacts_per_cell'))}; stage-start cells "
            f"{c.get('start_cells', 0)}, their window credit {_x(c.get('start_credit'))}; first failed stage at "
            f"{_x(c.get('first_failed_at'))} of the way (1.000 = none failed).\n\n"
            "| style of work | stages run | mean stage credit |\n|---|---|---|\n" + sty)


def final_families(run: Path, exam: dict | None) -> dict | None:
    """D99: the final reported per family (an era-2 exam, after the final): the champion's and the seed's held-out
    arms (evals/final-champ-heldout.json, final-seed-heldout.json), the sealed tokens' families from the Vault's
    release (stage/families.py released_families). None before the final or for an Era-1 exam."""
    if not FAM.era2(exam):
        return None
    fin = jload(run / "final.json")   # R2-AS4-A1 / R2-AS4-S1: an incomplete final has no per-family level either
    inc = fin.get("heldoutIncomplete") if isinstance(fin, dict) else None
    if isinstance(inc, dict) and inc:
        return {"incomplete": {str(k): str((v or {}).get("label") or "incomplete") for k, v in inc.items()}}
    rel = FAM.released_families(run)
    out = {}
    for arm, f in (("champion", "final-champ-heldout.json"), ("seed", "final-seed-heldout.json")):
        rows = jload(run / "evals" / f)
        if rows:
            out[arm] = FAM.summary(rows, exam, rel)
    return out or None


def final_line(ff: dict) -> str:
    """STATUS's ended block: the held-out O/K/F per family, champion vs seed."""
    if ff.get("incomplete"):
        return ("- **Era 2 held-out by family** (the final; D99): "
                + "; ".join(f"{k}: {v}" for k, v in sorted(ff["incomplete"].items()))
                + " — final apparatus incomplete, NOT ADOPTED; no O / K / F level on fewer cells.\n")
    c, s = ff.get("champion") or {}, ff.get("seed") or {}
    fams = sorted(set((c.get("families") or {})) | set((s.get("families") or {})), key=int)

    def one(f: str) -> str:
        a, b = (c.get("families") or {}).get(f) or {}, (s.get("families") or {}).get(f) or {}
        return (f"{(a or b).get('name', f)} O {_x(a.get('O'))} (K {_x(a.get('K'))}, F {_x(a.get('F'))}) vs the seed "
                f"{_x(b.get('O'))}")
    h, hs = c.get("headline") or {}, s.get("headline") or {}
    return (f"- **Era 2 held-out by family** (the final; D99): O {_x(h.get('O'))} vs the seed {_x(hs.get('O'))}; "
            + "; ".join(one(f) for f in fams) + f".\n  {FAMILY_SCORE_NOTE}\n")


def era1_prev(runs_root: Path, m: int, exam_n: dict) -> dict | None:
    """The Era-1 line of lineage m's current champion (state.json championRuns) on lineage n's retained
    pick-and-place scenarios."""
    st = jload(runs_root / f"lineage-{m}" / "state.json", {}) or {}
    rows = st.get("championRuns") or []
    if not rows:
        return None
    return {"lineage": m, **FAM.era1_line(rows, FAM.era1_scenarios(exam_n))}


ROTATE_WITHDRAWN_FROM = 12   # D129: rotate_graduation stops counting withdrawn tasks toward the known cap


def rotate_graduation(exam_m: dict, exam_n: dict, merged: dict, grad: dict | None, n: int) -> tuple[dict, dict]:
    """D99 at a boundary into an era-2 exam: the known set per family capped (exam era2.known_cap; the base task counts
    in its family), newest in and oldest out. Who stays: exam n's own graduated tasks (Hegemon's choice, e.g. step 1's
    retained pick-and-place set and the direct-known tasks), then this boundary's graduating first-time tasks, then
    the older ones newest first. Tasks in exam n's era2.reserve never come back. A task both in exam n and in the
    graduation keeps exam n's annotations (family, origin) with the graduation's fresh offsets. The rotated-out tasks
    join era2.reserve (lineage m's reserve carried). Lineage 12 on (D129 'For lineage 12', the l10-l11 FAIL-BACK 4
    repair): a task the exam withdraws (era2.withdrawn, which apply_cuts below removes) takes no place in its family's
    known cap; it stays in the set only for apply_cuts to remove with its reserve entry. A task exam n puts back
    (era2.put_back, D127 ruling 11) is exam n's own graduated task and its reserve entry is not carried.
    -> (exam, {kept, retired})."""
    e = json.loads(json.dumps(merged))
    own = ((exam_n.get("graduated") or {}).get("tasks") or {})
    gt = ((grad or {}).get("graduated") or {}).get("tasks") or {}
    tasks = dict((e.get("graduated") or {}).get("tasks") or {})
    for t, sp in own.items():
        if t in gt:
            tasks[t] = {**sp, **gt[t]}
    reserve = {**(((exam_m.get("era2") or {}).get("reserve")) or {}), **(((exam_n.get("era2") or {}).get("reserve")) or {})}
    for t in (((exam_n.get("era2") or {}).get("put_back")) or {}):   # D127 r11: back in the known set (exam n's own,
        if t in own:                                                  # pinned below); lineage m's entry is not carried
            reserve.pop(t, None)
    for t in list(tasks):
        if t in reserve and t not in own:
            tasks.pop(t)
    newest = [t for t, sp in gt.items() if str(sp.get("was", "")).startswith("first-time")]
    cap = FAM.params(e)["known_cap"]
    base = int(e.get("task_family", 0)) if e.get("task") and e.get("conditions") else None
    wd = set((((e.get("era2") or {}).get("withdrawn")) or {})) if n >= ROTATE_WITHDRAWN_FROM else set()
    leaving = {t: sp for t, sp in tasks.items() if t in wd}
    kept, out = FAM.rotate({t: sp for t, sp in tasks.items() if t not in leaving}, cap, pinned=list(own),
                           base_family=base, newest=newest)
    kept = dict(sorted({**kept, **leaving}.items()))   # apply_cuts below removes them ('withdrawn: ...' reserve entry)
    for t, f in out.items():
        reserve[t] = {"family": f, "out_at": n, "from_lineage": tasks[t].get("from_lineage"),
                      "why": f"D99 known cap {cap} per family: rotated out at the {n - 1} -> {n} boundary"}
    e.setdefault("graduated", {})["tasks"] = kept
    e["era2"] = {**(e.get("era2") or {}), "reserve": dict(sorted(reserve.items()))}
    e, cut = apply_cuts(e, n)   # lineage 10 on: exam n's D111 cuts and withdrawals win over the graduation's spec
    return e, {"kept": sorted(t for t in kept if t in e["graduated"]["tasks"]), "retired": sorted(out), "cap": cap,
               **({"cuts": cut} if cut["cut"] or cut["withdrawn"] or cut["emptied"] else {})}


def ft_target(exam: dict, f: int) -> int:
    """A family's first-time target: era2.targets["<f>"].first_time, else ft_split dev + heldout."""
    split = FAM.params(exam)["ft_split"]
    tg = (((exam.get("era2") or {}).get("targets")) or {}).get(str(f)) or {}
    return int(tg.get("first_time", split["dev"] + split["heldout"]))


def trim_first_time(exam_n: dict, merged: dict, n: int) -> tuple[dict, dict]:
    """_trim_first_time, after exam n's D111 cuts and withdrawals (apply_cuts: a withdrawn carried task, e.g. lineage 9's
    T915, leaves before the trim counts it, so it never takes a family's first-time place)."""
    pre, cut = apply_cuts(merged, n)
    e, info = _trim_first_time(exam_n, pre, n)
    if cut["cut"] or cut["withdrawn"] or cut["emptied"]:
        info = {**info, "cuts": cut}
    return e, info


def _trim_first_time(exam_n: dict, merged: dict, n: int) -> tuple[dict, dict]:
    """D99: lineage n's first-time set per family at most its target. Who stays: exam n's own (hand-listed) first-time
    tasks, then the others newest first (TID descending: lineage m's carried never-scored held-out tasks, an earlier
    carry-over). The rest (unseen by Jane) wait in `first_time_carry` (D50's key: the next boundary merges it back, and
    the trim runs again), as do tasks of a family the exam does not list. -> (exam, {family: kept count, carry: TIDs})."""
    e = json.loads(json.dumps(merged))
    ft = e.get("first_time") or {}
    tasks = dict(ft.get("tasks") or {})
    if not tasks:
        return e, {"carry": []}
    own = set(((exam_n.get("first_time") or {}).get("tasks")) or {})
    sup = {t: r["superseded_by"] for t, r in (((e.get("era2") or {}).get("reserve")) or {}).items()
           if isinstance(r, dict) and r.get("superseded_by")}
    gone = sorted(t for t in tasks if t in sup and t not in own)
    for t in gone:   # superseded (scripts/era2.py plan: task.json `supersedes`): its successor takes its place
        tasks.pop(t)
    fams = FAM.families(e)
    keep, out = {}, {}
    by: dict[int, list[str]] = {}
    for t, sp in tasks.items():
        by.setdefault(FAM.spec_family(sp) or 0, []).append(t)
    for f, ts in sorted(by.items()):
        order = sorted((t for t in ts if t in own), reverse=True) + sorted((t for t in ts if t not in own), reverse=True)
        k = ft_target(e, f) if f in fams else 0
        for i, t in enumerate(order):
            (keep if i < k else out)[t] = tasks[t]
    info = {"kept": {str(f): sum(1 for t in keep if (FAM.spec_family(keep[t]) or 0) == f) for f in sorted(by)},
            "carry": sorted(out), **({"superseded": gone} if gone else {})}
    if gone and not out:
        e["first_time"] = {**ft, "tasks": dict(sorted(keep.items()))}
    if not out:
        return e, info
    e["first_time"] = {**ft, "tasks": dict(sorted(keep.items()))}
    prev = (e.get("first_time_carry") or {}).get("tasks") or {}
    e["first_time_carry"] = {**(e.get("first_time_carry") or {}), "tasks": dict(sorted({**prev, **out}.items())),
                             "since_lineage": n, "why": f"D99: each family's first-time set is capped at its target at "
                                                        f"the {n - 1} -> {n} boundary; these wait, unseen, for a later lineage"}
    return e, info


def pool_join(pool: dict[str, dict], rooms: dict[str, str], merged: dict, select) -> tuple[dict, dict]:
    """D99's family-balanced first-time join (replaces D88's total cap in an era-2 exam; D88's per-room cap still
    applies, counted across families): each family of the exam takes ready tasks of its own family up to its
    first-time target (era2.targets, else ft_split dev + heldout) minus the tasks already listed; `select` is D88's
    room-balanced selection (scripts/lineages.py d88_select). Tasks of a family the exam does not list never join.
    -> (joined specs, {family: {need, joined, left}})."""
    fams = FAM.families(merged)
    listed = (merged.get("first_time") or {}).get("tasks") or {}
    room_used: dict[str, int] = {}
    out, info = {}, {}
    for f in fams:
        want = ft_target(merged, f)
        have = sum(1 for sp in listed.values() if (FAM.spec_family(sp) or 0) == f)
        mine = {t: rooms.get(t, "?") for t, sp in pool.items() if (FAM.spec_family(sp) or 0) == f}
        need = max(0, want - have)
        joined, left = select(mine, room_used, need) if need and mine else ([], sorted(mine))
        for t in joined:
            room_used[mine[t]] = room_used.get(mine[t], 0) + 1
            out[t] = pool[t]
        info[str(f)] = {"need": need, "joined": joined, "left": len(left)}
    return dict(sorted(out.items())), info


# ------------------------------------------------------------------------------------------------ the step plan
def _verb(tid: str, tj: dict, ledger: dict) -> str:
    for e in ledger.get("tasks") or []:
        if isinstance(e, dict) and e.get("task") == tid and e.get("verbs"):
            return str(e["verbs"][0]).lower()
    w = re.findall(r"[A-Za-z]+", str(tj.get("title") or ""))
    return w[0].lower() if w else "?"


def balanced(cands: list[str], room: dict[str, str], verb: dict[str, str], k: int, seed: str) -> list[str]:
    """k of `cands`, room- and verb-balanced: a seeded order, then passes that take a task bringing a new room and a new
    verb, then a new room, then a new verb, then any (a room never holds more than its share while others are empty)."""
    order = sorted(cands)
    random.Random(seed).shuffle(order)
    out: list[str] = []
    for need_room, need_verb in ((True, True), (True, False), (False, True), (False, False)):
        for t in order:
            if len(out) >= k:
                return sorted(out)
            if t in out:
                continue
            rooms, verbs = {room[x] for x in out}, {verb[x] for x in out}
            if (need_room and room[t] in rooms) or (need_verb and verb[t] in verbs):
                continue
            out.append(t)
    return sorted(out)


def p4a_keep(conditions: list[str], k: int, seed: str = ERA2_SEED) -> list[str]:
    """nominal + k - 1 others, alternating v1 / v2 (other prefixes after), each list in a seeded order; exam order."""
    rest = [c for c in conditions if c != "nominal"]
    groups: dict[str, list[str]] = {}
    for c in rest:
        groups.setdefault(c.split(":", 1)[0] if ":" in c else "", []).append(c)
    rng = random.Random(f"{seed}/p4a")
    keys = sorted(groups)
    for g in keys:
        rng.shuffle(groups[g])
    pick = ["nominal"] if "nominal" in conditions else []
    while len(pick) < k and any(groups.values()):
        for g in keys:
            if groups[g] and len(pick) < k:
                pick.append(groups[g].pop(0))
    return [c for c in conditions if c in pick]


TID_RE = TIDS.TID_RE


def supersedes_of(tj: dict | None) -> list[str]:
    """The TIDs a task.json says it replaces (`"supersedes": "T911"` or a list): a re-authored task (new records on a new
    world, a fixed defect) takes the old one's place; one exam never holds both."""
    s = (tj or {}).get("supersedes")
    return [str(x) for x in (s if isinstance(s, list) else [s] if s else []) if TID_RE.match(str(x))]


def derived_parent(tj: dict | None) -> str | None:
    """The TID a task.json says it is a re-id of (`"derived_from": "T972"` or {"task": "T972", ...}), else None."""
    d = (tj or {}).get("derived_from")
    t = d.get("task") if isinstance(d, dict) else d
    return str(t) if t and TID_RE.match(str(t)) else None


def _fam_or(tj: dict | None, default=None):
    """FAM.task_family of a task.json, else `default`."""
    try:
        return FAM.task_family(tj or {})
    except FAM.Era2Error:
        return default


def reids_of(ready: dict[str, dict], used: set[str], withdrawn: dict | None) -> dict[str, str]:
    """D127 (Hegemon, Nov 25 03:07Z): {re-id TID: parent TID} of the READY tasks whose task.json `derived_from` names a
    task that (i) was in an earlier lineage's frozen exam (`used`) and (ii) is on this plan's withdrawn list. Such a task
    takes its parent's place ONE FOR ONE in the note-9 lighting rules (B, C and the dim share): it counts exactly as
    the parent did, adds no new dim share, and is not "an entered family's new task". One re-id per parent (the lowest
    TID); every other derived task goes through the gate as any new task."""
    wd = withdrawn or {}
    out: dict[str, str] = {}
    for t in sorted(ready):
        p = derived_parent(ready[t])
        if p and p != t and p in used and p in wd and p not in out.values():
            out[t] = p
    return out


def superseded_in(tasks_dir: Path, tids) -> dict[str, str]:
    """{old: new} for every `new` of tids whose tasks/<new>/task.json supersedes `old` (first one wins, sorted)."""
    out: dict[str, str] = {}
    for t in sorted(tids):
        for old in supersedes_of(jload(Path(tasks_dir) / t / "task.json", {})):
            out.setdefault(old, t)
    return out


def exam_ids(exam: dict) -> set[str]:
    """Every task id an exam names (scripts/lineages.py exam_task_ids): first_time tasks and dev, graduated,
    first_time_carry."""
    ft = exam.get("first_time") or {}
    return (set(ft.get("tasks") or {}) | set(ft.get("dev") or []) | set((exam.get("graduated") or {}).get("tasks") or {})
            | set((exam.get("first_time_carry") or {}).get("tasks") or {}))


def supersede_problems(exam: dict, tasks_dir: Path) -> list[str]:
    """A task and the task that supersedes it named in one exam (graduated, first-time or first_time_carry)."""
    ids = exam_ids(exam)
    return [f"{new} supersedes {old}: both are named in the exam (one exam never holds both)"
            for old, new in sorted(superseded_in(tasks_dir, ids).items()) if old in ids]


# ------------------------------------------------------------------------------------------------ lineage 10's freeze
# D99 note 26: a Jane-on record line (task.json `jane_smoke`, scripts/era2_jane_smoke.py) reads "n 4: won with Jane calls
# 3, won with 0 calls 0, lost with calls 1, lost with 0 calls 0: ..."; a condition reaches Jane when a success came after
# a Jane call.
JANE_WON = re.compile(r"won with Jane calls (\d+)")
REFLEX_LINE = "won by the library's reflex, no decision by Jane"   # D99 note 26 ruling 2, every report beside its score
# D108 rule 10: the 23 pool tasks whose camera frames are in the stored extra-frames set bda3a832 (never first-time)
D108_POOL_FRAMES = tuple(f"T{i}" for i in [*range(401, 418), 420, *range(422, 427)])
# D111 ruling 5: carried with their plain condition only unless a recorded win on the new world turns up
D111_NOMINAL_ONLY = ("T916", "T972", "T973", "T974")


def jane_reach(tj: dict, world_labs: tuple[str, ...] | list[str] | None) -> dict:
    """D99 note 26: the task's challenge conditions with a success after a Jane call in its Jane-on record on the
    lineage's world (task.json `jane_smoke`, its `lab` one of world_labs; None = any lab). -> {reaches: [conditions],
    record: lab or None, why}."""
    js = tj.get("jane_smoke") if isinstance(tj.get("jane_smoke"), dict) else None
    if not js:
        return {"reaches": [], "record": None, "why": "no Jane-on record (task.json jane_smoke)"}
    lab = str(js.get("lab") or "")
    if world_labs and not any(lab.startswith(str(w)) for w in world_labs):
        return {"reaches": [], "record": lab or None,
                "why": f"Jane-on record on lab {lab or '?'}, not the lineage's world {list(world_labs)}"}
    out = []
    for c in tj.get("conditions") or []:
        if c == "nominal" or not isinstance(js.get(c), str):
            continue
        m = JANE_WON.search(js[c])
        if m and int(m.group(1)) >= 1:
            out.append(c)
    return {"reaches": out, "record": lab or None,
            "why": (f"reaches Jane on {', '.join(out)}" if out else "no challenge won after a Jane call (" + REFLEX_LINE + ")")}


def read_conditions_table(path: Path | None, undecided: str = "keep") -> dict:
    """Section B's D111 table (/data/jane-hegemon/era2/l10-conditions.json, era2-l10-records): {"tasks": {TID:
    {"counts_toward_minimum": true|false|"unknown", "conditions": {condition: {"status": "win"|"CUT"|"needs_smoke",
    "why": ...}}}}} -> {"conds": {TID: {condition: "win" | "cut: why" | "open: why"}}, "counts": {TID: True|False}}.
    undecided="cut" treats a condition with no recorded win yet as cut (D111 at the cut-off, if Hegemon so rules);
    "keep" (the dry builds) keeps it and lists it. Sealed tasks never appear here."""
    out: dict = {"conds": {}, "counts": {}, "undecided": undecided}
    if not path:
        return out
    d = json.loads(Path(path).read_text())
    for t, row in ((d.get("tasks") or {}) if isinstance(d, dict) else {}).items():
        if not TID_RE.match(str(t)) or not isinstance(row, dict):
            continue
        if isinstance(row.get("counts_toward_minimum"), bool):
            out["counts"][t] = row["counts_toward_minimum"]
        for c, v in (row.get("conditions") or {}).items():
            v = v if isinstance(v, dict) else {}
            st = str(v.get("status") or "").lower()
            why = str(v.get("why") or "")[:200]
            if st == "win":
                out["conds"].setdefault(t, {})[c] = "win"
            elif st == "cut" or (undecided == "cut" and st):
                out["conds"].setdefault(t, {})[c] = f"cut: {why or st}"
            elif st:
                out["conds"].setdefault(t, {})[c] = f"open: {why or st}"
    return out


def conditions_cut(table: dict, specs: dict[str, dict]) -> dict[str, dict[str, str]]:
    """D111 ruling 4 as exam entries: {TID: {condition: why}} for every task of `specs` (TID -> spec with `conditions`):
    a condition the table cuts, and every challenge condition of D111_NOMINAL_ONLY's tasks that the table does not
    record a win for (ruling 5). A condition the table leaves open stays (listed by open_conditions; Hegemon rules at
    the cut-off, read_conditions_table(undecided="cut")). table: read_conditions_table()."""
    conds = (table or {}).get("conds") or {}
    strict = (table or {}).get("undecided") == "cut"   # the cut-off: a condition the table does not record a win for
    out: dict[str, dict[str, str]] = {}                # (or does not list at all) is cut (D111: no win, no entry)
    for t, sp in sorted(specs.items()):
        row = conds.get(t) or {}
        for c in sp.get("conditions") or []:
            v = row.get(c)
            if v and v.startswith("cut: "):
                out.setdefault(t, {})[c] = f"D111: no recorded win on the lineage's world ({v[5:]})"
            elif strict and v != "win":
                out.setdefault(t, {})[c] = ("D111: no recorded win on the lineage's world by the cut-off "
                                            "(not in the records table)" if v is None else
                                            f"D111: no recorded win on the lineage's world by the cut-off ({v[6:]})")
            elif t in D111_NOMINAL_ONLY and c != "nominal" and v != "win":
                out.setdefault(t, {})[c] = "D111 ruling 5: carried with its plain condition only (no recorded win)"
    return out


def open_conditions(table: dict, specs: dict[str, dict]) -> dict[str, list[str]]:
    """{TID: [conditions]} of `specs` the table has no win and no cut for yet (or does not list at all)."""
    conds = (table or {}).get("conds") or {}
    out: dict[str, list[str]] = {}
    for t, sp in sorted(specs.items()):
        row = conds.get(t) or {}
        left = [c for c in sp.get("conditions") or [] if not (row.get(c) or "").startswith(("win", "cut: "))]
        if left:
            out[t] = left
    return out


SEALED_ROOT = "/data/jane-hegemon/sealed/"


def sealed_cuts(path) -> dict[str, dict[str, str]]:
    """D111 for sealed tasks (era2-l10-records B3): {TID: {condition: why}} from a file under the sealed root, named by
    the exam's era2.sealed_cuts_file (a path, never an id). Read only when the driver's graduation brings the tasks out
    (the Vault's ft-carry, or the final's release); a missing or unreadable file cuts nothing. Never printed."""
    if not path or not str(path).startswith(SEALED_ROOT):
        return {}
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for t, cs in ((d.get("tasks") if isinstance(d, dict) else None) or {}).items():
        if TID_RE.match(str(t)) and isinstance(cs, dict):
            out[t] = {str(c): f"D111 (sealed record): {str(w)[:160]}" for c, w in cs.items()}
    return out


def apply_cuts(e: dict, n: int | None = None) -> tuple[dict, dict]:
    """Apply the exam's `era2.conditions_cut` and `era2.withdrawn` to its graduated and first-time tasks (and the carry):
    a cut condition leaves the task's `conditions` (order kept); a task left with no condition, or withdrawn, leaves
    the exam for era2.reserve with the reason. Idempotent. The driver calls it after its graduation and rotation
    (rotate_graduation, trim_first_time), where a carried task's spec is rebuilt from lineage m's. -> (exam, info)."""
    e = json.loads(json.dumps(e))
    x = e.get("era2") or {}
    cut = dict(x.get("conditions_cut") or {})
    wd = x.get("withdrawn") or {}
    sealed = sealed_cuts(x.get("sealed_cuts_file"))
    for t, cs in sealed.items():   # lineage m's sealed tasks: their D111 cuts live beside the Vault, never in the exam
        cut[t] = {**cs, **cut.get(t, {})}
    info: dict = {"cut": {}, "withdrawn": [], "emptied": []}
    hl = {t: h for t, h in (x.get("held") or {}).items() if isinstance(h, dict) and n is not None and h.get("lineage") == n}
    ftt = (e.get("first_time") or {}).get("tasks")
    park = {t: ftt[t] for t in sorted(hl) if isinstance(ftt, dict) and t in ftt}
    if park:   # lineage 11 on: a held task (era2.held) waits, unseen, in first_time_carry: never the reserve
        for t in park:
            ftt.pop(t)
        if isinstance(e["first_time"].get("dev"), list):
            e["first_time"]["dev"] = [t for t in e["first_time"]["dev"] if t not in park]
        c = e.get("first_time_carry") or {"since_lineage": n, "why": f"era2.held for lineage {n} only: these wait, "
                                                                     f"unseen, for a later lineage"}
        e["first_time_carry"] = {**c, "tasks": dict(sorted({**(c.get("tasks") or {}), **park}.items()))}
        info["held"] = sorted(park)
    if not cut and not wd:
        return e, info
    reserve = dict(x.get("reserve") or {})
    blocks = [("graduated", (e.get("graduated") or {}).get("tasks")),
              ("first_time", (e.get("first_time") or {}).get("tasks")),
              ("first_time_carry", (e.get("first_time_carry") or {}).get("tasks"))]
    for where, tasks in blocks:
        if not isinstance(tasks, dict):
            continue
        for t in sorted(tasks):
            sp = tasks[t]
            why = None
            if t in wd:
                why = f"withdrawn: {wd[t]}"
                info["withdrawn"].append(t)
            elif t in cut and isinstance(sp, dict):
                keep = [c for c in sp.get("conditions") or [] if c not in cut[t]]
                gone = [c for c in sp.get("conditions") or [] if c in cut[t]]
                if gone and t in sealed:   # counts only in what the driver logs
                    info["sealed_cut"] = int(info.get("sealed_cut") or 0) + len(gone)
                elif gone:
                    info["cut"][t] = gone
                if not keep:
                    why = "D111: no condition with a recorded win is left"
                    info["emptied"].append(t)
                else:
                    sp["conditions"] = keep
            if why:
                tasks.pop(t)
                if isinstance(reserve.get(t), dict) and reserve[t].get("retention"):
                    continue   # lineage 11 on: the plan's --reserve entry (retention list) stays as written
                fam = FAM.spec_family(sp) if isinstance(sp, dict) else None
                reserve[t] = {"family": int(fam or 0), **({"out_at": n} if n else {}), "why": why, "left": where}
        if where == "first_time" and isinstance(tasks, dict):
            dev = (e.get("first_time") or {}).get("dev")
            if isinstance(dev, list):
                e["first_time"]["dev"] = [t for t in dev if t in tasks]
    e["era2"] = {**x, "reserve": dict(sorted(reserve.items()))}
    return e, info


def trained_ids(exam: dict) -> set[str]:
    """D108 rule 10: task ids with camera frames in a stored set the exam names (night.frames_extra.set, vlm.data
    .multiscene_set), read from the set's rows when the set is on this host, plus D108's own list (bda3a832)."""
    ids = set(D108_POOL_FRAMES)
    shas = {((exam.get("night") or {}).get("frames_extra") or {}).get("set"),
            (((exam.get("vlm") or {}).get("data")) or {}).get("multiscene_set")} - {None, ""}
    for sha in sorted(shas):
        try:
            from data.multiscene import build as MB  # noqa: PLC0415 - only when a set is named
            _man, rows = MB.load_set(MB.find_set(sha), verify_files=False)
        except Exception:  # noqa: BLE001 - a set not on this host: D108's list stands for it
            continue
        for r in rows:
            s = str(r.get("scenario") or r.get("task") or "")
            t = s.split("/", 1)[0]
            if TID_RE.match(t):
                ids.add(t)
    return ids


def ready_tasks(tasks_dir: Path, used: set[str], n: int, ledger: dict) -> dict[str, dict]:
    """READY tasks (task.json pool "ready") no exam names, authored for lineage <= n, D83-admitted: TID -> task.json."""
    L = _lineages()
    out = {}
    for d in TIDS.task_dirs(tasks_dir, need=None):
        tj = jload(d / "task.json")
        if not isinstance(tj, dict) or tj.get("pool") != "ready" or d.name in used:
            continue
        af = L.task_authored_for(tj, ledger)
        if af is not None and af > n:
            continue
        if not L.d83_admits(tj, ledger)[0]:
            continue
        out[d.name] = tj
    return out


def dev_cells_per_library(exam: dict, ft_dev: dict[str, dict], R: int) -> dict:
    """Known dev cells (L2 off by dev_reps + L2 on) and first-time dev cells (R + L2-on reps) per library."""
    known = FT.known_dev_cells(exam)
    n_on = len((exam.get("first_time") or {}).get("dev_on_reps") or exam.get("dev_on_reps") or [0])
    k_f = sum(len(FT.task_scenarios(t, s)) for t, s in ft_dev.items())
    return {"known": known, "first_time": k_f * (R + n_on), "total": known + k_f * (R + n_on)}


def wall_hours(cells: int, lanes: int) -> float:
    return 2 * cells * ISAAC_CELL_MIN / max(1, lanes) / 60


def dev_lane_minutes(exam: dict, ft_dev: dict[str, dict], R: int, cell_min: dict | None) -> float:
    """Isaac lane-minutes per library with each dev cell at its family's lane-minutes (`era2.cell_min` {"<family>":
    min}; a family not named takes ISAAC_CELL_MIN). D99 family 9's long jobs run several times a pick-and-place cell's
    wall time (tasks/README.md "Family 9"), so a flat 5.45 would under-plan a step that has them."""
    w = lambda f: float((cell_min or {}).get(str(f), ISAAC_CELL_MIN))   # noqa: E731
    g = (exam.get("graduated") or {}).get("tasks") or {}
    dr = exam.get("dev_reps") or {}
    reg = set(((dr.get("regression") or {}).get("scenarios")) or ())
    n_on_k = len(exam.get("dev_on_reps") or [0])
    tot = 0.0
    scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]] + FT.graduated_scenarios(exam)
    for s in scen:
        t = s.split("/", 1)[0]
        f = int(exam.get("task_family") or 0) if t == exam["task"] else int(FAM.spec_family(g.get(t)) or 0)
        off = (int(dr["regression"]["reps"]) if s in reg else int(dr["default"])) if dr else int(exam["reps"])
        tot += (off + n_on_k) * w(f)
    n_on = len((exam.get("first_time") or {}).get("dev_on_reps") or exam.get("dev_on_reps") or [0])
    for t, sp in ft_dev.items():
        tot += len(FT.task_scenarios(t, sp)) * (R + n_on) * w(sp.get("family") or 0)
    return tot


def frozen_compiler(n: int, repo: Path = REPO):
    """stage/exam.py as lineage n will compile it: main's, with lineage n's pending boundary patch applied to a temp copy
    when there is one that still applies (D81: the driver applies it at the boundary, before the freeze). -> (module,
    the patch's repo path or None when main's compiler is used as it is)."""
    import shutil
    import subprocess
    import tempfile
    L = _lineages()
    rel = L.BOUNDARY_PATCH.format(n=n)
    pf = repo / rel
    with tempfile.TemporaryDirectory(prefix="era2-exam-") as d:
        (Path(d) / "stage").mkdir()
        shutil.copy2(repo / "stage" / "exam.py", Path(d) / "stage" / "exam.py")
        used = None
        if pf.is_file() and "stage/exam.py" in L.patch_files(pf.read_text()):
            r = subprocess.run(["git", "apply", str(pf)], cwd=d, capture_output=True, text=True, timeout=60)
            used = rel if r.returncode == 0 else None   # already applied on main (or not applicable): main's as it is
        spec = importlib.util.spec_from_file_location(f"era2_exam_l{n}", Path(d) / "stage" / "exam.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    return mod, used


def seed_pages(n: int, exam: dict, repo: Path = REPO) -> dict:
    """Where lineage n's P4a dev and guard seeds lie, and which compiler accepts them: main's frozen stage/exam.py, or
    only with lineage n's pending boundary patch (D99 implementation note 2: lineage 9's dev page 966000). Checks every
    dev / guard cell seed of the exam (stage/seedcheck.py exam_seeds, the freeze's own view). -> {split: {base, page, offsets, by}}, by
    "main" | "<patch path> (pending: applied at the boundary)" | "REFUSED: <reason>"."""
    from stage import exam as X0
    from stage import seedcheck as SC
    sch = exam.get("seed_scheme") or {}
    if sch.get("kind") != "per-cell":
        return {}
    stride, owned = int(sch.get("stride", 20)), sch.get("owned") or {}
    X1, patch = frozen_compiler(n, repo)
    s = SC.exam_seeds(exam)
    out = {}
    for split, key, seeds in (("dev", "dev_base", sorted(s["dev-off"] | s["dev-on"])),
                              ("guard", "guard_base", sorted(s["guard"]))):
        base = int(exam["seeds"][key])
        lo, hi = (owned.get(split) or [base % stride, base % stride])
        info = {"base": base, "page": base - base % int(_lineages().PAGE_SIZE), "offsets": [int(lo), int(hi)],
                "seeds": len(seeds), "min": min(seeds), "max": max(seeds)}
        try:
            for x in seeds:
                X0.check_seed(x, split)
            info["by"] = "main"
        except X0.Refused as e0:
            try:
                if patch is None:
                    raise X1.Refused(str(e0))
                for x in seeds:
                    X1.check_seed(x, split)
                info["by"] = f"{patch} (pending: applied at the {n - 1} -> {n} boundary, before the freeze)"
            except X1.Refused as e1:
                info["by"] = f"REFUSED: {e1}"
        out[split] = info
    return out


def put_back_history(tid: str, m: int, exams_dir: Path) -> dict:
    """The last (task, seed) windows a task used, from the exam files up to lineage m, newest first: known in lineage k
    (graduated, its offsets / pages: the next windows start after them), or a first-time dev task of lineage k (dev
    offsets +0..+R-1: dev starts at +R, guard and train at +0, as graduation_plan's first-time-dev rule). Neither (a
    held-out task scored at a final: only validation and Vault seeds): every split from +0 (graduation_plan's released
    held-out rule). -> {kind, lineage, start {split: offset}, pages}."""
    for k in range(m, 0, -1):
        ek = jload(Path(exams_dir) / f"lineage-{k}.json", {}) or {}
        g = ((ek.get("graduated") or {}).get("tasks") or {}).get(tid)
        if isinstance(g, dict):
            return {"kind": "known", "lineage": k, "from_lineage": g.get("from_lineage", g.get("authored_for")),
                    "start": {s: int(v[1]) + 1 for s, v in (g.get("offsets") or {}).items()},
                    "pages": dict(g.get("pages") or {})}
        ft = ek.get("first_time") or {}
        if tid in (ft.get("dev") or []) and int(ft.get("reps") or 0) > 0:
            return {"kind": "first-time-dev", "lineage": k, "from_lineage": k, "start": {"dev": int(ft["reps"])},
                    "pages": {}}
    return {"kind": "none", "lineage": None, "from_lineage": None, "start": {}, "pages": {}}


def put_back_windows(spec: dict, start: dict, pages0: dict | None, exam_m: dict, n: int) -> dict:
    """scripts/lineages.py graduation_plan's window rule (its inner offsets(); tested equal) for one task at the m -> n
    boundary: per split, widths from lineage m's exam (dev_reps.default else reps, reps, seeds.train_reps), the first
    window at or after start[split] that misses D41's +16..+19 within the stride; out of offsets -> the task's next page
    from +0 (D81; stage/firsttime.py max_page less D90's reserved train page). -> {offsets[, pages]}."""
    L = _lineages()
    stride = int((exam_m.get("seed_scheme") or {}).get("stride", 20))
    widths = {"dev": int((exam_m.get("dev_reps") or {}).get("default") or exam_m["reps"]), "guard": int(exam_m["reps"]),
              "train": int((exam_m.get("seeds") or {}).get("train_reps") or 0)}
    out, pages = {}, {}
    for split, width in widths.items():
        if width <= 0:
            continue
        page = int((pages0 or {}).get(split) or 0)
        w = L.next_window(int(start.get(split, 0)), width, stride)
        if w is None:   # D81: the task's next page of blocks, from +0
            page += 1
            w = L.next_window(0, width, stride) if page <= FT.max_page(spec, split) - L.d90_reserved(n, split) else None
        if w is None:
            raise ValueError(f"no fresh {split} offsets left after +{int(start.get(split, 0)) - 1} and no page left")
        out[split] = [w[0], w[1]]
        if page:
            pages[split] = page
    return {"offsets": out, **({"pages": pages} if pages else {})}


def plan_step(step: int, n: int, exam_m: dict, tasks_dir: Path, ledger: dict, used: set[str], *,
              lanes: int | None = None, max_hours: float = 10.0, p4a_conditions: int = DEFAULT_P4A_CONDITIONS,
              known_cap: int | None = None, ft_split: dict | None = None, targets: dict | None = None,
              cell_min: dict | None = None, allow_short: str | None = None,
              world_labs: tuple[str, ...] | list[str] | None = None, cuts_table: dict | None = None,
              withdrawn: dict | None = None, reserved: dict | None = None,
              asserted: list[str] | None = None, held: dict | None = None, put_back: dict | None = None,
              exams_dir: Path | None = None) -> dict:
    """The step exam (lineage n) from lineage m's exam, the task packages and the ready pool. -> {exam, report}.
    cell_min: {"<family>": Isaac lane-minutes a cell} for families slower than ISAAC_CELL_MIN (written to era2.cell_min
    and used for the wall time; absent = every cell at ISAAC_CELL_MIN, as before).
    allow_short: the recorded reason of a short step (D107 rule 2; with it a rule-C-only family takes its non-dim new
    tasks, D99 note 25); world_labs: the lab commits whose Jane-on records count (D99 note 26; None = any);
    cuts_table: read_conditions_table() of section B's D111 table; withdrawn: {TID: why} kept out of the exam.
    reserved (lineage 11 on): {TID: why} withdrawn the same way and recorded in era2.reserve with retention true (D127
    rulings 6 and 11); a READY one counts toward a new family's entry minimum, never drawn. put_back (lineage 12 on,
    D127 ruling 11): {TID: why} of lineage m's retention reserve entries back in the known set, on top of the family's
    target (exams_dir: the exam files for their seed-window history, default pack/exams)."""
    L = _lineages()
    m = n - 1
    out_first = n >= KEEP_OUT_FROM   # lineage 11 on: withdrawn and reserve tasks leave every pool before any draw
    if (reserved or asserted or held) and not out_first:
        raise ValueError(f"reserved / asserted: lineage {n} < {KEEP_OUT_FROM} (--reserve, --first-time: lineage 11 on)")
    rsv = dict(reserved or {})
    if set(rsv) & set(withdrawn or {}):
        raise ValueError(f"reserved and withdrawn both name {sorted(set(rsv) & set(withdrawn or {}))}")
    if rsv:   # a reserve task is withdrawn too (era2.withdrawn: apply_cuts and the driver's D124 keep it out)
        withdrawn = {**(withdrawn or {}), **rsv}
    hold = dict(held or {})   # lineage 11 on: held for this lineage only (era2.held; never withdrawn, never reserve)
    both = set(hold) & (set(withdrawn or {}) | set(asserted or []))
    if both:
        raise ValueError(f"held and withdrawn / reserved / asserted both name {sorted(both)}")
    known_m = set((exam_m.get("graduated") or {}).get("tasks") or {})
    if set(hold) & known_m:
        raise ValueError(f"held: {sorted(set(hold) & known_m)} are lineage {n - 1}'s known tasks, not first-time candidates")
    pb = dict(put_back or {})   # D127 ruling 11: only a retention reserve entry of lineage m's exam comes back
    rsv_m = ((exam_m.get("era2") or {}).get("reserve")) or {}
    if pb and n < PUT_BACK_FROM:
        raise ValueError(f"put back: lineage {n} < {PUT_BACK_FROM} (--put-back: lineage {PUT_BACK_FROM} on, D127 ruling 11)")
    not_rsv = sorted(t for t in pb if not (isinstance(rsv_m.get(t), dict) and rsv_m[t].get("retention")))
    if not_rsv:
        raise ValueError(f"put back: {not_rsv} not a retention reserve entry (era2.reserve, retention true) of lineage "
                         f"{n - 1}'s exam (D127 ruling 11)")
    both = set(pb) & (set(withdrawn or {}) | set(hold) | set(asserted or []))
    if both:
        raise ValueError(f"put back and withdrawn / reserved / held / asserted both name {sorted(both)}")
    out0 = (set(withdrawn or {}) | set(hold)) if out_first else set()
    lanes = plan_lanes(n) if lanes is None else int(lanes)
    tg = {int(f): v for f, v in (targets or {}).items()} if targets else FAM.targets(step=step)
    params = {"known_cap": int(known_cap or FAM.DEFAULT_KNOWN_CAP),
              "ft_split": dict(ft_split or FAM.DEFAULT_FT_SPLIT)}
    fams = sorted(tg)
    seed = f"{ERA2_SEED}/step-{step}"
    report: dict = {"step": step, "lineage": n, "from": m, "families": fams, "targets": {str(f): tg[f] for f in fams},
                    **params, "shortfall": {}}
    tdir = Path(tasks_dir)

    def tj_of(t: str) -> dict:
        return jload(tdir / t / "task.json", {}) or {}

    # pick-and-place: the base task's conditions, the graduated set, the first-time three
    conds = p4a_keep(list(exam_m["conditions"]), p4a_conditions)
    grad_m = (exam_m.get("graduated") or {}).get("tasks") or {}
    ft_m = exam_m.get("first_time") or {}
    cand = {t: sp for t, sp in grad_m.items() if (FAM.spec_family(sp) or 0) == 0}
    for t in ft_m.get("dev") or []:   # lineage m's first-time-dev tasks graduate at this boundary
        sp = (ft_m.get("tasks") or {}).get(t)
        if sp and (FAM.spec_family(sp) or 0) == 0:
            cand[t] = {**L._task_spec(sp), "from_lineage": m, "was": "first-time-dev"}
    rooms = {t: L.d88_room(tj_of(t)) for t in cand}
    verbs = {t: _verb(t, tj_of(t), ledger) for t in cand}
    k0 = max(0, int(tg.get(0, {}).get("known", 0)) - 1) if 0 in tg else 0
    keep0 = balanced([t for t in cand if t not in out0], rooms, verbs, k0, f"{seed}/pick-and-place")
    reserve = {t: {"family": 0, "out_at": n, "from_lineage": cand[t].get("from_lineage"),
                   "why": f"D99 step {step}: the pick-and-place retirement (P4a + {k0} graduated kept)"}
               for t in sorted(cand) if t not in keep0 and t not in out0}
    for t in sorted(t for t in cand if t in out0 and t not in rsv and t in (withdrawn or {})):   # as apply_cuts writes it
        reserve[t] = {"family": 0, "out_at": n, "why": f"withdrawn: {withdrawn[t]}", "left": "graduated"}
    ready = ready_tasks(tdir, used, n, ledger)
    # lineage 11 on (Hegemon, Nov 25): what lineage m's exam keeps out by the driver's own rule (scripts/lineages.py
    # exam_kept_out, D124: era2.withdrawn, era2.reserve out at or before n), and lineage m's graduated tasks, never
    # join a draw. `used` (exam files) misses a past lineage's sealed tasks, which are tokens there: lineage 9's sealed
    # T580, scored at its final, graduated at 9 -> 10 and rotated out to lineage 10's reserve, is no first-time task.
    kept_m: dict[str, str] = {}
    if out_first:
        kept_m = {t: f"lineage {m}'s exam keeps it out: {w}" for t, w in L.exam_kept_out(exam_m, n).items()}
        for t in sorted(grad_m):
            kept_m.setdefault(t, f"lineage {m}'s graduated (known) task")
        gone_m = {t: kept_m[t] for t in sorted(ready) if t in kept_m}
        report["kept_out_by_m"] = gone_m
        ready = {t: tj for t, tj in ready.items() if t not in gone_m}
    rsv_ready = {t: ready[t] for t in sorted(rsv) if t in ready}
    if out0:
        ready = {t: tj for t, tj in ready.items() if t not in out0}
    by_fam: dict[int, list[str]] = {}
    for t, tj in ready.items():
        try:
            by_fam.setdefault(FAM.task_family(tj), []).append(t)
        except FAM.Era2Error:
            continue
    led_idx = {e.get("task"): e for e in ledger.get("tasks") or []}
    reid = reids_of(ready, used, withdrawn)   # D127: re-ids of withdrawn admitted tasks are not new tasks to the gate
    if reid:
        report["reid"] = {t: f"re-id of {p} (lighting: counted as its parent)" for t, p in sorted(reid.items())}
    mix = DIV.lighting_mix(step, {f: [(t, (led_idx.get(t) or {}).get("lighting_label") or "?")
                                       for t in sorted(ts) if "family" in ready[t] and t not in reid]
                                  for f, ts in by_fam.items() if f in tg and any("family" in ready[t] and t not in reid
                                                                                 for t in ts)})
    report["lighting_mix"] = mix
    light_viol: dict[int, list[dict]] = {}
    for v in mix["violations"]:
        if mix["gate"] and v["family"] is not None and int(v["family"]) != 0:
            light_viol.setdefault(int(v["family"]), []).append(v)
    # D127: a re-id reads as its parent
    label = lambda t: (led_idx.get(reid.get(t, t)) or {}).get("lighting_label") or "?"   # noqa: E731
    known_new: dict[str, dict] = {}
    ft_new: dict[str, dict] = {}
    widths = {"dev": int((exam_m.get("dev_reps") or {}).get("default") or exam_m["reps"]), "guard": int(exam_m["reps"]),
              "train": int((exam_m.get("seeds") or {}).get("train_reps") or 0)}
    offs = {}
    for split, w in widths.items():
        if w > 0:
            win = L.next_window(0, w, FT.STRIDE)
            offs[split] = [win[0], win[1]]
    room_used: dict[str, int] = {}
    fams_m = set(FAM.families(exam_m)) if FAM.era2(exam_m) else set()
    # lineage m's tasks that come back by the driver's graduation (known + first-time dev; sealed ones are counts only)
    carried: dict[int, list[str]] = {}
    for t, sp in grad_m.items():
        carried.setdefault(FAM.spec_family(sp) or 0, []).append(t)
    carry_m0 = ((exam_m.get("first_time_carry") or {}).get("tasks") or {})
    for t in ft_m.get("dev") or []:
        sp = (ft_m.get("tasks") or {}).get(t)
        if sp:
            carried.setdefault(FAM.spec_family(sp) or 0, []).append(t)
    wd = dict(withdrawn or {})
    # Hegemon (Nov 24 ~11:58Z, restated 13:18Z): rule C (a bright or variable task) is read on the family AS IT ENTERS:
    # an entered family whose carried tasks (lineage m's, coming back by graduation) include a bright or variable one
    # meets it, whatever its new tasks' light
    lit_carried = {f: sorted([t for t in ts if t not in wd and label(t) in ("bright", "variable")]
                             + [r for r, p in reid.items() if p in ts and label(p) in ("bright", "variable")])
                   for f, ts in carried.items() if f in fams_m and f != 0}
    for f, lit in lit_carried.items():
        if lit and f in light_viol:
            light_viol[f] = [v for v in light_viol[f] if v["rule"] != "C"]
            if not light_viol[f]:
                del light_viol[f]
            report.setdefault("lighting_c_by_carried", {})[str(f)] = lit
    held: dict[str, dict] = {}
    held_new: dict[str, dict] = {}
    lighting_missed: dict[str, list[str]] = {}
    dim_refused: dict[str, list[str]] = {}
    reach = {t: jane_reach(tj, world_labs) for t, tj in {**ready, **rsv_ready}.items()}
    for t, ok in (((cuts_table or {}).get("counts")) or {}).items():   # section B's note-26 audit of the records
        if t in reach and ok and not reach[t]["reaches"]:
            reach[t] = {"reaches": ["(section B's record)"], "record": "l10-conditions.json",
                        "why": "reaches Jane (section B's D111/note-26 table)"}
        elif t in reach and ok is False and reach[t]["reaches"]:
            reach[t] = {"reaches": [], "record": "l10-conditions.json",
                        "why": f"no challenge won after a Jane call (section B's table; {REFLEX_LINE})"}
    for f in list(fams):
        want_k = int(tg[f]["known"]) - (1 if f == 0 else 0) - (len(keep0) if f == 0 else 0)
        want_f = int(tg[f]["first_time"])
        pool = sorted(by_fam.get(f, []))
        existing = f == 0 or f in fams_m
        rules = {v["rule"] for v in light_viol.get(f, [])}
        msgs = [v["message"] for v in light_viol.get(f, [])]
        if rules:   # D99 note 9 gate (step 2 on)
            if allow_short and rules == {"C"}:   # D99 note 25: only the bright-or-variable miss; non-dim new tasks go in
                lighting_missed[str(f)] = msgs
            elif existing:   # an entered family stays (its tasks come back by graduation); its NEW tasks wait
                waiting = [t for t in pool if t not in reid]   # D127: a re-id is not a new task; it does not wait
                held_new[str(f)] = {"name": FAM.FAMILIES[f], "short": FAM.SHORT[f], "ready": len(waiting),
                                    "lighting": msgs, "waiting": waiting}
                pool = [t for t in pool if t in reid]
            else:            # a new family waits for a lit task
                fams.remove(f)
                held[str(f)] = {"name": FAM.FAMILIES[f], "short": FAM.SHORT[f], "ready": len(pool), "lighting": msgs}
                continue
        if mix["gate"] and f != 0 and pool:   # D99 note 25: no dim task takes the family's dim share over half
            sup_t = {t: set(supersedes_of(ready[t])) for t in pool}
            base = [t for t in carried.get(f, []) if t not in wd]
            acc: list[str] = [t for t in sorted(pool) if t in reid]   # D127: in its parent's place, never refused
            for t in sorted((t for t in pool if t not in reid), key=lambda t: (label(t) == "dim", t)):
                if label(t) == "dim":
                    gone = set().union(sup_t[t], *(sup_t[a] for a in acc))
                    fam_now = [b for b in base if b not in gone] + acc + [t]
                    if 2 * sum(1 for b in fam_now if label(b) == "dim") > len(fam_now):
                        dim_refused.setdefault(str(f), []).append(t)
                        continue
                acc.append(t)
            pool = sorted(acc)
        rank = lambda t: (not reach[t]["reaches"], t)   # noqa: E731 - D99 note 26: tasks that reach Jane first
        marked_d = sorted((t for t in pool if ready[t].get("origin") == FAM.ORIGIN_DIRECT), key=rank)
        marked_f = sorted((t for t in pool if ready[t].get("origin") == "first-time"), key=rank)
        free = [t for t in pool if t not in marked_d and t not in marked_f]
        random.Random(f"{seed}/family-{f}").shuffle(free)
        free.sort(key=lambda t: not reach[t]["reaches"])   # stable: the seeded order within each group
        new_f = f != 0 and f not in fams_m   # D99 note 5 ruling 3: a new family enters only at the minimum
        need = {k: min(v, int(tg[f][k])) for k, v in FAM.ENTRY_MIN.items()} if new_f else {"known": 0, "first_time": 0}
        # Hegemon (Nov 25): a READY reserve task of a NEW family counts toward its entry minimum (never drawn): known if
        # marked direct-known, else first-time; D99 note 26's reach as for a drawn task
        rs_f = [t for t in sorted(rsv_ready) if new_f and _fam_or(rsv_ready[t]) == f
                and (world_labs is None or reach[t]["reaches"])]
        rs_d = [t for t in rs_f if rsv_ready[t].get("origin") == FAM.ORIGIN_DIRECT]
        rs_f = [t for t in rs_f if t not in rs_d]
        # first-time: the marked ones first, then unmarked, each room-balanced (D88's selection; its per-room cap
        # counts across families). A new family without a marked direct-known task keeps one unmarked task for its
        # known set when its first-time minimum still holds.
        joined, used_here = [], dict(room_used)
        for group in (marked_f, free):
            cap = want_f - len(joined)
            if group is free and new_f and len(marked_d) + len(rs_d) < need["known"]:
                cap = min(cap, max(need["first_time"] - len(rs_f) - len(joined),
                                   len(free) - (need["known"] - len(marked_d) - len(rs_d))))
            rmap = {t: L.d88_room(ready[t]) for t in group}
            got, _left = L.d88_select(rmap, used_here, cap) if cap > 0 and rmap else ([], [])
            for t in got:
                used_here[rmap[t]] = used_here.get(rmap[t], 0) + 1
            joined += got
        free = [t for t in free if t not in joined]
        direct = (marked_d + free)[:max(0, want_k)] if f != 0 else marked_d[:max(0, want_k)]
        # D99 note 26: the minimum counts only tasks with a challenge won after a Jane call on the lineage's world
        n26 = new_f and world_labs is not None   # D99 note 26 (lineage 10 on: the CLI passes the world's labs)
        cnt_d = [t for t in direct if reach[t]["reaches"]] if n26 else direct
        cnt_f = [t for t in joined if reach[t]["reaches"]] if n26 else joined
        if new_f and (len(cnt_d) + len(rs_d) < need["known"] or len(cnt_f) + len(rs_f) < need["first_time"]):
            fams.remove(f)
            held[str(f)] = {"name": FAM.FAMILIES[f], "short": FAM.SHORT[f], "direct": len(cnt_d),
                            "first_time": len(cnt_f), "ready": len(pool), "min": need,
                            **({"reserve": rs_d + rs_f} if rs_d or rs_f else {}),
                            **({"reflex_only": sorted(t for t in direct + joined if not reach[t]["reaches"])}
                               if len(cnt_d) < len(direct) or len(cnt_f) < len(joined) else {})}
            continue
        if new_f and (len(cnt_d) < need["known"] or len(cnt_f) < need["first_time"]):   # only with reserve tasks
            report.setdefault("entry_by_reserve", {})[str(f)] = sorted(rs_d + rs_f)
        room_used = used_here
        for t in joined:
            ft_new[t] = {**L._task_spec(ready[t]), "family": f}
        for t in direct:
            known_new[t] = {**L._task_spec(ready[t]), "family": f, "origin": FAM.ORIGIN_DIRECT, "authored_for": n,
                            "offsets": dict(offs)}
        back = sorted(t for t in carried.get(f, []) if t not in wd) if f != 0 else []
        got_k = len(direct) + ((1 + len(keep0)) if f == 0 else 0)
        sf = {}
        if got_k + len(back) < int(tg[f]["known"]):
            sf["known"] = int(tg[f]["known"]) - got_k - len(back)
        if len(joined) < want_f:
            sf["first_time"] = want_f - len(joined)
        if sf:
            report["shortfall"][str(f)] = sf
        report.setdefault("per_family", {})[str(f)] = {
            "name": FAM.FAMILIES[f], "known": got_k, "first_time": len(joined), "ready": len(pool),
            "direct": sorted(direct), "first_time_tasks": sorted(joined),
            **({"carried": back} if back else {}),
            **({"base_conditions": conds, "graduated_kept": keep0,
                "kept_rooms": sorted({rooms[t] for t in keep0}), "kept_verbs": sorted({verbs[t] for t in keep0}),
                "candidates": len(cand), "candidate_rooms": len(set(rooms.values())),
                "candidate_verbs": len(set(verbs.values()))} if f == 0 else {})}
    new_all = [f for f in sorted(tg) if f != 0 and f not in fams_m]
    qual = [f for f in new_all if str(f) not in held]
    lighting_missed = {f: v for f, v in lighting_missed.items() if f not in held}
    # D99 note 26 ruling 2: a joined task whose Jane-on record shows no challenge won after a Jane call (any family but
    # pick-and-place), or a new family's task without a record: an extra, reported with the line
    reflex = {t: reach[t]["why"] for t in sorted(list(known_new) + list(ft_new))
              if world_labs is not None and t in reach and not reach[t]["reaches"]
              and (FAM.task_family(ready[t]) not in fams_m or reach[t]["record"]) and FAM.task_family(ready[t]) != 0}
    report.update({"families": fams, "targets": {str(f): tg[f] for f in fams}, "held": held, "held_new": held_new,
                   "lighting_missed": lighting_missed, "dim_refused": dim_refused, "reflex_only": reflex,
                   "new_families": new_all, "qualifying": qual, "min_families": FAM.STEP_MIN_FAMILIES,
                   "ready": len(qual) >= min(FAM.STEP_MIN_FAMILIES, len(new_all))})
    rule_a = [v["message"] for v in mix["violations"] if mix["gate"] and v["rule"] == "A"]
    if rule_a:   # D99 note 9: the step fails on rule A
        report["ready"] = False
        report["lighting_refused"] = rule_a
    # superseded tasks (task.json `supersedes`): a new task in this exam retires the old one to the reserve, so neither
    # this plan nor the driver's graduation and rotation (rotate_graduation: a reserve task never comes back) nor the
    # first-time trim (trim_first_time) puts both in one exam
    sup = {o: t for o, t in superseded_in(tdir, list(known_new) + list(ft_new)).items()}
    ftm_tasks = (ft_m.get("tasks") or {}) if ft_m else {}
    for old, new in sorted(sup.items()):
        fam_old = next((FAM.spec_family(x.get(old)) for x in (grad_m, ftm_tasks, known_new, ft_new) if old in x), None)
        keep0 = [t for t in keep0 if t != old]
        known_new.pop(old, None)
        ft_new.pop(old, None)
        reserve[old] = {"family": int(fam_old if fam_old is not None else (known_new.get(new) or ft_new.get(new) or {}).get("family") or 0),
                        "out_at": n, "superseded_by": new, "from_lineage": (grad_m.get(old) or {}).get("from_lineage"),
                        "why": f"superseded by {new} (its task.json `supersedes`) at the {m} -> {n} boundary: one exam "
                               f"never holds both"}
    report["superseded"] = dict(sorted(sup.items()))
    for t, why in sorted(rsv.items()):   # lineage 11 on: the retention list (D127 rulings 6, 11), never drawn above
        fam_t = next((FAM.spec_family(x[t]) for x in (grad_m, ftm_tasks, carry_m0) if isinstance(x.get(t), dict)), None)
        if fam_t is None:
            fam_t = _fam_or(rsv_ready.get(t) or tj_of(t), 0)
        reserve[t] = {"family": int(fam_t or 0), "out_at": n, "why": f"reserve: {why}", "retention": True,
                      **({"left": "graduated"} if t in grad_m else {})}
    for f, v in (report.get("per_family") or {}).items():   # a carried task superseded by a new one does not come back
        if v.get("carried"):
            v["carried"] = [t for t in v["carried"] if t not in sup]
            tgt = int(tg[int(f)]["known"])
            if v["known"] + len(v["carried"]) < tgt:
                report["shortfall"].setdefault(f, {})["known"] = tgt - v["known"] - len(v["carried"])
            elif "known" in (report["shortfall"].get(f) or {}):
                report["shortfall"][f].pop("known")
    pb_specs: dict[str, dict] = {}
    for t, why in sorted(pb.items()):   # D127 ruling 11: back in the known set, ON TOP of the family's target
        tj = tj_of(t)
        if not tj.get("conditions"):
            raise ValueError(f"put back: {t} has no tasks/{t}/task.json with conditions")
        f = _fam_or(tj, rsv_m[t].get("family"))
        if f not in fams:
            raise ValueError(f"put back: {t}'s family {f} is not in lineage {n}'s families {fams}")
        sp = {**L._task_spec(tj), "family": int(f)}   # the full condition list (D111 cuts apply below, as to any task)
        hist = put_back_history(t, m, Path(exams_dir) if exams_dir else REPO / "pack" / "exams")
        try:
            win = put_back_windows(sp, hist["start"], hist["pages"], exam_m, n)
        except ValueError as ex:
            raise ValueError(f"put back: {t}: {ex}") from ex
        pb_specs[t] = {**sp, "from_lineage": m if hist["from_lineage"] is None else int(hist["from_lineage"]),
                       "was": "put-back", **win}
        report.setdefault("put_back", {})[t] = {"why": str(why), "family": int(f),
                                                "history": {"kind": hist["kind"], "lineage": hist["lineage"]}, **win}
        pf = (report.get("per_family") or {}).get(str(f))
        if pf is not None:
            pf["put_back"] = sorted(list(pf.get("put_back") or []) + [t])
    # the exam
    e = json.loads(json.dumps(exam_m))
    for k in ("first_time_carry",):
        e.pop(k, None)
    e["conditions"] = conds
    keep_s = {f"{e['task']}/{c}/{p}" for c in conds for p in e["profiles"]}
    if (e.get("dev_reps") or {}).get("regression"):
        e["dev_reps"]["regression"]["scenarios"] = [s for s in e["dev_reps"]["regression"]["scenarios"] if s in keep_s]
    try:
        moved = L.next_owned_seeds(exam_m)
        if moved:
            e.update(moved)
        report["seeds"] = "moved to fresh offsets" if moved else "unchanged (no owned offsets)"
    except L.Blocked as b:
        report["seeds"] = f"NOT moved: {b}"
    e["heldout_tokens_file"] = ""
    e["graduated"] = {**{k: v for k, v in (e.get("graduated") or {}).items() if k != "tasks"},
                      "tasks": {**{t: {k: v for k, v in cand[t].items() if k not in ("train_repair",)} | {"family": 0}
                                   for t in keep0}, **known_new, **pb_specs}}
    ftb = L.ft_settings(ft_m) if ft_m else {}
    e["first_time"] = {**ftb, "tasks": dict(sorted(ft_new.items()))}
    if not e["first_time"]["tasks"]:
        e.pop("first_time")
    e.update({"era": 2, "families": fams, "task_family": 0,
              "era2_step": {"n": step, "end_after_gen": 1},
              "era2": {**params, "targets": {str(f): tg[f] for f in fams}, "reserve": reserve,
                       **({"cell_min": {str(k): float(v) for k, v in cell_min.items()}} if cell_min else {})}})
    # lineage 10's freeze (D107, D99 notes 25-26, D111, D99 note 24): recorded in the exam, applied to its tasks here and
    # again by the driver after its graduation (rotate_graduation, trim_first_time call apply_cuts)
    x = e["era2"]
    if lighting_missed:
        x["lighting_missed"] = {f: v for f, v in sorted(lighting_missed.items())}
    if reflex:
        x["reflex_only"] = {t: REFLEX_LINE for t in reflex}
    if allow_short:
        x["short_step"] = {"why": str(allow_short), "ready": bool(report["ready"]), "qualifying": qual,
                           "new_families": new_all, "min_families": FAM.STEP_MIN_FAMILIES,
                           "held": {f: (h.get("lighting") or [f"below the minimum {h['min']['known']} + "
                                                               f"{h['min']['first_time']} (D99 notes 5, 26)"])
                                    for f, h in sorted(held.items())},
                           **({"held_new_tasks": {f: h["lighting"] for f, h in sorted(held_new.items())}} if held_new else {}),
                           **({"lighting_override": sorted(lighting_missed)} if lighting_missed else {})}
    if wd:
        x["withdrawn"] = {t: str(w) for t, w in sorted(wd.items())}
    if pb:   # D127 ruling 11: the reports show it; rotate_graduation drops lineage m's reserve entry at the boundary
        x["put_back"] = {t: str(w) for t, w in sorted(pb.items())}
    if hold:   # lineage 11 on (Hegemon, Nov 25): out of this lineage only; the driver parks a held carry, unseen
        x["held"] = {t: {"lineage": n, "why": str(w), "never_scored": True} for t, w in sorted(hold.items())}
        report["held_tasks"] = {t: str(w) for t, w in sorted(hold.items())}
    carry_m = carry_m0   # trim_first_time may draw these at the
    specs = {**{t: L._task_spec(sp) for t, sp in carry_m.items() if isinstance(sp, dict)},   # boundary: D111 covers them
             **{t: L._task_spec(sp) for t, sp in grad_m.items()},
             **{t: L._task_spec(sp) for t, sp in ((ft_m.get("tasks") or {}) if ft_m else {}).items()
                if t in (ft_m.get("dev") or [])},
             **e["graduated"]["tasks"], **((e.get("first_time") or {}).get("tasks") or {})}
    cc = conditions_cut(cuts_table or {}, specs)
    if cc:
        x["conditions_cut"] = cc
    e, cut_info = apply_cuts(e, n)
    report["conditions_cut"] = cc
    report["cut_applied"] = cut_info
    for t, r in (report.get("put_back") or {}).items():   # after the D111 cuts; the known cap after the boundary
        g = e["graduated"]["tasks"]
        f = int(r["family"])
        if t in g:
            r["conditions"] = list(g[t]["conditions"])
        else:
            r["lost"] = str((((e.get("era2") or {}).get("reserve") or {}).get(t) or {}).get("why"))
        own_f = sum(1 for s in g.values() if (FAM.spec_family(s) or 0) == f) + (1 if f == int(e.get("task_family", 0)) else 0)
        car = len(((report.get("per_family") or {}).get(str(f)) or {}).get("carried") or [])
        r["known_after_boundary"] = {"exam_own": own_f, "carried": car, "total": own_f + car,
                                     "target": int(tg[f]["known"]), "cap": params["known_cap"],
                                     "over_cap": own_f + car > params["known_cap"]}
    if out_first:   # lineage 11 on: what the step sends to the reserve, the retention list, and any leak past the draw
        if cut_info["withdrawn"]:
            report["withdrawn_after_draw"] = list(cut_info["withdrawn"])
        rx = (e.get("era2") or {}).get("reserve") or {}
        report["reserve_made"] = {t: str(r.get("why")) for t, r in sorted(rx.items()) if isinstance(r, dict)}
        report["retention"] = sorted(t for t, r in rx.items() if isinstance(r, dict) and r.get("retention"))
    if asserted:   # --first-time: an assertion on the plan, never an input to the draw
        ft_now = set(((e.get("first_time") or {}).get("tasks")) or {})
        ok, bad = {}, {}
        for t in sorted(set(asserted)):
            if t in kept_m:
                bad[t] = kept_m[t]
            elif t in (withdrawn or {}):
                bad[t] = f"{'reserved' if t in rsv else 'withdrawn'} in this plan: {withdrawn[t]}"
            elif t in ft_now:
                ok[t] = "in the first-time set (the plan's draw)"
            elif t in carry_m0:
                ok[t] = (f"in lineage {m}'s first_time_carry, not kept out: the driver's trim (trim_first_time, "
                         f"newest first after the exam's own) decides its place at the boundary")
            else:
                bad[t] = "not in the first-time set after the draw"
        report["asserted_first_time"] = ok
        if bad:
            report["asserted_refused"] = bad
    live = {t: {"conditions": [c for c in sp.get("conditions") or [] if c not in cc.get(t, {})]}
            for t, sp in specs.items() if t not in wd and t not in sup and t not in reserve}
    report["open_conditions"] = open_conditions(cuts_table or {}, live) if cuts_table else {}
    report["dollar_terms"] = raise_dollar_terms(e)   # D101 addendum 1, ruling 2
    # the wrist sensor's faults per profile (stage/variants/touch.toml; floor/touchfaults.py, stage/touchspec.py): in the
    # exam file, so in its digest; reg is none, hard perturbs the wrist as it does the cameras and the gripper sensors
    st = TF.load_profiles()
    e["sense_touch"] = {p_: st[p_] for p_ in e["profiles"] if p_ in st}
    report["sense_touch"] = {p_: TF.describe(v) for p_, v in e["sense_touch"].items()}
    # cells and wall time; the dev reps are the lever (coverage before precision)
    dev_split = {}
    for f in fams:
        tf = sorted(t for t in ft_new if ft_new[t]["family"] == f)
        dev_split.update({t: ft_new[t] for t in tf[:max(0, len(tf) - params["ft_split"]["heldout"])]})
    held = [t for t in ft_new if t not in dev_split]

    def measure(ex: dict) -> dict:
        plan = FT.plan_power({**ex, "first_time": {**(ex.get("first_time") or {}), "tasks": ft_new}},
                             sorted(dev_split), held) if dev_split else {"R": 0}
        c = dev_cells_per_library(ex, dev_split, int(plan["R"]))
        if cell_min:   # per-family lane-minutes (era2.cell_min)
            mins = dev_lane_minutes(ex, dev_split, int(plan["R"]), cell_min)
            return {"R": int(plan["R"]), "cells": c, "hours_per_library_pair": round(2 * mins / max(1, lanes) / 60, 2),
                    "lane_hours_per_library_pair": round(2 * mins / 60, 1), "lane_min": round(mins, 1)}
        return {"R": int(plan["R"]), "cells": c, "hours_per_library_pair": round(wall_hours(c["total"], lanes), 2),
                "lane_hours_per_library_pair": round(wall_hours(c["total"], 1), 1)}
    before = measure(e)
    # D101: the lanes that run the full reps within max_hours a library pair (the alternative to any cut below)
    lanes_full = max(1, -(-int(round(before["lane_hours_per_library_pair"] * 60 if cell_min else
                                       wall_hours(before["cells"]["total"], 1) * 60)) // max(1, int(round(max_hours * 60)))))
    cut = None
    m_ = before
    while m_["hours_per_library_pair"] > max_hours and int((e.get("dev_reps") or {}).get("default") or 0) > MIN_DEV_REPS:
        e["dev_reps"]["default"] = int(e["dev_reps"]["default"]) - 1
        m_ = measure(e)
        cut = {"dev_reps_default": e["dev_reps"]["default"], "from": int(exam_m["dev_reps"]["default"]),
               "why": f"planned dev wall time {before['hours_per_library_pair']} h a library pair > {max_hours} h "
                      f"at {lanes} lanes (D99 addendum 1: seeds before tasks)"}
    if cut:
        e["era2"]["reps_cut"] = cut
    ref_ft = {t: sp for t, sp in (ft_m.get("tasks") or {}).items() if t in (ft_m.get("dev") or [])}
    ref_c = dev_cells_per_library(exam_m, ref_ft, int(ft_m.get("reps") or 0)) if ft_m else None
    report["previous_lineage"] = ({"lineage": m, "cells_per_library": ref_c, "hours_per_library_pair":
                                   round(wall_hours(ref_c["total"], lanes), 2),
                                   "lane_hours_per_library_pair": round(wall_hours(ref_c["total"], 1), 1)} if ref_c else None)
    report.update({"cells_per_library": m_["cells"], "R": m_["R"], "hours_per_library_pair": m_["hours_per_library_pair"],
                   "lane_hours_per_library_pair": m_["lane_hours_per_library_pair"],
                   "lanes": lanes, "max_hours": max_hours, "reps_cut": cut, "lanes_for_full_reps": lanes_full,
                   **({"before_cut": before} if cut else {}),
                   "assumption": f"{ISAAC_CELL_MIN} Isaac lane-min a cell (lineage 3 gen 0); new families may be slower"
                                 + (f"; per family {cell_min}" if cell_min else "")})
    e["_doc"] = (f"Lineage-{n} exam: D99 Era 2 step {step} (written by scripts/era2.py plan from lineage {m}'s exam). "
                 f"Families {fams}; P4a cut to {len(conds)} conditions; {len(keep0)} graduated pick-and-place tasks "
                 f"kept (room- and verb-balanced, seed {ERA2_SEED}); {len(known_new)} direct-known tasks; "
                 f"{len(ft_new)} first-time tasks (the Vault's draw is family-stratified, "
                 f"{params['ft_split']['heldout']} held out per family). The lineage ends at gen 1's verdict "
                 f"(era2_step; final if promoted); lineage {n + 1} seeds from its champion and its first shipped night "
                 f"library, adopted or not. {FAMILY_SCORE_NOTE}"
                 + (" D101 addendum 1: the dollar terms of its training keys sit at the top of their allowed ranges "
                    "(era2.dollar_terms); only the time terms bind." if report["dollar_terms"] else "")
                 + (f" D127 ruling 11: {', '.join(sorted(pb))} put back from lineage {m}'s retention reserve into the "
                    f"known set, on top of the family's target (era2.put_back)." if pb else ""))
    report["problems"] = FAM.check_exam(e) + supersede_problems(e, tdir) + reindex_problems(exam_m, e)
    trained = trained_ids(e)
    report["problems"] += [f"first-time {t}: Jane has trained on its frames (D108 rule 10): known only"
                           for t in sorted((e.get("first_time") or {}).get("tasks") or {}) if t in trained]
    report["problems"] += [f"sense_touch: no table for profile {p_}" for p_ in e["profiles"] if p_ not in e["sense_touch"]]
    report["problems"] += [f"put back {t}: left the known set again ({r['lost']})"
                           for t, r in sorted((report.get("put_back") or {}).items()) if r.get("lost")]
    sp = seed_pages(n, e)
    if sp:
        report["seed_pages"] = sp
        report["problems"] += [f"P4a {k} seeds {v['by']}" for k, v in sp.items() if v["by"].startswith("REFUSED")]
    return {"exam": e, "report": report}


def reindex_problems(exam_m: dict, e: dict) -> list[str]:
    """From step 2 on (lineage m already an era-2 exam): a kept base-task condition whose index, the profiles or the
    train base moved. The per-cell train block is condition index x profiles + profile index from train_base
    (night/trainset.py cell_problem, data/multiscene p4a_seed), so a move re-blocks every older train cell, the stored
    multi-scene set's rows and carried shifts a second time (step 1's cut did it once: D106, the l10-vlm-cells sweep).
    Step 1 (from an Era-1 exam) is the one accepted re-index."""
    if not FAM.era2(exam_m):
        return []
    cm, ce = list(exam_m.get("conditions") or []), list(e.get("conditions") or [])
    out = [f"P4a condition {c} re-indexed {cm.index(c)} -> {ce.index(c)}: its train block moves (older train cells, "
           f"the multi-scene set, carried shifts)" for c in ce if c in cm and cm.index(c) != ce.index(c)]
    if list(exam_m.get("profiles") or []) != list(e.get("profiles") or []):
        out.append(f"P4a profiles changed {exam_m.get('profiles')} -> {e.get('profiles')}: every train block moves")
    tb = lambda x: (x.get("seeds") or {}).get("train_base")   # noqa: E731
    if tb(exam_m) != tb(e):
        out.append(f"P4a train_base moved {tb(exam_m)} -> {tb(e)}: every train block moves")
    return out


def set_lab_pin(e: dict, commit: str, prev: str, lab_src: Path | None = None) -> dict:
    """The step exam's lab pin: `lab_commit` = commit (the short sha as given), refused unless the previous lineage's
    pin is its ancestor in the lab repo (a pin moves forward only). Mutates e. -> {from, to, ancestor_checked}."""
    import subprocess
    src = Path(lab_src or os.environ.get("JH_LAB_SRC", str(Path.home() / "src/physical-ai-lab")))
    if prev:
        r = subprocess.run(["git", "-C", str(src), "merge-base", "--is-ancestor", prev, commit], capture_output=True,
                           text=True, timeout=60, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        if r.returncode != 0:
            raise SystemExit(f"refused: lab {commit} is not a descendant of lineage m's pin {prev} ({src}; rc "
                             f"{r.returncode} {r.stderr.strip()[-200:]})")
    e["lab_commit"] = str(commit)
    return {"from": prev, "to": str(commit), "ancestor_checked": bool(prev)}


def used_ids(exams_dir: Path, upto: int) -> set[str]:
    L = _lineages()
    used: set[str] = set()
    for k in range(1, upto + 1):
        e = jload(exams_dir / f"lineage-{k}.json")
        if isinstance(e, dict):
            used |= L.exam_task_ids(e)
    return used


def text_report(r: dict) -> str:
    out = [f"Era 2 step {r['step']}: lineage {r['lineage']} from lineage {r['from']}'s exam; families {r['families']}; "
           f"known cap {r['known_cap']}, first-time split {r['ft_split']}"]
    for f, v in (r.get("per_family") or {}).items():
        out.append(f"  family {f} {v['name']}: known {v['known']} / target {r['targets'][f]['known']}, first-time "
                   f"{v['first_time']} / {r['targets'][f]['first_time']} (ready {v['ready']})")
        if v.get("base_conditions"):
            out.append(f"    P4a conditions kept: {', '.join(v['base_conditions'])}")
            out.append(f"    graduated pick-and-place kept: {', '.join(v['graduated_kept']) or '-'} (of {v['candidates']}; "
                       f"rooms {', '.join(v['kept_rooms'])}; verbs {', '.join(v['kept_verbs'])})")
        if v.get("direct"):
            out.append(f"    direct-known: {', '.join(v['direct'])}")
        if v.get("first_time_tasks"):
            out.append(f"    first-time: {', '.join(v['first_time_tasks'])}")
        if v.get("carried"):
            out.append(f"    carried from lineage {r['from']} (known stay known, first-time dev graduate): "
                       f"{', '.join(v['carried'])}")
        if v.get("put_back"):
            out.append(f"    put back from lineage {r['from']}'s retention reserve (D127 ruling 11; on top of the target): "
                       f"{', '.join(v['put_back'])}")
    for f, h in (r.get("held") or {}).items():
        if h.get("lighting"):
            out.append(f"  family {f} ({h['short']}): held by the lighting gate (D99 note 9): {'; '.join(h['lighting'])}")
            continue
        out.append(f"  family {f} ({h['short']}): {h['direct']} direct-known, {h['first_time']} first-time READY: below "
                   f"the minimum {h['min']['known']} + {h['min']['first_time']}, held to the next step"
                   + (f" (not counted, no challenge won after a Jane call on the lineage's world, D99 note 26: "
                      f"{', '.join(h['reflex_only'])})" if h.get("reflex_only") else ""))
    for f, h in (r.get("held_new") or {}).items():
        out.append(f"  family {f} ({h['short']}): stays with its lineage-{r['from']} tasks; its new tasks "
                   f"{', '.join(h['waiting']) or '-'} wait (lighting gate, D99 note 9): {'; '.join(h['lighting'])}")
    for f, msgs in (r.get("lighting_missed") or {}).items():
        out.append(f"  family {f}: lighting miss stated in every report (D99 note 25, applied with --allow-short): "
                   f"{'; '.join(msgs)}")
    for f, ts in (r.get("dim_refused") or {}).items():
        out.append(f"  family {f}: dim task(s) {', '.join(ts)} not added (the family's dim share would go over half, "
                   f"D99 note 25)")
    for t, why in (r.get("reflex_only") or {}).items():
        out.append(f"  {t}: an extra, not counted toward a minimum (D99 note 26): {why}")
    for t, why in (r.get("reid") or {}).items():
        out.append(f"  {t}: {why} (D127)")
    for f, ts in (r.get("entry_by_reserve") or {}).items():
        out.append(f"  family {f}: meets its entry minimum only with reserve task(s) {', '.join(ts)} (counted, never drawn; "
                   f"Hegemon, Nov 25)")
    for t, why in (r.get("kept_out_by_m") or {}).items():
        out.append(f"  {t}: out of every draw ({why})")
    for t, p in (r.get("put_back") or {}).items():
        k = p.get("known_after_boundary") or {}
        out.append(f"  put back (D127 ruling 11, era2.put_back): {t} (family {p['family']}): {p['why']}; known, conditions "
                   f"{', '.join(p.get('conditions') or []) or '-'}; windows {p['offsets']}"
                   + (f" pages {p['pages']}" if p.get("pages") else "")
                   + f" (graduation rule after its last windows: {p['history']['kind']}, lineage {p['history']['lineage']}); "
                   f"ON TOP of the family's known target {k.get('target')}: after the boundary {k.get('total')} known "
                   f"(exam's own {k.get('exam_own')} + carried {k.get('carried')}; sealed graduates not counted), cap "
                   f"{k.get('cap')}" + (": OVER THE CAP, the boundary's rotation keeps the exam's own (pinned) and rotates "
                                        "out the oldest carried" if k.get("over_cap") else "")
                   + (f"; LOST AGAIN: {p['lost']}" if p.get("lost") else ""))
    if r.get("held_tasks"):
        out.append(f"  held for lineage {r['lineage']} only (era2.held; never scored, not withdrawn, not reserved; a "
                   f"Vault carry waits in first_time_carry): " + "; ".join(f"{t} ({w})" for t, w in r["held_tasks"].items()))
    if r.get("asserted_first_time"):
        out.append("  asserted first-time: " + "; ".join(f"{t} ({w})" for t, w in r["asserted_first_time"].items()))
    for t, why in (r.get("asserted_refused") or {}).items():
        out.append(f"  REFUSED --first-time {t}: {why}")
    if r.get("never_held"):
        from stage import neverheld as NH  # noqa: PLC0415
        out.append("  never-held check (first-time and carried tasks against every earlier lineage):")
        out += ["  " + x for x in NH.table_ids(r["never_held"])]   # the plan's own pre-draw report (not the freeze log)
    if r.get("withdrawn_after_draw"):
        out.append(f"  WITHDRAWN AFTER THE DRAW (none expected from lineage {KEEP_OUT_FROM} on): "
                   f"{', '.join(r['withdrawn_after_draw'])}")
    if "reserve_made" in r:
        out.append(f"  reserve entries made at step {r['step']} (who leaves the exam and why):"
                   + (" -" if not r["reserve_made"] else ""))
        out += [f"    {t}: {why}" for t, why in r["reserve_made"].items()]
        out.append(f"  retention list (era2.reserve retention true; scored at generation 0 and the sealed final, D127 "
                   f"ruling 11): {', '.join(r.get('retention') or []) or '-'}")
    if r.get("open_conditions"):
        oc = r["open_conditions"]
        out.append(f"  D111: {sum(len(v) for v in oc.values())} condition(s) of {len(oc)} task(s) have no recorded win and "
                   f"no cut yet (kept in this build; --undecided cut at the cut-off if Hegemon so rules): "
                   + "; ".join(f"{t} {', '.join(cs)}" for t, cs in oc.items()))
    for t, cs in (r.get("conditions_cut") or {}).items():
        out.append(f"  {t}: conditions cut (D111, an exam entry): " + "; ".join(f"{c} ({w})" for c, w in cs.items()))
    for o, t in (r.get("superseded") or {}).items():
        out.append(f"  superseded: {o} -> reserve ({t} supersedes it; one exam never holds both)")
    out.append(f"  shortfall (the step waits for these; never faked): {r['shortfall'] or 'none'}")
    c = r.get("cells_per_library") or {}
    out.append(f"  dev cells per library: {c.get('total')} (known {c.get('known')}, first-time {c.get('first_time')} at R "
               f"{r.get('R')}); est. {r.get('hours_per_library_pair')} h per library pair at {r.get('lanes')} lanes "
               f"({r.get('lane_hours_per_library_pair')} lane-h; {r.get('assumption')})"
               + (f"; reps cut: {r['reps_cut']}" if r.get("reps_cut") else ""))
    if r.get("lanes_for_full_reps"):
        out.append(f"  full reps within {r.get('max_hours')} h a library pair need {r['lanes_for_full_reps']} lanes "
                   f"(planned {r.get('lanes')}; D101: add lanes rather than cut reps)")
    pv = r.get("previous_lineage")
    if pv:
        out.append(f"  for scale, lineage {pv['lineage']}: {pv['cells_per_library']['total']} dev cells per library, est. "
                   f"{pv['hours_per_library_pair']} h per library pair ({pv['lane_hours_per_library_pair']} lane-h)")
    for k, v in (r.get("dollar_terms") or {}).items():
        out.append(f"  {k}: {v['from']} -> {v['to']} (top of [{v['bound'][0]}, {v['bound'][1]}]); time terms unchanged "
                   f"{v['time']} (D101 addendum 1: only the time term binds)")
    for p_, d in (r.get("sense_touch") or {}).items():
        out.append(f"  wrist sensor faults, {p_}: {d}")
    out.append(f"  seeds: {r.get('seeds')}")
    for k, v in (r.get("seed_pages") or {}).items():
        out.append(f"    {k}: base {v['base']} (page {v['page']}, offsets +{v['offsets'][0]}..+{v['offsets'][1]}; "
                   f"{v['seeds']} seeds {v['min']}-{v['max']}) compiled by {v['by']}")
    if r.get("problems"):
        out.append(f"  exam problems: {r['problems']}")
    if r.get("lab_commit"):
        out.append(f"  lab pin: lab_commit {r['lab_commit']['from']} -> {r['lab_commit']['to']} (descendant checked)")
    if r.get("lighting_mix"):
        out += DIV.lighting_text(r["lighting_mix"])
    for m_ in r.get("lighting_refused") or []:
        out.append(f"  step refused by the lighting gate: {m_}")
    if "ready" in r:
        out.append(f"step exam ready: {'yes' if r['ready'] else 'no'} ({len(r['qualifying'])} of {len(r['new_families'])} "
                   f"new families qualify; needs >= {min(r['min_families'], len(r['new_families']))})")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--step", type=int, required=True)
    p.add_argument("--lineage", type=int, default=None, help="the step lineage (default: 8 + step)")
    p.add_argument("--from", dest="src", default=None, help="the previous lineage's exam (default lineage-<n-1>.json)")
    p.add_argument("--tasks-dir", default=str(REPO / "tasks"))
    p.add_argument("--lanes", type=int, default=None,
                   help="planned lanes (default: lanes_target of the step lineage's capacity plan, plan_lanes)")
    p.add_argument("--max-hours", type=float, default=10.0)
    p.add_argument("--p4a-conditions", type=int, default=DEFAULT_P4A_CONDITIONS)
    p.add_argument("--known-cap", type=int, default=None)
    p.add_argument("--ft-dev", type=int, default=None)
    p.add_argument("--ft-heldout", type=int, default=None)
    p.add_argument("--targets", default=None, help='JSON {"<family>": {"known": k, "first_time": f}}')
    p.add_argument("--cell-min", default=None, help='JSON {"<family>": Isaac lane-min a cell} (era2.cell_min; '
                                                    'family 9 long jobs, tasks/README.md)')
    p.add_argument("--lab-commit", default=None,
                   help="the step lineage's lab pin (exam key lab_commit; default: lineage m's). It must be a descendant "
                        "of lineage m's pin (lab main never moves a running lineage; a pin only moves forward)")
    p.add_argument("--allow-short", action="store_true",
                   help="D107 rule 2: write the step exam even when fewer new families qualify than the minimum, and "
                        "let a family missing only rule C take its non-dim new tasks (D99 note 25); needs --why")
    p.add_argument("--why", default=None, help="the recorded reason of --allow-short (era2.short_step.why)")
    p.add_argument("--world-labs", default=None,
                   help="comma-separated lab commits whose Jane-on records count toward a new family's minimum "
                        "(D99 note 26; default: --lab-commit and, for step 2, 0c2757a, the world-l10 commit)")
    p.add_argument("--conditions", default=None,
                   help="section B's D111 table (l10-conditions.json): cut conditions without a recorded win")
    p.add_argument("--undecided", choices=("keep", "cut"), default="keep",
                   help="a condition --conditions has no win or cut for yet: keep it (dry builds) or cut it (D111 at the "
                        "cut-off, when Hegemon rules so)")
    p.add_argument("--withdraw", action="append", default=[], metavar="TID:WHY",
                   help="keep a task out of the exam whatever the graduation or the Vault's carry brings (era2.withdrawn); "
                        "lineage 11 on it is out of every draw and counts for nothing")
    p.add_argument("--reserve", action="append", default=[], metavar="TID:WHY",
                   help="lineage 11 on: send a whole task to the reserve, scored for retention (D127 rulings 6, 11): "
                        "withdrawn as --withdraw and recorded in era2.reserve with retention true; a READY one counts "
                        "toward a new family's entry minimum, never drawn. Task-level only: a reserve of one condition "
                        "(e.g. T916, nominal only) is a condition cut (--conditions), not this flag")
    p.add_argument("--hold", action="append", default=[], metavar="TID:WHY",
                   help="lineage 11 on: hold a first-time candidate out of THIS lineage only (era2.held): out of every "
                        "draw, counts for nothing, never withdrawn or reserved; a Vault carry arriving at the boundary "
                        "waits, unseen, in first_time_carry for the next lineage")
    p.add_argument("--put-back", dest="put_back", action="append", default=[], metavar="TID:WHY",
                   help="lineage 12 on (D127 ruling 11): a retention reserve entry of lineage m's exam whose retention "
                        "score fell by more than 0.05 goes back into the known set (exam n's own graduated task, its "
                        "full condition list less any --conditions cut, windows by the graduation rule), on top of its "
                        "family's known target; recorded in era2.put_back. Refused for any other task")
    p.add_argument("--first-time", dest="first_time", action="append", default=[], metavar="TID",
                   help="lineage 11 on: assert TID is in the plan's first-time set (or in lineage m's first_time_carry for "
                        "the driver's trim) and not kept out; never an input to the draw; exit 2 if not")
    p.add_argument("--write", action="store_true", help="write pack/exams/lineage-<n>.json (never over an existing one)")
    p.add_argument("--json", action="store_true")
    cr = sub.add_parser("check-ready", help="every READY Era-2 task (and --exam's tasks) compiles and dry-builds here "
                                             "(scripts/era2_check.py)")
    cr.add_argument("--exam", default=None, help="also every task of this exam, its hooks and its lab_commit")
    cr.add_argument("--lab", default=None, help="lab commit of the stage texts and the dry build (default: the exam's)")
    cr.add_argument("--tasks-dir", default=str(REPO / "tasks"))
    cr.add_argument("--no-build", action="store_true", help="compile and stage texts only (no lab venv)")
    cr.add_argument("tids", nargs="*")
    cr.add_argument("--json", action="store_true")
    cr.add_argument("--lineage", type=int, default=None,
                    help="the exam's lineage (default: from its file name lineage-N); the sealed-text lint (D132 r8) "
                         "runs from lineage 12 on")
    cr.add_argument("--sealed-lint-only", action="store_true",
                    help="only the sealed-text lint (counts only; scripts/freeze.sh before the Vault draw)")
    cr.add_argument("--sealed-private", type=Path, default=None,
                    help="the lint's locations (file, line, labels; never a sealed id) to this file, mode 0600; never "
                         "under $JH_ROOT/runs")
    e1 = sub.add_parser("era1")
    e1.add_argument("--lineage", type=int, required=True)
    e1.add_argument("--exam", required=True)
    e1.add_argument("--runs", default="/data/jane-hegemon/runs")
    a = ap.parse_args(argv)
    if a.cmd == "check-ready":
        from scripts import era2_check as EC  # noqa: PLC0415 - only this command needs it
        runs = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")) / "runs"
        if a.sealed_private is not None and str(a.sealed_private.resolve()).startswith(str(runs.resolve()) + "/"):
            print("refused: --sealed-private never under $JH_ROOT/runs (a file the run dir keeps; D132 rule 1)",
                  file=sys.stderr)
            return 2
        res = EC.check_ready(Path(a.tasks_dir), json.loads(Path(a.exam).read_text()) if a.exam else None, a.lab,
                             a.tids, build=not a.no_build and not a.sealed_lint_only, exam_path=a.exam,
                             lineage=a.lineage, sealed_lint_only=a.sealed_lint_only, sealed_private=a.sealed_private)
        print(json.dumps(res, indent=1) if a.json else EC.text(res))
        return 0 if res["ok"] and not res.get("build_missing") else (2 if res.get("build_missing") else 1)
    if a.cmd == "era1":
        res = era1_prev(Path(a.runs), a.lineage, json.loads(Path(a.exam).read_text()))
        print(json.dumps(res))
        return 0
    n = a.lineage or 8 + a.step
    exams = REPO / "pack" / "exams"
    src = Path(a.src) if a.src else exams / f"lineage-{n - 1}.json"
    exam_m = json.loads(src.read_text())
    ledger = jload(Path(a.tasks_dir) / "diversity-ledger.json", {}) or {}
    split = None
    if a.ft_dev is not None or a.ft_heldout is not None:
        split = {"dev": a.ft_dev if a.ft_dev is not None else FAM.DEFAULT_FT_SPLIT["dev"],
                 "heldout": a.ft_heldout if a.ft_heldout is not None else FAM.DEFAULT_FT_SPLIT["heldout"]}
    if a.allow_short and not (a.why or "").strip():
        print("refused: --allow-short needs --why (D107 rule 2: the override is recorded with its reason)", file=sys.stderr)
        return 2
    wl = [x for x in (a.world_labs or "").split(",") if x.strip()] or \
        [x for x in ([a.lab_commit] + (["0c2757a"] if a.step == 2 else [])) if x]
    wd = {}
    for w in a.withdraw:
        t, _, why = w.partition(":")
        if not TID_RE.match(t.strip()) or not why.strip():
            print(f"refused: --withdraw {w!r}: want TID:why", file=sys.stderr)
            return 2
        wd[t.strip()] = why.strip()
    rs = {}
    for w in a.reserve:
        t, _, why = w.partition(":")
        if not TID_RE.match(t.strip()) or not why.strip():
            print(f"refused: --reserve {w!r}: want TID:why", file=sys.stderr)
            return 2
        rs[t.strip()] = why.strip()
    if rs and n < KEEP_OUT_FROM:
        print(f"refused: --reserve is lineage {KEEP_OUT_FROM} on (lineage {n}: --withdraw)", file=sys.stderr)
        return 2
    hd = {}
    for w in a.hold:
        t, _, why = w.partition(":")
        if not TID_RE.match(t.strip()) or not why.strip():
            print(f"refused: --hold {w!r}: want TID:why", file=sys.stderr)
            return 2
        hd[t.strip()] = why.strip()
    if hd and n < KEEP_OUT_FROM:
        print(f"refused: --hold is lineage {KEEP_OUT_FROM} on (lineage {n})", file=sys.stderr)
        return 2
    if set(hd) & (set(wd) | set(rs) | set(a.first_time)):
        print(f"refused: --hold and --withdraw/--reserve/--first-time both name "
              f"{', '.join(sorted(set(hd) & (set(wd) | set(rs) | set(a.first_time))))}", file=sys.stderr)
        return 2
    if a.first_time and n < KEEP_OUT_FROM:
        print(f"refused: --first-time is lineage {KEEP_OUT_FROM} on (lineage {n})", file=sys.stderr)
        return 2
    if any(not TID_RE.match(t) for t in a.first_time):
        print(f"refused: --first-time {a.first_time!r}: want TIDs", file=sys.stderr)
        return 2
    if set(rs) & set(wd):
        print(f"refused: --reserve and --withdraw both name {', '.join(sorted(set(rs) & set(wd)))}", file=sys.stderr)
        return 2
    pbk = {}
    for w in a.put_back:
        t, _, why = w.partition(":")
        if not TID_RE.match(t.strip()) or not why.strip():
            print(f"refused: --put-back {w!r}: want TID:why", file=sys.stderr)
            return 2
        pbk[t.strip()] = why.strip()
    if pbk and n < PUT_BACK_FROM:
        print(f"refused: --put-back is lineage {PUT_BACK_FROM} on (lineage {n})", file=sys.stderr)
        return 2
    if set(pbk) & (set(wd) | set(rs) | set(hd) | set(a.first_time)):
        print(f"refused: --put-back and --withdraw/--reserve/--hold/--first-time both name "
              f"{', '.join(sorted(set(pbk) & (set(wd) | set(rs) | set(hd) | set(a.first_time))))}", file=sys.stderr)
        return 2
    try:
        out = plan_step(a.step, n, exam_m, Path(a.tasks_dir), ledger, used_ids(exams, n - 1), lanes=a.lanes,
                        max_hours=a.max_hours, p4a_conditions=a.p4a_conditions, known_cap=a.known_cap, ft_split=split,
                        targets=json.loads(a.targets) if a.targets else None,
                        cell_min=json.loads(a.cell_min) if a.cell_min else None,
                        allow_short=a.why.strip() if a.allow_short else None, world_labs=wl or None,
                        cuts_table=read_conditions_table(Path(a.conditions), a.undecided) if a.conditions else None,
                        withdrawn=wd or None, reserved=rs or None, asserted=a.first_time or None, held=hd or None,
                        put_back=pbk or None, exams_dir=exams)
    except ValueError as ex:
        if not pbk or not str(ex).startswith("put back"):
            raise
        print(f"refused: {ex}", file=sys.stderr)   # --put-back: not a retention reserve entry of lineage m, ...
        return 2
    if a.lab_commit:   # the step lineage's lab pin (exam key lab_commit; lineage.sh JH_LAB_COMMIT, stage/conformance)
        out["report"]["lab_commit"] = set_lab_pin(out["exam"], a.lab_commit, str(exam_m.get("lab_commit") or ""))
    if n >= KEEP_OUT_FROM:   # the never-held check (overseer, Nov 25): always on, refuses below; scripts/freeze.sh too
        from stage import neverheld as NH  # noqa: PLC0415
        tids = set(NH.exam_first_time(out["exam"])) | set(((exam_m.get("first_time_carry") or {}).get("tasks")) or {})
        try:
            out["report"]["never_held"] = NH.verdicts(tids, n, REPO)
        except (RuntimeError, OSError) as ex:   # a hard check fails closed
            out["report"]["never_held_error"] = str(ex)
    print(json.dumps(out["report"], indent=1) if a.json else text_report(out["report"]))
    if out["report"].get("never_held_error"):
        print(f"refused: never-held check could not read the exam history: {out['report']['never_held_error']}",
              file=sys.stderr)
        return 2
    held = [t for t, r in (out["report"].get("never_held") or {}).items() if r["held"]]
    if held:   # nothing is written
        print(f"refused: first-time task(s) held by an earlier lineage: {', '.join(held)}", file=sys.stderr)
        return 2
    if out["report"].get("asserted_refused"):   # --first-time: nothing is written
        for t, why in out["report"]["asserted_refused"].items():
            print(f"refused: --first-time {t}: {why}", file=sys.stderr)
        return 2
    if a.write:
        if not out["report"].get("ready", True) and not a.allow_short:
            print("refused: the step exam is not ready (D99 note 5 ruling 3); nothing written (D107: --allow-short --why)",
                  file=sys.stderr)
            return 3
        if out["report"].get("lighting_refused"):
            print("refused: the lighting gate's rule A (D99 note 9) is not overridden by --allow-short", file=sys.stderr)
            return 3
        dst = exams / f"lineage-{n}.json"
        if dst.exists():
            print(f"refused: {dst} exists (a hand-written exam is never overwritten)", file=sys.stderr)
            return 2
        dst.write_text(json.dumps(out["exam"], indent=1) + "\n")
        print(f"wrote {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
