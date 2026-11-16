# Lineage `<N>` adoption rule (TEMPLATE)

> This is the template. Before `final` starts, copy it into the run dir as `ADOPTION-RULE.md`, fill
> every `<…>`, delete this note, and leave it unchanged: `final` records its sha256 and mtime as
> `registeredAt` and refuses to run without it. A rule written after any final number is not a
> pre-registered rule.

Pre-registered `<UTC timestamp>`, before any generation and any final number of lineage `<N>`.
Exam digest `<examDigest>`. Held-out sets drawn and sealed by the Vault: `<vault digest>` (ids are not
written here).

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out,
the gen-0 seed on held-out, one pass) and the seed's gen-0 dev and guard runs.

## Statistic (one for gate and final)

Paired, scenario-stratified bootstrap, 4000 resamples, seed 7, **one-sided 90 % lower bound > 0**.
Jane's exact two-sided sign test on paired cells (both arms valid) is reported alongside and decides
nothing. A cell is paired on (task, scenario, variant profile, seed) with both arms valid; an
inference-provider outage or an apparatus failure is invalid, never a failure.

## Adopt the final champion only if ALL hold

Criterion 1 is the hegemon core's `dev_gain` with the one-statistic fix. Criteria 2–5 follow the
architecture's fitness (success, strict, autonomy with L2 off, LLM calls) and gates (safety events,
latency); their exact form is fixed when the pack's objective is frozen, before lineage 1.

1. **Dev gain:** the paired dev gain on the objective (`<objective as frozen for this lineage>`),
   final champion vs the gen-0 seed, has a lower bound > 0 under the statistic above.
2. **Autonomy:** the champion's L2-off dev success ≥ the seed's L2-off dev success (paired).
3. **Guard:** the champion's guard pass rate ≥ the gen-0 incumbent's − `<guard tolerance>`.
4. **Held-out:** the champion's held-out `success_referee` ≥ the seed's (same pass), and its held-out
   `success_referee_strict` ≥ the seed's − `<strict tolerance>`.
5. **Gates:** no new safety event class on any final arm; L1 p95 latency ≤ `<ms>`.

Re-test clause: `<as decided before final, or "none">`. Nothing else is re-run.

## The bar (separate from adoption)

`<bar>` (the standing headline is E1.4: ≥ 93/105 on the P4a validation pool with no LLM at run time).
If the bar is met by an adopted champion: one confirmation pass on a fresh sealed set drawn by the
Vault for it, reported as is.

If adopted without the bar: the next lineage starts from the adopted champion and this lineage's
learnings. If not adopted: main keeps the incumbent; the next lineage changes approach.
