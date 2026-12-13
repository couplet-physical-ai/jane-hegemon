"""D83 admission check: the frozen reference library on a first-time task's validation cells.

    python3 -m tasks.reference check <TID> --box i-... [--lanes 4] [--port0 8860] [--run DIR] [--fake]
    python3 -m tasks.reference verify           the reference dir against its manifest (sha256 of every file)
    python3 -m tasks.reference show <TID>       the task's validation.reference record and whether it admits the task
    python3 -m tasks.reference rejudge <TID>    re-judge a real record at the task's bar (no box; see "The bar")

(cwd: a jane-hegemon checkout or worktree with the package under tasks/, like `python3 -m tasks.validate`.)

**The reference** (D83, frozen forever): `/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5/` = `library/` (the r1-rs seed
jl-seed-5079e1d8-r1-rs, library_sha 2c7c6cb521d2bab9) + `harness/` (lineage 4's seed harness, 1d0d6f6dfab480eb) +
`manifest.json` (sha256 of every file), read-only. Every check first verifies the dir against its manifest and the two
pinned shas; a mismatch refuses the check (an apparatus defect, never a reason to use another library).

**The check** runs exactly the way tasks.validate's check 2 (the champion check) runs, with the library and harness
swapped for the reference: the task's validation cells (the D41 offsets +16..+19 of each condition x profile block,
>= 16 cells), compiled by stage/ftexam.py (validation=True, L2 off) with the same hooks, the D58 restore key for T4xx+
and the task's own kit dressing (tasks.validate.champion_specs), our bundle with only this task, the reference's
library and harness installed on the box, one `tasks.kit.batch --lanes N` on ONE of our fleet boxes (Isaac). L2 off: no
Jane realtime, no LLM, no dream: the reference never learns.

**The record** (task.json `validation.reference`): {library_sha, harness_sha, reference, manifest_sha256, cells (valid
cells), n (episodes), success (successful valid cells), mean (success / cells), per_scenario, bar 0.60, min_cells 16,
pass (cells >= 16 and mean <= 0.60), sealed_run, box, lanes, at}. Run dirs: sealed/ft-validate/<TID>/reference/<stamp>/
(0700, exposure data like every validation run). For a task authored for lineage >= 6 (task.json `authored_for`, else
the diversity ledger's `lineage`, else the id's hundreds digit) the reference record replaces check 2 in
tasks.validate's `passed` (and so in the ready pool), and the boundary's ready-pool join (scripts/lineages.py
`ready_pool`) refuses such a task without a passing record (`admits`).

**The bar** (D99 note 5 ruling 1, `bar_for`): D83's 0.60 for every task, except a direct-known Era-2 task (task.json
`"origin": "era2-direct"`, authored for lineage >= 9), admitted at mean <= 0.90 (DIRECT_BAR, the one constant: the driver's
`d83_admits` and tasks.validate read it from here). The record says which bar applied (`bar`, `bar_rule`). A task
re-marked direct-known after its check is re-judged without a box (`rejudge`: same cells, same mean, its new bar).

`--fake` (tests and offline smokes only): no box; every cell's outcome is a deterministic stand-in
(JH_REFERENCE_FAKE_RATE, default 0.5). A fake record carries `fake: true` and never admits a task.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from tasks import tid as TIDS

REPO = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
REF_ID = "ref-r1rs-2c7c6cb5"
LIBRARY_SHA = "2c7c6cb521d2bab9"     # scripts/lineages.py files_sha_full(library/)[:16]
HARNESS_SHA = "1d0d6f6dfab480eb"     # the same over harness/
BAR = 0.60                           # D83: every task (first-time tasks of Era 2 included)
DIRECT_BAR = 0.90                    # D99 note 5 ruling 1: direct-known Era-2 tasks (task.json origin "era2-direct")
DIRECT_ORIGIN = "era2-direct"        # stage/families.py ORIGIN_DIRECT
DIRECT_FROM_LINEAGE = 9              # Era 2: lineages <= 8 keep D83's bar whatever the task.json says
MIN_CELLS = 16
FROM_LINEAGE = 6                     # tasks authored for lineage >= 6 (batch 6 on) need a passing record
PORT0 = 8860                         # off tasks.validate's default 8810, so both can share a box


def reference_dir() -> Path:
    return Path(os.environ.get("JH_REFERENCE", str(ROOT / "reference" / REF_ID)))


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


# ------------------------------------------------------------------------------------------------ the reference
def files_sha_full(d: Path) -> str:
    """scripts/lineages.py files_sha_full (stage/round.py files_sha's whole sha256)."""
    h = hashlib.sha256()
    for p in sorted(x for x in Path(d).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def verify(ref: Path | None = None, pinned: bool = True) -> dict:
    """The reference dir against its manifest: every file's sha256, no file missing or extra, and the library / harness
    shas (pinned: equal to LIBRARY_SHA / HARNESS_SHA). Raises RuntimeError on any mismatch."""
    ref = Path(ref or reference_dir())
    mp = ref / "manifest.json"
    if not mp.is_file():
        raise RuntimeError(f"{ref}: no manifest.json (D83: the frozen reference is missing)")
    m = json.loads(mp.read_text())
    want = m.get("files") or {}
    have = {p.relative_to(ref).as_posix() for p in ref.rglob("*")
            if p.is_file() and p.name != "manifest.json" and "__pycache__" not in p.parts}
    bad = sorted(set(want) ^ have) + sorted(f for f in set(want) & have if _sha256(ref / f) != want[f]["sha256"])
    if bad:
        raise RuntimeError(f"{ref}: files differ from the manifest: {bad[:8]}")
    lsha, hsha = files_sha_full(ref / "library")[:16], files_sha_full(ref / "harness")[:16]
    if (lsha, hsha) != (m.get("library_sha"), m.get("harness_sha")):
        raise RuntimeError(f"{ref}: library/harness sha {lsha}/{hsha} != manifest {m.get('library_sha')}/{m.get('harness_sha')}")
    if pinned and (lsha, hsha) != (LIBRARY_SHA, HARNESS_SHA):
        raise RuntimeError(f"{ref}: library/harness sha {lsha}/{hsha} != the pinned D83 reference {LIBRARY_SHA}/{HARNESS_SHA}")
    return {"ref": str(ref), "id": m.get("id"), "library_sha": lsha, "harness_sha": hsha, "files": len(want),
            "manifest_sha256": _sha256(mp)}


def staged(ref: Path | None = None, stage_root: Path | None = None) -> tuple[Path, Path]:
    """A writable working copy of the (read-only) reference's library/ and harness/ (byte-identical, checked by
    files_sha_full): stage.box's installs rsync -a a library dir and would carry its read-only modes to the box.
    -> (library dir, harness dir)."""
    ref = Path(ref or reference_dir())
    base = Path(stage_root or ROOT / "stage" / "reference") / ref.name
    out = []
    for part in ("library", "harness"):
        src, dst = ref / part, base / part
        want = files_sha_full(src)
        if not (dst.is_dir() and files_sha_full(dst) == want):
            tmp = base / f".{part}.tmp-{os.getpid()}"
            shutil.rmtree(tmp, ignore_errors=True)
            for p in sorted(src.rglob("*")):
                if "__pycache__" in p.parts or not p.is_file():
                    continue
                q = tmp / p.relative_to(src)
                q.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, q)
            tmp.mkdir(parents=True, exist_ok=True)
            if files_sha_full(tmp) != want:
                raise RuntimeError(f"staged copy of {src} differs from it")
            shutil.rmtree(dst, ignore_errors=True)
            tmp.rename(dst)
        out.append(dst)
    return out[0], out[1]


# ------------------------------------------------------------------------------------------------ who needs it
def ledger_lineage(tid: str, ledger: dict | None) -> int | None:
    for e in (ledger or {}).get("tasks") or []:
        if isinstance(e, dict) and e.get("task") == tid:
            try:
                return int(e.get("lineage"))
            except (TypeError, ValueError):
                return None
    return None


def authored_for(t: dict, ledger: dict | None = None) -> int | None:
    """The lineage a task was authored for: task.json `authored_for` (int), else its diversity-ledger entry's
    `lineage`, else the id's hundreds digit (T6xx -> 6). None when none is readable."""
    v = t.get("authored_for")
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    lin = ledger_lineage(str(t.get("id") or ""), ledger)
    if lin is not None:
        return lin
    tid = str(t.get("id") or "")
    return TIDS.lineage_of(tid)   # T6xx -> 6, T13xx -> 13


def needs_reference(t: dict, ledger: dict | None = None) -> bool:
    n = authored_for(t, ledger)
    return n is not None and n >= FROM_LINEAGE


def load_ledger(repo: Path = REPO) -> dict:
    try:
        return json.loads((Path(repo) / "tasks" / "diversity-ledger.json").read_text())
    except (OSError, ValueError):
        return {}


def bar_for(t: dict, ledger: dict | None = None) -> float:
    """The reference bar a task is admitted at (D99 note 5 ruling 1): DIRECT_BAR (0.90) for a direct-known Era-2 task
    (task.json `origin` "era2-direct", authored for lineage >= 9), else D83's BAR (0.60)."""
    if t.get("origin") == DIRECT_ORIGIN:
        n = authored_for(t, ledger)
        if n is not None and n >= DIRECT_FROM_LINEAGE:
            return DIRECT_BAR
    return BAR


def bar_rule(bar: float) -> str:
    return "D99 note 5 ruling 1 (direct-known, <= 0.90)" if bar == DIRECT_BAR else "D83 (<= 0.60)"


def record_ok(rec, bar: float = BAR) -> tuple[bool, str]:
    """Does a validation.reference record admit its task (D83; `bar`: bar_for(task))? -> (ok, why not)."""
    if not isinstance(rec, dict):
        return False, "no validation.reference record (python3 -m tasks.reference check <TID>)"
    if rec.get("fake"):
        return False, "the record is a --fake stand-in"
    if rec.get("library_sha") != LIBRARY_SHA or rec.get("harness_sha") != HARNESS_SHA:
        return False, f"the record is not the D83 reference's ({rec.get('library_sha')}/{rec.get('harness_sha')})"
    try:
        cells, mean, rbar = int(rec.get("cells")), float(rec.get("mean")), float(rec.get("bar"))
    except (TypeError, ValueError):
        return False, "the record has no cells/mean/bar"
    want, bar = bar, rbar
    if bar != want:
        return False, f"bar {bar} != {want}" + (" (a direct-known task: python3 -m tasks.reference rejudge <TID>)"
                                                if want == DIRECT_BAR and bar == BAR else "")
    if cells < MIN_CELLS:
        return False, f"{cells} valid cells < {MIN_CELLS}"
    if mean > want:
        return False, f"reference mean {mean:.3f} > {want} (too easy for the frozen reference)"
    if rec.get("pass") is not True:
        return False, "the record says pass false"
    return True, ""


def admits(t: dict, ledger: dict | None = None) -> tuple[bool, str]:
    """The ready pool's D83 rule: a task authored for lineage >= 6 enters only with a passing reference record."""
    if not needs_reference(t, ledger):
        return True, ""
    return record_ok((t.get("validation") or {}).get("reference"), bar_for(t, ledger))


# ------------------------------------------------------------------------------------------------ the check
def score(t: dict, rows: list[dict], ledger: dict | None = None) -> dict:
    """tasks.validate check_champion's numbers (cell mean over valid validation cells) and the verdict at the task's
    bar (bar_for: D83's 0.60, a direct-known Era-2 task's 0.90)."""
    from tasks import validate as V   # noqa: PLC0415
    sc = V.by_scenario(t, rows)
    allv = [x for v in sc.values() for x in v]
    n_ok = sum(1 for x in allv if x)
    mean = round(n_ok / len(allv), 4) if allv else None
    bar = bar_for(t, load_ledger(REPO) if ledger is None else ledger)
    return {"cells": len(allv), "n": len(rows), "success": n_ok, "mean": mean, "bar": bar, "bar_rule": bar_rule(bar),
            "min_cells": MIN_CELLS, "pass": bool(mean is not None and len(allv) >= MIN_CELLS and mean <= bar),
            "per_scenario": {s: round(sum(v) / len(v), 3) for s, v in sc.items() if v}}


def specs_for(td: Path, t: dict, lib: Path, harness: Path) -> list[dict]:
    """tasks.validate.champion_specs with the reference's library and harness (L2 off, validation cells)."""
    from tasks import validate as V   # noqa: PLC0415
    return V.champion_specs(td, t, lib=lib, harness=harness, candidate="reference")


def fake_rows(specs: list[dict], out: Path) -> Path:
    """--fake: a deterministic outcome per cell (sha256 of its key vs JH_REFERENCE_FAKE_RATE), written as the kit
    batch's result.json files under OUT/<TID>/<condition>/<profile>/s<seed>/."""
    rate = float(os.environ.get("JH_REFERENCE_FAKE_RATE", "0.5"))
    for s in specs:
        h = int(hashlib.sha256(s["cell_key"].encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        tid, cond, prof = s["jh"]["scenario"].split("/")
        d = out / "out" / tid / cond.replace(":", "-") / prof / f"s{s['seed']}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps({"seed": s["seed"], "success": h < rate, "valid": True,
                                                   "failure_mode": None if h < rate else "fake"}))
    (out / "plan.json").write_text(json.dumps({"episodes": specs}, indent=1))
    return out


