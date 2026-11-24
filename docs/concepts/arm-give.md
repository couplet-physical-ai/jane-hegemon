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
would need stops on an internal gear joint, a joint limit in the model, which is Felipe's call.

## Not in this change

- No stage key, no exam key: nothing in the world changed. The assembled lineage-10 world's parity run (pads, part
  offset, look; D99 notes 8, 10, 11) is unchanged by this note: it is era2-pads' `pnp.py` (frozen reference, P4a
  conditions x reg/hard x 8 seeds = 96 cells per arm, one US g7.8xlarge).
- No torque ceiling and no limit of any kind (D99 note 12).
