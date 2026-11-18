"""The bench cameras' sensor model v2 ("usb-v2", lineage 3+, D45): an inexpensive USB camera's optics, sensor and
on-camera processing, simulated in that order on the rendered frame (leak R3).

v1 (veil/camera.py, frozen for lineage 2) put a soft blur, a tint, a tone curve, white per-pixel noise and one JPEG pass
over the render. The canary of Nov 18 still read its frames as "a rendered scene with camera noise added": the noise sat
evenly on top of perfectly clean shading, crisp edges and noiseless gradients. A real cheap camera does not add grain
to a clean picture; it scatters light in its lens, samples a colour mosaic, adds signal-dependent noise and fixed
patterns, and then its processor demosaics, colour-corrects, sharpens (halos), smears chroma and compresses. v2 does
that, with every number taken from what such cameras are, never from any score (severity is set before a lineage):

Sensors (datasheet class). Pole camera: an OV7725-class VGA sensor (1/4", 6.0 um pixels, SNR 50 dB, dynamic range
60 dB, 3.8 V/lux-s). Gripper cameras: an OV7670-class VGA module (1/6", 3.6 um pixels, SNR 46 dB, dynamic range 52 dB,
1.3 V/lux-s; about 1/3 of the pole camera's light per pixel, so its auto gain runs 2-4x where the pole camera's runs
1-2x). The equivalent full well is 10^(SNR/10) electrons divided by the analog gain; read noise is 10^(-DR/20) of full
scale times the gain. A lab lit at ~500 lux (overhead LED panels) at f/2.0 and 1/30 s puts a mid-grey surface near 20%
of full scale, so photon noise at mid-grey is ~1% (pole) to ~2% (gripper) of the signal: a cheap camera in a well-lit
room is not grainy, it is mushy.
Fixed pattern (EMVA 1288 values typical of low-cost CMOS): photo-response non-uniformity 0.6-1.0%, column offsets
0.08-0.15% of full scale (visible as faint vertical striping in dark areas), temporal row noise 0.04-0.08%, and a few
hot pixels left after the on-chip defect correction (2-6 on the pole camera, 4-9 on a gripper camera).
Mains flicker: 60 Hz mains give a 120 Hz ripple on LED panels (percent flicker of commercial LED drivers is typically
up to ~10%, IEEE 1789). With the anti-flicker setting right (exposure a multiple of 1/120 s) nothing shows; with the
50 Hz default many UVC cameras ship with (exposure n/100 s) the rolling shutter shows horizontal bands of
m * |sinc(120 T)| = 1.0-1.3%, ~3.5 cycles over the frame (120 Hz * ~29 ms readout), rolling slowly (the camera clock
and the mains are not locked). Each camera's setting is drawn once (by its name).
Optics: a plastic M12/module lens at f/2.0: softness sigma 0.5-0.7 px in the centre growing to 1.0-1.5 px (gripper
1.2-1.8 px) in the corners (field curvature); veiling glare index 2-3.5% (pole) and 3.5-6% (gripper module behind a
cover window), ISO 9358 range for uncoated plastic optics, scattered at two scales (~30 px and ~6 px); relative
illumination 72-82% (pole) / 60-72% (gripper) in the corners after the module's lens-shading correction, with its
optical centre off by up to 4% and a residual colour shading of +/-2.5% per channel; gripper lenses carry a smudge
(a soft haze over part of the field, 4-10%) and both have 1-4 soft sensor-dust shadows of 1.5-4%. No depth of field:
with focal lengths of ~1.3-2.4 mm at f/2.0 a near finger 5 cm away blurs by under 3 px at full resolution (thin lens,
c = (f/N) * f_px * |1/s - 1/d|), below what survives the frames' downscaling.
Exposure and colour: the auto exposure settles per camera on its typical view (the pole camera over the dark bench
+0.15-0.45 EV, the gripper cameras -0.15-+0.15 EV; whites clip hard at the sensor), then drifts slowly (+/-2-3.5%) and
hunts now and then (a damped +/-4-8% swing over ~1 s, seeded per shift); the auto white balance of a cheap ISP under
LED light misses by ~300-500 K plus a green/magenta tint (R gain 0.93-1.07, B 0.90-1.06, G 0.98-1.02) and drifts
+/-1-2%; the colour matrix desaturates (0.82-0.95) and twists hue by up to +/-4 degrees. The exposure and colour never
react to scene content, so a scene's own light change is not compensated (the conditions keep their severity).
Processing: RGGB mosaic and bilinear demosaic (zipper and false colour on fine edges), sRGB tone curve with a mild
S-curve, chroma noise reduction (chroma blurred, sigma 1.0-1.6 px), luma noise reduction whose strength follows the
analog gain as in cheap ISPs (a 3x3 median blended in at (gain - 1) / 4, at most 0.6), edge enhancement by unsharp mask on luma (radius
1.0-1.6 px, 60-110%, coring 2-4 levels: the halo of webcam sharpening), 4:2:0 chroma and on-camera MJPEG at the real
stream resolution (640x480) with quantization tables equivalent to IJG quality 72-86 (pole) / 62-80 (gripper modules).
Not modelled: motion blur and rolling-shutter skew (the hook samples frames at the monitor period, not consecutive
frames), lens distortion and lateral colour shifts (geometry must not change: checkers and Jev localize from pixels).

Geometry is unchanged: every spatial operation is a symmetric (zero-phase) filter or a per-pixel gain, so object
centroids stay where the renderer put them (< 0.25 px) and an edge's half-way crossing in linear light moves < 0.2 px.
In code values (sRGB) a high-contrast edge's mid-level crossing moves up to ~0.5 px toward the dark side, because the
lens blurs light, not code values: a bright object reads up to half a pixel larger at full resolution, as through any
real lens (tests: veil/tests/test_camera2.py). Deterministic and paired like
v1: per-camera constants by name, per-frame noise seeded by (cell key, camera, frame index), drift and hunting seeded by
(cell key, camera) as functions of the frame time, so the paired arms of a comparison see identical pictures.

    from veil.camera2 import apply
    out = apply(rgb_uint8_hxwx3, cam="top", key="P4a/nominal/reg|960001", idx=123)
"""
from __future__ import annotations

