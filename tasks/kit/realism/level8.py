"""Kit realism, dressing level 8: level 7 seen through the sensor's own response (era2-render, D99 note 20).

Level 8 adds no USD layer and changes nothing in the scene: it is level 7 (its realism7 and realism4 layers, both still
pinned) with one render setting in the episode root's renderSettings, the camera's response curve:

    rtx:post:tonemap:op  6 (Kit's ACES filmic operator, lab-world's setting)  ->  1 (linear)

Why (measured, lineages/lineage-10/render.md). lab-world tone-maps every camera with ACES: middle grey is lifted
about 0.6 stop and highlights roll off (scene-linear 1.0 -> 8-bit 233, 2.0 -> 247, 7 -> 255), so almost nothing ever
clips. A CMOS sensor (the cameras' Sony IMX678, 12-bit linear ADC) is linear up to saturation and clips there; the
camera's processing curve (sRGB, true black, hard white) is applied afterwards by the camera model
(veil/camera3.py, exam key veil.camera_model). On real footage of the same arm pair and camera kit (another room, not
our cell) clipped pixels per near-white pixel are 0.41-0.67 in the top view; ACES renders through the camera model
give 0.15-0.25. With op 1 the frame is the exposed scene-linear light clipped at 1 and sRGB-encoded (checked on the
lab's P4a stage: equal to sRGB(clip(HdrColor)) within 0.8 DN). Exposure (ISO, f-number, shutter), white point,
light transport, lights, materials and physics are untouched; the render costs the same.

The P4a cells (lab stages, not kit tasks) take the same look from the lab server: `LAB_RENDER_LOOK=sensor-linear-v1`
in params.server.env (physical-ai-lab a74bcfb+, robots/lab_autonomy/render_look.py: {"/rtx/post/tonemap/op": 1}).
RENDER below and that look are the same setting (scripts/tests and tasks/kit/tests check the text).

A task selects level 8 with `python3 -m tasks.kit.realism.level8 <TID> --select` (after level 7 is built and pinned):
task.json `dressing_level: 8`, `realism.l8_key`. `tasks.kit.stage` composes level 7's layers and sets RENDER only when
the episode's kit params carry that key as `dressing` (the exam key `tasks_kit.dressing`); without it a level-8 task
is refused, never run at another level. `--check` proves the composed scene is level 7's, byte for byte, apart from
that one root setting. No exam selects it.

The key is `kit8-<sha8>`: sha256 over this file and level 7's key (which covers levels 3, 4, 7 and their assets).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from . import ROOT

HERE = Path(__file__).resolve().parent
LAB_LOOK = "sensor-linear-v1"                   # the lab server's name for the same setting (P4a cells)
RENDER = {"rtx:post:tonemap:op": 1}             # Kit tone operator 1 = linear (lab-world: 6 = ACES)
LAB_SETTINGS = {"/rtx/post/tonemap/op": 1}      # = RENDER in carb key form (the lab look's dict)


def key() -> str:
    """The level-8 dressing key, `kit8-<sha8>` (an exam's `tasks_kit.dressing` value)."""
    from . import level7  # noqa: PLC0415

    h = hashlib.sha256()
    h.update(b"level8.py")
    h.update(hashlib.sha256((HERE / "level8.py").read_bytes()).digest())
    h.update(level7.key().encode())
    return "kit8-" + h.hexdigest()[:8]


def task_key(task: dict) -> str | None:
    """The dressing key a level-3 to -8 task was built with (the value its cells must carry), else None."""
    if int(task.get("dressing_level") or 1) == 8:
        return (task.get("realism") or {}).get("l8_key")
    from .level7 import task_key as k7   # noqa: PLC0415

    return k7(task)


def render_settings() -> dict:
    return dict(RENDER)


def apply_root(cld: str) -> str:
    """The episode root's customLayerData text with the tone operator set to RENDER's value. The lab root carries
    exactly one `int "rtx:post:tonemap:op" = N` line inside renderSettings; anything else is refused."""
    pat = re.compile(r'(int "rtx:post:tonemap:op" = )(\d+)')
    hits = pat.findall(cld)
    if len(hits) != 1:
        raise ValueError(f"level 8: expected one rtx:post:tonemap:op in the root renderSettings, found {len(hits)}")
    return pat.sub(lambda m: m.group(1) + str(int(RENDER["rtx:post:tonemap:op"])), cld)


def select(tdir: Path) -> dict:
    tj = Path(tdir) / "task.json"
    task = json.loads(tj.read_text())
    if int(task.get("dressing_level") or 1) not in (7, 8) or not (task.get("realism") or {}).get("l7_key"):
        raise SystemExit(f"{task['id']}: level 8 goes over a built level 7 (python3 -m tasks.kit.realism.level7 "
                         f"{task['id']} --select first)")
    task.setdefault("realism", {})["l8_key"] = key()
    task["dressing_level"] = 8
    tj.write_text(json.dumps(task, indent=1, ensure_ascii=False) + "\n")
    return {"tid": task["id"], "key": key(), "l7_key": task["realism"]["l7_key"]}


def check(tdir: Path, lab_repo: Path | None = None) -> dict:
    """Compose the episode stage of the task's first cell at level 7 and at level 8: the texts must differ only in the
    tone-operator value of the root renderSettings (same sublayers, props, lights, physics scene)."""
    import os  # noqa: PLC0415

    from .. import base_episode, load, seed_for  # noqa: PLC0415
    from .. import stage as S  # noqa: PLC0415

    tdir = Path(tdir)
    t = load(tdir)
    if int(t.get("dressing_level") or 1) != 8:
        return {"tid": t["id"], "ok": False, "bad": ["not at dressing level 8"]}
    lab = Path(lab_repo or os.environ.get("LAB_REPO") or Path.home() / "src" / "physical-ai-lab")
    c, p = t["conditions"][0], t["profiles"][0]
    kit = base_episode(tdir, c, p, seed_for(t, c, p, 0))["params"]["kit"]
    setting = tdir / "isaac" / "setting.usda"
    s8 = S.stage_text(t, setting, {**kit, "dressing": t["realism"]["l8_key"]}, lab)
    s7 = S.stage_text({**t, "dressing_level": 7}, setting, {**kit, "dressing": t["realism"]["l7_key"]}, lab)
    l7, l8 = s7.splitlines(), s8.splitlines()
    d8 = [ln for ln in l8 if ln not in l7]
    d7 = [ln for ln in l7 if ln not in l8]
    ok = (len(l7) == len(l8) and len(d8) == 1 and len(d7) == 1 and "rtx:post:tonemap:op" in d8[0]
          and d8[0].strip().endswith("= 1") and "rtx:post:tonemap:op" in d7[0]
          and S.sublayers({**t, "dressing_level": 7}, setting, {"dressing": t["realism"]["l7_key"]})
          == S.sublayers(t, setting, {"dressing": t["realism"]["l8_key"]}))
    return {"tid": t["id"], "ok": ok, "level8_only": d8, "level7_only": d7}


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--select", action="store_true", help="set task.json dressing_level 8 and realism.l8_key")
    ap.add_argument("--check", action="store_true", help="prove the scene is level 7's apart from the tone operator")
    ap.add_argument("--key", action="store_true", help="print the level-8 key and exit")
    a = ap.parse_args(argv)
    if a.key:
        print(key())
        return 0
    rc = 0
    for t in a.tids:
        td = Path(a.tasks_root) / t
        rep = check(td) if a.check else select(td) if a.select else {"tid": t, "key": key()}
        rc |= 0 if rep.get("ok", True) else 1
        print(json.dumps(rep))
    return rc


if __name__ == "__main__":
    sys.exit(main())
