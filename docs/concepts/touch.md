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
<!-- /jane -->

## Notes for Hegemon

- **The convention.** The sensor reads the load on the wrist (gripper weight + external push), gripper frame, torque
  about the hand_joint origin (5 cm past joint6); the hook's `*_wrist_force_n` is that load rotated to the bench frame
  minus the world-frame load taken at `before_policy` (the gripper is assumed empty and free then: a task that starts
  with a part in the hand should call `zero_wrist` itself, or its readings carry the part's weight as a bias).
- **Faults.** The hard-profile sensing faults (`floor/faults.py`, frozen) do not touch the wrist keys yet: an Era-2
  `faults.sense.wrist_noise_n` would be a new key in a new module.
- **The Rust library.** jl-core's `RoutineRequest` has no wrist ops yet. An Era-2 seed library reaches them by adding
  the op names above to jl-core's enum and one line in its `bridge.py` (`if op in sup.touch...: return
  sup.touch.call(req)`); the wire is the one above.
- **Rehearsal / MuJoCo.** `sim/mujoco/serve.py` installs the same plugin (cfrc_int of the hand body), so a MuJoCo lane
  on a lab tree with `wrist_sense.py` gives the same reading.
