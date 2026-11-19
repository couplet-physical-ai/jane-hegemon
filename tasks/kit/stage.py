"""One episode's Isaac stage (box side, pure text): the task's setting layer + the lab's robot + this seed's layout.

    from tasks.kit.stage import write_stage
    path = write_stage(task, task_dir, kit_params, out_dir, lab_repo)

The stage (usda) sublayers tasks/<TID>/isaac/setting.usda (tasks.kit.build) and adds:
- the root layer's camera exposure (customLayerData.renderSettings, which robots/tools/serve_lab.py applies to every
  camera) and /World/PhysicsScene, both copied from the lab's own composed stage (scenes/stage/
  physical_ai_lab_stage.usda: GPU dynamics + GPU broadphase, TGS, 240 Hz; serve_lab asserts them under LAB_GPU=1);
- /World/Bench = the lab's OpenYAM cell (robots/openyam_cell.usda, lift at max), exactly as the lab's task stages place
  it, at the task's bench pose (the Orb scene composes the same bench at the same pose: never re-authored);
- an `over` per prop with this seed's pose (tasks.kit.layout), `active = false` for an absent one;
- light overrides of the condition: {"scale": k} multiplies the setting's intensity, {"off": true} hides it,
  {"cct": K} re-colours it.
No limits of any kind are authored (no joint, velocity or effort limit; nothing clamps).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

LAB_STAGE = "scenes/stage/physical_ai_lab_stage.usda"
CELL = "robots/openyam_cell.usda"


def _block(text: str, start: int) -> str:
    """The balanced (...) or {...} group that starts at text[start]."""
    open_, close = text[start], {"(": ")", "{": "}"}[text[start]]
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_:
            depth += 1
        elif text[i] == close:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise ValueError("unbalanced")


def lab_parts(lab_repo: Path) -> tuple[str, str]:
    """(customLayerData block, PhysicsScene prim text) from the lab's composed stage."""
    t = (Path(lab_repo) / LAB_STAGE).read_text()
    i = t.index("customLayerData")
    cld = _block(t, t.index("{", i))
    j = t.index('def PhysicsScene "PhysicsScene"')
    head = t[j:t.index("{", t.index(")", j))]
    body = _block(t, t.index("{", t.index(")", j)))
    return cld, head + body


def light_intensity(setting_text: str, name: str) -> float | None:
    m = re.search(r'def \w+Light "' + re.escape(name) + r'"[^{]*\{(.*?)\n        \}', setting_text, re.S)
    if not m:
        return None
    k = re.search(r"float inputs:intensity = ([0-9.eE+-]+)", m.group(1))
    return float(k.group(1)) if k else None


def sublayers(task: dict, setting: Path, kit: dict | None = None) -> str:
    """The stage's sublayer lines: the setting layer; at dressing level 2 (D55) the task's realism layer over it; at
    level 3 (D65) also the task's realism3 layer over that, only when the episode's kit params carry the level-3 key
    the layer was built with (`dressing`, the exam key tasks_kit.dressing): otherwise refused, never run at another
    level."""
    line = f"        @{Path(setting).resolve()}@"
    lvl = int(task.get("dressing_level") or 1)
    if lvl < 2:
        return line
    realism = Path(setting).parent / "realism.usda"
    if not realism.exists():
        raise ValueError(f"{task['id']}: dressing_level 2 needs {realism} (python3 -m tasks.kit.realism.build {task['id']})")
    out = f"        @{realism.resolve()}@,\n" + line
    if lvl < 3:
        return out
    want = (task.get("realism") or {}).get("l3_key")
    got = (kit or {}).get("dressing")
    if not want or got != want:
        raise ValueError(f"{task['id']}: dressing_level 3 runs only under the exam key tasks_kit.dressing {want!r} "
                         f"(the episode carries {got!r})")
    realism3 = Path(setting).parent / "realism3.usda"
    if not realism3.exists():
        raise ValueError(f"{task['id']}: dressing_level 3 needs {realism3} (python3 -m tasks.kit.realism.level3 {task['id']})")
    return f"        @{realism3.resolve()}@,\n" + out


def stage_text(task: dict, setting: Path, kit: dict, lab_repo: Path) -> str:
    cld, phys = lab_parts(lab_repo)
    lay = kit["layout"]
    bench = task.get("bench") or {}
    bx, by = (bench.get("at") or [0.0, 0.0])[:2]
    yaw = float(bench.get("yaw_deg") or 0.0)
    cell = (Path(lab_repo) / CELL).resolve()
    props = []
    for name, it in sorted(lay.get("items", {}).items()):
        if it.get("absent"):
            props.append(f'        over "{name}" (\n            active = false\n        )\n        {{\n        }}\n')
            continue
        x, y, z = it["at"]
        w, qx, qy, qz = it["orient"]
        props.append(f'        over "{name}"\n        {{\n'
                     f'            quatf xformOp:orient = ({w}, {qx}, {qy}, {qz})\n'
                     f'            double3 xformOp:translate = ({x}, {y}, {z})\n'
                     f'            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]\n        }}\n')
    lights = []
    st = setting.read_text()
    for name, ov in sorted((lay.get("lights") or {}).items()):
        body = []
        if ov.get("off"):
            body.append('            token visibility = "invisible"')
            body.append("            float inputs:intensity = 0")
        elif ov.get("scale") is not None:
            base = light_intensity(st, name)
            if base is None:
                raise ValueError(f"light {name}: not in the setting layer")
            body.append(f"            float inputs:intensity = {round(base * float(ov['scale']), 3)}")
        if ov.get("cct") is not None:
            body.append(f"            float inputs:colorTemperature = {float(ov['cct'])}")
        if ov.get("at") is not None:
            body.append(f"            double3 xformOp:translate = ({', '.join(str(float(v)) for v in ov['at'])})")
        lights.append(f'        over "{name}"\n        {{\n' + "\n".join(body) + "\n        }\n")
    return f"""#usda 1.0
(
    customLayerData = {cld}
    defaultPrim = "World"
    doc = "{task['id']} episode stage (tasks.kit.stage): setting + OpenYAM cell + layout; generated per episode"
    kilogramsPerUnit = 1
    metersPerUnit = 1
    subLayers = [
{sublayers(task, setting, kit)}
    ]
    upAxis = "Z"
)

def Xform "World"
{{
    {phys}

    def Xform "Bench" (
        prepend references = @{cell}@
        variants = {{
            string lift_height = "max"
        }}
    )
    {{
        float xformOp:rotateZ = {yaw}
        double3 xformOp:translate = ({bx}, {by}, 0)
        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateZ"]
    }}

    over "Props"
    {{
{''.join(props)}    }}

    over "Lights"
    {{
{''.join(lights)}    }}
}}
"""


def write_stage(task: dict, task_dir: Path, kit: dict, out_dir: Path, lab_repo: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cond = kit["condition"].replace(":", "_")
    p = out_dir / f"{task['id']}_{cond}_s{kit['seed']}.usda"
    p.write_text(stage_text(task, Path(task_dir) / "isaac" / "setting.usda", kit, lab_repo))
    (out_dir / f"{p.stem}.layout.json").write_text(json.dumps(kit["layout"], indent=1))
    return p
