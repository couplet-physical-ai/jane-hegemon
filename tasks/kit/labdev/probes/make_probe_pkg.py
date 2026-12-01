#!/usr/bin/env python3
"""Build the L3 device probe package (jh-l13-suite-l3): an admitted kit room + the three lab devices + two 50.0 mm /
0.300 kg probe cubes + the labdev referee checks. Not a scored task: a physics / composition probe for the live lab
server (serve_probe.sh + serve_probe_client.py) and the build path.

    python3 tasks/kit/labdev/probes/make_probe_pkg.py --src <a kit room package> --tid TL3P && python3 -m tasks.kit.build TL3P

The package is generated (never committed: its room is the source package's). Device placements are clear of every
static collider of the source room (tasks.kit.build refuses an overlap); the balance and caliper sit off the rack
(welded: they need no support), the furnace on the floor behind the bench; the weight cube starts on the furnace's
hearth and the client hands it onto the pan at 2 s (world.set_pose), because the balance zeroes at power-on (0.3 s) with
whatever is on its pan, as the real one does: a load authored on the pan at t = 0 reads 0.
"""
import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]   # the repo
LABDEV = [{"device": "bench_scale_ne", "at": [0.55, 0.80, 0.80], "yaw_deg": 180, "start": {"door_top_slide": -0.12}},
          {"device": "digital_caliper", "at": [0.40, -0.85, 0.80], "start": {"slide": 0.0500}},
          {"device": "furnace_carbolite", "at": [1.60, 1.40, 0.0], "yaw_deg": 180, "start": {"rocker_pivot": -0.435},
           "state": {"time_scale": 600.0}}]   # switched on at t = 0 (the rocker's ON stop): the client starts a program
CUBES = {"weight_cube": [1.365, 1.40, 0.3855], "gauge_cube": [0.42502, -0.885, 0.8255]}
PART = '''
# L3 probe loads (jh-l13-suite-l3): 50.0 mm cubes, 0.300 kg each (2400 kg/m3, dense refractory class).
part "{name}" {{
  mass = 0.3 kg  com = [0, 0, 0] m  inertia = [0.000125, 0.000125, 0.000125, 0, 0, 0] kg*m2
  mu_static = 0.6  mu_dynamic = 0.5  restitution = 0.0
  visual "box" {{ size = [0.05, 0.05, 0.05] m at = [0, 0, 0] m color = "#9a8f84" }}
  collision "box" {{ size = [0.05, 0.05, 0.05] m at = [0, 0, 0] m }}
}}
'''
CHECKS = [{"name": "l3_weighed", "kind": "labdev_balance", "objects": ["weight_cube"], "truth_g": 300.0, "tol_g": 0.05,
           "stable": True, "doors_closed": False},
          {"name": "l3_measured", "kind": "labdev_caliper", "object": "gauge_cube", "truth_mm": 50.0, "tol_mm": 0.2},
          {"name": "l3_furnace_done", "kind": "labdev_furnace_run", "program_state": ["end"], "door_closed": True, "power": True,
           "setpoint_c": 300.0, "min_chamber_c": 250.0},
          {"name": "l3_furnace_ts", "kind": "labdev_state", "machine": "furnace_carbolite", "attr": "time_scale", "eq": 600.0}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--tid", default="TL3P")
    a = ap.parse_args()
    src, dst = ROOT / "tasks" / a.src, ROOT / "tasks" / a.tid
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("build", "__pycache__"))
    s = (dst / "scene.orb").read_text()
    fn = s.index("\nfn ")
    s = s[:fn] + "".join(PART.format(name=n) for n in CUBES) + s[fn:]
    marker = "    label = "
    i = s.index(marker, s.index("compose("))
    s = s[:i] + "".join(f'    instance(part.{n}, id = "{n}", at = [{p[0]}, {p[1]}, {p[2]}] m, body = "dynamic"),\n'
                        for n, p in CUBES.items()) + s[i:]
    (dst / "scene.orb").write_text(s)
    t = json.loads((dst / "task.json").read_text())
    t["id"] = a.tid
    t["labdev"] = LABDEV
    for n, p in CUBES.items():
        t["layout"]["items"][n] = {"at": p, "yaw_deg": 0}
    t["gt_cfg"]["checks"] = list(t["gt_cfg"].get("checks") or []) + CHECKS
    (dst / "task.json").write_text(json.dumps(t, indent=1) + "\n")
    print(dst)


if __name__ == "__main__":
    main()
