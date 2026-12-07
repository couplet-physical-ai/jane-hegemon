"""R2-AS1 rev 2 + R2-AS1-A1 rev 2 compiler-exact reproducible pre-freeze nonsealed draw tool (Rev 3).

Draws fresh, eligible, unused nonsealed evaluation layout keys (pages, offsets, `dynamics.split_bases`,
`seeds.dev_base`, `seeds.guard_base`) for a prospective lineage exam from:
  - A frozen preregistered RNG seed (default: full SHA-256 of `motions/R2-AS1-A1.md` rev 2 =
    `796bfdf3d808b87066c333e610a7f1cf9befc8772d91348db481ff0d674da7b8`; zero degrees of freedom;
    explicitly NOT the Vault's secret sealed nonce).
  - An immutable public source exam template (e.g. `pack/exams/lineage-13.json`) whose tasks,
    conditions, profiles, weights, reps, regression scenarios, AND graduated static `train`
    curriculum (all 352 graduated static train cells + all 9 D90 repair choices across 5 packages)
    are preserved 100% byte-for-byte unchanged (Gate 7 overseer ruling).
  - The global TYPED exclusion inventory keyed by the instrument's own key (Gate 7 / R2-AS1-A1 rev 2):
      * Raw integer for P4a cells ONLY (package-tagged rows NEVER enter P4a exclusions).
      * `(task, seed)` for every package task (first-time, graduated, dynamics + derived attempt
        seeds `seed * 8 + 0..4`).
      * Pilot, calibration, smoke, and reserved pages enter under their typed key (including
        `(T1350, 960000)`, `(T1350, 940911)` + `7527288..7527292`, AS2 `splits.json`, FA3
        `transfer_panel.json`, `l14-prep/`, and R2-FA2-B practice train page).
      * Preserved static `train` cells are protected as exclusions for EVERY evaluation partition
        (strict train-vs-eval disjointness); historic `train -> train` reuse is permitted ONLY for
        preserved static train and is labelled separately (never counted as newly drawn evaluation).
      * Cross-task numeric equality (same integer on a DIFFERENT task, in either direction) is
        reported as an informational count only.
      * A complete numeric Vault avoid union (all used/reserved/keyed-only/derived/prospective
        partitions) is exported separately as count + SHA-256 outside Vault authority.

Rev 3 hard invariants (Astra Gate 7 #1/#2/#3 + Fable #1/#2/#3/#4/#8 + Overseer Probe Condition):
  1. Preserved static train curriculum: `graduated.tasks[tid].pages["train"]`, `offsets["train"]`,
     and `train_repair` (all 9 D90 repairs across 5 packages, 352 cells) are preserved byte-for-byte
     unchanged from `source_exam`. Separate voted T1450 practice stays untouched.
  2. Full-role receipt includes the 176 graduated `dev-on` uses explicitly alongside `dev-off`,
     `guard`, and separately-labelled `graduated_train_preserved_reused_cells`.
  3. True round-trip compiler equivalence (Fable #1): during the draw loop, records the EXACT cells
     returned by each `rng.choice` candidate directly (`chosen_inv`), writes `prospective`, then
     recompiles via stock `SC.ft_new` + `SC.exam_seeds` + stock compilers (`recompiled_inv`), and
     asserts exact per-`(role, split, task)` set equality between `chosen_inv` and `recompiled_inv`!
  4. Strict `--dry-count` (alias `--preflight`) count-and-hash-only snapshot mode:
       - NEVER constructs `random.Random` (zero sampling, zero output layouts).
       - Verifies every expected inventory source is readable & semantically non-empty (fails closed
         on semantically empty reserved docs, unrecognized/empty exclusion dicts, missing pilots).
       - Records `tentative_probe` (Fable's disclosed probe input hashes) next to final input hashes
         and REFUSES (non-zero exit) if `combined_sha256` equals the probe's `combined_sha256`.
       - Emits algorithm/source SHA-256, template SHA-256, inventory SHA-256, nonce SHA-256,
         per-role/split eligible candidate counts (public: counts + hashes ONLY, zero task names),
         and optional read-only Vault IAM policy check (Fable #8).
  5. Immutable one-shot `--execute --preflight-receipt <path>`:
       - Re-verifies EVERY source/algorithm/template/inventory/nonce SHA-256 against the dry receipt
         (refuses ANY drift), refuses `tentative_probe` match, refuses ANY alternative RNG seed
         without explicit `--allow-test-rng-seed`, and REFUSES to overwrite any existing output file!
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import random
from pathlib import Path

from stage import dyncells as DC
from stage import exam as X
from stage import firsttime as FT
from stage import round as R
from stage import seedcheck as SC

STRIDE = 20
NON_D41_MAX = 15   # offsets +0..+15 are usable; +16..+19 are D41 smoke/test reserved
DEFAULT_RNG_SEED = "796bfdf3d808b87066c333e610a7f1cf9befc8772d91348db481ff0d674da7b8"

PREREG_TRAIN_RULING_NOTE = (
    "Static train curriculum preserved unchanged from L13 including 9 D90 repairs across 5 packages "
    "(352 cells); freshness enforced on evaluation dev/guard and sealed dynamics only, strictly "
    "disjoint from train (separate voted T1450 practice untouched)."
)

# Overseer condition on Fable's disclosed 2026-12-04 21:50Z probe (`/data/jane-hegemon/council/reviews/gate67-fable.md`):
# Dry receipt MUST record these exact probe input hashes alongside final input hashes and REFUSE if
# the final combined hash equals `TENTATIVE_PROBE["combined_sha256"]`.
TENTATIVE_PROBE = {
    "source_exam_sha256": "3205824589561bbae4a4123db57a726659dfed0b38d42df146a48773325056ab",
    "exclusions_sha256": "7b3dda5072010e39a4f2f11f1f7679aadcf61c5358bcaaf4e8e31d488b1a1431",
    "combined_sha256": "e014d456501c94c5525f47a11343456d1103ac7734a077b3b49a659b20768b81",
}


def canonical_bytes(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def algorithm_source_hashes() -> dict[str, str]:
    """Full SHA-256 digests of the draw & compiler source files bound into the dry preflight receipt."""
    stage_dir = Path(__file__).resolve().parent
    files = ("nonsealed_draw.py", "seedcheck.py", "dyncells.py", "firsttime.py", "exam.py", "round.py")
    out: dict[str, str] = {}
    for name in files:
        p = stage_dir / name
        if not p.is_file():
            raise FileNotFoundError(f"missing required algorithm source file {p}")
        out[f"stage/{name}"] = sha256_bytes(p.read_bytes())
    return out


def algorithm_digest_sha256(src_hashes: dict[str, str] | None = None) -> str:
    return sha256_bytes(canonical_bytes(src_hashes if src_hashes is not None else algorithm_source_hashes()))


def compute_exclusions_sha256(p4a_excl: set[int], task_excl: set[tuple[str, int]]) -> str:
    return sha256_bytes(canonical_bytes({
        "p4a": sorted(p4a_excl),
        "tasks": sorted([t, s] for t, s in task_excl),
    }))


def compute_combined_sha256(rng_seed: str, source_exam_sha256: str, exclusions_sha256: str) -> str:
    return sha256_bytes(f"{rng_seed}|{source_exam_sha256}|{exclusions_sha256}".encode())


def load_exclusions(path: Path) -> tuple[set[int], set[tuple[str, int]]]:
    """Load TYPED P4a raw-int exclusions and `(task, seed)` package-task exclusions from a JSON file.
    Fails closed (raises ValueError) on unrecognized/empty exclusion dictionaries or files with 0 rows
    (NEVER silently falls back to the tiny built-in global defaults!)."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"{p}: exclusion file does not exist (fail-closed)")
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise ValueError(f"{p}: unreadable/invalid JSON exclusion file: {e}") from e

    loaded_p4a: set[int] = set()
    loaded_tasks: set[tuple[str, int]] = set()
    recognized_key = False

    if isinstance(raw, list):
        recognized_key = True
        for x in raw:
            if isinstance(x, bool) or not isinstance(x, int):
                raise ValueError(f"{p}: non-integer element {x!r} in exclusion list")
            loaded_p4a.add(x)
    elif isinstance(raw, dict):
        if isinstance(raw.get("union"), list):
            recognized_key = True
            loaded_p4a.update(int(x) for x in raw["union"])
        if isinstance(raw.get("p4a_seeds"), list):
            recognized_key = True
            loaded_p4a.update(int(x) for x in raw["p4a_seeds"])
        if isinstance(raw.get("seeds"), list):
            recognized_key = True
            loaded_p4a.update(int(x) for x in raw["seeds"])
        if isinstance(raw.get("task_seeds"), list):
            recognized_key = True
            for item in raw["task_seeds"]:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    loaded_tasks.add((str(item[0]), int(item[1])))
        if isinstance(raw.get("tasks"), dict):
            recognized_key = True
            for tid, vals in raw["tasks"].items():
                if not isinstance(vals, list):
                    raise ValueError(f"{p}: tasks[{tid!r}] must be a list of integers")
                for s in vals:
                    loaded_tasks.add((str(tid), int(s)))
        ft_block = raw.get("first_time")
        if isinstance(ft_block, dict) and isinstance(ft_block.get("sources"), dict):
            recognized_key = True
            for src_val in ft_block["sources"].values():
                if isinstance(src_val, dict) and isinstance(src_val.get("keys"), list):
                    for key_str in src_val["keys"]:
                        if isinstance(key_str, str) and ":" in key_str:
                            tid, seed_s = key_str.split(":", 1)
                            loaded_tasks.add((tid, int(seed_s)))
        if not recognized_key:
            raise ValueError(
                f"{p}: unrecognized exclusion dictionary schema (keys={sorted(raw.keys())}); "
                "refusing silent fallback to built-in defaults (fail-closed)"
            )
    else:
        raise ValueError(f"{p}: unsupported exclusion format ({type(raw).__name__})")

    if not loaded_p4a and not loaded_tasks:
        raise ValueError(f"{p}: exclusion file is semantically empty (0 P4a seeds and 0 task pairs; fail-closed)")

    p4a = loaded_p4a | set(SC.GLOBAL_REQUIRED_EXCLUSIONS)
    tasks = loaded_tasks | set(SC.GLOBAL_REQUIRED_TASK_EXCLUSIONS)
    return p4a, tasks


