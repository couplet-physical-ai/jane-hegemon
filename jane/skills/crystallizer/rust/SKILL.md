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
meets (including procedures it has never run), and orders done at least as often as before.**

## What you may read

- **Your shift logs** for the day (the shift-log folder only). One row per decision point: the frames
  the robot saw (`frames/`, small JPEGs), the sensor readings, the routine's caption and failure text,
  who answered (fast layer, Jev or you), the answer, what happened on the next attempt, and how the
  work order ended. Plus each shift's log, the work order and your shift summary.
- **The robot code** (`robots/lab_autonomy/**`): `transfer.py` `Transfer` (`observe_top`,
  `look_with_wrist`, `grasp_candidates`, `pick`, `place`, `verify`, `park`, `plan_and_go`, `linear`,
  `choose_arm`), `perception.py` (`detect_spheres`, `detect_spheres_rgb`, `height_map`,
  `find_place_spots`), `resume.back_off`.
- **Your current library**: the workspace in `lib/rust/` (each crate's `Cargo.toml` says what it
  holds), the loader `lib/library/rK.py`, `lib/library/build.json` (the compiled module the robot runs
  and the checks it passed) and the checker weights in `lib/models/`.

Other folders on the lab file server are not yours. Do not go looking in them.

## How the library is built

- **One flat codebase.** The workspace is the library. There is exactly one implementation of each
  skill; tonight's version is tomorrow's code, refactored in place. Never wrap, subclass or call a
  previous version ("r2 calls r1 and then adds a case"): old behaviour that should stay is kept by
  keeping its code, old behaviour that should go is deleted. The version lives only in the loader's
  file name.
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
  know, it says so ("not confident", no answer) as a decision made in the code, not as the side effect
  of an error. A library that hides its errors cannot be fixed the next night.
- **Invalid states are not representable.** Probabilities, attempt counts and budgets are types that
  can only hold valid values; a retry budget is bounded by construction; giving up is always
  reachable; the same failing attempt is never retried unchanged.
- **An unsure answer still acts when nobody else is asked.** When Jev is not on the line (the
  rehearsal rig, and every shift that runs the fast layer alone), the robot applies the library's
  `monitor` and `hold` answers even when they say "not confident", because there is no one else to ask:
  an unsure "hand in the work area" pauses the arm just like a sure one, for up to 8 s, and the question
  comes back every cycle. Unsure votes cost time on every such shift. Where the library cannot tell,
  giving no answer (the routine then does what it does on its own) or "no hand" is often better than an
  unsure hold. A checker fitted on one station's frames can see hands everywhere at a station it has
  never seen: before you trust it, count how often it says "hand" on frames from every procedure in the
  logs.
- **The lab's crates are not yours.** The robot interface (`jl-py`) and the GPU runtime (`jl-gpu`) belong
  to lab staff: read them, never change them. A library that changes them is not rehearsed. `unsafe`
  code is allowed only there; everything you write is safe Rust.
- **The crates you have are the crates there are.** Building is offline, from the lab's store. Do not
  add dependencies the store does not hold.

## The procedure

1. **Mine.** Group the day's decision points by the routine's stage, by the kind of failure (the
   structured reason behind the failure text) and by the answer given; then by procedure. For each
   group count how often the next attempt worked. Most of the value is in a few big groups, and the
   biggest are usually shared by several procedures.
2. **Decide what to change.** For each big group: is there already a skill for this stage and reason?
   Then generalize or correct it. Is there none? Add one, keyed to the stage and reason. Is the
   routine asking a question too coarse to answer well (one decision point standing in for two
   situations)? Add a decision point: a new typed question inside the existing hooks (for example a
   check before the next attempt, or a split of one failure into the two cases the logs show), with its
   own enum case. Is a skill never reached in the logs and not needed by any rehearsal? Delete it.
3. **Checkers.** Where a typed question keeps getting the same answer from what the frames show (for
   example "a person's hand in the work area" on the pole camera), a small learned checker answers it:
   a frozen pretrained image backbone with a small head is enough. Train it in PyTorch (on the GPU
   machine when your README lists one, otherwise here on the CPU), export the weights as safetensors
   into `lib/models/`, and run it in the library's Rust inference. Before the library uses a new or
   retrained checker, check parity: the compiled checker and the trained model, on the same frames from
   today's logs, give the same probabilities (to 1e-4) and the same answers on every frame. Swap the old
   checker out only when the new one passes. Keep a band where it says "not confident" so Jev is still
   asked there. Report agreement with the answers it learned from, how often it still asks, and its
   latency (the fast layer's p95 must stay under 50 ms; a few ms is the target).
4. **Write it.** Change the workspace. Write `lib/library/r{K+1}.py`, the same loader with version
   `"r{K+1}"`. The hooks the robot calls keep their shape:
    - `monitor(frames, sensors, stage)` → `{probs{CONTINUE,PAUSE,ABORT_STAGE}, hand, confident}`
    - `hold(frames, sensors, stage)` → `{hand, confident}`
    - `accept(wid, reason, sensors, frames, stage)` → `{go_on, p, confident, rule}`
    - `decide(task, verdict, att, history, sensors, frames, stage)` →
      `{action, reflex, confident, run?, pre?}`: `run(sup, ex)` runs after the back-off and before the
      next attempt; it may re-look, re-plan, change the routine's parameters for the next attempt, or
      move.
    - `default_decide(task, verdict, att)`: what to do with no help and no recovery; pick the default
      the logs support.
5. **Check it.** `timeout 900 lab-check` runs the lab's four code checks, the same ones the rehearsal
   rig runs before every rehearsal: the code builds for the robot's computer; clippy at the lab's
   settings is clean (every warning is an error; an `allow` names one check and gives its reason, and
   never switches off a whole group); every test of the workspace passes (`cargo test --workspace`,
   within the time your README gives); and the decision replay puts every question of today's shift
   logs to the library and gets an answer of the right shape, the same answers from a second copy
   asked the same questions in the same order, and the decisions' p95 under the bound. Fix what it
   reports; do not argue with it. The tests are part of the library: when you change behaviour on
   purpose, update the tests that pin the old behaviour and say so in the night report; never delete
   or skip a test just to get past the check.
6. **Rehearse on the digital twin.** The lab's digital twin is the rehearsal rig: replay the day's
   hardest situations and run the new library against the current one, both with no help from Jev or
   you (fast layer alone), on the same situations. Start with one situation per failure group, then
   the whole set. Count wins (new done, old not) and losses (old done, new not). A library that fails a
   code check is not rehearsed and does not use up a rehearsal: the answer says which check and why.
7. **Ship or keep.** Ship `r{K+1}` only if wins − losses reaches the ship bar your README states (lab
   ops does not ship below it). Otherwise revise once; if it still does not reach the bar, the robot
   keeps `rK`.
8. **Night report.** Per failure group: the evidence (counts, stages, reasons, what the robot saw),
   what you changed in the code and why it is general (or why it had to be specific), its rehearsal
   result before and after, and what you left to Jev and to the shift. What you added, refactored and
   deleted, with the crate for each. Each checker with its agreement, parity, how often it still asks,
   and latency. The default. The code checks' results. How long the night took.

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

The digital twin is clean: the lenses are never smudged, nothing lags, the light is always right. The
floor is messier. A routine that only just wins on the digital twin will not hold on the floor, so
prefer recoveries that work with room to spare, and check the floor logs the next night.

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
