"""The Veil for code Jane reads at night: her current library (runnable, comments and docstrings stripped) and API
references for the building blocks her reflexes are written from.

    copy_library(pkg_dir, writer, rel="lib")        -> the library package as Jane edits it (lib/library, lib/models)
    write_references(lab_root, writer, rel="reference")  -> reference/*.md (signatures + veiled docstrings)

Rules (night/VEIL_DEBT.md): never rename anything the library must call on the robot (learning.novel.crystal,
learning.novel.judges, lab_autonomy.*); string literals change only where a fixed table below says the change is
behaviour-free; whatever vocabulary is left in code is recorded as debt by the writer.
"""
from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

from veil.code import api_reference, self_attributes, strip_source
from veil.logs import VeilWriter

# behaviour-free rewrites of the library's own string literals and imports (reading copy only)
LIB_REWRITES = [
    (re.compile(r"\bfrom learning\.novel\.library import\b"), "from library import"),
    (re.compile(r"\blearning\.novel\.library\."), "library."),
    (re.compile(r'"enumerated grasp seeds"'), '"enumerated grasp starts"'),    # a note text (r1)
    (re.compile(r'\{"variant": v,'), '{"plan": v,'),                        # a log key of the reflex record (r1)
    (re.compile(r"Path\(__file__\)\.resolve\(\)\.parents\[3\]"), 'Path("/opt/lab")'),  # test_r1: the lab tree
    (re.compile(r', "withheld_fired": \[\]\}'), "}"),                       # test_r1: a key r1 never reads
]
_WITHHELD_IN_STRING = re.compile(r"withheld:", re.IGNORECASE)


def _scrub_test_strings(src: str) -> str:
    """In test files only: drop the 'withheld:' marker from string literals (test inputs; the ids stay)."""
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.STRING and _WITHHELD_IN_STRING.search(tok.string):
            tok = tok._replace(string=_WITHHELD_IN_STRING.sub("", tok.string))
        out.append(tok)
    return tokenize.untokenize(out)


def veil_python(src: str, is_test: bool) -> str:
    s = strip_source(src)
    for pat, rep in LIB_REWRITES:
        s = pat.sub(rep, s)
    if is_test:
        s = _scrub_test_strings(s)
    compile(s, "<veiled>", "exec")
    return s


def copy_library(pkg: Path, w: VeilWriter, rel: str = "lib") -> dict:
    """Library package {library/*.py, models/*} -> <workspace>/<rel>/ as Jane's working copy."""
    pkg = Path(pkg)
    out = {"py": [], "models": [], "skipped": []}
    for p in sorted((pkg / "library").glob("*.py")):
        text = veil_python(p.read_text(), is_test=p.name.startswith("test_"))
        w.text(f"{rel}/library/{p.name}", text, code=True)
        out["py"].append(p.name)
    if not (pkg / "library" / "__init__.py").exists():
        w.text(f"{rel}/library/__init__.py", "")
    md = pkg / "models"
    if md.is_dir():
        for p in sorted(x for x in md.rglob("*") if x.is_file()):
            r = p.relative_to(md).as_posix()
            if p.suffix == ".json":
                import json
                try:
                    w.json(f"{rel}/models/{r}", json.loads(p.read_text()), indent=None)
                    out["models"].append(r)
                    continue
                except ValueError:
                    pass
            if p.suffix in (".txt", ".md"):
                w.text(f"{rel}/models/{r}", p.read_text(errors="replace"))
                out["models"].append(r)
            elif p.suffix in (".pt", ".pth", ".npz", ".npy", ".onnx", ".bin"):
                dst = w._path(f"{rel}/models/{r}")
                if dst is not None:
                    dst.write_bytes(p.read_bytes())
                    w.written += 1
                    out["models"].append(r)
            else:
                out["skipped"].append(r)
    return out


