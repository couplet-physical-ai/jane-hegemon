"""Lab dressing (leak R3, lineage 4+, D48): a visual-only USD layer over the P4a lab stage, so the materials lab reads
as a lived-in lab and not as a clean model of one.

D45 showed that the render cues Jane names are in the scene (flat, unworn surfaces; primitive-looking props; an empty
surround), not in the camera. A dressing is a jane-hegemon-owned layer, `layers/<name>/dressing.usda` plus its
textures, sublayered (strongest) over the episode's own stage when the episode's server starts. It only:

- re-materials visual prims (render materials, textures), never a collider, a physics material, a mass or a joint;
- hides a visual prim only where it puts a visual of exactly the same shape in its place (so depth is unchanged);
- adds render-only prims (no physics schema of any kind) outside the robots' reach and outside every camera's
  task-critical view (dish, ball, boat, furnace mouth, grippers);
- never touches a robot, a light the episode or a condition sets, the cameras or their exposure.

`check.py` proves it on the composed stage (every physics prim byte-identical, nothing added with a physics schema).

The layer id is `<name>-<sha8>`, sha8 over the layer's files (relative path + bytes), so an exam names exactly one
layer's bytes. An unknown name or a sha mismatch fails closed (`layer_dir`).

    from veil import dressing as VD
    VD.layer_id("p4a")                    # -> "p4a-1a2b3c4d" (the committed layer's id)
    VD.layer_dir("p4a-1a2b3c4d")          # -> Path(.../layers/p4a), checked
    VD.wrap(stage, "p4a-1a2b3c4d", out)   # -> the episode's dressed stage (a root that sublayers dressing + stage)
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAYERS = HERE / "layers"
LAYER_FILE = "dressing.usda"
ID_RE = re.compile(r"^([a-z0-9][a-z0-9_]*)-([0-9a-f]{8})$")


def layer_files(d: Path) -> list[Path]:
    """Every file of a layer dir that is part of its identity (sorted; caches and notes excluded)."""
    d = Path(d)
    return sorted(p for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
                  and p.name not in ("README.md",))


def layer_sha(d: Path) -> str:
    h = hashlib.sha256()
    for p in layer_files(d):
        h.update(p.relative_to(d).as_posix().encode() + b"\0")
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()[:8]


def layer_id(name: str, base: Path = LAYERS) -> str:
    d = Path(base) / name
    if not (d / LAYER_FILE).is_file():
        raise ValueError(f"no dressing layer {name!r} under {base}")
    return f"{name}-{layer_sha(d)}"


def layer_dir(lid: str, base: Path = LAYERS) -> Path:
    """The checked layer dir of an id; ValueError when the id is malformed, the layer is missing, or its bytes are not
    the ones the id names (fail closed: an exam never runs a different dressing than the one it froze)."""
    m = ID_RE.match(str(lid or ""))
    if not m:
        raise ValueError(f"lab dressing id {lid!r}: want <name>-<sha8>")
    d = Path(base) / m.group(1)
    if not (d / LAYER_FILE).is_file():
        raise ValueError(f"lab dressing {lid!r}: no layer {m.group(1)!r}")
    have = layer_sha(d)
    if have != m.group(2):
        raise ValueError(f"lab dressing {lid!r}: the layer's files hash to {have}")
    return d


def _block(text: str, start: int) -> str:
    """The balanced (...), [...] or {...} group that starts at text[start] (quotes respected)."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    open_, close = text[start], pairs[text[start]]
    depth, q, i = 0, None, start
    while i < len(text):
        c = text[i]
        if q:
            if c == "\\":
                i += 2
                continue
            if c == q:
                q = None
        elif c in "\"'":
            q = c
        elif c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    raise ValueError("unbalanced")


def _entries(body: str) -> list[str]:
    """Top-level entries of a usda metadata block body: one per line at depth 0, a dictionary / list / triple-quoted
    string spanning lines kept with its entry."""
    out, cur, depth, i, n = [], [], 0, 0, len(body)
    while i < n:
        if body.startswith('"""', i):
            k = body.index('"""', i + 3) + 3
            cur.append(body[i:k])
            i = k
            continue
        c = body[i]
        if c in "\"'":
            k = i + 1
            while k < n and body[k] != c:
                k += 2 if body[k] == "\\" else 1
            cur.append(body[i:k + 1])
            i = k + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == "\n" and depth == 0:
            s = "".join(cur)
            if s.strip():
                out.append(s.rstrip())
            cur = []
        else:
            cur.append(c)
        i += 1
    s = "".join(cur)
    if s.strip():
        out.append(s.rstrip())
    return out


def root_metadata(stage_text: str) -> list[str]:
    """The root layer's metadata entries (the header between its parentheses) without `subLayers` and `doc`: the
    wrapper keeps everything the episode's root says about the stage (customLayerData = the cameras' exposure and render
    settings, defaultPrim, units, up axis, time codes) and only changes what it sublayers."""
    t = stage_text
    if not t.startswith("#usda"):
        raise ValueError("not a usda text layer")
    i = t.index("\n") + 1
    while i < len(t) and t[i] in " \t\r\n":
        i += 1
    if i >= len(t) or t[i] != "(":
        return []
    body = _block(t, i)[1:-1]
    return [e for e in _entries(body) if not re.match(r"\s*(subLayers|doc)\s*=", e)]


def wrap_text(base_stage: Path, layer: Path) -> str:
    """The dressed episode stage: a root layer that keeps the episode root's metadata and sublayers the dressing
    (strongest) over the episode stage itself."""
    base_stage, layer = Path(base_stage).resolve(), Path(layer).resolve()
    meta = "".join(e + "\n" for e in root_metadata(base_stage.read_text()))
    return ("#usda 1.0\n(\n" + meta +
            f'    doc = "dressed episode stage (veil.dressing): {layer.parent.name} over {base_stage.name}"\n'
            f"    subLayers = [\n        @{layer}@,\n        @{base_stage}@\n    ]\n)\n")


def wrap(stage: str | Path, lid: str, out_dir: Path, repo: Path | None = None, tag: str = "") -> Path:
    """Write the dressed stage for an episode stage (absolute, or relative to the lab repo `repo`) into out_dir and
    return its absolute path."""
    d = layer_dir(lid)
    s = Path(stage)
    if not s.is_absolute():
        if repo is None:
            raise ValueError("a relative stage needs the lab repo")
        s = Path(repo) / s
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"dressed_{tag + '_' if tag else ''}{s.stem}.usda"
    p.write_text(wrap_text(s, d / LAYER_FILE))
    return p.resolve()
