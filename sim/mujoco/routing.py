"""Which backend a P4a condition can run on, and what it needs (D24; docs/concepts/backends.md).

needs: rgb (camera images a policy, Jane, Jev or a judge looks at), depth (the routine's own geometric depth), proprio
(joints, gripper), state (sim ground truth for setup and the referee). rgb -> Isaac only. A condition is MuJoCo-ready
when it is ported here (its world-side perturbation runs on the MuJoCo server) AND it passed the parity gate
(sim/parity/GATE.md; results in sim/parity/results/). Until it passes, the stage compiler keeps it on Isaac.

    python -m sim.mujoco.routing            the table (markdown)
"""
from __future__ import annotations

import json
from pathlib import Path

PARITY_DIR = Path(__file__).resolve().parents[1] / "parity" / "results"

BASE = ["depth", "proprio", "state"]
# condition -> (needs, mujoco port status, what the perturbation is on MuJoCo)
P4A: dict[str, tuple[list, str, str]] = {
    "nominal": (BASE, "ported", "-"),
    # chaos v1 (learning.chaos)
    "nudge_ball": (BASE, "ported", "praxrec.prop_velocity on the ball's free joint (bench-world velocity, rolling)"),
    "nudge_boat": (BASE, "ported", "praxrec.prop_velocity on the boat body"),
    "friction_low": (BASE, "ported", "ball static/dynamic mu override at model build (randomize ball keys)"),
    "different_ball": (BASE, "ported", "ball size variant d19 (19.02 mm, 8.16 g) at model build + the scenario's own re-placement"),
    "cart_offset": (BASE, "ported", "cart pose override at model build (every bench body moved rigidly)"),
    "pose_far": (BASE, "ported", "dish / ball pose override at model build + apply()"),
    "obstacle_mid_reach": (BASE, "ported", "world.spawn of a static 4x4x25 cm box mid-episode (mjSpec recompile, state kept)"),
    "distractors_near": (BASE, "ported", "two lab asset props (orb/lab-props, generated from the lab's USDs) attached at build at the scenario's spots"),
    "light_change": (["rgb", *BASE], "isaac-only", "rendering only (lights)"),
    "camera_noise": (["rgb", *BASE], "isaac-only", "RGB pixel noise (the routine's depth is untouched, but the condition exists for RGB)"),
    "camera_dropout": (["rgb", *BASE], "isaac-only", "RGB frame dropout"),
    # chaos v2 (learning.chaos.v2; families physics / compound / restart_* are never used here: AGENTS.md)
    "v2:pose_far": (BASE, "ported", "scene overrides (dish / ball) like v1 pose_far"),
    "v2:cart_parked_badly": (BASE, "ported", "cart override (scene family)"),
    "v2:stall_short": (BASE, "ported", "control stall: learning.chaos.v2.ops_temporal.StallOps on the MuJoCo server (trajectory clock; no camera)"),
    "v2:stall_long": (BASE, "ported", "control stall"),
    "v2:hand_block_path": (["rgb", *BASE], "isaac-only", "a human hand prop the hand checker / Jev see through cameras"),
    "v2:hand_steal_relocate": (["rgb", *BASE], "isaac-only", "a human hand prop the hand checker / Jev see through cameras"),
    "v2:missing_object": (BASE, "ported", "1-2 bench neighbours removed: the plan's prims deleted from the model at build (overrides.remove)"),
    "v2:camera_dropouts": (["rgb", *BASE], "isaac-only", "RGB"),
    "v2:light_flicker": (["rgb", *BASE], "isaac-only", "rendering only"),
}


def parity(cond: str) -> dict | None:
    f = PARITY_DIR / f"P4a__{cond.replace(':', '_')}.json"
    return json.loads(f.read_text()) if f.exists() else None


def route(task: str, cond: str, *, require_parity: bool = False) -> dict:
    """{backend, needs, why}. A probe / parity run asks with require_parity=False (it is how parity is measured);
    the stage compiler asks with require_parity=True."""
    if task != "P4a":
        return {"backend": "isaac", "needs": ["rgb", *BASE], "why": f"{task}: not ported to MuJoCo"}
    needs, status, what = P4A.get(cond, (["rgb", *BASE], "unknown", "unknown condition"))
    if "rgb" in needs:
        return {"backend": "isaac", "needs": needs, "why": f"needs rgb: {what}"}
    if status != "ported":
        return {"backend": "isaac", "needs": needs, "why": f"mujoco port {status}: {what}"}
    if require_parity:
        p = parity(cond)
        if not (p and p.get("pass")):
            st = ((p or {}).get("detail") or {}).get("status", "fail") if p else None
            return {"backend": "isaac", "needs": needs, "why": "parity gate not run yet" if not p else f"parity {st} (n={p.get('n')}, agree {p.get('agree')})"}
    return {"backend": "mujoco", "needs": needs, "why": what}


def table() -> str:
    rows = ["| condition | needs | MuJoCo port | parity | routes to |", "|---|---|---|---|---|"]
    for c, (needs, status, what) in P4A.items():
        p = parity(c)
        st = None if p is None else ((p.get("detail") or {}).get("status") or ("pass" if p.get("pass") else "fail")).upper()
        ps = "-" if p is None else f"{st} (n={p.get('n')}, agree {p.get('agree')})"
        rows.append(f"| {c} | {', '.join(needs)} | {status} | {ps} | {route('P4a', c, require_parity=True)['backend']} |")
    return "\n".join(rows)


if __name__ == "__main__":
    print(table())
