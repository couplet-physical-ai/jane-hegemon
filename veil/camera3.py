"""The bench cameras' feed model "imx678-v1" (era2-feed, D99 note 10; selected only by an exam's
`veil.camera_model: "imx678-v1"`, lineage 10+): what the cell's real cameras and their video path do to a picture,
applied to every camera and every task alike, with each number taken from the real camera's documents or measured on
real frames of the same kit, never from any score.

The real camera. All three bench cameras (pole, two wrists) are the kit's Anvil "60 FPS camera module" (ACC-CAM60):
a Sony IMX678 (STARVIS 2, type 1/1.8, 2.0 um pixels, 3856 x 2176, 12-bit ADC, analog gain 0-30 dB, digital to
72 dB; Sony flyer IMX678-AAQR/AAQR1 v1.0) behind an M12 lens, USB 2.0 UVC, MJPEG (or YUV422), 60 fps; the robot
stack publishes the camera's JPEG frames as they come (`/cam_<name>/image_raw/compressed`, format "jpeg").
Sources: openyam-bench docs/reference/hardware/cameras.md, specs/kit.md, docs/anvil-interface.md; the lab's
droid/bom/research/arms.json. Real frames: two public recordings of dual-OpenYAM cells with the same three-camera
layout at 640 x 480 (Hugging Face kiteml/dual-openyam-close-box, episodes 0-30 daylight office and 31-60 dim tungsten,
and huccal/dual-openyam-close-box), measured with scripts/feed_measure.py; they are LeRobot re-encodes (SVT-AV1
crf 30, gop 2), so every noise and block figure read from them was calibrated through that same encode
(lineages/lineage-10/feed.md has the tables). Our own cell's cameras have not been recorded yet.

What this model does, in the camera's physical order, on the rendered frame (sRGB, 640 x 480, the stage's exposure):
1. Lens: a Gaussian point spread on linear light, sigma LENS_SIGMA px, so that with the ISP's sharpening below an
   edge's 10-90 % rise is the 1.5 px measured on the real frames (top and wrist, daylight and tungsten; one
   defocused camera measured 3.5 px and is not taken as typical). No warp, no vignetting, no lateral colour: the real
   pole frames show no corner falloff that is not scene content (outer/inner luma 0.92-1.10), and the fitted lens's
   distortion and colour are not on record (see "not modelled").
2. Auto exposure: the real frames hold their mean linear luminance between AE_BAND = 0.10 and 0.40 (six real sets,
   median 0.18, the 18 % grey of average metering). A render whose mean falls inside the band keeps the stage's
   exposure (lab-world renderSettings ISO 1250, f/5, 1/50 s, applied by robots/tools/serve_lab.py); outside it the
   exposure moves to the band's edge, opening by at most AE_OPEN_MAX = 3.2x (1.7 stops: the lab's own record of how
   far the real cameras open in its dim furnace corner, docs/robots.md LAB_FSTOP=2.8 against f/5) and closing
   without a practical limit (the shutter goes down to one line time). The gain this takes raises the noise below.
3. Sensor: photon shot noise plus read noise in linear light, per pixel and colour, at the auto exposure's gain g:
   var = g * s / N_EFF + (g * READ_EFF)^2 (s = linear signal, 1 = sensor saturation). N_EFF is the effective number
   of electrons at saturation per output pixel, calibrated on the real daylight frames through the same AV1
   encode (temporal sigma 1.2-1.4 DN at mid levels); READ_EFF is 1 DN12 of read noise against Sony's 3895 DN12
   saturation, averaged over the 20.5 sensor pixels behind each output pixel in 640 x 480 mode. Nothing is a fixed
   pattern: the noise is new in every frame. Highlights clip where the sensor saturates (s > 1 after the gain).
4. White balance: grey-world auto white balance in linear light whose correction is limited to AWB_LIMIT (natural-log
   gains R 0.22, B 0.42): the real cameras neutralise a daylight office fully (R/G 1.01, B/G 1.04) but leave a dim
   tungsten room warm (R/G 1.24, B/G 0.78, same camera and bench), i.e. they remove about 35-40 % of the daylight
   to 3000 K shift (blackbody colorimetry, ln R/G +0.66, ln B/G -1.05 in linear sRGB).
5. Tone: the sRGB curve with true black (no lifted black: the real wrist frames reach luma 1 and 2-7 % of their
   pixels are <= 5) and hard white.
6. Sharpening: unsharp mask on luma (radius SHARP_SIGMA px, amount SHARP_AMOUNT), matched with step 1 to the real
   frames' edge overshoot (0.12-0.16 of the step, median 0.14).
7. MJPEG at 640 x 480, chroma 4:2:0, IJG quality JPEG_Q = 50: the real frames carry an 8 x 8 block grid (boundary to
   inner luma step ratio 1.28-1.41) that AV1 alone does not make (1.08-1.10 on the same content); through the same
   AV1 encode, IJG quality 40-55 at 4:2:0 reproduces it.

Deterministic and paired like v1 and v2: no per-camera constants at all (one camera model on every camera), the
noise is seeded by (model, cell key, camera, frame index), so the paired arms of a comparison see identical pictures.
The frame carries nothing but pixels (no metadata), and no artefact is constant from frame to frame.

Not modelled (no source, or not possible per frame): lens distortion (the kit ships fisheye, 150-degree and standard
M12 lenses and does not say which is fitted; the real wrist frames look fisheye, the twin renders the standard lens:
a render-side change, not a post-step), lateral colour and vignetting of the fitted lens, the ISP's colour matrix
and saturation, flicker, rolling shutter and motion blur (the hook asks for single instants, so exposure-time blur
cannot be formed here), auto exposure's convergence lag (each frame is exposed as if converged), fixed-pattern noise.

    from veil.camera3 import apply
    out = apply(rgb_uint8_hxwx3, cam="top", key="P4a/nominal/reg|960001", idx=123)
"""
from __future__ import annotations

