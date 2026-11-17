# Jane-stack parity: MuJoCo vs Isaac, lineage cells with L2 off (2026-11-17 11:30Z)

> **Superseded for routing by the n = 20 gate, [`GATE-n20.md`](GATE-n20.md)** (parity seeds 962000-962019, 9 conditions x
> reg/hard): 8 conditions pass, v1:pose_far fails. This page is the 6-per-condition probe that preceded it.

**Question.** The scripted-teacher parity gate (`sim/parity/GATE.md`, `sim/parity/RESULTS.md`) passed 11 P4a
conditions with the bare routine and no hooks. Lineage cells run more than that: the routine plus Jane's floor hook
(`floor.hook:make_hook`, i.e. FloorSupervisor, CrystalSupervisor and the frozen JevSupervisor), Jane's crystallized L1
library and the profile's faults. On MuJoCo this stack gets no RGB (`sim/mujoco/episode.py`). Does the gate's result
still hold once the stack runs on top?

**Answer (L2 off).** Yes, for 9 of the 11 conditions, with the caveats below. The stack runs unchanged on MuJoCo:
66/66 cells are valid and nothing crashed or stalled, so **no adapter is needed**. Over the 66 paired cells it agrees
with Isaac on 63 (**0.955**), and the success difference is **+0.045** (Isaac 0.833, MuJoCo 0.879). All 3
discordant cells succeed on MuJoCo only, and all 3 are in the two reach-limited conditions (`v2:pose_far`,
`v2:cart_parked_badly`). In those two, the routine's own grasp and reach planning goes a different way on the two
backends. That's the same direction the scripted gate showed for `v2:pose_far` (MuJoCo-only 2/20). The hook is not
the cause.

## What ran

| | Isaac (reference, not re-run) | MuJoCo (this run) |
|---|---|---|
| cells | lineage-1 gen-0 (`g0-jane-harness-seed`) **dev-off** shift, lab `cb81121`: 11 conditions x {reg, hard} x seeds 960000-960002 = 66 | the same 66 cells |
| spec | `shifts/dev-off/P4a-<cond>-<profile>-s<seed>/spec.json` (built by `stage.exam.compile_cells`) | the **same spec.json** minus the Isaac transport fields (target, stage, out, server_env, server_script), plus `expect_scene_sha256` = the gate's scene `4ef1f048297e…` (`python -m sim.parity.jane plan`) |
| stack | routine + `floor.hook:make_hook`, crystal `{library: jhlib_5a49b0d4.library.r2, l2: off}`, `jev: {mode: jev}` (L2 off -> `jev_offline`, no client), floor realtime off, the profile's compiled faults | identical (library package `/data/jane-hegemon/libs/rounds/lineage-1/g0-jane-harness-seed`, files sha `5a49b0d4`; CPU torch for the r1/r2 ResNet-18 hand checker) |
| where | jh-l1 Isaac lanes (g7.8xlarge, RTX PRO 4500) | `sim.mujoco.batch`, campaign `jh-mjprobe`: one c7i.8xlarge one-time spot in us-east-2c (`i-01ebd0d8eb880d894`, $0.29/h), 2 x 8 lanes (one run dir per profile), episode timeout 3600 s; up 59 min, **~$0.31**, terminated |
| wall per cell | p50 286 s, 7.1 lane-hours in total | p50 126 s, 4.0 lane-hours in total (the slowest are the two `cart_parked_badly` s960000 cells: ~2530 s each on MuJoCo vs ~1970 s on Isaac, almost all of it the library's no-arm relay search: routine IK, CPU-bound on either backend) |

Rows: `results.json` (`cells[]` = per-cell Isaac and MuJoCo summaries; `per_condition`, `per_profile`, `pooled`,
`profile_consistency`, `discordant`). The MuJoCo run dirs are in `/data/jane-hegemon/mjprobe/runs/{jane-reg,jane-hard,probe}`
(spec, result, trace, jev_calls, episode.log per cell).

## Paired results (success = `success_referee`)

| condition | n | success Isaac / MuJoCo | strict Isaac / MuJoCo | agree | abs diff | both ok / both fail / discordant (I-only, M-only) | GATE.md rule at this n |
|---|---|---|---|---|---|---|---|
| nominal | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v1:different_ball | 6 | 1.0 / 1.0 | 0.833 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v1:friction_low | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v1:distractors_near | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v1:nudge_boat | 6 | 1.0 / 1.0 | 0.0 / 0.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v1:pose_far | 6 | 0.667 / 0.667 | 0.667 / 0.667 | 1.0 | 0.0 | 4 / 2 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v2:stall_short | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v2:stall_long | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| v2:cart_parked_badly | 6 | 0.5 / 0.667 | 0.5 / 0.667 | 0.833 | 0.167 | 3 / 2 / 1 (0, 1) | pending (n < 20; **misses** thresholds) |
| v2:pose_far | 6 | 0.0 / 0.333 | 0.0 / 0.333 | 0.667 | 0.333 | 0 / 4 / 2 (0, 2) | pending (n < 20; **misses** thresholds) |
| v2:missing_object | 6 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 | 0.0 | 6 / 0 / 0 (0, 0) | pending (n < 20; meets thresholds) |
| *all, reg* | 33 | 0.818 / 0.879 | 0.697 / 0.788 | 0.939 | 0.061 | 27 / 4 / 2 (0, 2) | meets thresholds (aggregate, not a gate) |
| *all, hard* | 33 | 0.848 / 0.879 | 0.758 / 0.788 | 0.970 | 0.030 | 28 / 4 / 1 (0, 1) | meets thresholds (aggregate, not a gate) |
| **pooled** | **66** | **0.833 / 0.879** | 0.727 / 0.788 | **0.955** | **0.045** | 55 / 8 / 3 (0, 3) | meets thresholds (aggregate, not a gate) |

How to read the rule. GATE.md applies per condition and needs n >= 20, so every row here is **pending**: 6 cells
per condition is a smoke test, not a gate. The pooled row puts different conditions together and only says whether
the thresholds are met. Run-to-run noise for comparison: Isaac's own reg and hard cells for the same (condition,
seed) disagree once in 33 (`v2:cart_parked_badly` s960001: reg fails, hard succeeds). MuJoCo's reg and hard cells
agree 33/33.

