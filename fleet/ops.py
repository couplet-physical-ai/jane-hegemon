"""Commands: audit, quota, plan, up, status, extend, keep-tags, down, idle-sweep, gate.

Mutations always: fresh describe → guard (tag + state file + deny-list) → one permitted aws call.
State-file writes are short locked sections; nothing is held locked across waits or ssh.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from . import aws, config, cpu, guard, health, inventory, plan as planner, quota, share, state, sweepcap

_now = time.time
_sleep = time.sleep
CAMPAIGN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
# root EBS while the box exists (gp3 1000 GB + IOPS/throughput above baseline), USD/h
EBS_USD_H = round((1000 * 0.08 + (config.ROOT_EBS["Iops"] - 3000) * 0.005
                   + (config.ROOT_EBS["Throughput"] - 125) * 0.04) / 730, 3)
# CPU boxes: gp3 200 GB at baseline IOPS/throughput
CPU_EBS_USD_H = round(config.CPU_ROOT_EBS["VolumeSize"] * 0.08 / 730, 3)


def ebs_usd_h(itype: str | None) -> float:
    return CPU_EBS_USD_H if config.is_cpu_type(itype) else EBS_USD_H


class Refused(RuntimeError):
    """A safety rule said no. Exit code 2."""


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime(_now()))}] {msg}", flush=True)


def check_account() -> None:
    d = aws.run("sts", "get-caller-identity", []) or {}
    if d.get("Account") != config.ACCOUNT_ID:
        raise Refused(f"refused: AWS account {d.get('Account')} is not {config.ACCOUNT_ID}")


# ---------------------------------------------------------------- reconcile

def reconcile(st: dict, regions=None) -> dict:
    """Sync the state file with the controller-tagged instances. Adopts a tagged instance only when
    its launch-token matches a pending launch recorded here (a crash between run-instances and
    the state write); any other tagged-but-unrecorded instance is an orphan and is never touched."""
    tagged = inventory.controller_instances(regions)
    seen = {i["id"]: i for i in tagged}
    adopted, orphans = [], []
    for i in tagged:
        rec = st["boxes"].get(i["id"])
        if rec is None:
            tok = i["tags"].get(config.TOKEN_KEY)
            pend = st["pending"].get(tok) if tok else None
            if pend and pend.get("region") == i["region"] and pend.get("campaign") == i["campaign"]:
                rec = state.record_box(st, i["id"], **_new_record(i, pend))
                st["pending"].pop(tok, None)
                adopted.append(i["id"])
            else:
                orphans.append(i)
                continue
        if not rec.get("active", True):
            continue
        prev = rec.get("state")
        rec.update(state=i["state"], ip=i["ip"], az=i["az"], shutoff_at=_int(i["shutoff_at"]),
                   spot_request_id=i["spot_request_id"] or rec.get("spot_request_id"))
        if prev in config.RUNNING_STATES and i["state"] not in config.RUNNING_STATES:
            _accrue(rec)
        if i["state"] in config.RUNNING_STATES and not rec.get("started_at"):
            rec["started_at"] = int(_now())
    for rec in state.active_boxes(st):
        if rec["id"] in seen:
            continue
        try:
            found = aws.paginate_instances(rec["region"], [], [rec["id"]])
        except aws.AwsError as e:
            if e.kind == "auth":
                raise
            found = [] if "NotFound" in e.code else None
        if found is None:
            continue
        stname = (found[0].get("State") or {}).get("Name") if found else "gone"
        if stname in ("terminated", "gone"):
            _accrue(rec)
            rec.update(state=stname, active=False, ended_at=rec.get("ended_at") or int(_now()))
    for tok, pend in list(st["pending"].items()):
        if _now() - pend.get("created", 0) > 3600:
            st["pending"].pop(tok)
    return {"tagged": tagged, "adopted": adopted, "orphans": orphans}


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _accrue(rec: dict, at: int | None = None) -> None:
    """Add compute time since started_at up to `at` (when the stop/terminate was sent: EC2 stops billing
    the instance at stopping/shutting-down) and refresh the cost estimate (+ root EBS while it existed)."""
    at = int(_now()) if at is None else at
    if rec.get("started_at"):
        rec["run_s"] = rec.get("run_s", 0) + max(0, at - rec["started_at"])
        rec["started_at"] = None
    rec["usd"] = round(rec.get("run_s", 0) / 3600 * (rec.get("usd_h") or 0)
                       + max(0, (rec.get("ended_at") or int(_now())) - rec.get("created", int(_now())))
                       / 3600 * ebs_usd_h(rec.get("type")), 3)


def _new_record(i: dict, pend: dict) -> dict:
    rec = {"region": i["region"], "az": i["az"], "type": i["type"], "name": i["name"],
           "campaign": i["campaign"], "lifecycle": i["lifecycle"], "spot_type": pend.get("spot_type"),
           "spot_request_id": i["spot_request_id"], "client_token": i["tags"].get(config.TOKEN_KEY),
           "launched_at": int(_now()), "started_at": int(_now()), "last_start_at": int(_now()),
           "lanes": config.lanes_for(i["type"], cpu_per_lane=pend.get("cpu_per_lane")),
           "usd_h": pend.get("usd_h"), "ready": False, "state": i["state"], "ip": i["ip"],
           "vcpu": i["vcpu"]}
    if config.is_cpu_type(i["type"]):
        rec.update(box_class="cpu", cpu_per_lane=pend.get("cpu_per_lane") or config.CPU_PER_LANE)
    return rec


def _sync() -> tuple[dict, dict]:
    with state.locked() as st:
        rec = reconcile(st)
    return state.load(), rec


def own_view(st: dict, tagged: list[dict], campaign: str | None = None) -> list[dict]:
    """Controller-tagged instances that also pass the guard, with recorded lanes."""
    out = []
    for i in tagged:
        ok, _ = guard.may_touch(i["raw"], st)
        if ok and (campaign is None or i["campaign"] == campaign):
            out.append(i | {"lanes": box_lanes(st["boxes"][i["id"]], i["type"])})
    return out


def box_lanes(rec: dict, itype: str) -> int:
    """Lanes a box gives us: what fits right now next to its other tenants (measured by the last probe, if
    fresh), else the recorded/type default for an empty box."""
    if rec.get("lanes_fit") is not None and _now() - (rec.get("capacity_ts") or 0) <= config.CAPACITY_FRESH_S:
        return rec["lanes_fit"]
    return rec.get("lanes") or config.lanes_for(itype)


def guest_spare(st: dict) -> list[dict]:
    """Guest-pool boxes with fresh, non-starved spare capacity (from the last `status`)."""
    out = []
    for g in config.guest_pool():
        rec = st.get("guests", {}).get(g["name"]) or {}
        if (rec.get("lanes_free") or 0) > 0 and not rec.get("starved_since") \
                and _now() - (rec.get("capacity_ts") or 0) <= config.CAPACITY_FRESH_S:
            out.append({"name": g["name"], "region": g.get("region"), "lanes_free": rec["lanes_free"]})
    return out


# ---------------------------------------------------------------- read-only commands

def cmd_audit(regions=None) -> dict:
    st = state.load()
    inst = inventory.gpu_instances(regions)
    tagged_extra = [i for i in inventory.controller_instances(regions) if i["id"] not in {x["id"] for x in inst}]
    rows = inventory.audit_rows(inst + tagged_extra, st)
    running_ctl = [r for r in rows if r["state"] in config.RUNNING_STATES
                   and any(i["id"] == r["id"] and i["controller"] == config.CONTROLLER
                           for i in inst + tagged_extra)]
    return {"ts": int(_now()), "rows": rows, "controller_running": running_ctl,
            "counts": {"total": len(rows), "running": sum(r["state"] == "running" for r in rows),
                       "may_touch": sum(r["may_touch"] for r in rows)}}


def quota_rows(regions=None, instances=None, use_cache=False, classes=None) -> list[dict]:
    """classes: None = every class (G, P, STD); `plan`/`up` ask only for their box class's quota classes."""
    regions = regions or config.REGIONS
    want = set(classes or {c for c, _ in config.QUOTA_CODES})
    if instances is None:
        instances = inventory.gpu_instances(regions) if want & set(config.GPU_CLASSES) else []
        if "STD" in want:
            instances = instances + inventory.std_instances(regions)
    return quota.rows(regions, instances, quota.quota_values(regions, use_cache, classes),
                      quota.cw_usage(regions, classes), classes)


