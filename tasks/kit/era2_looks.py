"""Era-2 looks (D99 build stream D, worker era2-p-look, Nov 23): render materials for the particle and deformable props
of families 2 and 4, for the kit's prop builders (stream B) and the lab's era2 tools. Render only: nothing here sets a
physics attribute. The look may change; the physics may not.

- LIQUIDS: the liquid surface material for `look_surface.LiquidSurface` (the lab's per-render GPU marching-cubes mesh of
  the PBD particles, tools/isaac/era2_particles/look_surface.py). Tinted, refracting (OmniGlass) or opaque glossy
  (OmniPBR) liquids; clear water is not offered (it reads as glass beads, era2-particles).
- GRANULAR: coloured, darker media (pellets, granules, beads; never flour) with contrasting dishes and boats.
- CLOTH: a terry towel (procedural tileable albedo + normal map, `write_textures`) and a woven cotton cloth. With a
  diffuse_texture OmniPBR multiplies it by `diffuse_tint` (diffuse_color_constant is ignored then).
- CABLE: PVC jacket materials (matte black, grey, coloured).

A material spec is {"kind": "glass" | "pbr", <MDL inputs>}: OmniGlass.mdl / OmniPBR.mdl input names; lists of 3 are
colours, lists of 2 float2, strings texture assets (relative to the textures dir `write_textures` fills).
`look_layer_spec(case, name)` gives the JSON the lab's probe.py --look-json binds at export.
Deterministic (fixed seeds); stdlib + numpy + PIL.
"""
from __future__ import annotations

from pathlib import Path

# ------------------------------------------------------------------------------------------------ liquids
LIQUIDS = {
    # tea / a tinted reagent: refracting, absorbing amber-brown (OmniGlass depth = absorption distance, m)
    "tea": {"kind": "glass", "glass_color": [0.78, 0.42, 0.16], "glass_ior": 1.333, "depth": 0.012,
            "frosting_roughness": 0.0, "thin_walled": False},
    "amber_reagent": {"kind": "glass", "glass_color": [0.95, 0.62, 0.12], "glass_ior": 1.34, "depth": 0.02,
                      "frosting_roughness": 0.0, "thin_walled": False},
    "blue_reagent": {"kind": "glass", "glass_color": [0.25, 0.45, 0.85], "glass_ior": 1.34, "depth": 0.015,
                     "frosting_roughness": 0.0, "thin_walled": False},
    # opaque glossy liquids (the plan's last resort, on the mesh surface)
    "coffee": {"kind": "pbr", "diffuse_color_constant": [0.10, 0.05, 0.025], "reflection_roughness_constant": 0.04,
               "metallic_constant": 0.0, "specular_level": 0.6},
    "orange_juice": {"kind": "pbr", "diffuse_color_constant": [0.85, 0.38, 0.04], "reflection_roughness_constant": 0.05,
                     "metallic_constant": 0.0, "specular_level": 0.6},
}
# the mesher's settings that go with them (look_surface.Mesher; PBD water at 2.97 mm spacing)
# (canaried: tea on this surface, R 9 mm, drop r 2.2 mm; era2-particles-deformables.md "Stream D results")
LIQUID_SURFACE = {"mode": "zb", "voxel": 0.0012, "radius": 0.009, "r_particle": 0.0022, "max_dim": 192, "window": True,
                  "roi": [[0.20, -0.40, 0.77], [0.75, 0.30, 1.40]]}   # roi: the bench work area (stage frame, wire rack)


def liquid_look(name: str = "tea", points: str = "/World/water") -> dict:
    """The JSON `bench_render.py --look` / the lab's ERA2_LOOK takes: the surface settings + a LIQUIDS material."""
    return {"points": points, "mesh": "/World/Era2Look/liquid", **LIQUID_SURFACE, "material": dict(LIQUIDS[name])}

