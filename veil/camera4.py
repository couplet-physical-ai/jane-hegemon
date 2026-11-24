"""The bench cameras' feed model "imx678-v2" (era2-floor, D99 note 21 decision 4; selected only by an exam's
`veil.camera_model: "imx678-v2"`; no exam selects it): imx678-v1 (veil/camera3.py, unchanged and imported) with the
exposure set BEFORE the sensor clips, as a real camera does.

Why. imx678-v1 applies its auto exposure to the rendered 8-bit frame. Whatever the render already clipped stays clipped:
when the exposure closes on a bright frame, those highlights become a flat grey-white, where a real camera closes the
exposure before the sensor saturates and keeps them (era2-render, lineages/lineage-10/render.md section 8: the dressed
control under the sensor's linear response clips 5.5-6.4 % and is greyed; real clipped per near-white pixel, top view,
0.41-0.67). The physical order is: scene light -> exposure (from the meter) -> saturation -> the camera's processing.

How, with the frames the render makes today. The render's own tone curve (Kit's ACES filmic, `rtx:post:tonemap:op` 6:
dressing levels <= 7 and the P4a stages without a render look) is a fixed per-pixel function of the exposed
scene-linear light, the same on R, G and B, that rolls light up to about 7.2 times the clipping level into the top
codes. Its measured inverse (`INV`, era2-render: a lane render's HdrColor AOV beside its op-6 frame on the P4a stage,
lineages/lineage-10/render-tools/aces_to_linear_lut.json "inv"; checked against a real op-1 render of the same scene,
mean |d| 0.54 DN) gives back the exposed scene-linear light, highlights above the clip included (coarsely: the top 20
codes span 1.0 to 7.2). This model reads the frame through INV instead of the sRGB curve, so step 2 below meters and
exposes real headroom; then the sensor clips. Below the clip the result equals the sensor's linear response (dressing
level 8's intent); above it the light the exposure brings back under saturation is kept.

Steps (camera3's, in its order; only 0 and 2 differ):
0. Input: the op-6 frame -> exposed scene-linear light by INV (no clip; 1 = the render exposure's clipping level).
1. Lens: camera3.LENS_SIGMA on linear light.
2. Auto exposure, metered on what the sensor would output: the multiplier g such that the mean linear luminance of
   clip(g * light) sits in camera3.AE_BAND (0.10-0.40, the six real sets); inside the band g = 1; above it the
   exposure closes until the CLIPPED output meters at the band's top (a real camera's converged AE reads its own
   saturated output), below it opens to the bottom edge, at most camera3.AE_OPEN_MAX. Solved by bisection on g.
3.-7. Sensor noise at that gain, then saturation; white balance; sRGB with true black; sharpening; MJPEG q50:
   exactly camera3's code and constants.

Only for frames rendered through op 6. A frame rendered with the linear operator (level 8, op 1) has no headroom left
and must not be read through INV. A lane-side version of the same order needs no inverse: a render that hands the
camera the scene-linear light (HdrColor, or a linear render with the exposure set by this meter before the clip).

    from veil.camera4 import apply
    out = apply(rgb_uint8_hxwx3, cam="top", key="P4a/nominal/reg|960001", idx=123)
"""
from __future__ import annotations

import io
from functools import lru_cache

from veil import camera3 as _c3

MODEL = "imx678-v2"

