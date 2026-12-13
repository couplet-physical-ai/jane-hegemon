"""The lane's batch for plans whose P4a cells carry a lab dressing (exam key veil.lab_dressing, D48):
learning.eval.batch unchanged, except that the server of an episode whose spec has `"lab_dressing": "<id>"` starts on
the dressed stage (veil.dressing.wrap: a root that sublayers the dressing layer over the episode's own stage, the
one learning.eval.batch.server_for wrote). The episode's spec["stage"] is that dressed stage, so the station routine's
lab map (lab_autonomy: every CollisionAPI prim of the stage) is built from it too, and is unchanged (the layer has none).

    python -m veil.dressing.batch --plan plan.json --out DIR --lanes 1 --port0 8790 [--episode-timeout S]

stage/lanes.py launches this module when any of a lane's specs carries `lab_dressing`. A plan that also has
first-time cells (`batch_module: tasks.kit.batch`) runs through the kit's batch (its registration and episode module)
with the same patch. Episodes without the key run exactly as under learning.eval.batch.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

KIT = "tasks.kit.batch"


def gen_dir(B, out, cond: str) -> Path:
    """The episode's generated-stage dir in the lab tree (absolute), the one learning.eval.batch.server_for writes into:
    the lab's per-run batch.gen_dir(out, cond) = learning/eval/_gen/<out.name>/<run tag>/<cond> (physical-ai-lab
    world-l12-gen: the run tag is unique per --out realpath, so two runs whose --out dirs share a basename never write
    the same wrapper), else (an older lab tree) learning/eval/_gen/<out.name>/<cond>. Either way under _gen/<out.name>
    (a lineage lane's own _gen dir: stage/cellpkg removes it, floor/epsandbox binds it)."""
    f = getattr(B, "gen_dir", None)
    rel = f(out, cond) if callable(f) else Path("learning") / "eval" / "_gen" / Path(out).name / cond
    return Path(B.REPO) / rel


def install(B) -> None:
    """Patch learning.eval.batch's server_for (module global, looked up by run_one at call time)."""
    if getattr(B.server_for, "_veil_dressing", False):
        return
    orig = B.server_for

    def server_for(s, out, task):
        stage, env = orig(s, out, task)
        lid = s.get("lab_dressing")
        if lid:
            from veil import dressing as VD

            cond = ((s.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
            gen = gen_dir(B, out, cond)
            stage = str(VD.wrap(stage, lid, gen, repo=Path(B.REPO), tag=f"s{s.get('seed')}"))
        return stage, env

    server_for._veil_dressing = True
    B.server_for = server_for


def _plan_mods(argv) -> set:
    a = list(argv if argv is not None else sys.argv[1:])
    try:
        p = Path(a[a.index("--plan") + 1])
        eps = json.loads(p.read_text()).get("episodes") or []
    except (ValueError, IndexError, OSError):
        return set()
    return {str(s.get("batch_module") or "") for s in eps}


def main(argv=None) -> int:
    from learning.eval import batch as B

    install(B)
    if KIT in _plan_mods(argv):
        from tasks.kit import batch as K

        return K.main(argv)
    return B.main(argv)


if __name__ == "__main__":
    sys.exit(main())
