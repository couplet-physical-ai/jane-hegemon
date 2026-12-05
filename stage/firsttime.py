"""First-time tasks (lineage 3+, D44): the exam's `first_time` block, its cells and seeds, the parts of the objective,
the power plan that fixes R and the non-inferiority tolerances at the freeze, and the bundle allowlist.

Everything here is keyed on the exam: without a `first_time` block (and without `graduated`) every function returns
"nothing first-time", so lineages 1-2 and a lineage 3 without the block behave exactly as before.

The exam key (docs/concepts/splits-vault.md "First-time split"; the contract /data/jane-hegemon/briefs/first-time-contract.md):

    "first_time": {
      "tasks":   {"T301": {"conditions": ["nominal", "v:<challenge>"], "profiles": ["reg", "hard"],
                           "backend": {"nominal": "isaac", ...}}, ...},      # Hegemon, the validated tasks (n >= 4)
      "dev_on_reps": [0],                                                    # L2-on cells per scenario (rep 0)
      "draw":    {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4,   # the Vault's split draw
                  # D72 (opt-in, lineage 4+): a batch of exactly 3 still gets a block; sealed carried tasks stay held-out
                  "fallback": {"min_tasks": 3, "min_dev": 1, "sealed_carried": "heldout"}},
      # D72, written by scripts/lineages.py at the boundary: lineage m's never-scored held-out tasks kept sealed in the
      # Vault (no TID, no package in the repo); the freeze's ft-draw re-seals them as held-out, ahead of any draw
      "sealed_carry": {"lineage": 3, "tasks": 2},
      "power":   {"sd": 0.215, "se_k": 0.0123, "budget_frac": 0.4, "max_reps": 10, "min_reps": 2, "z_ni": 2.56},
      # filled by scripts/freeze.sh (vault ft-draw), before the digest:
      "dev": ["T301", ...],                       # first-time-dev TIDs (the rest of `tasks` was sealed and removed)
      "heldout_tokens_file": "vault/digests/lineage-N.ft-tokens.json",
      "reps": R,                                  # dev L2-off reps per first-time scenario (offsets +0..+R-1)
      "heldout_reps": R,                          # held-out reps per sealed first-time scenario (Vault seeds)
      "split_draw": {"n": 6, "heldout": 2, "dev": 4, "seed_sha256": "...", "method": "...", "vault": "..."},
      "plan": {"R": .., "se_k": .., "se_f": .., "tol_k": .., "tol_f": .., "se_k_heldout": .., "se_f_heldout": ..,
               "tol_k_heldout": .., "tol_f_heldout": .., ...}
    }

Seeds (per (task, seed): a seed sets a layout only within one task). Cell index inside a task = condition index (the
task's `conditions` order) x 2 + profile index (reg 0, hard 1); seed = split base + 20 x index + offset, in the frozen
compiler's split ranges (stage/exam.py SPLITS): dev 960000, guard 961000, train 940100. First-time dev owns offsets
+0..+R-1; validation runs use +16..+19 only (D41) and never score; held-out seeds are the Vault's (970000-979999).
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TID_RE = re.compile(r"^T\d{3,4}$")           # T + 3 or 4 digits: tasks/tid.py TID_RE (inline: stage/firsttime stays stdlib-only, the freeze copies stage/ alone)
FT_TOKEN_RE = re.compile(r"^F[A-Za-z0-9-]+-[0-9a-f]{8}$")
STRIDE = 20
PROFILE_SLOTS = ("reg", "hard")              # 2 cell blocks per condition, whatever profiles a task lists
BASES = {"dev": 960000, "guard": 961000, "train": 940100}
RANGES = {"dev": (960000, 960999), "guard": (961000, 961999), "train": (940100, 940999)}   # stage/exam.py SPLITS
VALIDATION_OFFSETS = (16, 19)                # D41: smoke / test / validation offsets, never scored
PARTS = ("known", "first_time")
DEFAULT_POWER = {"sd": 0.215, "budget_frac": 0.4, "max_reps": 10, "min_reps": 2, "z_ni": 2.56,
                 "z_gate": 1.2816, "z_power": 0.8416}
DEFAULT_DRAW = {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4}


class FirstTimeError(ValueError):
    """A first-time request this code refuses (never guessed)."""


# ------------------------------------------------------------------------------------------------ the exam key
def block(exam: dict | None) -> dict | None:
    """The exam's `first_time` block, or None (lineages 1-2, and lineage 3 until Hegemon adds it)."""
    b = (exam or {}).get("first_time")
    return b if isinstance(b, dict) and b.get("tasks") else None