def class_types(cls: str, types=None) -> list[str]:
    """The type ladder of a box class; --type values must belong to it."""
    if cls not in ("gpu", "cpu"):
        raise Refused(f"refused: --class must be gpu or cpu, not {cls!r}")
    if not types:
        return list(config.CPU_LAUNCH_TYPES if cls == "cpu" else config.LAUNCH_TYPES)
    wrong = [t for t in types if config.box_class(t) != cls]
    if wrong:
        raise Refused(f"refused: --type {', '.join(wrong)} is not a {cls} box type"
                      + (f" (CPU types: {', '.join(config.CPU_LAUNCH_TYPES)})" if cls == "cpu" else ""))
    return list(types)


def campaign_types(campaign: str | None, cls: str = "gpu") -> list[str] | None:
    """D114 (lineage 10+: scored cells on one GPU model): the operator file $FLEET_DIR/launch-types.json
    {campaign: [types]} restricts a campaign's launch ladder when no --type is given (e.g. {"jh-l1": ["g7.8xlarge"]}:
    the warm pool never adds an RTX PRO 6000 box to the lineage's lanes). Absent file or campaign: the ladder as before."""
    try:
        v = json.loads((Path(config.fleet_dir()) / "launch-types.json").read_text()).get(campaign or "")
    except (OSError, ValueError, AttributeError):
        return None
    return [str(t) for t in v if config.box_class(str(t)) == cls] or None if isinstance(v, list) else None


def build_plan(lanes, hours, campaign=None, regions=None, types=None, allow_od=False,
               spot_type="persistent", st=None, tagged=None, cls="gpu", cpu_per_lane=None,
               od_usd_h_cap=None, od_regions=None, only_types=None) -> dict:
    types = class_types(cls, types or campaign_types(campaign, cls))
    for r in regions or []:
        why = config.region_refusal(r, campaign)
        if why:
            raise Refused(f"refused: {why}")
    if cpu_per_lane is not None and (cls != "cpu" or cpu_per_lane < 1):
        raise Refused("refused: --cpu-per-lane needs --class cpu and a value >= 1")
    if st is None:
        st, rec = _sync()
        tagged = rec["tagged"]
    qrows = quota_rows(classes=config.CPU_CLASSES if cls == "cpu" else config.GPU_CLASSES)
    head = quota.campaign_headroom(qrows, campaign)     # D102: margin release / fragment for jh-era2-* only
    regions = regions or config.LAUNCH_REGIONS
    with ThreadPoolExecutor(max_workers=len(regions)) as ex:
        spot = dict(zip(regions, ex.map(lambda r: quota.spot_prices(r, types), regions)))
    own = [b for b in own_view(st, tagged or [], campaign) if config.box_class(b["type"]) == cls]
    if (od_usd_h_cap is not None or od_regions) and (cls != "gpu" or not allow_od):
        raise Refused("refused: --od-region / --od-max-usd-h need --on-demand-ok and --class gpu")
    p = planner.make_plan(lanes, hours, own, head, spot, regions, types, allow_od, spot_type,
                          guests=guest_spare(st) if cls == "gpu" else [], cpu_per_lane=cpu_per_lane,
                          **({"od_usd_h_cap": float(od_usd_h_cap)} if od_usd_h_cap is not None else {}),
                          **({"od_regions": od_regions} if od_regions else {}),
                          **({"only_types": list(only_types)} if only_types else {}))
    p["quota"] = qrows
    p["campaign"] = campaign
    p["ebs_usd_h_per_box"] = EBS_USD_H
    if cls == "cpu":                      # GPU plans keep their exact v1 shape
        p.update({"class": "cpu", "cpu_per_lane": cpu_per_lane or config.CPU_PER_LANE,
                  "ebs_usd_h_per_box": CPU_EBS_USD_H})
    return p


# ---------------------------------------------------------------- up

def launch_request(region, subnet, itype, market, spot_type, name, campaign, token, shutoff, cap=None) -> dict:
    cfg = config.REGION_CFG[region]

    def tagl(d):
        return [{"Key": k, "Value": str(v)} for k, v in d.items()]
    base = {"Name": name, "owner": config.OWNER, "exowatt:owner": config.OWNER_EMAIL,
            "purpose": "jane-hegemon", "exowatt:purpose": "jane-hegemon-lanes", "thread": "jane-hegemon",
            "Project": "jane-hegemon", config.CONTROLLER_KEY: config.CONTROLLER, config.POOL_KEY: campaign}
    specs = [{"ResourceType": "instance",
              "Tags": tagl(base | {config.SHUTOFF_KEY: shutoff, config.TOKEN_KEY: token}
                            | ({config.SWEEP_CAP_KEY: cap} if cap is not None else {}))},
             {"ResourceType": "volume", "Tags": tagl(base)}]
    one_time = market == "spot" and spot_type == "one-time"
    is_cpu = config.is_cpu_type(itype)
    if is_cpu:   # plain Ubuntu, 200 GB root, cloud-init with the autooff timer; same key/SG/subnets/profile
        specs[0]["Tags"].append({"Key": config.CLASS_TAG, "Value": "cpu"})
    req = {
        "ImageId": cpu.resolve_ami(region, config.cpu_arch(itype)) if is_cpu else cfg["ami"], "InstanceType": itype, "KeyName": cfg["key"], "MinCount": 1, "MaxCount": 1,
        "ClientToken": token, "SubnetId": subnet, "SecurityGroupIds": list(cfg["sgs"]),
        "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled",
                            "InstanceMetadataTags": "enabled", "HttpPutResponseHopLimit": 2},
        "BlockDeviceMappings": [{"DeviceName": config.ROOT_DEVICE,
                                 "Ebs": dict(config.CPU_ROOT_EBS if is_cpu else config.ROOT_EBS)}],
        "InstanceInitiatedShutdownBehavior": "terminate" if one_time else "stop",
        "TagSpecifications": specs,
    }
    if is_cpu:
        req["UserData"] = cpu.user_data()    # raw text: botocore base64-encodes RunInstances UserData itself
    if cfg.get("profile"):
        req["IamInstanceProfile"] = {"Name": cfg["profile"]}
    if market == "spot":
        req["InstanceMarketOptions"] = {"MarketType": "spot", "SpotOptions": {
            "SpotInstanceType": "one-time" if one_time else "persistent",
            "InstanceInterruptionBehavior": "terminate" if one_time else "stop"}}
        specs.append({"ResourceType": "spot-instances-request", "Tags": tagl(base)})
    return req


def _next_slot(st: dict, campaign: str) -> int:
    used = [b.get("name", "") for b in st["boxes"].values() if b.get("campaign") == campaign]
    used += [p.get("name", "") for p in st["pending"].values() if p.get("campaign") == campaign]
    nums = [int(m.group(1)) for n in used if (m := re.search(r"-(\d+)$", n))]
    return max(nums, default=0) + 1


