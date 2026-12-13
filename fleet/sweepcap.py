"""Idle-sweep exemption with a hard cap (overseer ruling 8, Gate 5 rehearsal, Dec 7 2026; v2 after astra r1 537287d2).

Boxes of a campaign in config.SWEEP_EXEMPT_CAMPAIGNS (jh-era2-rehearse-g5) are exempt from the 15-minute idle sweep
(ops.cmd_idle_sweep, so both the */5 era2 sweep and the hourly fleet-tick sweep) while now < their cap tag
config.SWEEP_CAP_KEY (exowatt:sweep-cap-at, integer epoch seconds). The sweep stops them, busy or idle:

  - once now >= cap;
  - if the cap tag is missing or unparseable (fail closed);
  - if the cap is more than config.SWEEP_CAP_MAX_AHEAD_H (14 h) ahead (refused, fail closed).

A box counts as exempt-campaign if EITHER its exowatt:lane-pool tag OR its fleet state record names the campaign, so a
mismatch can only put a box under the cap rule, never take it out. Every other campaign is unchanged.

The cap is ONE absolute deadline, and the on-box gpubox-autooff timer is armed for exactly that deadline:

  - `rearm` computes cap = planned end + config.SWEEP_CAP_END_MARGIN_H (absolute; the same plan always gives the same
    cap) and writes exowatt:shutoff-at = exowatt:sweep-cap-at = cap on every box of the campaign. A tag that already
    holds the cap is not rewritten (idempotent; no relative-hours `fleet extend`, no +1 s bump).
  - Every running box must then attest it: gpubox-autooff --dry-run reports source=tag and deadline == cap. Any
    mismatch is a hard failure (RearmFailed, exit 2) and leaves the recorded cap NOT armed, so `fleet up` refuses the
    campaign until a rearm succeeds.
  - A box arm (launch, restart, rearm of a box) needs now < cap <= now + config.MAX_HOURS (12 h, the on-box timer's own
    ceiling): a cap the timer cannot hold exactly is refused, never shortened or approximated. A cap may be RECORDED up
    to 14 h ahead (before the boot), but no box is launched or started under it until it is within 12 h.
  - Every target is validated (state record, campaign, fresh describe + guard) BEFORE the first write; a wrong --box
    changes nothing, not even the recorded cap.
  - `fleet up` / restart re-read the armed cap at the actual launch / start call (ops._launch_one, ops._start_one) and
    refuse once it has lapsed; the launched box's shutoff-at IS the cap and the health gate attests it.
  - ops.take_down re-reads the box's tags under the cap lock right before an idle-sweep stop of an exempt box: a box
    re-armed since the sweep's (dry-run) snapshot is kept. rearm takes the same lock for its whole write + attest, so a
    re-arm cannot interleave between that re-check and the stop call.

v4 (astra r3, on aee3d453): a box's own attestation is not a campaign release signal. fleet up, every launch / start
call and the health gate (GPU and CPU) need ONE current campaign-level ARMED receipt, written only by a successful
rearm of ALL the campaign's boxes, plus a matching actual attestation of every running box (dispatch_problem). A failed
rearm records `failed`, drops the receipt and marks every box of the campaign not ready; recover with a full rearm or
`recover --stop` (stops every box, EC2 receipts, recorded `stopped`; still no dispatch until a full rearm).

v5 (astra r4, on 834e6090): the controlled roster is not the campaign. Before any all-boxes claim (the ARMED receipt
of a full rearm, a ready gate, `fleet up`, recover's aggregate) a live read-only census of every nonterminal instance
whose exowatt:lane-pool tag EQUALS the campaign is matched against state.active_boxes (plus ops._sync's orphans). A
discrepancy is reported and leaves the campaign non-dispatchable (failed, no receipt, every box not ready); orphans are
never adopted or touched; recover reports `incomplete` and lists them. A full rearm stays the only route back to armed.

v6 (astra2 r5, on e76e8394): a local record is not live ownership. A census id that IS an active record of the
campaign matches only if the live instance passes the same ownership check every mutation uses (guard.may_touch:
deny-list / owner, exowatt:controller=jane-hegemon, active record, region, lane-pool == the recorded campaign). A
recorded box that fails it is a discrepancy like an orphan (campaign failed, receipt dropped, every box not ready; the
box is never adopted or touched), and recover never reports aggregate `stopped` while any box failed that check or
any per-box step FAILED.

v7 (fable 626422a8, on 1f5d53ce): every recorded box is accounted for live. An ACTIVE recorded box of the campaign
that the tag census did not return (e.g. its lane-pool tag was changed to another campaign or removed) is read by its
instance id (read-only describe-instances by id in its recorded region); nonterminal and failing guard.may_touch, it is
a discrepancy like the others and is never touched. Terminated, shutting-down or NotFound is gone, as before.

    python3 -m fleet.sweepcap dry-run --live [--region R ...]         read-only: describe-instances only
    python3 -m fleet.sweepcap recover --stop [--campaign C] [--unreachable-ok]   stop every box of a failed campaign
    python3 -m fleet.sweepcap dry-run --describe-json us-east-2=f.json  offline, from saved describe output
    python3 -m fleet.sweepcap rearm --end 2026-12-07T20:30Z [--box ID] [--dry-run]
    python3 -m fleet.sweepcap rearm --cap <epoch|ISO> ...              direct cap (still <= now + 14 h; <= 12 h per box)
"""
from __future__ import annotations

import argparse
import calendar
import contextlib
import fcntl
import json
import os
import re
import sys
import threading
import time

from . import config

ISO_RE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)(?::(\d\d))?Z$")
EPOCH_RE = re.compile(r"^[0-9]{9,11}$")
ARMED = "armed"
LOCK_TRIES = 120          # x LOCK_POLL_S: how long a cap stop / launch / rearm waits for the cap lock
LOCK_POLL_S = 1.0
ATTEST_TRIES = 4          # gpubox-autooff --dry-run probes per box (10 s apart) before an attestation fails
_sleep = time.sleep


class CapRefused(RuntimeError):
    """A cap action refused or failed (ops turns it into ops.Refused: CLI exit 2)."""


class LockBusy(CapRefused):
    pass


def iso(t) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t is not None else "-"


def parse_cap(raw) -> int | None:
    """The cap tag value: integer epoch seconds (9-11 digits), nothing else. None = unparseable."""
    if not isinstance(raw, str) or not EPOCH_RE.match(raw):
        return None
    return int(raw)