Other per-cell agreement:

- **Decision sequence** (the L1 reflex ids picked at each decision point): identical in 58/66 cells.
- **Failure modes:** Isaac has 48 success, 10 no_contact, 6 station_disturbed (the nudge_boat drift, both
  backends), 1 robot_verify_miss and 1 dropped_back_in_dish. MuJoCo has 52 success, 8 no_contact and
  6 station_disturbed.
- **Strict:** one more strict pass on MuJoCo outside the discordant cells (`v1:different_ball` reg s960002: Isaac
  says station_disturbed).

## Discordant cells (all MuJoCo-only successes)

| cell | Isaac | MuJoCo | why |
|---|---|---|---|
| `v2:pose_far` reg s960002 | no_contact after 4 attempts: `no_ball:search` finds the ball, then "no collision-free grasp with both fingers clear of the fixture walls" 3 times (`r1:walls:relook` x2) | success on attempt 3: `no_ball:search`, then "pre-grasp unreachable" -> `r2:approach:precheck` -> success | the routine's grasp check on where the ball rests against the dish wall (perceived height map vs finger clearance) differs; the library acts on whatever the routine reports |
| `v2:pose_far` hard s960002 | same as reg | same as reg | same layout and physics as reg (L2 off: the profile changes only the L1 inputs) |
| `v2:cart_parked_badly` reg s960001 | dropped_back_in_dish after 6 attempts (precheck, "no straight-line path (descend)", no-arm relay x2, no_ball search) | success on attempt 2 (`r2:approach:precheck` once) | after the same first reflex, Isaac's second attempt hit "no straight-line path (descend)" and MuJoCo's grasped. Isaac's own **hard** cell for this layout succeeded (after 5 attempts), so Isaac is not self-consistent here either |

Both conditions are reach- and grasp-limited layouts (dish far out, cart parked off). On these the routine's IK and
collision checks sit on a knife edge, and millimetres of ball rest pose or perceived depth flip the path it takes.
Agreeing cells in these conditions often fail through different reasons. For example, in `v1:pose_far` s960000 Isaac
fails on fixture walls and MuJoCo on "pre-grasp unreachable": the outcome is the same, the path isn't.

## What the supervisor (Jev and the L1 checkers) does on MuJoCo without RGB

Probed directly on the box with the batch's own env, and confirmed by every row:

```
top / wrist_l / wrist_r   read(encoding="raw")  -> RemoteError [unsupported] mujoco renders no RGB for policies, Jane, Jev or judges
                          read(depth=True)      -> (480, 640) depth, as the routine uses
JevSupervisor._frames()   -> {}        (the read error is caught and logged at debug level; no exception reaches the hook)
r2 hand checker({}, {})   -> None      (HandJudge answers only when a "top" frame exists)
```

- **Jev itself: not called on either backend.** With L2 off, CrystalSupervisor builds Jev as `jev_offline`, so
  there's no client and no call (0 llm_calls everywhere). Its withheld-branch log ("would fire") still runs on
  MuJoCo. It differs from Isaac mainly in `T1.recentre_iterate`, which fired in 23 Isaac cells and 12 MuJoCo cells.
  That's the routine's own "ball still x mm off the aim" check after the grasp-height side-step, a physics-level
  difference. Leave that id out and the withheld lists are identical in 59/66 cells. `T1.retry_after_verify_fail`
  fired twice on Isaac and never on MuJoCo. `T1.retry_after_pick_fail` fired in 6 cells on each backend.
