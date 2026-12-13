"""Signal hygiene: every in-process kill in this repo goes through here (stdlib only, no repo imports).

A pid or process group that could signal more than its one target is refused, logged and reported as False; a refusal
never raises into the caller's error path:

    pid <= 1      0 = our own process group, -1 = every process we own, 1 = init
    pgid <= 1     the same for killpg
    pgid == our own process group (os.getpgid(0))
    pid == our own pid (os.getpid())

`alive(pid)` is the liveness probe (os.kill(pid, 0)): os.kill(-1, 0) and os.kill(0, 0) "succeed", so a garbled pid
file would read as a live process; alive() answers False for pid <= 1.

Box-side script strings (stage/lanes.py STOP/PROBE, fleet/health.py STOP_LANES/PROBE) and sim/mujoco/batch.py (runs on
boxes whose bundle has no stage/) cannot import this; they carry the same guards inline.
"""
from __future__ import annotations

import os
import sys
import time


def _log(msg: str) -> None:
    try:
        print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} safekill: {msg}", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 - logging must never turn a refusal into an error
        pass


def _as_int(x) -> int | None:
    if isinstance(x, bool):
        return None
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _own_pgid() -> int | None:
    try:
        return os.getpgid(0)
    except OSError:
        return None


def refuse_pid(pid) -> str | None:
    """Why `pid` must not be signalled with os.kill, or None when it is a single foreign process."""
    p = _as_int(pid)
    if p is None:
        return f"pid {pid!r} is not an integer"
    if p <= 1:
        return f"pid {p} <= 1 (0 = own group, -1 = everything we own, 1 = init)"
    if p == os.getpid():
        return f"pid {p} is our own process"
    return None


def refuse_pgid(pgid) -> str | None:
    """Why `pgid` must not be signalled with os.killpg, or None when it is a foreign process group."""
    g = _as_int(pgid)
    if g is None:
        return f"pgid {pgid!r} is not an integer"
    if g <= 1:
        return f"pgid {g} <= 1"
    if g == _own_pgid():
        return f"pgid {g} is our own process group"
    return None


def safe_kill(pid, sig: int) -> bool:
    """os.kill(pid, sig) unless the pid is refused (logged, False). True when the signal was sent.
    OS errors (no such process, permission) also return False: the caller's target is gone or not ours."""
    why = refuse_pid(pid)
    if why:
        _log(f"refused kill({pid!r}, {sig}): {why}")
        return False
    try:
        os.kill(int(pid), sig)
        return True
    except OSError:
        return False


def safe_killpg(pgid, sig: int) -> bool:
    """os.killpg(pgid, sig) unless the group is refused (logged, False). True when the signal was sent."""
    why = refuse_pgid(pgid)
    if why:
        _log(f"refused killpg({pgid!r}, {sig}): {why}")
        return False
    try:
        os.killpg(int(pgid), sig)
        return True
    except OSError:
        return False


def alive(pid) -> bool | None:
    """Liveness probe: True = exists, False = gone (or refused: pid <= 1 / not an integer),
    None = exists but not ours to signal (PermissionError). Our own pid is alive (no signal is sent)."""
    p = _as_int(pid)
    if p is None or p <= 1:
        return False
    try:
        os.kill(p, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
    except OSError:
        return False
