"""Generator of the chain 1A package (lot L1, jh-l13-suite-c1): tasks/T1301 from T994's admitted room (upholsterer's
store rack; its notions cabinet + drawer moved left, its kit tray / tote / cord roll removed) + the materials-lab parts
of tasks/kit/matlab_parts.py. Writes task.json, scene.orb, routine.py, gt.py, __init__.py; then run
`python3 -m tasks.kit.build T1301`.

    python3 gen_t1301.py --repo /data/jane-hegemon/wt/jh-l13-suite-c1
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from pathlib import Path

TID = "T1301"
DECK = 0.786
# ---- layout (stage frame; reach-checked 20:0x-20:5xZ, scratch reach2.txt / reach3.txt)
DRAWER_DX, DRAWER_DY = -0.047, 0.17          # T994 cabinet + drawer moved: drawer centre 0.633, 0.13
DRAWER_C = [0.68 + DRAWER_DX, -0.04 + DRAWER_DY, 0.833]
HANDLE_CLOSED = [0.502 + DRAWER_DX, -0.04 + DRAWER_DY]
PULL = 0.14
FUR = dict(front_x=0.585, center_y=-0.15, width=0.17, height=0.085, depth=0.20, hinge="left", hearth_h=0.014,
           sill_h=0.030)
RACK_C = [0.505, -0.15]
PLATE_TOP = DECK + 0.014                       # rack top plate, loading plate, sill and hearth slab: one level
# one runway slab (refractory setter) from the shelf's back edge to the pocket's back wall, 1 mm proud of that level:
# the pushed coupon stopped with its front face at the hearth slab's front edge (x 0.585) on 6 K6 rows (x1-x13: centre
# 0.553-0.557 after one stroke) and tipped over that edge once (x13 seed 17: lying on its front face at x 0.597, which
# then stopped the door at 9 deg): the seams of coplanar static boxes catch a sliding box's leading edge in PhysX
RUN = 0.001
RACK_TOP = PLATE_TOP + RUN                     # the coupon's support on the shelf and in the hearth
COUPON = [0.06, 0.11, 0.045]
COUPON_KG_DENS = 800.0
HOLES = [{"dy": -0.036, "depth": 0.025, "ring": "red"}, {"dy": 0.0, "depth": 0.025, "ring": "yellow"},
         {"dy": 0.036, "depth": 0.025, "ring": "blue"}]
BAND = "#b8322a"                               # the marked end's band (red) on the +y end
# instrumented: the red probe's hub stands in the coupon's top, and the turn's end reader took it for the red band
# (q1 K3 +16 / +17: the marked end ended to the right on both seeds): a green band, a colour no probe has
BAND_INSTR, BAND_INSTR_RGB = "#2f9e44", [47, 158, 68]
TRAY_C = [0.31, -0.06]                         # receiving tray (= RETEST), both arms
STAND = [[0.30, -0.19], [0.30, -0.232], [0.30, -0.274]]   # probe stand cells (red, yellow, blue), 42 mm pitch
TESTED_C = [0.395, -0.245]                      # TESTED cell, coupon long axis along x
# the push stick (180 mm reach) rests at x 0.40 with its head 55 mm tall: at 70 mm its head (x 0.58) reached the bolt's
# back plate and rod (from 69 mm up) within the layout jitter (x3 K6 seed 17 tipped at t 0.5 s; K10 rows: on the floor);
# a shorter stick from x 0.355 moved the coupon only 9 mm (x6), and from x 0.31 its foot was off the deck (front edge
# x 0.32, x5). 55 mm still pushes the 45 mm coupon square
PUSH_REST = [0.40, -0.33]
# the two tool rests 10 cm apart (they were 7.5): x1 rows showed the tools knocking each other (K10 rows: the push
# stick, never used there, ended on the floor; K6: the rake moved onto the push stick's rest); reach12 clears both
RAKE_REST = [0.40, -0.42]
HEARTH_X = 0.65                                # coupon centre in the hearth pocket
RACK_X = 0.505
# probe bores: 0.75 mm clearance, 3.5 mm lead-in (was T917's 0.5 / 3: x1 + x2 K3, 4 rows, the probe stuck 13 mm proud
# at the bore's edge every time); a drilled thermocouple bore is oversize, and 30 mm pitch still leaves 1.5 mm between
# the lead-ins (bores on a 32 mm pitch: the kit socket wants a wall of lead-in + 1 mm)
# x9 / x11 (complying on the lead-in): the probe then stood upright on the coupon 5-7 mm from its bore (the mouth as
# the cameras see it is that far off, either way by seed): a 6 mm lead-in (countersink) on a 36 mm pitch catches it
FIT_CLR, FIT_CH = 0.00075, 0.006
# c1f S5 contact fix (K3 +16, sim truth): the probe's square foot caught on the countersink's lower edge (h6: 6.1 mm in,
# 0.4-0.5 mm off the axis) and the stiff hand, 2.0 mm mean / 3.9 mm max off the bore (48 insertions), wedged it 8-9 mm in,
# tilted 7-24 deg. A 2 mm x 45 deg chamfered tip (a ground ceramic insulator end) passes the edge (i3: red 9 mm in) and,
# with the concentric jig below, all three seat: j2 3 of 3 at 480 Hz, plate unmoved (tilt 0.0, 0.5 mm)
PROBE = dict(sec=0.020, length=0.037, hub_h=0.010, tip_ch=0.002)
# probe-seating guide plate (card change Dec 2, Hegemon 03:40Z / 04:0xZ: S5 had not passed on any row with the plain
# probe; a drilled ceramic jig with a funnel over each bore, as a technician uses on blind thermocouple bores): it rests
# on a holder block (a dummy coupon: its top face size, 45 mm tall; the right arm reaches the plate there only from ~0.835 m) left of the
# probe stand (right arm only; the front centre is the open drawer's, the strip between the tray and the TESTED cell is
# the push stick's stroke: y3 K6 had the stick's head set down at the plate's end there); on before S5, off before S6
# RULED FALLBACK (Hegemon's ruling, Dec 2 c1d; overseer agreed): probe INSERTION at this clearance was not passed by
# the scripted teacher after ~20 fix rounds (plain probe x1-x13, guide plate k2-k7 / f12: every probe wedged 10-13 mm
# off, 18-22 mm proud), so the coupon ARRIVES INSTRUMENTED (a lab instruments its coupons at the bench): the three
# probes are seated in their bores at boot (the apparatus); the guide plate and S5b are gone; S5 is the instrumentation
# check (Hegemon's ruling (A), 08:5xZ): the teacher reads each probe's seat before the push and presses home any probe
# the S2-S4 carries left proud; the judge's S5 = all three seated after S4, before the push (.01 each; the freed .09:
# +.05 to S12, +.04 to S14). "One probe 6-10 mm proud at boot" was dropped: nothing in rigid PhysX holds a proud probe
# at 0.75 mm clearance (q1 K3 +16: authored 7 mm proud, it slid to 1.9 mm proud and wedged during the paused boot).
# Insertion moves to its own single-stage tier-A package. GUIDE = True is the guide-plate design (kept for that work)
# TIME BOX 10:03Z Dec 2: S5 AS DESIGNED KEPT (k10 K3 +16 / +17: 3 of 3 probes seated through the plate on both seeds,
# after fix rounds 1 (aim at the perceived mouth) and 2 (held 16 mm in by the hub)): the default build is the guide
# design; T1301_VARIANT=instrumented builds the (not taken) fallback
INSTRUMENTED = os.environ.get("T1301_VARIANT", "guide") == "instrumented"
GUIDE = not INSTRUMENTED
GUIDE_REST = [0.235, -0.245]
GUIDE_HOLDER_H = 0.045
PROGRAM_S = [15.0, 25.0]
COOL_S = [8.0, 12.0]


def strip_part(text: str, name: str) -> tuple[str, str]:
    m = re.search(r'(?ms)^(# [^\n]*\n)*part "%s" \{.*?^\}\n' % re.escape(name), text)
    if not m:
        raise SystemExit(f"part {name} not found")
    return m.group(0), text[:m.start()] + text[m.end():]


def shift_boxes(part: str, dx: float, dy: float) -> str:
    def f(m):
        a = [float(v) for v in m.group(1).split(",")]
        return f"at = [{a[0] + dx:.4f}, {a[1] + dy:.4f}, {a[2]:.4f}] m"
    return re.sub(r"at = \[([^\]]*)\] m", f, part)


def drop_lines(part: str, pred) -> str:
    """Drop the boxes `pred` names (by their visual line's comment or position) and their collision twins (same size
    and position: Orb collision lines carry no comment)."""
    out, dropped = [], set()
    lines = part.splitlines(keepends=True)
    for ln in lines:
        m = re.search(r'size = \[([^\]]*)\] m at = \[([^\]]*)\]', ln)
        if m and "visual" in ln and pred([float(v) for v in m.group(2).split(",")], ln):
            dropped.add((m.group(1).replace(" ", ""), m.group(2).replace(" ", "")))
    for ln in lines:
        m = re.search(r'size = \[([^\]]*)\] m at = \[([^\]]*)\]', ln)
        if m and ((m.group(1).replace(" ", ""), m.group(2).replace(" ", "")) in dropped
                  or pred([float(v) for v in m.group(2).split(",")], ln)):
            continue
        out.append(ln)
    return "".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    a = ap.parse_args(argv)
    repo = Path(a.repo)
    sys.path.insert(0, str(repo))
    from tasks.kit import matlab_parts as MP   # noqa: PLC0415
    from tasks.kit.tooluse import rake   # noqa: PLC0415
    orb_part = MP.orb_part

    src = repo / "tasks" / "T994"
    out = repo / "tasks" / TID
    (out / "isaac").mkdir(parents=True, exist_ok=True)
    base = json.loads((src / "task.json").read_text())
    scene = (src / "scene.orb").read_text()

    # ---------------------------------------------------------------- scene
    stock, scene = strip_part(scene, "stock_rack")
    store, scene = strip_part(scene, "upholstery_store")
    cab, scene = strip_part(scene, "notions_cabinet")
    drw, scene = strip_part(scene, "drawer")
    head = scene[:scene.index("include")]
    tail_lights = "\n".join(l for l in scene.splitlines() if l.startswith("light "))
    seam = scene[scene.index('seam "mujoco"'):]

    def unwanted(at, ln):   # the kit tray + card, the tote + kitting card, the cord roll, the job sheet on the deck
        if "kit tray" in ln or "kit card" in ln or "tote" in ln or "stand leg" in ln or "kitting card" in ln or "piping cord" in ln or \
                "spool core" in ln or "job sheet" in ln:
            return True
        x, y, z = at
        if 0.33 < x < 0.36 and -0.4 < y < -0.2 and 0.78 < z < 0.82:     # kit card lines
            return True
        if 0.28 < x < 0.30 and 0.2 < y < 0.45 and z > 0.8:               # kitting card lines
            return True
        if 0.6 < x < 0.8 and -0.35 < y < -0.2 and 0.786 < z < 0.79:      # job sheet lines
            return True
        return False
    stock = drop_lines(stock, unwanted)
    cab = shift_boxes(cab, DRAWER_DX, DRAWER_DY)

    fur = MP.furnace(FUR["front_x"], FUR["center_y"], deck_z=DECK, width=FUR["width"], height=FUR["height"],
                     depth=FUR["depth"], hinge=FUR["hinge"], hearth_h=FUR["hearth_h"], sill_h=FUR["sill_h"],
                     pocket={"width": 0.13, "guide_h": 0.006}, lintel=False,
                     bolt_z=0.075, bolt_len=0.06, bolt_knob=(0.05, 0.040), handle_from_hinge=0.105,
                     # c1e (g10 full chain +17, S8): the two-hand close left the leaf 1.18 deg open (truth; the pole camera
                     # read -1.7, its bias ~2 deg), inside the judge's 2 deg shut band, so its free-edge front corner stood
                     # 4.0 mm toward the robot, past the rod's 2 mm gap: the rod's end met the leaf edge after 4 mm of its
                     # 30 mm throw on all 6 tries (z1 from K6: leaf 0.47 deg, corner 1.6 mm, rod drawn). 6 mm gap: the rod
                     # draws for any leaf up to 1.77 deg (inside the 2 deg shut band) and holds the leaf below 2 deg
                     bolt_gap=0.006)
    rack = MP.cooling_rack(RACK_C, deck_z=DECK, size=(0.08, COUPON[1] + 0.03), top_h=0.014, stops="none", solid=True,
                           open_side="+x", bridge_to=FUR["front_x"] + 0.02)
    # side rails on the loading shelf in line with the hearth pocket's guides (inner faces 65 mm off the centre line, 6 mm
    # tall, from the shelf's front to the pocket): the pushed coupon turned under the push stick and jammed at the
    # pocket's mouth (x10 K6 seed 17: 14 mm toward +y; x12: turned 30 deg). A loading channel, as on a furnace's
    # charging plate; the push stick's and rake's heads ride 8 mm up, over the rails
    pk = fur["info"]["pocket"]
    for sy in (-1.0, 1.0):
        rack["static"].append({"size": [round(pk["x0"] - 0.468, 4), 0.008, 0.004],
                               "at": [round((pk["x0"] + 0.468) / 2, 4), round(FUR["center_y"] + sy * (pk["width"] / 2 + 0.004), 4),
                                      round(PLATE_TOP + 0.002, 4)],
                               "color": "#a8977a", "density": 0.0, "collide": True, "cm": "loading channel rail"})
    # the rack's top plate stood 0.5 mm below the loading plate and hearth (0.7995 vs 0.800): the pushed coupon's
    # leading edge caught on that step (x6 K6: it stopped with its front face at x 0.546, the step at 0.545; x8: 0.565
    # after a second stroke). One level: the plate's top at the hearth's 0.800
    for bx in rack["static"]:
        if str(bx.get("cm", "")).startswith("cooling rack top plate"):
            z0 = bx["at"][2] - bx["size"][2] / 2
            bx["size"] = [bx["size"][0], bx["size"][1], round(PLATE_TOP - z0, 5)]
            bx["at"] = [bx["at"][0], bx["at"][1], round((PLATE_TOP + z0) / 2, 5)]
    # the runway (see RUN): between the channel rails / pocket guides, from the rack plate's back edge to the back wall
    rx0, rx1 = RACK_C[0] - 0.04, FUR["front_x"] + FUR["depth"]
    rack["static"].append({"size": [round(rx1 - rx0, 4), round(pk["width"] - 0.001, 4), 0.010],
                           "at": [round((rx0 + rx1) / 2, 4), FUR["center_y"], round(RACK_TOP - 0.005, 5)],
                           "color": "#c9b79a", "density": 0.0, "collide": True,
                           "cm": "loading runway (one setter slab, shelf to hearth: no seams under the push)"})
    # its tail behind the shelf, under the push stick's head set-down (x 0.444): the head came down 10-16 mm lower than
    # planned (the stick sits low in the pinch) and stopped on the shelf's back edge at x 0.465 (y3 K6, both seeds:
    # 12 of 168 mm); it now lands on the runway and slides along it (TESTED cell's wall 3 mm clear)
    rack["static"].append({"size": [0.045, 0.10, 0.010], "at": [round(rx0 - 0.0225, 4), FUR["center_y"], round(RACK_TOP - 0.005, 5)],
                           "color": "#c9b79a", "density": 0.0, "collide": True, "cm": "loading runway tail"})
    stand = MP.probe_stand(STAND, deck_z=DECK, cell=0.030, depth=0.010, wall=0.006, colors=[h["ring"] for h in HOLES])
    tested = MP.tray(TESTED_C, deck_z=DECK, inner=(COUPON[1] + 0.014, COUPON[0] + 0.014), wall_h=0.015,
                     label_rgb="#3a8a4a", name="TESTED cell")
    retest = MP.tray(TRAY_C, deck_z=DECK, inner=(COUPON[1] + 0.04, COUPON[0] + 0.04), wall_h=0.010,
                     label_rgb="#e0b322", name="receiving / RETEST tray")
    if GUIDE:
        rack["static"].append({"size": [COUPON[0], COUPON[1], GUIDE_HOLDER_H], "at": [GUIDE_REST[0], GUIDE_REST[1],
                               round(DECK + GUIDE_HOLDER_H / 2, 5)], "color": "#5b6167", "density": 0.0, "collide": True,
                               "cm": "guide plate holder (the coupon's top face size)"})
    lab = MP.merge(fur, rack, stand, tested, retest)
    coupon = MP.holed_specimen("coupon", size=COUPON, density=COUPON_KG_DENS, holes=HOLES, band_rgb=(BAND_INSTR if INSTRUMENTED else BAND), band_end=1,
                                lead_in=True, clearance=FIT_CLR, chamfer=FIT_CH)   # the kit pin-in-jig socket per bore
    probes = {f"probe_{h['ring']}": MP.probe(f"probe_{h['ring']}", hub_color=MP.RING[h["ring"]], **PROBE) for h in HOLES}
    push = rake(reach=0.18, head_w=0.09, head_h=0.055, head_t=0.006, tines=False, grip_color="#2f5f8a")
    # a steel counterweight foot (was hollow rubber): the stick's centre of mass sat 87 mm ahead of the grip post and
    # the stick pitched ~20 deg head-down in the pinch at the lift (y1 K6 seed 17, prop watch: its origin moved 30 mm
    # back as it rose); the drooping head swept the coupon on the carry and stopped on the channel rail's end at the
    # stroke (it moved 27 of 168 mm). Head 90 mm wide (was 110): 20 mm clear of each rail with the stick off by 13 mm
    from tasks.kit.tooluse import STEEL, mass_props as _mp   # noqa: PLC0415
    for bx in push["boxes"]:
        if str(bx.get("cm", "")).startswith("foot"):
            bx["density"], bx["cm"] = STEEL, "foot (steel counterweight, rubber-capped)"
    push.update(_mp(push["boxes"]))
    # a flat hoe blade (tines landed on the coupon); its shaft 90 mm up: at 70 mm it cleared the seated probes' hubs (57 mm)
    # by 13 mm only and the probes were knocked off the coupon on the pull (x1 K10 seed 17, and 3 K10 rows before)
    rk = rake(reach=0.26, head_w=0.10, head_h=0.09, head_t=0.006, tines=False)
    # the rake's steel counterweight foot too (as the push stick's): y6 K10 +16 / +17 (08a4169d) raked the coupon onto
    # the rack, then set the rake down ~6 cm off its rest toward -y and it fell off the bench (prop watch t 47-50 s): its
    # centre of mass sat 133 mm ahead of the grip post and it turned in the pinch
    # c1d: y11 (K10 +16/+17) tried a lighter balanced rake (0.41 kg, centre of mass 7 mm ahead): no roll on the carry,
    # but the head rode up over the coupon in the stroke on both seeds (the steel foot's head-down moment kept it on the
    # hearth). Back to the steel foot; the roll on the carry (y8 / y10 +16: post 67 mm off the hand's line) is cut by a
    # deeper grip on the post instead (tool grip_depth 40 mm, was 25: the pads nearer the rake's centre of mass)
    for bx in rk["boxes"]:
        if str(bx.get("cm", "")).startswith("foot"):
            bx["density"], bx["cm"] = STEEL, "foot (steel counterweight, rubber-capped)"
    rk.update(_mp(rk["boxes"]))

    parts_txt = [stock, store, cab, drw,
                 MP.orb_static_part("matlab_fixtures", lab["static"], comment="Materials-lab fixtures (tasks.kit."
                                    "matlab_parts): the kit-built box furnace's carcass, hearth pocket and bolt guides, "
                                    "the loading shelf / cooling rack, the probe stand, the TESTED cell, the receiving "
                                    "(RETEST) tray")]
    for n, g in lab["parts"].items():
        parts_txt.append(orb_part(n, g, mu=(0.4, 0.35), restitution=0.1, comment=f"{n} (tasks.kit.matlab_parts)"))
    parts_txt.append(orb_part("coupon", coupon, mu=(0.6, 0.5), comment="IFB test coupon 60 x 110 x 45 mm with three "
                              "pre-made square bores (PROXY for drilled holes), red / yellow / blue depth rings, a red "
                              "band on its marked (+y) end"))
    for n, g in probes.items():
        parts_txt.append(orb_part(n, g, mu=(0.5, 0.4), comment=f"{n}: rigid thermocouple PROXY (square ceramic "
                                  "insulator, coloured cold hub; the lead is drawn only)"))
    if GUIDE:
        guide = MP.guide_plate("guide_plate", host=(COUPON[0], COUPON[1]), hole_dy=[h["dy"] for h in HOLES], sec=PROBE["sec"],
                             # c1f: a CONCENTRIC jig (a drill-jig style locating plate registered on the coupon's top edges:
                             # skirt 0.3 mm a side; each hole a 5 mm funnel, 5 mm (x) / 4 mm (y) wide, over a 5 mm straight
                             # guide bush 0.5 mm a side, concentric with its bore): was 1.5 mm skirt, 1.5 mm hole over 2 mm
                             clr=0.0005, skirt_clr=0.0003, straight=0.005, lead_x=0.005, lead_y=0.004)
        parts_txt.append(orb_part("guide_plate", guide, mu=(0.5, 0.4), comment="probe-seating guide plate (drilled ceramic "
                                  "jig: a funnel over each bore, a flared skirt round the coupon's top; card change Dec 2)"))
    parts_txt.append(orb_part("push_stick", push, comment="push stick (tasks.kit.tooluse.rake, tines=False)"))
    parts_txt.append(orb_part("furnace_rake", rk, comment="furnace rake (tasks.kit.tooluse.rake)"))

    inst = ['    instance(openyam_bench(lift_height = openyam_spec.lift_base.stage_height), id = "bench", at = [0 m, 0 m, 0 m]),',
            '    instance(part.stock_rack, id = "stock_rack", at = [0, 0, 0] m, body = "static"),',
            '    instance(part.upholstery_store, id = "upholstery_store", at = [0, 0, 0] m, body = "static"),',
            '    instance(part.notions_cabinet, id = "notions_cabinet", at = [0, 0, 0] m, body = "static"),',
            '    instance(part.matlab_fixtures, id = "matlab_fixtures", at = [0, 0, 0] m, body = "static"),',
            f'    instance(part.drawer, id = "drawer", at = [{DRAWER_C[0]:.4f}, {DRAWER_C[1]:.4f}, {DRAWER_C[2]:.4f}] m, body = "dynamic"),']
    for n, g in lab["parts"].items():
        at = g["at"]
        inst.append(f'    instance(part.{n}, id = "{n}", at = [{at[0]:.4f}, {at[1]:.4f}, {at[2]:.4f}] m, body = "dynamic"),')
    coupon_drawer = [DRAWER_C[0] - 0.033, DRAWER_C[1], round(DRAWER_C[2] - 0.031 + COUPON[2] / 2 + 0.0005, 4)]
    inst.append(f'    instance(part.coupon, id = "coupon", at = [{coupon_drawer[0]:.4f}, {coupon_drawer[1]:.4f}, '
                f'{coupon_drawer[2]:.4f}] m, body = "dynamic"),')
    sf = stand["info"]["floor_z"]
    for (n, g), xy in zip(probes.items(), STAND):
        inst.append(f'    instance(part.{n}, id = "{n}", at = [{xy[0]:.4f}, {xy[1]:.4f}, {sf + PROBE["length"] / 2 + 0.0005:.4f}] m, '
                    'body = "dynamic"),')
    guide_at = [GUIDE_REST[0], GUIDE_REST[1], round(DECK + GUIDE_HOLDER_H + 0.005 + 0.0005, 4)]
    if GUIDE:
        inst.append(f'    instance(part.guide_plate, id = "guide_plate", at = [{guide_at[0]:.4f}, {guide_at[1]:.4f}, '
                    f'{guide_at[2]:.4f}] m, body = "dynamic"),')
    inst.append(f'    instance(part.push_stick, id = "push_stick", at = [{PUSH_REST[0]}, {PUSH_REST[1]}, {DECK}] m, body = "dynamic"),')
    inst.append(f'    instance(part.furnace_rake, id = "furnace_rake", at = [{RAKE_REST[0]}, {RAKE_REST[1]}, {DECK}] m, body = "dynamic"),')
    orb_txt = (f"# {TID} (L13 chain 1A, jh-l13-suite-c1): storage-material coupon thermal cycle on a kit-built box furnace.\n"
               "# Built by scratch/jh-l13-suite-c1/gen_t1301.py from T994's admitted room (T931's upholsterer's store rack,\n"
               "# its notions cabinet and drawer moved left; the kit tray, tote, cord roll and job sheet removed) plus the\n"
               "# materials-lab parts of tasks/kit/matlab_parts.py. NO LIMITS anywhere: every joint has no limit, stops\n"
               "# are geometry (task.json articulated).\n\n"
               'include "../../orb/anvil-openyam"\n\n'
               'site "materials_lab_bench" {\n  floor = [8, 6] m\n  color = "#7e7a72"\n}\n\n'
               + "\n".join(parts_txt) + "\n"
               + "fn t1301_scene() -> scene {\n  return compose(\n" + "\n".join(inst) + "\n"
               '    label = "materials-lab bench: furnace thermal cycle",\n  )\n}\n'
               'output "scene" {\n  prefix = ""\n  label  = "T1301 materials-lab bench"\n  value  = t1301_scene()\n}\n\n'
               + tail_lights + "\n\n" + seam)
    (out / "scene.orb").write_text(orb_txt)

    # ---------------------------------------------------------------- task.json
    t = {k: copy.deepcopy(v) for k, v in base.items() if k not in ("validation", "jane_smoke", "scene_sha256", "realism",
                                                                    "pad_pairs", "dressing_local", "finishes")}
    fi = fur["info"]
    d = fi["door"]
    b = fi["bolt"]
    mouths = [[RACK_X + m["dx"], RACK_C[1] + m["dy"], RACK_TOP + COUPON[2]] for m in coupon["mouths"]]
    hearth_z = fi["hearth_z"] + RUN              # on the runway
    t.update({
        "id": TID, "title": "Thermal-cycle a storage-material test coupon in the box furnace",
        "family": 9, "domain": "materials-lab", "origin": "l13-suite", "authored_for": 13, "pool": "draft",
        "setting": "Materials-lab test bench (an upholsterer's store rack's top deck refitted as a lab bench): a small "
                   "kit-built box furnace with a side-hinged door and a barrel bolt on its right, a loading shelf / "
                   "cooling rack level with its hearth in front of it, a steel sample cabinet with one drawer on the "
                   "left, a receiving tray, a probe stand with three thermocouple probes, a TESTED cell, a push stick "
                   "and a furnace rake on their rests.",
        "objects": ["test coupon: insulating firebrick (IFB), 60 x 110 x 45 mm, about 0.21 kg, three pre-made square "
                    "bores in its top face with red / yellow / blue depth rings, a red band on its marked end; lying in "
                    "the sample drawer",
                    "three thermocouple probes: rigid square ceramic insulators 20 x 20 x 37 mm with a red / yellow / "
                    "blue cold hub, standing in the probe stand",
                    "box furnace: chamber 170 mm wide behind a side-hinged door (handle on the right), barrel bolt on "
                    "the right, hearth pocket inside; the hearth is beyond the hand (push stick in, rake out)",
                    "push stick (180 mm reach) and furnace rake (260 mm reach) on their rests on the right"],
        "goal": "In this order: drawer open; coupon in the receiving tray; drawer closed; furnace door open; coupon on "
                "the loading shelf with its marked (red-banded) end to the left; each probe seated in the bore of its colour; "
                "coupon pushed into the hearth pocket, push stick home; door closed; bolt drawn (the program starts); "
                "the program runs with the door shut and bolted; bolt back and door open after the program; coupon "
                "raked out onto the cooling rack, rake home; the three probes back in the stand by their cold hubs; the "
                "cool-down; the coupon in the TESTED cell if the run was valid, else back in the receiving tray.",
        "work_order": "Materials lab, furnace bench: thermal-cycle the IFB test coupon. Open the sample cabinet's drawer, "
                      "take the coupon out into the receiving tray and close the drawer. Open the furnace door. Set the "
                      "coupon on the loading shelf in front of the furnace with its red-banded end to the left. Seat "
                      "the three thermocouple probes from the stand, each in the bore with the ring of its own colour. "
                      "Push the coupon into the hearth with the push stick and put the stick back. Close the door and "
                      "draw the bolt: that starts the program (it shows 1 s per 10 min; this program runs 15 to 25 s). "
                      "Keep the door shut until it ends. Then draw the bolt back, open the door and rake the coupon out "
                      "onto the cooling rack, rake back on its rest. The coupon and the probe sheaths are hot: touch the "
                      "probes only by their cold coloured hubs and the coupon only with the tools until it has cooled "
                      "(8 to 12 s on the rack). Put the probes back in the stand, wait for the cool-down, then set the "
                      "coupon in the TESTED cell, or back in the receiving tray if the run was not valid.",
        "station_label": "Exowatt Austin materials lab, furnace bench",
        "horizon_s": 900.0, "episode_timeout_s": 7200,
        "conditions": ["nominal"], "challenges": [],
        "backend": {"nominal": "isaac"},
        "routine": f"tasks.{TID}.routine:Routine", "gt": f"tasks.{TID}.gt:score",
        "hero": {"eye": [1.15, -0.85, 1.3], "target": [0.5, -0.12, 0.84], "hfov_deg": 52},
        # dressing level 4 on the admitted site workshop (overseer ruling 12:24Z Dec 2, before the first canary window):
        # regen.sh runs tasks.kit.realism.level3 / level4, which write l3_key / l4_key / l4_parts into this block
        "dressing_level": int(os.environ.get("T1301_LEVEL", "4")), "realism": {"site": "workshop", "iteration": 1},
    })
    if INSTRUMENTED:   # the ruled fallback: the coupon arrives instrumented (see INSTRUMENTED)
        t["objects"][0] = t["objects"][0].replace("a red band on its marked end; lying in the sample drawer",
                                                  "a green band on its marked end; lying in the sample drawer, instrumented: "
                                                  "a thermocouple probe seated in each bore")
        t["objects"][1] = ("three thermocouple probes: rigid square ceramic insulators 20 x 20 x 37 mm with a red / yellow / "
                           "blue cold hub, seated in the coupon's bores; an empty probe stand")
        t["setting"] = t["setting"].replace("a probe stand with three thermocouple probes", "an empty probe stand")
        t["goal"] = t["goal"].replace("each probe seated in the bore of its colour",
                                      "each probe checked and pressed home in its bore")
        t["work_order"] = t["work_order"].replace(
            "Seat the three thermocouple probes from the stand, each in the bore with the ring of its own colour. ",
            "The coupon came instrumented: check that each of its three thermocouple probes is seated in its bore and "
            "press home, by its cold hub, any probe that stands proud. ")
        for k in ("goal", "work_order", "setting"):
            t[k] = t[k].replace("red-banded", "green-banded")
        for k in ("goal", "work_order"):
            assert "seated in the bore of its colour" not in t[k] and "from the stand, each" not in t[k], k
    t["layout"] = {"items": {
        "drawer": {"at": DRAWER_C, "yaw_deg": 0},
        "coupon": {"at": coupon_drawer, "yaw_deg": 90, "jitter_xy": [0.002, 0.006], "jitter_yaw_deg": 3},
        **({n: {"at": [xy[0], xy[1], round(sf + PROBE["length"] / 2 + 0.0005, 4)], "yaw_deg": 0}
            for n, xy in zip(probes, STAND)} if not INSTRUMENTED else
           {n: {"at": [round(m["dx"], 4), round(m["dy"], 4),
                       round(coupon_drawer[2] - 0.0005 + COUPON[2] / 2 - 0.025 + PROBE["length"] / 2 + 0.0003, 4)],
                "rel": "coupon", "yaw_deg": 0} for n, m in zip(probes, coupon["mouths"])}),
        "push_stick": {"at": [*PUSH_REST, DECK], "yaw_deg": 0, "jitter_xy": [0.004, 0.004], "jitter_yaw_deg": 2},
        "furnace_rake": {"at": [*RAKE_REST, DECK], "yaw_deg": 0, "jitter_xy": [0.004, 0.004], "jitter_yaw_deg": 2},
        **({"guide_plate": {"at": guide_at, "yaw_deg": 0, "jitter_xy": [0.0008, 0.0008], "jitter_yaw_deg": 0.5}}
           if GUIDE else {}),
        **{n: {"at": g["at"], "yaw_deg": 0} for n, g in lab["parts"].items()},
    }, "conditions": {}}
    drawer_art = copy.deepcopy(base["articulated"][0])
    drawer_art.update({"id": "sample_drawer", "anchor": DRAWER_C,
                       "affordances": {"handle": [HANDLE_CLOSED[0], HANDLE_CLOSED[1], 0.846]}})
    t["articulated"] = [drawer_art] + lab["articulated"]
    door_id, bolt_id = "furnace_door", "furnace_bolt"
    t["station_objects"] = []

    # the kit's masters list the long side first (the kit's in-hand turn reads size[0] as the item's length)
    cyl = {"name": "coupon", "size": [COUPON[1], COUPON[0], COUPON[2]], "mass": round(coupon["mass"], 4), "mu": 0.6,
           "faces": [2]}
    # with the probes seated their hubs stand 12 mm proud: the tool stages see the coupon that tall
    cylp = {**cyl, "size": [COUPON[1], COUPON[0], round(COUPON[2] + PROBE["length"] - 0.025, 4)]}
    # instrumented: the carried coupon has its probes in. f13 (nominal +16): in the drawer the pole camera saw the top
    # merged with the seated hubs (104 x 60, 57 mm), in the tray the proud hub (22 mm over the top, past the kit's 20 mm
    # edge split) cut it to 84 x 60 at 62 mm and the place was not verified. With a 30 mm edge split (S2, S4) the whole
    # top merges with every hub: 57-67 mm; a 60 mm master matches that within the kit's height band (12 mm)
    cylc = {**cyl, "size": [COUPON[1], COUPON[0], 0.060]} if INSTRUMENTED else cyl
    st = []
    st.append({"name": "open_drawer", "routine": "tasks.kit.articulated:make_articulated", "cfg": {
        "target": {"name": "drawer", "size": [0.11, 0.014, 0.067], "mass": 1.1, "mu": 0.4, "faces": [2]},
        "pick": {"center": [HANDLE_CLOSED[0] - 0.06, HANDLE_CLOSED[1]], "half": [0.085, 0.07], "surface_z": DECK},
        "articulated": {"dir": [-1.0, 0.0], "closed_xy": HANDLE_CLOSED, "goal_m": PULL, "over_m": 0.008, "tol_m": 0.006,
                        "load_kg": 3.0, "retreat_m": 0.08},
        "grip_depth": 0.011, "top_band": 0.004, "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    open_c = [coupon_drawer[0] - PULL, coupon_drawer[1]]
    st.append({"name": "coupon_to_tray", "routine": "tasks.kit.routine:PickPlace", "cfg": {
        "target": cylc, "pick": {"center": open_c, "half": [0.07, 0.05], "surface_z": DRAWER_C[2] - 0.031},
        "place": {"center": TRAY_C, "half": [0.004, 0.004], "surface_z": DECK + 0.004, "drop_clear": 0.008,
                  "item_yaw_deg": [0, 180]},
        "place_check": {"center": TRAY_C, "half": [0.075, 0.05], "surface_z": DECK + 0.004},
        "grip_depth": 0.04, "retries": 2, "wide_m": 0.05, "lift_m": 0.1, "look_height": 0.3,
        **({"edge_m": 0.03} if INSTRUMENTED else {})}})
    st.append({"name": "close_drawer", "routine": "tasks.kit.articulated:make_articulated", "cfg": {
        "target": {"name": "drawer", "size": [0.11, 0.014, 0.067], "mass": 1.1, "mu": 0.4, "faces": [2]},
        "pick": {"center": [HANDLE_CLOSED[0] - PULL + 0.03, HANDLE_CLOSED[1]], "half": [0.105, 0.07], "surface_z": DECK},
        "articulated": {"dir": [1.0, 0.0], "closed_xy": [HANDLE_CLOSED[0] - PULL, HANDLE_CLOSED[1]],
                        "goal_m": PULL - 0.004, "over_m": 0.004, "tol_m": 0.006, "load_kg": 3.0, "retreat_m": 0.08},
        "grip_depth": 0.011, "top_band": 0.004, "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    hinged = {"axis_pt": d["axis_pt"], "axis": d["axis"], "closed": d["closed_handle"], "goal_deg": 82.0, "over_deg": 2.0,
              "tol_deg": 6.0, "step_deg": 6.0, "min_turn_deg": 8.0, "arms": ["left", "right"], "outer": [-1.0, 0.0],
              "side_margin_m": 0.05, "load_kg": 2.0, "retreat_m": 0.08,
              "door": {"width": d["width"], "height": d["height"], "thick": d["thick"], "bottom_z": d["bottom_z"],
                       "leaf_dir": d["leaf_dir"][:2]}, "tol_hi_deg": 30.0}
    door_t = {"name": door_id, "size": [0.10, 0.014, round(d["closed_handle"][2] + 0.007 - DECK, 4)], "mass": round(fur["parts"][door_id]["mass"], 3), "mu": 0.4,
              "faces": [2]}
    dpick = {"center": [d["closed_handle"][0] - 0.03, d["closed_handle"][1] + 0.06], "half": [0.09, 0.14], "surface_z": DECK}
    # instrumented: the coupon in the tray has its red hub 67 mm up at x 0.38, inside the door's look region (x from
    # 0.377): f15 nominal +16 "handle not seen" twice; the region starts at x 0.397 (the closed handle is at 0.497)
    dpick_o = ({"center": [round(dpick["center"][0] + 0.005, 4), dpick["center"][1]], "half": [0.075, dpick["half"][1]],
                "surface_z": dpick["surface_z"]} if INSTRUMENTED else dpick)
    st.append({"name": "open_door", "routine": "tasks.kit.articulated:make_hinged", "cfg": {
        "target": door_t, "pick": dpick_o, "hinged": hinged, "lift_m": 0.06, "grip_depth": 0.011, "top_band": 0.004,
        "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    st.append({"name": "coupon_to_shelf", "routine": f"tasks.{TID}.routine:ShelfTurn", "cfg": {
        "target": cylc, "pick": {"center": TRAY_C, "half": [0.08, 0.06], "surface_z": DECK + 0.004},
        "place": {"center": [RACK_X, RACK_C[1]], "half": [0.002, 0.002], "surface_z": RACK_TOP, "drop_clear": 0.006},
        "place_check": {"center": [RACK_X, RACK_C[1]], "half": [0.03, 0.05], "surface_z": RACK_TOP},
        "turn": {"end_rgb": (BAND_INSTR_RGB if INSTRUMENTED else [184, 50, 42]), "end_yaw_deg": 90, "tol_deg": 40},
        # carried over the open door's top edge (905 mm): at 0.1 m the coupon met the leaf and swung it shut
        "grip_depth": 0.04, "retries": 2, "wide_m": 0.05, "lift_m": 0.16, "look_height": 0.3,
        **({"edge_m": 0.03} if INSTRUMENTED else {})}})
    if GUIDE:
        # regions take the whole plate (p1 K3: a 40 mm square region clipped the 119 mm plate to 40 mm: not matched)
        # the pole camera sees the plate as its 10 mm slab over what shows through its holes (g1 K3: the holder's top
        # read as the support, the plate 11 mm tall, "not found" as a 20 mm item): the kit item is the slab on its seat
        # k1 K3: with the holder's top as the region's support the plate's own top (10 mm up, inside the 12 mm support
        # band) became the support and the plate vanished: the kit item is the plate on its seat, 55 mm over the shelf
        # (coupon 45 + slab 10) or over the deck (holder 45 + slab 10), the same either way
        gt_ = {"name": "guide_plate", "size": [round(guide["size"][1], 4), round(guide["size"][0], 4),
                                               round(COUPON[2] + 0.010, 4)],
               "mass": round(guide["mass"], 4), "mu": 0.5, "faces": [2]}
        g_on = RACK_TOP                                         # the coupon's support (the shelf)
        g_rest = DECK                                           # the holder's (the deck level)
        st.append({"name": "guide_on", "routine": f"tasks.{TID}.routine:GuidePlace", "cfg": {
            "target": gt_, "pick": {"center": GUIDE_REST, "half": [0.045, 0.072], "surface_z": g_rest},
            "place": {"center": [RACK_X, RACK_C[1]], "half": [0.002, 0.002], "surface_z": g_on, "drop_clear": 0.003,
                      "item_yaw_deg": [90]},
            "place_check": {"center": [RACK_X, RACK_C[1]], "half": [0.045, 0.072], "surface_z": g_on},
            "host": {"center": [RACK_X, RACK_C[1]], "half": [0.05, 0.08], "surface_z": RACK_TOP,
                     "size": [COUPON[1], COUPON[0]], "max_shift_m": 0.03},
            "grip_depth": 0.004, "retries": 2, "wide_m": 0.03, "lift_m": 0.08, "look_height": 0.3}})
    for (n, g), h, mo in zip(probes.items(), HOLES, mouths):
        st.append({"name": f"seat_{n}", "routine": f"tasks.{TID}.routine:Insert", "cfg": {
            "target": {"name": n, "size": [PROBE["sec"], PROBE["sec"], PROBE["length"]], "mass": round(g["mass"], 4),
                       "mu": 0.5, "faces": [2]},
            "pick": {"center": STAND[list(probes).index(n)], "half": [0.014, 0.014], "surface_z": sf},
            "place": {"center": mo[:2], "half": [0.002, 0.002], "surface_z": mo[2], "drop_clear": 0.004,
                      "item_yaw_deg": [0, 90]},
            "place_check": {"center": mo[:2], "half": [0.02, 0.02], "surface_z": mo[2]},
            "fit": {"name": "bore", "part": [PROBE["sec"], PROBE["sec"], PROBE["length"]], "clearance": FIT_CLR,
                    "depth": h["depth"], "chamfer": FIT_CH, "wall": 0.0145, "base": 0.02, "symmetry_deg": 90.0,
                    "mouth": mo, "mouth_yaw_deg": 0.0, "approach_m": 0.008, "enter_m": 0.006, "press_over_m": 0.0005,
                    "cam_tol_m": 0.004, "presses": 2, "press_step_m": 0.001, "loose_m": 0.004, "follow_m": 0.003,
                    "grasp_correct": True},
            "host": {"center": [RACK_X, RACK_C[1]], "half": [0.05, 0.08], "surface_z": RACK_TOP,
                     "size": [COUPON[1], COUPON[0]], "along": h["dy"], "axis_deg": 90.0, "max_shift_m": 0.03},
            # held 12 mm into the bore before the loose release (enter_m; T917's 2.5 mm): the fingers only guide the
            # closing axis, and the 23 g probe let go 2.5 mm in tipped over the coupon's end every time (x1-x3 K3, 6
            # rows: its top 14 mm toward -y and 13 mm proud, whatever the grip or the clearance)
            # T917's grip (15 mm down the part): held by its 8 mm hub top only the 23 g probe hung tilted and its foot
            # met the bore's edge 6-10 mm off (x1 K3, both seeds: coupon dragged 15 mm, probe 14 mm proud). The probe
            # is cold here: the hand may hold it below the hub
            # x5 (held 12 mm in): unchanged, so the probe never enters: held near its top, the 23 g probe pivots in the
            # pinch (the hand lags 2.8 mm on the lead-in, the probe topples over the coupon's end). Held by its middle
            # (24 mm down, fingertips 3 mm over the stand's top) it hangs straight; held 6 mm into the bore
            # loose release 4 mm past the faces (was 1.5): after the held entry the probe's foot sits on the countersink
            # 2-4 mm off the axis (x13 K3 seed 16: yellow 3.3 mm off in y, the 1.5 mm loose gap held it there on the
            # slope and it toppled when the hand opened); 4 mm lets the slope centre it, the pads still keep it upright
            "grip_depth": 0.024, "retries": 2, "wide_m": 0.03, "lift_m": 0.08, "look_height": 0.3, "hm_res": 0.002, "edge_m": 0.008,
            "top_band": 0.004}})
    if INSTRUMENTED:
        # check and press (the ruled fallback): the probe is in its bore already; the pole camera reads its hub's
        # height over the bore (InsertFit.verify_place), and a hub standing proud is pressed home (Insert.press: the
        # hand closed over the hub, straight down to the seated height), up to 3 presses, deeper each time
        for x in st:
            if x["name"].startswith("seat_"):
                c = x["cfg"]
                c["check_only"] = True
                c["fit"].update({"presses": 3, "press_step_m": 0.001})
                c["say"] = "check the probe's seat; press its hub home if it stands proud"
    if GUIDE:
        # through the plate: the probe comes down over the plate's top (16 mm over the coupon's), is held into the
        # plate's funnel to 1 mm over the coupon's top (its fingertips 4 mm over the plate), then the loose release
        # (the plate's hole and the coupon's countersink centre it); the coupon is found as the plate seen on it
        for x in st:
            if x["name"].startswith("seat_"):
                c = x["cfg"]
                c["place"]["drop_clear"] = 0.016
                # held only into the funnel's top (tip 8 mm over the coupon's top), then the loose release: held down
                # to 1 mm over it the probe pivoted in the pinch on the funnel's slope and stood on the rim between two
                # holes, 10-13 mm off along the axis (k3 K3 +16 / +17, dyn-7)
                # k4 (prop watch): held into the funnel's top the probe sat 4-6 mm off in the pads and caught on the slope
                # where the x and y lead-ins meet; now let go 2 mm over the plate's top in a wide loose guide (6 mm), the
                # hand following 6 mm down: the probe drops into the funnel and the plate's hole stands it up
                # k5: let go over the plate the probe dropped tilted and wedged between the plate's hole and the coupon's
                # countersink (top 18-20 mm proud, both seeds). Held by its top (10 mm down) the plate's hole now guides
                # its foot while the hand pushes it 8 mm into the coupon's bore (fingertips 9 mm over the plate)
                c["fit"].update({"approach_m": 0.016, "enter_m": 0.008, "loose_m": 0.004, "follow_m": 0.003})
                c["grip_depth"] = 0.010
                # c1d fix round 2 (k9 +16, sim truth: aimed at the perceived mouth all three feet entered within 0.7 mm;
                # red seated; yellow / blue let go 7-8 mm into the bore tipped 9-22 deg (a 20 mm probe 8 mm into a 21.5 mm
                # bore can tip ~10 deg) and jammed there): held 16 mm into the bore (tip <= 5 deg) by its hub (8 mm down:
                # the fingertips then end 3 mm over the plate) and a tight loose guide (1.5 mm) on the way down
                c["fit"].update({"enter_m": 0.016, "loose_m": 0.0015})
                c["grip_depth"] = 0.008
                # the hand turned so its fingers close along the bore row (world y; the finger axis is the hand's y): the
                # pads then fix the probe's y, the free axis in the pads is x, where the plate's lead-in is 8 mm (5 mm
                # along y): k4-k6 the probe's foot met the y lead-in 1.5-6 mm off and wedged, every row
                c["fit"]["hand_yaw_deg"] = 0.0
                c["go_on"] = True      # S5 degrades on the card: an unseated probe is left, the job goes on
                c["host"]["size"] = [gt_["size"][0], gt_["size"][1]]
                c["host_across_from_wrist"] = True
                # c1d measurement (k8): descent, correction and insertion aim at the perceived mouth (routine.Insert)
                c["aim_place_at_mouth"] = True
        st.append({"name": "guide_off", "routine": "tasks.kit.routine:PickPlace", "cfg": {
            "target": gt_, "pick": {"center": [RACK_X, RACK_C[1]], "half": [0.045, 0.072], "surface_z": g_on},
            # c1d (k10 +16, g2 both seeds): 'no straight-line path (descend to release)' to 3 mm over the holder (the right
            # arm reaches the plate there only from ~0.835 m); let go 12 mm over it: the flared skirt seats the plate
            "place": {"center": GUIDE_REST, "half": [0.002, 0.002], "surface_z": g_rest, "drop_clear": 0.012,
                      "item_yaw_deg": [90, 270]},
            "place_check": {"center": GUIDE_REST, "half": [0.045, 0.072], "surface_z": g_rest},
            "grip_depth": 0.004, "retries": 2, "wide_m": 0.03, "lift_m": 0.08, "look_height": 0.3}})
    near = RACK_X - COUPON[0] / 2
    # c1d g9 (full chain +16): S5 degraded (yellow left 17 mm proud, as the card allows) and the push's look then found no
    # coupon (its top merged with the proud hub, 74 mm): the tool stages see the coupon with its probes as one top (30 mm
    # edge split) and match 57-74 mm (a 62 mm master), so the job goes on past a degraded S5
    cylt = {**cylp, "size": [COUPON[1], COUPON[0], 0.062]}
    st.append({"name": "push_in", "routine": f"tasks.{TID}.routine:HearthPush", "cfg": {
        "edge_m": 0.03,
        "target": cylt, "pick": {"center": [RACK_X, RACK_C[1]], "half": [0.06, 0.08], "surface_z": RACK_TOP},
        "place": {"center": [HEARTH_X, RACK_C[1]], "half": [0.05, 0.07], "surface_z": hearth_z},
        "tool": {"name": "push_stick", "mode": "push", "home": {"center": PUSH_REST, "half": [0.05, 0.05], "surface_z": DECK,
                                                               "yaw_deg": 0},
                 "post": push["post"], "reach": 0.18, "head_t": 0.006, "head_w": 0.09, "face_pull": push["face_pull"],
                 "face_push": push["face_push"], "grip_depth": 0.025, "clear_m": 0.020, "behind_m": 0.025, "over_m": 0.0,
                 "lift_m": 0.06, "mass": round(push["mass"], 4), "mu": 0.6, "goal_xy": [HEARTH_X, RACK_C[1]],
                 "search": {"center": PUSH_REST, "half": [0.08, 0.06], "surface_z": DECK},
                 # the teacher's check: nothing coupon-tall left in the door's plane (routine.HearthPush)
                 "door_strip": {"center": [0.5675, RACK_C[1]], "half": [0.02, 0.05], "surface_z": RACK_TOP}},
        "retries": 2, "wide_m": 0.04, "look_height": 0.3}})
    # one stage from 82 deg, the right hand (at 90 deg only the left hand reaches the handle, and a door the left
    # hand left at 70 deg came back to 97 deg; at 82 the right hand has the handle over the whole turn)
    # S7 in two hands (reach11, the 85 mm furnace: the right hand reaches the handle at 0-82 deg but its base is on
    # the leaf's inner side above ~71 deg; the left reaches it at 60-82 deg): the left hand turns it 82 -> 60 deg (x2 K6: it reaches ~59-61 deg, no lower) (a
    # tight band: with tol_hi 30 a door at 97 deg had counted as done, w12), then the right hand 56 -> 0 (x1 K6: at 63 deg the right base was 2.7 cm in front of the leaf's plane, under the 5 cm margin; the right arm's base stays 5 mm in front of the leaf's plane up to ~63 deg)
    st.append({"name": "close_door_left", "routine": "tasks.kit.articulated:make_hinged", "cfg": {
        "target": door_t, "pick": {"center": [0.46, -0.06], "half": [0.08, 0.10], "surface_z": DECK},
        "hinged": {**hinged, "goal_deg": 60.0, "over_deg": 2.0, "tol_deg": 3.0, "tol_hi_deg": 3.0, "arms": ["left"]},
        "lift_m": 0.06, "grip_depth": 0.011, "top_band": 0.004, "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    st.append({"name": "close_door", "routine": "tasks.kit.articulated:make_hinged", "cfg": {
        "target": door_t, "pick": {"center": [0.47, -0.10], "half": [0.08, 0.10], "surface_z": DECK},
        "hinged": {**hinged, "goal_deg": 0.0, "over_deg": 3.0, "tol_hi_deg": 1.5, "arms": ["right"], "side_margin_m": 0.005}, "lift_m": 0.06, "grip_depth": 0.011, "top_band": 0.004,
        "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    bolt_t = {"name": bolt_id, "size": [b["knob"][0], 0.012, round(b["knob_free"][2] - DECK, 4)], "mass": round(fur["parts"][bolt_id]["mass"], 4), "mu": 0.4,
              "faces": [2]}
    kn = b["knob_free"]
    # c1d g2 (full chain +16 / +17, 6a137f34): S1-S7 passed in the judge on both seeds, then the bolt's pre-grasp failed the
    # lab's motor capacity check (right J1 thermal state 1.01 of its continuous rating after ~250 s of work, thermal
    # time constant 60 s; from a K6 start the same move passes): the right arm rests 45 s at its park first (a real
    # robot spec, not a limit of ours; the program has not started, nothing is judged in the wait)
    st.append({"name": "rest_arm", "routine": f"tasks.{TID}.routine:Wait", "cfg": {
        "target": cyl, "pick": {"center": [HEARTH_X, RACK_C[1]], "half": [0.05, 0.07], "surface_z": hearth_z},
        "wait_s": 45.0, "say": "the right arm rests before drawing the bolt (its motors' thermal state)"}})
    st.append({"name": "draw_bolt", "routine": "tasks.kit.articulated:make_articulated", "cfg": {
        "target": bolt_t, "pick": {"center": kn[:2], "half": [0.04, 0.04], "surface_z": DECK},
        "articulated": {"dir": b["dir"][:2], "closed_xy": kn[:2], "goal_m": b["throw"], "over_m": 0.003, "tol_m": 0.005,
                        "load_kg": 1.0, "retreat_m": 0.08},
        "grip_depth": 0.009, "top_band": 0.004, "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    st.append({"name": "program", "routine": f"tasks.{TID}.routine:Wait", "cfg": {
        "target": cyl, "pick": {"center": [HEARTH_X, RACK_C[1]], "half": [0.05, 0.07], "surface_z": hearth_z},
        "wait_s": PROGRAM_S[1] + 1.0, "say": "the program runs (the work order: 15 to 25 s); the door stays shut"}})
    st.append({"name": "draw_bolt_back", "routine": "tasks.kit.articulated:make_articulated", "cfg": {
        "target": bolt_t, "pick": {"center": [kn[0], kn[1] + b["dir"][1] * b["throw"]], "half": [0.04, 0.04], "surface_z": DECK},
        "articulated": {"dir": [-b["dir"][0], -b["dir"][1]], "closed_xy": [kn[0], kn[1] + b["dir"][1] * b["throw"]],
                        "goal_m": b["throw"] - 0.002, "over_m": 0.003, "tol_m": 0.005, "load_kg": 1.0, "retreat_m": 0.08},
        "grip_depth": 0.009, "top_band": 0.004, "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    st.append({"name": "reopen_door", "routine": "tasks.kit.articulated:make_hinged", "cfg": {
        "target": door_t, "pick": dpick, "hinged": hinged, "lift_m": 0.06, "grip_depth": 0.011, "top_band": 0.004,
        "retries": 3, "wide_m": 0.03, "look_height": 0.3}})
    st.append({"name": "rake_out", "routine": "tasks.kit.tooluse:make_tooluse", "cfg": {
        "edge_m": 0.03,
        "target": cylt, "pick": {"center": [HEARTH_X, RACK_C[1]], "half": [0.07, 0.08], "surface_z": hearth_z},
        # the check region takes the whole coupon (y12 K10 +16/+17: raked to x 0.4835, judged on the rack, but the
        # 60 x 100 mm region clipped its top to 36 mm across and the teacher's check failed, both seeds)
        "place": {"center": [RACK_X + 0.002, RACK_C[1]], "half": [0.05, 0.07], "surface_z": RACK_TOP},
        "tool": {"name": "furnace_rake", "mode": "pull", "home": {"center": RAKE_REST, "half": [0.05, 0.05], "surface_z": DECK,
                                                                 "yaw_deg": 0},
                 "post": rk["post"], "reach": 0.26, "head_t": 0.006, "head_w": 0.10, "face_pull": rk["face_pull"],
                 "face_push": rk["face_push"], "grip_depth": 0.040, "clear_m": 0.008, "behind_m": 0.025, "over_m": 0.0,
                 "lift_m": 0.12, "mass": round(rk["mass"], 4), "mu": 0.6, "goal_xy": [RACK_X + 0.002, RACK_C[1]],
                 "search": {"center": RAKE_REST, "half": [0.08, 0.06], "surface_z": DECK}},
        "retries": 2, "wide_m": 0.04, "look_height": 0.3}})
    for (n, g), mo, xy in zip(probes.items(), mouths, STAND):
        st.append({"name": f"withdraw_{n}", "routine": f"tasks.{TID}.routine:HubPick", "cfg": {
            # by the hub's colour (x2 K10 seed 18: the rake left the coupon a bore's pitch off, the red stage took the
            # yellow probe from the red bore's spot and the two ended in each other's cells)
            "target": {"name": n, "size": [PROBE["sec"], PROBE["sec"], PROBE["length"]], "mass": round(g["mass"], 4),
                       "mu": 0.5, "faces": [2], "colour": n.split("_", 1)[1]},
            "colours": {k: [int(MP.RING[k][i:i + 2], 16) for i in (1, 3, 5)] for k in ("red", "yellow", "blue")},
            "pick_row_first": True,
            # c1d: the hub's centre from the wrist camera straight above it before the grasp (routine.HubPick.look)
            "wrist_refine": True,
            # the whole coupon on the rack is looked over; the hub's colour picks the probe
            "pick": {"center": [RACK_X, RACK_C[1]], "half": [0.045, 0.075], "surface_z": mo[2] - h["depth"]},
            # c1d y13 K10 +16 / +17: the blue probe (the far cell) came down 5.8 mm toward +x of its cell on both seeds
            # (the arm's tracking there: red / yellow landed -1.5..-3.9 mm), met the cell's wall and was thrown 15 mm to
            # -x when the hand opened (out of its cell): a taught 5 mm offset for that cell only (the teacher's aim; the
            # judge's stand cell is unchanged)
            "place": {"center": ([round(xy[0] - 0.005, 4), xy[1]] if n == "probe_blue" else xy), "half": [0.001, 0.001],
                      "surface_z": sf, "drop_clear": 0.004, "item_yaw_deg": [0, 90]},
            "place_check": {"center": xy, "half": [0.03, 0.03], "surface_z": sf},
            "grip_depth": 0.007, "retries": 2, "wide_m": 0.03, "lift_m": 0.06, "look_height": 0.3, "top_band": 0.004,
            # the stand's top is 10 mm above the cell floor (the place's surface): within the kit's 12 mm support
            # tolerance it became the support, the standing probe was seen 27 mm tall, not 37, and the place was not
            # verified (w19 K10, the judge had it in its cell)
            "support_tol": 0.004,
            # the hub stands 12 mm proud of the coupon's top: split tops at 8 mm steps (the kit default, 20 mm, merges
            # the hub with the coupon into one blob that matches nothing)
            "edge_m": 0.008, "hm_res": 0.002}})   # 2 mm cells: the 20 mm top in the stand's cell survives the edge split
    st.append({"name": "cool_down", "routine": f"tasks.{TID}.routine:Wait", "cfg": {
        "target": cyl, "pick": {"center": [RACK_X, RACK_C[1]], "half": [0.05, 0.07], "surface_z": RACK_TOP},
        "wait_s": COOL_S[1] + 1.0, "say": "the coupon cools on the rack (the work order: 8 to 12 s)"}})
    # c1e g12 (full chain +17, S1-S13 passed): the rake left the coupon at x 0.470 (K10 rows: ~0.48), its near 15 mm
    # outside the look region (x from 0.455): the pole camera saw a 48 mm slice centred 9 mm off, the fingers closed on
    # its edge (24 mm, squeeze 1 N of 2.8 needed) and it never left the rack; the region now reaches x 0.425
    st.append({"name": "disposition", "routine": "tasks.kit.routine:PickPlace", "cfg": {
        "target": cyl, "pick": {"center": [RACK_X - 0.015, RACK_C[1]], "half": [0.065, 0.07], "surface_z": RACK_TOP},
        "place": {"center": TESTED_C, "half": [0.003, 0.003], "surface_z": DECK + 0.004, "drop_clear": 0.008,
                  "item_yaw_deg": [0, 180]},
        "place_check": {"center": TESTED_C, "half": [0.06, 0.04], "surface_z": DECK + 0.004},
        "grip_depth": 0.04, "retries": 2, "wide_m": 0.05, "lift_m": 0.1, "look_height": 0.3}})
    # a bolt check before the door is closed (as in chain 2): the push stick's head brushed the bolt's knob on its way
    # to the stroke and pushed the rod 8 mm toward the door (y4 K6 +17, prop watch: t 5.3-6.0 s), whose free edge then
    # stopped on the rod's end at 6-9 deg, both seeds; the teacher draws the bolt back to its free stop first
    _i = [x["name"] for x in st].index("close_door_left")
    _cb = copy.deepcopy(next(x for x in st if x["name"] == "draw_bolt_back"))
    _cb["name"] = "check_bolt"
    # tight: y5 K6 +16 passed the check with the rod 4.6 mm off its free stop (inside draw_bolt_back's 5 mm band) and
    # the door stopped at 6 deg on it; drawn to the free stop within 2 mm
    _cb["cfg"]["articulated"] = {**_cb["cfg"]["articulated"], "goal_m": round(b["throw"] - 0.001, 4), "tol_m": 0.002,
                                 "over_m": 0.003}
    st.insert(_i, _cb)
    movable = ["coupon", *probes, "push_stick", "furnace_rake", *(["guide_plate"] if GUIDE else [])]
    for s in st:
        s["cfg"].setdefault("movable", [m for m in movable if m != (s["cfg"].get("target") or {}).get("name")])
    t["routine_cfg"] = {"chain": {"stages": st, "retry": 1}}

    # ---------------------------------------------------------------- gt_cfg (chain judge, tasks/kit/chainjudge.py)
    fr = lambda c, h: {"center": [round(v, 4) for v in c], "half": h}   # noqa: E731
    tray_reg = fr([*TRAY_C, DECK + 0.004 + COUPON[2] / 2], [0.075, 0.05, 0.03])
    rack_reg = fr([RACK_X, RACK_C[1], RACK_TOP + COUPON[2] / 2], [0.035, 0.06, 0.02])
    hearth_reg = fr([0.6625, RACK_C[1], hearth_z + COUPON[2] / 2], [0.0475, 0.012, 0.02])   # fully inside, clear of the door
    tested_reg = fr([*TESTED_C, DECK + 0.004 + COUPON[2] / 2], [0.06, 0.04, 0.03])
    stand_reg = lambda xy: fr([*xy, sf + PROBE["length"] / 2], [0.006, 0.006, 0.006])   # noqa: E731
    door_open = {"kind": "joint", "machine": door_id, "joint": "hinge", "min": 1.309}   # >= 75 deg
    door_shut = {"kind": "joint", "machine": door_id, "joint": "hinge", "max": 0.0349}
    bolt_in = {"kind": "joint", "machine": bolt_id, "joint": "throw", "min": b["throw"] - 0.006}
    bolt_out = {"kind": "joint", "machine": bolt_id, "joint": "throw", "max": 0.006}
    seated = lambda n, mo: {"kind": "in_region", "object": n, "region": {   # noqa: E731
        "center": [round(mo[0] - RACK_X, 4), round(mo[1] - RACK_C[1], 4), round(COUPON[2] / 2 - 0.025 + PROBE["length"] / 2, 4)],
        "half": [0.003, 0.003, 0.003], "frame": "coupon"}}
    G = []
    G.append({"name": "drawer_open", "stage": "S1", "weight": 0.04,
              "at": {"kind": "joint", "machine": "sample_drawer", "joint": "slide", "min": 0.09}})
    G.append({"name": "coupon_in_tray", "stage": "S2", "weight": 0.04, "at": {"kind": "in_region", "object": "coupon", "region": tray_reg}})
    G.append({"name": "drawer_closed", "stage": "S2b", "weight": 0.01,
              "at": {"kind": "joint", "machine": "sample_drawer", "joint": "slide", "max": 0.015}})
    G.append({"name": "door_open", "stage": "S3", "weight": 0.04, "at": door_open})
    G.append({"name": "coupon_on_shelf_marked_left", "stage": "S4", "weight": 0.06,
              "at": {"kind": "in_region", "object": "coupon", "region": rack_reg}})
    G.append({"name": "coupon_marked_end_left", "stage": "S4", "weight": 0.01,
              "at": {"kind": "face_up", "object": "coupon", "axis": [0, 1, 0], "toward": [0, 1, 0], "max_tilt_deg": 30}})
    for n, mo in zip(probes, mouths):   # instrumented (ruling A): the check after the carries, .01 each (was .04)
        G.append({"name": f"{n}_seated", "stage": "S5", "weight": 0.01 if INSTRUMENTED else 0.04, "at": seated(n, mo)})
    if GUIDE:   # credit only (.01 from S14): the plate lifted off the coupon and back on its holder, in that order
        # (p1 / p7 K3: with the plate never moved the 'back on its holder' goal held from the boot and paid S5b)
        # the 'on the coupon' goal is S5's own (weight .001 from S14; S5 latches only with the plate on), so a stage start after S5
        # checks only the holder goal (y9 K6: with both goals in S5b the K6 start could never be satisfied)
        G.append({"name": "guide_plate_on_coupon", "stage": "S5", "weight": 0.001, "at": {"kind": "in_region",
                  "object": "guide_plate", "region": {"center": [0.0, 0.0, round(COUPON[2] / 2 + 0.005, 4)],
                                                      "half": [0.004, 0.004, 0.004], "frame": "coupon"}}})
        G.append({"name": "guide_plate_back", "stage": "S5b", "weight": 0.01, "at": {"kind": "in_region",
                  "object": "guide_plate", "region": fr([*GUIDE_REST, round(DECK + GUIDE_HOLDER_H + 0.005, 4)],
                                                        [0.008, 0.008, 0.004])}})
    G.append({"name": "coupon_in_hearth", "stage": "S6", "weight": 0.08, "at": {"kind": "in_region", "object": "coupon",
                                                                               "region": hearth_reg}})
    G.append({"name": "door_closed", "stage": "S7", "weight": 0.05, "at": door_shut})
    G.append({"name": "bolt_drawn", "stage": "S8", "weight": 0.05, "at": bolt_in})
    G.append({"name": "run_valid", "stage": "S9", "weight": 0.08,
              "during": {"from": "bolt_drawn", "to": "program_end",
                         "all": [door_shut, bolt_in, {"kind": "in_region", "object": "coupon", "region": hearth_reg},
                                 *[seated(n, mo) for n, mo in zip(probes, mouths)]]}})
    G.append({"name": "bolt_back", "stage": "S10", "weight": 0.025, "at": bolt_out})
    G.append({"name": "door_reopened", "stage": "S10", "weight": 0.025, "at": door_open})
    G.append({"name": "coupon_raked_onto_rack", "stage": "S11", "weight": 0.10,
              "at": {"kind": "in_region", "object": "coupon", "region": rack_reg},
              "checks": [{"name": "rake_home", "kind": "tool_home", "object": "furnace_rake",
                          "region": {"center": [*RAKE_REST, DECK], "half": [0.03, 0.03, 0.02]}, "yaw_deg": 0,
                          "yaw_tol_deg": 12, "max_tilt_deg": 8, "grip_at": [0.0, 0.0, round(rk["post"][2] - 0.02, 4)]}]})
    for n, xy in zip(probes, STAND):
        G.append({"name": f"{n}_in_stand", "stage": "S12", "weight": {"probe_red": 0.047, "probe_yellow": 0.047,
                                                                      "probe_blue": 0.046}[n] if INSTRUMENTED else 0.03, "at": {"kind": "in_region", "object": n,
                                                                                  "region": stand_reg(xy)}})
    G.append({"name": "cooled", "stage": "S13", "weight": 0.05, "at": {"kind": "temp", "body": "coupon", "below_c": 60}})
    G.append({"name": "coupon_dispositioned", "stage": "S14", "weight": 0.119 if GUIDE else (0.17 if INSTRUMENTED else 0.13),
              "at": {"kind": "in_region", "object": "coupon", "region": tested_reg},
              "checks": [{"name": "in_tested_cell", "kind": "in_region", "object": "coupon", "region": tested_reg},
                         {"name": "at_rest", "kind": "at_rest", "object": "coupon"},
                         {"name": "released", "kind": "released", "object": "coupon"}]})
    t["gt_cfg"] = {"goals": G, "trace_dt_s": 0.2, "chain": {
        "stages": {"S1": {"style": "X"}, "S2": {"style": "P"}, "S2b": {"style": "X", "required": False, "on_fail": "indep"},
                   "S3": {"style": "X"}, "S4": {"style": "P"}, "S5": {"style": "I", "on_fail": "degrades"},
                   **({"S5b": {"style": "P", "required": False, "on_fail": "indep"}} if GUIDE else {}),
                   "S6": {"style": "X"}, "S7": {"style": "X"}, "S8": {"style": "X"},
                   "S9": {"style": "X", "on_fail": "degrades"}, "S10": {"style": "X", "ordered": True},
                   "S11": {"style": "H"}, "S12": {"style": "I"}, "S13": {"style": "H", "on_fail": "indep"},
                   "S14": {"style": "R"}},
        "state": {"ambient_c": 20, "t_touch_c": 60,
                  "program": {"start": "bolt_drawn", "length_s": PROGRAM_S, "setpoint_c": 900, "heat_tau_s": 2.0},
                  "furnace": {"region": {"center": fi["chamber"]["center"], "half": fi["chamber"]["half"]},
                              "closed": [door_shut, bolt_in]},
                  "cool_s": COOL_S,
                  "bodies": {"coupon": {"half": [v / 2 for v in COUPON]},
                             **{n: {"half": [PROBE["sec"] / 2, PROBE["sec"] / 2, PROBE["length"] / 2],
                                    "hot_center": [0, 0, -PROBE["hub_h"] / 2],
                                    "hot_half": [PROBE["sec"] / 2, PROBE["sec"] / 2, (PROBE["length"] - PROBE["hub_h"]) / 2]}
                                for n in probes}}},
        "hot": {"allowed": ["furnace_rake", "push_stick"], "pad_m": 0.010, "margin_m": 0.003, "finger_axis": 1}}}
    # ---------------------------------------------------------------- authored stage starts (families.md section 3)
    import math as _m
    def rot(p, c, deg):   # rotate p about c (z axis) by deg
        a = _m.radians(deg); dx, dy = p[0] - c[0], p[1] - c[1]
        return [round(c[0] + dx * _m.cos(a) - dy * _m.sin(a), 5), round(c[1] + dx * _m.sin(a) + dy * _m.cos(a), 5), p[2]]
    door_open_at = rot(d["at"], d["axis_pt"], 82.0 * d["axis"][2])
    on_rack = [RACK_X, RACK_C[1], round(RACK_TOP + COUPON[2] / 2 + 0.0005, 4)]
    in_hearth = [HEARTH_X, RACK_C[1], round(hearth_z + COUPON[2] / 2 + 0.0005, 4)]
    probe_rel = lambda cz: {n: {"at": [round(m["dx"], 4), round(m["dy"], 4),   # noqa: E731  (rel: z is absolute)
                                       round(cz - 0.0005 + COUPON[2] / 2 - 0.025 + PROBE["length"] / 2 + 0.0003, 4)],
                                "rel": "coupon", "yaw_deg": 0} for n, m in zip(probes, coupon["mouths"])}
    bolt_eng = [b["free_at"][0], round(b["free_at"][1] + b["dir"][1] * b["throw"], 5), b["free_at"][2]]
    t["conditions"] = ["nominal", "start:K1", "start:K6", "start:K10", "start:K3"]
    t["backend"] = {c: "isaac" for c in t["conditions"]}
    t["layout"]["conditions"] = {
        "start:K1": {"items": {}},
        "start:K6": {"items": {"coupon": {"at": on_rack, "yaw_deg": 0, "rel": None, "jitter_xy": [0.001, 0.001],
                                          "jitter_yaw_deg": 1},
                               door_id: {"at": door_open_at, "yaw_deg": 82.0 * d["axis"][2]}, **probe_rel(on_rack[2])}},
        "start:K3": {"items": {"coupon": {"at": [TRAY_C[0], TRAY_C[1], round(DECK + 0.004 + COUPON[2] / 2 + 0.0005, 4)],
                                          "yaw_deg": 90, "rel": None, "jitter_xy": [0.003, 0.003], "jitter_yaw_deg": 3},
                               **(probe_rel(round(DECK + 0.004 + COUPON[2] / 2 + 0.0005, 4)) if INSTRUMENTED else {})}},
        "start:K10": {"items": {"coupon": {"at": in_hearth, "yaw_deg": 0, "rel": None, "jitter_xy": [0.002, 0.002],
                                           "jitter_yaw_deg": 1},
                                bolt_id: {"at": bolt_eng, "yaw_deg": 0}, **probe_rel(in_hearth[2])}}}
    t["gt_cfg"]["chain"]["starts"] = {
        "start:K1": {"stage": "S1", "to": "S5b" if GUIDE else "S5", "routine_from": "open_drawer",
                     "routine_to": "guide_off" if GUIDE else f"seat_{list(probes)[-1]}", "harvested_from": [],
                     "note": "head segment: the episode start, stages S1-S5"},
        "start:K3": {"stage": "S3", "to": "S5b" if GUIDE else "S5", "routine_from": "open_door",
                     "routine_to": "guide_off" if GUIDE else f"seat_{list(probes)[-1]}",
                     "settle_s": 0.5, "harvested_from": [], "note": "AUTHORED (not yet harvested): coupon in the "
                     "receiving tray, drawer closed"},
        "start:K6": {"stage": "S6", "to": "S9", "routine_from": "push_in", "routine_to": "program", "settle_s": 0.5,
                     "harvested_from": [], "note": "AUTHORED (not yet harvested): coupon on the shelf marked end left, "
                     "three probes seated, door open 90 deg; harvest from the first full-chain runs replaces it"},
        "start:K10": {"stage": "S10", "to": "S14", "routine_from": "draw_bolt_back", "settle_s": 0.5,
                      "state": {"program": "done", "T": {"coupon": 700, **{n: 700 for n in probes}}},
                      "harvested_from": [], "note": "AUTHORED (not yet harvested): program done, coupon hot in the "
                      "hearth with its probes, door shut and bolted"}}
    # HARVESTED stage starts (families.md 5.2 gate 4; c1e): harvest.json next to this generator (scratch/jh-l13-suite-c1/
    # harvest.py over one full-chain teacher cell) replaces the authored layouts of K3 / K6 / K10: the tracked items from the
    # judge's end state, the door and bolt from its joints (body poses below), the drawer and tools from the prop watch
    hv = Path(__file__).with_name("harvest.json")
    if hv.exists() and not INSTRUMENTED:
        for cond, h in json.loads(hv.read_text()).items():
            its = {k: dict(v) for k, v in h["items"].items()}
            ja = h.get("joints_at") or {}
            if f"{door_id}/hinge" in ja:
                deg = _m.degrees(float(ja[f"{door_id}/hinge"]))
                its[door_id] = {"at": rot(d["at"], d["axis_pt"], deg * d["axis"][2]), "yaw_deg": round(deg * d["axis"][2], 3)}
            if f"{bolt_id}/throw" in ja:
                th = float(ja[f"{bolt_id}/throw"])
                its[bolt_id] = {"at": [b["free_at"][0], round(b["free_at"][1] + b["dir"][1] * th, 5), b["free_at"][2]], "yaw_deg": 0}
            t["layout"]["conditions"][cond] = {"items": its}
            s0 = t["gt_cfg"]["chain"]["starts"][cond]
            s0["harvested_from"] = list(h["harvested_from"])
            s0["joints_at"] = {k: v for k, v in ja.items() if not k.startswith("sample_drawer")}
            s0["note"] = (f"HARVESTED from {h['harvested_from'][0]} at its latch t {h['t_latch']} s: "
                          + s0.get("note", "").split("): ", 1)[-1].split("; harvest from")[0])
    t["insertion"] = {"items": ["coupon", *probes, *(["guide_plate"] if GUIDE else [])], "contact_offset": 0.001, "rest_offset": 0.0,
                      "fits": {n: "0.75 mm clearance, 3.5 mm lead-in (T917's socket, opened up)" for n in probes}}
    t.pop("articulated_note", None)
    (out / "task.json").write_text(json.dumps(t, indent=1) + "\n")
    (out / "__init__.py").write_text(f'"""{TID} chain 1A: storage-material coupon thermal cycle (tasks/{TID}/task.json)."""\n')
    (out / "gt.py").write_text(f'"""{TID} referee: the L13 chain judge (tasks/kit/chainjudge.py): weighted stages, the run-valid held\n'
                               'condition, the program / temperature state model, the hot-contact rule."""\n'
                               "from tasks.kit.chainjudge import score  # noqa: F401\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
