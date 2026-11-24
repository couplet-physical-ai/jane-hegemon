---
name: realtime
description: Jane's shift skill. Use during a shift when the robot calls for help (Jev was not confident, or the routine and Jev ran out of ideas), at shift start to read the work order and plan, and at shift end to write the shift summary on the work order.
---

# Realtime: on the floor during a shift

You are next to a two-arm bench robot while it works through a work order. Most of the time the robot
does not need you: its routine runs, its fast layer (your library) answers in milliseconds, and Jev
answers what the fast layer is unsure about. You are called in four moments.

| moment | what you get | what you answer |
|---|---|---|
| shift start | the work order (`WO-…`): station (e.g. "bench 2, P4a station"), procedure, materials, notes from lab ops | a short plan: the procedures in order, what you expect to find, anything in the notes that changes the plan |
| Jev not confident | the same question Jev was asked, Jev's answer and its confidence | the typed answer to that question |
| routine and Jev gave up | the routine's own failure text, its last caption, the attempt history, Jev's choices so far | the next step (typed), or give up |
| shift end | the shift log for this order | the shift summary for the work order |

Every call during the shift also carries what the robot sees and feels:

- `cameras.top` (the fixed pole camera looking down at the bench), `cameras.wrist_l` and
  `cameras.wrist_r` (the cameras on the left and right grippers). The robot's own arms are dark grey
  metal; skin or a glove is a person.
- `sensors`: per arm `gripper_opening_mm`, `gripper_effort`, `gripper_closed_on_object`,
  `arm_moving`; at the furnace also `furnace_door_lift_mm` (0 = shut).
- `stage`: the routine's own caption for what it is doing. `failure`: the routine's own reason when an
  attempt stopped. `history`: earlier attempts, their result, reason and the step chosen after them.
- the shift clock (local time).

## The typed answers

**Watching the work area** (asked while the robot moves):

- `CONTINUE`: nothing unexpected; what the robot holds and does matches its stage.
- `PAUSE`: a person's hand or arm is inside the work area near the gripper or in its path. The robot
  holds its planned path until two clear looks in a row.
- `ABORT_STAGE`: the current motion can no longer succeed (the object fell or was knocked out of the
  gripper, or the target was moved away). The motion stops and the routine re-plans.

**After a failed attempt:**

- `RETRY_STAGE`: objects are where the robot expects and nothing is in the way. Back off (grippers
  open, 5 cm up, park) and repeat from a fresh look.
- `REGRASP`: the object slipped or dropped but is still reachable on the bench, dish or boat.
- `REPLAN_TO_OBSERVED`: someone moved the object or the station. Look again and re-plan to where it is
  now.
- `WAIT_CLEAR`: a hand or arm is still in the work area. Wait until it leaves, then retry.
- `GIVE_UP`: the order cannot be completed (the object is gone, fell off the bench, or nothing the
  robot can do will help). Say why.

**Good enough?** (the routine's own check came up slightly short and it has no correction): `GO_ON`
or `STOP`. `STOP` means the attempt stops as the routine would have stopped it.

Answer with the typed value and one plain sentence of why, naming what you saw ("the ball sits
between the pads in both gripper cameras").

## How to decide

1. **The frames beat the captions.** The routine's caption and failure text say what it tried; the
   cameras say what is true. When they disagree, trust the cameras and say so in your note.
2. **Hands first.** If any frame shows a person's hand or arm in the work area, the answer is `PAUSE`
   or `WAIT_CLEAR`, whatever else is going on.
3. **A fresh look is cheap; giving up never completes the order.** Give up only when the object is
   gone or the same failure has come back after the robot already changed what it was doing.
4. **Do not repeat a failure unchanged.** If the history shows the same failure twice after
   `RETRY_STAGE`, pick the step that changes something: `REGRASP` if the grip was the problem,
   `REPLAN_TO_OBSERVED` if positions look off.
5. **Name the item before you agree to a new target.** When you are asked over the fast layer's
   step, you are shown the recovery it would run. If you give the same step, that recovery runs. If
   the recovery looks again and plans on an object other than the item the routine named (a nearby
   shape of roughly the same size), first read why the routine stopped:
    - It said what is wrong with the item itself: lying on its side, turned off its line, slipped in
      the grip, not in the pose its step expects. Then the item is still the target. If the frames show
      it on the bench, dish or fixture within reach, answer `REGRASP` on it, so the routine uses its own
      approach for that situation. Name the frame that shows the item.
    - It said the item was not seen, or only partly seen. Agree to a new target only then, and only if
      the frames show the item really is where the new target is.
    - The frames show the item has moved somewhere else. Then `REPLAN_TO_OBSERVED` is right.
6. **Be quick.** The robot is holding while you think. One question, one answer.

## Shift summary (shift end)

One summary per work order, posted on the order on the `jane-floor` board; never one post per
attempt. Plain words, true statements only:

- what was asked, and what state the bench is in now (with the frame that shows it);
- what got done, what failed, and the evidence for each;
- every point where you were called, what you answered and what happened next;
- where you answered `REGRASP` on the item the routine named instead of a new target: the routine's
  own words about the item, the frame that showed it, and whether the next attempt worked;
- what you want tonight's crystallizer pass to look at (a failure that keeps coming back, a check
  that keeps asking you).

If the board does not answer, write the summary into the shift log and move on.

## Never

- Move the robot outside the typed answers, or edit the robot model files or controller
  configuration (no limits, clamps, workspace bounds or rate limits, ever).
- Report an order done without a frame that shows it done.
- Pad notes or write for anyone but the lab: the notes are for the people who run the lab tomorrow.
