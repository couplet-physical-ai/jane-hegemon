#!/usr/bin/env python3
"""Jane's skill selector over docs/reference/factory/REGISTRY.json.

  python3 -m nets.select --skill r1-arm-stop --engine physx-960
  python3 -m nets.select --skill r6a-standin-wall-rally --all --allow-debug --json
  python3 -m nets.select --list

Production default: only `production_selectable` entries (eligible and not debug-only). Debug-only stand-in nets
(`STANDIN_3AXIS_STAGE`, `debug_only: true`) are refused for production / reported selection unless --allow-debug is
passed; --all also admits entries that are not eligible (reference rows, MuJoCo-only learned nets). Ranking: the
score at the requested action latency (0 / 10 / 20 ms; 10 ms falls back to the mean of 0 and 20 ms when a card has
no nominal row), then latency p99. Read-only; standard library only. Exit 2 when nothing matches, 3 when the only
matches were blocked as debug-only.
"""
import os
import sys

if __name__ == "__main__" and not __package__:  # run as a file: never let nets/ shadow the stdlib `select`
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != _here]
    sys.path.insert(0, os.path.dirname(_here))
    __package__ = "nets"

import argparse  # noqa: E402
import json  # noqa: E402

from nets._registry import load_registry, registry_path  # noqa: E402


class DebugOnlyBlocked(LookupError):
    """Every match was a debug-only stand-in net and allow_debug was False."""


def _score(s, latency_ms):
    if latency_ms == 0:
        return s.get("score_0ms")
    if latency_ms == 20:
        return s.get("score_20ms")
    v = s.get("score_nominal_10ms")
    if v is None and s.get("score_0ms") is not None and s.get("score_20ms") is not None:
        v = (s["score_0ms"] + s["score_20ms"]) / 2
    return v if v is not None else (s.get("score_0ms") if s.get("score_0ms") is not None else s.get("score_20ms"))


def candidates(registry=None, skill=None, embodiment=None, engine=None, evidence_class=None, status=None,
               allow_debug=False, include_ineligible=False, max_p99_ms=None, latency_ms=10, strict=False):
    """Filtered, ranked registry entries (dicts). `embodiment` / `engine` match by prefix (e.g. 'lab-arm',
    'physx'); `status` is a str or list matched against `status` and `claim_status`. With strict=True raise
    DebugOnlyBlocked when only debug-only nets matched."""
    reg = registry if registry is not None else load_registry()
    st = [status] if isinstance(status, str) else status
    out, blocked = [], []
    for e in reg["entries"]:
        s = e["select"]
        if skill and s["skill_id"] != skill:
            continue
        if embodiment and not (s["embodiment_id"].startswith(embodiment) or embodiment in s["embodiment"]):
            continue
        if engine and not (s["engine"].startswith(engine) or s["target_engine"] == engine):
            continue
        if evidence_class and s["evidence_class"] != evidence_class:
            continue
        if st and s["status"] not in st and s["claim_status"] not in st:
            continue
        p99 = (s.get("latency_ms") or {}).get("p99")
        if max_p99_ms is not None and (p99 is None or p99 > max_p99_ms):
            continue
        if s["debug_only"] and not allow_debug:
            blocked.append(e)
            continue
        if not include_ineligible and not (s["eligible"] and (allow_debug or s["production_selectable"])):
            continue
        out.append(e)
    out.sort(key=lambda e: (-(_score(e["select"], latency_ms) or 0.0),
                            (e["select"].get("latency_ms") or {}).get("p99", 9e9), e["net_id"]))
    if strict and not out and blocked:
        raise DebugOnlyBlocked(f"{len(blocked)} match(es) are debug-only stand-in nets "
                               f"({', '.join(x['net_id'] for x in blocked[:6])}); pass allow_debug=True "
                               "(--allow-debug) for internal debug use only")
    return out


def select(skill, **kw):
    """The single best entry for a skill, or None. Raises DebugOnlyBlocked (see candidates)."""
    kw.setdefault("strict", True)
    rows = candidates(skill=skill, **kw)
    return rows[0] if rows else None


def _line(e, lat):
    s = e["select"]
    p = s.get("latency_ms") or {}
    tag = "  [DEBUG ONLY: stand-in]" if s["debug_only"] else ""
    return (f"{e['net_id']:22s} {s['skill_id']:26s} {s['evidence_class']:20s} {s['claim_status']:15s} "
            f"eligible={str(s['eligible']):5s} score@{lat}ms={_score(s, lat)} p99={p.get('p99')} ms  "
            f"card={e['card']}{tag}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m nets.select", description=__doc__.split("\n")[0])
    ap.add_argument("--registry", default=None, help=f"default {registry_path()}")
    ap.add_argument("--skill")
    ap.add_argument("--embodiment", help="embodiment id prefix, e.g. lab-arm, lab-arm-6dof-gripper, standin")
    ap.add_argument("--engine", help="physx-960 | mujoco (prefix match; physx also matches)")
    ap.add_argument("--evidence-class", choices=["LAB_ARM_PHYSX_960HZ", "LAB_ARM_MUJOCO", "STANDIN_3AXIS_STAGE"])
    ap.add_argument("--status", help="comma list of registry status or claim status values")
    ap.add_argument("--latency-ms", type=int, default=10, choices=[0, 10, 20])
    ap.add_argument("--max-p99-ms", type=float)
    ap.add_argument("--all", action="store_true", help="include entries that are not eligible")
    ap.add_argument("--allow-debug", action="store_true", help="admit debug-only stand-in nets (internal debug only)")
    ap.add_argument("--best", action="store_true", help="print only the top entry")
    ap.add_argument("--list", action="store_true", help="every entry, every label (implies --all --allow-debug)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    reg = load_registry(a.registry)
    if a.list:
        a.all = a.allow_debug = True
    try:
        rows = candidates(reg, a.skill, a.embodiment, a.engine, a.evidence_class,
                          a.status.split(",") if a.status else None, a.allow_debug, a.all, a.max_p99_ms,
                          a.latency_ms, strict=True)
    except DebugOnlyBlocked as x:
        print(f"blocked: {x}", file=sys.stderr)
        return 3
    if a.best:
        rows = rows[:1]
    if a.json:
        print(json.dumps([dict(id=e["id"], card=e["card"], **e["select"]) for e in rows], indent=1))
    else:
        for e in rows:
            print(_line(e, a.latency_ms))
    if not rows:
        print("no entry matches", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
