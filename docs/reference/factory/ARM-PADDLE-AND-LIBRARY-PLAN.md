# Lab-Arm Wall/Paddle Rungs & Dynamics Skill-Library Plan

**Authority & scope.** Implements Felipe's direction (Dec 3, 2026): every dynamics rung is trained, judged, reported, and filmed on the real lab arm (`lab-l13` PhysX, 960 Hz, all judge rules active). The 3-axis Cartesian stand-in stage is retired as a reported or filmed surface and may be used only as an internal debugging tool, never as a headline number. Everything here runs off Lineage 13's critical path (L13 is running live on exam `76400af3885d0d2d`).

---

## Part 1 — Lab-Arm Wall & Paddle Rungs (R4 Bat-to-Target, R5 Keep-Up, R6a Wall Rally)

### 1.1 Embodiment: Paddle Grip (H1) vs Flange Mount (H2)
- **H1 — Gripper-held paddle (default first build, zero hardware change):**
  - OpenYAM v2 6-DoF arm holding a rigid table-tennis paddle handle in its parallel gripper (rack-and-pinion DM-J4310, 150 N rated / 350 N max rack force, pad friction μ_s 1.0 / μ_d 0.8, slip moment ~4.5 N·m at 3 N·m grip and 9.3 N·m at 7 N·m grip).
  - Against a 2.7 g ITTF table-tennis ball (impulse 0.04–0.05 N·s over ~1 ms, ~40–54 N peak, ~0.1 m lever → ~5 N·m for 1 ms, angular kick ~0.3°), the parallel gripper holds the paddle without meaningful slip (`sim-fidelity.md` §6.2).
  - **Gripper slip gate (`G-GRIP`):** measure pad slip angle/displacement at 960 Hz (and high-rate contact cross-check) under 5–10 m/s impacts; confirm slip is physical and not a solver rate artifact.
- **H2 — Flange-mounted paddle (follow-on speed upgrade, separate score column — never pooled with H1):**
  - Replaces the 0.72 kg gripper with a direct quick-change flange mount, moving the paddle center ~0.10 m closer to J6 and roughly doubling wrist angular acceleration for the same J4–J6 torque ceiling (7 N·m).

### 1.2 Swing Speed vs Torque, Joint Ranges, and Reach
Measured OpenYAM v2 reference specs (`openyam.yaml`, `sim-fidelity.md` §6.1–6.4, `arm-stop-L13.md` §1):

| Quantity | Recorded Lab-Arm Spec (Reference Only, D103) | First Lab-Arm Rung Target (Slow Pace) | Real Table-Tennis Pace (Design Point) | Gap & Consequence |
|---|---|---|---|---|
| **Joint torque ceilings** | J1–J3: 12 rated / 28 N·m MIT TMAX; J4–J6: 3.5 rated / 7 N·m peak | ≤ 28 / 7 N·m (no ceiling violations) | Needs peak torque throughout swing | Slow pace fits inside rated/peak ceilings; real pace saturates J1–J3 |
| **Joint speed** | J1–J3: 3.77 rated / 5.86 rad/s no-load; J4–J6: 12.57 rated / 20.94 no-load | ≤ 3.0 / 10.0 rad/s | J1–J3 6–7 rad/s; J4–J6 5–10 rad/s | Wrist speed (J4–J6) is sufficient; shoulder/elbow (J1–J3) caps real pace |
| **TCP acceleration** | 2–6 m/s² from rest under rated torque (~5–14 m/s² peak unverified) | 2–5 m/s² (0.48–1.17 s wall→paddle flights) | 13 m/s² gross / ~50 m/s² final 0.1 m | **2–7× short gross, 8–25× short correction** at real pace → dictates slow pace first |
| **TCP swing speed** | 1.3 m/s typical, 2.4 m/s max with 300 mm run-up | 1.0–2.0 m/s swing (3–5 m/s ball speed, wall 1.5–2.0 m) | 3–4 m/s TCP (8–15 m/s ball, wall 1–1.5 m) | **1.3–1.7× short** at real pace; comfortable at slow pace |
| **Reach & level workspace** | 0.61 m (0.68 m with gripper); level edge **0.485 m** from base (`WE=10, WZ=5`) | Strike zone inside `r ≤ 0.45 m`, lateral `|y| ≤ 0.25 m`, `z` 0.15–0.55 m | ±0.30 m lateral + 0.30 m depth | Strike zone must stay inside the verified reachable region so IK never collapses |

