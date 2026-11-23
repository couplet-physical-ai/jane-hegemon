"""Particle media for the task kit (D99 family 2: pouring and scooping; worker era2-p-kit, build stream B).

The lanes' server reads particles itself (physical-ai-lab `robots/lab_autonomy/particle_world.py`, op
`world.particles`; the gate keeps the particle USD write-back on and adds a thick floor under a spill). This module
authors the media into a task's setting layer at build, places them per episode, scores them and pours them:

    "particles": {
      "system": {"kind": "granular" | "liquid", "spacing": 0.003 (granular) | 0.00297 (liquid),
                 "material": {PBD material overrides}, "iters": 16},
      "fills": [{"name": "seeds",                   # /World/Era2/<name>: a Points prim (PhysxParticleSetAPI)
                 "in": "tub",                       # the vessel it fills: a layout item; the fill rides on it
                 "shape": "box" | "round",          # the vessel's interior, in the vessel's own frame
                 "half": [hx, hy] | "radius": r,    # interior footprint (m); "center": [x, y] (default 0, 0)
                 "z0": z, "z1": z,                  # fill bottom / top in the vessel frame (m)
                 "bulk_density": 750,               # kg/m3: granular = bulk density of the medium; liquid = rho (1000)
                 "look": "amber_pellets"}],         # tasks/kit/era2_looks.py GRANULAR / LIQUID key (render only)
      "vessels": [{"name", "kind": "round", "at": [x, y, z], "r_in", "height", "wall", "staves", "mass", "static",
                   "colour"}]}                      # optional USD vessels (lathe visual + stave colliders)

Media (era2-particles' feasibility numbers; docs/concepts/era2-particles-deformables.md):
- **liquid**: PBD fluid, spacing 2.97 mm (the yam-pour film's), rho 1000, water's viscosity / cohesion / surface
  tension. Liquid tasks wait on the realism canary of a liquid look (stream D).
- **granular**: 3 mm solid grains, the fill's bulk density per grain cell, **adhesion 0** (any adhesion >= 0.01
  collapsed the bed and leaked it through walls: cohesive powder is a known gap and is refused here).
Particles are not bit-for-bit reproducible on the GPU: every GT kind below takes a margin (a fraction or grams).

Box-mesh vessels (D87: box heroes only) are plain Orb parts: `tub_orb()` writes an open box tub as 5 box colliders
with box visuals (a compound collider is cheap and does not leak on the GPU). Round vessels (`vessels`, USD) are a
stave compound plus a lathe visual (beaker, cup, jug, bowl, dish: era2-particles' `vessel`).

Build (`author`, called by tasks.kit.build only when task.json has `particles`): /World/Era2 (an Xform), the particle
system (`PhysxParticleSystem`, owner /World/PhysicsScene), its PBD material, and each fill's Points under
/World/Era2/<fill>, its points in the vessel's own frame. Episode (tasks.kit.stage): the fill's Xform takes the vessel's
pose of this seed (the layout item `<fill>` with `"rel": "<vessel>"`). Nothing clamps or limits anything.

GT kinds (tasks.kit.gt dispatches here; each reads the server's `world.particles` with the regions it names):
- `mass_in_vessel`: grams inside {"vessel": <prop or path>} >= `min_frac` x `of_g` (default: the fill's mass);
- `mass_delivered`: grams in `region` ({"vessel"}, {"on": pan, "above"} or {"box": [[..], [..]]}, bench world frame)
  >= `min_g`, or >= `min_frac` of the total;
- `spill_below`: grams outside every region of `regions` <= `max_g` (or <= `max_frac` of the total).

Routine (`make_pour`, the scripted teacher; robot_pour's sequence generalised): the pole camera finds the vessel to
pour from (its rim, a box seen from above) and the vessel to pour into; one arm grasps the source top-down across
its walls (force-commanded close, friction only), lifts it, carries it until its pouring lip is `lip_in` inside the
target's near rim, tilts it about that lip in 10 degree steps to `tilt_deg`, holds, tilts back, carries it back and
sets it down where it was, releases and parks. Contact and friction only. (A scoop teacher, a scoop held by its
handle along a taught path, is not built yet: the granular prototype doses by pouring.)
"""
from __future__ import annotations

import json
import math

LIQUID_SPACING = 2.0 * 0.99 * 0.6 * 0.0025     # 2.97 mm: the yam-pour film's PBD water
GRAIN_SPACING = 0.003
ERA2_ROOT = "/World/Era2"
SCENE = "/World/PhysicsScene"
PBD = {   # era2-particles' probe.py materials (Isaac 6.2, omni.physx 110.4)
    "liquid": {"viscosity": 0.0091, "cohesion": 0.01, "surfaceTension": 0.0074, "friction": 0.1, "damping": 0.0,
               "adhesion": 0.0, "vorticityConfinement": 0.5},
    "granular": {"friction": 0.7, "particleFrictionScale": 1.2, "cohesion": 0.0, "adhesion": 0.0,
                 "particleAdhesionScale": 12.0, "adhesionOffsetScale": 0.4, "damping": 0.05},
}


# ------------------------------------------------------------------------------------------------ pure helpers
def spacing(system: dict) -> float:
    s = system.get("spacing")
    if s is not None:
        return float(s)
    return LIQUID_SPACING if system.get("kind") == "liquid" else GRAIN_SPACING


def check_system(system: dict) -> None:
    kind = system.get("kind")
    if kind not in ("liquid", "granular"):
        raise ValueError(f"particles.system.kind must be liquid or granular, not {kind!r}")
    mat = system.get("material") or {}
    if kind == "granular" and (float(mat.get("adhesion", 0.0)) > 0.0 or float(mat.get("cohesion", 0.0)) > 0.0):
        raise ValueError("granular media take adhesion 0 and cohesion 0: cohesive powder is a known gap (it collapsed the "
                         "grain bed and leaked through walls; docs/concepts/era2.md Known gaps)")