# ------------------------------------------------------------------------------------------------ granular media
GRANULAR = {   # grains: matte, coloured or dark; read as pellets / granules at 3 mm
    "amber_pellets": {"kind": "pbr", "diffuse_color_constant": [0.55, 0.30, 0.08], "reflection_roughness_constant": 0.45,
                      "specular_level": 0.5},
    "black_granules": {"kind": "pbr", "diffuse_color_constant": [0.06, 0.06, 0.065], "reflection_roughness_constant": 0.5,
                       "specular_level": 0.5},
    "green_beads": {"kind": "pbr", "diffuse_color_constant": [0.12, 0.40, 0.16], "reflection_roughness_constant": 0.3,
                    "specular_level": 0.5},
    "red_lentils": {"kind": "pbr", "diffuse_color_constant": [0.62, 0.22, 0.10], "reflection_roughness_constant": 0.6,
                    "specular_level": 0.4},
}
DISHES = {     # contrasting containers for the media above
    "steel": {"kind": "pbr", "diffuse_color_constant": [0.55, 0.56, 0.58], "metallic_constant": 1.0,
              "reflection_roughness_constant": 0.28},
    "white_ceramic": {"kind": "pbr", "diffuse_color_constant": [0.88, 0.88, 0.86], "reflection_roughness_constant": 0.15,
                      "specular_level": 0.6},
    "black_plastic": {"kind": "pbr", "diffuse_color_constant": [0.04, 0.04, 0.045], "reflection_roughness_constant": 0.35,
                      "specular_level": 0.5},
    "blue_plastic": {"kind": "pbr", "diffuse_color_constant": [0.10, 0.22, 0.55], "reflection_roughness_constant": 0.35,
                     "specular_level": 0.5},
}

# ------------------------------------------------------------------------------------------------ cloth
TILE_M = 0.05   # metres per texture tile (terry loops ~2 mm)
CLOTH = {
    "terry_navy": {"kind": "pbr", "diffuse_tint": [0.16, 0.22, 0.42], "diffuse_texture": "terry_albedo.png",
                   "normalmap_texture": "terry_normal.png", "bump_factor": 1.0, "reflection_roughness_constant": 0.95,
                   "specular_level": 0.2, "tile_m": TILE_M},
    "terry_green": {"kind": "pbr", "diffuse_tint": [0.18, 0.36, 0.24], "diffuse_texture": "terry_albedo.png",
                    "normalmap_texture": "terry_normal.png", "bump_factor": 1.0, "reflection_roughness_constant": 0.95,
                    "specular_level": 0.2, "tile_m": TILE_M},
    "cotton_grey": {"kind": "pbr", "diffuse_tint": [0.42, 0.42, 0.44], "diffuse_texture": "twill_albedo.png",
                    "normalmap_texture": "twill_normal.png", "bump_factor": 0.7, "reflection_roughness_constant": 0.9,
                    "specular_level": 0.25, "tile_m": 0.02},
}

# ------------------------------------------------------------------------------------------------ cable jackets
CABLE = {
    "pvc_black": {"kind": "pbr", "diffuse_color_constant": [0.035, 0.035, 0.04], "reflection_roughness_constant": 0.42,
                  "specular_level": 0.5},
    "pvc_grey": {"kind": "pbr", "diffuse_color_constant": [0.30, 0.31, 0.32], "reflection_roughness_constant": 0.45,
                 "specular_level": 0.5},
    "pvc_orange": {"kind": "pbr", "diffuse_color_constant": [0.80, 0.30, 0.05], "reflection_roughness_constant": 0.4,
                   "specular_level": 0.5},
}


def look_layer_spec(case: str, name: str) -> dict:
    """The look a probe.py --look-json export binds: {"case", "name", "bind": {role: material spec}}."""
    presets = {
        "powder": {"amber": {"grains": GRANULAR["amber_pellets"], "dish": DISHES["black_plastic"],
                             "boat": DISHES["white_ceramic"], "scoop": DISHES["steel"]},
                   "black": {"grains": GRANULAR["black_granules"], "dish": DISHES["white_ceramic"],
                             "boat": DISHES["blue_plastic"], "scoop": DISHES["steel"]},
                   "lentil": {"grains": GRANULAR["red_lentils"], "dish": DISHES["steel"],
                              "boat": DISHES["white_ceramic"], "scoop": DISHES["steel"]}},
        "cloth": {"terry_navy": {"towel": CLOTH["terry_navy"]}, "terry_green": {"towel": CLOTH["terry_green"]},
                  "cotton_grey": {"towel": CLOTH["cotton_grey"]}},
        "cable": {"pvc_black": {"cable": CABLE["pvc_black"]}, "pvc_grey": {"cable": CABLE["pvc_grey"]},
                  "pvc_orange": {"cable": CABLE["pvc_orange"]}},
    }
    return {"case": case, "name": name, "bind": presets[case][name]}


# ------------------------------------------------------------------------------------------------ textures
N = 512


