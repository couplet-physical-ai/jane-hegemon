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
    try:
        p = subprocess.run(["grep", "-rD", "skip", "--include=*.json", "--include=*.jsonl", *args, str(where)],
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
    for dp, _dns, fns in os.walk(d, onerror=err):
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


def ft_check(e: dict, n: int, root: Path, repo: Path, scans: dict[str, SourceScan] | None = None) -> dict:
    """The (task, seed) freshness of this exam's first-time / graduated cells. {} when it has none. `scans`: the run-dir
    sources already read by check() (each source is read once); None reads them here (task_seeds_in)."""
    from stage import exam as X  # noqa: PLC0415
    from stage import firsttime as FT  # noqa: PLC0415
    new = ft_new(e)
    if not new:
        return {}
    allnew = set().union(*new.values())
    tids = {t for t, _ in allnew}
    problems = []
    split_of = {"first-time dev-off": "dev", "first-time dev-on": "dev", "graduated dev": "dev",
                "graduated guard": "guard", "graduated train": "train", "dynamics dev": "dev",
                "dynamics guard": "guard"}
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
    overlaps = {k: len(allnew & v) for k, v in sources.items()}
    return {"new": new, "sources": sources, "overlaps": overlaps, "problems": problems, "n": len(allnew)}


def fresh_all(new: dict[str, set[int]]) -> set[int]:
    return new["dev-off"] | new["dev-on"] | new["guard"]


def check(exam_path: Path, n: int, root: Path, repo: Path = REPO, cache_dir: Path | None = None,
          stats: dict | None = None) -> dict:
    """cache_dir: the per-source cache (None: every source is read in full; the answer is the same either way)."""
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
    scans = scan_sources(root, n, cache_dir, stats)     # every run-like dir read once (or from the cache)
    sources.update({name: sc.seeds for name, sc in scans.items()})
    fresh = new["dev-off"] | new["dev-on"] | new["guard"]
    overlaps = {name: len(fresh & s) for name, s in sources.items()}
    for label, lo, hi in RANGES:
        overlaps[f"range {lo}-{hi}: {label}"] = sum(1 for s in fresh if lo <= s <= hi)
    union = set().union(*sources.values()) if sources else set()
    ft = ft_check(e, n, root, repo, scans)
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
        print(f"seed check: skipped ({a.exam} has no seed_check; lineages 1-2)")
        return 0
    stats: dict = {}
    try:
        r = check(Path(a.exam), a.lineage, root, cache_dir=cache_dir, stats=stats)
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