def fill_points(fill: dict, sp: float) -> list[tuple[float, float, float]]:
    """A simple-cubic lattice filling the fill's interior (vessel frame): cells of `sp`, a half cell in from the walls."""
    cx, cy = (fill.get("center") or [0.0, 0.0])[:2]
    z0, z1 = float(fill["z0"]), float(fill["z1"])
    out = []
    if fill.get("shape", "box") == "round":
        r = float(fill["radius"]) - sp / 2
        n = int(math.floor(2 * r / sp)) + 1
        xs = [-r + i * sp for i in range(n)]
        ok_xy = [(x, y) for x in xs for y in xs if x * x + y * y <= r * r]
    else:
        hx, hy = (float(v) - sp / 2 for v in fill["half"])
        nx, ny = int(math.floor(2 * hx / sp)) + 1, int(math.floor(2 * hy / sp)) + 1
        ok_xy = [(-hx + i * sp, -hy + j * sp) for i in range(nx) for j in range(ny)]
    z = z0 + sp / 2
    while z <= z1 - sp / 2 + 1e-9:
        out += [(round(cx + x, 6), round(cy + y, 6), round(z, 6)) for x, y in ok_xy]
        z += sp
    return out


def fill_mass_g(fill: dict, sp: float) -> float:
    return len(fill_points(fill, sp)) * float(fill["bulk_density"]) * sp ** 3 * 1e3


def tub_orb(name: str, inner: tuple[float, float], height: float, wall: float, colour: str, mass: float, *,
            mu: tuple[float, float] = (0.6, 0.5), rim_colour: str | None = None, extra: list[str] | None = None,
            doc: str = "") -> str:
    """Orb part text of an open box tub (a box-mesh vessel): a floor and four walls, each a box collider with its box
    visual, origin at the centre of its base. `inner` = interior x, y (m); `height` = outside height."""
    ix, iy = inner
    ox, oy = ix + 2 * wall, iy + 2 * wall
    m = float(mass)
    I = [round(m / 12 * (oy * oy + height * height), 7), round(m / 12 * (ox * ox + height * height), 7),
         round(m / 12 * (ox * ox + oy * oy), 7)]
    zc = height / 2
    boxes = [((ox, oy, wall), (0.0, 0.0, wall / 2), "floor"),
             ((wall, oy, height), (ix / 2 + wall / 2, 0.0, zc), "wall"), ((wall, oy, height), (-ix / 2 - wall / 2, 0.0, zc), "wall"),
             ((ix, wall, height), (0.0, iy / 2 + wall / 2, zc), "wall"), ((ix, wall, height), (0.0, -iy / 2 - wall / 2, zc), "wall")]
    lines = ([f"# {doc}"] if doc else []) + [f'part "{name}" {{',
                                              f"  mass = {m} kg  com = [0, 0, {round(zc * 0.6, 4)}] m  inertia = [{I[0]}, {I[1]}, {I[2]}, 0, 0, 0] kg*m2",
                                              f"  mu_static = {mu[0]}  mu_dynamic = {mu[1]}  restitution = 0.05"]
    for s, a, what in boxes:
        lines.append(f'  visual "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m '
                     f'color = "{colour}" }}   # {what}')
        lines.append(f'  collision "box" {{ size = [{s[0]:.4f}, {s[1]:.4f}, {s[2]:.4f}] m at = [{a[0]:.4f}, {a[1]:.4f}, {a[2]:.4f}] m }}')
    if rim_colour:   # a printed band near the rim (visual only)
        lines.append(f'  visual "box" {{ size = [{ox + 0.0008:.4f}, {oy + 0.0008:.4f}, 0.008] m at = [0, 0, {height - 0.012:.4f}] m '
                     f'color = "{rim_colour}" }}   # band')
    lines += list(extra or [])
    lines.append("}")
    return "\n".join(lines)


def era2_names(task: dict) -> set:
    """The /World/Era2 objects a layout places (tasks.kit.stage): particle fills, cloths, cables."""
    p, d = task.get("particles") or {}, task.get("deformables") or {}
    return {f["name"] for f in p.get("fills") or []} | {c["name"] for c in d.get("cloth") or []} | \
        {c["name"] for c in d.get("cables") or []}


# ------------------------------------------------------------------------------------------------ build (pxr, raw schemas)
def _apply(prim, *schemas: str) -> None:
    for s in schemas:
        prim.AddAppliedSchema(s)


def _attr(prim, name: str, tname: str, value, uniform: bool = False):
    from pxr import Sdf

    a = prim.CreateAttribute(name, getattr(Sdf.ValueTypeNames, tname), False,
                             Sdf.VariabilityUniform if uniform else Sdf.VariabilityVarying)
    a.Set(value)
    return a


def _look(stage, path: str, spec: dict):
    """A UsdPreviewSurface from an era2_looks PBR spec (diffuse colour, roughness, metallic)."""
    from pxr import Gf, Sdf, UsdShade

    mat = UsdShade.Material.Define(stage, path)
    sh = UsdShade.Shader.Define(stage, path + "/s")
    sh.CreateIdAttr("UsdPreviewSurface")
    c = spec.get("diffuse_color_constant") or spec.get("glass_color") or [0.5, 0.5, 0.5]
    sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*map(float, c)))
    sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(float(spec.get("reflection_roughness_constant", 0.5)))
    sh.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(float(spec.get("metallic_constant", 0.0)))
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
    return mat


