# Demo lineage adoption rule (Hegemon ↔ Jane, single machine)

Pre-registered {{REGISTERED_AT}} by `scripts/demo.py`, before gen 0 and before any final number of this demo run
(preset `{{PRESET}}`, {{MODE}}). Exam digest `{{EXAM_DIGEST}}` (pack `jane`, domain `harness`; `{{EXAM_FILE}}`,
`pack/promotion.json`, `pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed
in `pack/pack.ts`). Held-out set drawn and sealed by the Vault's local store: digest `{{VAULT_DIGEST}}`
({{HELDOUT_TOKENS}} opaque scenario tokens × {{HELDOUT_REPS}} reps; ids and seeds are not written here). Repo commit
`{{REPO_COMMIT}}`, hegemon core `{{CORE_COMMIT}}`.

This is the production rule (`pack/ADOPTION-RULE.lineage-1.md`) applied to a demo-sized exam. Applied mechanically to
`final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0 seed on held-out, one
pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced `final.json`: hegemon core
`finalPass` with the Jane pack's `gate` (`pack/pack.ts` `janeGate`).

## What is measured

- **Cell** = scenario (`P4a/<condition>/<reg|hard>`, or a Vault token on held-out) × seed, one MuJoCo episode on this
  machine (`stage/locallanes.py`). Both arms of every comparison run the same cells; a comparison counts only cells
  valid in both arms (paired). An apparatus failure (an episode that wrote no result, a lost process) is invalid,
  never a failure.
- **Score** (the objective) = the referee's `success_referee` with the language model switched **off** (L2 off: no
  Jev, no Jane): what the robot does on its own after the night of learning the harness produced.
- Secondary metrics per cell: `strict` (= `success_referee_strict`), and on dev only `success_on` (L2 on: Jane
  realtime as backup; on MuJoCo Jane gets text only, no camera frames), `llm_calls_on`, `l1_ms_p95`.

## Statistic (one for gate and final)

Paired, scenario-stratified bootstrap over matched cells, 4000 resamples, seed 7, **one-sided 90 % lower bound of
(champion − seed) > 0** (`promotion.json`: confidence 0.9, paired true). With a demo's handful of cells this bound is
rarely above 0: "not promoted" and "not adopted" are the expected, honest outcomes of a small run.

## Adopt the final champion only if ALL hold (`final.json` `adopt`)

1. **Dev gain** (`dev_gain`): the champion's final dev re-run vs the seed's gen-0 dev runs, L2-off success, lower
   bound > 0 under the statistic above.
2. **Guard** (`guard`): the champion's guard mean ≥ the seed's guard mean − 0.05.
3. **Held-out** (`heldout_score`): the champion's held-out L2-off success ≥ the seed's (same pass, same cells).
4. **Dev secondary gates** (`pack_dev`, champion final dev vs seed gen-0 dev, paired cells): L2-on success not more
   than 0.05 below; LLM calls per shift (L2 on) ≤ 1.25 × the seed's + 0.5; median fast-layer p95 ≤ 50 ms; strict
   success not more than 0.05 below.
5. **Held-out secondary gate** (`pack_heldout`): held-out strict success not more than 0.05 below the seed's.

If no candidate was ever promoted the champion is the seed and the demo lineage is not adopted.

## Stops

`--generations 1` (one drafted generation after the seed), `--bar 1.01` (never stops early on the bar).
