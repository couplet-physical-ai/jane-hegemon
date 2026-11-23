#!/usr/bin/env python3
"""D102 point 5 tripwire: the us-east-1 margin box (campaign `jh-era2-final`) is terminated the moment the lineage
might need the margin. Run every 2 min by the user timer jh-era2-margin.timer (scripts/systemd/, CPUQuota=20%).

Trips (decide(), unit-tested in scripts/tests/test_era2_margin_watch.py):
  1. lineage 8's live lanes (fleet status.json: lanes of jh-l1's running + ready boxes, the count the driver's warm
     pool uses) < floor + 6, floor = runs/lineage-8/capacity.json `od_floor` (70);
  2. a lineage launch refused for quota: a line with an AWS quota code (VcpuLimitExceeded, MaxSpotInstanceCount-
     Exceeded, InstanceLimitExceeded; the fleet prints "  <az> <type>: <code> (quota) ...") appended to the
     lineage's fleet log (fleet/warm.log: the driver's `fleet up` of jh-l1) or lineage-8/lineage.log since the
     last run, or present in driver/LAST.md;
  3. fleet status older than 20 min (the lineage's lanes cannot be verified: the lineage wins).
On a trip: one line to /data/jane-hegemon/era2/box-share.txt, then `aws ec2 terminate-instances` of exactly the
jh-era2-final box(es), each re-described first and terminated only if it carries exowatt:controller=jane-hegemon
AND exowatt:lane-pool=jh-era2-final. Nothing else is ever touched. No launch: a human re-runs `fleet up` later.

    python3 scripts/era2_margin_watch.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("JH_DATA", "/data/jane-hegemon"))
CAMPAIGN = "jh-era2-final"
LINEAGE_CAMPAIGN = "jh-l1"
FLOOR_PLUS = 6
STALE_S = 20 * 60
QUOTA_RE = re.compile(r"\b(?:Client\.)?(VcpuLimitExceeded|MaxSpotInstanceCountExceeded|InstanceLimitExceeded)\b")
PROFILE = os.environ.get("AWS_PROFILE", "exowatt-sso")


def paths(lineage: int = 8) -> dict:
    return {"status": DATA / "fleet" / "status.json", "capacity": DATA / "runs" / f"lineage-{lineage}" / "capacity.json",
            "warm": DATA / "fleet" / "warm.log", "lineage_log": DATA / "runs" / f"lineage-{lineage}" / "lineage.log",
            "last": DATA / "driver" / "LAST.md", "state": DATA / "era2" / "spare" / "margin-watch.json",
            "share": DATA / "era2" / "box-share.txt", "log": DATA / "era2" / "spare" / "margin-watch.log"}


def live_lanes(status: dict, campaign: str = LINEAGE_CAMPAIGN) -> int:
    """Same count as scripts/capacity_plan.live_lanes (the driver's warm pool)."""
    return sum(int(b.get("lanes") or 0) for b in status.get("boxes") or []
               if b.get("campaign") == campaign and b.get("state") == "running" and b.get("ready"))


def final_boxes(status: dict) -> list[dict]:
    return [b for b in status.get("boxes") or [] if b.get("campaign") == CAMPAIGN
            and b.get("state") in ("pending", "running", "stopping", "stopped")]


def decide(status: dict, capacity: dict, new_log_text: str, last_md: str, now: float) -> tuple[bool, str]:
    """(trip, why). Pure."""
    age = now - float(status.get("ts") or 0)
    if age > STALE_S:
        return True, f"fleet status is {int(age)} s old (> {STALE_S}): lineage 8's lanes cannot be verified"
    floor = capacity.get("od_floor")
    if floor is None:
        return True, "runs/lineage-8/capacity.json has no od_floor: the floor cannot be verified"
    live = live_lanes(status)
    if live < int(floor) + FLOOR_PLUS:
        return True, f"lineage 8 live lanes {live} < floor {int(floor)} + {FLOOR_PLUS}"
    for src, text in (("lineage launch log", new_log_text), ("driver/LAST.md", last_md)):
        m = QUOTA_RE.search(text or "")
        if m:
            line = next((ln for ln in text.splitlines() if m.group(0) in ln), m.group(0)).strip()
            return True, f"a lineage launch was refused for quota ({src}: {line[:160]})"
    return False, f"ok: lineage 8 live lanes {live} >= floor {int(floor)} + {FLOOR_PLUS}"


def read_new(path: Path, offsets: dict) -> str:
    """Text appended to `path` since the offset recorded last run (first run: nothing; a shrunk file: from 0)."""
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    key = str(path)
    off = offsets.get(key)
    offsets[key] = size
    if off is None:
        return ""
    if size < off:
        off = 0
    with open(path, "rb") as f:
        f.seek(off)
        return f.read(size - off).decode("utf-8", "replace")


def jload(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def aws(*args: str, timeout: int = 60):
    argv = ["timeout", str(timeout), "aws", *args, "--profile", PROFILE, "--output", "json", "--no-cli-pager"]
    p = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, env={**os.environ, "AWS_PAGER": ""})
    if p.returncode != 0:
        raise RuntimeError(f"aws {' '.join(args[:2])}: rc {p.returncode}: {(p.stderr or '')[-300:]}")
    return json.loads(p.stdout or "{}")


def terminate(box: dict, log) -> str:
    iid, region = box["id"], box["region"]
    d = aws("ec2", "describe-instances", "--instance-ids", iid, "--region", region)
    inst = d["Reservations"][0]["Instances"][0]
    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
    if tags.get("exowatt:controller") != "jane-hegemon" or tags.get("exowatt:lane-pool") != CAMPAIGN:
        return f"{iid}: NOT terminated: tags do not say controller=jane-hegemon and lane-pool={CAMPAIGN}"
    if inst["State"]["Name"] in ("shutting-down", "terminated"):
        return f"{iid}: already {inst['State']['Name']}"
    aws("ec2", "terminate-instances", "--instance-ids", iid, "--region", region)
    with open(DATA / "fleet" / "mutations.jsonl", "a") as f:
        f.write(json.dumps({"ts": int(time.time()), "op": "terminate-instances", "region": region, "ids": [iid],
                            "why": "era2_margin_watch: D102 margin tripwire", "rc": 0, "err": None}) + "\n")
    return f"{iid}: terminate sent"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="D102 margin tripwire for jh-era2-final")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    P = paths()
    st = jload(P["state"], {})
    offsets = st.setdefault("offsets", {})
    new = read_new(P["warm"], offsets) + read_new(P["lineage_log"], offsets)
    status = jload(P["status"], {})
    cap = jload(P["capacity"], {})
    try:
        last = P["last"].read_text()
    except OSError:
        last = ""
    now = time.time()
    trip, why = decide(status, cap, new, last, now)
    boxes = final_boxes(status)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    lines = [f"{stamp} {'TRIP' if trip else 'ok'}: {why}; {CAMPAIGN} boxes {[b['id'] for b in boxes]}"]
    if trip and boxes and not a.dry_run:
        with open(P["share"], "a") as f:
            f.write(f"{stamp} era2-spare margin tripwire: terminating {CAMPAIGN} "
                    f"{', '.join(b['id'] for b in boxes)} (us-east-1 margin returns to lineage 8): {why}. "
                    "Final bookings on it end now; re-book a US g7.8xlarge.\n")
        for b in boxes:
            try:
                lines.append(terminate(b, None))
            except Exception as e:  # noqa: BLE001 - logged; the next run retries
                lines.append(f"{b['id']}: terminate failed: {e}")
        st["tripped"] = {"ts": stamp, "why": why, "boxes": [b["id"] for b in boxes]}
    if not a.dry_run:
        P["state"].parent.mkdir(parents=True, exist_ok=True)
        tmp = P["state"].with_suffix(".tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(P["state"])
        with open(P["log"], "a") as f:
            f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
