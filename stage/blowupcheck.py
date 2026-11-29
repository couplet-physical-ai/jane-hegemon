"""Fail-loud blow-up check on the lane path (lineage 12+, exam key `blowup_check: "v1"`; overseer rulings Nov 27:
"Blow-ups are INVALID, including silent ones").

Why: the lab's own check (learning/eval/episode.py sim_blowup) reads the ROBOT's executor frames only, and the runner
never saw the Isaac server log (stage/lanes.py PULL_EXCLUDE drops server_*.log, and the box run dir is deleted at
cleanup), so a blow-up of a prop (a 0.57 g strap link, a 14 g cap thrown with its bottle) scored as an ordinary valid
success or failure (diag/lineage-physx-warn-scan.md, diag/pad-contact-existing.md, diag/silent-freeze-scan.md: when the
PhysX state goes non-finite omni.physx stops writing those bodies' transforms, so their poses look FROZEN, not NaN, and
the only certain mark is the server log's "Invalid PhysX transform detected" line, one per body per frame).

What makes an episode INVALID (never a scored failure or success; with the exam's `blowup: "invalid"` the cell is
final, no retry, as for the lab's own sim_blowup):
1. the Isaac server log has any "Invalid PhysX transform" line (box-side digest `server_log_digest.json`, written into
   the episode dir by the lane probe before the pull: counts over the whole log, the first hits, a short head and tail;
   bounded to DIGEST_MAX_BYTES of text, never the log itself);
2. a non-finite number (NaN / Infinity) in trace.json or result.json;
3. the robot frozen: every joint q, torque and finger reading of both arms bit-identical for FREEZE_S or longer (a
   stepping simulation never repeats them; L9-L11's longest run: 0.5 s);
4. any tracked body faster than SPEED_MPS between two 10 Hz samples (the task object `p`, the stations `st`, and the
   kit's per-prop watch `w`, tasks/kit/register.py); L9-L11's fastest: 3.42 m/s, a ball dropped 0.5-0.6 m;
5. any prop off the table: it started at least OFF_TABLE_FROM_M above the floor and is later within ON_FLOOR_M of it,
   or below the floor, or more than FAR_M from where it started (snap0 / snap1, the watch, the referee's final poses);
   a body that moved more than FAR_M (drift_mm) the same;
6. (Hegemon Nov 28, from an analogue author's silent blow-ups: no warning line, the part tipped but stayed on the
   table) a KICK on the robot's own 30 Hz executor frames: (a) a joint moving faster than HOLD_KICK_RAD_S while its arm
   has no commanded move. PROXY (Hegemon ruling B', Nov 28): the lane trace carries no commanded joint targets or
   velocities and no gripper command, so the commanded motion is read from the routine's own move log in episode.log
   (every `plan` / `linear` line: side, start, duration; outside those windows plus HOLD_SETTLE_S the arm is commanded
   to hold, speed ~0); a scripted episode whose log has no move line commanded none (the arm holds throughout; L11:
   3,907 such episodes, every joint below 0.006 rad/s); any other policy without move lines is reported as a coverage
   gap (`hold_coverage`), never a silent pass. EXCEPT while the same hand's finger is closing (falls more than
   CLOSING_FALL_M within +-CLOSING_WINDOW_S): a gripper close dragging the wrist (T937's drawer-handle close) is counted
   per arm as a "closing-hand transient" pointer in every row (`closing_hand_transients`), never decisive.
   REPLACED BY measured/commanded once the lab logs the commanded joint target per executor frame (`<side>_q_cmd`, 6
   values): then a joint whose measured speed differs from its commanded speed by more than HOLD_KICK_RAD_S is a kick at
   any time, and the move-log proxy is not used for that arm (`hold_coverage` "commanded q per frame").
   CATCH-UP (v2 only, commanded q per frame only; jh-l12-kickcheck, Nov 29: T785 980483's right J5 "kick" was the
   wrist catching up with an unchanged command when a hooked lid tore free): such an excess is a robot event, FLAGGED
   (`m.catch_up_events`, per arm, named as a pointer in every row), never decisive, when the joint's own servo explains
   it: (i) LAG HELD UNDER LOAD: for CATCHUP_HOLD_S before the excursion starts the tracking error e = q_cmd - q kept one
   sign at |e| >= max(E_j, |e0|/2), and the joint did not move toward its command faster than CATCHUP_STILL_RAD_S nor
   away from it faster than HOLD_KICK_RAD_S: a servo pushing kp |e| that does not close the error is held, or slowly
   pushed back, by an outside load (amendment A, after the counts: T861's wrist was pushed off its command at 0.5-0.6
   rad/s and T785 980483 at 480 Hz at 1.0-1.3 rad/s right up to the release, the drive torque = kp e throughout; a
   build-up slower than a kick is judged by the kick bound itself on its own frames, so flagging the return loses no
   decisive power); (ii) TOWARD THE COMMAND:
   the excess has the sign of e0 (the error where the excursion began); (iii) SERVO-SIZED: the excess is at most
   CATCHUP_MARGIN x |e0| x OMEGA_N_j, the fastest the joint's spring kp_j can drive its lightest possible load from a
   held error (energy: kp e0^2 / 2 >= I v^2 / 2, damping and the frame average only lower it); kp = the lab's drive
   gains, I = the arm's lowest effective inertia about that joint (URDF, no payload, every other joint free, the minimum
   over poses); E_j = HOLD_KICK_RAD_S / (CATCHUP_MARGIN x OMEGA_N_j), the smallest lag that can produce the bound's
   speed; (iv) NO OVERSHOOT PAST THE LAG: within CATCHUP_SETTLE_S after, the error on the far side stays under |e0| (a
   damped servo released from rest overshoots by less than its start error; a thrown joint does not stop there). A kick
   that fails any one stays decisive; the move-log proxy (no commanded q) has no catch-up test.
   During a commanded move, absolute bounds:
   J1-J5 faster than JOINT_SPEED_RAD_S, the wrist roll J6 faster than WRIST_ROLL_RAD_S (its no-load speed: planned
   rolls reach 12.9 rad/s), or any joint's velocity changing by more than JOINT_DV_RAD_S in one frame; (c) a joint
   torque reading more than TAU_SPIKE_X times the drive's recorded ceiling (TAU_CEILING_NM: 28 N m J1-J3, 10 N m
   J4-J6; v2: TAU_CEILING_NM_V2, J4-J6 7 N m, criterion 15), or a capacity trip (the controls layer's monitor) reporting |dq| of CAP_TRIP_DQ_RAD_S or more.
   POINTERS (named with a verdict, never one alone): a finger reading below its own task's normal closed reading
   (FINGER_NORMALS: the fingers have no end stop, an empty hand that keeps closing reads below zero, and some rigs read
   a constant offset closed, e.g. -11.4 mm; a part that slipped out is a loss, not a blow-up), a torque jump on a
   holding arm larger than any lineage 11 showed. The finger forced open on a holding arm is only measured: the trace
   has no gripper command, so it cannot be told from a commanded open (L11: median 3.9 mm per 0.17 s);
7. any prop flung: the kit's watch (tasks/kit/register.py, lineage 12) records each prop's PhysX linear speed at every
   10 Hz sample (`wv`), so a body thrown at a release that lands back on the table is still caught by criterion 4.
An episode whose check cannot run (no digest, no server log) is apparatus-invalid and retried, never scored.

`blowup_check: "v2"` (L12 boundary, jh-l12-boundary-js, Nov 28) = everything in v1, plus:
8. APPARATUS INTEGRITY (overseer, T781 tether, Nov 28): any `result.gt.apparatus.<part>_intact` that is false (a
   task's judge writes it, e.g. tether_intact) makes the episode INVALID with the reason `apparatus: integrity:
   <part>_intact false` (final, like a blow-up: a sim fault, never the arm's failure). Generic: every `*_intact` key.
9. CAP OVER-TURN (overseer 05:17Z / 05:39Z / 06:12Z Nov 28): `result.gt.cap.turn_past_seat_deg` (written by a cap
   task's judge: the cap's own turn past its first seat) above CAP_TURN_MAX_DEG makes the episode INVALID with the
   reason `apparatus: cap over-turn: ...` (final; model fault). Recorded in every row that has it.
10. PhysX error lines BY CLASS (digest v3): v2's digest counted one union of the capacity-overflow lines; v3 also counts
   each class per episode (`capacity`: "increase PxGpuDynamicsMemoryConfig::...Capacity", `miss_interactions`: "will
   miss interactions", `broadphase`: broad-phase overflow / pair limit, `buffer_overflow`: "Contact / Patch /
   collisionStackSize buffer overflow ... increase its size", "contacts have been dropped") and other PhysX [Error]
   lines (`physx_error_other`, a pointer). Any line of the four overflow classes is INVALID (missed contacts), as in
   v2 (whose regex missed a capacity line without the "miss interactions" tail and every buffer overflow).
11. REVERSAL KICK (SET bottle proposal, Nov 28 08:09Z L12 list (b); report-only in B'): a joint's measured speed
   swings by REVERSAL_RAD_S or more in the opposite direction within REVERSAL_WINDOW_S, not commanded (with the lab's
   commanded q per frame: the commanded speeds' swing does not explain it; else: its arm held at both frames). Counted
   (`m.reversal_kicks`) and named as a pointer, never decisive alone.
12. THROUGH A SURFACE (Hegemon 11:00Z Nov 28: silent 480/64 blow-ups scored valid, a held container ending INSIDE the
   bench 0.35 m below its top with no PhysX line): a prop whose centre is more than THROUGH_M below the top of the
   support it started on while inside that support's footprint, and not resting on the floor or on a lower declared
   surface there, at its final pose or in two consecutive 10 Hz samples. The support = the kit task's own work
   surfaces (task.json routine_cfg: every {center, half, surface_z}, stage frame): the highest surface at most
   SUPPORT_REACH_M below the prop's start centre (preferring one whose box holds the start), its footprint = every
   declared region at that height. Starts: the watch's first sample, else the layout's `at`; ends: the watch, the
   referee's final poses (result.gt.objects). A cell that is not a kit cell, or a task without declared surfaces, has
   no support geometry: `m.support_geometry` names the gap and the criterion does not run.
   NOT COVERED (no static geometry in the trace): a body inside any OTHER static collider (a wall, a fixture, the
   bench's side). The lab must record the static colliders' world boxes at episode start (lab_autonomy.collision
   environment_from_usd already builds them) for that test.
13. UNEXPLAINED DISPLACEMENT: a tracked body (watch `w`, task object `p`) moving horizontally between two 10 Hz samples
   (both off the floor) faster than the arms can move anything: the larger arm's fastest hand-speed bound (HAND_REACH_M
   x summed |J1-J5 speed| + WRIST_RADIUS_M x |J6 speed|, 0.1 s average) over the preceding UNEXPLAINED_WINDOW_S (a
   thrown body keeps the speed it was given), plus UNEXPLAINED_SLACK_MPS. Vertical speed is never judged here (a
   falling body is gravity's). The bound is loose during fast transit moves (L11/L12 cells: summed J1-J5 up to ~8 rad/s,
   i.e. above the 5 m/s speed criterion) and tight while the arms hold or move slowly (median 0.2-0.7 rad/s); a
   forward-kinematics hand path (the lab tree's URDF + trace rig) would tighten it (named gap).
14. CRITERION 3 BOUNDED: A ROBOT AT REST IS NOT A FREEZE (jh-l12-freezefix, Nov 29; l12-world/freezefix.md). The
   executor frames are rounded before they are written (q and q_cmd 1e-4 rad, torque 0.01 N m, finger 1e-4 m), and on
   the L12 lab (drive and gravity feed-forward applied at every TGS iteration, 480 Hz / 64 iterations) an arm commanded
   still comes to an exact rest at that resolution while the simulation steps (t advances; it answers its next command
   in the same frame): L12 deep audit 103 of 238 episodes, at the routine's own waits. Under v2 each frozen window
   (criterion 3, >= FREEZE_S) is judged by what each arm was COMMANDED to do over it (frozen_command): with the
   commanded q per frame, a joint target moving more than FREEZE_CMD_RAD from its value at the window's start, or the
   gripper target more than FREEZE_GRIP_CMD_M, at least FREEZE_CMD_OVERLAP_S before the window's last frame, is a
   commanded move left unanswered (a re-anchored plan start steps the target by the resting error only, <= 0.006 rad;
   amendment B: a command on the window's last frames is what ends it, the joints answer in the same frame, the
   gripper in the next: T872 s960101's gripper target +2 mm at 2.933 s); with the move-log proxy, a `plan` / `linear` move or a `close` / `open` line of
   that arm overlapping the window by FREEZE_CMD_OVERLAP_S or more; neither source: unknown. The window stays
   DECISIVE when an arm was commanded to move, when an arm's command is unknown (fail loud, as v1), when a watched prop
   reads an unchanged pose over two consecutive samples inside it while its PhysX speed `wv` reads PROP_STALE_MPS or
   more at both (a moving body whose transform is not being written: the non-finite signature), or when the server log
   has an "Invalid PhysX transform" line. Otherwise it is a STILL FREEZE: `m.still_freezes` (per arm side: events,
   max_s, t, total_s, source) and a pointer in every row, never decisive. `m.robot_frozen_s` keeps its meaning (the
   longest window); `m.robot_frozen_moving_s` = the longest decisive one.
15. THE PROP SERIES ON EVERY SCORED CELL TYPE, AND THE L12 CEILINGS (jh-l12-propwatch, Nov 29; l12-world/propwatch.md).
   Criteria 4, 5, 7, 12 and 13 read the 10 Hz `w` / `wv` series. A kit cell gets it from params.kit.watch
   (stage/round.py exam_hooks -> tasks/kit/register.py `_watch`); a floor cell without params.kit (the lab's own
   tasks: P4a, a lab-stage phase) gets the same series from PROPWATCH_HOOK (tasks/kit/propwatch.py), under any
   key value: before it such a cell wrote only `p` / `st`, so criterion 7 never ran there and criterion 13 read the
   task object alone. Criterion 6c under v2 divides by TAU_CEILING_NM_V2: J4-J6 7 N m, the named tree's recorded
   ceiling (the DM-J4310-2EC V1.1 motor peak, world-l12-peak), J1-J3 28 N m; recorded in `m.tau_ceiling_nm`; v1
   divides by TAU_CEILING_NM as before.
Without v2 (absent or v1): every row, measure and digest exactly as before (v1: the kit cells' watch and the
non-kit floor cells' prop-watch hook, both read-out only).
No limit is put on any robot or simulator: this only reads what the episode recorded.
Stdlib only.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

KEY_VALUES = ("v1", "v2")
DIGEST = "server_log_digest.json"
WARN = "Invalid PhysX transform"
DIGEST_MAX_BYTES = 64_000          # the digest's text (hits + head + tail) at most this; counts cover the whole log
SPEED_MPS = 5.0
FREEZE_S = 1.0
FREEZE_CMD_RAD = 0.01              # v2 criterion 3: a joint target moving this far inside a frozen window, or ...
FREEZE_GRIP_CMD_M = 0.002          # ... the gripper target this far: the arm was commanded to move (q_cmd per frame)
FREEZE_CMD_OVERLAP_S = 0.1         # ... move-log proxy: a move / close / open of the arm overlapping the window this
PROP_STALE_MPS = 0.05              # ... a watched prop whose pose repeats while its PhysX speed reads this (5 mm/10 Hz)
FAR_M = 3.0
OFF_TABLE_FROM_M = 0.30            # a prop this far above the floor at the start was on a table, shelf or bench
ON_FLOOR_M = 0.12                  # ... and this close to the floor later is off it
BELOW_FLOOR_M = 0.05               # below the floor by more than this: through it
FLOOR_ROBOT_Z = -0.842             # the floor in the robot (bench) frame: the OpenYAM cell at lift_height "max" (0.842 m)
FLOOR_STAGE_Z = 0.0                # the floor in a kit task's stage frame (Orb: Z up, floor at 0)
EXEC_KEYS = ("left_q", "right_q", "left_g", "right_g", "left_tau", "right_tau")
JOINT_SPEED_RAD_S = 6.0            # J1-J5 between two consecutive 30 Hz executor frames (L11 planned max 4.4)
WRIST_ROLL_RAD_S = 20.94           # J6: its motor's no-load speed (planned wrist rolls reach 12.9 rad/s in L11, smoothly)
HOLD_KICK_RAD_S = 2.0              # any joint of an arm with no commanded move (an analogue kick: 3.6-4.3 rad/s vs ~0.2)
HOLD_SETTLE_S = 0.3                # after a commanded move's end the arm is still settling onto its target
CMD_WINDOW_S = 0.1                 # q_cmd mode: a measured speed is compared with the nearest commanded speed within +-this
# catch-up (v2, commanded q per frame; jh-l12-kickcheck Nov 29): a kick its own servo explains is flagged, not decisive
DRIVE_KP = (40.0, 65.0, 65.0, 25.0, 12.0, 12.0)    # N m/rad J1-J6: the lab's arm drives (openyam-bench server/isaac.py,
                                                   # Anvil teleop gains x gain_scale 1; kd 3, 4.5, 4.5, 0.7, 0.2, 0.2)
CATCHUP_INERTIA_MIN = (0.0039, 0.0747, 0.0124, 0.0023, 0.0028, 0.00094)   # kg m^2 J1-J6: the arm's lowest effective
                                   # inertia about each joint (lab 559f33f openyam_follower_{l,r}.urdf, no payload, every
                                   # other joint free: 1 / (M^-1)_jj), the minimum over 20,000 random poses x 0.9
OMEGA_N_RAD_S = tuple(math.sqrt(k / i) for k, i in zip(DRIVE_KP, CATCHUP_INERTIA_MIN))   # 101, 29, 72, 104, 65, 113
CATCHUP_MARGIN = 1.25              # on the servo bound (energy that a released load or the other joints' servos add)
CATCHUP_HOLD_S = 0.1               # the lag held this long (4 frames) before the excursion
CATCHUP_HELD_REPORT_S = 2.0        # ... (how long it was held is reported up to this)
CATCHUP_STILL_RAD_S = 0.5          # ... the joint not moving toward its command faster than this (= the excursion);
                                   # away from it at most HOLD_KICK_RAD_S (a slower build-up is a load, amendment A)
CATCHUP_BACK_S = 0.3               # the excursion's start is found at most this far before the kick frame
CATCHUP_SETTLE_S = 0.3             # overshoot judged over this after the kick frame
CATCHUP_OVERSHOOT_TOL_RAD = 0.005  # ... with this reading tolerance
CLOSING_WINDOW_S = 0.25            # B': a kick within this of the same hand's finger falling ...
CLOSING_FALL_M = 0.003             # ... by more than this is a closing-hand transient (pointer), not a kick
EPISODE_LINE = re.compile(r"EPISODE \S+ (\w+) seed")
MOVE_LINE = re.compile(r"\[t=([\d.]+)\] (?:plan|linear) \{.*?'side': '(left|right)'.*?'duration': ([\d.]+)")
GRIP_LINE = re.compile(r"\[t=([\d.]+)\] (?:close|open) \{.*?'side': '(left|right)'")
POINTER_WINDOW_S = 0.17            # finger forced open / torque jump: over this window (5 frames) on a holding arm
TAU_JUMP_NM = 10.0                 # pointer: a joint's torque changing this much within the window while its arm holds
                                   # (L11 max 9.2 N m: gripper closes and contacts move the holding torques by several)
FINGER_MARGIN_M = 0.002            # pointer: this far below the task's normal closed reading
JOINT_DV_RAD_S = 8.0               # any joint: its velocity changing this much between two consecutive frame pairs (an
                                   # unramped jump or a one-frame glitch; planned moves ramp by ~3.6 rad/s a frame)
FINGER_DEFAULT_NORMAL_M = -0.0125  # a task with no normal of its own: the deepest close-on-nothing reading in L11
NORMALS = Path(__file__).resolve().parent / "blowup_normals.json"   # {"finger_min_m": {task: m}} per task, from lanes
TAU_CEILING_NM = (28.0, 28.0, 28.0, 10.0, 10.0, 10.0)   # the drives' recorded maxForce (world-l10 actuators "recorded")
TAU_CEILING_NM_V2 = (28.0, 28.0, 28.0, 7.0, 7.0, 7.0)   # v2 (L12 named tree, world-l12-peak 82873e5, overseer 07:44Z /
                                   # 08:4xZ Nov 29): J4-J6 = the DM-J4310-2EC V1.1 motor peak 7 N m (was the driver TMAX 10)
TAU_SPIKE_X = 3.0                  # a torque reading this many times the ceiling: a solver spike, not the motor
CAP_TRIP_DQ_RAD_S = 15.0           # a capacity trip reporting this joint speed (|dq| ~20 rad/s in the observed ones)
FRAME_DT_MAX_S = 0.05              # consecutive executor frames are 1/30 s apart; a larger gap is a reset, not a jump
CAP_TRIP = re.compile(r"capacity trip on joint(\d): \|tau\| ([\d.]+) N\*m \(peak [\d.]+\), \|dq\| ([\d.]+) rad/s")
# v2 (L12 boundary): the INVALID reasons a v2 scan names (the first decisive class); every one is final (no retry)
REASON_PHYSICS = "apparatus: physics blow-up"     # = stage/lanes.py BLOWUP_INVALID
REASON_INTEGRITY = "apparatus: integrity"         # result.gt.apparatus.<part>_intact false
REASON_CAP = "apparatus: cap over-turn"           # result.gt.cap.turn_past_seat_deg > CAP_TURN_MAX_DEG
FINAL_V2_PREFIXES = (REASON_INTEGRITY + ":", REASON_CAP + ":")
CAP_TURN_MAX_DEG = 50.0            # overseer 05:17Z Nov 28: > 50 deg past the seat = model fault (real seat stops it)
REVERSAL_RAD_S = 6.0               # v2 reversal kick: the swing (SET bottle proposal: +/-6 rad/s) ...
REVERSAL_WINDOW_S = 0.2            # ... within this
DIGEST_V3 = 3                      # the probe's digest version under v2 (classes counted)
THROUGH_M = 0.03                   # v2 criterion 12: a prop centre this far below its start support's top, in its footprint
SUPPORT_REACH_M = 0.30             # ... the support is at most this far below the prop's start centre
SUPPORT_START_GROW_M = 0.05        # ... a region holds the start when the start is within its box grown by this
SAME_SURFACE_M = 0.005             # ... regions at the same height (+-) are one support's footprint
HAND_REACH_M = 0.8                 # v2 criterion 13: metres of hand travel per radian of J1-J5 motion (a bound: >= reach)
WRIST_RADIUS_M = 0.15              # ... per radian of J6 (wrist roll: a held body sits near the roll axis)
HAND_AVG_FRAMES = 3                # ... the hand bound averaged over this many 30 Hz frames (0.1 s)
UNEXPLAINED_SLACK_MPS = 0.5        # ... plus this (a body tipping or settling)
UNEXPLAINED_WINDOW_S = 1.0         # ... the arms' fastest motion over this long before the sample explains it
PROPWATCH_HOOK = "tasks.kit.propwatch:make_hook"   # the 10 Hz prop watch (`w`, `wv`) of a non-kit floor cell (P4a, a
                                                   # lab-stage phase): stage/round.py exam_hooks, under the key
REPO = Path(__file__).resolve().parents[1]
OVERFLOW_CLASSES = ("capacity", "miss_interactions", "broadphase", "buffer_overflow")


def propwatch_cell(spec: dict) -> bool:
    """Under the key, a cell that gets PROPWATCH_HOOK (jh-l12-propwatch): not a kit cell (no params.kit: the kit's own
    watch, params.kit.watch, covers those) and a floor cell (a `floor` block: Jane's hooks run in it; a bare scripted
    cell keeps no hooks, as tasks/kit/wallbatch.py reads a hooked cell's call log)."""
    return isinstance(spec, dict) and not isinstance((spec.get("params") or {}).get("kit"), dict) and "floor" in spec


def key(exam_or_job: dict) -> str | None:
    """The exam's / job's `blowup_check` ("v1"), None when absent (lineages 1-11: nothing changes). Other values fail."""
    v = (exam_or_job or {}).get("blowup_check")
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError(f"blowup_check {v!r}: want one of {list(KEY_VALUES)} or absent")
    if v not in KEY_VALUES:
        raise ValueError(f"blowup_check {v!r}: want one of {list(KEY_VALUES)} or absent")
    return str(v)


# ------------------------------------------------------------------------------------------- box side (the probe)
# Inline python for the lane probe (stage/lanes.py PROBE): `digest(epdir)` writes DIGEST once per finished episode.
DIGEST_PY = r'''
def jh_digest(d, warn="Invalid PhysX transform", cap=64000, ver=2, dca=False):
    import glob, json, os, re
    p = d + "/server_log_digest.json"
    if os.path.exists(p) or not os.path.exists(d + "/result.json"):
        return
    out = {"v": 3 if ver >= 3 else 2, "files": []}
    # exam deep_contact_audit (stage/deepcontact.py): the lab's DEEP_CONTACT_AUDIT / DEEP_FIRST_CONTACT /
    # DEEP_LATER_CONTACT lines; off: none
    drx = re.compile(r"(DEEP_CONTACT_AUDIT|DEEP_FIRST_CONTACT|DEEP_LATER_CONTACT) (\{.*\})") if dca else None
    err = re.compile(r"\[(Error|Fatal)\]", re.I)
    ovf = re.compile(r"increase \w*capacity|miss(es)? interactions|broad.?phase\W.*overflow|overflow.*broad.?phase", re.I)
    cls = {"capacity": re.compile(r"increase \S*capacity|PxGpuDynamicsMemoryConfig::\w*capacity", re.I),
           "miss_interactions": re.compile(r"miss(es)? interactions", re.I),
           "broadphase": re.compile(r"broad.?phase\W.*(overflow|too many|exceed|max(imum)? number)|overflow.*broad.?phase", re.I),
           "buffer_overflow": re.compile(r"buffer overflow|increase its size|contacts have been dropped", re.I)} if ver >= 3 else {}
    pxe = re.compile(r"physx", re.I)
    for f in sorted(glob.glob(d + "/server_*.log")):
        r = {"name": os.path.basename(f), "bytes": os.path.getsize(f), "lines": 0, "warn": 0, "warn_first": [],
             "errors": 0, "error_first": [], "overflow": 0, "overflow_first": [], "head": [], "tail": []}
        if cls:
            r["classes"] = dict.fromkeys(list(cls) + ["physx_error_other"], 0)
        if drx:
            r["deep"] = {"summaries": 0, "last_summary": None, "events": 0, "first": [], "later_events": 0, "later_first": []}
        tail = []
        with open(f, "rb") as fh:
            for raw in fh:
                r["lines"] += 1
                if drx and b"DEEP_" in raw:
                    mm = drx.search(raw.decode("utf-8", "replace"))
                    if mm:
                        try:
                            js = json.loads(mm.group(2))
                        except ValueError:
                            js = None
                        if isinstance(js, dict) and mm.group(1) == "DEEP_CONTACT_AUDIT":
                            r["deep"]["summaries"] += 1
                            r["deep"]["last_summary"] = js
                        elif isinstance(js, dict) and mm.group(1) == "DEEP_FIRST_CONTACT":
                            r["deep"]["events"] += 1
                            if len(r["deep"]["first"]) < 20:
                                r["deep"]["first"].append(js)
                        elif isinstance(js, dict):
                            r["deep"]["later_events"] += 1
                            if len(r["deep"]["later_first"]) < 20:
                                r["deep"]["later_first"].append(js)
                s = raw.decode("utf-8", "replace").rstrip("\n")[:300]
                if len(r["head"]) < 30:
                    r["head"].append(s)
                tail.append(s)
                if len(tail) > 60:
                    tail.pop(0)
                hit = [k for k, rx in cls.items() if rx.search(s)]
                for k in hit:
                    r["classes"][k] += 1
                if ovf.search(s) or hit:
                    r["overflow"] += 1
                    if len(r["overflow_first"]) < 10:
                        r["overflow_first"].append([r["lines"], s])
                if warn in s:
                    r["warn"] += 1
                    if len(r["warn_first"]) < 10:
                        r["warn_first"].append([r["lines"], s])
                elif err.search(s):
                    r["errors"] += 1
                    if len(r["error_first"]) < 10:
                        r["error_first"].append([r["lines"], s])
                    if cls and not hit and not ovf.search(s) and pxe.search(s):
                        r["classes"]["physx_error_other"] += 1
        r["tail"] = tail
        out["files"].append(r)
    txt = json.dumps(out)
    while len(txt) > cap and any(x["head"] or x["tail"] for x in out["files"]):
        for x in out["files"]:
            x["head"], x["tail"] = x["head"][: len(x["head"]) // 2], x["tail"][len(x["tail"]) // 2:]
        out["trimmed"] = True
        txt = json.dumps(out)
    tmp = p + ".tmp"
    with open(tmp, "w") as fh:
        fh.write(txt)
    os.replace(tmp, p)
'''


# ------------------------------------------------------------------------------------------- runner side
def _read(p: Path) -> str | None:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return None


def _xyz(v) -> list | None:
    if isinstance(v, (list, tuple)) and len(v) >= 3 and all(isinstance(x, (int, float)) for x in v[:3]):
        return [float(x) for x in v[:3]]
    return None


def _series(trace: list) -> dict:
    """{body: [(t, xyz, frame)]} from the 10 Hz trace: `p` (task object, robot frame), `st` (stations, robot frame),
    `w` (the kit's prop watch, stage frame)."""
    out: dict = {}
    for e in trace or []:
        t = e.get("t")
        if not isinstance(t, (int, float)):
            continue
        p = _xyz(e.get("p"))
        if p:
            out.setdefault("p:task_object", []).append((float(t), p, "robot"))
        for src, fr in (("st", "robot"), ("w", "stage")):
            for n, v in (e.get(src) or {}).items():
                q = _xyz(v)
                if q:
                    out.setdefault(f"{src}:{n}", []).append((float(t), q, fr))
    return out


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None


def planned_moves(log_text: str | None) -> tuple[dict | None, str]:
    """The commanded arm moves of an episode from the routine's own move log (episode.log: lab_autonomy.transfer's
    `[t=<start>] plan|linear {... 'side': ..., 'duration': ...}` lines). -> ({side: [(start, end)]} or None, coverage):
    a scripted episode with no move line commanded none (every frame is a hold); no log, or another policy without move
    lines: (None, the gap named), and the hold criterion cannot run for it (the row says so)."""
    if log_text is None:
        return None, "gap: no episode.log"
    out: dict = {"left": [], "right": []}
    for t, side, dur in MOVE_LINE.findall(log_text):
        out[side].append((float(t), float(t) + float(dur)))
    if out["left"] or out["right"]:
        return out, "move log"
    pol = EPISODE_LINE.search(log_text)
    if pol and pol.group(1) == "scripted":
        return out, "scripted, no move commanded: hold throughout"
    return None, f"gap: policy {pol.group(1) if pol else '(no EPISODE line)'} logs no plan/linear move"


def _holding(moves: dict | None, side: str, t: float) -> bool:
    """The arm is commanded to hold at sim time t: no commanded move from 0.05 s before its start to HOLD_SETTLE_S
    after its end."""
    if moves is None:
        return False
    return not any(t0 - 0.05 <= t <= t1 + HOLD_SETTLE_S for t0, t1 in moves.get(side) or [])


def _closing(fs: list, side: str, t: float) -> bool:
    """B': the hand's finger falls by more than CLOSING_FALL_M within +-CLOSING_WINDOW_S of t (a gripper close)."""
    g = [x for f in fs if abs(f["t"] - t) <= CLOSING_WINDOW_S + 1e-9 for x in [_num(f.get(f"{side}_g"))] if x is not None]
    return bool(g) and min(g) - g[0] < -CLOSING_FALL_M


def finger_normal(task: str | None) -> tuple[float, str]:
    """The task's own normal closed finger reading (the deepest its lineage-11 lane runs read; blowup_normals.json),
    else FINGER_DEFAULT_NORMAL_M. -> (metres, source)."""
    try:
        table = json.loads(NORMALS.read_text()).get("finger_min_m") or {}
    except (OSError, ValueError):
        table = {}
    if task and isinstance(table.get(task), (int, float)):
        return float(table[task]), f"{task}'s normal"
    return FINGER_DEFAULT_NORMAL_M, "no normal for the task: the L11 deepest close"


def _reversals(vs: list, side: str, cmd: bool, moves: dict | None, ex: list, out: dict) -> None:
    """v2 criterion 11 (report-only): per joint, a measured speed that swings by REVERSAL_RAD_S or more to the opposite
    sign within REVERSAL_WINDOW_S, not commanded. `vs` = robot_measures' [(t, measured v * 6, commanded v * 6)] of one
    arm. With the commanded q per frame: the swing minus the commanded swing (the commanded speeds within +-CMD_WINDOW_S
    of each end that explain it best) must still reach the bound; without: the arm holds (no commanded move) at both
    frames, and a reversal inside a commanded move is not judged (counted in `unjudged`). Adds to `out` (events, the
    largest, per arm)."""
    cw_n = max(1, round(CMD_WINDOW_S * 30))
    rec = out.setdefault(side, {"events": 0, "unjudged": 0, "max_rad_s": 0.0})
    for j in range(6):
        last = None
        for a, (ta, ra, _ca) in enumerate(vs):
            va = ra[j]
            if va is None:
                continue
            best = None
            for b in range(a + 1, len(vs)):
                tb, rb, _cb = vs[b]
                if tb - ta > REVERSAL_WINDOW_S + 1e-9:
                    break
                vb = rb[j]
                if vb is None or va * vb >= 0 or abs(vb - va) < REVERSAL_RAD_S:
                    continue
                if cmd:
                    near = lambda i: [vs[x][2][j] for x in range(max(0, i - cw_n), min(len(vs), i + cw_n + 1))  # noqa: E731
                                      if vs[x][2][j] is not None]
                    ca, cb = near(a), near(b)
                    if not ca or not cb:
                        continue
                    resid = min(abs((vb - va) - (y - x)) for x in ca for y in cb)
                elif _holding(moves, side, ta) and _holding(moves, side, tb):
                    resid = abs(vb - va)
                else:
                    rec["unjudged"] += 1
                    continue
                if resid >= REVERSAL_RAD_S and (best is None or resid > best[0]):
                    best = (resid, va, vb, tb - ta)
            if best is None:
                continue
            if last is None or ta - last > REVERSAL_WINDOW_S:
                rec["events"] += 1
            last = ta
            if best[0] > rec["max_rad_s"]:
                rec.update(max_rad_s=round(best[0], 3), joint=j + 1, t=round(ta, 3), within_s=round(best[3], 3),
                           from_rad_s=round(best[1], 3), to_rad_s=round(best[2], 3), closing=_closing(ex, side, ta))


def catch_up(ex: list, vs: list, side: str, j: int, k: int) -> dict:
    """v2 criterion 6 CATCH-UP test (commanded q per frame) for joint j (0-based) of `side` at frame pair k (vs[k] =
    the speeds between ex[k] and ex[k + 1], robot_measures' rows). -> {"ok": bool, "why": the first test that failed
    or "catch-up", and the numbers: e0_rad (q_cmd - q where the excursion began), held_s, excess_rad_s, bound_rad_s,
    overshoot_rad}."""
    qk, ck = f"{side}_q", f"{side}_q_cmd"

    def err(f):
        q, c = f.get(qk), f.get(ck)
        if isinstance(q, list) and isinstance(c, list) and len(q) > j and len(c) > j:
            q, c = _num(q[j]), _num(c[j])
            if q is not None and c is not None:
                return c - q
        return None

    def rel(i):
        v, c = vs[i][1][j], vs[i][2][j]
        return None if v is None or c is None else v - c

    out: dict = {"ok": False, "joint": j + 1, "t": round(vs[k][0], 3)}
    r = rel(k)
    if r is None or r == 0:
        return {**out, "why": "no commanded speed at the kick"}
    s = 1.0 if r > 0 else -1.0
    out["excess_rad_s"] = round(abs(r), 3)
    i0 = k                               # the excursion: back over the frame pairs moving the same way, not still
    while i0 > 0 and vs[k][0] - vs[i0 - 1][0] <= CATCHUP_BACK_S + 1e-9:
        rp = rel(i0 - 1)
        if rp is None or rp * s <= CATCHUP_STILL_RAD_S:
            break
        i0 -= 1
    e0 = err(ex[i0])
    if e0 is None:
        return {**out, "why": "no tracking error before the kick"}
    out["e0_rad"] = round(e0, 4)
    out["start_t"] = round(ex[i0]["t"], 3)
    if e0 * s <= 0:
        return {**out, "why": "away from the command"}
    w = OMEGA_N_RAD_S[j]
    floor = HOLD_KICK_RAD_S / (CATCHUP_MARGIN * w)
    if abs(e0) < floor:
        return {**out, "why": f"lag {abs(e0):.4f} rad < E {floor:.4f} rad"}
    t0, held, h = ex[i0]["t"], 0.0, i0   # the lag held before the excursion (one sign, >= max(E, |e0|/2), still)
    need = max(floor, abs(e0) / 2)
    while h > 0:
        e, d = err(ex[h - 1]), ex[h]["t"] - ex[h - 1]["t"]
        rp = rel(h - 1)
        if e is None or e * s < need or not (0 < d <= FRAME_DT_MAX_S) or rp is None or rp * s > CATCHUP_STILL_RAD_S \
                or -rp * s > HOLD_KICK_RAD_S:      # amendment A: a build-up slower than a kick is a load, not a kick
            break
        h -= 1
        held = t0 - ex[h]["t"]
        if held >= CATCHUP_HELD_REPORT_S:
            break
    out["held_s"] = round(held, 3)
    if held < CATCHUP_HOLD_S - 1e-6:
        return {**out, "why": f"no lag held {CATCHUP_HOLD_S:g} s before (held {held:.3f} s)"}
    bound = CATCHUP_MARGIN * abs(e0) * w
    out["bound_rad_s"] = round(bound, 3)
    if abs(r) > bound:
        return {**out, "why": f"faster than its servo can catch up ({abs(r):.2f} > {bound:.2f} rad/s)"}
    over = 0.0                           # overshoot: the error on the far side over the settle window
    for f in ex[k + 1:]:
        if f["t"] - vs[k][0] > CATCHUP_SETTLE_S + 1e-9:
            break
        e = err(f)
        if e is not None:
            over = max(over, -s * e)
    out["overshoot_rad"] = round(over, 4)
    if over > abs(e0) + CATCHUP_OVERSHOOT_TOL_RAD:
        return {**out, "why": f"overshot past its lag ({over:.4f} > {abs(e0):.4f} rad)"}
    return {**out, "ok": True, "why": "catch-up"}


def robot_measures(ex: list, moves: dict | None = None, coverage: str | None = None, reversal: bool = False,
                   catchup: bool = False, ceiling: tuple | None = None) -> dict:
    """Criterion 6 on the executor frames: the fastest J1-J5 and J6 step, the largest one-frame velocity change, the
    fastest joint of an arm with no commanded move (`moves`, planned_moves), the lowest finger reading, the largest
    torque reading over the recorded ceiling, and the pointers' measures on a holding arm (finger forced open, torque
    jump over POINTER_WINDOW_S), each with its arm, joint and time. `catchup` (v2): an arm with the commanded q per
    frame has a kick its own servo explains (catch_up) counted in m.catch_up_events, not in hold_speed_max. `ceiling`
    (v2: TAU_CEILING_NM_V2): the drives' torque ceilings criterion 6c divides by, recorded in m.tau_ceiling_nm; None =
    TAU_CEILING_NM and no such key (v1 unchanged)."""
    m = {"joint_speed_max": [0.0, None, None, None], "wrist_roll_speed_max": [0.0, None, None],
         "joint_dv_max": [0.0, None, None, None], "hold_speed_max": [0.0, None, None, None],
         "finger_min_m": [None, None, None], "tau_ceiling_ratio_max": [0.0, None, None, None],
         "hold_finger_open_m": [0.0, None, None], "hold_tau_jump_nm": [0.0, None, None, None],
         "commanded_moves": None if moves is None else {k: len(v) for k, v in moves.items()},
         "hold_coverage": {}, "closing_hand_transients": {}}
    if catchup:
        m["catch_up_events"] = {}
    if ceiling is not None:
        m["tau_ceiling_nm"] = [float(c) for c in ceiling]
    ceil = tuple(ceiling) if ceiling is not None else TAU_CEILING_NM
    W = max(1, round(POINTER_WINDOW_S * 30))
    CW = max(1, round(CMD_WINDOW_S * 30))
    for side in ("left", "right"):
        cmd = bool(ex) and all(isinstance(f.get(f"{side}_q_cmd"), list) for f in ex)   # the lab's commanded q per frame
        m["hold_coverage"][side] = "commanded q per frame" if cmd else coverage
        vs: list = []                    # [(t, [v_j or None] * 6, [commanded v_j or None] * 6)] per frame pair
        for a, b in zip(ex, ex[1:]):
            dt = b["t"] - a["t"]
            row, crow = [None] * 6, [None] * 6
            for key, r in ((f"{side}_q", row), (f"{side}_q_cmd", crow)):
                q0, q1 = a.get(key), b.get(key)
                if 0 < dt <= FRAME_DT_MAX_S and isinstance(q0, list) and isinstance(q1, list):
                    for j, (x, y) in enumerate(zip(q0[:6], q1[:6])):
                        x, y = _num(x), _num(y)
                        if x is not None and y is not None:
                            r[j] = (y - x) / dt
            vs.append((b["t"], row, crow))
        tr: dict = {}                    # this arm's closing-hand transients (B')
        cu: dict = {}                    # this arm's catch-ups (v2)
        for k, (t, row, crow) in enumerate(vs):
            hold = _holding(moves, side, t)
            for j, sv in enumerate(row):
                if sv is None:
                    continue
                v = abs(sv)
                if j < 5 and v > m["joint_speed_max"][0]:
                    m["joint_speed_max"] = [round(v, 3), side, j + 1, round(t, 3)]
                elif j == 5 and v > m["wrist_roll_speed_max"][0]:
                    m["wrist_roll_speed_max"] = [round(v, 3), side, round(t, 3)]
                prev = vs[k - 1][1][j] if k > 0 else None
                if prev is not None and abs(sv - prev) > m["joint_dv_max"][0]:
                    m["joint_dv_max"] = [round(abs(sv - prev), 3), side, j + 1, round(t, 3)]
                if cmd:                  # measured against commanded (replaces the move-log proxy for this arm)
                    # against the NEAREST commanded speed within +-CMD_WINDOW_S: a commanded target STEP (a new plan
                    # re-anchored to the measured pose, or a move whose first waypoint jumps) gives one frame of
                    # huge commanded speed the servo never follows; it is not a kick (jh-l12-cost, Nov 28: T937 J4
                    # re-anchor 9.9 rad/s commanded vs 0.21 measured; T965 0.107 rad step). A kick is measured motion
                    # that no nearby command explains.
                    cw = [vs[i][2][j] for i in range(max(0, k - CW), min(len(vs), k + CW + 1))
                          if vs[i][2][j] is not None]
                    kv = min(abs(sv - c) for c in cw) if cw else None
                else:
                    kv = v if hold else None
                if kv is None:
                    continue
                if kv > HOLD_KICK_RAD_S and _closing(ex, side, t):
                    if not tr or t - tr["last_t"] > HOLD_SETTLE_S:
                        tr["events"] = tr.get("events", 0) + 1
                    tr.setdefault("first_t", round(t, 3))
                    tr["last_t"] = round(t, 3)
                    if kv > tr.get("max_rad_s", 0.0):
                        tr.update(max_rad_s=round(kv, 3), joint=j + 1, t=round(t, 3))
                elif catchup and cmd and kv > HOLD_KICK_RAD_S and (c := catch_up(ex, vs, side, j, k))["ok"]:
                    if not cu or t - cu["last_t"] > HOLD_SETTLE_S:
                        cu["events"] = cu.get("events", 0) + 1
                    cu.setdefault("first_t", round(t, 3))
                    cu["last_t"] = round(t, 3)
                    if kv > cu.get("max_rad_s", 0.0):
                        cu.update(max_rad_s=round(kv, 3), joint=j + 1, t=round(t, 3), lag_rad=c["e0_rad"],
                                  held_s=c["held_s"], bound_rad_s=c["bound_rad_s"], overshoot_rad=c["overshoot_rad"])
                elif kv > m["hold_speed_max"][0]:
                    m["hold_speed_max"] = [round(kv, 3), side, j + 1, round(t, 3)]
        if tr:
            m["closing_hand_transients"][side] = {k: tr[k] for k in ("events", "max_rad_s", "joint", "t", "first_t")}
        if cu:
            m["catch_up_events"][side] = {k: cu[k] for k in ("events", "max_rad_s", "joint", "t", "first_t", "lag_rad",
                                                             "held_s", "bound_rad_s", "overshoot_rad")}
        if reversal:                     # v2 criterion 11 (report-only)
            _reversals(vs, side, cmd, moves, ex, m.setdefault("reversal_kicks", {}))
        for k in range(W, len(ex)):      # the pointers, on a holding arm, over the window ending at frame k
            a, b = ex[k - W], ex[k]
            if not (0 < b["t"] - a["t"] <= W * FRAME_DT_MAX_S) or not _holding(moves, side, b["t"]) \
                    or not _holding(moves, side, a["t"]):
                continue
            g0, g1 = _num(a.get(f"{side}_g")), _num(b.get(f"{side}_g"))
            if g0 is not None and g1 is not None and g1 - g0 > m["hold_finger_open_m"][0]:
                m["hold_finger_open_m"] = [round(g1 - g0, 5), side, round(b["t"], 3)]
            t0, t1 = a.get(f"{side}_tau"), b.get(f"{side}_tau")
            if isinstance(t0, list) and isinstance(t1, list):
                for j, (x, y) in enumerate(zip(t0[:6], t1[:6])):
                    x, y = _num(x), _num(y)
                    if x is not None and y is not None and abs(y - x) > m["hold_tau_jump_nm"][0]:
                        m["hold_tau_jump_nm"] = [round(abs(y - x), 3), side, j + 1, round(b["t"], 3)]
    for f in ex:
        for side in ("left", "right"):
            g = _num(f.get(f"{side}_g"))
            if g is not None and (m["finger_min_m"][0] is None or g < m["finger_min_m"][0]):
                m["finger_min_m"] = [round(g, 5), side, round(f["t"], 3)]
            tau = f.get(f"{side}_tau")
            if isinstance(tau, list):
                for j, (x, c) in enumerate(zip(tau, ceil)):
                    x = _num(x)
                    if x is not None and abs(x) / c > m["tau_ceiling_ratio_max"][0]:
                        m["tau_ceiling_ratio_max"] = [round(abs(x) / c, 3), side, j + 1, round(f["t"], 3)]
    return m


def robot_problems(m: dict) -> list[str]:
    """The decisive robot criteria (each alone makes the episode a blow-up)."""
    out = []
    v, side, j, t = m["hold_speed_max"]
    if v > HOLD_KICK_RAD_S:
        how = ("faster than its commanded speed" if m["hold_coverage"].get(side) == "commanded q per frame"
               else "while its arm had no commanded move")
        out.append(f"{side} J{j} kicked: {v:.1f} rad/s {how} (t {t} s; bound {HOLD_KICK_RAD_S})")
    v, side, j, t = m["joint_speed_max"]
    if v > JOINT_SPEED_RAD_S:
        out.append(f"{side} J{j} at {v:.1f} rad/s between two executor frames (t {t} s; bound {JOINT_SPEED_RAD_S})")
    v, side, t = m["wrist_roll_speed_max"]
    if v > WRIST_ROLL_RAD_S:
        out.append(f"{side} wrist roll J6 at {v:.1f} rad/s (t {t} s; bound {WRIST_ROLL_RAD_S})")
    v, side, j, t = m["joint_dv_max"]
    if v > JOINT_DV_RAD_S:
        out.append(f"{side} J{j} jumped: its velocity changed by {v:.1f} rad/s in one 1/30 s frame (t {t} s)")
    r, side, j, t = m["tau_ceiling_ratio_max"]
    if r > TAU_SPIKE_X:
        c = (m.get("tau_ceiling_nm") or TAU_CEILING_NM)[j - 1]
        out.append(f"{side} J{j} torque reading {r:.1f} x its recorded ceiling {c:g} N m (t {t} s)")
    return out


def robot_pointers(m: dict, task: str | None) -> list[str]:
    """Signs that never decide alone (named with a verdict made by a decisive criterion)."""
    out = []
    g, side, t = m["finger_min_m"]
    norm, src = finger_normal(task)
    if g is not None and g < norm - FINGER_MARGIN_M:
        out.append(f"{side} finger reading {1000 * g:.1f} mm, below {src} {1000 * norm:.1f} mm (t {t} s)")
    for side, tr in sorted((m.get("closing_hand_transients") or {}).items()):
        out.append(f"closing-hand transient: {side} J{tr['joint']} up to {tr['max_rad_s']:.1f} rad/s while the {side} "
                   f"hand closed ({tr['events']} event(s), first at t {tr['first_t']} s)")
    for side, cu in sorted((m.get("catch_up_events") or {}).items()):   # v2 only: flagged, never decisive
        out.append(f"catch-up (flagged): {side} J{cu['joint']} {cu['max_rad_s']:.1f} rad/s toward its command after a "
                   f"{abs(cu['lag_rad']):.3f} rad lag held {cu['held_s']:.2f} s (servo bound {cu['bound_rad_s']:.1f} rad/s; "
                   f"overshoot {cu['overshoot_rad']:.3f} rad; t {cu['t']} s; {cu['events']} event(s))")
    for side, rv in sorted((m.get("reversal_kicks") or {}).items()):   # v2 only (absent in v1 measures)
        if rv.get("events"):
            out.append(f"reversal kick (report-only): {side} J{rv['joint']} {rv['from_rad_s']:+.1f} -> {rv['to_rad_s']:+.1f} "
                       f"rad/s within {rv['within_s']:.2f} s, not commanded (t {rv['t']} s; {rv['events']} event(s)"
                       f"{'; the hand was closing' if rv.get('closing') else ''})")
    gaps = sorted({c for c in (m.get("hold_coverage") or {}).values() if c and c.startswith("gap")})
    for g in gaps:
        out.append(f"kick check not run ({g})")
    d, side, j, t = m["hold_tau_jump_nm"]
    if d > TAU_JUMP_NM:
        out.append(f"{side} J{j} torque jumped {d:.1f} N m in {POINTER_WINDOW_S} s while its arm held (t {t} s)")
    return out


def _floor(frame: str) -> float:
    return FLOOR_ROBOT_Z if frame == "robot" else FLOOR_STAGE_Z


def _place_problems(name: str, pts: list, frame: str, pointers: list | None = None) -> list[str]:
    """Through the floor / thrown far (decisive), for one body's positions in time order (first = start). Off the table
    is a POINTER only (Hegemon, Nov 28): a robot that knocks a part off the table has failed for real, and an INVALID
    verdict would drop that arm's own failure from the score; it is named beside a decisive criterion when one fires."""
    if not pts:
        return []
    fl = _floor(frame)
    z0 = pts[0][2]
    out = []
    lo = min(p[2] for p in pts)
    if lo < fl - BELOW_FLOOR_M:
        out.append(f"{name} below the floor ({lo - fl:+.3f} m)")
    elif z0 - fl >= OFF_TABLE_FROM_M and lo - fl <= ON_FLOOR_M and pointers is not None:
        pointers.append(f"{name} off the table (from {z0 - fl:.3f} m to {lo - fl:.3f} m above the floor)")
    far = max(math.dist(p[:2], pts[0][:2]) for p in pts)
    if far > FAR_M:
        out.append(f"{name} {far:.2f} m from where it started")
    return out


def task_surfaces(d: Path, spec: dict | None = None) -> tuple[list | None, dict, str]:
    """v2 criterion 12: (the kit task's declared work surfaces [(cx, cy, hx, hy, surface_z)] in the stage frame, the
    layout's start positions {prop: xyz}, the source or the gap). From the cell's spec (`spec`, else the pulled dir's
    spec.json): params.kit.tid -> REPO/tasks/<tid>/task.json routine_cfg (every dict with center, half and a numeric
    surface_z), params.kit.layout.items (`at`). None: no support geometry (the gap named)."""
    if spec is None:
        try:
            spec = json.loads((Path(d) / "spec.json").read_text())
        except (OSError, ValueError):
            return None, {}, "gap: no spec.json in the episode dir"
    kit = ((spec.get("params") or {}).get("kit") or {}) if isinstance(spec, dict) else {}
    tid = kit.get("tid") if isinstance(kit, dict) else None
    if not isinstance(tid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", tid):
        return None, {}, "gap: not a kit cell (no params.kit.tid): no support geometry"
    starts = {n: _xyz(it.get("at")) for n, it in ((kit.get("layout") or {}).get("items") or {}).items()
              if isinstance(it, dict) and not it.get("absent") and _xyz(it.get("at"))}
    try:
        task = json.loads((REPO / "tasks" / tid / "task.json").read_text())
    except (OSError, ValueError):
        return None, starts, f"gap: tasks/{tid}/task.json unreadable"
    out: list = []

    def walk(o):
        if isinstance(o, dict):
            c, h, z = o.get("center"), o.get("half"), _num(o.get("surface_z"))
            if z is not None and isinstance(c, list) and isinstance(h, list) and len(c) >= 2 and len(h) >= 2 \
                    and all(_num(x) is not None for x in (*c[:2], *h[:2])):
                out.append((float(c[0]), float(c[1]), abs(float(h[0])), abs(float(h[1])), z))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(task.get("routine_cfg") or {})
    if not out:
        return None, starts, f"gap: tasks/{tid} declares no work surface (routine_cfg center/half/surface_z)"
    return sorted(set(out)), starts, f"tasks/{tid}/task.json routine_cfg ({len(set(out))} surfaces)"


def _inside(r: tuple, xy, grow: float = 0.0) -> bool:
    return abs(xy[0] - r[0]) <= r[2] + grow and abs(xy[1] - r[1]) <= r[3] + grow


def support_of(regions: list, start: list) -> tuple[float, list] | None:
    """(support top, its footprint regions) of a prop that started with its centre at `start` (stage frame): the
    highest declared surface at most SUPPORT_REACH_M below the centre (one whose box, grown SUPPORT_START_GROW_M,
    holds the start first); its footprint = every region at that height. None: no declared surface under it."""
    z0 = start[2]
    cands = [r for r in regions if r[4] <= z0 + SAME_SURFACE_M and z0 - r[4] <= SUPPORT_REACH_M]
    if not cands:
        return None
    held = [r for r in cands if _inside(r, start, SUPPORT_START_GROW_M)]
    s = max(r[4] for r in (held or cands))
    return s, [r for r in regions if abs(r[4] - s) <= SAME_SURFACE_M]


def through_surface(name: str, regions: list, start: list, pts: list) -> str | None:
    """v2 criterion 12 for one prop: `pts` = its later stage-frame positions in time order (the last = its final pose).
    -> the reason, or None."""
    sup = support_of(regions, start)
    if sup is None or not pts:
        return None
    s, foot = sup

    def bad(p) -> bool:
        if p[2] >= s - THROUGH_M or p[2] - FLOOR_STAGE_Z <= ON_FLOOR_M or not any(_inside(r, p) for r in foot):
            return False
        # resting on a lower declared surface there (a drawer, a sink) is a place, not a penetration
        return not any(r[4] < s - SAME_SURFACE_M and _inside(r, p) and p[2] >= r[4] - THROUGH_M for r in regions)
    flags = [bad(p) for p in pts]
    hit = None
    if flags[-1]:
        hit = pts[-1]
    else:
        for i in range(len(flags) - 1):
            if flags[i] and flags[i + 1]:
                hit = pts[i + 1]
                break
    if hit is None:
        return None
    return (f"{name} through its support: centre {s - hit[2]:.3f} m below the top of the surface it started on "
            f"(z {hit[2]:.3f} vs {s:.3f}) inside its footprint at ({hit[0]:.3f}, {hit[1]:.3f})"
            f"{' at its final pose' if flags[-1] else ' for two 10 Hz samples'}")


def arm_motion(ex: list) -> list:
    """[(t, a bound on how fast either hand can move anything, m/s)] from the executor frames (30 Hz): per arm
    HAND_REACH_M x the summed |speed| of J1-J5 + WRIST_RADIUS_M x |J6 speed| (a held body sits near the roll axis), the
    larger arm, averaged over HAND_AVG_FRAMES frames (a one-frame reading spike is not a hand moving)."""
    raw = []
    for a, b in zip(ex, ex[1:]):
        dt = b["t"] - a["t"]
        if dt <= 1e-6:
            continue
        best = 0.0
        for side in ("left", "right"):
            qa, qb = a.get(f"{side}_q"), b.get(f"{side}_q")
            if isinstance(qa, list) and isinstance(qb, list) and len(qa) == len(qb) >= 6:
                d = [abs(y - x) / dt if _num(x) is not None and _num(y) is not None else 0.0 for x, y in zip(qa, qb)]
                best = max(best, HAND_REACH_M * sum(d[:5]) + WRIST_RADIUS_M * sum(d[5:6]))
        raw.append((b["t"], best))
    n = HAND_AVG_FRAMES
    return [(raw[i][0], sum(v for _, v in raw[max(0, i - n + 1):i + 1]) / len(raw[max(0, i - n + 1):i + 1]))
            for i in range(len(raw))]


def unexplained(ser: dict, ex: list, m: dict) -> list[str]:
    """v2 criterion 13: per tracked body (watch `w:`, task object `p:`), the horizontal speed between two 10 Hz samples
    (both off the floor) above what the arms explain. Records m.unexplained_max (the largest speed / bound ratio)."""
    mo = arm_motion(ex)
    out, worst = [], [0.0, None, None, None, None]
    if not mo:
        m["unexplained_max"] = {"ratio": None, "why": "gap: no executor frames"}
        return out
    for name, pts in ser.items():
        if not name.startswith(("w:", "p:")):
            continue
        for (t0, a, fr), (t1, b, _) in zip(pts, pts[1:]):
            dt = t1 - t0
            fl = _floor(fr)
            if dt < 0.05 or a[2] - fl <= ON_FLOOR_M or b[2] - fl <= ON_FLOOR_M:
                continue
            v = math.dist(a[:2], b[:2]) / dt
            bound = max([s for t, s in mo if t0 - UNEXPLAINED_WINDOW_S <= t <= t1] or [0.0]) + UNEXPLAINED_SLACK_MPS
            if v / bound > worst[0]:
                worst = [v / bound, name, round(t1, 3), round(v, 3), round(bound, 3)]
            if v > bound and not any(o.startswith(f"unexplained displacement: {name} ") for o in out):
                out.append(f"unexplained displacement: {name} moved {v:.2f} m/s horizontally at t {t1:.2f} s; the arms' "
                           f"fastest motion in the {UNEXPLAINED_WINDOW_S:g} s before explains at most {bound:.2f} m/s")
    m["unexplained_max"] = {"ratio": round(worst[0], 3), "body": worst[1], "t": worst[2], "mps": worst[3],
                            "bound_mps": worst[4]}
    return out


def frozen_windows(ex: list) -> list:
    """Criterion 3's windows: [(i0, i1)] executor frame index ranges over which every reading of both arms (EXEC_KEYS)
    is bit-identical frame to frame, each lasting FREEZE_S or longer (ex[i1].t - ex[i0].t, as v1 measures it)."""
    out, i0 = [], None
    for i in range(1, len(ex)):
        a, b = ex[i - 1], ex[i]
        same = all(b.get(k) == a.get(k) for k in EXEC_KEYS) and any(a.get(k) is not None for k in EXEC_KEYS)
        if same and i0 is None:
            i0 = i - 1
        if i0 is not None and (not same or i == len(ex) - 1):
            i1 = i if same else i - 1
            if ex[i1]["t"] - ex[i0]["t"] >= FREEZE_S:
                out.append((i0, i1))
            i0 = None
    return out


def grip_commands(log_text: str | None) -> dict:
    """The routine's gripper commands from its move log: {side: [t]} (`close` / `open` lines)."""
    out: dict = {"left": [], "right": []}
    for t, side in GRIP_LINE.findall(log_text or ""):
        out[side].append(float(t))
    return out


def frozen_command(ex: list, i0: int, i1: int, side: str, moves: dict | None, coverage: str | None,
                   grips: dict | None = None) -> tuple[str, str]:
    """v2 criterion 3: what `side` was COMMANDED to do over the frozen window ex[i0..i1]. -> ("move", what) |
    ("still", source) | ("unknown", the gap). Source as the kick check: the commanded q per frame when every frame
    carries it, else the move-log proxy."""
    t0, t1 = ex[i0]["t"], ex[i1]["t"]
    if ex and all(isinstance(f.get(f"{side}_q_cmd"), list) for f in ex):
        # amendment B (after the first count): the target must have departed FREEZE_CMD_OVERLAP_S before W's last frame
        # (a command on W's last frame is what ends W: the joints answer in that frame, the gripper in the next)
        c0, g0 = ex[i0][f"{side}_q_cmd"], _num(ex[i0].get(f"{side}_g_cmd"))
        best, bj, first, gbest, gfirst = 0.0, None, None, 0.0, None
        for f in ex[i0:i1 + 1]:
            for j, (x, y) in enumerate(zip(c0[:6], f[f"{side}_q_cmd"][:6])):
                x, y = _num(x), _num(y)
                if x is not None and y is not None and abs(y - x) > best:
                    best, bj = abs(y - x), j + 1
                if x is not None and y is not None and abs(y - x) > FREEZE_CMD_RAD and first is None:
                    first = f["t"]
            g = _num(f.get(f"{side}_g_cmd"))
            if g0 is not None and g is not None:
                gbest = max(gbest, abs(g - g0))
                if abs(g - g0) > FREEZE_GRIP_CMD_M and gfirst is None:
                    gfirst = f["t"]
        if first is not None and t1 - first >= FREEZE_CMD_OVERLAP_S - 1e-9:
            return "move", (f"its commanded J{bj} target moved {best:.3f} rad from t {first:.2f} s, unanswered "
                            f"{t1 - first:.2f} s")
        if gfirst is not None and t1 - gfirst >= FREEZE_CMD_OVERLAP_S - 1e-9:
            return "move", (f"its gripper target moved {1000 * gbest:.1f} mm from t {gfirst:.2f} s, unanswered "
                            f"{t1 - gfirst:.2f} s")
        return "still", "commanded q per frame"
    if moves is None:
        return "unknown", coverage or "gap: no command source"
    spans = [(a, b, "planned move") for a, b in moves.get(side) or []]
    spans += [(g, g + FREEZE_CMD_OVERLAP_S, "gripper command") for g in (grips or {}).get(side) or []]
    for a, b, what in spans:
        if min(b, t1) - max(a, t0) >= FREEZE_CMD_OVERLAP_S - 1e-9:
            return "move", f"a {what} at {a:.2f}-{b:.2f} s in its move log"
    return "still", "move log"


def stale_props(trace: list, t0: float, t1: float) -> str | None:
    """v2 criterion 3: a watched prop whose pose (`w`) is bit-identical across two consecutive 10 Hz samples inside
    [t0, t1] while its PhysX speed (`wv`) reads PROP_STALE_MPS or more at both: a body PhysX says is moving whose
    transform is not being written. -> the first such, named, or None."""
    smp = [e for e in trace or [] if isinstance(e.get("t"), (int, float)) and t0 - 1e-9 <= e["t"] <= t1 + 1e-9]
    for a, b in zip(smp, smp[1:]):
        for n, p in (a.get("w") or {}).items():
            q = (b.get("w") or {}).get(n)
            va, vb = _num((a.get("wv") or {}).get(n)), _num((b.get("wv") or {}).get(n))
            if _xyz(p) and p == q and va is not None and vb is not None and min(va, vb) >= PROP_STALE_MPS:
                return f"w:{n} read an unchanged pose at t {a['t']:.2f}-{b['t']:.2f} s while its PhysX speed read " \
                       f"{va:.2f} / {vb:.2f} m/s"
    return None


def freeze_verdict(ex: list, trace: list, moves: dict | None, coverage: str | None, log_text: str | None,
                   physx_invalid: int = 0) -> dict:
    """v2 criterion 3 bounded (criterion 14): every frozen window judged by what the arms were commanded to do.
    -> {"why": the decisive line or None, "decisive_s": the longest decisive window, "still": {side: {...}}}."""
    grips = grip_commands(log_text)
    dec, still = None, {}
    for i0, i1 in frozen_windows(ex):
        t0, t1 = ex[i0]["t"], ex[i1]["t"]
        dur = t1 - t0
        cmd = {s: frozen_command(ex, i0, i1, s, moves, coverage, grips) for s in ("left", "right")}
        because = [f"while the {s} arm was commanded to move ({w})" for s, (k, w) in cmd.items() if k == "move"]
        because += [f"and the {s} arm's command is unknown ({w})" for s, (k, w) in cmd.items() if k == "unknown"]
        sp = stale_props(trace, t0, t1)
        if sp:
            because.append(f"and {sp}")
        if physx_invalid:
            because.append(f"with {physx_invalid} 'Invalid PhysX transform' line(s) in the server log")
        if because:
            if dec is None or dur > dec[0]:
                dec = (dur, t0, "; ".join(because))
            continue
        for s, (_k, src) in cmd.items():
            e = still.setdefault(s, {"events": 0, "max_s": 0.0, "t": None, "total_s": 0.0, "source": src})
            e["events"] += 1
            e["total_s"] = round(e["total_s"] + dur, 3)
            if dur > e["max_s"]:
                e["max_s"], e["t"] = round(dur, 3), round(t0, 3)
    why = None
    if dec is not None:
        why = (f"robot frozen for {dec[0]:.2f} s (every joint, torque and finger reading bit-identical) from t "
               f"{dec[1]:.2f} s {dec[2]}")
    return {"why": why, "decisive_s": round(dec[0], 3) if dec else 0.0, "still": still}


def still_freeze_pointer(still: dict) -> str | None:
    """The pointer line for the still freezes (v2 criterion 14), or None."""
    if not still:
        return None
    e = max(still.values(), key=lambda x: x["max_s"])
    srcs = ", ".join(sorted({f"{s}: {x['source']}" for s, x in still.items()}))
    return (f"robot at rest (still freeze, not a blow-up): both arms unchanged at the recorded resolution for "
            f"{e['max_s']:.2f} s from t {e['t']} s, commanded still ({e['events']} window(s), "
            f"{e['total_s']:.2f} s in all; {srcs})")


def transients_by_task(rows: list) -> dict:
    """Ruling B' condition 1: the closing-hand transients of a set of lane rows (each row's `blowup_check`), per task and
    arm: {task: {side: {"episodes": n, "events": n, "max_rad_s": v}}}, plus the kick-check coverage gaps per task
    {task: {"gaps": {coverage: n}}}. For the generation report; a known item for the pad/contact canary."""
    out: dict = {}
    for r in rows or []:
        bc = (r or {}).get("blowup_check") or {}
        m = bc.get("m") or {}
        task = str(r.get("task") or (r.get("cell_key") or "?").split("/")[0])
        for side, tr in (m.get("closing_hand_transients") or {}).items():
            e = out.setdefault(task, {}).setdefault(side, {"episodes": 0, "events": 0, "max_rad_s": 0.0})
            e["episodes"] += 1
            e["events"] += int(tr.get("events") or 0)
            e["max_rad_s"] = max(e["max_rad_s"], float(tr.get("max_rad_s") or 0.0))
        for c in set((m.get("hold_coverage") or {}).values()):
            if c and str(c).startswith("gap"):
                g = out.setdefault(task, {}).setdefault("gaps", {})
                g[c] = g.get(c, 0) + 1
        for side, sf in (m.get("still_freezes") or {}).items():   # v2 rows only: robots at rest (criterion 14)
            e = out.setdefault(task, {}).setdefault("still_freezes", {}).setdefault(
                side, {"episodes": 0, "events": 0, "max_s": 0.0})
            e["episodes"] += 1
            e["events"] += int(sf.get("events") or 0)
            e["max_s"] = max(e["max_s"], float(sf.get("max_s") or 0.0))
        for side, cu in (m.get("catch_up_events") or {}).items():  # v2 rows only: the flagged catch-ups
            e = out.setdefault(task, {}).setdefault("catch_up_events", {}).setdefault(
                side, {"episodes": 0, "events": 0, "max_rad_s": 0.0})
            e["episodes"] += 1
            e["events"] += int(cu.get("events") or 0)
            e["max_rad_s"] = max(e["max_rad_s"], float(cu.get("max_rad_s") or 0.0))
        for side, rv in (m.get("reversal_kicks") or {}).items():   # v2 rows only: the report-only reversal kicks
            if rv.get("events"):
                e = out.setdefault(task, {}).setdefault("reversal_kicks", {}).setdefault(
                    side, {"episodes": 0, "events": 0, "max_rad_s": 0.0})
                e["episodes"] += 1
                e["events"] += int(rv["events"])
                e["max_rad_s"] = max(e["max_rad_s"], float(rv.get("max_rad_s") or 0.0))
    return out


def scan(ep_dir: Path, res: dict | None = None, backend: str | None = "isaac", key: str | None = None,
         spec: dict | None = None) -> dict:
    """Check one pulled episode dir. -> {"verdict": "ok" | "blowup" | "apparatus", "why": [...], "m": {measures}}.
    "blowup": the episode is invalid (BLOWUP); "apparatus": the check could not run (invalid, retried).
    `key` "v2" (exam blowup_check v2): criteria 8-11 too, and a blowup verdict carries `reason` (the first decisive
    class: REASON_PHYSICS, REASON_INTEGRITY or REASON_CAP, with what fired). None / "v1": exactly v1."""
    v2 = key == "v2"
    d = Path(ep_dir)
    why: list[str] = []
    m: dict = {}
    app: list[str] = []
    # 1. the server log, through the box-side digest (not on MuJoCo: no PhysX)
    if backend != "mujoco":
        dg = None
        raw = _read(d / DIGEST)
        if raw is None:
            app.append("no server-log digest")
        else:
            try:
                dg = json.loads(raw)
            except ValueError:
                app.append("unreadable server-log digest")
        if dg is not None:
            files = dg.get("files") or []
            m["server_logs"] = len(files)
            m["physx_invalid_lines"] = sum(int(f.get("warn") or 0) for f in files)
            m["server_error_lines"] = sum(int(f.get("errors") or 0) for f in files)
            # PhysX GPU capacity overflow (aggregate pairs, found/lost pairs, broadphase): contacts are MISSED, so parts
            # pass through each other or kick (SET padlock, Nov 28: gpuTotalAggregatePairsCapacity 1024 overflowed ->
            # locks through their slabs and a kick-open). Digest v1 did not count it (0 = not seen, not "none").
            m["physx_overflow_lines"] = sum(int(f.get("overflow") or 0) for f in files)
            m["digest_version"] = dg.get("v")
            if v2 and any(isinstance(f.get("classes"), dict) for f in files):   # digest v3: per class, per episode
                m["physx_error_classes"] = {k: sum(int((f.get("classes") or {}).get(k) or 0) for f in files)
                                            for k in (*OVERFLOW_CLASSES, "physx_error_other")}
            if m["physx_overflow_lines"]:
                first = next((f["overflow_first"][0] for f in files if f.get("overflow_first")), [None, ""])
                why.append(f"{m['physx_overflow_lines']} PhysX capacity-overflow line(s) in the server log (missed "
                           f"contacts), first at line {first[0]}: {str(first[1])[:160]}")
            if not files:
                app.append("no server log in the episode dir")
            if m["physx_invalid_lines"]:
                first = next((f["warn_first"][0] for f in files if f.get("warn_first")), [None, ""])
                why.append(f"{m['physx_invalid_lines']} 'Invalid PhysX transform' line(s) in the server log, first at "
                           f"line {first[0]}: {str(first[1])[:160]}")
    # 2. non-finite numbers
    nf = [0]

    def _const(tok):            # json's NaN / Infinity / -Infinity tokens (numbers only, never text inside a string)
        nf[0] += 1
        return float(tok.replace("Infinity", "inf"))

    tr: dict = {}
    ttxt = _read(d / "trace.json")
    if ttxt:
        try:
            tr = json.loads(ttxt, parse_constant=_const)
        except ValueError:
            app.append("unreadable trace.json")
    rtxt = _read(d / "result.json")
    if rtxt:
        try:
            r2 = json.loads(rtxt, parse_constant=_const)
            res = r2 if res is None else res
        except ValueError:
            pass
    res = res or {}
    m["nonfinite_tokens"] = nf[0]
    if nf[0]:
        why.append(f"{nf[0]} non-finite number(s) in trace.json / result.json")
    # 3. the robot frozen
    ex = [f for f in (tr.get("exec") or []) if isinstance(f, dict) and isinstance(f.get("t"), (int, float))]
    best, start = 0.0, None
    for a, b in zip(ex, ex[1:]):
        if all(b.get(k) == a.get(k) for k in EXEC_KEYS) and any(a.get(k) is not None for k in EXEC_KEYS):
            start = a["t"] if start is None else start
            best = max(best, b["t"] - start)
        else:
            start = None
    m["robot_frozen_s"] = round(best, 3)
    log = _read(d / "episode.log")
    moves, coverage = planned_moves(log)
    if v2:                                    # 14. decisive only with the robot commanded to move (or unknown)
        fz = freeze_verdict(ex, tr.get("trace") or [], moves, coverage, log, int(m.get("physx_invalid_lines") or 0)) \
            if best >= FREEZE_S else {"why": None, "decisive_s": 0.0, "still": {}}
        m["robot_frozen_moving_s"] = fz["decisive_s"]
        m["still_freezes"] = fz["still"]
        if fz["why"]:
            why.append(fz["why"])
    elif best >= FREEZE_S:
        why.append(f"robot frozen for {best:.2f} s (every joint, torque and finger reading bit-identical)")
    rm = robot_measures(ex, moves, coverage, reversal=v2, catchup=v2,  # 6. the robot's own frames vs the commands
                        ceiling=TAU_CEILING_NM_V2 if v2 else None)
    m.update(rm)
    why += robot_problems(rm)
    task = str(res.get("task") or "") or None
    pointers = robot_pointers(rm, task)
    if v2 and still_freeze_pointer(m.get("still_freezes")):
        pointers.append(still_freeze_pointer(m["still_freezes"]))
    if v2 and (m.get("physx_error_classes") or {}).get("physx_error_other"):
        pointers.append(f"{m['physx_error_classes']['physx_error_other']} other PhysX [Error] line(s) in the server log")
    m["pointers"] = pointers
    trips = [(int(j), float(tq), float(dq)) for j, tq, dq in CAP_TRIP.findall(" ".join(
        (x or "")[:2_000_000] for x in (rtxt, log)))]
    m["capacity_trip_dq_max"] = max([dq for _, _, dq in trips] or [0.0])
    for j, tq, dq in trips:
        if dq >= CAP_TRIP_DQ_RAD_S:
            why.append(f"capacity trip on J{j} at |dq| {dq:.1f} rad/s (|tau| {tq:.1f} N m)")
            break
    # 4. speeds and 5. places, per tracked body
    ser = _series(tr.get("trace") or [])
    vmax, vbody = 0.0, None
    for name, pts in ser.items():
        for (t0, a, _), (t1, b, _) in zip(pts, pts[1:]):
            dt = t1 - t0
            if dt >= 0.02:
                v = math.dist(a, b) / dt
                if v > vmax:
                    vmax, vbody = v, name
        why += _place_problems(name, [p for _, p, _ in pts], pts[0][2], pointers)
    for e in tr.get("trace") or []:          # 7. the watch's PhysX linear speed per prop (lineage 12 kit watch)
        for n, v in (e.get("wv") or {}).items():
            v = _num(v)
            if v is not None and v > vmax:
                vmax, vbody = v, f"wv:{n} (PhysX speed at t {e.get('t')} s)"
    m["max_body_speed_mps"] = round(vmax, 3)
    if vmax > SPEED_MPS:
        why.append(f"{vbody} at {vmax:.2f} m/s between two 10 Hz samples")
    s0 = ((tr.get("snap0") or {}).get("props")) or {}
    s1 = ((tr.get("snap1") or {}).get("props")) or {}
    for n, a in s0.items():
        a, b = _xyz(a), _xyz(s1.get(n))
        if a and b and f"w:{n}" not in ser:
            why += _place_problems(f"snap:{n}", [a, b], "robot", pointers)
    if v2:                                    # 12. through a surface, 13. unexplained displacement
        regs, starts, src = task_surfaces(d, spec)
        m["support_geometry"] = src
        if regs:
            finals = {n: _xyz(v) for n, v in (((res.get("gt") or {}) if isinstance(res.get("gt"), dict) else {})
                                             .get("objects") or {}).items() if _xyz(v)}
            for n in sorted(set(starts) | {k[2:] for k in ser if k.startswith("w:")}):
                wp = [p for _, p, fr in ser.get(f"w:{n}", []) if fr == "stage"]
                start = wp[0] if wp else starts.get(n)
                later = (wp[1:] if wp else []) + ([finals[n]] if n in finals else [])
                if start and later:
                    hit = through_surface(n, regs, start, later)
                    if hit:
                        why.append(hit)
        why += unexplained(ser, ex, m)
    dr = [(n, v) for n, v in (res.get("drift_mm") or {}).items() if isinstance(v, (int, float))]
    m["max_drift_mm"] = max([v for _, v in dr] or [0.0])
    for n, v in dr:
        if v > 1000 * FAR_M:
            why.append(f"{n} moved {v / 1000:.2f} m (drift_mm)")
    why = list(dict.fromkeys(why))
    reason = REASON_PHYSICS if why else None
    if v2:                                    # 8. apparatus integrity, 9. cap over-turn (a task's judge writes them)
        gt = res.get("gt") if isinstance(res.get("gt"), dict) else {}
        ap = gt.get("apparatus") if isinstance(gt.get("apparatus"), dict) else {}
        intact = {k: v for k, v in ap.items() if str(k).endswith("_intact")}
        if intact:
            m["apparatus_intact"] = intact
        broken = sorted(k for k, v in intact.items() if v is False)
        if broken:
            why.append("apparatus integrity broken: " + ", ".join(f"{k} false" for k in broken))
            reason = reason or f"{REASON_INTEGRITY}: {', '.join(f'{k} false' for k in broken)}"
        cp = gt.get("cap") if isinstance(gt.get("cap"), dict) else {}
        turn = _num(cp.get("turn_past_seat_deg"))
        if turn is not None:
            m["cap_turn_past_seat_deg"] = round(turn, 2)
            if turn > CAP_TURN_MAX_DEG:
                why.append(f"cap turned {turn:.1f} deg past its seat (> {CAP_TURN_MAX_DEG:g} deg: model fault)")
                reason = reason or f"{REASON_CAP}: {turn:.1f} deg past its seat > {CAP_TURN_MAX_DEG:g}"
    if why:                                   # the pointers are named only beside a decisive criterion
        why += [f"pointer: {p}" for p in pointers]
    verdict = "blowup" if why else ("apparatus" if app else "ok")
    out = {"verdict": verdict, "why": why or app, "m": m}
    if v2 and verdict == "blowup":
        out["reason"] = reason
    return out
