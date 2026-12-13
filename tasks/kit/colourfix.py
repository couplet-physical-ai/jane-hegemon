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
         6: ["build", "level3", "level6"]}


def setting_path(td: Path) -> Path:
    return Path(td) / "isaac" / "setting.usda"


def in_scope(task: dict) -> bool:
    """A task the colour fix is applied to with the world change: every task that can enter an exam (pool ready,
    pending or prototype; an Era-2 task without a pool; a trial-arm variant, which shares its base task's layers).
    Dropped tasks and the pool-less Era-1 batch (in no exam since lineage 9) keep their layers; re-admitting one needs
    this tool first (the conformance row `kit_colour` refuses an exam task whose layer is not decoded). Devbox build
    tool: it reads task.json fields the box bundle drops (pool), never runs on a box."""
    pool = task.get("pool")
    return (pool in ("ready", "pending", "prototype") or (pool is None and task.get("family") is not None)
            or bool(task.get("variant_of")))   # a trial arm shares its base task's layers


def scope_tids(root: Path) -> list[str]:
    out = []
    for p in sorted(q for g in ("T[0-9][0-9][0-9]", "T[0-9][0-9][0-9][0-9]") for q in Path(root).glob(g)):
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


def built_as(td: Path) -> str:
    """The task id the realism layers were built under: a re-id (D127: a package under a new id) keeps
    its parent's layers, whose seeds and docs come from the parent's id. Read from the level-2 layer's doc."""
    p = Path(td) / "isaac" / "realism.usda"
    if p.exists():
        import re   # noqa: PLC0415
        m = re.search(r'doc = "(T\d{3,4}) kit realism level 2', p.read_text()[:2000])
        if m:
            return m.group(1)
    return Path(td).name


def _run_chain(tid: str, root: Path, mods: list[str], timeout: int) -> None:
    for mod in mods:
        p = subprocess.run(["timeout", str(timeout), ORB_PYTHON, "-m", f"tasks.kit.realism.{mod}", tid,
                            "--tasks-root", str(root)], cwd=ROOT.parent, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=timeout + 30)
        if p.returncode != 0:
            raise SystemExit(f"{tid}: tasks.kit.realism.{mod} rc={p.returncode}: {(p.stderr or p.stdout)[-1500:]}")


def _rebuild_as(td: Path, parent: str, mods: list[str], timeout: int) -> None:
    """A re-id's chain, built under its parent's id in a scratch root (kit linked in) and copied back: the realism
    files, and from task.json only the realism pins (scene_sha256 realism*); anything else differing is refused."""
    import shutil   # noqa: PLC0415
    import tempfile   # noqa: PLC0415

    td = Path(td)
    with tempfile.TemporaryDirectory(prefix="colourfix-") as d:
        root = Path(d)
        (root / "kit").symlink_to(ROOT / "kit")
        shutil.copytree(td, root / parent, symlinks=True)
        tj = root / parent / "task.json"
        s = tj.read_text()
        tj.write_text(s.replace(f'"id": "{td.name}"', f'"id": "{parent}"', 1))
        _run_chain(parent, root, mods, timeout)
        new = json.loads(tj.read_text())
        old = json.loads((td / "task.json").read_text())
        new["id"] = old["id"]
        strip = lambda t: {**t, "scene_sha256": {k: v for k, v in (t.get("scene_sha256") or {}).items()   # noqa: E731
                                                 if not k.startswith("realism")}}
        if strip(new) != strip(old):
            raise SystemExit(f"{td.name}: built as {parent}, task.json changed beyond the realism pins")
        for f in sorted((root / parent / "isaac").iterdir()):
            if f.name.startswith("realism"):
                dst = td / "isaac" / f.name
                if f.is_dir():
                    if dst.exists():
                        shutil.rmtree(dst)
                    shutil.copytree(f, dst)
                else:
                    shutil.copy2(f, dst)
        s = (td / "task.json").read_text()
        for k, v in (new.get("scene_sha256") or {}).items():
            o = (old.get("scene_sha256") or {}).get(k)
            if k.startswith("realism") and o and o != v:
                s = s.replace(f'"{k}": "{o}"', f'"{k}": "{v}"', 1)
        (td / "task.json").write_text(s)


SHARED = ("setting.usda", "realism.usda", "realism", "realism3.usda", "realism3", "realism4.usda")
SHARED_PINS = ("isaac", "realism", "realism_maps", "realism3", "realism4")


def _variant_parent(td: Path) -> str | None:
    """A trial-arm variant (task.json `variant_of`) whose level-2 layer was built as its base task: it carries the base
    task's setting and realism files byte for byte (tasks/kit/tests/test_level6.py), so it takes the base task's
    corrected files, never a rebuild of its own."""
    t = json.loads((Path(td) / "task.json").read_text())
    p = t.get("variant_of")
    return p if p and built_as(td) == p else None


def copy_from_parent(td: Path, parent: str, timeout: int = 900) -> list[str]:
    """The variant's shared files and pins from its (already corrected) base task, then its own levels above them
    (level 5 / 6: built under its own id, as their builders do for a variant). -> the levels rebuilt here."""
    import shutil   # noqa: PLC0415

    td = Path(td)
    pd = td.parent / parent
    if needs_fix(pd):
        raise SystemExit(f"{td.name}: variant of {parent}, whose setting layer is not corrected yet (fix {parent} first)")
    for name in SHARED:
        src, dst = pd / "isaac" / name, td / "isaac" / name
        if not dst.exists():
            continue
        if src.is_dir():
            shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    pt = json.loads((pd / "task.json").read_text()).get("scene_sha256") or {}
    s = (td / "task.json").read_text()
    own = json.loads(s).get("scene_sha256") or {}
    for k in SHARED_PINS:
        if own.get(k) and pt.get(k) and own[k] != pt[k]:
            s = s.replace(f'"{k}": "{own[k]}"', f'"{k}": "{pt[k]}"', 1)
    (td / "task.json").write_text(s)
    lvl = int(json.loads(s).get("dressing_level") or 1)
    own_mods = [m for m in chain(json.loads(s)) if m in ("level5", "level6")] if lvl >= 5 else []
    _run_chain(td.name, td.parent, own_mods, timeout)
    return own_mods


def rebuild_realism(td: Path, timeout: int = 900) -> list[str]:
    """Rebuild the task's realism levels on its (corrected) setting layer, under the id they were built with (a
    re-id: its parent's). Refuses when a level's dressing key or the level-2 maps change: the kit code moved since the
    task was built, so a rebuild would carry that drift too."""
    task = json.loads((Path(td) / "task.json").read_text())
    before = _keys(td)
    mods = chain(task)
    parent = built_as(td)
    if mods and parent != Path(td).name:
        _rebuild_as(Path(td), parent, mods, timeout)
    elif mods:
        _run_chain(Path(td).name, Path(td).parent, mods, timeout)
    done = list(mods)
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
        parent = _variant_parent(td)
        if parent:   # a trial arm: its base task's corrected files and pins, then its own level 5 / 6
            rep = {"variant_of": parent, "realism": [] if a.no_realism else copy_from_parent(td, parent)}
            rep["stamped"] = not needs_fix(td)
            print(t, json.dumps(rep))
            continue
        rep = fix_setting(td)
        if not a.no_realism:     # deterministic: a re-run on a corrected layer rebuilds the same bytes
            rep["realism"] = rebuild_realism(td)
        print(t, json.dumps(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
