#!/usr/bin/env python3
"""Per-arm night timing table for the overseer (jh-l12-basefill, overseer 18:00Z item C). Read-only.

    timeout 60 python3 scripts/night_timing.py /data/jane-hegemon/runs/lineage-12 [--json]

One line per night (rounds/<id>/night/night.json and rounds/<id>.n<k>/night/night.json), grouped by arm (champion_g0:
the run's g0-* round; null: a round with null-candidate.json; else candidate), from night.json `timing` (night/run.py
night_timing): the night's finish minute (from its start, the hard cap's clock), the deciding rehearsal, and per
rehearsal its status, first pass done/orders and the minute it came back, repeats done/cells and the minute they came
back, cut repeat cells and repeat orders skipped under rerun_min_s. A night recorded before the field shows "-".
Never opens heldout paths: only rounds/*/night/night.json."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def arm_of(run: Path, rid: str) -> str:
    base = rid.split(".n")[0]
    if (run / "rounds" / base / "null-candidate.json").exists():
        return "null"
    return "champion_g0" if base.startswith("g0-") else "candidate"


def nights(run: Path) -> list[dict]:
    out = []
    for p in sorted((run / "rounds").glob("*/night/night.json")):
        rid = p.parents[1].name
        m = re.fullmatch(r"(.+?)(?:\.n(\d+))?", rid)
        try:
            nj = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({"arm": arm_of(run, rid), "round": m.group(1), "night": int(m.group(2) or 0),
                    "shipped": nj.get("shipped"), "wall_min": round(float(nj.get("wall_s") or 0) / 60.0, 1),
                    "timing": nj.get("timing")})
    return sorted(out, key=lambda x: (x["arm"], x["round"], x["night"]))


def fmt(x) -> str:
    return "-" if x is None else str(x)


def lines(rows: list[dict]) -> list[str]:
    out = []
    arm = None
    for r in rows:
        if r["arm"] != arm:
            arm = r["arm"]
            out.append(f"## {arm}")
            out.append("round  night  finish_min  shipped  deciding  rehearsals (n status fp done/orders @min, "
                       "rep done/cells @min, cut, skipped)")
        t = r["timing"] or {}
        rehs = []
        for x in t.get("rehearsals") or []:
            if x.get("status") == "refused":
                rehs.append(f"#{x['n']} refused")
                continue
            fp, rp = x["first_pass"], x["repeats"]
            rehs.append(f"#{x['n']} {x['status']} fp {fp['done']}/{fp['orders']} @{fmt(x.get('first_pass_done_min'))}, "
                        f"rep {rp['done']}/{rp['cells']} @{fmt(x.get('repeats_done_min'))}, cut {rp['cut']}, "
                        f"skipped {rp['skipped_orders']}")
        out.append(f"{r['round']}  {r['night']}  {fmt(t.get('finish_min', r['wall_min']))}  {fmt(r['shipped'])}  "
                   f"{fmt(t.get('deciding_rehearsal'))}  " + ("; ".join(rehs) if rehs else "-"))
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    rows = nights(Path(argv[0]))
    if "--json" in argv[1:]:
        print(json.dumps(rows, indent=1))
    else:
        print("\n".join(lines(rows)) if rows else "no night.json under rounds/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
