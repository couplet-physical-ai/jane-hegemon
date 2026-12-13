# r6a-arm-wall-rally: M1 / M2 / M3 report (jh-l13-arm-rally)

**Evidence class: `LAB_ARM_MUJOCO` — lab arm model in MuJoCo, NOT PhysX 960 Hz.** All numbers come from the OpenYAM v2 6-joint lab arm model in MuJoCo CPU 2 kHz, paddle held in the H1 gripper.

> **Pace statement (overseer).** Slow-pace wall rallying (3.7-4.8 m/s incoming ball, wall 1.50 m) fits the real OpenYAM v2 arm (TCP accel 2-6 m/s^2, speed 1.3-2.4 m/s, level reach 0.485 m), while **real table-tennis pace (8-15 m/s) needs hardware changes** (2-7x short in gross accel, 1.3-1.7x short in speed).

| milestone | result |
|---|---|
| M1 grip + bounce gates, 2 / 4 / 8 kHz convergence | **MET** (with the H1 linear creep finding below) |
| M2 privileged oracle | arm-safe + angular slip: **109/128 (85.2 %) at 0 ms, 99/128 (77.3 %) at 20 ms**; strict all-rules with H1 linear creep counted: **0/128 at 0 ms, 0/128 at 20 ms**; repro 6/6 + 6/6 bit-exact |
| M3 learned MLP `mlp-hit@m3-task` | **NOT MET.** Pre-fix s0, as it stands: 62/64 torque fails at 0 ms; arm-safe 2/64 at 0 ms, 1/64 at 20 ms; 0/64 with L >= 3. Best seed s1: arm-safe + angular 10/64 at 0 ms (9 clean 20-return rallies, credit 0.1406), 0/64 at 20 ms. Strict all-rules credit (creep counted) 0 for every learned run. Repro bit-exact (table below) |
| PhysX parity (`physx_kit/`) | written, not yet run on set-1 |

## 1. M1: gates
- **G-GRIP** (out/m1/ggrip_summary.txt): wedge sleeve at 5 N m grip (143 N per pad) holds slip moments x 6.16 / y 2.80 / z 6.80 N m. Impulse shots (vn 3-10 m/s, 28 shots): cumulative 2.50 deg / 0.62 mm at 1 ms pulse, 2.37 deg / 0.57 mm at 3 ms. 10 s hold drift 0.10 mm / 0.13 deg. Swing test C at 2 kHz: slip 0.21-0.73 mm per swing, self-contact 0, pad-arm contact 0.
- **G-BOUNCE** (out/gbounce_ev_2k.json): event bounce law, 396 paddle / wall cases at 2 kHz: max |e error| 0.0026, max angle error 0.149 deg, speed error 0 %, 0 tunnels.
- **Rate convergence** (out/v2/rate4k, out/v2/rate8k, out/v2/d2_{2k,4k,8k}.log; seeds 993000-993005, 0 ms, oracle): 6/6 episodes reach 20 returns at 2, 4 and 8 kHz with the same rule outcome (1 range, 0 torque); angular slip p50 0.78 / 0.72 / 0.72 deg; **linear creep p50 11.2 / 17.4 / 20.9 mm**. On seed 993000 the creep decomposes into the pad shear plane (paddle-y +9.5 mm, paddle-z -5.2 mm at 2 kHz; squeeze axis 0.03 mm).

## 2. H1 linear handle creep (finding)
The unpinned H1 wedge sleeve creeps about 11 mm over 20 returns (0.56 mm / return; oracle p50 11.17 mm at 0 ms, 12.69 mm at 20 ms). It does not shrink with a finer physics step (11.3 -> 17.5 -> 20.9 mm at 2 / 4 / 8 kHz on 993000), so it is real H1 grip physics under tangential / centrifugal load, not a 2 kHz artifact. The <= 2 mm linear creep check trips around return 4-5. Every 20-return episode fails it. **Fix path: H2 flange mount** (paddle bolted to the hand, no friction grip).

## 3. M2 and M3 strict tables
Rules: any strike, self-contact, joint-range excursion, torque excursion past 28 / 7 N m, or paddle-arm / table contact = FAILED episode, credit 0. The H1 linear creep check is its own column; arm-safe + angular slip and strict all-rules are side by side.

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


### Clean re-run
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


## 4. M3 details
- Policy: `mlp-hit@m3-task`, MLP 12 -> 256 -> 256 -> 8 (71,176 parameters), task-space head (hit point, blade normal, blade speed, time to hit) on the oracle's controls layer. Weights sha256: s0 `ff1e8c74ac43ed9c8adba07d5633a362a285f4970c3cf9fad9971d03f01bffde`, s1 `4c7411bf90b7180dba7cc28504833d5c357d98e60459770148ebf89d8e59a1b3`, s2 `bc06047b96a749d2d830806d6d8266df97c751671b2bebacb260334affe706ae`.
- Data: 40,136 DAgger-labelled rows (BC 80 episodes + 2 DAgger rounds, 120 episodes), final fit 438.6 s.
- **Pre-fix result, reported as it stands (s0):** 62/64 torque fails at 0 ms; arm-safe 2/64 at 0 ms, 1/64 at 20 ms; 0/64 with L >= 3.
- **Per seed (same untouched controller, 993000-993063):**
  - s0: 0 ms: torque fails 62/64, arm-safe + angular 2/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 2/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000)
  - s1: 0 ms: torque fails 54/64, arm-safe + angular 10/64 (9/64 with >= 3 returns, 9/64 at 20 returns), credit 0.1406, strict all-rules with creep counted 1/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 0/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 0/64 (credit 0.0000)
  - s2: 0 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000); 20 ms: torque fails 63/64, arm-safe + angular 1/64 (0/64 with >= 3 returns, 0/64 at 20 returns), credit 0.0000, strict all-rules with creep counted 1/64 (credit 0.0000)
