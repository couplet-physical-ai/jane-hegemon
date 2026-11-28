"""Apply the lineage-12 kit colour fix to tasks already built (tasks/kit/colour.py says what the fault was).

    python3 -m tasks.kit.colourfix --check [TID ...]          which tasks' setting layers are not corrected yet (no pxr)
    python3 -m tasks.kit.colourfix TID [TID ...] [--no-realism] decode, re-pin, rebuild the task's realism levels

A world change: run it only for the lineage that adopts it (at the L11 -> L12 boundary, never mid-lineage). Per task:
1. isaac/setting.usda: every Orb colour look's diffuseColor (and the texture scale made from it) decoded to linear by
   the same function tasks.kit.build now runs while it builds (`build.linear_looks`), the layer stamped
   `exowatt:colour_space = "linear"`. Nothing else in the layer changes: this is exactly what a fresh
   `python3 -m tasks.kit.build <TID>` writes (tasks/kit/tests/test_colour.py proves the two agree), without re-running
   Orb (a rebuild would also pull in any unrelated drift of the Orb source since the task was built).
2. task.json scene_sha256.isaac re-pinned (only that value changes in the file).
3. The task's realism levels rebuilt in order on the corrected colours (level 2 `tasks.kit.realism.build`, 3, 4, 6),
   each pinning its own sha in task.json, as their own commands do. Levels 5, 7 and 8 are refused (no public task
   uses them; their chains need their own check).
A layer already stamped is left as it is (never decoded twice); its realism levels are rebuilt again (the same bytes:
the builds are deterministic), so an interrupted run is finished by running it again. Runs under the Orb venv (pxr).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from . import colour as COL

ROOT = Path(__file__).resolve().parents[1]           # tasks/
ORB_PYTHON = os.environ.get("ORB_PYTHON", "/data/jane-hegemon/orbsrc/orb-venv/bin/python")
CHAIN = {1: [], 2: ["build"], 3: ["build", "level3"], 4: ["build", "level3", "level4"],
         6: ["build", "level3", "level4", "level6"]}


def setting_path(td: Path) -> Path:
    return Path(td) / "isaac" / "setting.usda"


def in_scope(task: dict) -> bool:
    """A task the colour fix is applied to with the world change: every task that can enter an exam (pool ready,
    pending or prototype; an Era-2 task without a pool). Dropped tasks and the pool-less Era-1 batch (T301-T308,
    T590, T591: in no exam since lineage 9) keep their layers; re-admitting one needs this tool first (the
    conformance row `kit_colour` refuses an exam task whose layer is not decoded)."""
    pool = task.get("pool")
    return pool in ("ready", "pending", "prototype") or (pool is None and task.get("family") is not None)


def scope_tids(root: Path) -> list[str]:
    out = []
    for p in sorted(Path(root).glob("T[0-9][0-9][0-9]")):
        if setting_path(p).exists() and (p / "task.json").exists() and in_scope(json.loads((p / "task.json").read_text())):
            out.append(p.name)
    return out


def needs_fix(td: Path) -> bool:
    p = setting_path(td)
    return p.exists() and not COL.text_is_linear(p.read_text())


def fix_setting(td: Path) -> dict:
    """Decode one task's setting layer in place and re-pin task.json scene_sha256.isaac. -> {looks, old, new}."""
    from pxr import Sdf, Usd

    from .build import linear_looks

    p = setting_path(td)
    old = hashlib.sha256(p.read_bytes()).hexdigest()
    if COL.text_is_linear(p.read_text()):
        return {"looks": 0, "old": old, "new": old, "already": True}
    lay = Sdf.Layer.FindOrOpen(str(p))
    stage = Usd.Stage.Open(lay)
    n = linear_looks(stage)
    cld = dict(lay.customLayerData)
    cld[COL.MARK_KEY] = COL.MARK_VALUE
    lay.customLayerData = cld
    txt = lay.ExportToString()
    p.write_text(txt)
    new = hashlib.sha256(p.read_bytes()).hexdigest()
    tj = Path(td) / "task.json"
    s = tj.read_text()
    pin = ((json.loads(s).get("scene_sha256") or {}).get("isaac"))
    if pin == old:
        tj.write_text(s.replace(f'"isaac": "{old}"', f'"isaac": "{new}"', 1))
    return {"looks": n, "old": old, "new": new, "pinned": pin == old}


def chain(task: dict) -> list[str]:
    lvl = int(task.get("dressing_level") or 1)
    if lvl not in CHAIN:
        raise SystemExit(f"{task.get('id')}: dressing_level {lvl}: no colour-fix chain (levels {sorted(CHAIN)})")
    return CHAIN[lvl]


def _keys(td: Path) -> dict:
    t = json.loads((Path(td) / "task.json").read_text())
    r = t.get("realism") or {}
    sh = t.get("scene_sha256") or {}
    return {**{k: v for k, v in r.items() if k.endswith("_key")}, "realism_maps": sh.get("realism_maps")}


def rebuild_realism(td: Path, timeout: int = 900) -> list[str]:
    """Rebuild the task's realism levels on its (corrected) setting layer. Refuses when a level's dressing key or the
    level-2 maps change: the kit code moved since the task was built, so a rebuild would carry that drift too."""
    task = json.loads((Path(td) / "task.json").read_text())
    before = _keys(td)
    done = []
    for mod in chain(task):
        p = subprocess.run(["timeout", str(timeout), ORB_PYTHON, "-m", f"tasks.kit.realism.{mod}", Path(td).name,
                            "--tasks-root", str(Path(td).parent)], cwd=ROOT.parent, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=timeout + 30)
        if p.returncode != 0:
            raise SystemExit(f"{Path(td).name}: tasks.kit.realism.{mod} rc={p.returncode}: {(p.stderr or p.stdout)[-1500:]}")
        done.append(mod)
    after = _keys(td)
    if after != before:
        raise SystemExit(f"{Path(td).name}: realism keys / maps changed by the rebuild {before} -> {after}: kit drift, "
                         f"not only the colour (look at it before using this task)")
    return done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tids", nargs="*")
    ap.add_argument("--check", action="store_true", help="list tasks whose setting layer is not corrected (exit 1 if any)")
    ap.add_argument("--tasks-root", default=str(ROOT))
    ap.add_argument("--no-realism", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.tasks_root)
    tids = a.tids or scope_tids(root)
    if a.check:
        bad = [t for t in tids if needs_fix(root / t)]
        print(json.dumps({"checked": len(tids), "not_linear": bad}))
        return 1 if bad else 0
    try:
        import pxr  # noqa: F401
    except ImportError:
        if os.path.exists(ORB_PYTHON) and os.path.realpath(sys.executable) != os.path.realpath(ORB_PYTHON):
            os.execv(ORB_PYTHON, [ORB_PYTHON, "-m", "tasks.kit.colourfix", *(argv or sys.argv[1:])])
        raise
    for t in tids:
        td = root / t
        rep = fix_setting(td)
        if not a.no_realism:     # deterministic: a re-run on a corrected layer rebuilds the same bytes
            rep["realism"] = rebuild_realism(td)
        print(t, json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
