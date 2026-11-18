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
| 3 | 2 / 2 (R 6) | 0.507 (nominal-only F: kit bug) | 0.507 (gen 0, `g0-jane-harness-seed`) (nominal-only F: kit bug) |  | ≥ +0.10 over gen 0 | **kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before _allowed() read it; fixed from lineage 4 behind an exam key)**. first batch, Nov 18 |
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
| L4 batch 2 | ft-tasks-4b (from Nov 18 20:00Z) | | | | | |
