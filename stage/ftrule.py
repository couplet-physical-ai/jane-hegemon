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
        "FT_DEV_LABEL": "repeated, not first-time" if b.get("repeated_dev") else "first-time",
    }


def repeated_dev_text(exam: dict) -> str:
    """R2-AS1 rev 2: mandatory reporting notice when dev tasks are repeated from an unopened prior lineage."""
    b = FT.block(exam)
    if not (b and b.get("repeated_dev")):
        return ""
    ref = (exam.get("static_heldout_ref") or {}).get("lineage")
    src = f"lineage {ref}" if ref is not None else "an earlier lineage"
    return (f"\n- **Repeated dev task reporting (R2-AS1 rev 2).** The dev tasks ({', '.join(b['dev'])}) are "
            f"labeled **repeated, not first-time** in all reports and summaries; they were previously exposed in "
            f"{src}'s dev split and use fresh nonsealed layout seeds. The sealed first-time held-out set remains "
            f"unopened in {src}'s unchanged Vault custody by reference.\n")


def fallback_text(exam: dict) -> str:
    """D72: the paragraph a lineage drawn under the 3-task fallback adds at the end of its First-time section; "" for
    a normal draw (the rule then reads exactly as before D72)."""
    b = FT.block(exam)
    p, d = b["plan"], b["split_draw"]
    if not p.get("fallback"):
        return ""
    k = int(d.get("sealed_carried") or 0)
    how = (f"the {k} task(s) carried sealed from lineage {d.get('sealed_from_lineage')} (never scored, never out of the "
           f"Vault) are held out first" + (f" and the seed drew {d['heldout'] - k} more" if d["heldout"] > k else "")
           if k else f"the seed drew {d['heldout']} held-out task(s) as above")
    return (f"\n9. **The {p['fallback']} fallback** (pre-registered in D72 before the boundary). This lineage had "
            f"{d['n']} first-time tasks at the boundary, one short of the usual 4; it runs a first-time block anyway "
            f"rather than none (a lineage without F is lost on the lineage-7 F target). The split keeps the held-out "
            f"side sealed: {how}; the other {d['dev']} task(s) are first-time-dev. Everything above holds with the "
            f"numbers fixed here: SE_F {p['se_f']}, tol_F {p['tol_f']}, the 80 %-power MDE of F {p['mde80_f']} "
            f"(wider than a 4-task batch). **{p['note'][0].upper() + p['note'][1:]}**: F dev measures this "
            f"lineage's first-time-dev task(s), not first-time tasks in general; a claim that a change generalizes "
            f"to new tasks needs the first-time-held-out result at the final.\n")


def fill(text: str, exam: dict) -> str:
    if OPEN not in text:
        return text
    if not FT.frozen(exam):
        return SECTION.sub("", text, count=1)
    v = values(exam)
    text = text.replace("\n" + CLOSE, fallback_text(exam).rstrip("\n") + "\n" + CLOSE, 1) if fallback_text(exam) else text
    text = text.replace("\n" + CLOSE, repeated_dev_text(exam).rstrip("\n") + "\n" + CLOSE, 1) if repeated_dev_text(exam) else text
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
