"""The whole-generation rehearsal's shrink knobs (D106 boundary rule; scripts/rehearse.py). Orchestration only: never
an exam key, never in the exam digest, OFF unless the rehearsal sets them, and refused anywhere near a live lineage.

    JH_REHEARSE_OUT=DIR          the rehearsal's --out dir; it must hold REHEARSAL.json (the marker rehearse.py writes)
    JH_REHEARSE_CAP=N            every lane arm (day, night rehearsals, dev L2 off/on, guard, F_ref) runs a coverage
                                 subset of its cells: one per task, per profile (reg/hard: touch faults ride on hard
                                 cells), per condition family and per part (known / graduated / first-time) always, then
                                 more distinct (task, condition, profile) groups up to N cells
    JH_REHEARSE_LAB_COMMIT=SHA   the lanes' job runs this lab tree instead of the exam's (Hegemon, Nov 24: only when no
                                 spare box holds the exam's lab; printed as a substitution on the first line of the table)
    JH_REHEARSE_NIGHT_MIN=M      the night's wall cap (night/run.py cap_min) at most M minutes
    JH_REHEARSE_NIGHTS=K         the round's nights (stage/round.py n_nights) at most K (D106: one whole night)
    JH_REHEARSE_BOXES=@FILE      stage.lanes uses only the booked boxes and counts only the rehearsal's own lanes
    JH_REHEARSE_COVER=condition  the scored dev arms (dev-off, dev-on: the D111 rule-4 'recorded win' arms) also keep one
                                 cell per (task, condition) of the arm, before the cap (overseer 11:58Z Nov 29, lineage 12:
                                 every exam condition gets a cell on the exam's lab); unset: the coverage subset as before
    JH_REHEARSE_KIND_SUB=K:S     stage.lanes routes cells of gpu kind K to boxes of kind S (no box of K could be started;
                                 the table says 'kind routing NOT exercised for kind K'); unset: every kind as the exam says
    JH_REHEARSE_STOP_AFTER_NIGHTS=1  (R2-FA4-A2, Gate 5) the round runs its day shift and its nights (with the nights'
                                 own rehearsals), writes rounds/<cand>/stopped-after-nights.json and exits with
                                 STOP_AFTER_NIGHTS_RC before any dev / guard arm starts (stage/round.py
                                 do_round), so the core never records gen 0 and never drafts gen 1; unset: as before

Each knob raises (plain message) when the run dir is under /data/jane-hegemon/runs or the marker is missing, so a live
lineage can never run shrunk or on a substituted lab. `python3 -m stage.rehearsecap expected` prints the counts the
core must expect of gen 0's dev and guard arms under the cap (pack/pack.ts reads it when JH_REHEARSE_CAP is set).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RUNS = Path("/data/jane-hegemon/runs")
MARKER = "REHEARSAL.json"
KNOBS = ("JH_REHEARSE_CAP", "JH_REHEARSE_LAB_COMMIT", "JH_REHEARSE_NIGHT_MIN", "JH_REHEARSE_NIGHTS", "JH_REHEARSE_BOXES",
         "JH_REHEARSE_COVER", "JH_REHEARSE_KIND_SUB", "JH_REHEARSE_STOP_AFTER_NIGHTS")
COVER_PHASES = ("dev-off", "dev-on")   # JH_REHEARSE_COVER=condition: the arms whose rows are D111 rule 4's recorded wins


class RehearsalRefused(RuntimeError):
    pass


def _under(p: Path, root: Path) -> bool:
    try:
        Path(p).resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def guard(run: Path | None, knob: str) -> None:
    """Raise unless this process is a rehearsal: JH_REHEARSE_OUT names a dir with REHEARSAL.json, and `run` (when given)
    is not a live run dir under /data/jane-hegemon/runs."""
    out = os.environ.get("JH_REHEARSE_OUT")
    if run is not None and _under(Path(run), RUNS):
        raise RehearsalRefused(f"{knob} is set but the run dir {run} is under {RUNS}: a rehearsal knob never acts on a "
                               "lineage's run (unset it)")
    if not out or not (Path(out) / MARKER).is_file():
        raise RehearsalRefused(f"{knob} is set but JH_REHEARSE_OUT ({out or 'unset'}) holds no {MARKER}: only "
                               "scripts/rehearse.py sets the rehearsal knobs (unset it)")
    if _under(Path(out), RUNS):
        raise RehearsalRefused(f"{knob}: JH_REHEARSE_OUT {out} is under {RUNS}")


def cap(run: Path | None = None) -> int | None:
    v = os.environ.get("JH_REHEARSE_CAP", "").strip()
    if not v:
        return None
    guard(run, "JH_REHEARSE_CAP")
    return max(1, int(v))


def lab_commit(exam_commit: str, run: Path | None) -> str:
    v = os.environ.get("JH_REHEARSE_LAB_COMMIT", "").strip()
    if not v:
        return exam_commit
    guard(run, "JH_REHEARSE_LAB_COMMIT")
    return v


def night_min(cap_min: int, round_dir: Path | None = None) -> int:
    v = os.environ.get("JH_REHEARSE_NIGHT_MIN", "").strip()
    if not v:
        return cap_min
    guard(round_dir, "JH_REHEARSE_NIGHT_MIN")
    return max(5, min(int(cap_min), int(v)))


def cover(run: Path | None = None) -> str | None:
    """JH_REHEARSE_COVER: "condition" or None (unset). Any other value refuses."""
    v = os.environ.get("JH_REHEARSE_COVER", "").strip()
    if not v:
        return None
    guard(run, "JH_REHEARSE_COVER")
    if v != "condition":
        raise RehearsalRefused(f"JH_REHEARSE_COVER={v!r}: want 'condition' or unset")
    return v


def kind_sub(run: Path | None = None) -> dict[str, str]:
    """JH_REHEARSE_KIND_SUB="6000:4500[,K:S]": {K: S}, the gpu kinds a rehearsal routes onto another kind's boxes."""
    v = os.environ.get("JH_REHEARSE_KIND_SUB", "").strip()
    if not v:
        return {}
    guard(run, "JH_REHEARSE_KIND_SUB")
    out = {}
    for x in v.split(","):
        k, _, s = x.partition(":")
        if not k.strip() or not s.strip():
            raise RehearsalRefused(f"JH_REHEARSE_KIND_SUB={v!r}: want K:S[,K:S]")
        out[k.strip()] = s.strip()
    return out