def _launch_one(item, campaign, hours_eff, spot_type, live_head, exhausted, rungs, nonce, spot, budget,
                cpu_per_lane=None):
    """Walk AZs of the planned rung, then later rungs, until one launch succeeds. A fallback that would
    push the run's estimate over an optional --max-usd is skipped (none since D101: no budget)."""
    for ri in range(item["rung"], len(rungs)):
        region, itype, market = rungs[ri]
        k = (region, config.instance_class(itype), market)
        vcpu = config.type_info(itype)[0]
        if k in exhausted or live_head.get(k, 0) < vcpu:
            continue
        subnets = dict(config.REGION_CFG[region]["subnets"])
        for ai, (az, price) in enumerate(planner.az_order(region, itype, market, spot.get(region, {}))):
            # a sweep-exempt campaign: its armed cap is re-read at THIS launch call (refused once lapsed) and the
            # box's shutoff-at IS the cap (fleet/sweepcap.py); no box of the campaign ever launches uncapped
            cap = _box_cap(campaign) if sweepcap.is_exempt_campaign(campaign) else None
            usd_h = price or config.od_price(region, itype) or 0
            if budget["max_usd"] is not None and \
                    (budget["usd_h"] + usd_h + ebs_usd_h(itype)) * budget["hours"] > budget["max_usd"]:
                log(f"  skip {az} {itype}: ${usd_h}/h would exceed --max-usd {budget['max_usd']}")
                continue
            with state.locked() as st:
                slot = _next_slot(st, campaign)
                name = f"jh-{campaign}-{slot}"
                token = f"jh-{campaign}-{slot}-{nonce}-{ri}{ai}"[:64]
                st["pending"][token] = {"campaign": campaign, "region": region, "az": az, "type": itype,
                                        "name": name, "market": market, "spot_type": spot_type if market == "spot" else None,
                                        "usd_h": price or config.od_price(region, itype), "created": int(_now())}
                if config.is_cpu_type(itype):
                    st["pending"][token]["cpu_per_lane"] = cpu_per_lane or config.CPU_PER_LANE
            shutoff = cap if cap is not None else int(_now() + hours_eff * 3600)
            req = launch_request(region, subnets[az], itype, market, spot_type, name, campaign, token, shutoff, cap)
            permit = guard.authorize_launch(region, req)
            log(f"launch {name}: {market}{'/' + spot_type if market == 'spot' else ''} {itype} {az} "
                f"(~${price or config.od_price(region, itype)}/h, shutoff-at {shutoff})")
            try:
                out = aws.run("ec2", "run-instances", ["--cli-input-json", json.dumps(req)],
                              region=region, permit=permit) or {}
            except aws.AwsError as e:
                if e.kind != "retry":
                    with state.locked() as st:
                        st["pending"].pop(token, None)
                log(f"  {az} {itype}: {e.code} ({e.kind}) {e.message[:160]}")
                if e.kind == "capacity":
                    continue
                if e.kind == "quota":
                    exhausted.add(k)
                    break
                raise
            inst = out["Instances"][0]
            with state.locked() as st:
                st["pending"].pop(token, None)
                rec = state.record_box(
                    st, inst["InstanceId"], region=region, az=inst.get("Placement", {}).get("AvailabilityZone", az),
                    type=itype, name=name, campaign=campaign, lifecycle="spot" if market == "spot" else "on-demand",
                    spot_type=spot_type if market == "spot" else None,
                    spot_request_id=inst.get("SpotInstanceRequestId"), client_token=token,
                    launched_at=int(_now()), started_at=int(_now()), last_start_at=int(_now()),
                    lanes=config.lanes_for(itype, cpu_per_lane=cpu_per_lane),
                    usd_h=price or config.od_price(region, itype), ready=False, state="pending",
                    shutoff_at=shutoff, vcpu=vcpu)
                if config.is_cpu_type(itype):
                    rec.update(box_class="cpu", cpu_per_lane=cpu_per_lane or config.CPU_PER_LANE)
            live_head[k] = live_head.get(k, 0) - vcpu
            budget["usd_h"] += usd_h + ebs_usd_h(itype)
            log(f"  launched {inst['InstanceId']} ({name}) in {rec['az']}"
                + (f", spot request {rec['spot_request_id']}" if rec.get("spot_request_id") else ""))
            return inst["InstanceId"]
    return None


def _box_cap(campaign) -> int:
    """The armed cap of a sweep-exempt campaign, re-read now; Refused when unarmed, lapsed or > 12 h ahead, and (v4)
    unless the campaign holds a current ARMED receipt of a full rearm and every running box of it attests that cap
    (sweepcap.dispatch_cap): a failed rearm stops every launch / start until a full rearm or recover --stop."""
    try:
        return sweepcap.dispatch_cap(campaign, _now())
    except sweepcap.CapRefused as e:
        raise Refused(str(e)) from None


def _start_one(item, hours_eff) -> str | None:
    region, iid = item["region"], item["id"]
    st = state.load()
    camp = sweepcap.is_exempt_campaign(item.get("campaign"), st["boxes"][iid].get("campaign"))
    with (sweepcap.caps_lock() if camp else contextlib.nullcontext()):
        return _start_one_locked(item, hours_eff, region, iid, camp)


def _start_one_locked(item, hours_eff, region, iid, camp) -> str | None:
    st = state.load()
    tags = [f"Key={config.SHUTOFF_KEY},Value={{}}"]
    if camp:
        # a sweep-exempt campaign's restart: the armed cap re-read here, shutoff-at = cap exactly (no +1 bump),
        # both tags in one write; refused once the cap has lapsed (fleet/sweepcap.py)
        epoch = _box_cap(camp)
        tags.append(f"Key={config.SWEEP_CAP_KEY},Value={epoch}")
    else:
        epoch = int(_now() + hours_eff * 3600)
        if st["boxes"][iid].get("shutoff_at") == epoch:
            epoch += 1
    aws.run("ec2", "create-tags", ["--resources", iid, "--tags", tags[0].format(epoch), *tags[1:]],
            region=region, permit=guard.authorize_extend_tag(region, iid, st, epoch, _now()))
    end = _now() + 300
    while True:
        if camp:
            _box_cap(camp)            # re-checked at the actual start call (the retry loop can last 5 min)
        permit, _ = guard.authorize("start-instances", region, iid, state.load())
        try:
            aws.run("ec2", "start-instances", ["--instance-ids", iid], region=region, permit=permit)
            break
        except aws.AwsError as e:
            if e.code == "IncorrectSpotRequestState" and _now() < end:
                log(f"  {iid}: IncorrectSpotRequestState, retry in 10 s")
                _sleep(10)
                continue
            log(f"  start {iid} failed: {e.code} ({e.kind})")
            return None
    with state.locked() as st:
        state.record_box(st, iid, shutoff_at=epoch, started_at=int(_now()), last_start_at=int(_now()),
                         ready=False, state="pending", **({"sweep_cap": epoch} if camp else {}))
    log(f"started {iid} ({item.get('name')}), shutoff-at {epoch}")
    return iid


def cmd_up(campaign, lanes, hours, max_usd, approve, regions=None, types=None, spot_type="persistent",
           allow_od=False, gate=True, cls="gpu", cpu_per_lane=None, od_usd_h_cap=None, od_regions=None) -> dict:
    if not approve:
        raise Refused("refused: `up` launches GPU boxes; it needs --approve (the operator's go for this run)")
    if max_usd is not None and max_usd <= 0:   # optional since D101 (no budget): absent = no dollar check
        raise Refused("refused: --max-usd must be > 0 when given")
    if not CAMPAIGN_RE.match(campaign or ""):
        raise Refused("refused: --campaign must match [a-z0-9][a-z0-9-]{0,23}")
    if hours <= 0:
        raise Refused("refused: --hours must be > 0")
    if sweepcap.is_exempt_campaign(campaign):
        if not gate:
            raise Refused(f"refused: {campaign} is sweep-exempt: every box must pass the gate's on-box timer "
                          "attestation (deadline == cap); --no-gate is not allowed")
        _box_cap(campaign)    # receipt + armed, in the future, within 12 h; re-read again at every launch / start
    hours_eff = min(hours, config.MAX_HOURS)
    if hours > config.MAX_HOURS:
        log(f"note: shutoff-at is capped at {config.MAX_HOURS} h; keep the campaign alive with `extend`")
    only = list(types) if types else None   # an explicit --type: only boxes of these types (no guest, no other restart)
    types = class_types(cls, types or campaign_types(campaign, cls))   # D114: the plan, ladder and prices alike
    check_account()
    st, rec = _sync()
    if sweepcap.is_exempt_campaign(campaign):
        # v5 (astra r4): the reconcile result is not discarded; the live campaign census must match the roster
        disc = sweepcap.census_check(campaign, st, rec, "fleet up")
        if disc:
            raise Refused(f"refused: {campaign} is sweep-exempt and its campaign census does not match the controlled "
                          f"roster: {sweepcap.format_discrepancies(disc)}; the campaign is now failed (not "
                          f"dispatchable); no orphan was touched; {sweepcap.RECOVER_HINT}")
    p = build_plan(lanes, hours, campaign, regions, types, allow_od, spot_type, st, rec["tagged"], cls, cpu_per_lane,
                   od_usd_h_cap, od_regions, only_types=only)
    acts = [i for i in p["items"] if i["action"] in ("start", "launch")]
    n_cpu = sum(1 for i in acts if config.is_cpu_type(i["type"]))
    est = p["est_usd"] + (len(acts) - n_cpu) * EBS_USD_H * hours + n_cpu * CPU_EBS_USD_H * hours
    if max_usd is not None and est > max_usd:
        raise Refused(f"refused: plan costs ~${est:.2f} for {hours} h > --max-usd {max_usd}")
    if not acts:
        return {"plan": p, "boxes": [], "result": "nothing to do" if p["shortfall"] == 0 else "no headroom"}
    with state.locked() as s:
        s["campaigns"][campaign] = {"created": s["campaigns"].get(campaign, {}).get("created", int(_now())),
                                   "hours": hours, "end": int(_now() + hours * 3600), "lanes": lanes,
                                   **({"max_usd": max_usd} if max_usd is not None else {})}
        if cls == "cpu":
            s["campaigns"][campaign].update(box_class="cpu", cpu_per_lane=cpu_per_lane or config.CPU_PER_LANE)
    # the plan's own ladder (its items' `rung` indexes into it): the on-demand fill's regions and lane-price order
    od_fill = od_usd_h_cap is not None or bool(od_regions)
    rungs = planner.ladder(regions or config.LAUNCH_REGIONS, types, allow_od, od_regions or None, od_by_lane_price=od_fill)
    live_head = {tuple(k.split("|")): v for k, v in p["headroom_before"].items()}
    exhausted: set = set()
    nonce = format(int(_now()) % 46656, "x")
    spot = {r: quota.spot_prices(r, types) for r in {i["region"] for i in acts}
            | set(regions or config.LAUNCH_REGIONS)}
    budget = {"usd_h": 0.0, "hours": hours, "max_usd": max_usd}
    ids = []
    refusal = None
    exempt = sweepcap.is_exempt_campaign(campaign)
    for item in acts:
        if item["action"] == "start":
            budget["usd_h"] += (item["usd_h"] or 0) + ebs_usd_h(item["type"])
        try:
            with (sweepcap.caps_lock() if exempt else contextlib.nullcontext()):
                iid = (_start_one(item, hours_eff) if item["action"] == "start"
                       else _launch_one(item, campaign, hours_eff, spot_type, live_head, exhausted, rungs, nonce,
                                        spot, budget, cpu_per_lane))
        except (Refused, sweepcap.CapRefused) as e:
            if not exempt:
                raise
            refusal = str(e)      # no further launch / start; the boxes already up are still gated below
            log(f"up {campaign}: {refusal}")
            break
        if iid:
            ids.append(iid)
        else:
            log(f"no capacity/quota for {item['action']} {item['type']} {item['region']}; continuing")
    results = []
    for iid in ids:
        results.append(cmd_gate(iid) if gate else {"id": iid, "ready": False, "gate": "skipped"})
    return {"plan": p, "boxes": results, "launched": ids,
            "result": refusal if refusal else "ok" if ids and all(r.get("ready") for r in results) else "partial"}


