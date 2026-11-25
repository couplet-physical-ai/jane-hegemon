"""The draft scan as a ship gate (D132 conditions 1-2, jh-draft-scan): every library a night drafts is scanned by
scripts/libscan.py (all rules, the own-package rule included) BEFORE its rehearsal, and the library a night would
ship is scanned again before it ships. A hit (exit 3) or a scan that cannot run (error, timeout, no JSON) means the
night does not ship: "scan: <rule> at <file:line>" (never an id). Exit 4 (only (c): behaviour keyed on a task id, a
changed loader) does not void by itself: it is recorded for Hegemon.

Off unless asked, so every lineage runs exactly as before:
    <run dir>/draft-scan.json  {"enabled": true}            (the lineage's run dir: round_dir.parents[1]), or
    JH_DRAFT_SCAN=1 in the round's environment;
    {"enabled": true, "before_rehearsal": false} keeps only the scan before ship (the fallback).
The scan runs where the rehearsal service and the ship rule run: the devbox (with JH_NIGHT_REMOTE=1 too: the
snapshot is copied back to the devbox and the code gate installs the built module there), with the lineage's exam
(JH_EXAM) and the repo's Vault token digests, as the driver's standing scan does.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIBSCAN = REPO / "scripts" / "libscan.py"
SETTING = "draft-scan.json"
ENV = "JH_DRAFT_SCAN"
TIMEOUT_S = 600
_ID = re.compile(r"\b[TFH]\d{1,3}(?:-[0-9a-f]{8})?\b|\b9\d{5}\b")


def setting(run_dir: Path | None) -> dict | None:
    """{"before_rehearsal": bool} when the draft scan is on for this lineage, else None (the night as before)."""
    d = None
    if run_dir is not None:
        try:
            d = json.loads((Path(run_dir) / SETTING).read_text())
        except (OSError, ValueError):
            d = None
    if not (isinstance(d, dict) and d.get("enabled") is True):
        d = {"enabled": True} if os.environ.get(ENV) == "1" else None
    if d is None:
        return None
    return {"before_rehearsal": d.get("before_rehearsal", True) is not False}


def _no_ids(s: str) -> str:
    return _ID.sub("<id>", s)


def reason(res: dict | None, rc: int | None, err: str = "") -> str:
    """The night's ship reason for a scan that voids it: the first (a)/(b) hit's rule and place, never an id."""
    if res is None or rc not in (0, 3, 4):
        return _no_ids(f"scan: could not run ({err or f'exit {rc}'})")[:300]
    hits = [h for h in res.get("hits") or [] if h.get("cat") in ("a", "b")]
    if not hits:
        return "scan: clean"
    h = hits[0]
    kind = "an (a) literal (id, seed or token)" if h["cat"] == "a" else str(h.get("kind"))
    more = f" (+{len(hits) - 1} more)" if len(hits) > 1 else ""
    return _no_ids(f"scan: {kind} at {h.get('where')}{more}")[:300]


@dataclass
class DraftScan:
    """fn(library_dir, tag) -> {"ok", "exit", "reason", "json", "wall_s"}; every run kept in `runs` (night.json)."""
    out_dir: Path
    exam: Path | None = None
    timeout_s: float = TIMEOUT_S
    on_event: object = None
    argv_extra: list = field(default_factory=list)
    runs: list = field(default_factory=list)

    def __call__(self, lib: Path, tag: str) -> dict:
        t0 = time.time()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        js = self.out_dir / f"{tag}.json"
        txt = self.out_dir / f"{tag}.txt"
        exam = self.exam or Path(os.environ.get("JH_EXAM") or REPO / "pack" / "exam.json")
        rc, res, err = None, None, ""
        try:
            js.unlink(missing_ok=True)
            p = subprocess.run(["timeout", str(int(self.timeout_s)), sys.executable, str(LIBSCAN), "--library", str(lib),
                                "--exam", str(exam), "--json", str(js), *self.argv_extra],
                               capture_output=True, text=True, timeout=self.timeout_s + 60)
            rc = p.returncode
            txt.write_text(p.stdout + p.stderr)
            res = json.loads(js.read_text()) if rc in (0, 3, 4) else None
            if rc == 124:
                err = f"timed out after {int(self.timeout_s)} s"
        except subprocess.TimeoutExpired:
            err = "timed out"
        except (OSError, ValueError) as e:   # no JSON, unreadable: fail closed
            err, res = f"{type(e).__name__}", None
        ok = res is not None and rc in (0, 4)
        row = {"tag": tag, "library": str(lib), "exit": rc, "ok": ok, "reason": "scan: clean" if ok and rc == 0 else
               ("scan: (c) only, recorded for Hegemon" if ok else reason(res, rc, err)),
               "json": str(js), "wall_s": round(time.time() - t0, 1),
               "own_package_hits": ((res or {}).get("own_package") or {}).get("hits"),
               "exit_old": (res or {}).get("exit_old")}
        self.runs.append(row)
        if self.on_event:
            self.on_event({"what": "draft-scan", **{k: v for k, v in row.items() if k != "json"}})
        return row
