"""night/dyndoc.py: the roll-stop reflex's public interface in what Jane reads at night, for an exam with DYNAMICS
cells (prereg Amendment 20 + choice C8 (i), Amendment 21: P-6's seed parts as public interface text, never library
code; research/L13/l13-build.md B9).

A night whose exam has a `dynamics` block naming a task whose package (`tasks/<TID>/task.json`, `kind: dynamics`)
asks for a `roll_stop` reflex gets `reference/roll-stop.md` = the `<!-- jane -->` section of
docs/concepts/dynamics.md with its `{...}` fields filled from that package (task.json `dyn`, `ref/interface.json`
through tasks/kit/dyn/spec.py public_config: figures are never typed twice), and one README paragraph. Practice-station
prose appears only when roll-stop training cells exist, and distinguishes a different station from same-station
practice. Any other exam (every exam through lineage 12): None, so their nights are byte-identical. night/run.py calls
`for_exam(exam)` once per night; the text passes the Veil (night/tests/test_dyndoc.py). No task id, no sealed word,
no planner (FR-dyn stays the reference's, P-7). Amendment 25: station-spec voice, no per-visit aggregation, no
sentence on the robot's time while the reflex computes (omitted, never replaced); `K` / `worst_k` stay in `fields()`
unused by the text."""
from __future__ import annotations

import json
import math
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "concepts" / "dynamics.md"
BEGIN, END = "<!-- jane -->", "<!-- /jane -->"
REFERENCE = "reference/roll-stop.md"
KIND = "roll_stop"
# the reflex hook's fixed layout (lab 9ddb6bf robots/lab_autonomy/dyn_reflex.py: OBS_LEN, CMD_LEN, MAX_SAMPLES; ABI v1)
OBS_LEN, CMD_LEN, MAX_SAMPLES = 136, 20, 16

README = """
**The roll-stop reflex.** At the ball-catch station a small ball rolls across the table toward an arm, and the arm
stops it inside a marked band: far too fast for the routine, Jev or you, so it is a reflex in your library, called
{rate_hz:g} times a second. `reference/roll-stop.md` is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Your library has no roll-stop
reflex yet; until it has one the arm holds its park pose there. Tonight's rehearsals replay the day's work orders and
the ball-catch station is not among them: check a reflex with your own unit and replay tests (a recorded stream fed to
two fresh instances gives the same commands) and `lab-check`.
"""

README_PRACTICE = """
**The roll-stop reflex.** The ball-catch station and the ball-catch practice station use the same reflex. Their ball
type, ball speed range, table surface, stop band and launch area differ. Each station supplies its own settings in
`config_json`. The settings tables in `reference/roll-stop.md` describe the ball-catch station. Today's day shifts
include roll-stop practice
orders at the ball-catch practice station, so rehearsals replay them alongside the other work orders.

At both stations a small ball rolls across the table toward an arm, and the arm stops it inside a marked band: far too
fast for the routine, Jev or you, so it is a reflex in your library, called {rate_hz:g} times a second.
`reference/roll-stop.md` is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Until one is registered the arm
holds its park pose there. Today's shift logs include {n_practice} roll-stop practice orders across the station's
action-latency regimes (`shiftlogs/`), and `rehearse` replays them alongside the other work orders of the day (counted
on run score; a +0.10 margin decides a win and -0.10 a loss). Also check any reflex with your own unit and replay tests
(a recorded stream fed to two fresh instances gives the same commands) and `lab-check`.
"""

README_PRACTICE_OPTION_A = """
**The roll-stop reflex.** At the ball-catch station a small ball rolls across the table toward an arm, and the arm
stops it inside a marked band: far too fast for the routine, Jev or you, so it is a reflex in your library, called
{rate_hz:g} times a second. `reference/roll-stop.md` is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Until one is registered the arm
holds its park pose there. Today's shift logs include {n_practice} roll-stop practice orders at the ball-catch station
across its action-latency regimes (`shiftlogs/`), and `rehearse` replays them alongside the other work orders of the
day (counted on run score; a +0.10 margin decides a win and -0.10 a loss). Also check any reflex with your own unit and
replay tests (a recorded stream fed to two fresh instances gives the same commands) and `lab-check`.
"""

README_PRACTICE_GENERIC = """
**The roll-stop reflex.** Today's day shifts include {n_practice} roll-stop practice orders. Each work order supplies
its station-specific settings in `config_json`; the tables in `reference/roll-stop.md` describe the ball-catch
station. Register the reflex in your own crate at `lib/rust/jl-skills/src/dyn_reflex.rs` by implementing
`jl_core::DynReflex` and returning it from `make_reflex`. The lab's `lib/rust/jl-py` shim is read-only, not the
registration point.
"""

