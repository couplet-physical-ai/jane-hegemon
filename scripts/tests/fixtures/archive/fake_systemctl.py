#!/usr/bin/env python3
"""A fake `systemctl --user` for scripts/tests/test_archive_health.py (JH_SYSTEMCTL): list-units and show from the JSON
file $FAKE_SD ({"units": {name: {"state": "failed|active|activating", "props": {...}}}}). Never on a real PATH."""
import fnmatch
import json
import os
import sys

a = [x for x in sys.argv[1:] if x not in ("--user", "--no-pager")]
try:
    units = json.load(open(os.environ["FAKE_SD"]))["units"]
except (KeyError, OSError, ValueError):
    units = {}
if a and a[0] == "list-units":
    states = set()
    pats = []
    for x in a[1:]:
        if x.startswith("--state="):
            states |= set(x.split("=", 1)[1].split(","))
        elif not x.startswith("-"):
            pats.append(x)
    for name, u in sorted(units.items()):
        if (not states or u.get("state") in states) and (not pats or any(fnmatch.fnmatch(name, p) for p in pats)):
            print(f"{name} loaded {u.get('state')} {u.get('state')} fake")
elif a and a[0] == "show":
    u = units.get(a[1], {})
    props = [a[i + 1] for i, x in enumerate(a) if x == "-p"]
    for p in props:
        print(f"{p}={u.get('props', {}).get(p, '')}")