### 1.3 Physics & Sim Fidelity (PhysX 960 Hz + Calibrated Bounce)
- **World:** `lab-l13` PhysX at 960 Hz (`9ddb6bf` + paddle asset + wall/target plane), self-collision ON, full `recreate` episode reset, per-step contact trace ON, identical judge rules to R1 (`tasks/kit/dyn/judge.py`: arm-table strike, self-contact, joint reference range excess, fingertip/tool-table peak > 69 N, sustained 50 ms contact force > 131 N, > 1% missed ticks = not reportable).
- **Ball-paddle & ball-wall impact fidelity:** A 2.7 g / 40 mm table-tennis ball has a ~1 ms contact duration. At 960 Hz (~1 step/contact), raw rigid PhysX contacts suffer phase-dependent restitution variance (`sim-fidelity.md` §3–4). For the first lab-arm paddle rungs (R4 slow bat, R5 keep-up, R6a slow wall rally):
  1. Start with a **heavier, softer 40–50 mm ball (20–30 g, ~3–4 ms contact)** OR run a **calibrated 960 Hz contact/sub-step check (`G-BOUNCE`)** in `lab-l13` PhysX comparing 960 Hz against a 7,680 Hz MuJoCo reference before locking the 2.7 g table-tennis ball parameters.
  2. Never silently pool uncalibrated bounce laws with calibrated PhysX contacts; every card states exact ball mass, diameter, contact steps, and cross-engine error.

### 1.4 Controls-Layer Limits Only (D103 Strict Compliance)
**Zero limits, clamps, or hard stops in the robot model, URDF/USD, PhysX sim, or lab server (D103).** All physical limits live exclusively in the controls layer (inside the reflex/policy wrapper) and are independently audited by the judge:
1. **Joint-range margin:** controls-layer IK (`lm` damped least squares with null-space posture centering) penalizes proximity to recorded joint limits (`q_min + margin`, `q_max - margin`) and smoothly caps commanded joint targets inside the reference ranges.
2. **Velocity & acceleration ramping:** per-tick joint command rate-shaper (`dq_cmd ≤ dq_rated`, `ddq_cmd ≤ ddq_rated`) plus inverse-dynamics torque preview check (`|τ_id(q, dq, ddq)| ≤ τ_ceiling`: 28 N·m J1–J3, 7 N·m J4–J6) — exactly extending `rust:trap@0.4`'s existing torque/clearance/range planner (`jl-dyn-reflexes`).
3. **Table & self-clearance guard:** controls-layer height-weighted IK (`WZ=5, WE=10`) + minimum paddle-corner height above table (`z_min ≥ 0.03 m`) and self-distance clearance (`d_self ≥ 0.015 m`).
4. **Judge independence:** the judge still runs raw PhysX contact/force/range checks on every tick and fails any episode that violates any rule.

### 1.5 Expert to Imitate & Training Pipeline
1. **Teacher (privileged scripted expert on the exact H1/H2 lab-arm twin):**
   - Built in Rust/Python over the same kinematics/FK/IK/inverse-dynamics stack as `rust:oracle@1` (`jl-dyn-reflexes`): reads exact ball trajectory + gravity/drag prediction, solves the ballistic intercept `(x_hit, y_hit, z_hit, t_hit)` inside the arm's reachable workspace, computes the mirror-law paddle normal + swing velocity vector `(n_pad, v_pad)` to land on the wall legal zone (or target ring for R4 / vertical apex band for R5), checks torque/range/clearance feasibility, and generates a minimum-jerk 6-DoF joint trajectory (`q_cmd`, `dq_cmd`) plus post-hit follow-through and return-to-ready.
2. **Student (small per-skill MLP, ABI v1, ≤ 100k params, < 100 µs/tick):**
   - Trained ONLY on disjoint non-gate dev seeds via **BC + DAgger** in the matched lab-arm MuJoCo twin (with domain randomization over tracker latency/noise/dropout and restitution) imitating the privileged teacher while observing **only the nominal public noisy/delayed tracker + `(q, dq)`**.
   - Optional short ES/PPO fine-tuning on the twin if DAgger plateaus, followed by direct zero-shot **PhysX 960 Hz evaluation, full contact/force/range replay audit, clean reproducibility check, and HD Isaac Sim RTX plating** on `lab-l13`.

