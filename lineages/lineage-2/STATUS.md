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
