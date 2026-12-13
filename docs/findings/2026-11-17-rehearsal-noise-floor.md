# The night's ship rule sits on the noise floor (lineage 2, Nov 17)

**Question** (overseer, at the lineage-2 gen-1 nights). Every full rehearsal so far came out about even or behind r1
(for example 2W/7L, 3W/8L, 5W/6L). Is r1 hard to improve? Or are these results noise around a small effect, so that
the night's ship rule (`wins - losses >= 0` on one rehearsal) is close to a coin flip?

**Answer.** The rule is close to a coin flip. With 84 paired orders, no rehearsal so far can be told apart from noise,
and "r1 is hard to improve" is not supported. The data support something weaker: what the nights change moves a few
cells at most, and one rehearsal cannot resolve that.

## The noise floor (same library, two runs)

All rates use the night's own outcome, `done` = success and not disturbed (`night/spool.py _done`).

| pair (both r1) | cells | discordant | rate |
|---|---|---|---|
| gen-0 dev L2-off, night 0 library vs night 1 library (neither shipped) | 168 | 16 (10 / 6) | **0.095** |
| gen-0 guard, same two libraries | 84 | 10 (3 / 7) | 0.119 |
| train cells: seed day (L2 on) vs rehearsal baseline (L2 off) | 84 | 15 | 0.179 (L2 differs too) |

So a rehearsal of 84 orders expects about **8 discordant pairs from Isaac's run-to-run noise alone**, split evenly.

## Every full rehearsal so far (lineage 2, gens 0-1)

| round | rehearsal | n | W | L | exact sign-test p |
|---|---|---|---|---|---|
| g0 seed | 812403ee | 84 | 3 | 5 | 0.73 |
| g0 seed | af771c88 | 84 | 5 | 6 | 1.00 |
| g0 seed | e585f31c | 82 | 6 | 4 | 0.75 |
| g1-03c3 | 264e4bd3 | 84 | 2 | 7 | 0.18 |
| g1-03c3 | 307e684f | 80 | 6 | 7 | 1.00 |
| g1-03c3 | 3ec1ceca | 84 | 4 | 8 | 0.39 |
| g1-20ee | 42d7d281 | 84 | 3 | 8 | 0.23 |
| g1-20ee | f578d99d | 84 | 5 | 2 | 0.45 |

- The smallest p is 0.18. Pooled, the rehearsals have 34 W and 47 L. Discordance is 0.122 against a noise floor of
  0.095-0.119, so these libraries differ from r1 on at most a few cells.
- Every rehearsal pairs against **one cached r1 baseline run** (`run/shared/rehearse-base-<sha>`, `stage/round.py`).
  That run's luck is shared by every night of the lineage, so the rehearsals are not independent: a lucky baseline
  realization tilts every night toward "losses". On its 84 cells, the baseline scored 0.833 `done`, against 0.774 for
  the seed's own day.

## What the rule does under this noise

`P(ship)` for a library that truly fixes (`+`) or breaks (`−`) `e` of 84 cells. The model is calibrated to the measured
0.095 discordance (24 % of cells flaky with p ~ U(0.1, 0.9), the rest deterministic). Script:
`docs/findings/data/ship_rule_sim.py`. The analytic null for the current rule is `pack/diagnostics.py p_ship_null`,
0.571.

| rule | e = −4 | e = −2 | e = 0 | e = +2 | e = +4 |
|---|---|---|---|---|---|
| **now**: W − L ≥ 0, one run | 0.10 | 0.30 | **0.56** | 0.82 | 0.95 |
| W − L ≥ 3, one run | 0.01 | 0.05 | 0.19 | 0.44 | 0.72 |
| re-run discordant cells ×2 (both arms, majority of 3), W − L ≥ 0 | 0.03 | 0.22 | 0.61 | 0.90 | 0.99 |
| **re-run discordant cells ×2, W − L ≥ 2** | 0.00 | 0.04 | 0.22 | 0.60 | 0.90 |
| re-run discordant cells ×4, W − L ≥ 2 | 0.00 | 0.02 | 0.19 | 0.62 | 0.94 |

Today the rule ships a library that does nothing 56 % of the time, and one that breaks 2 cells 30 % of the time. Jane's
night is therefore learning from noise as much as from effects. Re-running only the discordant cells, about 8 per
rehearsal on both arms, costs about 32 extra shifts (+40 %). With W − L ≥ 2, it keeps false ships near 0.2, cuts
harmful ships to 0.04, and raises power at +2 cells from 0.44 to 0.60. It also re-draws the cached baseline on exactly
the cells that matter.

## Consequences

- **Lineage 2 (frozen).** Selection is unaffected: candidates are scored on dev/guard with two nights per round (D27),
  and that is where Hegemon decides. The night's ship decision only picks which library a candidate is scored with.
  The ship margin is already a student knob (`ship.wins_minus_losses_min` in the crystallizer recipe, floor 0), so a
  drafted candidate may raise it. Re-runs are apparatus, so they are not added mid-lineage.
- **Lineage-3 list** (`docs/decisions/index.md`): a better night ship rule, namely paired re-runs of the discordant
  cells on both arms, a margin of ≥ 2, and no single cached baseline realization.
- **Diagnostic** `rehearsal-noise` (`pack/diagnostics.py`): every generation reports the r1-vs-r1 discordance, each
  full rehearsal's W/L and sign-test p, and `P(ship | no effect)`. It warns above 0.3.