def collect_root_typed_inventory(
    root: Path,
    source_exam: dict,
    lineage: int,
    *,
    repo: Path | None = None,
    cache_dir: Path | None = None,
    reserved_seed_files: list[str] | None = None,
) -> dict:
    """Collect the complete TYPED historical inventory from `root` + earlier exams + pilots + reserved files
    WITHOUT instantiating any RNG or sampling anything. Fails closed if any expected inventory source is
    missing, unreadable, invalid JSON, or semantically empty (0 rows)."""
    root = Path(root)
    repo = Path(repo) if repo else SC.REPO
    problems: list[str] = []
    source_file_hashes: dict[str, dict] = {}

    p4a_excl: set[int] = set(SC.GLOBAL_REQUIRED_EXCLUSIONS)
    task_excl: set[tuple[str, int]] = set(SC.GLOBAL_REQUIRED_TASK_EXCLUSIONS)
    raw_numeric_all: set[int] = set(SC.GLOBAL_REQUIRED_EXCLUSIONS)

    # 1. Earlier exams (1 .. lineage-1)
    earlier = SC.earlier_exams(repo, int(lineage))
    if not earlier:
        problems.append(f"no earlier exams found in {repo} for lineage {lineage} (fail-closed)")
    for label, ep in earlier:
        raw_bytes = ep.read_bytes()
        ee = json.loads(raw_bytes)
        es = SC.exam_seeds(ee)
        ft = SC.ft_new(ee)
        p4a_cnt = 0
        task_cnt = 0
        for v in es.values():
            p4a_excl |= v
            raw_numeric_all |= v
            p4a_cnt += len(v)
        for pairs in ft.values():
            task_excl |= pairs
            raw_numeric_all |= {s for _, s in pairs}
            task_cnt += len(pairs)
        source_file_hashes[f"exam/{label}"] = {
            "path": str(ep),
            "sha256": sha256_bytes(raw_bytes),
            "p4a_count": p4a_cnt,
            "task_count": task_cnt,
        }

    # 2. Repo sim/parity seeds
    parity = SC.repo_parity_seeds(repo)
    p4a_excl |= parity
    raw_numeric_all |= parity
    source_file_hashes["repo/sim-parity"] = {
        "sha256": sha256_bytes(canonical_bytes(sorted(parity))),
        "p4a_count": len(parity),
        "task_count": 0,
    }

    # 3. Scanned run-like dirs under root (including closed runs/lineage-13, pilots, l14-prep, etc.)
    stats: dict = {}
    scans = SC.scan_sources(root, int(lineage), cache_dir, stats)
    p4a_tid = str(source_exam.get("task") or "P4a")
    for name, sc in sorted(scans.items()):
        # Gate 7 #3 (Rev 3.2): conservative raw-number P4a rule (stock lineages 1-13 & R2-AS1-A1 item 1):
        # EVERY number the scan found in a source (`sc.seeds | {s for _, s in sc.tasks}`) is a P4a exclusion
        # so no P4a or untagged occurrence in a multi-file mixed source can ever be dropped by subtraction;
        # package targets remain keyed by `(task, seed)` (`t != p4a_tid`). No cache format change.
        pkg_tasks = {(t, s) for t, s in sc.tasks if t != p4a_tid}
        p4a_only = sc.seeds | {s for _, s in sc.tasks}
        p4a_excl |= p4a_only
        task_excl |= pkg_tasks
        raw_numeric_all |= p4a_only
        source_file_hashes[f"scan/{name}"] = {
            "sha256": sha256_bytes(canonical_bytes({
                "p4a": sorted(p4a_only),
                "tasks": sorted([t, s] for t, s in pkg_tasks),
            })),
            "p4a_count": len(p4a_only),
            "task_count": len(pkg_tasks),
            "cached": sc.cached,
        }

    # 4. Sealed validation runs (counts + digest inside custody; never export raw seeds publicly)
    all_tids: set[str] = (
        set(FT.graduated_tids(source_exam))
        | set(FT.dev_tids(source_exam))
        | set((DC.block(source_exam) or {}).get("tasks") or ())
    )
    val_map = SC.validation_seeds(root, all_tids)
    for sname, spairs in sorted(val_map.items()):
        task_excl |= spairs
        raw_numeric_all |= {s for _, s in spairs}
        source_file_hashes[sname] = {
            "custody": "sealed-counts-and-digest-only",
            "sha256": sha256_bytes(canonical_bytes(sorted([t, s] for t, s in spairs))),
            "p4a_count": 0,
            "task_count": len(spairs),
        }

    # 5. Required pilot manifests (fail-closed if missing, unreadable, or semantically empty)
    pilot_p4a, pilot_tasks, pilot_probs = SC.pilot_inventory_seeds(root, require_present=True)
    problems.extend(pilot_probs)
    for rel in SC.PILOT_INVENTORY_FILES:
        pp = root / rel
        if pp.is_file():
            ps = pilot_p4a.get(rel, set())
            ts = pilot_tasks.get(rel, set())
            p4a_excl |= ps
            task_excl |= ts
            raw_numeric_all |= ps | {s for _, s in ts}
            source_file_hashes[f"pilot/{rel}"] = {
                "path": str(pp),
                "sha256": sha256_bytes(pp.read_bytes()),
                "p4a_count": len(ps),
                "task_count": len(ts),
            }

    # 6. Declared reserved_seed_files (from source_exam + explicit CLI list); fail-closed on empty/0-row docs!
    res_list = list(source_exam.get("reserved_seed_files") or ()) + list(reserved_seed_files or ())
    seen_res: set[str] = set()
    for extra_p in res_list:
        ep = Path(extra_p)
        if not ep.is_absolute():
            ep = root / ep
        key_str = str(ep.resolve()) if ep.exists() else str(ep)
        if key_str in seen_res:
            continue
        seen_res.add(key_str)
        p4a_r, task_r, err_msg = SC._load_reserved_seed_file(ep)
        if err_msg is not None:
            problems.append(err_msg)
            continue
        p4a_excl |= p4a_r
        task_excl |= task_r
        raw_numeric_all |= p4a_r | {s for _, s in task_r}
        source_file_hashes[f"reserved/{ep.name}"] = {
            "path": str(ep),
            "sha256": sha256_bytes(ep.read_bytes()),
            "p4a_count": len(p4a_r),
            "task_count": len(task_r),
        }

    if problems:
        raise ValueError("inventory preflight failed closed: " + "; ".join(problems))

    # Complete numeric avoid union for sealed Vault draw (counts + SHA-256 only outside Vault authority)
    dyn_attempts_hist = SC._dyn_attempt_seeds({s for t, s in task_excl if t == "T1350" and s < 1000000})
    vault_avoid_numeric = raw_numeric_all | {s for _, s in task_excl} | dyn_attempts_hist

    return {
        "p4a_excl": p4a_excl,
        "task_excl": task_excl,
        "vault_avoid_numeric": vault_avoid_numeric,
        "exclusions_sha256": compute_exclusions_sha256(p4a_excl, task_excl),
        "vault_avoid_sha256": sha256_bytes(canonical_bytes(sorted(vault_avoid_numeric))),
        "source_file_hashes": source_file_hashes,
        "scan_stats": stats,
    }


def _compiler_check_seeds(seeds: list[int], split: str) -> bool:
    for s in seeds:
        try:
            X.check_seed(int(s), split)
        except X.Refused:
            return False
        if int(s) % STRIDE > NON_D41_MAX:
            return False
    return True


def _p4a_max_dev_reps(exam: dict) -> int:
    scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
    dev_reps = max((R.dev_reps_of(s, exam) for s in scen), default=int(exam["reps"]))
    dev_on_max = max((int(r) + 1 for r in (exam.get("dev_on_reps") or [0])), default=1)
    return max(dev_reps, dev_on_max)


def _p4a_candidates(exam: dict, split: str, taken_p4a: set[int]
                    ) -> list[tuple[int, int, int, list[int], list[tuple[str, int, int]], list[tuple[str, int, int]]]]:
    """Enumerate ALL compiler-legal `(base, off_lo, off_hi, seeds, primary_cells, dev_on_cells)` placements
    for P4a on `split`, derived strictly from `stage/exam.py` SPLITS + SPLIT_PAGES and compiled via `stage/round.py`."""
    sch = exam.get("seed_scheme") or {}
    stride = int(sch.get("stride", STRIDE))
    if split == "dev":
        n_reps = _p4a_max_dev_reps(exam)
        scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
    elif split == "guard":
        n_reps = int(exam["reps"])
        scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam.get("guard_profiles", exam["profiles"])]
    else:
        raise ValueError(f"unsupported P4a split {split!r}")

    out: list[tuple[int, int, int, list[int], list[tuple[str, int, int]], list[tuple[str, int, int]]]] = []
    probe = copy.deepcopy(exam)
    orig_seeds = dict(probe.get("seeds") or {})
    orig_owned = dict(sch.get("owned") or {})
    for lo, hi in [X.SPLITS[split], *X.SPLIT_PAGES.get(split, ())]:
        first = int(lo) if int(lo) % stride == 0 else int(lo) + (stride - int(lo) % stride)
        for block_start in range(first, int(hi) + 1, stride):
            for off0 in range(0, NON_D41_MAX - n_reps + 2):
                off_hi = off0 + n_reps - 1
                if off_hi > NON_D41_MAX or off_hi >= stride:
                    continue
                base = block_start + off0
                probe["seeds"] = {**orig_seeds, f"{split}_base": base}
                if sch.get("kind") == "per-cell":
                    probe["seed_scheme"] = {**sch, "owned": {**orig_owned, split: [off0, off_hi]}}
                try:
                    if split == "dev":
                        off_raw = R.dev_off_cells(scen, int(probe["reps"]), probe)
                        on_raw = R.cells_for("dev", scen, list(probe.get("dev_on_reps", [0])), probe)
                        primary = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in off_raw]
                        dev_on = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in on_raw]
                        seeds = sorted({s for _, _, s in primary} | {s for _, _, s in dev_on})
                    else:
                        g_raw = R.cells_for("guard", scen, list(range(int(probe["reps"]))), probe)
                        primary = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in g_raw]
                        dev_on = []
                        seeds = sorted({s for _, _, s in primary})
                except (ValueError, X.Refused):
                    continue
                if not seeds or not _compiler_check_seeds(seeds, split):
                    continue
                if any(s in taken_p4a for s in seeds):
                    continue
                out.append((base, off0, off_hi, seeds, primary, dev_on))
    return out


