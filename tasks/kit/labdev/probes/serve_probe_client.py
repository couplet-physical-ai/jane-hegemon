#!/usr/bin/env python3
"""Client of the live-server device probe (jh-l13-suite-l3): the lab server (robots/tools/serve_lab.py, MachinesPlugin
stepping each device's behaviour) on the kit episode stage of TL3P (T833's room + the three devices). Paused mode,
stepped 0.2 s at a time; every sample: machine.list (state, joints) and every prop pose. Measurement only."""
import json, math, sys, time
import numpy as np
from openyam_bench.client import connect

port, secs, out = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3]
for k in range(120):
    try:
        b = connect(f"ws://127.0.0.1:{port}", timeout=120)
        break
    except Exception as e:  # noqa: BLE001
        time.sleep(5)
else:
    raise SystemExit("no server")
R = lambda op, **a: b._l.run(b.aio._t.request(op, **a))
R("sim.mode", mode="paused")
# the kit referee's labdev kinds on the live world (tasks.kit.labdev, copied beside this client), as tasks.kit.gt calls them
sys.path.insert(0, "/home/ubuntu/jh/l13-labdev/kitsrc")
from tasks.kit import labdev as LD  # noqa: E402
from openyam_bench.geometry import Pose  # noqa: E402
S_W = Pose.from_list(b.description.stage_from_world).matrix
task = json.load(open("/home/ubuntu/jh/l13-labdev/tasks/TL3P/task.json"))
def pose(name):
    ps = b.world[name]
    return S_W @ np.asarray(Pose.from_list(ps.pose.to_list()).matrix, float), ps
def run_judge():
    judge, cache = {}, {"_S_W": S_W}
    for c in task["gt_cfg"]["checks"]:
        if c["kind"].startswith("labdev_"):
            try:
                ok, nums = LD.gt_ok(b, c, cache, pose)
            except Exception as e:  # noqa: BLE001
                ok, nums = False, repr(e)
            judge[c["name"]] = [ok, nums]
    return judge
rows, t0 = [], None
def sample():
    info = R("sim.info"); ms = R("machine.list")
    props = {}
    for name in ("drawer", "bolt", "weight_cube", "gauge_cube"):
        try:
            ps = b.world[name]; props[name] = [float(v) for v in ps.pose.to_list()[:3]]
        except Exception as e:  # noqa: BLE001
            props[name] = repr(e)
    dev = {m["id"]: {"joints": m["joints"], "state": {k: v for k, v in (m.get("state") or {}).items()
                                                     if k in ("reading_g", "stable", "doors_closed", "tare_g", "power",
                                                              "reading_mm", "zero_mm", "program_state", "timer_state",
                                                              "chamber_temp_c", "door_open", "heating", "display",
                                                              "setpoint_c", "time_scale")}} for m in ms}
    return {"t": info.get("t"), "devices": dev, "props": props}
rows.append(sample())
n = int(round(secs / 0.2))
for i in range(n):
    R("sim.step", n=48)
    rows.append(sample())
    if i == int(1.0 / 0.2):   # at 1 s: the furnace's software inputs (time scale, setpoint shortcut)
        R("machine.set", id="furnace_carbolite", name="time_scale", value=600.0)
        R("machine.set", id="furnace_carbolite", name="setpoint_c", value=300.0)
        R("machine.set", id="furnace_carbolite", name="timer_min", value=20.0)
        R("machine.set", id="furnace_carbolite", name="command", value="timer_start")
        rows[-1]["event"] = "furnace: SP 300, timer 20 min, timer_start (time scale 600)"
    if i == int(2.0 / 0.2):   # at 2 s: the 300 g cube handed from the hearth onto the pan (teleport, 2 mm above; v = 0)
        Sw = np.asarray(Pose.from_list(b.description.stage_from_world).matrix, float)
        p = np.linalg.inv(Sw) @ np.array([0.57825, 0.80, 0.893 + 0.025 + 0.002, 1.0])
        q = Pose.from_matrix(np.linalg.inv(Sw)).to_list()[3:]
        R("world.set_pose", name="weight_cube", pose=[float(p[0]), float(p[1]), float(p[2]), *[float(v) for v in q]])
        rows[-1]["event"] = "weight_cube onto the pan"
    if i == int(6.0 / 0.2):   # at 6 s: the referee's labdev kinds on the live world, then the tare command
        rows[-1]["judge"] = run_judge()
        R("machine.set", id="bench_scale_ne", name="cmd_tare", value=True)
json.dump(rows, open(out, "w"), indent=0, default=str)
def jr(dev, j):
    v = [r["devices"].get(dev, {}).get("joints", {}).get(j) for r in rows]
    v = [x for x in v if isinstance(x, (int, float))]
    return (min(v), max(v), v[-1]) if v else None
last = rows[-1]
summ = {"samples": len(rows), "t_end": last["t"], "ids": sorted(last["devices"]),
        "joint_ranges": {f"{d}/{j}": jr(d, j) for d in last["devices"] for j in last["devices"][d]["joints"]},
        "end_state": {d: last["devices"][d]["state"] for d in last["devices"]},
        "props_start": rows[0]["props"], "props_end": last["props"],
        "nonfinite": any(isinstance(x, float) and not math.isfinite(x) for r in rows for d in r["devices"].values()
                         for x in d["joints"].values())}
summ["judge_6s"] = next((r["judge"] for r in rows if "judge" in r), None)
summ["judge_end"] = run_judge()
print(json.dumps(summ, default=str))
