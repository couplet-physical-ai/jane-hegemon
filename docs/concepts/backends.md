# Backends: MuJoCo + Isaac via Orb

Decided by the operator, Nov 16, 2026 ([D24](../decisions/index.md#d24-two-sim-backends-mujoco-for-bulk-isaac-for-cameras-orb-as-the-single-source)).
Status: **routing is live for lineage 3+** ([D33](../decisions/index.md#d33-l2-off-cells-of-the-gated-conditions-run-on-mujoco-lanes-lineage-3-nov-17),
exam key `routing`). Lineages 1 and 2 run every cell on Isaac.

## The policy

| work | backend | why |
|---|---|---|
| state-based shifts (the routine perceives with its own depth cameras; no RGB to Jane, Jev or the L1 checkers) | **MuJoCo** | cheap, CPU-parallel, many lanes per box |
| crystallizer rehearsal of reflexes that read proprio, planner or state | **MuJoCo** | the bulk of a night's practice runs |
| scenario learnability proofs, variant calibration searches, screen tiers | **MuJoCo** | throughput, not pixels |
| physics-only interference: nudges, friction and mass, actuation drops, proprio noise and drift, L2 latency and outages | **MuJoCo** | world-side and sensor-side, no camera |
| domain randomization and data volume | **MuJoCo** | |
| anything Jane, Jev or L1 checkers see through cameras: the Jev monitor, the hand checker, camera interference (smudge, dropout, glare, flicker) | **Isaac** | RTX rendering |
| final dev and guard confirmation of camera-dependent cells; the held-out final wherever cameras matter | **Isaac** | the last mile |

A task that always needs cameras just uses Isaac, but MuJoCo is never dropped as an option: every scenario
declares the backends it can run on and the signals it needs, and the stage compiler routes it.

```toml
# stage/scenarios/*.toml (and the compiled exam)
backends = ["mujoco", "isaac"]
needs = ["depth", "proprio", "state"]    # rgb -> isaac only
```

Routing rule (`stage/routing.py` over `sim/mujoco/routing.py`): a cell whose scenario needs `rgb`, or whose arm
turns L2 on (Jev monitor, Jane looking at frames), runs on Isaac. Everything else runs on MuJoCo once its
condition has passed the parity gate, for lineage cells the Jane-stack gate too; until then it runs on Isaac. See
[Routing in lineage 3+](#routing-in-lineage-3) for what is live.

## One source: Orb

The lab (bench, sample dish, ceramic ball, alumina boat), the robots (OpenYAM arms from the `anvil-openyam`
library, generated from yam-model twin v2 by `urdf2orb`) and the scenario props are authored once in OrbLang
(`orb/lab-p4a/`) and compiled to MJCF for MuJoCo and USD for Isaac (`orb apply --seam mujoco|usd`). Reused
work: `couplet-physical-ai/orb` (MuJoCo export, PR #33 `986cc67`), `openyam-bench/orb` (`b4a69ea`), the
physical-ai-lab twin assets, Orb Cloud `anvil-openyam` r7 and the bench orbs r5.

Lineage 1's Isaac exam is frozen on the current lab tree; the Orb-generated USD replaces it only after a
geometry and mass parity check, at a lineage boundary.

**No limits in any robot model** (URDF, MJCF, USD, OrbLang): no joint, velocity or effort limits, no clamps, no
workspace bounds. Vendor ranges stay as unenforced reference data. Safety limits live in the controls layer.

## The MuJoCo backend

`sim/mujoco/` implements `openyam_bench`'s server `Backend` contract (the same seam the Isaac and real-robot
backends use), so the robot's routine (`robots/lab_autonomy`) runs unchanged: read joints, write per-tick
targets exactly as given, props through the `world_*` calls, depth from MuJoCo's renderer for the routine's own
perception. **No RGB frames are produced on MuJoCo for Jane, Jev or the checkers**: a decision that needs vision
belongs to an Isaac shift. Physics follows the settings that worked in the Eden sim2sim study (dt 1/480,
implicitfast, Newton, gravity compensation, stiff pads), with rolling friction modelled, since that is where the
strict region differed.

## Cross-sim fairness: the parity gate

Per task and condition, the scripted teacher runs on both backends on the same seeds (the parity range
962000-962999, never held-out). `sim/parity/GATE.md` pre-registers the rule: a condition passes when paired
agreement is at least 85 % and the success difference is at most 0.10 over at least 20 seeds. Prior evidence:
Eden to MuJoCo P4a open-loop replay put the ball in the boat 64/64; the strict region differed because of rolling
friction.

- Gates and score comparisons happen **only within one backend and one exam digest**. The backend is part of the
  exam digest and of every cell id (`P4a/<cond>/<profile>@<backend>`).
- The MuJoCo-to-Isaac gap is reported per condition (`sim/parity/results/*.json`), and the exam diagnostics flag
  cells where the backends disagree (`backend-disagreement`).
- **Jane's stack, L2 off** (Nov 17, `sim/parity/jane/RESULTS.md`): lineage 1's 66 gen-0 dev-off cells, each the
  routine plus the floor hook plus L1 library r2 plus the profile's faults, re-run on MuJoCo from their own specs.
  - All 66 valid, with no adapter. Pooled agreement with Isaac is 0.955. The 3 discordant cells are all
    MuJoCo-only successes in `v2:pose_far` and `v2:cart_parked_badly`, so keep those two on Isaac for now.
  - Jev is not called with L2 off. Without RGB, the supervisor's frames are empty, so the L1 hand checker abstains
    and the hard profile's camera faults have nothing to act on. Frame-reading judges and camera faults stay
    Isaac-only.
  - **Gate at n = 20** (`sim/parity/jane/GATE-n20.md`, parity seeds 962000-962019, reg and hard): 8 of 9 conditions
    pass (nominal, v1:different_ball, v1:friction_low, v1:distractors_near, v1:nudge_boat, v2:stall_short,
    v2:stall_long, v2:missing_object); v1:pose_far fails (6 MuJoCo-only successes in 40). On MuJoCo, hard has the
    same outcome as reg in 180/180 pairs, so it measures outcome parity, not the profile's camera faults.

## Routing in lineage 3+

Turned on by one key in the lineage's exam file (absent = every cell on Isaac):

```json
"routing": {"stack": "jane", "mujoco": "gate", "scene_sha256": "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"}
```

| cells | backend |
|---|---|
| L2 off, conditions nominal, v1:different_ball, v1:friction_low, v1:distractors_near, v1:nudge_boat, v2:stall_short, v2:stall_long, v2:missing_object (reg and hard): dev-off, guard, held-out, the night's rehearsals | **MuJoCo** |
| every L2-on cell (day shifts, dev-on) | Isaac |
| v1:pose_far (failed the Jane-stack gate), v2:pose_far, v2:cart_parked_badly (MuJoCo-only successes in the probe) | Isaac |
| the RGB conditions (camera noise, dropout, light change and flicker) and the conditions without a Jane-stack gate | Isaac |

- **A pure function of (real scenario, L2).** Both arms of every comparison run each cell on the same backend, held-out
  cells route by the real scenario behind their token, and the route never reads the library, harness or candidate.
- **One job, two parts.** `stage/lanes.py` `run_job` runs the Isaac part (GPU boxes, campaign `jh-l1`) and the MuJoCo
  part (CPU boxes, campaign `jh-mj`, `stage/mjlanes.py`) at once; rows come back in cell order with `backend` on every
  row and shift event.
- **Boxes.** `FLEET_DIR/mj-autoscale.json` (`{"campaign": "jh-mj", "lanes": 16, "hours": 4, "max_usd": N,
  "max_usd_total": M}`) lets the runner `fleet up --class cpu` when MuJoCo cells wait. Without it, the runner only
  logs the command. `scripts/fleet-tick.sh` idle-sweeps `jh-mj` even while a lineage runs.
- **The night's frames** come from the day's Isaac shifts. Rehearsals answer Jane with outcomes only, so moving them to
  MuJoCo changes no frame she sees.

Caveats:

- **No RGB, so the hand checker abstains.** The L1 hand checker reads frames. On a routed cell it never votes, so the
  cell measures Jane's library without its frame judge (on Isaac it cast 20 false PAUSE votes in 360 cells).
  The same abstention makes every library "unsure" of every monitor question there (33.9 of 34.0 per shift for six
  libraries alike, D43), so MuJoCo rows carry no would-defer count (`l1_unsure`) and the night's defer gate reads
  the Isaac shifts only.
- **Hard = reg on MuJoCo.** The hard profile's camera faults have nothing to act on (180/180 pairs had the same outcome
  in the gate). A hard cell on MuJoCo measures the layout, not the camera faults.
- **Strict = success on MuJoCo.** In every gated condition no station disturbance past 3 mm registers on MuJoCo
  (Isaac's strict runs 0.05-0.10 below its success), so the strict secondary gate has little to catch on routed cells.
- **Compare only within one exam digest.** With the key, the exam digest also covers the router, the gate verdicts,
  the MuJoCo world code and the scene sha. A lineage-3 score is never compared with lineage 2's.

Smoke (Nov 17, `/data/jane-hegemon/runs/smoke-mj-route`): 16 dev cells of the lineage-2 exam (nominal and v2:stall_short,
reg and hard, 4 reps, seeds 960000-960823) with the lineage-2 seed library (r1, `ca293f89`) and seed harness, L2 off,
through `stage.round.run_cells` with the key. All 16 routed to MuJoCo. The runner brought up one CPU box through
`mj-autoscale.json` and prepared it in 22 s. 16 lanes ran every cell in one attempt (wall 52-119 s), all on scene
`4ef1f048297e`. The box was terminated afterwards. Compute about [cost], including one unreachable us-east-1 box, which
is fixed in 0c0e7f3.

| condition / profile | MuJoCo smoke success, strict (n = 4) | Isaac, same cells, lineage-2 g0 dev-off, both nights (n = 8) | gate n = 20: MuJoCo / Isaac success | gate agreement |
|---|---|---|---|---|
| nominal / reg | 4/4, 4/4 | 8/8, 8/8 | 0.90 / 0.90 | 1.00 |
| nominal / hard | 4/4, 4/4 | 8/8, 6/8 | 0.90 / 0.95 | 0.95 |
| v2:stall_short / reg | 4/4, 4/4 | 8/8, 6/8 | 0.90 / 0.95 | 0.95 |
| v2:stall_short / hard | 4/4, 4/4 | 8/8, 8/8 | 0.90 / 0.90 | 1.00 |

Success agrees with Isaac on 16 of 16 cells, as the gate predicts (0.975 for both conditions). Strict differs on 2
cells (960020, 960800), where Isaac succeeded non-strictly on both nights. That is the gate's pattern: MuJoCo strict
equals success in every gated condition, while Isaac's strict runs 0.05-0.10 lower.

## The Veil

Jane must not be able to tell the backends apart: the same work-order and clock mapping on both, and no MuJoCo,
MJCF, OrbLang, Isaac, PhysX or Omniverse strings anywhere Jane-facing (all are on `veil/vocabulary.txt`). MuJoCo
shifts that Jane realtime takes part in give it plausible sensors only (joints, gripper, the robot's own state
and failure text); never fake camera frames. If a decision needs vision, that shift belongs on Isaac.

## Fleet

MuJoCo lanes run on dedicated CPU spot boxes (c7i/c8g/c7a) launched through `python -m fleet`, many lanes per
box. **Never on devbox** beyond tiny capped probes (4 cores, 8 GB; see AGENTS.md). GPU boxes keep the Isaac lanes.