# ---------------------------------------------------------------------------------------------------- references
LIBRARY_INTRO = """The base class every library subclasses. `make(sup)` returns an instance; the robot calls these methods
and uses an answer only when it carries `confident: True` (or when nobody else can be asked).

What a recovery routine gets: `run(sup, ex)` with `sup` = the robot's supervisor object and `ex` = the robot's
executor. Useful on `sup`: `sup.stask` (the routine instance, a `Transfer` for P4a: see robot-primitives.md),
`sup.bench` (the robot: `sup.bench.refresh()` gives each arm's joint state `.q`), `sup.task` (the procedure code),
`sup.ccfg` (this library's settings), `sup.wide` (the look-wider filter), `sup.attempts` (this order's attempts so
far), `sup._frames()` / `sup._sensors()` (the three cameras and the sensor block, as the questions get them).
On `ex`: `ex.t` (the robot clock, s) and `ex.settle(seconds)` (hold still)."""

CHECKERS_INTRO = """Small image checkers the fast layer runs: a frozen ImageNet ResNet-18 backbone on the pole camera with a
logistic head (`HandJudge`, the hand checker the current library uses), and a tiny three-camera network
(`MonitorJudge`). `train_hand` fits a head from the shift-log rows (`shiftlogs/calls.jsonl` has the `dir` + `log`
layout `load_rows` reads; rows answered by Jev have `src` "l2"). The backbone weights are on the image already."""

PRIMITIVES_INTRO = """The routine's building blocks recovery code is written from (P4a: the white ball from the dish into
the alumina boat). Library code may call these, read the routine's notes (`stask.events`), and change parameters on
the routine instance for the next attempt; it never edits the robot model or adds limits."""

REFS = [
    ("library-api.md", "learning/novel/crystal.py", "learning.novel.crystal", ["Library", "load_library"],
     "The library interface", LIBRARY_INTRO, None),
    ("checkers.md", "learning/novel/judges.py", "learning.novel.judges",
     ["HandJudge", "MonitorJudge", "r18", "r18_prep", "train_hand", "load_rows", "sens_vec", "prep", "decisions"],
     "Checkers", CHECKERS_INTRO, None),
    ("robot-primitives.md", "robots/lab_autonomy/transfer.py", "lab_autonomy.transfer",
     ["Station", "Scene", "Transfer.observe_top", "Transfer.look_with_wrist", "Transfer.grasp_candidates",
      "Transfer.pick", "Transfer.place", "Transfer.place_plan", "Transfer.verify", "Transfer.park",
      "Transfer.plan_and_go", "Transfer.linear", "Transfer.choose_arm", "Transfer.note", "Transfer.read_fresh",
      "Transfer.finger_top", "Transfer.holding", "Transfer.put_back", "Transfer.tcp_for_cam_look", "Transfer.caption"],
     "Robot primitives: the transfer routine", PRIMITIVES_INTRO, ("Transfer", "__init__")),
    ("perception.md", "robots/lab_autonomy/perception.py", "lab_autonomy.perception",
     ["deproject", "merge_points", "Plane", "fit_plane", "SphereDetection", "detect_spheres", "HeightMap", "height_map",
      "fixture_interior", "find_place_spots", "detect_sphere_rgb", "detect_spheres_rgb", "project"],
     "Robot primitives: perception", "Depth and colour perception on the robot's cameras.", None),
    ("back-off.md", "robots/lab_autonomy/resume.py", "lab_autonomy.resume", ["back_off"],
     "Robot primitives: back-off", "The back-off every retry starts from (grippers open, up, park).", None),
]


def write_references(lab_root: Path, w: VeilWriter, rel: str = "reference") -> dict:
    """API references from the runtime modules (signatures + veiled docstrings). -> stats per file."""
    stats = {}
    for fname, src_rel, module, names, title, intro, attrs in REFS:
        src = (Path(lab_root) / src_rel).read_text()
        attributes = None
        if attrs:
            attributes = {attrs[0]: self_attributes(src, attrs[0], attrs[1])}
        md, st = api_reference(src, module, names, title=title, intro=intro, attributes=attributes)
        w.text(f"{rel}/{fname}", md)
        stats[fname] = st
    return stats
