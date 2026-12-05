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

The per-source cache (ROOT/seeds/cache/, one file per source; `--no-cache` turns it off): a run dir that can no longer
change is read once, ever. Only an ENDED lineage's run dir (runs/lineage-K with ended.json) is cached; every other
source is read in full at every check. The key is the manifest of every file grep would read there (*.json / *.jsonl
regular files, symlinks not followed): relative path, size, mtime_ns, ctime_ns and inode, plus the extraction rules
(CACHE_SALT). A content write changes mtime and ctime, ctime cannot be set from user space, and a replaced file has a
new inode, so a changed source has a new key. The manifest is taken again after the read and the entry is written only
when both agree. A missing, unreadable or mismatching entry means: read the source. What an entry holds is exactly what
the old reads collected there (scalar seeds, the parsed "seeds" lists, every (task, seed) row), so the answer is the same.
An uncached source is read once (not three times): in batches, each batch grepped twice while it is in the page cache.
`--warm-cache` fills the cache without an exam (read-only on the run dirs; writes only under seeds/cache/).

Writes ROOT/seeds/used.json (the non-Vault union with its sources, refreshed at every freeze), and optionally the
against-file (union + this lineage's new seeds: what its held-out draw must avoid and is checked against) and the
new-file (this lineage's dev/guard seeds: checked against the Vault ledger). Exit 0 = clean; 1 = an overlap (counts per
source printed); 2 = bad input; 3 = a scan error (an incomplete scan proves nothing).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
# run-like dirs under ROOT (runs/ is expanded per run); repo checkouts (wt, src, lab, ...) are not runs
SCAN_ROOTS = ("runs", "pilots", "l14-prep", "mjprobe", "janegate", "mj", "smoke", "mujoco", "stage", "stage-logs",
              "ingest", "libs", "fleet", "tmp", "tmp-snap", "findings", "analysis", "driver")
# R2-AS1 rev 2 / Gate 2 & Gate 7 superseding overseer ruling:
# Primary exclusion key is raw integer for P4a cells and `(task, seed)` for every package task
# (first-time, graduated, dynamics). Pilot, calibration, smoke, and reserved pages enter under their task
# (and raw integer for P4a). Cross-task numeric equality is reported as an informational count only.
GLOBAL_REQUIRED_EXCLUSIONS = {
    940911,                                         # NE1 ABI control seed
    7527288, 7527289, 7527290, 7527291, 7527292,    # NE1 ABI derived attempt seeds (940911*8 + 0..4)
    960000,                                         # NE1 ep-neg-control & L13 T1350 dev base
}
GLOBAL_REQUIRED_TASK_EXCLUSIONS = {
    ("T1350", 940911),
    ("T1350", 7527288),
    ("T1350", 7527289),
    ("T1350", 7527290),
    ("T1350", 7527291),
    ("T1350", 7527292),
    ("T1350", 960000),
}
PILOT_INVENTORY_FILES = (
    "pilots/as2/splits.json",
    "pilots/fa3/transfer_panel.json",
)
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


# --deadline-s: the check refuses on its own (exit 3, "out of time") before an outer timeout kills it
DEADLINE: float | None = None


def _time_left() -> float:
    if DEADLINE is None:
        return float(SCAN_TIMEOUT_S)
    left = DEADLINE - time.monotonic()
    if left <= 0:
        raise ScanError("out of time (--deadline-s): the scan did not finish; an incomplete scan proves nothing")
    return min(float(SCAN_TIMEOUT_S), left)


def _grep(args: list[str], where: Path) -> str:
    t = _time_left()
    # Fable #4: exclude git worktree clones under l14-prep/*/work (which contain full repo checkouts & node_modules,
    # never run records) so seedcheck scans l14-prep artifacts fast and cleanly without self-colliding on repo fixtures.
    excl_dirs = ["--exclude-dir=.git", "--exclude-dir=node_modules"]
    if where.name == "l14-prep" or "l14-prep" in where.parts:
        excl_dirs.append("--exclude-dir=work")
    try:
        p = subprocess.run(["grep", "-rD", "skip", *excl_dirs, "--include=*.json", "--include=*.jsonl", *args, str(where)],
                           capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise ScanError(f"grep timed out after {t:.0f} s in {where} (SCAN_TIMEOUT_S / --deadline-s)") from e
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
FT_SCEN = re.compile(r'"T[0-9]{3,4}/')   # tasks/tid.py TID (ERE form: also given to grep -E)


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
    from stage import dyncells as DC  # noqa: PLC0415
    if DC.on(e):   # L13 B12: the DYNAMICS dev cells, keyed by (task, seed) like every package task
        out["dynamics dev"] = DC.keyed_seeds(e)
        gs = DC.guard_scenarios(e)
        if gs:   # B3 wiring: a task's guard_profiles give guard cells on the kit's guard page (stage/round.py guard_cells)
            out["dynamics guard"] = {(sc.split("/", 1)[0], c["seed"]) for sc in gs
                                     for c in DC.split_cells(e, "guard", [sc], list(range(int(e["reps"]))))}
        if DC.train_block(e):   # L14 Gate 3 (R2-FA2-B / R2-FA2-B-A1 rev 3): dynamics practice train page
            out["dynamics train"] = DC.train_keyed_seeds(e)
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
            if PACE is not None:      # --max-mb-s: read at the capped rate first (grep -r then hits the page cache)
                PACE.prime([str(base / t / x[0]) for x in manifest(base / t)])
            out[f"sealed/ft-validate/{t}"] = {(t, s) for s in scan_dir(base / t)}
    return out


# ------------------------------------------------------------------------------------------------ one read per source, cached
CACHE_VERSION = 1
# the extraction rules an entry was made with: a change to any of them makes every entry mismatch (read again)
CACHE_SALT = f"v{CACHE_VERSION}|{SCALAR}|\"seeds\"|{FT_SCEN.pattern}|{MIN_SEED}|seed,cell_seed,seeds|scenario,scenarioId,real_scenario"
CANDIDATE = f'"seeds"|{FT_SCEN.pattern}'          # the files that are parsed: a "seeds" list or a T<nnn>/ scenario
SEEDS_B = b'"seeds"'
FT_SCEN_B = re.compile(FT_SCEN.pattern.encode())
BATCH_BYTES = 256 << 20                            # a batch is grepped twice while it sits in the page cache
BATCH_FILES = 4000
BATCH_ARGS = 96 << 10


@dataclass
class SourceScan:
    """What a source holds: scan_dir's seeds and every (task, seed) row (task_seeds_in for ALL tasks; filtered per exam)."""
    seeds: set = field(default_factory=set)
    tasks: set = field(default_factory=set)
    cached: bool = False
    files: int = 0
    bytes: int = 0


def _walk_task_seeds_all(obj, out: set[tuple[str, int]]) -> None:
    """_walk_task_seeds without the task filter: every (task, seed) row; filtering by tids afterwards gives the same set."""
    if isinstance(obj, dict):
        scen = next((obj[k] for k in ("scenario", "scenarioId", "real_scenario") if isinstance(obj.get(k), str)), None)
        tid = scen.split("/", 1)[0] if scen and "/" in scen else None
        if tid is not None:
            for k in ("seed", "cell_seed"):
                v = obj.get(k)
                if isinstance(v, int) and not isinstance(v, bool) and v >= MIN_SEED:
                    out.add((tid, v))
        for v in obj.values():
            _walk_task_seeds_all(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_task_seeds_all(v, out)


def _parse_candidate(f: str, seeds: set[int], tasks: set[tuple[str, int]]) -> None:
    """One read of a file grep listed for CANDIDATE: json_seeds' walk if it has "seeds", task_seeds_in's walk if it has a
    T<nnn>/ scenario (the same text both read: Path.read_text(errors="replace"); whole document, else line by line)."""
    try:
        raw = Path(f).read_bytes()
    except OSError as e:
        raise ScanError(f"{f}: {e}") from e
    has_seeds, has_ft = SEEDS_B in raw, FT_SCEN_B.search(raw) is not None
    if not (has_seeds or has_ft):
        return
    text = io.TextIOWrapper(io.BytesIO(raw), encoding=io.text_encoding(None), errors="replace").read()
    s: set[int] = set()

    def walk(obj):
        if has_seeds:
            _walk_seeds(obj, s)
        if has_ft:
            _walk_task_seeds_all(obj, tasks)
    try:
        walk(json.loads(text))
    except ValueError:
        for line in text.splitlines():
            try:
                walk(json.loads(line))
            except ValueError:
                continue
    seeds |= s


def _scalars(text: str) -> set[int]:
    return {int(m.group(1)) for line in text.splitlines() if (m := re.search(r"([0-9]+)$", line))}


class Pace:
    """A reader-side rate cap (token bucket), for reads while a lineage runs: the cgroup IO knobs (IOReadBandwidthMax,
    IOWeight) and ionice do nothing on the devbox (the io controller is not delegated to the user slice; scheduler
    none). Files are read here in 1 MiB chunks at <= mb_s, so the greps that follow hit the page cache."""
    CHUNK = 1 << 20

    def __init__(self, mb_s: float):
        self.rate = mb_s * 1e6
        self.t0 = time.monotonic()
        self.done = 0

    def take(self, n: int) -> None:
        self.done += n
        ahead = self.done / self.rate - (time.monotonic() - self.t0)
        if ahead > 0:
            time.sleep(ahead)

    def prime(self, files: list[str]) -> None:
        for f in files:
            try:
                with open(f, "rb", buffering=0) as fh:
                    while b := fh.read(self.CHUNK):
                        self.take(len(b))
            except OSError:
                continue          # grep reports it (rc 2 -> ScanError)


PACE: Pace | None = None          # --max-mb-s (None: full speed, as at the freeze inside the gap)
PACED_BATCH_BYTES = 32 << 20      # paced batches stay small, so they are still cached when grep reads them


def _grep_files(args: list[str], files: list[str]) -> str:
    t = _time_left()
    try:
        p = subprocess.run(["grep", "-D", "skip", "--include=*.json", "--include=*.jsonl", *args, "--", *files],
                           capture_output=True, text=True, timeout=t, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise ScanError(f"grep timed out after {t:.0f} s on a batch of {len(files)} file(s)") from e
    if p.returncode not in (0, 1):
        raise ScanError(f"grep rc {p.returncode} on a batch of {len(files)} file(s): {(p.stderr or '')[-300:]}")
    return p.stdout


def manifest(d: Path) -> list[tuple[str, int, int, int, int]]:
    """Every file `grep -r --include=*.json --include=*.jsonl` reads under d (regular files; symlinks met while recursing
    are not followed, as grep -r): (relative path, size, mtime_ns, ctime_ns, inode), sorted."""
    out = []

    def err(e: OSError):
        raise ScanError(f"walking {d}: {e}")
    for dp, dns, fns in os.walk(d, onerror=err):
        skip_names = {".git", "node_modules"}
        if d.name == "l14-prep" or "l14-prep" in Path(dp).parts:
            skip_names.add("work")
        dns[:] = [dn for dn in dns if dn not in skip_names]
        for fn in fns:
            if not (fn.endswith(".json") or fn.endswith(".jsonl")):
                continue
            p = os.path.join(dp, fn)
            try:
                st = os.lstat(p)
            except OSError as e:
                raise ScanError(f"{p}: {e}") from e
            if stat.S_ISREG(st.st_mode):
                out.append((os.path.relpath(p, d), st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino))
    return sorted(out)


def manifest_key(m: list) -> str:
    h = hashlib.sha256(CACHE_SALT.encode())
    for row in m:
        h.update(json.dumps(row).encode() + b"\n")
    return h.hexdigest()


def read_batched(d: Path, m: list) -> SourceScan:
    """scan_dir + task_seeds_in (all tasks) of d in one read: the manifest's files in batches, each grepped for the
    scalars (-o) and the candidates (-l) while it is in the page cache, the candidates parsed once."""
    r = SourceScan(files=len(m), bytes=sum(x[1] for x in m))
    batch: list[str] = []
    size = args = 0

    def flush():
        nonlocal batch, size, args
        if batch:
            if PACE is not None:
                PACE.prime(batch)
            r.seeds |= _scalars(_grep_files(["-hoE", SCALAR], batch))
            for f in _grep_files(["-lE", CANDIDATE], batch).splitlines():
                _parse_candidate(f, r.seeds, r.tasks)
        batch, size, args = [], 0, 0
    cap = BATCH_BYTES if PACE is None else PACED_BATCH_BYTES
    for rel, sz, *_ in m:
        p = str(d / rel)
        if batch and (size + sz > cap or len(batch) >= BATCH_FILES or args + len(p) + 1 > BATCH_ARGS):
            flush()
        batch.append(p)
        size += sz
        args += len(p) + 1
    flush()
    r.seeds = {s for s in r.seeds if s >= MIN_SEED}
    return r


def read_recursive(d: Path) -> SourceScan:
    """scan_dir + task_seeds_in (all tasks) of a source that may be changing: grep -r as before (two passes, not three)."""
    r = SourceScan()
    if not d.exists():
        return r
    if PACE is not None:          # read it once at the capped rate first: grep -r then reads the page cache
        try:
            PACE.prime([str(d / x[0]) for x in manifest(d)])
        except ScanError:
            pass                  # a file that went away while listing: grep -r below is the read that counts
    r.seeds = _scalars(_grep(["-hoE", SCALAR], d))
    for f in _grep(["-lE", CANDIDATE], d).splitlines():
        _parse_candidate(f, r.seeds, r.tasks)
    r.seeds = {s for s in r.seeds if s >= MIN_SEED}
    return r


def cacheable(name: str, d: Path) -> bool:
    """An ended lineage's run dir (runs/lineage-K/ended.json): it can no longer change. Nothing else is cached."""
    return bool(re.fullmatch(r"runs/lineage-[0-9]+", name)) and (d / "ended.json").is_file()


def cache_path(cache_dir: Path, name: str) -> Path:
    return cache_dir / (name.replace("/", "__") + ".json")


def cache_load(cache_dir: Path, name: str, key: str) -> SourceScan | None:
    """The entry for (name, key), or None: missing, unreadable, malformed or another key all mean "read the source"."""
    try:
        c = json.loads(cache_path(cache_dir, name).read_text())
        if c.get("version") != CACHE_VERSION or c.get("source") != name or c.get("key") != key:
            return None
        seeds, tasks = c["seeds"], c["tasks"]
        if not all(type(s) is int for s in seeds):
            return None
        if not all(type(t) is list and len(t) == 2 and type(t[0]) is str and type(t[1]) is int for t in tasks):
            return None
        return SourceScan(seeds=set(seeds), tasks={(t, s) for t, s in tasks}, cached=True,
                          files=int(c["files"]), bytes=int(c["bytes"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def cache_store(cache_dir: Path, name: str, key: str, r: SourceScan) -> None:
    try:
        write_json(cache_path(cache_dir, name), {
            "version": CACHE_VERSION, "source": name, "key": key, "by": "stage/seedcheck.py",
            "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": r.files, "bytes": r.bytes,
            "seeds": sorted(r.seeds), "tasks": sorted([t, s] for t, s in r.tasks)})
    except OSError as e:   # a cache that cannot be written only costs time next check
        print(f"seed check: cache entry for {name} not written: {e}", file=sys.stderr)


def scan_source(name: str, d: Path, cache_dir: Path | None) -> SourceScan:
    """One source: from the cache when it is an ended lineage's run dir whose manifest matches; else read (once)."""
    if cache_dir is None or not cacheable(name, d):
        return read_recursive(d)
    m = manifest(d)
    key = manifest_key(m)
    hit = cache_load(cache_dir, name, key)
    if hit is not None:
        return hit
    r = read_batched(d, m)
    if manifest(d) == m:     # unchanged while it was read: the entry describes exactly these files
        cache_store(cache_dir, name, key, r)
    return r


def source_dirs(root: Path, n: int | None) -> list[tuple[str, Path]]:
    """run_sources' sources in its order: (name, dir); runs/lineage-N excluded."""
    out = []
    for name in SCAN_ROOTS:
        d = root / name
        if not d.is_dir():
            continue
        if name == "runs":
            out += [(f"runs/{r.name}", r) for r in sorted(x for x in d.iterdir() if x.is_dir()) if r.name != f"lineage-{n}"]
        else:
            out.append((name, d))
    return out


def scan_sources(root: Path, n: int | None, cache_dir: Path | None, stats: dict | None = None) -> dict[str, SourceScan]:
    out = {name: scan_source(name, d, cache_dir) for name, d in source_dirs(root, n)}
    if stats is not None:
        rd = [r for r in out.values() if not r.cached]
        stats.update(sources=len(out), cached=len(out) - len(rd), read=len(rd),
                     read_files=sum(r.files for r in rd if r.files), read_bytes=sum(r.bytes for r in rd))
    return out


def ft_check(e: dict, n: int, root: Path, repo: Path, scans: dict[str, SourceScan] | None = None,
             *, preserve_static_train: bool = False) -> dict:
    """The (task, seed) freshness of this exam's first-time / graduated / dynamics cells. {} when it has none.
    `scans`: the run-dir sources already read by check() (each source is read once); None reads them here.
    `preserve_static_train` (Gate 7 overseer ruling for L14+):
      - Historical `train -> train` reuse is PERMITTED for preserved static graduated train cells.
      - Evaluation cells (`first-time dev-off`, `first-time dev-on`, `graduated dev`, `graduated guard`,
        `dynamics dev`, `dynamics guard`) MUST have 0 overlaps against ALL historical sources AND against
        this exam's own preserved `graduated train` cells (strict train-vs-eval disjointness).
      - Dynamics derived attempt keys `(tid, seed*8 + 0..4)` are checked against ALL historical keyed
        sources (earlier exams, run scans, sealed validation, pilots, reserved) — not only extra_task_sources."""
    from stage import exam as X  # noqa: PLC0415
    from stage import firsttime as FT  # noqa: PLC0415
    new = ft_new(e)
    if not new:
        return {}
    allnew = set().union(*new.values())
    train_kinds = {"graduated train", "dynamics train"}
    train_new = set().union(*(v for k, v in new.items() if k in train_kinds)) if any(k in train_kinds for k in new) else set()
    eval_new = set().union(*(v for k, v in new.items() if k not in train_kinds)) if any(k not in train_kinds for k in new) else set()
    # Dynamics derived attempt keys for EVALUATION dynamics splits (`dynamics dev`, `dynamics guard`)
    # checked against EVERY historical keyed source; `dynamics train` practice attempts are kept separate
    # (their practice seeds are intentionally pre-reserved and exercised during feasibility runs!).
    dyn_attempts: set[tuple[str, int]] = set()
    dyn_train_attempts: set[tuple[str, int]] = set()
    for kind, pairs in new.items():
        if kind == "dynamics train":
            for t, s in pairs:
                for k in range(5):
                    dyn_train_attempts.add((t, int(s) * 8 + k))
        elif kind.startswith("dynamics"):
            for t, s in pairs:
                for k in range(5):
                    dyn_attempts.add((t, int(s) * 8 + k))

    # When static train is preserved (Gate 7 overseer ruling / L14+), freshness against history is enforced
    # strictly on evaluation splits (and evaluation dynamics attempts), while preserved train cells AND
    # dynamics practice train cells are exempt from historic train->train overlap and explicitly checked
    # for strict disjointness against EVERY evaluation `(task, seed)` and evaluation attempt of this exam.
    checked_new = (eval_new | dyn_attempts) if preserve_static_train else (allnew | dyn_attempts | dyn_train_attempts)
    tids = {t for t, _ in allnew}
    problems = []
    split_of = {"first-time dev-off": "dev", "first-time dev-on": "dev", "graduated dev": "dev",
                "graduated guard": "guard", "graduated train": "train", "dynamics dev": "dev",
                "dynamics guard": "guard", "dynamics train": "train"}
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

    # Strict train-vs-eval disjointness (zero train `(task, seed)` may equal ANY dev/guard/dynamics `(task, seed)`)
    train_eval_hit = train_new & (eval_new | dyn_attempts)
    if train_eval_hit:
        problems.append(
            f"train-vs-eval overlap: {len(train_eval_hit)} preserved train (task, seed) pair(s) collide with evaluation splits"
        )

    sources: dict[str, set[tuple[str, int]]] = dict(validation_seeds(root, tids))
    for label, p in earlier_exams(repo, n):
        for k, v in ft_new(json.loads(p.read_text())).items():
            sources[f"{label} {k}"] = {x for x in v if x[0] in tids}
    if scans is not None:
        for name, sc in scans.items():
            sources[name] = {k for k in sc.tasks if k[0] in tids}
    else:
        for name in SCAN_ROOTS:
            d = root / name
            if not d.is_dir():
                continue
            if name == "runs":
                for r in sorted(x for x in d.iterdir() if x.is_dir() and x.name != f"lineage-{n}"):
                    sources[f"runs/{r.name}"] = task_seeds_in(r, tids)
            else:
                sources[name] = task_seeds_in(d, tids)
    # Intra-exam split disjointness for dynamics train vs EVERY evaluation (task, seed) & evaluation attempt
    # (critical both when T1450 runs separately and when Option A shares T1350 with dynamics dev/guard)
    if "dynamics train" in new:
        dt = new["dynamics train"]
        for other_kind in ("dynamics dev", "dynamics guard"):
            if other_kind in new and (dt & new[other_kind]):
                problems.append(f"dynamics train overlaps {other_kind}: {sorted(dt & new[other_kind])[:5]}")
        # Practice seeds AND their attempt seeds MUST differ from EVERY evaluation (task, seed) and eval attempt
        dt_eval_hit = (dt | dyn_train_attempts) & (eval_new | dyn_attempts)
        if dt_eval_hit:
            problems.append(
                f"dynamics train (or its attempts) overlaps evaluation split/attempts: {sorted(dt_eval_hit)[:5]}"
            )
        # Explicitly verify attempt-seed disjointness vs 960000 and 940911 for any dynamics train task
        forbidden_ctrl = {(t, c) for t, _ in dt for c in (960000, 940911)}
        forbidden_ctrl_att = {(t, c * 8 + k) for t, _ in dt for c in (960000, 940911) for k in range(5)}
        if dt & forbidden_ctrl or dyn_train_attempts & forbidden_ctrl_att:
            problems.append("dynamics train collides with excluded control seeds 960000 / 940911 or their attempt seeds")
    overlaps = {k: len(checked_new & v) for k, v in sources.items()}
    return {
        "new": new,
        "checked_new": checked_new,
        "eval_new": eval_new,
        "train_preserved": train_new if preserve_static_train else set(),
        "dyn_attempts": dyn_attempts | dyn_train_attempts,
        "eval_dyn_attempts": dyn_attempts,
        "sources": sources,
        "overlaps": overlaps,
        "problems": problems,
        "n": len(eval_new) if preserve_static_train else len(allnew),
        "n_train_preserved": len(train_new) if preserve_static_train else 0,
    }


def fresh_all(new: dict[str, set[int]]) -> set[int]:
    return new["dev-off"] | new["dev-on"] | new["guard"]


def _walk_pilot_task_seeds(obj, p4a_out: set[int], task_out: set[tuple[str, int]],
                           default_task: str | None = None) -> None:
    """Extract keyed `(task, seed)` pairs and P4a raw seeds from a pilot manifest (as2/splits.json,
    fa3/transfer_panel.json, practice/calibration JSONs)."""
    if isinstance(obj, dict):
        scen = next((obj[k] for k in ("scenario", "scenarioId", "real_scenario") if isinstance(obj.get(k), str)), None)
        tid = scen.split("/", 1)[0] if scen and "/" in scen else None
        if tid is None and isinstance(obj.get("task"), str) and obj["task"]:
            tid = obj["task"]
        if tid is None and isinstance(obj.get("task_id"), str) and obj["task_id"]:
            tid = obj["task_id"]
        if tid is None:
            tid = default_task
        for k in ("seed", "cell_seed"):
            v = obj.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= MIN_SEED:
                if tid is None or tid == "P4a":
                    p4a_out.add(v)
                else:
                    task_out.add((tid, v))
        if isinstance(obj.get("seeds"), list):
            for v in obj["seeds"]:
                if isinstance(v, int) and not isinstance(v, bool) and v >= MIN_SEED:
                    if tid is None or tid == "P4a":
                        p4a_out.add(v)
                    else:
                        task_out.add((tid, v))
        for v in obj.values():
            _walk_pilot_task_seeds(v, p4a_out, task_out, default_task=default_task)
    elif isinstance(obj, list):
        for v in obj:
            _walk_pilot_task_seeds(v, p4a_out, task_out, default_task=default_task)


def pilot_inventory_seeds(root: Path, *, require_present: bool = False
                          ) -> tuple[dict[str, set[int]], dict[str, set[tuple[str, int]]], list[str]]:
    """Collect TYPED pilot/control exclusions keyed by the instrument's own key (Gate 7 #3):
      - `p4a_sources`: ONLY untagged/P4a raw integer seeds (NEVER package-tagged `(T..., seed)` rows!).
      - `task_sources`: `(task, seed)` pairs for every package task (T1350, graduated, first-time), including:
        `(T1350, 960000)`, `(T1350, 940911)`, `(T1350, 7527288..7527292)`, `pilots/as2/splits.json`
        (practice/qualification/transfer episodes under T1350 + static_transfer_panel_64 under each task),
        and `pilots/fa3/transfer_panel.json` (each scenario's task).
    Separately, callers compute the complete numeric avoid union for the sealed Vault draw from BOTH
    `p4a_sources` AND `task_sources` (plus derived attempts).
    When `require_present=True`, fails closed if ROOT/pilots/ or any required pilot manifest is missing or empty."""
    p4a_sources: dict[str, set[int]] = {}
    task_sources: dict[str, set[tuple[str, int]]] = {}
    problems: list[str] = []
    pilots_dir = root / "pilots"
    if not pilots_dir.is_dir():
        if require_present:
            problems.append(f"missing required pilot inventory directory {pilots_dir} (R2-AS1 rev 2 fail-closed)")
        return p4a_sources, task_sources, problems
    for rel in PILOT_INVENTORY_FILES:
        p = root / rel
        if not p.is_file():
            if require_present:
                problems.append(f"missing required pilot manifest {p} (R2-AS1 rev 2 fail-closed)")
            continue
        try:
            doc = json.loads(p.read_text())
        except (OSError, ValueError) as e:
            problems.append(f"unreadable pilot manifest {p}: {e}")
            continue
        p4a_s: set[int] = set()
        task_s: set[tuple[str, int]] = set()
        if rel.endswith("as2/splits.json") and isinstance(doc, dict):
            # AS2 practice/qualification/transfer episodes are T1350 roll-stop dynamics seeds (710000..730211)
            splits = doc.get("splits") or {}
            for sname in ("practice", "qualification", "transfer"):
                if sname in splits:
                    _walk_pilot_task_seeds(splits[sname], p4a_s, task_s, default_task="T1350")
            # Expand disjoint_seed_bands under their typed owner (T1350 for dynamics bands; P4a only for P4a bands)
            bands = doc.get("disjoint_seed_bands")
            if isinstance(bands, dict):
                for bname, v in bands.items():
                    if (isinstance(v, list) and len(v) == 2
                            and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
                            and v[0] <= v[1] and (v[1] - v[0]) <= 100000):
                        for s in range(v[0], v[1] + 1):
                            if s >= MIN_SEED:
                                if bname in ("practice", "qualification", "transfer"):
                                    task_s.add(("T1350", s))
                                else:
                                    p4a_s.add(s)
            if "static_transfer_panel_64" in doc:
                _walk_pilot_task_seeds(doc["static_transfer_panel_64"], p4a_s, task_s)
        else:
            _walk_pilot_task_seeds(doc, p4a_s, task_s)
        # Gate 7 #3: Do NOT dump package-tagged `(T..., seed)` rows into `p4a_s`!
        # Only fall back to untagged raw json_seeds if NO typed P4a OR task rows were found at all.
        if not (p4a_s or task_s):
            raw_all = {s for s in json_seeds(p) if s >= MIN_SEED}
            p4a_s |= raw_all
        if not (p4a_s or task_s) and require_present:
            problems.append(f"pilot manifest {p} yielded 0 seeds (fail-closed)")
        if p4a_s:
            p4a_sources[rel] = p4a_s
        if task_s:
            task_sources[rel] = task_s
    if require_present:
        p4a_sources["global/required-exclusions"] = set(GLOBAL_REQUIRED_EXCLUSIONS)
        task_sources["global/required-exclusions"] = set(GLOBAL_REQUIRED_TASK_EXCLUSIONS)
    return p4a_sources, task_sources, problems


def _load_reserved_seed_file(ep: Path) -> tuple[set[int], set[tuple[str, int]], str | None]:
    """Parse one declared reserved_seed_file strictly, preserving typed keys (P4a vs package task) and
    FAILING CLOSED on missing/unreadable/invalid JSON OR semantically empty documents (0 rows / 0 seeds)."""
    if not ep.is_file():
        return set(), set(), f"missing declared reserved_seed_file {ep} (fail-closed)"
    try:
        raw_text = ep.read_text()
    except OSError as err:
        return set(), set(), f"unreadable reserved_seed_file {ep}: {err} (fail-closed)"
    p4a_r: set[int] = set()
    task_r: set[tuple[str, int]] = set()
    try:
        doc = json.loads(raw_text)
    except ValueError:
        lines = [ln for ln in raw_text.splitlines() if ln.strip()]
        if not lines:
            return set(), set(), f"empty/unparsable reserved_seed_file {ep} (fail-closed)"
        for i, ln in enumerate(lines, 1):
            try:
                obj = json.loads(ln)
            except ValueError as err:
                return set(), set(), f"unparsable reserved_seed_file {ep} (line {i}: {err}) (fail-closed)"
            _walk_pilot_task_seeds(obj, p4a_r, task_r)
    else:
        _walk_pilot_task_seeds(doc, p4a_r, task_r)
        # If doc is a bare list of integers (untagged P4a seeds), ingest them as P4a
        if isinstance(doc, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in doc):
            p4a_r.update(x for x in doc if x >= MIN_SEED)
        elif not (p4a_r or task_r) and isinstance(doc, dict):
            # Support explicit `{ "p4a_seeds": [...], "task_seeds": [[tid, seed], ...], "tasks": {tid: [...]}}`
            for s in (doc.get("p4a_seeds") or ()):
                if isinstance(s, int) and not isinstance(s, bool) and s >= MIN_SEED:
                    p4a_r.add(s)
            for pair in (doc.get("task_seeds") or ()):
                if isinstance(pair, (list, tuple)) and len(pair) == 2 and isinstance(pair[1], int) and not isinstance(pair[1], bool) and pair[1] >= MIN_SEED:
                    task_r.add((str(pair[0]), int(pair[1])))
            if isinstance(doc.get("tasks"), dict):
                for tid, vals in doc["tasks"].items():
                    if isinstance(vals, list):
                        for s in vals:
                            if isinstance(s, int) and not isinstance(s, bool) and s >= MIN_SEED:
                                task_r.add((str(tid), int(s)))
    p4a_r = {s for s in p4a_r if s >= MIN_SEED}
    task_r = {(t, s) for t, s in task_r if s >= MIN_SEED}
    if not (p4a_r or task_r):
        return set(), set(), f"semantically empty reserved_seed_file {ep}: yielded 0 valid seed rows (fail-closed)"
    return p4a_r, task_r, None


def _dyn_attempt_seeds(seeds: set[int], k: int = 5) -> set[int]:
    return {int(s) * 8 + i for s in seeds for i in range(k)}


def check(exam_path: Path, n: int, root: Path, repo: Path = REPO, cache_dir: Path | None = None,
          stats: dict | None = None, global_inventory: bool = False) -> dict:
    """cache_dir: the per-source cache (None: every source is read in full; the answer is the same either way).
    global_inventory (R2-AS1 rev 2 + Gate 7 overseer rulings):
      - Typed scoring exclusions generated ONCE across ALL sources:
          * `p4a` (`sources`): raw integers used in P4a / untagged non-package sources ONLY
            (package-tagged `(task, seed)` rows do NOT enter P4a exclusions!).
          * `task` (`ft["sources"]` + `all_hist_tasks`): keyed `(task, seed)` across ALL historical
            sources (earlier exams, run scans, sealed validation, pilots, reserved), with dynamics
            derived attempt keys `(tid, seed*8 + 0..4)` checked against EVERY historical keyed source!
      - Static train preservation (Gate 7 overseer ruling for L14+): when `preserve_static_train` is
        enabled on the exam (or `use_global` on lineage >= 14), historical `train -> train` reuse is
        permitted while every evaluation split (`dev-off`, `dev-on`, `guard`, `dynamics`) must have 0
        overlaps against all historical sources AND against this exam's own preserved train split.
      - Cross-task numeric equality (same integer on a DIFFERENT task, in either direction: package vs P4a
        or package A vs package B) is reported as an informational count (`cross_task_numeric_equality`) —
        NEVER a failure.
      - Complete numeric Vault avoid union (`vault_avoid_union`): exported separately with ALL used P4a
        numbers, ALL keyed-only/derived task numbers (including derived attempts), ALL reserved numbers,
        and ALL prospective nonsealed partitions (including train) so the sealed Vault never collides."""
    e = json.loads(Path(exam_path).read_text())
    use_global = bool(global_inventory or e.get("global_seed_check"))
    preserve_train = bool(e.get("preserve_static_train") or (use_global and int(n) >= 14))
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
    all_hist_tasks: set[tuple[str, int]] = set()
    for label, p in earlier_exams(repo, n):
        ee = json.loads(p.read_text())
        for k, v in exam_seeds(ee).items():
            sources[f"{label} {k}"] = v
        for pairs in ft_new(ee).values():
            all_hist_tasks |= pairs
    sources["repo sim/parity results"] = repo_parity_seeds(repo)
    scans = scan_sources(root, n, cache_dir, stats)     # every run-like dir read once (or from the cache)
    # Gate 7 #3 (Rev 3.2): conservative raw-number P4a rule (stock lineages 1-13 & R2-AS1-A1 item 1):
    # EVERY number the scan found in a source (`sc.seeds | {s for _, s in sc.tasks}`) is a P4a exclusion
    # so no P4a or untagged occurrence in a multi-file mixed source can ever be dropped by subtraction;
    # package targets remain keyed by `(task, seed)` (`t != p4a_tid`). No cache format change.
    if use_global:
        p4a_tid = str(e.get("task") or "P4a")
        for name, sc in scans.items():
            sources[name] = sc.seeds | {s for _, s in sc.tasks}
            all_hist_tasks |= {(t, s) for t, s in sc.tasks if t != p4a_tid}
    else:
        sources.update({name: sc.seeds for name, sc in scans.items()})
        for sc in scans.values():
            all_hist_tasks |= sc.tasks

    extra_task_sources: dict[str, set[tuple[str, int]]] = {}
    if use_global:
        pilot_p4a, pilot_tasks, pilot_probs = pilot_inventory_seeds(root, require_present=True)
        sources.update(pilot_p4a)
        extra_task_sources.update(pilot_tasks)
        for pairs in pilot_tasks.values():
            all_hist_tasks |= pairs
        problems.extend(pilot_probs)
        # Optional explicit reserved calibration/train/practice seed files declared on exam (e.g. R2-FA2-B practice train page)
        for extra_p in (e.get("reserved_seed_files") or ()):
            ep = Path(extra_p)
            if not ep.is_absolute():
                ep = root / ep
            p4a_r, task_r, err_msg = _load_reserved_seed_file(ep)
            if err_msg is not None:
                problems.append(err_msg)
                continue
            if p4a_r:
                sources[f"reserved/{ep.name}"] = p4a_r
            if task_r:
                extra_task_sources[f"reserved/{ep.name}"] = task_r
                all_hist_tasks |= task_r

    # Raw integer check for P4a cells (the instrument's key for P4a)
    fresh = new["dev-off"] | new["dev-on"] | new["guard"]
    overlaps = {name: len(fresh & s) for name, s in sources.items()}
    for label, lo, hi in RANGES:
        overlaps[f"range {lo}-{hi}: {label}"] = sum(1 for s in fresh if lo <= s <= hi)

    # `(task, seed)` keyed check for every package task (first-time, graduated, dynamics + derived attempts)
    ft = ft_check(e, n, root, repo, scans, preserve_static_train=preserve_train)
    if ft:
        if use_global:
            tids = {t for pairs in ft["new"].values() for t, _ in pairs}
            checked_task = ft["checked_new"]
            for sname, spairs in extra_task_sources.items():
                scoped = {x for x in spairs if x[0] in tids}
                ft["sources"][sname] = scoped
                ft["overlaps"][sname] = len(checked_task & scoped)
            # Also include all validation seeds in all_hist_tasks (for complete Vault avoid union)
            for sname, spairs in ft["sources"].items():
                if sname.startswith("sealed/"):
                    all_hist_tasks |= spairs
        problems += [f"first-time: {p}" for p in ft["problems"]]

    # Informational ONLY (Gate 7 #3): bidirectional cross-task numeric equality count
    # (1) package task (t, s) whose numeric s appeared in P4a or a different task t' != t
    # (2) P4a numeric s that appeared in a package task (t, s)
    hist_nums_by_seed: dict[int, set[str]] = {}
    for s in (set().union(*sources.values()) if sources else set()):
        hist_nums_by_seed.setdefault(s, set()).add("P4a")
    for t, s in all_hist_tasks:
        hist_nums_by_seed.setdefault(s, set()).add(t)
    cross_task_hits = 0
    for s in fresh:
        other_tasks = hist_nums_by_seed.get(s, set()) - {"P4a"}
        if other_tasks:
            cross_task_hits += 1
    if ft:
        for kind, pairs in ft["new"].items():
            if kind.endswith("train"):
                continue
            for t, s in pairs:
                other_tasks = hist_nums_by_seed.get(s, set()) - {t}
                if other_tasks:
                    cross_task_hits += 1

    # Typed P4a scoring union (historical P4a / untagged numeric seeds)
    union = set().union(*sources.values()) if sources else set()
    # Complete numeric avoid union for the fresh sealed Vault draw (Gate 7 #3):
    # includes ALL historical P4a seeds, ALL scanned raw seeds, ALL keyed-only/derived task seeds
    # (including validation & dynamics attempts), ALL reserved seeds, and ALL prospective nonsealed partitions
    # (including train!). Counts & digest only outside Vault authority.
    all_new_nums = set(fresh) | set(new_by.get("train") or ())
    if ft:
        for _kind, pairs in ft["new"].items():
            all_new_nums |= {s for _, s in pairs}
        all_new_nums |= {s for _, s in ft.get("dyn_attempts") or ()}
    vault_avoid_union = (
        set(union)
        | {s for sc in scans.values() for s in sc.seeds}
        | {s for _, s in all_hist_tasks}
        | _dyn_attempt_seeds({s for t, s in all_hist_tasks if t == "T1350" and s < 1000000})
        | all_new_nums
    )
    return {
        "exam": str(exam_path), "lineage": n, "new": new, "new_all": all_new_nums, "sources": sources,
        "overlaps": overlaps, "problems": problems, "union": union, "vault_avoid_union": vault_avoid_union,
        "all_hist_tasks": all_hist_tasks, "ft": ft, "global": use_global,
        "preserve_static_train": preserve_train,
        "cross_task_numeric_equality": cross_task_hits,
    }


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    tmp.replace(p)


def main(argv: list[str] | None = None) -> int:
    global PACE, DEADLINE
    try:
        return _main(argv)
    finally:              # the pace and deadline belong to one invocation
        PACE, DEADLINE = None, None


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exam", default=None, help="required unless --warm-cache")
    ap.add_argument("--lineage", type=int, default=None, help="required unless --warm-cache")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--cache-dir", default=None, help="the per-source cache (default ROOT/seeds/cache)")
    ap.add_argument("--no-cache", action="store_true", help="read every source in full; neither read nor write the cache")
    ap.add_argument("--warm-cache", action="store_true",
                    help="only fill the cache (every ended lineage's run dir); no exam, no used.json; read-only on runs/")
    ap.add_argument("--cache-status", action="store_true",
                    help="exit 0 only if every ended lineage's run dir has a valid cache entry (metadata only, no reads)")
    ap.add_argument("--max-mb-s", type=float, default=None,
                    help="cap the read rate (MB/s; --warm-cache default 12); default for the check: full speed")
    ap.add_argument("--deadline-s", type=float, default=None,
                    help="refuse (exit 3, out of time) after this many seconds instead of dying under an outer timeout")
    ap.add_argument("--used-out", default=None, help="default ROOT/seeds/used.json")
    ap.add_argument("--against-out", default=None, help="JSON list: used union + this lineage's dev/guard seeds")
    ap.add_argument("--new-out", default=None, help="JSON list: this lineage's dev/guard seeds")
    ap.add_argument("--global-inventory", action="store_true",
                    help="R2-AS1 rev 2: enforce cross-namespace numeric collision check + fail-closed pilot inventory")
    ap.add_argument("--require-seed-check", action="store_true",
                    help="fail closed (exit 2) if exam does not set seed_check: true (R2-AS1 rev 2)")
    a = ap.parse_args(argv)
    global PACE, DEADLINE
    t0 = time.monotonic()
    root = Path(a.root)
    cache_dir = None if a.no_cache else Path(a.cache_dir) if a.cache_dir else root / "seeds" / "cache"
    mb_s = a.max_mb_s if a.max_mb_s is not None else (12.0 if a.warm_cache else None)
    PACE = Pace(mb_s) if mb_s else None
    DEADLINE = t0 + a.deadline_s if a.deadline_s else None
    if a.cache_status:
        return cache_status(root, cache_dir)
    if a.warm_cache:
        return warm(root, cache_dir, t0)
    if a.exam is None or a.lineage is None:
        print("seed check: --exam and --lineage are required (or --warm-cache)", file=sys.stderr)
        return 2
    try:
        e = json.loads(Path(a.exam).read_text())
    except (OSError, ValueError) as err:
        print(f"seed check: cannot read the exam {a.exam}: {err}", file=sys.stderr)
        return 2
    if not e.get("seed_check"):
        if a.require_seed_check or a.global_inventory:
            print(f"seed check: FAIL (refusing skipped seed_check on {a.exam}; R2-AS1 rev 2 requires seed_check: true)",
                  file=sys.stderr)
            return 2
        print(f"seed check: skipped ({a.exam} has no seed_check; lineages 1-2)")
        return 0
    stats: dict = {}
    try:
        r = check(Path(a.exam), a.lineage, root, cache_dir=cache_dir, stats=stats,
                  global_inventory=a.global_inventory)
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
            "cross_task_numeric_equality_info": r.get("cross_task_numeric_equality", 0),
            "preserve_static_train": bool(r.get("preserve_static_train")),
            "union_count": len(r["union"]), "union": sorted(r["union"]),
            "vault_avoid_count": len(r["vault_avoid_union"]),
            "vault_avoid_sha256": hashlib.sha256(
                json.dumps(sorted(r["vault_avoid_union"]), separators=(",", ":")).encode()
            ).hexdigest()}
    write_json(Path(a.used_out) if a.used_out else root / "seeds" / "used.json", used)
    if a.against_out:
        # Gate 7 #3: Vault --avoid receives the COMPLETE numeric avoid union (P4a + keyed-only + derived attempts + reserved + all prospective partitions)
        write_json(Path(a.against_out), sorted(r["vault_avoid_union"]))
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
    if r.get("global"):
        print(f"  cross-task numeric equality (informational only, not a failure): {r.get('cross_task_numeric_equality', 0)}")
    print(timing_line(stats, cache_dir, t0))
    for p in r["problems"]:
        print(f"  problem: {p}", file=sys.stderr)
    if bad or r["problems"]:
        print(f"seed check: FAIL ({bad} source(s) overlap lineage {a.lineage}'s dev/guard seeds"
              f"{'; ' + str(len(r['problems'])) + ' problem(s)' if r['problems'] else ''})", file=sys.stderr)
        return 1
    print(f"seed check: PASS (lineage {a.lineage}'s {len(r['new_all'])} dev/guard seeds were never used; "
          f"{len(r['union'])} used seeds over {len(r['sources'])} sources)")
    return 0


def timing_line(stats: dict, cache_dir: Path | None, t0: float) -> str:
    m = stats.get("sources", 0)
    cache = f"{stats.get('cached', 0)} of {m} sources from the cache ({cache_dir})" if cache_dir else f"0 of {m} sources from the cache (cache off)"
    pace = f"; read rate capped at {PACE.rate / 1e6:g} MB/s" if PACE else ""
    return (f"seed check: {cache}, {stats.get('read', 0)} read ({stats.get('read_bytes', 0) / 1e9:.2f} GB of them in "
            f"ended lineage dirs){pace}; elapsed {time.monotonic() - t0:.0f} s")


def cache_status(root: Path, cache_dir: Path | None) -> int:
    """The gap precondition: every ended lineage's run dir has an entry whose key matches its files now."""
    if cache_dir is None:
        print("seed check --cache-status: --no-cache given", file=sys.stderr)
        return 2
    todo = [(name, d) for name, d in source_dirs(root, None) if cacheable(name, d)]
    missing, ages = [], []
    try:
        for name, d in todo:
            if cache_load(cache_dir, name, manifest_key(manifest(d))) is None:
                missing.append(name)
            else:
                ages.append(time.time() - cache_path(cache_dir, name).stat().st_mtime)
    except (ScanError, OSError) as err:
        print(f"seed check --cache-status: FAIL ({err})", file=sys.stderr)
        return 3
    newest = f"newest entry {min(ages) / 60:.0f} min old" if ages else "no entries"
    print(f"cache warm: {len(todo) - len(missing)} of {len(todo)} ended sources cached ({cache_dir}), {newest}"
          + (f"; NOT cached: {', '.join(missing)}" if missing else ""))
    return 1 if missing else 0


def warm(root: Path, cache_dir: Path | None, t0: float) -> int:
    """Fill the cache: every ended lineage's run dir under root (the others are never cached). Read-only on root."""
    if cache_dir is None:
        print("seed check: --warm-cache with --no-cache does nothing", file=sys.stderr)
        return 2
    stats: dict = {}
    try:
        todo = [(name, d) for name, d in source_dirs(root, None) if cacheable(name, d)]
        out = {name: scan_source(name, d, cache_dir) for name, d in todo}
    except ScanError as err:
        print(f"seed check --warm-cache: FAIL (scan error): {err}", file=sys.stderr)
        return 3
    rd = [r for r in out.values() if not r.cached]
    stats.update(sources=len(out), cached=len(out) - len(rd), read=len(rd), read_bytes=sum(r.bytes for r in rd))
    stored = sum(1 for name in out if cache_path(cache_dir, name).is_file())
    print(f"seed check --warm-cache: {len(out)} ended lineage run dir(s) ({', '.join(out) or 'none'}); {stored} entr(ies) "
          f"on disk under {cache_dir}")
    print(timing_line(stats, cache_dir, t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
