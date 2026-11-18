# Lineage 2 — status

Started Nov 17, 10:38Z (unit `jane-lineage-2`, run dir `/data/jane-hegemon/runs/lineage-2`).
`scripts/lineage.sh start 2 --generations 8 --candidates 3 --max-usd 3000 --bar 0.95`.

| | |
|---|---|
| Exam | `8f733e677d6e442c` (`pack/exams/lineage-2.json`; P4a, 21 conditions × reg/hard, Isaac) |
| Vault | 42 held-out tokens × 4 reps, sealed (`55bfa5457dcbf0a6/fc5790e344c63a10`) |
| Rule | `ADOPTION-RULE.md` sha256 `b0c5842d3059f485…`, registered 10:38:37Z |
| Seed | Jane r1 library `be72532c` + the seed harness (lineage 1 was not adopted) |
| Changes from lineage 1 | D26 per-cell seeds (every cell its own layout), reps 4; D27 two independent nights per round, cells scored as the mean over both libraries |

## Gen 0: seed scored (Nov 17, 15:52Z)

Exam 8f733e677d6e442c, two nights per round (D27), every cell its own layout (D26).

- **Nights**: neither shipped, so the seed library stays r1 (ca293f89).
  - Night 0: 3 rehearsals, last one 5W/6L, $23.70.
  - Night 1: 2 rehearsals, last one 3W/5L, $15.89 (hit the 120-min cap).

  Lineage 1's single seed night shipped r2 at 10W/2L on a rehearsal with 3 layouts. With 84 distinct layouts, two
  independent nights each failed to beat r1.
- **Dev, L2 off**: 0.857 (288/336 over both libraries, each cell the mean over the two nights).
  - Library 0 scored 0.875 and library 1 scored 0.839. Both are r1, so the gap is Isaac's own run-to-run noise.
  - The nights disagree on 16/168 cells (night-variance).
