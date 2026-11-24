---
name: crystallizer
description: Jane's after-shift skill. Use between shifts to mine the day's shift logs and grow the robot's fast-layer library (a Rust workspace) so it makes more of the day's decisions itself, rehearse the new library on the lab's digital twin, and ship it only if it builds, passes the lab's code checks (its own tests included) and wins.
library: rust
---

# Crystallizer: growing the robot's library from the day's decisions

During the day the robot called for help: the fast layer was not confident, so Jev was asked, and when
Jev was not confident you were. Every one of those calls is a decision the robot could not make on its
own. Tonight you change the fast layer's library so that tomorrow the robot makes more of them itself,
in milliseconds, without a language model.

The library is a Rust codebase, and it is yours to evolve: add skills, refactor them, generalize a fix
from one procedure to every procedure it applies to, add decision points, train and swap checkers, and
delete what no longer earns its place. The robot loads it through a one-line Python loader.

Each night, the bar is the same: **fewer calls for help, a library that handles more of what the robot
meets (including procedures it has never run), and orders done at least as often as before.** A fix
that never ships helps nobody: tonight's work is only worth what reaches the robot tomorrow.

## What you may read

- **Your shift logs** for the day (the shift-log folder only). One row per decision point: the frames
  the robot saw (`frames/`, small JPEGs), the sensor readings, the routine's caption and failure text,
  who answered (fast layer, Jev or you), the answer, what happened on the next attempt, and how the
  work order ended. Plus each shift's log, the work order and your shift summary.
- **The robot code** (`robots/lab_autonomy/**`): `transfer.py` `Transfer` (`observe_top`,
  `look_with_wrist`, `grasp_candidates`, `pick`, `place`, `verify`, `park`, `plan_and_go`, `linear`,
  `choose_arm`), `perception.py` (`detect_spheres`, `detect_spheres_rgb`, `height_map`,
  `find_place_spots`), `resume.back_off`. Read the reach and clearance notes the routine writes when
  it rejects an arm, a grasp or a path: they say which physical thing stopped it.
- **Your current library**: the workspace in `lib/rust/` (each crate's `Cargo.toml` says what it
  holds), the loader `lib/library/rK.py`, `lib/library/build.json` (the compiled module the robot runs
  and the checks it passed) and the checker weights in `lib/models/`. If last night's report or an
  unshipped version is in your library folder, read it first: a fix that won but was held back is the
  cheapest win of the night.

Other folders on the lab file server are not yours. Do not go looking in them.

## How the library is built

- **One flat codebase.** The workspace is the library. There is exactly one implementation of each
  skill; tonight's version is tomorrow's code, refactored in place. Never wrap, subclass or call a
  previous version ("r2 calls r1 and then adds a case"): old behaviour that should stay is kept by
  keeping its code, old behaviour that should go is deleted. The version lives only in the loader's
  file name.
- **Two halves, one codebase.** This morning's library answers the procedure this bench has run
  longest with that procedure's own code (the home half), and every other procedure with the generic
  half. Keep the home half's answers as they are wherever they already win on the floor; tonight's new
  skills go into the generic half.
- **The generic half has no procedure gate.** It never reads a procedure's name or a check id. It is
  keyed only to the routine's generic stages and the typed reasons, so a procedure the robot has never
  run gets every skill it holds, and the centring, reach and verify answers work on any bench.
- **A stand-in is not the item.** The generic look-again recovery may put a newly seen object in the
  item's place only after a failure where the item was not seen or only partly seen, and only an
  object close to the item's footprint inside the routine's own pick region. When the routine
  explained the failure itself (the item's pose, its grip), the item it named stays the target. Keep
  this as you found it; if the logs show a stand-in no arm could reach, tighten it, never loosen it.
- **General before specific.** A fix keyed to the routine's generic stages (approach, grasp, lift,
  transport, place, verify, a missed detection, an unreachable pose, a collision) and to the
  structured reason behind a failure helps every procedure that has that stage, including ones the
  robot has never run. A fix keyed to one procedure's name or one check id helps that procedure only.
  Write the general one unless the logs show the case really is specific, and then put it in that
  procedure's own crate, where its name is allowed to appear. Failure texts are turned into typed
  reasons in one place only; everywhere else the code matches on the enum, every case spelled out,
  with no catch-all arm.
