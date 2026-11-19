"""Burn rate, runway and the burn alert, from the honest spend history (scripts/spend.py, docs/operations/spend.md).

Called by scripts/spend.py on every run (timer jh-spend, every 15 min), before it writes total.json:

  burn      the honest total's slope over a trailing window: (total now - total at the last history row at or
            before now - W) / the hours between them, for W = 6 h (the headline) and 24 h (context). A window is
            only reported when the history covers at least half of it. Split the same way per category: fleet
            (gpu_boxes + cpu_boxes + ebs + ipv4), LLM (jane_nights + jane_realtime + jev + drafter), other
            (vlm_train + vlm_infer: the look skill's SageMaker jobs and labelling calls, shown as `VLM jobs`).
  run-rate  what the fleet controller says its boxes accrue now (fleet/status.json usd_h_total, the number
            `python3 -m fleet status` prints), reported separately: an instant, not a slope.
  runway    (stop_at - total) / burn_6h hours to the hard stop ($9,200), and (alert_at - total) / burn_6h to the
            $8,000 alert line; projected dates in ET (Felipe reads ET).
  alert     6 h burn over $45/h: ALERT-BURN45 (ts, burn, top contributors) + one `spend-burn-alert` event in the
            driver's running lineage's events.jsonl. Once per crossing; re-armed when the 6 h burn stays below
            $40/h for 2 h (then ALERT-BURN45 is removed; every firing stays in burn-alerts.jsonl). No other side
            effect: no STOP, no hold.

Stdlib only; never raises into spend.py (the caller wraps it too).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

FLEET_CATS = ("gpu_boxes", "cpu_boxes", "ebs", "ipv4")
LLM_CATS = ("jane_nights", "jane_realtime", "jev", "drafter")
OTHER_CATS = ("vlm_train", "vlm_infer")
WINDOWS_H = (6, 24)
MIN_COVER = 0.5                  # a window needs history over at least half its length
BURN_ALERT_USD_H = float(os.environ.get("JH_BURN_ALERT_USD_H", "45"))
REARM_BELOW_USD_H = float(os.environ.get("JH_BURN_REARM_USD_H", "40"))
REARM_H = 2.0
ALERT_NAME = "ALERT-BURN45"
ET = "America/New_York"


def _ts(s) -> float | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None


def _iso(t: float | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def et_text(t: float | None) -> str:
    """`Nov 27 3 PM ET` (rounded to the nearest hour, America/New_York)."""
    if t is None:
        return "—"
    t = round(t / 3600) * 3600
    try:
        from zoneinfo import ZoneInfo
        d = datetime.fromtimestamp(t, ZoneInfo(ET))
    except Exception:  # noqa: BLE001 - no tz database (a slim CI image): the US Eastern rule by hand
        d = datetime.fromtimestamp(t + _et_offset_h(t) * 3600, timezone.utc)
    return f"{d:%b} {d.day} {d.hour % 12 or 12} {'AM' if d.hour < 12 else 'PM'} ET"


def _et_offset_h(t: float) -> int:
    """UTC offset of America/New_York at t: EDT (-4) from the second Sunday of March 2 AM EST to the first Sunday of
    November 2 AM EDT, else EST (-5)."""
    y = datetime.fromtimestamp(t, timezone.utc).year

    def sunday(month: int, nth: int) -> float:
        d1 = datetime(y, month, 1, tzinfo=timezone.utc)
        day = 1 + (6 - d1.weekday()) % 7 + 7 * (nth - 1)
        return datetime(y, month, day, tzinfo=timezone.utc).timestamp()

    start, end = sunday(3, 2) + 7 * 3600, sunday(11, 1) + 6 * 3600
    return -4 if start <= t < end else -5


def load_history(path: Path) -> list[dict]:
    """history.jsonl rows with a parsed `t`, oldest first (a torn or foreign line is skipped)."""
    out = []
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        t = _ts(r.get("as_of")) if isinstance(r, dict) else None
        if t is not None and isinstance(r.get("total"), (int, float)):
            out.append({**r, "t": t})
    out.sort(key=lambda r: r["t"])
    return out


def _group(cats: dict, keys) -> float:
    return sum(float(cats.get(k) or 0.0) for k in keys)


def window(rows: list[dict], now_row: dict, hours: float) -> dict | None:
    """The slope of the honest total over the trailing `hours`, or None without enough history."""
    t1 = now_row["t"]
    base = None
    for r in rows:
        if r["t"] <= t1 - hours * 3600:
            base = r
        else:
            break
    if base is None:   # history shorter than the window: the oldest row, if it covers enough of it
        older = [r for r in rows if r["t"] < t1]
        if not older or (t1 - older[0]["t"]) < MIN_COVER * hours * 3600:
            return None
        base = older[0]
    span = (t1 - base["t"]) / 3600
    if span <= 0:
        return None
    c0, c1 = base.get("by_category") or {}, now_row.get("by_category") or {}

    def rate(keys):
        return round((_group(c1, keys) - _group(c0, keys)) / span, 2)

    out = {"hours": round(span, 2), "from": base.get("as_of"), "to": now_row.get("as_of"),
           "usd": round(float(now_row["total"]) - float(base["total"]), 2),
           "usd_h": round((float(now_row["total"]) - float(base["total"])) / span, 2),
           "fleet_usd_h": rate(FLEET_CATS), "llm_usd_h": rate(LLM_CATS), "other_usd_h": rate(OTHER_CATS),
           "by_category_usd_h": {k: rate((k,)) for k in sorted(set(c0) | set(c1)) if abs(rate((k,))) >= 0.005}}
    b0, b1 = base.get("by_campaign"), now_row.get("by_campaign")
    if isinstance(b0, dict) and isinstance(b1, dict):
        out["by_campaign_usd_h"] = {k: round((float(v or 0) - float(b0.get(k) or 0)) / span, 2)
                                    for k, v in sorted(b1.items()) if abs(float(v or 0) - float(b0.get(k) or 0)) > 1e-6}
    return out


def fleet_run_rate(status_path: Path) -> dict | None:
    """fleet/status.json: usd_h_total (what `python3 -m fleet status` reports) and $/h by campaign (running boxes)."""
    try:
        st = json.loads(status_path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict) or st.get("usd_h_total") is None:
        return None
    by: dict[str, float] = {}
    boxes = st.get("boxes") or []
    for b in boxes if isinstance(boxes, list) else []:
        if isinstance(b, dict) and b.get("state") in ("running", "pending") and b.get("usd_h"):
            k = b.get("campaign") or "unknown"
            by[k] = round(by.get(k, 0.0) + float(b["usd_h"]), 3)
    ts = st.get("ts")
    return {"usd_h": round(float(st["usd_h_total"]), 2),
            "as_of": _iso(float(ts)) if isinstance(ts, (int, float)) else (ts if isinstance(ts, str) else None),
            "by_campaign": dict(sorted(by.items(), key=lambda kv: -kv[1]))}


def _days(h: float | None) -> str:
    return "—" if h is None else f"{h / 24:.1f} days"


def line(r: dict) -> str:
    """runway: 8.4 days at $42/h (6 h burn; fleet $38/h, LLM $4/h) → hard stop ~Nov 27 3 PM ET; $8,000 alert in
    6.9 days (24 h burn $35/h; fleet run-rate now $20/h)"""
    b6, b24, rr = r.get("burn_6h"), r.get("burn_24h"), r.get("fleet_run_rate")
    tail = []
    if b24:
        tail.append(f"24 h burn ${b24['usd_h']:,.0f}/h")
    if rr:
        tail.append(f"fleet run-rate now ${rr['usd_h']:,.0f}/h")
    ctx = f" ({'; '.join(tail)})" if tail else ""
    if not b6:
        return f"— (under {MIN_COVER * WINDOWS_H[0]:g} h of spend history){ctx}"
    split = f"fleet ${b6['fleet_usd_h']:,.0f}/h, LLM ${b6['llm_usd_h']:,.0f}/h"
    if abs(b6.get("other_usd_h") or 0) >= 0.5:
        split += f", VLM jobs ${b6['other_usd_h']:,.0f}/h"
    if r.get("over_stop"):
        return f"none: over the ${r['stop_at']:,.0f} hard stop (6 h burn ${b6['usd_h']:,.0f}/h; {split}){ctx}"
    if b6["usd_h"] <= 0:
        return f"no burn over the last 6 h (${b6['usd_h']:,.2f}/h; {split}){ctx}"
    alert = (f"${r['alert_at']:,.0f} alert passed" if r.get("hours_to_alert") == 0
             else f"${r['alert_at']:,.0f} alert in {_days(r.get('hours_to_alert'))}")
    flag = f"; burn over ${BURN_ALERT_USD_H:.0f}/h (ALERT-BURN45)" if (r.get("burn_alert") or {}).get("active") else ""
    return (f"{_days(r.get('hours_to_stop'))} at ${b6['usd_h']:,.0f}/h (6 h burn; {split}) → hard stop "
            f"~{r.get('stop_eta_et')}; {alert}{flag}{ctx}")


def compute(t: dict, history: Path, status_path: Path, stop_at: float, alert_at: float) -> dict:
    """The runway block for total.json (no side effects). `t` is the run's total (not yet in the history)."""
    now_t = _ts(t.get("as_of")) or datetime.now(timezone.utc).timestamp()
    rows = [r for r in load_history(history) if r["t"] < now_t]
    now_row = {"t": now_t, "as_of": t.get("as_of"), "total": float(t["total"]),
               "by_category": t.get("by_category") or {},
               "by_campaign": {k: v.get("total") for k, v in (t.get("by_campaign") or {}).items() if isinstance(v, dict)}}
    r: dict = {"as_of": t.get("as_of"), "method": "slope of the honest total over the trailing window (history.jsonl)",
               "stop_at": stop_at, "alert_at": alert_at, "total": float(t["total"]),
               "burn_alert_usd_h": BURN_ALERT_USD_H, "rearm_below_usd_h": REARM_BELOW_USD_H, "rearm_h": REARM_H}
    for h in WINDOWS_H:
        r[f"burn_{h}h"] = window(rows, now_row, h)
    r["fleet_run_rate"] = fleet_run_rate(status_path)
    b6 = r["burn_6h"]
    total = float(t["total"])
    r["over_stop"] = total >= stop_at
    r["hours_to_stop"] = r["hours_to_alert"] = r["stop_eta"] = r["alert_eta"] = None
    if b6 and b6["usd_h"] > 0 and not r["over_stop"]:
        r["hours_to_stop"] = round((stop_at - total) / b6["usd_h"], 1)
        r["hours_to_alert"] = round(max(0.0, alert_at - total) / b6["usd_h"], 1)
        r["stop_eta"] = _iso(now_t + r["hours_to_stop"] * 3600)
        r["alert_eta"] = _iso(now_t + r["hours_to_alert"] * 3600)
    r["days_to_stop"] = None if r["hours_to_stop"] is None else round(r["hours_to_stop"] / 24, 2)
    r["days_to_alert"] = None if r["hours_to_alert"] is None else round(r["hours_to_alert"] / 24, 2)
    r["stop_eta_et"] = et_text(_ts(r["stop_eta"])) if r["stop_eta"] else None
    r["alert_eta_et"] = et_text(_ts(r["alert_eta"])) if r["alert_eta"] else None
    return r