import hashlib
import io
import math
from functools import lru_cache

MODEL = "usb-v2"
FPS = 30.0
LAB_FLICKER = 0.08          # percent flicker of the lab's LED panels at 120 Hz (fraction)


def _u(*parts) -> float:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:8], "big") / 2**64


def _seed(*parts) -> int:
    return int.from_bytes(hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()[:8], "big")


def _lerp(lo: float, hi: float, u: float) -> float:
    return lo + (hi - lo) * u


@lru_cache(maxsize=16)
def camera_params(cam: str) -> dict:
    """Fixed per camera (by name): the camera's own build, settings and defects."""
    u = lambda k: _u(MODEL, cam, k)  # noqa: E731
    wrist = "wrist" in cam
    snr_db, dr_db = (46.0, 52.0) if wrist else (50.0, 60.0)
    agc = _lerp(2.0, 4.0, u("agc")) if wrist else _lerp(1.0, 2.0, u("agc"))
    wrong_af = u("antiflicker") < 0.5          # the 50 Hz default in a 60 Hz lab
    t_exp = (1 + int(u("texp") * 3)) / 100.0   # n/100 s under the 50 Hz setting
    x = 120.0 * t_exp
    band = LAB_FLICKER * abs(math.sin(math.pi * x) / (math.pi * x)) if wrong_af else 0.0015
    return {
        "wrist": wrist,
        "fw": 10 ** (snr_db / 10) / agc,                                      # equivalent full well (e-)
        "read": 10 ** (-dr_db / 20) * agc,                                    # read noise, fraction of full scale
        "prnu": _lerp(0.006, 0.010, u("prnu")),
        "col_fpn": _lerp(0.0008, 0.0015, u("col")),
        "row_noise": _lerp(0.0004, 0.0008, u("row")),
        "hot_n": int(_lerp(4, 10, u("hotn"))) if wrist else int(_lerp(2, 7, u("hotn"))),
        "band": band,
        "band_cycles": 120.0 * _lerp(0.028, 0.031, u("readout")),
        "band_beat": _lerp(0.03, 0.3, u("beat")),
        "band_phase": 2 * math.pi * u("bphase"),
        "soft_c": _lerp(0.5, 0.7, u("softc")),
        "soft_e": _lerp(1.2, 1.8, u("softe")) if wrist else _lerp(1.0, 1.5, u("softe")),
        "glare": _lerp(0.035, 0.06, u("glare")) if wrist else _lerp(0.02, 0.035, u("glare")),
        "glare_near": 0.4,                                                    # share of the glare at the ~6 px scale
        "vig": _lerp(0.28, 0.40, u("vig")) if wrist else _lerp(0.18, 0.28, u("vig")),
        "vig_dx": _lerp(-0.04, 0.04, u("vdx")), "vig_dy": _lerp(-0.04, 0.04, u("vdy")),
        "cshade": tuple(_lerp(-0.025, 0.025, u(f"cs{c}")) for c in "rgb"),
        "smudge": _lerp(0.04, 0.10, u("smudge")) if wrist else 0.0,
        "dust_n": 1 + int(u("dustn") * 4),
        "ev": _lerp(-0.15, 0.15, u("ev")) if wrist else _lerp(0.15, 0.45, u("ev")),
        "ae_drift": _lerp(0.02, 0.035, u("aed")),
        "hunt_amp": _lerp(0.04, 0.08, u("hunt")),
        "wb": (_lerp(0.93, 1.07, u("wbr")), _lerp(0.98, 1.02, u("wbg")), _lerp(0.90, 1.06, u("wbb"))),
        "wb_drift": _lerp(0.01, 0.02, u("wbd")),
        "sat": _lerp(0.82, 0.95, u("sat")),
        "hue_deg": _lerp(-4.0, 4.0, u("hue")),
        "contrast": _lerp(0.06, 0.14, u("scurve")),
        "pedestal": _lerp(0.001, 0.003, u("ped")),
        "usm_radius": _lerp(1.0, 1.6, u("usmr")),
        "usm_percent": int(_lerp(60, 110, u("usmp"))),
        "usm_threshold": int(_lerp(2, 5, u("usmt"))),
        "nr_chroma": _lerp(1.0, 1.6, u("nrc")),
        "nr_luma": min(0.6, max(0.0, (agc - 1.0) / 4.0)),                     # ISP luma NR follows the gain
        "jpeg": int(_lerp(62, 80, u("q"))) if wrist else int(_lerp(72, 86, u("q"))),
    }