def frozen(exam: dict | None) -> bool:
    """The block was drawn at the freeze (dev TIDs and R are set): first-time cells score."""
    b = block(exam)
    return bool(b and b.get("dev") and int(b.get("reps") or 0) > 0)


def tid_of(scenario: str) -> str | None:
    t = str(scenario).split("/", 1)[0]
    return t if TID_RE.match(t) else None


def is_ft_token(scenario: str) -> bool:
    return bool(FT_TOKEN_RE.match(str(scenario)))


def check_tid(tid: str) -> str:
    if not TID_RE.match(str(tid)):
        raise FirstTimeError(f"task id {tid!r}: want T<3 digits> (T301, ...)")
    return tid


def task_spec(exam: dict, tid: str) -> dict:
    b = block(exam) or {}
    spec = (b.get("tasks") or {}).get(tid) or ((exam.get("graduated") or {}).get("tasks") or {}).get(tid)
    if spec is None:
        raise FirstTimeError(f"task {tid} is not in the exam's first_time.tasks or graduated.tasks")
    return spec


def task_scenarios(tid: str, spec: dict) -> list[str]:
    check_tid(tid)
    return [f"{tid}/{c}/{p}" for c in spec["conditions"] for p in spec["profiles"]]


def dev_tids(exam: dict | None) -> list[str]:
    return list((block(exam) or {}).get("dev") or []) if frozen(exam) else []


def dev_scenarios(exam: dict | None) -> list[str]:
    """First-time-dev scenarios (scored, cold), in exam order; [] without a frozen block."""
    b = block(exam)
    return [s for t in dev_tids(exam) for s in task_scenarios(t, b["tasks"][t])]


def reps(exam: dict | None) -> int:
    return int((block(exam) or {}).get("reps") or 0)


def dev_on_reps(exam: dict | None) -> list[int]:
    return [int(r) for r in ((block(exam) or {}).get("dev_on_reps") or [0])]


def graduated_tids(exam: dict | None) -> list[str]:
    return sorted(((exam or {}).get("graduated") or {}).get("tasks") or {})


def graduated_scenarios(exam: dict | None, split: str = "dev") -> list[str]:
    """Known scenarios of graduated tasks (lineage m's first-time tasks in lineage m+1); guard uses reg only."""
    g = (exam or {}).get("graduated") or {}
    out = []
    for t in graduated_tids(exam):
        spec = g["tasks"][t]
        profs = spec["profiles"] if split != "guard" else [p for p in spec["profiles"] if p == "reg"] or spec["profiles"][:1]
        out += [f"{t}/{c}/{p}" for c in spec["conditions"] for p in profs]
    return out


# ------------------------------------------------------------------------------------------------ seeds
def cell_index(spec: dict, cond: str, profile: str) -> int:
    if cond not in spec["conditions"]:
        raise FirstTimeError(f"condition {cond!r} is not one of the task's {spec['conditions']}")
    if profile not in PROFILE_SLOTS or profile not in spec["profiles"]:
        raise FirstTimeError(f"profile {profile!r} is not one of the task's {spec['profiles']}")
    return spec["conditions"].index(cond) * len(PROFILE_SLOTS) + PROFILE_SLOTS.index(profile)


def page_cells(spec: dict) -> int:
    """Cell blocks one page of a task's seeds spans (2 profile slots per condition, D81)."""
    return len(spec["conditions"]) * len(PROFILE_SLOTS)


def max_page(spec: dict, split: str) -> int:
    """The last page of a task's blocks that fits the split's range (D81: a page = page_cells(spec) blocks)."""
    lo, hi = RANGES[split]
    return (hi - BASES[split] + 1) // (STRIDE * page_cells(spec)) - 1


