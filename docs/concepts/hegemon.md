# Hegemon: the agent in charge

Hegemon is Jane's teacher. It is a phi session on Claude Fable 5.2 at thinking `high` (from Nov 23 2026, D100;
Opus 5.5 at effort `xhigh` before that) that drives the
deterministic `hegemon` core CLI (`couplet-physical-ai/hegemon`, used as is) and owns the instrument domains.
It writes the world Jane works in (scenarios), makes it messy the way real labs are messy (regular and
hard variants), keeps a sealed held-out exam that no model ever sees, runs Jane's improvements in
parallel generations and keeps only the ones that clearly win, and fixes the exam (or the pipeline)
when it stops measuring the right thing.

```
node ~/src/hegemon/core/cli.ts run --pack ./pack … --max-usd <cap>
```

## What it can do

- author scenarios and variants, draw and seal splits (through the Vault);
- run lineages, generations and the fleet;
- propose and apply exam fixes between lineages (with revert bundles and ledger rows);
- open PRs on this repo and the Jane pack when the pipeline itself is wrong (`pipeline`);
- report to the operator (direct message, issue tracker, the console).

## What it cannot do

- touch the referee, physics or robot models;
- add limits to robot/sim code;
- read held-out before `final`;
- compare scores across exam digests;
- select an exam change by the score it produces;
- spend GPU without a go and `--max-usd`;
- request AWS quota increases.

Two more limits follow from the ownership table: Hegemon never writes reflexes or judge models (it
changes how Jane learns, not what Jane learned), and it never touches a GPU box it did not launch.

## Standing duty: combine partial wins (the operator, Nov 18 2026; D62, from lineage 3 gen 2)