def _dynamics_candidates(
    exam: dict,
    split: str,
    taken_tasks: set[tuple[str, int]],
    tasks_root: Path | None = None,
) -> list[tuple[int, list[tuple[str, int, int]]]]:
    """Enumerate ALL compiler-legal `dynamics.split_bases[split]` placements derived strictly from
    `stage/exam.py` SPLITS + SPLIT_PAGES and compiled via `stage/dyncells.py` (`DC.cells` /
    `DC.split_cells`), including derived attempt seeds `seed * 8 + 0..4`."""
    if split == "dev":
        scens = DC.scenarios(exam, tasks_root=tasks_root)
    elif split == "guard":
        scens = DC.guard_scenarios(exam)
    else:
        raise ValueError(f"unsupported dynamics split {split!r}")
    if not scens:
        return []

    out: list[tuple[int, list[tuple[str, int, int]]]] = []
    probe = copy.deepcopy(exam)
    orig_sb = dict((probe.get("dynamics") or {}).get("split_bases") or {})
    for lo, hi in [X.SPLITS[split], *X.SPLIT_PAGES.get(split, ())]:
        first = int(lo) if int(lo) % STRIDE == 0 else int(lo) + (STRIDE - int(lo) % STRIDE)
        for cand_base in range(first, int(hi) + 1, STRIDE):
            probe["dynamics"]["split_bases"] = {**orig_sb, split: cand_base}
            try:
                if split == "dev":
                    cell_tuples = DC.cells(probe, tasks_root=tasks_root)
                else:
                    raw_cells = DC.split_cells(
                        probe, "guard", scens, list(range(int(probe["reps"]))), tasks_root=tasks_root
                    )
                    cell_tuples = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in raw_cells]
            except (ValueError, X.Refused):
                continue
            if not cell_tuples:
                continue
            seeds = [s for _, _, s in cell_tuples]
            if not _compiler_check_seeds(seeds, split):
                continue
            collision = False
            for sc, _r, s in cell_tuples:
                tid = sc.split("/", 1)[0]
                if (tid, s) in taken_tasks or any((tid, s * 8 + k) in taken_tasks for k in range(5)):
                    collision = True
                    break
            if not collision:
                out.append((cand_base, cell_tuples))
    return out


def _graduated_task_candidates(
    exam: dict,
    tid: str,
    split: str,
    taken_tasks: set[tuple[str, int]],
) -> list[tuple[int, int, int, list[dict], list[dict]]]:
    """Enumerate ALL compiler-legal `(page, off_lo, off_hi, primary_cells, dev_on_cells)` placements for
    graduated task `tid` on evaluation `split` (`dev` or `guard` ONLY; `train` is preserved unchanged
    per Gate 7 overseer ruling!). Derived strictly from `FT.max_page(spec, split)` and offsets `0..15`,
    compiled via `FT.graduated_cells` / `FT.seed_of`."""
    spec = exam["graduated"]["tasks"][tid]
    if split == "dev":
        profs = spec["profiles"]
        dr = exam.get("dev_reps") or {}
        n_reps = int(dr.get("default") or exam["reps"])
        reps_of = lambda _s: n_reps  # noqa: E731
        dev_on_idx = [int(r) for r in (exam.get("dev_on_reps") or [0])]
    elif split == "guard":
        profs = ["reg"] if "reg" in spec["profiles"] else spec["profiles"][:1]
        n_reps = int(exam["reps"])
        reps_of = lambda _s: n_reps  # noqa: E731
        dev_on_idx = []
    else:
        raise ValueError(f"graduated redraw only applies to evaluation splits dev/guard (got {split!r}); train is preserved unchanged")

    scens = [f"{tid}/{c}/{p}" for c in spec["conditions"] for p in profs]
    mp = FT.max_page(spec, split)
    out: list[tuple[int, int, int, list[dict], list[dict]]] = []
    probe = copy.deepcopy(exam)
    pspec = probe["graduated"]["tasks"][tid]
    orig_pages = dict(pspec.get("pages") or {})
    orig_offsets = dict(pspec.get("offsets") or {})
    for page in range(0, mp + 1):
        for off0 in range(0, NON_D41_MAX - n_reps + 2):
            off_hi = off0 + n_reps - 1
            if off_hi > NON_D41_MAX:
                continue
            pspec["pages"] = {**orig_pages, split: page}
            pspec["offsets"] = {**orig_offsets, split: [off0, off_hi]}
            try:
                cells = FT.graduated_cells(probe, split, scens, reps_of)
            except (FT.FirstTimeError, ValueError):
                continue
            seeds = [int(c["seed"]) for c in cells]
            if not seeds or not _compiler_check_seeds(seeds, split):
                continue
            if any((tid, s) in taken_tasks for s in seeds):
                continue
            dev_on_cells = [c for c in cells if int(c["rep"]) in dev_on_idx] if split == "dev" else []
            out.append((page, off0, off_hi, cells, dev_on_cells))
    return out


def _first_time_task_candidates(
    exam: dict,
    tid: str,
    taken_tasks: set[tuple[str, int]],
) -> list[tuple[int, list[dict], list[dict]]]:
    """Enumerate ALL compiler-legal `page` placements for first-time dev task `tid`, derived
    strictly from `FT.max_page(spec, 'dev')` and compiled via `FT.dev_off_cells` / `FT.dev_on_cells`."""
    spec = exam["first_time"]["tasks"][tid]
    mp = FT.max_page(spec, "dev")
    out: list[tuple[int, list[dict], list[dict]]] = []
    for page in range(0, mp + 1):
        probe = copy.deepcopy(exam)
        pspec = probe["first_time"]["tasks"][tid]
        pages = dict(pspec.get("pages") or {})
        pages["dev"] = page
        pspec["pages"] = pages
        try:
            probe_single = copy.deepcopy(probe)
            probe_single["first_time"]["dev"] = [tid]
            off_cells = FT.dev_off_cells(probe_single)
            on_cells = FT.dev_on_cells(probe_single)
        except (FT.FirstTimeError, ValueError):
            continue
        seeds = sorted({int(c["seed"]) for c in off_cells} | {int(c["seed"]) for c in on_cells})
        if not seeds or not _compiler_check_seeds(seeds, "dev"):
            continue
        if any((tid, s) in taken_tasks for s in seeds):
            continue
        out.append((page, off_cells, on_cells))
    return out


def compile_exam_inventory(exam: dict, tasks_root: Path | None = None) -> dict:
    """Compile EVERY nonsealed `(role, split, scenario, rep, seed)` cell directly from the stock
    exam compilers (`stage/round.py`, `stage/dyncells.py`, `stage/firsttime.py`, `stage/seedcheck.py`),
    including the 176 graduated `dev-on` uses explicitly."""
    p4a_dev_scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]]
    p4a_guard_scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam.get("guard_profiles", exam["profiles"])]

    p4a_dev_off = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in R.dev_off_cells(p4a_dev_scen, int(exam["reps"]), exam)]
    p4a_dev_on = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in R.cells_for("dev", p4a_dev_scen, list(exam.get("dev_on_reps", [0])), exam)]
    p4a_guard = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in R.cells_for("guard", p4a_guard_scen, list(range(int(exam["reps"]))), exam)]

    dyn_dev: list[tuple[str, int, int]] = []
    dyn_guard: list[tuple[str, int, int]] = []
    if DC.on(exam):
        dyn_dev = [(sc, int(r), int(s)) for sc, r, s in DC.cells(exam, tasks_root=tasks_root)]
        gs = DC.guard_scenarios(exam)
        if gs:
            dyn_guard = [(c["scenario"], int(c["rep"]), int(c["seed"]))
                         for c in DC.split_cells(exam, "guard", gs, list(range(int(exam["reps"]))), tasks_root=tasks_root)]

    grad_dev: list[tuple[str, int, int]] = []
    grad_dev_on: list[tuple[str, int, int]] = []
    grad_guard: list[tuple[str, int, int]] = []
    grad_train: list[tuple[str, int, int]] = []
    if FT.graduated_tids(exam):
        dr = exam.get("dev_reps") or {}
        g_reps = int(dr.get("default") or exam["reps"])
        g_scens = FT.graduated_scenarios(exam)
        dev_on_idx = [int(r) for r in (exam.get("dev_on_reps") or [0])]
        g_dev_cells = FT.graduated_cells(exam, "dev", g_scens, lambda _s: g_reps)
        grad_dev = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in g_dev_cells]
        grad_dev_on = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in g_dev_cells if int(c["rep"]) in dev_on_idx]
        grad_guard = [(c["scenario"], int(c["rep"]), int(c["seed"]))
                      for c in FT.graduated_cells(exam, "guard", FT.graduated_scenarios(exam, "guard"), lambda _s: int(exam["reps"]))]
        t_reps = int((exam.get("seeds") or {}).get("train_reps") or 0)
        if t_reps > 0:
            grad_train = [(c["scenario"], int(c["rep"]), int(c["seed"]))
                          for c in FT.graduated_cells(exam, "train", g_scens, lambda _s: t_reps)]

    ft_dev_off: list[tuple[str, int, int]] = []
    ft_dev_on: list[tuple[str, int, int]] = []
    if FT.frozen(exam):
        ft_dev_off = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in FT.dev_off_cells(exam)]
        ft_dev_on = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in FT.dev_on_cells(exam)]

    return {
        "p4a": {"dev-off": p4a_dev_off, "dev-on": p4a_dev_on, "guard": p4a_guard},
        "dynamics": {"dev": dyn_dev, "guard": dyn_guard},
        "graduated": {"dev": grad_dev, "dev-on": grad_dev_on, "guard": grad_guard, "train": grad_train},
        "first_time": {"dev-off": ft_dev_off, "dev-on": ft_dev_on},
    }


