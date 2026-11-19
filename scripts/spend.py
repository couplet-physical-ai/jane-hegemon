#!/usr/bin/env python3
"""Total spend of the Jane-Hegemon effort against Felipe's $5,000 budget (all lineages, campaigns and LLM).

The core's per-lineage spend.jsonl prices cells, not boxes: idle box time, boot/gate time, parity/probe campaigns,
EBS, public IPv4 and Jev are missing from it. This script builds the honest total from exact sources:

  EC2   every instance the jane-hegemon fleet controller ever ran (fleet state.json + mutations.jsonl + a live
        describe by the controller tag). Running intervals come from CloudTrail (Run/Start/Stop/Terminate and
        spot-interruption Stop/Start by `InstanceTermination`), closed by the live state's transition time or the
        fleet's ended_at when CloudTrail has no event (an instance-initiated shutdown leaves none). Spot intervals
        are priced on the AZ's spot price history, on-demand at list; root EBS (gp3 size, IOPS and throughput above
        baseline, from the RunInstances request) from launch to termination; one public IPv4 per running hour.
  LLM   Jane nights (night.json llm_usd; phi.jsonl usage for a night that never wrote one), Jane realtime calls
        (arms rows usd_realtime), Jev calls (jev_calls.jsonl token usage, priced at an assumed rate: TypeSafe does
        not publish one) and the drafter (the core's spend.jsonl drafter rows, Bedrock tokens at list).

Writes $JH_ROOT/spend/{total.json, history.jsonl, SUMMARY.md}; ALERT-<line> + a change-ledger note the first time the
total crosses the alert line (80 % of the budget: $8,000 of Felipe's $10,000, D57). The budget stop: when the total
reaches budget - JH_BUDGET_STOP_RESERVE_USD (8 % of the budget, $800: the generations in flight plus a final; stop at
$9,200, the same 92 % as D38's $4,600 of $5,000), RUN/STOP `budget: ...` for the active lineage (never over another STOP), BUDGET-STOP + a
change-ledger note once; the lineage driver ends the lineage on it and starts no next one (docs/operations/spend.md).
`spend.py remaining` prints budget - total (a number) for the lineage driver's --max-usd.
Burn and runway (scripts/runway.py): total.json `runway` = the honest total's 6 h / 24 h slope from history.jsonl, the
fleet run-rate (fleet/status.json usd_h_total), days to the $9,200 stop and the $8,000 alert (ET dates), and the burn
alert: 6 h burn over $45/h -> ALERT-BURN45 + one `spend-burn-alert` event in the running lineage's events.jsonl, once
per crossing, re-armed after 2 h below $40/h.

Everything is cached under $JH_ROOT/spend/cache (CloudTrail per instance, spot price history per AZ/type, file
scans by size+mtime) so a run is a handful of AWS calls. Read-only on AWS and on run dirs.
"""
from __future__ import annotations

import argparse
import calendar
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
try:
    from fleet import config as fleet_config  # REGIONS, TYPES (on-demand list), tag keys
except Exception:  # noqa: BLE001 - the tracker must run even if the fleet package moves
    fleet_config = None

ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
OUT = ROOT / "spend"
CACHE = OUT / "cache"
FLEET = Path(os.environ.get("FLEET_DIR", str(ROOT / "fleet")))
RUNS = ROOT / "runs"
PROFILE = os.environ.get("AWS_PROFILE", "exowatt-sso")

# Felipe's total for the whole effort: $5,000 (Nov 17, D35/D38), raised to $10,000 (Nov 18, D57).
BUDGET = float(os.environ.get("JH_BUDGET_USD", "10000"))
ALERT_AT = float(os.environ.get("JH_BUDGET_ALERT_USD", str(0.8 * BUDGET)))     # report to the overseer once: $8,000
# The honest stop: the generation in flight (~$150-250) and a final (~$50-100) still have to be paid after it. 8 % of
# the budget keeps D38's ratio ($4,600 of $5,000 -> $9,200 of $10,000).
STOP_RESERVE = float(os.environ.get("JH_BUDGET_STOP_RESERVE_USD", str(0.08 * BUDGET)))
STOP_AT = BUDGET - STOP_RESERVE
SINCE = datetime(2026, 11, 16, tzinfo=timezone.utc)      # the effort's first box (smoke) launched 2026-11-16 21:57Z
DEADLINE_S = 100                                          # AWS refresh stops here; cached data covers the rest
CT_REFRESH_S = 600                                        # re-read CloudTrail for a live instance every 10 min
CE_REFRESH_S = 6 * 3600                                   # Cost Explorer costs $0.01/call and lags ~24 h
STALE_S = 20 * 60                                         # `remaining` recomputes when total.json is older

REGIONS = list(getattr(fleet_config, "REGIONS", ["us-east-1", "us-east-2", "us-west-2", "ap-northeast-1"]))
CONTROLLER_KEY = getattr(fleet_config, "CONTROLLER_KEY", "exowatt:controller")
CONTROLLER = getattr(fleet_config, "CONTROLLER", "jane-hegemon")
POOL_KEY = getattr(fleet_config, "POOL_KEY", "exowatt:lane-pool")
OD_USD_H = {k: v[2] for k, v in getattr(fleet_config, "TYPES", {}).items()}
OD_OVERRIDE = dict(getattr(fleet_config, "OD_PRICE_OVERRIDE", {}))

# EBS gp3 list (USD per month): GB, IOPS above 3000, MB/s above 125. us-east-1/us-east-2/us-west-2 are identical.
GP3 = {"default": (0.08, 0.005, 0.04), "ap-northeast-1": (0.096, 0.006, 0.048)}
IPV4_USD_H = 0.005                        # every in-use public IPv4 address (AWS, since 2024-02)
# Jev (TypeSafe System One, api.typesafe.ai) logs tokens but TypeSafe publishes no per-token rate. Priced at the
# Exowatt gateway's Opus 5.5 list rate (~/.pi/agent/models.json `opus`), deliberately high so the total does not
# undercount. Override with JH_JEV_USD_PER_MTOK="in,out".
JEV_RATE = tuple(float(x) for x in os.environ.get("JH_JEV_USD_PER_MTOK", "4,20").split(","))
LINEAGE_CAMPAIGN = re.compile(r"^jh-l\d+$")   # lineage lane campaigns (JH_LANE_CAMPAIGNS default jh-l1)
LANE_CAMPAIGN = (os.environ.get("JH_LANE_CAMPAIGNS", "jh-l1").split(",") or ["jh-l1"])[0]
OUTSIDE = "outside-lineages"
CATS = ["gpu_boxes", "cpu_boxes", "ebs", "ipv4", "jane_nights", "jane_realtime", "jev", "drafter", "vlm_train", "vlm_infer"]
# Other places Jane/Jev LLM calls are logged (jev_calls.jsonl), attributed to a campaign by directory.
LLM_DIRS = {"janegate": "janegate", "smoke": "smoke", "mjprobe": "jh-mjprobe", "findings": OUTSIDE,
            "sealed/ft-validate": "jh-ft"}   # first-time task validation (champion Jev calls); canaries below

T0 = time.time()
WARN: list[str] = []


# ------------------------------------------------------------------------------------------------ small helpers
def now() -> float:
    return time.time()


def iso(t: float | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    if isinstance(s, datetime):
        return s.timestamp()
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def load_json(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def save_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True, default=str))
    os.replace(tmp, p)


def jsonl(p: Path):
    try:
        with open(p, "rb") as f:
            for raw in f:
                try:
                    yield json.loads(raw)
                except ValueError:
                    continue
    except OSError:
        return


def is_gpu(itype: str | None) -> bool:
    return bool(itype) and itype.split(".")[0][:1] in ("g", "p")


def out_of_time() -> bool:
    return now() - T0 > DEADLINE_S


