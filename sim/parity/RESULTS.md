# Parity results: P4a, scripted teacher, MuJoCo vs Isaac (2026-11-17 04:48Z)

Rule (sim/parity/GATE.md, pre-registered): PASS when n >= 20 paired valid seeds (962000-962999), paired agreement on `success_referee` >= 0.85 and |success diff| <= 0.10; n < 20 = PENDING. Strict, trajectory (max TCP distance at grasp / lift / place, bench frame) and final ball distance are reported, not gated.

| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | both ok / both fail / discordant (I-only, M-only) | traj p50 mm | ball p50 mm | wall s/ep I / M | gate |
|---|---|---|---|---|---|---|---|---|---|
| nominal | 20 | 0.95 / 0.95 | 0.90 / 0.95 | 1.00 | 19 / 1 / 0 (0, 0) | 5.4 | 8.4 | 265.5 / 140.0 | **PASS** |
| nudge_ball | 20 | 0.65 / 0.55 | 0.55 / 0.55 | 0.80 | 10 / 6 / 4 (3, 1) | 15.7 | 11.0 | 441.9 / 152.65 | **FAIL** |
| nudge_boat | 20 | 0.90 / 0.90 | 0.00 / 0.00 | 0.90 | 17 / 1 / 2 (1, 1) | 5.2 | 14.7 | 332.9 / 137.6 | **PASS** |
| friction_low | 20 | 0.90 / 0.95 | 0.85 / 0.95 | 0.95 | 18 / 1 / 1 (0, 1) | 7.1 | 7.6 | 321.45 / 139.0 | **PASS** |
| cart_offset | 20 | 0.70 / 0.70 | 0.50 / 0.70 | 0.70 | 11 / 3 / 6 (3, 3) | 6.7 | 13.5 | 370.4 / 100.9 | **FAIL** |
| pose_far | 20 | 0.65 / 0.60 | 0.60 / 0.60 | 0.85 | 11 / 6 / 3 (2, 1) | 4.9 | 7.1 | 286.4 / 107.05 | **PASS** |
| obstacle_mid_reach | 20 | 0.55 / 0.50 | 0.35 / 0.15 | 0.65 | 7 / 6 / 7 (4, 3) | 18.6 | 59.6 | 369.4 / 92.35 | **FAIL** |
| different_ball | 20 | 0.00 / 0.00 | 0.00 / 0.00 | 1.00 | 0 / 20 / 0 (0, 0) | None | 3.4 | 98.2 / 7.7 | **PASS** |
| distractors_near | 20 | 0.90 / 0.95 | 0.85 / 0.95 | 0.95 | 18 / 1 / 1 (0, 1) | 5.3 | 11.4 | 413.70000000000005 / 108.75 | **PASS** |
| v2:pose_far | 20 | 0.40 / 0.50 | 0.35 / 0.50 | 0.90 | 8 / 10 / 2 (0, 2) | 5.2 | 7.9 | 251.05 / 58.25 | **PASS** |
| v2:cart_parked_badly | 20 | 0.70 / 0.65 | 0.60 / 0.65 | 0.95 | 13 / 6 / 1 (1, 0) | 6.3 | 7.3 | 282.15 / 115.75 | **PASS** |
| v2:stall_short | 20 | 0.90 / 0.90 | 0.85 / 0.90 | 1.00 | 18 / 2 / 0 (0, 0) | 22.5 | 10.6 | 333.45 / 107.69999999999999 | **PASS** |
| v2:stall_long | 20 | 0.95 / 0.95 | 0.90 / 0.95 | 1.00 | 19 / 1 / 0 (0, 0) | 28.1 | 13.1 | 374.5 / 107.9 | **PASS** |
| v2:missing_object | 20 | 0.90 / 0.85 | 0.85 / 0.85 | 0.85 | 16 / 1 / 3 (2, 1) | 6.0 | 11.4 | 305.75 / 60.1 | **PASS** |

Isaac: learning.eval.batch on jh-jh-parity-1 (g7.8xlarge, RTX PRO 4500, 7 L2-off lanes). MuJoCo: sim.mujoco.batch on jh-mj CPU boxes (c7i/c7a, 16-32 lanes). Rows per seed: results/P4a__<cond>.json `detail.per_seed`.

Episodes collected: {"isaac_rows": 300, "mujoco_rows": 280}

## Routing (stage compiler, `require_parity=True`)

| condition | needs | MuJoCo port | parity | routes to |
|---|---|---|---|---|
| nominal | depth, proprio, state | ported | PASS (n=20, agree 1.0) | mujoco |
| nudge_ball | depth, proprio, state | ported | FAIL (n=20, agree 0.8) | isaac |
| nudge_boat | depth, proprio, state | ported | PASS (n=20, agree 0.9) | mujoco |
| friction_low | depth, proprio, state | ported | PASS (n=20, agree 0.95) | mujoco |
| different_ball | depth, proprio, state | ported | PASS (n=20, agree 1.0) | mujoco |
| cart_offset | depth, proprio, state | ported | FAIL (n=20, agree 0.7) | isaac |
| pose_far | depth, proprio, state | ported | PASS (n=20, agree 0.85) | mujoco |
| obstacle_mid_reach | depth, proprio, state | ported | FAIL (n=20, agree 0.65) | isaac |
| distractors_near | depth, proprio, state | ported | PASS (n=20, agree 0.95) | mujoco |
| light_change | rgb, depth, proprio, state | isaac-only | - | isaac |
| camera_noise | rgb, depth, proprio, state | isaac-only | - | isaac |
| camera_dropout | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:pose_far | depth, proprio, state | ported | PASS (n=20, agree 0.9) | mujoco |
| v2:cart_parked_badly | depth, proprio, state | ported | PASS (n=20, agree 0.95) | mujoco |
| v2:stall_short | depth, proprio, state | ported | PASS (n=20, agree 1.0) | mujoco |
| v2:stall_long | depth, proprio, state | ported | PASS (n=20, agree 1.0) | mujoco |
| v2:hand_block_path | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:hand_steal_relocate | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:missing_object | depth, proprio, state | ported | PASS (n=20, agree 0.85) | mujoco |
| v2:camera_dropouts | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:light_flicker | rgb, depth, proprio, state | isaac-only | - | isaac |
