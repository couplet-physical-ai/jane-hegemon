# Touch: the wrist force reading and force moves (Era 2)

D99 "force sensing". Lab side: `robots/lab_autonomy/wrist_sense.py` (the measurement, server op `wrist.read`, Isaac
and MuJoCo) and `robots/lab_autonomy/force_moves.py` (the controls layer: guarded move, force-hold stroke, spiral/tilt
search; every threshold lives there). Loop side: `floor/touch.py` (an extra episode hook) and `stage/touchspec.py`
(exam key `era: 2` adds it to every cell). Measurement only in the robot model and the server: no limits, no clamps.

**What an exam needs:** `"era": 2` and `"lab_commit": "eb78b70"` or later (physical-ai-lab eb78b70 ships
`wrist_sense.py` and `force_moves.py`). Without `era` (lineages 1-8) nothing changes. With `era: 2` on an older lab
tree the hook fails open (no reading, every move answers "no wrist reading").

**The quiet in-contact reading (era2-contact):** physical-ai-lab `a205e38` adds the filtered, confirmed guarded stop
(`guarded_move(confirm=, alpha=)`); `936e765` adds the cell's `finger_pads` variant (`compliant` = the pads as a
compliant contact; default `rigid`, i.e. unchanged), which a kit task selects with task.json `"finger_pads":
"compliant"`. **To get it in a lineage, pin
`"lab_commit": "936e765"` or later** and select the pads: per kit task with `"finger_pads": "compliant"`, or for every
stage (P4a's lab stages included) by switching the cell's default selection to `compliant` (one line in
`robots/openyam_cell.usda`; Hegemon decides, on the parity below).
**Pick-and-place parity** (P4a, the D83 frozen reference with L2 off, scripted teacher path, through the lanes'
server; nominal + v1:friction_low + v1:different_ball, reg + hard, 4 seeds each = 24 cells, the same cells and
seeds every run; g7.8xlarge i-0ddb65a7dbe317504): rigid pads (lab bca04ad) run A 21/24 success, 21 strict, 0 grasp
slips; compliant pads (bca04ad + the pads) 22/24, 22 strict, 0 slips; rigid pads run B 20/24, 20 strict, 1 slip. The
two rigid runs flip 3 of the 24 cells between them (run-to-run noise); the compliant run sits between them and fails the same
two cells as a rigid run (nominal s962902 no_contact in all three; friction_low s962920 pushed_not_lifted, as run B).
Within noise. Raw results: `/data/jane-hegemon/scratch/era2-contact/` (`sweep/` the probes, `pnp/` the parity runs,
`t911/` the search runs).

**Faithfulness (GPU smoke, `robots/tools/force_smoke.py`, Nov 23; raw results in `/data/jane-hegemon/scratch/era2-force/`):**

| check | expected | Isaac (GPU PhysX) | MuJoCo |
|---|---|---|---|
| gripper at rest (world z) | -9.045 N (0.922 kg) | -9.045 N, err 0.000 N, frame noise 0.003 N | -9.045 N, err 0.000 N |
| 0.200 kg block held | -1.962 N | -1.919 N (err 0.043 N) | -1.923 N |
| hold 5 / 10 / 20 N (wrist, closed loop) | 5 / 10 / 20 N | 5.07 +- 2.90 / 9.99 +- 5.06 / 19.77 +- 3.65 N | 5.00 +- 0.03 / 10.00 +- 0.08 / 19.99 +- 0.07 N |
| same, independent drive-torque estimate | | 4.44 +- 2.54 / 8.42 +- 2.26 / 17.78 +- 2.53 N | 4.66 / 9.67 / 19.71 N |
| open loop, TCP 2 / 4 mm into the bench: wrist vs drive torques | | 5.4 vs 4.4 / 7.5 vs 7.5 N | 4.9 vs 4.6 / 7.8 vs 7.5 N |
| 5 N stroke along 6 cm | 5 N | mean 4.95, std 5.47, max 38 N, contact 91 % | mean 5.01, std 1.63, contact 93 % |

Off contact the Isaac reading is exact. In contact its mean is right, but with the vendor's rigid finger pads it swings
2-5 N frame to frame (the drive torques see it too; MuJoCo does not).

**The cause and the fix (era2-contact, Nov 23; physical-ai-lab `robots/docs/contact.md`, tools `robots/tools/contact_lab/`).**
A per-physics-tick trace of the hand and finger links' joint wrenches showed the rigid pad contact bouncing: one
fingertip pressed on the bench takes single-tick impulses of 40-70 N every 4-5 ticks (53-74 Hz) with nothing between,
the wrist joint's speed reversing at each (penetration recovery, not restitution); a gripped block bounces on the bench
the same way. One world setting at a time, same commands (frame std of the wrist force along z, N):

| world setting | hold 5 N | hold 10 N | hold 20 N | 5 N slide over 6 cm (std, max) |
|---|---|---|---|---|
| rigid pads (vendor model) | 2.60 | 3.63 | 3.36 | 2.86, 10.1 |
| articulation velocity iterations 1 -> 4 | 2.70 | 3.18 | 3.10 | |
| arm joint friction x 0 | 2.72 | | | |
| compliant pads k 1e5 N/m, c 300 N s/m | 1.21 | 1.98 | 1.79 | |
| **compliant pads k 3e4 N/m, c 200 N s/m** | **1.05** | **1.01** | **0.95** | **1.05, 7.1** |
| compliant pads k 1e4 N/m, c 150 N s/m | 0.82 | | | |

Solver iterations and joint friction do nothing; the pads' contact model is the cause. The fix is a more correct
physical description, not a filter: physical-ai-lab `936e765` gives the OpenYAM cell a `finger_pads` variant,
`compliant` = PhysX compliant contact on the finger-pad material (k 3e4 N/m, c 250 N s/m per contact point: the Anvil
fingers' ~2 mm foam/rubber pads over ~1 cm^2, about critically damped; friction, restitution and colliders unchanged;
no limits). The sensor is unchanged: it already averages the 240 Hz ticks over the 30 Hz frame, as a streaming F/T
sensor's own output filter does. Still rigid: a held part against a fixture (metal on metal), so a pressed part can
still bounce on a jig; the force moves read through a low-pass and a 3-frame confirmation (below).

**The search on T911's jig (GPU, Nov 23, era2-contact; compliant pads, `insertion.FORCE["recommended"]`).** The
teacher carries the pin over the bore, then misses on purpose along +x; 6 tries per cell (scratch copies of T911 with
`fit.force` on; T911 itself is unchanged). "Found" = the hand sank 1 mm for 3 frames during the spiral; "false found"
= found but not seated; t = guarded descent + search.

| miss | 0.5 mm clearance: seated (found, false found) | 0.2 mm clearance (v:tight) | t (s) |
|---|---|---|---|
| 2 mm | 6/6 (4, 0) | 6/6 (6, 0) | 11-15 |
| 3 mm | 5/6 (6, 1) | 6/6 (4, 0) | 14-21 |
| 4.5 mm | 3/6 (2, 0) | 2/6 (3, 1) | 27-33 |
| 4.5 mm, hard-profile wrist faults | 3/6 (3, 0) | | 30 |
| 4.5 mm, tilt option (0.06 rad) | 2/3 (3 found, all false) | | 5 |

Before (era2-insert, rigid pads, 10 N one-frame stop): 0/6 at 4.5 mm (2/6 with a 3 N stop, 3 of 6 low stops fired in
free air). Now no guarded stop fired in free air (the shortest descent sank 7.4 mm to the jig, from ~11 mm above it),
and the 60 N stop never had to act. A failed search at 4.5 mm ends with the spiral (6.5 mm out) never sinking; the loose
release then leaves the pin on the jig's top, where it falls over (3 of the 3 reg failures). The tilt option still
"finds" a hole on its own: leaning the hand sinks it 1.4-2.3 mm within 1-2 mm of spiral path, so its found test must
take out the tilt's own sink first. Hard faults (bias, drift, noise, spikes, dropouts, 1-2 frame lag) cost nothing
here (3/6 vs 3/6): the low-pass and the 3-frame confirmation ride over single-frame spikes. With the vendor's rigid
pads and the same controls the pin went in 5/6 at 4.5 mm (era2-contact read 3 of those 5 as slid in, the hand sinking
29 mm; ground truth since shows a firmly held pin goes that far: see "The part in the pads" below).

**The part in the pads (era2-pads, D99 note 8 condition 5; lab `robots/docs/contact.md`, tool
`robots/tools/contact_lab/pad_offset.py`).** The "part sits ~9 mm lower in the pads than the grasp plans" was not the
pads, the colliders, the TCP or the plan. Ground truth (the part's simulator pose in the measured TCP frame, against
the plan's): the fingertips sit 23.0-23.6 mm below the TCP (spec 22.7); after close, lift, hold and carry the part sits
where the plan puts it within 0.1-0.65 mm (carton, T981 vial, T911 pin; rigid and compliant). It was a **slip at the
force path's second squeeze** (`fit.force` `force_grip_torque`, 1.6 N*m before the tare): the lab executor's force close
restarted its light find on fingers that already held the part, and the squeeze fell from ~48 N to ~3 N (~12 N for
0.1 s). The pin then slid down through the pads: T911 +5.9 to +9.3 mm on compliant pads (4 of 4), +7.0 mm on rigid
pads with the 4.5 mm miss (0 of 2 nominal), +10.7 mm on the flat bench. The find phase is ours (the lab executor's
force close, d26f32f), not the gripper's firmware: the real Anvil gripper runs the vendor law (PD on the finger position
plus a closing feed-forward) on whatever target and torque it is sent, so given the same commands it lets go the same
way. The bug is in our controls layer treating a held part as a new grasp; the routine's second, firmer squeeze is
deliberate and stays. So it is real slip caused by our controls, not a model error (D99 note 17): the model is
unchanged and the controls are fixed (lab `8c6d763`, `8f26a40`: a force close on a part already held ramps from the
held grip). It is opt-in behind the lineage-10 world key: task.json `"resqueeze": true` (beside `"finger_pads":
"compliant"`) writes `exowatt:resqueeze` into the episode stage; lab stages get it from the lab branch `pads-default`
(cell default compliant + the fix on). Default = the old close, so nothing lineage 9 pins or freezes changes. After the
fix: +0.05 to +0.11 mm on T911 after the second squeeze, the guarded descent sinks the 20 mm the plan expects.
The rigid-pad "slid in" was the pin going in firmly held (+0.3 / +0.9 mm in the hand): a 38 mm grip on the 50 mm pin
leaves 12 mm below the fingertips, so it enters ~13.6 mm before the fingertips land on the chamfer; the press seats it.
Separate from the pads, the loaded arm itself sits off its command (PD sag of the vendor gains): 1-2 mm at the grasp,
3-4 mm lifted or held, 4-5 mm carrying, ~6 mm pressing 5 N, T911 3.1 mm low over the hole. The part-in-hand numbers
exclude it (measured TCP frame); the force path's estimate is immune to it (measured TCPs, before and after the
descent); corrections from joint readings belong in the routines (the insertion's settle-and-correct, T985's grasp), and the arm's give itself is era2-sag's (D99 note 16).
Past exposure: 0 of 108,561 stored cells (lineages 1-8, lineage 9's READY T9xx records) squeezed a held part again (the
force path is off in every task; `/data/jane-hegemon/era2/resqueeze-exposure.md`). On pads + fix the wrist reading's
frame std is 1.63 / 0.96 / 1.31 N at 5 / 10 / 20 N and 1.27 N sliding; T911's search (3 tries per cell, 0.5 / 0.2 mm
clearance) seats 3/3 / 3/3 from a 2 mm miss, 2/3 / 1/3 from 3 mm and 2/3 / 1/3 from 4.5 mm, no false find. 5 of its 6
failures are the cells where the hand turned ~180 deg to the pin, and there the pin sat 2.6-2.8 mm off-centre along the
pads already at the close: a grasp-position error (the arm's give, D99 note 16), not the pads. Peak joint torques in
these runs stay at or below 20.5 N*m on J2 and 10.7 N*m on J3. The real driver saturates at 28 N*m, which D103 puts
into the model. All of these numbers are re-checked on the assembled lineage-10 world.

The section below is written for the library's code (the Veil applies to it: it is the text Jane's README can point to).

