# Model card: `r6a-arm-wall-rally`

r6a-arm-wall-rally (learned wall rally with a gripper-held paddle on the 6-joint OpenYAM v2 lab arm; task-space MLP `mlp-hit@m3-task`, DAgger from a privileged oracle)

**Evidence class: `LAB_ARM_MUJOCO`.** Lab arm model in MuJoCo, NOT PhysX 960 Hz. MuJoCo CPU 2 kHz (the second engine). Never caption any of it as PhysX 960 Hz.

> **Pace statement (overseer).** Slow-pace wall rallying (3.7-4.8 m/s incoming ball, wall at 1.50 m) fits the real OpenYAM v2 arm (TCP accel 2-6 m/s^2, speed 1.3-2.4 m/s, level reach 0.485 m). **Real table-tennis pace (8-15 m/s) needs hardware changes**: the arm is 2-7x short in gross acceleration and 1.3-1.7x short in speed.

> **Headline (no spin).** Privileged oracle (M2, not learned): arm-safe + angular slip <= 2 deg **109/128 (85.2 %) at 0 ms, 99/128 (77.3 %) at 20 ms**; with the H1 linear handle-creep check (<= 2 mm) counted, strict all-rules **0/128 at 0 ms and 0/128 at 20 ms**. Learned MLP (M3, untouched controller, 3 weight seeds, 64 episodes each): **pre-fix result as it stands, s0: 62/64 torque fails at 0 ms; arm-safe 2/64 at 0 ms, 1/64 at 20 ms; 0/64 with >= 3 returns.** Best seed **s1: arm-safe + angular 10/64 at 0 ms (9 clean 20-return rallies, credit 0.1406), 0/64 at 20 ms**; s2: 1/64 at 0 ms, 1/64 at 20 ms. With the H1 linear creep check counted, strict all-rules credit is 0 for every learned run. **M3 NOT MET** (far below the oracle; collapses under 20 ms latency). The fix path for the creep is the H2 flange mount.

Registry id `r6a-arm-wall-rally/learned-mlp-hit-m3-task-s1` (best of 3 weight seeds, picked on the card seeds) · skill `r6a-arm-wall-rally` · row class `learned_net` · claim status **awaiting-physx** · registry status `carded_mujoco_awaiting_physx` · eligible no · debug only no · in Jane's library no

Local artifacts (not bundled with the docs): report `M1_M2_M3_REPORT.md` · plates `/data/jane-film/dynamics/plates/lab_arm_wall_rally/MANIFEST.md` · registry entry `registry_entry.json`

## 1. Skill and evidence class
- **Skill:** `r6a-arm-wall-rally`. Hold a table-tennis paddle in the H1 parallel gripper and keep a ball going against a wall 1.50 m away: each return must hit the legal wall area and come back; 20 returns cap an attempt (credit log(1+min(L,20))/log(21)).
- **Evidence class:** `LAB_ARM_MUJOCO`. Lab arm model in MuJoCo, NOT PhysX 960 Hz.
- **Claim status:** awaiting-physx. MuJoCo card with per-rule audit, plates and a bit-exact clean re-run; the PhysX parity kit (`physx_kit/`) is written, not yet run on set-1.
- **Why not eligible:** the learned MLP is far below the oracle (best seed s1 credit 0.1406 at 0 ms, 0 at 20 ms, vs 0.8516 / 0.7734) and trips the torque rule on most episodes; no PhysX 960 Hz card; the H1 grip fails the <= 2 mm linear creep check on every 20-return episode.

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (schema enum; `mujoco-2k` in the run names), physics 2,000 Hz (dt 0.5 ms); controller tick 2 kHz, outer loop 250 Hz.
- **Embodiment:** `lab-arm-6dof-h1-paddle`: OpenYAM v2 6-joint lab arm MJCF (J1-J3 DM-J4340P 28 N m, J4-J6 DM-J4310 7 N m) with the paddle held in the H1 parallel gripper (unpinned 3.45 deg wedge sleeve, grip 5 N m).
- **Stage / world:** ball r 20 mm, 2.7 g, hollow; event bounce law on paddle and wall (paddle e = 0.99 - 0.0306 vn, mu 0.6; wall mu 0.25), drag Cd 0.5, Magnus KM 0.15; wall at x = 1.90 m (1.50 m from the home strike plane); incoming 3.7-4.8 m/s. D103: no limits in the world model; ranges, torques, slip and contacts are judged, never enforced.
- **Tracker (student input):** 200 Hz, 20 ms latency, sigma 2 mm, 1 % drops, 0.2 % outliers (50 mm).