# ---------------------------------------------------------------- health gate

def _wait(region, iid, what) -> None:
    aws.run("ec2", "wait", [what, "--instance-ids", iid], region=region, timeout=config.WAIT_TIMEOUT)


def cmd_gate(iid: str) -> dict:
    st = state.load()
    rec = st["boxes"].get(iid)
    if not rec:
        raise Refused(f"refused: {iid} is not in the state file")
    region = rec["region"]
    t0 = _now()
    _wait(region, iid, "instance-running")
    inst = guard.authorize("gate", region, iid, state.load())[1]     # ownership check before any ssh
    ip = inst.get("PublicIpAddress")
    steps = {"running_s": round(_now() - t0)}
    with state.locked() as s:
        state.record_box(s, iid, ip=ip, state="running")
    log(f"gate {iid}: running, ip {ip}")
    if (inst.get("MetadataOptions") or {}).get("InstanceMetadataTags") != "enabled":
        permit, _ = guard.authorize("modify-instance-metadata-options", region, iid, state.load())
        aws.run("ec2", "modify-instance-metadata-options",
                ["--instance-id", iid, "--instance-metadata-tags", "enabled"], region=region, permit=permit)
        log(f"gate {iid}: enabled IMDS instance tags")
    if not ip or not health.wait_ssh(ip, iid, budget=600):
        return _gate_done(iid, False, steps | {"ssh": False}, "ssh never came up")
    steps["ssh_s"] = round(_now() - t0)
    log(f"gate {iid}: ssh ok after {steps['ssh_s']} s")
    if config.is_cpu_type(rec.get("type")):
        return _gate_cpu(iid, rec, region, ip, steps, t0)
    steps["uptime_at_cleanup_s"] = health.wait_settled(ip, iid)
    guard.authorize("ssh-setup", region, iid, state.load())
    res = health.stop_autostart(ip, iid)
    steps["autostart"] = [f"{r.get('kind', '')} {r['unit']}: {r['result']}".strip() for r in res]
    log(f"gate {iid}: autostart units: " + " | ".join(steps["autostart"]))
    p, src = None, None
    for attempt in range(6):
        p = health.probe(ip, iid)
        src = (p or {}).get("autooff_parsed", {}).get("source")
        if src == "tag":
            break
        _sleep(15)
    if p is None:
        return _gate_done(iid, False, steps, "probe failed")
    gpus = p.get("gpus", [])
    ao = p.get("autooff_parsed", {})
    # Co-tenancy is normal (D18): other users' GPU processes / sessions never fail the gate; they only reduce
    # how many of our lanes fit, which is measured here and on every later probe.
    cap = share.capacity(p, rec.get("type", ""))
    act = health.activity(p)
    steps.update(autooff=p.get("autooff"), gpus=gpus, tenants=act["tenants"], capacity=cap)
    problems = []
    if src != "tag":
        problems.append(f"gpubox-autooff source={src} (want tag)")
    if sweepcap.is_exempt_campaign(rec.get("campaign"), guard.tags(inst).get(config.POOL_KEY)):
        bad = _gate_cap_problem(rec, inst, ao)    # the on-box timer armed for exactly the recorded cap
        if bad:
            problems.append(f"sweep cap not attested: {bad}")
    if not gpus:
        problems.append("nvidia-smi shows no GPU")
    elif not all(str(g.get("driver", "")).startswith(config.EXPECT_DRIVER_MAJOR) for g in gpus):
        problems.append(f"driver {gpus[0].get('driver')} is not R{config.EXPECT_DRIVER_MAJOR}")
    with state.locked() as s:
        state.record_box(s, iid, gpu=[g.get("name") for g in gpus], driver=gpus[0].get("driver") if gpus else None,
                         deadline=ao.get("deadline"), deadline_source=src, tenants=act["tenants"],
                         lanes_fit=(cap or {}).get("lanes_fit"), capacity_ts=int(_now()))
    log(f"gate {iid}: autooff '{p.get('autooff')}', GPU {[g.get('name') for g in gpus]} driver "
        f"{gpus[0].get('driver') if gpus else None}; co-tenants {act['tenants'] or 'none'}; "
        f"lanes fit now {(cap or {}).get('lanes_fit')}")
    return _gate_done(iid, not problems, steps, "; ".join(problems) or "ready")


def _gate_cpu(iid, rec, region, ip, steps, t0) -> dict:
    """CPU box gate (plain Ubuntu, no GPU, no DCV/Isaac autostart): cloud-init finished, python3 + venv present,
    the jh-autooff timer active and reading the shutoff tag (source=tag). Ready = ssh + python ok + autooff."""
    _, inst = guard.authorize("ssh-verify", region, iid, state.load())
    rc, out, _ = health.ssh(ip, iid, cpu.GATE_CMD, timeout=900)
    g = cpu.parse_gate(out)
    steps.update(cloud_init_s=round(_now() - t0), **{k: g[k] for k in ("cloud_init", "python3", "venv", "timer")})
    log(f"gate {iid}: cloud-init {g['cloud_init']} after {steps['cloud_init_s']} s; python3 {g['python3']}, "
        f"venv {'ok' if g['venv'] else 'missing'}, {cpu.AUTOOFF_TIMER} {g['timer']}")
    p, src = None, None
    for attempt in range(6):
        p = health.probe(ip, iid)
        src = (p or {}).get("autooff_parsed", {}).get("source")
        if src == "tag":
            break
        _sleep(15)
    if p is None:
        return _gate_done(iid, False, steps, "probe failed")
    ao = p.get("autooff_parsed", {})
    cap = share.capacity(p, rec.get("type", ""), cpu_per_lane=rec.get("cpu_per_lane"))
    act = health.activity(p, gpu=False)
    steps.update(autooff=p.get("autooff"), mem=p.get("mem"), tenants=act["tenants"], capacity=cap)
    problems = []
    if not g["python3"].startswith("/"):
        problems.append("python3 missing")
    elif not g["venv"]:
        problems.append(f"python3-venv missing (cloud-init {g['cloud_init']})")
    if g["timer"] != "active":
        problems.append(f"{cpu.AUTOOFF_TIMER} is {g['timer']} (want active)")
    if src != "tag":
        problems.append(f"jh-autooff source={src} (want tag)")
    if sweepcap.is_exempt_campaign(rec.get("campaign"), guard.tags(inst).get(config.POOL_KEY)):
        bad = _gate_cap_problem(rec, inst, ao)
        if bad:
            problems.append(f"sweep cap not attested: {bad}")
    with state.locked() as s:
        state.record_box(s, iid, deadline=ao.get("deadline"), deadline_source=src, tenants=act["tenants"],
                         lanes_fit=(cap or {}).get("lanes_fit"), capacity_ts=int(_now()), cloud_init=g["cloud_init"],
                         mem_mb=(p.get("mem") or {}).get("total_mb"))
    log(f"gate {iid}: autooff '{p.get('autooff')}'; RAM {(p.get('mem') or {}).get('total_mb')} MB; "
        f"lanes fit now {(cap or {}).get('lanes_fit')}")
    return _gate_done(iid, not problems, steps, "; ".join(problems) or "ready")


