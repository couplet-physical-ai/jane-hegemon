"""Read-only inventory: every GPU instance in the allowed regions, and the controller's own set."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import aws, config, guard


def type_filter() -> str:
    return "Name=instance-type,Values=" + ",".join(config.GPU_TYPE_PATTERNS)


def state_filter(states=None) -> str:
    return "Name=instance-state-name,Values=" + ",".join(states or config.LIVE_STATES)


def vcpus(inst: dict) -> int:
    cpu = inst.get("CpuOptions") or {}
    if cpu.get("CoreCount"):
        return int(cpu["CoreCount"]) * int(cpu.get("ThreadsPerCore", 1))
    return config.type_info(inst.get("InstanceType", ""))[0]


def normalize(inst: dict, region: str) -> dict:
    t = guard.tags(inst)
    return {
        "id": inst["InstanceId"],
        "name": t.get("Name", ""),
        "region": region,
        "az": (inst.get("Placement") or {}).get("AvailabilityZone", ""),
        "type": inst.get("InstanceType", ""),
        "state": (inst.get("State") or {}).get("Name", ""),
        "lifecycle": "spot" if inst.get("InstanceLifecycle") == "spot" else "on-demand",
        "owner": t.get("owner") or t.get("exowatt:owner") or "",
        "launched": inst.get("LaunchTime", ""),
        "vcpu": vcpus(inst),
        "ip": inst.get("PublicIpAddress"),
        "spot_request_id": inst.get("SpotInstanceRequestId"),
        "imds_tags": (inst.get("MetadataOptions") or {}).get("InstanceMetadataTags"),
        "shutoff_at": t.get(config.SHUTOFF_KEY),
        "campaign": t.get(config.POOL_KEY),
        "controller": t.get(config.CONTROLLER_KEY),
        "tags": t,
        "raw": inst,
    }


def _scan(region: str, filters: list[str]) -> list[dict]:
    return [normalize(i, region) for i in aws.paginate_instances(region, filters)]


def gpu_instances(regions=None, states=None) -> list[dict]:
    regions = regions or config.REGIONS
    filters = [type_filter(), state_filter(states)]
    with ThreadPoolExecutor(max_workers=len(regions)) as ex:
        parts = list(ex.map(lambda r: _scan(r, filters), regions))
    return [i for p in parts for i in p]


def std_instances(regions=None) -> list[dict]:
    """Running/pending Standard-family instances (anyone's; read-only), for the STD quota usage. EC2 has no
    family filter, so this describes the region's running set and keeps instance_class == STD."""
    regions = regions or config.REGIONS
    filters = [state_filter(list(config.RUNNING_STATES))]
    with ThreadPoolExecutor(max_workers=len(regions)) as ex:
        parts = list(ex.map(lambda r: _scan(r, filters), regions))
    return [i for p in parts for i in p if config.instance_class(i["type"]) == "STD"]


def controller_instances(regions=None, states=None) -> list[dict]:
    """Everything tagged exowatt:controller=jane-hegemon (any type), live states by default."""
    regions = regions or config.REGIONS
    filters = [f"Name=tag:{config.CONTROLLER_KEY},Values={config.CONTROLLER}", state_filter(states)]
    with ThreadPoolExecutor(max_workers=len(regions)) as ex:
        parts = list(ex.map(lambda r: _scan(r, filters), regions))
    return [i for p in parts for i in p]


def audit_rows(instances: list[dict], st: dict) -> list[dict]:
    rows = []
    for i in instances:
        ok, why = guard.may_touch(i["raw"], st)
        rows.append({k: i[k] for k in ("name", "id", "region", "type", "state", "lifecycle", "owner",
                                       "launched")} | {"may_touch": ok, "why": why})
    return sorted(rows, key=lambda r: (r["region"], r["state"], r["name"]))