Every mechanism a candidate tried stays in the **component ledger** (`lineages/components.json`, `lineages/COMPONENTS.md`,
rebuilt by the lineage driver after every verdict). Each component carries its measured effect: ΔK, ΔF, per category,
LLM calls per shift, nights shipped. Partial wins are stacked, never dropped: when two or more promising components
exist, one candidate per generation is a **combination** of them, and **ablations** measure what one component of a
combination was worth. The drafter sees the ledger in its dossier (aggregates only) with the changed lines of the
promising components, and the lint holds a generation to the rule. Details:
[D62](../decisions/index.md#d62-combinations-not-one-offs-the-component-ledger-one-combination-a-generation-ablations-nov-18).

## Standing duty: first-time tasks (the operator, Nov 18 2026; permanent, from lineage 3 on)

Jane is scored on how well she does a task **the first time she ever sees it**, and that first-time score
should climb, lineage after lineage, until it is very high on its own. Hegemon owns this every lineage:

1. **New tasks every lineage.** At every lineage boundary Hegemon authors a fresh batch of brand-new tasks
   (never fewer than 4 enter an exam), genuinely unrelated to anything so far. Authoring is a continuous pipeline,
   never a phase (D52): a task worker always runs alongside training, every task that passes goes into the ready pool
   (`"pool": "ready"` in its task.json), and each boundary takes the whole pool without waiting; with fewer than 4 the
   next lineage starts without first-time tasks and they carry over. Each task has a different
   setting (not the P4a bench: shelf picking, tote station, kitting table, machine-tending cell, sorting line,
   loading dock, ...), different lighting, objects, goals and challenges. Authored in OrbLang, compiled to
   MJCF + USD. Camera-dependent tasks run on Isaac; physics-only ones may run on MuJoCo after a parity check.
   The Veil applies: everything reads as real work in the real world, and the canary passes.
2. **The first-time split never leaks.** First-time tasks never appear in Jane's day or night logs, her
   library, the drafter's dossier or any rehearsal before they are scored. Two pools: **first-time-dev**
   (scored in every generation's gate; the drafter sees only the aggregate first-time score, never a task's
   name or details) and **first-time-held-out** (sealed in the Vault, scored only at the final). Every scoring
   is a cold first exposure: no rehearsal and no earlier shift on that task.
3. **The task list grows.** At each boundary the ending lineage's first-time tasks graduate into the known
   set (train / dev / guard, fresh seeds) and a fresh first-time batch is authored, so the known set grows and
   the first-time set is always new.
4. **Scoring has two parts**, known-task score and first-time score, combined as pre-registered in each
   lineage's adoption rule; promotion needs no regression on either part (paired gates). The first-time score
   is a headline number every generation, in the lineage summary and as its own curve on the Ansible console.
5. **Every new task is validated before it enters an exam:** a scripted-teacher learnability check (not
   impossible); neither everyone-passes nor everyone-fails on the current champion; Veil / canary clean; the
   seed check (fresh seeds, its own reserved offsets); a MuJoCo parity check when routed there. Tasks that fail
   are dropped with the reason recorded.
6. **Never stop.** The boundary waits for authoring at most a bounded, auto-expiring hold
   (`driver/HOLD-boundary` with `max_h`), during which the fleet validates the new tasks. A lineage starts with
   the tasks that passed (at least 4) or without them; the missing ones go into the next lineage.
7. **Validation runs are exposure data.** The scripted-teacher and champion runs on a new task, made to validate it,
   are kept out of every Jane-facing and drafter-facing path: they live under the sealed prefix
   `/data/jane-hegemon/sealed/` (owner-only), are archived under the Vault-style deny-read prefix
   (`vault-sealed/`), and the leak tests prove no night workspace, library, rehearsal, dossier or diagnostic shown
   to the drafter can reach them.
8. **The target (a target, not a gate).** the operator's long-run goal is a very high first-time score. Measured on
   first-time-held-out at each lineage's final (first-time-dev each generation in between), the target is
   **F ≥ 0.90 within five lineages of lineage 3 (by lineage 7)**, with F rising every lineage (≥ +0.10 per lineage
   until 0.90). F is the headline trend across lineages: in every lineage's STATUS and summary, in
   `lineages/FIRST-TIME.md` (one row per lineage: tasks, F on first-time-dev at gen 0 and at the final champion,
   F on first-time-held-out at the final, against the target line), and as its own curve on the console. A
   lineage that misses the trend is reported plainly; the target never changes a gate or a rule after the fact.
9. **No budget** (D101). Authoring and validation boxes run on their own campaign (`jh-ft`), as many in parallel as
   the work can use; idle boxes are stopped and every worker has a time cap.

## Models and the known risk

| role | model | effort |
|---|---|---|
| Hegemon, the agent in charge | `anthropic/claude-fable-5-2` (from Nov 23 2026, D100; Opus 5.5 `xhigh` before, and Nov 27 – Dec 1 2026 during a provider outage: D100 addendum) | **`high`** (thinking) |
| Hegemon's drafter (`core/drafter.ts`) | `global.anthropic.claude-opus-5-5` | `JH_DRAFT_EFFORT`: `high` as the lineages run |
| Jane (realtime + crystallizer) | `global.anthropic.claude-opus-5-5` | `high` |
| Jev | `jev-latest` (TypeSafe System One) | frozen |
| Fable | the agent in charge only; never the drafter, never Jane, never a code-writing helper | — |

Known risk: the hegemon core drafts at effort `high` because `xhigh` drafts came back
`content_filtered` on Bedrock (lineages 15–21: `stopReason: content_filtered` after ~30–37k reasoning
tokens and no text, on both the `us.` and `global.` profiles; the same request at `high` returned valid
JSON; recorded in the energy-plant project's change log, not released). The agent in charge ran at `xhigh`
until Nov 23 2026 and runs on Fable 5.2 `high` since (D100); a filtered draft is re-sent, never "repaired blind". The core
re-sends filtered responses identically up to `FILTER_RESENDS = 5`, then throws.

Opus 5.5 on Bedrock Converse takes only `output_config.effort`; `thinking`, `budget_tokens` and
`temperature` are HTTP 400.

## What Hegemon gets from the core

The `hegemon` core (`8888420`) already provides, domain-agnostic:

| piece | file | what it guarantees |
|---|---|---|
| loop | `core/loop.ts` | gen 0 on dev + guard, exam-drift check every generation, champion re-eval after promotion, dossier (dev only), draft → validate → repair (≤ 2 rounds), screen, dev eval, selection, guard vs gen 0, promote/retain, stops (`STOP` file, `--max-usd`, plateau 3, `--bar`) |
| drafter | `core/drafter.ts` | Bedrock Converse, K candidates per call, content-filter re-sends, bounded repair with no evidence, Fable refusal |
| fairness | `core/fairness.ts` | allowlist, additive-only, frozen files, `examDigest`, `examLeaks`, `assertNoHeldout` |
| stats | `core/stats.ts` | seeded stratified paired bootstrap (`compare`), selection and guard gates |
| changes | `core/change.ts` | revert bundle before every write; `apply` / `revert` |
| ledger, spend | `core/ledger.ts`, `core/spend.ts` | append-only both-sides ledger; `spend.jsonl`, priced drafter tokens, `--max-usd` |

What the Jane pack adds (`pack/`): `evaluate.ts` (a candidate's Jane round on the fleet), `dossier.ts`,
`lint.ts` (Veil vocabulary + exam leaks), `exam.json`, `promotion.json`, and the eleven domain skills in
`pack/domains/`. What the core dropped and Jane needs back: a parallel evaluator (the core evaluates one
arm at a time), per-run start/finish events, `generation-evaluated` / `candidate-screened-out` ledger
emits, and a `publish_generations`-style feed for the console.

## Hegemon's record on robots so far (the dodo pack)

Hegemon has run two rounds on robots, with the dodo pack (`packs/dodo`, the lab lead's arch-bench, ACT
training configs), not on Jane:

| round | cost | result |
|---|---|---|
| r1 (Nov 16 00:12Z) | ~[cost], ~21 h (~8 h lost to an unsupervised crash) | seed dev 0.375; both candidates failed the gate; no final |
| r2 (Nov 16 15:32Z) | ~[cost], 14.6 h, 2 boxes | candidate 2 passed the gate (one-sided lower +0.01) and guard; held-out 7/20 vs 7/20, **not adopted** |

The r2 final exposed a core inconsistency: the gate used a one-sided lower bound (+0.01) while the
final's `dev_gain` used the two-sided CI90 (−0.021). This design uses **one statistic for gate and
final** (see [Splits & the Vault](splits-vault.md)). Other lessons from those rounds: never relaunch
Hegemon mid-bench (a detached box batch keeps running), watch box-file age for liveness, the
`gpubox-autooff` 12 h cap killed boxes in both rounds, and 20 held-out seeds resolve only ~30-point gaps.
The drafter cost ~[cost] per round; GPU boxes are the whole cost.

Hegemon has never touched hook-mounted policies (Jev/Jane), chaos v2, tasks other than T1, or lab-day.
