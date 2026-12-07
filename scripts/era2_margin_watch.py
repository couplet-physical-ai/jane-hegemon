#!/usr/bin/env python3
"""D102: the lineage always wins. Run every 2 min by the user timer jh-era2-margin.timer (scripts/systemd/,
CPUQuota=20%). Two duties, both decided by pure, unit-tested functions (scripts/tests/test_era2_margin_watch.py):

A. Lineage first (plan(), Hegemon Nov 23 ~22:00Z): when the active lineage (active_lineage(): 8 then 9 ...) cannot top up because Era-2 boxes hold the G quota
   it would use, release exactly the Era-2 capacity the lineage can use. Inputs: fleet status, the lineage's
   capacity.json (od_floor = floor, lanes_target = target), the warm pool's LAST attempt (the last `fleet up` block in
   fleet/warm.log: lanes wanted/existing/shortfall, `skip-start ... no G <market> headroom in <region>`, `up: no
   headroom`, quota codes) and the Era-2 bookings (era2/bookings.json).
     1. live >= floor + 6: nothing. Under target with a quota-blocked top-up: ONE line per episode (warm attempt) to
        era2/box-share.txt and the log, no action.
     2. live < floor + 6 and the last top-up was blocked for quota/headroom: release ONE Era-2 box per run, at most one
        per 6 min and one per warm attempt (the next attempt shows whether it helped; a release whose box is still up
        6 min later no longer holds the gate). The refusal picks region and market: a skip-start of an on-demand box
        in R -> an Era-2 on-demand box in R; a spot shortfall -> an Era-2 spot box in a region where the lineage runs
        spot (the region of its most recently lost box first, us-east-1 last: its margin rule). Order: no live
        booking; else bookings all non-final; else fewest final lanes, least time run. Only g-family boxes of >= 32
        vCPU (a g7.8xlarge replacement needs 32). Never the Tokyo pool (ap-northeast-1), never jh-era2-final unless
        the refusal was us-east-1 on-demand.
     3. live < floor: as 2, up to two boxes per run.
   Release = a line to era2/box-share.txt (box, owner, why), its bookings moved to bookings.json `ended` with reason
   "released for the lineage", then the box re-described (tags exowatt:controller=jane-hegemon and exowatt:lane-pool
   jh-era2-*, never jh-l1/jh-night/jh-mj/jh-parity) and terminated by the fleet's own path (`python3 -m fleet down
   --box ID --terminate --unreachable-ok` as a transient unit: guard permit, persistent spot request cancelled
   first, D18 tenant rule), and the freed vCPU held for the lineage for 35 min in fleet/lineage-hold.json (only
   jh-era2-* plans subtract it, fleet.quota.lineage_holds). It never launches anything and never touches the lineage's boxes: the driver's warm
   pool uses the freed quota at its next attempt (scripts/lineages.py WARM_EVERY_S: one `fleet up` per 30 min).
B. The D102 point 5 tripwire (decide()): terminate `jh-era2-final` when live < floor + 6, a lineage launch was refused
   with an AWS quota code in new fleet/warm.log / lineage.log lines or driver/LAST.md, or the floor is unknown.
   In the same run it comes AFTER a useful release of A (the log names the release expected to help).
Fleet status older than 20 min: nothing at all, logged loudly (a stale file is not evidence the lineage needs quota).
C. Whose evidence (lineage_phase(), Dec 7 2026, the L13 -> L14 freeze): an ended lineage (ended.json, written after
   its final) has no margin left to keep: no release and no tripwire until the next lineage is frozen. A frozen, not yet
   started lineage keeps B. Otherwise B (decide()) is D102 point 5 exactly as before (live < floor + 6, or a quota code).
D. Release evidence is bound to the lineage AND the attempt (attempt_evidence(), v3 after astra2's HOLD on 3bd5f153):
   fleet/warm.log is shared and carries neither a lineage nor a time, so its last block counts for A only when lineage
   N's OWN driver.json records the attempt (warm.last_up, warm.result) and that attempt is fresh and completed:
     - warm.last_up parses, is not in the future, and is at most WARM_FRESH_S old;
     - warm.result is exactly "started jh-warm-lineage-N" (that lineage's unit started; "... failed to start", another
       unit or no result: no release);
     - fleet/warm.log was last written at or after last_up and not in the future, and ends with the attempt's `up: `
       line (nothing after it: a block still being written, or later lines, is not a completed attempt);
     - the block's `lanes wanted` equals the attempt's lanes (warm.up_to, else warm.planned).
   A gpu kind restore (warm.kind_up) records no result and no lanes: it is never release evidence. Anything else: no
   release (A waits, the log says why); B is unchanged.
E. Release block (v4, astra r3 HOLD on 073086c3 + overseer ruling Dec 7 2026): part D's binding is not enough on a
   shared log. fleet/warm.log is written by both scripts/lineages.py warm_up (the ordinary top-up) and warm_up_types
   (a GPU-kind restore, whose total lanes_now + missing * per can equal the ordinary target): a newer kind restore's
   refusal appended after the lineage's own ordinary `ok` block passes every part D check. An ordinary release needs
   a SAME-ATTEMPT COMPLETION RECORD (the ordinary dispatch's own completed refusal, tied to that invocation), and
   warm.log cannot carry one without a driver change, which is not allowed. So ORDINARY_RELEASES is off: A still
   computes plan() and LOGS each `RELEASE BLOCKED ...: would release <box> ...` line (stdout and, live, the watch's
   own log), and does nothing else: no terminate, no booking ended, no hold, no box-share RELEASED line, no release
   gate state. B (decide(), D102 point 5), C (ended: no trip) and the frozen/unstarted legacy rule are unchanged.

    python3 scripts/era2_margin_watch.py [--dry-run]
"""
from __future__ import annotations