def _assert_source_parity(source_exam: dict, prospective_exam: dict) -> None:
    """Assert that the prospective exam preserved tasks, conditions, profiles, guard_profiles, reps,
    dev_reps, dev_on_reps, objective, dynamics/graduated/first_time task metadata, AND ALL graduated
    static train placements (`pages.train`, `offsets.train`, `train_repair`) verbatim from `source_exam`."""
    for key in ("task", "conditions", "profiles", "guard_profiles", "reps", "dev_reps", "dev_on_reps", "objective"):
        if source_exam.get(key) != prospective_exam.get(key):
            raise ValueError(f"source exam parity mismatch on {key!r}")
    if (source_exam.get("dynamics") or {}).get("tasks") != (prospective_exam.get("dynamics") or {}).get("tasks"):
        raise ValueError("source exam parity mismatch on dynamics.tasks")
    if (source_exam.get("dynamics") or {}).get("reps") != (prospective_exam.get("dynamics") or {}).get("reps"):
        raise ValueError("source exam parity mismatch on dynamics.reps")
    if (source_exam.get("dynamics") or {}).get("plan") != (prospective_exam.get("dynamics") or {}).get("plan"):
        raise ValueError("source exam parity mismatch on dynamics.plan")
    if (source_exam.get("dynamics") or {}).get("regression") != (prospective_exam.get("dynamics") or {}).get("regression"):
        raise ValueError("source exam parity mismatch on dynamics.regression")
    src_g = (source_exam.get("graduated") or {}).get("tasks") or {}
    dst_g = (prospective_exam.get("graduated") or {}).get("tasks") or {}
    if sorted(src_g) != sorted(dst_g):
        raise ValueError("source exam parity mismatch on graduated.tasks keys")
    for tid in src_g:
        for k in ("conditions", "profiles", "backend", "family", "task_type", "train_repair"):
            if src_g[tid].get(k) != dst_g[tid].get(k):
                raise ValueError(f"source exam parity mismatch on graduated.tasks.{tid}.{k}")
        if (src_g[tid].get("pages") or {}).get("train") != (dst_g[tid].get("pages") or {}).get("train"):
            raise ValueError(f"static train preservation violation on graduated.tasks.{tid}.pages.train")
        if (src_g[tid].get("offsets") or {}).get("train") != (dst_g[tid].get("offsets") or {}).get("train"):
            raise ValueError(f"static train preservation violation on graduated.tasks.{tid}.offsets.train")
    src_f = source_exam.get("first_time") or {}
    dst_f = prospective_exam.get("first_time") or {}
    if src_f.get("dev") != dst_f.get("dev") or src_f.get("reps") != dst_f.get("reps") or src_f.get("plan") != dst_f.get("plan"):
        raise ValueError("source exam parity mismatch on first_time dev/reps/plan")
    for tid in (src_f.get("dev") or ()):
        for k in ("conditions", "profiles", "backend", "family", "task_type"):
            if (src_f.get("tasks") or {}).get(tid, {}).get(k) != (dst_f.get("tasks") or {}).get(tid, {}).get(k):
                raise ValueError(f"source exam parity mismatch on first_time.tasks.{tid}.{k}")


def _by_task(cells: list[tuple[str, int, int]]) -> dict[str, set[tuple[str, int, int]]]:
    out: dict[str, set[tuple[str, int, int]]] = {}
    for sc, r, s in cells:
        tid = sc.split("/", 1)[0]
        out.setdefault(tid, set()).add((sc, int(r), int(s)))
    return out


def verify_roundtrip_equivalence(
    source_exam: dict,
    prospective_exam: dict,
    chosen_inventory: dict,
    p4a_excl: set[int],
    task_excl: set[tuple[str, int]],
    tasks_root: Path | None = None,
) -> dict:
    """TRUE round-trip compiler equivalence verification (Fable #1 + Astra Gate 7):
    Compares the EXACT cells directly returned by each `rng.choice` placement during the draw loop
    (`chosen_inventory`) against a fresh recompile of `prospective_exam` via stock `SC.exam_seeds`,
    `SC.ft_new`, `DC.cells`, `DC.split_cells`, `FT.graduated_cells`, `FT.dev_off_cells`, `FT.dev_on_cells`.
    Asserts:
      1. Task/condition/profile/reps/weights + preserved static train (all 352 cells + 9 D90 repairs)
         parity against immutable `source_exam`.
      2. Exact per-`(role, split, task)` cell set equality between `chosen_inventory` (from `rng.choice`)
         and `recompiled` (from stock compilers).
      3. Exact equality against `SC.exam_seeds(prospective_exam)` and `SC.ft_new(prospective_exam)`.
      4. Dev-on subset of dev-off pairing (for P4a, graduated, and first-time), dev/guard disjointness,
         strict train-vs-eval disjointness, zero D41 violations, and zero evaluation exclusion collisions
         (including dynamics derived attempt seeds `seed*8 + 0..4`)."""
    _assert_source_parity(source_exam, prospective_exam)

    recompiled = compile_exam_inventory(prospective_exam, tasks_root=tasks_root)
    for role in ("p4a", "dynamics", "graduated", "first_time"):
        for split_key, exp_cells in chosen_inventory[role].items():
            got_cells = recompiled[role][split_key]
            exp_by_task = _by_task(exp_cells)
            got_by_task = _by_task(got_cells)
            if set(exp_by_task) != set(got_by_task):
                raise RuntimeError(
                    f"round-trip compiler task-set mismatch on {role}/{split_key}: "
                    f"chosen tasks={sorted(exp_by_task)} != recompiled tasks={sorted(got_by_task)}"
                )
            for tid in sorted(exp_by_task):
                if exp_by_task[tid] != got_by_task[tid]:
                    raise RuntimeError(
                        f"round-trip compiler cell mismatch on {role}/{split_key}/{tid}: "
                        f"chosen {len(exp_by_task[tid])} cells != recompiled {len(got_by_task[tid])} cells"
                    )

    # Verify static graduated train cells are byte-for-byte identical to source_exam
    src_inv = compile_exam_inventory(source_exam, tasks_root=tasks_root)
    if sorted(recompiled["graduated"]["train"]) != sorted(src_inv["graduated"]["train"]):
        raise RuntimeError(
            f"preserved graduated train mismatch against source_exam: "
            f"{len(recompiled['graduated']['train'])} vs {len(src_inv['graduated']['train'])}"
        )

    # Cross-check directly against stock `stage/seedcheck.py` `exam_seeds`
    sc_p4a = SC.exam_seeds(prospective_exam)
    for key in ("dev-off", "dev-on", "guard"):
        inv_seeds = {s for _, _, s in recompiled["p4a"][key]}
        if sc_p4a[key] != inv_seeds:
            raise RuntimeError(f"SC.exam_seeds mismatch on P4a {key}: {len(sc_p4a[key])} vs {len(inv_seeds)}")
    if not (sc_p4a["dev-on"] <= sc_p4a["dev-off"]):
        raise RuntimeError("P4a dev-on seeds are not a subset of dev-off seeds (pairing violation)")
    if sc_p4a["dev-off"] & sc_p4a["guard"]:
        raise RuntimeError("P4a dev-off and guard share seeds")

    # Cross-check against stock `SC.ft_new`
    if tasks_root is None:
        sc_ft = SC.ft_new(prospective_exam)
        if FT.frozen(prospective_exam):
            if sc_ft.get("first-time dev-off") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["first_time"]["dev-off"]}:
                raise RuntimeError("SC.ft_new mismatch on first-time dev-off")
            if sc_ft.get("first-time dev-on") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["first_time"]["dev-on"]}:
                raise RuntimeError("SC.ft_new mismatch on first-time dev-on")
        if FT.graduated_tids(prospective_exam):
            if sc_ft.get("graduated dev") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["graduated"]["dev"]}:
                raise RuntimeError("SC.ft_new mismatch on graduated dev")
            if sc_ft.get("graduated guard") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["graduated"]["guard"]}:
                raise RuntimeError("SC.ft_new mismatch on graduated guard")
            if recompiled["graduated"]["train"]:
                if sc_ft.get("graduated train") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["graduated"]["train"]}:
                    raise RuntimeError("SC.ft_new mismatch on graduated train")
        if DC.on(prospective_exam):
            if sc_ft.get("dynamics dev") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["dynamics"]["dev"]}:
                raise RuntimeError("SC.ft_new mismatch on dynamics dev")
            if recompiled["dynamics"]["guard"]:
                if sc_ft.get("dynamics guard") != {(sc.split("/", 1)[0], s) for sc, _, s in recompiled["dynamics"]["guard"]}:
                    raise RuntimeError("SC.ft_new mismatch on dynamics guard")

    # Verify zero collisions with exclusions on EVALUATION splits (raw int for P4a; (task, seed) + attempts for packages)
    all_p4a = sc_p4a["dev-off"] | sc_p4a["dev-on"] | sc_p4a["guard"]
    if all_p4a & p4a_excl:
        raise RuntimeError(f"P4a collision with exclusions: {len(all_p4a & p4a_excl)} seed(s)")

    eval_task_pairs: set[tuple[str, int]] = set()
    dyn_attempt_pairs: set[tuple[str, int]] = set()
    train_task_pairs: set[tuple[str, int]] = set()
    for role in ("dynamics", "graduated", "first_time"):
        for split_key, cells in recompiled[role].items():
            for sc, _r, s in cells:
                tid = sc.split("/", 1)[0]
                if role == "graduated" and split_key == "train":
                    train_task_pairs.add((tid, s))
                    continue
                eval_task_pairs.add((tid, s))
                if role == "dynamics":
                    for k in range(5):
                        dyn_attempt_pairs.add((tid, s * 8 + k))
    if (eval_task_pairs | dyn_attempt_pairs) & task_excl:
        raise RuntimeError(
            f"package task evaluation collision with exclusions: {len((eval_task_pairs | dyn_attempt_pairs) & task_excl)} pair(s)"
        )
    # Strict train-vs-eval disjointness (zero train `(task, seed)` may equal ANY eval `(task, seed)`)
    if train_task_pairs & (eval_task_pairs | dyn_attempt_pairs):
        raise RuntimeError(
            f"train-vs-eval disjointness violation: {len(train_task_pairs & (eval_task_pairs | dyn_attempt_pairs))} pair(s)"
        )

    # Verify dev-on is subset of dev-off for both first-time and graduated
    ft_off_set = {(sc, s) for sc, _, s in recompiled["first_time"]["dev-off"]}
    ft_on_set = {(sc, s) for sc, _, s in recompiled["first_time"]["dev-on"]}
    if not (ft_on_set <= ft_off_set):
        raise RuntimeError("first-time dev-on is not a subset of dev-off")
    g_off_set = {(sc, s) for sc, _, s in recompiled["graduated"]["dev"]}
    g_on_set = {(sc, s) for sc, _, s in recompiled["graduated"]["dev-on"]}
    if not (g_on_set <= g_off_set):
        raise RuntimeError("graduated dev-on is not a subset of graduated dev-off")

    return recompiled


