"""L13 DYNAMICS cells of an exam (B3 / B12): the scenarios, cells, seeds and episode specs of the exam's `dynamics`
block. Stdlib only (the freeze copies stage/ alone; the specs come from tasks.kit.dyn.spec, also stdlib).

    exam["dynamics"] = {"tasks": {"T1350": {"category": "roll-stop", "task_type": "trap"}}, "reps": 10,
                        "regression": {"scenarios": [...], "reps": R}}     (stage/toplines.py reads the same block)

Scenarios: <TID>/<condition>/<profile> for each condition of the package (or the block's `conditions`) and each exam
profile (task.json `exam_profiles`, or the block's `profiles`). Dev reps per scenario: the regression override, the
block's `reps`, else the exam's dev reps (stage/toplines.py dyn_reps: the same rule). Cell r of a scenario has the
kit's seed at offset r (960000 + 20 x cell + r, keyed by (task, seed)); offsets +16..+19 are validation-only (D41).

Guard (B3 wiring, stage/round.py): a task's guard scenarios are its block's `guard_profiles` (absent = no dynamics guard
cells, as pack/toplines.ts dynScenarios); guard cell r has the kit's seed at offset r on the guard page (961000 + 20 x
cell + r). Train and held-out have no dynamics cells in L13 (no day shift, no rehearsal order, no F_D): `compile_cells`
refuses them, and an L2-on dynamics cell (dynamics cells run L2 off only).
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VALIDATION = range(16, 20)
SPLIT_BASES = {"dev": 960000, "guard": 961000, "train": 941000}   # dev/guard + L14 R2-FA2-B dynamics practice train page
TRAIN_BASE_DEFAULT = 941000
DYN_RELEASE = "dyn-cells.json"
DYN_MARKER = "vault-dyn-release.json"
DYN_TOKEN_RE = None


def is_dyn_token(token: str) -> bool:
    """True for an opaque Vault dynamics held-out stratum token (D<lineage>-<8 hex>, R2-AS4)."""
    import re  # noqa: PLC0415
    return bool(re.fullmatch(r"D[A-Za-z0-9-]+-[0-9a-f]{8}", str(token or "")))


def split_bases(exam: dict | None) -> dict[str, int]:
    """Per-lineage legal-page split bases for dynamics nonsealed evaluation splits (`dev`, `guard`; R2-AS1 rev 2).

    Returns ONLY `{"dev": int, "guard": int}` (matching L1-L13 `{"dev": 960000, "guard": 961000}` when
    `exam["dynamics"]["split_bases"]` is absent); `train` practice bases are handled directly in `seed_of`
    via explicit `base_override` from `exam["dynamics"]["train"]` (R2-FA2-B).
    """
    defaults = {"dev": SPLIT_BASES["dev"], "guard": SPLIT_BASES["guard"]}
    raw = block(exam).get("split_bases")
    if raw is None:
        return defaults
    if not isinstance(raw, dict):
        raise ValueError(f"dynamics.split_bases {raw!r}: want a mapping {{\"dev\": int, \"guard\": int}}")
    out = dict(defaults)
    for k, v in raw.items():
        if k not in ("dev", "guard"):
            raise ValueError(f"dynamics.split_bases[{k!r}]: only ['dev', 'guard'] are nonsealed dynamics splits")
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"dynamics.split_bases[{k!r}] = {v!r}: want integer base")
        if v % 20 != 0:
            raise ValueError(f"dynamics.split_bases[{k!r}] = {v}: must be aligned to stride 20")
        out[k] = int(v)
    return out


def check_dyn_release(release: str | Path | None, cells: list[dict]) -> dict:
    """Validate Vault dynamics held-out release (RUN/heldout/dyn-cells.json, mode 600, next to
    RUN/vault-dyn-release.json, inside a started final with matching finalist/seed binding).
    Returns {token: real_scenario}."""
    import json  # noqa: PLC0415
    import os  # noqa: PLC0415
    from stage import exam as X  # noqa: PLC0415
    if not release:
        raise X.Refused("dynamics held-out cells compile only with the Vault's release (RUN/heldout/dyn-cells.json)")
    p = Path(release)
    if p.name != DYN_RELEASE or p.parent.name != "heldout":
        raise X.Refused(f"{p}: not the Vault's dynamics release (want RUN/heldout/{DYN_RELEASE})")
    run = p.parent.parent
    marker = run / DYN_MARKER
    if not p.exists() or not marker.exists():
        raise X.Refused(f"{p}: no dynamics Vault release in {run} (vault dyn-release --run)")
    if p.stat().st_mode & 0o077:
        raise X.Refused(f"{p}: a release is mode 600; this one is {oct(p.stat().st_mode & 0o777)}")
    try:
        st = json.loads((run / "state.json").read_text())
    except (FileNotFoundError, ValueError):
        st = {}
    if not st.get("finalStarted"):
        raise X.Refused(f"{run}: final has not started (state.json finalStarted); dynamics held-out stays sealed")
    m = json.loads(p.read_text())
    m = m.get("tokens", m)
    out = {}
    for c in cells:
        tok = str(c["scenario"])
        ent = m.get(tok)
        if not ent:
            raise X.Refused(f"dynamics held-out token {tok} is not in the release")
        seeds = [int(s) for s in ent["seeds"]]
        rep = int(c.get("rep", -1))
        if not (0 <= rep < len(seeds)) or int(c["seed"]) != seeds[rep]:
            raise X.Refused(f"dynamics held-out {tok} rep {rep} seed {c['seed']} does not match released seeds")
        real = c.get("real_scenario") or ent["scenario"]
        if real != ent["scenario"]:
            raise X.Refused(f"dynamics held-out {tok}: real_scenario {real} != released {ent['scenario']}")
        out[tok] = real
    return out


def block(exam: dict | None) -> dict:
    d = (exam or {}).get("dynamics")
    return d if isinstance(d, dict) else {}


def on(exam: dict | None) -> bool:
    return bool(block(exam).get("tasks"))


def tids(exam: dict | None) -> list[str]:
    return sorted(block(exam).get("tasks") or {})


def train_block(exam: dict | None) -> dict:
    """L14 Gate 3 (R2-FA2-B): the separately authored dynamics practice block under `exam["dynamics"]["train"]`.
    Absent in L13 (returns {} so L13 is byte-identical)."""
    tr = block(exam).get("train")
    return tr if isinstance(tr, dict) and tr.get("tasks") else {}


def train_tids(exam: dict | None) -> list[str]:
    return sorted(train_block(exam).get("tasks") or {})


def is_train_task(scenario_or_tid: str | None, exam: dict | None) -> bool:
    if not scenario_or_tid:
        return False
    tid = str(scenario_or_tid).split("/", 1)[0]
    return tid in (train_block(exam).get("tasks") or {})


def is_any_dyn(scenario_or_tid: str | None, exam: dict | None) -> bool:
    """True for a scored dynamics task (`dynamics.tasks`) OR a separately authored practice task (`dynamics.train.tasks`)."""
    if not scenario_or_tid:
        return False
    tid = str(scenario_or_tid).split("/", 1)[0]
    return tid in (block(exam).get("tasks") or {}) or tid in (train_block(exam).get("tasks") or {})


def train_base(exam: dict | None) -> int:
    return int(train_block(exam).get("base", TRAIN_BASE_DEFAULT))


def fallback_option_a_enabled(exam: dict | None) -> bool:
    """True ONLY when `exam["dynamics"]["train"]["fallback_step_3_option_a"]` is explicitly True (R2-FA2-B-A1 rev 3
    step 3). Default is strictly False (refuses exam dynamics tasks on train)."""
    return bool(train_block(exam).get("fallback_step_3_option_a") is True)


def train_scenarios(exam: dict, tasks_root: Path | None = None) -> list[str]:
    """L14 R2-FA2-B: <TID>/<condition>/<profile> for every dynamics practice task.
    Refuses (ValueError) if any practice task id also appears in `dynamics.tasks` UNLESS
    `dynamics.train.fallback_step_3_option_a` is explicitly True (R2-FA2-B-A1 rev 3 step 3)."""
    tr = train_block(exam)
    if not tr:
        return []
    overlap = set(tr.get("tasks") or {}) & set(block(exam).get("tasks") or {})
    if overlap and not fallback_option_a_enabled(exam):
        raise ValueError(f"dynamics.train.tasks must be separately authored (never an exam task): {sorted(overlap)}")
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for tid in sorted(tr["tasks"]):
        t = DS.load(package(tid, tasks_root))
        b = (tr["tasks"] or {}).get(tid) or {}
        conds = b.get("conditions") or t["conditions"]
        profs = b.get("profiles") or t.get("exam_profiles") or t["profiles"]
        out += [f"{tid}/{c}/{p}" for c in conds for p in profs]
    return out


def train_cells(exam: dict, tasks_root: Path | None = None) -> list[dict]:
    """L14 R2-FA2-B: the 6 daily practice orders (3 latency conditions x reps=2, profile reg) on the dedicated
    disjoint train page (`dynamics.train.base`, default 941000). Supports per-scenario explicit repetition offsets
    (`dynamics.train.offsets: {"<TID>/<cond>/<prof>": [off0, off1]}`) for R2-FA2-B-A1 rev 3 step 1 deterministic
    offset selection (first two passing offsets in rising order from +0..+5). Returns [] when `dynamics.train` is absent."""
    tr = train_block(exam)
    if not tr:
        return []
    n = int(tr.get("reps", 2))
    if not 1 <= n <= VALIDATION.start:
        raise ValueError(f"dynamics.train.reps {n} outside 1..{VALIDATION.start}")
    base = train_base(exam)
    offsets_map = tr.get("offsets") or {}
    out = []
    for sc in train_scenarios(exam, tasks_root):
        if sc in offsets_map:
            offs = [int(r) for r in offsets_map[sc]]
            if len(offs) != n or sorted(offs) != offs or len(set(offs)) != n:
                raise ValueError(f"{sc}: dynamics.train.offsets must be {n} strictly increasing offsets, got {offs}")
            for r in offs:
                out.append({"scenario": sc, "rep": r, "seed": seed_of("train", sc, r, tasks_root, base_override=base)})
        else:
            out += split_cells(exam, "train", [sc], list(range(n)), tasks_root=tasks_root, base_override=base)
    return out


def train_keyed_seeds(exam: dict, tasks_root: Path | None = None) -> set[tuple[str, int]]:
    """(task, seed) of every dynamics practice train cell (for stage/seedcheck.py)."""
    return {(c["scenario"].split("/", 1)[0], int(c["seed"])) for c in train_cells(exam, tasks_root)}


def package(tid: str, tasks_root: Path | None = None) -> Path:
    return Path(tasks_root or REPO / "tasks") / tid


def scenarios(exam: dict, tasks_root: Path | None = None) -> list[str]:
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for tid in tids(exam):
        t = DS.load(package(tid, tasks_root))
        b = (block(exam)["tasks"] or {}).get(tid) or {}
        conds = b.get("conditions") or t["conditions"]
        profs = b.get("profiles") or t.get("exam_profiles") or t["profiles"]
        out += [f"{tid}/{c}/{p}" for c in conds for p in profs]
    return out


def reps(exam: dict, scenario: str) -> int:
    d = block(exam)
    reg = d.get("regression") or {}
    if scenario in (reg.get("scenarios") or ()):
        return int(reg["reps"])
    if d.get("reps") is not None:
        return int(d["reps"])
    return int(((exam.get("dev_reps") or {}).get("default")) or exam["reps"])


def cells(exam: dict, tasks_root: Path | None = None) -> list[tuple[str, int, int]]:
    """[(scenario, rep, seed)] of the exam's dynamics dev cells. Raises ValueError when reps reach the validation
    offsets. Honors `dynamics.split_bases["dev"]` when present (L1-L13 absent -> 960000, byte-identical)."""
    from tasks import kit as KIT  # noqa: PLC0415
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    base = split_bases(exam)["dev"]
    out = []
    for sc in scenarios(exam, tasks_root):
        tid, c, p = sc.split("/")
        t = DS.load(package(tid, tasks_root))
        n = reps(exam, sc)
        if n > VALIDATION.start:
            raise ValueError(f"{sc}: {n} reps reach the validation offsets +16..+19 (D41)")
        out += [(sc, r, KIT.seed_for(t, c, p, r, base=base)) for r in range(n)]
    return out


def keyed_seeds(exam: dict, tasks_root: Path | None = None) -> set[tuple[str, int]]:
    """(task, seed) of every dynamics dev cell (stage/seedcheck.py ft_new 'dynamics dev')."""
    return {(sc.split("/", 1)[0], s) for sc, _r, s in cells(exam, tasks_root)}


def specs(exam: dict, reflex: dict, tasks_root: Path | None = None) -> list[dict]:
    """The lane specs of every dynamics dev cell for one reflex source (tasks.kit.dyn.spec reflex_library /
    reflex_ref / reflex_hold)."""
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    out = []
    for sc, r, s in cells(exam, tasks_root):
        tid, c, p = sc.split("/")
        e = DS.episode_spec(package(tid, tasks_root), c, p, s, reflex, rep=r)
        e["scenario"] = sc
        out.append(e)
    return out


def guard_scenarios(exam: dict) -> list[str]:
    """<TID>/<condition>/<guard profile> of every task whose block names `guard_profiles` (pack/toplines.ts
    dynScenarios "guard": the same list); [] for a task without them."""
    out = []
    for tid in tids(exam):
        b = (block(exam)["tasks"] or {}).get(tid) or {}
        gp = b.get("guard_profiles") or []
        if gp:
            from tasks.kit.dyn import spec as DS  # noqa: PLC0415
            conds = b.get("conditions") or DS.load(package(tid))["conditions"]
            out += [f"{tid}/{c}/{p}" for c in conds for p in gp]
    return out


def seed_of(split: str, scenario: str, rep: int, tasks_root: Path | None = None,
            exam: dict | None = None, base_override: int | None = None) -> int:
    """The seed of dynamics cell `rep` of a scenario on a split (dev: split_bases(exam)['dev'], default 960000;
    guard: split_bases(exam)['guard'], default 961000; train: L14 R2-FA2-B practice train page, requiring an explicit
    `base_override`). Raises ValueError for another split, an exam task on train without an explicit train block,
    or a rep at the validation offsets."""
    if split == "train":
        if base_override is None:
            raise ValueError("split 'train': dynamics train cells require an explicit dynamics.train practice block (R2-FA2-B)")
        base = int(base_override)
    else:
        bases = split_bases(exam)
        if split not in bases:
            raise ValueError(f"split {split!r}: dynamics cells exist for {sorted(SPLIT_BASES)} only (held-out uses Vault release)")
        base = bases[split] if base_override is None else int(base_override)
    if not 0 <= int(rep) < VALIDATION.start:
        raise ValueError(f"{scenario}: rep {rep} outside +0..+{VALIDATION.start - 1} (+16..+19 are D41's)")
    from tasks import kit as KIT  # noqa: PLC0415
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    tid, c, p = scenario.split("/")
    t = DS.load(package(tid, tasks_root))
    if c not in t["conditions"] or p not in t["profiles"]:
        raise ValueError(f"{scenario}: not a cell of {tid}")
    return KIT.seed_for(t, c, p, int(rep), base=base)


def split_cells(exam: dict, split: str, scenarios: list[str], reps, tasks_root: Path | None = None,
                base_override: int | None = None) -> list[dict]:
    """Round cells {scenario, rep, seed} of dynamics scenarios on a split, scenario-major; `reps` = a list of reps for
    every scenario, or a function scenario -> number of reps (dev: `reps`, the toplines rule)."""
    out = []
    for sc in scenarios:
        rs = list(range(int(reps(sc)))) if callable(reps) else [int(r) for r in reps]
        out += [{"scenario": sc, "rep": r, "seed": seed_of(split, sc, r, tasks_root, exam=exam, base_override=base_override)}
                for r in rs]
    return out


def lib_prefix(library_pkg: Path) -> str:
    """The module prefix stage/box.py install_library installs a library package as (~/jh/libs/jhlib_<sha8>): the
    name the box runner resolves the candidate's reflex under (tasks.kit.dyn.spec reflex_library)."""
    from stage import exam as X  # noqa: PLC0415
    return f"jhlib_{X.files_sha(Path(library_pkg))}"


