"""Lab devices in kit scenes (L13 lot L3): the Materials Lab's own validated equipment assets, composed into a kit task.

    task.json "labdev": [{"device": "bench_scale_ne" | "furnace_carbolite" | "digital_caliper",
                          "at": [x, y, z],          # stage frame (Z up, m): the asset origin (its footprint centre / frame)
                          "yaw_deg": 0.0,           # about +Z
                          "start": {"<joint>": q},  # optional start openings (m | rad, the asset's stop convention)
                          "state": {"<attr>": v},   # optional exowatt:* inputs at t = 0 (time_scale, setpoint_c, ...)
                          "stand": {...}}]          # digital_caliper only (tasks.kit.labdev.caliper.STAND)

What a device is here (one module per device: balance.py, furnace.py, caliper.py; shared code in common.py):
1. Build (`author`, called by tasks.kit.build when task.json has `labdev`): the lab asset's USD is copied from the
   pinned lab tree into tasks/<TID>/isaac/labdev/<device>/ (with its textures; sha256 recorded in task.json
   `labdev_assets`) and referenced at /World/Devices/<device>. Its fixed part (`body`) is welded to the world by one
   FixedJoint (`labdev_mount`): it stands on the deck as a real 5-165 kg instrument does, and no moving part ever
   touches a light dynamic base (mass ratios; static_report). The asset's links, joints, colliders, materials, masses
   and state attributes are the lab's, unchanged. Start openings are body poses (the lab assets are maximal-coordinate
   bodies + joints: a joint-state attribute would be ignored).
2. Episode: the lab server's MachinesPlugin (robots/lab_autonomy/machines.py) finds the asset root by its
   customData exowatt.state_api and steps the asset's own behaviour script (assets/equipment/<id>/behavior_<id>.py)
   every physics tick: the balance's reading from the pan's contact report under the live pan guard, the furnace's 301
   controller, timer and lumped thermal model, the caliper's display. These are FIXTURE STATE MODELS in the world:
   `machine.list` reports them with the joint coordinates; nothing a routine says reaches them, a routine changes them
   only by pressing keys, sliding doors and jaws (or, where the real device has a software control, `machine.set`).
3. Referee: the check kinds in `gt_ok` (tasks.kit.gt dispatches every kind starting `labdev_`): they read
   machine.list (world state) and the prop poses, and compare a device reading with the world's truth.
No limits of any kind: no joint, velocity or effort limit, no clamp, no bound flag, no interlock that stops a motion
(the furnace's door switch only isolates its heating elements, as the real one does: a state, never a block).
"""
from __future__ import annotations

from .common import DEVICES, KINDS, author, device_spec, gt_ok, overlaps, static_report  # noqa: F401