def _preserved_train_pairs(source_exam: dict, tasks_root: Path | None = None) -> tuple[list[tuple[str, int, int]], set[tuple[str, int]], int]:
    """Return `(grad_train_cells, train_task_pairs, repair_count)` preserved verbatim from `source_exam`."""
    inv = compile_exam_inventory(source_exam, tasks_root=tasks_root)
    grad_train = inv["graduated"]["train"]
    train_pairs = {(sc.split("/", 1)[0], s) for sc, _r, s in grad_train}
    repairs = sum(
        len(reps)
        for spec in ((source_exam.get("graduated") or {}).get("tasks") or {}).values()
        for reps in (spec.get("train_repair") or {}).values()
    )
    return grad_train, train_pairs, repairs


def validate_lineage_template_keys(source_exam: dict, lineage: int | str | None) -> dict:
    """Rev 3.1 Hold B (fail-closed L14+ template guard): for lineage >= 14, require ALL five L14
    opt-in keys on the template BEFORE any dry-count or production draw so a missing key can never
    silently fall back to pre-L14 freeze/Vault behavior (`vault draw --lineage 14`, missing sealed
    dynamics / `strictHeldoutParts`, missing global seedcheck, or missing reserved files).

    Returns a summary dict of the validated keys (for inclusion in the dry-count receipt; contains
    ZERO task names)."""
    lin_num: int | None = None
    if lineage is not None:
        try:
            lin_num = int(str(lineage))
        except ValueError:
            lin_num = None

    static_ref = source_exam.get("static_heldout_ref")
    static_ref_lin = static_ref.get("lineage") if isinstance(static_ref, dict) else None
    dyn_block = source_exam.get("dynamics") if isinstance(source_exam.get("dynamics"), dict) else {}
    dyn_heldout_draw = bool(dyn_block.get("heldout_draw"))
    # R2-FA3-7-A2 fallback B: an explicit marker (stage/l14static.py) allows a static-only L14 exam (no dynamics key);
    # a malformed marker or a marker beside a dynamics block is refused below (lineage >= 14)
    from stage import l14static as L14S  # noqa: PLC0415
    try:
        dyn_state, dyn_marker_err = L14S.state(source_exam), None
    except ValueError as err:
        dyn_state, dyn_marker_err = None, str(err)
    global_sc = bool(source_exam.get("global_seed_check"))
    ft_block = source_exam.get("first_time") if isinstance(source_exam.get("first_time"), dict) else {}
    has_ft = bool(ft_block.get("tasks") or ft_block.get("dev"))
    ft_repeated_dev = bool(ft_block.get("repeated_dev")) if has_ft else None
    res_files = source_exam.get("reserved_seed_files")
    res_nonempty = isinstance(res_files, list) and len(res_files) > 0 and all(
        isinstance(x, str) and bool(x.strip()) for x in res_files
    )

    summary = {
        "lineage": lin_num if lin_num is not None else lineage,
        "enforced": bool(lin_num is not None and lin_num >= 14),
        "static_heldout_ref_lineage": static_ref_lin,
        "dynamics_heldout_draw": dyn_heldout_draw,
        **({L14S.MARKER_KEY: L14S.MARKER_VALUE} if dyn_state == "static-only" else {}),
        "global_seed_check": global_sc,
        "has_first_time": has_ft,
        "first_time_repeated_dev": ft_repeated_dev,
        "reserved_seed_files_count": len(res_files) if isinstance(res_files, list) else 0,
    }

    if lin_num is not None and lin_num >= 14:
        missing: list[str] = []
        if not (isinstance(static_ref, dict) and static_ref_lin is not None and str(static_ref_lin).strip()):
            missing.append("static_heldout_ref.lineage")
        if dyn_marker_err:
            raise ValueError(f"REFUSED (lineage {lin_num} >= 14 fail-closed template guard): {dyn_marker_err}")
        if not dyn_heldout_draw and dyn_state != "static-only":
            missing.append(f"dynamics.heldout_draw=true (or {L14S.MARKER_KEY}={L14S.MARKER_VALUE!r} with no dynamics block)")
        if not global_sc:
            missing.append("global_seed_check=true")
        if has_ft and not ft_repeated_dev:
            missing.append("first_time.repeated_dev=true")
        if not res_nonempty:
            missing.append("reserved_seed_files (non-empty list)")
        if missing:
            raise ValueError(
                f"REFUSED (lineage {lin_num} >= 14 fail-closed template guard): missing required L14 "
                f"template key(s): {', '.join(missing)}"
            )
    return summary


def dry_count_preflight(
    source_exam: dict,
    *,
    p4a_excl: set[int],
    task_excl: set[tuple[str, int]],
    rng_seed: str = DEFAULT_RNG_SEED,
    lineage: int | str | None = None,
    tasks_root: Path | None = None,
    source_file_hashes: dict[str, dict] | None = None,
    vault_avoid_numeric: set[int] | None = None,
    policy_check: dict | None = None,
    allow_test_rng_seed: bool = False,
) -> dict:
    """Dry count-and-hash-only preflight snapshot (`--dry-count` / `--preflight`):
      - NEVER constructs `random.Random` and NEVER selects or outputs any layout!
      - Enforces required L14+ template opt-in keys (`static_heldout_ref`, `dynamics.heldout_draw`,
        `global_seed_check`, `first_time.repeated_dev` when `first_time` present, non-empty
        `reserved_seed_files`) when `lineage >= 14` (Rev 3.1 Hold B).
      - Verifies non-empty compiler-derived eligible placement sets for EVERY evaluation role/split.
      - Protects preserved static `train` cells as exclusions for all evaluation strata.
      - Records `tentative_probe` alongside final input hashes and REFUSES (raises ValueError) if
        `combined_sha256 == TENTATIVE_PROBE["combined_sha256"]` (overseer condition on probe).
      - Emits counts & SHA-256 digests ONLY (ZERO task names in public dry receipt)."""
    if rng_seed != DEFAULT_RNG_SEED and not allow_test_rng_seed:
        raise ValueError(
            f"non-default rng_seed refused without --allow-test-rng-seed (expected pinned {DEFAULT_RNG_SEED})"
        )
    template_keys = validate_lineage_template_keys(source_exam, lineage)
    p4a_excl = set(p4a_excl) | set(SC.GLOBAL_REQUIRED_EXCLUSIONS)
    task_excl = set(task_excl) | set(SC.GLOBAL_REQUIRED_TASK_EXCLUSIONS)
    if not p4a_excl and not task_excl:
        raise ValueError("empty exclusion inventory refused in dry-count preflight (fail-closed)")

    # Preserve static train unchanged and protect all preserved train pairs from every evaluation split
    grad_train, train_pairs, repair_count = _preserved_train_pairs(source_exam, tasks_root=tasks_root)
    eval_task_excl = task_excl | train_pairs

    src_hashes = algorithm_source_hashes()
    alg_sha = algorithm_digest_sha256(src_hashes)
    source_sha = sha256_bytes(canonical_bytes(source_exam))
    excl_sha = compute_exclusions_sha256(p4a_excl, task_excl)
    combined_sha = compute_combined_sha256(rng_seed, source_sha, excl_sha)

    # Overseer condition on Fable's disclosed probe: REFUSE if combined hash matches probe!
    if combined_sha == TENTATIVE_PROBE["combined_sha256"]:
        raise ValueError(
            "REFUSED (overseer probe condition): final combined_sha256 equals Fable's disclosed "
            f"tentative_probe combined_sha256 ({TENTATIVE_PROBE['combined_sha256']})"
        )

    # Compute compiler-derived eligible placement counts for every evaluation role/split (NO RNG instantiated!)
    eligible: dict[str, dict] = {}
    empty_strata: list[str] = []

    p4a_counts: dict[str, int] = {}
    for split in ("dev", "guard"):
        n_cands = len(_p4a_candidates(source_exam, split, p4a_excl))
        p4a_counts[split] = n_cands
        if n_cands == 0:
            empty_strata.append(f"p4a/{split}")
    eligible["p4a"] = p4a_counts

    dyn_counts: dict[str, int] = {}
    if DC.on(source_exam):
        for split in ("dev", "guard"):
            if split == "guard" and not DC.guard_scenarios(source_exam):
                continue
            n_cands = len(_dynamics_candidates(source_exam, split, eval_task_excl, tasks_root=tasks_root))
            dyn_counts[split] = n_cands
            if n_cands == 0:
                empty_strata.append(f"dynamics/{split}")
    eligible["dynamics"] = dyn_counts

    grad_tids = FT.graduated_tids(source_exam)
    grad_dev_counts: list[int] = []
    grad_guard_counts: list[int] = []
    for tid in grad_tids:
        nd = len(_graduated_task_candidates(source_exam, tid, "dev", eval_task_excl))
        ng = len(_graduated_task_candidates(source_exam, tid, "guard", eval_task_excl))
        grad_dev_counts.append(nd)
        grad_guard_counts.append(ng)
        if nd == 0:
            empty_strata.append("graduated/dev(task)")
        if ng == 0:
            empty_strata.append("graduated/guard(task)")
    eligible["graduated"] = {
        "task_count": len(grad_tids),
        "dev_min_eligible": min(grad_dev_counts) if grad_dev_counts else 0,
        "dev_max_eligible": max(grad_dev_counts) if grad_dev_counts else 0,
        "dev_total_eligible": sum(grad_dev_counts),
        "guard_min_eligible": min(grad_guard_counts) if grad_guard_counts else 0,
        "guard_max_eligible": max(grad_guard_counts) if grad_guard_counts else 0,
        "guard_total_eligible": sum(grad_guard_counts),
        "train_policy": "preserved_unchanged_from_source_exam",
        "train_preserved_cells": len(grad_train),
        "train_preserved_d90_repairs": repair_count,
    }

    ft_counts: list[int] = []
    if FT.frozen(source_exam):
        for tid in sorted(FT.dev_tids(source_exam)):
            nf = len(_first_time_task_candidates(source_exam, tid, eval_task_excl))
            ft_counts.append(nf)
            if nf == 0:
                empty_strata.append("first_time/dev(task)")
    eligible["first_time"] = {
        "task_count": len(ft_counts),
        "dev_min_eligible": min(ft_counts) if ft_counts else 0,
        "dev_max_eligible": max(ft_counts) if ft_counts else 0,
        "dev_total_eligible": sum(ft_counts),
    }

    if empty_strata:
        raise ValueError(f"dry-count preflight failed closed: zero eligible placements in {empty_strata}")

    if vault_avoid_numeric is None:
        dyn_att = SC._dyn_attempt_seeds({s for t, s in task_excl if t == "T1350" and s < 1000000})
        vault_avoid_numeric = set(p4a_excl) | {s for _, s in task_excl} | {s for _, s in train_pairs} | dyn_att
    vault_avoid_sha = sha256_bytes(canonical_bytes(sorted(vault_avoid_numeric)))

    receipt: dict = {
        "schema": "hegemon.r2_as1_rev3.nonsealed_draw.dry_count_receipt.v1",
        "visibility": "PUBLIC_DRY_COUNT_HASHES_ONLY_NO_RNG_NO_LAYOUTS",
        "rng_instantiated": False,
        "prereg_train_ruling": PREREG_TRAIN_RULING_NOTE,
        "lineage": lineage,
        "seed_string": rng_seed,
        "nonce_sha256": sha256_bytes(rng_seed.encode()),
        "algorithm_sha256": alg_sha,
        "algorithm_source_hashes": src_hashes,
        "template_sha256": source_sha,
        "source_exam_sha256": source_sha,
        "inventory_sha256": excl_sha,
        "exclusions_sha256": excl_sha,
        "combined_sha256": combined_sha,
        "tentative_probe": dict(TENTATIVE_PROBE),
        "differs_from_tentative_probe": (combined_sha != TENTATIVE_PROBE["combined_sha256"]),
        "exclusions_p4a_count": len(p4a_excl),
        "exclusions_task_count": len(task_excl),
        "preserved_train_task_pairs_count": len(train_pairs),
        "vault_avoid_numeric_count": len(vault_avoid_numeric),
        "vault_avoid_numeric_sha256": vault_avoid_sha,
        "source_file_hashes": dict(source_file_hashes or {}),
        "required_template_keys": template_keys,
        "eligible_placements": eligible,
        "all_strata_nonempty": True,
    }
    if policy_check is not None:
        receipt["vault_iam_policy_check"] = policy_check
    receipt["preflight_receipt_sha256"] = sha256_bytes(canonical_bytes(receipt))
    return receipt


