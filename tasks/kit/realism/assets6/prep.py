"""Fetch and derive the kit realism level-6 assets (tasks/kit/realism/level6.py, D87 trial 1), and write their manifest.

    ORB_PYTHON -m tasks.kit.realism.assets6.prep            # (re)writes assets6/manifest.json + the derived files

Run once by the worker who adds an asset; the outputs are committed, and level 6's key covers manifest.json (which pins
every file's sha256), so any asset change is a new key. Every row records the source URL, the source file's sha256, the
licence (quoted from the asset's own LICENSE.txt) and what was derived.

Source: NVIDIA SimReady props in the Isaac Sim 6.1 content tree (`Isaac/6.1/Isaac/SimReady/...` on the
omniverse-content-production bucket, tasks/kit/build.py ASSET_BASE). Each SimReady asset directory carries its own
LICENSE.txt, the full text of Creative Commons Attribution 4.0 International (CC BY 4.0): adaptation is allowed with
attribution and an indication of changes, which `NOTICE.md` gives. The derived files are redistributed under CC BY 4.0.

Each model becomes one prototype file `models/<name>.usdc`, render only (no physics schema, the asset's own physics
variant is not used):
- geometry: every render mesh of the asset (purpose default/render), world transform applied, split per material
  (the asset's GeomSubsets) into one Mesh per material (`geom_<k>`), faces and face-varying normals and st kept,
  centred and normalised to the unit cube [-0.5, 0.5]^3 per axis over all of them, Z up (the asset's own up axis);
  the material's UsdTransform2d (tiling scale, rotation, offset) is baked into that mesh's st;
- materials: the asset's own PBR materials (UsdPreviewSurface over albedo / ORM / normal maps) as OmniPBR, one per
  material (`mat_<k>`): `diff` (the albedo), `rough` (ORM G) and `metal` (ORM B) where the source connects them, else
  the source's constants, and `normal` (as authored, OpenGL); maps reduced to TEX px.
The manifest stores the model's real size (m), triangle count and class.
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
BASE = "https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets"
MIRROR = Path("/data/jane-hegemon/cache/ft-assets/omniverse-content-production.s3-us-west-2.amazonaws.com/Assets")
TEX = 512
CC_BY = ("CC BY 4.0 (Creative Commons Attribution 4.0 International; the asset directory's own LICENSE.txt, full legal "
         "code): NVIDIA SimReady asset, Isaac Sim 6.1 content. Redistributed under CC BY 4.0 with attribution and "
         "changes (NOTICE.md).")

# name -> (class, asset dir under BASE, usd file, what it is). D87 trial 1 (addendum): one prop, chosen before any canary
# call among licensed props the kit's routine perceives as the item (an offline screen of tasks/kit/routine.py's cuboid
# match on the fitted mesh), by least aspect distortion against the hero's box; the open-ring Fan_Shroud_B01 (the first
# pick) failed that screen and the smoke's teacher run (0/16). The sealed inventory has the screen.
MODELS = {
    "detector_thermal_fire_a01": ("device", "Isaac/6.1/Isaac/SimReady/Hospital/Security/Detector_Thermal_Fire_A01",
                                  "sm_detector_thermal_fire_a01_01.usd",
                                  "fixed-temperature heat detector: round white moulded housing on its base, sensor "
                                  "dome and vents"),
}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _get(rel: str) -> bytes:
    """A file under BASE, from the asset mirror when present (else fetched into it)."""
    p = MIRROR / rel
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{BASE}/{rel}", timeout=120) as r:
            b = r.read()
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(b)
        tmp.rename(p)
    return p.read_bytes()


def _fetch_asset(adir: str, listing: list[str]) -> None:
    for rel in listing:
        _get(f"{adir}/{rel}")


def _listing(adir: str) -> list[str]:
    """Every file of the asset directory (S3 listing), relative to it; thumbnails left out."""
    import urllib.parse
    import xml.etree.ElementTree as ET

    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    out, tok = [], None
    while True:
        q = {"list-type": "2", "prefix": f"Assets/{adir}/", "max-keys": "1000"}
        if tok:
            q["continuation-token"] = tok
        url = BASE.rsplit("/Assets", 1)[0] + "/?" + urllib.parse.urlencode(q)
        with urllib.request.urlopen(url, timeout=60) as r:
            x = ET.fromstring(r.read())
        for c in x.findall(ns + "Contents"):
            k = c.find(ns + "Key").text[len(f"Assets/{adir}/"):]
            if k and "/.thumbs/" not in "/" + k and not k.startswith(".thumbs/"):
                out.append(k)
        if x.find(ns + "IsTruncated").text != "true":
            return sorted(out)
        tok = x.find(ns + "NextContinuationToken").text


def _shader_inputs(mat) -> dict:
    """{diffuse|roughness|metallic|normal: (texture path, channel) or constant} of a UsdPreviewSurface material, plus
    the UsdTransform2d st mapping (scale, rotation, translation)."""
    from pxr import UsdShade

    out = {"st": ((1.0, 1.0), 0.0, (0.0, 0.0))}
    surf = mat.ComputeSurfaceSource()[0] if mat.ComputeSurfaceSource() else None
    if surf is None or surf.GetIdAttr().Get() != "UsdPreviewSurface":
        raise SystemExit(f"{mat.GetPath()}: not a UsdPreviewSurface material")
    for name, key in (("diffuseColor", "diffuse"), ("roughness", "roughness"), ("metallic", "metallic"),
                      ("normal", "normal"), ("opacity", "opacity")):
        inp = surf.GetInput(name)
        if inp is None:
            continue
        src = inp.GetConnectedSource()
        if src and src[0]:
            tex = UsdShade.Shader(src[0].GetPrim())
            f = tex.GetInput("file").Get()
            out[key] = ("tex", str(f.resolvedPath or f.path), str(src[1]))
            st_in = tex.GetInput("st")
            s2 = st_in.GetConnectedSource() if st_in else None
            if s2 and s2[0]:
                m2 = UsdShade.Shader(s2[0].GetPrim())
                if m2.GetIdAttr().Get() == "UsdTransform2d":
                    g = lambda n, d: (m2.GetInput(n).Get() if m2.GetInput(n) and m2.GetInput(n).Get() is not None else d)  # noqa: E731
                    out["st"] = (tuple(float(v) for v in g("scale", (1.0, 1.0))), float(g("rotation", 0.0)),
                                 tuple(float(v) for v in g("translation", (0.0, 0.0))))
        else:
            v = inp.Get()
            if v is not None:
                out[key] = ("const", v if not hasattr(v, "__len__") else tuple(float(x) for x in v))
    return out


def load_usd(path: Path) -> tuple[list, dict]:
    """-> ([(material path, P, N(face-varying), ST(face-varying), counts, indices)], {material path: inputs})."""
    import numpy as np
    from pxr import Usd, UsdGeom, UsdShade

    st = Usd.Stage.Open(str(path))
    for p in st.Traverse():
        vs = p.GetVariantSets()
        if "Physics" in vs.GetNames() and "none" in vs.GetVariantSet("Physics").GetVariantNames():
            vs.GetVariantSet("Physics").SetVariantSelection("none")
    up = UsdGeom.GetStageUpAxis(st)
    mpu = UsdGeom.GetStageMetersPerUnit(st)
    if up != "Z":
        raise SystemExit(f"{path}: up axis {up} (Z expected)")
    parts, mats = [], {}
    xc = UsdGeom.XformCache()
    for prim in st.Traverse(Usd.TraverseInstanceProxies()):
        if prim.GetTypeName() != "Mesh":
            continue
        m = UsdGeom.Mesh(prim)
        if m.ComputePurpose() not in (UsdGeom.Tokens.default_, UsdGeom.Tokens.render) or not UsdGeom.Imageable(prim).ComputeVisibility() == "inherited":
            continue
        M = np.asarray(xc.GetLocalToWorldTransform(prim), float)
        P = np.asarray(m.GetPointsAttr().Get(), float)
        P = (np.c_[P, np.ones(len(P))] @ M)[:, :3] * mpu
        counts = np.asarray(m.GetFaceVertexCountsAttr().Get(), int)
        idx = np.asarray(m.GetFaceVertexIndicesAttr().Get(), int)
        nfv = len(idx)
        N = m.GetNormalsAttr().Get()
        ninterp = m.GetNormalsInterpolation()
        if N is None or ninterp not in ("faceVarying", "vertex"):
            raise SystemExit(f"{prim.GetPath()}: normals {ninterp!r} (face-varying or vertex expected)")
        N = np.asarray(N, float)
        N = N[idx] if ninterp == "vertex" else N
        Nm = np.linalg.inv(M[:3, :3]).T
        N = N @ Nm.T
        N = N / np.linalg.norm(N, axis=1, keepdims=True).clip(1e-12)
        pv = UsdGeom.PrimvarsAPI(prim).GetPrimvar("st")
        ST = np.asarray(pv.ComputeFlattened(), float)
        if pv.GetInterpolation() == "vertex":
            ST = ST[idx]
        elif pv.GetInterpolation() != "faceVarying":
            raise SystemExit(f"{prim.GetPath()}: st {pv.GetInterpolation()!r}")
        assert len(N) == nfv and len(ST) == nfv
        starts = np.r_[0, np.cumsum(counts)[:-1]]
        subsets = UsdGeom.Subset.GetGeomSubsets(m, UsdGeom.Tokens.face, "materialBind")
        groups = []
        if subsets:
            for s in subsets:
                mat = UsdShade.MaterialBindingAPI(s.GetPrim()).ComputeBoundMaterial()[0]
                groups.append((mat, np.asarray(s.GetIndicesAttr().Get(), int)))
        else:
            groups.append((UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0], np.arange(len(counts))))
        for mat, faces in groups:
            mp = str(mat.GetPath())
            mats.setdefault(mp, _shader_inputs(mat))
            fv = np.concatenate([np.arange(starts[f], starts[f] + counts[f]) for f in faces])
            parts.append((mp, P, N[fv], ST[fv], counts[faces], idx[fv]))
    return parts, mats


def _bake_st(ST, mapping):
    """UsdTransform2d: st' = R(rotation) (st * scale) + translation."""
    import numpy as np

    (sx, sy), rot, (tx, ty) = mapping
    S = ST * [sx, sy]
    a = np.radians(rot)
    R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return S @ R.T + [tx, ty]