STOP_AFTER_NIGHTS_RC = 86                    # stage.round's exit code for the planned stop (scripts/rehearse.py reads it)
STOP_MARKER = "stopped-after-nights.json"   # rounds/<cand>/ : written once the nights ended, before the exit


def stop_after_nights(run: Path | None = None) -> bool:
    """JH_REHEARSE_STOP_AFTER_NIGHTS: "1" -> True (stop the round after its nights), unset -> False. Any other value
    refuses (a typo must not read as off), and so does a live run dir or a missing rehearsal marker."""
    v = os.environ.get("JH_REHEARSE_STOP_AFTER_NIGHTS", "").strip()
    if not v:
        return False
    guard(run, "JH_REHEARSE_STOP_AFTER_NIGHTS")
    if v != "1":
        raise RehearsalRefused(f"JH_REHEARSE_STOP_AFTER_NIGHTS={v!r}: want '1' or unset")
    return True


def nights(n: int) -> int:
    """The round's nights under JH_REHEARSE_NIGHTS (at most the exam's own count)."""
    v = os.environ.get("JH_REHEARSE_NIGHTS", "").strip()
    if not v:
        return n
    guard(None, "JH_REHEARSE_NIGHTS")
    return max(1, min(int(n), int(v)))


# ------------------------------------------------------------------------------------------------ the coverage subset
def parts_of(c: dict) -> tuple[str, str, str, str]:
    """(task, condition, condition family, profile) of a cell's scenario ("P4a/v2:missing_object/hard" -> P4a,
    v2:missing_object, v2, hard; a first-time token keeps its id as the task)."""
    s = str(c.get("real_scenario") or c["scenario"])
    bits = s.split("/")
    task = bits[0]
    cond = bits[1] if len(bits) > 1 else "nominal"
    prof = bits[2] if len(bits) > 2 else "reg"
    return task, cond, cond.split(":")[0], prof


