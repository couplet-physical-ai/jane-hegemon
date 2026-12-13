# Arm give: how far the arm yields under load (D99 note 16)

A real arm does not hold its tool exactly where it is told. Its joints are servo motors that push back in proportion
to how far they are pushed off target, so a weight in the hand moves the tool; the gears and links twist a little;
the gears have play (backlash); and joint friction lets the arm come to rest anywhere inside a small band around its
target. If the twin gives differently from the real arm, routines learn the wrong corrections.

D99 note 16 asked for it to be measured on both sides and modelled where the real figures are on record. Worker
era2-sag, Nov 24. Lab side (physical-ai-lab `29d1904`, new files only): `robots/docs/arm-give-measurement.md` (the
full record, the real-arm test, the file format), tools `robots/tools/give_lab/`.

## What the twin does: it already runs the real controller's recorded law and gains

- The lane's server drives each joint with Anvil's recorded teleop gains (kp 40/65/65/25/12/12 N m/rad, kd
  3/4.5/4.5/0.7/0.2/0.2) plus a gravity feed-forward for the arm's own weight, every physics tick (240 Hz). This is
  the law Anvil documents for the real arm (MIT-mode impedance with model-based gravity compensation). A held object
  is not compensated, on either side. Read back from PhysX on a live lane server, not taken from a config file.
- The stiff `sim_hold` gains (about ten times stiffer) noted in openyam-bench `specs/openyam.yaml` are an unused
  asset variant: no lane runs them. The premise "the twin is too stiff" is wrong.
- MuJoCo (the Era-1 gate) runs the same gains, the same feed-forward and the same joint friction.
- So nothing changes in the model, and there is no new key: a key would select what already runs. Lineages 9 and 10
  run the same arm.

## How far the twin gives (measured on Isaac lanes, Nov 24)

Lab tool `robots/tools/give_lab/sag.py` (physical-ai-lab `29d1904`), Tokyo pool boxes (iteration class), both arms.
The tool reaches straight ahead of the arm at 0.25 / 0.40 / 0.55 m (near / middle / far) and 0.17 / 0.30 m high, its
approach tilted 45 degrees; a cube of the given mass is squeezed in the gripper and then dropped. How far the tool
moves, by forward kinematics of the measured joints (mm; full table and method in the lab page):

| reach @ height | 0.25 kg | 0.5 kg | 1.0 kg | servo law tau/kp, 0.5 kg | MuJoCo, 0.5 kg |
|---|---|---|---|---|---|
| near @0.17 (both arms) | 14 | 27 | 45-49 | 25 | 24 |
| middle @0.17 (right) | 18 | 33 | (48, weight touched) | 32 | 31 |
| far @0.17 (right) | 22 | 41 | 76 | 42 | 40 |
| near @0.30 (both) | 10-12 | 24 | 43 | 22 | 21 |
| middle @0.30 (both) | 17 | 31 | 57 | 30 | 29 |
| far @0.30 (both) | 21 | 39 | 74 (right) | 39 | 39 |

- The give is the servo law's (fitted stiffness 60 / 60 / 25 N m/rad on J2 / J3 / J4 against kp 65 / 65 / 25; the
  gap is joint friction). Isaac and MuJoCo agree. The real arm's servo gives the same, by the record; anything the
  real arm adds (gear twist, link bending, backlash) is unmeasured and comes on top.
- With an empty hand the arm comes to rest 1.2 mm from its command on average (up to 2.7 mm), 1.5 mm differently
  from above than from below, and keeps 1.3 mm after a load is taken off: all of it is joint friction (with friction
  switched off, as a diagnostic only, all three are 0.0 mm).
- After a weight is gripped, the tool settles to within 0.5 mm in about 0.9 s (0.5 kg) to 1.4 s (1 kg).
- No instability at 240 Hz with the recorded gains at any load; no limit was needed or added.

## What this means for T985 (and any precise placement)

