"""Fetch and derive the kit realism level-4 assets (tasks/kit/realism/level4.py), and write their manifest.

    ORB_PYTHON -m tasks.kit.realism.assets4.prep            # (re)writes assets4/manifest.json + the derived files

Run once by the worker who adds an asset; the outputs are committed, and level 4's key covers manifest.json (which
pins every file's sha256), so any asset change is a new key. Every row records the source URL, the source file's
sha256, the licence and what was derived. Sources:

- HDRIs: Poly Haven (CC0 1.0), 1k Radiance .hdr, verbatim. The manifest stores each map's mean linear RGB and mean
  luminance (solid-angle weighted), which level 4 uses to normalise the dome.
- Cartons: the Isaac 6.1 asset library's warehouse cartons SM_CardBoxA_01 / B_01 / D_01 (NVIDIA Isaac Sim assets,
  NVIDIA Isaac Sim Additional Software and Materials licence: use with Isaac Sim; the kit's `dressing` already uses
  this library). Geometry is copied (36 points each, chamfered edges, Z up) and normalised to the unit cube; the 2k
  textures are reduced to 1k: albedo, roughness (the ORM map's G), normal (OpenGL green), plus two derived albedo
  maps: `detail` (the albedo's luminance over its mean x 0.5, clipped to 0.06-0.58: prints, tape, scuffs, stains, for
  cartons of another colour) and `board` (only the fine luminance detail, +-0.10 around 0.5: fibre, scuffs, crushed
  edges, for printed folding cartons whose print the kit's own decals carry).
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
PH = "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k"
ISAAC = "https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets/Isaac/6.1/Isaac/Environments/Simple_Warehouse"
MIRROR = Path("/data/jane-hegemon/cache/ft-assets/omniverse-content-production.s3-us-west-2.amazonaws.com/Assets/Isaac/6.1"
              "/Isaac/Environments/Simple_Warehouse")
CC0 = "CC0 1.0 (Poly Haven, https://polyhaven.com/license)"
NV = ("NVIDIA Isaac Sim assets (Isaac 6.1 asset library): NVIDIA Isaac Sim Additional Software and Materials License, "
      "use with Isaac Sim")
HDRIS = {   # name -> what it is (site profiles map to these in level4.SITE_HDRI)
    "machine_shop_02": "industrial machine shop / assembly hall with racks, fluorescent and skylight",
    "newman_cafeteria": "staff cafeteria, tables and counters, ceiling panels",
    "small_empty_room_3": "plain white-walled room, ceiling LED panel",
}
CARTONS = ("A", "B", "D")


def _get(url: str, timeout: float = 60.0) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_hdr(b: bytes):
    """Radiance RGBE (.hdr) bytes -> float32 HxWx3 linear RGB (new-style RLE and flat scanlines)."""
    import numpy as np

    f = io.BytesIO(b)
    while True:
        line = f.readline().strip()
        if not line:
            break
    dims = f.readline().split()
    h, w = int(dims[1]), int(dims[3])
    out = np.zeros((h, w, 4), np.uint8)
    for y in range(h):
        hdr = f.read(4)
        if hdr[0] == 2 and hdr[1] == 2 and (hdr[2] << 8 | hdr[3]) == w:
            for c in range(4):
                x = 0
                while x < w:
                    n = f.read(1)[0]
                    if n > 128:
                        n -= 128
                        out[y, x:x + n, c] = f.read(1)[0]
                    else:
                        out[y, x:x + n, c] = np.frombuffer(f.read(n), np.uint8)
                    x += n
        else:
            rest = np.frombuffer(hdr + f.read(4 * w - 4), np.uint8).reshape(w, 4)
            out[y] = rest
    e = out[..., 3].astype(np.int32)
    scale = np.where(e > 0, np.ldexp(1.0, e - 136), 0.0)
    return (out[..., :3].astype(np.float32) * scale[..., None]).astype(np.float32)


def hdr_stats(rgb) -> dict:
    """Solid-angle-weighted mean linear RGB and luminance of a lat-long map."""
    import numpy as np

    h = rgb.shape[0]
    w = np.cos((np.arange(h) + 0.5) / h * np.pi - np.pi / 2)[:, None]
    m = (rgb * w[..., None]).sum((0, 1)) / (w.sum() * rgb.shape[1])
    y = float(0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2])
    return {"mean_rgb": [round(float(v), 6) for v in m], "mean_luminance": round(y, 6)}


def carton_geometry(usd_path: Path) -> dict:
    """The carton mesh normalised to the unit cube (centred, Z up), as triangle lists with per-corner normal and uv."""
    import numpy as np
    from pxr import Usd, UsdGeom

    st = Usd.Stage.Open(str(usd_path))
    m = [UsdGeom.Mesh(p) for p in st.Traverse() if p.GetTypeName() == "Mesh"][0]
    P = np.asarray(m.GetPointsAttr().Get(), float)
    N = np.asarray(m.GetNormalsAttr().Get(), float)
    st_ = np.asarray(UsdGeom.PrimvarsAPI(m).GetPrimvar("st").Get(), float)
    cnt = list(m.GetFaceVertexCountsAttr().Get())
    idx = list(m.GetFaceVertexIndicesAttr().Get())
    assert set(cnt) == {3} and len(P) == len(N) == len(st_)
    lo, hi = P.min(0), P.max(0)
    U = (P - (lo + hi) / 2) / (hi - lo)
    return {"source_size_m": [round(float(v) / 100, 4) for v in (hi - lo)],
            "points": [[round(float(v), 6) for v in p] for p in U],
            "normals": [[round(float(v), 6) for v in n / (np.linalg.norm(n) or 1)] for n in N],
            "st": [[round(float(v), 6) for v in t] for t in st_],
            "tris": [idx[i:i + 3] for i in range(0, len(idx), 3)]}


def _jpg(img, q=90) -> bytes:
    b = io.BytesIO()
    img.save(b, "JPEG", quality=q)
    return b.getvalue()


def derive_carton(k: str) -> dict:
    """Write cartons/<k>_{albedo,rough,normal,detail,board}.jpg from the Isaac textures; -> {name: (bytes, src)}."""
    import numpy as np
    from PIL import Image, ImageFilter

    out = {}
    srcs = {}
    for kind in ("D", "ORM", "N"):
        rel = f"Materials/Textures/T_CardBox{k}_{kind}.png"
        p = MIRROR / rel
        b = p.read_bytes() if p.exists() else _get(f"{ISAAC}/{rel}")
        srcs[kind] = (f"{ISAAC}/{rel}", _sha(b), Image.open(io.BytesIO(b)))
    d = srcs["D"][2].convert("RGB").resize((1024, 1024), Image.LANCZOS)
    out["albedo"] = (_jpg(d), [srcs["D"][:2]])
    orm = srcs["ORM"][2].convert("RGB").resize((1024, 1024), Image.LANCZOS)
    out["rough"] = (_jpg(orm.getchannel("G").convert("RGB")), [srcs["ORM"][:2]])
    n = np.asarray(srcs["N"][2].convert("RGB").resize((1024, 1024), Image.LANCZOS)).copy()
    n[..., 1] = 255 - n[..., 1]                              # DirectX (UE) green -> OpenGL
    out["normal"] = (_jpg(Image.fromarray(n), 95), [srcs["N"][:2]])
    a = np.asarray(d, float) / 255.0
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    L = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    det = np.clip(L / L.mean() * 0.5, 0.06, 0.58)
    out["detail"] = (_jpg(Image.fromarray((_srgb(det) * 255 + 0.5).astype(np.uint8)).convert("RGB")), [srcs["D"][:2]])
    blur = np.asarray(Image.fromarray((L / L.max() * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)), float)
    hp = (L / L.max() * 255 - blur) / 255.0 * L.max() / L.mean()
    board = 0.5 + np.clip(hp * 0.5, -0.10, 0.10)
    out["board"] = (_jpg(Image.fromarray((_srgb(board) * 255 + 0.5).astype(np.uint8)).convert("RGB")), [srcs["D"][:2]])
    return out


def _srgb(x):
    import numpy as np

    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def main() -> int:
    rows = []
    (HERE / "hdri").mkdir(exist_ok=True)
    (HERE / "cartons").mkdir(exist_ok=True)
    for name, what in HDRIS.items():
        url = f"{PH}/{name}_1k.hdr"
        b = _get(url)
        rel = f"hdri/{name}_1k.hdr"
        (HERE / rel).write_bytes(b)
        rows.append({"file": rel, "sha256": _sha(b), "source_url": url, "source_sha256": _sha(b),
                     "page": f"https://polyhaven.com/a/{name}", "licence": CC0, "kind": "hdri", "what": what,
                     **hdr_stats(read_hdr(b))})
    protos = {}
    for k in CARTONS:
        rel = f"Props/SM_CardBox{k}_01.usd"
        p = MIRROR / rel
        src_b = p.read_bytes() if p.exists() else _get(f"{ISAAC}/{rel}")
        protos[k] = {**carton_geometry(p), "source_url": f"{ISAAC}/{rel}", "source_sha256": _sha(src_b)}
        for kind, (b, srcs) in derive_carton(k).items():
            frel = f"cartons/{k}_{kind}.jpg"
            (HERE / frel).write_bytes(b)
            rows.append({"file": frel, "sha256": _sha(b), "source_url": srcs[0][0], "source_sha256": srcs[0][1],
                         "licence": NV, "kind": f"carton_{kind}", "derived": "1k reduction" if kind in ("albedo", "rough", "normal") else kind})
    pj = json.dumps(protos, separators=(",", ":"), sort_keys=True).encode()
    (HERE / "cartons" / "protos.json").write_bytes(pj)
    rows.append({"file": "cartons/protos.json", "sha256": _sha(pj), "source_url": [protos[k]["source_url"] for k in CARTONS],
                 "source_sha256": [protos[k]["source_sha256"] for k in CARTONS], "licence": NV, "kind": "carton_geometry",
                 "derived": "points normalised to the unit cube, centred, Z up; normals, st copied"})
    MANIFEST.write_text(json.dumps({"doc": "kit realism level-4 assets: every committed file, its sha256, source and licence "
                                           "(tasks/kit/realism/assets4/prep.py)", "files": rows}, indent=1) + "\n")
    print(json.dumps([(r["file"], r["sha256"][:12]) for r in rows]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