def _mdl(stage, path: str, mdl_file: str, sub: str, inputs: dict):
    """An MDL render material (probe.py's helper: OmniGlass / OmniPBR)."""
    from pxr import Gf, Sdf, UsdShade

    mat = UsdShade.Material.Define(stage, path)
    sh = UsdShade.Shader.Define(stage, path + "/Shader")
    sh.CreateImplementationSourceAttr(UsdShade.Tokens.sourceAsset)
    sh.SetSourceAsset(Sdf.AssetPath(mdl_file), "mdl")
    sh.SetSourceAssetSubIdentifier(sub, "mdl")
    for k, v in inputs.items():
        if isinstance(v, bool):
            sh.CreateInput(k, Sdf.ValueTypeNames.Bool).Set(v)
        elif isinstance(v, (tuple, list)):
            sh.CreateInput(k, Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*map(float, v)))
        else:
            sh.CreateInput(k, Sdf.ValueTypeNames.Float).Set(float(v))
    out = sh.CreateOutput("out", Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput("mdl").ConnectToSource(out)
    mat.CreateVolumeOutput("mdl").ConnectToSource(out)
    mat.CreateDisplacementOutput("mdl").ConnectToSource(out)
    return mat


def look_spec(name: str) -> dict:
    from . import era2_looks as L

    for table in ("GRANULAR", "LIQUID", "DISHES", "CABLE", "CLOTH"):
        t = getattr(L, table, {}) or {}
        if name in t:
            return t[name]
    raise ValueError(f"no era2 look {name!r} (tasks/kit/era2_looks.py)")


def _system(stage, path: str, system: dict, sp: float, mat_vals: dict) -> str:
    """One PhysxParticleSystem + its PBD material (era2-particles' probe.py offsets: liquid contact offset = spacing /
    (2 x 0.99 x 0.6), rest offset 0.99 x 0.6 x that; granular contact offset = spacing, rest offsets half of it)."""
    from pxr import Sdf, UsdShade

    fluid = system["kind"] == "liquid"
    ps = stage.DefinePrim(path, "PhysxParticleSystem")
    ps.CreateRelationship("simulationOwner").SetTargets([Sdf.Path(SCENE)])
    pco = sp / (2 * 0.99 * 0.6) if fluid else sp
    _attr(ps, "particleContactOffset", "Float", pco)
    _attr(ps, "contactOffset", "Float", pco)
    if fluid:
        _attr(ps, "restOffset", "Float", 0.99 * 0.6 * pco)
    else:
        _attr(ps, "restOffset", "Float", 0.5 * pco)
        _attr(ps, "solidRestOffset", "Float", 0.5 * pco)
    _attr(ps, "solverPositionIterationCount", "Int", int(system.get("iters", 16)))
    _attr(ps, "enableCCD", "Bool", True)
    mat = UsdShade.Material.Define(stage, path + "_material")
    _apply(mat.GetPrim(), "PhysxPBDMaterialAPI")
    for k, v in sorted(mat_vals.items()):
        _attr(mat.GetPrim(), f"physxPBDMaterial:{k}", "Float", float(v))
    UsdShade.MaterialBindingAPI.Apply(ps)
    ps.CreateRelationship("material:binding:physics").SetTargets([Sdf.Path(path + "_material")])
    return path


def author(stage, task: dict) -> list[str]:
    """tasks.kit.build: the particle system(s), their PBD materials and the fills (see the module doc). A fill with its
    own `material` overrides (a different medium in one condition) gets its own system. -> prim paths."""
    from pxr import Gf, Sdf, UsdGeom, UsdShade, Vt

    from .deformable import _placed_xform   # noqa: PLC0415

    spec = task["particles"]
    system = spec["system"]
    check_system(system)
    sp = spacing(system)
    fluid = system["kind"] == "liquid"
    UsdGeom.Xform.Define(stage, ERA2_ROOT)
    done = []
    systems = {}
    for fill in spec["fills"]:
        own = fill.get("material")
        if own:
            check_system({**system, "material": own})
        key = "particle_system" if not own else f"particle_system_{fill['name']}"
        if key not in systems:
            vals = {**PBD[system["kind"]], **(system.get("material") or {}), **(own or {})}
            vals.setdefault("density", float(fill["bulk_density"]))
            systems[key] = _system(stage, f"{ERA2_ROOT}/{key}", system, sp, vals)
            done.append(systems[key])
        sys_path = systems[key]
        name = fill["name"]
        xf = _placed_xform(stage, f"{ERA2_ROOT}/{name}", fill.get("at") or [0, 0, 0], float(fill.get("yaw_deg", 0.0)))
        xf.GetPrim().SetCustomDataByKey("exowatt", {"era2": "particle fill (points in the vessel's frame; the layout item "
                                                            "<name> rides on the vessel)", "in": str(fill.get("in") or "")})
        P = fill_points(fill, sp)
        if fill.get("max_n"):   # a volume: the lattice from the bottom up to n particles (probe.py's lattice_cylinder)
            P = P[: int(fill["max_n"])]
        if not P:
            raise ValueError(f"fill {name}: no particle fits {fill}")
        pts = UsdGeom.Points.Define(stage, f"{ERA2_ROOT}/{name}/points")
        pts.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in P]))
        pts.CreateWidthsAttr(Vt.FloatArray([float(fill.get("width_x", 1.0)) * sp] * len(P)))
        pts.CreateVelocitiesAttr(Vt.Vec3fArray([Gf.Vec3f(0, 0, 0)] * len(P)))
        prim = pts.GetPrim()
        _apply(prim, "PhysxParticleSetAPI", "PhysicsMassAPI")
        _attr(prim, "physxParticle:fluid", "Bool", fluid)
        _attr(prim, "physxParticle:selfCollision", "Bool", True)
        _attr(prim, "physxParticle:particleGroup", "Int", 0)
        prim.CreateRelationship("physxParticle:particleSystem").SetTargets([Sdf.Path(sys_path)])
        mass = len(P) * float(fill["bulk_density"]) * sp ** 3
        _attr(prim, "physics:mass", "Float", float(mass))
        _attr(prim, "physics:density", "Float", 0.0)
        if not fluid:   # grains: a UsdPreviewSurface from the era2 look (a liquid renders as the server's surface mesh)
            look = look_spec(fill["look"]) if fill.get("look") else {"diffuse_color_constant": fill.get("colour", [0.5, 0.4, 0.2])}
            pts.CreateDisplayColorAttr([Gf.Vec3f(*map(float, look.get("diffuse_color_constant") or [0.5, 0.4, 0.2]))])
            UsdShade.MaterialBindingAPI.Apply(prim).Bind(_look(stage, f"{ERA2_ROOT}/Looks/{name}", look))
        else:
            from .era2_looks import LIQUIDS   # noqa: PLC0415
            c = (LIQUIDS.get(fill.get("look") or "tea") or {}).get("glass_color") or [0.78, 0.42, 0.16]
            pts.CreateDisplayColorAttr([Gf.Vec3f(*map(float, c))])
        prim.SetCustomDataByKey("exowatt", {"particles": len(P), "mass_g": round(mass * 1e3, 3), "spacing_m": sp,
                                            "medium": system["kind"]})
        done.append(f"{ERA2_ROOT}/{name}")
    for v in spec.get("vessels") or []:
        done.append(vessel_usd(stage, v))
    return done


