"""The lab's live guard on the contact-derived read-outs, as the night reports count it (jh-l12-wristguard, Nov 29;
l12-world/wristguard.md, pre-registered tolerance l12-world/wristguard-tolerance.md). REPORT-ONLY: it never changes a
score, a validity, a retry or an invalid reason, and nothing here reaches Jane.

Why: on GPU PhysX the contact report can carry N x the impulses it applied (l12-world/delivered2.md ROOT CAUSE 2), and
Jane's wrist F/T (the lab's Newton on the hand subtree) sums that report. The lab (physical-ai-lab branch
jh-l12-wristguard, robots/lab_autonomy/wrist_guard.py; default on) cross-checks every wrist sample against an
independent estimate (arm motor law + PhysX's M qdd + c + g + joint friction, through the arm Jacobian) and, beyond the
pre-registered tolerance, answers the estimate instead. It counts per arm: `checked`, `unchecked` (estimate invalid:
motor at its ceiling, near-singular Jacobian, an acceleration transient), `fired` (the reading fell back), with the
first fire windows; and the same for the instruments' guards (bench-scale pan, wipe patch force) under `instruments`.

Where it is read (the night report reads it HERE, from the episode's own result.json):
- result.json `wrist_guard` = the lab episode's `wrist.guard` answer (learning/eval/episode.py, beside
  `deep_contact_audit`): {mode, tol, on, samples, arms: {left|right: {checked, unchecked, fired, unchecked_reasons,
  max_dF_N, max_dM_Nm, fire_windows, fires: [...], contact: {checked, unchecked, fired, unchecked_reasons} = the same
  over contact phases only (the hand subtree touching something)}}, instruments: {...}}. A lab tree without the guard writes nothing:
  no row field, no file (every older record unchanged).
- the row's `wrist_guard` (stage/lanes.py, every pulled episode): `row()` below, compact.
- per arm and per night (stage/round.py, beside the deep-flag reports): rounds/<cand>/arms/<arm>.wrist-guard.json and
  wrist-guard-night<k>.json at the run's root: per EXPERIMENTAL arm (the round's candidate) and per robot arm
  (left / right): episodes, samples checked / unchecked / fired, episodes with a fire, and the fire list.
Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path

KEY = "wrist_guard"
ARM_SUFFIX = ".wrist-guard.json"
NIGHT_FILE = "wrist-guard-night{k}.json"
SIDES = ("left", "right")
ROW_FIRES = 10     # fire windows kept per arm in a row (result.json keeps up to 50)
LIST_MAX = 200     # fire list entries kept per arm / night report


def _int(v) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _from_result(res: dict | None) -> dict | None:
    v = (res or {}).get(KEY)
    return v if isinstance(v, dict) else None


def row(ep_dir: Path | None, res: dict | None) -> dict | None:
    """The row's `wrist_guard` (compact) from the episode's result.json; None when the lab tree has no guard (no field
    is written then)."""
    if res is None and ep_dir is not None:
        try:
            res = json.loads((Path(ep_dir) / "result.json").read_text())
        except (OSError, ValueError):
            res = None
    g = _from_result(res)
    if g is None:
        return None
    if g.get("error") or g.get("on") is None:
        return {"v": 1, "error": str(g.get("error") or "no answer")[:200]}
    out = {"v": 1, "mode": g.get("mode"), "tol": g.get("tol"), "on": bool(g.get("on")), "arms": {}}
    for s, a in (g.get("arms") or {}).items():
        if not isinstance(a, dict):
            continue
        out["arms"][str(s)] = {"checked": _int(a.get("checked")), "unchecked": _int(a.get("unchecked")),
                               "fired": _int(a.get("fired")), "fire_windows": _int(a.get("fire_windows")),
                               "unchecked_reasons": {str(k): _int(n) for k, n in (a.get("unchecked_reasons") or {}).items()},
                               "max_dF_N": a.get("max_dF_N"), "fires": list(a.get("fires") or [])[:ROW_FIRES]}
        c = a.get("contact")   # the same over contact phases only (lab db75911+; Hegemon 18:50Z)
        if isinstance(c, dict):
            out["arms"][str(s)]["contact"] = {"checked": _int(c.get("checked")), "unchecked": _int(c.get("unchecked")),
                                              "fired": _int(c.get("fired")),
                                              "unchecked_reasons": {str(k): _int(n) for k, n in (c.get("unchecked_reasons") or {}).items()}}
    ins = g.get("instruments")
    if isinstance(ins, dict) and ins:
        out["instruments"] = {str(k): {kk: _int(vv) for kk, vv in (v or {}).items() if kk in ("checked", "unchecked", "fired")}
                              for k, v in ins.items() if isinstance(v, dict)}
    return out


def _blank() -> dict:
    return {"episodes": 0, "checked": 0, "unchecked": 0, "fired": 0, "fire_episodes": 0, "fire_windows": 0,
            "contact_checked": 0, "contact_unchecked": 0, "contact_fired": 0}


def summarize(rows: list[dict]) -> dict:
    """Per robot arm (left / right) and in total over rows (episodes): samples checked / unchecked / fired, episodes
    with a fire; instruments (pan, wipe) the same; and every fire window (cell, arm, t0, t1, regime, dF, Newton, estimate)."""
    by_arm = {s: _blank() for s in SIDES}
    tot = _blank()
    ins: dict = {}
    fires: list = []
    reasons: dict = {}
    c_reasons: dict = {}
    for r in rows or []:
        g = (r or {}).get(KEY) if isinstance(r, dict) else None
        if not isinstance(g, dict) or not isinstance(g.get("arms"), dict):
            continue
        tot["episodes"] += 1
        any_fire = False
        for s, a in g["arms"].items():
            b = by_arm.setdefault(str(s), _blank())
            b["episodes"] += 1
            for k in ("checked", "unchecked", "fired", "fire_windows"):
                b[k] += _int(a.get(k))
                tot[k] += _int(a.get(k))
            if _int(a.get("fired")):
                b["fire_episodes"] += 1
                any_fire = True
                for w in a.get("fires") or []:
                    if isinstance(w, dict) and len(fires) < LIST_MAX:
                        fires.append({"cell": r.get("cell_key"), "arm": s, **w})
            for k, n in (a.get("unchecked_reasons") or {}).items():
                reasons[k] = reasons.get(k, 0) + _int(n)
            ca = a.get("contact") if isinstance(a.get("contact"), dict) else {}
            for k in ("checked", "unchecked", "fired"):
                b["contact_" + k] += _int(ca.get(k))
                tot["contact_" + k] += _int(ca.get(k))
            for k, n in (ca.get("unchecked_reasons") or {}).items():
                c_reasons[k] = c_reasons.get(k, 0) + _int(n)
        tot["fire_episodes"] += int(any_fire)
        for name, v in (g.get("instruments") or {}).items():
            c = ins.setdefault(str(name), {"episodes": 0, "checked": 0, "unchecked": 0, "fired": 0})
            c["episodes"] += 1
            for k in ("checked", "unchecked", "fired"):
                c[k] += _int((v or {}).get(k))
    return {"total": tot, "by_robot_arm": by_arm, "unchecked_reasons": dict(sorted(reasons.items())),
            "contact_unchecked_reasons": dict(sorted(c_reasons.items())), "instruments": ins, "fires": fires}


def write_arm(run: Path, cand_id: str, name: str, tags: dict, rows: list[dict]) -> tuple[Path, Path] | None:
    """The arm's report beside its rows (rounds/<cand>/arms/<name>.wrist-guard.json) and the night's report over every
    experimental arm of the run (wrist-guard-night<k>.json at the run's root). None (no file) when no row has the field."""
    if not any(isinstance(r, dict) and isinstance(r.get(KEY), dict) for r in rows or []):
        return None
    rd = Path(run) / "rounds" / cand_id / "arms"
    rd.mkdir(parents=True, exist_ok=True)
    k = int(tags.get("night") or 0) if isinstance(tags, dict) else 0
    rep = {"v": 1, "candidate": cand_id, "arm": name, "night": k, **summarize(rows)}
    p = rd / f"{name}{ARM_SUFFIX}"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rep, indent=1))
    tmp.replace(p)
    return p, write_night(Path(run), k)


