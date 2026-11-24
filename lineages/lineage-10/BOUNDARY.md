# The 9 -> 10 boundary: the checklist

Prepared by worker jh-l10-patch for Hegemon, Nov 24 07:00-09:30Z. Not before ~01:00Z Nov 25.
Lineage 10 = Era 2 step 2: the new physics world, the OLD look and the OLD feed.

## First: what the driver does on its own at the boundary

`scripts/lineages.py` Driver.boundary (l. 2237; steps at l. ~2388-2490 on main 34dbc84) runs these steps once lineage 9 has ended.

Auto-applied (no human step):

| step | what it reads | lineage 10 |
|---|---|---|
| 3b `boundary_patch` (l. 2651) | `lineages/lineage-10/boundary.patch` and only that name (`BOUNDARY_PATCH`, l. 442) | the l10-vlm-cells diff (vlm/) + D108 rule 3's night order (veil/logs.py, jh-id-close, main 50386df) + D110's frozen veil hunks (allow.txt, vocabulary.txt, logs.py; folded in by era2-freeze-l10, lands with the veil-scrub code after lineage 9's last night). Applied on main, committed, then frozen. |
| 4 the exam (l. 2420) | `pack/exams/lineage-10.json` if it exists; ELSE a copy of lineage 9's (`generated_exam`, l. 513) | **on main since b09f4f0** (first version; rebuilt at the cut-off): a copy would keep lab `b069f37`, the old world |
| 4b `graduate` (l. 2735) | lineage 9's graduated + first-time-dev tasks (`graduation_plan`, l. 775), the Vault's ft-carry, era2 rotate + trim (`scripts/era2.py` `rotate_graduation`, `trim_first_time`) | merges into the hand-written exam (dry run below) |
| 5 rule template (l. 2446) | `pack/ADOPTION-RULE.lineage-10.md` if it exists; else generated from lineage 9's | **on main since b09f4f0** (hand-written: the D105 paragraph, the lineage-10 section) |
| 6b checklist (l. 2622) | gen-1 required candidates, conformance host rows, the night's use-time checks | runs; a mismatch blocks the freeze |
| `capacity-plan.json` (l. 957, 3591) | `lineages/lineage-10/capacity-plan.json`, else the newest earlier (lineage 9's) | lineage 9's plan unless one is written |
| `era_marker` (l. 3504) | the exam's `era` against lineage 9's | silent (era 2 after era 2) |
| pack (pack.ts) | `driver/carry-candidates-lineage-10.json`, `driver/champion-repeat-lineage-10.json` | only if written |

Inert (nothing reads them automatically; each needs a human to land it):

- `lineages/lineage-10/feed-imx678.patch`: **NOT in lineage 10 (D99 notes 21, 23); kept for lineage 11.**
  It was `boundary.patch` until Nov 24 07:30Z; renamed so the driver cannot apply it.
- `lineages/lineage-10/agent-camera.patch`: the camera paragraph (jane/AGENT.md). NOT in lineage 10 (note 20 ruling 4: it ships only with the feed).
- `lineages/lineage-10/canary-v3.patch`: canary v3, not adopted (D99 note 19). Lineage 10's canary stays v2.
- `lineages/lineage-10/world-marker.patch`: the world marker's driver line. Applied in P1 (the order on the night, step 2).
- `lineages/lineage-10/libscan-hook.patch` (D108 rule 1, jh-id-close): the driver's `libscan` step in `watch()`:
  every shipped night library (rounds/*/night/night.json `shipped`) gets `scripts/libscan.py` once, read-only;
  one `libscan` event (exit 0 / 3 / 4) and `RUN/libscan/<round>.{txt,json}`. Never fatal. Applied in P1 with
  world-marker.patch (it restarts the driver). Until then Hegemon runs the scan after each
  night (docs/operations/lineages.md "The library scan"). Checked: `git apply --check` on main 4e849a8.
- `lineages/lineage-10/sealed-purge.patch` (D108 rule 12, jh-cell-bundle): after `scripts/freeze.sh N` the driver runs
  `stage purge-packages --all --sealed-of` + `--verify` over every running box; non-zero blocks the start (retried
  hourly). Applied in P1; a dry tick only prints it. Checked: `stage.tests.test_cellpkg_purge.FreezeHook` (`git apply --check` on main).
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

## D110: the Veil scrub (jh-veil-scrub, Nov 24; branch `l10-veil-scrub` + its frozen hunks in `boundary.patch`)

What Jane reads that hints at a simulation, scrubbed at this boundary (D110 rulings 1-5, 7). Proofs and numbers:
`/data/jane-hegemon/era2/handoff-jh-veil-scrub.md`.

- **Branch `l10-veil-scrub`** (origin; non-frozen code; outside lineage 9's digest: acde8da4dc8fe2ab checked on the
  branch; `git merge-tree` clean with l10-narrow, l10-cell-bundle, l10-conformance, l10-paused-boot, d105-gate,
  l10-tenant-rule). It merges after lineage 9's last night (the exam cut-off), in one push with the folded boundary.patch:
  - `night/rtscrub.py` + `night/sandbox.py` (`RUNTIME_VERSION` rt-5, the scrub in the runtime key): the /opt/lab
    mirror loses the arm URDF's XML comments ("twin") and the values of `openyam_bench.protocol.OPS` / `ERROR_CODES`
    ("sim only; real robot reports unsupported", "teleport a prop", ...). Keys, RPC names (`sim.*`), `class Sim`,
    `bench.simulated`, the `/World/...` prim names and `from pxr import ...` stay: code that runs.
  - `night/jlreplay.py:1` = "The decision replay of a compiled library: the ship gate's third step." (new rust rt key);
    `night/jlbuild.py`: `/opt/rust/KEY.json` names no host path (they go to `rust-<key>.host.json`, beside the rt,
    never bound).
  - `night/jlbuild.py` + `night/run.py`: exam key `night.ship_style: "refuse"` (absent = today): the code gate
    refuses, before any build, a library whose text files carry a vocabulary word ("N line(s) use wording the lab
    does not allow in shipped code: rust/jl-skills/src/ladder.rs:124 ... Reword or remove those lines (comments
    included) and offer the library again"; file and line, never the word); the ship check refuses it again as a
    backstop. Back-test: 18 shipped libraries of lineages 7-9 → 0 refused; the 2 kept nights with "twin" in
    ladder.rs → refused (L7 g3-8d13a092df544977.n1 :124; L8 g0-jane-harness-seed :113, :139).
  - `night/run.py` report_allow: the night-output check blanks the `night-output:` phrases of veil/allow.txt in the
    report (inert until the patch adds them). The library stays linted as an input.
  - `scripts/simtalk.py` (ruling 7, the report line), `scripts/veilscrub_backtest.py`.
- **The frozen part, now inside `lineages/lineage-10/boundary.patch`** (era2-freeze-l10 folded the former
  `veil-scrub.patch` into it: the driver applies only `boundary.patch` and runs the boundary by itself, so a hand step
  "right after boundary.patch" had no window). It lands on main together with the branch code, after lineage 9's last
  night (Hegemon's order constraint), and the driver applies it with the rest at the boundary. It holds:
  - `veil/vocabulary.txt` += `\busd\b`, `\bpxr\b`, `/World/` (tighten-only; moves lineage 10's digest, which is new
    anyway). New hits on lineage-10 inputs: 0 (jane/, seed harness, gen candidates, a lineage-9 night's whole
    workspace, seed libraries 4e311201 and 677fcd12). Drafter-only files (dossier, draft-attempts) carry "usd" (a
    cost field); they never reach Jane and are not linted.
  - `veil/allow.txt` += `night-output:<TAB>digital twin`, `night-output:<TAB>twin` (ruling 1: one exemption list;
    the pseudo path matches no repo file).
  - `veil/logs.py`: exam key `veil.shift_times: "staggered"` (absent or "grid" = today, byte for byte, tested on a
    real lineage-9 night: all 152 orders and 10,529 rows identical). Staggered: per bench the order opens 15 s to
    8 min after its slot's minute and never before the bench's previous order ended plus 12 s to 2 min; the robot
    starts 4-42 s after the order opens; whole seconds, drawn from the order's own id. Everything inside an order
    moves by one constant, so no shown duration changes. The day (floor/realtime, shift_slot) is unchanged: its
    local_time never reaches the workspace.
- **Exam keys** (hand-written `pack/exams/lineage-10.json`): `"night": {..., "ship_style": "refuse"}` and
  `"veil": {..., "shift_times": "staggered"}`.
- **The runtime rebuild and its check** (automatic: the first lineage-10 night stages a NEW rt dir, the old
  `/data/floor/rt/<key>` dirs stay; never rebuild in place). After the first night (or on the night box,
  `/data/floor/rt/<new key>`):
  - `ok.json` `layout` = `rt-5`;
  - `grep -c '<!--' lab/vendor/openyam_bench/models/openyam_arm_kinematic.urdf` = 0;
  - `grep -ci 'real robot' -r lab` = 0;
  - `debt.json` has no `models/*.urdf` entry; protocol.py lists `sim` only (the RPC names);
  - `rust-<key>/replay.py` line 1 is the new sentence; `rust-<key>/KEY.json` has no `/home`.
  Scratch proof on the devbox (not the live rt dir): rt 93f9b62d6053 + rust 989d3b5662b6 built, and lineage 9's
  night-0 library 677fcd12 passes the code gate (build, clippy, tests, replay on staggered logs): see the handoff.
- **The rehearsal (jh-rehearse) must exercise**, with the patch and both keys:
  - a night that reads /opt/lab and the shift logs (the rt-5 mirror is built; the staggered logs are written;
    Jane's tools and the replay read them);
  - the ship gate's refusal: plant a vocabulary word in a comment of the library Jane offers (a test hook or the
    fake agent of night/tests), and see the gate answer "use wording the lab does not allow ... <file>:<line>", the
    night fix it and the library ship;
  - the night-output event: a report with "the twin" reports nothing.
- **Tests:** `timeout 600 python3 -m unittest night.tests.test_veil_scrub scripts.tests.test_l10_boundary` (the combined
  patch applies to main; lineage 9's digest unchanged without it; staggered properties;
  grid = main byte for byte).
- **Not changed (D110 ruling 6):** the checker module `learning.novel.judges` (lineage 11: a neutral name with an
  alias, see the handoff) and the D46 night-clock mismatch. Jane's 9 "simulated clock" remarks in lineages 7-8 are
  all about her own night `date` against her work, none about the floor (`era2/veil-scrub-clock.md`).

## Addendum 2: the reference arm gets lanes of its own (jh-ref-lanes, branch `l10-refarm-lanes` f8cad2b; merged by era2-freeze-l10)

Lineage 9's reference arm (F_ref, D83) starved behind generation 1 for an hour (a speculative job never dispatches while
a lineage job waits); lineage 8 lost its reference score the same way. **Lineage 10's arm may not starve.** No change
to the exam or the digest.

- **When:** right after generation 0's round (stage.refarm.maybe_spawn, as today), in its own unit
  `jh-refarm-lineage-10` (survives a pack restart, re-adopted by later rounds), **on its own booked lanes**: Era-2
  scoring-class boxes holding lineage 10's lab tree (`~/jh/lab/ff45e74`) beside their READY tree. The result
  (`/data/jane-hegemon/reference/results/lineage-10.json`) is due before generation 1's verdict.
- **What the operator does before generation 0's round ends (best: before lineage 10 starts):**
  1. book lanes on such boxes (`python3 scripts/era2_box.py book --worker hegemon --box <id> --lanes <n> --minutes 120
     --lab-commit ff45e74 --purpose "lineage 10 reference arm"`, then `extend` until the result exists). The ff45e74 tree is
     beside READY on f3-s2-1, f1-known-1, f3-known-2, f7-known-1, f7-s2-1, f6-s2-1, pool-1, pool-2 (g7.8xlarge = scoring
     class: the f*- boxes). Size: lineage 9's arm ran 49 cells in 33 min on 4 lanes; lineage 10's first-time dev block
     is about 128 cells: 4 lanes for about 90 min.
  2. write `/data/jane-hegemon/driver/refarm-boxes-lineage-10.json` = `{"<box id>": <lanes>, ...}`. The spawn then
     starts the arm with `JH_REFERENCE_ARM_BOXES=@<that file>` (stage.refarm.boxes_file): only those lanes, an ordinary
     (not speculative) job, the boxes' additional lab tree, never READY.json touched, never a lineage lane.
- **If the arm started without the file** (written late): `systemctl --user stop jh-refarm-lineage-10`, write the file,
  and start it by hand exactly as lineage 9's was resumed (`/data/jane-hegemon/diag/l9-reference.md` "Provenance":
  `JH_REFERENCE_ARM_BOXES=@<file> python3 -m stage.refarm run --lineage 10 --exam pack/exams/lineage-10.json --ref
  /data/jane-hegemon/reference/ref-r1rs-2c7c6cb5` in a unit of the same name; same job id, it resumes its state).
- **Fallback** if this code were not on main: the operator procedure of `/data/jane-hegemon/diag/l9-reference.md`.

## D114 hand-over: the two RTX PRO 6000 boxes leave lineage 10's lanes (by hand; era2-freeze-l10 chose D114 option b)

From lineage 10 every scored cell runs on RTX PRO 4500 g7.8xlarge (D114 rule 2). The lanes scheduler cannot send only
some kinds of work to a box (routing by kind of work is lineage 11), so lineage 9's two RTX PRO 6000 boxes
(jh-jh-l1-1 i-076da6f53950cf624, jh-jh-l1-5 i-09888443a3871c7f9, g7e.4xlarge, 4 lanes each) leave the lineage's
campaign. `lineages/lineage-10/capacity-plan.json` = 72 lanes (12 x g7.8xlarge), the GPU named. They never sit idle
(D114 rule 6): they go to the Era-2 pool.

1. **As soon as lineage 9 has ended** (jane-lineage-9 inactive; its final's lanes done), ideally before lineage 10's
   first lanes, Hegemon or the hand-over worker he names, from the live checkout:
   `cd ~/src/jane-hegemon && AWS_PROFILE=exowatt-sso timeout 1200 python3 lineages/lineage-10/d114-tools/handover.py`
   (dry run: every check), then the same with `--apply`. It refuses while lineage 9 runs or any of our lanes runs
   on either box (if lineage 10's gen 0 already put lanes there, wait for them to finish: never kill a scored lane).
   It writes `$FLEET_DIR/launch-types.json` = `{"jh-l1": ["g7.8xlarge"]}` (the warm pool never launches a g7e box into
   jh-l1 again) and moves both boxes to campaign `jh-era2-pool6k` (lane-pool tag + fleet state record under the
   fleet lock, through the fleet's own guard). Nothing is stopped, started or killed.
2. **Right after** (the Era-2 hand-over worker): one line each in `/data/jane-hegemon/era2/box-share.txt` and
   `/data/jane-hegemon/era2/BOXES.md` ("jh-era2-pool6k: jh-jh-l1-1 + jh-jh-l1-5, us-east-2 g7e.4xlarge RTX PRO 6000,
   4 lanes each: iteration only (era2_box.py refuses --final), first D114's way-back test, then authors' smokes, dry
   runs and rehearsals; never a FINAL record, never an exam lane"); lab trees:
   `python3 -m stage prepare --box <id> --lab-commit 0c2757a` then `--lab-commit ff45e74` (READY = ff45e74; with
   `JH_EXAM=pack/exams/lineage-10.json` in the environment so the bundle is lean); then
   `JH_EXAM=$PWD/pack/exams/lineage-10.json python3 -m stage purge-packages --box <id> --authoring --sealed-of
   pack/exams/lineage-10.json --verify` must exit 0 before any cell (D108 rule 12).
3. **First job: D114 rule 5's way-back test** during lineage 10's generation 0: one run per task of D109's eight-run
   proof on a 6000 box under the paused boot, the same cells and seeds as the 4500 runs (diag/paused-boot.md table
   "(a) + (b)": T461 v:jam hard 960063, T917 nominal reg 960017, T932 nominal reg 960000, T972 nominal reg 960000,
   T911 nominal reg s960000 with library 4e311201), runner `/data/jane-hegemon/scratch/jh-paused-boot/pb_run.py`
   (build / libspecs / setup / enqueue / lane with LAB_BOOT=paused), compare with `pb_cmp.py` and
   `lineages/lineage-10/paused-boot-tools/counts.py`. Same outcomes -> the kinds may mix again from lineage 11.
   Until it has passed, the reference arm and the D112 re-records stay on RTX PRO 4500 boxes.
4. An idle 6000 lane for more than 30 minutes is a fault to report (D114 rule 6).
- Conformance (D114 rule 4): a row that refuses a scored cell on another model needs per-cell validity in
  stage/lanes.py (a dispatch path) and goes to lineage 11; in lineage 10 rule 2 is held by the capacity plan, the
  campaign move and launch-types.json.

## The order on the night

Rewritten by era2-freeze-l10 (Nov 24, ~11:10Z), line by line what happens; the working log with every result is
`/data/jane-hegemon/era2/freeze-l10.md`. **Nothing here holds a lineage**: the driver runs 9 -> 10 by itself.

1. **Already on main** (each push: lineage 9's digest acde8da4dc8fe2ab and check-ready PASS before and after):
   - fd4e6db, 6b5d681 `scripts/era2.py` (plan --step 2 --allow-short, notes 25-26, D111 cuts that survive the driver's
     graduation, era2.withdrawn, era2.sealed_cuts_file); b81c71c `l10-conformance` + `d105-gate`; 56ef4d5 era2_box.py
     shutoff tag tied to bookings; **b09f4f0 `pack/exams/lineage-10.json` + `pack/ADOPTION-RULE.lineage-10.md`** (the
     first version: from here on the driver can never copy lineage 9's exam). The exam is rebuilt at the cut-off.
   - `/data/jane-hegemon/driver/night-remote-lineage-10.json` (jh-night from generation 1, as lineage 9).
2. **P1, in Hegemon's window (restarts the driver):** `scripts/lineages.py` = the final runs with the lineage's pinned
   JH_SRC_REF (until now `lineage.sh final` took the live HEAD) + `world-marker.patch` + `libscan-hook.patch` +
   `sealed-purge.patch` (with test fakes and a block test). The restart also loads main's `scripts/era2.py` into the
   driver (it caches the module): without it the boundary would rotate with the old code (no cuts after graduation).
3. **P2, right after P1:** `l10-narrow`, `l10-cell-bundle`, `l10-paused-boot` (code only, key-gated), the reference
   arm in its own unit (lineage 10+), the night box's /usr sync fix, the kit's last sealed-id mentions, a test fix.
   After P1 lineage 9 reads none of it (lanes pinned 1ba3aae, final pinned, no night/ file, no runtime-key input).
4. **The cut-off** (Hegemon: lineage 9's generation-1 nights have ended): tasks READY on main then are the exam's.
   **P3:** `l10-veil-scrub` + the folded `boundary.patch` (vlm cells + narrow night order + D110's frozen veil hunks)
   + the final `pack/exams/lineage-10.json` and rule (rebuilt: `era2.py plan --step 2 --allow-short` from that main,
   B's D111 table, the keys that passed their proofs) + `FREEZE.md`.
5. **Lineage 9's verdict at generation 1, then its final if promoted** (pinned bundle). Nothing to do.
6. **The driver's boundary** (no human step): 3b applies `boundary.patch` and commits it; 4 graduates into the
   hand-written exam (lineage 9's known + first-time dev; its 4 sealed tasks: the Vault's ft-carry if retained, the
   final's release if promoted; T915 withdrawn by era2.withdrawn; D111 cuts re-applied, the sealed ones from
   `era2.sealed_cuts_file`); 5 keeps the hand-written rule; 6 live sync + checklist; the freeze (Vault draw,
   digest) then the D108 rule-12 sealed purge over every running box (**rc != 0 blocks the start, retried hourly**:
   no sealed-task cell may run on any box of ours around the boundary); start; the world marker.
7. **By hand at the boundary (Hegemon), none of them holds the lineage:**
   - P4: `l10-tenant-rule` (dry run 10:58Z clean: 8 of 8 Era-2 boxes DEFER -> "busy (ours)", none idle);
     `timeout 900 python3 scripts/tenant_dryrun.py --prefix jh-era2-` from a worktree at the branch, then merge.
   - If `task_packages: per_cell` ships: the jh-l1 old-bundle purge, after lineage 9's final and before lineage 10's
     generation-0 gate: `cd ~/src/jane-hegemon && JH_EXAM=$PWD/pack/exams/lineage-10.json timeout 3600 python3 -m
     stage purge-packages --campaign jh-l1` (no `--keep-want`). Without it the per-cell conformance row reports
     the old bundles as history (CONFORMANCE-REVIEW); it does not hold.
   - Read lineage 10's first rt dir (D110 section above) and the first `libscan` events.

## What lineage 10's exam looks like

See `lineages/lineage-10/FREEZE.md` (written at the freeze) and, until then, the dry builds in
`/data/jane-hegemon/era2/freeze-l10.md`. The 07:20Z dry build that stood here is superseded (it predates the short-step
override, D99 notes 25-26 and D111).

## Jane's fallback route (jh-jane-route, Nov 24): NOT in lineage 10, needs Felipe

The overseer's order after the 09:03-09:12Z gateway outage: a direct route to the same model, used only when the
gateway is down. Verdict: **NEEDS FELIPE, nothing built, nothing to merge.**

- Same model and parameters: shown. `claude-opus-5-5` -> `opus` -> `bedrock/converse/global.anthropic.claude-opus-5-5`,
  us-east-1, account 340752802981. LiteLLM 1.95.0's request body equals a direct Converse body, and one identical
  request sent both ways gave usage 36/4/40 and the same reply.
- No credential exists that a lane may hold. `praxis-lab-box` and `devboxes-box` have no bedrock:\*, and Secrets
  Manager holds no Bedrock key.
- The ask, the evidence and the design if granted: `lineages/lineage-10/jane-route.md` on branch `l10-jane-fallback`
  (record and probe tools only, no code).
- Lineage 10 therefore keeps lineage 9's behaviour: gateway only. A gateway outage again blocks L2-on launches and can
  end running cells invalid ("jane unreachable"). Every lineage-10 report that counts invalid cells says so.

## What is NOT in lineage 10

- The look layer: objects level 7, render level 8 (D99 notes 20, 21, 23).
- The imx678 feed (`feed-imx678.patch`) and the camera paragraph (`agent-camera.patch`) (notes 21, 23).
- Canary v3 (note 19). The canary's bar is unchanged (note 23).
- A fallback route for Jane's realtime call (needs Felipe: a Bedrock grant for lane boxes; see the section above).

## Every lineage-10 report carries

- "Jane's camera feed is noisier and softer than the real camera's." (D99 notes 20, 21, 23)
- Pick-and-place is **not comparable across the `world-l10` marker**: "new physics: pick-and-place about 0.04
  to 0.07 easier (81 against 77 and 72 of 96)". Generation 0's measure of lineage 9's champion on the new world
  replaces this estimate. (note 22)
- "The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more
  faithful, not easier by design." (overseer, Nov 24 07:06Z)

## Decisions for Hegemon (status Nov 24 ~11:10Z, era2-freeze-l10)

1. The short step: decided by D107 rule 2: `era2.py plan --step 2 --allow-short --why TEXT` (main fd4e6db), recorded in
   the exam's `era2.short_step`. Settled.
2. Families 1, 3, 7: each now has one READY first-time task (T919, T934, T977) besides lineage 9's carried tasks;
   follow-on authors may add more before the cut-off.
3. T915: withdrawn (D99 note 24; `era2.withdrawn`), whatever the Vault's carry or the final's release brings.
4. The lineages.py commit (world marker, libscan hook, sealed purge, the final's pin): P1, in Hegemon's window.
5. Open: which keys ship (per_cell: the rehearsal; lane_boot: jh-paused-boot's proofs, D109 rule 3).

## Known small builder fault (not fixed)

- `era2.dollar_terms` records `from` = lineage 9's already-raised value, so lineage 10's exam loses the original
  dollar figures from its record (they stay in lineage 9's exam). Cosmetic.
