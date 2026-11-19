"""Fetch and derive the kit realism level-5 assets (tasks/kit/realism/level5.py), and write their manifest.

    ORB_PYTHON -m tasks.kit.realism.assets5.prep            # (re)writes assets5/manifest.json + the derived files

Run once by the worker who adds an asset; the outputs are committed, and level 5's key covers manifest.json (which
pins every file's sha256), so any asset change is a new key. Every row records the source URL, the source file's
sha256, the licence and what was derived. Sources (all CC0 1.0, Poly Haven, https://polyhaven.com/license):

- HDRIs for the site profiles level 4 has none for (level5.SITE_HDRI5): 1k Radiance .hdr, verbatim, with the
  solid-angle-weighted mean linear RGB and luminance (as assets4).
- Models: photographed / scanned props, glTF 1k. Each becomes one prototype file `models/<name>.usdc`: the model's
  triangles merged into one mesh (node transforms applied), turned Z up (glTF is Y up), centred and normalised to the
  unit cube [-0.5, 0.5]^3 per axis (normals transformed with it), with its st; and three 512 px maps: `diff.jpg`
  (the albedo), `rough.jpg` (the ARM map's G) and `normal.jpg` (OpenGL green). The manifest stores the model's real
  size (m, Z up), its triangle count and the albedo's mean linear RGB (level 5 tints from it).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
CACHE = Path("/data/jane-hegemon/cache/ft5/ph")
PH_API = "https://api.polyhaven.com/files/"
PH_HDR = "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/1k"
CC0 = "CC0 1.0 (Poly Haven, https://polyhaven.com/license)"
TEX = 512

HDRIS = {   # name -> what it is (level5.SITE_HDRI5 maps site profiles to these)
    "hospital_room_2": "clinic / hospital room, white walls, ceiling panels and window light",
    "hospital_room": "hospital ward room, tiled floor, fluorescent ceiling light",
    "university_workshop": "university lab workshop, benches, racks, fluorescent battens",
    "storeroom": "storeroom with shelving and boxed stock, ceiling battens",
    "autoshop_01": "vehicle repair shop, roller doors, high-bays and racks",
    "artist_workshop": "artist's studio workshop, high windows, benches",
}

# class -> models. Classes are what a prim's scene-source comment or a task item's object text names (level5.CLASSES).
MODELS = {
    "bottle": ["multi_cleaner_bottle", "all_purpose_cleaner", "bleach_bottle", "drain_cleaner", "plastic_bottle_gallon"],
    "spray": ["lubricant_spray", "leather_cleaner_can"],
    "tin": ["cleaner_tin_01", "oil_tin"],
    "device": ["retro_multimeter", "cassette_player", "portable_cassette_player", "vintage_microwave", "CashRegister_01",
               "industrial_microscope"],
    "case": ["metal_toolbox", "ammo_box"],
    "bin": ["plastic_crate_02", "seeding_tray_01", "industrial_pastic_container"],
    "jug": ["jug_01", "metal_jug", "modified_thermos", "plastic_thermos", "vintage_electric_kettle"],
    "hand_tool": ["screwdriver", "adjustable_wrench", "pliers", "combination_wrench"],
    "tape_measure": ["measuring_tape_01"],
    "stapler": ["vintage_stapler"],
    "torch": ["small_plastic_torch", "pastic_torch_6v", "signal_flashlight"],
    "pastry": ["croissant"],
    "sack": ["cement_bag"],
    "tape_roll": ["medical_tape"],
    "pen_cup": ["stationery_supplies"],
}


def _get(url: str, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "jane-hegemon-kit/1 (asset prep)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _cached(url: str, rel: str) -> bytes:
    p = CACHE / rel
    if p.exists():
        return p.read_bytes()
    b = _get(url)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b)
    return b


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------------------------------------ glTF
CT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _acc(g, bins, i):
    import numpy as np

    a = g["accessors"][i]
    bv = g["bufferViews"][a["bufferView"]]
    buf = bins[bv["buffer"]]
    n, c = a["count"], NC[a["type"]]
    dt = np.dtype(CT[a["componentType"]]).newbyteorder("<")
    off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or dt.itemsize * c
    if stride == dt.itemsize * c:
        arr = np.frombuffer(buf, dt, n * c, off).reshape(n, c)
    else:
        arr = np.stack([np.frombuffer(buf, dt, c, off + k * stride) for k in range(n)])
    arr = arr.astype(float)
    if a.get("normalized") and a["componentType"] in (5121, 5123):
        arr = arr / (255.0 if a["componentType"] == 5121 else 65535.0)
    return arr


def _node_mats(g):
    import numpy as np

    def local(nd):
        if "matrix" in nd:
            return np.asarray(nd["matrix"], float).reshape(4, 4).T
        t = np.eye(4)
        t[:3, 3] = nd.get("translation", [0, 0, 0])
        x, y, z, w = nd.get("rotation", [0, 0, 0, 1])
        r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        s = np.diag(nd.get("scale", [1, 1, 1]))
        m = np.eye(4)
        m[:3, :3] = r @ s
        return t @ m
    out = []
    scene = g["scenes"][g.get("scene", 0)]

    def walk(i, parent):
        nd = g["nodes"][i]
        m = parent @ local(nd)
        if "mesh" in nd:
            out.append((nd["mesh"], m))
        for c in nd.get("children", []):
            walk(c, m)
    for i in scene["nodes"]:
        walk(i, np.eye(4))
    return out


def _diff_uri(g, mat):
    t = (mat.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
    return g["images"][g["textures"][t["index"]]["source"]]["uri"] if t else None


def primary_diff(g, files: dict) -> str:
    """The albedo map of the model's main surface: the opaque material with the most triangles (glass, film and other
    see-through or secondary materials are left out of the prototype)."""
    count = {}
    for mi, _ in _node_mats(g):
        for pr in g["meshes"][mi]["primitives"]:
            m = g["materials"][pr["material"]] if "material" in pr else {}
            if m.get("alphaMode") == "BLEND" or not _diff_uri(g, m):
                continue
            n = g["accessors"][pr["indices"]]["count"] // 3 if "indices" in pr else 0
            count[_diff_uri(g, m)] = count.get(_diff_uri(g, m), 0) + n
    return max(count, key=count.get)


def load_gltf(gltf: bytes, files: dict):
    """-> (P, N, UV, tris) merged over the mesh primitives of the main surface (primary_diff), Z up, metres."""
    import numpy as np

    g = json.loads(gltf)
    keep = primary_diff(g, files)
    bins = []
    for b in g["buffers"]:
        u = b["uri"]
        bins.append(base64.b64decode(u.split(",", 1)[1]) if u.startswith("data:") else files[u])
    Ps, Ns, Us, Ts = [], [], [], []
    base = 0
    for mi, M in _node_mats(g):
        for pr in g["meshes"][mi]["primitives"]:
            if pr.get("mode", 4) != 4:
                continue
            m = g["materials"][pr["material"]] if "material" in pr else {}
            if m.get("alphaMode") == "BLEND" or _diff_uri(g, m) != keep:
                continue
            at = pr["attributes"]
            P = _acc(g, bins, at["POSITION"])
            N = _acc(g, bins, at["NORMAL"]) if "NORMAL" in at else np.zeros_like(P)
            U = _acc(g, bins, at["TEXCOORD_0"]) if "TEXCOORD_0" in at else np.zeros((len(P), 2))
            idx = _acc(g, bins, pr["indices"]).astype(int).reshape(-1) if "indices" in pr else np.arange(len(P))
            P = (M[:3, :3] @ P.T).T + M[:3, 3]
            Nm = np.linalg.inv(M[:3, :3]).T
            N = (Nm @ N.T).T
            Ps.append(P), Ns.append(N), Us.append(U), Ts.append(idx.reshape(-1, 3) + base)
            base += len(P)
    P, N, U, T = np.vstack(Ps), np.vstack(Ns), np.vstack(Us), np.vstack(Ts)
    # glTF Y up -> Z up: (x, y, z) -> (x, -z, y)
    P = np.c_[P[:, 0], -P[:, 2], P[:, 1]]
    N = np.c_[N[:, 0], -N[:, 2], N[:, 1]]
    n = np.linalg.norm(N, axis=1, keepdims=True)
    N = np.where(n > 0, N / np.where(n > 0, n, 1), [0, 0, 1])
    U = np.c_[U[:, 0], 1.0 - U[:, 1]]                     # glTF v down -> USD st v up
    return P, N, U, T


def write_proto(path: Path, P, N, U, T, name: str) -> dict:
    """The unit-cube prototype file: /Proto (Xform) / geom (Mesh) / mat (OmniPBR on the model's own maps)."""
    import numpy as np
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt

    lo, hi = P.min(0), P.max(0)
    ext = hi - lo
    Pu = (P - (lo + hi) / 2) / ext
    Nu = N * ext
    Nu = Nu / np.linalg.norm(Nu, axis=1, keepdims=True).clip(1e-12)
    if path.exists():
        path.unlink()
    st = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    root = UsdGeom.Xform.Define(st, "/Proto")
    st.SetDefaultPrim(root.GetPrim())
    m = UsdGeom.Mesh.Define(st, "/Proto/geom")
    m.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(Pu.astype(np.float32)))
    m.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(Nu.astype(np.float32)))
    m.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    m.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(T)))
    m.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(T.reshape(-1).astype(np.int32)))
    m.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    m.CreateDoubleSidedAttr(True)
    pv = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex)
    pv.Set(Vt.Vec2fArray.FromNumpy(U.astype(np.float32)))
    m.CreateExtentAttr([Gf.Vec3f(-0.5, -0.5, -0.5), Gf.Vec3f(0.5, 0.5, 0.5)])
    mat = UsdShade.Material.Define(st, "/Proto/mat")
    sh = UsdShade.Shader.Define(st, "/Proto/mat/Shader")
    sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
    sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
    for inp, f, cs in (("diffuse_texture", "diff", "sRGB"), ("reflectionroughness_texture", "rough", "raw"),
                       ("normalmap_texture", "normal", "raw")):
        a = sh.CreateInput(inp, Sdf.ValueTypeNames.Asset)
        a.Set(Sdf.AssetPath(f"./{name}/{f}.jpg"))
        a.GetAttr().SetMetadata("colorSpace", cs)
    sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(1.0)
    o = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
    for k in ("surface", "displacement", "volume"):
        mat.CreateOutput(f"mdl:{k}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
    UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
    st.GetRootLayer().Save()
    return {"size_m": [round(float(v), 4) for v in ext], "tris": int(len(T)), "points": int(len(P))}


def derive_maps(files: dict, name: str, out: Path) -> dict:
    """{kind: bytes}: diff, rough (ARM G), normal at TEX px, and `detail` (the albedo's luminance over its mean x 0.5,
    clipped to 0.06-0.58, as assets4's carton detail: the scan's wear and print for an item of another colour);
    -> also the mean linear RGB of the albedo."""
    import numpy as np
    from PIL import Image

    def find(tag):
        ks = [k for k in files if k.endswith(".jpg") and f"_{tag}_" in k]
        return files[ks[0]] if ks else None
    d = Image.open(io.BytesIO(find("diff"))).convert("RGB").resize((TEX, TEX), Image.LANCZOS)
    res = {"diff": d}
    arm = find("arm")
    res["rough"] = (Image.open(io.BytesIO(arm)).convert("RGB").getchannel("G").convert("RGB").resize((TEX, TEX), Image.LANCZOS)
                    if arm else Image.new("RGB", (TEX, TEX), (200, 200, 200)))
    nor = find("nor_gl")
    res["normal"] = (Image.open(io.BytesIO(nor)).convert("RGB").resize((TEX, TEX), Image.LANCZOS) if nor
                     else Image.new("RGB", (TEX, TEX), (128, 128, 255)))
    a = np.asarray(d, float) / 255.0
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    L = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
    from ..assets4.prep import _srgb
    det = np.clip(L / max(L.mean(), 1e-4) * 0.5, 0.06, 0.58)
    res["detail"] = Image.fromarray((_srgb(det) * 255 + 0.5).astype(np.uint8)).convert("RGB")
    out_b = {}
    for k, im in res.items():
        b = io.BytesIO()
        im.save(b, "JPEG", quality=88 if k != "normal" else 92)
        out_b[k] = b.getvalue()
    return out_b, [round(float(v), 5) for v in lin.reshape(-1, 3).mean(0)]


def main() -> int:
    from .. import assets4  # noqa: F401  (package import check)
    from ..assets4.prep import hdr_stats, read_hdr

    rows = []
    (HERE / "hdri").mkdir(exist_ok=True)
    (HERE / "models").mkdir(exist_ok=True)
    for name, what in HDRIS.items():
        url = f"{PH_HDR}/{name}_1k.hdr"
        b = _cached(url, f"hdri/{name}_1k.hdr")
        rel = f"hdri/{name}_1k.hdr"
        (HERE / rel).write_bytes(b)
        rows.append({"file": rel, "sha256": _sha(b), "source_url": url, "source_sha256": _sha(b),
                     "page": f"https://polyhaven.com/a/{name}", "licence": CC0, "kind": "hdri", "what": what,
                     **hdr_stats(read_hdr(b))})
    models = {}
    for cls, names in MODELS.items():
        for name in names:
            info = json.loads(_cached(PH_API + name, f"{name}/files.json"))
            g = info["gltf"]["1k"]["gltf"]
            gb = _cached(g["url"], f"{name}/{name}_1k.gltf")
            inc = {k: _cached(v["url"], f"{name}/{k}") for k, v in g["include"].items()}
            gj = json.loads(gb)
            try:
                P, N, U, T = load_gltf(gb, inc)
            except ValueError:
                print(f"skip {name}: no opaque textured surface", file=sys.stderr)
                continue
            stem = primary_diff(gj, inc).rsplit("/", 1)[-1].split("_diff_")[0]
            mset = {k: v for k, v in inc.items()
                    if any(k.rsplit("/", 1)[-1] == f"{stem}_{t}_1k.jpg" for t in ("diff", "arm", "nor_gl"))}
            (HERE / "models" / name).mkdir(exist_ok=True)
            maps, mean = derive_maps(mset, name, HERE / "models" / name)
            for k, b in maps.items():
                rel = f"models/{name}/{k}.jpg"
                (HERE / rel).write_bytes(b)
                src = [k2 for k2 in mset if ({"diff": "_diff_", "rough": "_arm_", "normal": "_nor_gl_", "detail": "_diff_"}[k]) in k2]
                rows.append({"file": rel, "sha256": _sha(b), "source_url": g["include"][src[0]]["url"] if src else None,
                             "source_sha256": _sha(inc[src[0]]) if src else None, "licence": CC0, "kind": f"model_{k}",
                             "model": name, "derived": f"{TEX} px" + {"rough": " (ARM G)", "detail": " luminance detail (L / mean x 0.5, 0.06-0.58)"}.get(k, "")})
            rel = f"models/{name}.usdc"
            rep = write_proto(HERE / rel, P, N, U, T, name)
            b = (HERE / rel).read_bytes()
            rows.append({"file": rel, "sha256": _sha(b), "source_url": g["url"], "source_sha256": _sha(gb),
                         "source_bin_sha256": {k: _sha(v) for k, v in inc.items() if k.endswith(".bin")},
                         "page": f"https://polyhaven.com/a/{name}", "licence": CC0, "kind": "model", "model": name,
                         "class": cls, "albedo_mean_rgb": mean, **rep,
                         "derived": "triangles merged, Z up, centred, normalised to the unit cube; OmniPBR on its maps"})
            models[name] = cls
            print(name, cls, rep, file=sys.stderr)
    MANIFEST.write_text(json.dumps({"doc": "kit realism level-5 assets: every committed file, its sha256, source and "
                                           "licence (tasks/kit/realism/assets5/prep.py)", "files": rows}, indent=1) + "\n")
    print(json.dumps({"files": len(rows), "models": len(models)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