def seed_of(split: str, spec: dict, scenario: str, offset: int) -> int:
    """seed = base(split) + 20 x (cell index + page x page_cells) + offset, for one task's scenario (per (task, seed)
    freshness). The page (D81) is a graduated task's `pages[split]` (default 0): once a task's per-cell offsets are
    used up (+0..+15; +16..+19 are D41's), its next lineages take fresh blocks further up the same split range."""
    if split not in BASES:
        raise FirstTimeError(f"split {split!r}: first-time seeds exist for {sorted(BASES)} (held-out: the Vault)")
    if not 0 <= int(offset) < STRIDE:
        raise FirstTimeError(f"offset {offset} outside the per-cell stride {STRIDE}")
    _t, cond, prof = scenario.split("/", 2)
    page = int((spec.get("pages") or {}).get(split) or 0)
    seed = BASES[split] + STRIDE * (cell_index(spec, cond, prof) + page * page_cells(spec)) + int(offset)
    lo, hi = RANGES[split]
    if not lo <= seed <= hi:
        raise FirstTimeError(f"{scenario}: seed {seed} leaves the {split} range {lo}-{hi} (too many cells in the task)")
    return seed


def is_validation_offset(seed: int) -> bool:
    return VALIDATION_OFFSETS[0] <= int(seed) % STRIDE <= VALIDATION_OFFSETS[1]


def dev_off_cells(exam: dict | None) -> list[dict]:
    """First-time-dev L2-off cells: every scenario x offsets +0..+R-1 (rep r = offset r)."""
    b, R = block(exam), reps(exam)
    return [{"scenario": s, "rep": r, "seed": seed_of("dev", b["tasks"][tid_of(s)], s, r)}
            for s in dev_scenarios(exam) for r in range(R)]


def dev_on_cells(exam: dict | None) -> list[dict]:
    """First-time-dev L2-on cells: rep 0 of every scenario (the layout of dev-off rep 0, paired by design)."""
    b = block(exam)
    return [{"scenario": s, "rep": r, "seed": seed_of("dev", b["tasks"][tid_of(s)], s, r)}
            for s in dev_scenarios(exam) for r in dev_on_reps(exam)]


def graduated_cells(exam: dict | None, split: str, scenarios: list[str], reps_of) -> list[dict]:
    """Cells of graduated (known) task scenarios: each task's offsets `graduated.tasks[TID].offsets[split]` ([lo, hi];
    else the block's `graduated.offsets[split]`), rep r at offset lo + r, never past hi.

    D90 (lineage 8+, train only): `graduated.tasks[TID].train_repair["<cond>/<profile>"]["<rep>"]` repairs a train cell
    unreachable by construction: its `seed` (drawn at the boundary by scripts/trainrepair.py, in the train range, off
    +16..+19) replaces the rep's seed, and `seed: null` drops the rep. Dev and guard never read it."""
    g = (exam or {}).get("graduated") or {}
    out = []
    for s in scenarios:
        spec = g["tasks"][tid_of(s)]
        lo, hi = [int(x) for x in (spec.get("offsets") or g.get("offsets") or {}).get(split, [0, STRIDE - 1])]
        fix = ((spec.get("train_repair") or {}).get(s.split("/", 1)[1]) or {}) if split == "train" else {}
        for r in range(int(reps_of(s))):
            if lo + r > hi:
                raise FirstTimeError(f"{s}: rep {r} past the graduated {split} offsets +{lo}..+{hi}")
            if str(r) in fix:   # D90
                seed = (fix[str(r)] or {}).get("seed")
                if seed is None:
                    continue
                lo_t, hi_t = RANGES["train"]
                if not lo_t <= int(seed) <= hi_t or is_validation_offset(int(seed)):
                    raise FirstTimeError(f"{s}: D90 train seed {seed} outside {lo_t}-{hi_t} or at +16..+19 (D41)")
                out.append({"scenario": s, "rep": r, "seed": int(seed)})
                continue
            out.append({"scenario": s, "rep": r, "seed": seed_of(split, spec, s, lo + r)})
    return out


def keyed_seeds(cells: list[dict]) -> set[tuple[str, int]]:
    """(task, seed) keys of cells (stage/seedcheck.py keys first-time and graduated tasks this way)."""
    return {(c["scenario"].split("/", 1)[0], int(c["seed"])) for c in cells}


# ------------------------------------------------------------------------------------------------ parts
def heldout_tokens(exam: dict | None, repo: Path = REPO) -> list[str]:
    f = (block(exam) or {}).get("heldout_tokens_file") or ""
    p = (repo / f) if f else None
    if not p or not p.is_file():
        return []
    return list(json.loads(p.read_text()).get("tokens") or [])


