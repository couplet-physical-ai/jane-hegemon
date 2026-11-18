"""D48: the lab dressing layer is visual-only and names exactly its bytes.

Always (stdlib): the layer id is the hash of the layer's files and a changed byte fails closed; the dressed episode stage
keeps the episode root's metadata (the cameras' exposure and render settings) and sublayers dressing then stage; the
layer text authors nothing but render-material bindings on the lab's prims and render-only prims under
/World/Dressing (no physics, light or camera opinion anywhere); every fixture sits on the west wall behind the bench,
outside the arms' reach. With pxr: veil.dressing.check catches a physics change, a rebound collider and an added
collider on a small stage, and (with the pinned lab tree) passes the real layer over the P4a stage."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from veil import dressing as VD

LAYER = VD.LAYERS / "p4a"
LAB = Path(os.environ.get("JH_LAB_TREE", "/data/jane-hegemon/lab/cb81121"))
BENCH_STAGE = """#usda 1.0
(
    customLayerData = {
        dictionary renderSettings = {
            double "rtx:post:tonemap:fNumber" = 5
            float3 "rtx:post:tonemap:whitepoint" = (1, 0.82, 0.63)
        }
    }
    defaultPrim = "World"
    doc = \"\"\"an episode stage
spanning lines\"\"\"
    metersPerUnit = 1
    subLayers = [
        @../base.usda@
    ]
    upAxis = "Z"
)

