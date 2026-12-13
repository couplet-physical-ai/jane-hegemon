"""Ownership gate. Every mutating AWS call (and every mutating ssh command) goes through here.

A box may be touched only if ALL hold, re-checked against a fresh describe right before each call:
  1. not on the hard deny-list (names, devboxes pool tags, ASG members, owner other than operator) and not a
     guest-pool box (config.guest_pool: we may run lanes there, never mutate the instance);
  2. tagged exowatt:controller=jane-hegemon;
  3. recorded (active) in the controller's state file, same region;
  4. its exowatt:lane-pool tag equals the campaign recorded for it.
"""
from __future__ import annotations

import fnmatch
import json
import time

from . import aws, config, cpu


def tags(inst: dict) -> dict:
    return {t["Key"]: t.get("Value", "") for t in inst.get("Tags", []) or []}


def region_of(inst: dict) -> str:
    az = (inst.get("Placement") or {}).get("AvailabilityZone", "")
    return az[:-1] if az else ""


def name_denied(name: str) -> str | None:
    for g in config.DENY_NAME_GLOBS:
        if name and fnmatch.fnmatch(name, g):
            return f"deny-list name {g}"
    return None


def guest_reason(inst: dict) -> str | None:
    """Guest-pool boxes run our lanes as a non-mutating guest: never started, stopped, terminated or re-tagged."""
    name, iid = tags(inst).get("Name", ""), inst.get("InstanceId")
    for g in config.guest_pool():
        if (name and g["name"] == name) or (iid and g.get("id") == iid):
            return f"guest box {g['name']} (never mutated; only our lane processes on it are managed)"
    return None


def deny_reason(inst: dict) -> str | None:
    t = tags(inst)
    r = guest_reason(inst) or name_denied(t.get("Name", ""))
    if r:
        return r
    for k in config.DENY_TAG_KEYS:
        if k in t:
            return f"deny-list tag {k}"
    for k, v in config.DENY_TAG_VALUES.items():
        if t.get(k) == v:
            return f"deny-list tag {k}={v}"
    owner = t.get("owner")
    if owner not in (config.OWNER, config.OWNER_EMAIL):
        return f"owner={owner or '(none)'} is not {config.OWNER}"
    xo = t.get("exowatt:owner")
    if xo is not None and xo not in (config.OWNER, config.OWNER_EMAIL):
        return f"exowatt:owner={xo} is not {config.OWNER_EMAIL}"
    return None


def may_touch(inst: dict, st: dict) -> tuple[bool, str]:
    d = deny_reason(inst)
    if d:
        return False, d
    t = tags(inst)
    if t.get(config.CONTROLLER_KEY) != config.CONTROLLER:
        return False, "no exowatt:controller=jane-hegemon tag"
    rec = st.get("boxes", {}).get(inst.get("InstanceId", ""))
    if not rec or not rec.get("active", True):
        return False, "controller tag but not in the state file (orphan)"
    if rec.get("region") and region_of(inst) and rec["region"] != region_of(inst):
        return False, "region differs from the state file"
    pool = t.get(config.POOL_KEY)
    if not pool or pool != rec.get("campaign"):
        return False, f"lane-pool tag {pool!r} != state campaign {rec.get('campaign')!r}"
    return True, f"controller-owned, campaign {pool}"


def _fresh(region: str, inst_id: str) -> dict:
    for attempt in range(6):   # a just-launched id can be NotFound for a few seconds
        try:
            found = aws.paginate_instances(region, [], [inst_id])
            break
        except aws.AwsError as e:
            if "NotFound" not in e.code or attempt == 5:
                raise
            aws._sleep(5)
    if len(found) != 1 or found[0].get("InstanceId") != inst_id:
        raise aws.GuardError(f"refused: {inst_id} not found in {region}")
    return found[0]


def authorize(op: str, region: str, inst_id: str, st: dict) -> tuple[aws.Permit, dict]:
    """Fresh describe + checks, then a permit for exactly (op, region, inst_id)."""
    inst = _fresh(region, inst_id)
    ok, why = may_touch(inst, st)
    if not ok:
        raise aws.GuardError(f"refused {op} on {inst_id}: {why}")
    return aws.Permit(aws.Permit._KEY, op, region, frozenset({inst_id}), why), inst


def authorize_extend_tag(region: str, inst_id: str, st: dict, new_epoch: int,
                         now: float | None = None) -> aws.Permit:
    if not valid_shutoff(new_epoch, now):
        raise aws.GuardError(f"refused: shutoff {new_epoch} is not within now..now+{config.MAX_HOURS}h")
    permit, _ = authorize("create-tags", region, inst_id, st)
    return permit


def authorize_spot_cancel(region: str, inst_id: str, sir_id: str, st: dict) -> aws.Permit:
    _, inst = authorize("cancel-spot-instance-requests", region, inst_id, st)
    rec = st["boxes"][inst_id]
    if rec.get("spot_request_id") != sir_id or inst.get("SpotInstanceRequestId") != sir_id:
        raise aws.GuardError(f"refused: {sir_id} is not the recorded spot request of {inst_id}")
    data = aws.run("ec2", "describe-spot-instance-requests", ["--spot-instance-request-ids", sir_id],
                   region=region) or {}
    reqs = data.get("SpotInstanceRequests", [])
    if len(reqs) != 1 or reqs[0].get("InstanceId") not in (inst_id, None):
        raise aws.GuardError(f"refused: {sir_id} does not belong to {inst_id}")
    return aws.Permit(aws.Permit._KEY, "cancel-spot-instance-requests", region, frozenset({sir_id}),
                      f"spot request of {inst_id}")


