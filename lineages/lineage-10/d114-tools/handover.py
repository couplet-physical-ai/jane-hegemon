#!/usr/bin/env python3
"""D114 hand-over (lineage 10, BOUNDARY.md "D114 hand-over"): lineage 9's two RTX PRO 6000 boxes leave the lineage's
lanes (campaign jh-l1) for the Era-2 authoring pool (campaign jh-era2-pool6k): authors' smokes, dry runs, rehearsals
and first D114 rule 5's way-back test; never a FINAL record (scripts/era2_box.py refuses --final on a g7e.4xlarge:
"iteration only (not scoring class)").

    python3 lineages/lineage-10/d114-tools/handover.py            # dry run: every check, what it would do
    python3 lineages/lineage-10/d114-tools/handover.py --apply    # do it

What --apply does, per box, only when every check passes:
- the fleet's own guard (fleet.guard.authorize: fresh describe, controller tag, state record, lane-pool tag == state
  campaign) then ONE `ec2 create-tags exowatt:lane-pool=jh-era2-pool6k` under the fleet state lock, and the state
  record's campaign set to the same value inside that lock (the guard keeps the two equal);
- writes $FLEET_DIR/launch-types.json {"jh-l1": ["g7.8xlarge"]} first (keeps any other campaign's entry), so the
  lineage's warm pool never launches a g7e box into jh-l1 again (fleet/ops.py campaign_types).
Checks (refused otherwise): jane-lineage-9 is not active; each box is a g7e.4xlarge of campaign jh-l1 in the state
file; none of OUR lanes runs on it (a fresh `fleet status`: capacity.lanes_ours == 0). Nothing is stopped, started or
killed. Stdlib + the repo's fleet package; run from ~/src/jane-hegemon (the live checkout) on the devbox.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
BOXES = {"i-076da6f53950cf624": "jh-jh-l1-1", "i-09888443a3871c7f9": "jh-jh-l1-5"}
FROM, TO = "jh-l1", "jh-era2-pool6k"
TYPE = "g7e.4xlarge"


def sh(argv: list[str], t: int) -> subprocess.CompletedProcess:
    return subprocess.run(["timeout", str(t), *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          cwd=str(REPO), env={**os.environ, "AWS_PAGER": "", "GIT_TERMINAL_PROMPT": "0"})


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    from fleet import aws, config, guard, state  # noqa: PLC0415
    bad = []
    l9 = sh(["systemctl", "--user", "is-active", "jane-lineage-9"], 30).stdout.strip()
    if l9 in ("active", "activating", "reloading"):
        bad.append(f"jane-lineage-9 is {l9}: lineage 9 still runs (never touch its boxes while it runs)")
    if apply:   # a fresh fleet status (the dry run reads the last status.json: it touches nothing)
        r = sh([sys.executable, "-m", "fleet", "status", "--json", "--no-quota"], 900)
        txt, why = r.stdout, f"rc {r.returncode}: {(r.stderr or r.stdout)[-300:]}"
    else:
        sp = Path(config.fleet_dir()) / "status.json"
        txt, why = (sp.read_text() if sp.exists() else ""), str(sp)
    try:
        rows = {b["id"]: b for b in json.loads(txt[txt.index("{"):]).get("boxes") or []}
    except (ValueError, KeyError):
        rows = {}
        bad.append(f"fleet status unreadable ({why})")
    st = state.load()
    for iid, name in BOXES.items():
        rec = (st.get("boxes") or {}).get(iid) or {}
        lanes = ((rows.get(iid) or {}).get("capacity") or {}).get("lanes_ours")
        print(f"{name} {iid}: state campaign {rec.get('campaign')!r}, type {rec.get('type')!r}, "
              f"state {rec.get('state')!r}, our lanes now {lanes!r}")
        if rec.get("campaign") == TO:
            print(f"  already {TO}")
            continue
        if rec.get("campaign") != FROM or rec.get("type") != TYPE:
            bad.append(f"{name}: not a {TYPE} of campaign {FROM} in the state file")
        if (rows and lanes not in (0, None)) or (rows and iid not in rows):
            bad.append(f"{name}: our lanes on it: {lanes!r} (wait for them to end)")
    lt_path = Path(config.fleet_dir()) / "launch-types.json"
    try:
        lt = json.loads(lt_path.read_text())
    except (OSError, ValueError):
        lt = {}
    print(f"{lt_path}: {lt or 'absent'} -> {{'jh-l1': ['g7.8xlarge']}} (other campaigns kept)")
    if bad:
        print("REFUSED:\n- " + "\n- ".join(bad))
        return 2 if apply else 0
    if not apply:
        print(f"dry run: every check passes; --apply re-tags both boxes {FROM} -> {TO}")
        return 0
    lt_path.write_text(json.dumps({**lt, "jh-l1": ["g7.8xlarge"]}, indent=1) + "\n")
    for iid, name in BOXES.items():
        with state.locked() as s:
            rec = s["boxes"][iid]
            if rec.get("campaign") == TO:
                continue
            region = rec["region"]
            permit, _ = guard.authorize("create-tags", region, iid, s)
            aws.run("ec2", "create-tags", ["--resources", iid, "--tags", f"Key={config.POOL_KEY},Value={TO}"],
                    region=region, permit=permit)
            rec["campaign"] = TO
            s.setdefault("campaigns", {}).setdefault(TO, {"created": int(__import__("time").time()),
                                                         "why": "D114: lineage 9's RTX PRO 6000 boxes, Era-2 pool"})
        print(f"{name} {iid}: {FROM} -> {TO} (tag + state)")
    print("done: next, as the hand-over worker: stage prepare both lab trees, purge-packages --verify, the way-back test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