import argparse
import calendar
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("JH_DATA", "/data/jane-hegemon"))
REPO = Path(__file__).resolve().parent.parent
CAMPAIGN = "jh-era2-final"
LINEAGE_CAMPAIGN = "jh-l1"
ERA2_PREFIX = "jh-era2-"
NEVER = ("jh-l1", "jh-night", "jh-mj", "jh-parity")
# Gate 5 rehearsal (overseer ruling 8, Dec 7 2026): exactly this campaign is never a release candidate. Its boxes live
# and die by their own exowatt:sweep-cap-at cap (fleet/sweepcap.py), which also matches the exact name only. Exact
# equality, not NEVER's name-or-"name-*" rule: jh-era2-rehearse-g5-2 or jh-era2-rehearse-g5x get no cap, so they stay
# ordinary Era-2 boxes here too.
NEVER_EXACT = ("jh-era2-rehearse-g5",)
TOKYO = "ap-northeast-1"
FLOOR_PLUS = 6
STALE_S = 20 * 60
RELEASE_EVERY_S = 6 * 60
NEED_VCPU = 32                       # a lineage replacement is a g7.8xlarge (D102 point 4)
RELEASED_FOR = "released for the lineage"
HOLD_S = 35 * 60                     # scripts/lineages.py WARM_EVERY_S (30 min) + 5
WARM_FRESH_S = 3 * 30 * 60           # three warm-pool windows (scripts/lineages.py WARM_EVERY_S)
WARM_UNIT = "jh-warm-lineage-{n}"    # scripts/lineages.py warm_up(): the unit (and the result text) of lineage n's top-up
# Part E: no ordinary release without a same-attempt completion record; none exists without a driver change.
ORDINARY_RELEASES = False
RELEASE_BLOCK_WHY = ("no same-attempt completion record: fleet/warm.log is shared by warm_up and warm_up_types and "
                     "cannot tie a refusal to the ordinary dispatch without a driver change (D102 release block, "
                     "02 v4); logged only")
QUOTA_RE = re.compile(r"\b(?:Client\.)?(VcpuLimitExceeded|MaxSpotInstanceCountExceeded|InstanceLimitExceeded)\b")
PROFILE = os.environ.get("AWS_PROFILE", "exowatt-sso")


def active_lineage(runs: Path | None = None) -> int:
    """The lineage the watch protects (Nov 24: it was hard-coded to lineage 8 after lineage 9 started, whose floor is
    higher): the newest lineage, i.e. the highest runs/lineage-N that holds a run (ADOPTION-RULE.md, seed-library.json
    or capacity.json): running, frozen, or being re-frozen (its ADOPTION-RULE.md moved aside). A superseded old run dir
    (lineage 1 never got an ended.json) never wins over a newer one. No run dir: 8."""
    runs = runs or DATA / "runs"
    ns = [int(m.group(1)) for p in runs.glob("lineage-*")
          if (m := re.fullmatch(r"lineage-(\d+)", p.name)) and p.is_dir()
          and any((p / f).exists() for f in ("ADOPTION-RULE.md", "seed-library.json", "capacity.json"))]
    return max(ns) if ns else 8


def capacity_of(n: int, runs: Path | None = None) -> dict:
    """runs/lineage-n/capacity.json, else (frozen, not started yet: the start writes it) the newest earlier lineage's:
    the floor in force until lineage n plans its own."""
    runs = runs or DATA / "runs"
    for k in range(n, 0, -1):
        c = jload(runs / f"lineage-{k}" / "capacity.json", {})
        if c:
            return c
    return {}


