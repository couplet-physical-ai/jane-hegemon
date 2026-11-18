"""Lab lighting (leak R3, lineage 5+, D54): render-only light and renderer settings over the dressed P4a lab, so the
light in the frames reads as a real room's and not as an evenly shaded render.

D48 dressed the P4a lab (veil/dressing). What Jane still named was light and shading: "crisp and evenly shaded, closer to
a rendered scene than to compressed webcam video". A lighting layer is a jane-hegemon-owned directory,
`layers/<name>/`, with

- `lighting.usda`: overs on the lab's existing lights, render inputs only (colour tint, specular / diffuse response),
  never `inputs:intensity`, `inputs:colorTemperature`, `inputs:enableColorTemperature`, `inputs:exposure` or a light's
  size (the episode's light DR, light_change and light_flicker set or read those), and never a new light (a new light
  over the bench would keep shining when light_change dims the high-bay, which changes what the condition does);
- `render.json`: RTX renderer settings (light transport: indirect light, ambient occlusion, shadow and reflection
  quality) that the lab server applies from the root layer's `customLayerData.renderSettings` exactly as it applies
  the cameras' exposure. Only keys under ALLOWED_RENDER_PREFIXES; the cameras' exposure, tone mapping, histogram
  (auto exposure) and render-mode keys are refused, so the light conditions keep their meaning on every frame.

At episode start the lane's batch (`veil.lighting.batch`) writes a root layer over the episode's dressed stage: it keeps
that root's metadata (with the render settings merged into `customLayerData.renderSettings`) and sublayers the
lighting layer (strongest) over the dressed root. `check.py` proves it on the composed stage.

The layer id is `<name>-<sha8>` (sha8 over the layer's files, as veil.dressing), so an exam names exactly one layer's
bytes. An unknown name or a sha mismatch fails closed (`layer_dir`).

    from veil import lighting as VL
    VL.layer_id("p4a")                    # -> "p4a-1a2b3c4d"
    VL.wrap(dressed_stage, "p4a-1a2b3c4d", out)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from veil import dressing as VD

HERE = Path(__file__).resolve().parent
LAYERS = HERE / "layers"
LAYER_FILE = "lighting.usda"
RENDER_FILE = "render.json"
ID_RE = VD.ID_RE

# renderer settings a lighting layer may set (Kit carb paths, ':' for '/'): light transport and its sampling, and the
# reconstruction / anti-aliasing mode (how the real-time path tracer's few samples become a full-resolution image)
ALLOWED_RENDER_PREFIXES = ("rtx:indirectDiffuse:", "rtx:ambientOcclusion:", "rtx:directLighting:", "rtx:shadows:",
                           "rtx:reflections:", "rtx:translucency:", "rtx:rtpt:maxBounces",
                           "rtx:rtpt:maxSpecularAndTransmissionBounces", "rtx:rtpt:cached:", "rtx:rtpt:lightcache:",
                           "rtx:post:aa:op", "rtx:post:dlss:execMode")
# never, whatever the prefix: the cameras' exposure, tone mapping and auto exposure, the render mode, physics
REFUSED_RENDER_WORDS = ("tonemap", "histogram", "expos", "rendermode", "pathtracing", "physics", "physx")
# light inputs the episode, its DR or a condition sets or reads: never authored by a lighting layer
CONDITION_LIGHT_INPUTS = ("inputs:intensity", "inputs:colorTemperature", "inputs:enableColorTemperature",
                          "inputs:exposure", "inputs:radius", "inputs:width", "inputs:height", "inputs:normalize")


def layer_sha(d: Path) -> str:
    return VD.layer_sha(d)


def layer_id(name: str, base: Path = LAYERS) -> str:
    d = Path(base) / name
    if not (d / LAYER_FILE).is_file():
        raise ValueError(f"no lighting layer {name!r} under {base}")
    return f"{name}-{layer_sha(d)}"


def layer_dir(lid: str, base: Path = LAYERS) -> Path:
    """The checked layer dir of an id; ValueError when the id is malformed, the layer is missing, or its bytes are not
    the ones the id names."""
    m = ID_RE.match(str(lid or ""))
    if not m:
        raise ValueError(f"lab lighting id {lid!r}: want <name>-<sha8>")
    d = Path(base) / m.group(1)
    if not (d / LAYER_FILE).is_file():
        raise ValueError(f"lab lighting {lid!r}: no layer {m.group(1)!r}")
    have = layer_sha(d)
    if have != m.group(2):
        raise ValueError(f"lab lighting {lid!r}: the layer's files hash to {have}")
    return d


def render_key_ok(k: str) -> bool:
    return k.startswith(ALLOWED_RENDER_PREFIXES) and not any(w in k.lower() for w in REFUSED_RENDER_WORDS)


def render_settings(d: Path) -> dict:
    """The layer's renderer settings ({} when it has none); ValueError on a key outside the allowed prefixes."""
    p = Path(d) / RENDER_FILE
    if not p.is_file():
        return {}
    rs = json.loads(p.read_text())
    rs = {k: v for k, v in rs.items() if not k.startswith("_")}
    bad = [k for k in rs if not render_key_ok(k)]
    if bad:
        raise ValueError(f"lighting render settings not allowed: {bad}")
    for k, v in rs.items():
        if not isinstance(v, (bool, int, float)):
            raise ValueError(f"lighting render setting {k}: want bool, int or float, got {v!r}")
    return rs