def parse_when(s: str) -> int:
    """CLI time: epoch seconds or YYYY-MM-DDTHH:MM[:SS]Z. Raises ValueError."""
    s = str(s).strip()
    if EPOCH_RE.match(s):
        return int(s)
    m = ISO_RE.match(s)
    if not m:
        raise ValueError(f"not an epoch or YYYY-MM-DDTHH:MM[:SS]Z time: {s!r}")
    y, mo, d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return calendar.timegm((y, mo, d, h, mi, se, 0, 0, 0))


def is_exempt_campaign(*campaigns) -> str | None:
    """Exact equality with a configured campaign: no prefix or suffix match."""
    for c in campaigns:
        if c and str(c) in config.SWEEP_EXEMPT_CAMPAIGNS:
            return str(c)
    return None


def decide(tag_campaign, rec_campaign, tags: dict | None, now: float) -> dict:
    """Pure. -> {exempt, campaign, action: keep|stop|exempt-until, cap, raw, why}.
    keep = not an exempt campaign (the normal idle rule applies, unchanged)."""
    camp = is_exempt_campaign(tag_campaign, rec_campaign)
    if not camp:
        return {"exempt": False, "campaign": tag_campaign or rec_campaign, "action": "keep", "cap": None,
                "raw": None, "why": "not an exempt campaign: the normal idle rule applies"}
    raw = (tags or {}).get(config.SWEEP_CAP_KEY)
    out = {"exempt": True, "campaign": camp, "cap": None, "raw": raw}
    if raw is None:
        return out | {"action": "stop", "why": f"cap tag {config.SWEEP_CAP_KEY} missing (fail closed)"}
    cap = parse_cap(raw)
    if cap is None:
        return out | {"action": "stop", "why": f"cap tag {config.SWEEP_CAP_KEY}={raw!r} unparseable (fail closed)"}
    out["cap"] = cap
    if cap > now + config.SWEEP_CAP_MAX_AHEAD_H * 3600:
        return out | {"action": "stop", "why": f"cap {iso(cap)} is more than {config.SWEEP_CAP_MAX_AHEAD_H} h ahead: "
                                               "refused (fail closed)"}
    if now >= cap:
        return out | {"action": "stop", "why": f"cap {iso(cap)} passed"}
    return out | {"action": "exempt-until", "why": f"exempt until {iso(cap)} ({round((cap - now) / 3600, 2)} h left)"}


def attest_problem(tags: dict | None, ao: dict | None, expected: int | None = None) -> str | None:
    """Pure. None when the box's on-box timer (gpubox-autooff --dry-run, parsed) is armed for exactly the box's cap:
    source=tag, deadline == exowatt:sweep-cap-at == exowatt:shutoff-at. Else the reason (a hard failure).
    expected (v3, astra2 HOLD on 56768b84): the cap that was requested / armed. EVERY observed value (the sweep-cap tag,
    the shutoff tag, the on-box deadline) must equal it; three stale read-backs that agree with each other on an older
    cap (longer or shorter) are a mismatch, never an attestation."""
    t = tags or {}
    ao = ao or {}
    cap = parse_cap(t.get(config.SWEEP_CAP_KEY))
    if cap is None:
        return f"cap tag {config.SWEEP_CAP_KEY}={t.get(config.SWEEP_CAP_KEY)!r} missing or unparseable"
    if expected is not None and cap != int(expected):
        return (f"observed {config.SWEEP_CAP_KEY} {cap} ({iso(cap)}) != the requested cap {int(expected)} "
                f"({iso(int(expected))}): stale or wrong read-back")
    if parse_cap(t.get(config.SHUTOFF_KEY)) != cap:
        return f"{config.SHUTOFF_KEY}={t.get(config.SHUTOFF_KEY)!r} is not the cap {cap}"
    if ao.get("source") != "tag":
        return f"on-box autooff source={ao.get('source')} (want tag)"
    if ao.get("deadline") != cap:
        return f"on-box autooff deadline {ao.get('deadline')} != cap {cap} ({iso(cap)})"
    return None


# ---------------------------------------------------------------- the cap lock
# One exclusive flock (<FLEET_DIR>/sweep-caps.lock) serialises every cap write (rearm: record + tags + attest) with
# every cap-dependent mutation (an idle-sweep stop of an exempt box: re-check + stop; a launch / start of one).
# Re-entrant within a thread; bounded wait (LOCK_TRIES x LOCK_POLL_S), then LockBusy (nothing is done).

_held = threading.local()


def lock_path() -> str:
    return os.path.join(config.fleet_dir(), "sweep-caps.lock")


@contextlib.contextmanager
def caps_lock():
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    os.makedirs(config.fleet_dir(), exist_ok=True)
    with open(lock_path(), "a") as lk:
        for i in range(LOCK_TRIES):
            try:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if i == LOCK_TRIES - 1:
                    raise LockBusy(f"refused: the sweep-cap lock {lock_path()} is held (a rearm, cap stop or launch "
                                   "is in progress); nothing was done") from None
                _sleep(LOCK_POLL_S)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0
            fcntl.flock(lk, fcntl.LOCK_UN)


# ---------------------------------------------------------------- recorded caps (launch / restart)
# `rearm` records the campaign's cap in <FLEET_DIR>/sweep-caps.json {campaign: {cap, end, status, set_at}}. status is
# "pending" while a rearm writes and attests, "armed" only after every box attested, "failed" after a failure. Only an
# armed cap lets `fleet up` launch or start a box of the campaign (the sweep itself reads only the instance tag).

def caps_path() -> str:
    return os.path.join(config.fleet_dir(), "sweep-caps.json")


