# Era 2: ten task families (D99)

Lineages 1 to 8 trained and tested one family, pick-and-place. From Era 2 every lineage's train, dev, guard, held-out
and first-time sets cover all of the lab lead's task families
([D99 and its addendum 1](../decisions/index.md)). This page is the loop side: how a family is recorded, scored, reported and rotated.

| id | family | id | family |
|---|---|---|---|
| 0 | pick-and-place | 5 | tool use |
| 1 | insertion and assembly | 6 | wiping and cleaning |
| 2 | pouring and scooping | 7 | in-hand reorienting |
| 3 | articulated objects | 8 | precise lab handling |
| 4 | soft and deformable | 9 | long multi-step jobs |

## The keys

Everything Era 2 is keyed on exam keys that no Era-1 exam has, so lineage 8's exam and its digest (`d87bbb958f745d2d`)
never move.

- **task.json `family`**: an int 0-9; absent means 0 (pick-and-place). A task's exam spec (`first_time.tasks[TID]`,
  `graduated.tasks[TID]`) carries it too (the driver copies it from task.json). The base task P4a is family
  `task_family` (0).
- **`era: 2`** turns the rest on. **`families`** lists the families present in the lineage.
- **`era2_step: {"n": k, "end_after_gen": 1}`** marks a ramp-step lineage (L9 to L11).
- **`era2`** holds the parameters:
  - `known_cap`: known tasks per family (7; the base task counts in its family);
  - `ft_split`: first-time tasks per family, `{"dev": 2, "heldout": 1}`;
  - `targets`: the step's sizes per family;
  - `reserve`: the tasks rotated out of the known set (they never come back on their own);
  - `reps_cut`: present when the plan cut the dev reps to fit the wall time;
  - `dollar_terms`: the training keys' dollar terms the plan set (below).
- **The training keys' dollar terms (D101 addendum 1, ruling 2).** In every step exam `scripts/era2.py plan` writes,
  `night.gpu_train.max_usd_per_night`, `night.vlm_refresh.max_usd`, `vla.train.max_usd_per_candidate`
  and `vlm.train.max_usd_per_candidate` (per-night and per-candidate dollar caps) sit at the top of the range their validators allow (night/trainset.py,
  vlm/night.py, vla/key.py, vlm/key.py), so only the time terms bind: `max_min` and `max_job_min`, `max_gpu_min`,
  `max_minutes`, copied unchanged from the previous exam. Equal time per candidate is the fairness control.
  `era2.dollar_terms` records each key's old value, new value and range; the dossier prints the key as it is.
  Lineage 8's exam keeps its values.
- **`graduated.tasks[TID].origin: "era2-direct"`** marks a direct-known task: it is authored straight into the known
  set (train, dev and guard from fresh offsets +0) with no first-time history. Everything that handles graduated
  tasks takes it unchanged: the seeds (`stage/firsttime.py graduated_*`), the seed check, D90's train repair and the
  night's train-set check. Its package lives in `tasks/` like any graduated task.

`stage/families.py` is the Python side (`family_of`, `families`, `summary`, `rotate`, `strata_draw`, `check_exam`).
`pack/families.ts` is the pack's side (the dossier).

## Scoring and reporting

**The promotion statistic is unchanged:** O = ½ K + ½ F, the scenario mean over every scenario. Families are
reporting, not gates. A new family starts near zero; that is the new yardstick, not a regression.

**What a family score measures (D99 note 6, overseer ruling Nov 23).** In lineages 9 to 11 every task's motion is a
scripted routine written for that task. Jane supervises: she decides what to do when a run fails or looks wrong, and
which recovery to use. So **an Era-2 family score measures Jane's decisions and recoveries in that family's
situations, on top of a scripted motion. It does not measure Jane inventing the motion.** This is what Era 1
measured for pick-and-place. Every place a family score appears (STATUS, reports, the console, a deck) says so.
From lineage 12, first-time tasks run on the family's one generic routine instead of a task-specific script, so a
first-time score also tests transfer of the motion within the family (D99 note 7, pre-registered).

