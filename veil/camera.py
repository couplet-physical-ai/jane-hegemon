"""The bench cameras' sensor model: what an inexpensive USB camera does to a picture (leak R3: clean frames read as
rendered; the canary of Nov 16 caught it).

Applied box-side in floor's `_frames()` to every frame the supervisor hands on (the fast layer's checkers, Jev, Jane
and the frames logged for the night), in every profile, so all consumers see one consistent camera and the night trains
checkers on what the robot actually sees. Geometry is unchanged (no warp), so the routine's planning is unaffected; the
routine's own depth perception does not pass through here.

Deterministic: per-camera constants (white balance, vignette, softness, aberration, compression) are fixed by the
camera's name (a camera is a camera across shifts); per-frame noise is seeded by (cell key, camera, frame index), so the
paired arms of a comparison see identical pictures.

    from veil.camera import apply
    out = apply(rgb_uint8_hxwx3, cam="top", key="P4a/nominal/reg|960001", idx=123)
"""
from __future__ import annotations

import hashlib
import io
from functools import lru_cache

MODEL = "usb-v1"


def _u(*parts) -> float:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64


@lru_cache(maxsize=16)
def camera_params(cam: str) -> dict:
    """Fixed per camera (by name): the camera's own look."""
    u = lambda k: _u(MODEL, cam, k)  # noqa: E731
    wrist = "wrist" in cam
    return {
        "wb": (1.0 + 0.05 * (u("r") - 0.3), 1.0, 1.0 - 0.07 * u("b")),   # warm-ish cast
        "black": 3.0 + 4.0 * u("black"),                                   # lifted blacks
        "gamma": 0.92 + 0.12 * u("gamma"),
        "contrast": 0.90 + 0.08 * u("contrast"),
        "vignette": (0.30 if wrist else 0.20) + 0.10 * u("vig"),          # corner falloff
        "soft": (0.9 if wrist else 0.7) + 0.4 * u("soft"),                 # defocus, px
        "ca": 1 if u("ca") < 0.7 else 0,                                   # lateral aberration, px
        "noise_a": 0.35 + 0.25 * u("na"),                                  # shot noise gain (8-bit units)
        "noise_b": 2.0 + 2.0 * u("nb"),                                    # read noise variance
        "chroma": 0.6 + 0.4 * u("chroma"),
        "jpeg": int(68 + 14 * u("q")),                                     # on-camera MJPEG quality
    }


@lru_cache(maxsize=8)
def _vignette(h: int, w: int, strength: float):
    import numpy as np

    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    r2 = ((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2
    return (1.0 - strength * np.clip(r2 / 2.0, 0, 1) ** 1.2).astype(np.float32)[..., None]


def apply(rgb, cam: str, key: str, idx: int):
    """uint8 HxWx3 (or 4) -> uint8 HxWx3 through the camera model. Never raises on odd input: returns it unchanged."""
    import numpy as np
    from PIL import Image, ImageFilter

    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[2] < 3 or a.shape[0] < 8 or a.shape[1] < 8:
        return rgb
    p = camera_params(cam)
    im = Image.fromarray(np.ascontiguousarray(a[..., :3]).astype(np.uint8))
    im = im.filter(ImageFilter.GaussianBlur(radius=p["soft"]))
    f = np.asarray(im, dtype=np.float32)
    h, w = f.shape[:2]
    # optics: lateral chromatic aberration (red out, blue in, 1 px) and vignetting
    if p["ca"]:
        f[..., 0] = np.roll(f[..., 0], p["ca"], axis=1)
        f[..., 2] = np.roll(f[..., 2], -p["ca"], axis=1)
    f *= _vignette(h, w, p["vignette"])
    # the camera's processing: white balance, tone curve, lifted blacks
    f *= np.asarray(p["wb"], dtype=np.float32)
    f = 255.0 * (np.clip(f, 0, 255) / 255.0) ** p["gamma"]
    f = 128.0 + (f - 128.0) * p["contrast"] + p["black"]
    # sensor noise: signal-dependent luma + weaker chroma, seeded per (cell, camera, frame)
    seed = int.from_bytes(hashlib.sha256(f"{MODEL}|{key}|{cam}|{idx}".encode()).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    sigma = np.sqrt(p["noise_a"] * np.clip(f.mean(axis=2, keepdims=True), 0, 255) + p["noise_b"])
    n = rng.standard_normal((h, w, 1), dtype=np.float32) * sigma
    nc = rng.standard_normal((h // 2 + 1, w // 2 + 1, 3), dtype=np.float32)
    nc = np.repeat(np.repeat(nc, 2, axis=0), 2, axis=1)[:h, :w] * (sigma * 0.35 * p["chroma"])
    f = np.clip(f + n + nc, 0, 255).astype(np.uint8)
    # on-camera compression
    b = io.BytesIO()
    Image.fromarray(f).save(b, "JPEG", quality=p["jpeg"], subsampling=2)
    b.seek(0)
    return np.asarray(Image.open(b).convert("RGB"))