def _gate_cap_problem(rec, inst, ao) -> str | None:
    """The gate's sweep-cap attestation: the box's tags and on-box deadline must equal the campaign's RECORDED cap
    (fleet/sweepcap.py, v3), not merely each other. No recorded cap -> a problem (fail closed).
    v4 (astra r3): a box attestation is not a campaign release signal. The gate also needs the campaign's current
    ARMED receipt (a successful rearm of ALL boxes) and a matching attestation of every OTHER running box of the
    campaign (sweepcap.dispatch_problem); a failed campaign is never gated ready. This box's own result is recorded
    as its attestation (cap_attested / cap_attested_cap), which the other boxes' gates and every launch read."""
    camp = sweepcap.is_exempt_campaign(rec.get("campaign"), guard.tags(inst).get(config.POOL_KEY))
    want = (sweepcap.recorded(camp) or {}).get("cap")
    if not isinstance(want, int) or isinstance(want, bool):
        bad = f"no recorded cap for {camp}"
    else:
        bad = sweepcap.attest_problem(guard.tags(inst), ao, expected=want)
    with state.locked() as s:
        state.record_box(s, rec["id"], cap_attested=bad is None, cap_attested_cap=want, cap_attested_at=int(_now()),
                         cap_attest_why=bad or f"gate: deadline == cap {want}")
    if bad:
        return bad
    camp_bad = sweepcap.dispatch_problem(camp, _now(), exclude=(rec["id"],))
    if camp_bad:
        return f"{camp_bad}; {sweepcap.RECOVER_HINT}"
    # v5 (astra r4): a ready gate is an all-boxes claim too; every campaign-tagged box must be in the roster
    disc = sweepcap.census_check(camp, state.load(), None, f"gate {rec['id']}")
    if disc:
        return (f"campaign census: {len(disc)} campaign-tagged box(es) not in the controlled roster: "
                f"{sweepcap.format_discrepancies(disc)}; campaign failed; {sweepcap.RECOVER_HINT}")
    return None


def _gate_done(iid, ok, steps, why) -> dict:
    with state.locked() as s:
        rec = state.record_box(s, iid, ready=ok, gate=why)
        if ok:
            rec["ready_at"] = int(_now())
            rec["time_to_ready_s"] = int(_now()) - (rec.get("last_start_at") or rec.get("launched_at") or int(_now()))
    log(f"gate {iid}: {'READY' if ok else 'NOT READY'} ({why})")
    return {"id": iid, "ready": ok, "why": why, "steps": steps}


# ---------------------------------------------------------------- status

def status_path() -> str:
    return os.path.join(config.fleet_dir(), "status.json")


def _probe_owned(boxes, tagged_by_id, st) -> dict:
    targets = [b for b in boxes if b.get("state") == "running" and b.get("ip") and b["id"] in tagged_by_id
               and guard.may_touch(tagged_by_id[b["id"]]["raw"], st)[0]]
    if not targets:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as ex:
        return dict(zip([b["id"] for b in targets], ex.map(lambda b: health.probe(b["ip"], b["id"]), targets)))


def _probe_guests(guests) -> dict:
    if not guests:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(guests))) as ex:
        return dict(zip([g["name"] for g in guests], ex.map(health.probe_guest, guests)))


def observe(kind: str, key: str, p: dict | None, itype: str = "", max_lanes: int | None = None,
            cpu_per_lane: int | None = None) -> dict:
    """One tick of the shared-tenancy signals for a box (kind own|guest): capacity now, a progress sample,
    throughput over the trailing window, starvation. Recorded in the state file (own: boxes[id], guest:
    guests[name]); an unreachable box keeps its samples and gets no new one."""
    now = int(_now())
    act = health.activity(p, gpu=not config.is_cpu_type(itype))
    cap = share.capacity(p, itype, max_lanes, cpu_per_lane)
    with state.locked() as s:
        rec = s["boxes"][key] if kind == "own" else s.setdefault("guests", {}).setdefault(key, {"name": key})
        if p is not None:
            rec["progress_samples"] = share.add_sample(rec.get("progress_samples"), share.sample(p, now), now)
            rec["tenants"] = act["tenants"]
        thr = share.throughput(rec.get("progress_samples") or [], p, now)
        if cap is not None:
            rec.update(lanes_fit=cap["lanes_fit"], lanes_free=cap["lanes_free"], capacity_ts=now)
        if thr["starved"]:
            rec["starved_since"] = rec.get("starved_since") or now
        elif thr["starved"] is False:
            rec["starved_since"] = None
        starved_since = rec.get("starved_since")
    return {"activity": act, "capacity": cap, "throughput": thr | {"starved_since": starved_since}}


def _night_running() -> bool:
    """A Jane night (phi as the sandbox user) is running on this controller."""
    return health.local_user_procs("jane") != 0


def cmd_status(with_quota: bool = True) -> dict:
    st, rec = _sync()
    by_id = {i["id"]: i for i in rec["tagged"]}
    boxes = state.active_boxes(st)
    probes = _probe_owned(boxes, by_id, st)
    guests = config.guest_pool()
    gprobes = _probe_guests(guests)
    spot_cache: dict = {}
    rows, sig_rows = [], []
    for b in boxes:
        p = probes.get(b["id"])
        ao = (p or {}).get("autooff_parsed") or {}
        live = b.get("state") in config.RUNNING_STATES
        price = (quota.box_price(b, spot_cache) or 0.0) if live else 0.0
        sig = observe("own", b["id"], p, b.get("type", ""), cpu_per_lane=b.get("cpu_per_lane")) if b["id"] in probes else \
            {"activity": {"tenants": b.get("tenants") or []}, "capacity": None, "throughput": None}
        image_users = {config.AUTOSTART_USER, *config.SYSTEM_GPU_USERS}
        if p is not None and not config.is_cpu_type(b.get("type")) \
                and any(a.get("user") in image_users for a in p.get("apps", [])) \
                and not any(ln.get("alive") for ln in p.get("lanes", [])) \
                and not any(a.get("ours") or a.get("user") == config.BOX_USER for a in p.get("apps", [])) \
                and not _night_running():
            # the image's autostart / display manager is on the GPU again (a persistent spot box restarted outside
            # `fleet up`'s gate, or a box cleaned before gdm was in the gate): the same cleanup the gate runs, on OUR
            # box only (it passed the ownership gate to be probed), only while none of our lanes run there and no
            # Jane night is in progress (overseer: between arms, never mid-night)
            with contextlib.suppress(Exception):
                res = health.stop_autostart(b["ip"], b["id"])
                log(f"status {b.get('name')}: autostart re-cleaned: " + " | ".join(
                    f"{r.get('kind', '')} {r['unit']}: {r['result']}".strip() for r in res))
        rows.append({
            "id": b["id"], "name": b.get("name"), "region": b.get("region"), "type": b.get("type"),
            "lifecycle": b.get("lifecycle"), "state": b.get("state"), "ip": b.get("ip"),
            "campaign": b.get("campaign"), "lanes": b.get("lanes"),
            "gpu": [{"util": g.get("util"), "mem_used": g.get("mem_used"), "mem_total": g.get("mem_total")}
                    for g in (p or {}).get("gpus", [])],
            "deadline": ao.get("deadline") or b.get("shutoff_at"),
            "deadline_source": ao.get("source") if p else ("tag-unverified" if b.get("shutoff_at") else None),
            "usd_h": round(price + ebs_usd_h(b.get("type")), 3),
            "ready": bool(b.get("ready")) and b.get("state") == "running",
            "role": "own", "tenants": sig["activity"].get("tenants") or [],
            "capacity": sig["capacity"], "throughput": sig["throughput"], "deferred": b.get("deferred"),
        })
        sig_rows.append({"key": b["id"], "name": b.get("name"), "role": "own", "capacity": sig["capacity"],
                         "throughput": sig["throughput"]})
    grows = []
    for g in guests:
        p = gprobes.get(g["name"])
        sig = observe("guest", g["name"], p, "", g.get("max_lanes"))
        grows.append({"name": g["name"], "host": g["host"], "region": g.get("region"), "role": "guest",
                      "reachable": p is not None, "tenants": sig["activity"].get("tenants") or [],
                      "gpu": [{"util": x.get("util"), "mem_used": x.get("mem_used"), "mem_total": x.get("mem_total")}
                              for x in (p or {}).get("gpus", [])],
                      "capacity": sig["capacity"], "throughput": sig["throughput"]})
        sig_rows.append({"key": g["name"], "name": g["name"], "role": "guest", "capacity": sig["capacity"],
                         "throughput": sig["throughput"]})
    out = {"schema": "jane-hegemon.fleet.status/v1", "ts": int(_now()), "boxes": rows, "guests": grows,
           "rebalance": share.rebalance(sig_rows),
           "quota": quota_rows(use_cache=True) if with_quota else [],
           "usd_h_total": round(sum(r["usd_h"] for r in rows), 3),
           "orphans": [i["id"] for i in rec["orphans"]]}
    for r in out["rebalance"]:
        log(f"starved {r['name']}: move {r['lanes']} lane(s) → "
            + (", ".join(f"{t['name']} +{t['lanes']}" for t in r["to"]) or "nowhere free")
            + (f"; add capacity for {r['add_lanes']} (fleet plan --lanes {r['add_lanes']})" if r["add_lanes"] else ""))
    state.write_json(status_path(), out)
    return out