- **The only RGB reader in an L2-off cell is Jane's L1 hand checker** (r1/r2 `HandJudge`, a ResNet-18 head on the
  top frame), used by monitor, hold and r2's people-first decide check. On MuJoCo it is **blind and abstains**: it
  doesn't error and it doesn't decide blind.
  - monitor: L1 answered 0 times on MuJoCo vs 2417 on Isaac. With L2 off an abstention means nothing happens: no
    pause and no call.
  - hold (the look-again wait): took the no-judge branch (wait the minimum, then go) instead of 232 judged holds.
  - decide: the people-first check skips (`p_hand` None), and every other reflex runs on the routine's depth and
    text as on Isaac. 36 vs 50 decisions, because some cells needed fewer retries.
- On Isaac, in these hand-free conditions, the checker produced **10 false hand calls**: 9 PAUSE votes in 7 cells
  and 1 `WAIT_CLEAR` (`r2:hand:walls`, `v1:pose_far` reg s960000). None of them changed an outcome here. MuJoCo
  can't reproduce them, because a blind checker never false-alarms.
- **The hard profile loses its camera half on MuJoCo.** Frame faults have nothing to act on: Isaac hard applied
  jpeg 3966, blur 3966 and freeze 80, MuJoCo applied 0 of each. The sensor faults apply as on Isaac (grip and
  effort noise: 2466 MuJoCo vs 2682 Isaac). With L2 off, nothing they feed changed a decision, so MuJoCo hard =
  reg in outcome on all 33 pairs.
- No crystal frames are logged on MuJoCo (`crystal_frames/` is empty), so a night that mines MuJoCo cells gets text
  and sensors only, never images.

## Verdict: is the Jane stack (L2 off) fit to run on MuJoCo for lineage use?

- **It runs.** No adapter is needed: the floor hook, CrystalSupervisor, JevSupervisor and library r2 load and run
  unchanged, with 66/66 valid rows and no crash, stall or harness error. The episode logs contain no hook warning;
  the only warning is the model-build "Attach conflict" for `distractors_near` props, which the scripted gate's runs
  also show. Throughput is about 2.3x Isaac's per lane,
  on $0.29/h CPU boxes.
- **For L2-off scoring: fit on the 9 conditions that agree 6/6**: nominal, v1:different_ball, v1:friction_low,
  v1:distractors_near, v1:nudge_boat, v1:pose_far, v2:stall_short, v2:stall_long and v2:missing_object. They still
  need the GATE.md n >= 20 confirmation **with the stack**, on parity seeds 962000-962019, before a lineage relies on
  them. `v1:different_ball` matters most: the scripted teacher fails it 0/20 on both backends, and the score comes
  entirely from Jane's `no_ball:search` reflex, which behaves the same on MuJoCo.
- **Keep `v2:pose_far` and `v2:cart_parked_badly` on Isaac** for lineage scoring until a stack-level n >= 20 run
  says otherwise. They miss the thresholds here, every miss is a MuJoCo-only success, and they're where the
  library's reach reflexes (no-arm relay, approach precheck, walls relook) do the most work.
- **What MuJoCo can't carry (structural):**
  1. Anything that reads frames: Jane's hand checker, the Jev monitor and Jane realtime images. A library whose L1
     judges read frames is silently not exercised there (it abstains). That's harmless while no hand is in the
     scene, but it means MuJoCo can't measure a frame-reading judge or its false alarms.
  2. The hard profile's camera faults (jpeg, blur, freeze), so on MuJoCo hard means reg plus sensor noise.
  3. L2 on. Jev's `_request` would be sent with no images (sensors and caption only), and Jane realtime the same.
     Not measured here, and not fit: a vision question belongs on Isaac (docs/concepts/backends.md routing rule).
  4. Image mining for the night: there are no crystal frames.

Scores still only compare within one backend and one exam digest. These results don't make MuJoCo and Isaac scores
interchangeable.

## Reproduce

```bash
SH=/data/jane-hegemon/runs/lineage-1/rounds/g0-jane-harness-seed/shifts/dev-off
C="nominal v1:different_ball v1:friction_low v1:distractors_near v1:nudge_boat v1:pose_far v2:stall_short v2:stall_long v2:cart_parked_badly v2:pose_far v2:missing_object"
python -m sim.parity.jane plan --isaac $SH --conditions $C --seeds 960000:960003 \
    --scene-sha256 4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc --out-dir plans
# on a CPU box (sim/README.md env + CPU torch/torchvision, the library package as ~/jh/libs/jhlib_5a49b0d4 on PYTHONPATH):
python -m sim.mujoco.batch --plan plans/plan-reg.json  --out runs/jane-reg  --lanes 8 --episode-timeout 3600
python -m sim.mujoco.batch --plan plans/plan-hard.json --out runs/jane-hard --lanes 8 --episode-timeout 3600
python -m sim.parity.jane compare --isaac $SH --mujoco reg=runs/jane-reg hard=runs/jane-hard --conditions $C \
    --seeds 960000:960003 --json sim/parity/jane/results.json
```

The seeds are lineage 1's dev seeds and only cells that already have an Isaac row are planned. `sim.parity.jane`
refuses seeds 900000-959999.
