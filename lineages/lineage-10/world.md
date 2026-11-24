# Lineage 10's world: the physics layer (era2-world-l10; D99 notes 8, 16, 17, 20; D103)

D99 note 20 splits lineage 10's world change into a **physics layer** (this page) and a **look layer** (objects, feed,
the brief's camera paragraph, the render; worker era2-render). The physics layer is assembled on one lab commit,
frozen first so that step-2 authors can make their teacher and baseline records on it, and gated by one parity run
(D99 note 8). Lineage 10 is all-Isaac.

Required in every lineage-10 report: **"Jane's camera feed is noisier and softer than the real camera's"** (D99 note
20, overseer): the look layer has not landed, so lineage 10 runs, as far as this page knows, on the old feed.

## What the physics layer contains

| change | decision | lab commits | how it is asked for | lineage 10 (default on `world-l10`) | lineage 9 (asked explicitly) |
|---|---|---|---|---|---|
| Compliant finger pads (PhysX compliant contact, k 3e4 N/m, c 250 N s/m per contact point; friction, restitution, colliders unchanged) | D99 note 8 | 936e765 (variant), 25778ef (default, branch `pads-default`) | cell variant `finger_pads`; kit task.json `"finger_pads"` (jh 2ef4598) | `compliant` | `rigid` |
| The re-squeeze fix: a force close on fingers that still hold a part ramps from the held grip instead of restarting the light find (controls layer, gripper only) | D99 note 17 | 8c6d763 (fix), 8f26a40 (world key), 25778ef (default) | `LAB_RESQUEEZE`; stage root `customLayerData` `exowatt:resqueeze = "1"` (kit task.json `"resqueeze": true`, jh 6a643b1) | on (`LAB_RESQUEEZE` default 1) | off: `LAB_RESQUEEZE=0` (a stage can only ask for on) |
| Actuators as recorded: each driven joint's drive delivers at most the torque the real motor and driver can (J1-J3 28 N m, J4-J6 10 N m, gripper 571.6 N on finger_joint1), drive + feed-forward bounded through PhysX's drive envelope with neutral speed terms; no stop, trip or latch | D103 | 68cf311, b36dd39, eb66b78 (`robots/docs/actuators.md`) | cell variant `actuators`; kit task.json `"actuators"` (jh 421650e) | `recorded` | `ideal` |
| The arm's give under load | D99 note 16 | 29d1904 (measurement only) | none: the twin already runs the real controller's recorded gains and law | (unchanged) | (unchanged) |

No physics change touches the controls-layer heat and torque monitors (lab `robots/lab_autonomy/capacity.py`, the
executor's use of them): D103 ruling 3. Nothing is clamped, no hard stop of any kind exists in a model or a server.

## The `world-l10` commit

- **physical-ai-lab `0c2757a`**, branch `world-l10` (pushed, **not merged**: Hegemon decides after the parity). One
  commit on lab main `a74bcfb`: `robots/openyam_cell.usda` `finger_pads` rigid -> compliant and `actuators` ideal ->
  recorded, `robots/lab_autonomy/executor.py` `LAB_RESQUEEZE` default 0 -> 1, and the comments that described the old
  defaults (executor, `lab_autonomy/actuators.py` docstring). It carries `pads-default` 25778ef's content and the flip
  of `era2-actuator-l10-test` e94bd94; neither of those test branches is merged.
- Lab tree: `/data/jane-hegemon/lab/0c2757a`.
- **The kit and the step plan accept the pin.** `python3 scripts/era2.py plan --step 2 --lab-commit 0c2757a` (dry, no
  `--write`): "lab pin: lab_commit b069f37 -> 0c2757a (descendant checked)"; the plan checks ancestry only, not "on lab
  main". `tasks/kit/stage.py`'s `actuators` check passes (the cell has the variant set and the drive envelope).

### Identity proofs

Flattened composed stage (`Usd.Stage.Flatten`), the tree's own path replaced by a placeholder, sha256 (16 hex), for the
cell and every lab stage (`robots/openyam_cell.usda` + the 24 `robots/stages/*.usda`); the old values are asked the way
a stage asks, as variant selections in a stronger layer. Script and table: `scratch/era2-world-l10/flat_hash.py`,
`fh-all.json`.

| proof | result |
|---|---|
| (a) `world-l10` with `finger_pads = rigid` + `actuators = ideal` asked == lab b069f37's default (lineage 9's pin) | **25 of 25 identical** (cell `125795c1fbadfcd6`, lab_boat_fill `821965c6b1793b26`, lab_furnace_a `4ef5b79ceb5e0482`: era2-actuator's 29d1904 numbers) |
| (b) `world-l10` default == `era2-actuator-l10-test` e94bd94 default | **25 of 25 identical** (cell `57fc48063b2d2739`, lab_boat_fill `5528f760b4c70643`; 14 finite drive maxForce, the compliant pad material) |
| default differs from the old world | 25 of 25 differ |

- The re-squeeze is behaviour, not stage: with `LAB_RESQUEEZE=0` and no stage key the fix's branch cannot run
  (`ramp_from` stays None), so the close is b069f37's; the remaining executor difference is bookkeeping (the held-grip
  record and a `resqueeze` field in the gripper result).