# ---------------------------------------------------------------- lanes-stop

def cmd_lanes_stop(box_id=None, guest=None, lanes=None) -> dict:
    """Stop OUR lane processes (recorded pid / process group under ~/jane-lanes) on one own box or one guest
    box. Touches nothing else: no AWS call for a guest, no other process, no instance state."""
    if bool(box_id) == bool(guest):
        raise Refused("refused: lanes-stop needs exactly one of --box or --guest")
    if guest:
        g = config.guest(guest)
        if not g:
            raise Refused(f"refused: {guest} is not in the guest pool (config.GUEST_POOL / $FLEET_DIR/guests.json)")
        res = health.stop_our_lanes_guest(g, lanes)
        target = guest
    else:
        st = state.load()
        rec = st["boxes"].get(box_id)
        if not rec:
            raise Refused(f"refused: {box_id} is not in the state file")
        _, inst = guard.authorize("ssh-lanes-stop", rec["region"], box_id, st)
        ip = inst.get("PublicIpAddress")
        if not ip:
            raise Refused(f"refused: {box_id} has no public ip (not running)")
        res = health.stop_our_lanes(ip, box_id, lanes)
        target = box_id
    if res is None:
        log(f"lanes-stop {target}: script failed (ssh?)")
    else:
        log(f"lanes-stop {target}: " + ("; ".join(f"{r['lane']} {r['result']}" for r in res) or "no lanes"))
    return {"target": target, "results": res}


# ---------------------------------------------------------------- extend

def cmd_budget(campaign: str, max_usd: float, why: str = "") -> dict:
    """Record a campaign's spend cap (the figure `up` plans against and the console's Fleet view shows as the cap).
    It never starts or stops anything; `up` for this campaign still refuses a plan whose cost exceeds the cap."""
    if not campaign:
        raise Refused("refused: budget needs --campaign")
    if max_usd is None or max_usd <= 0:
        raise Refused("refused: --max-usd must be > 0")
    with state.locked() as s:
        c = s["campaigns"].get(campaign)
        if c is None:
            raise Refused(f"refused: no campaign {campaign!r} in the fleet state")
        old = c.get("max_usd")
        c["max_usd"] = float(max_usd)
        c.setdefault("budget_log", []).append({"ts": int(_now()), "from": old, "to": float(max_usd), "why": why[:200]})
    log(f"budget {campaign}: max_usd {old} -> {max_usd}" + (f" ({why})" if why else ""))
    return {"campaign": campaign, "max_usd": float(max_usd), "was": old}


def cmd_extend(hours: float, campaign=None, box_id=None, all_=False) -> dict:
    if not (campaign or box_id or all_):
        raise Refused("refused: extend needs --campaign, --box or --all")
    if hours <= 0:
        raise Refused("refused: --hours must be > 0")
    if hours > config.MAX_HOURS:
        log(f"note: capped at {config.MAX_HOURS} h (gpubox-autooff caps every value at 12 h)")
    hours = min(hours, config.MAX_HOURS)
    check_account()
    st, rec = _sync()
    results = []
    for b in state.active_boxes(st, campaign, box_id):
        if sweepcap.is_exempt_campaign(b.get("campaign")):
            # its shutoff-at IS the sweep cap (fleet/sweepcap.py): only `sweepcap rearm` moves it
            why = (f"skipped: {b['id']} is sweep-exempt campaign {b.get('campaign')}: its shutoff-at is the cap; "
                   "use `python3 -m fleet.sweepcap rearm`")
            if box_id:
                raise Refused(f"refused: {why[len('skipped: '):]}")
            log(f"extend {why}")
            results.append({"id": b["id"], "shutoff_at": b.get("shutoff_at"), "verified": False, "skipped": why})
            continue
        region, iid = b["region"], b["id"]
        epoch = int(_now() + hours * 3600)
        if epoch == b.get("shutoff_at"):
            epoch += 1
        permit = guard.authorize_extend_tag(region, iid, state.load(), epoch, _now())
        aws.run("ec2", "create-tags", ["--resources", iid, "--tags", f"Key={config.SHUTOFF_KEY},Value={epoch}"],
                region=region, permit=permit)
        with state.locked() as s:
            state.record_box(s, iid, shutoff_at=epoch)
            if b.get("campaign") in s["campaigns"]:
                s["campaigns"][b["campaign"]]["end"] = max(epoch, s["campaigns"][b["campaign"]].get("end", 0))
        res = {"id": iid, "shutoff_at": epoch, "verified": None}
        if b.get("state") == "running" and b.get("ip"):
            _, inst = guard.authorize("ssh-verify", region, iid, state.load())
            if (inst.get("MetadataOptions") or {}).get("InstanceMetadataTags") != "enabled":
                permit, _ = guard.authorize("modify-instance-metadata-options", region, iid, state.load())
                aws.run("ec2", "modify-instance-metadata-options",
                        ["--instance-id", iid, "--instance-metadata-tags", "enabled"], region=region, permit=permit)
            ao = {}
            for _ in range(4):
                ao = (health.probe(b["ip"], iid) or {}).get("autooff_parsed") or {}
                if ao.get("source") == "tag" and ao.get("deadline") == epoch:
                    break
                _sleep(10)
            res["verified"] = ao.get("source") == "tag" and ao.get("deadline") == epoch
            res["autooff"] = ao
            with state.locked() as s:
                state.record_box(s, iid, deadline=ao.get("deadline"), deadline_source=ao.get("source"))
        log(f"extend {iid}: shutoff-at {epoch}" + ("" if res["verified"] is None else
                                                   f", autooff verified={res['verified']}"))
        results.append(res)
    return {"results": results}


# ---------------------------------------------------------------- keep-tags
# Nov 28 17:40Z: setsk-1 auto-offed at its exowatt:shutoff-at while it held live bookings (the on-box gpubox-autooff
# reads only the tag and stays the dead-man switch). keep-tags moves the tag of every running jh-era2-* box ahead of its
# live bookings (cron every 5 min, plus `era2_box.py book` for its box); bookings alone drive it, no manual list. It
# never stops, starts or shortens anything: a booked box found stopped, a tag the 12 h cap cannot move far enough, an
# unreadable store or a failed extend is an alert (<FLEET_DIR>/tag-keeper.alert, exit 1).

def _hm(t) -> str:
    return time.strftime("%m-%d %H:%MZ", time.gmtime(t)) if t else "none"


def _iso(t) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def keep_tags_alert_path() -> str:
    return os.path.join(config.fleet_dir(), "tag-keeper.alert")


def read_bookings(stores: list[str], now: float) -> tuple[dict, list[str]]:
    """-> ({box id: [(booking id, expiry), ...]}, [unreadable-store alerts]). Live = expiry > now, not released, has a
    box. A booking id seen in several stores (they mirror each other) counts once, at its latest expiry."""
    seen: dict = {}
    problems = []
    for p in stores:
        try:
            with open(p) as f:
                d = json.load(f)
            rows = d.get("bookings") if isinstance(d, dict) else None
            if not isinstance(rows, list):
                raise ValueError("no bookings list")
        except (OSError, ValueError) as e:
            problems.append(f"booking store {p} unreadable: {type(e).__name__}: {e}")
            continue
        for b in rows:
            if not isinstance(b, dict):
                continue
            exp = b.get("expiry") or 0
            if not isinstance(exp, (int, float)) or exp <= now or b.get("released") or not b.get("box"):
                continue
            key = b.get("id") or (p, id(b))
            if key not in seen or exp > seen[key][1]:
                seen[key] = (b["box"], exp)
    out: dict = {}
    for key, (box, exp) in seen.items():
        out.setdefault(box, []).append((key, exp))
    return out, problems


