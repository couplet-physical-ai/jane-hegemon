# Model card: `r2arm2-catch-s0`

r2arm2-catch-s0 (learned cup catch on the lab arm, seed 0)

**Evidence class: `LAB_ARM_MUJOCO`.** The lab arm's model in MuJoCo (the second engine). Not a PhysX result; never caption it as PhysX 960 Hz.

Registry id `r2-arm-cup-catch/learned-r2arm2-catch-s0` · skill `r2-arm-cup-catch` · row class `learned_net` · claim status **preliminary** · registry status `carded_mujoco_weak` · eligible no · debug only no · in Jane's library no

Skill overview: [cards/r2-arm-cup-catch.md](../r2-arm-cup-catch.md) · registry: [REGISTRY.md](../../REGISTRY.md) · pipeline: [PIPELINE.md](../../PIPELINE.md)

## 1. Skill and evidence class
- **Skill:** `r2-arm-cup-catch`. Move a cup under a tossed ball, give way on impact, keep the ball in the cup until it is still for 1 s.
- **Evidence class:** `LAB_ARM_MUJOCO`. The lab arm's model in MuJoCo (the second engine). Not a PhysX result; never caption it as PhysX 960 Hz.
- **Claim status:** preliminary. carded in MuJoCo but too weak to deploy (credit 0.23-0.30); trained under the old excludes and re-carded, not retrained, in the Amendment 17 self-collision world
- **Why not eligible:** credit 0.23-0.30: above the (weak) scripted expert, far from a usable catch; trained under the old excludes, re-carded (not retrained) with self-collision on; no PhysX card

## 2. Engine, embodiment and stage
- **Engine:** `mujoco` (mujoco), physics 2,000 Hz; decision rate 50 Hz.
- **Embodiment:** `lab-arm-6dof-r2cup-bracket`: lab-arm-6dof MJCF with the trainer's R2 cup on a 90 deg hand bracket.
- **Stage / world:** dyntrain/armr2env.py: lab arm MJCF with the trainer's R2 cup on a 90 deg hand bracket; MuJoCo CPU 2 kHz, 50 Hz decisions, nominal tracker

## 3. Architecture and exact parameter count
- **Architecture:** MLP 137 -> 256 -> 256 -> 3, fully connected (dyntrain/ppo.py ActorCritic pi head)
- **Policy parameters (exact):** **101,891** = (137 x 256 + 256) + (256 x 256 + 256) + (256 x 3 + 3) = 35,328 + 65,792 + 771
- **File parameters:** 203,271 (includes the value head 101,377, unused at run time, and log_std)
- **Activations:** tanh hidden, linear output; weights float32; observation normalizer: running mean/var (137-dim, float64), std floor 0.01, clip +-10

## 4. Inputs, outputs and action interface
- **Inputs:** 137 = tracker history 24 x 5 + cup position 3 + cup velocity 3 + previous action 3 + 1 + LS ball estimate 7 (dyntrain/task.py obs_dim)
- **Outputs:** 3 = cup target offset from home in x / y / z (low-pass), LM IK to the recorded position servos
- **Action interface (controls layer):** LM IK (cup axis vertical) to ramped joint targets for the recorded position servos; torque ceilings reported, not enforced (D103)

## 5. Teacher
privileged scripted expert (reads the launcher / true ball state that the student never sees); the student observes only the noisy, delayed nominal tracker and its own state (DAgger labels at the student's visited states) Teacher: the scripted cup-catch expert, weak on this arm (0.15-0.20: the stock servos track the cup target 20-50 mm late). ES reward: catch credit.

## 6. Recipe and exact train command
- **Algorithm:** ES warm-started from runs/r2arm-catch-s0 (DAgger + 12 min ES), +40 min ES
- **Code commit:** not recorded on disk
- **Command provenance:** argv rebuilt exactly from the run's manifest.json `es` block (train_ppo.py's argparse namespace); env switches are not recorded in manifest.json (R2 arm switches: training-loop.md 7.10.2 / 7.10.2b)
- **Doc:** /data/jane-hegemon/research/L13/dynamics/training-loop.md 7.10.2 / 7.10.2b

```
cd <dyn worktree at the training commit (not recorded in the run dir)>/train && timeout 7200 python train_ppo.py --family r2-catch --pace slow --minutes 40.0 --n 256 --threads 2 --dr 0.0 --seed 0 --device cpu --T 64 --eval_attempts 1280 --name r2arm2-catch-s0 --eval_n 256 --hidden 256,256 --backend arm --bc_steps 0 --bc_epochs 10 --dagger_rounds 4 --log_std0 -1.0 --algo es --es_P 16 --es_R 8 --es_sigma 0.005 --es_lr 0.001 --epochs 5 --lr 0.0003 --critic_warmup 0 --minibatches 4 --history 24 --est_window 0.3 --act_delay 0,0.02 --eval_latencies 0,0.02 --init_from runs/r2arm-catch-s0
```

