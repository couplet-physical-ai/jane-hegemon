# Neural Net Factory pipeline (FACTORY v1)

How a new dynamic skill becomes a carded, registered, selectable net. One loop, the same for every skill:

```
teacher (privileged oracle / reward)
   -> BC / DAgger / RL (ES or PPO fine-tune)          MuJoCo twin of the lab arm, train seed stream only
   -> contact & force audit + frames + clean re-run   MuJoCo card, then the PhysX 960 Hz card on lab-l13
   -> card                                            cards/nets/<net-id>.md
   -> registry                                        REGISTRY.json (schema registry.schema.json)
   -> Jane selects & hands off                        nets/select.py -> 240 Hz SkillMux, T-H1..T-H4
```

One command drives it: `python3 -m nets.train_skill` (scaffold, validate, dry-run, register, smoke). It never touches a
box; `--dry-run` prints the exact commands for each stage below.

## Rules that every stage obeys

1. **The real-arm rule.** The reported and filmed truth is the lab's 6-joint arm in the lab server's PhysX world at
   960 Hz: lab line `lab-l13` @ `9ddb6bf`, task package T1350 (evidence class `LAB_ARM_PHYSX_960HZ`). The lab arm's
   model in MuJoCo (`LAB_ARM_MUJOCO`) is the training twin and a second engine; its numbers are never captioned as
   PhysX. The stand-in 3-axis stage (`STANDIN_3AXIS_STAGE`) is **internal debug only, retired as a reported / filmed
   surface per the Dec 3 ruling** (the operator, 04:45Z): every such net is `debug_only: true`, its card carries the
   stand-in banner, and `nets.select` refuses it unless `--allow-debug` is passed.
2. **D103: no limits in the simulator, the robot model or the server.** No joint, velocity or effort limits, clamps,
   workspace bounds, rate limits or e-stop latches in the URDF / MJCF / USD, the PhysX or MuJoCo world, or the lab
   server. Every bound (joint-range margin, torque preview, travel clip, clearance) lives in the **controls layer**
   (the reflex / policy wrapper) and is also judged independently by the judge on every tick. `--validate` rejects a
   spec with anything in `model_limits`, `sim_limits` or `server_limits`, or a limit-like key outside
   `controls_layer` / `judge`. Recorded vendor ranges stay as unenforced reference data.
3. **Prereg Amendment 26: never tune on gate seeds.** Training, dev and eval streams are disjoint from the gate
   episodes and from the report-only held-out stream. The T1350 gate (980000-980087) and fresh generalization
   (982000-982087) streams are always protected, whatever a spec says. Gate seeds are judged once, at the end.
4. **Runtime ABI v1.** A lab-arm skill runs inside the lab-server hook at 240 Hz through ABI v1: obs[136] f64 (time,
   q / dq / tau for 6 joints, gripper, wrist F/T, cue[8], up to 16 tracker samples) to cmd[20] f64 (q, dq, tau_ff for 6
   joints, gripper q / tau) into the unchanged MIT servo law; status 0 new, 1 hold, < 0 error; a missed tick holds the
   last command (`research/L13/dynamics/runtime.md`, P-3). Learned students decide at 50 Hz and are exported to this
   ABI before their PhysX card; compiled reflexes are built against it.

## Stage 1: teacher

The student imitates or optimises against something better informed than itself:

- **Privileged oracle / scripted expert.** Reads the exact ball state (launcher state, true trajectory, exact rolling
  deceleration) that the student never sees, and plans over the same FK / IK / inverse-dynamics stack as the compiled
  reflexes (`jl-dyn-reflexes`). Examples: the scripted rolling-ball stop expert behind `r1l13-s*`, the cup-catch and
  paddle experts, `rust:oracle@1` as the PhysX reference line.
- **Reward.** For the ES / PPO stage: task credit plus judged costs (for `r1l13`: the 69 N force judge in the reward,
  `DYN_TOOL_FORCE_PEN=0.002` per N). The reward never encodes a limit; limits stay in the controls layer (D103).
- **Audit the world and the teacher before training.** Run the teacher, do-nothing and random policies plus forced
  dives into table, floor and wall on the dev stream; every forced contact must engage and fail. Skills whose
  teacher is weak on the embodiment (the arm cup catch: 0.15-0.20) are flagged before any learned-beats-expert line.

## Stage 2: BC / DAgger / RL

- **BC warm start** from teacher rollouts (`--bc_steps`), then **DAgger rounds** (`--dagger_rounds`): the student
  drives, the teacher labels the visited states, the union is refit. Student observations are only the nominal noisy,
  delayed public tracker plus its own state, with action latency drawn U[0, 20] ms.
- **Optional ES / PPO fine-tune** from the warm start (`--algo es`: antithetic pairs, rank-normalised, Adam). Keep the
  warm start when ES lowers the card (paddle mid / fast: the shipped weights are `warm_start.pt`).
- **Student budget:** a small MLP, two hidden layers of 256 tanh units, linear outputs, about 86k-107k parameters
  (the carded nets), float32 weights, float64 observation normaliser, tens of microseconds per forward pass.
- Command (the r1l13 recipe, verbatim in `cards/nets/r1l13-s0.md`):
  `train_ppo.py --family r1-trap --algo es --backend arm --n 256 --hidden 256,256 --bc_steps 102400
  --dagger_rounds 6 --minutes 20 --history 24 --est_window 0.3 --act_delay 0,0.02 ...`

## Stage 3: contact & force audit + frames + clean re-run

All three are required before a card counts (the `audit / frames / clean re-run` columns of `REGISTRY.md`):

