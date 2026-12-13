"""`python -m fleet <cmd>` — see fleet/README.md."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from . import aws, config, ops, state

EXIT_OK, EXIT_ERR, EXIT_REFUSED, EXIT_AUTH = 0, 1, 2, 3


def _utc(epoch) -> str:
    if not epoch:
        return "-"
    return dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc).strftime("%m-%d %H:%MZ")


def table(rows: list[list], header: list[str]) -> str:
    rows = [[("-" if c is None else str(c)) for c in r] for r in rows]
    w = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(header)]
    line = lambda r: "  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip()  # noqa: E731
    return "\n".join([line(header), line(["-" * x for x in w])] + [line(r) for r in rows])


def show_audit(d):
    print(table([[r["name"], r["id"], r["region"], r["type"], r["state"], r["lifecycle"], r["owner"],
                  (r["launched"] or "")[:16], ("yes" if r["may_touch"] else "no") + f" ({r['why']})"]
                 for r in d["rows"]],
                ["name", "id", "region", "type", "state", "lifecycle", "owner", "launched",
                 "controller may touch"]))
    c = d["counts"]
    print(f"\n{c['total']} GPU instances, {c['running']} running, controller may touch {c['may_touch']}; "
          f"controller-tagged running/pending: {len(d['controller_running'])}"
          + (" (" + ", ".join(r["id"] for r in d["controller_running"]) + ")" if d["controller_running"] else ""))


def show_quota(rows):
    print(table([[r["region"], r["class"], r["market"], r["quota"] if r["quota"] is None else int(r["quota"]),
                  r["used_described"], r["used_cloudwatch"], r["margin"], r["headroom"],
                  "OVER LIMIT" if r["over_limit"] else ""] for r in rows],
                ["region", "class", "market", "quota", "used(desc)", "used(cw)", "margin", "headroom", ""]))


def show_plan(p):
    rows = []
    for i in p["items"]:
        rows.append([i["action"], i.get("id") or (i.get("name") if i["action"] == "guest" else "new"), i["region"], i["type"], i["market"]
                     + (f"/{i['spot_type']}" if i.get("spot_type") else ""), ",".join(a or "-" for a in i.get("azs", [])),
                     i.get("vcpu"), i.get("lanes"), i.get("usd_h"), i.get("why", "")])
    print(table(rows, ["action", "box", "region", "type", "market", "AZ ladder", "vCPU", "lanes", "$/h", "note"]))
    print(f"\nlanes wanted {p['lanes_wanted']}, existing {p['lanes_existing']}, planned {p['lanes_planned']}, "
          f"shortfall {p['shortfall']}")
    print(f"compute ${p['usd_h_total']}/h (+ root EBS ${p['ebs_usd_h_per_box']}/h per box) "
          f"→ ~${p['est_usd']} compute for {p['hours']} h")
    ch = [f"{k}: {v}→{p['headroom_after'].get(k)}" for k, v in p["headroom_before"].items()
          if v != p["headroom_after"].get(k) or v > 0]
    print("headroom (vCPU, before→after): " + "; ".join(ch))


def _cap(c):
    return "-" if not c else f"{c['lanes_ours']}/{c['lanes_fit']} ({c['limit']})"


def _thr(t):
    if not t or t.get("units_per_h") is None:
        return "-" if not t else f"warming {round((t.get('window_s') or 0) / 60)}m"
    return (f"{t['units_per_h']}/h" + (f" x{t['ratio']}" if t.get("ratio") is not None else "")
            + (" STARVED" if t.get("starved") else ""))


def show_status(d):
    print(table([[b["name"], b["id"], b["region"], b["type"], b["lifecycle"], b["state"], b["ip"], b["campaign"],
                  _cap(b.get("capacity")), " ".join(f"{g['util']}%/{g['mem_used']}of{g['mem_total']}MB" for g in b["gpu"]) or "-",
                  ",".join(b.get("tenants") or []) or "-", _thr(b.get("throughput")),
                  _utc(b["deadline"]) + f" ({b['deadline_source']})", b["usd_h"], "yes" if b["ready"] else "no"]
                 for b in d["boxes"]],
                ["name", "id", "region", "type", "lifecycle", "state", "ip", "campaign", "lanes ours/fit",
                 "gpu util/mem", "co-tenants", "throughput", "deadline (source)", "$/h", "ready"]))
    if d.get("guests"):
        print("\nguest pool (shared boxes we never mutate):")
        print(table([[g["name"], g["host"], "yes" if g["reachable"] else "no", _cap(g.get("capacity")),
                      ",".join(g.get("tenants") or []) or "-", _thr(g.get("throughput"))] for g in d["guests"]],
                    ["guest", "host", "reachable", "lanes ours/fit", "co-tenants", "throughput"]))
    for r in d.get("rebalance") or []:
        print(f"rebalance: {r['name']} starved → move {r['lanes']} lane(s) to "
              + (", ".join(f"{t['name']} +{t['lanes']}" for t in r["to"]) or "-")
              + (f"; add capacity for {r['add_lanes']} lane(s)" if r["add_lanes"] else "") + f" ({r['why']})")
    print(f"\nusd_h_total {d['usd_h_total']}; orphans (tagged, not in state, never touched): "
          f"{', '.join(d['orphans']) or 'none'}; wrote {ops.status_path()}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="fleet", description="jane-hegemon GPU fleet controller")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("audit", help="every GPU instance + whether the controller may touch it")
    a.add_argument("--json", action="store_true")

    q = sub.add_parser("quota", help="quota, live usage and headroom per region/class/market")
    q.add_argument("--json", action="store_true")

    def planargs(p):
        p.add_argument("--lanes", type=int, required=True)
        p.add_argument("--hours", type=float, required=True)
        p.add_argument("--region", action="append", choices=config.LAUNCH_REGIONS + list(config.CAMPAIGN_REGIONS),
                       help="restrict the ladder to these regions (repeatable, keeps order)")
        p.add_argument("--type", action="append", dest="types", help="restrict the type ladder (repeatable)")
        p.add_argument("--on-demand-ok", action="store_true", help="add on-demand rungs after spot")
        p.add_argument("--od-max-usd-h", type=float, default=None,
                       help="optional (unused since D101, no budget): with --on-demand-ok, the campaign's on-demand "
                            "boxes (running ones included) cost at most this $/h at list price")
        p.add_argument("--od-region", action="append", dest="od_regions", choices=config.LAUNCH_REGIONS + list(config.CAMPAIGN_REGIONS),
                       help="with --on-demand-ok: on-demand only in these regions (repeatable), cheapest per lane "
                            "first (D64 on-demand fill)")
        p.add_argument("--spot-type", choices=["persistent", "one-time"], default="persistent",
                       help="persistent (stop on interruption; default) or one-time (terminate)")
        p.add_argument("--class", dest="box_class", choices=["gpu", "cpu"], default="gpu",
                       help="gpu (Isaac lanes, lab AMI; default) or cpu (MuJoCo lanes: c7i/c7a, plain Ubuntu, "
                            "Standard quota)")
        p.add_argument("--cpu-per-lane", type=int, default=None,
                       help=f"--class cpu: vCPU per MuJoCo lane (default {config.CPU_PER_LANE})")
        p.add_argument("--json", action="store_true")

    p = sub.add_parser("plan", help="read-only: what `up` would start/launch")
    planargs(p)
    p.add_argument("--campaign")

    u = sub.add_parser("up", help="launch/start boxes for a campaign (needs --approve)")
    planargs(u)
    u.add_argument("--campaign", required=True)
    u.add_argument("--max-usd", type=float, default=None,
                   help="optional dollar ceiling for this run's estimate (D101: no budget; nothing here passes one)")
    u.add_argument("--approve", action="store_true")
    u.add_argument("--no-gate", action="store_true", help="skip the health gate (not recommended)")

    s = sub.add_parser("status", help="own boxes, GPU, deadline, $/h; writes status.json")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-quota", action="store_true")

    e = sub.add_parser("extend", help="write a new exowatt:shutoff-at (≤ 12 h) and re-verify")
    e.add_argument("--hours", type=float, required=True)
    e.add_argument("--campaign")
    e.add_argument("--box")
    e.add_argument("--all", action="store_true")

    kt = sub.add_parser("keep-tags", help="move the shutoff tag of every running booked jh-era2-* box ahead of its "
                                          "bookings (cron every 5 min); exit 1 on alerts")
    kt.add_argument("--dry-run", action="store_true")
    kt.add_argument("--box", help="only this box (e.g. right after a booking)")

    bu = sub.add_parser("budget", help="record a campaign's spend cap (starts/stops nothing)")
    bu.add_argument("--campaign", required=True)
    bu.add_argument("--max-usd", type=float, required=True)
    bu.add_argument("--why", default="")

    d = sub.add_parser("down", help="stop (persistent/on-demand) or terminate (one-time spot) own boxes")
    d.add_argument("--box")
    d.add_argument("--campaign")
    d.add_argument("--all", action="store_true")
    d.add_argument("--terminate", action="store_true", help="terminate instead of stop (cancels persistent spot first)")
    d.add_argument("--unreachable-ok", action="store_true", help="allow stopping a box ssh cannot verify")

    i = sub.add_parser("idle-sweep", help="stop own boxes idle ≥ 15 min, no work from anyone (run every few minutes)")
    i.add_argument("--dry-run", action="store_true")
    i.add_argument("--campaign", help="only this campaign's boxes")
    i.add_argument("--campaign-prefix", help="only campaigns whose name starts with this (e.g. jh-era2-)")

    ca = sub.add_parser("copy-ami", help="copy the account's lab AMI to a region in config.AMI_COPY (tagged)")
    ca.add_argument("--src-region", default="us-east-1")
    ca.add_argument("--dst-region", required=True)

    g = sub.add_parser("gate", help="re-run the health gate on one own box")
    g.add_argument("--box", required=True)

    ls = sub.add_parser("lanes-stop", help="stop OUR lane processes on an own box or a guest box (nothing else)")
    ls.add_argument("--box")
    ls.add_argument("--guest")
    ls.add_argument("--lane", action="append", dest="lanes", help="only these lanes (repeatable); default all")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    state.ensure_dir()
    try:
        if args.cmd == "audit":
            d = ops.cmd_audit()
            print(json.dumps(d, indent=2)) if args.json else show_audit(d)
        elif args.cmd == "quota":
            rows = ops.quota_rows()
            print(json.dumps(rows, indent=2)) if args.json else show_quota(rows)
        elif args.cmd == "plan":
            p = ops.build_plan(args.lanes, args.hours, args.campaign, args.region, args.types,
                               args.on_demand_ok, args.spot_type, cls=args.box_class,
                               cpu_per_lane=args.cpu_per_lane, od_usd_h_cap=args.od_max_usd_h,
                               od_regions=args.od_regions)
            print(json.dumps(p, indent=2)) if args.json else show_plan(p)
        elif args.cmd == "up":
            r = ops.cmd_up(args.campaign, args.lanes, args.hours, args.max_usd, args.approve, args.region,
                           args.types, args.spot_type, args.on_demand_ok, gate=not args.no_gate,
                           cls=args.box_class, cpu_per_lane=args.cpu_per_lane, od_usd_h_cap=args.od_max_usd_h,
                           od_regions=args.od_regions)
            if args.json:
                print(json.dumps(r, indent=2))
            else:
                show_plan(r["plan"])
                for b in r["boxes"]:
                    print(f"box {b['id']}: ready={b['ready']} ({b.get('why', b.get('gate'))})")
                print(f"up: {r['result']}")
            return EXIT_OK if r["result"] in ("ok", "nothing to do") else EXIT_REFUSED
        elif args.cmd == "status":
            d = ops.cmd_status(with_quota=not args.no_quota)
            print(json.dumps(d, indent=2)) if args.json else show_status(d)
        elif args.cmd == "extend":
            print(json.dumps(ops.cmd_extend(args.hours, args.campaign, args.box, args.all), indent=2))
        elif args.cmd == "keep-tags":
            r = ops.cmd_keep_tags(dry_run=args.dry_run, box_id=args.box)
            return EXIT_ERR if r["alerts"] else EXIT_OK
        elif args.cmd == "budget":
            print(json.dumps(ops.cmd_budget(args.campaign, args.max_usd, args.why), indent=2))
        elif args.cmd == "down":
            r = ops.cmd_down(args.box, args.campaign, args.all, args.terminate, args.unreachable_ok)
            for x in r["results"]:
                print(f"{x['id']} ({x.get('name')}): {x['result']}")
            print("controller-tagged pending/running/stopping now: "
                  + (", ".join(f"{i['id']}={i['state']}" for i in r["controller_running"]) or "none"))
            if any(str(x["result"]).startswith(("refused", "deferred")) for x in r["results"]):
                return EXIT_REFUSED
        elif args.cmd == "idle-sweep":
            print(json.dumps(ops.cmd_idle_sweep(args.dry_run, args.campaign, args.campaign_prefix), indent=2))
        elif args.cmd == "copy-ami":
            print(json.dumps(ops.cmd_copy_ami(args.src_region, args.dst_region), indent=2))
        elif args.cmd == "lanes-stop":
            r = ops.cmd_lanes_stop(args.box, args.guest, args.lanes)
            print(json.dumps(r, indent=2))
            return EXIT_OK if r["results"] is not None else EXIT_ERR
        elif args.cmd == "gate":
            r = ops.cmd_gate(args.box)
            print(json.dumps(r, indent=2))
            return EXIT_OK if r["ready"] else EXIT_REFUSED
    except aws.AuthExpired as e:
        print(f"AWS SSO expired or invalid — stopping. {e}", file=sys.stderr)
        return EXIT_AUTH
    except (ops.Refused, aws.GuardError) as e:
        print(str(e), file=sys.stderr)
        return EXIT_REFUSED
    except aws.AwsError as e:
        print(f"aws error {e.code} ({e.kind}): {e.message}", file=sys.stderr)
        return EXIT_ERR
    return EXIT_OK