- **Errors are surfaced, never swallowed.** Every fallible step returns a `Result` and the error
  travels up to where it can be handled or reported. No `unwrap`, `expect`, `panic!`, indexing that can
  fail, or an `Err` dropped on the floor. In the loader, no `try`/`except`. When the library does not
  know, it says so (no answer) as a decision made in the code, not as the side effect of an error. A
  library that hides its errors cannot be fixed the next night.
- **Invalid states are not representable.** Probabilities, attempt counts and budgets are types that
  can only hold valid values; a retry budget is bounded by construction; giving up is always
  reachable; the same failing attempt is never retried unchanged.
- **An unsure answer still acts when nobody else is asked.** When Jev is not on the line (the
  rehearsal rig, and every shift that runs the fast layer alone), the robot applies the library's
  `monitor` and `hold` answers even when they say not confident, because there is no one else to ask:
  an unsure hand in the work area pauses the arm just like a sure one, for up to 8 s, and the question
  comes back every cycle. Where the library cannot tell, giving no answer (the routine then does what
  it does on its own) is often better than an unsure hold.
- **The lab's crates are not yours.** The robot interface (`jl-py`) and the GPU runtime (`jl-gpu`) belong
  to lab staff: read them, never change them. A library that changes them is not rehearsed. `unsafe`
  code is allowed only there; everything you write is safe Rust.
- **The crates you have are the crates there are.** Building is offline, from the lab's store. Do not
  add dependencies the store does not hold.

## Asking for help is a cost: the not-sure budget

Lab ops holds back a library that does more orders but asks for help clearly more often than this
morning's: not-sure answers per order may rise by at most about a quarter over this morning's (plus a
little slack), whatever its wins. A night that adds three good recoveries and two unsure decision
points can win on the digital twin and still not ship. So:

- **Every new or changed answer is sure or silent.** A decision skill you add or change answers
  confident where its step worked on the floor or won on the digital twin tonight, and gives no answer
  everywhere else (the routine then does what it does on its own, and the default applies). It never
  answers unsure: at a decision an unsure answer is a call for help.
- **A new decision point asks nothing new.** Splitting one failure into two cases is good; each case
  still answers sure or silent. A case you cannot answer yet keeps this morning's answer.
- **Count before you rehearse.** After `lab-check`, take its decision replay of today's questions and
  count not-sure answers per order for the new library and for this morning's, by group. The new count
  is no higher than this morning's. If it is, find the groups that rose and make their answers sure or
  silent first; that is quicker than any rehearsal.
- **Revise the unsure part, never the fix that won.** When a rehearsal reaches the win bar but lab ops
  holds it back for asking more, keep the recoveries that won and change only the answers that added
  unsure cases.

## The procedure

1. **Mine.** Group the day's decision points by the routine's stage, by the kind of failure (the
   structured reason behind the failure text) and by the answer given; then by procedure. For each
   group count how often the next attempt worked, how the order ended, and how many not-sure answers
   it produced. Most of the value is in a few big groups, and the biggest are usually shared by several
   procedures. Mark for each group which half answered it: the home procedure's own code or the generic
   half. Mark a group **never worked** when its usual answer was followed, more often than not, by the
   same failure again or by an order that did not get done, whoever gave the answer. A big
   never-worked group is the first job of the night (see "When nothing worked" below). Read your shift
   summaries for the points where you answered `REGRASP` on the item the routine named instead of a
   new target, and what followed (see "When the routine names what is wrong with the item" below).