def look_layer_data(task: dict) -> str | None:
    """The episode stage's root-layer key for the lab server's liquid look (robots/lab_autonomy/era2_look.py): the
    canaried surface (era2_looks.liquid_look) on the liquid fill's points, as a JSON string; None for anything else."""
    spec = task.get("particles") or {}
    if (spec.get("system") or {}).get("kind") != "liquid":
        return None
    from .era2_looks import liquid_look   # noqa: PLC0415
    fill = spec["fills"][0]
    cfg = liquid_look(fill.get("look") or "tea", points=f"{ERA2_ROOT}/{fill['name']}/points")
    cfg.update(spec.get("look_overrides") or {})
    return json.dumps(cfg, sort_keys=True)


def vessel_usd(stage, v: dict) -> str:
    """A round vessel (beaker, cup, jug, bowl, dish): `staves` box colliders round the wall + a bottom slab (guide
    purpose, colliders only) and a thin-walled lathe visual. Dynamic unless `static`. At /World/Props/<name>."""
    from pxr import Gf, UsdGeom, UsdPhysics

    path = f"/World/Props/{v['name']}"
    r_in, h, wall = float(v["r_in"]), float(v["height"]), float(v.get("wall", 0.003))
    n_st = int(v.get("staves", 20))
    xf = UsdGeom.Xform.Define(stage, path)
    xf.AddTranslateOp().Set(Gf.Vec3d(*map(float, v["at"])))
    rm = r_in + wall / 2
    w = 2 * (r_in + wall) * math.tan(math.pi / n_st) + 0.001
    col = Gf.Vec3f(*map(float, v.get("colour", [0.85, 0.9, 0.95])))

    def cube(p, centre, size, yaw_deg=0.0):
        c = UsdGeom.Cube.Define(stage, p)
        c.CreateSizeAttr(1.0)
        c.AddTranslateOp().Set(Gf.Vec3d(*centre))
        if yaw_deg:
            c.AddRotateZOp().Set(float(yaw_deg))
        c.AddScaleOp().Set(Gf.Vec3f(*size))
        c.CreatePurposeAttr("guide")
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        return c

    for i in range(n_st):
        ang = 2 * math.pi * i / n_st
        cube(f"{path}/stave{i:02d}", (rm * math.cos(ang), rm * math.sin(ang), h / 2), (wall, w, h), math.degrees(ang))
    cube(f"{path}/bottom", (0.0, 0.0, wall / 2), (2 * (r_in + wall), 2 * (r_in + wall), wall))
    n = 48
    V, F = [], []
    rings = [(r_in + wall, 0.0), (r_in + wall, h), (r_in, h), (r_in, wall)]
    for (r, z) in rings:
        V += [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z) for k in range(n)]
    for j in range(len(rings) - 1):
        F += [(j * n + k, j * n + (k + 1) % n, j * n + n + (k + 1) % n, j * n + n + k) for k in range(n)]
    V += [(0.0, 0.0, wall), (0.0, 0.0, 0.0)]
    ci, co = len(V) - 2, len(V) - 1
    for k in range(n):
        F += [(3 * n + k, 3 * n + (k + 1) % n, ci, ci), ((k + 1) % n, k, co, co)]
    m = UsdGeom.Mesh.Define(stage, f"{path}/visual")
    m.CreatePointsAttr([Gf.Vec3f(*p) for p in V])
    m.CreateFaceVertexCountsAttr([4] * len(F))
    m.CreateFaceVertexIndicesAttr([i for f in F for i in f])
    m.CreateSubdivisionSchemeAttr("none")
    m.CreateDisplayColorAttr([col])
    if v.get("glass"):   # era2-p-look's canaried vessel glass (probe.py --vessel-glass thin): OmniGlass, thin-walled
        from pxr import UsdShade   # noqa: PLC0415
        UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(_mdl(stage, f"{ERA2_ROOT}/Looks/glass_thin", "OmniGlass.mdl", "OmniGlass", dict(
            glass_ior=1.52, glass_color=(0.97, 0.99, 0.985), depth=0.03, frosting_roughness=0.0, thin_walled=True)))
    if v.get("phys_mu"):
        from pxr import UsdShade   # noqa: PLC0415
        pm = UsdShade.Material.Define(stage, f"{path}_phys")
        pa = UsdPhysics.MaterialAPI.Apply(pm.GetPrim())
        pa.CreateStaticFrictionAttr(float(v["phys_mu"][0]))
        pa.CreateDynamicFrictionAttr(float(v["phys_mu"][1]))
        for q in xf.GetPrim().GetChildren():
            if q.HasAPI(UsdPhysics.CollisionAPI):
                UsdShade.MaterialBindingAPI.Apply(q).Bind(pm, UsdShade.Tokens.weakerThanDescendants, "physics")
    if not v.get("static"):
        UsdPhysics.RigidBodyAPI.Apply(xf.GetPrim())
        UsdPhysics.MassAPI.Apply(xf.GetPrim()).CreateMassAttr(float(v.get("mass", 0.15)))
    pr = xf.GetPrim()
    _attr(pr, "exowatt:vessel:shape", "Token", "round")
    _attr(pr, "exowatt:vessel:radius", "Float", r_in)
    _attr(pr, "exowatt:vessel:floorZ", "Float", wall)
    _attr(pr, "exowatt:vessel:rimZ", "Float", h)
    return path


# ------------------------------------------------------------------------------------------------ GT kinds
def world_particles(bench, **kw) -> dict:
    return bench._l.run(bench.aio._t.request("world.particles", **kw))


