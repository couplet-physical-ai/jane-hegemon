"""The exam compiler: cells (scenario + seed) -> learning.eval.batch episode specs with the floor hook.

    from stage import exam
    specs = exam.compile_cells(cells=[{"scenario": "P4a/v2:stall_long/hard", "rep": 1, "seed": 960001}], split="dev",
                               phase="dev-on", l2_on=True, library_pkg=Path(".../lib"), harness_dir=Path(".../cand"),
                               candidate="c1")

Scenario id = `P4a/<cond>/<profile>` (pack/CONTRACT.md): `<cond>` = nominal | v1:<name> | v2:<name>, `<profile>` = reg |
hard (stage/variants/<profile>.toml). The base episodes come from physical-ai-lab's own plan builder
(`python -m learning.eval.plan --task P4a --policies scripted --train-seeds ...`, exactly as learning/novel/plans.py
builds P4a pool episodes: the recorder's own params for the seed, `dev: true`), run in the pinned lab tree with a python
that has its deps. Then each spec gets hooks ["floor.hook:make_hook"], jev {mode: jev}, crystal {...} and floor {...}.

Refused at compile time (robo-novel's and the bake-off's sealed ranges, pack/CONTRACT.md "Hard constraints"):
seeds outside our split ranges (train 940100-940999, dev 960000-960999 and the D81 pages 963000-964999, guard
961000-961999 and the D81 page 965000-965999, parity 962000-962999, held-out 970000-979999 only with the Vault's
release), every seed in 900000-959999 except our train block, task P1 (any task but P4a), conditions
outside the 21 E1 conditions, v2 families physics / compound and restart_* classes.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VARIANTS = Path(__file__).resolve().parent / "variants"
EXAM_JSON = REPO / "pack" / "exam.json"

TASK = "P4a"
CONDITIONS = (
    "nominal",
    "v1:nudge_ball", "v1:nudge_boat", "v1:pose_far", "v1:distractors_near", "v1:light_change", "v1:camera_noise",
    "v1:camera_dropout", "v1:different_ball", "v1:friction_low", "v1:cart_offset", "v1:obstacle_mid_reach",
    "v2:camera_dropouts", "v2:cart_parked_badly", "v2:hand_block_path", "v2:hand_steal_relocate", "v2:light_flicker",
    "v2:missing_object", "v2:pose_far", "v2:stall_long", "v2:stall_short",
)
PROFILES = ("reg", "hard")
SPLITS = {"train": (940100, 940999), "dev": (960000, 960999), "guard": (961000, 961999), "parity": (962000, 962999),
          "heldout": (970000, 979999)}   # parity: scripted-teacher sim-backend parity runs (D24), never held-out
# D81 (lineage 5+, applied at the 4 -> 5 boundary from lineages/lineage-5/boundary.patch): more 1000-seed pages for the
# known task's per-cell layouts (42 cells x stride 20 = 840 seeds a page), once lineages 2-4 had used dev offsets +0..+15
# and guard +0..+11 of 960000-960999 / 961000-961999 (+16..+19: the D41 smoke offsets). Never used by anyone (0 seeds in
# 963000-969999 in seeds/used.json at lineage 4's freeze); outside FORBIDDEN, parity, held-out and the task blocks.
SPLIT_PAGES = {"dev": ((963000, 963999), (964000, 964999)), "guard": ((965000, 965999),)}
FORBIDDEN = (
    (900000, 929999, "bake-off held-outs"),
    (930000, 930999, "Jane validation (robo-novel)"),
    (940000, 940099, "robo-novel train pool"),
    (950000, 959999, "robo-novel proof"),
)
SEALED = (900000, 959999)          # robo-novel's whole block: only our train block 940100-940999 lives inside it
# D99 implementation note 2 (lineage 9+, applied at the 8 -> 9 boundary from lineages/lineage-9/boundary.patch): two
# more dev pages (966000-967999) and one more guard page (968000-968999), appended to the D81 pages above (the module
# docstring's list predates them), once lineages 5-8 had used dev +0..+11 of 963000-964999 (no dev offsets left outside
# D41's +16..+19) and guard +0..+11 of 965000-965999 (lineage 9 takes its +12..+15; lineage 10 the new page). Never used
# by anyone (0 seeds in 966000-969999 in seeds/used.json at lineage 8's freeze and in a fresh scan of every run dir);
# outside FORBIDDEN, parity, train, the Vault's held-out block 970000-979999 and robo-novel's sealed block.
SPLIT_PAGES = {"dev": SPLIT_PAGES["dev"] + ((966000, 966999), (967000, 967999)),
               "guard": SPLIT_PAGES["guard"] + ((968000, 968999),)}
HELD_OUT_FAMILIES = ("physics", "compound")
HOOK = "floor.hook:make_hook"
CRYSTAL_DEFAULTS = {"log_frames": True, "log_side": 256, "log_l1_every": 6}
# L12 -> L13 gap (lineage 13+, applied at the 12 -> 13 boundary from lineages/lineage-13/boundary.patch): one more dev
# page (969000-969999), appended to the SPLIT_PAGES above (written here, below lineage 9's lines and their git context,
# so lineage 5's and lineage 9's patches still read as applied), once lineages 9-12 had used dev +0..+11 of
# 966000-967999 (no dev offsets left outside D41's +16..+19; guard keeps +12..+15 of 968000-968999 for lineage 13).
# Never used by anyone (0 seeds in 969000-969999 in seeds/used.json at lineage 12's freeze and in every seeds/*.json);
# outside FORBIDDEN, parity, train, the Vault's held-out block 970000-979999 and robo-novel's sealed block.
SPLIT_PAGES = {"dev": SPLIT_PAGES["dev"] + ((969000, 969999),), "guard": SPLIT_PAGES["guard"]}
# L14 Gate 3 (R2-FA2-B / R2-FA2-B-A1 rev 3): dedicated disjoint train page (941000-941999) for dynamics practice
# orders, appended here below lineage 13's lines so earlier boundary patches still read as applied.
SPLIT_PAGES = {**SPLIT_PAGES, "train": SPLIT_PAGES.get("train", ()) + ((941000, 941999),)}
HARNESS_BOX_FILES = ("settings.json", "skills/realtime/SKILL.md", "AGENT.md")   # what a lane box gets of a harness
BOX_HOME = os.environ.get("JH_BOX_HOME", "/home/ubuntu")   # lane boxes run as ubuntu (fleet.config.BOX_USER)
PLAN_PYTHONS = ("/data/robo-novel/venv/bin/python", "/data/vla-bakeoff/jev/venv/bin/python")

# The fault schema floor/hook.py implements (keys fixed; a profile overrides values, never adds keys).
DEFAULT_FAULTS = {
    "l2": {
        "latency_ms": {"p50": 120, "p95": 210, "floor": 96, "tail_p": 0.0, "tail_ms": [400, 1500]},
        "outage": {"rate_per_min": 0.0, "dur_s": [0.8, 1.2]},
        "r429": {"rate_per_min": 0.0, "burst": [1, 3]},
    },
    "sense": {"jpeg_q": None, "blur_px": None, "freeze_p_per_s": 0.0, "freeze_s": [0.5, 1.5], "grip_noise_mm": 0.0,
              "grip_bias_mm": 0.0, "effort_noise": 0.0},
}


class Refused(ValueError):
    """A compile-time refusal (sealed seed, forbidden task/condition, held-out without a release)."""


# ------------------------------------------------------------------------------------------------ small helpers
def sha8(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:8]


def files_sha(d: Path, only: tuple[str, ...] | None = None) -> str:
    """sha8 of a directory's contents; identical to stage/round.py files_sha (the jhlib_<sha8> package name)."""
    d = Path(d)
    h = hashlib.sha256()
    files = sorted(x for x in d.rglob("*") if x.is_file() and "__pycache__" not in x.parts)
    if only is not None:
        files = [x for x in files if x.relative_to(d).as_posix() in only]
    for p in files:
        h.update(str(p.relative_to(d)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:8]


def library_module(pkg: Path) -> str:
    """`jhlib_<sha8>.library.rK` for a library package dir {library/rK.py, models/*} (highest K)."""
    pkg = Path(pkg)
    rs = [p for p in (pkg / "library").glob("r*.py") if p.stem[1:].isdigit()]
    if not rs:
        raise Refused(f"{pkg}: no library/rK.py")
    top = max(rs, key=lambda p: int(p.stem[1:]))
    return f"jhlib_{files_sha(pkg)}.library.{top.stem}"


def exam_json() -> dict:
    try:
        return json.loads(EXAM_JSON.read_text())
    except FileNotFoundError:
        return {}


def lab_commit() -> str:
    return os.environ.get("JH_LAB_COMMIT") or exam_json().get("lab_commit") or "cb81121"


def lab_dir(commit: str | None = None) -> Path:
    if os.environ.get("JH_LAB_DIR") and not commit:
        return Path(os.environ["JH_LAB_DIR"])
    if not commit and not os.environ.get("JH_LAB_ROOT"):   # the sibling ../jane-sim-lab (scripts/setup-workspace.sh)
        from stage import workspace  # noqa: PLC0415
        if workspace.sibling_lab() is not None:
            return workspace.sibling_lab()
    return Path(os.environ.get("JH_LAB_ROOT", "/data/jane-hegemon/lab")) / (commit or lab_commit())


def plan_python() -> str:
    if os.environ.get("JH_PLAN_PYTHON"):
        return os.environ["JH_PLAN_PYTHON"]
    for p in PLAN_PYTHONS:
        if Path(p).exists():
            return p
    return sys.executable


def cell_key(scenario: str, seed: int) -> str:
    """Filesystem-safe cell id: P4a/v2:stall_long/hard + 960001 -> P4a-v2_stall_long-hard-s960001."""
    return f"{scenario.replace('/', '-').replace(':', '_')}-s{int(seed)}"


# ------------------------------------------------------------------------------------------------ refusals
def parse_scenario(sid: str) -> tuple[str, str, str]:
    parts = str(sid).split("/")
    if len(parts) != 3:
        raise Refused(f"scenario {sid!r}: want P4a/<cond>/<profile>")
    task, cond, profile = parts
    if task == "P1":
        raise Refused(f"scenario {sid!r}: task P1 is never used (robo-novel)")
    if task != TASK:
        raise Refused(f"scenario {sid!r}: task {task} is not in the lineage-1 exam (P4a only)")
    if cond.startswith("v2:") and ("restart_" in cond):
        raise Refused(f"scenario {sid!r}: v2 restart_* classes are never used (robo-novel)")
    if cond not in CONDITIONS:
        raise Refused(f"scenario {sid!r}: condition {cond} is not one of the 21 E1 conditions")
    if profile not in PROFILES:
        raise Refused(f"scenario {sid!r}: profile {profile} is not reg|hard")
    return task, cond, profile


def check_seed(seed: int, split: str) -> None:
    seed = int(seed)
    if split not in SPLITS:
        raise Refused(f"split {split!r}: want one of {sorted(SPLITS)}")
    for lo, hi, why in FORBIDDEN:
        if lo <= seed <= hi:
            raise Refused(f"seed {seed} is in {lo}-{hi} ({why}): never used")
    lo, hi = SPLITS[split]
    pages = SPLIT_PAGES.get(split, ())
    if not (lo <= seed <= hi or any(a <= seed <= b for a, b in pages)):
        raise Refused(f"seed {seed} is not a {split} seed ({', '.join(f'{a}-{b}' for a, b in ((lo, hi), *pages))})")
    if SEALED[0] <= seed <= SEALED[1] and split != "train":
        raise Refused(f"seed {seed} is inside robo-novel's block {SEALED[0]}-{SEALED[1]}")


def v2_families(lab: Path) -> dict:
    p = Path(lab) / "learning" / "chaos" / "v2" / "suite_cells.json"
    c = json.loads(p.read_text())
    return {e["scenario"]: e["family"] for e in c["cells"]}


def check_family(cond: str, fam: dict) -> str | None:
    if not cond.startswith("v2:"):
        return None
    f = fam.get(cond)
    if f is None:
        raise Refused(f"{cond}: not in the frozen chaos v2 suite")
    if f in HELD_OUT_FAMILIES or f.startswith("restart"):
        raise Refused(f"{cond}: v2 family {f} is held out (robo-novel)")
    return f


def check_release(release: str | os.PathLike | None, cells: list[dict]) -> dict:
    """Held-out compiles only with the Vault's release: RUN/heldout/cells.json (mode 600) next to the RUN/vault-release.json
    marker, inside a run whose state.json has finalStarted; every cell's token, seed and scenario must be in it.
    Returns {token: real scenario}."""
    if not release:
        raise Refused("held-out cells compile only with the Vault's release (release=RUN/heldout/cells.json)")
    p = Path(release)
    if p.name != "cells.json" or p.parent.name != "heldout":
        raise Refused(f"{p}: not a Vault release (want RUN/heldout/cells.json)")
    run = p.parent.parent
    if not p.exists() or not (run / "vault-release.json").exists():
        raise Refused(f"{p}: no Vault release in {run} (vault release --run)")
    if p.stat().st_mode & 0o077:
        raise Refused(f"{p}: a release is mode 600; this one is {oct(p.stat().st_mode & 0o777)}")
    try:
        st = json.loads((run / "state.json").read_text())
    except (FileNotFoundError, ValueError):
        st = {}
    if not st.get("finalStarted"):
        raise Refused(f"{run}: final has not started (state.json finalStarted); held-out stays sealed")
    m = json.loads(p.read_text())
    m = m.get("tokens", m)
    out = {}
    for c in cells:
        tok = c["scenario"]
        ent = m.get(tok)
        if not ent:
            raise Refused(f"held-out token {tok} is not in the release")
        if int(c["seed"]) not in {int(s) for s in ent["seeds"]}:
            raise Refused(f"held-out seed {c['seed']} is not released for {tok}")
        real = c.get("real_scenario") or ent["scenario"]
        if real != ent["scenario"]:
            raise Refused(f"held-out {tok}: real_scenario {real} != released {ent['scenario']}")
        out[tok] = real
    return out


# ------------------------------------------------------------------------------------------------ profiles
def _merge(base: dict, over: dict, path: str = "") -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        here = f"{path}.{k}" if path else k
        if k not in base:
            raise Refused(f"variants: unknown key {here}")
        if isinstance(base[k], dict):
            if not isinstance(v, dict):
                raise Refused(f"variants: {here} must be a table")
            out[k] = _merge(base[k], v, here)
        else:
            if isinstance(v, bool) or not (isinstance(v, (int, float)) or (isinstance(v, list) and len(v) == 2
                                                                          and all(isinstance(x, (int, float)) for x in v))):
                raise Refused(f"variants: {here} must be a number or a [lo, hi] pair, got {v!r}")
            out[k] = v
    return out


def load_profile(name: str) -> dict:
    """The compiled fault profile (full key set; absent keys take DEFAULT_FAULTS, i.e. off)."""
    if name not in PROFILES:
        raise Refused(f"profile {name!r}: want reg|hard")
    raw = tomllib.loads((VARIANTS / f"{name}.toml").read_text())
    return _merge(DEFAULT_FAULTS, raw)


def variants_digest() -> str:
    """sha256 of the compiled profiles (part of the exam digest)."""
    blob = json.dumps({p: load_profile(p) for p in PROFILES}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------ plan builder
def plan_base(seeds: list[int], lab: Path, python: str | None = None, timeout: int = 300) -> dict[int, dict]:
    """seed -> the base P4a episode from physical-ai-lab's own plan builder (the recorder's params for the seed)."""
    lab = Path(lab)
    seeds = sorted({int(s) for s in seeds})
    if not seeds:
        return {}
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(str(lab / p) for p in ("", "robots", "robots/vendor/openyam-bench")),
           "GIT_TERMINAL_PROMPT": "0"}
    with tempfile.TemporaryDirectory(prefix="jh-plan-") as d:
        out = Path(d) / "p.json"
        cmd = ["timeout", str(timeout), python or plan_python(), "-m", "learning.eval.plan", "--task", TASK,
               "--policies", "scripted", "--train-seeds", *map(str, seeds), "-o", str(out)]
        p = subprocess.run(cmd, cwd=lab, env=env, capture_output=True, text=True, timeout=timeout + 30,
                           stdin=subprocess.DEVNULL)
        if p.returncode != 0:
            raise RuntimeError(f"learning.eval.plan failed rc={p.returncode}: {(p.stderr or p.stdout)[-800:]}")
        eps = json.loads(out.read_text())["episodes"]
    return {int(e["seed"]): e for e in eps}


# ------------------------------------------------------------------------------------------------ harness
def harness_files(harness_dir: Path | None) -> tuple[Path, list[str]]:
    """The harness a lane box needs (settings.json, skills/realtime/SKILL.md, AGENT.md): the candidate's dir, else
    the repo's jane/; AGENT.md falls back to jane/AGENT.md."""
    d = Path(harness_dir) if harness_dir else REPO / "jane"
    return d, [f for f in HARNESS_BOX_FILES if (d / f).is_file()]


def harness_sha8(harness_dir: Path | None) -> str:
    d, files = harness_files(harness_dir)
    return files_sha(d, tuple(files))


def harness_settings(harness_dir: Path | None) -> dict:
    for d in ([Path(harness_dir)] if harness_dir else []) + [REPO / "jane"]:
        p = d / "settings.json"
        if p.is_file():
            return json.loads(p.read_text())
    return {}


# ------------------------------------------------------------------------------------------------ compile
def compile_cells(cells: list[dict], split: str, phase: str, l2_on: bool, library_pkg=None, harness_dir=None,
                  candidate: str | None = None, release=None, lab: Path | None = None, library: str | None = None,
                  video: bool = False, realtime_on: bool | None = None, python: str | None = None,
                  plan=plan_base) -> list[dict]:
    """cells [{scenario, rep, seed} (held-out: scenario = Vault token, + real_scenario)] -> episode specs.

    library_pkg: a library package dir (installed on the boxes as jhlib_<sha8>); or library: a module path as is
    (e.g. learning.novel.library.r1 for a smoke). harness_dir: the candidate's harness (settings.json,
    skills/realtime/SKILL.md); default the repo's jane/. Every spec carries `cell_key` and `jh` (row identity: the
    scenario id or token, rep, seed) besides the episode fields."""
    if split not in SPLITS:
        raise Refused(f"split {split!r}: want one of {sorted(SPLITS)}")
    if not cells:
        return []
    lab = Path(lab) if lab else lab_dir()
    real = check_release(release, cells) if split == "heldout" else {}
    if library is None:
        if library_pkg is None:
            raise Refused("compile needs library_pkg (a library package dir) or library (a module path)")
        library = library_module(Path(library_pkg))
    fam = v2_families(lab)
    parsed = []
    for c in cells:
        sid = real.get(c["scenario"], c["scenario"]) if split == "heldout" else c["scenario"]
        task, cond, profile = parse_scenario(sid)
        check_seed(c["seed"], split)
        parsed.append((c, sid, cond, profile, check_family(cond, fam)))
    keys = [cell_key(c["scenario"], c["seed"]) for c, *_ in parsed]
    if len(set(keys)) != len(keys):
        raise Refused("duplicate cells (scenario + seed) in one compile")
    base = plan([c["seed"] for c, *_ in parsed], lab, python)
    h_dir, _ = harness_files(harness_dir)
    h_sha = harness_sha8(harness_dir)
    settings = harness_settings(harness_dir)
    rt_on = bool(l2_on) if realtime_on is None else bool(realtime_on) and bool(l2_on)
    profiles = {p: load_profile(p) for p in PROFILES}
    specs = []
    for (c, sid, cond, profile, family), key in zip(parsed, keys):
        seed = int(c["seed"])
        if seed not in base:
            raise RuntimeError(f"plan builder returned no episode for seed {seed}")
        s = copy.deepcopy(base[seed])
        if cond == "nominal":
            s["chaos"], s["suite"] = None, f"{split}:nominal"
        elif cond.startswith("v1:"):
            s["chaos"], s["suite"] = {"name": cond[3:], "params": None}, f"{split}:chaos_v1"
        else:
            s["chaos"], s["suite"], s["family"] = {"name": cond, "params": None}, f"{split}:chaos_v2", family
        s["video"] = bool(video)
        s["hooks"] = [*(s.get("hooks") or []), HOOK]
        s["jev"] = {"mode": "jev"}
        s["crystal"] = {"library": library, "l2": "on" if l2_on else "off", **CRYSTAL_DEFAULTS}
        s["floor"] = {
            "scenario": sid, "profile": profile, "cell_seed": seed,
            "realtime": {"on": rt_on, "settings": settings, "jane_dir": f"{BOX_HOME}/jh/harness/{h_sha}",
                         "harness_dir": f"~/jh/harness/{h_sha}", "harness_sha8": h_sha},
            "faults": profiles[profile], "split": split, "phase": phase,
            "shift_id": sha8(key, phase, candidate or ""),
        }
        s["cell_key"] = key
        s["jh"] = {"scenario": c["scenario"], "rep": int(c.get("rep", 0)), "seed": seed, "candidate": candidate,
                   "phase": phase, "split": split, "library_pkg": str(library_pkg) if library_pkg else None,
                   "library": library, "harness_dir": str(h_dir), "harness_sha8": h_sha}
        specs.append(s)
    return specs


def compile_scenarios(scenarios: list[str], seeds: list[int], split: str, phase: str, l2_on: bool, **kw) -> list[dict]:
    """Cross product scenarios x seeds (rep = seed - split base)."""
    lo = SPLITS.get(split, (0, 0))[0]
    if split == "train":
        lo = 940100
    cells = [{"scenario": s, "seed": int(x), "rep": int(x) - lo} for s in scenarios for x in seeds]
    return compile_cells(cells, split, phase, l2_on, **kw)