def _part(c: dict, exam: dict | None) -> str:
    try:
        from stage import firsttime as FT  # noqa: PLC0415
        task = parts_of(c)[0]
        if exam is not None and task in set(FT.graduated_tids(exam)):
            return "graduated"
        if exam is not None and task in ((exam.get("first_time") or {}).get("tasks") or {}):
            return "first_time"
    except Exception:  # noqa: BLE001 - a part is a coverage hint only
        pass
    return "known"


def trim(cells: list[dict], n: int, exam: dict | None = None, conditions: bool = False) -> list[dict]:
    """A deterministic coverage subset of `cells` (order kept). Always: one cell per task (its profiles alternate so
    reg and hard both appear), and one per (part), profile and condition family across the arm; with `conditions`, one
    per (task, condition) too. Then distinct (task, condition family), (task, profile), (task, condition, profile)
    groups until `n` cells. Within a group the lowest (rep, seed) cell, so a dev L2-off and L2-on arm pick the same
    cells where both have them."""
    if len(cells) <= n:
        return list(cells)
    order = sorted(range(len(cells)), key=lambda i: (int(cells[i].get("rep") or 0), int(cells[i].get("seed") or 0),
                                                       str(cells[i]["scenario"])))
    keep: list[int] = []
    have: set = set()

    def take(i: int) -> None:
        if i in keep:
            return
        keep.append(i)
        t, cond, fam, prof = parts_of(cells[i])
        have.update({("task", t), ("tp", t, prof), ("tf", t, fam), ("tcp", t, cond, prof), ("prof", prof),
                     ("fam", fam), ("part", _part(cells[i], exam))})

    # 1. one per task, alternating the profile across tasks (reg, hard, reg, ...)
    tasks = sorted({parts_of(c)[0] for c in cells})
    for k, t in enumerate(tasks):
        mine = [i for i in order if parts_of(cells[i])[0] == t]
        want = ("reg", "hard")[k % 2]
        take(next((i for i in mine if parts_of(cells[i])[3] == want), mine[0]))
    # 2. every profile, condition family and part across the arm
    for key_of in (lambda c: ("prof", parts_of(c)[3]), lambda c: ("fam", parts_of(c)[2]),
                   lambda c: ("part", _part(c, exam))):
        for i in order:
            if key_of(cells[i]) not in have:
                take(i)
    # 2b. JH_REHEARSE_COVER=condition (D111 rule 4 arms): every (task, condition) of the arm, at any profile
    if conditions:
        seen_tc = {(parts_of(cells[i])[0], parts_of(cells[i])[1]) for i in keep}
        for i in order:
            tc = (parts_of(cells[i])[0], parts_of(cells[i])[1])
            if tc not in seen_tc:
                seen_tc.add(tc)
                take(i)
    # 3. more groups, up to n
    for key_of in (lambda c: ("tf", parts_of(c)[0], parts_of(c)[2]), lambda c: ("tp", parts_of(c)[0], parts_of(c)[3]),
                   lambda c: ("tcp", parts_of(c)[0], parts_of(c)[1], parts_of(c)[3])):
        for i in order:
            if len(keep) >= n:
                break
            if key_of(cells[i]) not in have:
                take(i)
    return [cells[i] for i in sorted(keep)]


def maybe_trim(cells: list[dict], run: Path | None, exam: dict | None = None, phase: str | None = None) -> list[dict]:
    """The arm's cells under JH_REHEARSE_CAP (unchanged when it is unset); `phase` in COVER_PHASES under
    JH_REHEARSE_COVER=condition also keeps one cell per (task, condition)."""
    n = cap(run)
    return cells if n is None else trim(cells, n, exam, conditions=phase in COVER_PHASES and cover(run) == "condition")


