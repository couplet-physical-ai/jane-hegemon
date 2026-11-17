"""Per-cell sim-backend routing for lineage cells (D24; D33): which lanes, Isaac or MuJoCo, run a compiled cell.

Off unless the lineage's exam file carries the key (lineage 1 and 2 have none, so every cell stays on Isaac exactly as
before):

    "routing": {"stack": "jane", "mujoco": "gate", "scene_sha256": "<the MuJoCo scene digest the gate ran>"}

- `stack: "jane"`: lineage cells run Jane's stack (routine + floor hook + L1 library + profile faults), so a condition
  needs its Jane-stack gate as well as the scripted one (sim/mujoco/routing.py `route(..., stack="jane")`).
- `mujoco: "gate"`: a cell goes to MuJoCo exactly when `route(task, cond, require_parity=True, stack, l2_on)` says
  mujoco: the condition is ported, needs no RGB, passed the scripted parity gate and the Jane-stack L2-off gate
  (sim/parity/jane/GATE-n20.md), and the cell has L2 off. Everything else stays on Isaac: L2-on cells (day, dev-on),
  the RGB conditions, v1:pose_far, v2:pose_far, v2:cart_parked_badly.
- `scene_sha256`: the MuJoCo scene every routed episode must run (sim.mujoco.episode `expect_scene_sha256`; another
  scene makes the row invalid, never scored). With the exam file in the exam digest, it pins the MuJoCo world.

The route is a pure function of (the cell's REAL scenario, L2 on/off) under that key: never of the library, the
harness, the candidate, the phase or the seed, so both arms of every comparison run each cell on the same backend.
Held-out cells route by their real scenario (spec `floor.scenario`, set by the compiler from the Vault's release),
never by the token; nothing here writes either anywhere.
"""
from __future__ import annotations

import functools
import re

KEYS = ("stack", "mujoco", "scene_sha256")
STACKS = ("jane",)
MODES = ("gate",)
BACKENDS = ("isaac", "mujoco")


class RoutingError(ValueError):
    """An exam `routing` key this code does not implement (refused, never guessed)."""


def check(routing: dict | None) -> dict | None:
    """The exam's `routing` key, validated (None = off: everything on Isaac)."""
    if routing is None:
        return None
    if not isinstance(routing, dict):
        raise RoutingError(f"routing must be an object, got {type(routing).__name__}")
    extra = sorted(set(routing) - set(KEYS))
    if extra:
        raise RoutingError(f"routing: unknown key(s) {extra} (known: {list(KEYS)})")
    if routing.get("stack") not in STACKS:
        raise RoutingError(f"routing.stack {routing.get('stack')!r}: want one of {list(STACKS)}")
    if routing.get("mujoco") not in MODES:
        raise RoutingError(f"routing.mujoco {routing.get('mujoco')!r}: want one of {list(MODES)}")
    if not re.fullmatch(r"[0-9a-f]{64}", str(routing.get("scene_sha256") or "")):
        raise RoutingError("routing.scene_sha256: want the 64-hex MuJoCo scene digest the gate ran")
    return dict(routing)


def route_name(cond: str) -> str:
    """Exam condition -> sim.mujoco.routing's name (v1 conditions without the "v1:" prefix)."""
    return cond[3:] if cond.startswith("v1:") else cond


@functools.lru_cache(maxsize=512)
def _route(scenario: str, l2_on: bool, stack: str, mode: str) -> str:
    from sim.mujoco import routing as R  # noqa: PLC0415 - stdlib only; imported when routing is on

    parts = str(scenario).split("/")
    if len(parts) != 3:
        raise RoutingError(f"scenario {scenario!r}: want <task>/<cond>/<profile> (a real scenario, never a token)")
    task, cond, _profile = parts
    if mode != "gate":
        raise RoutingError(f"routing.mujoco {mode!r}")
    return R.route(task, route_name(cond), require_parity=True, stack=stack, l2_on=bool(l2_on))["backend"]


def route_scenario(scenario: str, l2_on: bool, routing: dict | None) -> str:
    """The backend of a cell of `scenario` (the real one) with L2 on/off under the exam's routing key."""
    r = check(routing)
    if r is None:
        return "isaac"
    return _route(str(scenario), bool(l2_on), r["stack"], r["mujoco"])


def spec_scenario(spec: dict) -> str:
    """The real scenario of a compiled cell (stage.exam.compile_cells puts it in floor.scenario, also for held-out)."""
    return (spec.get("floor") or {}).get("scenario")


def spec_l2_on(spec: dict) -> bool:
    return (spec.get("crystal") or {}).get("l2") == "on"


def backend_for(spec: dict, routing: dict | None) -> str:
    """A compiled cell's backend: route_scenario(its real scenario, its L2) and nothing else."""
    if check(routing) is None:
        return "isaac"
    return route_scenario(spec_scenario(spec), spec_l2_on(spec), routing)


def split(specs: list[dict], routing: dict | None) -> dict[str, list[dict]]:
    """{backend: [spec, ...]} in the job's order (only backends that get cells)."""
    out: dict[str, list[dict]] = {}
    for s in specs:
        out.setdefault(backend_for(s, routing), []).append(s)
    return out


def table(exam: dict) -> dict[str, dict[str, str]]:
    """{scenario: {"off": backend, "on": backend}} for every dev scenario of an exam file (docs / tests)."""
    r = exam.get("routing")
    return {f"{exam['task']}/{c}/{p}": {"off": route_scenario(f"{exam['task']}/{c}/{p}", False, r),
                                        "on": route_scenario(f"{exam['task']}/{c}/{p}", True, r)}
            for c in exam["conditions"] for p in exam["profiles"]}