### 1.6 Concrete Schedule & Estimates (Off L13 Critical Path)

| Milestone | Scope | Compute | Estimate | Target ETA (after A5 ~13:00Z Dec 3) |
|---|---|---|---|---|
| **M0 — A5 (In flight)** | Learned MLP on real lab arm R1 roll/stop (`T1350`, PhysX 960 Hz) + audit + HD RTX plates | Tokyo `set-1` (L40S) | ~1.5 h remaining | **~12:45–13:05Z Dec 3** (7:45–8:05 AM ET) |
| **M1 — H1 Paddle Scene & Fidelity** | Add H1 held-paddle USD/MJCF asset + wall/target plane on `lab-l13`, verify `G-GRIP` slip & `G-BOUNCE` at 960 Hz, map reachable strike zone & torque ceilings | Tokyo `set-1` | 4–6 h | **~17:00–19:00Z Dec 3** (12:00–2:00 PM ET) |
| **M2 — R4/R6a Slow-Pace Expert + Controls Layer** | Build privileged lab-arm paddle expert (`rust:paddle_oracle` / twin teacher) with controls-layer torque/range/clearance IK; verify ≥ 0.70 slow-pace PhysX 960 Hz baseline | Tokyo `set-1` + `actuator-1` | 4–6 h | **~21:00Z Dec 3 – 01:00Z Dec 4** (4:00–8:00 PM ET) |
| **M3 — First Learned Arm-Paddle Rung + HD Plates** | BC+DAgger small MLP (`r4-arm-bat` → `r6a-arm-wall-rally-slow`, 3–5 m/s, wall 1.5–2.0 m), full 24-ep PhysX 960 Hz card, contact/force/range audit, clean repro, **first HD Isaac Sim RTX lab-arm paddle plates** | Tokyo `set-1` + `actuator-1` | 6–8 h | **~03:00–09:00Z Dec 4** (10:00 PM ET tonight – 4:00 AM ET tomorrow) |
| **M4 — H2 Flange Mount + Faster Pace** | Flange-mounted paddle (remove 0.72 kg gripper) for higher swing speed/mid pace; separate score column, never pooled with H1 | Post-M3 | +1–2 days | Dec 5 |

---

## Part 2 — Dynamics Policy Library: Many Small Per-Skill Nets + Jane Selector & Handoff Protocol

### 2.1 Architecture: Small Specialists, Not One Monolith
Every dynamic skill is a small, independently carded, version-pinned **ABI v1 skill policy** (~50k–120k params, float32 weights, < 100 µs per 240 Hz tick, single-threaded BLAS or compiled Rust) registered in `docs/reference/factory/REGISTRY.json`:

| Skill ID | Role | Activation Trigger / Precondition | Exit / Handoff Condition | Current Status (`LAB_ARM_PHYSX_960HZ`) |
|---|---|---|---|---|
| `park-hold` | Safe static hold / neutral posture | Idle, no moving target, post-episode | Ball release / motion detected | Ready (`hold@1`) |
| `r1-stop` | Tabletop rolling-ball intercept & 1 s hold | Ball on table (`z ≈ r_ball`), horizontal motion toward band | Ball stopped (`|v| < 0.02 m/s` for 1 s) or exited workspace | Compiled ready (`trap@0.4`, `oracle@1`); **learned MLP in flight (A5)** |
| `r2-catch` | Tossed-ball intercept & absorption (gripper/cup) | Airborne ball (`z > 0.06 m`), downward/incoming arc into reach | Ball captured & settled in gripper/cup, or missed | Planned next after R1/R4 |
| `r4-hit` | Single bat-to-target paddle strike | Airborne ball approaching strike plane, target zone cue set | Post-impact ball moving away (`v_x > 0` after contact) | Planned (M2–M3) |
| `r5-keepup` | Vertical paddle bounce regulation | Ball cycling vertically above paddle | Apex lost / lateral excursion out of keep-up cylinder → handoff to `recover` | Planned |
| `r6a-rally` | Repeated wall-rally return | Ball rebounding from wall into strike zone | Perturbed bad rebound / edge reach → handoff to `recover` | Planned (M3) |
| `recover` | Disturbance recovery & safe recenter | High tracking residual, post-miss, near joint/torque margin, or perturbed rebound | Arm recentered inside safe workspace & velocity damped → handoff back to active skill or `park-hold` | Planned (dedicated specialist) |