| where | what | source |
|---|---|---|
| `lineage.log` | one line per scored arm: `gen N <tag> (<split>, <candidate>): Era 2 O .. (K .., F ..); family mean O ..; <family> O .. K .. F ..; ...; Era-1 line (pick-and-place, n retained scenarios) K ..` | `stage/round.py era2_report` |
| `events.jsonl` `first-time` | additive `era: 2`, `era2 {O, K, F}`, `family_mean_O`, `families {"<f>": {name, K, F, O, k_scenarios, f_scenarios}}`, `era1 {K, scenarios, of}` | the same |
| `events.jsonl` `generation-verdict` | the same additive fields for the champion after the verdict | `scripts/lineages.py verdicts` |
| `lineages/lineage-N/STATUS.md` | an "Era 2" table in the first-time block (with F_ref per family and the direct-known tasks' mean reference score per family, `era2.py direct_ref`, so a low-headroom family is visible) and the Era-1 line, also computed on lineage N−1's champion rows | `scripts/lineages.py write_ft_status` |
| the dossier | "Era 2 by task family": the champion's K, F and O per family and the Era-1 line; aggregates only, no task id, Veil-clean | `pack/families.ts era2Dossier` |
| the D83 reference | `per_family` in `reference/results/lineage-N.json` (F_ref per family) | `stage/refarm.py per_family` |

- **The headline "Era 2"** is O, K and F over every scenario (the promotion statistic), plus the unweighted mean of
  the families' O.
- **The Era-1 line** is pick-and-place only: the scenario mean of the retained pick-and-place known scenarios (the
  base task's kept conditions and the family-0 graduated tasks). The same statistic on lineage 8's rows over the
  identical scenario ids gives the exact comparison:
  `python3 scripts/era2.py era1 --lineage 8 --exam pack/exams/lineage-9.json`.
- **Sealed tokens stay opaque.** A first-time held-out token has no family before the Vault's release at the final.
  Its family is then derived from the released package (`RUN/heldout/ft-cells.json` names the scenario, and
  `RUN/heldout/tasks/<TID>/task.json` the family; `families.released_families`).

## The Vault's draw

In an era-2 exam the first-time split is **family-stratified**: every family present holds out `ft_split.heldout`
tasks (at least one), its sealed carried tasks first.
- One `random.Random(split_seed)` runs over the families in ascending order.
- The sealed mapping keeps the strata, so the release re-checks the draw from the seed.
- The repo's digest and the exam record counts only.
- Without `era: 2` the draw is D44's, unchanged.

## The ramp and the boundary

**Step exams.** `scripts/era2.py plan --step k` writes a step's exam from the previous lineage's, the READY Era-2
tasks, the retained pick-and-place set and the first-time pool. Hegemon runs it at the boundary; it is a dry run
unless `--write`. For step 1 it does the pick-and-place retirement:
- P4a is cut to 6 conditions (nominal, then v1/v2 alternately in a seeded order, never by a score);
- 6 graduated pick-and-place tasks are kept, room- and verb-balanced, chosen from lineage 8's graduated and
  first-time-dev tasks; the rest go to `era2.reserve`;
- 3 pick-and-place first-time tasks come from the ready pool, room-balanced.

Every other family takes its READY tasks:
- a task marked `origin: "era2-direct"` goes into the known set;
- a task marked `origin: "first-time"` goes into the first-time set;
- unmarked tasks fill the first-time set first.

What is missing is reported as the step's shortfall: never faked, the step waits.

**The step minimum** (D99 note 5 ruling 3; `stage/families.py ENTRY_MIN`, `STEP_MIN_FAMILIES`):
- a new family (not family 0, not in the previous exam's `families`) enters a step exam only with at least
  **1 direct-known and 2 first-time** READY tasks (train, a dev first-time task and a sealed one); it takes up to its
  targets (3 + 3 at step 1). A new family without a marked direct-known task keeps one unmarked task for its known
  set when its first-time minimum still holds;
- a family below the minimum is left out of `families` (and `era2.targets`), with a line in the report:
  `family 3 (articulated): 1 direct-known, 1 first-time READY: below the minimum 1 + 2, held to the next step`;
- the report ends with `step exam ready: yes/no (N of M new families qualify; needs >= 2)`. `plan --write` refuses
  (exit 3) when it is not ready; the dry run always prints;
- a held family is new again at step k+1 (it is not in step k's exam), so step k+1's plan picks it up with that
  step's own families, under the same minimum. A family that entered stays, whatever is ready.
- With 1 + 2 the Vault's stratified draw holds out 1 and leaves 1 dev; the boundary's join (`era2_pool`) may still
  fill the family up to its target from the ready pool.

**Admission bars** (D99 note 5 ruling 1). The D83 reference check runs on every Era-2 task:
- first-time tasks and every other task: reference mean **<= 0.60** (D83, unchanged);
- direct-known tasks (task.json `"origin": "era2-direct"`, authored for lineage >= 9): reference mean **<= 0.90**.
  Authors still aim for <= 0.60.
- The constant is `tasks/reference.py DIRECT_BAR` (`bar_for`); the driver's `d83_admits` and tasks.validate's
  `passed` / `pool` read it from there. The record (`validation.reference`) carries `bar` and `bar_rule`.
- A task re-marked direct-known after its check: `python3 -m tasks.reference rejudge <TID>` re-judges the same
  record at its new bar, with no box.

The plan also reports the dev cells per library and the estimated wall time. Above `--max-hours` (10) a library pair,
it cuts the dev reps first (coverage before precision), down to 2.

**The driver at a boundary into an era-2 exam** (`scripts/lineages.py`):
- *Rotation* (`era2_rotate`): the known set is capped per family. Exam n's own graduated tasks stay first, then the
  tasks graduating at this boundary, then the newest. The rest join `era2.reserve`.
- *First-time trim* (`era2_trim`): each family's first-time set is capped at its target. Exam n's own listed tasks
  stay first, then the newest. The excess (for example lineage m's carried never-scored held-out tasks) waits, unseen,
  in `first_time_carry`; the next boundary merges it back.
- *Join* (`era2_pool`): the ready pool joins by family, up to each family's first-time target. D88's per-room cap
  still applies (counted across families); its total cap does not. A family the exam does not list never joins.

**The step's end** (`end_rule`, with `era2_step`): the lineage ends at gen `end_after_gen`'s verdict.
- *Promoted:* the final runs.
- *Retained:* there is no final.
- *Either way*, the driver writes lineage n+1's seed override (D84's mechanism): the step's champion and its first
  shipped night library, adopted or not.

## Lab capability: families 2 and 4

The step-3 feasibility check for particles and deformables (pour, scoop, cloth, cable) is in
[Era 2: particles & deformables](era2-particles-deformables.md). It gives a go/no-go per sub-family, the step time on
the lanes' GPU, determinism, 5-minute stability, the render verdict and the build plan.

## Lighting mix and the canary log

D99 note 9: a dim room hides what the realism canary sees, so lighting is never a way around the canary.

- **The canary log.** `python3 scripts/canary_log.py build` writes `/data/jane-hegemon/era2/canary-log.tsv` and
  `canary-log.md`: one row per canary window of every task that ever had one, Era 1 included (task, family, batch,
  room, `lighting_label`, the task.json lighting sentence, window, task and control k/n, the window and pooled
  verdicts, the task's status and the record's path). It reads task.json `validation.canary` and, for window dirs no
  record names, `sealed/ft-validate/<TID>/canary/*/task/reality-questions.json`. Tasks without a public package appear as
  counts only. The md starts with the canary failure rate by lighting label (Era 1, Era 2, both), by family and by
  hero kind, then lists the Era-2 failures in rooms that are not dim against the trigger (more than two -> a lighting
  realism fix is filed for the next lineage), and then the top call-outs in the blind answers of failed lit windows.
  `--check` exits 1 on a malformed record.
- **The lighting gate.** `python3 -m tasks.diversity lighting --step N [--gate]`; `scripts/era2.py plan` calls it.
  It works over the READY Era-2 tasks of the step's families, using each task's ledger `lighting_label`. Rule A: `dim`
  is at most half overall. Rule B: each family has at least one READY task that is not `dim`. Rule C (step 2 on):
  each family has at least one `bright` or `variable` task.
  - Step 1 reports only: the plan prints the mix and the report json carries `lighting_mix` with its `violations`.
  - From step 2 the plan holds a family that fails rule B or C and refuses the step on rule A, naming the tasks.
  - Family 0 is reported, never held. A task without a ledger label is counted but gets no B/C verdict (the ledger
    check flags it).
- **The lineage-10 look (D99 notes 10-11).** Levels 2-4 dressed the room and replaced cartons by photographed
  cartons, but every other object the kit builds (heroes, jigs, fixtures, drawers, racks, vials, tools) kept one flat
  colour and machine-sharp edges, and everything inside a work region was left untouched. Dressing level 7
  (`tasks/kit/realism/level7.py`, key `kit7-…`, see `tasks/kit/realism/README.md`) gives each of them a real
  material at its own scale (mean colour kept), rounded worn edges, grime where it collects and the labels real
  fixtures carry, and puts the paperwork of the work on the bench. It goes over level 4 only under its own key, so
  lineages 8 and 9 are untouched. Look experiments are logged in the canary log with `look` set (dev-set tasks only;
  acceptance is decided on a held-out set). What makes a kit-built object look made, for authors:
  - one flat colour per part, the same on every face and every copy;
  - machine-sharp box edges;
  - nothing printed (no part label, lot sticker, stamp or asset tag);
  - no dirt at edges, corners and seams, no handling marks;
  - a bare, tidy bench with nothing of the work done at it;
  - and light shows all of this: never use a dim room to hide it.

## Known gaps (overseer ruling, Nov 23)

These are not simulated and not in any exam. They are never approximated with scripted motion, kinematic teleports or
stand-in physics. Each is re-checked when PhysX, Isaac or the lab can model it faithfully.
- **Cohesive powder (clumping):** with the PBD granular model, any cohesion ≥ 0.01 collapsed the grain bed and leaked
  grains through walls (era2-particles, three settings). Family 2 covers free-flowing granular media only.
- **Taping (adhesive tape):** PhysX has no adhesive model. Family 4 covers cloth, cables and the wire harness.
- **Bags:** not tested yet. A closed surface-deformable bag with rigid contents is a test first (build stream C), not
  a task, until it is shown faithful.
- **A MuJoCo mirror for cloth and cables:** none was shown faithful, so families 2 and 4 run on Isaac only.
- **Liquid look:** if a liquid pour does not pass the realism canary by step 3, family 2 starts with granular tasks
  only, and liquid realism work continues for lineage 12.
- **Contact (era2-contact, era2-pads; docs/concepts/touch.md):** a held part against a fixture is a rigid metal-on-metal
  contact (only the finger pads are compliant), so a pressed part can still bounce on a jig; the force search's tilt
  option reads false "found"s (the lean itself sinks the hand 1.4-2.3 mm), so it stays unused. The "part ~9 mm lower in
  the pads" is not a model gap: it was a controls slip at a second squeeze, fixed in the lab together with the pad switch
  (touch.md, "The part in the pads"); the loaded arm's own 1-6 mm tracking error is real and is corrected from joint
  readings in the routines, never clamped.
- **The arm's give beyond its servo (D99 note 16, `docs/concepts/arm-give.md`):** the twin runs the real
  controller's recorded gains and gravity feed-forward, so it gives under load as the servo does (0.5 kg at the tool
  moves it 2.5-4 cm). Not on record and not modelled: gear and link give the joint readings do not see, backlash,
  our arm's joint friction (the model's 0.30 / 0.06 N m are inferred and set a static rest band of a few mm at the
  tool), what the real gravity feed-forward includes, the real MIT velocity target, and which encoder the real joint
  reading comes from. Closed by the one-hour load test in physical-ai-lab `robots/docs/arm-give-measurement.md`.
