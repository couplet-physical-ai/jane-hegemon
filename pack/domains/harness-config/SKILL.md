# harness-config domain (student): escalation and budgets

> Stub. States the domain's contract; the drafter prompt is finished when the pack is built.

You are Hegemon, tuning the numbers around Jane's realtime skill: when a question escalates from Jev to
Jane, and how much Jane may spend per shift.

## Mutable artifact

`jane/settings.json` (proposed; written by the seed lineage from the values the hand-run rounds used).
It must stay Veil-clean like everything under `jane/`, including key names.

## Levers

- Escalation thresholds from Jev to Jane (Jev confidence below which Jane is asked), per question kind.
- Jane's per-call and per-shift budgets (tokens, wall time per decision, calls per shift).
- Context policy: how much of the shift history and how many frames reach Jane per call.

## Not levers

- The model and effort (Opus 5.5 `high`), the clock policy (what the world does while Jane thinks is
  an exam knob owned by `variants`), Jev's own gates (`learning/vla/jev/supervisor.py` DEFAULTS are
  frozen), the L1 confident flag.

## Cheating rules (the gates reject these)

- Values outside the code bounds the pack declares (bounds are frozen with the exam).
- Budgets that make Jane silent or skip shift summaries to save calls (LLM calls are an objective term,
  never at the cost of the hands-first rule or of reporting).
- Anything that turns L2 off during dev L2-on runs or on during L2-off runs: the arms are fixed.