T985's routine missed because the carrying arm sat about 2.7 mm off its command at the grasp and about 1.5 mm at
the release. The grasp reading was taken with the hand still open, 0.05 s after the last move, so no load was
involved. The twin's own arrival after a 1 s move at far reach, empty hand: 2.3 / 2.1 / 1.9 / 1.5 mm off at
0.05 / 0.3 / 1.0 / 1.5 s (middle reach 0.2-0.8 mm). Without joint friction it is still 2.8 mm off at 0.3 s and then
closes to 0.2 mm within a second. So the 2.7 mm is the low-gain servo still settling, held there by friction: about
all of it is the arm's ordinary give at the real gains, none of it is load sag. At the release the 35 g cassette
itself sags the tool by about 1.7-2.9 mm (0.035 kg against the 24-41 mm per 0.5 kg above), mostly downward.

The real arm runs the same gains, so a routine that places to a few millimetres must do what T985's v2 does: let the
arm settle, read where it really is (its own joint readings), and correct. Making the arm stiffer to hide this would
be wrong twice: the real arm is not stiffer, and the rule forbids tuning physics to pass a task.

## What is not on record (the known gaps)

The real arm also has give the joint readings may not show (gear twist after the encoder, link bending), backlash,
and joint friction of its own. None of these was ever measured, and the motor maker publishes none of them, so none
is modelled (the twin's joint friction, 0.30 N m on the big joints and 0.06 N m on the wrist, is a value taken from
a related arm's controller code, labelled inferred). Listed in `docs/concepts/era2.md` "Known gaps". The lab page
gives a one-hour load test on the real arm (poses, weights, what to record), the readings file format, and the
script that turns readings into per-joint figures (`robots/tools/give_lab/fit_real.py` writes
`robots/config/arm_give.json`). When figures exist, they enter at a lineage boundary with a parity run; backlash
would need stops on an internal gear joint, a joint limit in the model, which is the operator's call.

## Not in this change

- No stage key, no exam key: nothing in the world changed. The assembled lineage-10 world's parity run (pads, part
  offset, look; D99 notes 8, 10, 11) is unchanged by this note: it is era2-pads' `pnp.py` (frozen reference, P4a
  conditions x reg/hard x 8 seeds = 96 cells per arm, one US g7.8xlarge).
- No torque ceiling and no limit of any kind (D99 note 12). Superseded for the ceiling by D103: see the next section.

## Actuators as recorded (D103)

The operator's ruling D103: every physical spec of the real arm that is on record goes into the model, the motor's torque
ceiling first. Hard stops never. Worker era2-actuator, Nov 24. The full record table, with every figure's source and
class, is in physical-ai-lab `robots/docs/actuators.md`.

**How to ask for it.** The lab cell has a variant set `actuators` (physical-ai-lab `68cf311`, then `b36dd39`; main
`eb66b78`):

- `ideal` is the default, the model as before. The composed stage is byte-identical to lab `29d1904`: the flattened
  `lab_boat_fill`, cell and `lab_furnace_a` hashes are equal.
- `recorded` gives each driven joint the torque its motor and driver can deliver, with the source beside each value in
  the cell file.

