#!/usr/bin/env python3
"""padpairs_classify: which dynamic items of a task package are of a pad-pair class (tasks.kit.padpairs.CLASSES), from
the authors' own part words in the package's scene.orb, and writing task.json "pad_pairs" (jane-hegemon l12-world/padmu.md
part 5). A devbox build step, not box code (it reads scene.orb, which cell packages drop), so it lives here and the kit
keeps only the classes' values and the stage hook (tasks/kit/padpairs.py). Keyword reading: review the printout before
`write`.

  python3 tools/padpairs_classify.py classify <pkg> [<pkg> ...]   # each dynamic item's class and the words that set it
  python3 tools/padpairs_classify.py write <pkg> [<pkg> ...]      # write task.json "pad_pairs" for the classified items
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tasks.kit.padpairs import CLASSES  # noqa: E402

# per class: the material words (the comment block above `part "<name>"` in scene.orb, as the task author wrote it)
WORDS = {
    "paper": {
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
assert set(WORDS) == set(CLASSES), "a pad-pair class without its words (or words without a class)"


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
        for cls, c in WORDS.items():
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
        print(__doc__.split("\n\n", 1)[1])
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