def _periodic_noise(rng, sx: float, sy: float | None = None):
    import numpy as np

    sy = sx if sy is None else sy
    w = rng.standard_normal((N, N))
    f = np.fft.fftfreq(N)
    fy, fx = np.meshgrid(f, f, indexing="ij")
    g = np.exp(-2 * (np.pi ** 2) * ((fx * sx) ** 2 + (fy * sy) ** 2))
    out = np.real(np.fft.ifft2(np.fft.fft2(w) * g))
    return out / (out.std() or 1.0)


def terry_height(seed: int = 9901):
    """Terry pile: a dense jitter of small loops (bright tops, dark gaps) over a woven ground, tileable, in [0, 1]."""
    import numpy as np

    rng = np.random.default_rng(seed)
    yy, xx = np.meshgrid(np.arange(N), np.arange(N), indexing="ij")
    h = np.zeros((N, N))
    nl = 57                                        # loops per tile side (an exact divisor keeps the tile seamless)
    pitch = N / nl                                 # ~9 px: ~0.9 mm at 50 mm per 512 px tile
    for r in range(nl):
        for c in range(nl):
            cy = (r + 0.5) * pitch + rng.normal(0, 1.6)
            cx = (c + 0.5 + 0.5 * (r % 2)) * pitch + rng.normal(0, 1.6)   # odd rows offset; nl odd -> wraps cleanly
            rad = rng.uniform(4.0, 6.5)
            dy = (yy - cy + N / 2) % N - N / 2
            dx = (xx - cx + N / 2) % N - N / 2
            sl = (np.abs(dy) < rad * 1.6) & (np.abs(dx) < rad * 1.6)
            d = np.hypot(dy[sl] / rad, dx[sl] / (rad * rng.uniform(0.7, 1.0)))
            h[sl] = np.maximum(h[sl], np.clip(1 - d ** 2, 0, 1) * rng.uniform(0.6, 1.0))
    h = 0.85 * h + 0.15 * (0.5 + 0.25 * _periodic_noise(rng, 30.0))
    return np.clip(h, 0, 1)


def twill_height(seed: int = 9902):
    """A 2/1 twill weave: diagonal ribs of yarn floats, tileable, in [0, 1]."""
    import numpy as np

    rng = np.random.default_rng(seed)
    yy, xx = np.meshgrid(np.arange(N), np.arange(N), indexing="ij")
    p = N / 63.0                                   # 63 yarns per tile: a multiple of the 3-yarn twill repeat (seamless)
    warp = 0.5 + 0.5 * np.cos(2 * np.pi * xx / p)
    weft = 0.5 + 0.5 * np.cos(2 * np.pi * yy / p)
    over = (((xx // p).astype(int) + (yy // p).astype(int)) % 3) < 2
    h = np.where(over, warp, weft) * (0.85 + 0.15 * _periodic_noise(rng, 2.0))
    return np.clip(h, 0, 1)


def normal_map(h, strength: float = 4.0):
    """Tangent-space normal map (OpenGL convention, +Y up) from a tileable height field."""
    import numpy as np

    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * 0.5 * strength
    dy = (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * 0.5 * strength
    n = np.stack([-dx, dy, np.ones_like(h)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return ((n * 0.5 + 0.5) * 255).round().astype("uint8")


def write_textures(out: Path) -> list[Path]:
    """terry_{albedo,normal}.png, twill_{albedo,normal}.png (512 px, tileable). Albedo maps are grey multipliers (the
    material's diffuse colour tints them)."""
    import numpy as np
    from PIL import Image

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for nm, h, s in (("terry", terry_height(), 5.0), ("twill", twill_height(), 3.0)):
        alb = (0.55 + 0.45 * h)                     # gaps between loops are shadowed
        a = (np.clip(alb, 0, 1) * 255).round().astype("uint8")
        Image.fromarray(np.stack([a, a, a], -1)).save(out / f"{nm}_albedo.png")
        Image.fromarray(normal_map(h, s)).save(out / f"{nm}_normal.png")
        files += [out / f"{nm}_albedo.png", out / f"{nm}_normal.png"]
    return files


if __name__ == "__main__":
    import json
    import sys

    if sys.argv[1] == "textures":
        print([str(p) for p in write_textures(Path(sys.argv[2]))])
    else:   # spec <case> <name>
        print(json.dumps(look_layer_spec(sys.argv[2], sys.argv[3])))