def keep_tags_plan(boxes: list[dict], bookings: dict, now: float) -> list[dict]:
    """Pure. boxes: state records (id, name, state, shutoff_at); bookings: {box id: [(booking id, expiry), ...]}.
    -> rows {action: extend|alert, id, name, bookings, latest, shutoff_at, needed, hours, why}; boxes with no live
    booking or a tag already far enough ahead get no row."""
    rows = []
    for b in boxes:
        lst = bookings.get(b["id"])
        if not lst:
            continue
        latest = max(e for _, e in lst)
        so = b.get("shutoff_at") or 0
        row = {"id": b["id"], "name": b.get("name"), "bookings": [i for i, _ in lst], "latest": latest,
               "shutoff_at": so, "needed": None, "hours": 0.0}
        if b.get("state") != "running":
            rows.append({**row, "action": "alert", "why": f"booked but {b.get('state')}"})
            continue
        need = max(latest + config.KEEP_MARGIN_AFTER_EXPIRY_S, now + config.KEEP_MIN_AHEAD_S)
        row["needed"] = need
        if so >= need:
            continue
        target = max(latest + config.KEEP_TARGET_AFTER_EXPIRY_S, now + config.KEEP_MIN_H * 3600, need)
        hours = min(float(config.MAX_HOURS), (target - now) / 3600)
        if now + hours * 3600 <= so + 60:   # never shorten (the 12 h cap can land the target before the tag)
            rows.append({**row, "action": "alert", "why": f"shutoff {_hm(so)} < needed {_hm(need)} beyond the "
                                                          f"{config.MAX_HOURS} h cap (not shortened)"})
            continue
        why = f"shutoff {_hm(so)} < needed {_hm(need)}"
        if now + hours * 3600 < need:
            why += f" (capped at {config.MAX_HOURS} h)"
        rows.append({**row, "action": "extend", "hours": round(hours, 3), "why": why})
    return rows


def cmd_keep_tags(dry_run=False, box_id=None, stores=None, now=None) -> dict:
    t = _now() if now is None else now
    stores = config.booking_stores() if stores is None else list(stores)
    bookings, problems = read_bookings(stores, t)
    st, _ = _sync()
    boxes = [b for b in state.active_boxes(st, None, box_id)
             if str(b.get("campaign") or "").startswith(config.KEEP_TAGS_PREFIX)]
    rows = keep_tags_plan(boxes, bookings, t)
    alerts = [f"[{_iso(t)}] ALERT keep-tags: {p}" for p in problems]
    extended = []
    for r in rows:
        tag = f"{r['id']} ({r['name']})"
        ids = ",".join(str(i) for i in r["bookings"])
        if r["action"] == "alert":
            alerts.append(f"[{_iso(t)}] ALERT keep-tags: {tag} {r['why']} (bookings {ids})")
            continue
        if dry_run:
            log(f"{_iso(t)} keep-tags DRY: would extend {tag} by {r['hours']:.1f} h: {r['why']} (bookings {ids})")
            continue
        try:
            res = cmd_extend(r["hours"], box_id=r["id"])
            x = (res.get("results") or [{}])[0]
            if not x:
                raise Refused(f"refused: {r['id']} is not an active box here")
            new = x.get("shutoff_at")
            log(f"{_iso(t)} keep-tags: extended {tag} shutoff {_hm(r['shutoff_at'])} -> {_hm(new)} "
                f"(+{r['hours']:.1f} h; bookings {ids}, latest expiry {_hm(r['latest'])}; verified {x.get('verified')})")
            extended.append({**r, "new_shutoff_at": new, "verified": x.get("verified")})
            if x.get("verified") is False:
                alerts.append(f"[{_iso(t)}] ALERT keep-tags: {tag} extended to {_hm(new)} but the box's autooff "
                              "did not confirm the new deadline")
        except Exception as e:  # noqa: BLE001 - a failed extend must be loud, never silent
            alerts.append(f"[{_iso(t)}] ALERT keep-tags: FAILED to extend {tag}: {r['why']}: "
                          f"{type(e).__name__}: {e}")
    for line in alerts:
        log(line)
    ap = keep_tags_alert_path()
    if not dry_run:
        if alerts:
            with open(ap, "a") as f:
                f.write("\n".join(alerts) + "\n")
        elif not box_id and os.path.exists(ap) and t - os.path.getmtime(ap) > 3600:
            os.replace(ap, ap + ".old")   # an alert stays visible for at least 1 h after the last one
    n_ext = sum(1 for r in rows if r["action"] == "extend")
    log(f"{_iso(t)} keep-tags: {len(boxes)} era2 boxes, {sum(len(v) for v in bookings.values())} live bookings in "
        f"{len(stores) - len(problems)}/{len(stores)} stores, {n_ext} to extend, {len(alerts)} alerts"
        + (" (dry run)" if dry_run else ""))
    return {"boxes": len(boxes), "rows": rows, "extended": extended, "alerts": alerts, "dry_run": bool(dry_run)}


# ---------------------------------------------------------------- down / idle-sweep

def _spot_type(region, sir) -> str | None:
    if not sir:
        return None
    d = aws.run("ec2", "describe-spot-instance-requests", ["--spot-instance-request-ids", sir], region=region) or {}
    reqs = d.get("SpotInstanceRequests", [])
    return reqs[0].get("Type") if reqs else None


def take_down(b: dict, terminate=False, unreachable_ok=False, why="down") -> dict:
    """An idle-sweep stop (why idle-sweep*) of a sweep-exempt box re-reads the box's tags under the cap lock right
    before the stop: a box whose cap was re-armed since the caller's (possibly dry-run, minutes old) snapshot is kept.
    The lock is held through the stop call, so a rearm cannot interleave; the D18 tenant rule and every guard check
    below are unchanged. The result carries an EC2 receipt (a fresh describe after the stop), independent of ssh."""
    if str(why).startswith("idle-sweep"):
        _, inst = guard.authorize("down-check", b["region"], b["id"], state.load())
        if sweepcap.is_exempt_campaign(guard.tags(inst).get(config.POOL_KEY), b.get("campaign")):
            try:
                with sweepcap.caps_lock():
                    _, inst = guard.authorize("down-check", b["region"], b["id"], state.load())   # fresh, locked
                    t = guard.tags(inst)
                    dec = sweepcap.decide(t.get(config.POOL_KEY), b.get("campaign"), t, int(_now()))
                    if dec["action"] != "stop":
                        res = {"id": b["id"], "name": b.get("name"), "from": (inst.get("State") or {}).get("Name"),
                               "cap": dec["cap"], "cap_recheck": dec["why"],
                               "result": f"kept: re-checked right before the stop: {dec['why']} (re-armed since the "
                                         "sweep's snapshot)"}
                        log(f"{why} {b['id']}: {res['result']}")
                        return res
                    res = _take_down(b, inst, terminate, unreachable_ok, why)
                    res["cap_recheck"] = dec["why"]
            except sweepcap.LockBusy as e:
                res = {"id": b["id"], "name": b.get("name"), "result": f"deferred: {e} (the next sweep re-checks)"}
                log(f"{why} {b['id']}: {res['result']}")
                return res
            got = aws.paginate_instances(b["region"], [], [b["id"]])
            res["receipt"] = {"ec2_state": (got[0].get("State") or {}).get("Name") if got else None,
                              "at": int(_now())}
            return res
        return _take_down(b, inst, terminate, unreachable_ok, why)
    _, inst = guard.authorize("down-check", b["region"], b["id"], state.load())
    return _take_down(b, inst, terminate, unreachable_ok, why)


