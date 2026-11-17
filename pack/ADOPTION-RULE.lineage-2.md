# Lineage 2 adoption rule (Hegemon ↔ Jane)

Pre-registered {{REGISTERED_AT}} by Hegemon, before gen 0 and before any final number of lineage 2.
Exam digest `{{EXAM_DIGEST}}` (pack `jane`, domain `harness`; `pack/exams/lineage-2.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`).
Held-out sets drawn and sealed by the Vault: digest `{{VAULT_DIGEST}}` ({{HELDOUT_TOKENS}} opaque scenario tokens ×
{{HELDOUT_REPS}} reps; ids and seeds are not written here). Repo commit `{{REPO_COMMIT}}`, hegemon core `{{CORE_COMMIT}}`.

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (7a5b496+) with the Jane pack's `gate` (`pack/pack.ts` `janeGate`).

## What is measured

Lineage 2 repairs lineage 1's exam (D26): every cell now has its own seed, so its own layout (`stage/round.py`
`cell_seed`: base + 20 × (condition × 2 + profile) + rep). Lineage 1 had seed = base + rep for every condition, so
its dev measured 3 layouts. Reps are 4 on dev, guard and held-out. Severity, conditions and profiles are unchanged.

**Two nights per arm (D27).** Every round, the seed's included, runs two independent nights on the same day log and
ships two libraries. Every dev, guard and held-out cell is run with both, and its score (and `strict`, `success_on`,
`llm_calls_on`, `l1_ms_p95`) is the mean over the two: 0, 0.5 or 1. A cell counts only if both libraries ran it
validly. This holds for the gate and the final alike, for the champion and the seed. Lineage 1 showed one night can
move a library's dev score by ~5 points (r1 → r2: 8 wins / 2 losses on the same cells), as much as a harness change
can, so a single night per arm would let night luck decide.

- **Cell** = scenario (`P4a/<condition>/<reg|hard>`, or a Vault token on held-out) × seed. Both arms of every
  comparison run the same cells; a comparison counts only cells valid in both arms (paired). An inference-provider
  outage, a lost spot box or an apparatus failure is invalid, never a failure.
- **Score** (the objective) = the referee's `success_referee` with the language model switched **off** (L2 off:
  no Jev, no Jane): what the robot does on its own after the night of learning the harness produced.
- Secondary metrics per cell: `strict` (= `success_referee_strict`), and on dev only `success_on` (L2 on: Jev +
  Jane realtime as backup), `llm_calls_on` (questions to Jev + Jane per shift, L2 on), `l1_ms_p95`.

## Statistic (one for gate and final)

Paired, scenario-stratified bootstrap over matched cells, 4000 resamples, seed 7, **one-sided 90 % lower bound
of (champion − seed) > 0** (`promotion.json`: confidence 0.9, paired true). The exact two-sided sign test on
discordant cells is reported alongside and decides nothing.

## Adopt the final champion only if ALL hold (`final.json` `adopt`)

1. **Dev gain** (`dev_gain`): the champion's final dev re-run vs the seed's gen-0 dev runs, L2-off success, lower
   bound > 0 under the statistic above.
2. **Guard** (`guard`): the champion's guard mean ≥ the seed's guard mean − 0.05.
3. **Held-out** (`heldout_score`): the champion's held-out L2-off success ≥ the seed's (same pass, same cells).
4. **Dev secondary gates** (`pack_dev`, champion final dev vs seed gen-0 dev, paired cells): L2-on success not
   more than 0.05 below; LLM calls per shift (L2 on) ≤ 1.25 × the seed's + 0.5; median fast-layer p95 ≤ 50 ms;
   strict success not more than 0.05 below.
5. **Held-out secondary gate** (`pack_heldout`): held-out strict success not more than 0.05 below the seed's.

`heldout_categories` has no categories in this pack and always passes. Re-test clause: none. Nothing else is
re-run. If no candidate was ever promoted the champion is the seed and lineage 2 is not adopted.

## The bar (separate from adoption)

Reported, never used to adopt: the champion's held-out L2-off success on the `reg` profile against the standing
E1.4 rate (93/105 = 88.6 %, robo-novel's validation pool, which this lineage never touches). The loop's `--bar` is
0.95 dev L2-off success (stop early if reached).

## Stops

`STOP` file, `--max-usd 3000` (GPU + tokens, all of lineage 2 including final), plateau 3 generations without a
promotion, the bar, or 8 generations.

If adopted: the next lineage starts from the champion's harness and its night's library. If not adopted: main keeps
the seed harness; the next lineage changes approach.
