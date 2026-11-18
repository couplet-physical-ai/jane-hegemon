"""Surface textures for the Isaac setting layer: tileable albedo-multiplier maps (RGB) with a roughness variation (A).

Real surfaces are never one flat colour: cardboard has fibre and specks, wood has grain, brushed steel has streaks and
scratches, a solid-surface counter has speckle, everything carries a little grime. A kind's map multiplies the
material's own colour (UsdUVTexture scale = the colour) and nudges its roughness, so a task keeps its palette and only
gains the variation. Deterministic (fixed seeds), periodic (FFT-filtered noise), 512 px.
"""
from __future__ import annotations

from pathlib import Path

N = 512
# metres per tile, the default kind is grime
KINDS = {"grime": 0.6, "fibre": 0.25, "wood": 0.5, "brushed": 0.3, "speckle": 0.35, "plastic": 0.3, "rubber": 0.2}


def _field(rng, sx: float, sy: float | None = None):
    """Periodic gaussian-filtered white noise, unit std; sx, sy = correlation length in pixels (anisotropic)."""
    import numpy as np

    sy = sx if sy is None else sy
    w = rng.standard_normal((N, N))
    f = np.fft.fftfreq(N)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    g = np.exp(-2 * (np.pi ** 2) * ((fx * sx) ** 2 + (fy * sy) ** 2))
    out = np.real(np.fft.ifft2(np.fft.fft2(w) * g))
    return out / (out.std() or 1.0)


def _scratches(rng, n: int, length: tuple):
    import numpy as np

    m = np.zeros((N, N))
    for _ in range(n):
        x0, y0 = rng.uniform(0, N, 2)
        ang = rng.uniform(0, np.pi)
        L = rng.uniform(*length)
        t = np.linspace(0, L, int(L * 2))
        xs = (x0 + t * np.cos(ang)).astype(int) % N
        ys = (y0 + t * np.sin(ang)).astype(int) % N
        m[ys, xs] += rng.uniform(0.5, 1.0)
    return np.clip(m, 0, 1)


def make(kind: str):
    """(albedo multiplier H x W x 3 in [0, 1], roughness offset H x W in [-1, 1]) for a kind."""
    import numpy as np

    rng = np.random.default_rng(sum(map(ord, kind)) * 7919)
    blot = _field(rng, 60)            # large blotches
    mid = _field(rng, 12)
    fine = _field(rng, 1.2)
    a = 1.0 - 0.07 * np.abs(blot) - 0.03 * mid - 0.02 * fine
    rough = 0.5 * blot + 0.3 * mid
    if kind == "fibre":
        streak = _field(rng, 18, 1.0)     # fibres along x
        speck = (rng.random((N, N)) < 0.0025).astype(float)
        speck = np.real(np.fft.ifft2(np.fft.fft2(speck) * np.fft.fft2(_kernel(1.2))))
        a = a - 0.03 * streak - 0.25 * np.clip(speck * 6, 0, 1)
    elif kind == "wood":
        warp = 18 * _field(rng, 80)
        y = np.arange(N)[:, None] + warp
        bands = np.sin(2 * np.pi * 9 * y / N) + 0.5 * np.sin(2 * np.pi * 23 * y / N + 1.3)
        a = a - 0.06 * (bands + 1.5) / 3 - 0.03 * _field(rng, 30, 1.5)
        rough = rough + 0.3 * bands
    elif kind == "brushed":
        a = 1.0 - 0.05 * _field(rng, 40, 0.8) - 0.02 * _field(rng, 4) - 0.05 * np.abs(blot)
        sc = _scratches(rng, 60, (20, 160))
        a = a + 0.05 * sc
        rough = 0.6 * _field(rng, 30, 0.8) + 0.6 * blot - 1.0 * sc
    elif kind == "speckle":
        sp = _field(rng, 2.5)
        a = a - 0.12 * np.clip(sp - 1.4, 0, None) + 0.05 * np.clip(-sp - 1.8, 0, None)
    elif kind == "plastic":
        a = 1.0 - 0.045 * np.abs(blot) - 0.02 * mid
        sc = _scratches(rng, 25, (10, 60))
        a = a + 0.04 * sc
        rough = 0.4 * blot - 0.8 * sc
    elif kind == "rubber":
        a = 1.0 - 0.06 * np.abs(blot) - 0.03 * fine
        rough = 0.3 * blot
    a = np.clip(a, 0, 1)
    # dirt is a little warm: darker areas lose a touch of blue
    rgb = np.stack([a, a * 0.997 + 0.003, a ** 1.08], axis=-1)
    rough = np.clip(rough / (np.abs(rough).max() or 1.0), -1, 1)
    return np.clip(rgb, 0, 1), rough


def _kernel(s: float):
    import numpy as np

    f = np.fft.fftfreq(N) * N
    d = np.minimum(np.abs(f), N - np.abs(f))
    yy, xx = np.meshgrid(d, d, indexing="ij")
    k = np.exp(-(xx ** 2 + yy ** 2) / (2 * s * s))
    return k / k.sum()


def write(kind: str, out_dir: Path) -> Path:
    """Write textures/<kind>.png (RGBA: RGB = albedo multiplier, A = 0.5 + roughness offset / 2)."""
    import numpy as np
    from PIL import Image

    rgb, rough = make(kind)
    img = np.concatenate([rgb, (0.5 + 0.5 * rough)[..., None]], axis=-1)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{kind}.png"
    Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype("uint8"), "RGBA").save(p, optimize=True)
    return p
