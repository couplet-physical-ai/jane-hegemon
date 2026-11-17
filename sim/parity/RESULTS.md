# Parity results: P4a, scripted teacher, MuJoCo vs Isaac (2026-11-17 00:42Z)

Rule (sim/parity/GATE.md, pre-registered): PASS when n >= 20 paired valid seeds (962000-962999), paired agreement on `success_referee` >= 0.85 and |success diff| <= 0.10; n < 20 = PENDING. Strict, trajectory (max TCP distance at grasp / lift / place, bench frame) and final ball distance are reported, not gated.

| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | both ok / both fail / discordant (I-only, M-only) | traj p50 mm | ball p50 mm | wall s/ep I / M | gate |
|---|---|---|---|---|---|---|---|---|---|
| nominal | 20 | 0.95 / 0.95 | 0.90 / 0.95 | 1.00 | 19 / 1 / 0 (0, 0) | 5.4 | 8.4 | 265.5 / 140.0 | **PASS** |
| nudge_ball | 7 | 0.71 / 0.57 | 0.43 / 0.57 | 0.57 | 3 / 1 / 3 (2, 1) | 20.1 | 22.0 | 481.1 / 169.3 | **PENDING** |
| friction_low | 19 | 0.90 / 0.95 | 0.90 / 0.95 | 0.95 | 17 / 1 / 1 (0, 1) | 7.2 | 7.7 | 317.9 / 139.6 | **PENDING** |

Isaac: learning.eval.batch on jh-jh-parity-1 (g7.8xlarge, RTX PRO 4500, 7 L2-off lanes). MuJoCo: sim.mujoco.batch on jh-mj CPU boxes (c7i/c7a, 16-32 lanes). Rows per seed: results/P4a__<cond>.json `detail.per_seed`.

Episodes collected: {"isaac_rows": 46, "mujoco_rows": 280}

## Routing (stage compiler, `require_parity=True`)

| condition | needs | MuJoCo port | parity | routes to |
|---|---|---|---|---|
| nominal | depth, proprio, state | ported | PASS (n=20, agree 1.0) | mujoco |
| nudge_ball | depth, proprio, state | ported | PENDING (n=7, agree 0.571) | isaac |
| nudge_boat | depth, proprio, state | ported | - | isaac |
| friction_low | depth, proprio, state | ported | PENDING (n=19, agree 0.947) | isaac |
| different_ball | depth, proprio, state | ported | - | isaac |
| cart_offset | depth, proprio, state | ported | - | isaac |
| pose_far | depth, proprio, state | ported | - | isaac |
| obstacle_mid_reach | depth, proprio, state | ported | - | isaac |
| distractors_near | depth, proprio, state | ported | - | isaac |
| light_change | rgb, depth, proprio, state | isaac-only | - | isaac |
| camera_noise | rgb, depth, proprio, state | isaac-only | - | isaac |
| camera_dropout | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:pose_far | depth, proprio, state | ported | - | isaac |
| v2:cart_parked_badly | depth, proprio, state | ported | - | isaac |
| v2:stall_short | depth, proprio, state | ported | - | isaac |
| v2:stall_long | depth, proprio, state | ported | - | isaac |
| v2:hand_block_path | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:hand_steal_relocate | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:missing_object | depth, proprio, state | ported | - | isaac |
| v2:camera_dropouts | rgb, depth, proprio, state | isaac-only | - | isaac |
| v2:light_flicker | rgb, depth, proprio, state | isaac-only | - | isaac |
