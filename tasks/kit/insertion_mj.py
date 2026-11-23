"""The clearance physics check in MuJoCo: the same cases as tasks/kit/insertion_phys.py (Isaac), on the repo's MuJoCo
contact model (sim/mujoco/model.py ContactModel: dt 1/480, implicitfast, Newton, elliptic cone, impratio 10, 50
iterations, stiff contacts solref timeconst 2 dt), with exact box geoms (MuJoCo's box-box collider), margin 0.

    python -m tasks.kit.insertion_mj --out result.json [--seconds 2.0] [--solimp 0.9,0.95,0.001]

Each case is its own model (one socket, one part on a free joint, a constant world force on the part through
xfrc_applied: the press, after a 0.5 s settle ramped over 0.5 s as in the Isaac check). Reports depth / lateral / tilt / speed and entered = depth > chamfer + 1 mm, and whether
it matches the expectation. MuJoCo contacts are soft (a penetration proportional to the load), so the interference
cases under a hard press are the ones to read. No limits anywhere.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))

from tasks.kit import insertion as I  # noqa: E402
from tasks.kit.insertion_phys import RAMP_S, SETTLE_S, cases  # noqa: E402


def mjcf(c: dict, cm, solimp: str | None) -> str:
    f = c["fit"]
    px, py, pz = f.part
    tc = cm.stiff_timeconst
    si = f' solimp="{solimp.replace(",", " ")}"' if solimp else ""
    geoms = []
    for j, bx in enumerate(I.socket_boxes(f)):
        sx, sy, sz = (v / 2 for v in bx["size"])
        x, y, z = bx["at"]
        r, p, yw = bx["rpy_deg"]
        geoms.append(f'<geom name="s{j}" type="box" size="{sx:.7f} {sy:.7f} {sz:.7f}" pos="{x:.7f} {y:.7f} {z + 0.1:.7f}" '
                     f'euler="{r} {p} {yw}" friction="0.45 0.005 0.0001" solref="{tc:.6f} 1"{si} margin="0"/>')
    m = c["rho"] * px * py * pz
    z0 = 0.1 + c["gap"] + pz / 2
    return f"""<mujoco>
  <compiler angle="degree" eulerseq="xyz"/>
  <option timestep="{cm.timestep:.8f}" integrator="{cm.integrator}" solver="{cm.solver}" cone="{cm.cone}"
          impratio="{cm.impratio}" iterations="{cm.iterations}" ls_iterations="{cm.ls_iterations}" gravity="0 0 -9.81"/>
  <worldbody>
    <geom type="plane" size="1 1 0.1" solref="{tc:.6f} 1"/>
    {chr(10).join('    ' + g for g in geoms)}
    <body name="part" pos="{c['dx']:.7f} 0 {z0:.7f}">
      <freejoint/>
      <geom name="p" type="box" size="{px / 2:.7f} {py / 2:.7f} {pz / 2:.7f}" mass="{m:.6f}" friction="0.45 0.005 0.0001"
            solref="{tc:.6f} 1"{si} margin="0"/>
    </body>
  </worldbody>
</mujoco>"""


def run(seconds: float, solimp: str | None) -> dict:
    import mujoco
    import numpy as np

    from sim.mujoco.model import ContactModel

    cm = ContactModel()
    rows = []
    for c in cases():
        f = c["fit"]
        model = mujoco.MjModel.from_xml_string(mjcf(c, cm, solimp))
        data = mujoco.MjData(model)
        bid = model.body("part").id
        n = int(round(seconds / model.opt.timestep))
        for k in range(n):
            t = k * model.opt.timestep
            fr = 1.0 if not c["ramp"] else min(1.0, max(0.0, (t - SETTLE_S) / RAMP_S))
            data.xfrc_applied[bid, :3] = [0.0, 0.0, -float(c["force"]) * fr]
            mujoco.mj_step(model, data)
        T = np.eye(4)
        T[:3, :3] = data.xmat[bid].reshape(3, 3)
        T[:3, 3] = data.xpos[bid]
        meas = I.measure(f, T, (0.0, 0.0, 0.1), 0.0)
        v = float(np.linalg.norm(data.qvel[:3]))
        entered = I.entered(f, meas)
        rows.append({"case": c["name"], "depth_mm": round(meas["depth"] * 1000, 3), "lateral_mm": round(meas["lateral"] * 1000, 3),
                     "tilt_deg": round(meas["tilt_deg"], 3), "speed_mm_s": round(v * 1000, 3), "entered": bool(entered),
                     "expect": c["expect"], "pass": bool(entered) == (c["expect"] == "enter")})
    from dataclasses import asdict
    return {"contact_model": asdict(cm), "solimp": solimp or "MuJoCo default (0.9 0.95 0.001)", "seconds": seconds,
            "mujoco": mujoco.__version__, "rows": rows, "pass": all(r["pass"] for r in rows)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--solimp", default=None)
    a = ap.parse_args()
    out = run(a.seconds, a.solimp)
    Path(a.out).write_text(json.dumps(out, indent=1))
    for r in out["rows"]:
        print(f"  {'ok ' if r['pass'] else 'BAD'} {r['case']:48s} depth {r['depth_mm']:7.3f} mm  lat {r['lateral_mm']:6.3f}"
              f"  tilt {r['tilt_deg']:6.2f}  v {r['speed_mm_s']:7.2f} mm/s  entered={r['entered']}")
    print("RESULT", json.dumps({"pass": out["pass"], "solimp": out["solimp"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
