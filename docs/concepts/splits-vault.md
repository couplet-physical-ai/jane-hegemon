# Splits & the Vault

## Four splits

Regular ML treatment:

| split | seeds | who sees what |
|---|---|---|
| **train** | 940000+ (and 0..999 for datagen) | Jane's crystallizer, as its own shift logs (veiled). Hegemon's drafter sees aggregates. |
| **dev** | 930000+ | Jane runs them, but **dev logs never reach the crystallizer**. Hegemon selects on them. Drafter sees dev aggregates + per-run records with ids replaced. |
| **guard** | separate 930xxx block, opposite-pulling decoys | pass/fail only flows back. |
| **held-out** | 950000+ (proof), 900000+ / 910000+ / 920000+ (bake-off sets) | **nobody** until `final`. |

The four splits are the hegemon core's dev / guard / held-out plus the train pool Jane needs for its
own learning, which the Ender lineages never had (Ender did not learn on its own).

## The pools that exist today

The seed blocks above are carved from pools already pre-registered in physical-ai-lab. From the bake-off and E1 pre-registrations in physical-ai-lab (`PREREG_PROOF.md`, `PREREG_E1.md`):

| pool | seeds | n | conditions | role today |
|---|---|---|---|---|
| E1 train (Jane L3 reads only this) | 940000+ | 168 | 21 chaos conditions (A18 v2 + clean) × 8 | train |
| PROOF block A | 900000+ | 160 | 8 conds × 20 | held-out |
| PROOF block B | 910000+ | 120 | 30 v2 non-temporal × 4 | held-out |
| PROOF block C | 950000+ | 80 | 20 v2 temporal/compound × 4 | held-out |
| PROOF validation subset | 900000/910000 | 105 | 21 × 5 | E1 validation |
| bake-off held-out | — | 100 | 20 × 5 | frozen |
| lab-day seeds | 920000+ | | | held-out |

The crystallizer brief already forbids seeds 900000–929999 and `/data/vla-bakeoff/**/score` and
`bench/refs`. That rule moves from a sentence in a brief into the Vault and into filesystem permissions.

## Seed offsets inside a cell's block

Since lineage 2 every (condition, profile) cell has its own 20-seed block (`seed_scheme: {"kind": "per-cell",
"stride": 20}`): seed = base + 20 × cell index + rep. A lineage owns a range of offsets inside every block
(`seed_scheme.owned`, enforced by `cell_seed`), so each lineage measures fresh layouts and the freeze's seed check
(`stage/seedcheck.py`) proves it.

| block offsets | who |
|---|---|
| +0..+3 | lineages 1-2 (and the lineage-3 dress rehearsal, +0..+1) |
| +4..+9 dev, +4..+7 guard | lineage 3 (D40) |
| +10..+15 dev, +8..+11 guard | lineage 4 (the driver's generated exam) |
| +12..+15 guard | lineage 5 (dev has no window left: widen `stage/exam.py` SPLITS by hand) |
| **+16..+19** | **reserved: smoke / test runs only, never a lineage (D41)** |

## How held-out stays sealed

Every layer is independent:

1. The **Vault** is a separate process with its own S3 prefix (`s3://exowatt-ml-models-340752802981/jane-hegemon/vault/lineage-<N>/`, secret `jane-hegemon/vault/lineage-<N>`, SSE-KMS) and its
   own key. It draws held-out sets from the generator, writes only a **digest** into the repo, and
   hands seeds to the lane runner only when `final` presents the pre-registered `ADOPTION-RULE.md`
   hash.
2. `evaluate` refuses held-out outside `final` (hegemon core `assertNoHeldout`).
3. The dossier, every candidate and every Jane-facing byte are checked for held-out ids and seed
   ranges (`examLeaks` + Veil lint).
4. Held-out runs write to a separate run dir the crystallizer cannot read (filesystem permissions on
   the box, not just a rule in a brief).
5. Once per lineage. Spent held-out rotates into dev; fresh sealed sets are drawn where scripted
   policies score alike (L20/L21 lesson).

This is stronger than the hegemon core's own rule, where `sets.json` sits in the lineage dir guarded by
code (`evaluate` refuses held-out outside `final`; `assertNoHeldout` scans the dossier for held-out
ids). The core's checks stay; the Vault removes the bytes from the machine until they are needed.

## The one held-out touch

`final` runs exactly once per lineage and refuses a second run. Before it starts, a filled
`ADOPTION-RULE.md` must exist in the run dir; `final` records its sha256 and mtime as `registeredAt`.
The final arms are the champion on dev, guard and held-out, and the gen-0 seed on held-out, in one pass.
The rule is applied mechanically; there is no "it was close" adoption. The template is
`ADOPTION-RULE.md` at the repo root.

## One statistic for gate and final

Paired, scenario-stratified bootstrap, 4000 resamples, seed 7, **one-sided 90 % lower bound > 0**, with
Jane's exact sign test on paired cells reported alongside.

The hegemon dodo round 2 showed why this matters: candidate 2 passed the gate on a one-sided lower bound
of +0.01, then the final's `dev_gain` used the two-sided CI90 lower bound (−0.021) and failed it. Same
data, two statistics, opposite answers. One statistic fixes that.

## Resolution: how many held-out cells

Size held-out for the effect it must resolve. The hegemon dodo r2 held-out had 20 seeds; it resolves
only ~30-point gaps (Collin), and the result was 7/20 vs 7/20. Jane's E1 validation uses n = 105 per
arm, and the E1.4 bar is stated on that pool (≥ 93/105 with no LLM at run time).

## Exam rules that protect the splits

- Grades are only compared under the same exam digest (splits + reps + every instrument file + every
  frozen path), recomputed every generation; drift fails the generation.
- Exam changes are proposed and applied between lineages only.
- The guard returns pass/fail to memory, never a trace.
- Dev logs never reach the crystallizer; held-out runs land where the crystallizer cannot read.