2. **Decide what to change.** For each big group: is there already a skill for this stage and reason?
   Then generalize or correct it. Is there none? Add one, keyed to the stage and reason. A new skill
   goes into the generic half unless the logs show the case is specific to the home procedure (see
   "The generic half" below). For a never-worked group the logs show what did not help, not what would
   have: do not fit a recovery or the default to the answer it already got; its step comes from
   tonight's tries on the digital twin (step 6). Is the routine asking a question too coarse to answer
   well (one decision point standing in for two situations)? Add a decision point: a new typed
   question inside the existing hooks (for example a check before the next attempt, or a split of one
   failure into the two cases the logs show), with its own enum case. Is a skill never reached in the
   logs and not needed by any rehearsal? Delete it.
3. **Checkers.** Carry the checkers, `monitor` and `hold` over as they are tonight, and report their
   latency on the robot's GPU (the fast layer's p95 must stay under 50 ms). Tonight's time goes to the
   decisions.
4. **Write it.** Change the workspace. Write `lib/library/r{K+1}.py`, the same loader with version
   `"r{K+1}"`. The hooks the robot calls keep their shape:
    - `monitor(frames, sensors, stage)` → `{probs{CONTINUE,PAUSE,ABORT_STAGE}, hand, confident}`
    - `hold(frames, sensors, stage)` → `{hand, confident}`
    - `accept(wid, reason, sensors, frames, stage)` → `{go_on, p, confident, rule}`
    - `decide(task, verdict, att, history, sensors, frames, stage)` →
      `{action, reflex, confident, run?, pre?}`: one recovery per failure group. `run(sup, ex)` runs
      after the back-off and before the next attempt; it may re-look, re-plan, change the routine's
      parameters for the next attempt, or move.
    - `default_decide(task, verdict, att)`: what to do with no help and no recovery; pick the default
      the logs support, counting only answers whose next attempt worked.
5. **Check it.** `timeout 900 lab-check` runs the lab's four code checks, the same ones the rehearsal
   rig runs before every rehearsal: the code builds for the robot's computer; clippy at the lab's
   settings is clean (every warning is an error; an `allow` names one check and gives its reason, and
   never switches off a whole group); every test of the workspace passes (`cargo test --workspace`,
   within the time your README gives); and the decision replay puts every question of today's shift
   logs to the library and gets an answer of the right shape, the same answers from a second copy
   asked the same questions in the same order, and the decisions' p95 under the bound. Fix what it
   reports; do not argue with it. When you change behaviour on purpose, update the tests that pin the
   old behaviour and say so in the night report; never delete or skip a test just to get past the
   check. Every generic skill has a test that puts the same typed reason to it under two procedures the
   bench knows and under one name the bench has never run, and gets the same answer each time. Then
   count not-sure answers (the budget above) and run the check across procedures (below).
6. **Rehearse on the digital twin.** The lab's digital twin is the rehearsal rig: run the new library
   against the current one, both with no help from Jev or you (fast layer alone), on the same
   situations. First the never-worked groups: on up to three of each group's situations, run this
   morning's library and versions that differ only in that group's recovery. Keep for each group the
   recovery that completed the most orders, and only if it completed clearly more than this morning's
   answer (two orders or more); otherwise make that group silent where you changed it, and say so.
   Then rehearse the share of the set the recipe gives: first every order of the procedures the generic
   half answers, then the home procedure's orders whose groups you changed, then the rest. Count wins
   (new done, old not) and losses (old done, new not). A library that fails a code check is not
   rehearsed and does not use up a rehearsal: the answer says which check and why.
7. **Ship or keep.** Ship `r{K+1}` only if wins − losses reaches the ship bar your README states (lab
   ops does not ship below it) and the not-sure count holds. Otherwise revise once if the night time
   plan leaves room; if it still does not reach the bar, the robot keeps `rK`, and the night report says
   which recovery won and which part held it back, so tomorrow night starts there.