# ---------------------------------------------------------------------------------------------------- helpers
@lru_cache(maxsize=2)
def _luts():
    import numpy as np

    x = np.arange(256, dtype=np.float64) / 255.0
    lin = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)
    y = np.linspace(0.0, 1.0, 4096)
    srgb = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(y, 1 / 2.4) - 0.055)
    return lin, srgb.astype(np.float32)


def _binom(a):
    """Separable [1 4 6 4 1]/16 (sigma 1 px), reflected edges, zero phase. a: HxW or HxWxC float32."""
    import numpy as np

    pad = [(2, 2), (2, 2)] + [(0, 0)] * (a.ndim - 2)
    p = np.pad(a, pad, mode="reflect")
    h = (p[:, :-4] + 4 * p[:, 1:-3] + 6 * p[:, 2:-2] + 4 * p[:, 3:-1] + p[:, 4:]) * (1 / 16)
    return (h[:-4] + 4 * h[1:-3] + 6 * h[2:-2] + 4 * h[3:-1] + h[4:]) * (1 / 16)


def _wide(a, factor: int, passes: int = 2):
    """A wide symmetric blur (sigma ~ factor * 1.4 px): area-downsample, binomial passes, bilinear upsample."""
    import numpy as np
    from PIL import Image

    h, w = a.shape[:2]
    hs, ws = max(2, h // factor), max(2, w // factor)
    chans = a[..., None] if a.ndim == 2 else a
    out = np.empty(chans.shape, dtype=np.float32)
    for c in range(chans.shape[2]):
        im = Image.fromarray(np.ascontiguousarray(chans[..., c], dtype=np.float32))
        s = np.asarray(im.resize((ws, hs), Image.BOX), dtype=np.float32)
        for _ in range(passes):
            s = _binom(s)
        out[..., c] = np.asarray(Image.fromarray(np.ascontiguousarray(s, dtype=np.float32)).resize((w, h), Image.BILINEAR), dtype=np.float32)
    return out[..., 0] if a.ndim == 2 else out


def _smooth_field(rng, h: int, w: int, cell: int):
    """A smooth random field (zero mean, unit-ish std) with features of ~`cell` px."""
    import numpy as np
    from PIL import Image

    gh, gw = max(2, h // cell + 2), max(2, w // cell + 2)
    g = rng.standard_normal((gh, gw)).astype(np.float32)
    f = np.asarray(Image.fromarray(g).resize((w, h), Image.BICUBIC), dtype=np.float32)
    return (f - f.mean()) / (f.std() + 1e-6)


@lru_cache(maxsize=12)
def _maps(cam: str, h: int, w: int) -> dict:
    """Fixed per camera and resolution: lens softness map, shading (vignette, colour shading, residual), dirt, dust,
    PRNU, column offsets, hot pixels."""
    import numpy as np

    p = camera_params(cam)
    rng = np.random.default_rng(_seed(MODEL, cam, "maps", h, w))
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    xn, yn = (x - w / 2) / (w / 2), (y - h / 2) / (h / 2)
    r2 = (xn ** 2 + yn ** 2) / 2.0                                     # 0 centre .. 1 corners
    soft = p["soft_c"] + (p["soft_e"] - p["soft_c"]) * r2
    rv2 = ((xn - p["vig_dx"]) ** 2 + (yn - p["vig_dy"]) ** 2) / 2.0
    vig = 1.0 - p["vig"] * np.clip(rv2, 0, 1.5) ** 1.1
    resid = 1.0 + 0.012 * _smooth_field(rng, h, w, max(h, w) // 3)
    shade = np.stack([vig * resid * (1.0 + p["cshade"][c] * r2) for c in range(3)], axis=-1).astype(np.float32)
    dirt = np.zeros((h, w), np.float32)
    if p["smudge"] > 0:
        f = _smooth_field(rng, h, w, max(h, w) // 5)
        cx, cy = rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6)
        blob = np.exp(-(((xn - cx) ** 2 + (yn - cy) ** 2) / 0.5))
        dirt = (p["smudge"] * np.clip(0.5 + 0.5 * f, 0, 1) * blob).astype(np.float32)
    dust = np.ones((h, w), np.float32)
    for _ in range(p["dust_n"]):
        cx, cy, rad = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(5, 14)
        depth = rng.uniform(0.015, 0.04)
        dust *= (1.0 - depth * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * rad ** 2))).astype(np.float32)
    prnu = (1.0 + p["prnu"] * rng.standard_normal((h, w))).astype(np.float32)
    col = (p["col_fpn"] * rng.standard_normal(w)).astype(np.float32)
    n = p["hot_n"]
    hot = (rng.integers(0, h, n), rng.integers(0, w, n), rng.uniform(0.06, 0.4, n).astype(np.float32))
    return {"soft": soft.astype(np.float32), "shade": shade, "dirt": dirt, "dust": dust, "prnu": prnu, "col": col,
            "hot": hot}


def exposure(cam: str, key: str, t: float) -> float:
    """Exposure multiplier at frame time t (s): the camera's settled level, slow drift, and occasional hunting."""
    p = camera_params(cam)
    u = lambda *k: _u(MODEL, key, cam, "ae", *k)  # noqa: E731
    d = 0.0
    for i, period in enumerate((11.0, 29.0, 73.0)):
        T = period * (0.7 + 0.6 * u("T", i))
        d += math.sin(2 * math.pi * t / T + 2 * math.pi * u("ph", i)) / 1.7
    hunt, slot = 0.0, 20.0
    k = int(math.floor(t / slot))
    for j in (k - 1, k):
        if j < 0 or u("hunt", j) >= 0.4:
            continue
        tau = (j + u("tau", j)) * slot
        dt = t - tau
        if 0.0 <= dt < 5.0:
            hunt += p["hunt_amp"] * math.exp(-dt / 0.8) * math.sin(2 * math.pi * dt / (0.7 + 0.5 * u("hp", j)))
    return 2.0 ** p["ev"] * math.exp(p["ae_drift"] * d + hunt)


def white_balance(cam: str, key: str, t: float) -> tuple:
    p = camera_params(cam)
    u = lambda *k: _u(MODEL, key, cam, "wb", *k)  # noqa: E731
    out = []
    for c in range(3):
        T = (37.0, 53.0, 91.0)[c] * (0.7 + 0.6 * u("T", c))
        out.append(p["wb"][c] * (1.0 + p["wb_drift"] * math.sin(2 * math.pi * t / T + 2 * math.pi * u("ph", c))))
    return tuple(out)


@lru_cache(maxsize=16)
def _ccm(cam: str):
    """Colour matrix of the cheap ISP: luminance-preserving desaturation plus a small hue twist."""
    import numpy as np

    p = camera_params(cam)
    lum = np.array([0.2126, 0.7152, 0.0722], np.float32)
    L = np.tile(lum, (3, 1))
    sat = L + p["sat"] * (np.eye(3, dtype=np.float32) - L)
    a = math.radians(p["hue_deg"])
    k = np.ones((3, 3), np.float32) / 3.0
    s3 = math.sqrt(1 / 3)
    rot = (math.cos(a) * np.eye(3) + (1 - math.cos(a)) * k
           + math.sin(a) * s3 * np.array([[0, -1, 1], [1, 0, -1], [-1, 1, 0]], np.float32))
    return (rot @ sat).astype(np.float32)


def _demosaic(mos):
    """Bilinear demosaic of an RGGB mosaic (zero phase per channel)."""
    import numpy as np

    h, w = mos.shape
    R = np.zeros((h, w), np.float32)
    G = np.zeros((h, w), np.float32)
    B = np.zeros((h, w), np.float32)
    R[0::2, 0::2] = mos[0::2, 0::2]
    G[0::2, 1::2] = mos[0::2, 1::2]
    G[1::2, 0::2] = mos[1::2, 0::2]
    B[1::2, 1::2] = mos[1::2, 1::2]

    def conv(a, k):
        p = np.pad(a, 1, mode="reflect")
        out = np.zeros_like(a)
        for dy in range(3):
            for dx in range(3):
                if k[dy][dx]:
                    out += k[dy][dx] * p[dy:dy + h, dx:dx + w]
        return out
    k_rb = ((0.25, 0.5, 0.25), (0.5, 1.0, 0.5), (0.25, 0.5, 0.25))
    k_g = ((0.0, 0.25, 0.0), (0.25, 1.0, 0.25), (0.0, 0.25, 0.0))
    return np.stack([conv(R, k_rb), conv(G, k_g), conv(B, k_rb)], axis=-1)


# ---------------------------------------------------------------------------------------------------- the model
def apply(rgb, cam: str, key: str, idx: int):
    """uint8 HxWx3 (or 4) -> uint8 HxWx3 through the camera model. Never raises on odd input: returns it unchanged."""
    import numpy as np
    from PIL import Image, ImageFilter

    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[2] < 3 or a.shape[0] < 8 or a.shape[1] < 8:
        return rgb
    h, w = a.shape[:2]
    p = camera_params(cam)
    if h % 2 or w % 2:   # the mosaic wants even sizes: repeat the last row / column, cropped again at the end
        a = np.concatenate([a, a[-1:]], axis=0) if h % 2 else a
        a = np.concatenate([a, a[:, -1:]], axis=1) if w % 2 else a
    H, W = a.shape[:2]
    m = _maps(cam, H, W)
    t = float(idx) / FPS
    lin_lut, srgb_lut = _luts()
    x = lin_lut[np.ascontiguousarray(a[..., :3])]                        # scene light (linear)
    # optics: field-dependent softness (centre sharp, corners soft), two-scale veiling glare, smudge haze, dust,
    # vignetting with colour shading
    b1 = _binom(x)
    b2 = _binom(b1)
    s = m["soft"][..., None]
    f1 = np.clip(s, 0.0, 1.0)
    f2 = np.clip((s - 1.0) / 0.414, 0.0, 1.0)
    x = (x * (1 - f1) + b1 * f1) * (1 - f2) + b2 * f2
    near = _wide(x, 4, 1)
    far = _wide(x, 16, 2)
    g = p["glare"]
    x = x * (1 - g) + g * (p["glare_near"] * near + (1 - p["glare_near"]) * far)
    if p["smudge"] > 0:
        d = m["dirt"][..., None]
        x = x * (1 - d) + d * near
    x = x * m["shade"] * m["dust"][..., None]
    # sensor: exposure (settled level, drift, hunting), rolling-shutter flicker bands, mosaic, PRNU, photon + read
    # noise, column offsets, row noise, hot pixels, hard clip at full well
    rows = np.arange(H, dtype=np.float32) / H
    band = 1.0 + p["band"] * np.sin(2 * math.pi * (p["band_cycles"] * rows) + p["band_phase"]
                                     + 2 * math.pi * p["band_beat"] * t)
    x = x * (exposure(cam, key, t) * band.astype(np.float32))[:, None, None]
    mos = np.empty((H, W), np.float32)
    mos[0::2, 0::2] = x[0::2, 0::2, 0]
    mos[0::2, 1::2] = x[0::2, 1::2, 1]
    mos[1::2, 0::2] = x[1::2, 0::2, 1]
    mos[1::2, 1::2] = x[1::2, 1::2, 2]
    mos *= m["prnu"]
    rng = np.random.default_rng(_seed(MODEL, key, cam, idx))
    sig = np.sqrt(np.clip(mos, 0, None) / p["fw"] + p["read"] ** 2)
    mos += sig * rng.standard_normal((H, W), dtype=np.float32)
    mos += m["col"][None, :] + p["row_noise"] * rng.standard_normal((H, 1), dtype=np.float32)
    hy, hx, hv = m["hot"]
    mos[hy, hx] += hv
    mos = np.clip(mos, 0.0, 1.0)
    # processing: demosaic, black level, white balance, colour matrix, tone curve
    x = _demosaic(mos) - p["pedestal"]
    x = x * np.asarray(white_balance(cam, key, t), np.float32)
    x = np.clip(x, 0.0, 1.0) @ _ccm(cam).T
    x = srgb_lut[(np.clip(x, 0.0, 1.0) * 4095).astype(np.int32)]
    c = p["contrast"]
    x = x + c * x * (1 - x) * (2 * x - 1) * 2                            # a mild S-curve around mid-grey
    u8 = (np.clip(x, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    # on-camera: chroma noise reduction, luma edge enhancement (the halo), 4:2:0 MJPEG
    ycc = Image.fromarray(u8).convert("YCbCr")
    Y, Cb, Cr = ycc.split()
    if p["nr_luma"] > 0:
        Y = Image.blend(Y, Y.filter(ImageFilter.MedianFilter(3)), p["nr_luma"])
    Y = Y.filter(ImageFilter.UnsharpMask(radius=p["usm_radius"], percent=p["usm_percent"], threshold=p["usm_threshold"]))
    Cb = Cb.filter(ImageFilter.GaussianBlur(p["nr_chroma"]))
    Cr = Cr.filter(ImageFilter.GaussianBlur(p["nr_chroma"]))
    im = Image.merge("YCbCr", (Y, Cb, Cr)).convert("RGB")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=p["jpeg"], subsampling=2)
    b.seek(0)
    out = np.asarray(Image.open(b).convert("RGB"))
    return out[:h, :w] if (H, W) != (h, w) else out