def derive_maps(inputs: dict, name: str, k: int) -> dict:
    """{kind: (bytes, source path)} for one material: diff, rough (ORM G), metal (ORM B), normal at TEX px."""
    from PIL import Image

    out = {}

    def load(p):
        return Image.open(io.BytesIO(Path(p).read_bytes()))
    if inputs.get("diffuse", ("",))[0] == "tex":
        out["diff"] = (load(inputs["diffuse"][1]).convert("RGB").resize((TEX, TEX), Image.LANCZOS), inputs["diffuse"][1])
    for key, kind in (("roughness", "rough"), ("metallic", "metal")):
        v = inputs.get(key)
        if v and v[0] == "tex":
            ch = {"r": "R", "g": "G", "b": "B"}[v[2]]
            out[kind] = (load(v[1]).convert("RGB").getchannel(ch).convert("RGB").resize((TEX, TEX), Image.LANCZOS), v[1])
    if inputs.get("normal", ("",))[0] == "tex":
        out["normal"] = (load(inputs["normal"][1]).convert("RGB").resize((TEX, TEX), Image.LANCZOS), inputs["normal"][1])
    res = {}
    for kind, (im, src) in out.items():
        b = io.BytesIO()
        im.save(b, "JPEG", quality=92 if kind == "normal" else 88)
        res[kind] = (b.getvalue(), src)
    return res