# ------------------------------------------------------------------------------------------------ AWS (read-only)
class Aws:
    def __init__(self, enabled: bool):
        self.ok = False
        self.err = None
        self._c = {}
        if not enabled:
            self.err = "disabled (--no-aws)"
            return
        try:
            import boto3
            from botocore.config import Config
            self._cfg = Config(connect_timeout=10, read_timeout=60, retries={"max_attempts": 4, "mode": "standard"})
            self._s = boto3.Session(profile_name=PROFILE)
            self._s.client("sts", config=self._cfg).get_caller_identity()
            self.ok = True
        except Exception as e:  # noqa: BLE001 - expired SSO etc.: fall back to the cache
            self.err = f"{type(e).__name__}: {str(e)[:200]}"

    def client(self, svc: str, region: str):
        k = (svc, region)
        if k not in self._c:
            self._c[k] = self._s.client(svc, region_name=region, config=self._cfg)
        return self._c[k]


# ------------------------------------------------------------------------------------------------ instances
def discover(aws: Aws) -> dict[str, dict]:
    """Every instance the controller ever ran: fleet state, its mutation journal, a live tag describe."""
    inst: dict[str, dict] = {}
    st = load_json(FLEET / "state.json", {}) or {}
    for iid, b in (st.get("boxes") or {}).items():
        inst[iid] = {"id": iid, "region": b.get("region"), "az": b.get("az"), "type": b.get("type"),
                     "campaign": b.get("campaign"), "name": b.get("name"), "lifecycle": b.get("lifecycle"),
                     "fleet": {k: b.get(k) for k in ("state", "launched_at", "ended_at", "run_s", "usd", "usd_h",
                                                       "created", "last_start_at", "started_at")}}
    for r in jsonl(FLEET / "mutations.jsonl"):
        op = r.get("op") or ""
        for iid in r.get("ids") or []:
            if not str(iid).startswith("i-"):
                continue
            d = inst.setdefault(iid, {"id": iid, "region": r.get("region"), "fleet": {}})
            d.setdefault("region", r.get("region"))
            if op.endswith("run-instances") and r.get("rc") == 0:
                m = re.search(r'launch (\S+) \("([^"]+)"\)', r.get("why") or "")
                if m:
                    d.setdefault("name", m.group(1))
                    d["campaign"] = d.get("campaign") or m.group(2)
                d.setdefault("mut_launch", r.get("ts"))
            if op.endswith("terminate-instances") and r.get("rc") == 0:
                d["mut_terminate"] = r.get("ts")
    cache = load_json(CACHE / "describe.json", {}) or {}
    if aws.ok:
        for region in REGIONS:
            try:
                pages = aws.client("ec2", region).get_paginator("describe_instances").paginate(
                    Filters=[{"Name": f"tag:{CONTROLLER_KEY}", "Values": [CONTROLLER]}])
                seen = {}
                for page in pages:
                    for res in page.get("Reservations", []):
                        for i in res.get("Instances", []):
                            tags = {t["Key"]: t["Value"] for t in i.get("Tags") or []}
                            seen[i["InstanceId"]] = {
                                "region": region, "state": (i.get("State") or {}).get("Name"),
                                "reason": i.get("StateTransitionReason") or "", "type": i.get("InstanceType"),
                                "az": (i.get("Placement") or {}).get("AvailabilityZone"),
                                "lifecycle": i.get("InstanceLifecycle") or "on-demand",
                                "launch": parse_ts(i.get("LaunchTime")), "ipv4": bool(i.get("PublicIpAddress")),
                                "campaign": tags.get(POOL_KEY), "name": tags.get("Name"), "seen_at": now()}
                for iid, v in seen.items():
                    cache[iid] = v
                for iid, v in cache.items():   # in our region but no longer described: gone (terminated > ~1 h)
                    if v.get("region") == region and iid not in seen and v.get("state") != "gone":
                        v.update(state="gone", gone_seen_at=now())
            except Exception as e:  # noqa: BLE001
                WARN.append(f"describe-instances {region}: {type(e).__name__}: {str(e)[:120]}")
        save_json(CACHE / "describe.json", cache)
    for iid, v in cache.items():
        d = inst.setdefault(iid, {"id": iid, "fleet": {}})
        d["live"] = v
        for k in ("region", "type", "az", "campaign", "name", "lifecycle"):
            if v.get(k) and not d.get(k):
                d[k] = v[k]
    return inst


CT_NAMES = {"RunInstances", "StartInstances", "StopInstances", "TerminateInstances", "BidEvictedEvent"}


def cloudtrail(aws: Aws, d: dict) -> dict:
    """{fetched_at, events: [{t, name, user, err}], run: {...}} for one instance, cached."""
    iid, region = d["id"], d.get("region")
    p = CACHE / "cloudtrail" / f"{iid}.json"
    c = load_json(p)
    end_known = c and c.get("final")
    fresh = c and now() - c.get("fetched_at", 0) < CT_REFRESH_S
    if end_known or fresh or not aws.ok or not region or out_of_time():
        if c is None:
            WARN.append(f"{iid}: no CloudTrail data (aws {'off' if not aws.ok else 'skipped: time budget'})")
        return c or {"events": [], "run": {}, "fetched_at": 0}
    events, run = [], {}
    try:
        pages = aws.client("cloudtrail", region).get_paginator("lookup_events").paginate(
            LookupAttributes=[{"AttributeKey": "ResourceName", "AttributeValue": iid}], StartTime=SINCE)
        for page in pages:
            for e in page.get("Events", []):
                if e.get("EventName") not in CT_NAMES:
                    continue
                ev = json.loads(e.get("CloudTrailEvent") or "{}")
                events.append({"t": parse_ts(e.get("EventTime")), "name": e["EventName"],
                               "user": e.get("Username"), "err": ev.get("errorCode")})
                if e["EventName"] == "RunInstances" and not ev.get("errorCode"):
                    rp = ev.get("requestParameters") or {}
                    item = next((x for x in ((ev.get("responseElements") or {}).get("instancesSet") or {})
                                 .get("items", []) if x.get("instanceId") == iid), {})
                    bdm = [(x.get("ebs") or {}) for x in (rp.get("blockDeviceMapping") or {}).get("items", [])]
                    tags = {}
                    for ts in (rp.get("tagSpecificationSet") or {}).get("items", []):
                        for t in ts.get("tags") or []:
                            tags[t.get("key")] = t.get("value")
                    run = {"t": parse_ts(e.get("EventTime")), "type": item.get("instanceType") or rp.get("instanceType"),
                           "az": (item.get("placement") or {}).get("availabilityZone"),
                           "lifecycle": item.get("instanceLifecycle")
                           or ((rp.get("instanceMarketOptions") or {}).get("marketType")) or "on-demand",
                           "ebs": bdm, "campaign": tags.get(POOL_KEY), "name": tags.get("Name")}
            time.sleep(0.3)   # lookup-events: 2 requests/s per region
    except Exception as e:  # noqa: BLE001
        WARN.append(f"cloudtrail {iid}: {type(e).__name__}: {str(e)[:120]}")
        return c or {"events": [], "run": {}, "fetched_at": 0}
    events.sort(key=lambda x: x["t"] or 0)
    c = {"fetched_at": now(), "events": events, "run": run or (c or {}).get("run") or {}}
    save_json(p, c)
    return c


def gone_end(d: dict) -> tuple[float | None, str]:
    """When an instance no longer described ended, from whatever recorded it."""
    f = d.get("fleet") or {}
    for k, src in ((f.get("ended_at"), "fleet ended_at"), (d.get("mut_terminate"), "fleet mutation")):
        if k:
            return float(k), src
    return None, ""


REASON_TS = re.compile(r"\((\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) GMT\)")