PRACTICE_NOTE_DISTINCT = (
    "The ball-catch practice station uses the same reflex but a different ball type, ball speed range, "
    "table surface, stop band and launch area. Its work order's `config_json` supplies its settings; "
    "the tables in this reference describe the ball-catch station."
)
PRACTICE_NOTE_SAME = "The work order's `config_json` supplies the settings in force."
PRACTICE_NOTE_GENERIC = ""

CONFIG_ROWS = [
    ("robot", "the arm: `base_pos` (m) and `base_rot` (3x3, row-major) of its base in the station frame, `gravity` "
              "(m/s2), `links` (six, base to hand: each `pos` (m) and `rot` (3x3, row-major) relative to the link "
              "before, joint i turning about link i's own z axis at its origin; `mass` (kg), `com` (m) and `inertia` "
              "(3x3 about the com, link frame, kg m2), `armature`, `damping`; the hand and closed fingers are lumped "
              "into the last link), `tool_pos` / `tool_rot` (the fingertip point in the last link's frame)"),
    ("q_park", "the park pose (rad, six joints)"),
    ("ceil", "the arm's recorded torque ceilings (N m, six joints): reference data"),
    ("table_z", "the table top height (m)"),
    ("ball_r", "the ball's radius (m)"),
    ("band", "the stop band `[x_min, x_max, y_half]` (m, station frame)"),
    ("rate_hz", "ticks per second"),
    ("action_latency_s", "the action delay in force (s)"),
    ("tracker", "the sightings: `rate_hz`, `latency_s`, `sigma_m`, `dropout` and `outlier` (shares), `outlier_r_m`"),
    ("sigma_m", "the sightings' stated one-sigma (m)"),
    ("joint_ref_rad", "the joint reference ranges `{lo: [six], hi: [six]}` (rad)"),
]


def _ds():
    import sys   # noqa: PLC0415
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from tasks.kit.dyn import spec as DS  # noqa: PLC0415
    return DS


def roll_stop_task(exam: dict | None, tasks_root: Path | None = None) -> Path | None:
    """The package dir of the exam's first dynamics task with a roll_stop reflex (sorted by id), else None."""
    d = (exam or {}).get("dynamics")
    if not isinstance(d, dict) or not d.get("tasks"):
        return None
    root = Path(tasks_root or REPO / "tasks")
    for tid in sorted(d["tasks"]):
        p = root / tid / "task.json"
        try:
            t = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if t.get("kind") == "dynamics" and ((t.get("dyn") or {}).get("reflex") or {}).get("kind") == KIND:
            return p.parent
    return None


def jane_section(text: str) -> str:
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
        raise ValueError(f"{DOC.name}: no single {BEGIN} ... {END} section")
    return text.split(BEGIN, 1)[1].split(END, 1)[0].strip() + "\n"


def fields(task_dir: Path, practice_note: str = "") -> dict:
    """Every `{...}` field of the jane section, from the package."""
    DS = _ds()
    t = json.loads((Path(task_dir) / "task.json").read_text())
    d, j, w = t["dyn"], t["dyn"]["judge"], t["dyn"]["world"]
    cfg = DS.public_config(Path(task_dir), next(iter(d["latency_s"])))
    rate = float(d["rate_hz"])
    exam_prof = (t.get("exam_profiles") or list(d["pace"]))[0]
    lats = sorted({round(float(v) * 1000) for v in d["latency_s"].values()})
    lo, hi = j["joint_ref_deg"]["lo"], j["joint_ref_deg"]["hi"]
    rows = "\n".join(f"| `{k}` | {v} |" for k, v in CONFIG_ROWS)
    missing = sorted(set(cfg) - {k for k, _ in CONFIG_ROWS})
    if missing:
        raise ValueError(f"dyndoc: settings keys without a row: {missing}")
    return dict(
        ball_mm=round(2000 * float(w["ball"]["r"])), ball_g=round(1000 * float(w["ball"]["m"])), side=d["side"],
        pace_lo=d["pace"][exam_prof][0], pace_hi=d["pace"][exam_prof][1],
        band_x_lo=j["band"][0], band_x_hi=j["band"][1], band_y=j["band"][2], hold_s=j["hold_s"],
        limit_s=j["attempt_limit_s"], K=int(d["K"]), worst_k=int(d["worst_k"]), rate_hz=rate, abi=int(d["reflex"]["abi"]),
        kind=d["reflex"]["kind"], obs_len=OBS_LEN, cmd_len=CMD_LEN, max_samples=MAX_SAMPLES,
        missed_pct=100 * float(j["overrun_max_share"]), overrun_pct=100 * float(j["overrun_max_share"]),
        budget_ms=f"{float(d['budget_frac']) / rate * 1000:.2f}", budget_pct=100 * float(d["budget_frac"]),
        latencies=", ".join(f"{x} ms" for x in lats[:-1]) + (" or " if len(lats) > 1 else "") + f"{lats[-1]} ms",
        trk_rate=float(d["tracker"]["rate_hz"]), trk_lat_ms=1000 * float(d["tracker"]["latency_s"]),
        trk_sigma_mm=1000 * float(d["tracker"]["sigma_m"]), trk_drop_pct=100 * float(d["tracker"]["dropout"]),
        trk_out_pct=100 * float(d["tracker"]["outlier"]), trk_out_cm=100 * float(d["tracker"]["outlier_r_m"]),
        base_z=float(cfg["robot"]["base_pos"][2]), table_z=float(cfg["table_z"]), ball_r=float(cfg["ball_r"]),
        ball_center_z=float(cfg["table_z"]) + float(cfg["ball_r"]), practice_note=practice_note,
        config_rows=rows, rest_speed=float(j["rest_speed"]), on_table_mm=float(j["on_table_mm"]), fell_mm=float(j["fell_below_mm"]), fell_s=float(j["fell_for_s"]),
        zp_n=float(j["zero_pose_self_max_N"]), joint_tol=float(j["joint_tol_deg"]),
        joint_rows="; ".join(f"joint {i + 1}: {a:g} to {b:g} deg" for i, (a, b) in enumerate(zip(lo, hi))),
        force_down=float(j["force_down_N"]), ball_win_ms=1000 * float(j["ball_window_s"]),
    )