def write_proto(path: Path, parts: list, mats: dict, name: str) -> dict:
    """The unit-cube prototype: /Proto (Xform) / geom_<k> (Mesh, one per material) / mat_<k> (OmniPBR)."""
    import numpy as np
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, Vt

    allP = np.vstack([p[1][np.unique(p[5])] for p in parts])
    lo, hi = allP.min(0), allP.max(0)
    ext = hi - lo
    mkeys = sorted(mats)
    if path.exists():
        path.unlink()
    st = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    root = UsdGeom.Xform.Define(st, "/Proto")
    st.SetDefaultPrim(root.GetPrim())
    tris = 0
    by_mat = {}
    for mp, P, N, ST, counts, idx in parts:
        by_mat.setdefault(mp, []).append((P, N, ST, counts, idx))
    for k, mp in enumerate(mkeys):
        Ps, Ns, STs, Cs, Is = [], [], [], [], []
        base = 0
        for P, N, ST, counts, idx in by_mat.get(mp, []):
            used, inv = np.unique(idx, return_inverse=True)
            Ps.append(P[used]), Is.append(inv + base), Ns.append(N), STs.append(ST), Cs.append(counts)
            base += len(used)
        if not Ps:
            continue
        P = (np.vstack(Ps) - (lo + hi) / 2) / ext
        N = np.vstack(Ns) * ext
        N = N / np.linalg.norm(N, axis=1, keepdims=True).clip(1e-12)
        ST = _bake_st(np.vstack(STs), mats[mp]["st"])
        counts, idx = np.concatenate(Cs), np.concatenate(Is)
        tris += int((counts - 2).clip(0).sum())
        m = UsdGeom.Mesh.Define(st, f"/Proto/geom_{k}")
        m.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(P.astype(np.float32)))
        m.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(N.astype(np.float32)))
        m.SetNormalsInterpolation(UsdGeom.Tokens.faceVarying)
        m.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(counts.astype(np.int32)))
        m.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(idx.astype(np.int32)))
        m.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        m.CreateDoubleSidedAttr(True)
        pv = UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.faceVarying)
        pv.Set(Vt.Vec2fArray.FromNumpy(ST.astype(np.float32)))
        m.CreateExtentAttr([Gf.Vec3f(*map(float, P.min(0))), Gf.Vec3f(*map(float, P.max(0)))])
        mat = UsdShade.Material.Define(st, f"/Proto/mat_{k}")
        sh = UsdShade.Shader.Define(st, f"/Proto/mat_{k}/Shader")
        sh.SetSourceAsset(Sdf.AssetPath("OmniPBR.mdl"), "mdl")
        sh.SetSourceAssetSubIdentifier("OmniPBR", "mdl")
        inp = mats[mp]
        tex = mats[mp].get("_files", {})

        def asset(n, f, cs):
            a = sh.CreateInput(n, Sdf.ValueTypeNames.Asset)
            a.Set(Sdf.AssetPath(f"./{name}/{f}"))
            a.GetAttr().SetMetadata("colorSpace", cs)
        if "diff" in tex:
            asset("diffuse_texture", tex["diff"], "sRGB")
        elif inp.get("diffuse", ("",))[0] == "const":
            sh.CreateInput("diffuse_color_constant", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*inp["diffuse"][1]))
        if "rough" in tex:
            asset("reflectionroughness_texture", tex["rough"], "raw")
            sh.CreateInput("reflection_roughness_texture_influence", Sdf.ValueTypeNames.Float).Set(1.0)
        elif inp.get("roughness", ("",))[0] == "const":
            sh.CreateInput("reflection_roughness_constant", Sdf.ValueTypeNames.Float).Set(float(inp["roughness"][1]))
        if "metal" in tex:
            asset("metallic_texture", tex["metal"], "raw")
            sh.CreateInput("metallic_texture_influence", Sdf.ValueTypeNames.Float).Set(1.0)
        elif inp.get("metallic", ("",))[0] == "const":
            sh.CreateInput("metallic_constant", Sdf.ValueTypeNames.Float).Set(float(inp["metallic"][1]))
        if "normal" in tex:
            asset("normalmap_texture", tex["normal"], "raw")
        o = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
        for kk in ("surface", "displacement", "volume"):
            mat.CreateOutput(f"mdl:{kk}", Sdf.ValueTypeNames.Token).ConnectToSource(o)
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(mat)
        m.GetPrim().SetCustomDataByKey("exowatt:source_material", mp.rsplit("/", 1)[-1])
    st.GetRootLayer().Save()
    return {"size_m": [round(float(v), 4) for v in ext], "tris": tris, "materials": len(mkeys)}