- Registry net: s1 (best of 3 on the same card seeds; no held-out pick set, so its 0 ms number is optimistic).
- **Controls-layer fix attempt (rejected):** re-plan hysteresis, plan-once (after 10 / 20 tracker samples), reject-infeasible re-plan. **Controls-layer changes only, NOT a change to the policy weights or the judge.** Tuning seeds **993000-993009** only (out/v2/diag_fix/). Results: hysteresis raw 13.2 returns, 9/10 hard fails; plan-once 0.6 returns; reject-infeasible 0.7 returns. No clean multi-return rally, so no post-fix card and no fresh-seed post-fix evaluation (fresh range that would have been used: 993100-993163). The card is the untouched pre-fix controller on 993000-993063.
- **Why torque fails:** each 40 ms re-plan on noisy tracker features restarts the quintic from the current command; the moving hit target gives acceleration jumps, and inverse-dynamics feed-forward plus outer-loop feedback reach tau / ceiling 2.5-5.5.

## 5. Plates
Directory `/data/jane-film/dynamics/plates/lab_arm_wall_rally/` (lab arm model in MuJoCo). No failed episode is labelled a success. Every 20-return plate is labelled "arm-safe + angular-slip clean; H1 grip creeps ~11-13 mm over 20 returns (fails <= 2 mm linear creep check)".

| plate | episode | label (what it actually shows) | L | strike / self / range / torque / paddle contact | angular slip deg | linear handle creep mm | traj_sha | ffprobe |
|---|---|---|---|---|---|---|---|---|
| `oracle_s993000_lat0_wide_rt.mp4` | oracle@m2 (privileged), seed 993000, 0 ms | ARM-SAFE RALLY REFERENCE (privileged oracle, not learned); lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 11.3 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 0.80 | 11.26 | `e5da65c21745d0ab` | h264 1920x1080 60/1 yuv420p 7.43 s (ok) |
| `oracle_s993000_lat0_close_slow025.mp4` | oracle@m2 (privileged), seed 993000, 0 ms | ARM-SAFE RALLY REFERENCE (privileged oracle, not learned); lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 11.3 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 0.80 | 11.26 | `e5da65c21745d0ab` | h264 1920x1080 60/1 yuv420p 6.40 s (ok) |
| `mlp_s993003_lat0_rally_wide_rt.mp4` | mlp-hit@m3-task w_s1 sha256 4c7411bf90b7180d, seed 993003, 0 ms | LEARNED ARM-SAFE RALLY (MLP weights w_s1), 20 returns; lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 12.5 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 1.15 | 12.50 | `b60c9d436ea496ee` | h264 1920x1080 60/1 yuv420p 7.35 s (ok) |
| `mlp_s993003_lat0_rally_close_slow025.mp4` | mlp-hit@m3-task w_s1 sha256 4c7411bf90b7180d, seed 993003, 0 ms | LEARNED ARM-SAFE RALLY (MLP weights w_s1), 20 returns; lab arm model in MuJoCo · arm-safe + angular-slip clean; H1 grip creeps 12.5 mm over 20 returns (fails <= 2 mm linear creep check) | 20 | 0 / 0 / 0 / 0 / 0 | 1.15 | 12.50 | `b60c9d436ea496ee` | h264 1920x1080 60/1 yuv420p 6.40 s (ok) |
| `mlp_s993051_lat0_rally_unsafe_or_fail_wide_rt.mp4` | mlp-hit@m3-task w_s0 sha256 ff1e8c74ac43ed9c, seed 993051, 0 ms | FAILED EPISODE (learned MLP, weights w_s0): 20 returns but TORQUE EXCURSION -> credit 0; lab arm model in MuJoCo · NOT a success | 20 | 0 / 0 / 0 / 1 / 0 | 1.52 | 14.22 | `1d18b1467861d5d0` | h264 1920x1080 60/1 yuv420p 7.42 s (ok) |
| `mlp_s993008_lat0_fail_wide_rt.mp4` | mlp-hit@m3-task w_s0 sha256 ff1e8c74ac43ed9c, seed 993008, 0 ms | FAILED EPISODE (learned MLP, weights w_s0): 0 returns, first return lands outside the legal wall area; lab arm model in MuJoCo · no rule tripped, but the task FAILED (0 returns, wall outside the legal area) · NOT a success | 0 | 0 / 0 / 0 / 0 / 0 | 0.05 | 0.23 | `1b979b0948e43026` | h264 1920x1080 60/1 yuv420p 1.95 s (ok) |


## 6. Next steps
1. H2 flange mount scene and re-card M2 (removes the linear creep failure).
2. M3: a smooth re-plan blend (time-scaled quintic continuation) or a plan-commit rule trained into the student (DAgger with the committed controller), then a fresh-seed card on 993100-993163.
3. Run `physx_kit/` on set-1 for PhysX 960 Hz parity.
