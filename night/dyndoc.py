"""night/dyndoc.py: the roll-stop reflex's public interface in what Jane reads at night, for an exam with DYNAMICS
cells (prereg Amendment 20 + choice C8 (i), Amendment 21: P-6's seed parts as public interface text, never library
code; research/L13/l13-build.md B9).

A night whose exam has a `dynamics` block naming a task whose package (`tasks/<TID>/task.json`, `kind: dynamics`)
asks for a `roll_stop` reflex gets `reference/roll-stop.md` = the `<!-- jane -->` section of
docs/concepts/dynamics.md with its `{...}` fields filled from that package (task.json `dyn`, `ref/interface.json`
through tasks/kit/dyn/spec.py public_config: figures are never typed twice), and one README paragraph. Practice
prose appears only when roll-stop training cells exist, and distinguishes a different station from same-station
practice.

Layout (R2-FA3-7-A1 b): one reference per station. The exam station's sheet is always `reference/roll-stop.md`. When the
roll-stop train tasks sit at other stations (distinct mode), each other station gets `reference/roll-stop-<slug>.md`,
the slug made from that station's name only (never a task id), rendered from that station's own package through the
same `fields()` / `public_config` path; every sheet carries the whole section, registration and export included, and
names the other sheets. The station name comes from the package's `station_label`, the ball's material from its
public `objects` entry (dropped if that entry does not match the package's ball). Same-station (option A), generic and
no-train nights keep the single `reference/roll-stop.md`. Any other exam (every exam through lineage 12): None, so their nights are byte-identical. night/run.py calls
`for_exam(exam)` once per night; the text passes the Veil (night/tests/test_dyndoc.py). No task id, no sealed word,
no planner (FR-dyn stays the reference's, P-7). Amendment 25: station-spec voice, no per-visit aggregation, no
sentence on the robot's time while the reflex computes (omitted, never replaced); `K` / `worst_k` stay in `fields()`
unused by the text."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "concepts" / "dynamics.md"
BEGIN, END = "<!-- jane -->", "<!-- /jane -->"
REFERENCE = "reference/roll-stop.md"
KIND = "roll_stop"
# the reflex hook's fixed layout (lab 9ddb6bf robots/lab_autonomy/dyn_reflex.py: OBS_LEN, CMD_LEN, MAX_SAMPLES; ABI v1)
OBS_LEN, CMD_LEN, MAX_SAMPLES = 136, 20, 16

README = """
**The roll-stop reflex.** At the {station} a small ball rolls across the table toward an arm, and the arm
stops it inside a marked band: far too fast for the routine, Jev or you, so it is a reflex in your library, called
{rate_hz:g} times a second. `reference/roll-stop.md` is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Your library has no roll-stop
reflex yet; until it has one the arm holds its park pose there. Tonight's rehearsals replay the day's work orders and
the {station} is not among them: check a reflex with your own unit and replay tests (a recorded stream fed to
two fresh instances gives the same commands) and `lab-check`.
"""

README_PRACTICE = """
**The roll-stop reflex.** {stations} use the same reflex. Each station uses its own ball and settings, given in
each work order's `config_json`; {sheets}. Today's day shifts include roll-stop work orders at {train_stations},
so rehearsals replay them alongside the other work orders.

