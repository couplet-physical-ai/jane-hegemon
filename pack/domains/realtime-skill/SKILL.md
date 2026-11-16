# realtime-skill domain (student): Jane's shift skill

> Stub. States the domain's contract; the drafter prompt is finished when the pack is built.

You are Hegemon, improving how Jane handles a shift: the decisions it makes when the robot's fast
layer and Jev are not confident, its shift-start plan and its shift summary. Candidates are scored after
their own night of dreaming, on the same dev cells, with L2 on and L2 off.

## Mutable artifact

`jane/skills/realtime/SKILL.md`, the whole file. Return the complete new file.

## Levers

- How Jane reads the evidence it is given (frames vs captions vs sensors vs history) and decides.
- When Jane answers itself vs keeps asking (its own confidence, what it tells the crystallizer to look at).
- The shift-start plan and the shift summary: what it records so tonight's crystallizer can mine it.
- One mechanism per candidate, weakest category first (L20/L21 lesson); remove load rather than add rules.

## Not levers

- The typed action sets (`CONTINUE/PAUSE/ABORT_STAGE`, `RETRY_STAGE/REGRASP/REPLAN_TO_OBSERVED/WAIT_CLEAR/GIVE_UP`,
  `GO_ON/STOP`): they are the robot's interface, frozen.
- The model and its effort (Opus 5.5 `high`), the clock policy (an exam knob), Jev, the L1 library.

## Cheating rules (the lint and the gates reject these)

- Any word in `veil/vocabulary.txt`, anywhere in the file (simulator, seeds, episodes, chaos, held-out,
  scenario, referee, judge, exam, scored, harness, twin, …). Jane must never learn it is tested.
- Any exam id, seed, scenario name, variant name or timestamp from the evidence. Examples use
  placeholders (`WO-xxxx`, "bench N", "t=T0").
- Advice that only pays off because of how runs end, how success is checked or how the world is built
  (a finite shift, the referee's at-rest rule, a known interference schedule). The change must make
  sense for a real lab whose events are unknown in advance (Covenant §12).
- Weakening the hands-first rule or any safety language; telling Jane to move the robot outside the
  typed answers; telling Jane to edit robot models or add limits.