<!-- jane -->
## The wrist force reading and force moves

Each arm has a force/torque sensor between the wrist and the hand. The library's recovery code (`run(sup, ex)`) reaches
it through `sup.touch`; the readings also arrive with every sensor reading the robot takes.

**In the sensors** (every decision and check): `left_wrist_force_n`, `right_wrist_force_n` = the push on the hand
from outside, in newtons, bench frame `[x, y, z]` (z up). The hand's own weight is taken off at the start of the
shift, so a free hand reads about `[0, 0, 0]`, a hand resting on the bench reads `+z`, a hand carrying a 0.2 kg part
reads about `-2.0` in z. `left_wrist_torque_nm`, `right_wrist_torque_nm` = the moment at the wrist, N*m, in the
hand's own frame (z along the fingers, y across the fingers).

**Calls** (each answers a plain dict with `ok` and `reason`; none raises):

| call | what it does | main fields of the answer |
|---|---|---|
| `sup.touch.wrist_force(arm)` | the reading now | `force_n`, `torque_nm`, `hand_force_n` (hand frame, weight included), `spread_n` |
| `sup.touch.zero_wrist(arm)` | take the hand's own load off again (hand still, touching nothing) | `hand_load_n` |
| `sup.touch.move_until_contact(arm, direction, force_n=3.0, speed=0.01, max_travel=0.10)` | move the hand in a straight line along `direction` (bench frame) until it is pushed back with `force_n` | `contact`, `force`, `travel` (m), `tcp` (where it stopped) |
| `sup.touch.press_and_slide(arm, normal, stroke, force_n=5.0, speed=0.02, lift=0.01, with_trace=False)` | find the surface whose outward `normal` is given, press it with `force_n` while sliding by `stroke` (m, bench frame), then lift off | `force_mean`, `force_std`, `touch_frac` (share of the stroke in contact), `settle` (s), `trace` [t, x, y, z, force] when asked |
| `sup.touch.spiral_search(arm, axis, force_n=4.0, pitch=0.001, max_radius=0.006, speed=0.004, drop=0.002, tilt=0.0)` | press along `axis` (the direction a part goes in) and move sideways on a spiral until the hand sinks `drop` m: the part found its hole. `tilt` (rad) leans the hand toward the search direction | `found`, `offset` (m, from the first touch), `sink` (m), `path_len` |

