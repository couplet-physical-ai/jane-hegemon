"""Pure planning: which boxes to start or launch for N lanes, within headroom. No AWS calls here."""
from __future__ import annotations

from . import config


def ladder(regions=None, types=None, allow_od: bool = False, od_regions=None,
           od_by_lane_price: bool = False) -> list[tuple[str, str, str]]:
    """(region, type, market) rungs in preference order: spot by region then type, then on-demand. `od_regions`
    (D64 on-demand fill): the on-demand rungs only in these of the regions; `od_by_lane_price`: the on-demand rungs
    cheapest per lane first (list price / lanes per box), not region then type."""
    regions = [r for r in (regions or config.LAUNCH_REGIONS) if "ami" in config.REGION_CFG.get(r, {})]
    types = types or config.LAUNCH_TYPES
    def offered(r, t):   # a region that lists its types (Tokyo: no g7) launches only those
        rt = config.REGION_CFG[r].get("types")
        return rt is None or t in rt
    rungs = [(r, t, "spot") for r in regions for t in types if offered(r, t)]
    if allow_od:
        od = [(r, t, "on-demand") for r in regions for t in types
              if offered(r, t) and (od_regions is None or r in od_regions)]
        if od_by_lane_price:
            od = [x for _, x in sorted(enumerate(od), key=lambda ix: (
                config.od_price(ix[1][0], ix[1][1]) / max(1, config.lanes_for(ix[1][1])), ix[0]))]
        rungs += od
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
              guests: list[dict] | None = None, cpu_per_lane: int | None = None,
              od_usd_h_cap: float | None = None, od_regions=None, only_types=None) -> dict:
    """own: the campaign's controller-owned boxes (normalized + 'lanes' = what fits now); headroom: {(region,
    class, market): vCPU}; spot_by_region: {region: {(az, type): usd_h}}; guests: guest-pool boxes with spare
    capacity [{name, region, lanes_free}] — used before anything is started or launched (no AWS action).
    cpu_per_lane: vCPU per lane on CPU box types (config.CPU_PER_LANE when None); GPU types ignore it.
    od_regions (D64 on-demand fill, with allow_od): on-demand rungs only in these regions, cheapest per lane first.
    od_usd_h_cap: an optional $/h ceiling on the campaign's on-demand boxes (running ones included) at list price; no
    caller in this repo passes one since D101 (no budget). Neither: on-demand as before (every region, region then
    type).
    only_types (an explicit `fleet up --type`, e.g. the warm pool restoring one GPU kind, D122 addendum item 2): the
    lanes must come from boxes of these types, so neither a guest box nor a stopped box of another type is used. None:
    as before."""
    head = dict(headroom)
    if only_types:
        guests = []
    od_fill = od_usd_h_cap is not None or od_regions is not None   # D64 on-demand fill (regions, lane-price order)
    items, have = [], 0
    od_used = 0.0
    for b in own:
        if b["state"] in config.RUNNING_STATES:
            have += b.get("lanes") or config.lanes_for(b["type"], b.get("vcpu"), cpu_per_lane)
            if b.get("lifecycle") == "on-demand":
                od_used += config.od_price(b["region"], b["type"])
    need = max(0, lanes - have)

    def od_ok(region, itype) -> bool:
        return od_usd_h_cap is None or od_used + config.od_price(region, itype) <= od_usd_h_cap + 1e-9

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
    stopped = [b for b in own if b["state"] == "stopped" and (not regions or b["region"] in regions)
               and (not only_types or b["type"] in only_types)]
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
        if b["lifecycle"] == "on-demand" and od_fill:
            if not allow_od or (od_regions is not None and b["region"] not in od_regions) or not od_ok(b["region"], b["type"]):
                items.append({"action": "skip-start", "id": b["id"], "region": b["region"], "type": b["type"],
                              "market": b["lifecycle"], "why": "on-demand outside the fill's regions" if
                              od_usd_h_cap is None else f"over the on-demand cap ${od_usd_h_cap:g}/h"})
                continue
            od_used += config.od_price(b["region"], b["type"])
        head[k] -= config.type_info(b["type"])[0]
        n = config.lanes_for(b["type"], b.get("vcpu"), cpu_per_lane)
        price = start_price(b)
        items.append({"action": "start", "id": b["id"], "name": b.get("name"), "region": b["region"],
                      "type": b["type"], "market": b["lifecycle"], "azs": [b.get("az")],
                      "vcpu": config.type_info(b["type"])[0], "lanes": n, "usd_h": price})
        need -= n

    # 2. launch new boxes down the ladder
    rungs = ladder(regions, types, allow_od, od_regions, od_by_lane_price=od_fill)
    while need > 0:
        chosen = None
        for rung in rungs:
            ok, k = fits(*rung)
            if ok and rung[2] == "on-demand" and not od_ok(rung[0], rung[1]):
                ok = False
            if ok:
                chosen = (rung, k)
                break
        if not chosen:
            break
        (region, itype, market), k = chosen
        head[k] -= config.type_info(itype)[0]
        if market == "on-demand":
            od_used += config.od_price(region, itype)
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
    extra = {}
    if od_fill:   # D64: what the on-demand fill adds and holds (GPU plans without it keep their shape)
        extra = {**({"od_usd_h_cap": od_usd_h_cap} if od_usd_h_cap is not None else {}), "od_usd_h": round(od_used, 3),
                 "lanes_on_demand_planned": sum(i["lanes"] for i in acts if i["market"] == "on-demand"),
                 "lanes_on_demand_existing": sum(b.get("lanes") or config.lanes_for(b["type"], b.get("vcpu"))
                                                 for b in own if b["state"] in config.RUNNING_STATES
                                                 and b.get("lifecycle") == "on-demand")}
    return {**extra,
        "lanes_wanted": lanes, "lanes_existing": have,
        "lanes_planned": sum(i["lanes"] for i in items if i["action"] in ("start", "launch", "guest")),
        "shortfall": max(0, need),
        "items": items, "usd_h_total": usd_h, "hours": hours,
        "est_usd": round(usd_h * hours, 2),
        "headroom_before": {"|".join(k): v for k, v in sorted(headroom.items())},
        "headroom_after": {"|".join(k): v for k, v in sorted(head.items())},
    }