## 3. Architecture and exact parameter count
- **Architecture:** MLP 12 -> 256 -> 256 -> 8, fully connected, numpy (sim/m3.py `MLP`).
- **Policy parameters (exact):** **71,176** = (12 x 256 + 256) + (256 x 256 + 256) + (256 x 8 + 8) = 3,328 + 65,792 + 2,056.
- **Activations:** tanh hidden, linear output; weights float32; input / output z-score normalizers stored in the file (mx, sx, my, sy).

## 4. Inputs, outputs and action interface
- **Inputs:** 12 = robust least-squares fit of the last 0.30 s of tracker samples (gravity removed): position 3, velocity 3, sample count / 60, window age, fit residual, fitted non-gravity acceleration 3.
- **Outputs:** 8 = the hit: paddle-face point p_h (3), blade normal n (3), blade speed along the normal s (1), time to hit t_h - t (1).
- **Action interface (controls layer, identical to the oracle's):** predictions pooled per incoming ball (weights n^2), multi-start IK (12 rotations, oracle scoring), Jacobian blade velocity, quintic back-swing / strike / stop / return segments, feasibility preview, inverse-dynamics feed-forward, outer-loop PD 250 Hz (gain 0.75 under 20 ms latency), command shaper. Re-plan every 40 ms until 70 ms before the hit.

## 5. Teacher
Privileged oracle `oracle@m2` (sim/oracle.py): reads the exact ball state the student never sees, predicts the hit with the bounce law, chooses v_out by Newton shooting toward the wall target, and plans with the same controls layer. DAgger labels are the oracle's plan from the exact state at the student's visited states.

## 6. Recipe and exact train command
- **Algorithm:** BC on oracle rollouts (991000 x 40 at 0 ms, 991060 x 40 at 20 ms), 2 DAgger rounds (991200-991319), 150-epoch intermediate fits, final fit 300 epochs Adam lr 2e-3 batch 512 on all 40,136 rows; seeds 0, 1, 2.
- **Code:** sim/m3.py sha256 `92d7943555fb6982f498091fcbe070a57ee7db9cd7fc81bab2ef90c675a2232a`; pipeline out/v2/pipe5.sh.
- **Command provenance:** verbatim from out/v2/pipe5.sh (the run's own script).

```
cd /data/jane-hegemon/scratch/jh-l13-arm-rally/sim && env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 AR_HEAD=task AR_FEAT_ACC=1 timeout 1200 /data/jane-hegemon/mj/venv/bin/python m3.py train ../out/m3a/w_s1.npz 1 ../out/m3a/bc0.npz ../out/m3a/bc1.npz ../out/m3a/dag1a.npz ../out/m3a/dag1b.npz ../out/m3a/dag2a.npz ../out/m3a/dag2b.npz
```

## 7. Data, samples and wall clock
- **Labelled teacher states:** 40,136 (bc0 12,207 · bc1 11,092 · dag1a 4,749 · dag1b 2,175 · dag2a 6,130 · dag2b 3,783), 200 episodes.
- **Recorded training wall clock:** about 440 s per seed for the final fit (a_train_s{0,1,2}.log; s0 438.6 s); collection wall time not recorded, so this is a lower bound.

## 8. Checkpoint and weights sha256
- **Path (registry net, best seed):** `/data/jane-hegemon/scratch/jh-l13-arm-rally/out/m3a/w_s1.npz` · sha256 `4c7411bf90b7180dba7cc28504833d5c357d98e60459770148ebf89d8e59a1b3`
- Companions (carded the same way): `w_s0.npz` sha256 `ff1e8c74ac43ed9c8adba07d5633a362a285f4970c3cf9fad9971d03f01bffde` · `w_s2.npz` sha256 `bc06047b96a749d2d830806d6d8266df97c751671b2bebacb260334affe706ae`

## 9. Judge card numbers (strict overseer rules)
Rules: any strike, self-contact, joint-range excursion, torque excursion past 28 / 7 N m, or paddle-arm / table contact = FAILED episode, credit 0, whatever the returns were. Two slip readings side by side: angular slip <= 2 deg, and the **H1 linear creep check <= 2 mm as its own column**. Seeds 993000-993063 (MLP, 64) and 993000-993127 (oracle, 128); sources `out/v2/final_m3/strict_final.json`, `out/v2/strict_m2.json`.

| run | n | raw mean returns | reached 20 | strike | self | range | torque | paddle contact | hard-rule union | angular slip > 2 deg | **arm-safe + angular slip <= 2 deg** (credit, mean credited returns) | **H1 linear creep check <= 2 mm: fails** (p50 mm) | **strict all rules, creep counted** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| oracle 0 ms | 128 | 20.00 | 128 | 0 | 0 | 17 | 2 | 0 | 19 | 0 | **109/128 (85.2 %)** (0.8516, 17.03) | 128/128 (11.17) | **0/128** (credit 0.0000) |
| oracle 20 ms | 128 | 19.86 | 127 | 1 | 1 | 22 | 10 | 1 | 27 | 5 | **99/128 (77.3 %)** (0.7734, 15.47) | 128/128 (12.69) | **0/128** (credit 0.0000) |
| MLP s0 0 ms | 64 | 10.81 | 20 | 19 | 29 | 53 | 62 | 29 | 62 | 48 | **2/64 (3.1 %)** (0.0000, 0.00) | 57/64 (9.40) | **2/64** (credit 0.0000) |
| MLP s0 20 ms | 64 | 6.50 | 7 | 16 | 35 | 53 | 63 | 37 | 63 | 44 | **1/64 (1.6 %)** (0.0000, 0.00) | 59/64 (7.50) | **1/64** (credit 0.0000) |
| MLP s1 0 ms | 64 | 15.62 | 45 | 3 | 9 | 22 | 54 | 9 | 54 | 24 | **10/64 (15.6 %)** (0.1406, 2.81) | 58/64 (12.56) | **1/64** (credit 0.0000) |
| MLP s1 20 ms | 64 | 7.89 | 0 | 6 | 36 | 55 | 63 | 36 | 64 | 56 | **0/64 (0.0 %)** (0.0000, 0.00) | 59/64 (9.71) | **0/64** (credit 0.0000) |
| MLP s2 0 ms | 64 | 9.72 | 16 | 11 | 24 | 47 | 63 | 33 | 63 | 45 | **1/64 (1.6 %)** (0.0000, 0.00) | 60/64 (10.35) | **1/64** (credit 0.0000) |
| MLP s2 20 ms | 64 | 5.84 | 2 | 16 | 42 | 57 | 63 | 40 | 63 | 55 | **1/64 (1.6 %)** (0.0000, 0.00) | 60/64 (9.16) | **1/64** (credit 0.0000) |

Counts in the two safe columns include episodes that trip no rule because they end with 0-2 returns (misses); credit and mean credited returns are the measure of rallying. Every episode with >= 3 returns fails the <= 2 mm linear creep check, so the strict all-rules credit is 0 everywhere.


| run | arm-safe + angular episodes with >= 3 returns | with >= 10 returns | max tau / ceiling | faults (end reason) |
|---|---|---|---|---|
| oracle 0 ms | 109 | 109 | 1.05 | reached N 128 |
| oracle 20 ms | 99 | 99 | 2.39 | reached N 127, ball on table / floor 1 |
| MLP s0 0 ms | 0 | 0 | 5.53 | ball on table / floor 20, reached N 20, wall outside the legal area 8, rim hit 8, ball on handle / arm 5, ball lost 3 |
| MLP s0 20 ms | 0 | 0 | 5.29 | ball on table / floor 20, wall outside the legal area 18, reached N 7, ball on handle / arm 7, ball lost 6, rim hit 5, return below the pace floor 1 |
| MLP s1 0 ms | 9 | 9 | 4.20 | reached N 45, wall outside the legal area 5, rim hit 5, ball on table / floor 4, ball lost 3, ball on handle / arm 2 |
| MLP s1 20 ms | 0 | 0 | 5.06 | ball on table / floor 20, ball on handle / arm 18, wall outside the legal area 13, rim hit 7, ball lost 5, ball past the wall's extent 1 |
| MLP s2 0 ms | 0 | 0 | 4.04 | ball on table / floor 18, reached N 16, ball on handle / arm 10, rim hit 8, wall outside the legal area 7, ball lost 4, ball past the wall's extent 1 |
| MLP s2 20 ms | 0 | 0 | 8.88 | ball on table / floor 17, ball on handle / arm 16, ball lost 11, wall outside the legal area 10, rim hit 7, reached N 2, ball past the wall's extent 1 |


- **Pre-fix M3 result, as it stands (s0):** 62/64 torque fails at 0 ms (63/64 at 20 ms); arm-safe 2/64 at 0 ms, 1/64 at 20 ms, and **0/64 with L >= 3** at either latency (the arm-safe episodes are 0-return misses). The 20 s0 episodes that reach 20 returns at 0 ms all trip the torque rule (tau / ceiling 2.5-3.6).
- **Per seed (same untouched controller, 993000-993063):**
  - s0: 0 ms: torque fails 62/64, arm-safe + angular 2/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 2/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000)
  - s1: 0 ms: torque fails 54/64, arm-safe + angular 10/64 (9/64 with >= 3 returns, 9/64 at 20 returns), credit 0.1406, strict all-rules with creep counted 1/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 0/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 0/64 (credit 0.0000)
  - s2: 0 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000)