def sealed_run(tid: str, run: str | None = None) -> Path:
    from tasks import validate as V   # noqa: PLC0415
    for d in (V.SEALED, V.SEALED / tid, V.SEALED / tid / "reference"):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
    r = Path(run) if run else V.SEALED / tid / "reference" / time.strftime("%Y%m%dT%H%MZ", time.gmtime())
    r.mkdir(parents=True, exist_ok=True)
    os.chmod(r, 0o700)
    return r


def check(tid: str, box: str | None = None, lanes: int = 4, port0: int = PORT0, run: str | None = None,
          fake: bool = False, runner=None) -> dict:
    """Run the reference on TID's validation cells; write task.json validation.reference; -> the record.
    runner(specs, run_dir, lib, harness) -> the dir holding the batch's result.json files (tests); default: --fake's
    stand-in, else tasks.validate.Boxed on BOX."""
    from tasks import kit as K   # noqa: PLC0415
    from tasks import validate as V   # noqa: PLC0415
    if runner is None and not fake and not box:
        raise SystemExit("--box (one of our fleet boxes) is needed (or --fake)")
    td = REPO / "tasks" / tid
    t = K.load(td)
    ref = reference_dir()
    vr = verify(ref, pinned=not fake)
    lib, har = staged(ref)
    specs = specs_for(td, t, lib, har)
    if len(specs) < MIN_CELLS:
        raise SystemExit(f"{tid}: {len(specs)} validation cells < {MIN_CELLS}")
    rd = sealed_run(t["id"], run)
    V.event(rd, {"event": "reference-check-started", "task": t["id"], "reference": vr["id"], "cells": len(specs),
                 "lanes": lanes, "fake": fake})
    box_name = None
    if runner is not None:
        d = runner(specs, rd, lib, har)
    elif fake:
        d = fake_rows(specs, rd / "reference")
    else:
        bx = V.Boxed(box, rd, t, td)
        bx.bundle()
        bx.B.install_library(bx.box, lib)
        bx.B.install_harness(bx.box, har)
        box_name = bx.box.name
        d = bx.batch("reference", specs, int(lanes), int(port0))
    rows = V.results(Path(d))
    rec = {"reference": vr["id"], "library_sha": vr["library_sha"], "harness_sha": vr["harness_sha"],
           "manifest_sha256": vr["manifest_sha256"], **score(t, rows), "l2": "off", "backend": "isaac",
           "kit_restore_branch": V.restore_branch(t), "sealed_run": str(rd), "box": box_name, "lanes": int(lanes),
           "decision": "D83", "at": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())}
    if fake:
        rec["fake"] = True
    V.write_validation(td, {"reference": rec}, rd, sealed=False)
    V.event(rd, {"event": "reference-check-finished", "task": t["id"], "cells": rec["cells"], "mean": rec["mean"],
                 "pass": rec["pass"]})
    return rec


