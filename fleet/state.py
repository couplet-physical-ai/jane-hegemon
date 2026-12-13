"""The controller's state file: the second half of the ownership proof.

/data/jane-hegemon/fleet/state.json (FLEET_DIR overrides the directory). Read-modify-write under an
exclusive flock; writes are atomic (tmp + rename). A box is the controller's only if it is recorded
here AND tagged `exowatt:controller=jane-hegemon` with the matching lane pool.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time

from . import config

VERSION = 1


def path() -> str:
    return os.path.join(config.fleet_dir(), "state.json")


def ensure_dir() -> str:
    d = config.fleet_dir()
    os.makedirs(d, exist_ok=True)
    return d


def empty() -> dict:
    return {"version": VERSION, "boxes": {}, "pending": {}, "campaigns": {}, "guests": {}}


def load() -> dict:
    try:
        with open(path()) as f:
            st = json.load(f)
    except FileNotFoundError:
        return empty()
    for k, v in empty().items():
        st.setdefault(k, v)
    return st


def write_json(p: str, data) -> None:
    ensure_dir()
    tmp = f"{p}.tmp.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


def save(st: dict) -> None:
    write_json(path(), st)


@contextlib.contextmanager
def locked():
    """Exclusive lock for a read-modify-write; yields the state and saves it on clean exit."""
    ensure_dir()
    with open(path() + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        st = load()
        yield st
        save(st)


def record_box(st: dict, inst_id: str, **fields) -> dict:
    box = st["boxes"].setdefault(inst_id, {"id": inst_id, "created": int(time.time()), "active": True})
    box.update(fields)
    return box


def active_boxes(st: dict, campaign: str | None = None, box_id: str | None = None) -> list[dict]:
    out = []
    for b in st["boxes"].values():
        if not b.get("active", True):
            continue
        if campaign and b.get("campaign") != campaign:
            continue
        if box_id and b["id"] != box_id:
            continue
        out.append(b)
    return sorted(out, key=lambda b: (b.get("campaign", ""), b.get("name", ""), b["id"]))