def part_of(scenario: str) -> str:
    """"first_time" for a first-time-dev scenario (T<nnn>/...) or a first-time held-out token (F...), else "known".
    Graduated tasks are known: call this only with a frozen first-time block, and never on a graduated scenario."""
    return "first_time" if (tid_of(scenario) or is_ft_token(scenario)) else "known"


def tag_parts(exam: dict | None, runs: list[dict]) -> list[dict]:
    """RunScore.part on every run when the exam has a frozen first-time block; untouched otherwise. A graduated task's
    scenario is known."""
    if not frozen(exam):
        return runs
    grad = set(graduated_tids(exam))
    return [{**r, "part": "known" if (tid_of(r["scenarioId"]) in grad) else part_of(r["scenarioId"])} for r in runs]


# ------------------------------------------------------------------------------------------------ power plan
def known_dev_cells(exam: dict) -> int:
    """Known dev cells per library: L2-off (dev_reps) + L2-on (dev_on_reps), P4a and graduated."""
    scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]] + graduated_scenarios(exam)
    dr = exam.get("dev_reps") or {}
    reg = set(((dr.get("regression") or {}).get("scenarios")) or ())
    off = sum((int(dr["regression"]["reps"]) if s in reg else int(dr["default"])) if dr else int(exam["reps"]) for s in scen)
    return off + len(scen) * len(exam.get("dev_on_reps") or [0])


def known_se(exam: dict, sd: float, split: str = "dev") -> float:
    """Analytic SE of the known part's scenario-mean paired delta: sd on every non-regression scenario (0 on the
    saturated regression scenarios, D39/D40), divided by its reps, over k scenarios."""
    scen = [f"{exam['task']}/{c}/{p}" for c in exam["conditions"] for p in exam["profiles"]] + graduated_scenarios(exam)
    if split == "heldout":
        return sd * math.sqrt(sum(1 / int(exam["reps"]) for s in scen if s not in _regression(exam))) / len(scen)
    dr = exam.get("dev_reps") or {}
    var = sum(sd ** 2 / (int(dr["default"]) if dr else int(exam["reps"])) for s in scen if s not in _regression(exam))
    return math.sqrt(var) / len(scen)


def _regression(exam: dict) -> set[str]:
    return set((((exam.get("dev_reps") or {}).get("regression") or {}).get("scenarios")) or ())


def plan_power(exam: dict, dev: list[str], heldout: list[str], specs: dict | None = None) -> dict:
    """R and the pre-registered non-inferiority tolerances, fixed at the freeze from the drawn split (never a score).

    F's SE (uniform R): sd / sqrt(R x k_F) with sd the lineage-2 per-scenario paired sd (docs/findings/data/l3_power.py,
    ~0.215). R is the largest in [min_reps, max_reps] with first-time dev cells per library (k_F x (R + |dev_on_reps|))
    <= budget_frac x known dev cells per library; below min_reps the plan says so (`over_budget`). SE_K is the known
    part's pre-registered SE (`power.se_k`, lineage 3: 0.0123 from the rule's power table), else the analytic one.
    tol = z_ni x SE (z_ni 2.56: a truly equal candidate passes non-inferiority 90 % of the time at the one-sided 90 %
    lower bound). Held-out: SE of the champion-vs-seed paired held-out delta with the same sd and the held-out reps.
    `specs` adds task specs the exam does not name (D72: the tasks carried sealed, read inside the Vault).
    A batch below draw.min_tasks (the D72 fallback) is marked in the plan (`fallback`, `note`): same formulas, fewer
    dev tasks, so a wider SE_F, tolerance and MDE; F dev rests on that many tasks."""
    b = block(exam) or {}
    pw = {**DEFAULT_POWER, **(b.get("power") or {})}
    sd = float(pw["sd"])
    tasks = {**(b.get("tasks") or {}), **(specs or {})}
    k_f = sum(len(task_scenarios(t, tasks[t])) for t in dev)
    k_fh = sum(len(task_scenarios(t, tasks[t])) for t in heldout)
    n_on = len(b.get("dev_on_reps") or [0])
    known = known_dev_cells(exam)
    cap = float(pw["budget_frac"]) * known
    R = int(pw["max_reps"])
    while R > int(pw["min_reps"]) and k_f * (R + n_on) > cap:
        R -= 1
    over = k_f * (R + n_on) > cap
    se_k = float(pw.get("se_k") or known_se(exam, sd))
    se_f = sd / math.sqrt(R * k_f) if k_f else float("nan")
    se_kh = float(pw.get("se_k_heldout") or known_se(exam, sd, "heldout"))
    se_fh = sd / math.sqrt(R * k_fh) if k_fh else float("nan")
    z = float(pw["z_ni"])
    r4 = lambda x: round(float(x), 4)  # noqa: E731
    n = len(dev) + len(heldout)
    fb = {}
    if fallback(b.get("draw"), n):
        fb = {"fallback": f"{n}-task (D72)",
              "note": f"F dev rests on {len(dev)} task{'' if len(dev) == 1 else 's'}; generalization claims need held-out"}
    return {**fb, "R": R, "heldout_reps": R, "k_f": k_f, "k_f_heldout": k_fh, "sd": sd,
            "ft_dev_cells_per_library": k_f * (R + n_on), "known_dev_cells_per_library": known,
            "cost_frac": r4(k_f * (R + n_on) / known) if known else None, "budget_frac": float(pw["budget_frac"]),
            "over_budget": over,
            "se_k": r4(se_k), "se_f": r4(se_f), "se_o": r4(0.5 * math.hypot(se_k, se_f)),
            "tol_k": r4(z * se_k), "tol_f": r4(z * se_f),
            "se_k_heldout": r4(se_kh), "se_f_heldout": r4(se_fh),
            "tol_k_heldout": r4(z * se_kh), "tol_f_heldout": r4(z * se_fh),
            "mde80_f": r4((float(pw["z_gate"]) + float(pw["z_power"])) * se_f),
            "mde80_o": r4((float(pw["z_gate"]) + float(pw["z_power"])) * 0.5 * math.hypot(se_k, se_f)),
            "z_ni": z, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}