def verify_preflight_receipt_for_execute(
    preflight_receipt: dict,
    source_exam: dict,
    p4a_excl: set[int],
    task_excl: set[tuple[str, int]],
    rng_seed: str,
    *,
    source_file_hashes: dict[str, dict] | None = None,
    allow_test_rng_seed: bool = False,
) -> None:
    """Re-verify EVERY source/algorithm/template/inventory/nonce SHA-256 from `preflight_receipt` before
    permitting the one-shot production draw. Fails closed on ANY drift, tampering, probe match, or
    unapproved alternative nonce."""
    if not isinstance(preflight_receipt, dict):
        raise ValueError("preflight receipt must be a JSON object")
    if preflight_receipt.get("schema") != "hegemon.r2_as1_rev3.nonsealed_draw.dry_count_receipt.v1":
        raise ValueError(f"unsupported preflight receipt schema: {preflight_receipt.get('schema')!r}")
    if preflight_receipt.get("rng_instantiated") is not False:
        raise ValueError("preflight receipt must have rng_instantiated=false")

    # Verify receipt self-digest (anti-tamper)
    recorded_self = preflight_receipt.get("preflight_receipt_sha256")
    body = {k: v for k, v in preflight_receipt.items() if k != "preflight_receipt_sha256"}
    actual_self = sha256_bytes(canonical_bytes(body))
    if recorded_self != actual_self:
        raise ValueError(f"preflight receipt self-hash mismatch (recorded {recorded_self!r} != actual {actual_self!r})")

    if rng_seed != DEFAULT_RNG_SEED and not allow_test_rng_seed:
        raise ValueError(
            f"alternative RNG seed refused in production execute without --allow-test-rng-seed (got {rng_seed!r})"
        )
    if preflight_receipt.get("seed_string") != rng_seed or preflight_receipt.get("nonce_sha256") != sha256_bytes(rng_seed.encode()):
        raise ValueError("preflight receipt RNG seed / nonce_sha256 differs from execute RNG seed (drift refused)")

    cur_src_hashes = algorithm_source_hashes()
    cur_alg_sha = algorithm_digest_sha256(cur_src_hashes)
    if preflight_receipt.get("algorithm_sha256") != cur_alg_sha:
        raise ValueError(
            f"algorithm source drift detected: preflight {preflight_receipt.get('algorithm_sha256')!r} != live {cur_alg_sha!r}"
        )

    cur_template_sha = sha256_bytes(canonical_bytes(source_exam))
    if preflight_receipt.get("template_sha256") != cur_template_sha:
        raise ValueError(
            f"template exam drift detected: preflight {preflight_receipt.get('template_sha256')!r} != live {cur_template_sha!r}"
        )

    p4a_norm = set(p4a_excl) | set(SC.GLOBAL_REQUIRED_EXCLUSIONS)
    task_norm = set(task_excl) | set(SC.GLOBAL_REQUIRED_TASK_EXCLUSIONS)
    cur_inv_sha = compute_exclusions_sha256(p4a_norm, task_norm)
    if preflight_receipt.get("inventory_sha256") != cur_inv_sha:
        raise ValueError(
            f"inventory drift detected: preflight {preflight_receipt.get('inventory_sha256')!r} != live {cur_inv_sha!r}"
        )

    cur_combined = compute_combined_sha256(rng_seed, cur_template_sha, cur_inv_sha)
    if cur_combined == TENTATIVE_PROBE["combined_sha256"]:
        raise ValueError("REFUSED (overseer probe condition): combined_sha256 equals disclosed tentative_probe")
    if preflight_receipt.get("combined_sha256") != cur_combined:
        raise ValueError("combined_sha256 drift between preflight receipt and live execute inputs")

    if source_file_hashes is not None:
        if preflight_receipt.get("source_file_hashes") != source_file_hashes:
            raise ValueError("inventory source file hash drift detected between preflight receipt and live root")


