"""floor.vlaio: the hand skill's episode file (D59): one recorded train shift or archive episode, as the training job
reads it and as the box hook writes it (exam `vla.record.train_cells`). One format for every source.

    write_episode(path, meta, state, action, images, obs_idx, target_mask=None)
    ep = read_episode(path)          # {"meta", "state", "action", "obs_idx", "target_mask", "cams", "jpg": {cam: (buf, off)}}
    img = decode(ep, cam, i)         # uint8 [px, px, 3] of the i-th observation

An episode is an uncompressed .npz (no pickle):

- `state` float32 [T, 14] and `action` float32 [T, 14]: rows at `meta.hz` (15), bench14 order (vla/key.py ACTION_SPACE:
  per arm finger_joint1 in m first, then joint1..6 in rad; left then right). `action[k]` = the joint targets for row
  k+1: the commanded targets where the source has them (archive `action_bench`), else the measured state of row k+1
  (recorded shifts: the routine streams trajectories, its per-frame setpoints are not exposed; the last row repeats).
- `obs_idx` int32 [N]: the row each observation was taken at (the cameras may run slower than the rows).
- `jpg_<cam>` uint8 [bytes] + `off_<cam>` int64 [N + 1]: the N observations of each camera, JPEG (quality 90) at
  `meta.px` x `meta.px`, concatenated; image i = buf[off[i]:off[i+1]].
- `target_mask` uint8 [T]: rows usable as action targets (1 = yes; corrections: only the corrected rows).
- `meta` uint8 [bytes]: UTF-8 JSON: {"source", "task", "scenario", "seed", "split": "train", "instruction", "verb",
  "object", "scene", "lighting", "condition", "hz", "px", "cams", "success", "origin"} (origin = where it came from:
  a run-relative cell path or an archive episode id; never shown to Jane).

numpy + PIL (the box venv has both); imported lazily so the hook module imports without them.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

FORMAT = "jh-vla-episode/1"


def _np():
    import numpy as np  # noqa: PLC0415
    return np


def encode_jpeg(img, quality: int = 90) -> bytes:
    from PIL import Image  # noqa: PLC0415
    np = _np()
    a = np.asarray(img)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 3 and a.shape[2] == 4:
        a = a[:, :, :3]
    b = io.BytesIO()
    Image.fromarray(a).save(b, format="JPEG", quality=int(quality))
    return b.getvalue()


def resize(img, px: int):
    """uint8 HxWx3 -> px x px x 3 (bilinear, whole frame squashed: the cameras' aspect is fixed per camera)."""
    from PIL import Image  # noqa: PLC0415
    np = _np()
    a = np.asarray(img)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 3 and a.shape[2] == 4:
        a = a[:, :, :3]
    if a.shape[0] == px and a.shape[1] == px:
        return a
    return np.asarray(Image.fromarray(a).resize((px, px), Image.BILINEAR))


def pack_images(frames: list[bytes]) -> tuple:
    np = _np()
    off = np.zeros(len(frames) + 1, dtype=np.int64)
    for i, f in enumerate(frames):
        off[i + 1] = off[i] + len(f)
    buf = np.frombuffer(b"".join(frames), dtype=np.uint8) if frames else np.zeros(0, dtype=np.uint8)
    return buf, off


def write_episode(path, meta: dict, state, action, images: dict, obs_idx, target_mask=None) -> Path:
    """`images` = {cam: [jpeg bytes, ...]} (one per obs_idx entry, every camera the same count). Atomic write."""
    np = _np()
    path = Path(path)
    state = np.asarray(state, dtype=np.float32)
    action = np.asarray(action, dtype=np.float32)
    obs_idx = np.asarray(obs_idx, dtype=np.int32)
    if state.ndim != 2 or state.shape[1] != 14 or action.shape != state.shape:
        raise ValueError(f"state/action: want [T, 14] each, got {state.shape} / {action.shape}")
    T = state.shape[0]
    if len(obs_idx) and (obs_idx.min() < 0 or obs_idx.max() >= T):
        raise ValueError("obs_idx outside the rows")
    mask = np.ones(T, dtype=np.uint8) if target_mask is None else np.asarray(target_mask, dtype=np.uint8)
    if mask.shape != (T,):
        raise ValueError("target_mask: want [T]")
    arrays = {"state": state, "action": action, "obs_idx": obs_idx, "target_mask": mask}
    cams = sorted(images)
    for cam in cams:
        if len(images[cam]) != len(obs_idx):
            raise ValueError(f"camera {cam}: {len(images[cam])} images for {len(obs_idx)} observations")
        arrays[f"jpg_{cam}"], arrays[f"off_{cam}"] = pack_images(images[cam])
    meta = {**meta, "format": FORMAT, "cams": cams}
    arrays["meta"] = np.frombuffer(json.dumps(meta, sort_keys=True).encode(), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with open(tmp, "wb") as f:
        np.savez(f, **arrays)
    tmp.replace(path)
    return path


def read_episode(path) -> dict:
    np = _np()
    with np.load(path, allow_pickle=False) as z:
        meta = json.loads(bytes(z["meta"]).decode())
        if meta.get("format") != FORMAT:
            raise ValueError(f"{path}: not a {FORMAT} file")
        ep = {"meta": meta, "state": z["state"], "action": z["action"], "obs_idx": z["obs_idx"],
              "target_mask": z["target_mask"], "cams": list(meta["cams"]),
              "jpg": {c: (z[f"jpg_{c}"], z[f"off_{c}"]) for c in meta["cams"]}}
    return ep


def jpeg_bytes(ep: dict, cam: str, i: int) -> bytes:
    buf, off = ep["jpg"][cam]
    return bytes(buf[int(off[i]):int(off[i + 1])])


def decode(ep: dict, cam: str, i: int):
    from PIL import Image  # noqa: PLC0415
    np = _np()
    return np.asarray(Image.open(io.BytesIO(jpeg_bytes(ep, cam, i))).convert("RGB"))
