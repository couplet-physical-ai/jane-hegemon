# Model card: R1 rolling-ball stop, learned MLPs on the lab arm (MuJoCo + PhysX 960 Hz)

**Two evidence classes — never mixed:**
- **`LAB_ARM_PHYSX_960HZ`:** [`mlp-bc-oracle-s0-a5`](nets/mlp-bc-oracle-s0-a5.md) (`mlp-bcA@a5`, Action A5) — first learned net carded, audited, reproduced, and filmed on the real lab arm in PhysX 960 Hz (`lab-l13` `9ddb6bf`, T1350). **It scores below compiled `rust:trap@0.4` overall** (`0.3688` worse-of-two headline / `0.3833` clean vs `0.4875`) and is `preliminary` / not eligible.
- **`LAB_ARM_MUJOCO`:** `r1-arm-stop/learned-r1l13-s0`, `-s1`, `-s2` — lab arm MJCF in MuJoCo (second engine), awaiting PhysX transfer and evaluation.
<!-- nets:per-net-cards begin (tools/build_nets.py) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`mlp-bc-oracle-s0-a5`](nets/mlp-bc-oracle-s0-a5.md): `LAB_ARM_PHYSX_960HZ`, preliminary (first learned net in PhysX 960 Hz; below `rust:trap@0.4` overall)
- [`r1l13-s0`](nets/r1l13-s0.md): `LAB_ARM_MUJOCO`, awaiting-physx
- [`r1l13-s1`](nets/r1l13-s1.md): `LAB_ARM_MUJOCO`, awaiting-physx
- [`r1l13-s2`](nets/r1l13-s2.md): `LAB_ARM_MUJOCO`, awaiting-physx

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md)
<!-- nets:per-net-cards end -->

## 1. Purpose and skill
This is the same skill as the compiled stop: bring a mounted blocker into a rolling ball's path and hold the ball at
rest in the band for 1 s within 4 s. The L13 band is x 0.20-0.40 m, |y| ≤ 0.14 m. It sits at least 6.1 cm inside the
arm's measured level workspace (0.485 m from the base; `research/L13/dynamics/arm-stop-L13.md` 1-2). The policy
sees only a noisy, delayed tracker and the arm state. The scripted expert it imitated is privileged: it reads the
launcher state.

## 2. Embodiment and physics engine
- The lab's 6-joint arm MJCF as `dyn/demo/scene.py` lifts it: recorded position servos kp 40/65/65/25/12/12 N m/rad
  and gravity compensation.
- The stand-in foam blocker (24 x 100 x 40 mm) is **mounted on the hand** (hardware variant H2) as the tool.
- MuJoCo on CPU at 2 kHz, 40 physics sub-steps per 50 Hz decision. Contacts use sim-fidelity.md's values.
- The tracker is 200 Hz with 20 ms delay, 2 mm noise and 1 % drops (P-4 nominal).
- Judge: 69 N peak blocker-table press, a 50 ms ball-force rule, link strike and self-contact failures, and the joint
  reference ranges. All of these are judged, never enforced (D103).

## 3. Architecture and compute
| item | value |
|---|---|
| network | MLP **136 → 256 → 256 → 2**, tanh after each hidden layer, linear outputs (`dyntrain/ppo.py` ActorCritic, pi head) |
| policy parameters | **101,378** (layer 1: 34,816 + 256, layer 2: 65,536 + 256, output: 512 + 2) |
| file | 202,501 parameters in total, including an unused value head (101,121) and log_std (2); float32 weights; float64 observation normalizer (std floor 0.01, clip ±10) |
| weights sha256 | s0 `ae46f63438c12993d6a9e649ce0cfa017d14773ad133043c032e11fdbd4a620f`<br>s1 `8693bf1725dfdddc6e26853ca479e9fa47881ef251300178c520949a5ecba111`<br>s2 `61519ff1eb322a98b1646e7db78f984a437758a29e7fa1f8f1ed9e898cd9d664` |
| checkpoints | `dyn/ckpt/actuator-1/t9/ec386e8/train/runs/r1l13-s{0,1,2}/policy.pt` |
| training | dyn `ec386e8`: BC plus 6 DAgger rounds from the scripted expert (716,800 labelled states by the last round), then 20 min of ES (16 antithetic pairs x 8 envs, sigma 0.005, Adam lr 0.001) on CPU, 256 envs, actuator-1. ES wall time 1,255 / 1,329 / 1,263 s |
| decision rate | 50 Hz (one forward pass per 20 ms) |
| per-decision cost | factory bench (normalization plus forward, numpy float64, 1 thread, aarch64 workstation): p50 27.5-27.6 us, p99 38-40 us. No in-loop timing on disk for these checkpoints |

