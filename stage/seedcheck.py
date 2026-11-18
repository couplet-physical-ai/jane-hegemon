"""The pre-freeze seed-overlap check (D40): a new lineage's dev and guard layouts must be fresh.

    python3 -m stage.seedcheck --exam pack/exams/lineage-N.json --lineage N [--root /data/jane-hegemon]
        [--used-out ROOT/seeds/used.json] [--against-out FILE] [--new-out FILE]

scripts/freeze.sh runs it before the Vault draw and before the exam digest, only when the exam opts in
(`"seed_check": true`, lineage 3+); without the key it prints "skipped" and exits 0, so lineages 1-2 are unaffected.

New seeds (the layouts this lineage will score): its dev L2-off cells (exam `dev_reps`), dev-on cells (`dev_on_reps`:
the same layouts as dev-off rep 0, by design, so not an overlap) and guard cells, from stage/round.py's cell_seed for
THIS exam. Each must pass the frozen compiler's split range (stage/exam.py check_seed), and dev and guard must not
share a seed.

The "ever used" set, by source:
  - every earlier lineage's dev / dev-on / guard / train seeds, from its exam file (lineage 1: pack/exam.json and its
    shared scheme; lineage 2+: pack/exams/lineage-K.json, per-cell);
  - the train block 940100-940999 (day shifts and night rehearsals of every lineage) and the sealed robo-novel /
    bake-off block 900000-959999 (refused by the compiler anyway), as ranges;
  - every `"seed"` / `"cell_seed"` value and every `"seeds": [...]` list in *.json / *.jsonl under the run dirs of
    ROOT (runs/<each>, the probe / parity / smoke dirs: SCAN_ROOTS), except this lineage's own runs/lineage-N;
  - the repo's sim/parity results (D24 / the Jane-stack gate);
  - the Vault's held-out block 970000-979999 as a range: every sealed held-out seed lies in it (vault check_seeds).
    The Vault's own ledger is compared inside the Vault (`python -m vault check-overlap --scope ledger`, counts only).
Episode seeds are 6-digit; smaller numbers in those files are tool RNG seeds and are not collected.

First-time and graduated tasks (D44) are keyed by (task, seed): a seed sets a layout only within one task, so their
raw seeds are never compared with P4a's. Their new cells (first-time-dev off/on, graduated dev/guard/train) must be in
the frozen compiler's split ranges, off the validation offsets +16..+19, and fresh against: the task's validation runs
(ROOT/sealed/ft-validate/<TID>/, seeds only: nothing else is read there), every earlier exam's first-time / graduated
cells of the same task, and every run-dir row that names the task (scenario T<nnn>/... with a seed).

Writes ROOT/seeds/used.json (the non-Vault union with its sources, refreshed at every freeze), and optionally the
against-file (union + this lineage's new seeds: what its held-out draw must avoid and is checked against) and the
new-file (this lineage's dev/guard seeds: checked against the Vault ledger). Exit 0 = clean; 1 = an overlap (counts per
source printed); 2 = bad input; 3 = a scan error (an incomplete scan proves nothing).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
# run-like dirs under ROOT (runs/ is expanded per run); repo checkouts (wt, src, lab, ...) are not runs
SCAN_ROOTS = ("runs", "mjprobe", "janegate", "mj", "smoke", "mujoco", "stage", "stage-logs", "ingest", "libs", "fleet",
              "tmp", "tmp-snap", "findings", "analysis", "driver")
RANGES = (("sealed robo-novel / bake-off block (stage/exam.py)", 900000, 959999),
          ("train block (day shifts, rehearsals)", 940100, 940999),
          ("Vault held-out block (every sealed held-out seed; vault check_seeds)", 970000, 979999))
# Block offsets no lineage may own: +16..+19 of every cell's 20-seed block are the smoke / test offsets (D41). Smokes of
# a lineage's exam run there so they never burn a lineage's fresh layouts; scripts/lineages.py's offset allocator skips
# them (its RESERVED_OFFSETS must match: scripts/tests/test_lineages.py checks).
RESERVED_OFFSETS = {"smoke/test (D41)": (16, 19)}
MIN_SEED = 100000
SCALAR = r'"(seed|cell_seed)": *[0-9]+'
SCAN_TIMEOUT_S = int(os.environ.get("JH_SEEDCHECK_TIMEOUT_S", "900"))


class ScanError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------ exam seeds
def _round():
    from stage import round as R  # noqa: PLC0415 - reads the exam at import; cell math only here
    return R


def exam_seeds(e: dict) -> dict[str, set[int]]:
    """{dev-off, dev-on, guard, train} seeds of an exam (stage/round.py's cells for that exam)."""
    R = _round()
    scen = [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in e["profiles"]]
    gscen = [f"{e['task']}/{c}/{p}" for c in e["conditions"] for p in e.get("guard_profiles", e["profiles"])]
    seeds = e["seeds"]
    out = {
        "dev-off": {c["seed"] for c in R.dev_off_cells(scen, int(e["reps"]), e)},
        "dev-on": {c["seed"] for c in R.cells_for("dev", scen, list(e.get("dev_on_reps", [0])), e)},
        "guard": {c["seed"] for c in R.cells_for("guard", gscen, list(range(int(e["reps"]))), e)},
    }
    if (e.get("seed_scheme") or {}).get("kind") == "per-cell":
        out["train"] = {c["seed"] for c in R.cells_for("train", scen, list(range(int(seeds.get("train_reps") or 0))), e)}
    else:
        out["train"] = {int(s) for s in seeds.get("train") or []}
    return out


def earlier_exams(repo: Path, n: int) -> list[tuple[str, Path]]:
    out = []
    if (repo / "pack" / "exam.json").exists():
        out.append(("lineage-1 exam (pack/exam.json)", repo / "pack" / "exam.json"))
    for k in range(2, n):
        p = repo / "pack" / "exams" / f"lineage-{k}.json"
        if p.exists():
            out.append((f"lineage-{k} exam (pack/exams/lineage-{k}.json)", p))
    return out


# ------------------------------------------------------------------------------------------------ run-dir scan
def _walk_seeds(obj, out: set[int]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("seed", "cell_seed") and isinstance(v, int) and not isinstance(v, bool):
                out.add(v)
            elif k == "seeds" and isinstance(v, list):
                out.update(x for x in v if isinstance(x, int) and not isinstance(x, bool))
            else:
                _walk_seeds(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_seeds(v, out)


def json_seeds(path: Path) -> set[int]:
    """Seeds in one JSON or JSONL file (keys seed / cell_seed / seeds lists), parsed."""
    out: set[int] = set()
    text = path.read_text(errors="replace")
    try:
        _walk_seeds(json.loads(text), out)
    except ValueError:
        for line in text.splitlines():
            try:
                _walk_seeds(json.loads(line), out)
            except ValueError:
                continue
    return out


def _grep(args: list[str], where: Path) -> str:
    try:
        p = subprocess.run(["grep", "-rD", "skip", "--include=*.json", "--include=*.jsonl", *args, str(where)],
                           capture_output=True, text=True, timeout=SCAN_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise ScanError(f"grep timed out after {SCAN_TIMEOUT_S} s in {where}") from e
    if p.returncode not in (0, 1):
        raise ScanError(f"grep rc {p.returncode} in {where}: {(p.stderr or '')[-300:]}")
    return p.stdout


def scan_dir(d: Path) -> set[int]:
    """Every seed / cell_seed value (grep, fast) plus every `"seeds": [...]` list (files that have one, parsed)."""
    if not d.exists():
        return set()
    out = {int(m.group(1)) for line in _grep(["-hoE", SCALAR], d).splitlines() if (m := re.search(r"([0-9]+)$", line))}
    for f in _grep(["-lE", '"seeds"'], d).splitlines():
        try:
            out |= json_seeds(Path(f))
        except OSError as e:
            raise ScanError(f"{f}: {e}") from e
    return {s for s in out if s >= MIN_SEED}


def run_sources(root: Path, n: int) -> dict[str, set[int]]:
    """source name -> seeds, for every run-like dir under root (runs/<each> separately; runs/lineage-N excluded)."""
    out: dict[str, set[int]] = {}
    for name in SCAN_ROOTS:
        d = root / name
        if not d.is_dir():
            continue
        if name == "runs":
            for r in sorted(x for x in d.iterdir() if x.is_dir()):
                if r.name == f"lineage-{n}":
                    continue                    # this lineage's own run dir (a re-run of the freeze after its start)
                out[f"runs/{r.name}"] = scan_dir(r)
        else:
            out[name] = scan_dir(d)
    return out


def repo_parity_seeds(repo: Path) -> set[int]:
    out: set[int] = set()
    for p in sorted((repo / "sim" / "parity").rglob("*.json")):
        out |= json_seeds(p)
    return {s for s in out if s >= MIN_SEED}


# ------------------------------------------------------------------------------------------------ the check
# ------------------------------------------------------------------------------------------------ first-time: (task, seed)
FT_SCEN = re.compile(r'"T[0-9]{3}/')


def ft_new(e: dict) -> dict[str, set[tuple[str, int]]]:
    """This exam's first-time / graduated cells as (task, seed), by kind; {} without either key."""
    from stage import firsttime as FT  # noqa: PLC0415
    out: dict[str, set[tuple[str, int]]] = {}
    if FT.frozen(e):
        out["first-time dev-off"] = FT.keyed_seeds(FT.dev_off_cells(e))
        out["first-time dev-on"] = FT.keyed_seeds(FT.dev_on_cells(e))
    if FT.graduated_tids(e):
        dr = e.get("dev_reps") or {}
        reps = int(dr.get("default") or e["reps"])
        out["graduated dev"] = FT.keyed_seeds(FT.graduated_cells(e, "dev", FT.graduated_scenarios(e), lambda _s: reps))
        out["graduated guard"] = FT.keyed_seeds(FT.graduated_cells(e, "guard", FT.graduated_scenarios(e, "guard"),
                                                                   lambda _s: int(e["reps"])))
        tr = int((e.get("seeds") or {}).get("train_reps") or 0)
        if tr:
            out["graduated train"] = FT.keyed_seeds(FT.graduated_cells(e, "train", FT.graduated_scenarios(e), lambda _s: tr))
    return out


def _walk_task_seeds(obj, out: set[tuple[str, int]], tids: set[str]) -> None:
    if isinstance(obj, dict):
        scen = next((obj[k] for k in ("scenario", "scenarioId", "real_scenario") if isinstance(obj.get(k), str)), None)
        tid = scen.split("/", 1)[0] if scen and "/" in scen else None
        if tid in tids:
            for k in ("seed", "cell_seed"):
                v = obj.get(k)
                if isinstance(v, int) and not isinstance(v, bool) and v >= MIN_SEED:
                    out.add((tid, v))
        for v in obj.values():
            _walk_task_seeds(v, out, tids)
    elif isinstance(obj, list):
        for v in obj:
            _walk_task_seeds(v, out, tids)


def task_seeds_in(d: Path, tids: set[str]) -> set[tuple[str, int]]:
    """(task, seed) of every row under d that names one of `tids` (files grep-selected, then parsed)."""
    out: set[tuple[str, int]] = set()
    if not d.exists() or not tids:
        return out
    for f in _grep(["-lE", FT_SCEN.pattern], d).splitlines():
        text = Path(f).read_text(errors="replace")
        try:
            _walk_task_seeds(json.loads(text), out, tids)
        except ValueError:
            for line in text.splitlines():
                try:
                    _walk_task_seeds(json.loads(line), out, tids)
                except ValueError:
                    continue
    return out


def validation_seeds(root: Path, tids: set[str]) -> dict[str, set[tuple[str, int]]]:
    """Seeds only, from the sealed validation runs (ROOT/sealed/ft-validate/<TID>/; Addendum, Nov 18): keyed by the
    task dir. Nothing else under sealed/ is read or copied."""
    base = root / "sealed" / "ft-validate"
    out: dict[str, set[tuple[str, int]]] = {}
    for t in sorted(tids):
        if (base / t).is_dir():
            out[f"sealed/ft-validate/{t}"] = {(t, s) for s in scan_dir(base / t)}
    return out


def ft_check(e: dict, n: int, root: Path, repo: Path) -> dict:
    """The (task, seed) freshness of this exam's first-time / graduated cells. {} when it has none."""
    from stage import exam as X  # noqa: PLC0415
    from stage import firsttime as FT  # noqa: PLC0415
    new = ft_new(e)
    if not new:
        return {}
    allnew = set().union(*new.values())
    tids = {t for t, _ in allnew}
    problems = []
    split_of = {"first-time dev-off": "dev", "first-time dev-on": "dev", "graduated dev": "dev",
                "graduated guard": "guard", "graduated train": "train"}
    for kind, keys in new.items():
        bad = []
        for _t, s in sorted(keys):
            try:
                X.check_seed(s, split_of[kind])
            except X.Refused as err:
                bad.append(str(err))
        if bad:
            problems.append(f"{len(bad)} {kind} seed(s) refused by the frozen compiler's ranges, e.g. {bad[0]}")
        val = sorted(k for k in keys if FT.is_validation_offset(k[1]))
        if val:
            problems.append(f"{len(val)} {kind} cell(s) at the validation offsets +16..+19 (D41)")
    sources: dict[str, set[tuple[str, int]]] = dict(validation_seeds(root, tids))
    for label, p in earlier_exams(repo, n):
        for k, v in ft_new(json.loads(p.read_text())).items():
            sources[f"{label} {k}"] = {x for x in v if x[0] in tids}
    for name in SCAN_ROOTS:
        d = root / name
        if not d.is_dir():
            continue
        if name == "runs":
            for r in sorted(x for x in d.iterdir() if x.is_dir() and x.name != f"lineage-{n}"):
                sources[f"runs/{r.name}"] = task_seeds_in(r, tids)
        else:
            sources[name] = task_seeds_in(d, tids)
    overlaps = {k: len(allnew & v) for k, v in sources.items()}
    return {"new": new, "sources": sources, "overlaps": overlaps, "problems": problems, "n": len(allnew)}


def fresh_all(new: dict[str, set[int]]) -> set[int]:
    return new["dev-off"] | new["dev-on"] | new["guard"]


def check(exam_path: Path, n: int, root: Path, repo: Path = REPO) -> dict:
    e = json.loads(Path(exam_path).read_text())
    new_by = exam_seeds(e)
    new = {k: v for k, v in new_by.items() if k != "train"}
    problems: list[str] = []
    from stage import exam as X  # noqa: PLC0415
    for split, key in (("dev", "dev-off"), ("dev", "dev-on"), ("guard", "guard")):
        bad = []
        for s in sorted(new[key]):
            try:
                X.check_seed(s, split)
            except X.Refused as err:
                bad.append(str(err))
        if bad:
            problems.append(f"{len(bad)} {key} seed(s) refused by the frozen compiler (stage/exam.py), e.g. {bad[0]}")
    sch = e.get("seed_scheme") or {}
    if sch.get("kind") == "per-cell":
        stride = int(sch.get("stride", 20))
        for label, (lo, hi) in RESERVED_OFFSETS.items():
            for split, (olo, ohi) in sorted((sch.get("owned") or {}).items()):
                if int(olo) <= hi and lo <= int(ohi):
                    problems.append(f"{split} owned offsets +{olo}..+{ohi} intersect the reserved {label} offsets "
                                    f"+{lo}..+{hi}")
            hits = sorted(s for s in fresh_all(new) if lo <= s % stride <= hi)
            if hits:
                problems.append(f"{len(hits)} seed(s) at the reserved {label} block offsets +{lo}..+{hi}")
    if new["dev-off"] & new["guard"]:
        problems.append(f"dev and guard share {len(new['dev-off'] & new['guard'])} seed(s)")
    if not new["dev-on"] <= new["dev-off"]:
        problems.append(f"{len(new['dev-on'] - new['dev-off'])} dev-on seed(s) are not dev-off layouts (pairing)")
    sources: dict[str, set[int]] = {}
    for label, p in earlier_exams(repo, n):
        for k, v in exam_seeds(json.loads(p.read_text())).items():
            sources[f"{label} {k}"] = v
    sources["repo sim/parity results"] = repo_parity_seeds(repo)
    sources.update(run_sources(root, n))
    fresh = new["dev-off"] | new["dev-on"] | new["guard"]
    overlaps = {name: len(fresh & s) for name, s in sources.items()}
    for label, lo, hi in RANGES:
        overlaps[f"range {lo}-{hi}: {label}"] = sum(1 for s in fresh if lo <= s <= hi)
    union = set().union(*sources.values()) if sources else set()
    ft = ft_check(e, n, root, repo)
    if ft:
        problems += [f"first-time: {p}" for p in ft["problems"]]
    return {"exam": str(exam_path), "lineage": n, "new": new, "new_all": fresh, "sources": sources,
            "overlaps": overlaps, "problems": problems, "union": union, "ft": ft}


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    tmp.replace(p)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--lineage", type=int, required=True)
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--used-out", default=None, help="default ROOT/seeds/used.json")
    ap.add_argument("--against-out", default=None, help="JSON list: used union + this lineage's dev/guard seeds")
    ap.add_argument("--new-out", default=None, help="JSON list: this lineage's dev/guard seeds")
    a = ap.parse_args(argv)
    try:
        e = json.loads(Path(a.exam).read_text())
    except (OSError, ValueError) as err:
        print(f"seed check: cannot read the exam {a.exam}: {err}", file=sys.stderr)
        return 2
    if not e.get("seed_check"):
        print(f"seed check: skipped ({a.exam} has no seed_check; lineages 1-2)")
        return 0
    root = Path(a.root)
    try:
        r = check(Path(a.exam), a.lineage, root)
    except ScanError as err:
        print(f"seed check: FAIL (scan error; an incomplete scan proves nothing): {err}", file=sys.stderr)
        return 3
    new = r["new"]
    print(f"seed check, lineage {a.lineage} ({a.exam}): new layouts dev-off {len(new['dev-off'])} "
          f"({min(new['dev-off'])}-{max(new['dev-off'])}), dev-on {len(new['dev-on'])} (= dev-off rep 0, paired), "
          f"guard {len(new['guard'])} ({min(new['guard'])}-{max(new['guard'])})")
    width = max(len(k) for k in r["overlaps"])
    for name, k in r["overlaps"].items():
        n_used = len(r["sources"][name]) if name in r["sources"] else "range"
        print(f"  {name:<{width}}  used {n_used!s:>6}  overlap {k}{'  <-- OVERLAP' if k else ''}")
    used = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": "stage/seedcheck.py",
            "for_lineage": a.lineage, "exam": a.exam, "root": str(root), "min_seed": MIN_SEED,
            "ranges": [{"lo": lo, "hi": hi, "what": label} for label, lo, hi in RANGES],
            "sources": {name: {"count": len(s), "seeds": sorted(s)} for name, s in r["sources"].items()},
            "union_count": len(r["union"]), "union": sorted(r["union"])}
    write_json(Path(a.used_out) if a.used_out else root / "seeds" / "used.json", used)
    if a.against_out:
        write_json(Path(a.against_out), sorted(r["union"] | r["new_all"]))
    if a.new_out:
        write_json(Path(a.new_out), sorted(r["new_all"]))
    bad = sum(1 for k in r["overlaps"].values() if k)
    ft = r.get("ft") or {}
    if ft:
        print(f"  first-time / graduated cells keyed by (task, seed): {ft['n']} new "
              f"({', '.join(f'{k} {len(v)}' for k, v in ft['new'].items())})")
        for name, k in ft["overlaps"].items():
            print(f"  (task, seed) {name}: used {len(ft['sources'][name])}  overlap {k}{'  <-- OVERLAP' if k else ''}")
        bad += sum(1 for k in ft["overlaps"].values() if k)
        # sealed validation runs: counts only (their seeds stay under sealed/)
        used["first_time"] = {"by": "(task, seed)", "sources": {
            name: ({"count": len(s)} if name.startswith("sealed/") else {"count": len(s), "keys": sorted(f"{t}:{x}" for t, x in s)})
            for name, s in ft["sources"].items()}}
        write_json(Path(a.used_out) if a.used_out else root / "seeds" / "used.json", used)
    for p in r["problems"]:
        print(f"  problem: {p}", file=sys.stderr)
    if bad or r["problems"]:
        print(f"seed check: FAIL ({bad} source(s) overlap lineage {a.lineage}'s dev/guard seeds"
              f"{'; ' + str(len(r['problems'])) + ' problem(s)' if r['problems'] else ''})", file=sys.stderr)
        return 1
    print(f"seed check: PASS (lineage {a.lineage}'s {len(r['new_all'])} dev/guard seeds were never used; "
          f"{len(r['union'])} used seeds over {len(r['sources'])} sources)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