`arm` is `"left"` or `"right"`. Directions are bench-frame vectors (any length). Every move stops on its own when the
push on the hand passes 60 N or when the arm's load check trips, and says so in `reason`. A move holds the hand where
it stopped; the next motion starts from there.

The same calls on the library's typed wire: `sup.touch.call({"op": "move_until_contact", "arm": "left",
"direction": [0, 0, -1], "force_n": 3.0})` answers `{"kind": "move_until_contact", "ok": ..., ...}`; the ops are
`wrist_force`, `zero_wrist`, `move_until_contact`, `press_and_slide`, `spiral_search`.

**In the Rust library** (jl-core `touch`): the sensor block's `Sensors::wrist(arm)` gives the reading above as a
`WristLoad` (`force_n`, `torque_nm`). The calls are the request types `WristForce`, `ZeroWrist`, `MoveUntilContact`,
`PressAndSlide` and `SpiralSearch` (`::new(...)` takes the defaults above), sent with `routine.ask_touch(request)`;
the typed answers are `WristReading`, `WristZeroed`, `ContactMove`, `SlideMove` and `SpiralMove`, each with `ok`,
`reason` and the fields above, and whatever else the move reports in `more`. Where the robot has no wrist reading,
every answer says `ok: false`, reason "no wrist reading".
<!-- /jane -->

<!-- jane: record -->
## What the hand felt: the `physics` block and the force lines in the shift logs

Every force move (`move_until_contact`, `press_and_slide`, `spiral_search`; the library's and the routine's own)
reports a `physics` block worked out from the move's own wrist record (the push on the hand as a vector, every
reading the move took). It is one fixed calculation for every move: nothing in it depends on the order, and none of it
says whether a value is enough. Every value comes with its uncertainty (`unc`, one standard deviation); `spread` is the
reading-to-reading spread.

| key | what it is |
|---|---|
| `frames` | how many readings the move took |
| `contact` | `made`, `lost`: where contact began and ended, as fractions of the move (`move_until_contact`: of `max_travel`; `press_and_slide`: of the stroke, 0 = before the slide starts, 1 = its end; `spiral_search`: of `max_radius`), `unc` = one reading's step |
| `push_n` | the push along the direction the move pressed in, N, while in contact: `mean`, `spread`, `unc` |
| `side_n` | the push across that direction (its size), N, while in contact: `mean`, `spread`, `unc` |
| `grip_ratio` | side over push: `value`, `unc`; `sliding: true` = over the readings in which the hand slid across the surface (a friction estimate), `false` = over all contact readings |
| `stiffness_n_per_mm` | how fast the push rose per mm while the hand closed in: `value`, `unc`; `move_until_contact` per mm of the hand's commanded travel (the arm's own give is in it), the other two per mm of the hand's measured travel; null when fewer than 3 readings saw it rise |
| `gave_way` | sudden drops of the push: `at` (fraction of the move), `from_n`, `drop_n`, `over_mm` (hand travel during the drop), `unc_n`; a drop counts when it is at least 1 N and 5 times the reading's own jitter, at least 30 % of the push, within 5 readings and 3 mm, and the next reading is as low |
| `load_change_n` | how much the weight the hand carries changed, before the first contact against right after the move (+ heavier, - lighter): `value`, `unc`; null when the hand still touches something at the end (`move_until_contact` and `spiral_search` stay pressed) |
| `reading` | the reading's own quality over the move: `noise_n`, `repeats` (readings that repeated the previous one: no new value arrived; left out), `spikes` (single readings far off their neighbours; left out) |

Contact counts when the push (the median of 3 readings) is over 0.5 N, or over 3 times the reading's noise before
the contact if that is larger, two readings in a row; it ends below 0.6 of that level three readings in a row. `wrist_force` answers
`physics` = `frames` 1 and `load_change_n` = the carried weight's change since the last zero; `zero_wrist`: the carried
weight's change against the previous zero. The latest move of each arm stays in `sup.touch.last[arm]` (`move`,
`finished`, `t_end`, `physics`), and the calls you answer during the shift carry it as `<arm>_last_touch`
(`ago_s` = seconds since the move ended). In the Rust library the block arrives in the typed answer's `more`, under
`physics`.

**In the shift logs**, every order's `shift.log` carries:

- `wrist push {'step': ..., 'left': [x, y, z], 'left_peak': p, 'right': [x, y, z], 'right_peak': p}` at the end of
  every step (a step is one caption of the routine, the `stage` its calls name): each wrist's push at the step's end
  (N, bench frame) and the largest push during the step (N), both read through the median of 3 readings (one
  reading's spike is not a push); a hand whose push stayed under 0.5 N through the step is left out, so
  `wrist push {'step': ...}` alone means neither hand felt anything;
- `touch <move> {'arm': ..., 'finished': ..., 'physics': {...}}` after every force move, with `reason` when it did not
  finish and `'by': 'library'` when the library asked for it; `touch zero_wrist {...}` when the library took a new
  zero (its `physics` holds the carried weight's change). Readings (`wrist_force`) get no line: the step lines carry
  the wrist.

The push is the reading less the wrist's last zero: the shift's start, or the last force move's own zero (each move
zeroes first unless told not to), so a part held through a move's zero no longer shows in the readings after it.
The sensor readings in every call are the wrist's latest reading (the last 1/30 s). Like any force sensor the reading
has noise and can drift slowly, spike for one reading or repeat itself for a moment when no new value arrives: an
event smaller than its uncertainty, or seen once, is not a pattern.
<!-- /jane: record -->

## Notes for Hegemon

- **The convention.** The sensor reads the load on the wrist (gripper weight + external push), gripper frame, torque
  about the hand_joint origin (5 cm past joint6); the hook's `*_wrist_force_n` is that load rotated to the bench frame
  minus the world-frame load taken at `before_policy` (the gripper is assumed empty and free then: a task that starts
  with a part in the hand should call `zero_wrist` itself, or its readings carry the part's weight as a bias).
- **Faults (hard profile, lineage 9+).** The wrist sensor is perturbed on hard cells as the cameras and gripper sensors
  are (overseer ruling, Nov 23). Values: `stage/variants/touch.toml` (reg none; sources in its header); `scripts/era2.py`
  compiles them into the step exam as `sense_touch` = {reg, hard}, so they are in the exam file and its digest
  (lineage 8's exam, `stage/variants/hard.toml` and `stage/exam.py` are untouched). `stage/touchspec.py` puts the cell's
  table on its spec (`touch.faults`, hard only); `floor/touchfaults.py` draws everything from floor/faults.py's RNG
  (sha256("<scenario>|<seed>") + a "touch" salt, per arm, policy time / 30 Hz frame index: both arms of a pair see the
  same sensor). Hard: bias +-1 N / +-0.02 N*m per axis; drift 0.5-1.0 N (0.01-0.02 N*m) a minute from the policy start;
  noise 0.2 N / 0.005 N*m a frame; single-frame spikes 0.05/s of 2-8 N (0.05-0.2 N*m); dropouts 0.5/min of 0.8-1.2 s;
  lag 1-2 frames. All in the hand frame (a tare removes bias and the drift so far in its pose).
  - **Sources (verified Nov 23 against the published sheets):** noise and bias are sourced (Robotiq FT 300-S: 0.1 N /
    0.005 N*m signal noise, 1 N contact threshold, 100 Hz; UR5e e-Series: precision +-3.5 N / +-0.2 N*m). Drift, spike,
    dropout and lag magnitudes are stated assumptions: ATI documents uncompensated thermal drift that varies per unit
    but gives no rate, and Robotiq rates its sensor immune to EMI, so spikes model mechanical transients. The
    citations and the reasoning per value are in `stage/variants/touch.toml`'s header.
  - **Dropout = the last value held** (ok stays True; the reading's force, torque, spread and own time stamp repeat;
    only the hand's rotation, from the encoders, is current), as a streaming driver's client behaves when packets stop.
  - **The moves see it.** The controls layer reads the wrist only through `WristSensor.read`, and every move uses
    `sensor_for(ex)` unless given a sensor. At `before_policy` `touchfaults.install` puts a `WristSensor` subclass with
    the faults on the executor before `sup.touch` is built, so the sensor keys, `wrist_force`, `zero_wrist`, the guarded
    contact, the 60 N stop, the force hold and the spiral's press all read the same faulty sensor. No lab change, no
    new `lab_commit`; measurement only, nothing clamped.
  - **Frozen:** with `era` >= 2, `pack/pack.ts` `era2TouchFiles` adds floor/touch.py, floor/touchfaults.py and
    stage/touchspec.py to the exam digest. Results: `hook_results["touch"]["faults"]` (reads, lagged, spike and dropout
    reads, and the drawn schedule per arm).
- **The Rust library (D99 implementation note 4).** jane-lib #12 (`85ba2ef`) adds the wire to jl-core (`touch.rs`:
  `TouchRequest` / `TouchReply` next to `RoutineRequest`, `Routine::touch` / `ask_touch`, `Sensors.left_wrist` /
  `right_wrist`), jl-py's binding and bridge.py's route to `sup.touch.call`; no routine asks it yet. An evolved
  library gets the same wire from `scripts/jltouch.py graft`, and the lineage driver grafts an era-2 exam's seed
  (`Driver.touch_graft`, fail closed). An era-2 night's README points Jane to `reference/touch.md`, the section above
  (`night/touchdoc.py`).
- **Rehearsal / MuJoCo.** `sim/mujoco/serve.py` installs the same plugin (cfrc_int of the hand body), so a MuJoCo lane
  on a lab tree with `wrist_sense.py` gives the same reading.
- **The force record (lineage 12+, exam key `touch_record: true`; the force bet's part 1, jh-l12-force).** Off without
  the key (every earlier exam: specs, digest and behaviour unchanged). With it (stage/touchspec.py puts
  `touch.record` on every floor cell; pack.ts `TOUCH_RECORD_FILES` adds floor/touchphysics.py to the digest):
  - *The recorder* (floor/touch.py `Recorder`): at before_policy, after the shift-start zeros, the three moves of
    `lab_autonomy.force_moves` are wrapped as module attributes (restored at after_policy), so the kit routines' own
    moves (`FM.force_hold_move` in tasks/kit/wiping.py, the insertion's guarded move and spiral) and the library's
    alike are recorded; a move called inside another (the slide's and the spiral's approach) belongs to the outer one.
    For its duration the move's sensor instance has `read` / `contact_of` shadowed (values unchanged): the per-frame
    push VECTOR (the lab's trace keeps only the component along the move) and the raw world load (the carried
    weight). No lab change: lab ff45e74 as the lanes use it.
  - *The estimator* (floor/touchphysics.py, stdlib, fixed constants, no task input): joins the vectors with the lab's
    own trace rows (time, else order) for progress and hand position and computes the `physics` block (keys fixed by
    the frozen candidate text research/L12/candidate: contact, push_n, side_n, grip_ratio, stiffness_n_per_mm,
    gave_way, load_change_n; plus frames and reading). It lands in the move's StepResult `info["physics"]` (so the
    library's answer and the Rust `more` carry it), in `sup.touch.last[arm]`, and in one episode.log line (logger
    floor.touchlog) that veil/logs.py maps to `touch <move> {...}` in the night's shift.log.
  - *Faults (hard cells).* The estimator sees only what the faulty sensor delivers: spikes are removed by a 3-frame
    median and counted (`reading.spikes`); dropouts are detected by the reading's own time stamp repeating while the
    clock advances (`reading.repeats`) and left out; noise raises the contact level (3 x free-air noise) and the
    gave-way level (5 x jitter, at least 1 N, 30 %, persisting a frame); drift since the move's zero biases push and
    load change (~0.1-0.2 N over a 10 s move); lag shifts events by 1-2 frames. Unit check: 60 hard-profile cells of a
    clean 5 N stroke with 1 N contact jitter: 0 spurious gave-way, 0 contact lost along the stroke.
  - *The frame read and the step lines.* TouchHook.on_frame reads both wrists every frame (one request) unless a
    recorded call is reading itself, and closes a step (a span of the routine's caption) with one line (logger
    floor.wristlog -> `wrist push {...}`). **Semantics change for every reader:** `wrist.read` answers the mean since
    the previous read of that arm, so a sparse reader (the monitor's and decisions' `<arm>_wrist_force_n`) used to get
    the mean over its whole period; now every read in a frame is served that frame's reading (floor/touch.py
    `_frame_cache` on the sensor's `_request`), i.e. the last 1/30 s. Per-frame readers (moves, zeros, the tool-use
    grip probe) get exactly the values they got before. On hard cells the faulty sensor's history is now dense, so its
    lag is exact everywhere (it was nearest-stored for sparse reads). Both arms, a boundary change.
  - *Jane's realtime calls* (floor/hook.py `_touch_keys`): decide and accept messages carry `<arm>_last_touch`
    ({move, finished, ago_s, physics}) once a move was made in the order; the `<arm>_wrist_force_n` keys were already
    there on era-2 exams (lineage 11's calls.jsonl shows them). The L1 monitor rows do not (size).
  - *The night* (night/touchdoc.py): reference/touch.md adds the record section ("What the hand felt") and the README a
    paragraph.