A kit task selects it with task.json `"actuators": "recorded"` (jane-hegemon `421650e`, `tasks/kit/stage.py`). An absent
key leaves the stage text unchanged, and a lab pin without the variant is refused. No exam of lineage 9 or earlier sets
it. P4a stages (the lab's own stage text) get it from the cell's default, so the assembled lineage-10 tree flips one line
in `robots/openyam_cell.usda`. MuJoCo (the Era-1 gate) mirrors it behind `actuators="recorded"`: `sim.mujoco.model.build`,
`MuJoCoBackend`, `serve.py --actuators`. The mirror sets each joint's `actfrcrange` with gravity compensation routed
through the actuator, and the default is unchanged.

| joint | motor | motor peak (vendor) | driver MIT torque range TMAX (vendor) | modelled |
|---|---|---|---|---|
| J1-J3 | Damiao DM-J4340P-2EC | 40 N m (V1.1; V1.0: 27) | 28 N m | **28 N m** |
| J4-J6 | Damiao DM-J4310-2EC | 12.5 N m (V1.2; V1.1: 7) | 10 N m | **10 N m** |
| gripper | DM-J4310-2EC through the rack (r 0.0174949 m/rad) | 12.5 N m | 10 N m | **571.6 N** on finger_joint1 (squeeze on a part: half) |

**The ceiling bounds the whole motor torque.** The real driver bounds `kp (q* - q) + kd (dq* - dq) + feed-forward`. The
server adds the gravity feed-forward as a separate joint force, and on the lanes' Isaac a plain drive's max force does
not bound that force: 40 N m applied under a 28 N m cap accelerates the joint as 40. With PhysX's drive performance
envelope applied it is bounded (28/40 = 0.706 measured). The variant uses the envelope, so the server's control law runs
unchanged. A first build that put the feed-forward into the drive target was also bounded, but it moved where the static
joint friction holds the empty arm (a far rest 4.4 mm low instead of about 1 mm), and was replaced. Below the ceiling the
two variants give the same numbers: routine-style moves match to 0.01 N m and 0.1 mm, and the static table matches
within the run-to-run spread.

**Not modelled, and why.**

- **The torque-speed fall-off.** PhysX's envelope gives a DC motor's droop while the motor drives (measured: J1 pushed
  hard levels off at 5.6 rad/s). It takes the same droop off braking, which a real motor does not do: from 5.5 rad/s
  the drive could hardly stop the joint, 5.3 to 4.0 rad/s in 12 ticks against 4.7 to 0. Its speed terms stay neutral.
  The ceiling binds first below 2.4 rad/s on J1-J3 and 4 rad/s on J4-J6, and fast moves do go past that. Without the
  droop the twin can still make full torque there, and the controls monitor's speed trip (above 5.86 rad/s) can still
  fire.
- **Heat.** No vendor time constant, thermal resistance or cut-off temperature exists. Heat stays in the controls layer
  (its 60 s constant is an assumption).
- **Motor hardware revision.** The wrist ceiling would be 7 N m on a 4310 V1.1. Reading `hw_ver` on one unit settles it.
- **Feedback and command quantisation, encoder resolution.** These are recorded (MIT 16 / 12-bit ranges) but belong to
  the sensing layer.
- **Backlash, gear give and friction.** They are not on record (above).
- Whether Damiao's firmware also caps the on-motor PD part at TMAX, or only at the current limit, is not published. A
  stall test closes it.

**Saturation map** (static: arm + a payload at the TCP, URDF inertials, tool pitched 45 deg; checked on Isaac).

- J2 binds first at full reach: at **2.6 kg at 0.55 m** and **1.5 kg at 0.65 m**.
- J3 binds at 4.5 kg anywhere.
- The wrist J4 binds at **3.3 kg** with the tool pointing down.
- The vendor's 2.0 kg payload rating (with gripper) sits just inside.

Measured on Isaac, right arm far at 0.30 m, ideal against recorded:

| load | J2 torque, ideal | J2 torque, recorded | tool off its command, ideal | tool off its command, recorded |
|---|---|---|---|---|
| none | 14.6 N m | 14.6 N m | 0.9 mm | 0.9 mm |
| 0.5 kg | 17.7 N m | 17.6 N m | 39 mm | 39 mm |
| 2.0 kg | 26.1 N m | 25.9 N m | 137 mm | 116 mm |
| 3.2 kg | 32.2 N m | **28.3 N m** (the ceiling) | 199 mm | **259 mm** |

The 2.0 kg rows differ within the run-to-run spread of the squeezed cube's seat; the joint torque is the same.

At the static table's loads (up to 1 kg) nothing changes: J2 peaks at 20.6 N m, and the recorded variant gives 22.0 /
40.9 / 77.4 mm at 0.25 / 0.5 / 1 kg against era2-sag's 22.4 / 41.0 / 77.6. MuJoCo matches the shape (far reach turned
to the side, 2 kg: ideal J2 26.2 N m and 134 mm; recorded 28 N m and 280 mm; at 3 kg and above the arm falls).

**In motion.** Routine-style moves, right arm, middle at 0.30 m -> far 0.55 m -> stretched 0.65 m -> near 0.25 m -> middle,
each a min-jerk joint trajectory through `Executor.follow` with the controls monitor on (`dyn.py`):