def draw_nonsealed_exam(
    source_exam: dict,
    rng_seed: str = DEFAULT_RNG_SEED,
    p4a_excl: set[int] | None = None,
    task_excl: set[tuple[str, int]] | None = None,
    *,
    lineage: int | str | None = None,
    tasks_root: Path | None = None,
    source_hashes: dict[str, str] | None = None,
    preflight_receipt: dict | None = None,
    allow_test_rng_seed: bool = False,
) -> tuple[dict, dict, dict]:
    """Deterministically draw fresh compiler-exact nonsealed EVALUATION keys on a copy of `source_exam`,
    preserving L13's graduated static `train` curriculum (352 cells + 9 D90 repairs) 100% unchanged!

    Returns `(prospective_exam, teacher_receipt, public_summary)`:
      - `prospective_exam`: full exam dict with freshly drawn nonsealed evaluation keys (`seeds.dev_base`,
        `seeds.guard_base`, `seed_scheme.owned`, `dynamics.split_bases`, graduated `dev`/`guard`
        `pages`/`offsets`, first_time `pages`) and UNCHANGED graduated `train` pages/offsets/train_repair,
        verified 100% true round-trip (`chosen_inv` from `rng.choice` == `recompiled_inv` from stock compilers).
      - `teacher_receipt`: full private/teacher-side receipt containing per-task assignments and
        exact compiled cell digests (MUST live teacher-side, e.g. `council/private/`).
      - `public_summary`: leak-free public summary containing ONLY digests, counts (including 176
        graduated `dev-on` uses and separately-labelled preserved train), Vault numeric avoid union
        count + SHA-256, and cross-task numeric equality counts — ZERO protected or repeated task names.
    """
    if rng_seed != DEFAULT_RNG_SEED and not allow_test_rng_seed:
        raise ValueError(
            f"alternative RNG seed refused without allow_test_rng_seed=True (expected pinned {DEFAULT_RNG_SEED})"
        )
    validate_lineage_template_keys(source_exam, lineage)
    p4a_excl = set(p4a_excl or ()) | set(SC.GLOBAL_REQUIRED_EXCLUSIONS)
    task_excl = set(task_excl or ()) | set(SC.GLOBAL_REQUIRED_TASK_EXCLUSIONS)

    if preflight_receipt is not None:
        verify_preflight_receipt_for_execute(
            preflight_receipt, source_exam, p4a_excl, task_excl, rng_seed,
            allow_test_rng_seed=allow_test_rng_seed,
        )

    source_sha = sha256_bytes(canonical_bytes(source_exam))
    excl_sha = compute_exclusions_sha256(p4a_excl, task_excl)
    combined_sha = compute_combined_sha256(rng_seed, source_sha, excl_sha)
    if combined_sha == TENTATIVE_PROBE["combined_sha256"]:
        raise ValueError(
            "REFUSED (overseer probe condition): combined_sha256 equals Fable's disclosed tentative_probe"
        )

    seed_material = bytes.fromhex(combined_sha)
    rng = random.Random(int.from_bytes(seed_material, "big"))

    prospective = copy.deepcopy(source_exam)
    prospective["seed_check"] = True
    prospective["preserve_static_train"] = True

    # Preserve static train unchanged from source_exam and protect all preserved train pairs as exclusions
    # for EVERY evaluation split (strict train-vs-eval disjointness).
    grad_train_preserved, preserved_train_pairs, preserved_train_repairs = _preserved_train_pairs(
        source_exam, tasks_root=tasks_root
    )
    taken_p4a = set(p4a_excl)
    taken_tasks = set(task_excl) | set(preserved_train_pairs)

    # Record the EXACT cells returned by each `rng.choice` candidate directly for TRUE round-trip check (Fable #1)
    chosen_inv: dict[str, dict[str, list[tuple[str, int, int]]]] = {
        "p4a": {"dev-off": [], "dev-on": [], "guard": []},
        "dynamics": {"dev": [], "guard": []},
        "graduated": {"dev": [], "dev-on": [], "guard": [], "train": list(grad_train_preserved)},
        "first_time": {"dev-off": [], "dev-on": []},
    }

    # 1. P4a dev & guard (derived strictly from stage/exam.py SPLITS + SPLIT_PAGES)
    p4a_keys: dict = {}
    for split in ("dev", "guard"):
        cands = _p4a_candidates(prospective, split, taken_p4a)
        if not cands:
            raise ValueError(f"P4a/{split}: no compiler-legal collision-free page/offset available")
        base, off_lo, off_hi, seeds, primary_cells, dev_on_cells = rng.choice(cands)
        prospective.setdefault("seeds", {})[f"{split}_base"] = base
        sch = prospective.get("seed_scheme") or {}
        if sch.get("kind") == "per-cell":
            owned = dict(sch.get("owned") or {})
            owned[split] = [off_lo, off_hi]
            prospective["seed_scheme"] = {**sch, "owned": owned}
        taken_p4a.update(seeds)
        if split == "dev":
            chosen_inv["p4a"]["dev-off"] = list(primary_cells)
            chosen_inv["p4a"]["dev-on"] = list(dev_on_cells)
        else:
            chosen_inv["p4a"]["guard"] = list(primary_cells)
        p4a_keys[split] = {
            "base": base, "offset_lo": off_lo, "offset_hi": off_hi,
            "n_unique_seeds": len(seeds), "eligible_candidates": len(cands),
            "seeds_sha256": sha256_bytes(canonical_bytes(seeds)),
        }

    # 2. Dynamics dev & guard (derived strictly from stage/exam.py SPLITS + SPLIT_PAGES via DC.cells / DC.split_cells)
    dyn_keys: dict = {}
    if DC.on(prospective):
        sb = dict((prospective.get("dynamics") or {}).get("split_bases") or {})
        for split in ("dev", "guard"):
            cands = _dynamics_candidates(prospective, split, taken_tasks, tasks_root=tasks_root)
            if not cands:
                if split == "guard" and not DC.guard_scenarios(prospective):
                    continue
                raise ValueError(f"dynamics/{split}: no compiler-legal collision-free split_base available")
            cand_base, cell_tuples = rng.choice(cands)
            sb[split] = cand_base
            chosen_inv["dynamics"][split] = list(cell_tuples)
            for sc, _r, s in cell_tuples:
                tid = sc.split("/", 1)[0]
                taken_tasks.add((tid, s))
                for k in range(5):
                    taken_tasks.add((tid, s * 8 + k))
            dyn_keys[split] = {
                "split_base": cand_base,
                "n_cells": len(cell_tuples),
                "eligible_candidates": len(cands),
                "cells_sha256": sha256_bytes(canonical_bytes(cell_tuples)),
            }
        prospective["dynamics"]["split_bases"] = sb

    # 3. Graduated package tasks — EVALUATION splits (`dev`, `guard`) ONLY!
    #    Static `train` pages, offsets, and all 9 D90 `train_repair` entries are PRESERVED UNCHANGED (Gate 7 ruling).
    grad_keys: dict = {}
    for tid in FT.graduated_tids(prospective):
        grad_keys[tid] = {}
        spec = prospective["graduated"]["tasks"][tid]
        pages = dict(spec.get("pages") or {})
        offsets = dict(spec.get("offsets") or {})
        for split in ("dev", "guard"):
            cands = _graduated_task_candidates(prospective, tid, split, taken_tasks)
            if not cands:
                raise ValueError(f"graduated/{tid}/{split}: no compiler-legal collision-free (page, offset) available")
            page, off_lo, off_hi, cells, dev_on_cells = rng.choice(cands)
            pages[split] = page
            offsets[split] = [off_lo, off_hi]
            spec["pages"] = pages
            spec["offsets"] = offsets
            cell_tuples = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in cells]
            chosen_inv["graduated"][split].extend(cell_tuples)
            if split == "dev":
                chosen_inv["graduated"]["dev-on"].extend(
                    [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in dev_on_cells]
                )
            for c in cells:
                taken_tasks.add((tid, int(c["seed"])))
            grad_keys[tid][split] = {
                "page": page, "offset_lo": off_lo, "offset_hi": off_hi,
                "n_cells": len(cells), "eligible_candidates": len(cands),
                "cells_sha256": sha256_bytes(canonical_bytes(cell_tuples)),
            }
        # Record preserved train metadata explicitly (labelled separately as reused, NOT newly drawn)
        grad_keys[tid]["train_preserved_reused"] = {
            "page": pages.get("train"),
            "offsets": offsets.get("train"),
            "has_d90_train_repair": bool(spec.get("train_repair")),
            "preserved_unchanged_from_source": True,
        }

    # 4. First-time (or repeated-dev) package tasks (derived strictly from FT.max_page via FT.dev_off_cells/dev_on_cells)
    ft_keys: dict = {}
    if FT.frozen(prospective):
        for tid in sorted(FT.dev_tids(prospective)):
            cands = _first_time_task_candidates(prospective, tid, taken_tasks)
            if not cands:
                raise ValueError(f"first_time/{tid}/dev: no compiler-legal collision-free page available")
            page, off_cells, on_cells = rng.choice(cands)
            spec = prospective["first_time"]["tasks"][tid]
            pages = dict(spec.get("pages") or {})
            pages["dev"] = page
            spec["pages"] = pages
            off_tuples = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in off_cells]
            on_tuples = [(c["scenario"], int(c["rep"]), int(c["seed"])) for c in on_cells]
            chosen_inv["first_time"]["dev-off"].extend(off_tuples)
            chosen_inv["first_time"]["dev-on"].extend(on_tuples)
            for c in off_cells + on_cells:
                taken_tasks.add((tid, int(c["seed"])))
            ft_keys[tid] = {
                "page": page,
                "n_dev_off_cells": len(off_cells),
                "n_dev_on_cells": len(on_cells),
                "eligible_candidates": len(cands),
                "label": "repeated, not first-time" if prospective["first_time"].get("repeated_dev") else "first-time",
                "cells_sha256": sha256_bytes(canonical_bytes(off_tuples)),
            }

    # 5. TRUE round-trip compiler equivalence assertion: compare `chosen_inv` (from `rng.choice`) vs fresh recompile!
    verified_inv = verify_roundtrip_equivalence(
        source_exam, prospective, chosen_inv, p4a_excl, task_excl, tasks_root=tasks_root
    )

    # Informational bidirectional cross-task numeric equality count (NOT a failure)
    hist_by_num: dict[int, set[str]] = {}
    for s in p4a_excl:
        hist_by_num.setdefault(s, set()).add("P4a")
    for t, s in task_excl:
        hist_by_num.setdefault(s, set()).add(t)

    all_p4a_drawn = sorted({s for split_cells in verified_inv["p4a"].values() for _, _, s in split_cells})
    all_eval_task_drawn: list[tuple[str, int]] = []
    all_dyn_attempts_drawn: set[int] = set()
    for role in ("dynamics", "graduated", "first_time"):
        for split_key, cells in verified_inv[role].items():
            if role == "graduated" and split_key == "train":
                continue
            for sc, _r, s in cells:
                all_eval_task_drawn.append((sc.split("/", 1)[0], s))
                if role == "dynamics":
                    for k in range(5):
                        all_dyn_attempts_drawn.add(s * 8 + k)
    unique_eval_task_drawn = sorted(set(all_eval_task_drawn))
    cross_task_eq_p4a = sum(1 for s in all_p4a_drawn if (hist_by_num.get(s, set()) - {"P4a"}))
    cross_task_eq_pkg = sum(1 for t, s in unique_eval_task_drawn if (hist_by_num.get(s, set()) - {t}))
    cross_task_eq = cross_task_eq_p4a + cross_task_eq_pkg

    # Complete numeric avoid union for fresh sealed Vault draw (all used + derived + prospective nonsealed partitions)
    vault_avoid_numeric = (
        set(p4a_excl)
        | {s for _, s in task_excl}
        | SC._dyn_attempt_seeds({s for t, s in task_excl if t == "T1350" and s < 1000000})
        | set(all_p4a_drawn)
        | {s for _, s in unique_eval_task_drawn}
        | {s for _, s in preserved_train_pairs}
        | all_dyn_attempts_drawn
    )
    vault_avoid_sha = sha256_bytes(canonical_bytes(sorted(vault_avoid_numeric)))

    prospective_sha = sha256_bytes(canonical_bytes(prospective))
    compiled_cells_sha = sha256_bytes(canonical_bytes(verified_inv))
    alg_sha = algorithm_digest_sha256()

    # Evaluation counts (NEWLY DRAWN ONLY) vs preserved static train (REUSED, SEPARATELY LABELLED)
    eval_counts = {
        "p4a_dev_off_cells": len(verified_inv["p4a"]["dev-off"]),
        "p4a_dev_on_cells": len(verified_inv["p4a"]["dev-on"]),
        "p4a_guard_cells": len(verified_inv["p4a"]["guard"]),
        "p4a_unique_seeds": len(all_p4a_drawn),
        "dynamics_dev_cells": len(verified_inv["dynamics"]["dev"]),
        "dynamics_guard_cells": len(verified_inv["dynamics"]["guard"]),
        "graduated_dev_off_cells": len(verified_inv["graduated"]["dev"]),
        "graduated_dev_on_cells": len(verified_inv["graduated"]["dev-on"]),
        "graduated_guard_cells": len(verified_inv["graduated"]["guard"]),
        "first_time_dev_off_cells": len(verified_inv["first_time"]["dev-off"]),
        "first_time_dev_on_cells": len(verified_inv["first_time"]["dev-on"]),
        "unique_eval_task_seed_pairs": len(unique_eval_task_drawn),
    }
    preserved_train_block = {
        "label": "reused_static_train_preserved_unchanged_from_source",
        "counted_as_newly_drawn_eval": False,
        "graduated_train_preserved_cells": len(verified_inv["graduated"]["train"]),
        "graduated_train_preserved_unique_pairs": len(preserved_train_pairs),
        "graduated_train_preserved_d90_repairs": preserved_train_repairs,
        "disjoint_from_all_eval_splits": True,
    }

    teacher_receipt = {
        "schema": "hegemon.r2_as1_rev3.nonsealed_draw.teacher_receipt.v4",
        "visibility": "TEACHER_ONLY_DO_NOT_PUBLISH_TO_STUDENT",
        "prereg_train_ruling": PREREG_TRAIN_RULING_NOTE,
        "key_policy": "raw int for P4a; (task, seed) for package tasks; cross-task numeric equality informational only",
        "rng_seed_policy": "preregistered public RNG seed (NOT Vault secret sealed nonce)",
        "lineage": lineage,
        "rng_seed": rng_seed,
        "algorithm_sha256": alg_sha,
        "source_exam_sha256": source_sha,
        "prospective_exam_sha256": prospective_sha,
        "compiled_cells_sha256": compiled_cells_sha,
        "combined_sha256": combined_sha,
        "tentative_probe": dict(TENTATIVE_PROBE),
        "differs_from_tentative_probe": True,
        "source_hashes": dict(source_hashes or {}),
        "exclusions_p4a_count": len(p4a_excl),
        "exclusions_task_count": len(task_excl),
        "exclusions_sha256": excl_sha,
        "vault_avoid_numeric_count": len(vault_avoid_numeric),
        "vault_avoid_numeric_sha256": vault_avoid_sha,
        "preflight_receipt_sha256": preflight_receipt.get("preflight_receipt_sha256") if preflight_receipt else None,
        "counts": eval_counts,
        "preserved_static_train": preserved_train_block,
        "overlap_with_exclusions": 0,
        "train_vs_eval_overlap": 0,
        "cross_task_numeric_equality_info": cross_task_eq,
        "compiler_roundtrip_verified": True,
        "drawn_keys": {
            "p4a": p4a_keys,
            "dynamics": dyn_keys,
            "graduated": grad_keys,
            "first_time": ft_keys,
        },
    }
    teacher_receipt["draw_digest_sha256"] = sha256_bytes(canonical_bytes(teacher_receipt))

    # Public summary (Fable #9): ZERO task names (especially zero protected/repeated first-time task ids).
    public_summary = {
        "schema": "hegemon.r2_as1_rev3.nonsealed_draw.public_summary.v4",
        "visibility": "PUBLIC_SUMMARY_COUNTS_AND_DIGESTS_ONLY",
        "prereg_train_ruling": PREREG_TRAIN_RULING_NOTE,
        "lineage": lineage,
        "rng_seed": rng_seed,
        "algorithm_sha256": alg_sha,
        "source_exam_sha256": source_sha,
        "prospective_exam_sha256": prospective_sha,
        "compiled_cells_sha256": compiled_cells_sha,
        "combined_sha256": combined_sha,
        "tentative_probe": dict(TENTATIVE_PROBE),
        "differs_from_tentative_probe": True,
        "exclusions_p4a_count": len(p4a_excl),
        "exclusions_task_count": len(task_excl),
        "exclusions_sha256": excl_sha,
        "vault_avoid_numeric_count": len(vault_avoid_numeric),
        "vault_avoid_numeric_sha256": vault_avoid_sha,
        "preflight_receipt_sha256": preflight_receipt.get("preflight_receipt_sha256") if preflight_receipt else None,
        "counts": dict(eval_counts),
        "preserved_static_train": dict(preserved_train_block),
        "graduated_task_count": len(grad_keys),
        "first_time_dev_task_count": len(ft_keys),
        "first_time_dev_repeated_label": bool((prospective.get("first_time") or {}).get("repeated_dev")),
        "overlap_with_exclusions": 0,
        "train_vs_eval_overlap": 0,
        "cross_task_numeric_equality_info": cross_task_eq,
        "compiler_roundtrip_verified": True,
        "teacher_receipt_digest_sha256": teacher_receipt["draw_digest_sha256"],
    }
    public_summary["summary_digest_sha256"] = sha256_bytes(canonical_bytes(public_summary))
    return prospective, teacher_receipt, public_summary


