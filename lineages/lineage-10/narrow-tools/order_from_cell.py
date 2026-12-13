"""The night order (shiftlogs/WO-x/order.json) veil.logs writes for one episode dir, with lineage 10's boundary.patch
veil/logs.py hunk applied (a scratch copy, scripts/tests/test_l10_narrow_order.patched_logs): D108 rule 3 proof that a
narrow-view cell's order carries no task id. `_one_shift` is called directly (the train-split check is build_shiftlogs'
job; a smoke cell sits at a validation seed). Writes into a temp dir; prints order.json's station/procedure and every
task-id-shaped string anywhere in the order dir.

    python3 lineages/lineage-10/narrow-tools/order_from_cell.py <episode dir> ...
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))


def main(dirs: list[str]) -> int:
    from scripts.tests.test_l10_narrow_order import patched_logs
    L, _tmp = patched_logs()
    bad = 0
    for d in dirs:
        s = L.load_shift(Path(d))
        if s is None:
            print(json.dumps({"dir": d, "error": "not a shift"}))
            bad += 1
            continue
        out = Path(tempfile.mkdtemp(prefix="l10-order-"))
        w = L.VeilWriter(out)
        L._one_shift(s, "WO-0001", "WO-0001", 2, L.ShiftClock(dt.datetime(2026, 11, 24, 7, 0)), w,
                     "shiftlogs/WO-0001", "Miami lab", 50, [], None)
        order = json.loads((out / "shiftlogs/WO-0001/order.json").read_text())
        ids = sorted({m for p in out.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".log", ".txt")
                      for m in re.findall(r"\bT\d{3}\b", p.read_text(errors="replace"))}
                     | {m for p in out.rglob("*") for m in re.findall(r"T\d{3}", p.name)})
        view = (s.spec.get("crystal") or {}).get("view") or "wide"
        print(json.dumps({"task": s.task, "view": view, "station": order.get("station"),
                          "procedure": order.get("procedure"), "ids_in_order_dir": ids}))
        bad += bool(view == "narrow" and ids)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
