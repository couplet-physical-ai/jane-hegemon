"""The multi-scene set's lane batch (box side): learning.eval.batch (or the first-time kit's batch for kit episodes)
with two server-stage wrappers, applied in this order:

1. veil.dressing.batch.install: a P4a spec with `lab_dressing` starts on the dressed stage (D48), exactly as lineage 4;
2. the person's hand: a spec with `ms.hand` whose condition does not bring the lab's own hand (v2:hand_*) gets the
   chaos hand body (learning/chaos/v2/ops_hand.py hand_usda, parked 30 m below the floor) authored over its stage by
   learning/chaos/v2/stage.py write_layer, the same wrapper the lab's person conditions use. The server plugin that
   moves it (chaos.hand_go) is in every eval server already.

    python -m data.multiscene.batch --plan plan.json --out DIR --lanes 6 --port0 8790 [--episode-timeout S]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

KIT = "tasks.kit.batch"


def needs_hand_layer(s: dict) -> bool:
    if not (s.get("ms") or {}).get("hand"):
        return False
    name = str((s.get("chaos") or {}).get("name") or "")
    return not name.startswith("v2:hand_")


def install_hand(B) -> None:
    if getattr(B.server_for, "_ms_hand", False):
        return
    orig = B.server_for

    def server_for(s, out, task):
        stage, env = orig(s, out, task)
        if needs_hand_layer(s):
            from learning.chaos.v2 import ops_hand as H  # noqa: PLC0415
            from learning.chaos.v2.stage import write_layer  # noqa: PLC0415

            from veil.dressing.batch import gen_dir  # noqa: PLC0415

            gen = gen_dir(B, out, "mshand")   # the lab's per-run stage dir when it has one (world-l12-gen)
            stage = write_layer(str(stage), str(gen), "mshand", H.hand_usda(),
                                doc="the person's hand over the episode stage (data.multiscene.batch)")
        return stage, env

    server_for._ms_hand = True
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

    from veil.dressing import batch as VB

    VB.install(B)
    install_hand(B)
    if KIT in _plan_mods(argv):
        from tasks.kit import batch as K

        return K.main(argv)
    return B.main(argv)


if __name__ == "__main__":
    sys.exit(main())
