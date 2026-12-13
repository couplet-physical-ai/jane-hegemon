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
  {"cct": K} re-colours it;
- at dressing level 4 only (tasks.kit.realism.level4, under its key): the level's light-transport settings merged into
  the root's renderSettings (never a camera key), and each light's per-episode fixture variation from the seed
  (`inputs:exposure`, `inputs:color`).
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
    level 3 (D66) also the task's realism3 layer over that, and at level 4 also its realism4 layer over that, only when
    the episode's kit params carry the key the task was built with (`dressing`, the exam key tasks_kit.dressing: level
    3's `realism.l3_key`, level 4's `realism.l4_key`, level 5's `realism.l5_key`, whose realism5 layer stands in for
    realism4, level 6's `realism.l6_key`, whose realism6 layer does the same): otherwise refused, never run at another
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
    want = (task.get("realism") or {}).get("l3_key" if lvl == 3 else "l4_key" if lvl == 4 else "l5_key" if lvl == 5
                                           else "l7_key" if lvl == 7 else "l8_key" if lvl == 8 else "l6_key")
    got = (kit or {}).get("dressing")
    if not want or got != want:
        raise ValueError(f"{task['id']}: dressing_level {lvl} runs only under the exam key tasks_kit.dressing {want!r} "
                         f"(the episode carries {got!r})")
    realism3 = Path(setting).parent / "realism3.usda"
    if not realism3.exists():
        raise ValueError(f"{task['id']}: dressing_level 3 needs {realism3} (python3 -m tasks.kit.realism.level3 {task['id']})")
    out = f"        @{realism3.resolve()}@,\n" + out
    if lvl < 4:
        return out
    if lvl in (7, 8):   # D99 notes 10-11 (lineage 10): level 7 = level 4 + worn, finished objects, over the level-4
        # layer; level 8 (D99 note 20, tasks.kit.realism.level8) = level 7's layers + the sensor's linear response
        realism4 = Path(setting).parent / "realism4.usda"
        realism7 = Path(setting).parent / "realism7.usda"
        for f, mod in ((realism4, "level4"), (realism7, "level7")):
            if not f.exists():
                raise ValueError(f"{task['id']}: dressing_level {lvl} needs {f} (python3 -m tasks.kit.realism.{mod} {task['id']})")
        return f"        @{realism7.resolve()}@,\n        @{realism4.resolve()}@,\n" + out
    if lvl >= 6:   # D87: level 6 contains level 4 (its light and cartons) and the authored hero, over the level-3 layer
        realism6 = Path(setting).parent / "realism6.usda"
        if not realism6.exists():
            raise ValueError(f"{task['id']}: dressing_level 6 needs {realism6} (python3 -m tasks.kit.realism.level6 {task['id']})")
        return f"        @{realism6.resolve()}@,\n" + out
    if lvl >= 5:   # D79: level 5 contains level 4 (its light and cartons), over the level-3 layer
        realism5 = Path(setting).parent / "realism5.usda"
        if not realism5.exists():
            raise ValueError(f"{task['id']}: dressing_level 5 needs {realism5} (python3 -m tasks.kit.realism.level5 {task['id']})")
        return f"        @{realism5.resolve()}@,\n" + out
    realism4 = Path(setting).parent / "realism4.usda"
    if not realism4.exists():
        raise ValueError(f"{task['id']}: dressing_level 4 needs {realism4} (python3 -m tasks.kit.realism.level4 {task['id']})")
    return f"        @{realism4.resolve()}@,\n" + out


def _level4_root(task: dict, cld: str, setting_text: str, seed: int) -> tuple[str, dict]:
    """Dressing level 4 (tasks.kit.realism.level4): the root's customLayerData with the level's light-transport
    settings merged into renderSettings (the cameras' own keys untouched: a clash is refused), and the seed's light
    variation {light: body lines}. Levels 1-3: unchanged, nothing."""
    if int(task.get("dressing_level") or 1) < 4:
        return cld, {}
    from veil.lighting import merge_render_settings  # noqa: PLC0415

    from .realism import level4  # noqa: PLC0415

    merged = merge_render_settings(["    customLayerData = " + cld], level4.render_settings())
    assert len(merged) == 1 and merged[0].startswith("    customLayerData = ")
    cld = merged[0][len("    customLayerData = "):]
    lines = {}
    for name, v in sorted(level4.seed_light_overs(setting_text, int(seed)).items()):
        c = v["color"]
        lines[name] = [f"            float inputs:exposure = {v['exposure']}",
                       f"            color3f inputs:color = ({c[0]}, {c[1]}, {c[2]})"]
    return cld, lines


