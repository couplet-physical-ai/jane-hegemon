# Touch: the wrist force reading and force moves (Era 2)

D99 "force sensing". Lab side: `robots/lab_autonomy/wrist_sense.py` (the measurement, server op `wrist.read`, Isaac
and MuJoCo) and `robots/lab_autonomy/force_moves.py` (the controls layer: guarded move, force-hold stroke, spiral/tilt
search; every threshold lives there). Loop side: `floor/touch.py` (an extra episode hook) and `stage/touchspec.py`
(exam key `era: 2` adds it to every cell). Measurement only in the robot model and the server: no limits, no clamps.

**What an exam needs:** `"era": 2` and `"lab_commit": "eb78b70"` or later (physical-ai-lab eb78b70 ships
`wrist_sense.py` and `force_moves.py`). Without `era` (lineages 1-8) nothing changes. With `era: 2` on an older lab
tree the hook fails open (no reading, every move answers "no wrist reading").

**Faithfulness (GPU smoke, `robots/tools/force_smoke.py`, Nov 23; raw results in `/data/jane-hegemon/scratch/era2-force/`):**

| check | expected | Isaac (GPU PhysX) | MuJoCo |
|---|---|---|---|
| gripper at rest (world z) | -9.045 N (0.922 kg) | -9.045 N, err 0.000 N, frame noise 0.003 N | -9.045 N, err 0.000 N |
| 0.200 kg block held | -1.962 N | -1.919 N (err 0.043 N) | -1.923 N |
| hold 5 / 10 / 20 N (wrist, closed loop) | 5 / 10 / 20 N | 5.07 +- 2.90 / 9.99 +- 5.06 / 19.77 +- 3.65 N | 5.00 +- 0.03 / 10.00 +- 0.08 / 19.99 +- 0.07 N |
| same, independent drive-torque estimate | | 4.44 +- 2.54 / 8.42 +- 2.26 / 17.78 +- 2.53 N | 4.66 / 9.67 / 19.71 N |
| open loop, TCP 2 / 4 mm into the bench: wrist vs drive torques | | 5.4 vs 4.4 / 7.5 vs 7.5 N | 4.9 vs 4.6 / 7.8 vs 7.5 N |
| 5 N stroke along 6 cm | 5 N | mean 4.95, std 5.47, max 38 N, contact 91 % | mean 5.01, std 1.63, contact 93 % |

Off contact the Isaac reading is exact. In contact its mean is right (the drive torques agree within 0.6-2 N) but the
finger-pad contact itself chatters by 2-5 N frame to frame on GPU PhysX (the drive torques see it too; MuJoCo does
not), with stick-slip spikes while sliding. So per-frame thresholds under ~10 N are not trustworthy on Isaac yet; the
controls layer low-passes inside its loops. The fix is world-side (the finger pads' contact and solver settings), not
in the sensor; a contact-report reading would see the same chatter.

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
