#!/usr/bin/env python3
"""Per-arm night timing table for the overseer (jh-l12-basefill, overseer 18:00Z item C), with the spot-reclaim flag
(jh-l12-reclaimflag, overseer ruling 18:32Z Nov 29). Read-only.

    timeout 120 python3 scripts/night_timing.py /data/jane-hegemon/runs/lineage-12 [--json] [--reduced] [--fleet DIR]

One line per night (rounds/<id>/night/night.json and rounds/<id>.n<k>/night/night.json), grouped by arm (champion_g0:
the run's g0-* round; null: a round with null-candidate.json; else candidate), from night.json `timing` (night/run.py
night_timing): the night's finish minute (from its start, the hard cap's clock), the deciding rehearsal, and per
rehearsal its status, first pass done/orders and the minute it came back, repeats done/cells and the minute they came
back, cut repeat cells and repeat orders skipped under rerun_min_s. A night recorded before the field shows "-".

RECLAIM-REDUCED (the ruling: a night whose repeats a spot reclaim cut is flagged and its discordant orders count as
REDUCED, evidence for neither arm; definition in l12-world/reclaimflag.md): a night is flagged when BOTH
  (R) a rehearsal of it (not refused) has cut repeat cells or skipped repeat orders (timing), and
  (L) inside its window [start, start + finish_min] a lane of its rehearsal jobs (events.jsonl lane-launched: candidate,
      night, phase rehearse) was lost by stage/lanes.py ("box left the fleet" / "box unreachable": rounds/*/round.log
      lost lines, events.jsonl lost shift-scored events) on a box that is not on-demand (fleet state.json / status.json
      lifecycle) and that the controller did not stop, terminate or cancel in [t - 30 min, t + 5 min]
      (fleet/mutations.jsonl). "box unreachable" counts only when the box is shown to have stopped: it left the fleet in
      some job of the run within [t - 10, t + 30] min, or it started again after t with no controller start (a
      persistent spot request restarting itself); otherwise it is a network event (printed, never flagged).
Every discordant order of every rehearsal of a flagged night is listed as reduced (timing.rehearsals[].discordant), and
the per-arm summary counts the deciding rehearsals' discordant wins and losses with the reduced ones apart.
`--reduced` prints only the flagged nights, their evidence and their reduced orders. `--json`: the rows (each with its
`reclaim` block; None for a night without a timing block).

Reads only rounds/*/night/night.json, rounds/*/round.log, the run's events.jsonl and the fleet's mutations.jsonl,
state.json, status.json ($FLEET_DIR, default /data/jane-hegemon/fleet; --fleet overrides). Never opens heldout paths."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

RECLAIM_WHY = ("box left the fleet", "box unreachable")
CONTROLLER_OPS = ("stop-instances", "terminate-instances", "cancel-spot-instance-requests")
CTRL_BEFORE_S, CTRL_AFTER_S = 30 * 60, 5 * 60
LOST_LINE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)Z\] lanes: (\S+): lane (\S+) on (\S+) lost: (.*)$")


def arm_of(run: Path, rid: str) -> str:
    base = rid.split(".n")[0]
    if (run / "rounds" / base / "null-candidate.json").exists():
        return "null"
    return "champion_g0" if base.startswith("g0-") else "candidate"


def _ts(x) -> float | None:
    """An ISO time (Z or offset) or epoch -> epoch s; None when unreadable."""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        t = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).timestamp()


def _iso(t: float | None) -> str | None:
    return None if t is None else dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def window(nj: dict) -> tuple[float | None, float | None]:
    """The night's [start, end] in epoch s: timing.started_at (else the hard cap's deadline minus its cap), plus the
    finish minute (else wall_s)."""
    t = nj.get("timing") or {}
    hc = nj.get("hard_cap") or {}
    start = _ts(t.get("started_at"))
    if start is None and _ts(hc.get("deadline")) is not None and hc.get("cap_min"):
        start = _ts(hc.get("deadline")) - 60.0 * float(hc["cap_min"])
    if start is None:
        return None, None
    dur = 60.0 * float(t["finish_min"]) if t.get("finish_min") is not None else float(nj.get("wall_s") or 0)
    return start, start + dur


def nights(run: Path) -> list[dict]:
    out = []
    for p in sorted((run / "rounds").glob("*/night/night.json")):
        rid = p.parents[1].name
        m = re.fullmatch(r"(.+?)(?:\.n(\d+))?", rid)
        try:
            nj = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        t0, t1 = window(nj)
        out.append({"arm": arm_of(run, rid), "round": m.group(1), "night": int(m.group(2) or 0),
                    "shipped": nj.get("shipped"), "wall_min": round(float(nj.get("wall_s") or 0) / 60.0, 1),
                    "start": _iso(t0), "end": _iso(t1), "timing": nj.get("timing")})
    return sorted(out, key=lambda x: (x["arm"], x["round"], x["night"]))


# the lane-loss evidence ----------------------------------------------------------------------------------------------
def lane_records(run: Path) -> tuple[dict, list[dict], dict]:
    """events.jsonl: rehearsal lanes {lane: {candidate, night, arm, box, box_name, ts}} (lane-launched), the lost
    rehearsal cells [{ts, candidate, night, arm, box, lane, why}] (shift-scored with invalid_reason "lost: ...") and,
    for every phase, the times each box "left the fleet" {box: [epoch, ...]} (corroborates an unreachable box)."""
    lanes: dict = {}
    lost: list = []
    left: dict = {}
    p = run / "events.jsonl"
    if not p.is_file():
        return lanes, lost, left
    with p.open(errors="replace") as f:
        for line in f:
            if '"lane-launched"' not in line and '"lost: ' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if str(e.get("invalid_reason") or "").startswith("lost: box left the fleet") and e.get("box"):
                left.setdefault(e["box"], []).append(_ts(e.get("ts")) or 0.0)
            if e.get("phase") != "rehearse":
                continue
            rec = {"candidate": e.get("candidate"), "night": int(e.get("night") or 0), "arm": e.get("arm"),
                   "box": e.get("box"), "lane": e.get("lane"), "ts": _ts(e.get("ts"))}
            if e.get("event") == "lane-launched" and e.get("lane"):
                lanes[e["lane"]] = {**rec, "box_name": e.get("box_name")}
            elif e.get("event") == "shift-scored" and str(e.get("invalid_reason") or "").startswith("lost: "):
                lost.append({**rec, "why": str(e["invalid_reason"])[len("lost: "):], "cell": e.get("cell"),
                             "source": "events"})
    return lanes, lost, left


def log_losses(run: Path, lanes: dict) -> list[dict]:
    """rounds/*/round.log lost-lane lines of the rehearsal lanes in `lanes` (also lanes whose cell had not started). The
    line has the time of day only: the date is the lane's launch date (the next day when earlier than the launch)."""
    out = []
    for p in sorted((run / "rounds").glob("*/round.log")):
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if " lost: " not in line:
                continue
            m = LOST_LINE.match(line)
            if not m or m.group(5) not in lanes:
                continue
            ln = lanes[m.group(5)]
            if ln["ts"] is None:
                continue
            day = dt.datetime.fromtimestamp(ln["ts"], dt.timezone.utc).replace(
                hour=int(m.group(1)), minute=int(m.group(2)), second=int(m.group(3)), microsecond=0)
            t = day.timestamp()
            if t < ln["ts"] - 60:
                t += 86400.0
            out.append({"candidate": ln["candidate"], "night": ln["night"], "arm": ln["arm"], "box": m.group(6),
                        "lane": m.group(5), "ts": t, "why": m.group(7), "cell": None, "source": "round.log"})
    return out


