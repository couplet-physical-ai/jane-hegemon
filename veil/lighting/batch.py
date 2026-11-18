"""The lane's batch for plans whose P4a cells carry a lab lighting layer (exam key veil.lab_lighting, D54), on top of
the lab dressing (veil.lab_dressing, D48): veil.dressing.batch unchanged, except that the server of an episode whose spec
has `"lab_lighting": "<id>"` starts on the lit stage (veil.lighting.wrap: a root over the episode's dressed root, with
the layer's render settings merged into the root's renderSettings, sublayering the lighting layer, strongest).

    python -m veil.lighting.batch --plan plan.json --out DIR --lanes 1 --port0 8790 [--episode-timeout S]

stage/lanes.py launches this module when any of a lane's specs carries `lab_lighting`. Episodes without the key run
exactly as under veil.dressing.batch (and so as under learning.eval.batch when they carry no dressing either).
"""
from __future__ import annotations

import sys
from pathlib import Path


def install(B) -> None:
    """Patch learning.eval.batch's server_for after veil.dressing's patch (the lit root wraps the dressed root)."""
    from veil.dressing import batch as DB

    DB.install(B)
    if getattr(B.server_for, "_veil_lighting", False):
        return
    orig = B.server_for

    def server_for(s, out, task):
        stage, env = orig(s, out, task)
        lid = s.get("lab_lighting")
        if lid:
            from veil import lighting as VL

            cond = ((s.get("chaos") or {}).get("name") or "nominal").replace(":", "_")
            gen = Path(B.REPO) / "learning" / "eval" / "_gen" / Path(out).name / cond
            stage = str(VL.wrap(stage, lid, gen, repo=Path(B.REPO), tag=f"s{s.get('seed')}"))
        return stage, env

    server_for._veil_lighting = True
    server_for._veil_dressing = True
    B.server_for = server_for


def main(argv=None) -> int:
    from learning.eval import batch as B

    from veil.dressing import batch as DB

    install(B)
    if DB.KIT in DB._plan_mods(argv):
        from tasks.kit import batch as K

        return K.main(argv)
    return B.main(argv)


if __name__ == "__main__":
    sys.exit(main())