def expected(exam: dict, n: int) -> dict:
    """The core's complete-arm counts of gen 0 under the cap: the dev L2-off arm (known + graduated + first-time dev)
    and the guard arm, each trimmed as stage/round.py trims them."""
    from stage import firsttime as FT  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    dev = R.dev_off_cells(R.known_scenarios("dev", exam), exam["reps"], exam) + (FT.dev_off_cells(exam) if FT.frozen(exam) else [])
    guard_s = R.known_scenarios("guard", exam)
    guard = R.guard_cells(guard_s, exam["reps"])
    cond = cover(None) == "condition"
    return {"dev": len(trim(dev, n, exam, conditions=cond)), "guard": len(trim(guard, n, exam)), "dev_full": len(dev),
            "guard_full": len(guard)}


def coverage(run: Path, exam: dict) -> dict:
    """Parent condition 1 (jh-l12-rehearse, Nov 29): every arm of a rehearsal keeps the coverage minimum, i.e. every task,
    profile, condition family and part of the arm's FULL cell list at least once (+ every task x condition for the D111
    rule-4 dev arms). Per round dir (rounds/<candidate>) and arm: the arm's rows (arms/<arm>.json) or, before they land,
    the last arm-started event's cells. -> {"<candidate> <arm>": {full_cells, capped_cells, source, covered, missing}}"""
    from stage import firsttime as FT  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    ft = FT.frozen(exam)
    full = {"day": R.train_cells(),
            "dev-off": R.dev_off_cells(R.known_scenarios("dev", exam), exam["reps"], exam) + (FT.dev_off_cells(exam) if ft else []),
            "dev-on": R.cells_for("dev", R.known_scenarios("dev", exam), exam.get("dev_on_reps", [0]))
            + (FT.dev_on_cells(exam) if ft else []),
            "guard": R.guard_cells(R.known_scenarios("guard", exam), exam["reps"])}

    def groups(cells, conds):
        g = {"task": set(), "profile": set(), "family": set(), "part": set(), **({"task x condition": set()} if conds else {})}
        for c in cells:
            t, cond, fam, prof = parts_of(c)
            g["task"].add(t)
            g["profile"].add(prof)
            g["family"].add(fam)
            g["part"].add(_part(c, exam))
            if conds:
                g["task x condition"].add((t, cond))
        return g

    last: dict[tuple, list] = {}
    evp = run / "events.jsonl"
    for line in (evp.read_text(errors="replace").splitlines() if evp.exists() else []):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") == "arm-started" and isinstance(e.get("cells"), list):
            last[(str(e.get("candidate")), str(e.get("arm") or e.get("phase")))] = e["cells"]
    out = {}
    for rd in sorted((run / "rounds").glob("g*")):
        cand = rd.name
        for arm_name, cells in full.items():
            names = [n for (c, n) in last if c == cand and (n == arm_name or (arm_name == "guard" and n.endswith("guard")))]
            files = [rd / "arms" / f"{n}.json" for n in names] or [rd / "arms" / f"{arm_name}.json"]
            fp = next((f for f in files if f.exists()), None)
            if fp is not None:
                got, src = [{"scenario": r["scenario"]} for r in json.loads(fp.read_text())], "arm rows"
            elif names:
                got, src = [{"scenario": str(c).split("#")[0]} for c in last[(cand, names[-1])]], "arm-started cells"
            else:
                continue
            conds = arm_name in ("dev-off", "dev-on") and cover(None) == "condition"
            gf, gg = groups(cells, conds), groups(got, conds)
            out[f"{cand} {arm_name}"] = {"full_cells": len(cells), "capped_cells": len(got), "source": src,
                                         "covered": {k: f"{len(gg[k] & gf[k])}/{len(gf[k])}" for k in gf},
                                         "missing": {k: sorted(map(str, gf[k] - gg[k])) for k in gf if gf[k] - gg[k]}}
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["coverage"] and len(argv) == 2:   # python3 -m stage.rehearsecap coverage RUN_DIR (JH_EXAM: the exam)
        print(json.dumps(coverage(Path(argv[1]), json.loads(Path(os.environ["JH_EXAM"]).read_text())), default=str))
        return 0
    if argv[:1] != ["expected"]:
        print(__doc__)
        return 2
    n = cap(None)
    if n is None:
        print(json.dumps({}))
        return 0
    exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())
    print(json.dumps(expected(exam, n)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
