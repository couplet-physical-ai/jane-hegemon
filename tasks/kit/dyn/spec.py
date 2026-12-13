"""DYNAMICS task packages (L13 build item B1): the R1 roll / stop cell and any later `kind: dynamics`
package. Pure stdlib: the devbox compiles plans and re-judges rows without numpy; the box runner (tasks.kit.dyn.runner)
uses the same functions, so the launcher draw, the seeds and the configs are bit-identical on both sides.

A dynamics package is a kit package (`tasks.kit.load` accepts it: id, conditions from `nominal`, profiles reg / hard)
with `"kind": "dynamics"` and a `dyn` block (task.json). Its world is written per episode by the box runner from the
lab tree's own stage (PhysicsScene, the OpenYAM cell) plus the package's table and ball; nothing in it is a limit,
clamp or bound (D103): the judge's ranges, figures and band are judged on saved states only (tasks.kit.dyn.judge).

    from tasks.kit.dyn import spec as DS
    t = DS.load(Path("tasks/<TID>"))
    s = DS.cell_seed(t, "nominal", "reg", 0)                  # 960000 + 20 x cell + offset (the kit's scheme)
    ep = DS.episode_spec(Path("tasks/<TID>"), "nominal", "reg", s, DS.reflex_library("jhlib_ab12cd34"))
    DS.attempts(t, ep["seed"], "reg")                         # the K attempts' launcher draws, in order

Seeds. The cell seed is the kit's (tasks.kit.seed_for: 960000 + 20 x (condition index x 2 + profile index) + offset),
keyed by (task, seed) like every first-time / graduated package (stage/seedcheck.py), so it never collides with a P4a
layout. Validation offsets +16..+19 (D41). Attempt k of the episode with seed S uses the attempt seed S x 8 + k (the
hook's tracker noise and the launcher both draw from it); the launcher's stream is `random.Random("<TID>/launch/<a>")`
(string seeding: stable across CPython versions and machines), so no research seed (0-2059, 1000-1199) ever gave the
same draw.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path

from tasks import kit as KIT

KIND = "dynamics"
BATCH_MODULE = "tasks.kit.dynbatch"
ATTEMPT_STRIDE = 8
SOURCES = ("library", "frdyn", "oracle", "trap04", "hold", "object")
PACKAGE_FILES = ("task.json", "ref/interface.json", "ref/trap04_knobs.json", "ref/frdyn.json", "ref/oracle.json",
                 "ref/trap04.json", "ref/jldyn_rs.abi3.so", "ref/oracle_rs.abi3.so", "__init__.py")
REFS = ("frdyn", "oracle", "trap04")
GATE_BASE = 980000   # the gates' own (task, seed) page: outside every split, FORBIDDEN, parity and held-out block


def is_dynamics(task: dict) -> bool:
    return str(task.get("kind") or "") == KIND


def load(task_dir: Path) -> dict:
    """task.json of a dynamics package (the kit's checks + the dyn block's own)."""
    t = KIT.load(Path(task_dir))
    if not is_dynamics(t):
        raise ValueError(f"{t['id']}: not a dynamics package (kind {t.get('kind')!r})")
    d = t.get("dyn") or {}
    for k in ("K", "worst_k", "lab_commit", "world", "tracker", "latency_s", "pace", "launcher", "judge", "reflex"):
        if k not in d:
            raise ValueError(f"{t['id']}: dyn.{k} missing")
    if int(d["worst_k"]) != math.ceil(int(d["K"]) / 3):
        raise ValueError(f"{t['id']}: dyn.worst_k must be ceil(K / 3) (ladder.md 1.4)")
    for c in t["conditions"]:
        if c not in d["latency_s"]:
            raise ValueError(f"{t['id']}: dyn.latency_s has no {c!r}")
    for p in t["profiles"]:
        if p not in d["pace"]:
            raise ValueError(f"{t['id']}: dyn.pace has no {p!r}")
    for p in t.get("exam_profiles") or t["profiles"]:
        if p not in t["profiles"]:
            raise ValueError(f"{t['id']}: exam profile {p!r} is not a profile")
    return t


def cell_seed(task: dict, condition: str, profile: str, offset: int) -> int:
    return KIT.seed_for(task, condition, profile, offset)


def attempt_seed(seed: int, k: int) -> int:
    return int(seed) * ATTEMPT_STRIDE + int(k)


def launch(task: dict, a_seed: int, profile: str) -> dict:
    """One attempt's launcher draw (ladder.md 1A, the xeng5 runner's launch_params with the package's own stream):
    side, release point p0 (station frame, m), target in the band, heading (+-jitter), speed by pace, v0, release time."""
    d = task["dyn"]
    L, band = d["launcher"], d["judge"]["band"]
    r = random.Random(f"{task['id']}/launch/{int(a_seed)}")
    side = L["sides"][r.randrange(len(L["sides"]))]
    if side == "front":
        p0 = [L["front_x"], r.uniform(*L["front_y"])]
    elif side == "left":
        p0 = [r.uniform(*L["side_x"]), L["side_y"]]
    else:
        p0 = [r.uniform(*L["side_x"]), -L["side_y"]]
    tgt = [r.uniform(band[0], band[1]), r.uniform(-band[2], band[2])]
    hd = math.atan2(tgt[1] - p0[1], tgt[0] - p0[0]) + math.radians(r.uniform(-L["heading_jitter_deg"], L["heading_jitter_deg"]))
    sp = r.uniform(*d["pace"][profile])
    return dict(seed=int(a_seed), side=side, p0=p0, target=tgt, heading_deg=math.degrees(hd), speed=sp,
                v0=[sp * math.cos(hd), sp * math.sin(hd)], release=r.uniform(*L["release_s"]), pace=profile)


def attempts(task: dict, seed: int, profile: str) -> list[dict]:
    return [launch(task, attempt_seed(seed, k), profile) for k in range(int(task["dyn"]["K"]))]


def tracker_for(task: dict, source: str) -> dict:
    """The tracker apparatus of a cell: the public nominal (P-4) for every source but the oracle (exact: every tick,
    no delay, no noise, no drops: the "possible" line, ladder.md 4)."""
    if source == "oracle":
        return dict(rate_hz=float(task["dyn"]["rate_hz"]), latency_s=0.0, sigma_m=1e-6, dropout=0.0, outlier=0.0,
                    outlier_r_m=0.05)
    return dict(task["dyn"]["tracker"])


def interface(task_dir: Path) -> dict:
    t = load(task_dir)
    return json.loads((Path(task_dir) / t["dyn"]["reflex"]["interface"]).read_text())


def public_config(task_dir: Path, condition: str) -> dict:
    """What every reflex is given (the library's, FR-dyn's, the oracle's): the robot description, park pose, recorded
    torque ceilings (reference data, never enforced), table height and ball radius in the task frame, the judged band,
    the joint reference ranges (rad; for the controls layer, D103), the tracker's public nominal and the cell's
    action latency."""
    t = load(task_dir)
    d = t["dyn"]
    cfg = dict(interface(task_dir))
    cfg.update(sigma_m=float(d["tracker"]["sigma_m"]), action_latency_s=float(d["latency_s"][condition]),
               tracker=dict(d["tracker"]), rate_hz=float(d["rate_hz"]),
               joint_ref_rad={k: [math.radians(x) for x in v] for k, v in d["judge"]["joint_ref_deg"].items()})
    return cfg


def ref_manifest(task_dir: Path, name: str) -> dict:
    t = load(task_dir)
    return json.loads((Path(task_dir) / t["dyn"]["references"][name]).read_text())


def ref_config(task_dir: Path, name: str, condition: str) -> dict:
    """A frozen reference's (FR-dyn) or the oracle's reflex config: trap@0.4's interface + knobs, then the manifest's
    overrides; the latency is the cell's unless the manifest fixes it (FR-dyn: a fixed latency offset)."""
    m = ref_manifest(task_dir, name)
    cfg = dict(interface(task_dir))
    cfg.update(json.loads((Path(task_dir) / m["knobs"]).read_text()))
    cfg["action_latency_s"] = float(load(task_dir)["dyn"]["latency_s"][condition])
    cfg.update(m.get("override") or {})
    return cfg


def reflex_library(lib_prefix: str) -> dict:
    """The candidate's reflex: the arm's library installed on the box as ~/jh/libs/<prefix> (stage/box.py
    install_library); the runner resolves library/build.json's artifact there."""
    return {"source": "library", "lib_prefix": str(lib_prefix)}


def gate_seed(task: dict, condition: str, profile: str, offset: int) -> int:
    """A gate cell's seed: GATE_BASE + 20 x cell + offset (offset 0..19). The exam's compiler refuses these seeds
    (stage/exam.py check_seed: not a split seed), so a gate run can never stand in for, or collide with, a scored cell."""
    if not 0 <= int(offset) < 20:
        raise ValueError(f"gate offset {offset}: 0..19")
    return GATE_BASE + 20 * KIT.cell_index(task, condition, profile) + int(offset)


def reflex_ref(name: str) -> dict:
    if name not in REFS:
        raise ValueError(f"unknown reference {name!r}")
    return {"source": name}


def reflex_hold() -> dict:
    return {"source": "hold"}


def episode_spec(task_dir: Path, condition: str, profile: str, seed: int, reflex: dict, rep: int = 0) -> dict:
    """One dynamics episode (K attempts in one server, fixed order): the lane spec tasks.kit.dynbatch runs. The
    compiler adds cell_key / jh like any cell; nothing here reads the box."""
    task_dir = Path(task_dir)
    t = load(task_dir)
    if condition not in t["conditions"]:
        raise ValueError(f"{t['id']}: unknown condition {condition!r}")
    if profile not in t["profiles"]:
        raise ValueError(f"{t['id']}: unknown profile {profile!r}")
    src = str((reflex or {}).get("source") or "")
    if src not in SOURCES:
        raise ValueError(f"reflex source {src!r}: want one of {SOURCES}")
    d = t["dyn"]
    seed = int(seed)
    dyn = {"tid": t["id"], "condition": condition, "profile": profile, "seed": seed, "rep": int(rep),
           "K": int(d["K"]), "lab_commit": d["lab_commit"], "physics_hz": int(t["physics_hz"]),
           "latency_s": float(d["latency_s"][condition]), "tracker": tracker_for(t, src), "reflex": dict(reflex),
           "attempts": attempts(t, seed, profile), "package_sha256": package_digest(task_dir),
           "task_json_sha256": KIT.file_sha(task_dir / "task.json")}
    return {"task": t["id"], "policy": "scripted" if src in ("library", "hold") else src, "seed": seed,
            "holdout_index": None, "dev": True, "params": {"dyn": dyn}, "chaos": None, "video": False, "level": 1,
            "batch_module": BATCH_MODULE, "kind": KIND, "horizon_s": float(t["horizon_s"]),
            "episode_timeout_s": int(t["episode_timeout_s"]), "ft_condition": condition, "ft_profile": profile,
            "ft_station": str(t.get("station_label") or "")}


TASK_JSON_DROP = ("validation", "validation_level1", "records", "records_lab", "authored_for", "origin", "jane_smoke",
                  "design_note", "notes", "note", "canary", "spare", "room_copied_from", "room_from", "derived_from",
                  "known_defects", "not_faithful", "authoring_note", "supersedes", "cut_before_admission",
                  "routine_history", "trial", "pool", "status", "challenges")


def _canon_package_bytes(rel: str, p: Path) -> bytes:
    """Canonical bytes of one PACKAGE_FILES member for package_digest, invariant to cellpkg's task_package_text
    stripping (stage/cellpkg.py drops authoring-record keys from task.json and docstrings/comments from *.py when
    shipping per-cell packages to a box). Pure stdlib (boxes do not carry stage/cellpkg.py)."""
    if not p.exists():
        return b"<absent>"
    if rel == "task.json":
        t = json.loads(p.read_text())
        for k in TASK_JSON_DROP:
            t.pop(k, None)
        return json.dumps(t, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if rel.endswith(".py"):
        from veil.code import strip_source   # noqa: PLC0415
        return strip_source(p.read_text()).strip().encode("utf-8")
    return p.read_bytes()


def package_digest(task_dir: Path) -> str:
    """sha256 over the package's files that decide an episode (path + bytes, fixed order): task.json, the interface,
    the knobs, both reference manifests and the frozen reflex object. The exam digest set carries it (B12)."""
    h = hashlib.sha256()
    for rel in PACKAGE_FILES:
        p = Path(task_dir) / rel
        h.update(rel.encode() + b"\0")
        h.update(_canon_package_bytes(rel, p))
        h.update(b"\0")
    return h.hexdigest()


def run_score(credits: list[float], worst_k: int | None = None) -> float:
    """½ mean + ½ mean of the worst ceil(K / 3) attempts (ladder.md 1.4; Amendments 9 / 11)."""
    c = [float(x) for x in credits]
    if not c:
        raise ValueError("no attempt credits")
    w = int(worst_k) if worst_k else math.ceil(len(c) / 3)
    lo = sorted(c)[:w]
    return 0.5 * sum(c) / len(c) + 0.5 * sum(lo) / len(lo)


def tasks_in(root: Path | None = None) -> list[Path]:
    """Every dynamics package under tasks/."""
    out = []
    for d in KIT.task_dirs(root):
        try:
            if is_dynamics(json.loads((d / "task.json").read_text())):
                out.append(d)
        except (OSError, ValueError):
            continue
    return out
