"""D54: the lab lighting layer is render-only, keeps every light input a condition uses, and names exactly its bytes.

Always (stdlib): the id is the hash of the layer's files and a changed byte fails closed; the lit stage keeps the
(dressed) root's metadata, adds only allowed renderer settings to its renderSettings (never an exposure, tone mapping or
auto-exposure key, never one the root already sets) and sublayers lighting then the dressed root; the layer text only
overs the lab's existing lights with render inputs (no new prim, no intensity, colour temperature, exposure or size, no
physics, camera or visibility opinion); the lane batch wraps the dressed stage. With pxr (and the pinned lab tree):
veil.lighting.check passes the real layer over the dressed P4a stage and catches a layer that touches a condition's light
input, adds a light or adds a prim."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from veil import dressing as VD
from veil import lighting as VL

LAYER = VL.LAYERS / "p4a"
LAB = Path(os.environ.get("JH_LAB_TREE", "/data/jane-hegemon/lab/cb81121"))
EPISODE = """#usda 1.0
(
    customLayerData = {
        dictionary "exowatt:exposure" = {
            double f_number = 5
        }
        dictionary renderSettings = {
            bool "rtx:post:histogram:enabled" = 0
            double "rtx:post:tonemap:fNumber" = 5
            float3 "rtx:post:tonemap:whitepoint" = (1, 0.82, 0.63)
        }
    }
    defaultPrim = "World"
    metersPerUnit = 1
    subLayers = [
        @base.usda@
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


class LayerId(unittest.TestCase):
    def test_id_names_the_bytes(self):
        lid = VL.layer_id("p4a")
        self.assertRegex(lid, r"^p4a-[0-9a-f]{8}$")
        self.assertEqual(VL.layer_dir(lid), LAYER)
        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            shutil.copytree(LAYER, tmp / "p4a")
            self.assertEqual(VL.layer_id("p4a", tmp), lid)
            (tmp / "p4a" / "render.json").write_text((LAYER / "render.json").read_text() + " ")
            self.assertNotEqual(VL.layer_id("p4a", tmp), lid)
            with self.assertRaises(ValueError):
                VL.layer_dir(lid, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        for bad in ("p4a", "p4a-zzzzzzzz", "nope-12345678", ""):
            with self.assertRaises(ValueError):
                VL.layer_dir(bad)


class RenderSettings(unittest.TestCase):
    def test_layer_settings_are_light_transport_only(self):
        rs = VL.render_settings(LAYER)
        self.assertTrue(rs)
        for k in rs:
            self.assertTrue(VL.render_key_ok(k), k)
            for word in ("tonemap", "histogram", "exposure", "fNumber", "filmIso", "Shutter", "whitepoint", "physics"):
                self.assertNotIn(word.lower(), k.lower())

    def test_refused_keys(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            for bad in ({"rtx:post:tonemap:fNumber": 2.8}, {"rtx:post:histogram:enabled": True}, {"physics:x": 1},
                        {"rtx:rendermode": 1}, {"rtx:indirectDiffuse:enabled": "yes"}, {"rtx:post:tonemap:op": 2},
                        {"rtx:directLighting:sampledLighting:maxRayUnexposedIntensity": 1.0}, {"rtx:post:motionblur:enabled": True}):
                (tmp / "render.json").write_text(json.dumps(bad))
                with self.assertRaises(ValueError, msg=str(bad)):
                    VL.render_settings(tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_merge_keeps_the_root_and_adds_only(self):
        rs = {"rtx:indirectDiffuse:enabled": True, "rtx:rtpt:maxBounces": 6}
        out = VL.merge_render_settings(VD.root_metadata(EPISODE), rs)
        txt = "".join(e + "\n" for e in out)
        for line in ('bool "rtx:post:histogram:enabled" = 0', 'double "rtx:post:tonemap:fNumber" = 5',
                     'float3 "rtx:post:tonemap:whitepoint" = (1, 0.82, 0.63)', 'double f_number = 5',
                     'bool "rtx:indirectDiffuse:enabled" = 1', 'int "rtx:rtpt:maxBounces" = 6',
                     'defaultPrim = "World"', 'upAxis = "Z"'):
            self.assertIn(line, txt)
        self.assertEqual(txt.count("renderSettings"), 1)
        with self.assertRaises(ValueError):   # never overrides what the episode root sets
            VL.merge_render_settings(VD.root_metadata(EPISODE), {"rtx:post:tonemap:fNumber": 2.8})
        bare = VL.merge_render_settings(['    defaultPrim = "World"'], rs)
        self.assertIn('bool "rtx:indirectDiffuse:enabled" = 1', "\n".join(bare))
        self.assertEqual(VL.merge_render_settings(VD.root_metadata(EPISODE), {}), VD.root_metadata(EPISODE))


class Wrap(unittest.TestCase):
    def test_lit_root_over_the_dressed_root(self):
        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            ep = tmp / "ep.usda"
            ep.write_text(EPISODE)
            lit = VL.wrap(ep, VL.layer_id("p4a"), tmp / "gen", tag="s1")
            t = lit.read_text()
            subs = re.findall(r"@([^@]+)@", t)
            self.assertEqual(subs, [str(LAYER.resolve() / VL.LAYER_FILE), str(ep.resolve())])
            self.assertIn('double "rtx:post:tonemap:fNumber" = 5', t)
            self.assertIn('bool "rtx:ambientOcclusion:enabled" = 1', t)
            self.assertTrue(lit.name.startswith("lit_s1_"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class LayerText(unittest.TestCase):
    TEXT = (LAYER / VL.LAYER_FILE).read_text()

    def test_only_overs_on_existing_lights(self):
        body = self.TEXT.split('"""', 2)[-1]   # after the doc string
        self.assertNotRegex(body, r"\bdef\b")
        self.assertNotRegex(body, r"\bclass\b")
        for path in re.findall(r'over "([^"]+)"', body):
            self.assertIn(path, ("World", "Lab", "Lights", "highbay_1", "vestibule_wall_light", "corridor_panel", "emitter"))
        attrs = re.findall(r"^\s*(?:uniform\s+)?\w+(?:\[\])?\s+([\w:]+)\s*=", body, re.M)
        self.assertTrue(attrs)
        for a in attrs:
            self.assertTrue(a.startswith("inputs:"), a)
            self.assertNotIn(a, VL.CONDITION_LIGHT_INPUTS)
        for word in ("physics", "physx", "Camera", "visibility", "purpose", "xformOp", "intensity", "colorTemperature",
                     "exposure", "radius", "references", "payload", "subLayers"):
            self.assertNotIn(word, body, word)


class Batch(unittest.TestCase):
    def test_lane_batch_wraps_the_dressed_stage(self):
        import types

        from veil.lighting import batch as LB

        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            ep = tmp / "ep.usda"
            ep.write_text(EPISODE)
            B = types.SimpleNamespace(REPO=str(tmp), server_for=lambda s, out, task: (str(ep), {"E": "1"}))
            LB.install(B)
            LB.install(B)   # idempotent
            dress = VD.layer_id("p4a")
            st, env = B.server_for({"seed": 7, "lab_dressing": dress, "lab_lighting": VL.layer_id("p4a")}, tmp / "o", None)
            self.assertEqual(env, {"E": "1"})
            subs = re.findall(r"@([^@]+)@", Path(st).read_text())
            self.assertEqual(subs[0], str(LAYER.resolve() / VL.LAYER_FILE))
            dressed = Path(subs[1])
            self.assertTrue(dressed.name.startswith("dressed_s7_"))
            self.assertEqual(re.findall(r"@([^@]+)@", dressed.read_text())[1], str(ep.resolve()))
            st2, _ = B.server_for({"seed": 7, "lab_dressing": dress}, tmp / "o", None)
            self.assertTrue(Path(st2).name.startswith("dressed_"))
            st3, _ = B.server_for({"seed": 7}, tmp / "o", None)
            self.assertEqual(st3, str(ep))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(_pxr(), "needs pxr")
class ComposedCheck(unittest.TestCase):
    BASE = """#usda 1.0
(
    customLayerData = {
        dictionary renderSettings = {
            double "rtx:post:tonemap:fNumber" = 5
        }
    }
    defaultPrim = "World"
)
def Xform "World"
{
    def DiskLight "lamp"
    {
        float inputs:intensity = 1000
        float inputs:radius = 0.15
    }
    def Cube "box" (
        prepend apiSchemas = ["PhysicsCollisionAPI"]
    )
    {
    }
}
"""
    HEAD = '#usda 1.0\n(\n    defaultPrim = "World"\n)\nover "World"\n{\n'

    def _run(self, layer_text: str, render: dict | None = None) -> dict:
        from veil.lighting import check

        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            (tmp / "base.usda").write_text(self.BASE)
            d = tmp / "layer"
            d.mkdir()
            (d / VL.LAYER_FILE).write_text(layer_text)
            (d / VL.RENDER_FILE).write_text(json.dumps(render or {"rtx:ambientOcclusion:enabled": True}))
            (tmp / "lit.usda").write_text(VL.wrap_text(tmp / "base.usda", d))
            return check.compare(str(tmp / "base.usda"), str(tmp / "lit.usda"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_render_inputs_pass(self):
        r = self._run(self.HEAD + '    over "lamp"\n    {\n        color3f inputs:color = (0.98, 1, 0.97)\n    }\n}\n')
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(r["light_inputs_changed"], {"/World/lamp": ["inputs:color"]})
        self.assertIn("rtx:ambientOcclusion:enabled", r["render_settings_added"])

    def test_catches_condition_inputs_new_light_and_new_prim(self):
        cases = {
            "intensity": '    over "lamp"\n    {\n        float inputs:intensity = 2000\n    }\n',
            "radius": '    over "lamp"\n    {\n        float inputs:radius = 0.5\n    }\n',
            "new_light": '    def SphereLight "fill"\n    {\n    }\n',
            "new_prim": '    def Cube "panel"\n    {\n    }\n',
            "physics": '    over "box"\n    {\n        bool physics:collisionEnabled = 0\n    }\n',
        }
        for name, body in cases.items():
            r = self._run(self.HEAD + body + "}\n")
            self.assertFalse(r["ok"], name)


@unittest.skipUnless(_pxr() and (LAB / "robots" / "stages" / "lab_boat_fill.usda").exists(), "needs pxr and the lab tree")
class LabStage(unittest.TestCase):
    def test_p4a_lighting_over_the_dressed_lab_stage(self):
        from veil.lighting import check

        tmp = Path(tempfile.mkdtemp(prefix="jh-light-"))
        try:
            plain = LAB / "robots" / "stages" / "lab_boat_fill.usda"
            dressed = VD.wrap(plain, VD.layer_id("p4a"), tmp)
            lit = VL.wrap(dressed, VL.layer_id("p4a"), tmp)
            r = check.compare(str(dressed), str(lit))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertTrue(r["ok"], json.dumps(r["problems"])[:2000])
        self.assertTrue(r["physics_prims_identical"])
        self.assertEqual(r["added_prims"], 0)
        self.assertGreater(r["colliders"], 1000)


if __name__ == "__main__":
    unittest.main()
