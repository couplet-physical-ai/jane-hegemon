#!/usr/bin/env python3
"""Pick a per-skill implementation from factory/REGISTRY.json.

  select.py --skill r1-arm-stop --engine physx [--status verified_physx,...] [--max-p99-ms 1.04] [--all] [--json]

Default: eligible entries only, ranked by score_0ms then latency p99. --all lists every entry (stand-ins included,
with their label). Read-only; standard library only.
"""
import argparse, json, os, sys

REG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "REGISTRY.json")


def pick(reg, skill=None, engine=None, embodiment=None, status=None, max_p99_ms=None, include_ineligible=False):
    out = []
    for e in reg["entries"]:
        s = e["select"]
        if skill and s["skill_id"] != skill: continue
        if engine and s["target_engine"] != engine: continue
        if embodiment and embodiment not in s["embodiment"]: continue
        if status and s["status"] not in status: continue
        if not include_ineligible and not s["eligible"]: continue
        p99 = (s.get("latency_ms") or {}).get("p99")
        if max_p99_ms is not None and (p99 is None or p99 > max_p99_ms): continue
        out.append(e)
    out.sort(key=lambda e: (-(e["select"].get("score_0ms") or 0), (e["select"].get("latency_ms") or {}).get("p99", 9e9)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--skill"); ap.add_argument("--engine"); ap.add_argument("--embodiment")
    ap.add_argument("--status", help="comma list")
    ap.add_argument("--max-p99-ms", type=float)
    ap.add_argument("--all", action="store_true", help="include entries that are not eligible")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    reg = json.load(open(a.registry))
    rows = pick(reg, a.skill, a.engine, a.embodiment, a.status.split(",") if a.status else None, a.max_p99_ms, a.all)
    if a.json:
        print(json.dumps([{"id": e["id"], **e["select"]} for e in rows], indent=1)); return
    for e in rows:
        s = e["select"]; lat = s.get("latency_ms") or {}
        tag = e.get("standin_label", "")
        print(f'{e["id"]:52s} {s["evidence_class"]:20s} {s["status"]:28s} eligible={s["eligible"]!s:5s} '
              f'0ms={s.get("score_0ms")} 20ms={s.get("score_20ms")} p99={lat.get("p99")} ms {tag}')
    if not rows:
        print("no entry matches", file=sys.stderr); sys.exit(2)


if __name__ == "__main__":
    main()