FALLBACK_KEYS = {"min_tasks", "min_dev", "sealed_carried"}


def check_fallback(draw: dict | None) -> dict | None:
    """The exam's `first_time.draw.fallback` (D72), validated, or None. min_tasks in [min_heldout + min_dev,
    draw.min_tasks), min_dev >= 1, sealed_carried "heldout" (or absent: carried tasks join the draw as in D44)."""
    d = {**DEFAULT_DRAW, **(draw or {})}
    fb = d.get("fallback")
    if fb is None:
        return None
    if not isinstance(fb, dict) or set(fb) - FALLBACK_KEYS:
        raise FirstTimeError(f"first_time.draw.fallback {fb!r}: want a dict of {sorted(FALLBACK_KEYS)}")
    lo, dev = int(fb.get("min_tasks", 3)), int(fb.get("min_dev", 1))
    if dev < 1 or not int(d["min_heldout"]) + dev <= lo < int(d["min_tasks"]):
        raise FirstTimeError(f"first_time.draw.fallback: min_tasks {lo} must be in [min_heldout + min_dev, "
                             f"draw.min_tasks {d['min_tasks']}) with min_dev {dev} >= 1")
    if fb.get("sealed_carried") not in (None, "heldout"):
        raise FirstTimeError(f"first_time.draw.fallback.sealed_carried {fb['sealed_carried']!r}: want \"heldout\"")
    return {"min_tasks": lo, "min_dev": dev, "sealed_carried": fb.get("sealed_carried")}


def fallback(draw: dict | None, n: int) -> dict | None:
    """D72: the exam's fallback when it applies to a batch of n tasks (fallback.min_tasks <= n < draw.min_tasks), else
    None. Without the key (every lineage up to 3) always None."""
    fb = check_fallback(draw)
    d = {**DEFAULT_DRAW, **(draw or {})}
    return fb if fb and fb["min_tasks"] <= n < int(d["min_tasks"]) else None