# code (0-255, any channel) of the op-6 frame -> exposed scene-linear light (measured; see the module text)
INV = (
    0.0005168915, 0.001384735, 0.002296448, 0.003243446, 0.004196167, 0.00485611, 0.005577087, 0.006443024, 0.007106781, 0.007579803,
    0.008068085, 0.008651733, 0.009319305, 0.01011658, 0.01072311, 0.01169586, 0.0126152, 0.01344299, 0.01415634, 0.0149231,
    0.01568604, 0.01628113, 0.0171051, 0.01785278, 0.01863098, 0.01940918, 0.02009583, 0.02087402, 0.02159119, 0.02233124,
    0.02322388, 0.02407837, 0.02481079, 0.02571106, 0.026474, 0.02732849, 0.02824402, 0.02915955, 0.03007507, 0.03094482,
    0.03182983, 0.03277588, 0.03369141, 0.03463745, 0.03552246, 0.03631592, 0.037323, 0.03833008, 0.03945923, 0.04046631,
    0.04144287, 0.04248047, 0.04348755, 0.04437256, 0.04534912, 0.04638672, 0.04748535, 0.04824829, 0.04916382, 0.05007935,
    0.05107117, 0.05209351, 0.0531311, 0.05392456, 0.05508423, 0.05621338, 0.05722046, 0.05825806, 0.05950928, 0.06066895,
    0.06170654, 0.06283569, 0.06384277, 0.06530762, 0.06652832, 0.06787109, 0.06921387, 0.07043457, 0.07165527, 0.07275391,
    0.07391357, 0.07525635, 0.07666016, 0.07788086, 0.07904053, 0.08044434, 0.08172607, 0.08282471, 0.08435059, 0.08563232,
    0.08666992, 0.08813477, 0.08956909, 0.09106445, 0.09265137, 0.09393311, 0.09552002, 0.09692383, 0.0982666, 0.09997559,
    0.1013794, 0.1030273, 0.1046753, 0.1062622, 0.1079102, 0.109375, 0.1109009, 0.1125488, 0.1142578, 0.1158447,
    0.1173706, 0.1190186, 0.1207886, 0.1226196, 0.1243896, 0.1260986, 0.1278076, 0.1296387, 0.1314697, 0.1330566,
    0.1348877, 0.1368408, 0.1385498, 0.1405029, 0.1425781, 0.1447754, 0.1467285, 0.1489258, 0.151123, 0.1533203,
    0.1553955, 0.1575928, 0.15979, 0.1617432, 0.1638184, 0.1657715, 0.1678467, 0.1697998, 0.1721191, 0.1745605,
    0.1768799, 0.1791992, 0.1815186, 0.1844482, 0.1872559, 0.1896973, 0.1923828, 0.1950073, 0.197998, 0.2006836,
    0.2032471, 0.2061768, 0.2087402, 0.2119141, 0.2150879, 0.2192383, 0.222168, 0.2269287, 0.2296143, 0.2341309,
    0.236084, 0.2390137, 0.2419434, 0.2457275, 0.2484131, 0.2524414, 0.2565918, 0.2600098, 0.2644043, 0.2683105,
    0.2722168, 0.2766113, 0.2807617, 0.2861328, 0.2905273, 0.2958984, 0.3005371, 0.3061523, 0.3112793, 0.3166504,
    0.3193359, 0.3249512, 0.329834, 0.3352051, 0.3413086, 0.3466797, 0.3525391, 0.3586426, 0.3662109, 0.3703613,
    0.3757324, 0.3820801, 0.3891602, 0.3962402, 0.4040527, 0.4101562, 0.4172363, 0.4250488, 0.4333496, 0.4399414,
    0.447998, 0.456543, 0.465332, 0.4746094, 0.4841309, 0.4943848, 0.5048828, 0.515625, 0.5268555, 0.5375977,
    0.550293, 0.5620117, 0.5737305, 0.5869141, 0.6015625, 0.6147461, 0.6298828, 0.6469727, 0.6621094, 0.6796875,
    0.699707, 0.7192383, 0.7373047, 0.7583008, 0.7832031, 0.8071289, 0.8325195, 0.8574219, 0.8881836, 0.9169922,
    0.9492188, 0.9863281, 1.025391, 1.058594, 1.100586, 1.144531, 1.193359, 1.236328, 1.30957, 1.378906,
    1.458008, 1.532227, 1.62793, 1.733398, 1.842773, 1.969727, 2.109375, 2.283203, 2.541016, 2.833984,
    3.0625, 3.494141, 3.935547, 4.679688, 5.757812, 7.195312,
)


@lru_cache(maxsize=1)
def _inv():
    import numpy as np

    return np.asarray(INV, np.float32)


def _luma(x):
    return 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]


def exposure(light) -> tuple[float, float]:
    """(multiplier g, metered mean of the clipped output at g): converged auto exposure metered after saturation."""
    import numpy as np

    y = _luma(light).astype(np.float32)
    lo, hi = _c3.AE_BAND

    def meter(g: float) -> float:
        return float(np.mean(np.minimum(y * g, 1.0)))

    m1 = meter(1.0)
    if lo <= m1 <= hi:
        return 1.0, m1
    if m1 > hi:
        a, b, target = 0.0, 1.0, hi
    else:
        if meter(_c3.AE_OPEN_MAX) <= lo:
            return _c3.AE_OPEN_MAX, meter(_c3.AE_OPEN_MAX)
        a, b, target = 1.0, _c3.AE_OPEN_MAX, lo
    for _ in range(40):
        g = 0.5 * (a + b)
        if meter(g) > target:
            b = g
        else:
            a = g
    g = 0.5 * (a + b)
    return g, meter(g)


def apply(rgb, cam: str, key: str, idx: int):
    """uint8 HxWx3 (or 4), rendered through op 6 -> uint8 HxWx3 through the camera and its MJPEG. Odd input is returned
    unchanged."""
    import numpy as np
    from PIL import Image

    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[2] < 3 or a.shape[0] < 8 or a.shape[1] < 8:
        return rgb
    light = _inv()[np.ascontiguousarray(a[..., :3]).astype(np.uint8)]
    # 1. lens (linear light)
    light = _c3._blur(light, _c3.LENS_SIGMA)
    # 2. auto exposure metered on the sensor's (clipped) output, applied before saturation
    g, _ = exposure(light)
    s = light * g
    # 3. sensor: shot + read noise at that gain, then saturation
    rng = np.random.default_rng(_c3._seed(MODEL, key, cam, idx))
    s = s + rng.standard_normal(s.shape, dtype=np.float32) * _c3.noise_sigma(s, max(g, 1e-3)).astype(np.float32)
    s = np.clip(s, 0.0, 1.0)
    # 4. auto white balance (limited grey world), white still clips
    s = np.clip(s * np.asarray(_c3.awb_gains(s), np.float32), 0.0, 1.0)
    # 5. tone: sRGB, true black
    f = _c3._to_srgb(s).astype(np.float32)
    # 6. sharpening on luma
    yy = 0.299 * f[..., 0] + 0.587 * f[..., 1] + 0.114 * f[..., 2]
    f = f + (_c3.SHARP_AMOUNT * (yy - _c3._blur(yy, _c3.SHARP_SIGMA)))[..., None]
    out = np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)
    # 7. the camera's MJPEG
    b = io.BytesIO()
    Image.fromarray(out).save(b, "JPEG", quality=_c3.JPEG_Q, subsampling=2)
    b.seek(0)
    return np.asarray(Image.open(b).convert("RGB"))