- Code between e94bd94 and 0c2757a: lab a74bcfb (era2-render's render look, opt-in, default unchanged) and comments.

**MuJoCo (not used at lineage 10):** it gets the re-squeeze fix (the same lab executor and `LAB_RESQUEEZE` default) but
not the compliant PhysX pads (its pads keep their 4 ms soft contact) and not the torque ceiling unless its server is
started with `--actuators recorded` (it does not read the cell's default).

## The gating parity (D99 note 8)

Pre-registered in `sealed/ft-validate/_world-l10/plan.md` before any gating cell ran.

- **Arms.** A1 and A2 = lab b069f37 (lineage 9's pin, the old world), B = `world-l10` 0c2757a. No environment
  variable on any arm (env recorded per batch).
- **Cells.** The D83 frozen reference `ref-r1rs-2c7c6cb5`, L2 off, on lineage 9's 6 kept P4a conditions x reg/hard x
  8 parity seeds (962600 + 10 i + k, the cells of era2-pads' and era2-freeze-l9's parity runs) = 96 per arm.
- **Boxes.** Four seed blocks (k = 0-1, 2-3, 4-5, 6-7), each block's three arms side by side, 2 lanes each, on one US
  g7.8xlarge: K01 f1-known-1, K23 jh-era2-world-l10-1, K45 jh-era2-world-l10-2, K67 jh-era2-world-l10-3 (03:40-05:28Z).
- **Rule (pre-registered).** Pass iff |B - mean(A1, A2)| <= max(|A1 - A2|, 0.06) on success over the cells valid in
  all three arms, and the 95 % interval of the paired difference B - A1 contains 0.

| arm | lab | cells | valid | invalid | success | strict | slips | torque trips | heat trips | pre-check refusals | not-arrived (trajectory timeout) | cells at the ceiling | cells over the monitor's peak | peak J2 / J3 (N m) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 | b069f37 | 96 | 96 | 0 | 77 | 60 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 26.4 / 14.8 |
| A2 | b069f37 | 96 | 96 | 0 | 72 | 56 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21.0 / 14.8 |
| B | 0c2757a | 96 | 96 | 0 | 81 | 61 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21.0 / 14.2 |

| pair | n (valid in both) | first | second | flips first-only / second-only | difference (second - first) | 95 % interval |
|---|---|---|---|---|---|---|
| A1-A2 | 96 | 77 | 72 | 7 / 2 | -0.052 | [-0.113, +0.009] |
| A1-B | 96 | 77 | 81 | 1 / 5 | +0.042 | [-0.008, +0.091] |
| A2-B | 96 | 72 | 81 | 2 / 11 | +0.094 | [+0.022, +0.165] |

Cells valid in all three arms: 96; success rate A1 0.8021, A2 0.75, B 0.8438; strict {'A1': 60, 'A2': 56, 'B': 61}. Rule: |B - mean(A)| = 0.068 against max(|A1 - A2|, 0.06) = 0.06: fails; the B - A1 interval contains 0. **Verdict: FAIL.**

Per block (success of 24): K01 A1 21, A2 17, B 21; K23 17, 18, 20; K45 19, 20, 19; K67 20, 17, 21.

**Verdict: FAIL by the pre-registered rule, on the high side.** B (0.844) lies 0.068 above the old world's mean
(0.776), outside the band of 0.06 by 0.008; the paired interval against A1 contains 0. The new physics did not lose
pick-and-place cells; it gained them. Where (failure modes, A1 / A2 / B): `robot_verify_miss` (the ball is in the boat
but the routine's own check says no) 4 / 7 / 1, `pushed_not_lifted` 1 / 3 / 0, `no_contact` 12 / 12 / 12, `ball_on_floor`
2 / 2 / 2. No slips in any arm. A reading, not a re-ruling: the compliant pads' quieter wrist force (the noise table
below) is the likely cause of the fewer verify misses. Whether lineage 10 takes the world on this result is Hegemon's
decision; the rule as written is not met.

**The controls layer, all arms:** 0 torque trips (no 3-frame run over the monitor's peak rating), 0 heat trips, 0
pre-check refusals, 0 not-arrived moves (executor `trajectory timeout`), 0 frames at the recorded ceiling (|tau| >= 27.5
on J1-J3 or >= 9.8 on J4-J6). Peak J2 torque 26.4 / 21.0 / 21.0 N m: the 28 N m ceiling never bound in pick-and-place.
A lagging move that ends off target without a timeout is not detected by the motion layer (D103) and cannot be counted.

**Components (from their own runs, not this one):** compliant pads + the fix, ideal actuators (era2-pads, f3-known-1,
same cells, partial at 02:10Z): rigid 40/48 and 36/47, pads + fix 22/27, inside the rigid range; the box was stopped by
its shutoff tag at 04:22Z before the arms finished, and the 01:22-01:44Z rows are suspect (a collision on its ports).
Actuators ideal vs recorded with the other two changes off (era2-actuator, 24 cells): 22 vs 20, no trips. The
re-squeeze fix never engages in pick-and-place (a part is squeezed once).

**The scripted teacher on the graduated pick-and-place tasks (report only):** T306 T461 T501 T531 T535 T538, every condition x reg/hard, parity seeds 962800 + 5 j, 28 cells per arm in 4 slices of
7, each slice's three arms side by side on one block's box after its P4a cells. All 28 cells per arm: A1 25, A2 24, B 24 (strict the same; 0 invalid). Flips: A1-A2 1 / 0, A1-B 1 / 0 (the same
cell, T461 nominal s962835), A2-B 0 / 0. The rule computed for the record: |B - mean(A)| = 0.018 <= 0.06, and B - A1 =
-0.036 [-0.106, +0.034] contains 0: both hold. Failures: `pack_seated` 2 / 3 / 3, `shampoo_box_in_the_order_tray` 1 / 1 /
1. 0 trips, refusals or not-arrived; peak J2 24.5 / 24.2 / 24.1 N m.

Data: `scratch/era2-world-l10/parity/<block>/<arm>-<part>`, `summary-ref.json`, `summary-teacher.json`; driver `wl.py`.

## Carried tasks: 12-episode confirmations on `world-l10`

Every READY Era-2 task, the scripted teacher at lab 0c2757a, US g7.8xlarge, per task its 3 conditions x reg/hard x
validation offsets +16/+17 (each record's own seeds), against era2-freeze-l9's run at b069f37 on the same seeds (T981 and
T984 against their check-1 records). Rule (fixed before the runs): clearly different = net more than 3 of 12 worse, or
3 or more episodes raise. Runs in `sealed/ft-validate/_world-l10/confirm-*`.

| task | world-l10 k/12 | b069f37 (same seeds) | worse / better | raised | verdict | monitor torque trips, cells (3 frames over peak; joint) new / old | cells with frames over the monitor's peak new / old | heat trips new / old | not-arrived new / old | failure modes (new) |
|---|---|---|---|---|---|---|---|---|---|---|
| T911 | 11/12 | 11/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | gt_fail:pin_seated 1 |
| T914 | 11/12 | 8/12 (era2-freeze-l9) | 0 / 3 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | gt_fail:keyed_pin_seated 1 |
| T915 | 8/12 | 12/12 (era2-freeze-l9) | 4 / 0 | 0 | CLEARLY DIFFERENT | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | gt_fail:plug_home 4 |
| T916 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T932 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T933 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T935 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T937 | 9/12 | 9/12 (era2-freeze-l9) | 3 / 3 | 0 | ok | 1 / 0 (rJ4) | 12 / 11 (rJ4) | 0 / 0 | 0 / 0 | gt_fail:seal_box_in_the_tray 3 (corrected by era2-f3-s2: drawer pull stalls at 85 mm x2, no reach x1; the box flat in the drawer, never placed) |
| T972 | 10/12 | 10/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | gt_fail:bag_box_in_the_kit_tray 2 |
| T973 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T974 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T975 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T976 | 12/12 | 12/12 (era2-freeze-l9) | 0 / 0 | 0 | ok | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | - |
| T981 | 12/12 | 11/12 (record) | 0 / 1 | 0 | ok | 0 / n/a | 0 / n/a | 0 / n/a | 0 / n/a | - |
| T984 | 12/12 | 11/12 (record) | 0 / 1 | 0 | ok | 0 / n/a | 0 / n/a | 0 / n/a | 0 / n/a | - |

Runs: confirm-20261124T045527Z (i-0da9f3b455e002e92, 6 lanes); confirm-20261124T050438Z (i-01f0af9d255c97fdd, 4 lanes); confirm-20261124T050528Z (i-02a0d2ff1bd584d05, 4 lanes); confirm-20261124T052658Z (i-0afe3a3e70e9b5abb, 6 lanes)

"Monitor torque trips" counts the monitor's own rule from each cell's 30 Hz executor trace (3 consecutive frames over
its peak rating); the log never carried a trip in these runs. "Frames over the monitor's peak" counts cells with any.

- **T915 is clearly different: 8 of 12, against 12 of 12** (4 worse, 0 better, 0 raised): all four nominal cells. The
  plug is pushed in, released, and ends tilted 42 to 46 degrees out of the receptacle at depth 0 (`plug_home` false,
  `plug_released` and `plug_at_rest` true); on the old world it ends 23.9 mm home. The routine's seat check then sees
  nothing and its retry finds no item at the pick spot. **Which change (diagnosis, f1-known-1, scratch copies of T915,
  nominal x reg/hard x offsets 16-17, `scratch/era2-world-l10/t915/iso1`):** world-l10 as is 0 of 4; with `finger_pads
  = rigid` asked 2 of 4 (both reg cells home, both hard cells out); with `actuators = ideal` asked 0 of 4. With the fix off
  as well (`LAB_RESQUEEZE=0`, `t915/iso2nors`): compliant pads + ceiling 0 of 4, rigid pads + ceiling 3 of 4. So the
  **compliant pads are the cause** (the plug leaves the socket at the release); the re-squeeze fix plays no part; the
  ceiling with rigid pads loses 1 or 2 hard cells of 4 against b069f37's 4 of 4, which these few cells cannot tell
  from noise. Per D99 note 8 (3) T915 needs new records on this world; it is not re-authored here.
- **T937 and the wrist monitor (corrected by era2-f3-s2, Nov 24 07:30Z; recount of confirm-20261124T050438Z with this
  page's own method, and an independent 12-cell re-record on 0c2757a, sealed/ft-validate/T937/smoke-20261124T070227Z):**
  9 of 12 in both worlds (8 of 12 in the re-record). The failures are NOT the box tipping in the tray: every failing cell
  has the seal box flat and still in the drawer; the loaded drawer's pull stalls at 83-85 mm of its 100 mm goal (the box
  slides back in the drawer and meets the front top rail), or no arm reaches both a grasp and a release. The right wrist
  (J4) goes over the monitor's 7 N m peak rating in 12 of 12 cells on world-l10 (11 of 12 at b069f37); one cell on
  world-l10 had the 3 consecutive frames that count as a monitor trip (3 in the re-record), none at b069f37; no log line
  carried a trip. The earlier "no cell went over it at all" was wrong.
- **T914** gained 3 cells (11 against 8 at b069f37; its record had 10).
- **14 of 15 tasks are not clearly different**; T915 is the one that needs new records on this world.

## Re-checks on the assembled world (iteration class, pool-1 g6e.8xlarge, tree 0c2757a)

The server logs `actuators recorded`, and the composed pad material reads k 30000 / c 250 (`applied.json`).

**Force-reading noise** (era2-contact's probe on lab_boat_fill, frame std in N; `scratch/era2-world-l10/noise`):

| hold / slide | rigid (era2-contact) | compliant (era2-contact) | pads + fix (era2-pads) | **world-l10** |
|---|---|---|---|---|
| closed-loop hold 5 N | 2.60 | 1.05 | 1.63 | **1.17** |
| closed-loop hold 10 N | 3.63 | 1.01 | 0.96 | **1.22** |
| closed-loop hold 20 N | 3.36 | 0.95 | 1.31 | **0.95** |
| closed-loop slide 5 N | 2.86 | 1.05 | 1.27 | **1.15** |
| open-loop hold 2 / 7 / 18 mm | | | 1.02 / 1.08 / 1.11 | **1.27 / 0.98 / 0.79** |

The ceiling leaves the pads' gain intact: the noise stays in the compliant range.

**Part offset at the second squeeze** (`robots/tools/contact_lab/pad_offset.py --parts pin_deep,flat --press --no-spiral
--resqueeze job`, the executor's own close; dz > 0 = lower in the hand than planned; `scratch/era2-world-l10/off`):

| part, squeeze torque | carried | after the second squeeze | change | pressed |
|---|---|---|---|---|
| T911 pin, 38 mm grip (force path), 0.8 N m | +0.40 mm | +0.41 mm | +0.01 | +0.37 |
| same, 1.6 N m | +0.55 mm | +0.55 mm | 0.00 | +0.47 |
| T491 flat box, 0.8 N m | +0.51 mm | +0.51 mm | 0.00 | +0.51 |
| same, 1.6 N m | +0.57 mm | +0.57 mm | 0.00 | +0.57 |

The old close on compliant pads moved the pin 5.9 to 9.3 mm at that squeeze (D99 note 17); with the fix on by default
it moves 0.00 to 0.01 mm. Fingertips below the TCP: 22.99 mm measured (spec 22.70). The arm's own tracking error
(`tcp_err`, measured TCP minus commanded) is 1 to 4.4 mm carrying and 4.9 to 7.5 mm while pressing: the low-gain servo
of the real controller (D99 note 16), not the pads.

**T911 force search** (era2-pads' T901/T902/T903 copies of T911 with the force path on and a deliberate miss, scripted
teacher, reg, offsets 10-12, 3 tries per cell; `scratch/era2-world-l10/t911/srchL10`):

| miss | 0.5 mm clearance: seated (found, false found) | 0.2 mm clearance |
|---|---|---|
| 2 mm | 3/3 (1, 0) | 3/3 (1, 0) |
| 3 mm | 3/3 (3, 0) | 1/3 (1, 0) |
| 4.5 mm | 2/3 (1, 0) | 1/3 (2, 1) |

13 of 18 seated (pads + fix with ideal actuators, era2-pads' srchA: 12 of 18, 0 false finds). 4 of the 5 failures had
the pin 2.6 to 2.8 mm off-centre along the pads already at the close (the successes: -1.4 to +1.8 mm), the same
grasp-position error era2-pads traced to grasps with the hand turned about 180 degrees; it is not the pads, the fix or
the ceiling. The fifth (4.5 mm miss, 0.2 mm clearance) was a false "found" at +1.5 mm.

## Known gaps of the physics layer (lineage 10)

- **Jane's camera feed is noisier and softer than the real camera's** (the look layer has not landed; D99 note 20).
- **Torque-speed behaviour:** the motor's torque falling with speed is not modelled (PhysX's envelope applies the
  droop to braking too, which a real motor does not; D103 result).
- **Heat:** no vendor heat figure exists; the controls monitor's 60 s time constant is an assumption, not physics.
- **Motor revision:** which DM-J4310 revision our arm has is not read (on V1.1 the wrists would be 7 N m, not 10).
- **Firmware cap:** whether the driver caps the servo term at 28 N m (TMAX) or only at the 40 N m current limit is
  unpublished; a stall test on the real arm settles it.
- **Backlash, gear and link give, joint friction:** not on record for our arm (the friction in the model is the
  vendor controller's feed-forward value, inferred); not modelled, and backlash would never be modelled with stops.
- **Part-on-fixture contact is rigid** metal on metal (only the finger pads are compliant).
- **A leaning hand reads false "found"s** on a real hole (D99 note 8); one false found in the search table above.
- **The controls monitors:** with the ceiling in, the 40 N m torque trip on J1-J3 can no longer fire (the arm sags
  or lags instead, and the motion layer does not tell the routine a move did not arrive); the wrist trip (7 N m) is
  below the model's 10 N m wrist ceiling. Unchanged by D103 ruling 3, open with Felipe.

## The look arm (empty: new physics + new look, to be run by another worker)

Not run here. The look layer (D99 note 20: objects `kit7-b3315cb0`, feed `imx678-v1` with the brief's camera
paragraph, the render) joins only if it passes its own bar. When it is ready, a fourth arm **C = new physics + new
look** runs on the same cells and seeds, on the box of each block, beside a fresh A1 of that block if the block's box
is gone (box ids in `scratch/era2-world-l10/parity/<block>/meta.json`: K01 f1-known-1 i-0da9f3b455e002e92, K23
jh-era2-world-l10-1 i-0afe3a3e70e9b5abb, K45 jh-era2-world-l10-2 i-01f0af9d255c97fdd, K67 jh-era2-world-l10-3
i-02a0d2ff1bd584d05). The look's episode keys go in as a spec patch (JSON merged into every episode spec, e.g. the
feed's `floor.camera.model`) and the render's lab key as a box environment variable:

```bash
cd <a jane-hegemon worktree at the look's commit>
for B in "K01 i-0da9f3b455e002e92 0,1 0:7" "K23 i-0afe3a3e70e9b5abb 2,3 7:14" \
         "K45 i-01f0af9d255c97fdd 4,5 14:21" "K67 i-02a0d2ff1bd584d05 6,7 21:28"; do set -- $B
  WL_OUT=/data/jane-hegemon/scratch/era2-world-l10/parity-look WL_ARMS="C=<lab commit: world-l10 + look>" \
  WL_SPEC_PATCH=<look-patch.json> WL_BOX_ENV="LAB_RENDER_LOOK=<render look id>" \
  timeout 14400 python3 /data/jane-hegemon/scratch/era2-world-l10/wl.py block $1 --box $2 --ks $3 --tslice $4 --port0 <booked port0>
done
python3 /data/jane-hegemon/scratch/era2-world-l10/wl.py vs /data/jane-hegemon/scratch/era2-world-l10/parity:B \
  /data/jane-hegemon/scratch/era2-world-l10/parity-look:C ref     # and :A1 / :A2 against :C
```

Book the ports first (`scripts/era2_box.py book`), check them free, and keep the same rule: C is read against A1 and
A2 exactly as B was.

| arm | lab | P4a frozen reference (96) | teacher (28) |
|---|---|---|---|
| C (new physics + new look) | (not run) | | |

## The 9 -> 10 boundary

- **The exam's lab pin.** Lineage 10's exam gets `lab_commit` = **`0c2757a`** (`python3 scripts/era2.py plan --step
  2 --lab-commit 0c2757a --write` at the boundary), or, if Hegemon merges `world-l10` into lab main first, the merge's
  sha on main (it must hold 0c2757a's three defaults; re-run `flat_hash.py` against it: its defaults must hash equal
  to 0c2757a's). Nothing else in the exam changes for the physics: a P4a stage reads the cell's defaults, and no task
  needs `finger_pads`, `actuators` or `resqueeze` keys on this pin (they are only needed on an older pin).
- **One lifetime-chart marker, `world-l10`.** How 95341d3 does the era-2 marker: `scripts/lineages.py` `start_steps`
  calls `self.era_marker(n, want)`, which writes one `lifetime-marker` event (`marker`, `label`, `lineage`, `gen` 0,
  `refs`, `detail`) into lineage n's events, but only when the exam's `era` is higher than lineage n-1's, so it stays
  silent at lineage 10 (era 2 after era 2). What is needed, and not done now (the driver is not changed by this
  worker): the boundary writes an exam key `world_marker` = `{"id": "world-l10", "label": "lineage-10 physics:
  compliant pads, re-squeeze fix, recorded torque ceilings", "refs": ["D99", "D103"], "detail": ...}`, and **one line**
  in `start_steps` beside the era call emits it the same way, e.g.
  `wm = (jload(LIVE / "pack" / "exams" / f"lineage-{n}.json", {}) or {}).get("world_marker"); wm and self.event(n, {"event": "lifetime-marker", "side": "system", "actor": "lineages", "examDigest": want, "marker": wm["id"], "label": wm["label"], "lineage": f"lineage-{n}", "gen": 0, "refs": wm.get("refs") or [], "detail": wm.get("detail") or "", "summary": f"lifetime marker {wm['id']}: lineage {n} gen 0"})`
  (inside era_marker's try block, so it never blocks a start, with the same "not already in the events" check). The
  Ansible chart accepts a `lifetime-marker` event for an id it has not planned yet without a deploy
  (`server/src/lifetime-markers.json` `_doc`). If the look layer lands at the same boundary it shares this one marker
  (D99 note 20); if it lands later it gets its own.
