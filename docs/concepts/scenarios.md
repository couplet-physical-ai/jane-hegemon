# Scenarios & variants

## Scenarios

A **scenario** is data, not code:

| axis | values |
|---|---|
| `task` | P4a, P1, P2, P7, P4b/c, P5, P6; lab-day chains |
| `scene seed` | from `learning.data.randomize` |
| `start state` | clean, leftovers, half-open door, wrong/extra/missing material, mid-task restart |
| `event timeline` | hand intrusions, nudges, obstacles |

Hegemon authors these additively (`scenarios/*.toml`), each with at least one checkable expectation and
a proof it is learnable (a scripted or reference policy can pass it). To Jane a scenario is a work order
on the `jane-floor` board; it never sees the word, the seed or the timeline.

The tasks (`learning/eval/tasks.py`; arch ids from `learning/arch/TASKS.md`):

| key | what | scripted sim s |
|---|---|---|
| P4a (T1) | ball from the dish into the alumina boat | 12–13 |
| P4b (T2) | boat into the CWF furnace mouth, door lifted | 27 |
| P4c (T3) | push the boat home, close the door, switch the furnace on | 26 |
| P5 (T4) | door up two-handed, pull the boat, carry it to the bench | 65–69 |
| P1, P2, P7, P6 | item from carton to dish; weigh on the balance; re-weigh and return; thermocouple temperature | |
| lab day | LD-prep (P1→P2→P4a), LD-furnace (P4a→P4b→P4c), LD-post (P5→P7→P6), LD-full (8 steps); fresh server per step; seeds 920000+ | ~65 for T5 |

Jane's E1 runs P4a only. The teacher's full lab days are 0/10.

## Variants: regular and hard

A **variant** layers interference on a scenario. Each scenario is compiled twice:

| profile | what it adds (all realistic lab events, applied identically to every arm) |
|---|---|
| **regular** | mild sensor noise, small exposure / white-balance drift, normal network (L2 latency drawn from the measured 96–210 ms distribution, seeded) |
| **hard** | dirty lens (smudge 12–25 % width), frozen frames 1–2 s, camera dropouts, extrinsic bump; control stalls 0.3–1.5 s; **L2 network drop for ~1 s** and latency tails; slow drift of cart / calibration across a session; non-start-state materials; lighting dim/flicker |

Rule from chaos v2 that stays: **severity is set before the lineage from physics and lab observation,
never tuned on results.** Jane sees only the effects (a dirty image, lag), never a profile name.

## What exists today (reused through the arch-bench seam)

Every chaos scenario follows one recipe: `scenario_rng(name, seed)`, `setup(bench, task, rng, params)`
once, then `tick(bench, t_sim)` every 1/30 s inside the executor frame hook. The effect is identical for
every policy. Rules (`learning/chaos/v2/README.md`): realistic lab events only; no limits, clamps or
damping in robot or sim; severity never tuned on results; frozen code hashes.

**Chaos v1** (`learning/chaos/__init__.py`, frozen `1f04642`, 11 conditions, P4a-centred): `nudge_ball`,
`nudge_boat`, `pose_far`, `distractors_near`, `light_change`, `camera_noise`, `camera_dropout`,
`different_ball`, `friction_low`, `cart_offset`, `obstacle_mid_reach`.

**Chaos v2 "hell suite"** (`learning/chaos/v2/`, 47 scenarios in 6 families; code hash
`97512c5e54084c22`, re-frozen at A18 `f4ed199`):

| family | scenarios |
|---|---|
| hand | hand_block_path, hand_bump_arm, hand_door_push, hand_knock_carried, hand_nudge_station, hand_push_target, hand_steal_relocate |
| sensing | light_dim_steps, light_flicker, glare_lamp, side_light, occlusion_top, lens_smudge, camera_dropouts, frozen_frames, heavy_noise, extrinsic_bump, exposure_wb |
| scene | wrong_ball, extra_ball, extra_objects, missing_object, pose_far, door_half_open, leftovers, cart_parked_badly |
| physics | surface_slippery, surface_sticky, ball_friction_extreme, ball_mass, ball_size_large, boat_heavy |
| temporal | stall_short, stall_long, stall_jitter, restart_early, restart_late |
| compound | cmp_glare_knock, cmp_flicker_push, cmp_clutter_dropouts, cmp_leftovers_occluded, cmp_greasy_gloves, cmp_compute_overload, cmp_cart_bumped, cmp_brownout_restart, cmp_heavy_restart, cmp_wet_bench_stalls |

Furnace extensions (`learning/arch/chaos_ext.py`, untested on GPU): `door_slip`, `boat_nudge_hearth`,
`ball_at_wall`, `different_ball_boat`. Together that is the 58 conditions the architecture reuses.

Caveat: `restart_early` / `restart_late` do not apply to P4a (`temporal.py:583-622`), yet PREREG_PROOF
block C lists "restart" as a held-out family for P4a. Any Jane exam that wants restarts on P4a needs a new
knob or other-task cells.

## What is missing and gets built first

Owned by Hegemon `variants`, implemented as world-side perturbations, **never as limits in robot or sim
models**:

| # | knob | today |
|---|---|---|
| 1 | **L2 path faults**: seeded latency distribution, ~1 s outage windows, 429s, stale answers. The Veil proxy injects these | latency is whatever the real gateway did (us-east ~97–105 ms vs Tokyo ~168 ms), so runs aren't paired; Jev's client fails open after `JEV_TIMEOUT_S` (4 s) with no injection knob |
| 2 | **Actuation transport**: dropped or delayed commands, clock skew between cameras and joints | only whole-stack control stalls (`temporal.py:111 ControlStall`) |
| 3 | **Proprioception**: encoder noise/bias/drift, gripper sensor noise, stuck sensor | all v2 sensing faults are camera-only |
| 4 | **Depth faults**: holes, noise, multipath on the RGB-D the routine uses | dropouts/frozen frames include depth; `heavy_noise` is RGB only |
| 5 | **Optics**: motion blur, rolling shutter, JPEG artefacts, fps drops, auto-exposure hunting | none (`heavy_noise` explicitly skips JPEG) |
| 6 | **Session drift**: gradual camera/cart/calibration creep over a lab day; time-of-day light | drift is per-episode only (extrinsic bump at setup) |
| 7 | **Appearance**: ball/boat/bench material and texture DR in eval, dust and residue | ±15 % albedo tint on bench top/floor in datagen only |

Also absent, not on the first-build list: actuator degradation (would have to be a world/plant
perturbation, never a robot-model limit), continuous human co-presence, multi-hour sessions.

## Scenario rules (the `scenarios` and `variants` domains)

- Additive only; never a split key or seeds; never a held-out range.
- At least one checkable expectation, decided by the referee's ground truth (`success_referee`;
  strict adds station drift ≤ 3 mm).
- Learnable: a scripted or reference policy can pass it. No unwinnable scenarios, none trivially maxed,
  none bimodal by run (L17–L19 lessons).
- Never designed around one candidate's known weakness or a scorer quirk.
- Severity set before the lineage, never tuned on results.
