# Backends: MuJoCo + Isaac via Orb

Decided by Felipe, Nov 16, 2026 ([D24](../decisions/index.md#d24-two-sim-backends-mujoco-for-bulk-isaac-for-cameras-orb-as-the-single-source)).
Status: **building** (worker `jh-mujoco`; parity numbers pending). Lineage 1 started on Isaac only; MuJoCo work
moves in through a recorded instrument change at a generation boundary, or from lineage 2.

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

Routing rule (`stage/exam.py`): a cell whose scenario needs `rgb`, or whose arm turns L2 on with a vision
question (Jev monitor, Jane looking at frames), runs on Isaac. Everything else runs on MuJoCo once that
condition has passed the parity gate; until then it runs on Isaac.

## One source: Orb

The lab (bench, sample dish, ceramic ball, alumina boat), the robots (OpenYAM arms from the `anvil-openyam`
library, generated from yam-model twin v2 by `urdf2orb`) and the scenario props are authored once in OrbLang
(`orb/lab-p4a/`) and compiled to MJCF for MuJoCo and USD for Isaac (`orb apply --seam mujoco|usd`). Reused
work: `Exowatt-ExoDyne/orb` (MuJoCo export, PR #33 `986cc67`), `openyam-bench/orb` (`b4a69ea`), the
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

## The Veil

Jane must not be able to tell the backends apart: the same work-order and clock mapping on both, and no MuJoCo,
MJCF, OrbLang, Isaac, PhysX or Omniverse strings anywhere Jane-facing (all are on `veil/vocabulary.txt`). MuJoCo
shifts that Jane realtime takes part in give it plausible sensors only (joints, gripper, the robot's own state
and failure text); never fake camera frames. If a decision needs vision, that shift belongs on Isaac.

## Fleet

MuJoCo lanes run on dedicated CPU spot boxes (c7i/c8g/c7a) launched through `python -m fleet`, many lanes per
box. **Never on devbox-farce** beyond tiny capped probes (4 cores, 8 GB; see AGENTS.md). GPU boxes keep the Isaac lanes.