- **Seed pick:** s1 is the registry net because it is best on these same card seeds (best-of-3, no held-out pick set); treat its 0 ms number as optimistic.
- **Controls-layer fix attempt (rejected).** Re-plan hysteresis, plan-once after 10 or 20 tracker samples, and reject-infeasible re-plan were tried. These are **controls-layer changes, NOT changes to the policy weights or the judge**. They were tuned only on dev seeds **993000-993009** (out/v2/diag_fix/): best raw mean 13.2 returns with 9/10 hard-rule fails; plan-once / reject-infeasible cut the rally to 0.6-0.7 returns (the first plan itself is torque-infeasible). None gave a clean multi-return rally, so no post-fix card exists and no fresh-seed post-fix evaluation was run; the card above is the untouched pre-fix controller. Snapshot of the rejected variant: out/v2/m3_feasfix_rejected.py.
- **Torque cause:** the student re-plans every 40 ms on noisy tracker features and each re-plan restarts the quintic from the current command; the moving hit target gives acceleration jumps, and inverse-dynamics feed-forward plus outer-loop feedback exceed the ceilings (tau / ceiling up to 5.5).

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| per-rule audit | **pass (run)** | every episode row carries strike / self / range / torque / paddle-contact / slip with magnitudes (tau_abs_max, range_excess_deg, self_pen_mm, paddle_arm_f, slip_max_mm, slip_max_deg) |
| plates looked at | **pass** | 6 plates, 5-frame QA sheets in qa/ looked at by jh-l13-arm-rally-deliver; failures labelled as failures |
| clean re-run | **pass** | 993000-993005, bit-exact `traj_sha`: |

