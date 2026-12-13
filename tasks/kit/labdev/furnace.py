"""furnace_carbolite in a kit scene: the lab's Carbolite Gero CWF 13/65 box furnace, 301 + 132 controllers (lab README).

What a task author calls (task.json):
    "labdev": [{"device": "furnace_carbolite", "at": [x, y, z_floor_of_furnace], "yaw_deg": 180,   # mouth toward the robot
                "start": {"door_lift": 0.30},                                  # optional: door open at start (body pose)
                "state": {"time_scale": 600.0, "setpoint_c": 900.0}}]          # compressed thermal clock; SP shortcut
    gt_cfg checks:
      {"kind": "labdev_furnace_run", "program_state": ["end"], "door_closed": true, "power": true,
       "min_chamber_c": 880, "sample_count": 1}                     # DONE: the 301 shows End, door shut, a sample in
      {"kind": "labdev_state", "machine": "furnace_carbolite", "attr": "door_open", "eq": false}
      {"kind": "joint", "machine": "furnace_carbolite", "joint": "door_lift", "min": 0.28}   # door open (kit gt kind)
Routine side (machine.list "furnace_carbolite"): joints door_lift (m, 0 closed .. 0.36 open), rocker_pivot (rad, 0 OFF
.. -0.435 ON), key_page / key_timer / key_down / key_up (m, 0 .. -1.5 mm); state power, setpoint_c, program_state
(off | control | hold | end | ot_trip), timer_state (idle | wait | count | paused | end), timer_left_min,
chamber_temp_c, door_open, heating, sample_temp_c, sample_count, display ("<PV>", " HOLd", " End"), time_scale.
Affordances: door/aff_handle_l, door/aff_handle_r (lift +Z; ~25-27 N to start, the door then holds at any height on
its 16 N friction hold), door/aff_close_push (push down, ~15 N), rocker/aff_on / aff_off (press -X), key_*/aff_*
(press -X, ~4 N, 1.5 mm), body/aff_hearth_front / aff_hearth_centre / aff_boat_front_l / _r (place sites, hearth top).
State model (FIXTURE, in the world): the behaviour's 301 PID, timer and one-node thermal model (C 32.9 kJ/K, 14 kW,
25 -> 1200 C in 55 min at time_scale 1); `time_scale` compresses the thermal clock and the timer (the card states the
compression, e.g. 600 = 1 s per 10 min). Opening the door (> 5 mm) isolates the elements (the real door switch): a
state, never a blocked motion. Densetones (prims named densetone*) carry exowatt:temp_c; other specimens' temperature
is the chain judge's state model (L0), fed from sample_count / chamber_temp_c / door_open read here.
Limits (honest): 165 kg / 885 mm tall: the robot needs the furnace stood low (hearth 0.36 m above the furnace's own
base; keys 0.18 m above it) and its mouth inside the reach band; door 13.2 kg vs finger links: a large mass ratio at the
handle pinch (lab-robots ran it at 240 Hz: P4b 4/4, P4c 6/6; on the L12 world: this lot's probes); no DONE lamp as a
separate light: DONE = program_state "end" / display " End"; the timer starts by the Timer key (or machine.set
command timer_start, the 301's own software control).
"""
from __future__ import annotations

DEVICE = "furnace_carbolite"
DOOR_CLOSED_M = 0.005          # the behaviour's door switch threshold
TOUCHING = {"door": ["body"], "rocker": ["body"], "key_page": ["body"], "key_timer": ["body"],
            "key_down": ["body"], "key_up": ["body"]}
TRACE_FIELDS = ("power", "program_state", "timer_state", "timer_left_min", "chamber_temp_c", "door_open", "heating",
                "sample_count", "sample_temp_c", "setpoint_c", "time_scale")


def trace_sample(m: dict) -> dict:
    """One sample of the furnace for a chain judge's trace (L0 chainjudge `during` / program state model)."""
    st = m.get("state") or {}
    out = {k: st.get(k) for k in TRACE_FIELDS}
    out["door_lift"] = (m.get("joints") or {}).get("door_lift")
    return out


def gt_ok(m: dict, c: dict, pose, cache: dict):
    st = m.get("state") or {}
    q = (m.get("joints") or {}).get("door_lift")
    ok = True
    if c.get("program_state") is not None:
        want = c["program_state"] if isinstance(c["program_state"], list) else [c["program_state"]]
        ok = ok and st.get("program_state") in want
    if c.get("door_closed"):
        ok = ok and q is not None and float(q) <= DOOR_CLOSED_M and not st.get("door_open")
    if c.get("power") is not None:
        ok = ok and bool(st.get("power")) == bool(c["power"])
    if c.get("min_chamber_c") is not None:
        ok = ok and st.get("chamber_temp_c") is not None and float(st["chamber_temp_c"]) >= float(c["min_chamber_c"])
    if c.get("sample_count") is not None:
        ok = ok and int(st.get("sample_count") or 0) >= int(c["sample_count"])
    if c.get("setpoint_c") is not None:
        ok = ok and st.get("setpoint_c") is not None and abs(float(st["setpoint_c"]) - float(c["setpoint_c"])) <= float(c.get("setpoint_tol_c", 0.5))
    return ok, {**trace_sample(m), "display": st.get("display")}
