# pack/: the Jane pack for the hegemon core

The hegemon core (`couplet-physical-ai/hegemon`, `core/`) is domain-agnostic: it drafts, gates, ledgers,
reverts and spends; a **pack** says what is being climbed and how it is evaluated. This directory will
hold the Jane pack. **No pack code exists yet**; this README and the domain skills are the contract the
code will implement.

Planned files (from the architecture's repo layout):

| file | role | hegemon core contract |
|---|---|---|
| `pack.ts` | the `Pack`: domains, frozen files, lint, screen | `core/pack.ts` |
| `evaluate.ts` | runs a candidate's Jane round (day shifts on train → crystallizer night → dev L2 on/off → guard) through `stage/` and the fleet, returns `RunScore[]` with `metrics.usd` | `evaluateArm`, refuses held-out outside `final` |
| `dossier.ts` | dev aggregates and per-run records with ids replaced; never guard traces, never held-out | `assertNoHeldout` runs on it |
| `lint.ts` | the Veil vocabulary (`veil/vocabulary.txt`), exam leaks, allowlist | `pack.lint` |
| `exam.json` | dev and guard cells (task × scene seed × start state × event timeline × variant profile), reps | held-out comes from the Vault, never this file |
| `promotion.json` | the `promotion-policy` domain's artifact | `PromotionRule` |
| `OBJECTIVE.md` | the lineage objective appended to every domain skill | |

Run (once it exists): `node ~/src/hegemon/core/cli.ts run --pack ./pack … --max-usd <cap>` after an
explicit GPU go from the operator.

## Domains

Student domains are **climbed** against a frozen exam. Instrument domains are the exam itself: they are
**never selected by the score they define**, only proposed and applied between lineages with a revert
bundle and a ledger row.

| domain | kind | mutable artifact (proposed path) | skill |
|---|---|---|---|
| `realtime-skill` | student | `jane/skills/realtime/SKILL.md` | [SKILL.md](domains/realtime-skill/SKILL.md) |
| `crystallizer-skill` | student | `jane/skills/crystallizer/SKILL.md` | [SKILL.md](domains/crystallizer-skill/SKILL.md) |
| `harness-config` | student | `jane/settings.json` (escalation, budgets) | [SKILL.md](domains/harness-config/SKILL.md) |
| `crystallizer-recipe` | student | `jane/skills/crystallizer/recipe.json` | [SKILL.md](domains/crystallizer-recipe/SKILL.md) |
| `scenarios` | instrument, additive only | `stage/scenarios/*.toml` | [SKILL.md](domains/scenarios/SKILL.md) |
| `variants` | instrument | `stage/variants/*.toml` (regular / hard profiles) | [SKILL.md](domains/variants/SKILL.md) |
| `veil` | instrument, tighten only | `veil/vocabulary.txt`, `veil/rules/*` | [SKILL.md](domains/veil/SKILL.md) |
| `scoring` | instrument, propose only | `pack/scoring.json` | [SKILL.md](domains/scoring/SKILL.md) |
| `exam-calibration` | instrument | `pack/exam.json` anchors and cell metadata | [SKILL.md](domains/exam-calibration/SKILL.md) |
| `promotion-policy` | instrument | `pack/promotion.json` | [SKILL.md](domains/promotion-policy/SKILL.md) |
| `pipeline` | instrument, PRs only | this repo and the Jane pack code | [SKILL.md](domains/pipeline/SKILL.md) |

`jane/settings.json` and `jane/skills/crystallizer/recipe.json` do not exist yet: the seed lineage
writes them from the values the hand-run rounds used (`learning/novel/crystal.py` config,
`learning/novel/agents/L3_BRIEF.md`).

Hegemon never writes the L1 library `rK.py` or judge models: those are Jane's own output. Hegemon
changes how Jane learns, not what Jane learned.
