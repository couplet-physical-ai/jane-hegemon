"""Colour space of the kit's authored colours (lineage-12 world change: the kit colour fault, overseer 17:36Z Nov 27).

The fault: OrbLang colours (`color = "#rrggbb"`, a colour name or `[r, g, b]`) are sRGB display values (Orb's own glb
seam decodes them with `srgb_to_linear`), but Orb's Isaac/USD seam writes the value straight into the
UsdPreviewSurface `diffuseColor` of its colour look `c_<r>_<g>_<b>_<a>` (orb/seams/isaac.py `look()`), and
`diffuseColor` is a LINEAR input. The kit copied those looks verbatim into every task's setting layer
(tasks/kit/build.py `setting_layer`), `texture_looks` used the value as its texture scale, and every realism level read
it as linear (tasks/kit/realism/build.py `_shader_info`, level 3, 4, 7). With the lab's fixed camera exposure a dark
colour renders pale: #3a2a1e (a dark oak, linear 0.042) went in as 0.227 (a pale oak).

The fix decodes each Orb colour look ONCE, where the kit authors the setting layer, before anything reads it, and
stamps the layer (`customLayerData["exowatt:colour_space"] = "linear"`), so a layer is never decoded twice and a check
can tell a corrected layer from an old one without pxr. Only colour looks are touched: textures already carry their
own colour space (`sourceColorSpace` / `colorSpace` sRGB), the realism levels already decode their own hex colours
(`_lin(_hex(...))`), and the lab cell's materials are authored linear.

Stdlib only (no pxr): the decode, the look-name rule and the marker. tasks.kit.build and tasks.kit.colourfix use them.
"""
from __future__ import annotations

import re

MARK_KEY = "exowatt:colour_space"
MARK_VALUE = "linear"
# Orb's colour look: `c_` + round(c * 255) of r, g, b, a (orb/seams/isaac.py look()); a finishes copy of one is
# `<item>_<look>_f<k>` (tasks/kit/build.py finishes)
ORB_LOOK = re.compile(r"^c_(\d{1,3})_(\d{1,3})_(\d{1,3})_(\d{1,3})$")
FINISH_COPY = re.compile(r"^.+_(c_\d{1,3}_\d{1,3}_\d{1,3}_\d{1,3})_f\d+$")
HALF_BYTE = 0.5 / 255 + 1e-6      # a look's value lies within half a byte of the bytes in its name (float32 slack)


class ColourError(ValueError):
    """A colour look whose value matches neither the sRGB value its name encodes nor its linear decode."""


def srgb_to_linear(c: float) -> float:
    """IEC 61966-2-1 sRGB decode of one 0..1 channel (the same formula as Orb's glb seam and the realism kit)."""
    c = float(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    c = float(c)
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def hex_linear(h: str) -> tuple[float, float, float]:
    """"#rrggbb" -> linear RGB (what a corrected setting layer holds for that OrbLang colour)."""
    h = h.lstrip("#")
    return tuple(srgb_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))


def look_name(material_name: str) -> str | None:
    """The Orb colour look a setting material is (its own name, or the look a finishes copy was made from), else None."""
    if ORB_LOOK.match(material_name):
        return material_name
    m = FINISH_COPY.match(material_name)
    return m.group(1) if m else None


def look_bytes(name: str) -> tuple[int, int, int]:
    m = ORB_LOOK.match(name)
    if not m:
        raise ColourError(f"{name}: not an Orb colour look name")
    return tuple(int(m.group(i)) for i in (1, 2, 3))


def decode_look(name: str, rgb) -> tuple[tuple[float, float, float], bool]:
    """(linear rgb, changed) for an Orb colour look's diffuseColor value `rgb`. The value is the sRGB colour its name
    encodes (within half a byte: `[0.42, 0.42, 0.41]` is named c_107_107_105) -> decoded. A value that already equals
    the linear decode (a layer built after Orb's seam itself decodes) is kept. Anything else is refused: a look whose
    colour came from somewhere unknown is never guessed at."""
    b = look_bytes(name)
    v = [float(x) for x in rgb]
    if all(abs(x - k / 255) <= HALF_BYTE for x, k in zip(v, b)):
        return tuple(srgb_to_linear(x) for x in v), any(abs(srgb_to_linear(x) - x) > 0 for x in v)
    if all(abs(x - srgb_to_linear(k / 255)) <= 2 * HALF_BYTE for x, k in zip(v, b)):
        return tuple(v), False
    raise ColourError(f"{name}: diffuseColor {tuple(round(x, 6) for x in v)} is neither the sRGB colour of its name "
                      f"{b} nor its linear decode")


def text_is_linear(setting_text: str) -> bool:
    """Does a setting layer's text carry the corrected-colour stamp (cheap: the layer header only, no pxr)?"""
    head = setting_text[:setting_text.find("def ")] if "def " in setting_text else setting_text
    return re.search(r'string "?' + re.escape(MARK_KEY) + r'"? = "' + MARK_VALUE + '"', head) is not None