def _iso_ts(s) -> float | None:
    try:
        return float(calendar.timegm(time.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError, OverflowError):
        return None


def lineage_phase(run: Path, now: float) -> tuple[str, str]:
    """(phase, why) of the lineage in run dir `run` for the watch (part C): 'ended' (ended.json: no release, no
    tripwire), 'not-started' (no state.json/lineage.log: its warm pool never ran: no release; the tripwire stays),
    'started'. Reads files only. Release evidence is attempt_evidence()'s (part D), never the phase alone."""
    if (run / "ended.json").exists():
        at = (jload(run / "ended.json", {}) or {}).get("ended_at")
        return "ended", f"{run.name} ended at {at or '?'} (ended.json)"
    if not ((run / "state.json").exists() or (run / "lineage.log").exists()):
        return "not-started", f"{run.name} has not started (no state.json or lineage.log): fleet/warm.log is not its top-up"
    return "started", f"{run.name} has started"


def attempt_evidence(n: int, driver: dict, warm_log: Path, warm: dict, now: float) -> tuple[bool, str]:
    """Part D. (ok, why): the parsed last warm.log block `warm` is lineage n's own, fresh, COMPLETED warm-pool attempt
    as recorded in its driver.json `warm` (last_up, result, up_to/planned). Pure except one stat of warm_log."""
    w = (driver or {}).get("warm") or {}
    lu = _iso_ts(w.get("last_up"))
    if lu is None:
        return False, f"lineage-{n}/driver.json records no warm-pool attempt (warm.last_up {w.get('last_up')!r})"
    if lu > now:
        return False, f"lineage-{n}'s warm.last_up {w.get('last_up')} is in the future"
    if now - lu > WARM_FRESH_S:
        return False, (f"lineage-{n}'s last warm-pool attempt was {int((now - lu) // 60)} min ago "
                       f"(> {WARM_FRESH_S // 60})")
    unit = WARM_UNIT.format(n=n)
    res = w.get("result")
    if res != f"started {unit}":
        return False, f"lineage-{n}'s attempt at {w.get('last_up')} did not start {unit} (driver result {res!r})"
    try:
        mt = warm_log.stat().st_mtime
    except OSError:
        return False, f"{warm_log} unreadable: no completed attempt"
    if mt > now:
        return False, f"{warm_log} was written in the future ({int(mt)} > now {int(now)})"
    if mt < lu:
        return False, (f"{warm_log} was last written {int((lu - mt) // 60)} min before lineage-{n}'s attempt at "
                       f"{w.get('last_up')}: that block is an older attempt's, not this one's")
    if not warm.get("found") or not warm.get("complete"):
        return False, f"{warm_log} does not end with a completed `up:` block (attempt at {w.get('last_up')} not finished)"
    want = w.get("up_to") if w.get("up_to") is not None else w.get("planned")
    try:
        want = int(want)
    except (TypeError, ValueError):
        return False, f"lineage-{n}'s attempt records no lanes (up_to/planned {want!r})"
    if warm.get("wanted") != want:
        return False, (f"the last warm.log block wanted {warm.get('wanted')} lanes, lineage-{n}'s attempt at "
                       f"{w.get('last_up')} asked {want}: not this attempt's block")
    return True, f"lineage-{n}'s own attempt at {w.get('last_up')} ({unit}, {want} lanes) completed"


def margin_capacity(capacity: dict, plan_file: Path) -> dict:
    """capacity.json with D102's floor: the lineage's pre-registered plan (lineages/lineage-N/capacity-plan.json)
    `on_demand.margin_floor` when it has one (lineage 9: the on-demand fill goes to the target 80, od_floor 80, while
    D102's margin keeps lineage 8's floor 70), else capacity.json's od_floor as before."""
    try:
        mf = (json.loads(plan_file.read_text()).get("on_demand") or {}).get("margin_floor")
    except (OSError, ValueError, AttributeError):
        mf = None
    if mf is None or not capacity:
        return capacity
    return {**capacity, "od_floor": int(mf), "od_floor_fill": capacity.get("od_floor")}


def paths(lineage: int = 8) -> dict:
    run = DATA / "runs" / f"lineage-{lineage}"
    return {"status": DATA / "fleet" / "status.json", "capacity": run / "capacity.json",
            "warm": DATA / "fleet" / "warm.log", "lineage_log": run / "lineage.log", "driver": run / "driver.json",
            "last": DATA / "driver" / "LAST.md", "state": DATA / "era2" / "spare" / "margin-watch.json",
            "share": DATA / "era2" / "box-share.txt", "log": DATA / "era2" / "spare" / "margin-watch.log",
            "bookings": DATA / "era2" / "bookings.json", "hold": DATA / "fleet" / "lineage-hold.json"}


# ------------------------------------------------------------------------------------------------------- pure parts
def live_lanes(status: dict, campaign: str = LINEAGE_CAMPAIGN) -> int:
    """Same count as scripts/capacity_plan.live_lanes (the driver's warm pool)."""
    return sum(int(b.get("lanes") or 0) for b in status.get("boxes") or []
               if b.get("campaign") == campaign and b.get("state") == "running" and b.get("ready"))


def final_boxes(status: dict) -> list[dict]:
    return [b for b in status.get("boxes") or [] if b.get("campaign") == CAMPAIGN
            and b.get("state") in ("pending", "running", "stopping", "stopped")]


def is_era2(campaign) -> bool:
    c = str(campaign or "")
    return (c.startswith(ERA2_PREFIX) and c not in NEVER_EXACT
            and not any(c == n or c.startswith(n + "-") for n in NEVER))


def vcpu_of(itype: str) -> int:
    m = re.search(r"\.(\d*)xlarge$", str(itype or ""))
    return 0 if not m else 4 * int(m.group(1) or 1)


def parse_warm(text: str) -> dict:
    """The warm pool's last `fleet up` attempt: the lines after the previous `up: ` line through the last one."""
    lines = (text or "").splitlines()
    ups = [i for i, ln in enumerate(lines) if ln.startswith("up: ")]
    if not ups:
        return {"found": False, "blocked": False}
    end = ups[-1]
    start = ups[-2] + 1 if len(ups) > 1 else 0
    block = lines[start:end + 1]
    complete = not any(ln.strip() for ln in lines[end + 1:])     # part D: nothing written after the last `up:` line
    out = {"found": True, "complete": complete, "result": block[-1][4:].strip(), "wanted": None, "existing": None, "shortfall": 0,
           "od_refused": [], "spot_refused": [], "quota": [], "sig": hashlib.sha256("\n".join(block).encode()).hexdigest()[:16]}
    market = None
    for ln in block:
        m = re.match(r"lanes wanted (\d+), existing (\d+), planned (\d+), shortfall (\d+)", ln)
        if m:
            out["wanted"], out["existing"], out["shortfall"] = int(m.group(1)), int(m.group(2)), int(m.group(4))
        m = re.match(r"skip-start\s+(i-\w+)\s+(\S+)\s+(\S+)\s+(\S+).*no G (on-demand|spot) headroom in (\S+)", ln)
        if m:
            out["od_refused" if m.group(5) == "on-demand" else "spot_refused"].append(m.group(6))
        m = re.search(r"\blaunch \S+: (spot|on-demand)\S* \S+ (\S+)", ln)
        if m:
            market = m.group(1)
        m = QUOTA_RE.search(ln)
        if m:
            az = re.search(r"\b([a-z]{2}-[a-z]+-\d)[a-z]?\b", ln)
            mk = "spot" if "Spot" in m.group(1) else (market or "spot")
            out["quota"].append({"region": az.group(1) if az else None, "market": mk, "code": m.group(1)})
    for k in ("od_refused", "spot_refused"):
        out[k] = sorted(set(out[k]))
    no_head = out["result"] == "no headroom" or bool(out["od_refused"] or out["spot_refused"])
    out["blocked"] = bool(out["quota"]) or (out["shortfall"] > 0 and no_head)
    return out


def lost_update(prev: dict, status: dict) -> tuple[dict, dict | None]:
    """(running jh-l1 boxes now {id: region}, the most recently lost one {id, region} or None)."""
    now_l1 = {b["id"]: b.get("region") for b in status.get("boxes") or []
              if b.get("campaign") == LINEAGE_CAMPAIGN and b.get("state") == "running"}
    gone = [(i, r) for i, r in (prev or {}).items() if i not in now_l1]
    return now_l1, ({"id": gone[-1][0], "region": gone[-1][1]} if gone else None)


def live_bookings_on(bookings: list, box_id: str) -> list:
    return [b for b in bookings or [] if b.get("box") == box_id]


def rank_key(box: dict, bookings: list, now: float) -> tuple:
    bs = live_bookings_on(bookings, box["id"])
    finals = [b for b in bs if b.get("final")]
    tier = 0 if not bs else (1 if not finals else 2)
    final_lanes = sum(int(b.get("lanes") or 0) for b in finals)
    run_s = max((now - float(b.get("start") or now) for b in (finals or bs)), default=0.0)
    return (tier, final_lanes, sum(int(b.get("lanes") or 0) for b in bs), run_s, box["id"])


def candidates(status: dict, bookings: list, region: str, market: str, now: float, allow_final: bool = False,
               exclude=()) -> list[dict]:
    out = []
    for b in status.get("boxes") or []:
        if not is_era2(b.get("campaign")) or b.get("region") != region or b.get("region") == TOKYO:
            continue
        if b.get("campaign") == CAMPAIGN and not allow_final:
            continue
        if b.get("lifecycle") != market or b.get("state") not in ("pending", "running") or b["id"] in exclude:
            continue
        if not str(b.get("type") or "").startswith("g") or vcpu_of(b.get("type")) < NEED_VCPU:
            continue
        out.append(b)
    return sorted(out, key=lambda b: rank_key(b, bookings, now))


def owner_of(box: dict) -> str:
    c = str(box.get("campaign") or "")
    return c[3:] if c.startswith("jh-") else c


def plan(status: dict, capacity: dict, warm: dict, bookings: list, st: dict, now: float, lineage: int = 8) -> dict:
    """The lineage-first decision. Pure. Returns {branch, msg, releases: [{box, region, market, owner, why}],
    note (episode line or None), stale}."""
    res = {"branch": "nothing", "msg": "", "releases": [], "note": None, "stale": False}
    age = now - float(status.get("ts") or 0)
    if age > STALE_S:
        res.update(branch="stale", stale=True, msg=f"STALE fleet status ({int(age)} s > {STALE_S}): no release, no "
                   "tripwire; a stale file is not evidence the lineage needs quota (check `fleet status` / the cron)")
        return res
    if capacity.get("od_floor") is None:
        res.update(msg="capacity.json has no od_floor: no lineage-first release")
        return res
    floor = int(capacity["od_floor"])
    target = int(capacity.get("lanes_target") or capacity.get("planned_lanes") or floor)
    live = live_lanes(status)
    blocked = bool(warm.get("blocked"))
    if live >= floor + FLOOR_PLUS:
        res["msg"] = f"nothing to do: lineage {lineage} at {live} of {target} lanes (floor {floor} + {FLOOR_PLUS})"
        if live < target and blocked:
            res["note"] = (f"lineage {lineage} at {live} of {target} lanes, top-up blocked by quota held by Era-2 boxes; "
                           f"no action above floor + {FLOOR_PLUS}")
            res["branch"] = "note"
        return res
    if not blocked:
        res.update(branch="wait", msg=f"lineage {lineage} at {live} of {target} lanes (< floor {floor} + {FLOOR_PLUS}) but its "
                   f"last top-up was not blocked for quota ({warm.get('result') or 'no attempt found'}): no release")
        return res
    n_max = 2 if live < floor else 1
    branch = "below-floor" if live < floor else "near-floor"
    last = st.get("last_release") or {}
    held = (last.get("sig") == warm.get("sig") and not last.get("lifted")) or \
        (now - float(last.get("ts") or 0) < RELEASE_EVERY_S)
    if held:
        res.update(branch=branch + "-held", msg=f"lineage {lineage} at {live} of {target} (floor {floor}), top-up blocked; a box "
                   f"was released at {last.get('at')} ({', '.join(last.get('boxes') or [])}): waiting for the next "
                   "warm-pool attempt (and >= 6 min) to see whether it helped")
        return res
    # what was refused -> (region, market) wanted, in order
    wants: list[tuple[str, str]] = [(r, "on-demand") for r in warm.get("od_refused") or []]
    wants += [(q["region"], q["market"]) for q in warm.get("quota") or [] if q.get("region")]
    spot_short = bool(warm.get("spot_refused")) or (warm.get("shortfall", 0) > 0 and not warm.get("od_refused"))
    if spot_short:
        l1_spot = sorted({b.get("region") for b in status.get("boxes") or [] if b.get("campaign") == LINEAGE_CAMPAIGN
                          and b.get("lifecycle") == "spot" and b.get("region")})
        lost = (st.get("last_lost") or {}).get("region")
        order = sorted(set(warm.get("spot_refused") or []) | set(l1_spot),
                       key=lambda r: (r != lost, r == "us-east-1", r))
        wants += [(r, "spot") for r in order]
    seen, picked = set(), []
    excl = set(st.get("excluded") or [])
    for region, market in wants:
        if (region, market) in seen or region == TOKYO:
            continue
        seen.add((region, market))
        allow_final = region == "us-east-1" and market == "on-demand"
        for b in candidates(status, bookings, region, market, now, allow_final, excl | {p["box"] for p in picked}):
            if len(picked) >= n_max:
                break
            bs = live_bookings_on(bookings, b["id"])
            picked.append({"box": b["id"], "region": region, "market": market, "owner": owner_of(b),
                           "vcpu": vcpu_of(b.get("type")),
                           "campaign": b.get("campaign"), "bookings": [x.get("id") for x in bs],
                           "final_lanes": sum(int(x.get("lanes") or 0) for x in bs if x.get("final")),
                           "why": f"lineage {lineage} at {live} of {target} lanes (floor {floor}); its warm-pool top-up was "
                                  f"refused for {market} G quota in {region} ({warm.get('result')})"})
        if len(picked) >= n_max:
            break
    res["branch"] = branch
    res["releases"] = picked
    res["msg"] = (f"lineage {lineage} at {live} of {target} (floor {floor}); top-up blocked "
                  f"(od {warm.get('od_refused')}, spot {warm.get('spot_refused')}, shortfall {warm.get('shortfall')}): "
                  + (f"release {', '.join(p['box'] + ' (' + p['campaign'] + ' ' + p['region'] + ' ' + p['market'] + ')' for p in picked)}"
                     if picked else f"no Era-2 box holds quota the lineage can use (wanted {wants})"))
    return res


GONE_STATES = ("stopping", "stopped", "shutting-down", "terminated")


def settle_pending(pending: list, status: dict, now: float, log_text: str) -> tuple[list, list, list]:
    """Releases waiting for proof (Nov 24 01:12Z: a release DEFERRED by the fleet's tenant rule left a 35-min hold on a
    box that never stopped). -> (still pending, confirmed: the box is gone from the fleet status or stopping/stopped/
    terminated -> its hold is recorded now, deferred: still up RELEASE_EVERY_S after the release -> no hold, logged
    with the fleet's reason from its `down` output). Pure."""
    states = {b.get("id"): b.get("state") for b in status.get("boxes") or []}
    keep, confirmed, deferred = [], [], []
    for r in pending or []:
        st = states.get(r["box"])
        if st is None or st in GONE_STATES:
            confirmed.append({**r, "state": st or "gone from the fleet status"})
        elif now - float(r.get("ts") or 0) >= RELEASE_EVERY_S:
            m = None
            for m in re.finditer(rf"{re.escape(r['box'])}[^\n]*?: deferred: ([^\n]*)", log_text or ""):
                pass
            deferred.append({**r, "state": st, "reason": m.group(1).strip()[:200] if m else "no deferral reason found in "
                             "the fleet's down output (the box is still up)"})
        else:
            keep.append(r)
    return keep, confirmed, deferred


def add_hold(data: dict, rel: dict, now: float) -> dict:
    """fleet/lineage-hold.json after a release: the freed vCPU (region, G, market) stay out of every jh-era2-* plan
    (fleet.quota.lineage_holds) for HOLD_S, long enough for the driver's warm pool to retry (WARM_EVERY_S 30 min).
    Expired holds are dropped."""
    holds = [h for h in (data or {}).get("holds") or [] if float(h.get("until") or 0) > now]
    holds.append({"region": rel["region"], "class": "G", "market": rel["market"], "vcpu": int(rel.get("vcpu") or NEED_VCPU),
                  "until": int(now + HOLD_S), "box": rel["box"], "why": RELEASED_FOR})
    return {"holds": holds}


def decide(status: dict, capacity: dict, new_log_text: str, last_md: str, now: float,
           lineage: int = 8) -> tuple[bool, str]:
    """D102 point 5 tripwire for jh-era2-final: (trip, why). Pure. A stale status no longer trips (lineage-first)."""
    age = now - float(status.get("ts") or 0)
    if age > STALE_S:
        return False, f"STALE fleet status ({int(age)} s > {STALE_S}): no action (not evidence the lineage needs quota)"
    floor = capacity.get("od_floor")
    if floor is None:
        return True, f"runs/lineage-{lineage}/capacity.json has no od_floor: the floor cannot be verified"
    live = live_lanes(status)
    if live < int(floor) + FLOOR_PLUS:
        return True, f"lineage {lineage} live lanes {live} < floor {int(floor)} + {FLOOR_PLUS}"
    for src, text in (("lineage launch log", new_log_text), ("driver/LAST.md", last_md)):
        m = QUOTA_RE.search(text or "")
        if m:
            line = next((ln for ln in text.splitlines() if m.group(0) in ln), m.group(0)).strip()
            return True, f"a lineage launch was refused for quota ({src}: {line[:160]})"
    return False, f"ok: lineage {lineage} live lanes {live} >= floor {int(floor)} + {FLOOR_PLUS}"


# ----------------------------------------------------------------------------------------------------- side effects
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


def tail_text(p: Path, n: int = 64 * 1024) -> str:
    try:
        with open(p, "rb") as f:
            f.seek(max(0, p.stat().st_size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def era2_box_mod():
    spec = importlib.util.spec_from_file_location("era2_box", Path(__file__).resolve().parent / "era2_box.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def live_bookings(path: Path, now: float) -> list:
    data = jload(path, {}) or {}
    try:
        expired = era2_box_mod().expired
    except Exception:  # noqa: BLE001 - fall back to the expiry field
        def expired(b, t):
            return t > float(b.get("expiry") or 0)
    return [b for b in data.get("bookings") or [] if not expired(b, now)]


def end_bookings(path: Path, box_id: str, now: float) -> list[str]:
    """Move the box's bookings to `ended` (reason RELEASED_FOR) under era2_box.py's lock, atomic write."""
    with open(str(path) + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        data = jload(path, {"bookings": []}) or {"bookings": []}
        gone = [b for b in data.get("bookings") or [] if b.get("box") == box_id]
        if not gone:
            return []
        data["bookings"] = [b for b in data["bookings"] if b.get("box") != box_id]
        data["ended"] = ((data.get("ended") or []) + [{**b, "ended_at": int(now), "ended_reason": RELEASED_FOR}
                                                      for b in gone])[-200:]
        data["ts"] = int(now)
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    return [b.get("id") for b in gone]


def aws(*args: str, timeout: int = 60):
    argv = ["timeout", str(timeout), "aws", *args, "--profile", PROFILE, "--output", "json", "--no-cli-pager"]
    p = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, env={**os.environ, "AWS_PAGER": ""})
    if p.returncode != 0:
        raise RuntimeError(f"aws {' '.join(args[:2])}: rc {p.returncode}: {(p.stderr or '')[-300:]}")
    return json.loads(p.stdout or "{}")


def ours(box: dict, lane_pool_ok) -> tuple[bool, str]:
    """Re-describe the instance (read-only); (ok, why). ok only with our controller tag and an allowed lane-pool."""
    d = aws("ec2", "describe-instances", "--instance-ids", box["id"], "--region", box["region"])
    inst = d["Reservations"][0]["Instances"][0]
    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
    pool = tags.get("exowatt:lane-pool")
    if tags.get("exowatt:controller") != "jane-hegemon" or not lane_pool_ok(pool):
        return False, f"NOT ours to release: controller={tags.get('exowatt:controller')!r} lane-pool={pool!r}"
    if inst["State"]["Name"] in ("shutting-down", "terminated"):
        return False, f"already {inst['State']['Name']}"
    return True, "tags ok"


def fleet_terminate(box_id: str, log: Path) -> str:
    """The fleet's own terminate path, as a transient unit (it waits for the instance; the timer has 150 s)."""
    unit = f"jh-era2-release-{box_id}"
    argv = ["timeout", "60", "systemd-run", "--user", f"--unit={unit}", "--collect", "--quiet",
            f"--working-directory={REPO}", "-p", "CPUQuota=50%", "-p", "MemoryMax=512M",
            f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
            f"--setenv=PATH={os.environ.get('PATH', '')}", f"--setenv=HOME={Path.home()}",
            f"--setenv=AWS_PROFILE={PROFILE}", "--setenv=AWS_PAGER=", "--setenv=GIT_TERMINAL_PROMPT=0",
            "timeout", "1200", "python3", "-m", "fleet", "down", "--box", box_id, "--terminate", "--unreachable-ok"]
    p = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return f"started {unit}" if p.returncode == 0 else f"{unit} failed to start: {(p.stderr or p.stdout)[-300:]}"


def terminate_final(box: dict) -> str:
    iid, region = box["id"], box["region"]
    ok, why = ours(box, lambda pool: pool == CAMPAIGN)
    if not ok:
        return f"{iid}: NOT terminated: {why}"
    aws("ec2", "terminate-instances", "--instance-ids", iid, "--region", region)
    with open(DATA / "fleet" / "mutations.jsonl", "a") as f:
        f.write(json.dumps({"ts": int(time.time()), "op": "terminate-instances", "region": region, "ids": [iid],
                            "why": "era2_margin_watch: D102 margin tripwire", "rc": 0, "err": None}) + "\n")
    return f"{iid}: terminate sent"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="D102: lineage-first release of Era-2 boxes + the jh-era2-final tripwire")
    ap.add_argument("--dry-run", action="store_true", help="print the decision; write, release and terminate nothing")
    a = ap.parse_args(argv)
    n = active_lineage()
    P = paths(n)
    pre: list[str] = []
    st = jload(P["state"], {})
    offsets = st.setdefault("offsets", {})
    new = read_new(P["warm"], offsets) + read_new(P["lineage_log"], offsets)
    status = jload(P["status"], {})
    cap = margin_capacity(capacity_of(n), REPO / "lineages" / f"lineage-{n}" / "capacity-plan.json")
    try:
        last = P["last"].read_text()
    except OSError:
        last = ""
    now = time.time()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    warm = parse_warm(tail_text(P["warm"]))
    lu = ((jload(P["driver"], {}) or {}).get("warm") or {}).get("last_up")
    if lu and warm.get("found"):
        warm["sig"] = f"{warm['sig']}@{lu}"
    phase, phase_why = lineage_phase(DATA / "runs" / f"lineage-{n}", now)
    if phase != "started":
        bound, bound_why = False, phase_why
    else:
        bound, bound_why = attempt_evidence(n, jload(P["driver"], {}) or {}, P["warm"], warm, now)
    if not bound and warm.get("blocked"):   # parts C/D: not lineage n's own fresh completed attempt: no release
        warm = {**warm, "blocked": False, "result": f"{warm.get('result')}, not lineage {n}'s evidence: {bound_why}"}
    if not status.get("ts") or now - float(status["ts"]) <= STALE_S:
        st["l1"], lost = lost_update(st.get("l1") or {}, status)
        if lost:
            st["last_lost"] = {**lost, "at": stamp}
    # a release whose box is still up 6 min later (deferred by the fleet's D18 rule, or failed) lifts the gate
    lr = st.get("last_release") or {}
    if lr and now - float(lr.get("ts") or 0) >= RELEASE_EVERY_S:
        up = {b["id"] for b in status.get("boxes") or [] if b.get("state") in ("pending", "running")}
        still = [i for i in lr.get("boxes") or [] if i in up]
        if still and not lr.get("lifted"):
            lr["lifted"] = True
            st["excluded"] = sorted(set(st.get("excluded") or []) | set(still))[-20:]
    if st.get("pending_holds") and (not status.get("ts") or now - float(status["ts"]) <= STALE_S):
        st["pending_holds"], confirmed, deferred = settle_pending(st["pending_holds"], status, now, tail_text(P["log"]))
        for r in confirmed:
            if not a.dry_run:
                hold = add_hold(jload(P["hold"], {}), r, now)
                tmp = P["hold"].with_suffix(".tmp")
                tmp.write_text(json.dumps(hold, indent=1))
                tmp.replace(P["hold"])
            pre.append(f"{stamp} hold recorded for the lineage: {r['box']} ({r['region']} {r['market']}, "
                       f"{r.get('vcpu')} vCPU) is {r['state']} (released {r.get('at')})")
        for r in deferred:
            pre.append(f"{stamp} deferred: {r['box']} ({r['region']} {r['market']}) still {r['state']} "
                       f"{int((now - float(r['ts'])) / 60)} min after its release ({r['reason']}); no hold recorded")
    bookings = live_bookings(P["bookings"], now)
    p = plan(status, cap, warm, bookings, st, now, lineage=n)
    if phase == "ended":
        trip, why = False, f"no margin to keep: {phase_why}"
    else:
        trip, why = decide(status, cap, new, last, now, lineage=n)
    boxes = final_boxes(status)
    lines = pre + [f"{stamp} lineage-first [{p['branch']}]: {p['msg']}"]
    if p["note"] and st.get("noted") != warm.get("sig"):
        lines.append(f"{stamp} {p['note']}")
        if not a.dry_run:
            with open(P["share"], "a") as f:
                f.write(f"{stamp} era2 lineage-first watch: {p['note']}\n")
            st["noted"] = warm.get("sig")
    released = []
    for r in p["releases"]:
        bk = f"bookings {', '.join(r['bookings'])} ({r['final_lanes']} final lanes)" if r["bookings"] else "no live booking"
        if not ORDINARY_RELEASES:     # part E: log only, never act (dry run or live)
            lines.append(f"{stamp} RELEASE BLOCKED: would release {r['box']} ({r['campaign']}, owner {r['owner']}, "
                         f"{r['region']} {r['market']}, {bk}): {r['why']}; NOT released: {RELEASE_BLOCK_WHY}")
            continue
        if a.dry_run:
            lines.append(f"{stamp} DRY RUN: would release {r['box']} ({r['campaign']}, owner {r['owner']}, "
                         f"{r['region']} {r['market']}, {bk}): {r['why']}")
            continue
        try:
            ok, chk = ours({"id": r["box"], "region": r["region"]}, is_era2)
        except Exception as e:  # noqa: BLE001 - logged; the next run retries
            ok, chk = False, f"describe failed: {e}"
        if not ok:
            lines.append(f"{stamp} {r['box']}: NOT released: {chk}")
            continue
        with open(P["share"], "a") as f:
            f.write(f"{stamp} RELEASED FOR THE LINEAGE: {r['box']} ({r['campaign']}, owner {r['owner']}, {r['region']} "
                    f"{r['market']}, {bk}) is terminated now: {r['why']}. The lineage wins (D102); a final run lost "
                    "this way is re-run.\n")
        ended = end_bookings(P["bookings"], r["box"], now)
        st.setdefault("pending_holds", []).append({**r, "ts": now, "at": stamp})   # the hold waits for the stop
        msg = fleet_terminate(r["box"], P["log"])
        released.append(r["box"])
        lines.append(f"{stamp} released {r['box']} ({r['campaign']} {r['region']} {r['market']}; bookings ended "
                     f"{ended}): {msg}; expected to help: the lineage's next warm-pool attempt restarts/launches in "
                     f"{r['region']} {r['market']}")
    if released:
        st["last_release"] = {"ts": now, "at": stamp, "sig": warm.get("sig"), "boxes": released}
    tag = "STALE" if p["stale"] else ("TRIP" if trip else "ok")
    lines.append(f"{stamp} final tripwire {tag}: {why}; {CAMPAIGN} boxes {[b['id'] for b in boxes]}"
                 + (f" (after the release of {', '.join(r['box'] for r in p['releases'])}, the one expected to help)"
                    if trip and p["releases"] and ORDINARY_RELEASES else ""))
    if trip and boxes and not a.dry_run:
        with open(P["share"], "a") as f:
            f.write(f"{stamp} era2-spare margin tripwire: terminating {CAMPAIGN} "
                    f"{', '.join(b['id'] for b in boxes)} (us-east-1 margin returns to lineage {n}): {why}. "
                    "Final bookings on it end now; re-book a US g7.8xlarge.\n")
        for b in boxes:
            if b["id"] in released:
                continue
            try:
                lines.append(terminate_final(b))
            except Exception as e:  # noqa: BLE001 - logged; the next run retries
                lines.append(f"{b['id']}: terminate failed: {e}")
        st["tripped"] = {"ts": stamp, "why": why, "boxes": [b["id"] for b in boxes]}
    if a.dry_run and not (p["releases"] and ORDINARY_RELEASES) and not (trip and boxes):
        lines.append(f"{stamp} DRY RUN: nothing to do")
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