_RATE = re.compile(r"(custom uint physxScene:timeStepsPerSecond = )(\d+)")
SERVER_TICK_HZ = 240   # the lab server's tick (robots/tools/serve_lab.py): it runs rate / 240 PhysX steps per tick


def task_rate(task: dict, phys: str) -> str:
    """task.json "physics_hz" (lineage 12; jh-set-ziplock rate proposal part 4): the task's own physics rate authored on
    its episode stage's PhysicsScene, a whole multiple of the server tick (the lab server runs physics_hz / 240 PhysX
    steps per 1/240 s tick and refuses a rate that does not divide it; refused here first). 240 = one step per tick,
    the old world's rate, for comparisons. Absent, or equal to the lab stage's own rate: the scene text is unchanged."""
    hz = task.get("physics_hz")
    if hz is None:
        return phys
    if isinstance(hz, bool) or not isinstance(hz, (int, float)) or int(hz) != hz or int(hz) <= 0 or int(hz) % SERVER_TICK_HZ:
        raise ValueError(f"{task['id']}: physics_hz {hz!r}: a whole multiple of the lab server's {SERVER_TICK_HZ} Hz tick "
                         f"(240, 480, 960, ...)")
    m = _RATE.search(phys)
    if not m:
        raise ValueError(f"{task['id']}: physics_hz {hz}: the lab stage's PhysicsScene authors no timeStepsPerSecond")
    if int(m.group(2)) == int(hz):
        return phys
    return phys[:m.start(2)] + str(int(hz)) + phys[m.end(2):]


