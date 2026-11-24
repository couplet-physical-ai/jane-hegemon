# The 9 -> 10 boundary: the checklist

Prepared by worker jh-l10-patch for Hegemon, Nov 24 07:00-09:30Z. Not before ~01:00Z Nov 25.
Lineage 10 = Era 2 step 2: the new physics world, the OLD look and the OLD feed.

## First: what the driver does on its own at the boundary

`scripts/lineages.py` Driver.boundary (l. 2237; steps at l. ~2388-2490 on main 34dbc84) runs these steps once lineage 9 has ended.

Auto-applied (no human step):

| step | what it reads | lineage 10 |
|---|---|---|
| 3b `boundary_patch` (l. 2651) | `lineages/lineage-10/boundary.patch` and only that name (`BOUNDARY_PATCH`, l. 442) | the l10-vlm-cells diff (vlm/) + D108 rule 3's night order (veil/logs.py, jh-id-close, main 50386df). Applied on main, committed, then frozen. |
| 4 the exam (l. 2420) | `pack/exams/lineage-10.json` if it exists; ELSE a copy of lineage 9's (`generated_exam`, l. 513) | **must be hand-written before lineage 9 ends** (see step 4 below): a copy keeps lab `b069f37`, the old world |
| 4b `graduate` (l. 2735) | lineage 9's graduated + first-time-dev tasks (`graduation_plan`, l. 775), the Vault's ft-carry, era2 rotate + trim (`scripts/era2.py` `rotate_graduation`, `trim_first_time`) | merges into the hand-written exam (dry run below) |
| 5 rule template (l. 2446) | `pack/ADOPTION-RULE.lineage-10.md` if it exists; else generated from lineage 9's | **must be hand-written** (the D105 paragraph is not in a generated one) |
| 6b checklist (l. 2622) | gen-1 required candidates, conformance host rows, the night's use-time checks | runs; a mismatch blocks the freeze |
| `capacity-plan.json` (l. 957, 3591) | `lineages/lineage-10/capacity-plan.json`, else the newest earlier (lineage 9's) | lineage 9's plan unless one is written |
| `era_marker` (l. 3504) | the exam's `era` against lineage 9's | silent (era 2 after era 2) |
| pack (pack.ts) | `driver/carry-candidates-lineage-10.json`, `driver/champion-repeat-lineage-10.json` | only if written |

Inert (nothing reads them automatically; each needs a human to land it):

- `lineages/lineage-10/feed-imx678.patch`: **NOT in lineage 10 (D99 notes 21, 23); kept for lineage 11.**
  It was `boundary.patch` until Nov 24 07:30Z; renamed so the driver cannot apply it.
- `lineages/lineage-10/agent-camera.patch`: the camera paragraph (jane/AGENT.md). NOT in lineage 10 (note 20 ruling 4: it ships only with the feed).
- `lineages/lineage-10/canary-v3.patch`: canary v3, not adopted (D99 note 19). Lineage 10's canary stays v2.
- `lineages/lineage-10/world-marker.patch`: the world marker's driver line (step 3 below). Applied by hand.
- `lineages/lineage-10/libscan-hook.patch` (D108 rule 1, jh-id-close): the driver's `libscan` step in `watch()`:
  every shipped night library (rounds/*/night/night.json `shipped`) gets `scripts/libscan.py` once, read-only;
  one `libscan` event (exit 0 / 3 / 4) and `RUN/libscan/<round>.{txt,json}`. Never fatal. Applied by hand, like
  world-marker.patch (it restarts the driver: Hegemon / jh-driver-fix). Until then Hegemon runs the scan after each
  night (docs/operations/lineages.md "The library scan"). Checked: `git apply --check` on main 4e849a8.
- `lineages/lineage-10/sealed-purge.patch` (D108 rule 12, jh-cell-bundle): after `scripts/freeze.sh N` the driver runs
  `stage purge-packages --all --sealed-of` + `--verify` over every running box; non-zero blocks the freeze. Applied by
  hand like world-marker.patch. Checked: `stage.tests.test_cellpkg_purge.FreezeHook` (`git apply --check` on main).
- `feed.md`, `render.md`, `floor.md`, `canary-v3.md`, `world.md`, `*-tools/`: records and tools only.
- Render levels 7 and 8 (`kit7-b3315cb0`, `kit8-40ff1be5`): exam keys only. The step-2 builder copies lineage 9's look.

The step-2 exam builder (`scripts/era2.py` `plan_step`, l. 574):
- `lab_commit`: lineage 9's, unless `--lab-commit` (`set_lab_pin`, descendant check). Lineage 10: `--lab-commit 0c2757a`.
- look, feed, camera: copied from lineage 9's exam unchanged (it never adds a feed or camera key).

The dry-built exam's values (scratch, `/data/jane-hegemon/scratch/jh-l10-patch/lineage-10.dry.json`):

| key | lineage 9 | lineage 10 (dry) |
|---|---|---|
| lab_commit | b069f37 | **0c2757a** |
| P4a lab dressing | p4a-6bdcf7b1 | p4a-6bdcf7b1 |
| kit dressing | kit4-ea4ba871 | kit4-ea4ba871 |
| lab lighting | none | none |
| camera model (feed) | none (usb-v1) | none (usb-v1) |
| canary | v2 (no key) | v2 (no key) |
| camera paragraph | jane/AGENT.md as is | unchanged (harness file, not touched) |

## D108 rule 3: the narrow view of the cell (jh-id-close, Nov 24; NOT optional)

The library gets a kind token instead of the task id and a facade instead of the supervisor; the episode process holds
only its own cell's task; night orders carry no task id. All in jane-hegemon, **no lab commit: the lab pin stays
0c2757a** (step-2 authors' records stay valid; `era2.py set_lab_pin` is not involved). **No graft**: lineage 9's seed
library 4e311201 runs unchanged.

- **Exam key** (hand-written `pack/exams/lineage-10.json`): `"library_view": "narrow"`. Absent = lineage 9's wide view,
  byte for byte (tests on the branch). Kind tokens: `"P4a"` (pick-and-place, the token the seed library already
  tests) and `"kit"` (every kit task, any family).
- **Code: branch `l10-narrow`** (origin; non-frozen files; kept OFF main while lineage 9 runs because the conformance
  rows run in lineage 9's gate too): `floor/view.py` (hook `floor.view:make_hook`, first in every library cell's
  hooks; wraps the lab's `crystal.load_library` in the episode process: `make()` gets a CellView (task = kind, stask,
  bench, wide, touch, look, ccfg), decide/default_decide get the kind, run/pre/accept callables get the view;
  `hook_results.view` = {view, kind}), `stage/viewspec.py` (the key -> `crystal.view` + the hook; last step of
  `stage/round.py exam_hooks`), `tasks/kit/episode.py` + `tasks/kit/register.py` (narrow registration: only the
  cell's task in TASKS / texts / cams / kit names; `retry_tasks` by kind on the supervisor's own cfg, never ids in
  `S.DEFAULTS`; `S.TASK_TEXT` keyed by procedures + "kit"), `stage/conformance.py` (rows below),
  `scripts/viewreplay.py` (decision identity), `lineages/lineage-10/narrow-tools/viewsmoke.py` (the smoke).
  **Merge it onto main at the boundary, before generation 0's freeze** (no conflict with main at 50386df).
- **Frozen part**: the veil/logs.py hunk of `boundary.patch` (applied by the driver): a shift whose spec says
  `crystal.view: narrow` gets order.json `station` = "<lab>, bench N, <the task's station label>" (Veil-clean, never
  naming the task, else "the work cell"; P4a keeps "P4a station") and `procedure` = the kind. Every other shift
  byte-identical. Digest effect: none beyond the vlm hunks (lineage 9's exam with the whole patch: 2d9873ba, the same
  as the vlm hunks alone). Tests: `scripts.tests.test_l10_boundary`, `scripts.tests.test_l10_narrow_order`.
- **Conformance** (branch): host row `compiled library view` = {narrow}; box row `lineage lanes' library view`: a
  lineage lane running the wide view when the exam says narrow fails generation 0's gate. `hooks_allowed` gains
  `floor.view:make_hook` under the key.
- **The scan** (`scripts/libscan.py`, main): reads the exam's `library_view`; under narrow the three `sup.task`
  allow-list entries no longer apply (seed 4e311201: 28 -> 24 allow-listed lines, clean).
- **Not closed by the view**: the cell's own id by introspection of what the library holds, the box's disk (other
  tasks' packages: D108 rule 7, worker jh-cell-bundle, branch `l10-cell-bundle`; if that does not land, the scan),
  the lane's environment and the exam file on the box (the scan, D108 rule 1).
- **The rehearsal** (jh-rehearse) of lineage 10 must run: main + `boundary.patch` + `origin/l10-narrow` merged + the
  exam key. Proofs and numbers: `/data/jane-hegemon/era2/handoff-jh-id-close.md`.

## D108 rule 7: per-cell task packages (jh-cell-bundle, Nov 24)

A lane box holds only the task packages of the cells running on it NOW. The package travels with the lane and is gone
when the lane ends. Today (lineage 9) every lane box holds every dev and graduated task's package (bundle `tasks/`,
18 packages, 227 MB). Proofs and numbers: `/data/jane-hegemon/era2/handoff-jh-cell-bundle.md`.

- **Exam key** (hand-written `pack/exams/lineage-10.json`): `"task_packages": "per_cell"`. When the key is absent,
  lineage 9's behaviour stays byte for byte the same (tests on the branch): the same launch scripts (sha256 of 4 lane
  shapes), the same bundle content id (lineage 9 at 4e849a8: `c9835e91f`), and the same stop and cleanup commands.
- **Code: branch `l10-cell-bundle`** (origin; it touches orchestration files lineage 9 loads at its next box
  prepare, so it stays OFF main while lineage 9 runs). Merge it at the boundary, before generation 0's freeze, after
  `l10-narrow`. `git merge-tree` with `l10-narrow` is clean at 1c9b472; both branches touch stage/conformance.py,
  and it auto-merges. What the branch changes:
  - `stage/box.py`: the bundle carries no task package. It leaves out `tasks/kit/tests` (a fixture package and test
    data that name tasks) and the kit's `*.md` notes, because one note and two tests named a lineage-9 sealed task.
  - `stage/lanes.py`:
    - a lane holds cells of one task;
    - `BoxOps.launch` sends the lane's package as one ssh with a tar.gz to `~/jh/cells/<lane>/tasks/<TID>` (0700),
      and `lane.sh` exports `JH_TASKS_DIRS` there;
    - the package is removed when the lane ends: by trap (EXIT/TERM/HUP/INT), by stop, by cleanup (with the run
      dir), and by a sweep at every lane start;
    - `ensure_ready` runs the rule-12 sealed purge and `--verify` once per box per runner (below).
  - `stage/conformance.py`: a box row "task packages outside the running cells", plus a warning row for finished
    lanes' run dirs.
  - `tasks/kit/*.py`: no comment or usage line names a task id. A lint test enforces this.
- **On the night, after lineage 9 ends and before generation 0's gate:**
  `python3 -m stage purge-packages --campaign jh-l1` (no `--keep-want`). Under the key, the conformance row
  fails while any old bundle on a lane box still holds a package. The purge keeps whatever a live lane, process
  or reserved lane names.
- **Smoke:** Nov 24 09:21-09:46Z on era2 pool-2, 4 lanes. 24 cells of 4 known tasks (real compile path, lineage 9's seed library with L2 off, a spy hook in every episode) were run with the key and compared with the same 24 run without it (pool-1). 24/24 valid in both arms. 23/24 outcomes are equal; the one flip is T461 v:jam, a marginal condition whose next seed fails in both arms. All 24 inputs are identical (params_sha), and continuous metrics differ sub-mm in 23/24 cells, so the flip is run-to-run variation. What the spy saw in an episode: with the key, 0 other tasks registered and 0 other packages in its tasks package (without the key: 17 and 17); it could still see up to 3 packages of concurrent lanes on the box (the same-uid residue). The disk scans (32) found 0 packages outside a live lane, and 0 cells dirs were left after the run. The smoke found two faults before this run, both now fixed (see the handoff).
- **Cost:** see the handoff, section "Measured".
  - Lineage 9's generation-0 arms (day, dev-off, dev-on, guard) through the real dispatch: 0 extra lane launches.
  - Each lane pays one extra ssh: 3.7 s measured to ap-northeast-1, about 0.3 s + 4.5 MB to a US box.
- **Residue at lineage 10:** all lanes on a box run as one unix user. Library code in lane A can read the package
  and run dir of lane B while B runs on the same box (another task's, for at most a few cells). Rule 1's scan
  covers this at lineage 10. **Lineage 11 closes it:** per-episode bubblewrap (only the cell's package, lab tree and
  library are visible). It is mandatory with this key at lineage 11.
- **Rehearsal:** jh-rehearse's lineage-10 rehearsal must run main + `boundary.patch` + `l10-narrow` +
  `l10-cell-bundle` + the key. If the rehearsal does not include this branch, the key stays off at lineage 10 and
  ships at lineage 11 (it is mandatory there).

## D108 rule 12: a freeze purges every box of the tasks it seals (jh-cell-bundle, Nov 24)

- The tool is on main (since 9443262/3070ab1). This command removes every dir or file a sealed task names under
  the box user's home, /tmp and /dev/shm, on every running box (lane and authoring; never night, MuJoCo or parity):
  `python3 -m stage purge-packages --all --sealed-of pack/exams/lineage-N.json`
  - `--verify` lists only, and exits 1 if anything is left.
  - The ids come from the frozen exam's committed revisions and are never printed or put on a command line.
  - On a lane box where a live process uses a sealed dir, the command refuses (exit 3).
- **Freeze hook:** `lineages/lineage-10/sealed-purge.patch` (scripts/lineages.py, applied by hand, like
  world-marker.patch). After `scripts/freeze.sh N` succeeds, it runs the purge and then `--verify` over every box.
  A non-zero result blocks the freeze. Test: `stage.tests.test_cellpkg_purge.FreezeHook` (the patch applies).
- **Lane boxes, under the key:** two places run the purge and `--verify`:
  - `stage prepare`: READY.json's `ready` is false unless the check passes;
  - `BoxOps.ensure_ready`: once per box per runner, in the background. The box runs nothing until the check passes.

  The sealed set is every task any exam held out that no exam ever examined.
- **Authoring boxes:** `scripts/era2_box.py` `labcheck`/`book` should call the same `--verify` before a booking
  starts. Not built: that file belongs to the era2 tooling owners. Until then, the freeze hook's `--all` covers
  authoring boxes.
- **Lineage 9's 4 sealed tasks** (Nov 24 08:07-08:15Z):
  - removed from the 4 era2 boxes that held them;
  - `--verify` reads 0 on all 22 running boxes;
  - table and process record: `/data/jane-hegemon/era2/l10-narrow-coord.md`, 08:20Z.

## The order on the night

1. **Before lineage 9 ends (any time, the earlier the better):**
   - The rehearsal (worker jh-rehearse, `scripts/rehearse.py`, when it lands): one whole generation offline on
     main + `boundary.patch` applied + the branches below merged + the hand-written lineage-10 exam and rule.
     So the automatic patch is never the first time that state runs (D106 boundary rule).
   - `timeout 120 python3 -m unittest scripts.tests.test_l10_boundary`: the patch still applies to main.
   - Write `pack/exams/lineage-10.json` and `pack/ADOPTION-RULE.lineage-10.md` (step 4 and 5).
2. **Lineage 9 ends.** The driver applies `boundary.patch` (l10-vlm-cells) by itself.
3. **Merge the branches** (each is outside the digest; merge order as listed):

| order | branch | sha | what | moves lineage 9's digest? | inert for lineage 9 if merged early? |
|---|---|---|---|---|---|
| a | `d105-gate` | 0126c46 | exam key `champion_repeat {gate, from_gen}`: the gate compares with the same-generation champion | no (acde8da4 checked) | yes: no key in lineage 9's exam |
| b | `l10-conformance` | 804c183 | world rows at generation 0's gate (below) | no (checked) | yes: no `world_marker` in lineage 9's exam |
| c | `l10-tenant-rule` | 33782ea | fleet: the ssh user's own CPU is ours, not a tenant's | no (checked) | **no**: the live controller uses it at the next tick. Overseer: boundary only |
| d | `lineages/lineage-10/world-marker.patch` | (file on main) | `world_marker` in lineages.py `start_steps` | no | yes (no key), but it restarts the driver: Hegemon / jh-driver-fix |
| e | `l10-cell-bundle` | 628b04e | D108 rule 7 per-cell task packages (exam key `task_packages: per_cell`) + rule 12 gate at prepare / ensure_ready; after `l10-narrow` | no (key absent: launch scripts, bundle id, stop/cleanup byte-identical, tests) | yes by test, kept off main by caution (lanes.py/box.py load at lineage 9's next prepare) |

   For (c), first repeat the dry run from a worktree at the branch (read-only: probes, never acts, never the
   jh-l1*, jh-night*, jh-mj, jh-parity boxes):
   `timeout 900 python3 scripts/tenant_dryrun.py --prefix jh-era2-`
   Nov 24 07:25Z: 8 of 8 running jh-era2 boxes went from "DEFER (other tenant CPU 11-18 vCPU)" to
   "busy (ours)"; every one's CPU was the ubuntu user's own. Log: `scratch/jh-l10-patch/logs/tenant-dryrun.log`.
   Consequence: `fleet down` of an Era-2 worker box no longer defers while the worker's own jobs run;
   the idle sweep still never stops it (it counts as ours).
4. **The exam** (`pack/exams/lineage-10.json`, hand-written, before lineage 9 ends):
   - `python3 scripts/era2.py plan --step 2 --lab-commit 0c2757a` (dry). Today it says **not ready** (0 of
     families 5, 6, 8, 9 qualify; family 8 is held by the lighting gate, rule C), and `--write` refuses (exit 3).
     **Hegemon decides** how lineage 10's exam is written while the step is short (see "Decisions" below).
   - Keys to add by hand on top of the plan's exam:
     - `"champion_repeat": {"gate": true, "from_gen": 1}` (D105 item 2).
     - `"world_marker": {"id": "world-l10", "label": "new physics: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)", "refs": ["D99", "D103"], "detail": "compliant finger pads, the re-squeeze fix, the arm's recorded torque ceilings (lab 0c2757a). Pick-and-place is not comparable across this marker.", "values": {"finger_pads": "compliant", "actuators": "recorded", "LAB_RESQUEEZE": "1"}}`
   - Generation 0 needs no champion repeat: the seed IS the champion; its gen-0 dev arms are the reference.
   - No `finger_pads`, `actuators` or `resqueeze` key in any task or the exam: 0c2757a has them as defaults.
     Checked: no task.json on main, in `sealed/ft-validate/T*` or in the f*-s2 worktrees sets them.
5. **The rule** (`pack/ADOPTION-RULE.lineage-10.md`, hand-written): lineage 9's, renumbered, with
   `pack/rule-paragraphs/D105-same-generation-champion.md` (on branch d105-gate) pasted in place of the first
   bullet of "Selection (every generation)", and the reporting block below.
6. **Operator files** (`/data/jane-hegemon/driver/`):
   - `night-remote-lineage-10.json`: `{"enabled": true, "campaign": "jh-night", "from_gen": 1, "by": "hegemon", "why": "..."}` (as lineage 9).
   - `champion-repeat-lineage-10.json`: **not needed** (the exam key runs the repeat).
   - `carry-candidates-lineage-10.json`: only if an untested idea is carried (D104 addendum format).
   - `pack-restart-lineage-10.json` `{"gen": 0, "why": "..."}`: only if pack code lands after lineage 10 starts.
   - No seed override: the era-2 step end rule seeds lineage 10 from lineage 9's champion and its first shipped
     night library (D99).
7. **Freeze and start.** The driver's checklist prints generation 1's required candidates (D104 item 5) and runs
   generation 0's conformance and the night's use-time checks. Check with the world rows from l10-conformance:
   - host: `lab tree world defaults (host /data/jane-hegemon/lab/0c2757a)`, `LAB_RESQUEEZE in this process`,
     `exam tasks' world keys`;
   - box: `lab tree world defaults (finger_pads, actuators, LAB_RESQUEEZE)`, `running servers' LAB_RESQUEEZE`,
     `lineage lanes' LAB_RESQUEEZE (lane.sh)`, `lineage lanes' task world keys`;
   - and the old lab rows: `READY.json lab_commit`, `lab tree REVISION`, `running episodes' lab`,
     `lineage lanes' lab` = 0c2757a. A lane on b069f37 or with old values fails generation 0's gate.

## What lineage 10's exam looks like (dry build, Nov 24 ~07:20Z)

From `scripts/era2.py plan --step 2 --lab-commit 0c2757a`, then the driver's own graduation, rotation and trim run
offline (`scratch/jh-l10-patch/drybuild.py`; not modelled: the Vault's ft-carry, D90, the split draw).

- Pick-and-place conditions: the same 6, **in lineage 9's order**. Train base 940100 unchanged. No re-index.
  The builder now names a re-index from step 2 on (`reindex_problems`, main 34dbc84).
- Known tasks: family 0 P4a + T461 T501 T531 T533 T535 T576 (T306, T538 to the reserve);
  family 1 T911 T914 T916; family 3 T932 T933 T937; family 7 T972 T973 T974 T975.
- First-time: family 0 T549 T563 T567. Families 1, 3, 7: **no READY first-time task**; only lineage 9's 4
  sealed held-out tasks carried by the Vault (T915 among them), held out first.
- `first_time_carry`: T520 T521 T530 T541 T543 T556 T557 T558 wait on (as in lineage 9).
- `start_library`: choices only, no `required`.
- Dev seeds move to fresh offsets (dev 966006, guard 968000).
- VLM training cells (with the boundary patch): 2415 from lineages 1-4. Multi-scene set `bda3a832`: 16805 rows
  used, 2125 left out (cut conditions, D106). No rebuilt set is needed (a rebuild with the kept conditions would
  need new recordings at train offsets 2-15; lineage train cells sit at offsets 0-1).
- Superseding tasks (`supersedes` in task.json, T917 for T911, T830 for T937): the builder retires the old
  one to the reserve, so one exam never holds both (main e465cd1; also `check-ready --exam`).
- T915: lineage 9 holds it out sealed. The driver takes carried tasks from the Vault (`vault_ft_carry`, l. 1436)
  and copies them over `tasks/<TID>` at graduation, so a re-recorded T915 on main would be overwritten.
  A lineage-10 T915 must replace the Vault's copy, or come as a new TID with `"supersedes": "T915"`.

## What is NOT in lineage 10

- The look layer: objects level 7, render level 8 (D99 notes 20, 21, 23).
- The imx678 feed (`feed-imx678.patch`) and the camera paragraph (`agent-camera.patch`) (notes 21, 23).
- Canary v3 (note 19). The canary's bar is unchanged (note 23).

## Every lineage-10 report carries

- "Jane's camera feed is noisier and softer than the real camera's." (D99 notes 20, 21, 23)
- Pick-and-place is **not comparable across the `world-l10` marker**: "new physics: pick-and-place about 0.04
  to 0.07 easier (81 against 77 and 72 of 96)". Generation 0's measure of lineage 9's champion on the new world
  replaces this estimate. (note 22)
- "The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more
  faithful, not easier by design." (overseer, Nov 24 07:06Z)

## Decisions for Hegemon

1. **The step is short.** No family of 5, 6, 8, 9 qualifies today, so `era2.py plan --write` refuses. Either the
   step waits (and lineage 10 does not start as step 2), or lineage 10's exam is written by hand from the plan's
   output (with the two keys above). A copy made by the driver is not an option: it keeps lab b069f37.
2. Families 1, 3 and 7 have no READY first-time task: their first-time score would rest on one sealed carried
   task each.
3. T915's lineage-10 version: through the Vault or as a new TID with `supersedes`.
4. The world marker line in `scripts/lineages.py` (`world-marker.patch`): who applies it, and when (it restarts
   the driver).

## Known small builder fault (not fixed)

- `era2.dollar_terms` records `from` = lineage 9's already-raised value, so lineage 10's exam loses the original
  dollar figures from its record (they stay in lineage 9's exam). Cosmetic.
