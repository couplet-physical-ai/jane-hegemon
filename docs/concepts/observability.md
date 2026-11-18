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
| `shift-started` **new** | `shift, candidate, split, phase, cell, lane, box, backend` (`mujoco` \| `isaac`), `arm?, night?` | none: must come from the lane runner |
| `shift-scored` **new** | `shift, candidate, split, phase, cell, box, backend, success, strict, valid, llm_calls, l1_ms_p95, usd, wall_s, arm?, night?` | none: from `learning/novel/score.py` rows via the pack |
| `dream-started` / `dream-finished` **new** | `candidate, round, library sha, rehearsal wins/losses` (lineage 3+, D34: also `rehearsal_first_pass_wins/losses, rehearsal_reran, rerun_discordant, ship_floor`; wins/losses are majorities; D42 hard cap: also `rehearsals_cut`; D43 defer gate: also `rehearsal_defer_new, rehearsal_defer_old, rehearsal_defer_bound, rehearsal_defer_pairs`) | none: from the Jane harness |
| `rehearsal-finished` **new** (lineage 3+, D34) | `candidate, round, n, wins, losses, paired, first_pass_wins, first_pass_losses, reran, rerun, repeats_run, orders, ship_floor` (D43 defer gate: also `defer: {pairs, new, old, bound, ok}`, the two libraries' would-defer per shift on the shifts both ran) | `night/run.py` (the rehearsal service) |
| `rehearsal-cutoff` **new** (lineage 3+, D42) | `candidate, round, n, orders, cells_done, cells_cut, wins, losses, paired, wall_s`: a rehearsal the night's deadline stopped. It does not count toward shipping, and its wins/losses cover only what finished | `night/run.py` (the rehearsal service) |
| `arm-complete` | `candidate, split, phase, backend, n, valid, success, wall_s, arm?, night?` | none: must come from the evaluator |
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
| `generation-started` **new** | `champion, k` | the Jane pack (`events.jsonl`) |
| `arm-started` **new** | `candidate, split, phase, backend, n, cells[]` (cell ids in order), `arm?, night?` ([below](#the-arm-and-night-fields-nov-18)) | the Jane pack: lets the console draw the paired matrix before a shift lands. A routed arm (lineage 3+, D33) sends one `arm-started` and one `arm-complete` per backend, each with that backend's cells (the console keys arms by phase, arm and backend) |
| `candidate-rejected` | `candidate, reason` | core ledger (declared; the Jane pack emits it) |
| `fleet-status` **new** | `source: controller\|inventory, boxes[], quotas[]` | `fleet/status.json` (controller) and a read-only AWS inventory, via the publisher |
| `note` | `side, actor, summary` | core ledger `note` |

Every event also carries a stable `id` (dedupe key: the same id twice is one event). `phase` is one
of `screen | day | dev-on | dev-off | guard | heldout` (the night is `dream-*`): **day** shifts are
train-split shifts with L2 on; **dev-on / dev-off** are dev-split shifts with L2 on / off.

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

## How events reach the console

The console is **Ansible** (Feads `robot-wlj`; [Console](../infra/console.md)). Its wire contract,
field by field, is `contract/CONTRACT.md` in `Exowatt-Labs/ansible`; this page stays the list of
events and where each comes from, and the two must agree.

- **Publisher.** `ansible-publisher` runs on devbox-farce as a systemd user unit. It tails every run
  dir under `/data/jane-hegemon/runs/`: `state.json`, `gens/gen-<n>/record.json` and `final.json` on
  change; `change-ledger.jsonl`, `spend.jsonl` and **`events.jsonl`** line by line. It forwards the
  core records raw (`core-state`, `core-record`, `core-final`, `core-ledger`, `core-spend`), so live
  runs and replays share one mapping in the server. It also reads `fleet/status.json` and a read-only
  AWS inventory (describe and get calls only).
- **`<run>/events.jsonl`** is where the Jane pack and harness append the events the core has no
  record for (`generation-started`, `arm-started`, `shift-*`, `dream-*`, `arm-complete`,
  `exam-diagnostic`, `veil-violation`, `fleet`), one JSON object per line with `ts` and `event`. The
  publisher fills `id` (`<run>:events.jsonl:<byte offset>`) and `lineage` (the run dir's name) when a
  line has none.
- **Ingest.** The publisher sends `POST https://ansible.apps.exowatt.com/api/v1/ingest` with an
  ingest token (`ani_…`; the server keeps only its sha256). Events may arrive late, twice or out of
  order: the server dedupes by `id`, and an older event never overwrites a newer value.
- **Clients.** The web and macOS clients get one snapshot plus numbered delta frames over a WebSocket
  (Switchyard's protocol). Only the transient events `shift-start`, `shift-end`, `dream-start`,
  `dream-end`, `decision`, `change`, `box` and `veil` animate anything.
- **Replay.** Recorded real runs (Jane E1 r0→r1, Hegemon dodo rounds 1 and 2) are converted to this
  event format and replayed through the same reducer. The console labels them `REPLAY` on every
  screen. Live mode shows only ingested events.


## The `backend` field (D24)

Every shift and arm event carries `backend`: `mujoco` or `isaac`. Cell ids that cross backends carry it too
(`P4a/<cond>/<profile>@<backend>`); a paired comparison never mixes backends. Parity results
(`sim/parity/results/*.json`: `{condition, n, isaac{success,strict}, mujoco{success,strict}, agree, discordant,
traj_mm_p50, pass}`) are published as `parity` events so the console can show the gap per condition. CPU boxes
appear in `fleet` events like GPU boxes, with `gpu: null`.

## The `arm` and `night` fields (Nov 18)

Every round runs two independent nights (D27), and each night's library is scored in its own dev-off, dev-on and
guard arm. A night's rehearsals also run in new/old pairs. Phase, backend and cells alone cannot tell those arms
apart, so `arm-started`, `arm-complete` and every `shift-started` / `shift-scored` an arm runs carry two optional,
additive fields (no other field changes; `stage/round.py` `arm_tags`, copied onto shift events by `stage/lanes.py`):

| field | type | when | value |
|---|---|---|---|
| `arm` | string | every arm event and every shift of an arm (from Nov 18) | The arm's unique name within the candidate: its cache name under `rounds/<cand>/arms/`. It equals `phase` for a single arm (`dev-off`, `day`, `g3-guard`). The second night's arms are `dev-off-n1`, `dev-on-n1` and `<tag>-n1`. Rehearsal arms are `rehearse-<tag>-new` / `-old`, and their repeats are `rehearse-<tag>-{new,old}-r<i>` (lineage 3+). |
| `night` | int | only when the round has more than one night (exam `nights` > 1, like `dream-*`'s `night`) | The night k (0-based) whose library the arm scores. On rehearsal arms, it is the night that runs the rehearsal. The day arm has none. |

Events without `arm` (lineage 2's run, which uses an older checkout, and every earlier run) mean what they always
meant: the console keys arms by `(phase, arm or phase, backend)`, so they fall back to the old `(phase, backend)` key.