def write_night(run: Path, k: int) -> Path:
    """Per night: per EXPERIMENTAL arm (the round's candidate), each phase arm under it, per robot arm; plus totals."""
    by_cand: dict = {}
    tot = _blank()
    by_arm_tot = {s: _blank() for s in SIDES}
    for f in sorted(Path(run).glob(f"rounds/*/arms/*{ARM_SUFFIX}")):
        try:
            rep = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if int(rep.get("night") or 0) != k:
            continue
        c = by_cand.setdefault(str(rep.get("candidate")), {"total": _blank(), "by_robot_arm": {s: _blank() for s in SIDES},
                                                           "arms": {}, "fires": []})
        c["arms"][str(rep.get("arm"))] = rep.get("total")
        for x, v in (rep.get("total") or {}).items():
            c["total"][x] = c["total"].get(x, 0) + _int(v)
            tot[x] = tot.get(x, 0) + _int(v)
        for s, b in (rep.get("by_robot_arm") or {}).items():
            cs = c["by_robot_arm"].setdefault(s, _blank())
            ts = by_arm_tot.setdefault(s, _blank())
            for x, v in (b or {}).items():
                cs[x] = cs.get(x, 0) + _int(v)
                ts[x] = ts.get(x, 0) + _int(v)
        c["fires"].extend({"phase_arm": rep.get("arm"), **w} for w in rep.get("fires") or [] if isinstance(w, dict))
        c["fires"] = c["fires"][:LIST_MAX]
    p = Path(run) / NIGHT_FILE.format(k=k)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"v": 1, "report": "lab wrist guard (contact-derived read-outs)", "night": k,
                               "by_experimental_arm": by_cand, "by_robot_arm": by_arm_tot, "total": tot}, indent=1))
    tmp.replace(p)
    return p