def read_caps() -> dict:
    try:
        with open(caps_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def recorded(campaign) -> dict | None:
    e = read_caps().get(str(campaign))
    return e if isinstance(e, dict) else None


def armed_cap(campaign, now: float, max_ahead_s: float | None = None) -> int | None:
    """The recorded cap of an exempt campaign if it is armed and now < cap <= now + max_ahead_s (default 14 h)."""
    if not is_exempt_campaign(campaign):
        return None
    e = recorded(campaign) or {}
    c = e.get("cap")
    if e.get("status") != ARMED or not isinstance(c, int) or isinstance(c, bool):
        return None
    ahead = config.SWEEP_CAP_MAX_AHEAD_H * 3600 if max_ahead_s is None else max_ahead_s
    return c if now < c <= now + ahead else None


def box_cap(campaign, now: float) -> int:
    """The cap a box of the exempt campaign is launched / started under, re-read at the call: armed, in the future
    and within the on-box timer's 12 h (config.MAX_HOURS). Raises CapRefused otherwise (lapsed, unarmed, too far)."""
    e = recorded(campaign) or {}
    c = armed_cap(campaign, now, config.MAX_HOURS * 3600)
    if c is not None:
        return c
    if e.get("status") != ARMED:
        why = f"no armed cap (recorded: {e.get('status') or 'none'})"
    elif not isinstance(e.get("cap"), int) or now >= e["cap"]:
        why = f"its cap {iso(e.get('cap')) if isinstance(e.get('cap'), int) else e.get('cap')!r} has lapsed"
    else:
        why = (f"its cap {iso(e['cap'])} is more than {config.MAX_HOURS} h ahead: the on-box timer cannot hold it "
               "exactly yet")
    raise CapRefused(f"refused: {campaign} is sweep-exempt and {why}; run `python3 -m fleet.sweepcap rearm --end "
                     "<planned end>` (no box of the campaign is launched or started without a valid cap)")


def record_cap(campaign: str, cap: int, end: int | None, now: float, status: str = ARMED, why: str = "",
               receipt: dict | None = None) -> None:
    """receipt (v4): the campaign-level ARMED receipt; written only by a successful rearm of ALL boxes and kept only
    with status armed. Any other status (pending, failed, stopped) drops it."""
    d = read_caps()
    d[campaign] = {"cap": int(cap), "cap_iso": iso(cap), "end": end, "set_at": int(now), "status": status,
                   **({"why": why} if why else {}),
                   **({"receipt": receipt} if receipt is not None and status == ARMED else {})}
    os.makedirs(config.fleet_dir(), exist_ok=True)
    tmp = caps_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, caps_path())


# ---------------------------------------------------------------- the campaign ARMED receipt (v4, astra r3)
# A box's own attestation (tags + on-box timer == the recorded cap) is a BOX fact. It is never a campaign release
# signal: after a mixed rearm (box a armed at the new cap, box b still at the old one) box a attests fine while the
# campaign is failed. So anything that permits running work for an exempt campaign (fleet up, every launch / start
# call, the health gate) needs dispatch_problem() == None:
#   1. the recorded status is armed and carries ONE receipt, written only by a successful rearm of ALL the campaign's
#      boxes (scope all-boxes; `rearm --box` never writes one), intact (its id is the sha256 of its body) and for the
#      recorded cap;
#   2. the cap is current: now < cap <= now + 12 h (box_cap);
#   3. every RUNNING active box of the campaign in the fleet state has an actual attestation for that cap
#      (cap_attested True, cap_attested_cap == cap, deadline == cap), from the rearm or from its own gate.
# A failed rearm records failed (no receipt) and marks every box of the campaign not ready. The way out is a full
# successful rearm, or cmd_recover_stop (stop every box; recorded stopped; still no dispatch until a full rearm).

RECEIPT_SCOPE = "all-boxes"
RECOVER_HINT = ("recover: `python3 -m fleet.sweepcap rearm --end <planned end>` (a full rearm of every box) or "
                "`python3 -m fleet.sweepcap recover --stop` (stop every box of the campaign)")