def fleet_facts(fleet: Path) -> tuple[dict, dict, dict, dict, dict]:
    """(lifecycle {id: spot / on-demand}, names {id: name}, controller stops {id: [epoch, ...]}, controller starts
    {id: [epoch, ...]}, the box's last start {id: epoch} (state.json started_at / last_start_at))."""
    life, names, ctrl, starts, last_start = {}, {}, {}, {}, {}
    for fn in ("status.json", "state.json"):   # state.json last: it keeps every box ever seen
        try:
            s = json.loads((fleet / fn).read_text())
        except (OSError, ValueError):
            continue
        boxes = s.get("boxes") or {}
        for b in (boxes.values() if isinstance(boxes, dict) else boxes):
            if isinstance(b, dict) and b.get("id"):
                if b.get("lifecycle"):
                    life[b["id"]] = b["lifecycle"]
                if b.get("name"):
                    names[b["id"]] = b["name"]
                st = max(float(b.get("started_at") or 0), float(b.get("last_start_at") or 0))
                if st:
                    last_start[b["id"]] = st
    p = fleet / "mutations.jsonl"
    if p.is_file():
        with p.open(errors="replace") as f:
            for line in f:
                if not any(op in line for op in CONTROLLER_OPS + ("start-instances",)):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if int(e.get("rc") or 0) != 0:
                    continue
                op = str(e.get("op", ""))
                into = (ctrl if any(op.endswith(o) for o in CONTROLLER_OPS)
                        else starts if op.endswith("start-instances") else None)
                for i in (e.get("ids") or []) if into is not None else []:
                    into.setdefault(i, []).append(float(e.get("ts") or 0))
    return life, names, ctrl, starts, last_start


