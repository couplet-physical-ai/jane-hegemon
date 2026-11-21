"""Smoke of remote nights (JH_NIGHT_REMOTE=1, docs/operations/remote-nights.md) on a copy of a recorded day, never in a
lineage's run dir.

    python -m night.smoke_remote stage  --run DIR [--src /data/jane-hegemon/runs/lineage-6] [--cand g0-jane-harness-seed]
    python -m night.smoke_remote night  --run DIR --tag T --where remote|devbox --agent scripted|jane [--box i-...]
                                        [--cap-min 30] [--max-usd 5]
    python -m night.smoke_remote report --run DIR

stage copies (real copies, nothing linked) the candidate's day shifts, its night's input library and its harness from
the source run into DIR, plus the lineage's exam path (read only). night runs the real driver (run_night, the real
sandbox, the real code gate, the lineage's exam `night` rule) with a stand-in rehearsal rig (each order's own day
outcome; no lanes) and no GPU machine (a train request is refused), in the night memory slice a lineage uses (3G,
JH_NIGHT_SLICE=jhn-smoke-<where>.slice). --agent scripted: a fixed script instead of the model ($0: lab-check on the
input library, a version bump, one rehearsal through the code gate); --agent jane: Jane herself (Opus through the
gateway; --max-usd stops her). report compares the nights (wall, memory peak, code gate steps, outputs).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRATCH = "/data/jane-hegemon/scratch/"

AGENT = r'''import json, os, re, subprocess, time
from pathlib import Path
W = Path("/work")
L = W / "lib" / "library"
log = []
def sh(cmd, timeout=1500):
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd="/work")
    log.append({"cmd": cmd, "rc": r.returncode, "s": round(time.time() - t0, 1), "tail": (r.stdout + r.stderr)[-1200:]})
    print(json.dumps({"type": "smoke", **log[-1]}), flush=True)
    return r
sh("id -un; uname -m; nproc; head -1 /proc/meminfo; cat /etc/hostname 2>/dev/null; ls /work | head -40; "
   "find /work -type f | wc -l; du -sm /work | cut -f1; command -v cargo cargo-zigbuild zig; cargo --version")
sh("timeout 1500 lab-check")
k = max(int(m.group(1)) for p in L.glob("r*.py") if (m := re.fullmatch(r"r(\d+)\.py", p.name)))
(L / f"r{k + 1}.py").write_text((L / f"r{k}.py").read_text().replace(f'"r{k}"', f'"r{k + 1}"'))
wos = sorted(p.name for p in (W / "shiftlogs").iterdir() if p.is_dir() and p.name.startswith("WO-"))[:20]
sh(f"timeout 1800 rehearse --orders {','.join(wos)} --wait-min 20", timeout=1900)
sh("timeout 60 train --help 2>&1 | head -5")
(W / "night-report.md").write_text("Smoke night: lab-check, a version bump, one rehearsal.\n\n" +
                                   "\n".join(f"- `{x['cmd'][:60]}` rc {x['rc']} in {x['s']} s" for x in log) + "\n")
'''


def sh(argv: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def guard(run: Path) -> Path:
    run = Path(run).resolve()
    if not str(run).startswith(SCRATCH) or "/runs/" in str(run):
        raise SystemExit(f"refused: smoke runs only under {SCRATCH} (never a lineage's run dir): {run}")
    return run


def stage(run: Path, src: Path, cand: str) -> dict:
    (run / "inputs").mkdir(parents=True, exist_ok=True)
    rd = src / "rounds" / cand
    rj = json.loads((rd / "round.json").read_text())
    day = (rd / "shifts" / "day").resolve()
    out = {"src": str(src), "cand": cand, "day_src": str(day), "library_in_src": rj["library_in"],
           "harness_src": rj["cand_dir"], "exam": str(REPO / "pack" / "exams" / f"{src.name}.json")}
    for name, s in (("day", day), ("library-in", Path(rj["library_in"])), ("harness", Path(rj["cand_dir"]))):
        d = run / "inputs" / name
        if not d.exists():
            t0 = time.time()
            r = sh(["cp", "-a", "--no-preserve=links", str(s), str(d)], 1800)   # a real copy (cp -a keeps no hardlink to s)
            if r.returncode:
                raise SystemExit(f"copy {s}: {r.stderr[-300:]}")
            out[f"{name}_copy_s"] = round(time.time() - t0, 1)
    shutil.copyfile(rd / "night" / "train" / "trainset.json", run / "inputs" / "recorded-trainset.json")
    (run / "inputs.json").write_text(json.dumps(out, indent=1))
    return out


class NoGpu:
    """No GPU machine for a smoke: every train request is refused (no box, no spend)."""

    def acquire(self, *a, **k):
        return None


def rig(day: Path):
    from night.smoke import replay_rig
    fn, calls = replay_rig([day])

    def rehearse_fn(cells, lib, base, rerun: int = 0, deadline=None):
        t0 = time.time()
        res = fn(cells, lib, base)
        calls[-1].update(rerun=rerun, wall_s=round(time.time() - t0, 3))
        return res
    return rehearse_fn, calls


def budget_guard(stream: Path, max_usd: float, stop: threading.Event, killed: dict) -> None:
    """--agent jane: once the night's model spend reaches max_usd, Jane's sandbox is stopped (the night then ends as
    on its deadline). Checks every 15 s."""
    from night.run import phi_usage
    while not stop.wait(15):
        try:
            usd = phi_usage(stream)["usd"] if stream.exists() else 0.0
        except Exception:  # noqa: BLE001
            continue
        if usd >= max_usd and not killed:
            killed.update(usd=usd, ts=time.time())
            iso = killed.get("_iso")
            if iso is not None and getattr(iso, "proc", None) is not None:
                iso.stop(iso.proc)


def mem_sampler(where: str, slice_parent: str, stop: threading.Event, out: dict, host=None) -> None:
    """The night's memory: the parent slice's MemoryCurrent every 2 s (max kept), here or on the box."""
    cmd = f"systemctl --user show {slice_parent} -p MemoryCurrent --value"
    while not stop.wait(2):
        try:
            if where == "remote":
                if host is None:
                    continue
                rc, o, _ = host.ssh(f"XDG_RUNTIME_DIR=/run/user/$(id -u) {cmd}", 20)
                v = o.decode().strip()
            else:
                v = sh(["bash", "-c", cmd], 20).stdout.strip()
            if v.isdigit():
                out["max_current"] = max(out.get("max_current", 0), int(v))
        except Exception:  # noqa: BLE001
            pass


def night(run: Path, tag: str, where: str, agent: str, cap_min: int, max_usd: float, box: str | None) -> dict:
    inp = json.loads((run / "inputs.json").read_text())
    os.environ["JH_EXAM"] = inp["exam"]
    os.environ["JH_TIMING_EVENTS"] = "1"
    parent = f"jhn-smoke-{where}.slice"
    os.environ["JH_NIGHT_SLICE"] = parent
    os.environ["JH_NIGHT_MEMORY_MAX"] = "3G"
    if where == "remote":
        if not box:
            raise SystemExit("--where remote needs --box")
        os.environ["JH_NIGHT_REMOTE"] = "1"
        os.environ["JH_NIGHT_BOX"] = box
    else:
        os.environ.pop("JH_NIGHT_REMOTE", None)
    from night import run as NR
    exam = json.loads(Path(inp["exam"]).read_text())
    rd = run / "rounds" / tag
    if rd.exists():
        raise SystemExit(f"{rd} exists: use a new --tag")
    (rd / "shifts").mkdir(parents=True)
    (rd / "shifts" / "day").symlink_to(run / "inputs" / "day")   # as the lineage's rounds/<cand>/shifts/day
    harness = run / "inputs" / "harness"
    recipe = json.loads((harness / "skills" / "crystallizer" / "recipe.json").read_text())
    recipe["night_max_min"] = cap_min
    rehearse_fn, calls = rig(run / "inputs" / "day")
    drv = {"lineage": f"smoke-remote-{tag}", "gpu_runner": NoGpu(), "keep_night_dir": False,
           "models_root": str(run / "models"), "wo_map": str(run / "veil" / "work-orders.json")}
    if agent == "scripted":
        drv["agent_cmd"] = ["/opt/py/bin/python3", "-c", AGENT]
    stop, mem, killed = threading.Event(), {}, {}
    iso_box = {}
    real_init = None
    if where == "remote":   # the sampler and the budget guard need the night's box / isolation
        from night import remote as R
        real_init = R.RemoteIsolation.__init__

        def init(self, *a, **k):
            real_init(self, *a, **k)
            iso_box["iso"] = self
            killed["_iso"] = self
        R.RemoteIsolation.__init__ = init
        host = R.host_for(box)
    else:
        host = None
        real_bw = NR.BwrapIsolation.__init__

        def binit(self, *a, **k):
            real_bw(self, *a, **k)
            killed["_iso"] = self
        NR.BwrapIsolation.__init__ = binit
    th = [threading.Thread(target=mem_sampler, args=(where, parent, stop, mem, host), daemon=True)]
    if agent == "jane":
        th.append(threading.Thread(target=budget_guard, args=(rd / "night" / "phi.jsonl", max_usd, stop, killed),
                                   daemon=True))
    for t in th:
        t.start()
    t0 = time.time()
    err = None
    try:
        res = NR.run_night(rd, run / "inputs" / "library-in", [rd / "shifts" / "day"], harness, recipe, rehearse_fn,
                           library_out=run / "libs" / tag, events_path=run / "events.jsonl", candidate=tag,
                           driver=drv, night=0, rule=dict(exam["night"]))
    except BaseException as e:  # noqa: BLE001 - the smoke records the failure
        res, err = {}, f"{type(e).__name__}: {e}"
    wall = round(time.time() - t0, 1)
    stop.set()
    peak = None
    try:
        if where == "remote":
            rc, o, _ = host.ssh(f"XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user show {parent} -p MemoryPeak --value", 20)
            v = o.decode().strip()
        else:
            v = sh(["bash", "-c", f"systemctl --user show {parent} -p MemoryPeak --value"], 20).stdout.strip()
        peak = int(v) if v.isdigit() else None
    except Exception:  # noqa: BLE001
        pass
    out = {"tag": tag, "where": where, "agent": agent, "cap_min": cap_min, "wall_s": wall, "error": err,
           "memory": {"night_slice_peak": (res.get("remote") or {}).get("memory_peak_bytes"),
                      "parent_slice_peak": peak, "parent_max_current_2s": mem.get("max_current")},
           "budget_stop": {k: v for k, v in killed.items() if not k.startswith("_")},
           "rig_calls": [{k: c.get(k) for k in ("lib", "rerun", "wall_s")} | {"cells": len(c.get("cells") or [])}
                         for c in calls]}
    for k in ("shipped", "ship_reason", "usd", "llm_usd", "wall_s", "agent_wall_s", "agent_rc", "agent_killed",
              "gateway", "usage", "remote", "orders", "rehearsals", "library_sha_out", "version_out", "hard_cap"):
        out["night_" + k if k == "wall_s" else k] = res.get(k)
    code = res.get("code") or {}
    out["code"] = [{k: r.get(k) for k in ("n", "ok", "failed", "error", "wall_s", "artifact_sha256", "sources_sha256",
                                          "bytes")} | {"steps": {s["step"]: s["wall_s"] for s in r.get("steps") or []}}
                   for r in code.get("runs") or []]
    evs = []
    for line in (run / "events.jsonl").read_text().splitlines() if (run / "events.jsonl").exists() else []:
        e = json.loads(line)
        if e.get("candidate") == tag:
            evs.append({k: e.get(k) for k in ("ts", "event", "n", "ok", "orders", "wins", "losses")})
    out["events"] = evs
    if real_init is not None:
        from night import remote as R
        R.RemoteIsolation.__init__ = real_init
    (run / f"smoke-{tag}.json").write_text(json.dumps(out, indent=1, default=str))
    return out


def report(run: Path) -> dict:
    rows = []
    for p in sorted(run.glob("smoke-*.json")):
        x = json.loads(p.read_text())
        ws = run / "rounds" / x["tag"] / "night" / "workspace"
        files = sum(1 for q in ws.rglob("*") if q.is_file()) if ws.is_dir() else None
        rows.append({"tag": x["tag"], "where": x["where"], "agent": x["agent"], "wall_s": x["wall_s"],
                     "agent_wall_s": x.get("agent_wall_s"), "memory": x["memory"], "llm_usd": x.get("llm_usd"),
                     "code": x["code"], "rehearsals": len(x.get("rehearsals") or []),
                     "rehearsal_started": sum(1 for e in x["events"] if e["event"] == "rehearsal-started"),
                     "workspace_files": files, "shipped": x.get("shipped"), "ship_reason": x.get("ship_reason"),
                     "error": x.get("error"), "remote": x.get("remote")})
    rep = {"nights": rows}
    (run / "smoke-report.json").write_text(json.dumps(rep, indent=1, default=str))
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["stage", "night", "report"])
    ap.add_argument("--run", required=True)
    ap.add_argument("--src", default="/data/jane-hegemon/runs/lineage-6")
    ap.add_argument("--cand", default="g0-jane-harness-seed")
    ap.add_argument("--tag")
    ap.add_argument("--where", choices=["remote", "devbox"], default="remote")
    ap.add_argument("--agent", choices=["scripted", "jane"], default="scripted")
    ap.add_argument("--box")
    ap.add_argument("--cap-min", type=int, default=30)
    ap.add_argument("--max-usd", type=float, default=5.0)
    a = ap.parse_args(argv)
    run = guard(Path(a.run))
    if a.step == "stage":
        print(json.dumps(stage(run, Path(a.src), a.cand), indent=1))
    elif a.step == "night":
        if not a.tag or not re.fullmatch(r"[a-z0-9-]{1,40}", a.tag):
            raise SystemExit("--tag [a-z0-9-]+")
        out = night(run, a.tag, a.where, a.agent, a.cap_min, a.max_usd, a.box)
        print(json.dumps({k: v for k, v in out.items() if k not in ("events", "rehearsals", "usage")}, indent=1,
                         default=str)[:6000])
    else:
        print(json.dumps(report(run), indent=1, default=str)[:8000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