At both stations a small ball rolls across the table toward an arm, and the arm stops it inside a marked band: far too
fast for the routine, Jev or you, so it is a reflex in your library, called {rate_hz:g} times a second.
Each station's reference is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Until one is registered the arm
holds its park pose there. Today's shift logs include {n_practice} roll-stop work orders at {train_stations}
across its usual action delays (`shiftlogs/`), and `rehearse` replays them alongside the other work orders of the day.
Also check any reflex with your own unit and replay tests (a recorded stream fed to two fresh instances gives the same
commands) and `lab-check`.
"""

README_PRACTICE_OPTION_A = """
**The roll-stop reflex.** At the {station} a small ball rolls across the table toward an arm, and the arm
stops it inside a marked band: far too fast for the routine, Jev or you, so it is a reflex in your library, called
{rate_hz:g} times a second. `reference/roll-stop.md` is its interface: how to register a reflex in your own crate
(`lib/rust/jl-skills/src/dyn_reflex.rs`, `make_reflex`, returning a `jl_core::DynReflex`), what the lab's read-only
`jl-py` shim exports (`abi_version()`, `Reflex`), the `obs` and `cmd` layouts, the time each call has, the ball
sightings, the settings your reflex is given and the station's operating requirements. Until one is registered the arm
holds its park pose there. Today's shift logs include {n_practice} roll-stop work orders at the {station}
across its usual action delays (`shiftlogs/`), and `rehearse` replays them alongside the other work orders of the day.
Also check any reflex with your own unit and replay tests (a recorded stream fed to two fresh instances gives the same
commands) and `lab-check`.
"""

README_PRACTICE_GENERIC = """
**The roll-stop reflex.** Today's day shifts include {n_practice} roll-stop work orders. Each work order supplies
its station-specific settings in `config_json`; the tables in `reference/roll-stop.md` describe the {station}.
Register the reflex in your own crate at `lib/rust/jl-skills/src/dyn_reflex.rs` by implementing
`jl_core::DynReflex` and returning it from `make_reflex`. The lab's `lib/rust/jl-py` shim is read-only, not the
registration point.
"""

# R2-FA3-7-A1 b: in distinct mode every station's reference names where the other stations' references are
PRACTICE_NOTE_DISTINCT = "Work orders at the {station} use the same reflex; `{sheet}` describes that station."
PRACTICE_NOTE_SAME = "The work order's `config_json` supplies the settings in force."
PRACTICE_NOTE_GENERIC = ""
# the kind's name when a package has no station label (the wording every station had before R2-FA3-7-A1)
STATION_DEFAULT = "ball-catch station"
SHEET_PREFIX, SHEET_SUFFIX = "reference/roll-stop-", ".md"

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
        station=station_name(t), ball_material=ball_material(t),
    )


def station_name(task: dict) -> str:
    """The station's name as the package's own `station_label` gives it (the part after the lab, "Exowatt Miami lab,
    <station>"); STATION_DEFAULT when the package has none. Never the task id."""
    label = str(task.get("station_label") or "").strip()
    name = label.rsplit(",", 1)[-1].strip() if label else ""
    if not name or re.search(r"\bT\d{3,4}\b", name):
        return STATION_DEFAULT
    return name[0].lower() + name[1:]


def ball_material(task: dict) -> str:
    """The ball's material word plus a space, from the package's public `objects` entry "<material> ball (<mm> mm,
    <g> g)" when its size and mass are the package's own ball; else "" (the material word is dropped, never guessed,
    never the internal collider name)."""
    w = task["dyn"]["world"]["ball"]
    mm, g = round(2000 * float(w["r"])), round(1000 * float(w["m"]))
    for o in task.get("objects") or []:
        m = re.fullmatch(r"([a-z]+) ball \((\d+) mm, (\d+) g\)", str(o).strip())
        if m and (int(m.group(2)), int(m.group(3))) == (mm, g):
            return m.group(1) + " "
    return ""


def sheet_name(station: str, taken: set[str]) -> str:
    """reference/roll-stop-<slug>.md for a station other than the exam's: the slug from the station's name only."""
    slug = re.sub(r"[^a-z0-9]+", "-", station.lower()).strip("-")
    name = f"{SHEET_PREFIX}{slug}{SHEET_SUFFIX}"
    i = 2
    while not slug or name in taken or re.search(r"\bt\d{3,4}\b", slug):
        slug, name = "", f"{SHEET_PREFIX}station-{i}{SHEET_SUFFIX}"
        if name not in taken:
            break
        i += 1
    return name


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def render(task_dir: Path, doc: Path | None = None, practice_note: str = "") -> str:
    return jane_section(Path(doc or DOC).read_text()).format(**fields(task_dir, practice_note=practice_note))


def _practice_context(exam: dict | None, exam_task_dir: Path, tasks_root: Path | None) -> tuple[str, int, dict]:
    """Return none/same/distinct/generic, the count of actual roll-stop train cells, and {station_label: package dir}
    of the roll-stop train stations (first package by sorted id per label)."""
    dynamics = (exam or {}).get("dynamics")
    tr = dynamics.get("train") if isinstance(dynamics, dict) else None
    train_tasks = tr.get("tasks") if isinstance(tr, dict) else None
    if not isinstance(train_tasks, dict) or not train_tasks:
        return "none", 0, {}

    root = Path(tasks_root or REPO / "tasks")
    roll_ids, labels, stations = {}, [], {}
    for tid, block in sorted(train_tasks.items()):
        try:
            task = json.loads((root / tid / "task.json").read_text())
        except (OSError, ValueError):
            continue
        if task.get("kind") != "dynamics" or ((task.get("dyn") or {}).get("reflex") or {}).get("kind") != KIND:
            continue
        roll_ids[tid] = block
        labels.append(task.get("station_label"))
        if task.get("station_label"):
            stations.setdefault(task["station_label"], root / tid)
    if not roll_ids:
        return "none", 0, {}

    from stage import dyncells as DC  # noqa: PLC0415
    scoped_exam = dict(exam or {})
    scoped_dynamics = dict(dynamics or {})
    scoped_train = dict(tr)
    scoped_train["tasks"] = roll_ids
    scoped_dynamics["train"] = scoped_train
    scoped_exam["dynamics"] = scoped_dynamics
    n_practice = len(DC.train_cells(scoped_exam, tasks_root=tasks_root))
    if n_practice == 0:
        return "none", 0, {}

    try:
        exam_task = json.loads((Path(exam_task_dir) / "task.json").read_text())
    except (OSError, ValueError):
        return "generic", n_practice, stations
    exam_station = exam_task.get("station_label")
    if exam_station and all(label and label == exam_station for label in labels):
        return "same", n_practice, stations
    if exam_station and all(label for label in labels) and all(label != exam_station for label in labels):
        return "distinct", n_practice, stations
    return "generic", n_practice, stations


def for_exam(exam: dict | None, doc: Path | None = None, tasks_root: Path | None = None) -> dict | None:
    """Return Jane's roll-stop README/reference(s) only for an exam with a roll-stop task. Practice-specific prose is
    included only when actual roll-stop train cells exist; the station labels select same, distinct or generic wording.
    Distinct mode: one reference per station, each rendered from its own package (module docstring)."""
    td = roll_stop_task(exam, tasks_root)
    if td is None:
        return None
    f = fields(td)
    if not math.isfinite(f["rate_hz"]):
        raise ValueError("dyndoc: rate_hz")
    mode, n_practice, stations = _practice_context(exam, td, tasks_root)
    if mode == "distinct":
        sheets = {REFERENCE: (f["station"], td)}
        taken = {REFERENCE}
        for _label, sdir in sorted(stations.items(), key=lambda kv: kv[1].name):
            name = station_name(json.loads((Path(sdir) / "task.json").read_text()))
            rel = sheet_name(name, taken)
            taken.add(rel)
            sheets[rel] = (name, sdir)
        train = [name for rel, (name, _) in sheets.items() if rel != REFERENCE]
        rm = README_PRACTICE.format(
            rate_hz=f["rate_hz"], n_practice=n_practice, stations="T" + _join([f"the {n}" for n, _ in sheets.values()])[1:],
            train_stations=_join([f"the {n}" for n in train]),
            sheets=_join([f"`{rel}` describes the {name}" for rel, (name, _) in sheets.items()]))
        refs = {}
        for rel, (name, sdir) in sheets.items():
            note = " ".join(PRACTICE_NOTE_DISTINCT.format(station=o, sheet=orel)
                            for orel, (o, _) in sheets.items() if orel != rel)
            refs[rel] = render(sdir, doc, practice_note=note)
        return {"readme": rm, "reference": refs}
    if mode == "same":
        rm = README_PRACTICE_OPTION_A.format(rate_hz=f["rate_hz"], n_practice=n_practice, station=f["station"])
        note = PRACTICE_NOTE_SAME
    elif mode == "generic":
        rm = README_PRACTICE_GENERIC.format(rate_hz=f["rate_hz"], n_practice=n_practice, station=f["station"])
        note = PRACTICE_NOTE_GENERIC
    else:
        rm = README.format(rate_hz=f["rate_hz"], station=f["station"])
        note = ""
    return {"readme": rm, "reference": {REFERENCE: render(td, doc, practice_note=note)}}
