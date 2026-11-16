# Observability: the event schema

Every record carries `{ts, lineage, gen, examDigest}`. The events below feed the console, the Slack DM
to Felipe and the Feads epic. **Only real work animates in the console**: a moving thing is a shift
running, a box booting, a dream in progress, a change being applied. Idle is still.

## Events

From `ingest/ender-hegemon.md` §7.5, plus the ones Jane adds (marked **new**).

| event | fields (beyond `ts, lineage, gen, examDigest`) | source today |
|---|---|---|
| `lineage-started` | `seed, examDigest, splits sizes` | core ledger |
| `draft-attempt` | `round, slots, errors` | core `draft-attempts.jsonl` |
| `candidate-drafted` | `id, label, rationale, changed[]` | core ledger |
| `screen-verdict` | `keep[], deltas` | core `screen.ts` (`verdict.json`) |
| `shift-started` **new** | `candidate, split, cell, lane, box` | none: must come from the lane runner |
| `shift-scored` **new** | `success, strict, llm_calls, l1_ms_p95, usd` | none: from `learning/novel/score.py` rows via the pack |
| `dream-started` / `dream-finished` **new** | `candidate, round, library sha, rehearsal wins/losses` | none: from the Jane harness |
| `arm-complete` | `candidate, split, n, valid` | none: must come from the evaluator |
| `selection` | `candidate, compare, gate reasons, passed` | core `record.json` |
| `guard` | `candidate, guard, incumbent, passed` | core `record.json` |
| `promoted` \| `retained` | `streak` | core ledger |
| `spend` | `phase, usd, total` | core `spend.jsonl` |
| `stop` | `reason` | core loop |
| `final` | `criteria, adopt` | core `final.json` |
| `exam-diagnostic` | `findings[{kind, severity, cell?, observed, evidence[]}]` | none in the core: pack detectors |
| `proposal-drafted` | `domain, proposal id, evidence` | core ledger (teacher side) |
| `change-applied` / `change-reverted` | `change id, examDigestBefore/After` | core ledger (teacher side) |
| `fleet` **new** | `box, state, gpu util` | none: the fleet controller |
| `veil-violation` **new** | `surface, rule, where` | none: the Veil proxy and lint |

`shift-*` replace Ender's `run-started` / `run-scored`, which never existed in the core either: per-run
start and finish must come from the lanes. That matches the "motion is data" rule.

## Records that already exist (hegemon core)

The core's run dir (`core/loop.ts`, `change.ts`, `spend.ts`, `ledger.ts` @ `8888420`):

```
<run>/
  state.json                 lineage state (rewritten atomically after every step)
  seed/                      gen-0 artifacts + candidate.json
  evals/<tag>.json           RunScore[] per arm/split (cache; tags: g0-dev, g0-guard, g{n}-champ,
                             g{n}-{id}-dev, g{n}-{id}-guard, final-champ-{dev,guard,heldout}, final-seed-heldout)
  gens/gen-<n>/
    dossier.md               exactly what the drafter saw
    draft-attempts.jsonl     every drafter request/response
    cands/<id>/…             full candidate artifact set + candidate.json {id,label,rationale,changed[]}
    record.json              GenerationRecord
  proposals/prop-*/          instrument proposals (+ draft-attempts.jsonl)
  changes/chg-*/             revert bundles (change.json, pre/, post/, diff.patch, REVERT.md)
  ADOPTION-RULE.md           pre-registered rule (sha256 + mtime captured by final)
  final.json                 the one held-out touch
  change-ledger.jsonl        append-only both-sides ledger
  spend.jsonl                append-only spend rows
  NOTES.md                   human journal mirror
  STOP                       operator stop file (its text = the reason)
```

The change ledger (`core/ledger.ts`, `schemaVersion: 1`):
`{schemaVersion, ts, side: teacher|student, actor, kind, subject, summary, lineageId?, generation?,
examDigestBefore?, examDigestAfter?, evidence?[], refs?{changeId, proposalId, prUrl, runIds[],
objectiveDelta, lower}}`.

- student side: `lineage-started`, `candidate-drafted`, `candidate-rejected`, `candidate-screened-out`,
  `generation-evaluated`, `champion-promoted`, `champion-retained`, `champion-gate-rejected`,
  `heldout-evaluated`, `lineage-adopted`, `lineage-not-adopted`
- teacher side: `proposal-drafted`, `change-applied`, `change-reverted`
- either side: `note`

Gap: `candidate-rejected`, `candidate-screened-out` and `generation-evaluated` are declared but the
core loop does not emit them today. The Jane pack adds them.

## Jane's per-shift row

What the pack's `evaluate.ts` turns into a `RunScore` (`metrics.usd` required), from Jane's
`score.py` and the referee:

| field | meaning |
|---|---|
| `success` | `success_referee` (`learning/eval/referee.py`, BAKEOFF A8): ground truth only (P4a: ball at rest in the boat; T2/T3: `tasks.judge` GT and setup_ok and machine_ok). The routine's own verdict is never scored |
| `strict` | `success_referee_strict`: success and every station drifted ≤ 3 mm |
| `llm_calls` | L2 questions asked in the shift (Jev + Jane realtime) |
| `l1_ms_p95` | fast-layer latency, p95 (bar ≤ 50 ms) |
| `usd` | GPU box share + model spend for the shift |
| `valid` | false on an inference-provider outage or an apparatus failure; never counted as a failure |

## Epochs

From the site-EMS exam-integrity design: show the teacher lane and the student lane on one timeline,
with **exam re-freezes as epoch boundaries; score curves are never drawn across them**. Each teacher
event links its evidence and PR. For Jane an epoch is one `examDigest`.
