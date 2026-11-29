"""Pad-pair materials (lineage 12, jane-hegemon l12-world/padmu.md part 5): the finger pads' friction against a part
class whose SOURCED elastomer pad-pair range excludes the pads' own value.

The OpenYAM finger pads carry one PhysX material (finger_pad: mu_s 1.0 / mu_k 0.8, combine "max", openyam-bench
specs/openyam.yaml, `confidence: inferred`). PhysX has no per-pair friction table: a contact pair uses one combine mode
(the higher-priority of its two materials' modes, average < min < multiply < max; PxMaterial.h) of the two values, and
the kit's part materials author none (average, tasks/kit/build.py). So every pad pair is max(1.0, part) = 1.0. Lowering
the pad pair for one part class by materials alone is impossible without changing that class's non-pad pairs (part on
table, part on part) or every other part's pad pair: the pair would be a function of (pad material, part value) only,
and the classes' part values overlap (paper / cardboard 0.34-0.90, glass 0.40-0.55, steel 0.30-0.60).

So the lab cell (physical-ai-lab world-l12-padmu, robots/padpairs/openyam_padpairs.usda) carries, per class, a copy of
the 24 finger-pad hulls bound to finger_pad_<class> (the sourced value, combine max) and four collision groups; the copies
are disabled unless the cell's variant pad_pairs = "on". This module opts a task's stage in: when task.json names
`pad_pairs` ({class: [item, ...]}), the stage selects the variant and fills the groups:
  Parts_<class>    += /World/Props/<item>  (the vendor pad hulls are filtered against it: they never touch these items);
  NotParts_<class> += /World minus those items  (the copies are filtered against it: they touch only these items).
No part's material, collider or non-pad pair changes; a task without the key is unchanged (the stage text is identical).

CLASSES: only a class with a SOURCED pad-pair range that excludes 1.0 is here.
  paper: paper, card, cardboard, cartons, kraft, corrugated board. Rubber on cardboard, clean and dry, mu_s 0.5-0.8
         (Engineering ToolBox, "Friction and friction coefficients", web.archive.org capture 2026-10-31) -> mid 0.65;
         mu_k 0.52 = 0.8 x 0.65 (the pad material's own kinetic / static ratio: inferred, no sourced kinetic value).
Not here (1.0 inside a sourced range or no sourced pad-pair range): glass, metals, hard plastics (rubber on solids
1.0-4.0, RoyMech tribology table; rubber on metal 1.0, tribology-abc; soft rubber on glass 1.2-1.6, Roth, Driscoll &
Holt 1942, J. Res. NBS 28:439); PP / PE (no sourced rubber-polyolefin value; "rubber on solids 1.0-4.0" covers them).

CLI (non-sealed packages; Hegemon runs `write` on sealed ones):
  python3 -m tasks.kit.padpairs classify tasks/T932 [...]   # print each dynamic item's class and the words that set it
  python3 -m tasks.kit.padpairs write tasks/T932 [...]      # write task.json "pad_pairs" for the classified items
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CLASSES = {
    "paper": {
        "mu": (0.65, 0.52),
        "range": (0.5, 0.8),
        "source": "Engineering ToolBox, Friction and friction coefficients: rubber / cardboard, clean and dry, 0.5-0.8",
        # the part's material words (the comment block above `part "<name>"` in scene.orb, as the task author wrote it)
        "words": re.compile(r"\b(cardboard|carton|cartons|corrugated|kraft|paperboard|card ?stock|chipboard|"
                            r"paper|card|envelope|notebook|booklet|leaflet|"
                            # folding boxboard as the kit's authors write it (Hegemon's spot-check, 00:59Z Nov 29): "white
                            # printed board", "archival-board box", "a flat buff board box"; never a bare "board" (a board
                            # shear, a circuit board) and never "white board" (a whiteboard)
                            r"(?:printed|archival-?|kraft|chip|fibre|fiber|folding|box) ?board|board (?:box|carton)|"
                            r"mailer)\b", re.I),
        # a retail / shipping box whose own words state NO material ("Box of tea bags", "a small white pastry box"): the
        # kit's boxes are folding board unless a material is named; tagged with the reason "box, no material stated"
        "box": re.compile(r"\b(box|boxed)\b", re.I),
        # words that make a part NOT a paper body even when a paper word appears (a label on a steel part, ...)
        "not": re.compile(r"\b(steel|alumin\w*|metal|chrome|brass|iron|glass|ceramic|polypropylene|polyethylene|"
                          r"plastic|PP|PE|HDPE|LDPE|ABS|PVC|nylon|acrylic|rubber|silicone|foam|wood\w*|ply\w*|"
                          r"tin|zinc|holder|clip(?:board)?|binder|tray|tote|"
                          # a blister (PET / PVC over a card) and a waxed board: no sourced rubber pair (stay at the pad's value)
                          r"blister|wax|waxed|tinplate|cast|melamine|whiteboard)\b", re.I),
    },
}


def _cell_has_padpairs(cell: Path) -> bool:
    pp = cell.parent / "padpairs" / "openyam_padpairs.usda"
    return pp.exists() and 'variantSet "pad_pairs"' in pp.read_text()


def bench_variant_line(task: dict, cell: Path) -> str:
    """The Bench variant selection line for a task with `pad_pairs` on a lab pin whose cell has them (empty
    otherwise). The pad pairs are a property of the WORLD (the lab pin): a lineage pinned to a lab without them runs
    the task exactly as before (its stage text unchanged, byte for byte)."""
    pp = task.get("pad_pairs") or {}
    if not pp:
        return ""
    bad = sorted(set(pp) - set(CLASSES))
    if bad:
        raise ValueError(f"{task['id']}: pad_pairs classes {bad}: the kit knows {sorted(CLASSES)}")
    if not _cell_has_padpairs(Path(cell)):
        return ""
    return '\n            string pad_pairs = "on"'


def bench_overs(task: dict, cell: Path) -> str:
    """The `over "PadPairs"` text inside /World/Bench for a task with `pad_pairs` on a lab pin whose cell has them
    (empty otherwise). An absent item is still listed (an inactive prim is no collider)."""
    pp = task.get("pad_pairs") or {}
    if not pp or not _cell_has_padpairs(Path(cell)):
        return ""
    out = ['\n        over "PadPairs"\n        {']
    for cls in sorted(pp):
        paths = ", ".join(f"</World/Props/{n}>" for n in sorted(pp[cls]))
        out.append(f'            over "Parts_{cls}"\n            {{\n'
                   f'                prepend rel collection:colliders:includes = [{paths}]\n            }}\n'
                   f'            over "NotParts_{cls}"\n            {{\n'
                   f'                prepend rel collection:colliders:includes = </World>\n'
                   f'                prepend rel collection:colliders:excludes = [{paths}]\n            }}')
    out.append("        }")
    return "\n".join(out)


# ------------------------------------------------------------------------------------------------ classification
def _parts_and_items(tdir: Path) -> tuple[dict, dict]:
    """scene.orb: each part's comment block, and each dynamic item (instance id) -> its part."""
    txt = (tdir / "scene.orb").read_text()
    lines = txt.splitlines()
    comments = {}
    for i, line in enumerate(lines):
        m = re.match(r'\s*part\s+"([^"]+)"', line)
        if not m:
            continue
        cm, j = [], i - 1
        while j >= 0 and lines[j].lstrip().startswith("#"):
            cm.insert(0, lines[j].lstrip("# ").strip())
            j -= 1
        comments[m.group(1)] = " ".join(cm)
    items = {}
    for m in re.finditer(r'instance\(part\.([A-Za-z0-9_]+)\s*,\s*id\s*=\s*"([^"]+)"[^)]*body\s*=\s*"dynamic"', txt):
        items[m.group(2)] = m.group(1)
    return comments, items