## 7. Data, samples and wall clock
- **Labelled teacher states (DAgger, cumulative):** not recorded on disk. Source: none of its own: ES warm-started from runs/r2arm-catch-s0 (--init_from, --bc_steps 0)
- **Recorded training wall clock:** 2411.9 s. Source: ES 2411.9 s (manifest.json es_wall_s); DAgger / BC wall time not recorded, so this is a lower bound

## 8. Checkpoint and weights sha256
- **Path:** `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/r2arm2-catch-s0/policy.pt`
- **sha256:** `31555c869c2cf9c533afc9ae4db1a25e077a5105b4e38468730672ad28700256` (820,969 bytes)

## 9. Judge card numbers
Learned 0 ms / 20 ms: **0.2328 / 0.2344**; teacher (scripted / hand-written expert) on the same streams: 0.1594 / 0.1781. Original training eval (1,280 attempts, latency U[0, 20] ms): learned 0.2273 vs expert 0.175.

**amendment17_selfcol_640**: `/data/jane-hegemon/dyn/ckpt/actuator-1/a17-r2arm2-catch-s0/eval_a17.json` (sha256 `7ccb1644a17c1a79392da5afd5f792dec824ec2c1173b5761af51c020e8f8709`)

| quantity | value |
|---|---|
| 0ms / trained | 0.2328 |
| 0ms / expert | 0.1594 |
| 0ms / zero | 0.0078 |
| 20ms / trained | 0.2344 |
| 20ms / expert | 0.1781 |
| 20ms / zero | 0.0047 |
| attempts_per_row | 640 |

**original_1280**: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/r2arm2-catch-s0/eval.json` (sha256 `e1e9ba1ce1b5fd7f24b196e6fc3fa5e1ba4dc27a994e722232927f3b15b7db68`)

| quantity | value |
|---|---|
| trained | 0.2273 |
| zero | 0.007 |
| expert | 0.175 |
| warm_start | 0.1852 |

## 10. Audit, frames and clean re-run
| check | status | detail / source |
|---|---|---|
| contact and force audit | **pass** | BOARD.md 07:19Z / 07:39Z Dec 2, actuator-1/audit-r2arm2-catch-s0/audit_trained.json (128 attempts): cup-table, cup-floor, arm-table / floor 0.0 mm, arm self contact 0; joint-range re-judge (BOARD.md 10:23Z): no joint reached its range |
| frames looked at | **pass** | /data/jane-hegemon/dyn/ckpt/actuator-1/audit-r2arm2-catch-s0/frames_trained.png |
| clean re-run | **not on disk** | no clean re-run record for this checkpoint |

## 11. Latency
- p50 0.0276 ms, p99 0.0403 ms (factory bench, numpy float64, 1 thread).

## 12. Known limits and failure modes
- Weak catch (credit 0.23-0.30): above the weak scripted expert, not a usable catch.
- No PhysX card for any cup catch.
- Trained under the old excludes; re-carded with self-collision on, not retrained.

## 13. Handoff and selection metadata
- **Library skill slot:** `r2-catch` (arm-paddle-and-library-plan.md 2.1)
- **Preconditions:** airborne ball (z > 0.06 m) on a downward / incoming arc into reach
- **Exit conditions:** ball captured and settled in the cup, or missed
- **warm_start supported:** no; blend default 40 ms; verified handoff pairs: none
- **Handoff tests T-H1..T-H4 (240 Hz SkillMux, PhysX 960 Hz):** not run (T-H1 bumpless continuity, T-H2 tracker continuity <= 2 ticks, T-H3 functional chain, T-H4 anti-chatter): SkillMux is designed, not built
- **ABI v1 export:** no
- **Jane selector compatible:** yes. selectable by metadata; not eligible: credit 0.23-0.30: above the (weak) scripted expert, far from a usable catch; trained under the old excludes, re-carded (not retrained) with self-collision on; no PhysX card
- **Production selectable** (`nets.select` default): no

## 14. Provenance
- Built by `docs/reference/factory/tools/build_nets.py` from `/data/jane-hegemon/factory/REGISTRY.json` (entry `r2-arm-cup-catch/learned-r2arm2-catch-s0`, written by `tools/build_registry.py`).
- Recipe doc: `/data/jane-hegemon/research/L13/dynamics/training-loop.md 7.10.2 / 7.10.2b`.
- Run manifest: `/data/jane-hegemon/dyn/ckpt/jh-l13-dyn-5/r2arm2-catch-s0/manifest.json`.
- Every cited file with its sha256: [SOURCES.md](../../SOURCES.md).
