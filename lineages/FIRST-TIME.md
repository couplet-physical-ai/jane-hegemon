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
| 5 | 4 / 2 (R 8) | 0.922 (near-saturated F: easy batch) | 0.922 (gen 2, `g0-jane-harness-seed`) (near-saturated F: easy batch) | 0.500 (128/128 cells; F − F_ref +0.422 champion, +0.422 seed) |  |  | **near-saturated F: an easy batch for the seed (3 of 4 tasks at 0.97-1.00 for the seed, only one task's jam condition has room); F >= 0.90 here is not the lineage-7 goal (a fair, novel batch: D83)**. driver-written (scripts/lineages.py) |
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
| L7 batch 6 | ft-tasks-7 (Nov 20 13:35Z-17:00Z, ~$124: canary gateway ~$113 incl. the clamp-lamp A/B ~$19, boxes ~$10) | 17 (T476-T483, T486-T491, T493-T495; room-first: 8 rooms probed) | 5 (T478 loading dock, T482 sample cold room, T483 electrical stores cage, T490 + T491 kitting table; all at dressing level 4, kit4-ea4ba871; level mix: 5 of 5 ready at level 4, level 2 probed in 4 rooms (library, winery, parcel hub, kitting) and kitting's level-2 pass superseded by its level-4 pass). Diversity targets, new values this batch / target: **rooms** 4 / >= 3 (at most 2 per room: kitting 2, the rest 1); **verb** 0 new (place, push/slide, insert) / +1; **object class** 3 new (can, kit case, tool case) / +2; **lighting label** (targeted axis) 1 new vs the exam set (dim; ready: bright 3, dim 1, normal 1) / +0.5; **recovery** 1 new vs the exam set (unstack; ready: unstack 2, reslide 2, reseat 1) / +0.5. D83 reference mean over the ready tasks min 0.50 / median 0.50 / max 0.50 (bar 0.60). lint: D85 v1 (leak-in-input; it flipped T482 to ready) | 29 % | 9 failed the dressed control (room probes and second tasks: parcel hub x3 across levels 4/2/4, library L2, winery L2, fabrication shop L4, kitting L4 with a procedural fan, cold room x2: a procedural gel pack and a second box-hero task); 2 not canaried because their room failed (a second dock task after the dock's W2 failed, a second fabrication-shop task); 1 superseded by a level choice, not a failure (kitting at level 2, passed W1 4/6 vs 4/6; the room's level is 4); 0 phantom-hand losses (one kraft-carton build drew 38.4 % on hard and was rebuilt in white board: 1.3 %); 0 reference losses | **Clamp-lamp A/B (dressed canary, task / dressed control): two factors, not one.** T458 + the lamp 6/6 vs 3/6 fail; T458 unchanged with today's reference frames 2/6 vs 4/6 pass; T458's batch-4 frames asked again 3/6 vs 3/6 pass (the instrument is stable); T465 minus the lamp 6/6 vs 4/6 fail. The lamp hurts, and removing it does not rescue a procedural hero. **Main lesson: procedural (non-carton) heroes fail the dressed canary in bright rooms at L2 and L4; box-mesh heroes pass** — level 4's meshes part replaces only items whose object text says carton/kraft/corrugated/cardboard/printed board/paperboard (ITEM_WORDS); a procedural hero stays a flat-shaded box that Jane names ('flat shading, simple geometry, almost rendered'). Evidence: arm E (T458's carton) 2/6; the clean A/B in one room at L4, the kitting table's procedural fan 5/6 vs 3/6 fail vs a boxed fan 3/6 vs 4/6 pass and a boxed relay 4/6 vs 4/6 pass; the cold room's procedural gel pack fails (W2 5/6 vs 3/6) where its corrugated shipper passes (4/6 vs 4/6); every L2 probe (procedural heroes) failed; the night cage hides it. Necessary, not sufficient: the parcel hub fails independent of hero (a kraft parcel at L4 6/6 vs 3/6), the fabrication shop fails with a box hero (6/6 vs 3/6), and second windows are noisy (dock W2 6/6 vs 3/6 after W1 3/6 with a procedural can; kitting W2 5/6 vs 3/6), so the dock and kitting rooms are marginal. Also: a kraft-brown carton can trip the phantom-hand screen (prefer white or printed board); the kit's stacked() needs the top item's footprint to match the one below (a smaller box on a bigger case was not found, 0/8); a second window is judged on its own dir (`--canary-dir <run>-w2`) — one W2 was briefly mis-recorded as inconclusive and corrected. Next batch: author box-mesh heroes in the cage, kitting and cold room; re-probe the dock with a box hero; do not re-probe the parcel hub, library, winery or fabrication shop at levels 2-4 |
| L7 batch 7 | ft-tasks-8 (Nov 20 16:50Z-20:47Z, ~$68: canary gateway ~$58 incl. ~$6 of accidental extra undressed-control runs, boxes ~$10) | 10 (T496-T505; room-first: 4 new rooms probed, the sample cold room re-probed, 1 cage task) | 5 (T498 + T501 records store, T503 sample cold room, T502 electrical stores cage, T504 battery charging room; all at dressing level 4, kit4-ea4ba871, box-mesh heroes). **Admission: D86 pooled-2w v1** (pooled T/C over 12 + 12 probes: T498 6/8, T501 2/8, T503 9/8, T502 8/8, T504 9/8). Weakest axis named at the start: lighting in the exam set (normal + bright only, 1.99) and scene in the ready pool (1.93). Diversity targets, new values this batch / target: **rooms** 2 new rooms pass (records store, battery charging room) + the cold room re-probe passes; ready across 4 rooms / >= 3 rooms, >= 2 new; **verb** 0 new vs all prior (sort new vs the exam set) / +1; **object class** 2 new (archive box, kit box) / +2; **lighting label** dim new vs the exam set (ready: dim 2, normal 3) / +0.5; **recovery** unstack new vs the exam set (ready: reorient 3, reslide 1, unstack 1) / +0.5; **scene** 1 new value (plant room); the ready pool's scene axis 1.93 -> 2.75. D83 reference mean over the ready tasks min 0.50 / median 0.50 / max 0.50 (bar 0.60). lint: D85 v1 | 50 % | 2 failed the pooled canary (T500 maintenance crib 11/8, T505 battery room second task 11/8); 1 room could not be judged (network equipment room at night: both T496 windows instrument-degraded, 43 % and 50 % of the task arm's answers lost to the model refusing on the server-rack frames; T499 not canaried); 1 D83 reference loss (T497: 15 valid cells < 16, one nominal cell runs past the 2400 s wall clock for the reference library in both runs); 0 phantom-hand losses; 1 teacher failure (T499 v1, the box seen split; renamed, not re-validated) | **D86 pooled admission works, but a shared control run multiplies its own faults:** one control run (C3, its dressed control lost 13 % of answers to refusals) made five task windows unusable at once (D69), costing a third window each. Check a control run's lost rate before pointing other windows at it, and keep one spare full window per wave. **Rooms:** dim or normal rooms built around the cage's wire rack pass (records store 2 of 2, battery charging room 1 of 2, cold room re-probe 1 of 1, the cage 9 of 9); a variable-light maintenance crib fails (T500 6/6 then 5/6); a server/network room cannot be judged (refusals are a room property). Second tasks in a new room stay noisy (battery room: T504 pass, T505 fail). Tooling: re-running check 3 on a window that shares controls needs `--control-from` (or its control-shared-from.txt), else it asks a new undressed control; `--new-window` checks the gap against the last RECORDED window only, so record each window's verdict before the next one. Next batch: the records store and the battery room are full at 2 tasks each; probe new dim/normal rooms on the wire-rack frame; avoid server racks and mixed warm/cool light |


## Rooms (level 4) — room-first validation (L7 batches 6-7, ft-tasks-7 and ft-tasks-8)

A room passes when two dressed-canary windows pass under the contract's rule (relative-v2+floor, lint: D85 v1). Windows
are task / undressed control / dressed control questioning reality, out of 6 probes. Each room carries the highest level
it passed at; a task's own verdict is its first deciding window. Reviewed blind (arm hidden, D49).
From T496 (batch 7, D86) a task is admitted on the POOLED count of its first two usable windows (pooled-2w v1: T <= C + 2 over 12 + 12 probes against the dressed control, floor C >= 10, T < 12 unless C > 8); column "pooled T/C". Batch 7 shared five control runs across task windows asked within 30 min (C1-C5, given per window); C3's dressed control was instrument-degraded (13 % lost), so every window on C3 is unusable (D69). A marginal room's re-probe pools its new window with the room's last recorded window.

| room | first task | level | canary windows (task/control/dressed) | phantom % (hard) | status | lesson | pooled T/C |
|---|---|---|---|---|---|---|---|
| sample cold room (T458's room, no clamp lamp) | T476 | 4 | T458 unchanged (A/B arm E) 2/3/4 pass; procedural gel pack W1 6/4/5 inconclusive, W2 5/5/3 fail; white corrugated shipper (T482) 4/4/4 pass; white vial box 6/4/4 fail | 0; 1.3 (T482; its kraft build 38.4) | marginal (box heroes 2 of 3 windows); 1 ready (T482) | the lamp hurts (A/B); a procedural hero fails where a carton passes | — (per window) |
| electrical stores cage at night (T475's room + a steel back stop) | T483 | 4 | 1/3/4 pass | 0 | passes (8 of 8 cage tasks canaried since batch 5 passed); 1 ready (T483); the cage is full | night light hides procedural shapes | — (per window) |
| loading dock (T306's room) | T478 | 4 | W1 3/4/3 pass; W2 6/3/3 fail | 0 | room marginal; 1 ready (T478, first deciding window); its second task not canaried | a procedural can passed once in daylight, then failed | — (per window) |
| kitting table on an assembly floor (T303's room) | T479 | 4 (2 tried) | L4 procedural fan 5/4/3 fail; L2 heatsink W1 4/4/4 pass, W2 3/5/5 inconclusive (superseded by L4); L4 boxed fan (T490) W1 3/3/4 pass, W2 5/4/3 fail; L4 boxed relay (T491) 4/3/4 pass | 0 | marginal at level 4 (box heroes 2 of 3 windows); 2 ready (T490, T491) | the clean hero A/B: procedural fan fails, boxed fan passes | — (per window) |
| parcel hub (T302's room) | T477 | 4, 2, 4 | L4 procedural scanner case 6/4/3 fail; L2 charger 6/5/2 fail; L4 kraft parcel 6/2/3 fail | 0 | fails independent of hero; 0 ready | do not re-probe at levels 2-4 | — (per window) |
| library back room (T429's room) | T480 | 2 | 6/4/4 fail | 3.9 | fails at level 2; 0 ready | procedural crate at level 2 | — (per window) |
| winery terrace (T444's room) | T481 | 2 | W1 6/4/5 inconclusive; W2 5/4/2 fail | 0 | fails at level 2; 0 ready | procedural hamper at level 2 | — (per window) |
| fabrication shop parts cart (T419's room) | T494 | 4 | box hero (marking paint carton) 6/4/3 fail | 0 | fails at level 4 with a box hero; 0 ready; its second task not canaried | a box hero does not rescue every room | — (per window) |
| network equipment room at night (new; the cage's wire rack as a staging rack, server racks, dim) | T496 | 4 | T496 W1 4/3/4 (C1), W2 3/4/4 (C2): both instrument-degraded (task arm lost 43 %, 50 %) | 0 | cannot be judged; dropped; 0 ready; its second task (T499) not canaried | the model refuses on server-rack frames: refusals are a room property | none usable |
| maintenance crib on the night shift (new; wire parts rack, pegboard, variable warm/cool light) | T497 | 4 | T497 not canaried (D83 reference 15 valid cells); T500 W1 6/4/4 (C2), W2 4/4/3 (C3, degraded), W3 5/4/4 (C4) | 0; 0.5 (T500) | fails (T500 pooled fail); 0 ready | mixed warm pendant + cool strip + corridor spill fails with box heroes | T500 11/8 fail |
| records store (new; wire sorting rack, grey archive shelving, normal light) | T498 | 4 | T498 W1 3/3/4 (C1), W2 3/4/4 (C2); T501 W1 1/4/4 (C2), W2 2/4/3 (C3, degraded), W3 1/4/4 (C4) | 0; 1.1 (T501) | passes; 2 ready (T498, T501); full | white archive boxes in archive shelving under even light pass | T498 6/8, T501 2/8 |
| battery charging room after hours (new; wire parts rack, wall chargers, forklift batteries, dim) | T504 | 4 | T504 W1 4/4/3 (C3, degraded), W2 6/4/4 (C4), W3 aborted before use (28-min gap), W4 3/4/4 (C5); T505 W1 on C3 (degraded, not reviewed), W2 5/4/4 (C4), W3 6/4/4 (C5) | 0 | passes on its probe; 1 ready (T504); its second task failed; full | marginal: a pass and a fail across two box-hero tasks | T504 9/8, T505 11/8 fail |
| sample cold room re-probe (no lamp, as T482 passed) | T503 | 4 | T503 W1 4/4/4 (C2), W2 4/4/3 (C3, degraded), W3 5/4/4 (C4) | 0 | re-probe passes (T503 W1 pooled with T493's 6/4/4: 10/8); 1 ready (T503); its 1 slot used | a tall printed vial box stood up passes where batch 6's vial box failed | T503 9/8; re-probe 10/8 |
| electrical stores cage at night (1 task, no re-probe) | T502 | 4 | T502 W1 3/4/3 (C3, degraded), W2 4/4/4 (C4), W3 4/4/4 (C5) | 0 | passes (9 of 9 cage tasks canaried since batch 5); 1 ready (T502) | night light still carries the cage; sort + stand-up is a new pairing there | T502 8/8 |

<!-- tasks.diversity: report -->
## Task diversity (effective number per axis)

Written by `python3 -m tasks.diversity report --write` (also run by the lineage driver, `scripts/lineages.py`, when the
ledger changes; D60). Each cell: the **effective number** (Hill q=1 = exp of the Shannon entropy of the shares: k equally
common values give k) and, in brackets, the number of distinct values. Computed from the task specs' authoring metadata
in `tasks/diversity-ledger.json` plus the sealed held-out supplement, never from a scored result; aggregate numbers only.
Each task weighs 1 (`task` is therefore the task count); a task needing two verbs counts under both; `object` counts
the classes of the objects the robot acts on. Vocabulary sizes: verb 13, scene 12, lighting
4, recovery 7.

| set | tasks | task | verb | object | scene | lighting | recovery |
|---|---|---|---|---|---|---|---|
| (a) every task ever authored | 115 | 112.26 (113) | 5.09 (8) | 20.07 (56) | 8.54 (12) | 3.90 (4) | 5.06 (6) |
| (b) tasks that entered an exam (in-exam or graduated, held-out included) | 24 | 21.38 (22) | 4.34 (5) | 9.47 (15) | 4.40 (6) | 2.96 (3) | 5.32 (6) |
| (c) the ready pool | 12 | 12.00 (12) | 4.79 (6) | 4.53 (5) | 3.09 (4) | 2.00 (2) | 3.14 (4) |
| batch: known | 1 | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) | 1.00 (1) |
| batch: L3 batch | 8 | 5.66 (6) | 3.16 (4) | 5.74 (6) | 2.95 (3) | 2.93 (4) | 1.00 (1) |
| batch: L4 batch 1 | 18 | 18.00 (18) | 2.96 (6) | 11.90 (15) | 5.78 (7) | 3.98 (4) | 1.00 (1) |
| batch: L4 batch 2 | 8 | 8.00 (8) | 3.77 (5) | 1.46 (2) | 8.00 (8) | 3.75 (4) | 1.94 (2) |
| batch: L4 batch 3 | 20 | 20.00 (20) | 2.79 (3) | 14.43 (19) | 6.79 (9) | 3.02 (4) | 2.99 (3) |
| batch: L5 batch 4 | 9 | 9.00 (9) | 1.99 (2) | 3.16 (4) | 4.33 (5) | 2.62 (3) | 1.99 (2) |
| batch: L6 batch 5 | 15 | 15.00 (15) | 4.69 (5) | 4.49 (6) | 2.00 (2) | 2.00 (2) | 2.87 (3) |
| batch: L7 batch 6 | 17 | 17.00 (17) | 3.93 (5) | 9.94 (15) | 4.34 (5) | 2.38 (3) | 3.16 (4) |
| batch: L7 batch 7 | 10 | 10.00 (10) | 4.95 (6) | 2.61 (3) | 3.60 (4) | 2.80 (3) | 3.60 (4) |
| batch: L7 batch 8 | 7 | 7.00 (7) | 4.34 (5) | 3.32 (4) | 3.59 (4) | 1.98 (2) | 3.59 (4) |

**Weakest axis** over the tasks in exams: **lighting** (over every task authored: lighting; over the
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
