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