import hashlib
import io
import math
from functools import lru_cache

MODEL = "imx678-v1"

LENS_SIGMA = 0.45          # px at 640 x 480, linear light (with SHARP_*: real edge 10-90 % = 1.5 px)
AE_BAND = (0.10, 0.40)     # mean linear luminance the real frames hold (six sets; median 0.18)
AE_OPEN_MAX = 3.2          # 1.7 stops: the lab's LAB_FSTOP=2.8 vs f/5 for the dim corner (docs/robots.md)
N_EFF = 900.0              # electrons at saturation per output pixel (calibrated on the real daylight frames)
READ_EFF = 1.0 / 3895.0 / math.sqrt(20.5)   # 1 DN12 read noise / 3895 DN12 saturation, 20.5 sensor px per pixel
AWB_LIMIT = (0.22, 0.42)   # max |ln gain| on R and on B (real daylight vs tungsten sessions)
SHARP_SIGMA = 1.0          # px
SHARP_AMOUNT = 0.45
JPEG_Q = 50                # IJG quality, 4:2:0 (real 8 x 8 grid through the AV1 encode)


def _seed(*parts) -> int:
    return int.from_bytes(hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()[:8], "big")


@lru_cache(maxsize=1)
def _luts():
    import numpy as np

    v = np.arange(256, dtype=np.float64) / 255.0
    to_lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).astype(np.float32)
    return to_lin


def _to_srgb(x):
    import numpy as np

    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)


@lru_cache(maxsize=8)
def _kernel(sigma: float):
    import numpy as np

    r = max(1, int(math.ceil(3 * sigma)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return (k / k.sum()).astype(np.float32)


def _blur(a, sigma: float):
    """Separable Gaussian, reflect-padded, zero phase (no shift), on HxW or HxWxC float32."""
    import numpy as np

    if sigma <= 0:
        return a
    k = _kernel(float(sigma))
    r = len(k) // 2
    pad = [(r, r), (0, 0)] + [(0, 0)] * (a.ndim - 2)
    p = np.pad(a, pad, mode="reflect")
    out = sum(k[i] * p[i:i + a.shape[0]] for i in range(len(k)))
    pad = [(0, 0), (r, r)] + [(0, 0)] * (a.ndim - 2)
    p = np.pad(out, pad, mode="reflect")
    return sum(k[i] * p[:, i:i + a.shape[1]] for i in range(len(k))).astype(np.float32)


def exposure(lin) -> tuple[float, float]:
    """(multiplier, metered mean): the auto exposure's change against the stage exposure."""
    import numpy as np

    y = float(np.mean(0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]))
    lo, hi = AE_BAND
    if y <= 1e-6:
        return AE_OPEN_MAX, y
    m = lo / y if y < lo else (hi / y if y > hi else 1.0)
    return min(m, AE_OPEN_MAX), y


def awb_gains(lin) -> tuple[float, float, float]:
    """Grey-world gains (R, G, B) with the correction limited to AWB_LIMIT."""
    import numpy as np

    m = lin.reshape(-1, 3).mean(axis=0) + 1e-6
    lr = float(np.clip(math.log(m[1] / m[0]), -AWB_LIMIT[0], AWB_LIMIT[0]))
    lb = float(np.clip(math.log(m[1] / m[2]), -AWB_LIMIT[1], AWB_LIMIT[1]))
    return math.exp(lr), 1.0, math.exp(lb)


def noise_sigma(s, gain: float):
    """Per-pixel noise sigma in linear units at linear signal s (1 = saturation) and gain."""
    import numpy as np

    return np.sqrt(gain * np.clip(s, 0, None) / N_EFF + (gain * READ_EFF) ** 2)


def apply(rgb, cam: str, key: str, idx: int):
    """uint8 HxWx3 (or 4) -> uint8 HxWx3 through the camera and its MJPEG. Odd input is returned unchanged."""
    import numpy as np
    from PIL import Image

    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[2] < 3 or a.shape[0] < 8 or a.shape[1] < 8:
        return rgb
    lin = _luts()[np.ascontiguousarray(a[..., :3]).astype(np.uint8)]
    # 1. lens (linear light)
    lin = _blur(lin, LENS_SIGMA)
    # 2. auto exposure (gain against the stage exposure)
    g, _ = exposure(lin)
    s = lin * g
    # 3. sensor: shot + read noise at that gain, then saturation
    rng = np.random.default_rng(_seed(MODEL, key, cam, idx))
    s = s + rng.standard_normal(s.shape, dtype=np.float32) * noise_sigma(s, max(g, 1e-3)).astype(np.float32)
    s = np.clip(s, 0.0, 1.0)
    # 4. auto white balance (limited grey world), white still clips
    s = np.clip(s * np.asarray(awb_gains(s), np.float32), 0.0, 1.0)
    # 5. tone: sRGB, true black
    f = _to_srgb(s).astype(np.float32)
    # 6. sharpening on luma
    y = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
    f = f + (SHARP_AMOUNT * (y - _blur(y, SHARP_SIGMA)))[..., None]
    out = np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)
    # 7. the camera's MJPEG
    b = io.BytesIO()
    Image.fromarray(out).save(b, "JPEG", quality=JPEG_Q, subsampling=2)
    b.seek(0)
    return np.asarray(Image.open(b).convert("RGB"))
