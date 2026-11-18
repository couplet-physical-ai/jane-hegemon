# The two loops

There are two loops, one inside the other. The outer one is Hegemon's lineage: it runs for days and
changes how Jane learns. The inner one is a Jane round: it runs once per candidate, and it is where
Jane learns on its own.

```
Hegemon lineage  (outer, days)                                    Jane round (inner, per candidate)
──────────────────────────────                                    ─────────────────────────────────
freeze exam (scenarios, variants, splits, veil, digest)           day:   shifts on TRAIN pool (L2 on, logged)
gen 0: score the seed harness                                     night: crystallizer dreams → rK+1
gen n: dossier (dev aggregates only) → draft K harness                   rehearse on twin → ship if wins−losses ≥ 0
       candidates → lint + Veil lint → screen                     score: DEV shifts, L2 on AND L2 off
       → each candidate runs a Jane round ─────────────────────►         GUARD shifts (pass/fail only)
       → paired gate vs champion → guard → promote            ◄───── per-cell rows + llm_calls + latency
       → exam diagnostics → repair proposals (between lineages)
final: one held-out touch under ADOPTION-RULE.md
```

## What a candidate is

A **candidate** is a Jane harness variant: the two skills, the harness config and the crystallizer
recipe. A candidate is scored **after it has had its own night of dreaming**, because how well Jane
learns is the thing Hegemon is improving. All candidates in a generation dream on the same train pool
and are scored on the same dev cells (paired).

This is the main structural difference from Ender. Ender did not learn on its own: a candidate was three
prompt files, evaluated as written. A Jane candidate is a learner; its score includes what it taught
itself overnight.

## The outer loop, step by step

| step | what happens | guard rails |
|---|---|---|
| freeze | scenarios, variants, splits, Veil rules and the exam digest are fixed; `ADOPTION-RULE.md` template filled later, before `final` | the canary probe shift runs first; a leak fails the lineage before spend |
| gen 0 | the seed harness runs a full Jane round; its dev runs become the champion's runs and its guard result the incumbent guard | < 90 % valid runs fails gen 0 |
| gen n: dossier | dev aggregates only, plus per-run records with ids replaced; the binding candidate memory ("do not re-propose a falsified mechanism without new evidence") | `assertNoHeldout` fails closed on any held-out id |
| gen n: draft | K candidates in one Opus 5.5 `xhigh` call, surgical, one mechanism each, weakest category first | Fable refused; filtered drafts re-sent, never repaired blind |
| lint | allowlist, Veil vocabulary, exam leaks; at most 2 repair rounds with no evidence in the repair prompt | invalid after 2 rounds → authoring fails closed |
| screen | cheap tier: a small train slice and a short dev slice at low resolution; clear losers drop | advisory; any screen failure keeps every candidate |
| Jane round | per candidate, in parallel across the fleet: day on train → night → dev L2-on and L2-off → guard | outage ≠ measurement; 90 % valid floor per arm |
| gate | paired, scenario-stratified bootstrap vs the champion's unbiased dev runs; guard vs the gen-0 incumbent | pass/fail only from guard reaches memory |
| promote | the first passer that clears guard wins; it is re-scored once before it becomes the bar (winner's curse) | no score crosses an exam digest |
| diagnostics | pinned ceiling, saturation, unreachable bar, bimodal/racy scenario, variant everyone fails or passes, low discrimination | a critical finding makes the next stack cycle an exam fix |
| stops | `STOP` file, `--max-usd`, plateau (3 generations), `--bar` | |
| final | one held-out touch, champion and seed together, under the pre-registered rule | refuses a second run |

## The inner loop, step by step

1. **Day.** The candidate runs shifts on the **train** pool with L2 on. Everything is logged: the
   frames behind every L2 question, every L1 answer sampled, the decision, the next-attempt outcome.
   Jane sees its work orders and outcomes through the Veil.
2. **Night.** The candidate's crystallizer mines its own train-pool logs, writes `rK+1.py` + tests +
   judge models, rehearses them on the twin and ships the library only if rehearsal wins (wins − losses
   ≥ 0).
   - **Lineage 3+:** the bar is majority wins − losses ≥ 2 over repeated discordant orders (D34).
   - **The night's wall cap** (the recipe's `night_max_min`) is **hard** and includes in-flight rehearsals
     (D42). Jane stops at the night's deadline, and every rehearsal job ends there. A rehearsal not finished by
     then is `cutoff`: it is recorded and never counts. The night ships, or not, on the last rehearsal that
     finished, and nothing of the night keeps fleet lanes busy after it.
   - **The defer gate** (D43, exam `night.defer_gate`): the deciding rehearsal also compares how often each
     library was not sure of a question (would-defer: the answers L2 on would hand to Jev, counted with L2 off
     on the Isaac shifts both libraries ran, repeats included). The night ships only if the new library's rate
     is at most the old one's x ratio + slack, the adoption gate's LLM-calls rule moved into the night.
   - **Lineages 1-2:** the cap was soft. A rehearsal Jane started late could hold the night up to
     `rehearse_wait_max_min` past her exit.
3. **Score.** The candidate, now carrying its new library, runs the **dev** cells twice, L2 on and L2
   off (autonomy), then the **guard** cells, which return pass/fail only. Rows carry success, strict
   success, `llm_calls`, `l1_ms_p95` and `usd`.

Dev logs never reach the crystallizer, and held-out runs land in a run dir it cannot read. Both are
enforced by filesystem permissions on the box.

## Cost of one round

Throughput is the binding constraint: ~10 shifts/h per GPU box (P4a ~6–9 min wall per lane), so one
Jane round is ~400–500 shifts ≈ 40–50 box-hours (E1's round: train 168 + validation 2 × 105 + the gate).
A generation of K candidates is K rounds in parallel; see
[Generations & parallelism](generations.md).

## One statistic for gate and final

Paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 % lower bound > 0, plus
Jane's exact sign test reported alongside. This fixes the hegemon round-2 bug: one-sided gate,
two-sided final.
