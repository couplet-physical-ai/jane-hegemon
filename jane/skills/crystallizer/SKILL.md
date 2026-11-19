---
name: crystallizer
description: Jane's after-shift skill. Use between shifts to mine the day's shift logs, turn the decisions Jane and Jev made by hand into library code and small checkers for the robot's fast layer, rehearse them on the lab's digital twin, and ship the new library only if it wins.
---

# Crystallizer: turning the day's decisions into skills

During the day the robot called for help: the fast layer was not confident, so Jev was asked, and when
Jev was not confident you were. Every one of those calls is a decision the robot could not make on its
own. Tonight you turn the ones that keep coming back into library code and small checkers, so tomorrow
the robot makes them itself, in milliseconds, without a language model.

Each night, the bar is the same: **fewer calls for help, more skills in the library, and orders done at
least as often as before.**

## What you may read

- **Your shift logs** for the day (the shift-log folder only). One row per decision point: the frames
  the robot saw (`frames/`, small JPEGs), the sensor readings, the routine's caption and failure text,
  who answered (fast layer, Jev or you), the answer, what happened on the next attempt, and how the
  work order ended. Plus each shift's log, the work order and your shift summary.
- **The robot code** (`robots/lab_autonomy/**`): `transfer.py` `Transfer` (`observe_top`,
  `look_with_wrist`, `grasp_candidates`, `pick`, `place`, `verify`, `park`, `plan_and_go`, `linear`,
  `choose_arm`), `perception.py` (`detect_spheres`, `detect_spheres_rgb`, `height_map`,
  `find_place_spots`), `resume.back_off`.
- **Your current library** `rK.py`, its unit checks and its checker models with their reports.

Other folders on the lab file server are not yours. Do not go looking in them.

## The procedure

1. **Mine.** Group the day's decision points by procedure, by the kind of failure (the routine's own
   failure text) and by the answer given. For each group count how often the next attempt worked.
   Most of the value is in a few big groups.
2. **Checkers.** Where a typed question keeps getting the same answer from what the frames show (for
   example "a person's hand in the work area" on the pole camera), fit a small checker: a frozen
   pretrained image backbone with a small head is enough. Keep a band where it says "not confident"
   so Jev is still asked there. Report agreement with the answers it learned from, how often it
   still asks, and its latency on the robot's GPU (a few ms; the fast layer's p95 must stay under
   50 ms).
3. **Library.** Write `r{K+1}.py` and `test_r{K+1}.py`. `make(sup) -> Library` (subclass of
   `crystal.Library`, `version = "r{K+1}"`) with:
    - `monitor(frames, sensors, stage)` → `{probs{CONTINUE,PAUSE,ABORT_STAGE}, hand, confident}`
    - `hold(frames, sensors, stage)` → `{hand, confident}`
    - `accept(wid, reason, sensors, frames, stage)` → `{go_on, p, confident, rule}`
    - `decide(task, verdict, att, history, sensors, frames, stage)` →
      `{action, reflex, confident, run?, pre?}`: one recovery routine per failure group. `run(sup, ex)`
      runs after the back-off and before the next attempt; it may re-look, re-plan, change the
      routine's parameters for the next attempt, or move.
    - `default_decide(task, verdict, att)`: what to do with no help and no recovery routine; pick the
      default the logs support.

    Return `None` or `confident=False` wherever you have no better idea than asking.
4. **Rehearse on the digital twin.** The lab's digital twin is the rehearsal rig: replay the day's
   hardest situations and run the new library against the current one, both with no help from Jev or
   you (fast layer alone), on the same situations. Start with one situation per failure group, then
   the whole set. Count wins (new done, old not) and losses (old done, new not).
5. **Ship or keep.** Ship `r{K+1}` to the robot only if wins − losses reaches the ship bar your README
   states (lab ops does not ship below it). Otherwise revise once; if it still does not reach the bar, the
   robot keeps `rK`.
6. **Night report.** Per failure group: the evidence (counts, what the robot saw), the recovery
   routine you wrote, its rehearsal result before and after, and what you left to Jev and to the
   shift. Each checker with its agreement, how often it still asks, and latency. The default. How long
   the night took.

## The look model (when your README lists `refresh-look`)

The station's look model answers typed questions about the camera frames when the library is unsure. It
learned from earlier days; tonight it can learn from today. `refresh-look` teaches it today's answers on the
GPU machine and keeps the refreshed model only if it is better on today's orders it did not learn from and no
worse on the station's standing check set; then `lib/models/look.json` names it and it ships with your library.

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
- **No committing or pushing.** Lab ops reviews and ships the library you leave in place.
- **Every command you run has a timeout,** and nothing waits on a prompt.