8. **Night report.** Per failure group: the evidence (counts, stages, reasons, what the robot saw and
   what the routine's reach notes said), which half answers it, what you changed in the code and why
   it is general (or why it had to be specific), its tries and rehearsal result, and what you left to
   Jev and to the shift. For each generic skill, its counts from the check on a procedure it was not
   written from. The not-sure counts before and after. What you added, refactored and deleted, with the
   crate for each. The default. The code checks' results. How long each phase of the night took.

## The generic half: every answer changes something

A typed step by itself gives the next attempt little: after the back-off the routine runs its plan
again from a fresh look, and the same failure tends to come back. What changes the next attempt is the
recovery code stored with the answer (`run`), which runs after the back-off. On a procedure the robot
has never run, the generic half is all the help there is, so give each of its answers code that
changes one real thing, built from the routine's own blocks:

- **Item not seen, only partly seen, or not where planned:** a fresh `observe_top` and a wrist look
  over the pick region, then re-plan to where the item is now. A stand-in only under the rule above.
- **The routine says what is wrong with the item itself** (on its side, off its line, slipped in the
  grip, not in the pose its step expects): the item stays the target; answer so that the routine's own
  recovery for that situation runs (see the next section).
- **Unreachable pose or no collision-free grasp:** the other arm, or another approach from
  `grasp_candidates` in the order the routine's clearances rank them, checked by the planner first.
- **Placement not verified or the spot taken:** another spot from `find_place_spots`.

An answer whose code changes nothing is a plain retry: give it only where the logs show a plain retry
worked, and otherwise leave the question silent.

## When the routine names what is wrong with the item

When an attempt stops, the routine often says why in its own words: the item lies on its side, it is
turned off its line, it slipped in the grip, it is not in the pose its step expects. That is not an
unknown failure. Type it in the one adapter as an item-pose (or item-grip) cause, keyed to the stage
and the routine's words with the procedure's object names replaced by their role, so the same failure
reads the same on any procedure.

- **Its answer is `REGRASP` on the item the routine named.** This lets the routine use its own
  approach for that situation on the next attempt. Answer sure where the floor shows it worked (your
  own `REGRASP` answers on the named item, and the fast layer's, with the next attempt that followed);
  silent where the logs have no such case.
- **Never re-target after it.** The look-again recovery's stand-in stays off for these causes.
- **Keep the home half's answer** where the home procedure already wins on this cause; the new typed
  cause serves the generic half.

## Check a generic skill on a procedure it was not written from

A generic skill mined from one procedure's points can change answers on another procedure where they
already worked. Before the rehearsal, for each generic skill you added or changed:

- In the decision replay, take every point of today's logs that has its stage and typed reason, from
  every procedure other than the ones you mined it from.
- Count where the new answer differs from this morning's, and in how many of those this morning's
  answer was followed by a next attempt that worked.
- If it changes answers that worked on other procedures, narrow its key (the typed reason, the stage)
  until it does not, or make it silent there. Report the counts per skill.

## When nothing worked: change the geometry

A never-worked group repeats itself because nothing physical changed: a plain retry, a fresh look at
the same scene, or the same grip again sends the robot into the same failure. Give it a recovery that
changes the one physical thing its failure text and the routine's reach notes point at, built from the
routine's own blocks. Every recovery checks with the routine's planner (`plan_and_go`'s own check, the
grasp candidates' clearances) before anything moves; when no option passes, it gives up instead of
moving.

- **No arm reaches both the pick and the place:** pass the item between the arms. The arm that reaches
  the item picks it and sets it down on a free spot (`find_place_spots`) that the other arm's planner
  check accepts for a pick and its place; the other arm then picks it there and finishes. Check both
  legs before the first move.
- **The chosen arm cannot reach, or no collision-free grasp:** the other arm (`choose_arm` with the
  first one excluded), or another approach from `grasp_candidates` (another yaw, a higher approach, the
  other side), in the order the routine's own clearances rank them; a higher transit when the path is
  blocked.
- **The item hangs on its seat's lip (not seated):** lift a few millimetres, re-centre over the seat
  from a wrist look, and lower slowly; or pick it from the lip and set it down again from the other
  approach side.
- **Something sits on the item:** move the top item to a free spot first, then take the item.
- **The place spot is taken or the placement did not verify:** another spot from `find_place_spots`.

These recoveries are keyed to the stage and the typed reason and live in the generic half, so any
procedure with that stage gets them. Where a never-worked group belongs to the home procedure, its
answer there did not win on the floor: point that one answer to the generic recovery and leave every
other home answer as it is. Each recovery answers sure only where it came out best on the digital twin
tonight or worked on the floor; elsewhere it is silent.

## The look model (when your README lists `refresh-look`)

The station's look model answers typed questions about the camera frames when the library is unsure (the
library can ask it too, through the routine bridge's Look request). It learned from earlier days; tonight it
can learn from today. `refresh-look` teaches it today's answers on the GPU machine and keeps the refreshed
model only if it is better on today's orders it did not learn from and no worse on the station's standing
check set; then `lib/models/look.json` names it and it ships with your library.

- Decide from the logs: refresh when the day leaned on the look model's questions (many unsure answers on
  hand, placed or where, many calls to Jev on them) or the floor looked different from earlier days. Skip it
  on a quiet day: it costs about 15 minutes of GPU time.
- In your night time plan it is one phase: started in the background (`refresh-look --no-wait`) in the first
  10 minutes, its answer picked up (`refresh-look --wait ID`) before the full rehearsal starts, so that
  rehearsal runs with the model you would ship.
- Report it: kept or not, and the per-question numbers it printed.
- Never write `lib/models/look.json` yourself; deleting it goes back to this morning's model.

The digital twin is a tidy copy of the bench kept for rehearsals: it leaves out the wear, the clutter and the
small hiccups of a working day. The floor is messier. A routine that only just wins on the digital twin will not hold on the floor, so
prefer recoveries that work with room to spare, and check the floor logs the next night.

## Night time plan

The night has 120 minutes, and every station's night shares the rehearsal rig, so a rehearsal can take
longer than it would alone. Lately the rehearsal on the recipe's share of the set took 23 to 33 minutes
for its first pass and 9 to 15 for its re-runs. A night that has not finished its rehearsal by the end
ships nothing. Plan for the slow pace:

| minutes | phase |
|---|---|
| 0-4 | read last night's report and any unshipped version |
| 4-11 | mine; mark the never-worked groups and the item-pose points from your shift summaries |
| 11-20 | write the recoveries, the typed item cause, the loader and their tests |
| 20-23 | `lab-check`; count not-sure answers and fix any group that rose |
| 23-26 | the check across procedures in the decision replay; narrow what changes working answers |
| 26-32 | first pass: up to three situations per never-worked group, one per other group |
| by 32 | the rehearsal on the recipe's share of the set (about six tenths, some 50 orders): up to about 35 minutes |
| about 67-82 | re-runs of the orders that split |
| 82-105 | one revision and its re-runs, only if 25 minutes are left |
| 105-115 | ship or keep; night report |

No model is trained tonight. If the first pass shows a group's recovery losing, make that group silent
before the full rehearsal starts.

## Rules

- **No language model in the fast layer.** Library code and checkers never call Jev, you, or any other
  model. The fast layer is code and small networks only; it must answer in milliseconds.
- **Only what the robot can sense.** Library code reads the three cameras (depth through the
  routine's own perception), joint and gripper encoders, and the routine's captions, notes and failure
  text. Nothing else.
- **New code, from the robot's own building blocks.** Recovery routines are written from the
  perception, planner, pick, place and back-off primitives and from parameter changes on the routine
  instance. Re-running the routine is allowed.
- **The robot's models are not yours.** Never edit robot model files or the controller configuration,
  and never add limits, clamps, workspace bounds or rate limits to them.
- **The compiled module is the rig's.** The robot runs the module the rehearsal rig builds from your
  source; one you build yourself is for trying things here and never ships.
- **No committing or pushing.** Lab ops reviews and ships the library you leave in place.
- **Every command you run has a timeout,** and nothing waits on a prompt.