def _own_sentence(block: str) -> tuple[str, str]:
    """The part's own description in its comment block (a block can carry the setting's words first; the kit writes a
    part as "<Name>: <material and finish>, <size>, <mass> ...": the block's last sentence with a size or a mass): (that sentence without
    its parentheticals, its head = the name plus the first clause after the colon: what the body is, not what it holds)."""
    block = re.sub(r"^-{8,}\s*\w*\s*", "", block.strip())
    sents = [x for x in re.split(r"(?<=[.)])\s+(?=[A-Z])", block) if x.strip()]
    if not sents:
        return "", ""
    dims = [x for x in sents if re.search(r"\d\s*x\s*\d|\d\s*(?:kg|g)\b", x)]   # the description carries its size / mass
    own = re.sub(r"\([^()]*\)", "", (dims or sents)[-1])
    name, _, rest = own.partition(":")
    head = name + ": " + re.split(r"[,;]", rest, maxsplit=1)[0] if rest else re.split(r"[,;]", name, maxsplit=1)[0]
    return own, head


def classify(tdir: Path) -> dict:
    """{class: {item: words}} for the task's dynamic items whose part comment names a class material (and no
    excluding material). Keyword reading of the author's words: review the printout before `write`."""
    comments, items = _parts_and_items(Path(tdir))
    out: dict = {}
    for item, part in sorted(items.items()):
        own, head = _own_sentence(comments.get(part, ""))
        # the excluding words are read in the MATERIAL clause (after "<Name>:"), not in the name, which names the
        # contents ("Carton of polyethylene foam sheets: a white corrugated carton" is a paper body)
        mat = head.partition(":")[2] if ":" in head else head
        for cls, c in CLASSES.items():
            if c["not"].search(mat):
                continue
            w = c["words"].findall(own)
            if w:
                out.setdefault(cls, {})[item] = sorted({x.lower() for x in w})
            elif c.get("box") and c["box"].search(head) and not c["not"].search(own.partition(":")[2] or own):
                out.setdefault(cls, {})[item] = ["box, no material stated"]
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("classify", "write"):
        print(__doc__.split("CLI")[1])
        return 2
    for d in argv[1:]:
        tdir = Path(d)
        got = classify(tdir)
        tj = tdir / "task.json"
        raw = tj.read_text()
        task = json.loads(raw)
        m = re.match(r"\{\n( +)\"", raw)
        indent = len(m.group(1)) if m else 1   # keep the file's own layout (the kit writes indent 1)
        print(json.dumps({"task": task.get("id", tdir.name), "pad_pairs": got}))
        if argv[0] == "write":
            new = {cls: sorted(v) for cls, v in got.items()}
            if new:
                task["pad_pairs"] = new
            else:
                task.pop("pad_pairs", None)
            tj.write_text(json.dumps(task, indent=indent, ensure_ascii=raw.isascii()) + ("\n" if raw.endswith("\n") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
