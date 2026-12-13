"""Prove a lighting layer is render-only on the composed stage (D54): compose the P4a episode stage dressed, and dressed
and lit, and compare every prim (veil.dressing.check.compare), then check the lights and the renderer settings.

    python -m veil.lighting.check --lab /data/jane-hegemon/lab/cb81121 --dressing p4a-6bdcf7b1 --layer p4a-xxxxxxxx \
        [--stage robots/stages/lab_boat_fill.usda] [--out f.json]

Needs pxr. The verdict is `ok` only when all of these hold:

1. veil.dressing.check.compare(dressed, dressed+lit) is ok: every prim keeps its type, applied schemas and every
   non-render attribute and relationship (every physics schema and attribute, every transform, every camera), every
   collider keeps its physics material and world transform, and the layer adds no prim (it may add none at all here,
   not even under /World/Dressing).
2. The set of lights is the same, and on every light every input the episode, its light DR or a condition sets or
   reads (intensity, colour temperature and its switch, exposure, size, normalize) has the same value.
3. The lit root's renderSettings are the dressed root's plus only keys under ALLOWED_RENDER_PREFIXES: no exposure,
   tone mapping or auto-exposure key changes, and none is removed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def lights(st) -> dict:
    out = {}
    for p in st.Traverse():
        if p.GetTypeName().endswith("Light"):
            out[str(p.GetPath())] = {a.GetName(): repr(a.Get()) for a in p.GetAttributes() if a.GetName().startswith("inputs:")}
    return out


def root_render_settings(st) -> dict:
    return {str(k): repr(v) for k, v in dict(st.GetRootLayer().customLayerData.get("renderSettings", {})).items()}


def compare(dressed_path: str, lit_path: str) -> dict:
    from pxr import Usd

    from veil import lighting as VL
    from veil.dressing import check as DC

    rep = DC.compare(dressed_path, lit_path)
    problems = list(rep["problems"])
    if rep["added_prims"]:
        problems.append({"added_prims": rep["added_prims"]})
    a, b = Usd.Stage.Open(dressed_path), Usd.Stage.Open(lit_path)
    la, lb = lights(a), lights(b)
    if sorted(la) != sorted(lb):
        problems.append({"light_set_changed": sorted(set(la) ^ set(lb))})
    touched, changed_inputs = [], {}
    for path, x in la.items():
        y = lb.get(path, {})
        diff = sorted(k for k in set(x) | set(y) if x.get(k) != y.get(k))
        if diff:
            changed_inputs[path] = diff
        bad = [k for k in diff if k in VL.CONDITION_LIGHT_INPUTS]
        if bad:
            touched.append({"light": path, "inputs": bad})
    if touched:
        problems.append({"condition_light_inputs_changed": touched})
    ra, rb = root_render_settings(a), root_render_settings(b)
    removed = sorted(k for k in ra if k not in rb)
    altered = sorted(k for k in ra if k in rb and ra[k] != rb[k])
    added = sorted(k for k in rb if k not in ra)
    bad_added = [k for k in added if not VL.render_key_ok(k)]
    if removed or altered or bad_added:
        problems.append({"render_settings": {"removed": removed, "altered": altered, "not_allowed": bad_added}})
    return {**{k: v for k, v in rep.items() if k not in ("problems", "plain", "dressed")}, "ok": not problems,
            "lights": len(la), "light_inputs_changed": changed_inputs, "render_settings_added": {k: rb[k] for k in added},
            "render_settings_kept": len(ra), "problems": problems, "dressed": dressed_path, "lit": lit_path}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", required=True)
    ap.add_argument("--dressing", required=True)
    ap.add_argument("--layer", required=True)
    ap.add_argument("--stage", default="robots/stages/lab_boat_fill.usda")
    ap.add_argument("--out", default=None)
    ap.add_argument("--tmp", default="/tmp/jh-lighting-check")
    a = ap.parse_args(argv)
    from veil import dressing as VD
    from veil import lighting as VL

    lab = Path(a.lab)
    plain = Path(a.stage) if Path(a.stage).is_absolute() else lab / a.stage
    dressed = VD.wrap(plain, a.dressing, Path(a.tmp), repo=lab)
    lit = VL.wrap(dressed, a.layer, Path(a.tmp), repo=lab)
    rep = compare(str(dressed), str(lit))
    rep["layer"], rep["dressing"] = a.layer, a.dressing
    txt = json.dumps(rep, indent=1)
    if a.out:
        Path(a.out).write_text(txt + "\n")
    print(txt if not rep["ok"] else json.dumps({k: v for k, v in rep.items() if k != "problems"}))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