def rejudge(tid: str) -> dict:
    """A real record re-judged at the task's bar (bar_for) without a box: the same frozen reference on the same cells,
    only the bar differs (D99 note 5 ruling 1: a task re-marked `origin: era2-direct` after its check). Writes
    task.json validation.reference (bar, bar_rule, pass, rejudged {from_bar, at}) and re-decides `passed` / the pool.
    -> the record."""
    from tasks import validate as V   # noqa: PLC0415
    td = REPO / "tasks" / tid
    t = json.loads((td / "task.json").read_text())
    rec = dict((t.get("validation") or {}).get("reference") or {})
    if not rec or rec.get("fake"):
        raise SystemExit(f"{tid}: no real validation.reference record to re-judge (python3 -m tasks.reference check)")
    bar = bar_for(t, load_ledger(REPO))
    if rec.get("bar") == bar:
        return rec
    cells, mean = int(rec.get("cells") or 0), rec.get("mean")
    rec.update({"bar": bar, "bar_rule": bar_rule(bar),
                "pass": bool(mean is not None and cells >= MIN_CELLS and float(mean) <= bar),
                "rejudged": {"from_bar": rec.get("bar"), "at": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())}})
    V.write_validation(td, {"reference": rec}, Path(rec.get("sealed_run") or td), sealed=False)
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tasks.reference", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="run the reference on a task's validation cells")
    c.add_argument("tid")
    c.add_argument("--box", default=os.environ.get("BX_ID"))
    c.add_argument("--lanes", type=int, default=4)
    c.add_argument("--port0", type=int, default=PORT0)
    c.add_argument("--run", help="reuse a sealed run dir")
    c.add_argument("--fake", action="store_true", help="no box: deterministic stand-in outcomes (never admits)")
    sub.add_parser("verify", help="the reference dir against its manifest")
    s = sub.add_parser("show", help="a task's record and whether the ready pool would admit it")
    s.add_argument("tid")
    j = sub.add_parser("rejudge", help="re-judge a task's real record at its bar (origin era2-direct: 0.90), no box")
    j.add_argument("tid")
    a = ap.parse_args(argv)
    if a.cmd == "verify":
        print(json.dumps(verify(), indent=1))
        return 0
    if a.cmd == "show":
        t = json.loads((REPO / "tasks" / a.tid / "task.json").read_text())
        led = load_ledger()
        ok, why = admits(t, led)
        print(json.dumps({"task": a.tid, "authored_for": authored_for(t, led), "needs_reference": needs_reference(t, led),
                          "bar": bar_for(t, led), "bar_rule": bar_rule(bar_for(t, led)),
                          "record": (t.get("validation") or {}).get("reference"), "admits": ok, "why": why or None},
                         indent=1))
        return 0
    if a.cmd == "rejudge":
        rec = rejudge(a.tid)
        log(f"{a.tid}: reference {rec.get('success')}/{rec.get('cells')} = {rec.get('mean')} at bar {rec['bar']} "
            f"({rec.get('bar_rule')}) -> {'PASS' if rec['pass'] else 'FAIL'}")
        return 0
    if not 1 <= a.lanes <= 6:
        raise SystemExit("--lanes: 1..6 (at most 6 Isaac servers on a box)")
    rec = check(a.tid, box=a.box, lanes=a.lanes, port0=a.port0, run=a.run, fake=a.fake)
    log(f"{a.tid}: reference {rec['success']}/{rec['cells']} = {rec['mean']} (bar {rec['bar']}) -> "
        f"{'PASS' if rec['pass'] else 'FAIL'}; {rec['sealed_run']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