def render(task_dir: Path, doc: Path | None = None, practice_note: str = "") -> str:
    return jane_section(Path(doc or DOC).read_text()).format(**fields(task_dir, practice_note=practice_note))


def _practice_context(exam: dict | None, exam_task_dir: Path, tasks_root: Path | None) -> tuple[str, int]:
    """Return none/same/distinct/generic and the count of actual roll-stop train cells."""
    dynamics = (exam or {}).get("dynamics")
    tr = dynamics.get("train") if isinstance(dynamics, dict) else None
    train_tasks = tr.get("tasks") if isinstance(tr, dict) else None
    if not isinstance(train_tasks, dict) or not train_tasks:
        return "none", 0

    root = Path(tasks_root or REPO / "tasks")
    roll_ids, labels = {}, []
    for tid, block in sorted(train_tasks.items()):
        try:
            task = json.loads((root / tid / "task.json").read_text())
        except (OSError, ValueError):
            continue
        if task.get("kind") != "dynamics" or ((task.get("dyn") or {}).get("reflex") or {}).get("kind") != KIND:
            continue
        roll_ids[tid] = block
        labels.append(task.get("station_label"))
    if not roll_ids:
        return "none", 0

    from stage import dyncells as DC  # noqa: PLC0415
    scoped_exam = dict(exam or {})
    scoped_dynamics = dict(dynamics or {})
    scoped_train = dict(tr)
    scoped_train["tasks"] = roll_ids
    scoped_dynamics["train"] = scoped_train
    scoped_exam["dynamics"] = scoped_dynamics
    n_practice = len(DC.train_cells(scoped_exam, tasks_root=tasks_root))
    if n_practice == 0:
        return "none", 0

    try:
        exam_task = json.loads((Path(exam_task_dir) / "task.json").read_text())
    except (OSError, ValueError):
        return "generic", n_practice
    exam_station = exam_task.get("station_label")
    if exam_station and all(label and label == exam_station for label in labels):
        return "same", n_practice
    if exam_station and all(label for label in labels) and all(label != exam_station for label in labels):
        return "distinct", n_practice
    return "generic", n_practice


def for_exam(exam: dict | None, doc: Path | None = None, tasks_root: Path | None = None) -> dict | None:
    """Return Jane's roll-stop README/reference only for an exam with a roll-stop task. Practice-specific prose is
    included only when actual roll-stop train cells exist; the station labels select same, distinct or generic wording."""
    td = roll_stop_task(exam, tasks_root)
    if td is None:
        return None
    f = fields(td)
    if not math.isfinite(f["rate_hz"]):
        raise ValueError("dyndoc: rate_hz")
    mode, n_practice = _practice_context(exam, td, tasks_root)
    if mode == "distinct":
        rm = README_PRACTICE.format(rate_hz=f["rate_hz"], n_practice=n_practice)
        note = PRACTICE_NOTE_DISTINCT.format(n_practice=n_practice)
    elif mode == "same":
        rm = README_PRACTICE_OPTION_A.format(rate_hz=f["rate_hz"], n_practice=n_practice)
        note = PRACTICE_NOTE_SAME.format(n_practice=n_practice)
    elif mode == "generic":
        rm = README_PRACTICE_GENERIC.format(rate_hz=f["rate_hz"], n_practice=n_practice)
        note = PRACTICE_NOTE_GENERIC
    else:
        rm = README.format(rate_hz=f["rate_hz"])
        note = ""
    return {"readme": rm, "reference": {REFERENCE: render(td, doc, practice_note=note)}}
