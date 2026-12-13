"""D110 back-tests on recorded lineages (read-only; orchestration, outside the exam digest).

    python3 scripts/veilscrub_backtest.py [--runs /data/jane-hegemon/runs] [--lineages 7 8 9] [--allow veil/allow.txt]

Ruling 1: every `veil-violation` night-output event, re-run: the report's words through night/run.py report_allow with
the allow-list's `night-output:` lines (pass the patched veil/allow.txt of lineages/lineage-10/veil-scrub.patch), the
library's words as recorded in night.json (the library is linted as an input: no exemption).
Ruling 5: every night's library through night.jlbuild.style_lines: the shipped ones (night.json shipped, library_out)
and the kept nights whose library the check reported (night/workspace/lib, the last offered copy Jane left).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from night import jlbuild as JL  # noqa: E402
from night.run import report_allow  # noqa: E402
from veil.core import allow_rules  # noqa: E402
from veil.logs import hits  # noqa: E402


def night_dir(run: Path, ev: dict) -> Path:
    c = ev.get("candidate") or ev.get("round")
    return run / "rounds" / (c + (f".n{ev['night']}" if ev.get("night") else "")) / "night"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="/data/jane-hegemon/runs")
    ap.add_argument("--lineages", nargs="+", type=int, default=[7, 8, 9])
    ap.add_argument("--allow", default=str(REPO / "veil" / "allow.txt"))
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    rules = allow_rules(a.allow)
    out = {"events": [], "ship": []}
    for L in a.lineages:
        run = Path(a.runs) / f"lineage-{L}"
        for line in (run / "events.jsonl").read_text().splitlines():
            if '"veil-violation"' not in line or "night-output" not in line:
                continue
            ev = json.loads(line)
            nd = night_dir(run, ev)
            rep = (nd / "report.md").read_text(errors="replace") if (nd / "report.md").is_file() else ""
            lib = ((json.loads((nd / "night.json").read_text()).get("lint") or {}).get("library") or {}) \
                if (nd / "night.json").is_file() else {}
            after_rep = sorted({x.lower() for x in hits(report_allow(rep, rules))}) if rep else []
            after_lib = sorted({w for v in lib.values() for w in v})
            out["events"].append({"lineage": L, "night": nd.parent.name, "before": ev.get("words"),
                                  "after": sorted(set(after_rep) | set(after_lib)), "after_report": after_rep,
                                  "after_library": after_lib})
        for nj in sorted((run / "rounds").glob("*/night/night.json")):
            d = json.loads(nj.read_text())
            lint_lib = (d.get("lint") or {}).get("library") or {}
            if d.get("shipped") and d.get("library_out") and Path(d["library_out"]).is_dir():
                out["ship"].append({"lineage": L, "night": nj.parent.parent.name, "what": "shipped",
                                    "lines": JL.style_lines(Path(d["library_out"]))})
            elif lint_lib:
                lib = nj.parent / "workspace" / "lib"
                out["ship"].append({"lineage": L, "night": nj.parent.parent.name, "what": "kept, library reported",
                                    "lines": JL.style_lines(lib) if lib.is_dir() else None,
                                    "reported": lint_lib})
    ev = out["events"]
    twin_after = [e for e in ev if "twin" in e["after"]]
    print(f"ruling 1: {len(ev)} night-output events; before: {sum('twin' in (e['before'] or []) for e in ev)} carry "
          f"twin, {sum('twin' not in (e['before'] or []) for e in ev)} do not")
    print(f"  after: {sum(bool(e['after']) for e in ev)} still report a word, {sum(not e['after'] for e in ev)} report "
          f"nothing; twin left in {len(twin_after)} (all from the library: "
          f"{all('twin' in e['after_library'] and 'twin' not in e['after_report'] for e in twin_after)})")
    for e in ev:
        print(f"  L{e['lineage']} {e['night']:<28} before {e['before']} -> after {e['after']}")
    sh = [s for s in out["ship"] if s["what"] == "shipped"]
    print(f"ruling 5: {len(sh)} shipped libraries, refused {sum(bool(s['lines']) for s in sh)}")
    for s in out["ship"]:
        if s["what"] != "shipped" or s["lines"]:
            print(f"  L{s['lineage']} {s['night']:<28} {s['what']}: would be refused at "
                  f"{', '.join(s['lines'] or []) or '(nothing: clean)'}")
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