def gt_ok(bench, c: dict, cache: dict | None = None) -> tuple[bool, dict]:
    """One particle check (tasks.kit.gt): (ok, numbers)."""
    kind = c["kind"]
    if kind in ("mass_in_vessel", "mass_delivered"):
        reg = c.get("region") or {"vessel": c["vessel"]}
        r = world_particles(bench, regions={"target": reg}, sets=c.get("sets"))
        g = float(r["regions"]["target"]["g"] or 0.0)
        tot = float(c.get("of_g") or r.get("mass_g") or 0.0)
        frac = g / tot if tot else 0.0
        ok = r.get("finite", True)
        if c.get("min_g") is not None:
            ok = ok and g >= float(c["min_g"])
        if c.get("min_frac") is not None:
            ok = ok and frac >= float(c["min_frac"])
        return bool(ok), {"g": round(g, 2), "of_g": round(tot, 2), "frac": round(frac, 4), "n": r.get("n"),
                          "lost_n": r.get("lost_n")}
    if kind == "spill_below":
        regs = {k: v for k, v in (c.get("regions") or {}).items()}
        r = world_particles(bench, regions=regs, sets=c.get("sets"), below_z=c.get("below_z"), full=True)
        out_g = float(r.get("outside_g") or 0.0)
        where = None
        try:   # where the spill lies (stage frame, record only): the grains lying low (the deck or the floor)
            import numpy as np   # noqa: PLC0415
            from openyam_bench.geometry import Pose   # noqa: PLC0415
            P = np.asarray(r.pop("points", None) or [], float).reshape(-1, 3)
            if len(P) and c.get("deck_z") is not None:
                S_W = Pose.from_list(bench.description.stage_from_world).matrix
                Ps = P @ S_W[:3, :3].T + S_W[:3, 3]
                low = Ps[Ps[:, 2] < float(c["deck_z"]) + 0.0035]
                if len(low):
                    where = {"n_low": int(len(low)), "c": np.round(low.mean(0), 3).tolist(),
                             "lo": np.round(np.percentile(low, 5, axis=0), 3).tolist(),
                             "hi": np.round(np.percentile(low, 95, axis=0), 3).tolist()}
        except Exception as e:  # noqa: BLE001
            where = {"err": repr(e)[:120]}
        tot = float(r.get("mass_g") or 0.0)
        ok = bool(r.get("finite", True))
        if c.get("max_g") is not None:
            ok = ok and out_g <= float(c["max_g"])
        if c.get("max_frac") is not None:
            ok = ok and (out_g / tot if tot else 1.0) <= float(c["max_frac"])
        return bool(ok), {"outside_g": round(out_g, 2), "of_g": round(tot, 2), "where": where,
                          "regions_g": {k: v.get("g") for k, v in (r.get("regions") or {}).items()}}
    raise ValueError(f"not a particle check kind: {kind!r}")


KINDS = ("mass_in_vessel", "mass_delivered", "spill_below")