def classify(loss: dict, facts: dict) -> tuple[bool, str]:
    """-> (a reclaim?, why not / what). `facts`: lifecycle, ctrl, starts, last_start (fleet_facts) and left (box ->
    times it left the fleet in any job of the run, lane_records)."""
    if not any(loss["why"].startswith(w) for w in RECLAIM_WHY):
        return False, f"not a box loss ({loss['why']})"
    b, t = loss["box"], loss["ts"]
    lc = facts["life"].get(b, "unknown")
    if lc == "on-demand":
        return False, "on-demand box lost (not a spot reclaim)"
    stops = [x for x in facts["ctrl"].get(b, []) if t - CTRL_BEFORE_S <= x <= t + CTRL_AFTER_S]
    if stops:
        return False, f"controller stop/terminate at {_iso(min(stops))}"
    if loss["why"].startswith("box left the fleet"):
        return True, f"spot reclaim (left the fleet, no controller stop; lifecycle {lc})"
    # "box unreachable": a reclaim only when the box is shown to have stopped: it also left the fleet in some job of
    # the run within [t - 10, t + 30] min, or it started again after t with no controller start (a persistent spot
    # request restarting itself). Otherwise a network event (Nov 24 22:15Z: 9 boxes in 3 regions in 3 min).
    if any(t - 600 <= x <= t + 1800 for x in facts["left"].get(b, [])):
        return True, f"spot reclaim (unreachable, then left the fleet; lifecycle {lc})"
    st = facts["last_start"].get(b)
    if st and t < st <= t + 6 * 3600 and not any(t <= x <= st + 300 for x in facts["starts"].get(b, [])):
        return True, f"spot reclaim (unreachable, restarted by itself at {_iso(st)}; lifecycle {lc})"
    return False, "unreachable, not shown to have stopped (a network event unless shown otherwise)"


def night_losses(row: dict, losses: list[dict], facts: dict) -> tuple[list, list]:
    """The night's lost rehearsal lanes inside its window, per box: (reclaims, other losses)."""
    t0, t1 = _ts(row["start"]), _ts(row["end"])
    if t0 is None:
        return [], []
    mine = [x for x in losses if x["candidate"] == row["round"] and x["night"] == row["night"]
            and x["ts"] is not None and t0 <= x["ts"] <= t1]
    by: dict = {}
    for x in sorted(mine, key=lambda x: x["ts"]):
        ok, what = classify(x, facts)
        g = by.setdefault((x["box"], ok), {
            "box": x["box"], "box_name": facts["names"].get(x["box"]),
            "lifecycle": facts["life"].get(x["box"], "unknown"),
            "reclaim": ok, "what": what, "first_lost": _iso(x["ts"]), "at_min": round((x["ts"] - t0) / 60.0, 1),
            "why": x["why"], "lanes_lost": [], "started_cells_lost": 0, "arms": []})
        if x["lane"] not in g["lanes_lost"]:
            g["lanes_lost"].append(x["lane"])
        if x["source"] == "events":
            g["started_cells_lost"] += 1
        if x["arm"] not in g["arms"]:
            g["arms"].append(x["arm"])
    rec = [g for g in by.values() if g["reclaim"]]
    oth = [g for g in by.values() if not g["reclaim"]]
    return rec, oth


