"""Pure planning: which boxes to start or launch for N lanes, within headroom. No AWS calls here."""
from __future__ import annotations

from . import config


def ladder(regions=None, types=None, allow_od: bool = False) -> list[tuple[str, str, str]]:
    """(region, type, market) rungs in preference order: spot by region then type, then on-demand."""
    regions = [r for r in (regions or config.LAUNCH_REGIONS) if "ami" in config.REGION_CFG.get(r, {})]
    types = types or config.LAUNCH_TYPES
    rungs = [(r, t, "spot") for r in regions for t in types]
    if allow_od:
        rungs += [(r, t, "on-demand") for r in regions for t in types]
    return rungs


def az_order(region: str, itype: str, market: str, spot: dict) -> list[tuple[str, float | None]]:
    """AZs of a rung: spot → cheapest current price first (AZs without a price last); on-demand →
    the configured walk order. Returns [(az, usd_h)]."""
    azs = [az for az, _ in config.REGION_CFG[region]["subnets"]]
    if market == "on-demand":
        p = config.od_price(region, itype)
        return [(az, p) for az in azs]
    priced = [(az, spot.get((az, itype))) for az in azs]
    return sorted(priced, key=lambda x: (x[1] is None, x[1] if x[1] is not None else 0, azs.index(x[0])))


def make_plan(lanes: int, hours: float, own: list[dict], headroom: dict, spot_by_region: dict,
              regions=None, types=None, allow_od: bool = False, spot_type: str = "persistent",
              guests: list[dict] | None = None, cpu_per_lane: int | None = None) -> dict:
    """own: the campaign's controller-owned boxes (normalized + 'lanes' = what fits now); headroom: {(region,
    class, market): vCPU}; spot_by_region: {region: {(az, type): usd_h}}; guests: guest-pool boxes with spare
    capacity [{name, region, lanes_free}] — used before anything is started or launched (no AWS action).
    cpu_per_lane: vCPU per lane on CPU box types (config.CPU_PER_LANE when None); GPU types ignore it."""
    head = dict(headroom)
    items, have = [], 0
    for b in own:
        if b["state"] in config.RUNNING_STATES:
            have += b.get("lanes") or config.lanes_for(b["type"], b.get("vcpu"), cpu_per_lane)
    need = max(0, lanes - have)

    # 0. spare capacity on shared guest boxes: free, nothing to start (we run there as a non-mutating guest)
    for g in guests or []:
        if need <= 0:
            break
        n = min(need, g["lanes_free"])
        items.append({"action": "guest", "name": g["name"], "region": g.get("region") or "-", "type": "-",
                      "market": "guest", "azs": [], "vcpu": None, "lanes": n, "usd_h": 0.0,
                      "why": "spare capacity on a shared box; we run as a guest"})
        need -= n

    def fits(region, itype, market):
        k = (region, config.instance_class(itype), market)
        return head.get(k, 0) >= config.type_info(itype)[0], k

    def start_price(b):
        return ((spot_by_region.get(b["region"], {}).get((b.get("az"), b["type"])) if b["lifecycle"] == "spot" else None)
                or config.od_price(b["region"], b["type"]))

    # 1. restart our own stopped boxes first (they keep their disks; start costs quota like a launch), cheapest $/lane
    #    first; --region restricts restarts too (a stopped box in a region left out is not started)
    stopped = [b for b in own if b["state"] == "stopped" and (not regions or b["region"] in regions)]
    stopped.sort(key=lambda b: (start_price(b) / max(1, config.lanes_for(b["type"], b.get("vcpu"), cpu_per_lane)),
                                b["region"], b["id"]))
    for b in stopped:
        if need <= 0:
            break
        ok, k = fits(b["region"], b["type"], b["lifecycle"])
        if not ok:
            items.append({"action": "skip-start", "id": b["id"], "region": b["region"], "type": b["type"],
                          "market": b["lifecycle"], "why": f"no {k[1]} {k[2]} headroom in {k[0]}"})
            continue
        head[k] -= config.type_info(b["type"])[0]
        n = config.lanes_for(b["type"], b.get("vcpu"), cpu_per_lane)
        price = start_price(b)
        items.append({"action": "start", "id": b["id"], "name": b.get("name"), "region": b["region"],
                      "type": b["type"], "market": b["lifecycle"], "azs": [b.get("az")],
                      "vcpu": config.type_info(b["type"])[0], "lanes": n, "usd_h": price})
        need -= n

    # 2. launch new boxes down the ladder
    rungs = ladder(regions, types, allow_od)
    while need > 0:
        chosen = None
        for rung in rungs:
            ok, k = fits(*rung)
            if ok:
                chosen = (rung, k)
                break
        if not chosen:
            break
        (region, itype, market), k = chosen
        head[k] -= config.type_info(itype)[0]
        azs = az_order(region, itype, market, spot_by_region.get(region, {}))
        n = config.lanes_for(itype, cpu_per_lane=cpu_per_lane)
        price = azs[0][1] if azs and azs[0][1] is not None else config.od_price(region, itype)
        items.append({"action": "launch", "region": region, "type": itype, "market": market,
                      "spot_type": spot_type if market == "spot" else None,
                      "azs": [a for a, _ in azs], "vcpu": config.type_info(itype)[0], "lanes": n,
                      "usd_h": price, "rung": rungs.index((region, itype, market))})
        need -= n

    acts = [i for i in items if i["action"] in ("start", "launch")]
    usd_h = round(sum(i["usd_h"] or 0 for i in acts), 3)
    return {
        "lanes_wanted": lanes, "lanes_existing": have,
        "lanes_planned": sum(i["lanes"] for i in items if i["action"] in ("start", "launch", "guest")),
        "shortfall": max(0, need),
        "items": items, "usd_h_total": usd_h, "hours": hours,
        "est_usd": round(usd_h * hours, 2),
        "headroom_before": {"|".join(k): v for k, v in sorted(headroom.items())},
        "headroom_after": {"|".join(k): v for k, v in sorted(head.items())},
    }
