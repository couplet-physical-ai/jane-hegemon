"""The first-time task kit: one episode spec per (task, condition, profile, seed), from the task's own package.

    from tasks.kit import base_episode
    spec = base_episode(Path("tasks/<TID>"), "v:occluded", "hard", 960056)

`base_episode` is the interface stage/ftexam.py (ft-plumbing) compiles first-time cells with (the contract,
/data/jane-hegemon/briefs/first-time-contract.md "Interface: kit <-> compile"): deterministic, side-effect free, reads
only `task_dir`; it never sets hooks / jev / crystal / floor / cell_key / jh (the compiler owns them). The returned spec
is a learning.eval.batch episode spec for the scripted station routine; the box side (tasks.kit.register, run through
`python -m tasks.kit.batch`, the spec's `batch_module`) registers the task with learning.eval from the same task.json
and writes the episode's Isaac stage from the task's setting layer plus this seed's layout.

Pure stdlib (the devbox compiles plans without the lab's deps). tasks/README.md documents the package format.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # tasks/
TID_RE = re.compile(r"^T\d{3,4}$")
PROFILES = ("reg", "hard")
BATCH_MODULE = "tasks.kit.batch"
SETTING = "isaac/setting.usda"                       # the task's Isaac setting layer (tasks.kit.build, committed)
# fields the compiler owns; base_episode never sets them (the contract)
COMPILER_FIELDS = ("hooks", "jev", "crystal", "floor", "cell_key", "jh")


def load(task_dir: Path) -> dict:
    """task.json of a task package (validated: id, conditions, profiles)."""
    task_dir = Path(task_dir)
    t = json.loads((task_dir / "task.json").read_text())
    tid = t.get("id")
    if not TID_RE.match(str(tid or "")) or tid != task_dir.name:
        raise ValueError(f"{task_dir}: task.json id {tid!r} must be T\\d{{3,4}} and equal the dir name")
    if not t.get("conditions") or t["conditions"][0] != "nominal":
        raise ValueError(f"{tid}: conditions must start with 'nominal'")
    if tuple(t.get("profiles") or ()) != PROFILES:
        raise ValueError(f"{tid}: profiles must be {list(PROFILES)}")
    return t


def file_sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def cell_index(task: dict, condition: str, profile: str) -> int:
    """Cell index inside a task (the contract's seeds): condition index x 2 + profile index."""
    return task["conditions"].index(condition) * 2 + PROFILES.index(profile)


def seed_for(task: dict, condition: str, profile: str, offset: int, base: int = 960000) -> int:
    """seed = base + 20 x cell index + offset (dev range by default; validation offsets +16..+19)."""
    if not 0 <= int(offset) < 20:
        raise ValueError(f"offset {offset} outside 0..19")
    return base + 20 * cell_index(task, condition, profile) + int(offset)


def _rot_z(deg: float) -> list[float]:
    """quaternion (w, x, y, z) of a yaw."""
    h = math.radians(deg) / 2
    return [math.cos(h), 0.0, 0.0, math.sin(h)]


def _merge(a: dict, b: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in a.items()}
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def layout(task: dict, condition: str, seed: int) -> dict:
    """The props' poses (stage frame) and the light changes for one (condition, seed): the task's nominal layout, the
    condition's overrides merged on top, each item jittered by its own ranges with a generator seeded by (task, seed).
    {"items": {name: {"at": [x, y, z], "yaw_deg", "orient": [w, x, y, z], "absent": bool}}, "lights": {...}}."""
    lay = task.get("layout") or {}
    cond = (lay.get("conditions") or {}).get(condition) or {}
    items = _merge(lay.get("items") or {}, cond.get("items") or {})
    # str seeds hash deterministically (sha512), every Python; a trial arm (`variant_of`, D87) draws its base task's
    # jitter, so its episode at a seed is the base task's but for what the arm changes
    rng = random.Random(f"{task.get('variant_of') or task['id']}|{int(seed)}")
    out = {}
    # items placed relative to another item ("rel": a parcel inside a tote) come after the items they ride on
    order = sorted(items, key=lambda n: (1 if items[n].get("rel") else 0, n))
    for name in order:
        it = items[name]
        if it.get("absent"):
            out[name] = {"absent": True}
            continue
        jx, jy = (it.get("jitter_xy") or [0.0, 0.0])
        dx, dy = rng.uniform(-jx, jx), rng.uniform(-jy, jy)
        dyaw = rng.uniform(-1, 1) * float(it.get("jitter_yaw_deg") or 0.0)
        lx, ly = float(it["at"][0]) + dx, float(it["at"][1]) + dy
        yaw = float(it.get("yaw_deg") or 0.0) + dyaw
        if it.get("rel"):                      # "at" is in the frame of the item it rides on (its pose this seed)
            base = out[it["rel"]]
            c, s = math.cos(math.radians(base["yaw_deg"])), math.sin(math.radians(base["yaw_deg"]))
            lx, ly = base["at"][0] + c * lx - s * ly, base["at"][1] + s * lx + c * ly
            yaw += base["yaw_deg"]
        at = [round(lx, 5), round(ly, 5), round(float(it["at"][2]), 5)]
        yaw = round(yaw, 3)
        q = _rot_z(yaw)
        if it.get("rpy_deg"):                    # a fixed tilt (e.g. a part lying on its side), then the yaw
            q = _quat_mul(q, _rpy_quat(*it["rpy_deg"]))
        out[name] = {"at": at, "yaw_deg": yaw, "orient": [round(v, 6) for v in q]}
    # opt-in (L13 T1301 1A as built): "one_of" = [{"items": [names], "dz": [lo, hi]}]: one item of the group, drawn
    # per seed, raised by a uniform dz (a probe left proud in its bore). Drawn after every item, so a layout without
    # the key draws exactly as before; a condition's own "one_of" (also []) replaces the task's
    for grp in (cond["one_of"] if "one_of" in cond else (lay.get("one_of") or [])):
        names = [n for n in grp["items"] if n in out and not out[n].get("absent")]
        if not names:
            continue
        n = names[rng.randrange(len(names))]
        out[n]["at"][2] = round(out[n]["at"][2] + rng.uniform(float(grp["dz"][0]), float(grp["dz"][1])), 5)
    lights = _merge(lay.get("lights") or {}, cond.get("lights") or {})
    return {"items": out, "lights": lights, "joints": _merge(lay.get("joints") or {}, cond.get("joints") or {})}


def _rpy_quat(r: float, p: float, y: float) -> list[float]:
    cr, sr = math.cos(math.radians(r) / 2), math.sin(math.radians(r) / 2)
    cp, sp = math.cos(math.radians(p) / 2), math.sin(math.radians(p) / 2)
    cy, sy = math.cos(math.radians(y) / 2), math.sin(math.radians(y) / 2)
    return [cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy]


def _quat_mul(a: list[float], b: list[float]) -> list[float]:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return [w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2]


def realism_sha(task_dir: Path) -> str | None:
    """sha256 over the level-2 realism layer and its baked maps (tasks.kit.realism, D55); None if there is no layer."""
    task_dir = Path(task_dir)
    layer = task_dir / "isaac" / "realism.usda"
    if not layer.exists():
        return None
    h = hashlib.sha256()
    for p in [layer, *sorted((task_dir / "isaac" / "realism").glob("*.jpg"))]:
        h.update(p.name.encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def base_episode(task_dir: Path, condition: str, profile: str, seed: int) -> dict:
    """The learning.eval.batch episode spec of one episode of the task (see the module doc). Raises ValueError for an
    unknown condition or profile."""
    task_dir = Path(task_dir)
    t = load(task_dir)
    if condition not in t["conditions"]:
        raise ValueError(f"{t['id']}: unknown condition {condition!r} (task.json conditions {t['conditions']})")
    if profile not in t["profiles"]:
        raise ValueError(f"{t['id']}: unknown profile {profile!r}")
    backend = (t.get("backend") or {}).get(condition, "isaac")
    if backend != "isaac":
        raise ValueError(f"{t['id']}/{condition}: backend {backend!r} (the kit runs Isaac cells; MuJoCo routing is not built)")
    seed = int(seed)
    sha = (t.get("scene_sha256") or {})
    setting = task_dir / SETTING
    if setting.exists() and sha.get("isaac") and file_sha(setting) != sha["isaac"]:
        raise ValueError(f"{t['id']}: {SETTING} does not match task.json scene_sha256.isaac (rebuild: python3 -m tasks.kit.build {t['id']})")
    if int(t.get("dressing_level") or 1) >= 2:   # D55: the realism layer (and its baked maps) as pinned
        if realism_sha(task_dir) != sha.get("realism"):
            raise ValueError(f"{t['id']}: isaac/realism.usda does not match task.json scene_sha256.realism "
                             f"(rebuild: python3 -m tasks.kit.realism.build {t['id']})")
    if int(t.get("dressing_level") or 1) >= 3:   # D66: the level-3 layer (and its printed labels) as pinned
        from .realism.level3 import realism3_sha   # noqa: PLC0415
        if realism3_sha(task_dir) != sha.get("realism3"):
            raise ValueError(f"{t['id']}: isaac/realism3.usda does not match task.json scene_sha256.realism3 "
                             f"(rebuild: python3 -m tasks.kit.realism.level3 {t['id']})")
    if int(t.get("dressing_level") or 1) in (4, 7, 8):   # level 4: the light and carton-mesh layer as pinned (7, 8 too)
        from .realism.level4 import realism4_sha   # noqa: PLC0415
        if realism4_sha(task_dir) != sha.get("realism4"):
            raise ValueError(f"{t['id']}: isaac/realism4.usda does not match task.json scene_sha256.realism4 "
                             f"(rebuild: python3 -m tasks.kit.realism.level4 {t['id']})")
    if int(t.get("dressing_level") or 1) == 5:   # D79: level 5 (level 4 + real item meshes) as pinned
        from .realism.level5 import realism5_sha   # noqa: PLC0415
        if realism5_sha(task_dir) != sha.get("realism5"):
            raise ValueError(f"{t['id']}: isaac/realism5.usda does not match task.json scene_sha256.realism5 "
                             f"(rebuild: python3 -m tasks.kit.realism.level5 {t['id']})")
    if int(t.get("dressing_level") or 1) in (7, 8):   # D99 notes 10-11: level 7 (level 4 + worn, finished objects) as
        # pinned; level 8 (D99 note 20) composes the same level-7 layer
        from .realism.level7 import realism7_sha   # noqa: PLC0415
        if realism7_sha(task_dir) != sha.get("realism7"):
            raise ValueError(f"{t['id']}: isaac/realism7.usda does not match task.json scene_sha256.realism7 "
                             f"(rebuild: python3 -m tasks.kit.realism.level7 {t['id']})")
    if int(t.get("dressing_level") or 1) == 6:   # D87: level 6 (level 4 + an authored hero) as pinned
        from .realism.level6 import realism6_sha   # noqa: PLC0415
        if realism6_sha(task_dir) != sha.get("realism6"):
            raise ValueError(f"{t['id']}: isaac/realism6.usda does not match task.json scene_sha256.realism6 "
                             f"(rebuild: python3 -m tasks.kit.realism.level6 {t['id']})")
    kit = {"tid": t["id"], "condition": condition, "profile": profile, "seed": seed, "scene_sha256": sha,
           "layout": layout(t, condition, seed), "task_json_sha256": file_sha(task_dir / "task.json")}
    return {"task": t["id"], "policy": "scripted", "seed": seed, "holdout_index": None, "dev": True,
            "params": {"kit": kit}, "chaos": None, "video": False, "level": 1,
            "batch_module": BATCH_MODULE, "scene_sha256": sha,
            "horizon_s": float(t.get("horizon_s") or 120.0), "episode_timeout_s": int(t.get("episode_timeout_s") or 2400),
            "ft_condition": condition, "ft_profile": profile,
            # what floor.escalation names the station in Jane's messages (Veil-linted there; never the id)
            "ft_station": str(t.get("station_label") or "")}


def task_dirs(root: Path | None = None) -> list[Path]:
    """Every task package under tasks/ (dirs named T\\d{3,4} with a task.json)."""
    root = Path(root or ROOT)
    return sorted(p for p in root.iterdir() if p.is_dir() and TID_RE.match(p.name) and (p / "task.json").exists())