def _receipt_id(r: dict) -> str:
    import hashlib
    body = {k: v for k, v in r.items() if k != "id"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def make_receipt(campaign: str, cap: int, now: float, rows: list[dict]) -> dict:
    r = {"campaign": campaign, "scope": RECEIPT_SCOPE, "cap": int(cap), "at": int(now),
         "boxes": {x["id"]: {"state": x.get("state"), "verified": x.get("verified"),
                             "deadline": (x.get("autooff") or {}).get("deadline")} for x in rows}}
    r["id"] = _receipt_id(r)
    return r


def receipt_problem(campaign, e: dict | None) -> str | None:
    """Pure. None when the recorded entry e carries a valid ARMED receipt for its cap."""
    e = e or {}
    if e.get("status") != ARMED:
        return (f"campaign {campaign} sweep cap status is {e.get('status') or 'none'}"
                + (f" ({e['why']})" if e.get("why") else "") + ", not armed")
    r = e.get("receipt")
    if not isinstance(r, dict):
        return f"campaign {campaign} has no ARMED receipt (only a successful rearm of all its boxes writes one)"
    if r.get("id") != _receipt_id(r):
        return f"campaign {campaign} ARMED receipt is not intact (id mismatch)"
    if r.get("scope") != RECEIPT_SCOPE or r.get("campaign") != campaign:
        return f"campaign {campaign} ARMED receipt scope {r.get('scope')!r} / campaign {r.get('campaign')!r} is wrong"
    if r.get("cap") != e.get("cap"):
        return f"campaign {campaign} ARMED receipt is for cap {r.get('cap')}, the recorded cap is {e.get('cap')}"
    return None


def box_attest_problem(b: dict, cap: int) -> str | None:
    """Pure. A running box's recorded ACTUAL attestation must be for `cap`."""
    if b.get("cap_attested") is not True:
        return f"box {b.get('id')} ({b.get('name')}) has no passing cap attestation ({b.get('cap_attest_why') or 'none'})"
    if b.get("cap_attested_cap") != cap or b.get("deadline") != cap:
        return (f"box {b.get('id')} ({b.get('name')}) was attested for {b.get('cap_attested_cap')} with on-box "
                f"deadline {b.get('deadline')}, not the receipt's cap {cap} ({iso(cap)})")
    return None


def dispatch_problem(campaign, now: float, st: dict | None = None, exclude=()) -> str | None:
    """None when work may be dispatched on the exempt campaign (the three conditions above). exclude: box ids whose
    attestation the caller is checking live itself (the gate's own box)."""
    from . import state
    camp = is_exempt_campaign(campaign)
    if not camp:
        return f"{campaign} is not a sweep-exempt campaign"
    e = recorded(camp) or {}
    bad = receipt_problem(camp, e)
    if bad:
        return bad
    try:
        cap = box_cap(camp, now)
    except CapRefused as err:
        return str(err)
    st = st if st is not None else state.load()
    for b in state.active_boxes(st, camp):
        if b["id"] in exclude or b.get("state") != "running":
            continue
        bad = box_attest_problem(b, cap)
        if bad:
            return f"campaign {camp}: {bad}"
    return None


def dispatch_cap(campaign, now: float, exclude=()) -> int:
    """box_cap plus the campaign ARMED receipt and every running box's attestation. Raises CapRefused."""
    bad = dispatch_problem(campaign, now, exclude=exclude)
    if bad:
        raise CapRefused(f"refused: {campaign} is sweep-exempt and not dispatchable: {bad}; {RECOVER_HINT} "
                         "(no box of the campaign is launched, started or gated ready without it)")
    return box_cap(campaign, now)


# ---------------------------------------------------------------- the campaign census (v5, astra r4)
# The controlled roster (state.active_boxes of the campaign) is not the campaign: ops.reconcile already sees
# controller-tagged instances that have no valid local ownership record (orphans) and never touches them. An
# all-boxes claim (the ARMED receipt of a full rearm, a ready gate, recover's aggregate `stopped`) is made only after a
# live, read-only census of every nonterminal instance whose exowatt:lane-pool tag EQUALS the campaign is matched
# against that roster. Any unaccounted id is a discrepancy: it is reported, the campaign is left non-dispatchable
# (status failed, no receipt, every box not ready) and the orphan itself is never adopted, tagged, stopped or
# otherwise touched. Another campaign's instances and near-name tags are not counted; an empty census with an empty
# roster (the bootstrap: a cap recorded before the first boot) is no discrepancy.

CENSUS_STATES = ("pending", "running", "stopping", "stopped")      # nonterminal; shutting-down/terminated are gone


def campaign_census(campaign: str, regions=None, st: dict | None = None) -> list[dict]:
    """Read-only: one describe-instances per region (fleet.aws.paginate_instances, a READ op) filtered on
    tag:exowatt:lane-pool=<campaign> and the nonterminal states, then EXACT tag equality client-side (an EC2 filter
    value may hold * / ? wildcards; a near-name such as <campaign>-x or a prefix is never this campaign). Any
    controller tag (a campaign-tagged box we do not control is still part of the campaign). No write.
    v7 (fable 626422a8): then every ACTIVE recorded box of the campaign (fleet state `st`, loaded if None) that the
    tag read did not return is read by its instance id, one read-only describe-instances by id in its recorded
    region. A nonterminal answer is added to the census (`by_id`), whatever its tags, so census_discrepancies runs
    the live ownership check on it. Terminated, shutting-down or NotFound = gone, as everywhere else in the census
    (CENSUS_STATES): not added, and the record is not changed here (ops.reconcile retires it). Any other read error
    propagates, exactly as a failing tag read does."""
    from . import aws, state
    out = []
    for region in list(regions or config.REGIONS):
        got = aws.paginate_instances(region, [f"Name=tag:{config.POOL_KEY},Values={campaign}",
                                              "Name=instance-state-name,Values=" + ",".join(CENSUS_STATES)])
        for i in got:
            t = _tags(i)
            st_name = (i.get("State") or {}).get("Name")
            if t.get(config.POOL_KEY) != campaign or st_name not in CENSUS_STATES:
                continue
            out.append({"id": i.get("InstanceId"), "region": region, "state": st_name, "name": t.get("Name", ""),
                        "controller": t.get(config.CONTROLLER_KEY), "_raw": i})   # _raw: for the v6 ownership check
    seen = {c["id"] for c in out}
    for b in state.active_boxes(state.load() if st is None else st, campaign):
        if b["id"] in seen:
            continue
        if not b.get("region"):                       # cannot be read by id: unaccounted, so a discrepancy
            out.append({"id": b["id"], "region": None, "state": "unknown", "name": b.get("name", ""),
                        "controller": None, "by_id": True, "_raw": None})
            continue
        try:
            got = aws.paginate_instances(b["region"], [], [b["id"]])
        except aws.AwsError as e:
            if e.kind == "auth" or "NotFound" not in e.code:
                raise
            got = []                                  # NotFound: gone
        for i in got:
            st_name = (i.get("State") or {}).get("Name")
            if i.get("InstanceId") != b["id"] or st_name not in CENSUS_STATES:
                continue                              # terminated / shutting-down: gone
            t = _tags(i)
            out.append({"id": b["id"], "region": b["region"], "state": st_name, "name": t.get("Name", ""),
                        "controller": t.get(config.CONTROLLER_KEY), "pool": t.get(config.POOL_KEY),
                        "by_id": True, "_raw": i})
    return out


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "_raw"}


def census_discrepancies(campaign: str, st: dict, census: list[dict], rec: dict | None = None) -> list[dict]:
    """Pure. Every nonterminal campaign-tagged id (the live census, plus ops.reconcile's orphans of the campaign
    when `rec` is given) that is not an active controlled box of the campaign in the fleet state `st`.
    v6 (astra2 r5): an id that IS an active record of the campaign matches only if its live census instance passes
    guard.may_touch(instance, st), the same ownership check every mutation uses (controller tag, owner / deny-list,
    active record, region, lane-pool == the recorded campaign). Membership in the local roster alone is not
    ownership: a recorded box that fails the live check is a discrepancy."""
    from . import guard, state
    controlled = {b["id"] for b in state.active_boxes(st, campaign)}
    orphan_ids = {o.get("id") for o in (rec or {}).get("orphans") or [] if o.get("campaign") == campaign}
    out = {}
    for i in census:
        if i["id"] in controlled:
            raw = i.get("_raw")
            ok, why = guard.may_touch(raw, st) if isinstance(raw, dict) else (False, "no live instance in the census row")
            if not ok:
                out[i["id"]] = _public(i) | {"ownership": False,
                                             "why": ("not in the tag census, read by id: " if i.get("by_id") else "")
                                                    + f"recorded active box of {campaign} fails live ownership "
                                                    f"(guard.may_touch: {why}): not a controlled box; never adopted "
                                                    "or touched"}
            continue
        r = (st.get("boxes") or {}).get(i["id"])
        why = ("orphan (controller-tagged, no valid ownership record)" if i["id"] in orphan_ids or r is None
               else f"recorded but not an active box of {campaign} (campaign {r.get('campaign')!r}, "
                    f"active {r.get('active', True)})")
        out[i["id"]] = _public(i) | {"why": why}
    for o in (rec or {}).get("orphans") or []:
        if o.get("campaign") == campaign and o.get("state") in CENSUS_STATES and o.get("id") not in controlled \
                and o.get("id") not in out:
            out[o["id"]] = {"id": o["id"], "region": o.get("region"), "state": o.get("state"),
                            "name": o.get("name", ""), "controller": o.get("controller"),
                            "why": "orphan per reconcile (not in the live census read)"}
    return [out[k] for k in sorted(out)]


def format_discrepancies(disc: list[dict]) -> str:
    return "; ".join(f"{d['id']} ({d.get('name') or '-'}, {d.get('region')}, {d.get('state')}): {d['why']}"
                     for d in disc)


