"""In-hand reorienting for the task kit (D99 family 7: turn an item so a given face is up, with the parallel grippers).

The motion is the kit's pivot (tasks/kit/routine.py `reorient`, D58: grasp across the item near its marked end, turn the
grasp pose about the item's bottom edge, which stays on the support, until it stands; then the normal pick and place).
In the pick-and-place family that pivot is a withheld recovery; here it IS the task, so:

- `ReorientUp` (routine): PickPlace whose `reorient` branch is part of the mainline (never withheld: the work order asks
  for it), everything else unchanged (look again, regrasp stay the usual withheld recoveries). routine_cfg: as any kit
  task with `reorient` ({axis?, top_rgb, grip_from_top?, steps?}); the nominal layout lays the item on its side.
- gt kind `face_up` (tasks.kit.gt dispatches here): the object's local `axis` (the marked face's outward normal in the
  item's frame, e.g. [0, 0, 1] for a printed end that is its +Z end) within `max_tilt_deg` of world up:

      {"name": "label_end_up", "kind": "face_up", "object": "spray_box", "axis": [0, 0, 1], "max_tilt_deg": 15}

Not built yet (honest list): regrasp in the air, a two-arm handover (one arm passes the item to the other turned by
the handover), and a pivot against a fixture; each needs its own primitive in the controls layer and its own teacher.
No limits anywhere.
"""
from __future__ import annotations

import math


def face_up_ok(T, axis, max_tilt_deg: float = 15.0) -> bool:
    """T: the object's 4x4 pose (stage frame, Z up); axis: the face normal in the object's frame."""
    import numpy as np   # noqa: PLC0415 - box side (the referee)
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    up = np.asarray(T, float)[:3, :3] @ a
    return bool(up[2] >= math.cos(math.radians(float(max_tilt_deg))))


def make_reorient_up():
    from .routine import PickPlace   # noqa: PLC0415 - the lab tree (box side)

    class ReorientUp(PickPlace):
        """The pivot is the task's own skill: never withheld (see the module doc)."""

        def withhold(self, report) -> list[str]:
            ids = super().withhold(report)
            return [i for i in ids if i != "kit:reorient"]

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch == "reorient":
                return True
            return super()._allowed(branch, reason)

    return ReorientUp


def __getattr__(name):   # tasks.kit.inhand:ReorientUp (lazy: the lab tree only on the box)
    if name == "ReorientUp":
        cls = make_reorient_up()
        globals()["ReorientUp"] = cls
        return cls
    raise AttributeError(name)
