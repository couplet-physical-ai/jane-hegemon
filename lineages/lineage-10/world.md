# Lineage 10's world: the physics layer (era2-world-l10; D99 notes 8, 16, 17, 20; D103)

D99 note 20 splits lineage 10's world change into a **physics layer** (this page) and a **look layer** (objects, feed,
the brief's camera paragraph, the render; worker era2-render). The physics layer is assembled on one lab commit,
frozen first so that step-2 authors can make their teacher and baseline records on it, and gated by one parity run
(D99 note 8). Lineage 10 is all-Isaac.

Required in every lineage-10 report: **"Jane's camera feed is noisier and softer than the real camera's"** (D99 note
20, overseer): the look layer has not landed, so lineage 10 runs, as far as this page knows, on the old feed.

## What the physics layer contains

| change | decision | lab commits | how it is asked for | lineage 10 (default on `world-l10`) | lineage 9 (asked explicitly) |
|---|---|---|---|---|---|
| Compliant finger pads (PhysX compliant contact, k 3e4 N/m, c 250 N s/m per contact point; friction, restitution, colliders unchanged) | D99 note 8 | 936e765 (variant), 25778ef (default, branch `pads-default`) | cell variant `finger_pads`; kit task.json `"finger_pads"` (jh 2ef4598) | `compliant` | `rigid` |
| The re-squeeze fix: a force close on fingers that still hold a part ramps from the held grip instead of restarting the light find (controls layer, gripper only) | D99 note 17 | 8c6d763 (fix), 8f26a40 (world key), 25778ef (default) | `LAB_RESQUEEZE`; stage root `customLayerData` `exowatt:resqueeze = "1"` (kit task.json `"resqueeze": true`, jh 6a643b1) | on (`LAB_RESQUEEZE` default 1) | off: `LAB_RESQUEEZE=0` (a stage can only ask for on) |
| Actuators as recorded: each driven joint's drive delivers at most the torque the real motor and driver can (J1-J3 28 N m, J4-J6 10 N m, gripper 571.6 N on finger_joint1), drive + feed-forward bounded through PhysX's drive envelope with neutral speed terms; no stop, trip or latch | D103 | 68cf311, b36dd39, eb66b78 (`robots/docs/actuators.md`) | cell variant `actuators`; kit task.json `"actuators"` (jh 421650e) | `recorded` | `ideal` |
| The arm's give under load | D99 note 16 | 29d1904 (measurement only) | none: the twin already runs the real controller's recorded gains and law | (unchanged) | (unchanged) |

No physics change touches the controls-layer heat and torque monitors (lab `robots/lab_autonomy/capacity.py`, the
executor's use of them): D103 ruling 3. Nothing is clamped, no hard stop of any kind exists in a model or a server.

## The `world-l10` commit

- **physical-ai-lab `0c2757a`**, branch `world-l10` (pushed, **not merged**: Hegemon decides after the parity). One
  commit on lab main `a74bcfb`: `robots/openyam_cell.usda` `finger_pads` rigid -> compliant and `actuators` ideal ->
  recorded, `robots/lab_autonomy/executor.py` `LAB_RESQUEEZE` default 0 -> 1, and the comments that described the old
  defaults (executor, `lab_autonomy/actuators.py` docstring). It carries `pads-default` 25778ef's content and the flip
  of `era2-actuator-l10-test` e94bd94; neither of those test branches is merged.
- Lab tree: `/data/jane-hegemon/lab/0c2757a`.
- **The kit and the step plan accept the pin.** `python3 scripts/era2.py plan --step 2 --lab-commit 0c2757a` (dry, no
  `--write`): "lab pin: lab_commit b069f37 -> 0c2757a (descendant checked)"; the plan checks ancestry only, not "on lab
  main". `tasks/kit/stage.py`'s `actuators` check passes (the cell has the variant set and the drive envelope).

### Identity proofs

Flattened composed stage (`Usd.Stage.Flatten`), the tree's own path replaced by a placeholder, sha256 (16 hex), for the
cell and every lab stage (`robots/openyam_cell.usda` + the 24 `robots/stages/*.usda`); the old values are asked the way
a stage asks, as variant selections in a stronger layer. Script and table: `scratch/era2-world-l10/flat_hash.py`,
`fh-all.json`.

| proof | result |
|---|---|
| (a) `world-l10` with `finger_pads = rigid` + `actuators = ideal` asked == lab b069f37's default (lineage 9's pin) | **25 of 25 identical** (cell `125795c1fbadfcd6`, lab_boat_fill `821965c6b1793b26`, lab_furnace_a `4ef5b79ceb5e0482`: era2-actuator's 29d1904 numbers) |
| (b) `world-l10` default == `era2-actuator-l10-test` e94bd94 default | **25 of 25 identical** (cell `57fc48063b2d2739`, lab_boat_fill `5528f760b4c70643`; 14 finite drive maxForce, the compliant pad material) |
| default differs from the old world | 25 of 25 differ |

- The re-squeeze is behaviour, not stage: with `LAB_RESQUEEZE=0` and no stage key the fix's branch cannot run
  (`ramp_from` stays None), so the close is b069f37's; the remaining executor difference is bookkeeping (the held-grip
  record and a `resqueeze` field in the gripper result).
- Code between e94bd94 and 0c2757a: lab a74bcfb (era2-render's render look, opt-in, default unchanged) and comments.

**MuJoCo (not used at lineage 10):** it gets the re-squeeze fix (the same lab executor and `LAB_RESQUEEZE` default) but
not the compliant PhysX pads (its pads keep their 4 ms soft contact) and not the torque ceiling unless its server is
started with `--actuators recorded` (it does not read the cell's default).

## The gating parity (D99 note 8)

Pre-registered in `sealed/ft-validate/_world-l10/plan.md` before any gating cell ran.

Running since 03:40Z (Nov 24): A1, A2 = lab b069f37 (lineage 9's pin), B = `world-l10` 0c2757a; the D83 frozen
reference (L2 off) on lineage 9's 6 kept P4a conditions x reg/hard x 8 parity seeds (962600 + 10 i + k) = 96 cells per
arm, in 4 seed blocks, each block's three arms side by side on one US g7.8xlarge; the scripted teacher on T306 T461 T501
T531 T535 T538 (28 cells per arm, report only). Pass rule: |B - mean(A1, A2)| <= max(|A1 - A2|, 0.06) on success, and
the 95 % interval of the paired difference B - A1 contains 0. The table and the verdict replace this paragraph.

## The look arm (empty: new physics + new look, to be run by another worker)

(filled in with the parity results: the exact command for a fourth arm on the same boxes and seeds.)

## The 9 -> 10 boundary

(filled in with the parity results.)