def repeats_cut(t: dict) -> list[dict]:
    """(R): the rehearsals with cut repeat cells or skipped repeat orders."""
    out = []
    for x in t.get("rehearsals") or []:
        if x.get("status") == "refused":
            continue
        rp = x.get("repeats") or {}
        if int(rp.get("cut") or 0) > 0 or int(rp.get("skipped_orders") or 0) > 0:
            out.append({"n": x.get("n"), "status": x.get("status"), "cells_cut": int(rp.get("cut") or 0),
                        "orders_skipped": int(rp.get("skipped_orders") or 0), "orders": int(rp.get("orders") or 0),
                        "ended_min": x.get("ended_min")})
    return out


def reduced_orders(t: dict) -> list[dict]:
    """Every discordant order of every rehearsal of the night (timing.rehearsals[].discordant)."""
    out = []
    for x in t.get("rehearsals") or []:
        if x.get("status") == "refused":
            continue
        d = x.get("discordant")
        if d is None:   # recorded before the field: the count only
            out.append({"rehearsal": x.get("n"), "unlisted": int((x.get("repeats") or {}).get("orders") or 0)})
            continue
        for o in d:
            out.append({"rehearsal": x.get("n"), "order": f"{o['scenario']}#{o['seed']}", "first": o.get("first"),
                        "result": o.get("result"), "repeats_unfinished": o.get("repeats_unfinished")})
    return out


def flag(rows: list[dict], run: Path, fleet: Path) -> list[dict]:
    """Adds `reclaim` {reduced, repeats_cut, reclaims, lost_other, reduced_orders} to every row with a timing block."""
    lanes, lost, left = lane_records(run)
    losses = lost + log_losses(run, lanes)   # a lost started cell is in both: lanes counted once, cells from events
    life, names, ctrl, starts, last_start = fleet_facts(fleet)
    facts = {"life": life, "names": names, "ctrl": ctrl, "starts": starts, "last_start": last_start, "left": left}
    for r in rows:
        t = r["timing"]
        if not t:
            r["reclaim"] = None
            continue
        rec, oth = night_losses(r, losses, facts)
        cut = repeats_cut(t)
        red = bool(rec) and bool(cut)
        r["reclaim"] = {"reclaim_reduced": red, "repeats_cut": cut, "reclaims": rec, "lost_other": oth,
                        "reduced_orders": reduced_orders(t) if red else []}
    return rows


def tallies(rows: list[dict]) -> dict:
    """Per arm: nights, flagged nights, and the deciding rehearsals' discordant wins / losses (the majority result the
    night counted), with the orders of flagged nights counted as reduced instead (every rehearsal's)."""
    out: dict = {}
    for r in rows:
        a = out.setdefault(r["arm"], {"nights": 0, "reclaim_reduced": 0, "disc_wins": 0, "disc_losses": 0,
                                      "disc_none": 0, "reduced": 0, "unlisted": 0})
        a["nights"] += 1
        t, rc = r["timing"] or {}, r.get("reclaim") or {}
        if rc.get("reclaim_reduced"):
            a["reclaim_reduced"] += 1
            a["reduced"] += sum(1 for o in rc["reduced_orders"] if "order" in o)
            a["unlisted"] += sum(o.get("unlisted", 0) for o in rc["reduced_orders"])
            continue
        dec = next((x for x in t.get("rehearsals") or [] if x.get("n") == t.get("deciding_rehearsal")), None)
        for o in (dec or {}).get("discordant") or []:
            k = {"win": "disc_wins", "loss": "disc_losses"}.get(o.get("result"), "disc_none")
            a[k] += 1
    return out


def fmt(x) -> str:
    return "-" if x is None else str(x)