def compile_cells(cells: list[dict], split: str, phase: str, l2_on: bool, library_pkg: Path,
                  candidate: str | None = None, tasks_root: Path | None = None,
                  exam: dict | None = None, release: str | Path | None = None) -> list[dict]:
    """Round cells of dynamics scenarios -> lane specs (tasks.kit.dyn.spec episode_spec, reflex = the arm's library as
    the box installs it), each with the compiler's `cell_key` / `jh` / `scenario`. Refused (ValueError / Refused): L2 on,
    a split without dynamics cells (unless split == 'heldout' with a valid Vault dyn-cells.json release), a seed outside
    its split range or at the validation offsets, or a duplicate cell."""
    from stage import exam as X  # noqa: PLC0415
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    if l2_on:
        raise ValueError("dynamics cells run L2 off only (no help-on arm)")
    if split == "heldout":
        if not cells:
            return []
        real_map = check_dyn_release(release, cells)
    elif split not in SPLIT_BASES:
        raise ValueError(f"split {split!r}: no dynamics cells there")
    else:
        real_map = None
    if not cells:
        return []
    if split == "train" and (exam is None or not train_block(exam)):
        raise ValueError("split 'train': dynamics train cells require exam['dynamics']['train'] (R2-FA2-B)")
    base_override = train_base(exam) if split == "train" else None
    prefix = lib_prefix(library_pkg)
    reflex = DS.reflex_library(prefix)
    keys = [X.cell_key(c["scenario"], c["seed"]) for c in cells]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate dynamics cells (scenario + seed) in one compile")
    out = []
    for c, key in zip(cells, keys):
        sc, seed, rep = str(c["scenario"]), int(c["seed"]), int(c.get("rep", 0))
        X.check_seed(seed, split)
        if split == "heldout":
            real_sc = real_map[sc]
            if seed % 20 in VALIDATION:
                raise ValueError(f"{sc} rep {rep}: held-out seed {seed} lands on validation offset +16..+19 (D41)")
            tid, cond, prof = real_sc.split("/")
        else:
            if seed != seed_of(split, sc, rep, tasks_root, exam=exam, base_override=base_override):
                raise ValueError(f"{sc} rep {rep}: seed {seed} is not the cell's {split} seed")
            tid, cond, prof = sc.split("/")
            if (split == "train" and exam is not None
                    and tid in (block(exam).get("tasks") or {})
                    and not fallback_option_a_enabled(exam)):
                raise ValueError(f"{sc}: exam dynamics task never runs on train split unless fallback_step_3_option_a=True (R2-FA2-B-A1 rev 3)")
        e = DS.episode_spec(package(tid, tasks_root), cond, prof, seed, reflex, rep=rep)
        e["scenario"] = sc
        e["cell_key"] = key
        e["jh"] = {"scenario": sc, "rep": rep, "seed": seed, "candidate": candidate, "phase": phase, "split": split,
                   "library_pkg": str(library_pkg), "library": prefix, "task": tid}
        if split == "train" and phase == "day":   # L14 R2-FA2-B: capture veiled station frames on day-shift orders
            e["params"]["dyn"]["capture_frames"] = True
        out.append(e)
    return out