def contributors(r: dict) -> dict:
    b6 = r.get("burn_6h") or {}
    rr = r.get("fleet_run_rate") or {}
    camp = b6.get("by_campaign_usd_h") or {}
    return {"burn_6h_usd_h": b6.get("usd_h"), "fleet_usd_h": b6.get("fleet_usd_h"), "llm_usd_h": b6.get("llm_usd_h"),
            "other_usd_h": b6.get("other_usd_h"),
            "burn_6h_by_category": dict(sorted((b6.get("by_category_usd_h") or {}).items(), key=lambda kv: -kv[1])),
            "fleet_run_rate_usd_h": rr.get("usd_h"),
            "fleet_run_rate_by_campaign": dict(list((rr.get("by_campaign") or {}).items())[:8]),
            "burn_6h_by_campaign": dict(sorted(camp.items(), key=lambda kv: -kv[1])[:8])}


def burn_alert(r: dict, out: Path, lineage: Path | None) -> dict:
    """The once-per-crossing alert (module doc). State in out/burn-alert.json; returns the state for total.json."""
    sp = out / "burn-alert.json"
    try:
        st = json.loads(sp.read_text())
    except (OSError, ValueError):
        st = {}
    st = {"armed": st.get("armed", True), "fired_at": st.get("fired_at"), "fired_burn": st.get("fired_burn"),
          "below_since": st.get("below_since"), "lineage": st.get("lineage")}
    b6 = r.get("burn_6h")
    now_t = _ts(r.get("as_of")) or datetime.now(timezone.utc).timestamp()
    if b6 is not None:
        burn = float(b6["usd_h"])
        if st["armed"] and burn > BURN_ALERT_USD_H:
            top = contributors(r)
            msg = (f"6 h burn ${burn:,.2f}/h passed ${BURN_ALERT_USD_H:.0f}/h (fleet ${b6['fleet_usd_h']:,.2f}/h, "
                   f"LLM ${b6['llm_usd_h']:,.2f}/h; fleet run-rate now "
                   f"${(r.get('fleet_run_rate') or {}).get('usd_h') or 0:,.2f}/h); runway {line(r)}")
            body = {"ts": r.get("as_of"), "burn_usd_h": burn, "threshold_usd_h": BURN_ALERT_USD_H, "window_h": 6,
                    "total": r.get("total"), "stop_at": r.get("stop_at"), "days_to_stop": r.get("days_to_stop"),
                    "stop_eta": r.get("stop_eta"), "stop_eta_et": r.get("stop_eta_et"), "contributors": top,
                    "lineage": lineage.name if lineage else None, "summary": msg}
            (out / ALERT_NAME).write_text(json.dumps(body, indent=1) + "\n")
            with open(out / "burn-alerts.jsonl", "a") as f:
                f.write(json.dumps({**body, "kind": "fired"}) + "\n")
            if lineage is not None:
                ev = {"ts": datetime.fromtimestamp(now_t, timezone.utc).isoformat(timespec="milliseconds")
                      .replace("+00:00", "Z"), "event": "spend-burn-alert", "side": "system", "actor": "spend-tracker",
                      "burn_usd_h": burn, "threshold_usd_h": BURN_ALERT_USD_H, "window_h": 6,
                      "fleet_usd_h": b6["fleet_usd_h"], "llm_usd_h": b6["llm_usd_h"],
                      "fleet_run_rate_usd_h": top["fleet_run_rate_usd_h"],
                      "fleet_run_rate_by_campaign": top["fleet_run_rate_by_campaign"],
                      "days_to_stop": r.get("days_to_stop"), "stop_eta": r.get("stop_eta"), "summary": msg}
                with open(lineage / "events.jsonl", "a") as f:     # one line, O_APPEND: never torn by another writer
                    f.write(json.dumps(ev) + "\n")
            st.update(armed=False, fired_at=r.get("as_of"), fired_burn=burn, below_since=None,
                      lineage=lineage.name if lineage else None)
        elif not st["armed"]:
            if burn < REARM_BELOW_USD_H:
                st["below_since"] = st["below_since"] or r.get("as_of")
                if now_t - (_ts(st["below_since"]) or now_t) >= REARM_H * 3600:
                    with open(out / "burn-alerts.jsonl", "a") as f:
                        f.write(json.dumps({"ts": r.get("as_of"), "kind": "re-armed", "burn_usd_h": burn,
                                            "below_since": st["below_since"]}) + "\n")
                    (out / ALERT_NAME).unlink(missing_ok=True)
                    st.update(armed=True, below_since=None)
            else:
                st["below_since"] = None
    tmp = out / "burn-alert.json.tmp"
    tmp.write_text(json.dumps(st, indent=1) + "\n")
    os.replace(tmp, sp)
    return {**st, "active": not st["armed"]}