def valid_shutoff(epoch: int, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return now < epoch <= now + config.MAX_HOURS * 3600 + 60


def authorize_copy_image(src_region: str, src_ami: str, dst_region: str, args: list[str]) -> aws.Permit:
    """`copy-image` of the account's own lab AMI only: the configured AMI of `src_region`, to a destination listed in
    config.AMI_COPY, with the controller/owner tags on the new image and its snapshot."""
    if dst_region not in config.AMI_COPY.get(src_region, ()):
        raise aws.GuardError(f"refused: no lab AMI copy {src_region} -> {dst_region} in config.AMI_COPY")
    if src_ami != config.REGION_CFG.get(src_region, {}).get("ami"):
        raise aws.GuardError(f"refused: {src_ami} is not the {src_region} lab AMI")
    imgs = (aws.run("ec2", "describe-images", ["--image-ids", src_ami], region=src_region) or {}).get("Images") or []
    if not imgs or imgs[0].get("OwnerId") != config.ACCOUNT_ID or imgs[0].get("State") != "available":
        raise aws.GuardError(f"refused: {src_ami} is not an available image owned by {config.ACCOUNT_ID}")
    joined = " ".join(args)
    for need in (f"Key={config.CONTROLLER_KEY},Value={config.CONTROLLER}", f"Key=owner,Value={config.OWNER}",
                 "ResourceType=image", "ResourceType=snapshot"):
        if need not in joined:
            raise aws.GuardError(f"refused: copy-image without {need} in its tag specifications")
    return aws.Permit(aws.Permit._KEY, "copy-image", dst_region, frozenset({src_ami}),
                      f"copy lab AMI {src_ami} {src_region} -> {dst_region}")


def authorize_launch(region: str, request: dict) -> aws.Permit:
    """A launch is allowed only with our AMI, our tags, IMDS tags on and a ≤12 h epoch shutoff."""
    cfg = config.REGION_CFG.get(region, {})
    if "ami" not in cfg:
        raise aws.GuardError(f"refused: no launch config for {region}")
    if config.is_cpu_type(request.get("InstanceType")):
        # CPU box: the Ubuntu AMI this process resolved from the public SSM parameter, and the autooff guard
        # in its user-data (without it nothing on the box honours exowatt:shutoff-at).
        ami = cpu.resolved_ami(region, config.cpu_arch(request.get("InstanceType")))
        if not ami or request.get("ImageId") != ami:
            raise aws.GuardError(f"refused: AMI {request.get('ImageId')} is not the resolved {region} Ubuntu AMI")
        if cpu.AUTOOFF_TIMER not in (request.get("UserData") or ""):
            raise aws.GuardError("refused: CPU launch without the jh-autooff user-data")
    elif request.get("ImageId") != cfg["ami"]:
        raise aws.GuardError(f"refused: AMI {request.get('ImageId')} is not the {region} lab AMI")
    if not request.get("ClientToken"):
        raise aws.GuardError("refused: launch without ClientToken")
    md = request.get("MetadataOptions", {})
    if md.get("InstanceMetadataTags") != "enabled" or md.get("HttpTokens") != "required":
        raise aws.GuardError("refused: launch without IMDSv2 + InstanceMetadataTags=enabled")
    specs = {s["ResourceType"]: {t["Key"]: t["Value"] for t in s["Tags"]}
             for s in request.get("TagSpecifications", [])}
    it = specs.get("instance", {})
    need = {config.CONTROLLER_KEY: config.CONTROLLER, "owner": config.OWNER,
            "exowatt:owner": config.OWNER_EMAIL}
    for k, v in need.items():
        if it.get(k) != v:
            raise aws.GuardError(f"refused: launch tag {k} must be {v}")
    if not it.get(config.POOL_KEY) or not it.get("Name") or not it.get(config.TOKEN_KEY):
        raise aws.GuardError("refused: launch needs Name, lane-pool and launch-token tags")
    if name_denied(it["Name"]):
        raise aws.GuardError(f"refused: name {it['Name']} is on the deny-list")
    why = config.region_refusal(region, it.get(config.POOL_KEY))
    if why:
        raise aws.GuardError(f"refused: {why}")
    if any(g["name"] == it["Name"] for g in config.guest_pool()):
        raise aws.GuardError(f"refused: name {it['Name']} is a guest-pool box")
    try:
        epoch = int(it.get(config.SHUTOFF_KEY, ""))
    except ValueError:
        raise aws.GuardError("refused: exowatt:shutoff-at must be a Unix epoch") from None
    if not valid_shutoff(epoch):
        raise aws.GuardError("refused: exowatt:shutoff-at must be within now+12h")
    if it.get(config.POOL_KEY) in config.SWEEP_EXEMPT_CAMPAIGNS and it.get(config.SWEEP_CAP_KEY) != str(epoch):
        # a sweep-exempt campaign's box launches only with its cap tag, and shutoff-at IS the cap (fleet/sweepcap.py)
        raise aws.GuardError(f"refused: a {it.get(config.POOL_KEY)} launch needs {config.SWEEP_CAP_KEY} == "
                             f"{config.SHUTOFF_KEY} ({it.get(config.SWEEP_CAP_KEY)!r} != {epoch})")
    if "volume" not in specs:
        raise aws.GuardError("refused: launch without volume tags")
    if (request.get("InstanceMarketOptions") or {}).get("MarketType") == "spot" \
            and "spot-instances-request" not in specs:
        raise aws.GuardError("refused: spot launch without spot-instances-request tags")
    return aws.Permit(aws.Permit._KEY, "run-instances", region, frozenset({"new"}),
                      f"launch {it['Name']} ({json.dumps(it.get(config.POOL_KEY))})")