## 4. Inputs, outputs and action interface
- **Inputs (136):**
  - Tracker history: 24 samples x (x, y, z, age, delivered flag).
  - Blocker position (3) and velocity (3).
  - Previous action (2) and one scalar.
  - A least-squares ball estimate over 0.3 s (7).
  - Source: `dyntrain/task.py` obs_dim.
- **Outputs (2):** the blocker target offset from home in the table plane, low-passed.
- **Action interface (controls layer):**
  - Levenberg-Marquardt IK (`DYN_ARM_IK=lm`, `WE=10`, `WZ=5` height weight), with targets ramped over the decision.
  - The results go to the recorded position servos. Tool lift is 0.02 m.

## 5. Audited performance
Exact-mode card, 384 attempts per row, eval stream 90,000 + seed (`card_exact_384.json`):

| seed | learned 0 ms / 20 ms | scripted expert (exact) 0 / 20 ms | learned − expert | do-nothing 0 / 20 ms | presses > 69 N (learned / expert, 0 ms) | link strikes / self-contact | joints inside |
|---|---|---|---|---|---|---|---|
| s0 | **0.568 / 0.570** | 0.586 / 0.583 | −0.018 / −0.013 | 0.000 / 0.003 | 4.2 % / 14.0 % | 0 / 0 | every attempt |
| s1 | **0.487 / 0.500** | 0.573 / 0.570 | −0.086 / −0.070 | 0.000 / 0.003 | 4.2 % / 13.3 % | 0 / **1** | every attempt |
| s2 | **0.516 / 0.570** | 0.555 / 0.596 | −0.039 / −0.026 | 0.000 / 0.000 | 11.4 % / 12.1 % | 0 / 0 | every attempt |

- **Contact audit** (`tools/arm_audit.py`, every body pair, every 2 ms, 128 attempts per seed): no no-contact pair
  crossed > 1 mm. The deepest enabled-pair penetration was 0.3 mm (ball against blocker). The blocker was at most
  0.22 mm into the table. Arm links on the table or floor: 0.0 mm.
- **Self-contact (s1):** one attempt per latency (of about 400) drove the blocker 4.2 mm into the arm's base link. That
  attempt failed.
- **Frames:** `dyn/ckpt/actuator-1/t9/ec386e8/train/runs/r1l13-s{0,1,2}/aud_trained/frames_trained.png`. Three
  successes and two failures per seed were looked at by jh-l13-dyn-train9.
- **Clean re-run:** workstation clean worktree of `ec386e8`. Every judged field of the learned rows was equal at both
  latencies on all three seeds.

## 6. Known limits and failure modes
- **Below the scripted expert on 3 of 3 seeds.** s0 is inside noise; s1 and s2 trail by 0.03-0.09. It is not a
  learned win.
- **Engine.** MuJoCo only. There is no PhysX card and no lab-hook export of these checkpoints.
- **Tool.** The blocker is a mounted stand-in tool, not the lab's closed gripper. The PhysX reflex cell uses the
  gripper.
- **Failure modes:**
  - The ball reaches the blocker but is not at rest 1 s before the 4 s clock ends.
  - Blocker placement at the band's ends.
  - Travel-phase presses above 69 N at the far reach.
- **The do-nothing policy is not exactly zero** (up to 0.003): slow balls can come to rest in the band by themselves.
- **Latency.** The 0 and 20 ms rows are close, because the slow pace leaves time to park and wait.

## 7. Reproduction
From `research/L13/dynamics/arm-stop-L13.md` 4:
```
cd scratch/jh-l13-dyn/train9/wt-ec386e8/train && env DYN_R1_BAND=l13 DYN_TOOL_CLEAR=0.005 DYN_TOOL_LIFT=0.02 \
  DYN_TOOL_FORCE_JUDGE=69 DYN_TOOL_TABLE_FAILS=0 DYN_TOOL_FORCE_PEN=0.002 DYN_ARM_IK=lm DYN_ARM_IK_WE=10 \
  DYN_ARM_REF=ramp DYN_ARM_IK_WZ=5 DYN_EXPERT_EXACT=1 DYN_POLICY_EXACT=1 \
  timeout 3600 python tools/eval_policy.py <copy of runs/r1l13-sS> --backend arm --labels trained --latencies 0,0.02 --n 128 --attempts 384
```
Card md5 on actuator-1: `b40eb077` / `f804cd46` / `4a50ff82`.

## 8. Next step (not done)
1. Export one seed through the runtime ABI v1 into the lab-server hook.
2. Card it in PhysX 960 Hz on `lab-l13` `9ddb6bf` with the gripper tool.
3. Run handoff tests against `rust:trap@0.4` on the same seeds.

## Provenance
- `card_exact_384.json` sha256: s0 / s1 / s2 in `factory/SOURCES.md`.
- `manifest.json` (training config, DAgger rounds): `factory/SOURCES.md`.
- Doc: `research/L13/dynamics/arm-stop-L13.md` and `training-loop.md` 7.15.1.