def intervals(d: dict, ct: dict) -> dict:
    """Running intervals + volume lifetime for one instance. Billing stops at stopping/shutting-down: the first
    Stop/Terminate after a start closes the interval; repeated interruption Stops are ignored."""
    ivs, running, start, term, notes = [], False, None, None, []
    for e in ct.get("events", []):
        if e.get("err") or e.get("t") is None:
            continue
        n, t = e["name"], e["t"]
        if n in ("RunInstances", "StartInstances"):
            if running and n == "StartInstances":
                notes.append(f"start at {iso(t)} while running since {iso(start)} (stop not in CloudTrail; counted"
                             " as running: upper bound)")
                continue
            running, start = True, t
        elif n in ("StopInstances", "TerminateInstances", "BidEvictedEvent"):
            if running:
                ivs.append([start, t])
                running = False
            if n == "TerminateInstances" and term is None:
                term = t
    run = ct.get("run") or {}
    launch = run.get("t") or (ivs[0][0] if ivs else None)
    live = d.get("live") or {}
    f = d.get("fleet") or {}
    if launch is None:   # no CloudTrail RunInstances (aws off / too old): fall back to the fleet's own record
        launch = parse_ts(f.get("launched_at") or f.get("created") or d.get("mut_launch") or live.get("launch"))
        if launch and not ivs and not running:
            running, start = True, launch
            notes.append("no CloudTrail RunInstances: launch from fleet state")
    state = live.get("state") or f.get("state")
    end_src = "cloudtrail"
    if running:
        if state in ("running", "pending"):
            ivs.append([start, now()])
            end_src = "running now"
        else:
            m = REASON_TS.search(live.get("reason") or "")
            t = None
            if m and state != "gone":
                t = calendar.timegm(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                end_src = "describe StateTransitionReason"
            if t is None or t < start:
                t, end_src = gone_end(d)
            if t is None or t < start:
                t, end_src = now(), "end unknown: counted to now (upper bound)"
                notes.append(end_src)
            ivs.append([start, t])
            if state in ("terminated", "gone", "shutting-down") and term is None:
                term = t
    if term is None and state in ("terminated", "gone"):
        term = gone_end(d)[0] or (ivs[-1][1] if ivs else None)
    return {"ivs": ivs, "launch": launch, "terminated": term, "state": state, "end_src": end_src, "notes": notes}


# ------------------------------------------------------------------------------------------------ prices
class Spot:
    def __init__(self, aws: Aws):
        self.aws = aws
        self.p = CACHE / "spot.json"
        self.c = load_json(self.p, {}) or {}
        self.dirty = False

    def points(self, region: str, az: str, itype: str, lo: float, hi: float) -> list:
        k = f"{az}|{itype}"
        e = self.c.get(k)
        need_lo = e is None or e["lo"] > lo - 3600
        need_hi = e is not None and e["hi"] < hi - 60
        if (need_lo or need_hi) and self.aws.ok and not out_of_time():
            frm = lo - 2 * 86400 if need_lo else e["hi"] - 86400
            try:
                pts = {} if e is None else {str(t): v for t, v in e["pts"]}
                pages = self.aws.client("ec2", region).get_paginator("describe_spot_price_history").paginate(
                    AvailabilityZone=az, InstanceTypes=[itype], ProductDescriptions=["Linux/UNIX"],
                    StartTime=datetime.fromtimestamp(frm, timezone.utc), EndTime=datetime.fromtimestamp(now(), timezone.utc))
                for page in pages:
                    for r in page.get("SpotPriceHistory", []):
                        pts[str(r["Timestamp"].timestamp())] = float(r["SpotPrice"])
                e = {"lo": min(frm, e["lo"]) if e else frm, "hi": now(),
                     "pts": sorted([[float(t), v] for t, v in pts.items()])}
                self.c[k] = e
                self.dirty = True
            except Exception as ex:  # noqa: BLE001
                WARN.append(f"spot price {k}: {type(ex).__name__}: {str(ex)[:120]}")
        return (e or {}).get("pts") or []

    def cost(self, region, az, itype, s, t, fallback_h) -> tuple[float, str]:
        pts = self.points(region, az, itype, s, t) if az and itype else []
        if not pts:
            return (t - s) / 3600 * (fallback_h or 0.0), "fleet usd_h (no spot history)"
        usd, cur = 0.0, None
        for pt, price in pts:      # price in effect at s = last point at or before s
            if pt <= s:
                cur = price
        if cur is None:
            cur = pts[0][1]
        a = s
        for pt, price in pts:
            if pt <= s:
                continue
            if pt >= t:
                break
            usd += (pt - a) / 3600 * cur
            a, cur = pt, price
        usd += (t - a) / 3600 * cur
        return usd, "spot price history"

    def save(self):
        if self.dirty:
            save_json(self.p, self.c)


def od_rate(region, itype) -> float | None:
    return OD_OVERRIDE.get((region, itype)) or OD_USD_H.get(itype)


def ebs_rate_h(region: str, vols: list[dict], itype: str | None, t: float) -> tuple[float, str]:
    gb_m, iops_m, mbps_m = GP3.get(region, GP3["default"])
    src = "RunInstances request"
    if not vols:
        src = "fleet config default"
        cfg = (getattr(fleet_config, "CPU_ROOT_EBS", {}) if (itype and not is_gpu(itype))
               else getattr(fleet_config, "ROOT_EBS", {})) if fleet_config else {}
        vols = [{"volumeSize": cfg.get("VolumeSize", 1000 if is_gpu(itype) else 200), "volumeType": "gp3",
                 "iops": cfg.get("Iops"), "throughput": cfg.get("Throughput")}]
    hours = calendar.monthrange(*time.gmtime(t)[:2])[1] * 24
    usd_m = 0.0
    for v in vols:
        if (v.get("volumeType") or "gp3") != "gp3":
            src += f"; {v.get('volumeType')} priced as gp3"
        usd_m += float(v.get("volumeSize") or 0) * gb_m
        usd_m += max(0, int(v.get("iops") or 3000) - 3000) * iops_m
        usd_m += max(0, int(v.get("throughput") or 125) - 125) * mbps_m
    return usd_m / hours, src


# ------------------------------------------------------------------------------------------------ lineages
def lineage_windows() -> list[tuple[str, float, float]]:
    """[(lineage, start, end)]: a lineage owns the lane campaign's box time from its first event to the next
    lineage's first event (the last one: to now)."""
    starts = []
    for d in sorted(RUNS.glob("lineage-*")):
        if not re.fullmatch(r"lineage-\d+", d.name):
            continue
        t = None
        for r in jsonl(d / "events.jsonl"):
            t = parse_ts(r.get("ts"))
            if t:
                break
        if t:
            starts.append((d.name, t))
    starts.sort(key=lambda x: x[1])
    return [(n, s, starts[i + 1][1] if i + 1 < len(starts) else float("inf")) for i, (n, s) in enumerate(starts)]


def split(s: float, t: float, campaign: str | None, wins) -> list[tuple[str, float, float]]:
    if not campaign or not LINEAGE_CAMPAIGN.match(campaign) or not wins:
        return [(OUTSIDE, s, t)]
    out, cur = [], s
    for name, ws, we in wins:
        if we <= cur:
            continue
        if ws >= t:
            break
        if ws > cur:
            out.append((OUTSIDE, cur, ws))
            cur = ws
        b = min(t, we)
        out.append((name, cur, b))
        cur = b
        if cur >= t:
            break
    if cur < t:
        out.append((OUTSIDE, cur, t))
    return [x for x in out if x[2] > x[1]]


# ------------------------------------------------------------------------------------------------ file scans
class FileCache:
    """Per-file results keyed by size + mtime: an unchanged file is never re-read."""

    def __init__(self, name: str):
        self.p = CACHE / f"{name}.json"
        self.c = load_json(self.p, {}) or {}
        self.used = set()

    def get(self, path: Path, fn):
        try:
            st = path.stat()
        except OSError:
            return None
        k = str(path)
        self.used.add(k)
        e = self.c.get(k)
        sig = [st.st_size, st.st_mtime_ns]
        if e and e[0] == sig:
            return e[1]
        v = fn(path)
        self.c[k] = [sig, v]
        return v

    def save(self):
        self.c = {k: v for k, v in self.c.items() if k in self.used}
        save_json(self.p, self.c)


def scan_jev(path: Path) -> dict:
    b = path.read_bytes()
    r = {"sha": hashlib.sha1(b).hexdigest(), "jev_in": 0, "jev_out": 0, "jev_calls": 0, "jane_usd": 0.0,
         "jane_calls": 0}
    for raw in b.splitlines():
        if b'"usage"' not in raw and b'"l2j"' not in raw:
            continue
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if e.get("src") == "l2j":
            r["jane_usd"] += float(e.get("usd") or 0.0)
            r["jane_calls"] += 1 if e.get("sent", True) else 0
            continue
        u = e.get("usage")
        if isinstance(u, dict):
            r["jev_in"] += int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
            r["jev_out"] += int(u.get("output_tokens") or u.get("completion_tokens") or 0)
            r["jev_calls"] += 1
    return r


def scan_arms(path: Path) -> dict:
    d = load_json(path, [])
    rows = d if isinstance(d, list) else (d.get("rows") or [] if isinstance(d, dict) else [])
    return {"usd_realtime": sum(float(r.get("usd_realtime") or 0) for r in rows if isinstance(r, dict)),
            "rows": len(rows)}


def phi_usage(path: Path) -> dict:
    """USD from a phi JSON event stream (as night/run.py phi_usage): assistant message_end + compaction usage."""
    usd = 0.0
    for e in jsonl(path):
        t = e.get("type")
        u = None
        if t == "message_end" and (e.get("message") or {}).get("role") == "assistant":
            u = e["message"].get("usage")
        elif t == "compaction_end":
            u = (e.get("result") or {}).get("usage")
        if isinstance(u, dict):
            usd += float((u.get("cost") or {}).get("total") or 0.0)
    return {"usd": round(usd, 4)}


def scan_night(path: Path) -> dict:
    d = load_json(path, {}) or {}
    g = d.get("gpu_train") or {}   # lineage 4+ (D53): the night's GPU training jobs, metered at the box's $/h
    return {"llm_usd": d.get("llm_usd"), "rehearsal_usd": d.get("rehearsal_usd"),
            **({"gpu_usd": g.get("usd"), "gpu_min": g.get("min"), "gpu_jobs": g.get("jobs_run"),
                "gpu_checkpoints": len(g.get("checkpoints") or [])} if g else {})}


def llm(acc, wins) -> dict:
    """Jane nights, Jane realtime, Jev and drafter; returns detail for total.json."""
    jev_fc, arms_fc, night_fc, phi_fc = FileCache("files-jev"), FileCache("files-arms"), FileCache("files-night"), \
        FileCache("files-phi")
    seen_sha: set[str] = set()
    det = {"nights": [], "jev_tokens": defaultdict(lambda: [0, 0, 0]), "jane_calls_log_usd": 0.0,
           "realtime_rows": 0, "drafter": {}, "core": {}, "gpu_train": [], "vla_train": []}

    def jev_dir(root: Path, lineage: str, campaign: str):
        for dp, _dn, fn in os.walk(root):
            if "jev_calls.jsonl" not in fn:
                continue
            r = jev_fc.get(Path(dp) / "jev_calls.jsonl", scan_jev)
            if not r or r["sha"] in seen_sha:   # copies (a round's .n1 re-uses cells, smoke snapshots) count once
                continue
            seen_sha.add(r["sha"])
            usd = (r["jev_in"] * JEV_RATE[0] + r["jev_out"] * JEV_RATE[1]) / 1e6
            acc(lineage, campaign, "jev", usd)
            t = det["jev_tokens"][lineage]
            t[0] += r["jev_in"]
            t[1] += r["jev_out"]
            t[2] += r["jev_calls"]
            det["jane_calls_log_usd"] += r["jane_usd"]

    for run in sorted(p for p in RUNS.iterdir() if p.is_dir()) if RUNS.is_dir() else []:
        lineage = run.name if re.fullmatch(r"lineage-\d+", run.name) else OUTSIDE
        campaign = LANE_CAMPAIGN
        # nights: every night dir (incl. voided ones) under the run's rounds
        for nd in sorted(set(run.glob("rounds/*/night")) | set(run.glob("rounds/*/_void-night*/night"))):
            nj = night_fc.get(nd / "night.json", scan_night) if (nd / "night.json").exists() else None
            if nj and nj.get("llm_usd") is not None:
                usd, src = float(nj["llm_usd"]), "night.json llm_usd"
            elif (nd / "phi.jsonl").exists():
                usd, src = float(phi_fc.get(nd / "phi.jsonl", phi_usage)["usd"]), "phi.jsonl usage (no night.json)"
            else:
                continue
            acc(lineage, campaign, "jane_nights", usd)
            det["nights"].append({"night": str(nd.relative_to(RUNS)), "usd": round(usd, 4), "source": src})
            if nj and nj.get("gpu_usd") is not None:   # D53: itemised only; the box time is in gpu_boxes already
                det["gpu_train"].append({"night": str(nd.relative_to(RUNS)), "lineage": lineage,
                                         "usd": round(float(nj["gpu_usd"]), 4), "min": nj.get("gpu_min"),
                                         "jobs": nj.get("gpu_jobs"), "checkpoints": nj.get("gpu_checkpoints")})
        # D59/D61 (lineage 4+): the learned skills' gen-level training jobs (rounds/<id>/<skill>.json or -invalid.json)
        for sk in SKILLS:
            det.setdefault(f"{sk}_train", []).extend(scan_skill(run, lineage, sk))
        # realtime: the cells' rows (every arm, rehearsals included)
        for af in run.glob("rounds/*/arms/*.json"):
            r = arms_fc.get(af, scan_arms)
            if r:
                acc(lineage, campaign, "jane_realtime", r["usd_realtime"])
                det["realtime_rows"] += r["rows"]
        jev_dir(run, lineage, campaign)
        # drafter: the core's ledger (Bedrock tokens at list, filtered re-sends included)
        sp = [r for r in jsonl(run / "spend.jsonl")]
        if sp:
            by = defaultdict(float)
            for r in sp:
                by[r.get("phase") or "other"] += float(r.get("usd") or 0.0)
            acc(lineage, campaign, "drafter", by.get("drafter", 0.0))
            det["core"][run.name] = {"usd": round(sum(by.values()), 2), "by_phase": {k: round(v, 2) for k, v in by.items()},
                                     "unpriced_rows": sum(1 for r in sp if r.get("usd") is None)}
    for sub, campaign in LLM_DIRS.items():
        if (ROOT / sub).is_dir():
            jev_dir(ROOT / sub, OUTSIDE, campaign)
    # first-time task canaries (tasks/validate.py: Jane's model answering probes about frames): veil.canary's own usd,
    # booked as Jane realtime in campaign jh-ft
    ftv = ROOT / "sealed" / "ft-validate"
    if ftv.is_dir():
        for cj in ftv.rglob("canary*.json"):
            c = load_json(cj, {})
            if isinstance(c, dict) and c.get("usd") is not None and "answers" in c:
                acc(OUTSIDE, "jh-ft", "jane_realtime", float(c["usd"]))
    # D61: the look skill's managed jobs (SageMaker training / eval, billed seconds x the instance price at job end) and
    # its LLM labelling, from its own ledger: billed outside our boxes, so added to the total (vlm_train / vlm_infer)
    det["vlm_jobs"] = vlm_ledger(acc)
    for fc in (jev_fc, arms_fc, night_fc, phi_fc):
        fc.save()
    det["jev_tokens"] = {k: {"input": v[0], "output": v[1], "calls": v[2]} for k, v in det["jev_tokens"].items()}
    return det


# ------------------------------------------------------------------------------------------------ Cost Explorer
def cost_explorer(aws: Aws) -> dict:
    """Cross-check. Our tags are not activated as cost-allocation tags (checked 2026-11-17: every cost lands in the
    empty tag bucket), so this reports that plus an account-wide upper bound for our instance types."""
    p = CACHE / "ce.json"
    c = load_json(p)
    if c and now() - c.get("fetched_at", 0) < CE_REFRESH_S or not aws.ok or out_of_time():
        return c or {"status": "not fetched"}
    try:
        ce = aws.client("ce", "us-east-1")
        start, end = SINCE.strftime("%Y-%m-%d"), time.strftime("%Y-%m-%d", time.gmtime(now() + 86400))
        r = ce.get_cost_and_usage(TimePeriod={"Start": start, "End": end}, Granularity="DAILY",
                                  Metrics=["UnblendedCost"], GroupBy=[{"Type": "TAG", "Key": CONTROLLER_KEY}])
        tagged = 0.0
        for day in r.get("ResultsByTime", []):
            for g in day.get("Groups", []):
                if g["Keys"][0] == f"{CONTROLLER_KEY}${CONTROLLER}":
                    tagged += float(g["Metrics"]["UnblendedCost"]["Amount"])
        c = {"fetched_at": now(), "as_of": iso(now()),
             "tag_activated": tagged > 0, "tagged_usd": round(tagged, 2),
             "status": "ok" if tagged > 0 else f"cost-allocation tag {CONTROLLER_KEY} not activated in the payer "
                                                "account: no per-tag cross-check possible"}
    except Exception as e:  # noqa: BLE001
        c = {"fetched_at": now(), "status": f"error {type(e).__name__}: {str(e)[:160]}"}
    save_json(p, c)
    return c


# ------------------------------------------------------------------------------------------------ compute
def compute(use_aws: bool = True) -> dict:
    CACHE.mkdir(parents=True, exist_ok=True)
    aws = Aws(use_aws)
    if not aws.ok:
        WARN.append(f"AWS unavailable ({aws.err}); EC2 from cache / fleet state only")
    wins = lineage_windows()
    by_lineage = defaultdict(lambda: defaultdict(float))
    by_campaign = defaultdict(lambda: defaultdict(float))

    def acc(lineage, campaign, cat, usd):
        by_lineage[lineage][cat] += usd
        by_campaign[campaign or "unknown"][cat] += usd

    inst = discover(aws)
    spot = Spot(aws)
    boxes = []
    for iid in sorted(inst, key=lambda i: (inst[i].get("fleet") or {}).get("launched_at") or 0):
        d = inst[iid]
        ct = cloudtrail(aws, d)
        run = ct.get("run") or {}
        for k in ("type", "az", "lifecycle", "campaign", "name"):
            if run.get(k) and not d.get(k):
                d[k] = run[k]
        if d.get("lifecycle") in ("spot",) or run.get("lifecycle") == "spot":
            d["lifecycle"] = "spot"
        iv = intervals(d, ct)
        if (iv["terminated"] and not ct.get("final") and ct.get("fetched_at", 0) > iv["terminated"] + 3600
                and iv["state"] in ("terminated", "gone")):
            ct["final"] = True     # CloudTrail delivery lags <= 15 min: an hour after the end nothing more comes
            save_json(CACHE / "cloudtrail" / f"{iid}.json", ct)
        if not iv["ivs"] and iv["launch"] is None:
            continue
        region, itype, camp = d.get("region"), d.get("type"), d.get("campaign")
        cat = "gpu_boxes" if is_gpu(itype) else "cpu_boxes"
        fb = (d.get("fleet") or {}).get("usd_h") or od_rate(region, itype)
        compute_usd, run_s, srcs = 0.0, 0.0, set()
        for s, t in iv["ivs"]:
            for lin, a, b in split(s, t, camp, wins):
                if d.get("lifecycle") == "spot":
                    usd, src = spot.cost(region, d.get("az"), itype, a, b, fb)
                else:
                    usd, src = (b - a) / 3600 * (od_rate(region, itype) or fb or 0.0), "on-demand list"
                srcs.add(src)
                acc(lin, camp, cat, usd)
                acc(lin, camp, "ipv4", (b - a) / 3600 * IPV4_USD_H)
                compute_usd += usd
                run_s += b - a
        vol_end = iv["terminated"] or now()
        ebs_h, ebs_src = ebs_rate_h(region, run.get("ebs") or [], itype, iv["launch"] or vol_end)
        ebs_usd = 0.0
        if iv["launch"]:
            for lin, a, b in split(iv["launch"], vol_end, camp, wins):
                acc(lin, camp, "ebs", (b - a) / 3600 * ebs_h)
                ebs_usd += (b - a) / 3600 * ebs_h
        f = d.get("fleet") or {}
        boxes.append({"id": iid, "name": d.get("name"), "campaign": camp, "region": region, "az": d.get("az"),
                      "type": itype, "lifecycle": d.get("lifecycle"), "state": iv["state"],
                      "launched": iso(iv["launch"]), "terminated": iso(iv["terminated"]),
                      "intervals": [[iso(a), iso(b)] for a, b in iv["ivs"]], "run_h": round(run_s / 3600, 3),
                      "compute_usd": round(compute_usd, 3), "ebs_usd": round(ebs_usd, 3),
                      "ebs_usd_h": round(ebs_h, 4), "ipv4_usd": round(run_s / 3600 * IPV4_USD_H, 3),
                      "usd": round(compute_usd + ebs_usd + run_s / 3600 * IPV4_USD_H, 3),
                      "price_source": sorted(srcs), "ebs_source": ebs_src, "end_source": iv["end_src"],
                      "fleet_usd": f.get("usd"), "fleet_run_h": round(f["run_s"] / 3600, 3) if f.get("run_s") else None,
                      "notes": iv["notes"]})
        WARN.extend(f"{iid} ({d.get('name')}): {n}" for n in iv["notes"])
    spot.save()

    det = llm(acc, wins)
    ce = cost_explorer(aws)

    def tot(m):
        return round(sum(m.values()), 2)

    by_cat = defaultdict(float)
    for m in by_lineage.values():
        for k, v in m.items():
            by_cat[k] += v
    total = round(sum(by_cat.values()), 2)

    def fmt(m):
        return {**{k: round(m.get(k, 0.0), 2) for k in CATS}, "total": tot(m)}

    core_cmp = {}
    for name, c in det["core"].items():
        if name in by_lineage:
            core_cmp[name] = {"core_usd": c["usd"], "tracker_usd": tot(by_lineage[name]),
                              "ratio": round(tot(by_lineage[name]) / c["usd"], 2) if c["usd"] else None}
    live_boxes = [b for b in boxes if b["state"] in ("running", "pending")]
    stopped = [b for b in boxes if b["state"] in ("stopped", "stopping")]
    burn_h = sum(od_rate(b["region"], b["type"]) or 0 for b in live_boxes if b["lifecycle"] != "spot")
    burn_h += sum((spot.c.get(f"{b['az']}|{b['type']}", {}).get("pts") or [[0, 0]])[-1][1]
                  for b in live_boxes if b["lifecycle"] == "spot")
    burn_h += sum(b["ebs_usd_h"] for b in live_boxes + stopped) + IPV4_USD_H * len(live_boxes)
    return {
        "as_of": iso(now()), "budget": BUDGET, "total": total, "remaining": round(BUDGET - total, 2),
        "alert": total >= ALERT_AT, "alert_threshold": ALERT_AT,
        "budget_stop": total >= STOP_AT, "stop_at": STOP_AT, "stop_reserve": STOP_RESERVE,
        "by_category": {k: round(by_cat.get(k, 0.0), 2) for k in CATS},
        "by_lineage": {k: fmt(v) for k, v in sorted(by_lineage.items())},
        "by_campaign": {k: fmt(v) for k, v in sorted(by_campaign.items())},
        "burn_usd_per_h": round(burn_h, 2),
        "live": {"running": [b["name"] for b in live_boxes], "stopped": [b["name"] for b in stopped]},
        "lineage_windows": [{"lineage": n, "from": iso(s), "to": iso(e) if e != float("inf") else None}
                            for n, s, e in wins],
        "core": det["core"], "core_vs_tracker": core_cmp,
        "llm": {"nights": det["nights"], "jev_tokens": det["jev_tokens"],
                "jev_usd_per_mtok": {"input": JEV_RATE[0], "output": JEV_RATE[1], "basis":
                                     "assumed: Exowatt gateway Opus 5.5 list (TypeSafe publishes no rate)"},
                "jane_realtime_rows": det["realtime_rows"],
                "jane_realtime_call_log_usd": round(det["jane_calls_log_usd"], 4)},
        "gpu_train": gpu_train_summary(det["gpu_train"]),
        **{f"{sk}_train": skill_train_summary(det.get(f"{sk}_train") or []) for sk in SKILLS},
        "vlm_jobs": det.get("vlm_jobs") or {},
        "cost_explorer": {k: v for k, v in ce.items() if k != "fetched_at"},
        "boxes": boxes,
        "aws": {"ok": aws.ok, "error": aws.err},
        "warnings": WARN,
        "gaps": GAPS,
        "runtime_s": round(now() - T0, 1),
    }


def gpu_train_summary(rows: list[dict]) -> dict:
    """D53 (lineage 4+): the nights' GPU training jobs, metered by the night driver (job wall time from box acquisition
    to clean-up x the box's $/h, the whole box's price). The jobs run on our own lane boxes, whose every running second
    is already in gpu_boxes: this is an itemisation of that, never added to the total a second time."""
    by = defaultdict(lambda: {"usd": 0.0, "min": 0.0, "jobs": 0, "nights": 0})
    for r in rows:
        b = by[r["lineage"]]
        b["usd"] += r["usd"]
        b["min"] += float(r.get("min") or 0)
        b["jobs"] += int(r.get("jobs") or 0)
        b["nights"] += 1
    return {"note": "inside gpu_boxes (box time already counted); itemised, not added again",
            "usd": round(sum(r["usd"] for r in rows), 4),
            "by_lineage": {k: {kk: round(vv, 4) if isinstance(vv, float) else vv for kk, vv in v.items()}
                           for k, v in sorted(by.items())},
            "nights": rows[-200:]}


# Learned skills a candidate may train before its day (D59 vla, D61 vlm): category <skill>_train each (and <skill>_infer
# when a skill's inference is billed apart from the boxes)
SKILLS = ("vla", "vlm")


def scan_skill(run: Path, lineage: str, skill: str = "vla") -> list[dict]:
    """D59/D61: one row per training job of a learned skill in a run (ok, cached or invalid), as its job metered it
    (rounds/<id>/<skill>.json or <skill>-invalid.json: usd, gpu_min)."""
    rows = []
    for p in sorted(set(run.glob(f"rounds/*/{skill}.json")) | set(run.glob(f"rounds/*/{skill}-invalid.json"))):
        d = load_json(p, {}) or {}
        if d.get("fake"):
            continue
        rows.append({"round": p.parent.name, "lineage": lineage, "usd": round(float(d.get("usd") or 0.0), 4),
                     "min": float(d.get("gpu_min") or 0.0), "ok": bool(d.get("ok")), "cached": bool(d.get("cached")),
                     "inside_boxes": d.get("billing", "boxes") == "boxes"})
    return rows


def skill_train_summary(rows: list[dict]) -> dict:
    """D59/D61 (lineage 4+): a `<skill>_train` category: a learned skill's gen-level training jobs, as metered by its
    job. Jobs on our own GPU boxes (`billing` "boxes", the default) are already in gpu_boxes: itemised, never added a
    second time (as D53's night jobs); jobs billed elsewhere (e.g. a managed service: `billing` "service") are listed
    with `outside_boxes_usd` (vlm-l4 adds them to the total where its job runs)."""
    by = defaultdict(lambda: {"usd": 0.0, "min": 0.0, "jobs": 0, "invalid": 0, "cached": 0})
    for r in rows:
        b = by[r["lineage"]]
        b["usd"] += r["usd"]
        b["min"] += r["min"]
        b["jobs"] += 0 if r["cached"] else 1
        b["invalid"] += 0 if r["ok"] else 1
        b["cached"] += 1 if r["cached"] else 0
    return {"note": "jobs on our boxes are inside gpu_boxes (box time already counted); itemised, not added again",
            "usd": round(sum(r["usd"] for r in rows), 4),
            "outside_boxes_usd": round(sum(r["usd"] for r in rows if not r.get("inside_boxes", True)), 4),
            "by_lineage": {k: {kk: round(vv, 4) if isinstance(vv, float) else vv for kk, vv in v.items()}
                           for k, v in sorted(by.items())},
            "jobs": rows[-200:]}


VLM_LEDGER = ROOT / "vlm" / "jobs.jsonl"
VLM_INFER_KINDS = ("infer", "endpoint", "async")


def vlm_ledger(acc, path: Path | None = None) -> dict:
    """D61: every managed job of the look skill, one row per job in /data/jane-hegemon/vlm/jobs.jsonl (written by
    vlm/sm at job end: `job` (or `job_name`), `kind` train | eval | label | infer, `campaign`, `run`, `usd` = billed
    seconds x the instance's on-demand price, or the labelling calls' own usd). A job may be recorded more than once
    (submitted, then finished): the last row of a job counts, once. Lineage = the job's run when it is a lineage run.
    SageMaker is not EC2: none of this is in gpu_boxes, so it is added (vlm_train; vlm_infer for inference)."""
    rows = {}
    for r in jsonl(path or VLM_LEDGER):
        name = r.get("job") or r.get("job_name") or r.get("name")
        if name and r.get("usd") is not None:
            rows[name] = r
    by = defaultdict(lambda: {"usd": 0.0, "jobs": 0})
    for name, r in rows.items():
        run = str(r.get("run") or "")
        lineage = run if re.fullmatch(r"lineage-\d+", run) else OUTSIDE
        kind = str(r.get("kind") or "train")
        cat = "vlm_infer" if kind in VLM_INFER_KINDS else "vlm_train"
        usd = float(r["usd"])
        acc(lineage, r.get("campaign") or "jh-vlm", cat, usd)
        b = by[f"{lineage}/{kind}"]
        b["usd"] += usd
        b["jobs"] += 1
    return {"note": "SageMaker jobs and labelling calls (not EC2): added to the total; rounds/*/vlm.json itemise the "
                    "per-candidate ones in vlm_train above", "jobs": len(rows),
            "usd": round(sum(float(r["usd"]) for r in rows.values()), 4),
            "by": {k: {"usd": round(v["usd"], 4), "jobs": v["jobs"]} for k, v in sorted(by.items())}}


GAPS = [
    "Hegemon's own agent sessions (overseer, workers, reviewers on phi) are not counted: they bill to Felipe's "
    "gateway key with every other session and are not separable.",
    "Jev is priced at an assumed rate (gateway Opus 5.5 list, $4/$20 per M tokens): TypeSafe publishes none; "
    "calls without logged usage (l1 monitor fallbacks) count zero.",
    "Jane realtime uses the cells' rows (usd_realtime); a retried attempt's rows are replaced, so its calls are lost.",
    "Data transfer, EBS snapshots, CloudWatch and CloudTrail themselves are not priced (small at our volumes).",
    "Spot intervals use the AZ's published spot price history (what AWS bills); repeated interruption Stop calls "
    "are ignored after the first (the instance is not billed while stopping).",
    "Box time in the lane campaign is split between lineages by time (each lineage from its first event to the "
    "next lineage's first event); work of other campaigns sharing a box is not separated.",
    "Cost Explorer cannot cross-check: the fleet's tags are not activated as cost-allocation tags (payer account).",
]


# ------------------------------------------------------------------------------------------------ outputs
def summary_md(t: dict) -> str:
    L = [f"# Jane-Hegemon spend, as of {t['as_of']}", "",
         f"**Total ${t['total']:,.2f}** of ${t['budget']:,.0f}; remaining **${t['remaining']:,.2f}**"
         f"{f'; over the ${ALERT_AT:,.0f} alert line' if t['alert'] else ''}"
         f"{'; **over the budget stop** (lineage STOP written)' if t.get('budget_stop') else ''}"
         f" (budget stop at ${t.get('stop_at', STOP_AT):,.0f}). Burn now ~${t['burn_usd_per_h']:.2f}/h "
         f"({len(t['live']['running'])} boxes running, {len(t['live']['stopped'])} stopped).", "",
         *([f"**Runway:** {t['runway']['line']}", ""] if (t.get("runway") or {}).get("line") else []),
         "## By category", "", "| category | USD |", "|---|---:|"]
    L += [f"| {k} | {v:,.2f} |" for k, v in t["by_category"].items()]
    for title, key in (("By lineage", "by_lineage"), ("By campaign", "by_campaign")):
        L += ["", f"## {title}", "", "| | " + " | ".join(CATS) + " | total |", "|---|" + "---:|" * (len(CATS) + 1)]
        L += [f"| {k} | " + " | ".join(f"{v[c]:,.2f}" for c in CATS) + f" | {v['total']:,.2f} |"
              for k, v in t[key].items()]
    if t["core_vs_tracker"]:
        L += ["", "## Core spend.jsonl vs this tracker", "", "| lineage | core | tracker | x |", "|---|---:|---:|---:|"]
        L += [f"| {k} | {v['core_usd']:,.2f} | {v['tracker_usd']:,.2f} | {v['ratio']} |"
              for k, v in t["core_vs_tracker"].items()]
    L += ["", "## Boxes", "", "| box | campaign | type | state | run h | compute | ebs | total |",
          "|---|---|---|---|---:|---:|---:|---:|"]
    L += [f"| {b['name']} | {b['campaign']} | {b['type']} {b['lifecycle']} | {b['state']} | {b['run_h']:.2f} | "
          f"{b['compute_usd']:,.2f} | {b['ebs_usd']:,.2f} | {b['usd']:,.2f} |" for b in t["boxes"]]
    g = t.get("gpu_train") or {}
    if g.get("by_lineage"):
        L += ["", "## GPU training (night jobs, D53): inside gpu_boxes, not added again", "",
              "| lineage | nights | jobs | min | USD |", "|---|---:|---:|---:|---:|"]
        L += [f"| {k} | {v['nights']} | {v['jobs']} | {v['min']:,.1f} | {v['usd']:,.2f} |" for k, v in g["by_lineage"].items()]
    for sk in SKILLS:
        v = t.get(f"{sk}_train") or {}
        if v.get("by_lineage"):
            L += ["", f"## {sk}_train (learned skill training jobs, D59/D61): on our boxes inside gpu_boxes, not added again", "",
                  "| lineage | jobs | invalid | cached | min | USD |", "|---|---:|---:|---:|---:|---:|"]
            L += [f"| {k} | {x['jobs']} | {x['invalid']} | {x['cached']} | {x['min']:,.1f} | {x['usd']:,.2f} |"
                  for k, x in v["by_lineage"].items()]
    if t["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in t["warnings"]]
    L += ["", "## Known gaps", ""] + [f"- {g}" for g in t["gaps"]]
    L += ["", "Method and sources: docs/operations/spend.md. Machine-readable: total.json.", ""]
    return "\n".join(L)


def active_lineage() -> Path | None:
    ls = [p for p in RUNS.glob("lineage-*") if re.fullmatch(r"lineage-\d+", p.name)]
    return max(ls, key=lambda p: int(p.name.split("-")[1])) if ls else None


def _lineages_module():
    """scripts/lineages.py (the driver), loaded by path: its active-lineage rule is the one the stop must hit."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("jh_lineages_driver", Path(__file__).resolve().with_name("lineages.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def driver_lineage() -> Path | None:
    """The lineage the driver watches (lineages.py active_lineage: an open lineage with ADOPTION-RULE.md, no
    ended.json and no started successor), else None. The budget STOP goes there and nowhere else."""
    lin = _lineages_module()
    lin.RUNS = RUNS
    kind, n = lin.active_lineage()
    return RUNS / f"lineage-{n}" if kind == "active" else None


def ledger_note(lin: Path, summary: str) -> None:
    row = {"schemaVersion": 1, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
           "side": "teacher", "actor": "spend-tracker", "kind": "note", "subject": "budget", "summary": summary}
    with open(lin / "change-ledger.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")


def stop_text(t: dict) -> str:
    return (f"budget: honest total ${t['total']:.2f} of ${t['budget']:.0f} crossed ${STOP_AT:.0f} (scripts/spend.py "
            f"{t['as_of']}); the generation in flight finishes, then the lineage ends")


def budget_stop(t: dict) -> str | None:
    """At or over STOP_AT: RUN/STOP `budget: ...` for the driver's active lineage, only if it has no STOP (another
    owner's STOP is never overwritten: retried on the next run once it is lifted). BUDGET-STOP and one change-ledger
    note the first time. Idempotent. Returns what it did (or None below the threshold)."""
    if t["total"] < STOP_AT:
        return None
    lin = driver_lineage()
    OUT.mkdir(parents=True, exist_ok=True)
    marker = OUT / "BUDGET-STOP"
    first = not marker.exists()
    if lin is None:
        did = "no active lineage: nothing to stop"
    else:
        stop = lin / "STOP"
        cur = stop.read_text().strip() if stop.exists() else None
        if cur is None:
            tmp = lin / "STOP.budget.tmp"
            tmp.write_text(stop_text(t) + "\n")
            try:
                os.link(tmp, stop)        # atomic create-if-absent: never replaces a STOP written meanwhile
                did = f"wrote {stop}"
            except FileExistsError:
                did = f"{stop} appeared meanwhile: left alone"
            finally:
                tmp.unlink(missing_ok=True)
        elif cur.startswith("budget:"):
            did = f"{stop} already says budget"
        else:
            did = f"{stop} held by another owner ({cur[:80]}): not overwritten; retried while over the line"
    if first:
        marker.write_text(f"{t['as_of']} total ${t['total']:.2f} of ${t['budget']:.0f} crossed the budget stop "
                          f"${STOP_AT:.0f} (reserve ${STOP_RESERVE:.0f}): {did}\n")
        if lin is not None:
            ledger_note(lin, f"budget stop: honest total ${t['total']:.2f} crossed ${STOP_AT:,.0f} of the "
                             f"${t['budget']:,.0f} budget (reserve ${STOP_RESERVE:.0f}); {did}; the generation in "
                             f"flight finishes, then the lineage ends; see {OUT}/SUMMARY.md")
    return did


def _runway_module():
    """scripts/runway.py (burn, runway, the burn alert), loaded by path like the driver."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("jh_runway", Path(__file__).resolve().with_name("runway.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def runway(t: dict) -> dict | None:
    """total.json `runway`: the 6 h / 24 h burn of the honest total, the fleet run-rate, days to the stop and the
    alert line; and the burn alert (ALERT-BURN45 + one `spend-burn-alert` event; scripts/runway.py). Never raises."""
    try:
        rw = _runway_module()
        r = rw.compute(t, OUT / "history.jsonl", FLEET / "status.json", t.get("stop_at", STOP_AT), ALERT_AT)
        try:
            lin = driver_lineage()
        except Exception:  # noqa: BLE001 - no lineage: the alert file still fires, without the event
            lin = None
        r["burn_alert"] = rw.burn_alert(r, OUT, lin)
        r["line"] = rw.line(r)
        return r
    except Exception as e:  # noqa: BLE001 - the total is written either way
        print(f"warning: runway failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def write(t: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rw = runway(t)
    if rw is not None:
        t["runway"] = rw
    save_json(OUT / "total.json", t)
    with open(OUT / "history.jsonl", "a") as f:
        f.write(json.dumps({"as_of": t["as_of"], "total": t["total"], "remaining": t["remaining"],
                            "by_category": t["by_category"],
                            "by_lineage": {k: v["total"] for k, v in t["by_lineage"].items()},
                            "by_campaign": {k: v["total"] for k, v in t.get("by_campaign", {}).items()
                                            if isinstance(v, dict) and "total" in v},
                            "burn_usd_per_h": t["burn_usd_per_h"],
                            **({"burn_6h_usd_h": (rw.get("burn_6h") or {}).get("usd_h"),
                                "fleet_run_rate_usd_h": (rw.get("fleet_run_rate") or {}).get("usd_h")}
                               if rw else {})}) + "\n")
    tmp = OUT / "SUMMARY.md.tmp"
    tmp.write_text(summary_md(t))
    os.replace(tmp, OUT / "SUMMARY.md")
    alert = OUT / f"ALERT-{ALERT_AT:.0f}"
    if t["alert"] and not alert.exists():
        alert.write_text(f"{t['as_of']} total ${t['total']:.2f} of ${t['budget']:.0f} (crossed ${ALERT_AT:.0f})\n")
        lin = active_lineage()
        if lin is not None:
            ledger_note(lin, f"total spend ${t['total']:.2f} crossed ${ALERT_AT:,.0f} of the ${t['budget']:,.0f} "
                             f"budget (remaining ${t['remaining']:.2f}); see {OUT}/SUMMARY.md")
    try:
        did = budget_stop(t)
    except Exception as e:  # noqa: BLE001 - the total is written either way; the stop retries on the next run
        did = f"budget stop failed: {type(e).__name__}: {e}"
        print("warning:", did, file=sys.stderr)
    if did:
        print(f"budget stop: {did}", file=sys.stderr)


def locked(fn, wait_s: float):
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / ".lock", "w") as lf:
        end = now() + wait_s
        while True:
            try:
                fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if now() > end:
                    return None
                time.sleep(1)
        return fn()


def selftest() -> int:
    """Synthetic checks of the interval, lineage-split, spot and EBS arithmetic (no AWS, no files)."""
    H = 3600.0
    wins = [("lineage-1", 10 * H, 20 * H), ("lineage-2", 20 * H, float("inf"))]
    assert split(5 * H, 25 * H, "jh-l1", wins) == [(OUTSIDE, 5 * H, 10 * H), ("lineage-1", 10 * H, 20 * H),
                                                     ("lineage-2", 20 * H, 25 * H)]
    assert split(12 * H, 13 * H, "jh-l1", wins) == [("lineage-1", 12 * H, 13 * H)]
    assert split(1 * H, 2 * H, "jh-l1", wins) == [(OUTSIDE, 1 * H, 2 * H)]
    assert split(12 * H, 30 * H, "jh-parity", wins) == [(OUTSIDE, 12 * H, 30 * H)]
    # a spot interruption (repeated Stop by InstanceTermination, then Start), a failed Start, a Terminate
    ev = [{"t": 0, "name": "RunInstances"}, {"t": H, "name": "StopInstances"}, {"t": H + 60, "name": "StopInstances"},
          {"t": 1.5 * H, "name": "StartInstances", "err": "InsufficientInstanceCapacity"},
          {"t": 2 * H, "name": "StartInstances"}, {"t": 3 * H, "name": "TerminateInstances"}]
    iv = intervals({"id": "i-x", "live": {"state": "gone"}}, {"events": ev, "run": {"t": 0}})
    assert iv["ivs"] == [[0, H], [2 * H, 3 * H]] and iv["terminated"] == 3 * H, iv
    # no Terminate in CloudTrail (instance-initiated shutdown): the fleet's ended_at closes it
    iv = intervals({"id": "i-y", "live": {"state": "gone"}, "fleet": {"ended_at": 2 * H}},
                   {"events": ev[:1], "run": {"t": 0}})
    assert iv["ivs"] == [[0, 2 * H]] and iv["terminated"] == 2 * H, iv
    # stopped with a transition reason
    iv = intervals({"id": "i-z", "live": {"state": "stopped", "reason": "User initiated (1970-01-01 01:30:00 GMT)"}},
                   {"events": ev[:1], "run": {"t": 0}})
    assert iv["ivs"] == [[0, 1.5 * H]] and iv["terminated"] is None, iv
    sp = Spot(Aws(False))
    sp.c = {"az|t": {"lo": -1e9, "hi": 1e12, "pts": [[-H, 1.0], [H, 3.0]]}}
    usd, _ = sp.cost("r", "az", "t", 0, 2 * H, None)
    assert abs(usd - 4.0) < 1e-9, usd
    rate, _ = ebs_rate_h("us-east-2", [{"volumeSize": 1000, "volumeType": "gp3", "iops": 8000, "throughput": 700}],
                         "g7.8xlarge", 1794866269)
    assert abs(rate - (80 + 25 + 23) / 720) < 1e-9, rate
    # D53: a night's GPU training is read from night.json and itemised per lineage (never added to the total)
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        nj = Path(td) / "night.json"
        nj.write_text(json.dumps({"llm_usd": 1.0, "rehearsal_usd": 0.5, "gpu_train": {"usd": 0.25, "min": 8.0,
                                                                                    "jobs_run": 2, "checkpoints": [{}]}}))
        r = scan_night(nj)
        assert (r["gpu_usd"], r["gpu_min"], r["gpu_jobs"], r["gpu_checkpoints"]) == (0.25, 8.0, 2, 1), r
        nj.write_text(json.dumps({"llm_usd": 1.0, "rehearsal_usd": 0.5}))
        assert "gpu_usd" not in scan_night(nj)
    g = gpu_train_summary([{"lineage": "lineage-4", "usd": 0.25, "min": 8.0, "jobs": 2},
                           {"lineage": "lineage-4", "usd": 0.5, "min": 2.0, "jobs": 1}])
    assert g["by_lineage"]["lineage-4"] == {"usd": 0.75, "min": 10.0, "jobs": 3, "nights": 2}, g
    # D59: the hand skill's training jobs are read from rounds/*/vla.json + vla-invalid.json, itemised (not added)
    with tempfile.TemporaryDirectory() as td:
        rd = Path(td) / "lineage-4" / "rounds"
        for cid, d in (("g1-a", {"ok": True, "usd": 1.5, "gpu_min": 40.0}), ("g2-b", {"ok": True, "cached": True, "usd": 0.0}),
                       ("g2-c", None), ("g3-f", {"ok": True, "fake": True, "usd": 9.0})):
            (rd / cid).mkdir(parents=True)
            if d is None:
                (rd / cid / "vla-invalid.json").write_text(json.dumps({"ok": False, "usd": 0.25, "gpu_min": 6.0}))
            else:
                (rd / cid / "vla.json").write_text(json.dumps(d))
        v = skill_train_summary(scan_skill(Path(td) / "lineage-4", "lineage-4", "vla"))
        assert v["by_lineage"]["lineage-4"] == {"usd": 1.75, "min": 46.0, "jobs": 2, "invalid": 1, "cached": 1}, v
        # D61: the look skill's ledger: last row per job counts once, kind -> category, lineage from the run
        led = Path(td) / "jobs.jsonl"
        led.write_text("\n".join(json.dumps(r) for r in (
            {"job": "a", "kind": "train", "run": "lineage-4", "campaign": "jh-l4", "usd": None},
            {"job": "a", "kind": "train", "run": "lineage-4", "campaign": "jh-l4", "usd": 0.5},
            {"job_name": "b", "kind": "eval", "run": "smoke-vlm", "usd": 0.25},
            {"job": "c", "kind": "label", "campaign": "jh-vlm", "usd": 2.0},
            {"job": "d", "kind": "infer", "usd": 0.125}, {"note": "no job name", "usd": 9})) + "\n")
        got = []
        out = vlm_ledger(lambda *a: got.append(a), led)
        assert sorted(got) == sorted([("lineage-4", "jh-l4", "vlm_train", 0.5), (OUTSIDE, "jh-vlm", "vlm_train", 0.25),
                                      (OUTSIDE, "jh-vlm", "vlm_train", 2.0), (OUTSIDE, "jh-vlm", "vlm_infer", 0.125)]), got
        assert out["jobs"] == 4 and out["usd"] == 2.875, out
        assert vlm_ledger(lambda *a: None, Path(td) / "missing.jsonl")["jobs"] == 0
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", default="run", choices=["run", "remaining", "show", "selftest"])
    ap.add_argument("--no-aws", action="store_true", help="cache + fleet state only")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "show":
        print((OUT / "SUMMARY.md").read_text())
        return 0
    if a.cmd == "remaining":
        t = load_json(OUT / "total.json")
        if not t or now() - (parse_ts(t.get("as_of")) or 0) > STALE_S:
            t2 = locked(lambda: (lambda x: (write(x), x)[1])(compute(not a.no_aws)), 150)
            t = t2 or load_json(OUT / "total.json")
        if not t:
            print("no spend total available", file=sys.stderr)
            return 1
        print(f"{t['remaining']:.2f}")
        return 0
    t = locked(lambda: (lambda x: (write(x), x)[1])(compute(not a.no_aws)), 60)
    if t is None:
        print("another spend run holds the lock", file=sys.stderr)
        return 1
    print(json.dumps({k: t[k] for k in ("as_of", "total", "remaining", "alert", "by_category", "runtime_s")},
                     indent=1))
    for w in t["warnings"]:
        print("warning:", w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