def split_sizes(n: int, draw: dict | None = None, sealed: int = 0) -> tuple[int, int]:
    """(heldout, dev) of n validated tasks: max(min_heldout, round(frac x n)) held out; refuses n < min_tasks.

    D72: with the exam's `draw.fallback`, a batch of fallback.min_tasks <= n < min_tasks is split too, leaving at
    least fallback.min_dev dev tasks (else at least 2). `sealed` tasks (carried sealed from the previous lineage) are
    held out first, so the held-out side is at least that many; the Vault refuses a split that would have to unseal
    one into dev."""
    d = {**DEFAULT_DRAW, **(draw or {})}
    fb = fallback(draw, n)
    if n < (fb["min_tasks"] if fb else int(d["min_tasks"])):
        raise FirstTimeError(f"{n} validated first-time task(s): the split needs at least {d['min_tasks']}"
                             + (f" (or {check_fallback(draw)['min_tasks']} with the D72 fallback)" if check_fallback(draw) else ""))
    min_dev = fb["min_dev"] if fb else 2
    h = max(int(d["min_heldout"]), int(round(float(d["heldout_frac"]) * n)), int(sealed))
    if n - h < min_dev:
        raise FirstTimeError(f"{n} tasks leave {n - h} first-time-dev task(s) after {h} held out"
                             + (f" ({sealed} carried sealed, held out first)" if sealed else "") + f": need at least {min_dev}")
    return h, n - h


def sealed_carry(exam: dict | None) -> dict | None:
    """D72: the block's `sealed_carry` ({"lineage": m, "tasks": k}): k never-scored held-out tasks of lineage m that
    stay in the Vault and are held out again (scripts/lineages.py writes it; vault ft-draw re-seals them)."""
    sc = ((exam or {}).get("first_time") or {}).get("sealed_carry")
    return sc if isinstance(sc, dict) and int(sc.get("tasks") or 0) > 0 else None


def promotion_parts(exam: dict | None) -> dict | None:
    """The core's rule.parts for a frozen first-time block (O = 1/2 K + 1/2 F, tolerances fixed at the freeze)."""
    if not frozen(exam):
        return None
    p = block(exam).get("plan") or {}
    return {"known": {"weight": 0.5, "tol": p["tol_k"], "heldoutTol": p["tol_k_heldout"], "bar": True},
            "first_time": {"weight": 0.5, "tol": p["tol_f"], "heldoutTol": p["tol_f_heldout"], "opaque": True}}


# ------------------------------------------------------------------------------------------------ bundles, packages
def tasks_root() -> Path:
    return Path(os.environ.get("JH_TASKS_DIR", str(REPO / "tasks")))


def bundle_tids(exam: dict | None, run: Path | None = None) -> dict[str, Path]:
    """TID -> package dir a box bundle may carry: first-time-dev and graduated tasks from the repo's tasks/, and a
    first-time-held-out task only after the Vault released it at the final (RUN/heldout/tasks/<TID>). Never the whole
    tasks/ dir (validation-only or sealed tasks stay off the boxes)."""
    out = {t: tasks_root() / t for t in dev_tids(exam) + graduated_tids(exam)}
    # L13 DYNAMICS block (exam key `dynamics`, B3): its packages are public known tasks like the graduated ones
    dyn = (exam or {}).get("dynamics") or {}
    out.update({t: tasks_root() / t for t in sorted(dyn.get("tasks") or {}) if TID_RE.match(str(t))})
    # L14 Gate 3 (R2-FA2-B): separately authored dynamics practice packages under `dynamics.train.tasks`
    out.update({t: tasks_root() / t for t in sorted((dyn.get("train") or {}).get("tasks") or {})
                if TID_RE.match(str(t))})
    if run is not None:
        rel = Path(run) / "heldout" / "tasks"
        if (Path(run) / "vault-ft-release.json").exists() and rel.is_dir():
            out.update({d.name: d for d in sorted(rel.iterdir()) if d.is_dir() and TID_RE.match(d.name)})
    return out


def task_words(task_json: dict) -> list[str]:
    """Distinctive words of a task (title, objects, goal, challenge text) for leak checks; >= 5 letters, lowercase."""
    text = " ".join(str(task_json.get(k) or "") for k in ("title", "goal", "setting"))
    text += " " + " ".join(str(o if isinstance(o, str) else json.dumps(o)) for o in task_json.get("objects") or [])
    text += " " + " ".join(str(c.get("what") or "") for c in task_json.get("challenges") or [] if isinstance(c, dict))
    common = {"robot", "table", "place", "should", "there", "their", "which", "while", "about", "after", "before",
              "every", "where", "other", "these", "those", "light", "lighting", "station", "bench"}
    return sorted({w for w in re.findall(r"[a-z]{5,}", text.lower()) if w not in common})
