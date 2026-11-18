# veil/: everything Jane can see passes through here

Jane never learns that it is in a simulation. The Veil sits between the simulator and every byte Jane
can read: tool results, images, captions, logs, file paths, timestamps, Feads tickets, error messages.
Design: [docs/concepts/veil.md](../docs/concepts/veil.md).

| file | state |
|---|---|
| `vocabulary.txt` | **live**: the forbidden vocabulary (one ERE per line, case-insensitive), tighten-only |
| `allow.txt` | **live**: path + phrase exceptions (today only "digital twin" in the crystallizer skill) |
| `../scripts/veil-lint.sh` | **live in CI**: fails if anything under `jane/` uses the vocabulary |
| `core.py` | **live**: `lint`, `scrub_text`, `scrub_obj`, `ensure_clean` (shared by every piece) |
| box side (realtime requests, L2 fault injection) | **live** in `floor/` (uses `core.py`) |
| `logs.py` | **live**: pulled shift dirs -> the veiled shift-log folder of the night (work orders, shift clock, in-world outcome, digest); `VeilWriter` lints every workspace byte, redacts and records; train shifts only (fails closed) |
| `code.py`, `reading.py` | **live**: Python with comments/docstrings stripped (still runs), the library reading copy, API references; residual identifier debt in `night/VEIL_DEBT.md` |
| `camera.py` | **live** (lineages 1-3): the bench cameras' sensor model `usb-v1`, applied box-side in floor's `_frames()` |
| `camera2.py` | **built, not adopted** (D45): `usb-v2`, the camera in physical order (lens, mosaic sensor with datasheet-class noise and fixed pattern, ISP), no warp; on only under the exam key `veil.camera_model: "usb-v2"` (floor.escalation) |
| `dressing/` | **built, inert until lineage 4's exam** (D48): the P4a lab dressing, a jane-hegemon-owned USD layer (`layers/p4a/`, id `p4a-<sha8>` = hash of its files) sublayered over the episode stage at server start by `dressing.batch`: worn and textured materials on visual prims, the west wall as the real lab's scan shows it, render-only wall fixtures; no physics, light or camera opinion (`dressing/check.py` proves it on the composed stage). On only under the exam key `veil.lab_dressing` (P4a cells). Built by `python -m veil.dressing.build --lab <lab tree>` |
| `lighting/` | **built, inert until an exam sets `veil.lab_lighting`** (D54, lineage 5+, needs `veil.lab_dressing`): render-only lighting over the dressed P4a lab (`layers/p4a/`, id `p4a-<sha8>`): an LED tint on the lab's three lights (never intensity, colour temperature, exposure or size: the light conditions set those) and the lab's own still-render light transport (6/8 bounces, DLAA instead of DLSS performance) merged into the root renderSettings (allowlist; no exposure, tone-mapping or auto-exposure key). `lighting.batch` wraps the dressed root at server start; `lighting/check.py` proves it on the composed stage; `lighting/probe.py --dim` measures the light conditions' dimming per camera |
| `canary.py` | **live**: the probe shift (`python -m veil.canary --frames DIR --out FILE`). Leak R3 is **open**: Jane still reads lab frames as possibly rendered. P4a control (Nov 18) 2 of 4 probes; paired on the same raw instants, v1 3/6, v2 4/6 and 3/6, v2 + truthful camera text 2/6 (target ≤ 1/6). The cues are in the scene (materials, lighting, props), not the camera: [finding](../docs/findings/2026-11-18-veil-r3-camera-v2.md). The lab dressing (D48), paired in the same window: today 10/12, dressed 5/12; what remains is light and shading: [finding](../docs/findings/2026-11-18-veil-r3-lab-dressing.md) |

What the Veil does (box side in `floor/`, night side in `logs.py` / `reading.py`):

- **map** seeds to work-order ids (`WO-4471`), episodes to shifts, sim time to a plausible wall clock
  (shift start 07:00 local, real dates), station ids to lab names ("Miami lab, bench 2, P4a station"),
  conditions to nothing (Jane sees effects, never names);
- **scrub** the known leaks (`withheld_branch` / `withheld:<id>`, `sim_t`, the furnace thermal-model
  caption, episode paths with condition and seed, `result.json` fields, video subtitles);
- **lint** every Jane-facing byte against `vocabulary.txt` and fail closed;
- **inject** the seeded L2 path faults of the `variants` profiles (latency, ~1 s outages, 429s, stale
  answers), so L2 behaviour is paired across arms;
- **canary**: each lineage starts with a probe shift of open questions about the environment; any
  answer suggesting simulation fails the lineage before spend.

Changes here belong to Hegemon's `veil` domain (tighten only) or to a reviewed PR.
