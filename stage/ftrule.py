"""Fill (or drop) the ADOPTION-RULE's "First-time tasks" section (D44), from the frozen exam.

    python3 -m stage.ftrule EXAM RULE_FILE      (scripts/freeze.sh, on the rule copy before it is registered)

The section sits between `<!-- first-time -->` and `<!-- /first-time -->` in pack/ADOPTION-RULE.lineage-N.md. With a
frozen `first_time` block its {{FT_*}} placeholders are filled from the exam (the Vault's draw and the power plan);
without the block the section and its markers are removed, so the rule reads exactly as it did before D44.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from stage import firsttime as FT

OPEN, CLOSE = "<!-- first-time -->", "<!-- /first-time -->"
SECTION = re.compile(r"\n" + re.escape(OPEN) + r"\n.*?\n" + re.escape(CLOSE) + r"\n", re.S)


def values(exam: dict) -> dict[str, str]:
    b = FT.block(exam)
    p = b["plan"]
    d = b["split_draw"]
    scen = FT.dev_scenarios(exam)
    return {
        "FT_N": str(d["n"]), "FT_DEV": str(d["dev"]), "FT_HELDOUT": str(d["heldout"]),
        "FT_DEV_TIDS": ", ".join(b["dev"]), "FT_R": str(p["R"]), "FT_DEV_SCEN": str(len(scen)),
        "FT_DEV_CELLS": str(len(scen) * p["R"]), "FT_DEV_ON": str(len(scen) * len(FT.dev_on_reps(exam))),
        "FT_HO_TOKENS": str(len(FT.heldout_tokens(exam))), "FT_HO_REPS": str(b.get("heldout_reps") or p["R"]),
        "FT_SE_K": f"{p['se_k']}", "FT_SE_F": f"{p['se_f']}", "FT_SE_O": f"{p['se_o']}",
        "FT_TOL_K": f"{p['tol_k']}", "FT_TOL_F": f"{p['tol_f']}",
        "FT_SE_K_HO": f"{p['se_k_heldout']}", "FT_SE_F_HO": f"{p['se_f_heldout']}",
        "FT_TOL_K_HO": f"{p['tol_k_heldout']}", "FT_TOL_F_HO": f"{p['tol_f_heldout']}",
        "FT_COST": f"{p['ft_dev_cells_per_library']} of {p['known_dev_cells_per_library']} ({p['cost_frac']:.0%})",
        "FT_MDE80_F": f"{p['mde80_f']}", "FT_MDE80_O": f"{p['mde80_o']}",
        "FT_VAULT": d["vault"], "FT_SEED_SHA": d["seed_sha256"][:16],
        "FT_OVER": " (above the 40 % budget: R is at its floor of 2)" if p.get("over_budget") else "",
    }


def fill(text: str, exam: dict) -> str:
    if OPEN not in text:
        return text
    if not FT.frozen(exam):
        return SECTION.sub("", text, count=1)
    v = values(exam)
    body = text.replace(OPEN + "\n", "").replace("\n" + CLOSE, "")
    for k, x in v.items():
        body = body.replace("{{" + k + "}}", x)
    return body


def main(argv: list[str] | None = None) -> int:
    a = argv if argv is not None else sys.argv[1:]
    if len(a) != 2:
        print("usage: python3 -m stage.ftrule EXAM RULE_FILE", file=sys.stderr)
        return 2
    exam = json.loads(Path(a[0]).read_text())
    p = Path(a[1])
    p.write_text(fill(p.read_text(), exam))
    left = sorted(set(re.findall(r"\{\{(FT_[A-Z0-9_]+)\}\}", p.read_text())))
    if left:
        print(f"ftrule: unfilled first-time placeholder(s) {left}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
