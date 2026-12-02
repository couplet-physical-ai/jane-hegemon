"""The static-only path of stage/round.py (stage/tests/test_toplines.py): for every exam in pack/exams, dev_reps_of on
every dev scenario and do_eval's rows (part tagging), events and lineage.log lines on a fixed synthetic arm (_do_eval
mocked). The fixture stage/tests/fixtures/toplines_static_baseline.json was written by this code against the base
commit e2bb06b2 (before the L13 top-lines):
    cd <checkout of e2bb06b2> && python3 -B <this file> <dev lists json> > the fixture
(the dev lists: pack/test/fixtures/toplines-static-baseline.json, the pack's own exam per lineage)."""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from unittest import mock

TS = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def baseline(devlists: dict) -> dict:
    from stage import round as R
    repo = Path(R.__file__).resolve().parents[1]
    out = {}
    for f, rec in sorted(devlists.items()):
        exam = json.loads((repo / "pack" / "exams" / f).read_text())
        dev = rec["exam"]["dev"]
        o = {"dev_reps": {s: R.dev_reps_of(s, exam) for s in dev}}
        rows = [{"scenarioId": s, "rep": k, "runId": f"g1-x-dev:{s}#{k}", "score": float((i + k) % 3 == 0),
                 "valid": (i + k) % 17 != 0, "metrics": {"strict": 1}} for i, s in enumerate(dev) for k in range(2)]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(R, "EXAM", exam), \
                mock.patch.object(R, "_do_eval", lambda *a, **k: [dict(r) for r in rows]), \
                mock.patch.object(R, "ctx", lambda: {"gen": 1}):
            got = R.do_eval(Path(d), "g1-x", Path(d), "dev", "g1-x-dev", Path(d) / "s.json", True)
            log = (Path(d) / "lineage.log")
            ev = (Path(d) / "events.jsonl")
            o["rows"] = got
            o["log"] = TS.sub("<ts>", log.read_text()) if log.exists() else None
            o["events"] = [json.loads(x) for x in ev.read_text().splitlines()] if ev.exists() else []
            for e in o["events"]:
                e.pop("ts", None)
                e.pop("at", None)
        out[f] = o
    return out


def pins(b: dict) -> dict:
    """Per exam: the sha256 of the canonical JSON of everything above, and a readable summary (the fixture)."""
    out = {}
    for f, o in b.items():
        parts: dict = {}
        for r in o["rows"]:
            parts[str(r.get("part"))] = parts.get(str(r.get("part")), 0) + 1
        out[f] = {"sha256": hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest(), "parts": parts,
                  "dev_reps_total": sum(o["dev_reps"].values()), "events": [e.get("event") for e in o["events"]],
                  "event_fields": [{k: e.get(k) for k in ("F", "K", "O", "ft_cells", "ft_valid")} for e in o["events"]],
                  "log": o["log"]}
    return out


if __name__ == "__main__":
    print(json.dumps(pins(baseline(json.loads(Path(sys.argv[1]).read_text()))), indent=1, sort_keys=True))
