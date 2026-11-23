#!/usr/bin/env python3
"""Spare-GPU sweep (D102): every enabled region x every GPU quota family, on-demand and spot. READ-ONLY BY
CONSTRUCTION: the only AWS calls are `aws <svc> <verb>` with <verb> in READ_VERBS (describe-*/get-*/list-*), checked
in `call()` before anything runs; no boto3, no import of fleet.ops / fleet.aws mutating paths. Never requests quota.

    python3 scripts/quota_sweep.py [--json] [--md PATH] [--regions r1,r2] [--no-sagemaker]

Per region and family: quota (Service Quotas, vCPU), used = max(described running/pending vCPU, CloudWatch AWS/Usage
ResourceCount), who uses it (ours = exowatt:controller=jane-hegemon, by campaign; others = counted, never named),
headroom = quota - used - margin (32 in us-east-1 G on-demand: the fleet's margin; D102 point 5 releases it to one
jh-era2-final box), Isaac-capable RTX types offered per region (g7, g7e, g6e, g6, g5, g4dn) and whether a lab AMI
exists there.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

PROFILE = os.environ.get("AWS_PROFILE", "exowatt-sso")
READ_VERBS = ("describe-", "get-", "list-")
# Mutating verbs that share a read prefix: refused explicitly.
FORBIDDEN = ("request-service-quota-increase", "get-spot-placement-scores-and-launch")

# (family, market) -> Service Quotas code (EC2, vCPU)
CODES = {
    ("G", "on-demand"): "L-DB2E81BA",   # Running On-Demand G and VT instances
    ("G", "spot"): "L-3819A6DF",        # All G and VT Spot Instance Requests
    ("P", "on-demand"): "L-417A185B",   # Running On-Demand P instances
    ("P", "spot"): "L-7212CCBC",        # All P Spot Instance Requests
    ("DL", "on-demand"): "L-6E869C2A",  # Running On-Demand DL instances
    ("DL", "spot"): "L-85EED4F7",       # All DL Spot Instance Requests
    ("F", "on-demand"): "L-74FC7D96",   # Running On-Demand F instances
    ("F", "spot"): "L-88CF9481",        # All F Spot Instance Requests
    ("X", "on-demand"): "L-7295265B",   # Running On-Demand X instances
    ("X", "spot"): "L-E3A00192",        # All X Spot Instance Requests
}
CW = {"G": "G", "P": "P", "DL": "DL", "F": "F", "X": "X"}
MARGIN = {("us-east-1", "G", "on-demand"): 32}
ISAAC_FAMILIES = ("g7", "g7e", "g6e", "g6", "g5", "g4dn")
ISAAC_SIZES = ("2xlarge", "4xlarge", "8xlarge", "12xlarge", "16xlarge")
LAB_AMI_NAMES = ("openyam-render-*", "jh-lab-ami-*")
OURS = {"exowatt:controller": "jane-hegemon"}


class Refused(Exception):
    pass


def call(svc: str, verb: str, args: list[str], region: str, timeout: int = 60):
    if not verb.startswith(READ_VERBS) or verb in FORBIDDEN:
        raise Refused(f"quota_sweep is read-only: refused aws {svc} {verb}")
    argv = ["timeout", str(timeout), "aws", svc, verb, *args, "--region", region, "--profile", PROFILE,
            "--output", "json", "--no-cli-pager"]
    p = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env={**os.environ, "AWS_PAGER": ""})
    if p.returncode != 0:
        return None
    return json.loads(p.stdout or "{}")


def family_of(itype: str) -> str | None:
    f = itype.split(".")[0]
    if f.startswith("dl"):
        return "DL"
    if f.startswith(("g", "vt")):
        return "G"
    if f.startswith("p"):
        return "P"
    if f.startswith("f"):
        return "F"
    if f.startswith("x"):
        return "X"
    return None


def regions() -> list[str]:
    d = call("ec2", "describe-regions", ["--filters", "Name=opt-in-status,Values=opt-in-not-required,opted-in"],
             "us-east-1") or {}
    return sorted(r["RegionName"] for r in d.get("Regions", []))


def quotas(region: str) -> dict:
    out = {}
    for k, code in CODES.items():
        d = call("service-quotas", "get-service-quota", ["--service-code", "ec2", "--quota-code", code], region)
        out[k] = None if d is None else float(d.get("Quota", {}).get("Value", 0))
    return out


def instances(region: str) -> list[dict]:
    d = call("ec2", "describe-instances", ["--filters", "Name=instance-state-name,Values=pending,running"],
             region, timeout=90) or {}
    out = []
    for res in d.get("Reservations", []):
        for i in res.get("Instances", []):
            fam = family_of(i["InstanceType"])
            if not fam:
                continue
            tags = {t["Key"]: t["Value"] for t in i.get("Tags", [])}
            cpu = i.get("CpuOptions", {})
            out.append({"type": i["InstanceType"], "family": fam,
                        "market": "spot" if i.get("InstanceLifecycle") == "spot" else "on-demand",
                        "vcpu": cpu.get("CoreCount", 0) * cpu.get("ThreadsPerCore", 1),
                        "ours": all(tags.get(k) == v for k, v in OURS.items()),
                        "campaign": tags.get("exowatt:lane-pool") if all(tags.get(k) == v for k, v in OURS.items())
                        else None})
    return out


def cloudwatch(region: str) -> dict:
    end = dt.datetime.now(dt.timezone.utc)
    start = end - dt.timedelta(minutes=20)
    qs, ids = [], {}
    for fam in CW:
        for mkt, sfx in (("on-demand", "OnDemand"), ("spot", "Spot")):
            qid = f"{fam.lower()}_{'od' if mkt == 'on-demand' else 'sp'}"
            ids[qid] = (fam, mkt)
            qs.append({"Id": qid, "ReturnData": True, "MetricStat": {"Period": 300, "Stat": "Maximum", "Metric": {
                "Namespace": "AWS/Usage", "MetricName": "ResourceCount", "Dimensions": [
                    {"Name": "Service", "Value": "EC2"}, {"Name": "Type", "Value": "Resource"},
                    {"Name": "Resource", "Value": "vCPU"}, {"Name": "Class", "Value": f"{CW[fam]}/{sfx}"}]}}})
    d = call("cloudwatch", "get-metric-data", ["--metric-data-queries", json.dumps(qs),
             "--start-time", start.strftime("%Y-%m-%dT%H:%M:%SZ"), "--end-time", end.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "--scan-by", "TimestampDescending"], region) or {}
    return {ids[r["Id"]]: float(r["Values"][0]) for r in d.get("MetricDataResults", []) if r.get("Values")}


def offerings(region: str) -> dict:
    types = [f"{f}.{s}" for f in ISAAC_FAMILIES for s in ISAAC_SIZES]
    d = call("ec2", "describe-instance-type-offerings", ["--location-type", "availability-zone", "--filters",
             f"Name=instance-type,Values={','.join(types)}"], region) or {}
    out: dict[str, list[str]] = {}
    for o in d.get("InstanceTypeOfferings", []):
        out.setdefault(o["InstanceType"], []).append(o["Location"])
    return {k: sorted(v) for k, v in sorted(out.items())}


def lab_ami(region: str) -> list[str]:
    d = call("ec2", "describe-images", ["--owners", "self", "--filters",
             f"Name=name,Values={','.join(LAB_AMI_NAMES)}"], region) or {}
    return sorted(f"{i['ImageId']}({i.get('State')})" for i in d.get("Images", []))


def sagemaker(region: str) -> list[str]:
    d = call("service-quotas", "list-service-quotas", ["--service-code", "sagemaker"], region, timeout=120) or {}
    out = []
    for q in d.get("Quotas", []):
        n = q.get("QuotaName", "")
        if (" ml.g" in n or " ml.p" in n) and ("training" in n or "processing" in n) and q.get("Value", 0) > 0:
            out.append(f"{n.split(' for ')[0].replace(' job usage', '')}: {int(q['Value'])}")
    return out


def sweep_region(region: str, with_sm: bool = True) -> dict:
    q, inst, cw = quotas(region), instances(region), cloudwatch(region)
    rows = []
    for (fam, mkt) in CODES:
        quota = q.get((fam, mkt))
        mine = [i for i in inst if i["family"] == fam and i["market"] == mkt]
        desc = sum(i["vcpu"] for i in mine)
        ours = {}
        for i in mine:
            if i["ours"]:
                ours[i["campaign"] or "?"] = ours.get(i["campaign"] or "?", 0) + i["vcpu"]
        others = sum(i["vcpu"] for i in mine if not i["ours"])
        c = cw.get((fam, mkt))
        used = max(desc, c or 0)
        margin = MARGIN.get((region, fam, mkt), 0)
        head = None if quota is None else max(0, int(quota - used - margin))
        rows.append({"region": region, "family": fam, "market": mkt, "quota": quota, "used": int(used),
                     "used_described": desc, "used_cloudwatch": None if c is None else int(c),
                     "ours": ours, "others_vcpu": others,
                     "others_n": sum(1 for i in mine if not i["ours"]), "margin": margin, "headroom": head})
    nonzero = any((r["quota"] or 0) > 0 for r in rows)
    out = {"region": region, "rows": rows}
    if nonzero:
        out["offerings"] = offerings(region)
        out["lab_ami"] = lab_ami(region)
    if with_sm:
        out["sagemaker"] = sagemaker(region)
    return out


def fits(head: int) -> list[str]:
    """Isaac-capable 1-GPU sizes that fit `head` vCPU (8/16/32)."""
    return [s for s, v in (("8xlarge", 32), ("4xlarge", 16), ("2xlarge", 8)) if head >= v]


def render_md(res: list[dict]) -> str:
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    lines = [f"# Spare GPU sweep (D102, read-only; {ts})", "",
             "vCPU. used = max(described running/pending, CloudWatch AWS/Usage). ours = exowatt:controller=jane-hegemon "
             "(by campaign); others = any other instance (count only). headroom = quota - used - margin (us-east-1 G "
             "on-demand margin 32 = the D102 jh-era2-final box). Rows with quota 0 and no usage are omitted.",
             "Quota codes: " + ", ".join(f"{f} {m} {c}" for (f, m), c in CODES.items()), "",
             "| region | family | market | quota | used (desc/CW) | ours by campaign | others (n, vCPU) | margin | headroom |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in res:
        for row in r["rows"]:
            if not (row["quota"] or row["used"]):
                continue
            ours = ", ".join(f"{k} {v}" for k, v in sorted(row["ours"].items())) or "-"
            lines.append(f"| {row['region']} | {row['family']} | {row['market']} | "
                         f"{'?' if row['quota'] is None else int(row['quota'])} | {row['used']} "
                         f"({row['used_described']}/{row['used_cloudwatch']}) | {ours} | "
                         f"{row['others_n']}, {row['others_vcpu']} | {row['margin']} | **{row['headroom']}** |")
    zero = [r["region"] for r in res if not any((x["quota"] or 0) > 0 for x in r["rows"])]
    lines += ["", f"Regions with zero quota in every GPU family: {', '.join(zero) or '-'}", "",
              "## Isaac-capable types and lab AMI per region with any GPU quota", ""]
    for r in res:
        if "offerings" not in r:
            continue
        offs = ", ".join(f"{t} ({len(az)} AZ)" for t, az in r["offerings"].items()) or "none"
        lines.append(f"- **{r['region']}**: lab AMI {', '.join(r['lab_ami']) or 'none'}; offered: {offs}")
    sm = [(r["region"], r["sagemaker"]) for r in res if r.get("sagemaker")]
    if sm:
        lines += ["", "## SageMaker GPU quotas (information only; not used)", ""]
        lines += [f"- {reg}: " + "; ".join(v) for reg, v in sm]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--md")
    ap.add_argument("--regions")
    ap.add_argument("--no-sagemaker", action="store_true")
    a = ap.parse_args(argv)
    regs = a.regions.split(",") if a.regions else regions()
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda r: sweep_region(r, not a.no_sagemaker), regs))
    md = render_md(res)
    if a.md:
        with open(a.md, "w") as f:
            f.write(md)
    print(json.dumps(res, indent=1) if a.json else md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
