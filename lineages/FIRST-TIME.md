# First-time score across lineages

Felipe's long-run goal: Jane does a task she has never seen very well the first time. **Target: F ≥ 0.90 on
first-time-held-out within five lineages of lineage 3 (by lineage 7), rising ≥ +0.10 per lineage until then.** A
target, not a gate (docs/concepts/hegemon.md, "Standing duty: first-time tasks").

F = scenario-mean referee success with L2 off over a lineage's first-time scenarios, every cell a cold first exposure.
Each lineage's first-time tasks are new, so F is a different set of tasks every lineage; the trend measures how well
Jane meets the unknown, not one task set.

| lineage | first-time tasks (dev / held-out) | F dev, gen 0 (seed) | F dev, final champion | F held-out, final | target line | note |
|---|---|---|---|---|---|---|
| 1-2 | none (first-time tasks start in lineage 3) | | | | | |
| 3 | 2 / 2 (R 6) | 0.507 (nominal-only F: kit bug) | 0.507 (gen 2, `g0-jane-harness-seed`) (nominal-only F: kit bug) |  | ≥ +0.10 over gen 0 | **kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before _allowed() read it; fixed from lineage 4 behind an exam key)**. first batch, Nov 18 |
| 4 | authoring (T4xx, Nov 18, while lineage 3 runs); canary against the dressed P4a control (D49) | | | | ≥ +0.10 over lineage 3 | lab dressing on (D48 override) |
| 5 | | | | | | |
| 6 | | | | | | |
| 7 | | | | | **≥ 0.90** | |

## Task pipeline yield (Hegemon; one row per authoring batch, updated as each batch reports)

A batch's yield = tasks that reach the ready pool (`pool: "ready"`: every check passed, dressed-control canary
included) / tasks authored. Low yield is a pipeline problem worth fixing on its own (overseer, Nov 18).

| batch | worker | authored | ready | yield | main losses | lesson carried into the next batch |
|---|---|---|---|---|---|---|
| L3 batch | ft-tasks (Nov 18) | 6 (T301-T306, T308; T304/T307 never authored) | 4 | 67 % | T301 unlearnable, T305 saturated | canary rule relative (P4a control itself draws doubt) |
| L4 batch 1 | ft-tasks-l4 (Nov 18) | 18 (T401-T418) | 1 (T418, at dressing level 2 by kit-realism); T410/T414/T416 pending at level 2 | 6 % | 7 failed the dressed control (scenes read as rendered / office); 5 champion < 0.10 (all high library phantom-hand scenes); 2 not simulable/learnable | author at dressing level 2 against the realism gap; vary the recovery (not only look-again); screen phantom hands before the contract; ≤ 6 servers per box |
| L4 batch 2 | ft-tasks-4b (Nov 18 20:00Z-00:15Z, ~$37) | 8 (T419-T426) | 2 (T419, T421) | 25 % | 6 failed the dressed control (Jane names mesh-level cues: primitive shapes, flat-colour faces, no wear, bare planes; both dim scenes among them, n=6 per window may be noise); 0 champion/phantom losses (8/8 passed teacher and phantom screen after one realism redesign of T423) | targeted verb/recovery: kit:reorient + kit:unstack (D58), verbs stand-up/stack/insert/sort; next: dressing level 3 (real meshes, bevels, wear, labels) with kit-realism, and kit:slide (push without a grasp: verb axis) |
| L4 batch 3 | ft-tasks-4c (from Nov 19 00:20Z) | | | | | |

<!-- tasks.diversity: report -->
## Task diversity (effective number per axis)

Written by `python3 -m tasks.diversity report --write` (also run by the lineage driver, `scripts/lineages.py`, when the
ledger changes; D60). Each cell: the **effective number** (Hill q=1 = exp of the Shannon entropy of the shares: k equally
common values give k) and, in brackets, the number of distinct values. Computed from the task specs' authoring metadata
in `tasks/diversity-ledger.json` plus the sealed held-out supplement, never from a scored result; aggregate numbers only.
Each task weighs 1 (`task` is therefore the task count); a task needing two verbs counts under both; `object` counts
the classes of the objects the robot acts on. Vocabulary sizes: verb 13, scene 11, lighting
4, recovery 7.

| set | tasks | task | verb | object | scene | lighting | recovery |
|---|---|---|---|---|---|---|---|
| (a) every task ever authored | 53 | 53.00 (53) | 4.04 (8) | 18.41 (36) | 9.29 (11) | 3.84 (4) | 3.79 (5) |
| (b) tasks that entered an exam (in-exam or graduated, held-out included) | 5 | 5.00 (5) | 2.38 (3) | 5.74 (6) | 3.79 (4) | 1.96 (2) | 1.65 (2) |
| (c) the ready pool | 4 | 4.00 (4) | 3.00 (3) | 4.00 (4) | 2.83 (3) | 2.00 (2) | 2.00 (2) |
| batch: known | 1 | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) |
| batch: L3 batch | 6 | 6.00 (6) | 3.17 (4) | 5.30 (6) | 2.75 (3) | 3.46 (4) | 1.00 (1) |
| batch: L4 batch 1 | 18 | 18.00 (18) | 2.96 (6) | 11.90 (15) | 5.78 (7) | 3.98 (4) | 1.00 (1) |
| batch: L4 batch 2 | 8 | 8.00 (8) | 3.77 (5) | 1.46 (2) | 8.00 (8) | 3.75 (4) | 1.94 (2) |
| batch: L4 batch 3 | 20 | 20.00 (20) | 2.79 (3) | 14.43 (19) | 6.79 (9) | 3.02 (4) | 2.99 (3) |
| batch: L5 batch 4 | 0 | none yet | none yet | none yet | none yet | none yet | none yet |

**Weakest axis** over the tasks in exams: **recovery** (over every task authored: recovery; over the
ready pool: lighting).

**Target (a target, not a gate):** the effective number over the tasks that entered an exam grows every lineage on every
axis, per lineage:
verb +1, object +2, scene +1, lighting +0.5, recovery +0.5,
until an axis nears its vocabulary's size. Why these numbers: a lineage adds at least 4 tasks to
the exam set; one verb, scene or object class new to the set, carried by a quarter of a batch, adds about +1 to that
axis's effective number at the current set size; lighting (4 labels) and recovery (5 kit recoveries) have small
vocabularies, so +0.5 a lineage reaches their ceiling in about five lineages instead of one.

**Steering rule:** every authoring batch names the weakest axis above in its brief and authors toward it (at least half
of the batch adds a value on that axis that is rare or absent in the tasks that entered an exam), and its yield row
reports the axis it targeted.
<!-- /tasks.diversity: report -->