def lines(rows: list[dict]) -> list[str]:
    out = []
    arm = None
    for r in rows:
        if r["arm"] != arm:
            arm = r["arm"]
            out.append(f"## {arm}")
            out.append("round  night  finish_min  shipped  deciding  rehearsals (n status fp done/orders @min, "
                       "rep done/cells @min, cut, skipped)")
        t = r["timing"] or {}
        rehs = []
        for x in t.get("rehearsals") or []:
            if x.get("status") == "refused":
                rehs.append(f"#{x['n']} refused")
                continue
            fp, rp = x["first_pass"], x["repeats"]
            rehs.append(f"#{x['n']} {x['status']} fp {fp['done']}/{fp['orders']} @{fmt(x.get('first_pass_done_min'))}, "
                        f"rep {rp['done']}/{rp['cells']} @{fmt(x.get('repeats_done_min'))}, cut {rp['cut']}, "
                        f"skipped {rp['skipped_orders']}")
        rc = r.get("reclaim") or {}
        mark = ("  RECLAIM-REDUCED" if rc.get("reclaim_reduced") else
                "  (reclaim, no repeats cut)" if rc.get("reclaims") else "")
        out.append(f"{r['round']}  {r['night']}  {fmt(t.get('finish_min', r['wall_min']))}  {fmt(r['shipped'])}  "
                   f"{fmt(t.get('deciding_rehearsal'))}  " + ("; ".join(rehs) if rehs else "-") + mark)
    return out


def reduced_lines(rows: list[dict]) -> list[str]:
    out = []
    flagged = [r for r in rows if (r.get("reclaim") or {}).get("reclaim_reduced")]
    out.append(f"### reclaim-reduced nights: {len(flagged)}")
    for r in flagged:
        rc = r["reclaim"]
        out.append(f"{r['arm']}  {r['round']}  night {r['night']}  ({r['start']} .. {r['end']})")
        for g in rc["reclaims"]:
            out.append(f"  reclaim: box {g['box']} ({fmt(g['box_name'])}, {g['lifecycle']}) lost {g['first_lost']} "
                       f"(min {g['at_min']}): {g['why']}; lanes lost {len(g['lanes_lost'])}, started cells requeued "
                       f"{g['started_cells_lost']}; arms {', '.join(a for a in g['arms'] if a)}")
        for c in rc["repeats_cut"]:
            out.append(f"  repeats cut: rehearsal #{c['n']} ({c['status']}): {c['cells_cut']} repeat cells cut, "
                       f"{c['orders_skipped']} repeat orders skipped, of {c['orders']} discordant orders")
        listed = [o for o in rc["reduced_orders"] if "order" in o]
        out.append(f"  reduced orders ({len(listed)}; evidence for neither arm):")
        for o in rc["reduced_orders"]:
            if "order" in o:
                out.append(f"    #{o['rehearsal']}  {o['order']}  first {o['first']}  night counted {o['result']}  "
                           f"repeats unfinished {o['repeats_unfinished']}")
            else:
                out.append(f"    #{o['rehearsal']}  {o['unlisted']} discordant orders (not listed: recorded before "
                           "timing.discordant)")
    return out


def summary_lines(rows: list[dict]) -> list[str]:
    out = ["### per arm: deciding rehearsals' discordant orders (reclaim-reduced nights' orders apart)",
           "arm  nights  reclaim_reduced  wins  losses  none  reduced"]
    for a, x in sorted(tallies(rows).items()):
        out.append(f"{a}  {x['nights']}  {x['reclaim_reduced']}  {x['disc_wins']}  {x['disc_losses']}  "
                   f"{x['disc_none']}  {x['reduced']}" + (f" (+{x['unlisted']} unlisted)" if x["unlisted"] else ""))
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    run = Path(argv[0])
    fleet = Path(os.environ.get("FLEET_DIR", "/data/jane-hegemon/fleet"))
    if "--fleet" in argv[1:]:
        i = argv.index("--fleet")
        if i + 1 >= len(argv):
            print("--fleet needs a directory", file=sys.stderr)
            return 2
        fleet = Path(argv[i + 1])
    rows = flag(nights(run), run, fleet)
    if "--json" in argv[1:]:
        print(json.dumps(rows if "--reduced" not in argv[1:] else
                         [r for r in rows if (r.get("reclaim") or {}).get("reclaim_reduced")], indent=1))
    elif not rows:
        print("no night.json under rounds/")
    elif "--reduced" in argv[1:]:
        print("\n".join(reduced_lines(rows)))
    else:
        print("\n".join(lines(rows) + [""] + summary_lines(rows) + [""] + reduced_lines(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
