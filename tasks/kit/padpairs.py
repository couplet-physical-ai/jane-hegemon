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

Classification (which items of a package are of a class, from the authors' part words) and writing task.json
"pad_pairs" are a devbox build step, not box code: tools/padpairs_classify.py (classify / write <pkg> ...).
"""
from __future__ import annotations

from pathlib import Path

CLASSES = {
    "paper": {
        "mu": (0.65, 0.52),
        "range": (0.5, 0.8),
        "source": "Engineering ToolBox, Friction and friction coefficients: rubber / cardboard, clean and dry, 0.5-0.8",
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
