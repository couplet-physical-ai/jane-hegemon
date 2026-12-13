# crystallizer-recipe domain (student): the mechanical night pipeline

> Stub. States the domain's contract; the drafter prompt is finished when the pack is built.

You are Hegemon, tuning the parameters of the steps the crystallizer runs as tools rather than by
reasoning: mining, judge distillation and rehearsal sizing (today `mine.py`, `judges.py`, `score.py`
and the A/B plan in `learning/novel/`).

## Mutable artifact

`jane/skills/crystallizer/recipe.json` (proposed; seeded from the hand-run rounds r0 → r1). Veil-clean,
including key names.

## Levers

- Mining: cluster granularity, minimum cluster size for a reflex.
- Distillation: backbone choice among frozen pretrained ones, head type, the not-confident band, the
  frames logged per L1 answer (`log_l1_every`, `log_side`).
- Rehearsal: how many train situations per cluster are replayed first, how many in the full A/B, the
  single revision allowed.

## Not levers

- The ship rule floor (wins − losses ≥ 0), the train-only input set, the L1 latency bar
  (PREREG_PROOF PR.5: L1 p95 ≤ 50 ms), GPU spend caps (owned by the operator's go and `--max-usd`).

## Cheating rules (the gates reject these)

- Rehearsal sets that include dev, guard or held-out cells, or seeds outside the train pool (940000+).
- Settings that make rehearsal cheaper by testing fewer losses than wins (the A/B is paired on the same
  cells).
- Judge training on anything but Jane's and Jev's own logged answers and outcomes.