def _take_down(b: dict, inst: dict, terminate, unreachable_ok, why) -> dict:
    region, iid = b["region"], b["id"]
    stname = (inst.get("State") or {}).get("Name")
    res = {"id": iid, "name": b.get("name"), "from": stname}
    if stname == "running":
        ip = inst.get("PublicIpAddress")
        act = health.activity(health.probe(ip, iid) if ip else None, gpu=not config.is_cpu_type(b.get("type")))
        res["activity"] = act["why"]
        if act.get("tenant_active"):
            # D18: we never evict another tenant. Stop OUR lanes, leave the box running for them, record it;
            # the box still auto-offs at its exowatt:shutoff-at (gpubox-autooff).
            stopped = []
            if act.get("ours_active"):
                guard.authorize("ssh-lanes-stop", region, iid, state.load())
                stopped = health.stop_our_lanes(ip, iid)
            res["lanes_stopped"] = stopped
            n = "?" if stopped is None else sum(1 for r in stopped if r["result"].startswith(("stopped", "killed")))
            res["result"] = (f"deferred: another tenant is working ({act['tenant_why']}); stopped {n} of our lane "
                             "process(es) and left the box running for them (it auto-offs at its shutoff tag)")
            with state.locked() as s:
                state.record_box(s, iid, deferred={"ts": int(_now()), "why": act["tenant_why"],
                                                   "tenants": act["tenants"], "lanes_stopped": n})
            log(f"{why} {iid}: {res['result']}")
            return res
        if not act["reachable"] and not unreachable_ok:
            res["result"] = "refused: cannot verify the box is free (ssh failed); pass --unreachable-ok"
            log(f"{why} {iid}: {res['result']}")
            return res
    sir = inst.get("SpotInstanceRequestId")
    stype = b.get("spot_type") or _spot_type(region, sir)
    do_terminate = terminate or stype == "one-time"
    sent_at = int(_now())
    if stname in ("terminated", "shutting-down") or (stname in ("stopped", "stopping") and not do_terminate):
        res["result"] = f"already {stname}"
    elif do_terminate:
        if sir and stype == "persistent":
            # cancel first, or AWS relaunches the instance
            permit = guard.authorize_spot_cancel(region, iid, sir, state.load())
            aws.run("ec2", "cancel-spot-instance-requests", ["--spot-instance-request-ids", sir],
                    region=region, permit=permit)
            log(f"{why} {iid}: cancelled persistent spot request {sir}")
        permit, _ = guard.authorize("terminate-instances", region, iid, state.load())
        sent_at = int(_now())
        aws.run("ec2", "terminate-instances", ["--instance-ids", iid], region=region, permit=permit)
        log(f"{why} {iid}: terminate sent; waiting")
        _wait(region, iid, "instance-terminated")
        res["result"] = "terminated"
    else:
        permit, _ = guard.authorize("stop-instances", region, iid, state.load())
        sent_at = int(_now())
        aws.run("ec2", "stop-instances", ["--instance-ids", iid], region=region, permit=permit)
        log(f"{why} {iid}: stop sent; waiting")
        _wait(region, iid, "instance-stopped")
        res["result"] = "stopped"
    with state.locked() as s:
        rec = s["boxes"][iid]
        if res["result"] in ("terminated", "stopped"):
            if res["result"] == "terminated":
                rec.update(active=False, ended_at=int(_now()))
            _accrue(rec, sent_at)
            rec.update(state=res["result"], ready=False, idle_since=None, ip=None)
        res["usd"] = rec.get("usd")
        res["run_s"] = rec.get("run_s")
    log(f"{why} {iid}: {res['result']} (run {res.get('run_s')} s, est ${res.get('usd')})")
    return res


def cmd_down(box_id=None, campaign=None, all_=False, terminate=False, unreachable_ok=False) -> dict:
    if not (box_id or campaign or all_):
        raise Refused("refused: down needs --box, --campaign or --all")
    check_account()
    st, _ = _sync()
    targets = state.active_boxes(st, campaign, box_id)
    results = [take_down(b, terminate, unreachable_ok) for b in targets]
    live = inventory.controller_instances(states=["pending", "running", "stopping", "shutting-down"])
    return {"results": results, "controller_running": [{"id": i["id"], "name": i["name"], "state": i["state"]}
                                                       for i in live]}


def cmd_copy_ami(src_region: str, dst_region: str) -> dict:
    """Copy the account's own lab AMI (config.REGION_CFG[src]['ami']) to a region listed in config.AMI_COPY, the new
    image and its snapshot tagged like our boxes. Returns the new AMI id (pending: `aws ec2 wait image-available`)."""
    check_account()
    src = config.REGION_CFG.get(src_region, {}).get("ami")
    if not src:
        raise Refused(f"refused: no lab AMI configured for {src_region}")
    name = f"jh-lab-{src}-{dst_region}"
    tags = ",".join(f"{{Key={k},Value={v}}}" for k, v in (
        ("Name", name), ("owner", config.OWNER), ("exowatt:owner", config.OWNER_EMAIL),
        ("Project", "jane-hegemon"), (config.CONTROLLER_KEY, config.CONTROLLER)))
    args = ["--source-region", src_region, "--source-image-id", src, "--name", name,
            "--description", f"jane-hegemon lab AMI copy of {src} ({src_region})", "--client-token", name[:64],
            "--tag-specifications", f"ResourceType=image,Tags=[{tags}]", f"ResourceType=snapshot,Tags=[{tags}]"]
    permit = guard.authorize_copy_image(src_region, src, dst_region, args)
    out = aws.run("ec2", "copy-image", args, region=dst_region, permit=permit) or {}
    log(f"copy-ami {src} {src_region} -> {dst_region}: {out.get('ImageId')} (set REGION_CFG[{dst_region!r}]['ami'])")
    return {"source": src, "region": dst_region, "image_id": out.get("ImageId"), "name": name}


def cmd_idle_sweep(dry_run=False, campaign=None, prefix=None) -> dict:
    """campaign: only that campaign's boxes (scripts/fleet-tick.sh sweeps the MuJoCo CPU campaign even while a
    lineage runs: a CPU box is back in ~2 min, a GPU box needs its prepare + hydration). prefix: only campaigns whose
    name starts with it (the tick sweeps jh-era2-* worker boxes every 5 min while a lineage runs).
    Sweep-exempt campaigns (config.SWEEP_EXEMPT_CAMPAIGNS, fleet/sweepcap.py; overseer ruling 8): kept while now < the
    box's cap tag; stopped (busy or idle, ssh or not) once it passes or when the tag is missing, unparseable or more
    than 14 h ahead. Such rows carry cap_stop=True (a dry run still says "would stop (dry run)")."""
    st, rec = _sync()
    by_id = {i["id"]: i for i in rec["tagged"]}
    boxes = [b for b in state.active_boxes(st, campaign) if b.get("state") == "running"
             and (not prefix or str(b.get("campaign") or "").startswith(prefix))]
    probes = _probe_owned(boxes, by_id, st)
    now = int(_now())
    out = []
    for b in boxes:
        ti = by_id.get(b["id"]) or {}
        cap = sweepcap.decide(ti.get("campaign"), b.get("campaign"), ti.get("tags"), now)
        if cap["exempt"] and cap["action"] == "stop":
            row = {"id": b["id"], "name": b.get("name"), "activity": None, "idle_since": b.get("idle_since"),
                   "cap": cap["cap"], "cap_stop": True, "cap_why": cap["why"]}
            if dry_run:
                row["result"] = "would stop (dry run)"
            else:
                try:
                    td = take_down(b, unreachable_ok=True, why="idle-sweep-cap")
                    row["result"] = td.get("result")
                    row.update({k: td[k] for k in ("receipt", "cap_recheck") if k in td})
                except (aws.GuardError, aws.AwsError, sweepcap.CapRefused) as e:   # loud; other boxes still swept
                    row["result"] = f"ALERT cap stop failed: {type(e).__name__}: {e}"
            log(f"idle-sweep {b['id']} ({b.get('name')}): {cap['why']}: {row['result']}")
            out.append(row)
            continue
        if b["id"] not in probes:
            out.append({"id": b["id"], "result": "skipped: not verifiably ours or no ip"})
            continue
        p = probes[b["id"]]
        act = observe("own", b["id"], p, b.get("type", ""), cpu_per_lane=b.get("cpu_per_lane"))["activity"]
        uptime = (p or {}).get("uptime_s") or 0
        idle_since = None
        if act["idle"]:
            idle_since = b.get("idle_since") or now
        with state.locked() as s:
            state.record_box(s, b["id"], idle_since=idle_since)
        row = {"id": b["id"], "name": b.get("name"), "activity": act["why"], "idle_since": idle_since}
        if cap["exempt"]:
            row["cap"] = cap["cap"]
            row["result"] = f"{cap['why']} (sweep-exempt campaign {cap['campaign']})"
        elif act.get("tenant_active"):
            row["result"] = (f"busy: another tenant is working ({act['tenant_why']}); never stopped while they are "
                             "(it auto-offs at its shutoff tag)")
        elif not act["idle"]:
            row["result"] = "busy"
        elif now - idle_since < (im := config.idle_minutes(b.get("campaign"))) * 60 or uptime < im * 60:
            row["result"] = f"idle {round((now - idle_since) / 60)} min (< {im})"
        elif dry_run:
            row["result"] = "would stop (dry run)"
        else:
            row["result"] = take_down(b, why="idle-sweep").get("result")
        log(f"idle-sweep {b['id']} ({b.get('name')}): {row['result']}")
        out.append(row)
    return {"results": out}