### 2.2 How Jane Selects & Hands Off Between Skills
1. **Jane (high-level planner / dispatcher, low rate ~5–20 Hz or event-driven):**
   - Reads the factory registry (`REGISTRY.json` + model card applicability metadata: embodiment, engine, workspace bounds, speed band, precondition predicate).
   - Selects the active skill ID (and optional target cue vector `obs[O_CUE..O_CUE+N_CUE]` in ABI v1, already allocated as 8 floats in `jl-dyn-abi`!).
   - Never runs neural-net weights inside the slow LLM loop: Jane writes a **skill-switch intent** `(next_skill_id, cue[8], blend_ms)` into the 240 Hz reflex host.
2. **240 Hz Reflex Multiplexer (`SkillMux`, ABI v1 compliant, runs inside the lab hook):**
   - Holds preloaded, zero-allocation instances of the episode's selected skill policies (switching never imports Python, loads weights, or allocates on the hot path).
   - **Bumpless handoff (controls layer, D103):**
     - On a switch `skill_A → skill_B` at tick `t_sw`:
       1. Calls `skill_B.warm_start(obs, q_cmd_prev, dq_cmd_prev)` so `skill_B`'s internal low-pass filter and tracker ring buffer inherit the live state (zero history reset blank-out!).
       2. Applies a short cosine/minimum-jerk cross-fade (`blend_ms = 30–60 ms`, default 40 ms = 10 ticks at 240 Hz) on `q_cmd`: `q_out = (1 - α(t)) * q_A + α(t) * q_B`, subject to the controls-layer joint-velocity/acceleration/torque bounds so a switch never induces a step discontinuity or torque spike.
     - Enforces a minimum dwell hysteresis (e.g., 80–120 ms, overridable only by `recover`) to prevent chattering between two skills on noisy tracker readings.
   - **Shared tracker buffer:** the 240 Hz ring buffer of delivered nominal tracker samples lives in the multiplexer and is passed into every skill, so an incoming skill sees the full last 0.3 s of ball trajectory on tick 0 of the handoff.

### 2.3 Mandatory Handoff Test Suite (Gates Before Any Multi-Skill Claim)
Every skill pair `(A → B)` admitted to the factory library must pass **four audited handoff tests in `lab-l13` PhysX 960 Hz** (same contact/force/range/missed-tick judge rules, zero waivers):
1. **T-H1 — Bumpless Continuity Test (kinematic & torque smoothness):**
   - Trigger mid-motion switch `A → B` across 30 random states (high velocity, near table, near reach edge).
   - **Pass criteria:** 0 joint-range violations, 0 arm-table strikes, 0 self-contacts, peak joint torque jump Δτ ≤ 4 N·m across the switch window, peak J1–J3 ≤ 28 N·m / J4–J6 ≤ 7 N·m, tick latency p99 < 1.0 ms (0% missed ticks).
2. **T-H2 — Tracker Continuity & Latency Test:**
   - Verify `skill_B` produces a valid non-park action within ≤ 2 ticks (8.3 ms) of handoff using the shared tracker ring buffer (no 0.3 s cold-start blind window).
3. **T-H3 — Functional Multi-Skill Chain (e.g., `r4-hit / r6a-rally → recover → r6a-rally` and `park-hold → r1-stop → park-hold`):**
   - Inject an intentional disturbance (perturbed wall rebound or late-detected ball) requiring Jane/Mux to switch from nominal skill to `recover` and back.
   - **Pass criteria:** chain success rate beats single-skill-without-handoff on the perturbed suite by a statistically meaningful margin (paired seeds, 24+ episodes in PhysX 960 Hz), with 0 safety-rule violations and clean visual audit frames around every switch instant.
4. **T-H4 — Anti-Chatter / Noisy-Trigger Stability Test:**
   - Feed borderline trigger cues with tracker noise/dropouts (`P-4` nominal + 2× dropout stress).
   - **Pass criteria:** ≤ 2 switches per second, zero oscillation-induced force/strike faults, deterministic clean-worktree replay.

### 2.4 Registry & Card Extensions
- Extend `docs/reference/factory/registry.schema.json` with a `handoff` object per skill (`preconditions`, `exit_conditions`, `warm_start_supported`, `blend_ms_default`, `verified_handoff_pairs[]`) and add a `handoffs/` test-report directory under `docs/reference/factory/` once T-H1..T-H4 run in PhysX 960 Hz.