| run | seeds | bit-exact `traj_sha` |
|---|---|---|
| oracle 0 ms | 993000-993005 | 6/6 |
| oracle 20 ms | 993000-993005 | 6/6 |
| MLP s0 0 ms | 993000-993005 | 6/6 |
| MLP s0 20 ms | 993000-993005 | 6/6 |
| MLP s1 0 ms | 993000-993005 | 6/6 |
| MLP s1 20 ms | 993000-993005 | 6/6 |
| MLP s2 0 ms | 993000-993005 | 6/6 |
| MLP s2 20 ms | 993000-993005 | 6/6 |


## 11. Latency
- Per-tick cost not benched for this card (numpy forward of 71,176 parameters plus the controls-layer IK on re-plan ticks only).

## 12. Known limits and failure modes
- **Pace:** slow-pace wall rally only (3.7-4.8 m/s incoming, wall 1.50 m). Real table-tennis pace (8-15 m/s) needs hardware changes (2-7x short in gross accel, 1.3-1.7x short in speed).
- **M3 NOT MET:** pre-fix s0 fails the hard rules on 62/64 (0 ms) and 63/64 (20 ms) episodes with 0/64 arm-safe episodes of >= 3 returns; best seed s1 reaches 10/64 arm-safe at 0 ms but 0/64 at 20 ms; s2 1/64 at 0 ms. Far below the privileged oracle; torque excursions from re-plan restarts are the main failure.
- **H1 linear handle creep:** the unpinned wedge sleeve creeps about 11 mm over 20 returns (0.56 mm / return; p50 11.17 mm at 0 ms, 12.69 mm at 20 ms). It grows with physics rate on seed 993000 (2 / 4 / 8 kHz: 11.3 / 17.5 / 20.9 mm, angular 0.80 / 0.74 / 0.73 deg), so it is real H1 grip physics under tangential / centrifugal load, not a 2 kHz artifact. With it counted, strict all-rules is 0/128 for the oracle at both latencies. Fix path: **H2 flange mount**.
- **Oracle faults:** 17 range + 2 torque at 0 ms; 22 range + 10 torque + 1 strike + 1 self + 1 paddle contact at 20 ms.
- MuJoCo only: `physx_kit/` parity status **written, not yet run on set-1**; no lab-hook (ABI v1) export.