over "World"
{
}
"""


def _pxr():
    try:
        import pxr  # noqa: F401
        return True
    except ImportError:
        return False


def _blocks(text: str):
    """(path, kind, type, body lines) for every prim spec in a usda text exported by pxr (4-space indents)."""
    out, stack = [], []
    head = re.compile(r'^(\s*)(over|def)\s+(?:(\w+)\s+)?"([^"]+)"')
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = head.match(lines[i])
        if m:
            depth = len(m.group(1)) // 4
            stack = stack[:depth] + [m.group(4)]
            out.append(["/" + "/".join(stack), m.group(2), m.group(3) or "", []])
        elif out and lines[i].strip() and not lines[i].strip() in ("{", "}", ")", "("):
            out[-1][3].append(lines[i].strip())
        i += 1
    return out


class LayerId(unittest.TestCase):
    def test_id_names_the_bytes(self):
        lid = VD.layer_id("p4a")
        self.assertRegex(lid, r"^p4a-[0-9a-f]{8}$")
        self.assertEqual(VD.layer_dir(lid), LAYER)
        tmp = Path(tempfile.mkdtemp(prefix="jh-dress-"))
        try:
            shutil.copytree(LAYER, tmp / "p4a")
            self.assertEqual(VD.layer_id("p4a", tmp), lid)            # the README is not part of the id
            (tmp / "p4a" / "README.md").write_text("changed\n")
            self.assertEqual(VD.layer_id("p4a", tmp), lid)
            tex = sorted((tmp / "p4a" / "textures").iterdir())[0]
            tex.write_bytes(tex.read_bytes() + b"\0")
            with self.assertRaises(ValueError):
                VD.layer_dir(lid, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        for bad in ("", "p4a", "p4a-1234567", "../p4a-12345678", "x-zzzzzzzz"):
            with self.assertRaises(ValueError):
                VD.layer_dir(bad)


class Wrap(unittest.TestCase):
    def test_root_metadata_kept_and_sublayer_order(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-dress-"))
        try:
            ep = tmp / "gen" / "ep.usda"
            ep.parent.mkdir(parents=True)
            ep.write_text(BENCH_STAGE)
            p = VD.wrap(ep, VD.layer_id("p4a"), tmp / "out", tag="s1")
            t = p.read_text()
            self.assertIn('double "rtx:post:tonemap:fNumber" = 5', t)
            self.assertIn('float3 "rtx:post:tonemap:whitepoint" = (1, 0.82, 0.63)', t)
            self.assertIn('defaultPrim = "World"', t)
            self.assertIn('upAxis = "Z"', t)
            self.assertNotIn("an episode stage", t)                  # its doc and subLayers are its own, not the root's
            subs = re.findall(r"@([^@]+)@", t.split("subLayers", 1)[1])
            self.assertEqual(subs, [str((LAYER / "dressing.usda").resolve()), str(ep.resolve())])   # dressing strongest
            self.assertEqual(VD.wrap(ep.relative_to(tmp), VD.layer_id("p4a"), tmp / "out", repo=tmp, tag="s1"), p)
            with self.assertRaises(ValueError):
                VD.wrap(ep, "p4a-00000000", tmp / "out")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class VisualOnlyText(unittest.TestCase):
    """The layer, read as text: what it authors on the lab's prims and what it adds."""

    @classmethod
    def setUpClass(cls):
        cls.text = (LAYER / "dressing.usda").read_text()
        cls.blocks = _blocks(cls.text)

    def test_no_physics_light_or_camera_token(self):
        body = re.sub(r'"[^"\n]*"', '""', self.text.lower())     # quoted strings are names and notes, not opinions
        for tok in ("physics", "physx", "collision", "rigidbody", "massapi", "joint", "light", "camera", "xformop:orient",
                    "visibility", "purpose", "instanceable", "active ="):
            self.assertNotIn(tok, body, tok)

    def test_lab_prims_get_only_a_render_binding(self):
        overs = [b for b in self.blocks if not b[0].startswith("/World/Dressing")]
        rebound = [b for b in overs if any(ln.startswith("rel material:binding") for ln in b[3])]
        self.assertGreaterEqual(len(rebound), 10)
        for path, kind, typ, body in overs:
            self.assertEqual(kind, "over", path)
            for ln in body:
                if path == "/World" and (ln.startswith(("customData", "dictionary", "int ", "string ")) or ln == "}"):
                    continue   # the layer's own note (customData) on the root prim
                self.assertRegex(ln, r"^rel material:binding = </World/Dressing/Looks/\w+>$", f"{path}: {ln}")
        # never a task object, a robot, a light or a camera
        for path, *_ in rebound:
            self.assertTrue(path.startswith("/World/Lab/Equipment/") or path == "/World/Lab/Architecture/Walls/west/seg00", path)
            self.assertNotRegex(path, r"sample_dish|densetone|alumina_boat|/Bench/|Lights|Cameras")

    def test_added_prims_are_render_only(self):
        added = [b for b in self.blocks if b[0].startswith("/World/Dressing")]
        self.assertTrue(added)
        for path, kind, typ, body in added:
            self.assertEqual(kind, "def", path)
            self.assertIn(typ, ("Scope", "Xform", "Mesh", "Material", "Shader"), path)
            for ln in body:
                self.assertNotRegex(ln.lower(), r"apischemas.*(physics|physx)|^\w+\s+physics|^\w+\s+physx", f"{path}: {ln}")

    def test_fixtures_on_the_wall_outside_reach(self):
        """Every fixture vertex: on the west wall's room side (x >= -3.019) within 0.09 m of it (the arms never pass
        x -2.62 in P4a), south of the furnace (y <= 0.56: the furnace's south face is at y 0.666), above the floor."""
        meshes = [b for b in self.blocks if b[0].startswith("/World/Dressing/Fixtures/") and b[2] == "Mesh"]
        self.assertGreaterEqual(len(meshes), 10)
        for path, _, _, body in meshes:
            pts = next(ln for ln in body if ln.startswith("point3f[] points"))
            xyz = [tuple(map(float, m)) for m in re.findall(r"\(([-\d.e]+), ([-\d.e]+), ([-\d.e]+)\)", pts)]
            self.assertTrue(xyz, path)
            for x, y, z in xyz:
                self.assertGreaterEqual(x, -3.0195, path)
                self.assertLessEqual(x, -3.019 + 0.09, path)
                self.assertLessEqual(y, 0.56, path)
                self.assertGreater(z, 0.0, path)

    def test_textures_exist_and_are_referenced(self):
        refs = set(re.findall(r"@\./textures/([^@]+)@", self.text))
        have = {p.name for p in (LAYER / "textures").iterdir()}
        self.assertTrue(refs)
        self.assertEqual(refs - have, set())
        self.assertEqual(have - refs, set())