def main() -> int:
    rows = []
    (HERE / "models").mkdir(exist_ok=True)
    notice = ["# Third-party assets (kit realism level 6)", "",
              "The files in this directory are adapted from the assets listed below and are redistributed under Creative Commons",
              "Attribution 4.0 International (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/), the licence stated by the",
              "LICENSE.txt in each asset's own directory of the NVIDIA Isaac Sim 6.1 content tree. Attribution: NVIDIA Corporation,",
              "SimReady assets (Isaac Sim 6.1 content). Changes: geometry merged per",
              "material, centred and normalised to the unit cube (fitted non-uniformly to a task item's box at build time),",
              "the material tiling baked into the texture coordinates, materials re-expressed as OmniPBR, maps reduced to",
              f"{TEX} px. Physics data not used.", ""]
    for name, (cls, adir, usd, what) in MODELS.items():
        listing = _listing(adir)
        _fetch_asset(adir, listing)
        lic = _get(f"{adir}/LICENSE.txt")
        if b"Attribution 4.0 International" not in lic[:200]:
            raise SystemExit(f"{name}: LICENSE.txt is not CC BY 4.0; terms unclear, not used")
        src = MIRROR / adir / usd
        parts, mats = load_usd(src)
        (HERE / "models" / name).mkdir(exist_ok=True)
        for k, mp in enumerate(sorted(mats)):
            files = {}
            for kind, (b, srcp) in derive_maps(mats[mp], name, k).items():
                rel = f"models/{name}/m{k}_{kind}.jpg"
                (HERE / rel).write_bytes(b)
                files[kind] = f"m{k}_{kind}.jpg"
                srel = str(Path(srcp).resolve().relative_to(MIRROR.resolve()))
                rows.append({"file": rel, "sha256": _sha(b), "source_url": f"{BASE}/{srel}",
                             "source_sha256": _sha((MIRROR / srel).read_bytes()), "licence": CC_BY,
                             "kind": f"model_{kind}", "model": name, "material": mp.rsplit("/", 1)[-1],
                             "derived": f"{TEX} px" + {"rough": " (ORM G)", "metal": " (ORM B)"}.get(kind, "")})
            mats[mp]["_files"] = files
        rel = f"models/{name}.usdc"
        rep = write_proto(HERE / rel, parts, mats, name)
        b = (HERE / rel).read_bytes()
        srcs = {f: _sha(_get(f"{adir}/{f}")) for f in listing if f.endswith((".usd", ".usda")) and "Physics/" not in f}
        rows.append({"file": rel, "sha256": _sha(b), "source_url": f"{BASE}/{adir}/{usd}", "source_sha256": srcs[usd],
                     "source_layers_sha256": srcs, "licence_url": f"{BASE}/{adir}/LICENSE.txt",
                     "licence_sha256": _sha(lic), "licence": CC_BY, "kind": "model", "model": name, "class": cls,
                     "what": what, **rep,
                     "derived": "render meshes merged per material, centred, normalised to the unit cube, Z up; "
                                "tiling baked into st; OmniPBR on the asset's own maps; no physics"})
        notice += [f"- `{name}`: NVIDIA SimReady \"{usd.rsplit('.', 1)[0]}\" ({what}),", f"  {BASE}/{adir}/{usd}",
                   f"  licence: {BASE}/{adir}/LICENSE.txt (sha256 {_sha(lic)})"]
        print(name, cls, rep, file=sys.stderr)
    (HERE / "NOTICE.md").write_text("\n".join(notice) + "\n")
    rows.append({"file": "NOTICE.md", "sha256": _sha((HERE / "NOTICE.md").read_bytes()),
                 "source_url": [r["licence_url"] for r in rows if r.get("kind") == "model"],
                 "licence": CC_BY, "kind": "notice", "derived": "attribution and changes (CC BY 4.0 section 3(a))"})
    MANIFEST.write_text(json.dumps({"doc": "kit realism level-6 assets: every committed file, its sha256, source and "
                                           "licence (tasks/kit/realism/assets6/prep.py)", "files": rows}, indent=1) + "\n")
    print(json.dumps({"files": len(rows), "models": len(MODELS)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
