"""Shared tenancy (decision D18): capacity, throughput, starvation and rebalancing. Pure functions, no I/O.

GPUs are shared; we need cycles, not exclusivity. Another tenant on a box is normal. What matters is how many
of our lanes fit next to them right now (capacity) and whether our lanes still make progress (throughput).
"""
from __future__ import annotations

import math

from . import config


def capacity(p: dict | None, itype: str = "", max_lanes: int | None = None,
             cpu_per_lane: int | None = None) -> dict | None:
    """How many of OUR lanes fit on this box right now, from one probe.

    vCPU: <= 1 Isaac server per VCPU_PER_LANE free vCPU, where free = vCPU − (the other tenant's measured use
    − CPU_NOISE_VCPU) × TENANT_MARGIN (our own lanes' use counts as ours, so it stays available to them).
    GPU memory: total − the other tenant's memory × TENANT_MARGIN − GPU_HEADROOM_MB per GPU, divided by the
    per-lane estimate (LANE_GPU_MB, or the measured mean of our running lanes when larger).
    lanes_fit is the total our lanes may use (running ones included); lanes_free = what can still be added."""
    if p is None:
        return None
    if config.is_cpu_type(itype):
        return cpu_capacity(p, itype, max_lanes, cpu_per_lane)
    ncpu = p.get("ncpu") or config.type_info(itype)[0]
    cpu = p.get("cpu") or {}
    other_vcpu = max(0.0, (cpu.get("busy_vcpu") or 0) - (cpu.get("ours_vcpu") or 0))
    vcpu_free = max(0.0, ncpu - max(0.0, other_vcpu - config.CPU_NOISE_VCPU) * config.TENANT_MARGIN)
    by_cpu = int(vcpu_free // config.VCPU_PER_LANE)
    gpus = [g for g in p.get("gpus", []) if g.get("mem_total") is not None]
    apps = p.get("apps", [])
    ours_all = sum(a.get("mem") or 0 for a in apps if a.get("ours"))
    svc_mem = sum(a.get("mem") or 0 for a in apps if a.get("ours") and a.get("service"))   # D76: box services
    ours_mem = ours_all - svc_mem
    used = sum(g.get("mem_used") or 0 for g in gpus)
    total = sum(g["mem_total"] for g in gpus)
    other_mem = max(0, used - ours_all)
    lanes_ours = sum(1 for ln in p.get("lanes", []) if ln.get("alive"))
    per_lane = config.LANE_GPU_MB
    if lanes_ours and ours_mem:
        per_lane = max(per_lane, ours_mem / lanes_ours)
    gpu_free = max(0.0, total - other_mem * config.TENANT_MARGIN - config.GPU_HEADROOM_MB * len(gpus))
    by_mem = int(gpu_free // per_lane) if gpus else 0
    if svc_mem and gpus:   # D76: a service (the look server) fits in the plan's slack only if the lanes, at their measured
        real = max(config.LANE_GPU_MB_MEASURED, ours_mem / lanes_ours if lanes_ours and ours_mem else 0)   # size, fit too
        by_mem = min(by_mem, int(max(0.0, gpu_free - svc_mem) // real))
    cap = max_lanes if max_lanes is not None else (config.LANE_CAP.get(itype) or config.lanes_for(itype, ncpu))
    fit = max(0, min(by_cpu, by_mem, cap))
    limit = "vcpu" if fit == by_cpu else "gpu_mem" if fit == by_mem else "cap"
    return {"vcpu": ncpu, "vcpu_other": round(other_vcpu, 2), "vcpu_free": round(vcpu_free, 2),
            "gpu_mem_total_mb": total, "gpu_mem_other_mb": other_mem, "gpu_mem_ours_mb": ours_mem,
            "gpu_mem_free_mb": int(gpu_free), "lane_gpu_mb": int(per_lane),
            **({"gpu_mem_service_mb": svc_mem} if svc_mem else {}),
            "lanes_fit": fit, "lanes_ours": lanes_ours, "lanes_free": max(0, fit - lanes_ours),
            "over_capacity": lanes_ours > fit, "limit": limit}


def cpu_capacity(p: dict, itype: str, max_lanes: int | None = None, cpu_per_lane: int | None = None) -> dict:
    """CPU box (MuJoCo lanes): one lane per `cpu_per_lane` free vCPU (config.CPU_PER_LANE), RAM-checked from the
    probe's /proc/meminfo: free = total − the rest of the box's use × TENANT_MARGIN − CPU_MEM_HEADROOM_MB, per lane
    CPU_LANE_MB (or the measured mean of our running lanes when larger). No GPU terms."""
    cpl = max(1, cpu_per_lane or config.CPU_PER_LANE)
    ncpu = p.get("ncpu") or config.type_info(itype)[0]
    cpu = p.get("cpu") or {}
    other_vcpu = max(0.0, (cpu.get("busy_vcpu") or 0) - (cpu.get("ours_vcpu") or 0))
    vcpu_free = max(0.0, ncpu - max(0.0, other_vcpu - config.CPU_NOISE_VCPU) * config.TENANT_MARGIN)
    by_cpu = int(vcpu_free // cpl)
    lanes_ours = sum(1 for ln in p.get("lanes", []) if ln.get("alive"))
    mem = p.get("mem") or {}
    per_lane = config.CPU_LANE_MB
    if mem.get("total_mb"):
        ours_mb = mem.get("ours_mb") or 0
        other_mb = max(0, mem["total_mb"] - (mem.get("avail_mb") or 0) - ours_mb)
        if lanes_ours and ours_mb:
            per_lane = max(per_lane, ours_mb / lanes_ours)
        mem_free = max(0.0, mem["total_mb"] - other_mb * config.TENANT_MARGIN - config.CPU_MEM_HEADROOM_MB)
        by_mem = int(mem_free // per_lane)
    else:
        ours_mb, other_mb, mem_free, by_mem = None, None, None, None     # not measured: vCPU decides
    cap = max_lanes if max_lanes is not None else config.lanes_for(itype, ncpu, cpl)
    fit = max(0, min(x for x in (by_cpu, by_mem, cap) if x is not None))
    limit = "vcpu" if fit == by_cpu else "mem" if fit == by_mem else "cap"
    return {"vcpu": ncpu, "vcpu_other": round(other_vcpu, 2), "vcpu_free": round(vcpu_free, 2),
            "mem_total_mb": mem.get("total_mb"), "mem_other_mb": other_mb, "mem_ours_mb": ours_mb,
            "mem_free_mb": None if mem_free is None else int(mem_free), "lane_mem_mb": int(per_lane),
            "cpu_per_lane": cpl, "lanes_fit": fit, "lanes_ours": lanes_ours,
            "lanes_free": max(0, fit - lanes_ours), "over_capacity": lanes_ours > fit, "limit": limit}


def sample(p: dict | None, now: int) -> dict | None:
    """One progress sample: {ts, lanes: {lane: [units, expected_per_h]}} for our live lanes with a counter."""
    if p is None:
        return None
    lanes = {ln["lane"]: [ln["units"], ln.get("expected_per_h")]
             for ln in p.get("lanes", []) if ln.get("alive") and ln.get("units") is not None}
    return {"ts": int(now), "lanes": lanes}       # controller clock: one clock for every box


def add_sample(samples: list | None, s: dict | None, now: int) -> list:
    out = [x for x in (samples or []) if now - x["ts"] <= config.SAMPLE_KEEP_S]
    if s is not None:
        out.append(s)
    return out


def throughput(samples: list, p: dict | None = None, now: int | None = None) -> dict:
    """Our lanes' progress on one box: units/h over the trailing STARVED_WINDOW_S window (lanes present at both
    ends; a counter that went backwards counts as a restart, 0 progress), against their expected rate.
    starved: ratio < STARVED_RATIO over a full window; None while the window is still filling or no lane
    declares expected_per_h. GPU share: our processes' SM % / everyone's (needs nvidia-smi pmon)."""
    out = {"units_per_h": None, "expected_per_h": None, "ratio": None, "window_s": 0, "starved": None,
           "gpu_util_ours": None, "gpu_share": None}
    if p is not None and p.get("pmon_rc") == 0:
        apps = p.get("apps", [])
        ours = sum(a.get("sm") or 0 for a in apps if a.get("ours"))
        alls = sum(a.get("sm") or 0 for a in apps)
        out["gpu_util_ours"] = min(100, ours)
        out["gpu_share"] = round(ours / alls, 2) if alls else None
    if not samples:
        return out
    new = samples[-1]
    if not new["lanes"]:
        out["starved"] = False          # no lanes of ours here: nothing to starve
        return out
    now = new["ts"] if now is None else now
    base = None
    for s in samples[:-1]:
        if new["ts"] - s["ts"] >= config.STARVED_WINDOW_S:
            base = s                     # the newest sample at least a full window old
    if base is None:
        out["window_s"] = new["ts"] - samples[0]["ts"]
        return out
    dt = new["ts"] - base["ts"]
    done, expected, n = 0.0, 0.0, 0
    for lane, (units, exp) in new["lanes"].items():
        if lane not in base["lanes"]:
            continue
        if base["lanes"][lane][0] <= 0 and units <= 0:
            # a lane that has not finished its first unit yet is warming up (server boot, shader cache, a long first
            # episode), not starved; a one-cell lane is always in this state. Nov 17: one-cell stage lanes alive for
            # 15 min with 0 units were read as starved and moved, restarting their episode from zero elsewhere.
            continue
        done += max(0.0, units - base["lanes"][lane][0])
        if exp is not None:
            expected += exp
            n += 1
    out["window_s"] = dt
    out["units_per_h"] = round(done / dt * 3600, 2)
    if n:
        out["expected_per_h"] = round(expected, 2)
        out["ratio"] = round(out["units_per_h"] / expected, 2) if expected else None
        out["starved"] = out["ratio"] is not None and out["ratio"] < config.STARVED_RATIO
    return out


def rebalance(rows: list[dict]) -> list[dict]:
    """Advice for starved boxes; never evicts anyone. rows: {key, name, role, capacity, throughput}.

    A starved box keeps floor(lanes × ratio) lanes (what it is actually delivering) and moves the rest to boxes
    with free capacity that are not starved (own boxes first, then guests, most free first); what does not fit
    becomes an `add_lanes` request for `fleet plan`/`up` (launching still needs the operator's go)."""
    free = {r["key"]: (r.get("capacity") or {}).get("lanes_free", 0) for r in rows
            if not (r.get("throughput") or {}).get("starved")}
    order = sorted((r for r in rows if r["key"] in free),
                   key=lambda r: (r.get("role") != "own", -free[r["key"]], r["key"]))
    out = []
    for r in rows:
        t, c = r.get("throughput") or {}, r.get("capacity") or {}
        if not t.get("starved"):
            continue
        n = c.get("lanes_ours", 0)
        keep = int(math.floor(n * (t.get("ratio") or 0)))
        move = n - keep
        if move <= 0:
            continue
        to, left = [], move
        for d in order:
            k = min(left, free[d["key"]])
            if k > 0:
                to.append({"box": d["key"], "name": d.get("name"), "role": d.get("role"), "lanes": k})
                free[d["key"]] -= k
                left -= k
            if not left:
                break
        out.append({"from": r["key"], "name": r.get("name"), "role": r.get("role"), "lanes": move, "keep": keep,
                    "to": to, "add_lanes": left,
                    "why": f"starved: {t.get('units_per_h')}/h vs expected {t.get('expected_per_h')}/h "
                           f"(ratio {t.get('ratio')}) over {round(t.get('window_s', 0) / 60)} min; "
                           "the other tenant keeps the box"})
    return out
