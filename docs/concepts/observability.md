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
| `shift-scored` **new** | `shift, candidate, split, phase, cell, box, backend, success, strict, valid, llm_calls, l1_ms_p95, usd, wall_s, arm?, night?, outcome_withheld?, released_after_final?` (`success`/`strict` are absent on a withheld shift; see below) | none: from `learning/novel/score.py` rows via the pack |
| `dream-started` / `dream-finished` **new** | `candidate, round, library sha, rehearsal wins/losses` (lineage 3+, D34: also `rehearsal_first_pass_wins/losses, rehearsal_reran, rerun_discordant, ship_floor`; wins/losses are majorities; D42 hard cap: also `rehearsals_cut`; D43 defer gate: also `rehearsal_defer_new, rehearsal_defer_old, rehearsal_defer_bound, rehearsal_defer_pairs`) | none: from the Jane harness |
| `rehearsal-finished` **new** (lineage 3+, D34) | `candidate, round, n, wins, losses, paired, first_pass_wins, first_pass_losses, reran, rerun, repeats_run, orders, ship_floor` (D43 defer gate: also `defer: {pairs, new, old, bound, ok}`, the two libraries' would-defer per shift on the shifts both ran) | `night/run.py` (the rehearsal service) |
| `rehearsal-cutoff` **new** (lineage 3+, D42) | `candidate, round, n, orders, cells_done, cells_cut, wins, losses, paired, wall_s`: a rehearsal the night's deadline stopped. It does not count toward shipping, and its wins/losses cover only what finished | `night/run.py` (the rehearsal service) |
| `arm-complete` | `candidate, split, phase, backend, n, valid, success, wall_s, arm?, night?` | none: must come from the evaluator |
| `selection` | `candidate, compare, gate reasons, passed`; with first-time tasks (D44) `compare.parts {known, first_time}` ([below](#first-time-fields-d44)) | core `record.json` |
| `guard` | `candidate, guard, incumbent, passed` | core `record.json` |
| `promoted` \| `retained` | `streak` | core ledger |
| `spend` | `phase, usd, total` | core `spend.jsonl` |
| `stop` | `reason` | core loop |
| `final` | `criteria, adopt`; with first-time tasks (D44) `criteria.dev_parts`, `criteria.heldout_parts`, `arms.*.parts`, `comparisons {dev, heldout}` | core `final.json` |
| `first-time` **new** (D44) | `candidate, split, arm, F, K, O, ft_scenarios, ft_cells, ft_valid` (+ `gen`); with `era: 2` (D99) also `era, era2 {O, K, F}, family_mean_O, families {"<f>": {name, K, F, O, k_scenarios, f_scenarios}}, era1 {K, scenarios, of}` ([Era 2](era2.md)) | `stage/round.py` `ft_event`, one per scored arm (`events.jsonl`) |
| `first-time-reference` **new** (D83) | `side: system, actor: lineages, f_ref, f_champion, f_gen0, cells, valid, reference` (`ref-r1rs-2c7c6cb5`), `summary` ([below](#f_ref-the-frozen-reference-d83)) | `scripts/lineages.py` `ft_ref_event`, once per F_ref result (`/data/jane-hegemon/reference/results/lineage-N.json`) into lineage N's `events.jsonl`; lineage 6+ (lineage 5 once) |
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
| `note` from the night (exam `night.resume_once`, lineage 11+) | `side: system, actor: night, candidate, night?, round, summary` ("night resumed once at M min: why"), `resume {at_min, left_min, rehearsals_left, before {n, status, orders, wins, losses, sha}, min_last_wins, min_left_min}` | `night/run.py` `_resume_once`, once per resumed night; `dream-finished` adds `resumed` (true / false) under the key |
| `spend-burn-alert` **new** (Nov 19) | `side: system, actor: spend-tracker, burn_usd_h, threshold_usd_h` (45), `window_h` (6), `fleet_usd_h, llm_usd_h, fleet_run_rate_usd_h, fleet_run_rate_by_campaign, days_to_stop, stop_eta, summary` (no `gen`, no `examDigest`) | `scripts/spend.py` → `scripts/runway.py`: once per crossing of $45/h by the 6 h burn of the honest total, in the running lineage's `events.jsonl` ([below](#spend-and-runway-nov-19)) |
| `task-diversity` **new** (D60) | `ledgerSha, sets {all, in_exam, ready}, batches, weakest, target, sealedMerged, summary` ([below](#task-diversity-d60)) | `scripts/lineages.py` `task_diversity`, once per change of the task ledger's aggregates (`events.jsonl` of the running lineage) |
| `champion-repeat` **new** (D105) | `state` (`started` \| `finished` \| `failed`; D113, gate key only: `rerun-started` \| `rerun-finished` \| `rerun-failed` \| `accepted`), `champion, tag` (`g<K>-champ-repeat`; the one rerun `g<K>-champ-repeat-r1`), `why` (started, rerun-started, accepted), `n, valid, wall_s` (finished), `cells` (rerun-started: the missing cells run once more), `valid, expected, rerun` (accepted: the gate's merged rows passed the 90 % arm bar), `reason` (failed) ([below](#per-night-reporting-and-the-champion-repeat-d105)) | the Jane pack (`pack/pack.ts` `championRepeat`), only with the operator's switch `driver/champion-repeat-lineage-<n>.json` |
| `generation-void` **new** (D113 rule 3, gate key only) | `gen, rule` ("D113 rule 3"), `cause`, `repeat {tag, found, valid, expected, need, rerun {tag, ran, cells}}`, `deadline` (6 h after the last candidate's dev arm), `carry {gen, ids[], skipped[]}`, `core_records_void` | the Jane pack (`pack/pack.ts` `recordVoid`; also `gens/gen-K/void.json` and a `gen K VOID` line in `lineage.log`). The core's `gens/gen-K/record.json` then has `void: <reason>` and `winner: null`, its ledger a `note` instead of `champion-retained`, and `state.json` `streak` is unchanged: a void generation is neither promoted nor retained |
| `generation-pairing` **new** (D105) | `champion, stored` (the champion's cells the gate used), `champion_nights[{night, library, shipped, O}]`, `noise` (night 1 - night 0 when both ran one library), `candidates[{id, label, official, nights[{night, library, shipped, O, delta, ci90}], base {id, shared, delta, ci90} \| null, vs_repeat?}]`, `repeat? {tag, status, n, drift, noise, unsafe}`, `unsafe?: "rig drift"`, `summary` | the Jane pack (`pack/pairing.ts`), once per generation when every candidate's dev arm (and the repeat, when on) is in; also `gens/gen-K/pairing.json` and a `gen K pairing` block in `lineage.log` |

Every event also carries a stable `id` (dedupe key: the same id twice is one event). `phase` is one
of `screen | day | dev-on | dev-off | guard | heldout` (the night is `dream-*`): **day** shifts are
train-split shifts with L2 on; **dev-on / dev-off** are dev-split shifts with L2 on / off.

`shift-*` replace Ender's `run-started` / `run-scored`, which never existed in the core either: per-run
start and finish must come from the lanes. That matches the "motion is data" rule.

**Withheld shifts (sealed static-only final, R2-AS4-S1 v3).** On the held-out arms of a sealed
static-only final (and their `-complete` re-run arms), `stage/lanes.py` `JobRun._event` writes
each `shift-scored` event unchanged to the private audit `RUN/heldout/sealed-shift-audit.jsonl`.
The live copy in `RUN/events.jsonl` leaves out `success` and `strict` (they are omitted, never
null or false) and adds
`outcome_withheld: "R2-AS4-S1 v3: sealed static-only final; success/strict published after final.json"`.
Validity (`valid`, `invalid_reason`), timing, box, lane and error counts stay. The arm's
`arm-complete` carries `success: null` and `success_withheld`.

After the core writes `RUN/final.json`, `stage/staticcomplete.py` `release_feed` appends every
audit event to `RUN/events.jsonl` unchanged, except `id` + `":released"` and
`released_after_final: "R2-AS4-S1 v3"`. Each event keeps its **original `ts`**. The receipt is
`RUN/heldout/sealed-shift-released.json`.

Consumers must read a `shift-scored` that has `outcome_withheld`, or that has no `success`, as
**not yet scored**. It is not a fail. Ansible (from `Exowatt-Labs/ansible` d3071d4):
- the shift's status is `withheld`, its cell char is `s`, and its phase counts it in `withheld`,
  never in `done`/`ok`;
- the feed line reads `…: sealed, withheld until final`;
- `valid: false` still reads `invalid`.

The release has the same `shift` and the same `ts`, so it replaces the withheld copy by
newest-wins. At an equal `ts`, a scored outcome always beats a withheld one, so the order the two
events arrive in does not matter. Before this change Ansible defaulted a missing `success` to
false, so it showed a withheld shift as `fail` until the release.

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


## Spend and runway (Nov 19; retired by D101, Nov 23)

Retired: `scripts/spend.py` is gone and `/data/jane-hegemon/spend/total.json` is frozen at its last run, so the
publisher's `spend-runway` stops changing; the console thread removes the panel. The text below is history.

The console's money line has two sources. The core's `spend.jsonl` (`core-spend`) and the fleet controller's
`state.json` (`fleet-spend`) were there before; they undercount ([Spend](../operations/spend.md)). The honest total
and its runway come from `scripts/spend.py`'s `/data/jane-hegemon/spend/total.json`:

- **`spend-runway`** (publisher, `--spend-total`, default that file; sent whenever its `as_of` changes, so every 15
  min; id `<source>:spend-runway:<as_of>`, `ts` = `as_of`; no `lineage`, no feed line). Fields, all from
  `total.json` and its `runway` block: `asOf, totalUsd, budgetUsd, stopUsd` (9,200), `alertUsd` (8,000),
  `burnUsdPerHour` (6 h slope), `burnHours` (the window it really spans), `burn24hUsdPerHour?`,
  `fleetBurnUsdPerHour, llmBurnUsdPerHour, otherBurnUsdPerHour` (the 6 h slope's split), `fleetRunRateUsdPerHour?`
  (`fleet/status.json` `usd_h_total`), `runwayHours?, alertHours?, stopEta?, alertEta?` (ms), `stopEtaEt?,
  alertEtaEt?` (`Nov 26 8 AM ET`), `burnAlert` (bool: the $45/h alert is active), `burnAlertUsdPerHour` (45),
  `line` (the runway sentence). Absent numbers are omitted, never 0.
- **Snapshot.** The server keeps the newest `spend-runway` (by `ts`) as `stats.runway` with the same fields plus
  `at`; the status line shows one muted line next to the totals sentence, `runway 7.5 d at $44/h`, and with the
  alert active a neutral glyph and `burn over $45/h` in the same grey (never red or amber). No `spend-runway` yet:
  no line.
- **`spend-burn-alert`** (above) is a lineage event in `events.jsonl`; the console shows it as one neutral feed line.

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

## F_ref: the frozen reference (D83)

F is scored on each lineage's own first-time batch, so it moves with the batch. From lineage 6 (lineage 5 once, out of
band) the frozen reference library (`/data/jane-hegemon/reference/ref-r1rs-2c7c6cb5`: r1-rs 2c7c6cb5 + lineage 4's seed
harness, L2 off) is scored on the same first-time dev cells (`stage.firsttime.dev_off_cells`: same cells, seeds, R) by
`stage/refarm.py`, arm `ref-ft-dev-off`, at the lowest lane priority. **F_ref** is the same statistic as F (the scenario
mean of valid L2-off cells, `scripts/lineages.py ft_f`). F − F_ref is the cross-lineage-comparable number: it reads
"how far the champion is above a fixed library on this batch".

- **Where it lives.** The result is `/data/jane-hegemon/reference/results/lineage-N.json` {lineage, arm, f_ref, cells,
  valid, success, per_scenario {scenario: {n, valid, success, mean}}, per_task, R, tasks, library_sha, harness_sha,
  manifest_sha256, lab_commit, src_ref, exam_cells_sha, at, wall_s, usd}. The arm's lane events (`arm-started`,
  `shift-*` with `candidate: reference, arm: ref-ft-dev-off`) and its own `reference-arm-{spawned,started,finished,
  stopped}` records go to `/data/jane-hegemon/reference/runs/lineage-N/events.jsonl`, **never** to the lineage's
  `events.jsonl`: the core, the gate, the dossier and the drafter never see it (no exam key, nothing under `evals/`).
- **What the console gets.** One `first-time-reference` event per result in the lineage's `events.jsonl` (the driver
  writes it when it reads the file): `f_ref`, `f_champion` (F of the current champion), `f_gen0` (the seed at gen 0),
  `cells`, `valid`. Like every first-time field it carries no task or scenario id. `lineages/lineage-N/STATUS.md` (the
  First-time block) and `lineages/FIRST-TIME.md` (column `F_ref dev`) show it next to F.

## First-time fields (D44)

With an exam `first_time` block (lineage 3+; [Splits & the Vault](splits-vault.md#first-time-split-lineage-3-d44)) the
objective has two parts, `known` (K) and `first_time` (F), O = ½ K + ½ F. The fields below are additive: a run
without first-time tasks has none of them, and every other field means what it meant. **No first-time field ever
carries a task id, a scenario id or a per-scenario number** (the Vault tokens of held-out cells are as opaque as the
known held-out's). The console builds the F curve from them.

| record / event | field | type | value |
|---|---|---|---|
| core `gens/gen-N/record.json` → `selection` | `candidates[].compare.parts.known`, `candidates[].compare.parts.first_time` | `{cand, champ, delta, ci90: [lo, hi], lower, n: [a, b]}` | Each part's objective for the candidate and the champion, its delta, the bootstrap CI90 and the one-sided lower bound at the rule's confidence, from the same resamples as `compare.objective` (which is O). `n`: paired runs per arm in the part. |
| core `final.json` → `final` | `criteria.dev_parts`, `criteria.heldout_parts` | `{pass, detail}` | Non-inferiority of both parts (dev: `tol`; held-out: `heldoutTol`). `criteria.heldout_score` is then on held-out O. |
| core `final.json` → `final` | `arms["champ-dev" \| "champ-guard" \| "champ-heldout" \| "seed-heldout"].parts` | `{known: number, first_time: number}` | Each arm's part objectives; `seed-heldout.parts.first_time` vs `champ-heldout.parts.first_time` is the lineage's F held-out. |
| core `final.json` → `final` | `comparisons.dev`, `comparisons.heldout` | the `compare` shape above | The comparisons behind the criteria (champion vs the seed). |
| `events.jsonl` | `first-time` | `{candidate, split, arm, F, K, O, ft_scenarios, ft_cells, ft_valid, gen?, examDigest?}` | One per scored arm (dev rounds, champion re-scores, final arms): F (first-time scenario mean of valid L2-off cells), K (known scenario mean), O; `arm` is the core's eval tag (`g0-dev`, `g2-<id>-dev`, `g3-champ`, `final-champ-heldout`, …). The per-generation F of the champion is the `first-time` event of its latest dev arm. |
| `events.jsonl` | `lineage-started.first_time` | `{dev_scenarios, dev_cells, heldout_tokens, reps}` | The first-time cell plan (counts only; `splits.dev` / `splits.heldout` include the first-time cells). |
| core `lineage.log` | `gen N <id>: objective … ; known a vs b (delta, lower); first_time c vs d (delta, lower); PASS \| fail (…)` | text | The headline log line; `gen 0 seed: dev objective O (known K, first_time F)`. |

The lineage driver turns the same numbers into the trend table `lineages/FIRST-TIME.md` (F dev of the gen-0 seed and
of the current champion every generation, F held-out at the final) and the STATUS block "First-time score F".

## Task diversity (D60)

The lineage driver emits a `task-diversity` event into the running lineage's `events.jsonl`. It does so once per
change of the [task diversity ledger](diversity.md)'s aggregates (`ledgerSha` changes), including the held-out
supplement merged in. **Numbers only**: no task id, title or label ever appears.

```json
{"event": "task-diversity", "side": "system", "actor": "lineages", "ledgerSha": "16 hex",
 "sets": {
   "all":     {"n": 25, "axes": {"task": 25.0, "verb": 3.19, "object": 14.32, "scene": 7.85, "lighting": 3.96, "recovery": 1.18},
               "distinct": {"task": 25, "verb": 7, "object": 20, "scene": 9, "lighting": 4, "recovery": 2}},
   "in_exam": {"n": 5,  "axes": {...}, "distinct": {...}},
   "ready":   {"n": 1,  "axes": {...}, "distinct": {...}}},
 "batches": {"known": {...}, "L3 batch": {...}, "L4 batch 1": {...}, "L4 batch 2": {"n": 0, ...}},
 "weakest": {"in_exam": "recovery", "all": "recovery", "ready": "verb"},
 "target": {"verb": 1.0, "object": 2.0, "scene": 1.0, "lighting": 0.5, "recovery": 0.5},
 "sealedMerged": true,
 "summary": "task diversity (effective number) over tasks in exams: verb 2.38, object 5.74, ...; weakest recovery"}
```

| field | meaning |
|---|---|
| `sets.<set>.axes.<axis>` | the effective number (Hill q=1 = exp of the Shannon entropy of the shares; k equally common values give k) |
| `sets.<set>.distinct.<axis>` | distinct values on the axis |
| `sets` | `all` = every task ever authored; `in_exam` = in-exam or graduated (held-out included); `ready` = the ready pool |
| `batches` | the same per authoring batch, in `batch_order` |
| `axes` | `task` (= n), `verb`, `object` (classes acted on), `scene`, `lighting`, `recovery` (kit recovery) |
| `weakest` | the steering axis with the lowest effective number, per set; the next batch authors toward `weakest.in_exam` |
| `target` | the per-lineage growth target over `in_exam` (a target, not a gate) |

Suggested console view: one small-multiples row per axis with the `in_exam` effective number per lineage (from the
latest event of each lineage) against the target line, the weakest axis marked by its text colour. The view stays
still between events: a change of the ledger is the only thing that moves it.

A GPU training job's training-data diversity (lineage 4) rides on the existing `gpu-train-finished` event (and the
night's `gpu_train.jobs[]`) as `diversity: {by, n, effective {task, condition, profile, scene, lighting, verb, clip},
distinct {...}, vendi {vendi_frames, vendi_frames_raw, vendi_clips, frames, clips, encoder, encoder_sha256,
measured}}`.


## Generation timing (Nov 18)

Felipe: where does a generation's wall time go? Two sources feed the console's **Timing** page, one file per lineage
each.

### `<run>/timing.jsonl`: derived intervals (every lineage)

`scripts/timing.py` derives stage intervals from what a run already records and appends them to `<run>/timing.jsonl`,
the **only** file under `runs/` it writes (append-only; `events.jsonl` is never touched). The `jh-timing` user timer
runs it every 5 min from its own detached checkout of origin/main (`/data/jane-hegemon/timing/repo`), so lineages 1-3
are backfilled and the running lineage stays current. Re-running it with nothing new appends nothing. The Ansible
publisher tails the file like `events.jsonl`.

An **ended** lineage (`ended.json`) gets exactly one more pass, the first that *starts* after `ended.json` exists (it
closes the last generation as `ok` / `stopped`); the job records it as one line in its own state file
`/data/jane-hegemon/timing/final-pass.jsonl` (`lineage, pass_start, ended_mtime, lines`) and never writes into that run
directory again (the seed check caches an ended run directory by its files' stats). Lineages that had ended before this
rule (Nov 25) are recorded `bootstrap: true` and got no pass. Two intervals that share every key field (lineage 2: an arm
logged twice with the same start; lineage 4: two rehearsal passes) get distinct keys (the second hashes `<fields>#2`);
before, the shared key made every run re-append one of the pair (lineage 2's `rev` reached 1945).

Each line is one record; `key` is stable across runs, `rev` grows when an interval changes (an open interval closing, a
generation finishing). **The newest `rev` of a key wins**; `void: true` retires a key that is no longer derived. Lines
carry no `id`: the publisher gives each line its own (`<run>:timing.jsonl:<byte offset>`), as for `events.jsonl`.

| `event` | fields |
|---|---|
| `stage-timing` | `key, rev, ts` (when derived), `schema: 1`, `lineage, gen, stage, start, end` (ISO; `end: null` = still open), `wall_s`, `provenance` (`event` \| `log` \| `inferred`), `source` (what it was read from), `outcome`; optional `candidate, arm, backend, night, repeat, attempt, n, usd, reason, kind` and `parts` (below) |
| `generation-timing` | `key` (`timing:<lineage>:gen-<n>`), `rev, ts, schema, lineage, gen, start, end, as_of, wall_s, outcome` (`ok` \| `open` \| `stopped`), `critical_candidate`, `segments[] {stage, start, end, wall_s}`, `by_stage {stage: s}`, `where {category: s}`, `provenance: derived`; with a capacity incident over it also `capacity[] {start, end, wall_s, provenance, campaign?, boxes_down?, lanes_down?, lanes_live?, lanes_planned?, min_lanes?}` (clipped to the generation) and `starved_s` / `starved_by_stage`: the critical-path work the incidents overlapped (lane-starved time; it overlaps the stages, never adds to them) |

`stage` of a `stage-timing` record:

| stage | interval | provenance |
|---|---|---|
| `draft` | one drafter attempt: dossier written / process start → the core's `draft gen` spend row. `outcome` `ok` \| `failed` (a crash, a filtered or dropped response), `usd` | log |
| `rescore` | the champion's re-score arm `g<N>-champ-*` | event |
| `day`, `dev`, `guard`, `final` | one arm (`arm-started` → `arm-complete`), per backend; `outcome` `ok` \| `interrupted` (open at a restart; the new process resumes its lane job, keeping the cells it pulled) \| `open` \| `stopped` (still open when its generation stopped: the lineage ended under it) | event |
| `speculative` | a D64 speculative dev arm (`spec-dev-off` / `spec-dev-on`), which runs during the nights at the lowest lane priority | event |
| `night` | one night attempt (`dream-started` → `dream-finished` \| `night-failed`); `outcome` `void` when a restart killed it (re-run whole) | event |
| `rehearsal` | one rehearsal pass: its `rehearse-<tag>-new/old` arm pair (`repeat` i for `-r<i>`); `outcome` `cutoff` when the night's deadline stopped it | event |
| `round` | a candidate's round: its first arm → `round <cand>: done` (round.log) or its last dev arm | event / log |
| `restart` | the lineage process was down: the last thing the run wrote → the restart line (`lineages: restart`, `boundary-restart: restarted`, a second `gen N resumed`) | inferred |
| `capacity` | a lane-capacity incident: `capacity-incident` started → ended (event), or, for a lineage with a plan (`capacity.json` `campaign`), the campaign's boxes stopped inside a generation → started again or replaced, from the fleet controller's `fleet/mutations.jsonl` (log; the start call, lanes come up minutes later); `boxes_down`, `lanes_down` (from `fleet/state.json`), `lanes_live`, `lanes_planned`, `min_lanes` when known. Lineage 3 gen 1: jh-l1-8 / -9 stopped by the idle sweep at 18:17 / 18:22Z, replaced 21:44Z | event / log |

`parts` (seconds inside the interval): arms `{compute, server_start, box_wait, tail}`: compute = a shift of the arm
running; server_start = a lane launched (round.log) whose first episode has not started; box_wait = cells with neither
(no free lane: boxes, queue, L2-on cap); tail = after 90 % of the arm's cells were scored (overlaps the others). Nights
(from Jane's own session file) `{wall_s, llm, llm_calls, tools, rehearsal_wait, overhead, agent_wall_s, cap_min,
rehearsals}`: llm = model latency (request → reply); rehearsal_wait = tool calls that wait on the rig (`rehearse
--wait`, `sleep N` / poll loops); overhead = wall − llm − tools.

A generation's window: gen 0 = `lineage-started` → the core's `gen 0 seed:` line; gen N = gen N−1's end → its
`record.json` `at`. `segments` is the **critical path**: at each moment the stage the generation waited on, by priority
`restart`, `draft`, `lost` (a voided night), `rescore`, `guard`, then the critical candidate's (its round ends last)
`dev`, `night`, `day`, its `speculative` arm as `dev` (only where nothing else of it runs: never inside its night),
then any candidate's; nothing running = `verdict` after the last arm, else `idle` (≥ 60 s; a
shorter sliver is `other`). `where` splits the critical path by cause: `llm` (drafter + Jane's night model time),
`draft_failed`, `compute`, `server_start`, `box_wait`, `rehearsal_wait`, `night_tools`, `night_overhead`,
`night_unsplit` (no session on disk yet), `arm_unsplit`, `restart`, `lost`, `idle`, `verdict`, `other`.

Nothing is invented: a stage with no record has no interval, and every interval says where it came from.

### Timing events in `events.jsonl` (lineage 4+, `JH_TIMING_EVENTS=1`)

`scripts/lineage.sh` sets `JH_TIMING_EVENTS=1` for lineage ≥ 4. It is an environment flag, never an exam key, so
lineages 2 and 3 keep their exam digests (`f1ab97fb75aa681f` from a worktree / `e25720155a3f6551`) and their event
streams byte for byte. All additive; `timing.py` reads them when present.

| event | fields | source |
|---|---|---|
| `process-started` | `pid` (+ `gen` when known) | `pack/pack.ts`, once per core process: a restart is a new pid |
| `draft-started` / `draft-finished` | `gen` (+ `k`) | `pack/pack.ts`: the dossier hook (right before the drafter call) / the screen (the drafted set) |
| `stage-started` / `stage-finished` | `stage` (`round` \| `day` \| `nights` \| `dev` \| `eval`), `candidate, pid`, finished: `wall_s` (+ `nights, split, tag, outcome`) | `stage/round.py` `timing_event` |
| `lane-launched` | `job, lane, box, box_name, cells, l2_on, waited_s?` + the job's `candidate, split, phase, arm, night, backend` | `stage/lanes.py`: launch → the lane's first `shift-started` = simulator start |
| `lanes-waiting` | `job, cells, reason` (`no free lane` \| `L2-on cap` \| `rehearsal first`, D63) + the job's identity | `stage/lanes.py`: once per wait; the next `lane-launched` carries `waited_s` |
| `rehearsal-started` / `rehearsal-repeats-started` | `candidate, night?, round, n, id, orders, sha` | `night/run.py` (the rehearsal service; `-finished` / `-cutoff` exist since lineage 3) |

## Capacity incidents (Nov 18)

`scripts/capacity_check.py` (user timer `jh-capacity.timer`, every 10 min, from a detached worktree of origin/main at
/data/jane-hegemon/capacity/repo) compares a running lineage's live lanes with its plan and appends to that lineage's
`events.jsonl` only on a transition:

```json
{"ts": "...", "lineage": "lineage-3", "gen": 2, "examDigest": "...", "event": "capacity-incident", "side": "system",
 "actor": "capacity", "state": "started" | "ended", "campaign": "jh-l1", "lanes_live": 30, "lanes_planned": 48,
 "nights_running": 6, "boxes_down": ["jh-jh-l1-8", ...], "since": "<started ts, on ended>", "min_lanes": 30,
 "summary": "jh-l1: 30 of 48 planned lanes live (6 night(s) running)"}
```

- The plan is `runs/lineage-N/capacity.json` `{"campaign", "planned_lanes", ...}`. For lineage 3 the operator wrote
  it. From lineage 4 on, the lineage driver writes it at the start from `scripts/capacity_plan.py` (D63; see below).
  No file, no check.
- Live lanes are the lanes of the campaign's running, ready boxes (`fleet status --json`). A night counts as running
  while its `rounds/<id>/night/` has no `night.json` and was written in the last 15 min.
- Why: on Nov 18 an idle sweep in a restart gap left lineage 3 gen 1's six nights on 30 of 42 lanes, and five full
  rehearsals were cut at the cap without any record. The Timing page shows incidents on the generation's time line.

## Speed levers (D63, lineage 4+)

[D63](../decisions/index.md) adds these events. All are additive. They appear only when `scripts/lineage.sh` set the
lever's flag (lineage ≥ 4) or, for the driver's two, only for lineage ≥ 4. Lineages 1-3 write none of them.

| event | fields | source |
|---|---|---|
| `capacity-plan` | `campaign, planned_lanes, lanes_needed, lanes_per_night, lanes_per_night_min, nights_in_flight, nights_max, achievable_spot_lanes, mujoco_lanes_needed, summary`; `side: system`, `actor: lineages` | `scripts/lineages.py` at the lineage's start, with `runs/lineage-N/capacity.json` (`scripts/capacity_plan.py`) |
| `warm-pool` | `campaign, lanes_live, lanes_planned, max_usd, usd_h_cap_extra?, summary`; or (D64) `release, lifecycle: on-demand, lanes, why` | `scripts/lineages.py` `keep_warm`: the driver started a `fleet up` to the plan (at most every 30 min), or released an idle on-demand box first (`release_on_demand`) |
| `night-queued` / `night-slot` | `candidate, night`; queued: `nights_running, nights_max`; slot: `waited_s` | `stage/round.py` `night_slot` (`JH_NIGHT_SLOTS`): a night waited for one of `nights_max` slots / got one |
| `dev-early` | `candidate, night, nights_left` | `stage/round.py` (`JH_DEV_PER_NIGHT`): night k's dev arms started while other nights of the round still ran |
| `tail-dup` | `job, state` (`launched` \| `adopted` \| `dropped`), `cell_key, lane, box, why?` + the job's `candidate, split, phase, arm, night` | `stage/lanes.py` (`JH_TAIL_DUP`): a lost-lane duplicate. Only `adopted` ever affects a row, and then it is the requeued attempt today's rule would run. A duplicate never emits `shift-started` / `shift-scored` until it is adopted |
| `dev-speculate` | `candidate, state, library_sha`: `started` (`cells_off, cells_on, d28_settled`), `adopted` (`night, arms`), `discarded` (`why, cells_done, cells_stopped, lane_min_done, lane_min_stopped, usd`), `date-mismatch` (`night, arm, days, cells_done, lane_min_done`; emitted until Nov 20 only: the pair is now keyed on the round, D64), `early-stop` (`margins`: per night its latest rehearsal's `n, wins, losses, floor, ship`; Nov 20: every night already passes its ship test, a `discarded` follows) | `stage/round.py` `Speculation` (`JH_DEV_SPECULATE`, D64): the speculative dev pair's life. Its cells' `shift-*` events carry arm `spec-dev-off` / `spec-dev-on`; adopted ones become the night's `dev-off[-nK]` / `dev-on[-nK]` arms |

The waiting rehearsals live in `fleet/rehearsal-waiting.json` (`JH_REHEARSAL_FIRST`), every waiting
non-speculative job in `fleet/lanes-waiting.json` (`JH_DEV_SPECULATE`), and the night slots in
`runs/lineage-N/night-slots.json`. None is an event stream.

## Per-night reporting and the champion repeat (D105)

Reporting only: nothing here is read by the core's `compare`, a gate or promotion (the gate keeps the champion's cells
the registered rule names, `state.championRuns`: `g0-dev` or `g<K>-champ`).

- **Per night.** A candidate's dev score is the mean of its nights (D27). `gens/gen-K/pairing.json` gives, per night,
  the library that night's dev arms ran on (a shipped night: the library it shipped; a night that kept its input: the
  input library, i.e. the seed library or the chosen start library), its objective, and its paired difference from the
  champion beside the mean (the gate's number, from `record.json` when written). Lineage 8 generation 1: each
  candidate's shipped night was level with the champion and its kept night (the raw start library) carried the loss.
- **Repeat noise.** When the champion's two nights ran the same library, night 1 against night 0 is the noise of
  measuring one configuration twice (`champion.noise`).
- **Shared base.** When a candidate's every change is also in another candidate of the generation (a shared start
  library, a carried component), the report pairs it with that base-only candidate (`base`).
- **The champion repeat** (D105 item 1; operator switch `/data/jane-hegemon/driver/champion-repeat-lineage-<n>.json`
  `{"from_gen": K, "why": "..."}`, off without it, read at every generation's start). From generation K on, once the
  first candidate of the generation starts a dev arm, the pack runs the champion's own re-score path (`stage.round eval
  --split dev`, tag `g<K>-champ-repeat`: arms `g<K>-champ-repeat-off`/`-on` per night, the champion's own libraries,
  every dev cell, both L2 settings) on the same lanes and hours as the candidates' dev arms. Its runs land in
  `evals/g<K>-champ-repeat.json` (the core never reads that tag). The report adds `repeat.drift` (the repeat against
  the stored cells, paired, 90 % interval) and each candidate's `vs_repeat` beside its official delta; when the drift's
  interval clears 0 by more than the repeat noise, the `gen K pairing` lines and the event carry `unsafe: rig drift`
  and Hegemon decides before anything is adopted on that verdict. Resume-safe: finished arms are cached
  (`rounds/<champion>/arms/`), a lane job resumes by id.