def _refuse_existing_output(path_str: str | None) -> None:
    if path_str and Path(path_str).exists():
        raise FileExistsError(f"refusing to overwrite existing output file {path_str} (immutable one-shot draw)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="R2-AS1 rev 2/3 compiler-exact reproducible pre-freeze nonsealed draw tool"
    )
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-count", "--preflight", dest="dry_count", action="store_true",
                      help="dry count-and-hash-only snapshot (NEVER instantiates RNG; writes NO layout)")
    mode.add_argument("--execute", action="store_true",
                      help="one-shot production draw consuming a verified --preflight-receipt (refuses drift/overwrite)")

    ap.add_argument("--source-exam", required=True, help="immutable public source exam JSON (e.g. pack/exams/lineage-13.json)")
    inv_src = ap.add_mutually_exclusive_group(required=True)
    inv_src.add_argument("--root", default=None, help="data root to scan for full typed inventory (preferred)")
    inv_src.add_argument("--exclusions", default=None, help="explicit JSON exclusion bundle (typed P4a + tasks)")

    ap.add_argument("--repo", default=None, help="repo path for earlier exams when using --root")
    ap.add_argument("--cache-dir", default=None, help="optional seedcheck cache dir when using --root")
    ap.add_argument("--reserved-seed-file", action="append", default=[], help="additional reserved seed file(s)")
    ap.add_argument("--rng-seed", default=DEFAULT_RNG_SEED,
                    help=f"preregistered frozen RNG seed (default: SHA-256 of R2-AS1-A1.md rev 2 = {DEFAULT_RNG_SEED})")
    ap.add_argument("--allow-test-rng-seed", action="store_true",
                    help="TEST-ONLY escape hatch permitting a non-default --rng-seed (never used in production)")
    ap.add_argument("--lineage", default=None, help="target lineage number (required with --root)")
    ap.add_argument("--tasks-root", default=None, help="optional tasks root override")
    ap.add_argument("--iam-policy-file", default=None,
                    help="optional IAM policy JSON file for read-only Fable #8 check of the 5 new L14 Vault names")
    ap.add_argument("--preflight-receipt", default=None,
                    help="path to signed dry-count receipt (output for --dry-count; REQUIRED input for --execute)")
    ap.add_argument("--exam-out", default=None, help="output path for the prospective exam JSON (--execute only)")
    ap.add_argument("--receipt-out", default=None, help="TEACHER-SIDE output path for full draw receipt JSON (--execute only)")
    ap.add_argument("--summary-out", default=None, help="PUBLIC output path for counts/digests-only summary JSON (--execute only)")
    ap.add_argument("--vault-avoid-out", default=None,
                    help="optional output path for the complete numeric Vault avoid JSON list (for vault dyn-draw --avoid)")
    a = ap.parse_args(argv)

    source_exam = json.loads(Path(a.source_exam).read_text())
    source_file_hashes: dict[str, dict] | None = None
    vault_avoid_numeric: set[int] | None = None
    if a.root:
        if a.lineage is None:
            ap.error("--lineage is required when scanning --root")
        inv = collect_root_typed_inventory(
            Path(a.root),
            source_exam,
            int(a.lineage),
            repo=Path(a.repo) if a.repo else None,
            cache_dir=Path(a.cache_dir) if a.cache_dir else None,
            reserved_seed_files=a.reserved_seed_file,
        )
        p4a_excl = inv["p4a_excl"]
        task_excl = inv["task_excl"]
        source_file_hashes = inv["source_file_hashes"]
        vault_avoid_numeric = inv["vault_avoid_numeric"]
    else:
        p4a_excl, task_excl = load_exclusions(Path(a.exclusions))
        source_file_hashes = {
            f"exclusions/{Path(a.exclusions).name}": {
                "path": str(Path(a.exclusions)),
                "sha256": sha256_bytes(Path(a.exclusions).read_bytes()),
                "p4a_count": len(p4a_excl),
                "task_count": len(task_excl),
            }
        }

    policy_check = None
    if a.iam_policy_file:
        from vault import dynheld as dynv  # noqa: PLC0415
        pdoc = json.loads(Path(a.iam_policy_file).read_text())
        src_lin = str((source_exam.get("static_heldout_ref") or {}).get("lineage") or "13")
        tgt_lin = str(a.lineage or "14")
        policy_check = dynv.check_iam_policy_document_readonly(pdoc, src_lin, tgt_lin)
        if not policy_check["all_allowed"]:
            raise ValueError(f"read-only Vault IAM policy check failed: {policy_check}")

    if a.dry_count:
        if a.exam_out or a.receipt_out or a.summary_out:
            ap.error("--dry-count does not sample or write exam/receipt/summary layouts")
        _refuse_existing_output(a.preflight_receipt)
        receipt = dry_count_preflight(
            source_exam,
            p4a_excl=p4a_excl,
            task_excl=task_excl,
            rng_seed=a.rng_seed,
            lineage=a.lineage,
            tasks_root=Path(a.tasks_root) if a.tasks_root else None,
            source_file_hashes=source_file_hashes,
            vault_avoid_numeric=vault_avoid_numeric,
            policy_check=policy_check,
            allow_test_rng_seed=a.allow_test_rng_seed,
        )
        if a.preflight_receipt:
            Path(a.preflight_receipt).parent.mkdir(parents=True, exist_ok=True)
            Path(a.preflight_receipt).write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps(receipt, indent=2))
        return 0

    # --execute: MUST consume verified --preflight-receipt, MUST refuse overwrite of any existing output!
    if not a.preflight_receipt:
        ap.error("--execute requires --preflight-receipt <path> from a prior --dry-count snapshot")
    for out_p in (a.exam_out, a.receipt_out, a.summary_out, a.vault_avoid_out):
        _refuse_existing_output(out_p)
    pf_doc = json.loads(Path(a.preflight_receipt).read_text())
    verify_preflight_receipt_for_execute(
        pf_doc,
        source_exam,
        p4a_excl,
        task_excl,
        a.rng_seed,
        source_file_hashes=source_file_hashes,
        allow_test_rng_seed=a.allow_test_rng_seed,
    )
    prospective, receipt, summary = draw_nonsealed_exam(
        source_exam,
        rng_seed=a.rng_seed,
        p4a_excl=p4a_excl,
        task_excl=task_excl,
        lineage=a.lineage,
        tasks_root=Path(a.tasks_root) if a.tasks_root else None,
        preflight_receipt=pf_doc,
        allow_test_rng_seed=a.allow_test_rng_seed,
    )
    if a.exam_out:
        Path(a.exam_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.exam_out).write_text(json.dumps(prospective, indent=2) + "\n")
    if a.receipt_out:
        Path(a.receipt_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.receipt_out).write_text(json.dumps(receipt, indent=2) + "\n")
    if a.summary_out:
        Path(a.summary_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.summary_out).write_text(json.dumps(summary, indent=2) + "\n")
    if a.vault_avoid_out:
        inv_prosp = compile_exam_inventory(prospective, tasks_root=Path(a.tasks_root) if a.tasks_root else None)
        prosp_nums: set[int] = set()
        for role_d in inv_prosp.values():
            for cells in role_d.values():
                for _sc, _r, s in cells:
                    prosp_nums.add(int(s))
        for _sc, _r, s in inv_prosp["dynamics"]["dev"] + inv_prosp["dynamics"]["guard"]:
            for k in range(5):
                prosp_nums.add(int(s) * 8 + k)
        full_avoid = sorted((vault_avoid_numeric or set(p4a_excl) | {s for _, s in task_excl}) | prosp_nums)
        Path(a.vault_avoid_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.vault_avoid_out).write_text(json.dumps(full_avoid, indent=1) + "\n")
    # stdout prints ONLY the leak-free public summary (zero task names)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
