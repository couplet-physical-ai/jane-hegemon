"""Quota, live usage and headroom per region × class (G/P GPU, STD Standard for CPU boxes) × market
(on-demand/spot). Read-only.

usage = max(vCPU of running/pending instances from describe-instances, CloudWatch AWS/Usage
ResourceCount latest). headroom = max(0, quota − usage − margin). Service Quotas can disagree with
reality (us-east-1 on-demand G reads 128 while 160 run): usage over the limit means headroom 0.
This module never requests a quota change; aws.py refuses every Service Quotas write anyway.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import aws, config, state

CACHE_TTL = 900


def _cache_path() -> str:
    return os.path.join(config.fleet_dir(), "quota-cache.json")


def _codes(classes=None) -> dict:
    return {k: v for k, v in config.QUOTA_CODES.items() if classes is None or k[0] in classes}


def quota_values(regions, use_cache: bool = False, classes=None) -> dict:
    codes = _codes(classes)
    want = {cls for cls, _ in codes}
    if use_cache:
        try:
            with open(_cache_path()) as f:
                c = json.load(f)
            if time.time() - c["ts"] < CACHE_TTL and set(c["regions"]) >= set(regions) \
                    and set(c.get("classes") or config.GPU_CLASSES) >= want:
                return {tuple(k.split("|")): v for k, v in c["values"].items()}
        except (OSError, ValueError, KeyError):
            pass
    jobs = [(r, cls, mkt, code) for r in regions for (cls, mkt), code in codes.items()]

    def one(job):
        r, cls, mkt, code = job
        try:
            d = aws.run("service-quotas", "get-service-quota",
                        ["--service-code", "ec2", "--quota-code", code], region=r) or {}
            return (r, cls, mkt), float(d.get("Quota", {}).get("Value", 0))
        except aws.AuthExpired:
            raise
        except aws.AwsError:
            return (r, cls, mkt), None

    with ThreadPoolExecutor(max_workers=8) as ex:
        vals = dict(ex.map(one, jobs))
    try:
        cache = {"ts": time.time(), "regions": list(regions),
                 "values": {"|".join(k): v for k, v in vals.items()}}
        if "STD" in want:               # older readers ignore the extra class; GPU-only writes stay as before
            cache["classes"] = sorted(want)
        state.write_json(_cache_path(), cache)
    except OSError:
        pass
    return vals


def cw_usage(regions, classes=None) -> dict:
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(minutes=20)
    queries = []
    cw_class = {k: v for k, v in config.CW_CLASS.items() if classes is None or k[0] in classes}
    for (cls, mkt), cwc in cw_class.items():
        queries.append({
            "Id": f"{cls.lower()}_{'od' if mkt == 'on-demand' else 'spot'}",
            "MetricStat": {"Metric": {"Namespace": "AWS/Usage", "MetricName": "ResourceCount", "Dimensions": [
                {"Name": "Service", "Value": "EC2"}, {"Name": "Type", "Value": "Resource"},
                {"Name": "Resource", "Value": "vCPU"}, {"Name": "Class", "Value": cwc}]},
                "Period": 300, "Stat": "Maximum"},
            "ReturnData": True})
    ids = {q["Id"]: k for q, k in zip(queries, cw_class)}

    def one(r):
        out = {}
        try:
            d = aws.run("cloudwatch", "get-metric-data", [
                "--metric-data-queries", json.dumps(queries),
                "--start-time", start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "--end-time", end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "--scan-by", "TimestampDescending"], region=r) or {}
        except aws.AuthExpired:
            raise
        except aws.AwsError:
            return out
        for res in d.get("MetricDataResults", []):
            vals = res.get("Values") or []
            if res.get("Id") in ids and vals:
                cls, mkt = ids[res["Id"]]
                out[(r, cls, mkt)] = float(vals[0])
        return out

    merged = {}
    with ThreadPoolExecutor(max_workers=len(regions)) as ex:
        for part in ex.map(one, regions):
            merged.update(part)
    return merged


def described_usage(instances) -> dict:
    used = {}
    for i in instances:
        if i["state"] not in config.RUNNING_STATES:
            continue
        k = (i["region"], config.instance_class(i["type"]), i["lifecycle"])
        used[k] = used.get(k, 0) + i["vcpu"]
    return used


def rows(regions, instances, quotas: dict, cw: dict, classes=None) -> list[dict]:
    desc = described_usage(instances)
    out = []
    for r in regions:
        margin = config.REGION_CFG.get(r, {}).get("margin", 0)
        for (cls, mkt) in _codes(classes):
            k = (r, cls, mkt)
            q = quotas.get(k)
            d, c = desc.get(k, 0), cw.get(k)
            used = max(d, c or 0)
            head = 0 if q is None else max(0, int(q - used - margin))
            out.append({"region": r, "class": cls, "market": mkt, "quota": q,
                        "used": int(used), "used_described": int(d),
                        "used_cloudwatch": None if c is None else int(c),
                        "margin": margin, "headroom": head,
                        "over_limit": q is not None and used > q})
    return out


def headroom_map(qrows) -> dict:
    return {(r["region"], r["class"], r["market"]): r["headroom"] for r in qrows}


def campaign_headroom(qrows, campaign: str | None) -> dict:
    """headroom_map for one campaign's plan (D102). Every campaign sees the margin-held headroom, except:
    config.MARGIN_RELEASE[campaign] rows get quota - used (the margin itself; only `jh-era2-final`), and any jh-era2-*
    campaign that is not a scoring campaign gets at least the fragment (quota - used) mod MARGIN_FRAGMENT_VCPU of a
    margin row: vCPU no scoring-box replacement could use. Scoring campaigns (jh-l1, night, mj, parity) are unchanged."""
    head = headroom_map(qrows)
    c = campaign or ""
    if not c.startswith("jh-era2-") or c in config.scoring_campaigns():
        return head
    release = set(config.MARGIN_RELEASE.get(c, ()))
    for r in qrows:
        k = (r["region"], r["class"], r["market"])
        if r.get("quota") is None or not r.get("margin"):
            continue
        free = max(0, int(r["quota"] - r["used"]))
        head[k] = free if k in release else max(head[k], free % config.MARGIN_FRAGMENT_VCPU)
    for k, vcpu in lineage_holds().items():      # quota just released for the lineage stays the lineage's
        if k in head:
            head[k] = max(0, head[k] - vcpu)
    return head


def lineage_holds(now: float | None = None) -> dict:
    """{(region, class, market): vCPU} held for the lineage: scripts/era2_margin_watch.py writes
    $FLEET_DIR/lineage-hold.json when it releases an Era-2 box for lineage 8 ({"holds": [{region, class, market, vcpu,
    until}]}), so another jh-era2-* `fleet up` cannot take the freed quota before the driver's warm pool retries.
    Only jh-era2-* plans read it; expired or unreadable holds are nothing."""
    t = time.time() if now is None else now
    try:
        with open(os.path.join(config.fleet_dir(), "lineage-hold.json")) as f:
            holds = json.load(f).get("holds") or []
    except (OSError, ValueError, AttributeError):
        return {}
    out: dict = {}
    for h in holds:
        try:
            if float(h["until"]) > t:
                k = (h["region"], h.get("class", "G"), h["market"])
                out[k] = out.get(k, 0) + int(h["vcpu"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def spot_prices(region: str, types) -> dict:
    """Latest Linux spot price per (az, type)."""
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        d = aws.run("ec2", "describe-spot-price-history", [
            "--instance-types", *sorted(set(types)), "--product-descriptions", "Linux/UNIX",
            "--start-time", now], region=region) or {}
    except aws.AuthExpired:
        raise
    except aws.AwsError:
        return {}
    best = {}
    for p in d.get("SpotPriceHistory", []):
        k = (p["AvailabilityZone"], p["InstanceType"])
        if k not in best or p["Timestamp"] > best[k][1]:
            best[k] = (float(p["SpotPrice"]), p["Timestamp"])
    return {k: v[0] for k, v in best.items()}


def box_price(box: dict, spot_cache: dict) -> float | None:
    """USD/h of one box: spot price of its AZ when spot, on-demand list price otherwise."""
    if box.get("lifecycle") == "spot":
        key = (box["region"], box.get("type"))
        if key not in spot_cache:
            spot_cache[key] = spot_prices(key[0], [key[1]])
        p = spot_cache[key].get((box.get("az"), box.get("type")))
        if p is not None:
            return p
    return config.od_price(box.get("region", ""), box.get("type", ""))
