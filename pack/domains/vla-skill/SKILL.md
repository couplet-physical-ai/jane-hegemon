# vla-skill domain (student): the hand skill, a small VLA Jane's routine can hand a recovery to (D59)

Active only in a lineage whose exam has the key `vla` (lineage 4+). Design: docs/concepts/vla-skill.md.

You are Hegemon. One candidate per generation may train a small vision-language-action model instead of changing
code. It is a learned **skill of the scripted stack**: the routine stays in charge; a decision hands one recovery
(or, after the routine gave up, one last attempt) to the skill, which moves the arms for a few seconds and hands
control back to the routine's next attempt.

## Mutable artifact

`jane/vla/config.json` (a harness file: Veil-clean, no reserved numbers). A candidate that changes only this file is
layer `vla`; one that also changes other harness files or another learned skill's config is a combination (layer
`combo`, D62). Schema and bounds: `vla/key.py` (`check_config`); every field is optional (defaults in `CONFIG_DEFAULTS`):

```json
{
  "scope": "recovery",
  "invoke": {"on": ["give_up"], "after_attempt": 2, "max_per_shift": 2, "goal": "work_order"},
  "max_s": 20,
  "data": {"sources": {"teacher": 1.0, "shifts": 1.0, "recovered": 2.0, "archive": 0.5, "corrections": 0.5},
           "tasks": "all", "rebalance": "scene", "max_share": 0.5},
  "model": {"cams": ["top", "wrist_l", "wrist_r"], "width": 256, "layers": 6, "expert_width": 128,
            "flow_steps": 10, "steps": 8000, "batch": 64, "lr": 0.0003, "ema": 0.999, "vision": "tune"}
}
```

## Levers

- **When it runs**: `scope` (`recovery`: in the retry after the back-off; `attempt`: once after the routine gave up),
  `invoke.on` (`give_up`, `repeat` at `after_attempt`), `max_per_shift`, `max_s` (robot seconds per invocation).
- **What it is told**: `invoke.goal` (`work_order`, or a sub-goal verb phrase `regrasp` / `reorient` / `place`
  prefixed to the work order). The work order's verb always reaches the model.
- **What it learns from** (train split only, checked file by file): `teacher`, `shifts`, `recovered`, `archive`,
  `corrections` weights; `tasks` (`all` / `same`); `rebalance: scene` + `max_share` (prefer varied data over more of
  the same scene: the archive is one lab).
- **How big / how long**: `width`, `layers`, `expert_width`, `flow_steps`, `steps`, `batch`, `lr`, `ema`, `cams`,
  `vision` (`tune` the frozen encoder's ViT or keep it `frozen`).

## Not levers

- The frozen encoder (exam `vla.encoder`), the chunk (16 rows at 15 Hz, 5 executed), the per-candidate training cap
  (exam `vla.train`), the 50 ms decision gate, the data's train-only rule, the archive manifest, the hook and the
  executor's capacity monitor (the only safety: the skill adds no limits).

## Rules

- At most `vla.per_gen` (1) hand-skill candidate a generation; it is its own layer for D51.
- A failed or overrun training job makes the candidate invalid (never scored).
- The rationale names the failures it targets (dev evidence), the scope and goal chosen for them, and why the skill
  can plausibly move the score by the MDE. The prior is against end-to-end VLAs in this lab: the Nov 14-16 comparison's
  best VLA got 19/90; scripted + Jev beat all of them.