def census_check(campaign: str, st: dict, rec: dict | None = None, where: str = "") -> list[dict]:
    """Under the cap lock: the census, matched against the roster. On any discrepancy the campaign becomes
    non-dispatchable (recorded failed with the previous cap and no receipt; every active box ready False) and the
    discrepancy is logged. The orphans are not touched. -> the discrepancies ([] = the census matches)."""
    from . import ops
    with caps_lock():
        disc = census_discrepancies(campaign, st, campaign_census(campaign, st=st), rec)
        if disc:
            prev = recorded(campaign) or {}
            why = (f"campaign census ({where}): {len(disc)} campaign-tagged box(es) not in the controlled roster "
                   f"or failing live ownership: "
                   f"{format_discrepancies(disc)}")
            record_cap(campaign, prev["cap"] if isinstance(prev.get("cap"), int) else 0, prev.get("end"), ops._now(),
                       status="failed", why=why)
            _unready_campaign(campaign, [], why)
            ops.log(f"ALERT sweepcap {campaign}: {why}; campaign NOT dispatchable (no receipt); the orphans are not "
                    f"adopted or touched; {RECOVER_HINT} once they are resolved by hand")
        return disc


# ---------------------------------------------------------------- dry-run listing (read-only)

def _tags(inst: dict) -> dict:
    return {t["Key"]: t.get("Value", "") for t in inst.get("Tags", []) or []}


def listing_rows(described: list[tuple[str, dict]], now: float, records: dict | None = None) -> list[dict]:
    """Pure. described: [(region, describe-instances output)]; records: fleet state boxes {id: rec} (optional, for the
    state-file campaign). One row per instance, with the action the patched sweep would take on its next run."""
    records = records or {}
    rows = []
    for region, d in described:
        for r in (d or {}).get("Reservations", []) or []:
            for i in r.get("Instances", []) or []:
                t = _tags(i)
                iid = i.get("InstanceId")
                st_name = (i.get("State") or {}).get("Name")
                rec = records.get(iid) or {}
                dec = decide(t.get(config.POOL_KEY), rec.get("campaign"), t, now)
                ours = t.get(config.CONTROLLER_KEY) == config.CONTROLLER
                action, why = dec["action"], dec["why"]
                if st_name != "running":
                    action, why = "keep", f"{st_name}: nothing to stop" + (f" (cap rule: {dec['why']})"
                                                                          if dec["exempt"] else "")
                elif not ours and dec["exempt"]:
                    action, why = "keep", "exempt campaign tag but no controller tag: never touched by the sweep"
                elif not ours:
                    why = "not ours (no exowatt:controller=jane-hegemon): never touched by the sweep"
                shutoff = t.get(config.SHUTOFF_KEY)
                note = ""
                if dec["exempt"] and dec["cap"] and parse_cap(shutoff) != dec["cap"]:
                    note = (f"shutoff-at {iso(parse_cap(shutoff)) if parse_cap(shutoff) else repr(shutoff)} is not "
                            "the cap: run rearm (writes shutoff-at = cap and attests it)")
                rows.append({"id": iid, "region": region, "name": t.get("Name", ""), "state": st_name,
                             "type": i.get("InstanceType"), "campaign": t.get(config.POOL_KEY) or rec.get("campaign"),
                             "ours": ours, "cap": dec["cap"], "cap_iso": iso(dec["cap"]) if dec["cap"] else None,
                             "cap_raw": dec["raw"], "shutoff_at": shutoff, "action": action, "why": why,
                             "note": note})
    rows.sort(key=lambda x: (x["action"] != "stop", x["action"] != "exempt-until", x["campaign"] or "~",
                             x["region"], x["name"]))
    return rows


def format_listing(rows: list[dict], now: float) -> str:
    out = [f"# fleet.sweepcap dry-run at {iso(now)} (read-only; exempt campaigns {', '.join(config.SWEEP_EXEMPT_CAMPAIGNS)};"
           f" cap tag {config.SWEEP_CAP_KEY}; max ahead {config.SWEEP_CAP_MAX_AHEAD_H} h)",
           f"{'id':<20} {'region':<14} {'state':<9} {'campaign':<22} {'cap':<21} action"]
    for r in rows:
        act = r["action"] + (f" {r['cap_iso']}" if r["action"] == "exempt-until" else "")
        out.append(f"{r['id']:<20} {r['region']:<14} {r['state'] or '-':<9} {(r['campaign'] or '-'):<22} "
                   f"{(r['cap_iso'] or r['cap_raw'] or '-'):<21} {act}  # {r['name'] or '-'}; {r['why']}"
                   + (f"; NOTE {r['note']}" if r["note"] else ""))
    n = {a: sum(1 for r in rows if r["action"] == a) for a in ("keep", "stop", "exempt-until")}
    ex = [r for r in rows if r["campaign"] in config.SWEEP_EXEMPT_CAMPAIGNS]
    out.append(f"# {len(rows)} instances: keep {n['keep']}, stop {n['stop']}, exempt-until {n['exempt-until']}; "
               f"{len(ex)} in exempt campaigns; {sum(1 for r in rows if r['state'] == 'running')} running")
    return "\n".join(out)


def describe_live(regions: list[str], profile: str = config.DEFAULT_PROFILE) -> list[tuple[str, dict]]:
    """Read-only: one `aws ec2 describe-instances` per region through fleet.aws.run (a READ op: no permit, the
    `timeout 60 aws ... --no-cli-pager` wrapper). No other call."""
    import os
    from . import aws
    os.environ["AWS_PROFILE"] = profile
    os.environ["AWS_PAGER"] = ""
    return [(r, aws.run("ec2", "describe-instances", [], region=r) or {}) for r in regions]