1. **Card** in exact mode (`DYN_POLICY_EXACT=1 DYN_EXPERT_EXACT=1`), learned, teacher and do-nothing rows on the same
   eval stream, at 0 and 20 ms (and 10 ms nominal on the PhysX cell). Every attempt counted.
2. **Contact and force audit**: every body pair, enabled or not, every physics step (`tools/arm_audit.py --lib`,
   `dyn/audit/contact_audit.py`): no no-contact pair over 1 mm (by-ruling exclusions listed), arm links vs table and
   floor 0.0 mm, joint ranges, strikes, self contact, fingertip and sustained ball force (69 N) judged, never enforced.
3. **Frames looked at**: successes and failures on a sheet, by a person, before the card is reported.
4. **Clean re-run**: a fresh `git worktree` at the training commit reproduces every judged field (byte-identical card
   where the backend is exact).
5. **PhysX 960 Hz card** for a lab-arm skill: export through ABI v1, ship the frozen object to a box
   (`scripts/dyn-boxgate.sh preflight | ship | run | pull`), judge with `python3 -m tasks.kit.dyn.gates verdict` and
   `judge`, run the same contact audit on the saved states, and plate only from the audited `att*.json.gz`.

## Stage 4: card

`cards/nets/<net-id>.md`, one per net, rendered by `nets/cards.py` (the same renderer for the builder and for
`--register`). Sections: skill and evidence class, engine / embodiment / stage, architecture and exact parameter
count, inputs / outputs / action interface, teacher, recipe and exact train command (with its provenance: verbatim from
the doc, rebuilt from the run's `manifest.json`, or reconstructed), data / samples / wall clock, checkpoint path and
weights sha256, judge card numbers with each source file's sha256, audit / frames / clean re-run status, latency,
known limits and failure modes, handoff and selection metadata. Skill overviews (`cards/<skill>.md`) link every net.

## Stage 5: registry

`REGISTRY.json` (schema `factory-registry/2`, `registry.schema.json`) holds one entry per net with a flat `select`
block (`skill_id, embodiment_id, engine, evidence_class, status, claim_status, eligible, production_selectable,
debug_only, rate_hz, latency_ms, score_0ms, score_20ms`). `python3 -m nets.train_skill --register <spec> --result
<result>` appends a new net, renders its card, recomputes the aggregates, re-renders `REGISTRY.md` and refuses an
invalid registry, a duplicate, an "accepted" claim without all three checks passing, or a PhysX claim without a box
verdict. `tools/build_nets.py` rebuilds the 34 audited entries from the factory builder and keeps every registered one.
The test suite `nets/tests/test_factory.py` is the gate on every change.

## Stage 6: Jane selects and hands off

- **Selection.** Jane (planner, about 5-20 Hz or event driven) reads the registry through `nets.select`: filter by
  skill, embodiment, engine, evidence class and status; production use returns only `production_selectable` entries
  and never a debug-only net; rank by the score at the cell's latency, then latency p99 (under half the tick period).
  She writes a skill-switch intent `(next_skill_id, cue[8], blend_ms)` into the 240 Hz reflex host; no net runs in
  the slow loop.
- **240 Hz SkillMux** (designed, not built; `research/L13/dynamics/arm-paddle-and-library-plan.md` 2.2) holds the
  episode's skills preloaded, calls `warm_start(obs, q_cmd_prev, dq_cmd_prev)` on the incoming skill, cross-fades
  `q_cmd` over `blend_ms` (default 40 ms = 10 ticks) inside the controls layer, enforces a minimum dwell, and shares
  one tracker ring buffer so a new skill sees the last 0.3 s on its first tick.
- **Handoff tests in PhysX 960 Hz, before any multi-skill claim:** **T-H1** bumpless continuity (30 mid-motion
  switches; 0 range / strike / self faults, torque jump ≤ 4 N m, tick p99 < 1 ms); **T-H2** tracker continuity (a
  valid action within 2 ticks); **T-H3** functional chain (for example `park-hold -> r1-stop -> park-hold`; paired
  seeds, 24+ episodes, beats single-skill); **T-H4** anti-chatter (≤ 2 switches per second under 2x dropout stress,
  deterministic replay). Each card's `handoff` block records preconditions, exit conditions, `warm_start_supported`,
  `blend_ms_default` and `verified_handoff_pairs` (empty today).

## Where things stand (2026-12-03)

34 nets over 6 skills (see `REGISTRY.md`): 4 compiled lab-arm reflexes (3 PhysX 960 Hz, 1 MuJoCo), 9 learned nets on
the lab arm's model in MuJoCo, 21 debug-only stand-in nets. No learned net has a PhysX 960 Hz card yet: A5 (an
`r1l13` seed through ABI v1 into the lab hook) is in flight and lands through `--register` and the FACT-SHEET hook.
`in_jane_library` is false for every entry; SkillMux and T-H1..T-H4 are not built.

## Commands

```
python3 -m nets.train_skill --list-skills
python3 -m nets.train_skill --scaffold --skill r4-arm-bat --embodiment lab-arm-h1 --engine physx-960 --out <dir>
python3 -m nets.train_skill --validate <dir>/r4-arm-bat/skill_spec.json
python3 -m nets.train_skill --dry-run --spec <dir>/r4-arm-bat/skill_spec.json
python3 -m nets.train_skill --register <spec.json> --result <result.json>
python3 -m nets.train_skill --smoke --out <dir>          # toy end-to-end cycle, deterministic, < 1 s
python3 -m nets.select --skill r1-arm-stop --engine physx-960 --best
PYTHONPATH=. python3 -m unittest discover -s nets/tests
```