- **Dev, L2 on**: 72/84 (0.857).
- **Guard**: 0.804 (135/168). The nights disagree on 7/84.
- **Diagnostics**: 0 critical. The saturation / unreachable-bar findings from lineage 1 are gone.
  - Warnings: physics blow-ups. Each night's dev-off has 3-4 (cart_offset reg #960401; hand_block_path); the guard has
    2 (hand_block_path reg #961561/#961562); the day has 1 (#940680). Blow-ups are scored as failures under the frozen
    lab rule (open item for lineage 3, physical-ai-lab#3).
  - One Jev error each in dev-on and the day.
- **Spend**: $59.61.
- **Gen 1** drafted 15:56Z. Three candidates, each with two nights:
  - `ship-by-change` (person-in-work-area: hand checker vs gloves);
  - `ask-jane-on-confident-retry` (station/object moved, no grasp);
  - `mine-from-lost-orders` (nudges).

## Gen 1: champion retained (Nov 17, 22:14Z)

The seed r1 harness stays champion (streak 1 of 3 to plateau). No candidate reached the guard.

| Candidate | Nights | Dev L2-off | L2-on | LLM calls/shift (L2 on) | Jane calls/shift | Gate |
|---|---|---|---|---|---|---|
| champion (seed) | r1 ×2 | 0.857 | 0.857 | 0.27 | 0.012 | — |
| `ship-by-change` | n0 shipped r2 (5W/2L), n1 kept r1 (4W/5L) | 0.842 (Δ −0.015, 90% CI [−0.042, 0.012]) | 0.893 | **5.94** | 0.024 | fails: objective lower bound ≤ 0; LLM-calls gate (5.94 > 0.27×1.25+0.5) |
| `ask-jane-on-confident-retry` | r1 ×2 (n0 4W/6L, n1 3W/8L) | 0.845 (Δ −0.012, CI [−0.033, 0.009]) | 0.845 | 0.48 | **0.155** | fails: objective lower bound ≤ 0 |
| `mine-from-lost-orders` | r1 ×2 | not measured (D28: nothing changed) | | | | screened out |

- **What it shows.**
  - `ship-by-change`'s shipped r2 makes the fast layer defer much more often. That buys +0.036 L2-on success at 22× the
    Jev calls and costs autonomy (L2-off −0.015).
  - `ask-jane-on-confident-retry` reached Jane 13× more often (0.155 vs 0.012 calls/shift, the D25 lever), but L2-on
    success did not move. Asking Jane on Jev's confident retries alone is not enough; lineage 3's repeat-family trigger
    (D32/D36) asks on repeated failures whichever layer answered.
- **Diagnostics** (gen 1, `diagnostics/gen-1.json`).
  - Critical: `everyone-passes` on 14 of 42 dev scenarios (all 3 measured arms at 1.00). This could not fire at gen 0
    with one arm. The saturated scenarios are nominal reg/hard, camera_dropout hard, different_ball reg,
    distractors_near reg, friction_low reg/hard, light_change hard, v2 camera_dropouts reg/hard, cart_parked_badly hard,
    light_flicker hard, stall_short reg/hard. The objective can only move on the other 28.
  - Warnings: sim-blowups 34, blowup-decides 2, llm-errors 4, rehearsal-noise 1. Night-variance: the nights disagree
    on 16-17/168 dev cells per arm (~0.10), the noise-floor finding again.
  - The `exam-diagnostic` event for gen 1 was emitted twice (22:20:17Z and 22:20:21Z, identical findings; an operator
    re-run). The console shows it twice.
- **Incident.** At 20:21Z earlyoom (devbox out of memory) killed the round processes and the lineage exited. It resumed
  at 20:42Z with the same candidates and no rework (hegemon#12; ops page "Devbox guard"). D28 is live from that restart.
- **Spend.** Honest total for the whole effort: $446.58 of $5,000 at 22:15Z (scripts/spend.py).
- **Gen 2**, drafted 22:18Z: `rehearse-twice-the-orders`, `open-groups-tried-on-twin`, `log-every-third-frame`.

## Gen 2: champion retained (Nov 18, 02:46Z)

The seed r1 harness stays champion (streak 2 of 3 to plateau). No candidate reached the guard.

| Candidate | Nights | Dev L2-off | L2-on | LLM calls/shift (L2 on) | Gate |
|---|---|---|---|---|---|
| champion (seed) | r1 ×2 | 0.857 | 0.857 | 0.27 | — |
| `rehearse-twice-the-orders` (recipe: night cap 240 min, 168 cells, wait 180 min) | n0 shipped (6W/5L), n1 kept r1 (4W/8L) | 0.857 (Δ 0.000, 90% CI [−0.024, 0.024]) | 0.881 | **3.38** | fails: objective lower bound ≤ 0; LLM-calls gate |
| `open-groups-tried-on-twin` (recipe: first pass 3 per group) | n0 shipped (5W/4L), n1 shipped (6W/5L) | 0.860 (Δ +0.003, CI [−0.021, 0.027]) | 0.869 | **2.30** | fails: objective lower bound ≤ 0; LLM-calls gate |
| `log-every-third-frame` | r1 ×2 | not measured (D28: nothing changed) | | | screened out |

- **A pattern across gens 1-2.** Every arm scored on a newly shipped night library makes the L2-on fast layer defer to
  Jev far more: 5.94, 3.38 and 2.30 LLM calls per shift against the champion's 0.27 (gate ceiling 0.84), for at most
  +0.036 L2-on success and no L2-off gain. All three shipped libraries won their last rehearsal by a single order
  (W−L +1), inside the r1-vs-r1 noise (~0.10 of cells disagree; D34 is lineage 3's fix).
- **Night cap.** `rehearse-twice-the-orders` raised its own night cap to 240 min (a student knob, clamped at 240),
  so its 173-min night was within cap. The night cap's real hole was the post-agent rehearsal wait (6 of 14 lineage-2
  nights ran 3-40 min past their cap); lineage 3 makes the cap hard (D42).
- **Diagnostics** (gen 2): `everyone-passes` critical on 18 scenarios (more arms, so more cells at 1.00 everywhere);
  `blowup-decides` critical twice: 1-2 discordant dev cells per candidate involve a physics blow-up, enough to flip
  a ±0.003 delta (lineage 3 scores blow-ups invalid, D30). Night-variance 0.08-0.12; 2 Jev errors in dev-on.
- **Spend.** Honest total $571.62 of $5,000 at 02:45Z.
- **Gen 3**, drafted 02:51Z: `room-to-revise`, `leave-finished-orders-alone`, `unsure-still-answers`. If the champion
  is retained again, lineage 2 plateaus (3 generations) and the driver freezes and starts lineage 3 (no promotion, so
  no final).

## Gen 3: champion retained; lineage 2 ends on plateau (Nov 18, 07:20Z)

The seed r1 harness stays champion (streak 3 of 3): **lineage 2 ended at 07:22:46Z on plateau, with no promotion. It
is not adopted, there is no final, and the held-out stays sealed.** No candidate reached the guard.

| Candidate | Nights | Dev L2-off | L2-on | LLM calls/shift (L2 on) | Gate |
|---|---|---|---|---|---|
| champion (seed) | r1 ×2 | 0.857 | 0.857 | 0.27 | — |
| `room-to-revise` | n0 shipped (5W/5L), n1 kept r1 (5W/8L) | 0.848 (Δ −0.009, 90% CI [−0.033, 0.015]) | 0.881 | 0.43 | fails: objective lower bound ≤ 0 |
| `leave-finished-orders-alone` | n0 kept r1 (4W/7L), n1 shipped (4W/4L) | 0.833 (Δ −0.024, CI [−0.048, 0.000]) | 0.881 | 0.29 | fails: objective lower bound ≤ 0 |
| `unsure-still-answers` | r1 ×2 (4W/6L, 4W/12L) | not measured (D28: nothing changed) | | | screened out |

- **The drafter learned the LLM-calls gate.** Gen-3 libraries stay near the champion's deferral (0.43 and 0.29 calls per
  shift against 0.27, inside the gate's 0.84), where gens 1-2 shipped 2.30-5.94. L2-on rose to 0.881 for both, but
  L2-off, the objective, did not move (−0.009, −0.024).
- **Both shipped libraries won their last rehearsal by zero orders** (W−L 0, the lineage-2 floor). That is the
  r1-vs-r1 noise D34 removes in lineage 3 (majority re-runs, W−L ≥ 2).
- **Diagnostics** (gen 3): `everyone-passes` critical on 16 scenarios. Warnings: `sim-blowups` 23, `blowup-decides` 2,
  `llm-errors` 2, `rehearsal-noise` 1. Night-variance 0.09 and 0.12 (`leave-finished-orders-alone`, warning).
  `stagnation-plateau`.

## Lineage 2 summary

| | |
|---|---|
| Exam | `8f733e677d6e442c` (from `~/src/jane-hegemon`), rule b0c5842d, D26 per-cell seeds, D27 two nights, D28 from gen 1 |
| Generations | gen 0 (seed scored) + 3 drafted generations, 9 candidates: 6 measured, 3 screened out by D28 |
| Result | champion = seed r1 harness + library `ca293f89`, dev L2-off 0.857, guard 0.804; no promotion |
| Ended | 07:22:46Z Nov 18, plateau (3 generations without a promotion); not adopted, no final, held-out sealed |
| Spend | $363.31 by the core's ledger; honest total for the whole effort $708.11 of $5,000 at 07:15Z (scripts/spend.py) |
| First-time score F | none (first-time tasks start in lineage 3; `lineages/FIRST-TIME.md`) |

**What lineage 2 taught (each item is now a lineage-3 instrument change, none tuned on a lineage-3 score):**
- **The night ship rule was noise.** Shipped libraries won by W−L 0 or +1, inside r1-vs-r1 disagreement (~0.10 of
  cells). Fixed by D34 (re-run discordant orders twice, majority W−L ≥ 2).
- **Shipped nights made the fast layer defer to Jev** (gens 1-2: 2.30-5.94 calls/shift against 0.27). Fixed by D43
  (the night's defer gate).
- **Nights overran their cap** while waiting on late rehearsals (6 of 14 nights, 3-40 min). Fixed by D42 (hard cap).
- **14-18 of 42 dev scenarios were saturated.** Fixed by D39/D40 (a 1-rep regression gate plus 6 reps on the 28
  discriminating scenarios; MDE 0.032 → 0.026).
- **Physics blow-ups decided 1-2 cells** in each generation. Fixed by D30 (scored invalid).
- **The night's clock read UTC** against Miami-time shift logs. Fixed by D46 (`night.tz`).
- **Coming into lineage 3:** first-time tasks (D44: a sealed first-time split, O = ½K + ½F). The boundary is held for
  their authoring and validation until 17:22:46Z at the latest (`driver/HOLD-boundary`, max_h 10). The Veil's
  frame-realism fix (R3, camera model v2) goes in if it is ready before the freeze.

## Ended — Nov 18, 11:45Z: not adopted

<!-- lineages.py: lineage-2 ended -->
Recorded by the lineage driver (`scripts/lineages.py`, checkout `/home/farce/src/jane-hegemon`).

- **Stop**: `plateau: 3 generations without a promotion` after gen 3.
- **Promotions**: none.
- **Final**: not adopted: no promotion, so the champion is the seed; no final, the held-out stays sealed.
- **Spend** (core ledger): $363.31.
- **Next**: lineage 3, frozen and started by the driver.