@unittest.skipUnless(_pxr(), "needs pxr (usd-core)")
class ComposedCheck(unittest.TestCase):
    BASE = """#usda 1.0
(
    defaultPrim = "World"
)
def Xform "World"
{
    def Xform "box" (
        prepend apiSchemas = ["PhysicsRigidBodyAPI", "PhysicsMassAPI"]
    )
    {
        float physics:mass = 2
        def Cube "visual" (
            prepend apiSchemas = ["MaterialBindingAPI"]
        )
        {
            rel material:binding = </World/Looks/m>
        }
        def Cube "collision" (
            prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]
        )
        {
            rel material:binding:physics = </World/Looks/m>
            uniform token purpose = "guide"
        }
    }
    def Scope "Looks"
    {
        def Material "m" (
            prepend apiSchemas = ["PhysicsMaterialAPI"]
        )
        {
            float physics:staticFriction = 0.5
        }
    }
}
"""

    def _run(self, layer_text: str) -> dict:
        from veil.dressing import check

        tmp = Path(tempfile.mkdtemp(prefix="jh-dress-"))
        try:
            (tmp / "base.usda").write_text(self.BASE)
            (tmp / "layer.usda").write_text(layer_text)
            (tmp / "dressed.usda").write_text(VD.wrap_text(tmp / "base.usda", tmp / "layer.usda"))
            return check.compare(str(tmp / "base.usda"), str(tmp / "dressed.usda"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    HEAD = '#usda 1.0\n(\n    defaultPrim = "World"\n)\nover "World"\n{\n'

    def test_visual_only_passes(self):
        r = self._run(self.HEAD + '    over "box"\n    {\n        over "visual"\n        {\n'
                      '            rel material:binding = </World/Dressing/Looks/x>\n        }\n    }\n'
                      '    def Scope "Dressing"\n    {\n        def Mesh "fixture"\n        {\n'
                      '            point3f[] points = [(0, 0, 0), (1, 0, 0), (1, 1, 0)]\n        }\n    }\n}\n')
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(r["rebound_visuals"], 1)

    def test_catches_mass_rebound_collider_added_collider_and_moved_collider(self):
        cases = {
            "mass": '    over "box"\n    {\n        float physics:mass = 3\n    }\n',
            "rebound": '    over "box"\n    {\n        over "collision"\n        {\n'
                       '            rel material:binding = </World/Dressing/Looks/x>\n        }\n    }\n',
            "friction": '    over "Looks"\n    {\n        over "m"\n        {\n            float physics:staticFriction = 0.1\n        }\n    }\n',
            "added": '    def Scope "Dressing"\n    {\n        def Cube "c" (\n            prepend apiSchemas = ["PhysicsCollisionAPI"]\n'
                     '        )\n        {\n        }\n    }\n',
            "moved": '    over "box"\n    {\n        over "collision"\n        {\n            double3 xformOp:translate = (0, 0, 1)\n'
                     '            uniform token[] xformOpOrder = ["xformOp:translate"]\n        }\n    }\n',
            "outside": '    def Cube "stray"\n    {\n    }\n',
        }
        for name, body in cases.items():
            r = self._run(self.HEAD + body + "}\n")
            self.assertFalse(r["ok"], name)


@unittest.skipUnless(_pxr() and (LAB / "robots" / "stages" / "lab_boat_fill.usda").exists(), "needs pxr and the lab tree")
class LabStage(unittest.TestCase):
    def test_p4a_layer_over_the_lab_stage(self):
        from veil.dressing import check

        tmp = Path(tempfile.mkdtemp(prefix="jh-dress-"))
        try:
            plain = LAB / "robots" / "stages" / "lab_boat_fill.usda"
            dressed = VD.wrap(plain, VD.layer_id("p4a"), tmp)
            r = check.compare(str(plain), str(dressed))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertTrue(r["ok"], json.dumps(r["problems"])[:2000])
        self.assertTrue(r["physics_prims_identical"])
        self.assertGreater(r["colliders"], 1000)


if __name__ == "__main__":
    unittest.main()