- **Empty hand.** Every number is identical between the two variants (peak J2 16.7-24.8 N m).
- **1 kg in the hand, 1 s moves.** The ideal arm made 28.6 and 29.0 N m on J2. The recorded arm stops at 28.3 and 27.3,
  and its worst tracking error on that stroke grows from 197 to 247 mrad. Arrival after the move is the same, because the
  static sag dominates (47-93 mm with 1 kg).
- **0.6 s moves.** The stretched -> near stroke trips the controls monitor's **speed** trip (J2 above its no-load 5.86
  rad/s) under both variants. Without the torque-speed droop the twin can still be driven past the real motor's speed.
- No PhysX instability under the ceiling at any load: no blow-up, no oscillation, and the arm settles or keeps falling
  smoothly.

**Pick-and-place parity** (scripted P4a, 6 conditions x reg/hard x 2 validation seeds = 24 cells per arm, same boxes and
seeds):

- Ideal: 22/24 (strict 18). Recorded: 20/24 (strict 16).
- Paired flips: 2 ideal-only, 0 recorded-only. Both are missing_object cells. One of them, s962436, also flips within
  each variant when repeated. Overall, 3 of the 23 repeated cells disagree with themselves, so the gap is within noise.
- Both variants: 0 torque trips, 0 thermal trips, 0 pre-check refusals, 0 stalls.
- Peak torque is 0.49 of the monitor's peak in both (J2 at most about 20 N m): the ceiling never binds in pick-and-place.

**Routines** (scripted teacher, validation offsets 16-19, nominal x reg/hard = 8 cells per task per arm, one g6e box):

| task | ideal | recorded | flips (ideal-only / recorded-only) | monitor trips (cells) | peak J2 / J4 |
|---|---|---|---|---|---|
| T937 drawer take-out | 4/8 | 3/8 | 3 / 2 | 6 / 5 | 22.3 / 7.7 N m vs 22.5 / 7.5 |
| T975 in-hand turn | 8/8 | 8/8 | 0 / 0 | 0 / 0 | 21.0 / 2.3 |
| T916 template on peg | 8/8 | 8/8 | 0 / 0 | 0 / 0 | 18.2 / 2.4 |
| T921 pour, far (nominal, off 16) | 3/4 | 2/3 valid | 1 cell infra | thermal (J2 winding 1.00): 3 / 2 cells | 20.8 / 2.3 vs 28.4 / 5.6 |
| T922 pour (nominal, off 16) | 0/4 | 0/3 valid | - | 0 / 0 | 19.9 / 2.3 both |

No other cell reached the ceiling. In T921 seed 36 the recorded arm pushed J2 to the ceiling for 4 frames while it backed out against a collision; ideal made 20.8 N m there, and both runs failed the same way. T937's monitor trips are its wrist J4 near 7 N m, which is the monitor's figure; they happen
under both variants. T922's teacher at this lab tree stops before the far approach ("no reach to the vessel", 3 of 4,
both variants), so the 47 N m case is not reproduced here. That reading came from a cloth carry held still
(`|dq| 0.00`), i.e. a drive pushing against something. Under the ceiling that push is 28 N m.

**What the controls monitors can and cannot do now** (the monitors are unchanged, D103 ruling 3):

- The **torque trip on J1-J3 at 40 N m can no longer fire**: those motors deliver at most 28. The arm sags or lags
  instead (3.2 kg at full reach: 60 mm more sag; with 3 kg or more at full reach, MuJoCo shows the arm cannot hold and
  falls slowly).
- The **wrist torque trip at 7 N m still fires**: the 4310's ceiling is 10, and T937 shows it.
- The **speed trip still fires**, because the droop is not modelled.
- The **thermal trip still fires**: 28 N m is still 2.3 x the rated 12.
- The **planner's pre-check** predicts torque from the model, not the sim, and is unchanged.
- A move that cannot keep up does not fail in `Executor.follow`: the trajectory plays out on time. It shows up later as
  a missed arrival, never as a trip.