def _records() -> dict:
    """Fleet state boxes, read without the lock or any write (state.json); {} when unreadable."""
    import os
    try:
        with open(os.path.join(config.fleet_dir(), "state.json")) as f:
            return (json.load(f) or {}).get("boxes") or {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- rearm (mutating: tags only)

class RearmFailed(CapRefused):
    def __init__(self, msg: str, result: dict):
        super().__init__(msg)
        self.result = result


REARM_STATES = ("running", "stopped")


def rearm_cap(now: float, end: int | None = None, cap: int | None = None) -> int:
    """The cap to write: end + SWEEP_CAP_END_MARGIN_H, or cap. Absolute: the same plan always gives the same cap.
    Refused (ValueError) unless now < cap <= now + 14 h."""
    if (end is None) == (cap is None):
        raise ValueError("refused: give exactly one of --end (planned rehearsal end) or --cap")
    c = int(end + config.SWEEP_CAP_END_MARGIN_H * 3600) if end is not None else int(cap)
    if c <= now:
        raise ValueError(f"refused: cap {iso(c)} is not in the future")
    if c > now + config.SWEEP_CAP_MAX_AHEAD_H * 3600:
        raise ValueError(f"refused: cap {iso(c)} is more than {config.SWEEP_CAP_MAX_AHEAD_H} h ahead "
                         f"(latest allowed {iso(now + config.SWEEP_CAP_MAX_AHEAD_H * 3600)})")
    return c


def _tags_of(inst: dict) -> dict:
    return {t["Key"]: t.get("Value", "") for t in inst.get("Tags", []) or []}


def attest_box(region: str, iid: str, cap: int) -> dict:
    """Running box: up to ATTEST_TRIES rounds (10 s apart), EACH a fresh describe (guard) + gpubox-autooff --dry-run
    over ssh, until the observed sweep-cap tag, shutoff tag and on-box deadline all equal the requested `cap`
    (attest_problem(..., expected=cap)). Tags and the public ip are re-read every round, so an eventually consistent
    tag write passes once it is visible, and a stale read-back never passes. -> {ok, problem, autooff, tags, tries}.
    Never raises on a mismatch."""
    from . import aws, guard, health, ops, state
    cap = int(cap)
    ao, t, problem, tries = {}, {}, "no attestation round ran", 0
    for i in range(ATTEST_TRIES):
        tries = i + 1
        _, inst = guard.authorize("ssh-verify", region, iid, state.load())       # fresh describe every round
        if i == 0 and (inst.get("MetadataOptions") or {}).get("InstanceMetadataTags") != "enabled":
            permit, _ = guard.authorize("modify-instance-metadata-options", region, iid, state.load())
            aws.run("ec2", "modify-instance-metadata-options",
                    ["--instance-id", iid, "--instance-metadata-tags", "enabled"], region=region, permit=permit)
        t = _tags_of(inst)
        ip = inst.get("PublicIpAddress")
        if not ip:
            ao, problem = {}, "no public ip: the on-box timer cannot be read"
        else:
            ao = (health.probe(ip, iid) or {}).get("autooff_parsed") or {}
            problem = attest_problem(t, ao, expected=cap)
        if problem is None:
            break
        if i < ATTEST_TRIES - 1:
            ops._sleep(10)
    with state.locked() as s:
        state.record_box(s, iid, deadline=ao.get("deadline"), deadline_source=ao.get("source"),
                         cap_attested=problem is None, cap_attested_cap=cap, cap_attested_at=int(ops._now()),
                         cap_attest_why=problem or f"deadline == cap {cap}")
    return {"ok": problem is None, "problem": problem, "autooff": ao, "tries": tries,
            "tags": {k: t.get(k) for k in (config.SHUTOFF_KEY, config.SWEEP_CAP_KEY)}}


def cmd_rearm(end: int | None = None, cap: int | None = None, campaign: str = config.SWEEP_EXEMPT_CAMPAIGNS[0],
              box_id: str | None = None, dry_run: bool = False) -> dict:
    """Arm the campaign's ONE absolute cap on every box (or re-arm/attest one box at the already armed cap).
    Order: validate everything (no write) -> record status=pending -> per box: write shutoff-at = sweep-cap-at = cap
    unless both already hold it -> attest every running box -> record status=armed. Any refusal before the writes
    changes nothing; any failure after them records status=failed and raises RearmFailed (fleet up then refuses)."""
    from . import aws, guard, ops, state
    if campaign not in config.SWEEP_EXEMPT_CAMPAIGNS:
        raise CapRefused(f"refused: {campaign} is not a sweep-exempt campaign {config.SWEEP_EXEMPT_CAMPAIGNS}")
    now = ops._now()
    try:
        c = rearm_cap(now, end, cap)
    except ValueError as e:
        raise CapRefused(str(e)) from None
    ops.check_account()
    with caps_lock():
        st, rec = ops._sync()
        prev = recorded(campaign) or {}
        # ---- 1. validate every target before any write (the recorded cap included)
        if box_id:
            r = st["boxes"].get(box_id)
            if not r or not r.get("active", True):
                raise CapRefused(f"refused: {box_id} is not an active box in the fleet state; nothing changed")
            if r.get("campaign") != campaign:
                raise CapRefused(f"refused: {box_id} is campaign {r.get('campaign')!r}, not {campaign}; nothing changed")
            prev = recorded(campaign) or {}
            if prev.get("cap") != c or prev.get("status") != ARMED:
                raise CapRefused(f"refused: --box re-arms one box at the campaign's armed cap only "
                                 f"(armed: {prev.get('cap') if prev.get('status') == ARMED else 'none'}, asked {c}); "
                                 "a new cap goes on every box: omit --box; nothing changed")
            bad = receipt_problem(campaign, prev)
            if bad:
                raise CapRefused(f"refused: --box needs the campaign's ARMED receipt ({bad}); {RECOVER_HINT}; "
                                 "nothing changed")
        targets = state.active_boxes(st, campaign, box_id)
        if targets and c > now + config.MAX_HOURS * 3600:
            raise CapRefused(f"refused: cap {iso(c)} is more than {config.MAX_HOURS} h ahead and the campaign has "
                             f"{len(targets)} box(es): the on-box gpubox-autooff timer cannot be armed for it exactly "
                             "(it caps every deadline at 12 h); re-arm once the cap is within 12 h; nothing changed")
        # ---- 1a. (v6, astra2 r5) the live campaign census, with live ownership of every recorded box, BEFORE the
        # per-target guard reads: a recorded box that lost its ownership invalidates the campaign (receipt dropped,
        # not ready) instead of only refusing this rearm; it is never adopted or touched
        if dry_run:
            disc = census_discrepancies(campaign, st, campaign_census(campaign, st=st), rec)
        else:
            disc = census_check(campaign, st, rec, "rearm, before any write")
        suspect = {d["id"] for d in disc}
        pre = {}
        for b in targets:
            if b["id"] in suspect:
                continue
            if b.get("state") not in REARM_STATES:
                raise CapRefused(f"refused: {b['id']} is {b.get('state')} (want {' or '.join(REARM_STATES)}): its "
                                 "timer cannot be attested; nothing changed")
            try:
                _, inst = guard.authorize("create-tags", b["region"], b["id"], state.load())
            except aws.GuardError as e:
                raise CapRefused(f"refused: {e}; nothing changed") from None
            ec2 = (inst.get("State") or {}).get("Name")
            if ec2 not in REARM_STATES:
                raise CapRefused(f"refused: {b['id']} is {ec2} in EC2; nothing changed")
            if ec2 == "running" and not inst.get("PublicIpAddress"):
                raise CapRefused(f"refused: {b['id']} is running without a public ip: its timer cannot be attested; "
                                 "nothing changed")
            pre[b["id"]] = inst
        rows = []
        for b in targets:
            if b["id"] in suspect:
                continue
            t = _tags_of(pre[b["id"]])
            rows.append({"id": b["id"], "name": b.get("name"), "state": (pre[b["id"]].get("State") or {}).get("Name"),
                         "old_cap": t.get(config.SWEEP_CAP_KEY), "old_shutoff": t.get(config.SHUTOFF_KEY), "cap": c,
                         "cap_iso": iso(c)})
        res = {"campaign": campaign, "cap": c, "cap_iso": iso(c), "dry_run": dry_run, "results": rows}
        # ---- 1b. (v5, astra r4) the live campaign census must match the controlled roster before anything is
        # written or certified; a discrepancy fails the campaign (no receipt, not ready) and touches no orphan
        if dry_run:
            res["discrepancies"] = disc
            for r in rows:
                r["result"] = (f"would set {config.SHUTOFF_KEY} and {config.SWEEP_CAP_KEY} -> {c} ({iso(c)}) and "
                               + ("attest the on-box timer" if r["state"] == "running" else "attest at its start"))
            if disc:
                res["result"] = f"would fail: campaign census: {format_discrepancies(disc)}"
            return res
        if disc:
            res.update(result="failed", discrepancies=disc)
            raise RearmFailed(f"failed: sweepcap rearm {campaign} cap {c} ({iso(c)}): campaign census: "
                              f"{format_discrepancies(disc)}; nothing was written, the campaign is failed (no ARMED "
                              f"receipt, every box not ready) and no orphan was touched; resolve the orphans by hand, "
                              f"then {RECOVER_HINT}", res)
        # ---- 2. write + attest
        record_cap(campaign, c, end, now, status="pending")
        ops.log(f"sweepcap rearm {campaign}: cap {c} ({iso(c)}) recorded as pending in {caps_path()}")
        failures = []
        for r in rows:
            b = next(x for x in targets if x["id"] == r["id"])
            try:
                if r["old_cap"] == str(c) and r["old_shutoff"] == str(c):
                    r["write"] = "unchanged (already the cap)"
                else:
                    permit = guard.authorize_extend_tag(b["region"], b["id"], state.load(), c, ops._now())
                    aws.run("ec2", "create-tags", ["--resources", b["id"], "--tags",
                                                   f"Key={config.SHUTOFF_KEY},Value={c}",
                                                   f"Key={config.SWEEP_CAP_KEY},Value={c}"],
                            region=b["region"], permit=permit)
                    r["write"] = "tagged"
                with state.locked() as s:
                    state.record_box(s, b["id"], shutoff_at=c, sweep_cap=c)
                r["shutoff_aligned"] = c
                ops.log(f"sweepcap rearm {b['id']} ({b.get('name')}): {config.SWEEP_CAP_KEY} {r['old_cap']} -> {c}, "
                        f"{config.SHUTOFF_KEY} {r['old_shutoff']} -> {c} ({iso(c)}): {r['write']}")
                if r["state"] == "running":
                    a = attest_box(b["region"], b["id"], c)
                    ok = a["ok"] and (a["autooff"] or {}).get("deadline") == c   # verified only for the asked cap
                    r.update(verified=ok, autooff=a["autooff"], attest_tries=a["tries"],
                             attest=a["problem"] or (f"deadline == cap {c}" if ok else
                                                     f"on-box deadline {(a['autooff'] or {}).get('deadline')} != {c}"))
                    if not ok:
                        failures.append(f"{b['id']}: {a['problem']}")
                else:
                    r.update(verified=None, attest="stopped: its start re-reads the cap and the gate attests it")
                r["result"] = "armed" if r.get("verified") is not False else "FAILED attestation"
            except (aws.GuardError, aws.AwsError, CapRefused) as e:
                r["result"] = f"FAILED: {type(e).__name__}: {e}"
                failures.append(f"{b['id']}: {type(e).__name__}: {e}")
        if not failures:                      # re-census right before the all-boxes receipt is certified
            disc = census_check(campaign, state.load(), None, "rearm, before the receipt")
            if disc:
                res["discrepancies"] = disc
                failures.append(f"campaign census: {format_discrepancies(disc)}")
        if failures:
            why = "; ".join(failures)
            record_cap(campaign, c, end, now, status="failed", why=why)       # no receipt: dispatch stops
            _unready_campaign(campaign, rows, f"sweep cap rearm failed: {why}")
            ops.log(f"ALERT sweepcap rearm {campaign}: FAILED ({why}); cap NOT armed; every box of the campaign "
                    f"marked not ready; {RECOVER_HINT}")
            res["result"] = "failed"
            raise RearmFailed(f"failed: sweepcap rearm {campaign} cap {c} ({iso(c)}): " + why
                              + f"; the cap is NOT armed and the campaign is failed (no dispatch, the gate refuses "
                              f"every box); {RECOVER_HINT}", res)
        receipt = prev["receipt"] if box_id else make_receipt(campaign, c, now, rows)
        record_cap(campaign, c, end, now, status=ARMED, receipt=receipt)
        ops.log(f"sweepcap rearm {campaign}: cap {c} ({iso(c)}) armed on {len(rows)} box(es); receipt "
                f"{receipt['id'][:12]} ({'kept: --box' if box_id else 'all boxes'})")
        res["result"] = "armed"
        res["receipt"] = receipt["id"]
        res["discrepancies"] = []
        return res


def _unready_campaign(campaign: str, rows: list[dict], why: str) -> None:
    """A failed rearm: every active box of the campaign stops being dispatchable (ready False); a running box that
    did not verify the new cap also loses its attestation."""
    from . import state
    bad = {r["id"] for r in rows if r.get("state") == "running" and r.get("verified") is not True}
    with state.locked() as s:
        for b in state.active_boxes(s, campaign):
            f = {"ready": False, "gate": why}
            if b["id"] in bad:
                f.update(cap_attested=False, cap_attest_why=why)
            state.record_box(s, b["id"], **f)


def cmd_recover_stop(campaign: str = config.SWEEP_EXEMPT_CAMPAIGNS[0], unreachable_ok: bool = False) -> dict:
    """The stop-side recovery of a campaign whose rearm failed (or any time): stop every active box of the campaign
    through ops.take_down (every guard and the D18 tenant rule unchanged), then a fresh describe per box as the EC2
    receipt of its ACTUAL state. Recorded status `stopped` only when every box is stopped or terminated AND the live
    campaign census has no unaccounted id (v5); `failed` with the boxes still up; `incomplete` (owned boxes down, but
    campaign-tagged orphans exist: listed, never touched). None is armed: nothing is dispatched until a full rearm."""
    from . import aws, ops, state
    if campaign not in config.SWEEP_EXEMPT_CAMPAIGNS:
        raise CapRefused(f"refused: {campaign} is not a sweep-exempt campaign {config.SWEEP_EXEMPT_CAMPAIGNS}")
    ops.check_account()
    with caps_lock():
        prev = recorded(campaign) or {}
        st, rec = ops._sync()
        targets = state.active_boxes(st, campaign)
        now = ops._now()
        # first: the campaign is not dispatchable while the stops run (and stays so if one raises)
        record_cap(campaign, prev.get("cap") if isinstance(prev.get("cap"), int) else 0, prev.get("end"), now,
                   status="failed", why=f"recover --stop in progress (was {prev.get('status') or 'none'})")
        _unready_campaign(campaign, [], "sweep cap recover --stop")
        results, up = [], []
        for b in targets:
            try:
                r = ops.take_down(b, terminate=False, unreachable_ok=unreachable_ok, why="sweepcap-recover")
            except (aws.GuardError, aws.AwsError, ops.Refused) as e:
                r = {"id": b["id"], "name": b.get("name"), "result": f"FAILED: {type(e).__name__}: {e}"}
            got = aws.paginate_instances(b["region"], [], [b["id"]])
            ec2 = (got[0].get("State") or {}).get("Name") if got else None
            r["receipt"] = {"ec2_state": ec2, "at": int(ops._now())}
            if ec2 not in ("stopped", "terminated"):
                up.append(f"{b['id']}: {ec2} ({r.get('result')})")
            results.append(r)
        # v5 (astra r4): every campaign-tagged box gets an observed disposition before an aggregate success. The live
        # census after the stops, matched against the roster: an unaccounted (orphan) id is listed, never touched,
        # and the aggregate is `incomplete`, not `stopped`.
        st_now = state.load()
        orphans = census_discrepancies(campaign, st_now, campaign_census(campaign, st=st_now), rec)
        # v6 (astra2 r5): a recorded box that failed live ownership is listed with the orphans (observed state, not
        # controlled), never counted as a controlled box that is up or down; and no aggregate success while any
        # per-box step FAILED (e.g. GuardError) or any box failed the ownership check
        suspect = {o["id"] for o in orphans}
        up = [u for u in up if u.split(":", 1)[0] not in suspect]
        failed_steps = [f"{r['id']}: {r.get('result')}" for r in results
                        if str(r.get("result") or "").startswith("FAILED")]
        status = "failed" if up else "incomplete" if (orphans or failed_steps) else "stopped"
        parts = []
        if up:
            parts.append(f"still up: {'; '.join(up)}")
        if failed_steps:
            parts.append(f"{len(failed_steps)} per-box step(s) FAILED: {'; '.join(failed_steps)}")
        if orphans:
            parts.append(f"{len(orphans)} campaign-tagged box(es) not in the controlled roster or failing live "
                         f"ownership, NOT touched "
                         f"(resolve by hand): {format_discrepancies(orphans)}")
        why = (f"recover --stop: {len(targets)} controlled box(es); " + "; ".join(parts) if parts
               else f"recover --stop: {len(targets)} box(es) stopped (EC2 receipts); campaign census matches")
        record_cap(campaign, prev.get("cap") if isinstance(prev.get("cap"), int) else 0, prev.get("end"), ops._now(),
                   status=status, why=why)
        if orphans or failed_steps:
            _unready_campaign(campaign, [], why)
        ops.log(f"{'ALERT ' if status != 'stopped' else ''}sweepcap recover --stop {campaign}: {status}: {why}")
        return {"campaign": campaign, "result": status, "why": why, "results": results, "orphans": orphans}


# ---------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m fleet.sweepcap", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry-run", help="list every instance with id, campaign, cap and the sweep's action (read-only)")
    src = d.add_mutually_exclusive_group(required=True)
    src.add_argument("--live", action="store_true", help="aws ec2 describe-instances per region (60 s bound each)")
    src.add_argument("--describe-json", action="append", metavar="REGION=FILE")
    d.add_argument("--region", action="append", help=f"with --live (default {config.REGIONS})")
    d.add_argument("--profile", default=config.DEFAULT_PROFILE)
    d.add_argument("--now", help="evaluate at this time (epoch or ISO; default: now)")
    d.add_argument("--json", action="store_true")
    r = sub.add_parser("rearm", help="arm the cap (= planned end + 2 h) on the campaign's boxes and attest it")
    r.add_argument("--end", help="planned rehearsal end (epoch or YYYY-MM-DDTHH:MM[:SS]Z)")
    r.add_argument("--cap", help="the cap itself instead of --end")
    r.add_argument("--campaign", default=config.SWEEP_EXEMPT_CAMPAIGNS[0])
    r.add_argument("--box", help="re-arm / re-attest one box at the campaign's already armed cap")
    r.add_argument("--dry-run", action="store_true")
    rc = sub.add_parser("recover", help="a failed campaign: stop every box of it (EC2 receipts); a full rearm is the "
                                        "other way out")
    rc.add_argument("--stop", action="store_true", required=True)
    rc.add_argument("--campaign", default=config.SWEEP_EXEMPT_CAMPAIGNS[0])
    rc.add_argument("--unreachable-ok", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "dry-run":
        now = parse_when(a.now) if a.now else time.time()
        if a.live:
            described = describe_live(a.region or list(config.REGIONS), a.profile)
        else:
            described = []
            for spec in a.describe_json:
                reg, _, path = spec.partition("=")
                with open(path) as f:
                    described.append((reg, json.load(f)))
        rows = listing_rows(described, now, _records())
        print(json.dumps({"now": int(now), "now_iso": iso(now), "rows": rows}, indent=1) if a.json
              else format_listing(rows, now))
        return 0
    from . import aws, ops
    if a.cmd == "recover":
        try:
            res = cmd_recover_stop(a.campaign, a.unreachable_ok)
        except (CapRefused, ops.Refused, aws.GuardError) as e:
            print(str(e), file=sys.stderr)
            return 2
        print(json.dumps(res, indent=2))
        return 0 if res["result"] == "stopped" else 2
    try:
        res = cmd_rearm(parse_when(a.end) if a.end else None, parse_when(a.cap) if a.cap else None, a.campaign,
                        a.box, a.dry_run)
    except RearmFailed as e:
        print(json.dumps(e.result, indent=2))
        print(str(e), file=sys.stderr)
        return 2
    except (CapRefused, ops.Refused, aws.GuardError, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
