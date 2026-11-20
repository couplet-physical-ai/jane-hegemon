# First-time score across lineages

Felipe's long-run goal: Jane does a task she has never seen very well the first time. **Target: F ≥ 0.90 on
first-time-held-out within five lineages of lineage 3 (by lineage 7), rising ≥ +0.10 per lineage until then.** A
target, not a gate (docs/concepts/hegemon.md, "Standing duty: first-time tasks").

F = scenario-mean referee success with L2 off over a lineage's first-time scenarios, every cell a cold first exposure.
Each lineage's first-time tasks are new, so F is a different set of tasks every lineage; the trend measures how well
Jane meets the unknown, not one task set.

| lineage | first-time tasks (dev / held-out) | F dev, gen 0 (seed) | F dev, final champion | F_ref dev (D83 frozen reference) | F held-out, final | target line | note |
|---|---|---|---|---|---|---|---|
| 1-2 | none (first-time tasks start in lineage 3) |  |  |  |  |  |  |
| 3 | 2 / 2 (R 6) | 0.507 (nominal-only F: kit bug) | 0.507 (gen 3, `g0-jane-harness-seed`) (nominal-only F: kit bug) | ≈0.514 (retro, approximate: C2's r1-py = r1-rs arm on lineage 3's gen-0 dev cells, 72/72 valid; see below) |  | ≥ +0.10 over gen 0 | **kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before _allowed() read it; fixed from lineage 4 behind an exam key)**. first batch, Nov 18 |
| 4 | 4 / 2 (R 6) | 0.469 | 0.469 (gen 2, `g0-jane-harness-seed`) | ≈0.469 (retro, approximate: the raw r1-rs seed's discarded speculative dev-off arm at gen 0, 96/96 valid; see below) |  | ≥ +0.10 over lineage 3 | lab dressing on (D48 override) |
| 5 | 4 / 2 (R 8) | 0.922 (near-saturated F: easy batch) | 0.922 (gen 1, `g0-jane-harness-seed`) (near-saturated F: easy batch) | 0.500 (128/128 cells; F − F_ref +0.422 champion, +0.422 seed) |  |  | **near-saturated F: an easy batch for the seed (3 of 4 tasks at 0.97-1.00 for the seed, only one task's jam condition has room); F >= 0.90 here is not the lineage-7 goal (a fair, novel batch: D83)**. driver-written (scripts/lineages.py) |
| 6 |  |  |  |  |  |  |  |
| 7 |  |  |  |  |  | **≥ 0.90** |  |

**F_ref (D83): the fixed yardstick.** F is scored on each lineage's own batch, so it moves with the batch. F_ref is
the frozen reference library (`/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5`: r1-rs `2c7c6cb5` + lineage 4's seed
harness, L2 off) on the same first-time dev cells, the same statistic as F (scenario mean of valid L2-off cells). Read
**F − F_ref** across lineages, never F alone. Lineage 6 on: scored at gen 0 by `stage/refarm.py` (lowest lane
priority), shown by the driver; lineage 5: once, out of band. Lineages 3 and 4 are retro anchors, computed read-only
from earlier runs with ft_f semantics, **approximate**:
- **Lineage 3, ≈0.514** (`sealed/jlib-c2/rows.json`, C2, Nov 19): arms r1-py (`ca293f89`) and r1-rs (`dd6db089`, the
  C2 build of jane-lib 5079e1d8, not the jlseed build `2c7c6cb5`; C1: behaviour-identical, both F 0.514 on all 72 cells)
  on lineage 3's gen-0 first-time dev cells (T302, T306; 12 scenarios × R 6): T302 0.361, T306 0.667. Caveats: run under
  lineage 3's exam, so **the kit bug is in it** (challenge recovery impossible: a nominal-only F, like lineage 3's own F
  0.507), no kit dressing, the lineage-3 seed harness dir (box files identical: sha8 `caa356dc`), lineage 3's lab.
- **Lineage 4, ≈0.469** (`runs/lineage-4/rounds/g0-jane-harness-seed/arms/spec-dev-off.discarded-1795099683.json`):
  the D64 speculative dev-off arm on the raw seed library (`library_in` = `jhlib_2c7c6cb5`, the reference library
  itself), discarded unread by the round; its 96 first-time rows (T303, T419, T430, T444; 16 scenarios × R 6, all
  valid): T303 0.375, T419 0.500, T430 0.500, T444 0.500. Caveats: lab `cb81121` (not lineage 5's `cce64b7`), lineage 4's
  hooks and no kit4 dressing, the harness dir `runs/lineage-4/seed` (box files identical to the reference harness:
  sha8 `caa356dc`). Equal to lineage 4's own gen-0 F 0.469: the seed **was** the reference.

## Task pipeline yield (Hegemon; one row per authoring batch, updated as each batch reports)

A batch's yield = tasks that reach the ready pool (`pool: "ready"`: every check passed, dressed-control canary
included) / tasks authored. Low yield is a pipeline problem worth fixing on its own (overseer, Nov 18).

| batch | worker | authored | ready | yield | main losses | lesson carried into the next batch |
|---|---|---|---|---|---|---|
| L3 batch | ft-tasks (Nov 18) | 6 (T301-T306, T308; T304/T307 never authored) | 4 | 67 % | T301 unlearnable, T305 saturated | canary rule relative (P4a control itself draws doubt) |
| L4 batch 1 | ft-tasks-l4 (Nov 18) | 18 (T401-T418) | 1 (T418, at dressing level 2 by kit-realism); T410/T414/T416 pending at level 2 | 6 % | 7 failed the dressed control (scenes read as rendered / office); 5 champion < 0.10 (all high library phantom-hand scenes); 2 not simulable/learnable | author at dressing level 2 against the realism gap; vary the recovery (not only look-again); screen phantom hands before the contract; ≤ 6 servers per box |
| L4 batch 2 | ft-tasks-4b (Nov 18 20:00Z-00:15Z, ~$37) | 8 (T419-T426) | 2 (T419, T421) | 25 % | 6 failed the dressed control (Jane names mesh-level cues: primitive shapes, flat-colour faces, no wear, bare planes; both dim scenes among them, n=6 per window may be noise); 0 champion/phantom losses (8/8 passed teacher and phantom screen after one realism redesign of T423) | targeted verb/recovery: kit:reorient + kit:unstack (D58), verbs stand-up/stack/insert/sort; next: dressing level 3 (real meshes, bevels, wear, labels) with kit-realism, and kit:slide (push without a grasp: verb axis) |
| L4 batch 3 | ft-tasks-4c (from Nov 19 00:20Z) | | | | | |
| L5 batch 4 | ft-tasks-5 (Nov 19 09:25Z-13:40Z, ~$104 with D79) | 9 (T450, T451, T453, T454, T456-T460) | 4 (T456, T457, T458, T459; all at dressing level 4, kit4-ea4ba871) | 44 % | 4 failed the dressed control (T450 dim assembly line, T453 clinic, T454 nursery yard, T460 goods-in dock); 1 phantom-hand screen (T451 cafe, 23.6 % on hard) | dressing level 5 (real item meshes, D79) failed and made it worse: the canary now reads the renderer, not the props (Hegemon, 11:15Z). Author in carton rooms at level 4: the stores cage (T420) and the sample cold room (T424) passed 4 of 4, the goods-in dock did not. kit:insert (new verb, kit:reseat) works in Isaac; a jam needs the dock look widened past the pocket (`look_widen_m`) |
| L6 batch 5 | ft-tasks-6 (+6b) (Nov 20 08:13Z-13:10Z, ~$83: boxes ~$11, canary gateway ~$72) | 15 (T461-T475) | 7 (T461, T462, T463, T464, T469, T474, T475; all electrical stores cage at night, dressing level 4, kit4); targeted axis lighting: dim/night (cage) and variable after-hours (cold room); D83 reference mean over the ready tasks min 0.125 / median 0.50 / max 0.50 (bar 0.60) | 47 % | 7 failed the dressed control (all the sample cold room after hours: T465, T466, T468, T470-T473, three of them a second build of an earlier one); 1 phantom-hand screen (T467 cold room, 51.8 % on hard); 0 reference losses | the sample cold room fails the dressed canary at level 4 under after-hours light (it passed under batch 4's mixed light); the electrical stores cage passes 7 of 7 across insert/sort/stand-up/stack with reseat/unstack/reorient. All 7 ready tasks share ONE scene: the next batch needs a new room that passes the dressed control (scene axis), not more cage tasks |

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
| (a) every task ever authored | 92 | 89.27 (90) | 4.94 (8) | 19.60 (50) | 8.09 (11) | 3.94 (4) | 5.04 (6) |
| (b) tasks that entered an exam (in-exam or graduated, held-out included) | 13 | 10.50 (11) | 4.15 (5) | 7.64 (9) | 5.08 (6) | 1.99 (2) | 3.97 (5) |
| (c) the ready pool | 13 | 13.00 (13) | 5.47 (6) | 5.56 (8) | 1.71 (3) | 1.99 (3) | 3.86 (4) |
| batch: known | 1 | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) |
| batch: L3 batch | 8 | 5.66 (6) | 3.16 (4) | 5.74 (6) | 2.95 (3) | 2.93 (4) | 1.00 (1) |
| batch: L4 batch 1 | 18 | 18.00 (18) | 2.96 (6) | 11.90 (15) | 5.78 (7) | 3.98 (4) | 1.00 (1) |
| batch: L4 batch 2 | 8 | 8.00 (8) | 3.77 (5) | 1.46 (2) | 8.00 (8) | 3.75 (4) | 1.94 (2) |
| batch: L4 batch 3 | 20 | 20.00 (20) | 2.79 (3) | 14.43 (19) | 6.79 (9) | 3.02 (4) | 2.99 (3) |
| batch: L5 batch 4 | 9 | 9.00 (9) | 1.99 (2) | 3.16 (4) | 4.33 (5) | 2.62 (3) | 1.99 (2) |
| batch: L6 batch 5 | 15 | 15.00 (15) | 4.69 (5) | 4.49 (6) | 2.00 (2) | 2.00 (2) | 2.87 (3) |
| batch: L7 batch 6 | 13 | 13.00 (13) | 3.57 (4) | 8.45 (12) | 3.42 (4) | 2.49 (3) | 2.88 (3) |

**Weakest axis** over the tasks in exams: **lighting** (over every task authored: lighting; over the
ready pool: scene).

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