## 13. Handoff and selection metadata
- **Library skill slot:** `r6a-arm-wall-rally` (none in Jane's library)
- **Preconditions:** paddle gripped in H1, arm at ready, ball incoming from the wall (grip 5 N m)
- **Exit conditions:** 20 returns, or a fault (ball on table / floor, rim, outside the legal wall area, lost, on handle / arm)
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4:** not run
- **ABI v1 export:** no
- **Jane selector compatible:** no
- **Production selectable:** no

## 14. Provenance
- Workdir `/data/jane-hegemon/scratch/jh-l13-arm-rally/`; code sha256 in `out/v2/final_m3/provenance.json`; eval rows `out/v2/final_m3/card_s*_lat*.jsonl`, repro `out/v2/final_m3/repro_s*_lat*.jsonl`; oracle rows `out/v2/card/`, `out/v2/repro/`.
- Plates: `/data/jane-film/dynamics/plates/lab_arm_wall_rally/` (lab arm model in MuJoCo):

| plate | episode | label (what it actually shows) | L | strike / self / range / torque / paddle contact | angular slip deg | linear handle creep mm | traj_sha | ffprobe |
|---|---|---|---|---|---|---|---|---|
| `oracle_s993000_lat0_wide_rt.mp4` | oracle@m2 (privileged), seed 993000, 0 ms | ARM-SAFE RALLY REFERENCE (privileged oracle, not learned); lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 11.3 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 0.80 | 11.26 | `e5da65c21745d0ab` | h264 1920x1080 60/1 yuv420p 7.43 s (ok) |
| `oracle_s993000_lat0_close_slow025.mp4` | oracle@m2 (privileged), seed 993000, 0 ms | ARM-SAFE RALLY REFERENCE (privileged oracle, not learned); lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 11.3 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 0.80 | 11.26 | `e5da65c21745d0ab` | h264 1920x1080 60/1 yuv420p 6.40 s (ok) |
| `mlp_s993003_lat0_rally_wide_rt.mp4` | mlp-hit@m3-task w_s1 sha256 4c7411bf90b7180d, seed 993003, 0 ms | LEARNED ARM-SAFE RALLY (MLP weights w_s1), 20 returns; lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 12.5 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 1.15 | 12.50 | `b60c9d436ea496ee` | h264 1920x1080 60/1 yuv420p 7.35 s (ok) |
| `mlp_s993003_lat0_rally_close_slow025.mp4` | mlp-hit@m3-task w_s1 sha256 4c7411bf90b7180d, seed 993003, 0 ms | LEARNED ARM-SAFE RALLY (MLP weights w_s1), 20 returns; lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 12.5 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 1.15 | 12.50 | `b60c9d436ea496ee` | h264 1920x1080 60/1 yuv420p 6.40 s (ok) |
| `mlp_s993051_lat0_rally_unsafe_or_fail_wide_rt.mp4` | mlp-hit@m3-task w_s0 sha256 ff1e8c74ac43ed9c, seed 993051, 0 ms | FAILED EPISODE (learned MLP, weights w_s0): 20 returns but TORQUE EXCURSION -> credit 0; lab arm model in MuJoCo · NOT a success | 20 | 0 / 0 / 0 / 1 / 0 | 1.52 | 14.22 | `1d18b1467861d5d0` | h264 1920x1080 60/1 yuv420p 7.42 s (ok) |
| `mlp_s993008_lat0_fail_wide_rt.mp4` | mlp-hit@m3-task w_s0 sha256 ff1e8c74ac43ed9c, seed 993008, 0 ms | FAILED EPISODE (learned MLP, weights w_s0): 0 returns, first return lands outside the legal wall area; lab arm model in MuJoCo · no rule tripped, but the task FAILED (0 returns, wall outside the legal area) · NOT a success | 0 | 0 / 0 / 0 / 0 / 0 | 0.05 | 0.23 | `1b979b0948e43026` | h264 1920x1080 60/1 yuv420p 1.95 s (ok) |