def stage_text(task: dict, setting: Path, kit: dict, lab_repo: Path) -> str:
    cld, phys = lab_parts(lab_repo)
    phys = task_rate(task, phys)
    lay = kit["layout"]
    bench = task.get("bench") or {}
    bx, by = (bench.get("at") or [0.0, 0.0])[:2]
    yaw = float(bench.get("yaw_deg") or 0.0)
    cell = (Path(lab_repo) / CELL).resolve()
    # task.json "finger_pads": the cell's finger_pads variant ("compliant" = PhysX compliant-contact pads, physical-ai-lab
    # robots/openyam_cell.usda, robots/docs/contact.md; absent = the cell's default). Absent: the stage text is unchanged.
    pads = task.get("finger_pads")
    pads_line = f'\n            string finger_pads = "{pads}"' if pads else ""
    # task.json "actuators" (D103, lineage-10 world key beside finger_pads): the cell's actuators variant ("recorded" =
    # each arm drive's maxForce = the real motor's recorded torque ceiling, bounding drive + feed-forward through PhysX's
    # drive envelope: physical-ai-lab b36dd39+ robots/openyam_cell.usda + lab_autonomy/actuators.py + robots/docs/
    # actuators.md; absent = the cell's default, "ideal"). Absent: the stage text is unchanged. A lab pin whose cell has
    # no such variant (USD would ignore the selection without a word) or only the first build (68cf311, no envelope) is
    # refused.
    act = task.get("actuators")
    if act and act not in ("ideal", "recorded"):
        raise ValueError(f"{task['id']}: actuators = {act!r}: the cell's variants are ideal | recorded")
    if act and not all(s in cell.read_text() for s in ('variantSet "actuators"', "PhysxDrivePerformanceEnvelopeAPI")):
        raise ValueError(f"{task['id']}: actuators = {act!r} needs a lab pin whose robots/openyam_cell.usda has the "
                         f"actuators variant set with the drive envelope (physical-ai-lab b36dd39 or later)")
    pads_line = (f'\n            string actuators = "{act}"' if act else "") + pads_line
    # task.json "pad_pairs" (lineage 12, l12-world/padmu.md part 5): {class: [item, ...]} = the items whose finger-pad
    # pair is the class's sourced value (tasks.kit.padpairs; the cell's pad_pairs variant + collision groups, physical-ai-
    # lab world-l12-padmu). Absent: the stage text is unchanged.
    from .padpairs import bench_overs, bench_variant_line   # noqa: PLC0415
    pads_line += bench_variant_line(task, cell)
    pp_overs = bench_overs(task, cell)
    props = []
    jov = {}
    if lay.get("joints"):   # D99 family 3: a condition's joint drive changes (tasks.kit.articulated); none = as before
        from .articulated import joint_overs   # noqa: PLC0415
        jov = joint_overs(task, lay["joints"])
    era2 = {}
    if task.get("particles") or task.get("deformables"):   # D99 families 2 / 4: /World/Era2 objects' poses this seed
        from .particles import era2_names   # noqa: PLC0415
        era2 = era2_names(task)
    for name, it in sorted(lay.get("items", {}).items()):
        if name in era2:
            continue
        if it.get("absent"):
            props.append(f'        over "{name}" (\n            active = false\n        )\n        {{\n        }}\n')
            continue
        x, y, z = it["at"]
        w, qx, qy, qz = it["orient"]
        props.append(f'        over "{name}"\n        {{\n'
                     f'            quatf xformOp:orient = ({w}, {qx}, {qy}, {qz})\n'
                     f'            double3 xformOp:translate = ({x}, {y}, {z})\n'
                     f'            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]\n'
                     + jov.get(name, "") + '        }\n')
    lights = []
    st = setting.read_text()
    if kit.get("colour") is not None:   # lineage 12+ (exam tasks_kit.colour): the world of decoded Orb colours; a setting
        from .colour import MARK_VALUE, text_is_linear   # noqa: PLC0415  layer without the stamp is refused, never run
        if kit["colour"] != MARK_VALUE or not text_is_linear(st):
            raise ValueError(f"{task['id']}: params.kit.colour {kit['colour']!r} but {setting} is not a decoded layer "
                             f"(python3 -m tasks.kit.colourfix {task['id']})")
    cld, var = _level4_root(task, cld, st, kit.get("seed", 0))
    if int(task.get("dressing_level") or 1) == 8:   # D99 note 20: the camera's response is the sensor's (linear tone
        from .realism import level8   # noqa: PLC0415  operator instead of lab-world's ACES); levels 1-7 unchanged
        cld = level8.apply_root(cld)
    if task.get("particles"):   # D99 family 2: a liquid asks the lab server for its canaried surface look (render only)
        from .particles import look_layer_data   # noqa: PLC0415
        lk = look_layer_data(task)
        if lk:
            i = cld.index("{")
            cld = cld[:i + 1] + "\n        string \"exowatt:era2_look\" = " + json.dumps(lk) + cld[i + 1:]
    if task.get("resqueeze"):   # D99 note 17, lineage-10 world key beside finger_pads: the lab executor's re-squeeze fix
        i = cld.index("{")      # (physical-ai-lab 8f26a40 lab_autonomy.executor.stage_resqueeze); absent = unchanged
        cld = cld[:i + 1] + '\n        string "exowatt:resqueeze" = "1"' + cld[i + 1:]
    for name, ov in sorted((lay.get("lights") or {}).items()):
        body = list(var.pop(name, []))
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
    for name, body in sorted(var.items()):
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
        variants = {{{pads_line}
            string lift_height = "max"
        }}
    )
    {{
        float xformOp:rotateZ = {yaw}
        double3 xformOp:translate = ({bx}, {by}, 0)
        uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:rotateZ"]{pp_overs}
    }}

    over "Props"
    {{
{''.join(props)}    }}

    over "Lights"
    {{
{''.join(lights)}    }}
{_era2_overs(era2, lay)}}}
"""


def _era2_overs(era2: set, lay: dict) -> str:
    """The /World/Era2 objects (particle fills, cloths, cables: tasks.kit.particles / tasks.kit.deformable) at this
    seed's layout poses; an absent one inactive. Empty for every other task (the stage text unchanged)."""
    if not era2:
        return ""
    out = []
    for name in sorted(era2):
        it = (lay.get("items") or {}).get(name)
        if it is None:
            continue
        if it.get("absent"):
            out.append(f'        over "{name}" (\n            active = false\n        )\n        {{\n        }}\n')
            continue
        x, y, z = it["at"]
        w, qx, qy, qz = it["orient"]
        out.append(f'        over "{name}"\n        {{\n'
                   f'            quatf xformOp:orient = ({w}, {qx}, {qy}, {qz})\n'
                   f'            double3 xformOp:translate = ({x}, {y}, {z})\n'
                   f'            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:orient"]\n        }}\n')
    return "\n    over \"Era2\"\n    {\n" + "".join(out) + "    }\n"


def write_stage(task: dict, task_dir: Path, kit: dict, out_dir: Path, lab_repo: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cond = kit["condition"].replace(":", "_")
    p = out_dir / f"{task['id']}_{cond}_s{kit['seed']}.usda"
    p.write_text(stage_text(task, Path(task_dir) / "isaac" / "setting.usda", kit, lab_repo))
    (out_dir / f"{p.stem}.layout.json").write_text(json.dumps(kit["layout"], indent=1))
    return p
