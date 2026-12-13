# Lineage-3 D40 smoke (Nov 18)

**Question.** D40 (`3aea4f5`, `b168052`) changed the lineage-3 exam after the
[dress rehearsal](2026-11-17-lineage-3-dress-rehearsal.md) had run. It added per-scenario `dev_reps`, fresh owned seed
offsets, the scenario-mean objective, the regression gate and the pre-freeze seed check. Until now that code had only
run offline. Does it work on real rows before lineage 3 freezes?

**Answer.** Yes. Two small real dev-off arms went through `stage.round.dev_off_cells()` and `arm()` on real lanes. All
20 cells were valid and each was routed as expected. The core's scenario-mean objective, the paired compare, the pack's
`janeGate` with the regression gate, and the loop's expected count all ran on those rows without error, and their
numbers check out by hand. The seed check for the real lineage-3 exam still passes with this run's directory in the
scan. No bugs were found.

Run dir: `/data/jane-hegemon/runs/smoke-l3-d40`. It holds the driver `smoke.py`, the core/pack analysis `analysis.ts` and
its output `analysis.json`, and the check outputs `check1.txt`, `seedcheck-*.txt` and `cell-seed-facts.txt`.

## Exam: no lineage-owned layout ran

Running lineage 3's own dev layouts (+4..+9) would have put 14 of them into the used set, and the freeze's seed check
would then refuse lineage 3. That is the design working. So the smoke exam (`exam-smoke.json`) is
`pack/exams/lineage-3.json` with three changes:

- `dev_base 960016` with owned dev offsets `[16, 19]`, the offsets reserved for smoke and test runs ([D41](../decisions/index.md));
- `dev_reps.default 4`, because the stride leaves room for only four reps;
- a dummy held-out tokens file (lineage 2's). No held-out cell ran.

Its digest is `5e149984b3173b6f`.

## Checks

| check | result | evidence |
|---|---|---|
| (1) cells and seeds | PASS | 10 cells per arm, from the code. The regression scenarios `nominal/reg` and `v1:light_change/hard` got rep 0 only. The discriminating scenarios `v1:nudge_boat/reg` and `v1:camera_noise/reg` got reps 0-3. Every layout equals `960000 + 20·idx + 16 + rep` (offsets +16..+19). None was in the used set before the run. Seed check on the real lineage-3 exam before the run: PASS (266 new, 414 used). After the run, at `a41111e`: PASS (`runs/smoke-l3-d40` now holds 10 used layouts, overlap 0; 424 used). Negative control: the smoke exam checked as a lineage fails on the D41 reserved offsets and on its own run's overlap. |
| (2) validity and routing | PASS | 20/20 valid, `attempts` 1. MuJoCo ran `nominal` and `nudge_boat` on `jh-jh-mj-8` and `jh-jh-mj-9`. Isaac ran `light_change` and `camera_noise` on `jh-jh-smoke3-1`. Each arm had one `arm-started`/`arm-complete` pair per backend (5 + 5). |
| (3) objective, gate, complete | PASS | Weighting `scenario` comes from `promotionFor`. Both arms score 1, 1, 0.75 and 0.75 per scenario, so the scenario-mean objective is 0.875, against a cell mean of 0.8. The compare of B against A and of A against itself gives delta 0, CI [0, 0] and `selectionGate` fails on "lower bound 0 <= 0", which is right for identical rows. `mark_regression` marks the 2 regression cells. `regressionNet`: 0 lost, 0 won, 2 cell-nights. The gate allows 1 (28 planned × 1/28). `janeGate` passes with nothing to report. A synthetic copy of B with both regression cells failed trips it: "net 2 lost > 1 allowed". `expectedRuns(dev)`: 126 for the smoke exam and 182 for the real one. `complete()` needs at least 90 % valid, so this subset is 10/126 = 7.9 % (5.5 % of 182) and not complete, as expected. |
| (4) owned offsets | facts | Under the real lineage-3 exam, `cell_seed` accepts dev +4 and +9 and guard +4..+7. It refuses dev rep 6 (+10), a base at +3, +10 or +16, guard rep 4 (+8) and rep -1. The full dev-off list is 182 cells at offsets {4..9}. Layouts at +16..+19 showed no blow-up, no setup failure and no instant success. Failures were `no_contact` (`nudge_boat` rep 0: 383 s, MuJoCo; `camera_noise` rep 2: 490 s, Isaac). `nudge_boat` reps 1-3 succeeded but not strictly (`station_disturbed`; nudging the boat is the condition). The shortest success took 58 s. |

Library B (lineage 2's only shipped night library, `g1-20ee7525` r2) gave exactly A's outcomes on all 10 cells. That
fits a night library whose r2 switches only matter to the fast layer on other conditions. It is not a finding about
r2: 10 cells are no sample.

## Observation, not fixed

The two dev-off arms of one candidate emit identical `arm-started` and `arm-complete` events: the same phase
`dev-off`, the same backend, and no night or arm key. Here that is A and B. In a lineage it is the extra night's arm
(`dev-off-n1`), and lineage 2 already shows two identical events per candidate. A console that keys arms by phase and
backend cannot tell them apart. This predates D40, and changing it touches the console contract, so it is only
recorded here.

**Fixed later on Nov 18.** The arm events and their shifts now carry the optional fields `arm` (for example `dev-off-n1`)
and `night`, and the console keys arms by them. See [observability](../concepts/observability.md#the-arm-and-night-fields-nov-18).

## Cost and boxes

| item | cost |
|---|---|
| jh-jh-smoke3-1 (g7.8xlarge spot, ~0.65 h incl. EBS) | [cost] |
| jh-jh-mj-8, jh-jh-mj-9 (CPU, jh-mj autoscale) | [cost] |
| **total** | **[cost]** |

All three boxes were terminated by 00:28Z on Nov 18 (`fleet down --terminate`), and the spot requests were cancelled.
The jobs closed their own lanes, so the ledger held no entries for them.