def _usda_value(v) -> tuple[str, str]:
    if isinstance(v, bool):
        return "bool", "1" if v else "0"
    if isinstance(v, int):
        return "int", str(v)
    return "double", repr(float(v))


def _setting_lines(rs: dict, indent: str) -> str:
    out = []
    for k in sorted(rs):
        t, val = _usda_value(rs[k])
        out.append(f'{indent}{t} "{k}" = {val}\n')
    return "".join(out)


RS_RE = re.compile(r'^\s*(?:\w+(?:\[\])?)\s+"?([^"\s=]+)"?\s*=', re.M)


def merge_render_settings(entries: list[str], rs: dict) -> list[str]:
    """The root metadata entries with `rs` added to customLayerData.renderSettings (created when absent). A key the
    episode root already sets is refused (the lighting layer never overrides the episode's own settings: those are the
    cameras' exposure)."""
    if not rs:
        return list(entries)
    out, done = [], False
    for e in entries:
        m = re.match(r"(\s*)customLayerData\s*=\s*", e)
        if not m:
            out.append(e)
            continue
        i = e.index("{", m.end() - 1)
        body = VD._block(e, i)[1:-1]
        rm = re.search(r"dictionary\s+renderSettings\s*=\s*", body)
        if rm:
            j = body.index("{", rm.end() - 1)
            inner = VD._block(body, j)
            have = set(RS_RE.findall(inner[1:-1]))
            clash = sorted(set(rs) & have)
            if clash:
                raise ValueError(f"the episode root already sets {clash}: a lighting layer never overrides it")
            ind = re.search(r"\n([ \t]*)\S", inner)
            indent = ind.group(1) if ind else " " * 12
            k = inner.rfind("\n")   # the closing brace's own line: the settings go right above it
            new_inner = (inner[:k + 1] + _setting_lines(rs, indent) + inner[k + 1:] if k > 0
                         else inner[:-1] + "\n" + _setting_lines(rs, indent) + "}")
            body = body[:j] + new_inner + body[j + len(inner):]
        else:
            body = body.rstrip() + "\n        dictionary renderSettings = {\n" + _setting_lines(rs, " " * 12) + "        }\n    "
        out.append(e[:i] + "{" + body + "}" + e[i + len(VD._block(e, i)):])
        done = True
    if not done:
        out.append("    customLayerData = {\n        dictionary renderSettings = {\n" + _setting_lines(rs, " " * 12) +
                   "        }\n    }")
    return out


def wrap_text(base_stage: Path, layer_dir_: Path) -> str:
    """The lit episode stage: a root layer that keeps the (dressed) episode root's metadata, with the layer's render
    settings merged in, and sublayers the lighting layer (strongest) over that root."""
    base_stage, layer_dir_ = Path(base_stage).resolve(), Path(layer_dir_).resolve()
    entries = merge_render_settings(VD.root_metadata(base_stage.read_text()), render_settings(layer_dir_))
    meta = "".join(e + "\n" for e in entries)
    layer = layer_dir_ / LAYER_FILE
    return ("#usda 1.0\n(\n" + meta +
            f'    doc = "lit episode stage (veil.lighting): {layer_dir_.name} over {base_stage.name}"\n'
            f"    subLayers = [\n        @{layer}@,\n        @{base_stage}@\n    ]\n)\n")


def wrap(stage: str | Path, lid: str, out_dir: Path, repo: Path | None = None, tag: str = "") -> Path:
    """Write the lit stage for an (already dressed) episode stage into out_dir and return its absolute path."""
    d = layer_dir(lid)
    s = Path(stage)
    if not s.is_absolute():
        if repo is None:
            raise ValueError("a relative stage needs the lab repo")
        s = Path(repo) / s
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"lit_{tag + '_' if tag else ''}{s.stem}.usda"
    p.write_text(wrap_text(s, d))
    return p.resolve()
