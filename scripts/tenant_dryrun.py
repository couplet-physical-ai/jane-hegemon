#!/usr/bin/env python3
"""l10-tenant-rule dry run (read-only): probe the running own boxes of the given campaign prefixes from the fleet's
status.json with the fleet's own read-only probe, and print the tenant rule's verdict before (a probe without
`user_vcpu`: main's rule) and after the fix (fleet/health.py activity). Nothing is stopped, started, recorded or
written: no state.json, no status.json, no box action. Never probes the lineage, night, MuJoCo or parity campaigns.

    timeout 900 python3 scripts/tenant_dryrun.py [--prefix jh-era2-] [--status /data/jane-hegemon/fleet/status.json]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fleet import config, health  # noqa: E402

NEVER = ("jh-l1", "jh-night", "jh-mj", "jh-parity")


def verdict(a: dict) -> str:
    if not a.get("reachable", True):
        return "unreachable"
    if a.get("tenant_active"):
        return f"DEFER (tenant: {a['tenant_why']})"
    return "busy (ours)" if a.get("ours_active") else ("idle" if a.get("idle") else "busy")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", action="append", default=None)
    ap.add_argument("--status", default="/data/jane-hegemon/fleet/status.json")
    a = ap.parse_args(argv)
    prefixes = tuple(a.prefix or ["jh-era2-"])
    st = json.loads(Path(a.status).read_text())
    boxes = [b for b in st.get("boxes") or [] if b.get("state") == "running" and b.get("role") == "own" and b.get("ip")
             and str(b.get("campaign") or "").startswith(prefixes)
             and not str(b.get("campaign") or "").startswith(NEVER)]

    def one(b):
        p = health.probe(b["ip"], b["id"])
        gpu = not config.is_cpu_type(b.get("type"))
        old = None if p is None else {**p, "cpu": {k: v for k, v in (p.get("cpu") or {}).items() if k != "user_vcpu"}}
        return b, p, health.activity(old, gpu=gpu), health.activity(p, gpu=gpu)

    rows = []
    with cf.ThreadPoolExecutor(max(1, min(8, len(boxes)))) as ex:
        for b, p, before, after in ex.map(one, boxes):
            cpu = (p or {}).get("cpu") or {}
            rows.append({"box": b["name"], "id": b["id"], "campaign": b["campaign"], "cpu": cpu,
                         "before": verdict(before), "after": verdict(after), "after_why": after.get("why")})
            print(f"{b['name']:28s} busy {cpu.get('busy_vcpu')} ours {cpu.get('ours_vcpu')} user {cpu.get('user_vcpu')} "
                  f"| main: {verdict(before)} | fix: {verdict(after)}  ({after.get('why')}) by user {cpu.get('by_user')}", flush=True)
    changed = [r for r in rows if r["before"] != r["after"]]
    print(f"TENANT-DRYRUN boxes {len(rows)}, verdict changed on {len(changed)}: "
          + json.dumps([(r["box"], r["before"], r["after"]) for r in changed]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
