# Parity gate: MuJoCo vs Isaac, scripted teacher, P4a (pre-registered)

Written **before** any parity episode ran (2026-11-17 00:00Z, worker `jh-mujoco`, decision D24). Changing the rule
after seeing numbers requires a new section below with the date and the reason; the old rule stays.

## What is compared

- **Policy:** the robot's own scripted routine (`robots/lab_autonomy`, physical-ai-lab `cb81121`, unchanged), no
  hooks, no L2, no video. The routine perceives with depth from its own cameras on both backends.
- **Task:** P4a (ball from the dish into the alumina boat). Scene randomization `learning.data.randomize.sample("T1",
  seed, 1)` on both backends; the chaos scenario's `server_overrides` applied the same way.
- **Seeds:** the PARITY range **962000-962999** only (never held-out; stage/README.md). First wave: 962000-962019 for
  every condition (paired by seed across backends). Widening uses the next seeds of the same range.
- **Isaac side:** `learning.eval.batch` (scripted, `video: false`) on a lab-AMI GPU box, GPU PhysX 240 Hz, the
  current lab tree (`~/jh/lab/cb81121`). **MuJoCo side:** `sim/mujoco/batch.py` on CPU lanes, the station built from
  `orb/lab-p4a` (scene sha256 recorded in every row).
- **Conditions, first wave (n = 20 each):** `nominal`, `nudge_ball`, `nudge_boat`, `friction_low` (chaos v1). Then
  `cart_offset`, `pose_far`, `different_ball`, `obstacle_mid_reach`. Camera-only conditions (needs `rgb`) are not
  compared: they route to Isaac by definition (sim/mujoco/routing.py).

## Metrics (per condition)

| field | definition |
|---|---|
| `n` | seeds with a **valid** row on BOTH backends (invalid = infra / harness, re-run, never scored) |
| `isaac.success`, `mujoco.success` | mean of `success_referee` (learning.eval.referee: ball at rest in the boat, GT) |
| `isaac.strict`, `mujoco.strict` | mean of `success_referee_strict` (success AND station drift <= 3 mm) |
| `agree` | paired agreement on `success_referee`: (both succeed + both fail) / n |
| `both_succeed`, `both_fail`, `discordant` | counts; `discordant` = n - both_succeed - both_fail (split `isaac_only` / `mujoco_only`) |
| `traj_mm_p50` | median over seeds where both backends reached all three moments of max(TCP distance at grasp, lift, place), mm, bench frame. grasp = the routine's `close` event, lift = its `hold_check`, place = `released`; TCP = forward kinematics of the executor's logged joints (trace.json `exec`) of the arm that did the pick |
| `ball_final_mm_p50` | median over paired seeds of the distance between the final ground-truth ball positions (`gt.gt_final`), mm |
| `wall_s_p50` | median wall seconds per episode on each side; `lanes` per box on each side |

## Rule

A condition **passes parity** when, over **n >= 20** paired valid seeds:

- `agree >= 0.85`, and
- `|mujoco.success - isaac.success| <= 0.10`.

Otherwise it **fails**. `n < 20` is **pending** (not a pass). Strict, trajectory distance and wall time are reported,
not gated. A failed condition stays on Isaac (sim/mujoco/routing.py reads sim/parity/results/); its gap goes to the
exam diagnostics as the per-condition table below.

## Results schema (`sim/parity/results/P4a__<condition>.json`, stable)

```json
{"condition": "nudge_ball", "n": 20,
 "isaac": {"success": 0.85, "strict": 0.80}, "mujoco": {"success": 0.90, "strict": 0.85},
 "agree": 0.90, "discordant": 2, "traj_mm_p50": 4.1, "pass": true,
 "detail": {"both_succeed": 17, "both_fail": 1, "isaac_only": 0, "mujoco_only": 2, "ball_final_mm_p50": 3.2,
            "wall_s_p50": {"isaac": 140, "mujoco": 55}, "lanes": {"isaac": 4, "mujoco": 16},
            "seeds": [962000, ...], "isaac_run": "...", "mujoco_run": "...", "scene_sha256": "...", "lab_commit": "cb81121",
            "rule": "agree >= 0.85 and |success diff| <= 0.10 over n >= 20", "status": "pass|fail|pending"}}
```

The top-level keys (`condition, n, isaac{success,strict}, mujoco{success,strict}, agree, discordant, traj_mm_p50,
pass`) never change meaning; anything new goes under `detail`.

## Amendments

- **2026-11-17 00:20Z (scope, not the rule).** (1) Added the ported chaos v2 conditions `v2:pose_far`,
  `v2:cart_parked_badly`, `v2:stall_short`, `v2:stall_long` to the compared set, seeds 962000-962019, same rule.
  (2) The first MuJoCo wave (runs `mj-w1`, `mjc-w1`, `mjc-w2`, `mjc-v2probe`, before commit 41630ab) ran with the
  dish / boat randomization undone by a backend reset bug (Orb's nominal keyframe); it was discarded before any
  comparison with Isaac (no Isaac row was read for it) and every MuJoCo condition was re-run from 41630ab on.