# ------------------------------------------------------------------------------------------------ the teacher
def era2_moves():
    """Mixin of arm moves shared by the Era-2 teachers (built lazily: the lab tree is on the box only): direct IK
    through the arm chain + a min-jerk joint path (era2-particles' robot_pour, which poured through every tilt step),
    and the vessel / rim look from the pole camera."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy import perception as P   # noqa: PLC0415
    from openyam_bench.control.trajectory import min_jerk   # noqa: PLC0415
    from openyam_bench.geometry import Pose   # noqa: PLC0415

    class Era2Moves:
        def __init__(self, *args, **kw):
            """The Era-2 objects (/World/Era2: particles, cloth, cables) are perceived, never in the static collision
            map: Transfer's env_exclude gets /World/Era2 (as the kit's movable props)."""
            import lab_autonomy.transfer as TR   # noqa: PLC0415
            orig = TR.Transfer.__init__

            def patched(s, b, cfg, *a, env_exclude=(), **k):
                return orig(s, b, cfg, *a, env_exclude=tuple(env_exclude) + ("/World/Era2",), **k)

            TR.Transfer.__init__ = patched
            try:
                super().__init__(*args, **kw)
            finally:
                TR.Transfer.__init__ = orig

        def q_now(self, side):
            return np.asarray(getattr(self.bench.refresh(), side).q, float)

        def go(self, side: str, pose, dur: float, label: str) -> bool:
            """IK (closest to the current q) and a min-jerk joint move of `dur` s; False when IK fails or the
            executor stops the move."""
            ch = self.bench.description.arms[side].chain()
            base = self.bench.description.arms[side].base
            q0 = self.q_now(side)
            r = ch.ik(base.inverse() @ pose, q0)
            ok = bool(r.success) or float(r.position_error) < 0.0025   # 2.5 mm: inside the grasp's own margin
            st = {"label": label, "ik": ok, "pos_err_mm": round(1e3 * float(r.position_error), 2)}
            qs = np.asarray(r.q, float) if ok else None
            if not ok:   # the chain's local IK did not converge from here: the planner's IK with restarts
                qs = self.planners[side].ik(pose, q0, restarts=8)
                ok = qs is not None
                st["ik_restarts"] = ok
            if ok:
                q1 = self.goal_nearest_turn(side, q0, qs, label=label, site="era2.go") \
                    if hasattr(self, "goal_nearest_turn") else qs
                res = self.ex.follow(side, min_jerk(q0, q1, duration=float(dur)))
                st.update({"follow_ok": bool(res.ok), "reason": res.reason})
                ok = bool(res.ok) or "contact" in str(res.reason or "")
            self.note("era2_move", side=side, **st)
            return ok

        def tcp(self, side):
            return self.models[side].tcp_pose(self.q_now(side))

        def rim_look(self, key: str, *, widen: float = 0.0, min_h: float = 0.01, band: float = 0.008, cam: str = "top",
                     size_xy=None, max_h: float = 0.45, top_h: float | None = None, exclude=None):
            """The vessel (or any one prop) standing in a taught region, from the pole camera: the points above the
            support by `min_h`, its top = the 97th percentile height, the rim = the points within `band` of the top;
            the smallest box round the rim (2 degree steps). -> {c (world xyz of the rim centre, z = top), yaw, ext
            [major, minor], height} or None."""
            reg = self.region(key, widen)
            fr = self.read_fresh(cam)
            pts, _ = P.deproject(fr)
            c, h, z0 = reg["c"], reg["half"], reg["z"]
            m = (np.abs(pts[:, 0] - c[0]) < h[0]) & (np.abs(pts[:, 1] - c[1]) < h[1]) & (pts[:, 2] > z0 + min_h) & \
                (pts[:, 2] < z0 + max_h)
            if exclude is not None:   # another vessel the widened look takes in (the source): not this one
                ex_c, ex_r = exclude
                m &= np.hypot(pts[:, 0] - ex_c[0], pts[:, 1] - ex_c[1]) > ex_r
            sp = pts[m]
            if len(sp) < 40:
                self.note("rim_look", key=key, n=int(len(sp)), found=False)
                return None
            top = float(np.percentile(sp[:, 2], 97))
            if top_h is not None:   # a known height: the rim at it (a taller thing in a widened look is not the vessel)
                at = np.abs(sp[:, 2] - (z0 + top_h)) < band
                if at.sum() >= 40:
                    top = float(np.percentile(sp[at, 2], 90))
            rim = sp[(sp[:, 2] > top - band) & (sp[:, 2] < top + 0.004)][:, :2]
            if size_xy is not None:   # a known footprint: only rim points within its half diagonal (+1 cm) of the median
                med = np.median(rim, axis=0)
                rim = rim[np.linalg.norm(rim - med, axis=1) < 0.5 * math.hypot(*size_xy) + 0.01]
            mu = rim.mean(axis=0)
            d = rim - mu
            best = None
            for k in range(45):
                th = math.radians(2 * k)
                ct, st = math.cos(th), math.sin(th)
                u, w = d[:, 0] * ct + d[:, 1] * st, -d[:, 0] * st + d[:, 1] * ct
                area = (np.percentile(u, 98) - np.percentile(u, 2)) * (np.percentile(w, 98) - np.percentile(w, 2))
                if best is None or area < best[0]:
                    best = (area, th, u, w)
            _, th, u, w = best
            lo = np.array([np.percentile(u, 2), np.percentile(w, 2)])
            hi = np.array([np.percentile(u, 98), np.percentile(w, 98)])
            mid = (lo + hi) / 2
            R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
            cen = mu + R @ mid
            ext = hi - lo
            if ext[1] > ext[0]:
                th, ext = th + math.pi / 2, ext[::-1]
            out = {"c": np.array([cen[0], cen[1], top]), "yaw": float(math.atan2(math.sin(th), math.cos(th))),
                   "ext": [float(ext[0]), float(ext[1])], "height": float(top - z0), "n": int(len(sp))}
            self.note("rim_look", key=key, found=True, c=[round(float(v), 4) for v in out["c"]], yaw=round(out["yaw"], 3),
                      ext=[round(v, 4) for v in out["ext"]], height=round(out["height"], 4))
            return out

        @staticmethod
        def pose_down(yaw: float, p) -> "Pose":
            from lab_autonomy.transfer import _pose, _rot_down   # noqa: PLC0415
            return _pose(_rot_down(yaw), np.asarray(p, float))

        @staticmethod
        def about(pose, point, axis, th: float):
            """`pose` turned by `th` rad about the line through `point` along `axis` (world)."""
            a = np.asarray(axis, float)
            a = a / np.linalg.norm(a)
            K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
            Rm = np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)
            M = np.eye(4)
            M[:3, :3] = Rm
            M[:3, 3] = np.asarray(point, float) - Rm @ np.asarray(point, float)
            return Pose.from_matrix(M @ pose.matrix)

    return Era2Moves


def make_pour():
    """The pour / dose teacher class (built lazily: tasks.kit.routine needs the lab tree)."""
    import numpy as np   # noqa: PLC0415
    from lab_autonomy import perception as P   # noqa: PLC0415
    from lab_autonomy.transfer import PAD_X   # noqa: PLC0415

    from .routine import PickPlace   # noqa: PLC0415

    Moves = era2_moves()

    class Pour(Moves, PickPlace):
        """Pour (or dose) from a hand-held vessel into another. routine_cfg:
            "target": {"name": <the source vessel>, "size": [x, y, z] (outside), "mass" (with its fill), "mu"},
            "pick": the region the source stands in; "place": the region the receiving vessel stands in,
            "pour": {"grip_below_rim": 0.022, "lift_m": 0.13, "clear_m": 0.02 (source bottom over the target rim),
                     "lip_in": 0.012 (the source's lip inside the target's near rim), "tilt_deg": 120, "step_deg": 10,
                     "hold_s": 2.0, "torque": 1.2, "set_down": true, "target_size": [x, y, z] (outside)}"""

        def withhold(self, report) -> list[str]:
            """The mainline: no widened look, no regrasp, no second pour of what stayed in the cup (repour)."""
            self.mainline, self.report_fn = True, report
            return ["kit:look_again", "kit:regrasp"] + (["kit:repour"] if self.pc().get("tilt_rest_deg") else [])

        REPOUR_ON = ("RETRY_STAGE",)   # the decision that restores the second pour (the frozen library does not pick it)

        def _allowed(self, branch: str, reason: str) -> bool:
            if branch != "repour":
                return super()._allowed(branch, reason)
            if not self.mainline:
                return True
            if self.next_action in self.REPOUR_ON or ((self.kit or {}).get("restore_branch")
                                                       and getattr(self, "cur_action", None) in self.REPOUR_ON):
                return True
            self.withheld_fired.append({"id": "kit:repour", "reason": reason})
            if self.report_fn is not None:
                try:
                    self.report_fn("kit:repour", reason)
                except Exception:  # noqa: BLE001
                    pass
            return False

        def weigh(self, side: str, settle_s: float = 0.6) -> float | None:
            """The vertical load on the wrist (N, up positive = the hand pulled down by what it holds), from the lab's
            wrist force/torque reading (op wrist.read, measurement only): the mean over `settle_s` of still hand.
            None when the server has no wrist reading."""
            try:
                req = lambda: self.bench._l.run(self.bench.aio._t.request("wrist.read", arms=[side]))   # noqa: E731
                req()                       # starts (or restarts) the tick mean
                self.ex.settle(settle_s)
                r = req()[side]
                Rw = np.asarray(r.get("R_world_hand") or np.eye(3), float).reshape(3, 3)
                f = Rw @ np.asarray(r["force"], float)
                return float(-f[2])
            except Exception as e:  # noqa: BLE001
                self.note("weigh_unavailable", why=repr(e)[:160])
                return None

        def remainder(self, size_xy) -> dict | None:
            """Seed left in the cup (it stands where it was set down): the pole camera's lowest visible points inside
            the rim (10th percentile, 8 mm in from the walls) against the cup's floor. -> {bed_m} or None."""
            pc = self.pc()
            sh = float(self.rc["target"]["size"][2])
            src = self.rim_look("pick", size_xy=size_xy, widen=0.02, top_h=sh, max_h=sh + 0.03)
            if src is None or abs(float(src["height"]) - sh) > 0.015:   # not the cup standing on the deck
                self.note("remainder", seen=False, why="no cup standing in the pick region")
                return None
            fr = self.read_fresh("top")
            pts, _ = P.deproject(fr)
            c, yaw = src["c"], src["yaw"]
            R = np.array([[math.cos(yaw), math.sin(yaw)], [-math.sin(yaw), math.cos(yaw)]])
            L = (pts[:, :2] - c[:2]) @ R.T
            hx = float(size_xy[0]) / 2 - float(pc.get("cup_wall", 0.003)) - 0.008
            floor = float(c[2]) - float(self.rc["target"]["size"][2]) + float(pc.get("cup_wall", 0.003))
            # inside the walls only the floor or the bed's top is in view: the most common height (3 mm bins)
            m = (np.abs(L[:, 0]) < hx) & (np.abs(L[:, 1]) < hx) & (pts[:, 2] < c[2] - 0.004) & (pts[:, 2] > floor - 0.01)
            if m.sum() < 20:
                self.note("remainder", n=int(m.sum()), seen=False)
                return None
            hist, edges = np.histogram(pts[m, 2], bins=np.arange(floor - 0.01, float(c[2]), 0.003))
            k = int(np.argmax(hist))
            low = float(edges[k] + 0.0015)
            bed = low - floor
            self.note("remainder", n=int(m.sum()), bed_mm=round(1e3 * bed, 1))
            return {"bed_m": bed} if bed > float(pc.get("rest_bed_m", 0.008)) else None

        def pc(self) -> dict:
            return self.rc.get("pour") or {}

        def run_step(self, action) -> dict:
            pc = self.pc()
            retries = 1 if self.mainline else int(self.rc.get("retries", 2))
            verdict = {"success": False, "reason": "", "attempts": 0}
            for attempt in range(1, retries + 1):
                verdict["attempts"] = attempt
                ss = [float(v) for v in self.rc["target"]["size"][:2]]
                ts = [float(v) for v in (pc.get("target_size") or [0.1, 0.1])[:2]]
                src = self.rim_look("pick", size_xy=ss)
                if src is None and self._allowed("look_again", "the vessel is not where it was taught"):
                    src = self.rim_look("pick", widen=float(self.rc.get("wide_m", 0.04)), size_xy=ss)
                th = (pc.get("target_size") or [0, 0, None])[2]
                ex = (src["c"][:2], 0.5 * math.hypot(*ss) + 0.02) if src is not None else None
                dst = self.rim_look("place", size_xy=ts, top_h=th, exclude=ex)
                part = dst is not None and min(dst["ext"][0] / max(ts), dst["ext"][1] / min(ts)) < 0.85
                if (dst is None or part) and self._allowed("look_again", "the receiving vessel is not (all) where it was taught"):
                    dst = self.rim_look("place", widen=float(self.rc.get("wide_m", 0.04)), size_xy=ts, top_h=th, exclude=ex,
                                        max_h=float((pc.get("target_size") or [0, 0, 0.1])[2]) + 0.03)
                if src is None or dst is None:
                    verdict["reason"] = "vessel not seen by the pole camera"
                    break
                r = self.pour_once(src, dst, pc)
                self.park()
                verdict.update(r)
                if r.get("success"):
                    break
                if attempt < retries and r.get("retry") and self._allowed("regrasp", r.get("reason", "")):
                    continue
                break
            return verdict

        def pour_once(self, src: dict, dst: dict, pc: dict, tilt_deg: float | None = None) -> dict:
            tilt_deg = int(tilt_deg if tilt_deg is not None else pc.get("tilt_deg", 120))
            bases = {s: np.asarray(self.bench.description.arms[s].base.position, float) for s in ("left", "right")}
            side = pc.get("arm") or min(bases, key=lambda s: float(np.linalg.norm(bases[s][:2] - src["c"][:2])))
            u0 = np.asarray(dst["c"][:2] - src["c"][:2], float)
            u0 = u0 / max(1e-9, float(np.linalg.norm(u0)))
            # the pour runs over the source's lip square to its wall nearest the target (a full lip pours evenly; a
            # pour over a corner sends the stream sideways): u = that wall's normal; the fingers close along u
            # (robot_pour's grasp) and the hand's x lies along the lip
            face = [src["yaw"] + k * math.pi / 2 for k in range(4)]
            yaw_f = math.atan2(u0[1], u0[0]) if pc.get("source_round") else \
                max(face, key=lambda a: math.cos(a) * u0[0] + math.sin(a) * u0[1])
            u = np.array([math.cos(yaw_f), math.sin(yaw_f)])
            gyaw = yaw_f - math.pi / 2
            size = [float(v) for v in self.rc["target"]["size"]]
            rim = float(src["c"][2])
            grip_z = rim - float(pc.get("grip_below_rim", 0.022))
            R = self.pose_down(gyaw, [0, 0, 0]).matrix[:3, :3]
            centre = np.array([src["c"][0], src["c"][1], grip_z + 0.015])
            grasp = self.pose_down(gyaw, centre - R[:, 0] * PAD_X)
            self.caption("grasp: approach", cam=f"wrist_{side[0]}")
            self.ex.gripper(side, 0.048, max_time=1.0)
            pre = grasp.translated(dz=0.10)
            q0 = self.q_now(side)
            qp = self.planners[side].ik(pre, q0, restarts=4)
            ok = False
            if qp is not None:
                ok = self.plan_and_go(side, qp, label="pre-grasp vessel", ck=self._ck(side, finger_q=0.048)).ok
            if not ok:   # direct: over the vessel high first, then down to the pre-grasp (slow: a heavy arm, no planner path)
                self.note("pregrasp_plan", ik=qp is not None)
                self.go(side, pre.translated(dz=0.08), float(pc.get("direct_s", 4.0)), "over the vessel (direct)")
                if not self.go(side, pre, 2.5, "pre-grasp vessel (direct)"):
                    return {"success": False, "reason": "no reach to the vessel", "retry": False, "arm": side}
            if not self.go(side, grasp, 1.5, "descend to vessel"):
                return {"success": False, "reason": "no reach down to the vessel", "retry": False, "arm": side}
            self.ex.settle(0.2)
            self.caption("grasp: close")
            g = self.ex.gripper(side, -0.003, torque=float(pc.get("torque", 1.2)), max_time=2.0)
            fpos = float((g.info or {}).get("position", 0.0))
            self.note("close_vessel", side=side, finger=round(fpos, 4), expect=round(min(size[:2]) / 2, 4))
            if fpos < min(size[:2]) / 2 - 0.008:
                self.ex.gripper(side, 0.048, max_time=0.8)
                self.go(side, pre, 1.5, "retreat (missed)")
                return {"success": False, "reason": f"grasp missed (fingers {2e3 * fpos:.0f} mm)", "retry": True, "arm": side}
            lift = float(pc.get("lift_m", 0.13))
            # the source's bottom clears the target's rim by clear_m on the carry
            tgt_rim = float(dst["c"][2])
            src_bottom = rim - size[2]
            lift = max(lift, tgt_rim + float(pc.get("clear_m", 0.02)) - src_bottom)
            self.caption("lift")
            if not self.go(side, grasp.translated(dz=lift), float(pc.get("lift_s", 3.0)), "lift"):
                return {"success": False, "reason": "lift failed", "retry": False, "arm": side}
            # repour gate: "always" (default: the steeper second pour runs after every taught pour; the wrist reading
            # is logged only: in Isaac 6.2 the PBD grains' weight reaches the wrist only in part, era2-p-kit smokes:
            # +0.08 N for +14 g, a 0.12 N drop for 80 g poured) or "weigh" (the held cup's wrist load decides)
            w_full = self.weigh(side) if pc.get("tilt_rest_deg") else None
            self.ex.settle(0.4)
            g2 = float(getattr(self.bench.refresh(), side).gripper.position)
            if g2 < min(size[:2]) / 2 - 0.008:
                return {"success": False, "reason": "the vessel slipped on the lift", "retry": True, "arm": side}
            # carry: the source's lip (its wall toward the target) lip_in inside the target's near rim
            tsize = [float(v) for v in (pc.get("target_size") or [dst["ext"][0], dst["ext"][1], dst["height"]])]
            half_t = tsize[0] / 2 if pc.get("target_round") else self._half_along(dst["yaw"], tsize, u)
            half_s = size[0] / 2 if pc.get("source_round") else self._half_along(src["yaw"], size, u)
            lip_xy = np.asarray(dst["c"][:2], float) - u * (half_t - float(pc.get("lip_in", 0.012)))
            src_xy = lip_xy - u * half_s
            dxy = src_xy - np.asarray(src["c"][:2], float)
            carry = grasp.translated(dx=float(dxy[0]), dy=float(dxy[1]), dz=lift)
            self.caption("carry to the pour")
            if not self.go(side, carry, float(pc.get("carry_s", 3.0)), "carry"):
                return {"success": False, "reason": "carry failed", "retry": False, "arm": side}
            self.ex.settle(0.4)
            lip = np.array([lip_xy[0], lip_xy[1], rim + lift])
            axis = np.cross([0.0, 0.0, 1.0], [u[0], u[1], 0.0])
            step = int(pc.get("step_deg", 10))
            reached = 0
            self.caption("pour")
            pauses = {int(k): float(v) for k, v in (pc.get("pauses") or {}).items()}
            for th in range(step, tilt_deg + 1, step):
                if not self.go(side, self.about(carry, lip, axis, math.radians(th)), float(pc.get("step_s", 0.6) if th <= 60 else pc.get("step_s_hi", 0.9)),
                               f"tilt {th}"):
                    break
                reached = th
                if th in pauses:   # let the stream run before tilting further
                    self.ex.settle(pauses[th])
            self.note("pour_tilt", reached_deg=reached)
            self.ex.settle(float(pc.get("hold_s", 2.0)))
            self.caption("tilt back")
            self.go(side, carry, float(pc.get("untilt_s", 3.0)), "untilt")
            self.ex.settle(0.5)
            repoured = False
            if w_full is not None:
                # the cup still feels heavy (the wrist's load against the full cup's and the empty cup's): seed stayed
                # in it at the taught tilt -> pour the rest at the steeper tilt (kit:repour; withheld in the mainline)
                w_now = self.weigh(side)
                m_empty = float(pc.get("cup_mass", 0.14)) * 9.81
                fill = max(1e-6, w_full - m_empty)
                left = None if w_now is None else (w_now - m_empty) / fill
                self.note("weighed", full_n=round(w_full, 3), now_n=None if w_now is None else round(w_now, 3),
                          left_frac=None if left is None else round(left, 3))
                heavy = left is not None and left > float(pc.get("rest_frac", 0.15))
                why = (f"the cup still holds about {100 * left:.0f} % of the seed after the pour" if heavy else
                       "seed may be left in the cup after the taught tilt")
                if (heavy or pc.get("repour", "always") == "always") and self._allowed("repour", why):
                    self.caption("pour the rest")
                    rest = int(pc["tilt_rest_deg"])
                    for th in range(step, rest + 1, step):
                        if not self.go(side, self.about(carry, lip, axis, math.radians(th)),
                                       float(pc.get("step_s", 0.6) if th <= 60 else pc.get("step_s_hi", 0.9)), f"repour {th}"):
                            break
                        if th in pauses:
                            self.ex.settle(pauses[th])
                    self.ex.settle(float(pc.get("hold_s", 2.0)))
                    self.go(side, carry, float(pc.get("untilt_s", 3.0)), "untilt (rest)")
                    self.ex.settle(0.5)
                    repoured = True
            if pc.get("set_down", True):
                self.caption("set the vessel down")
                back = grasp.translated(dz=lift)
                self.go(side, back, float(pc.get("back_s", 4.0)), "carry back")
                self.go(side, grasp.translated(dz=0.004), 1.5, "lower")
                self.ex.settle(0.2)
                self.ex.gripper(side, 0.048, max_time=0.8)
                self.ex.settle(0.3)
                self.go(side, grasp.translated(dz=0.10), 1.5, "retreat")
            ok = reached >= tilt_deg - step
            return {"success": bool(ok), "reason": "" if ok else f"tilt stopped at {reached} deg", "retry": False, "arm": side,
                    "repoured": repoured,
                    "tilt_deg": reached}

        @staticmethod
        def _half_along(yaw: float, size, u) -> float:
            """Half extent of a box (yaw, size x/y) along the unit direction u."""
            ex_ = np.array([math.cos(yaw), math.sin(yaw)])
            ey_ = np.array([-math.sin(yaw), math.cos(yaw)])
            return 0.5 * (abs(float(np.dot(ex_, u))) * float(size[0]) + abs(float(np.dot(ey_, u))) * float(size[1]))

    return Pour


def __getattr__(name):   # tasks.kit.particles:Pour (lazy: the lab tree only on the box)
    if name == "Pour":
        cls = make_pour()
        globals()["Pour"] = cls
        return cls
    raise AttributeError(name)
