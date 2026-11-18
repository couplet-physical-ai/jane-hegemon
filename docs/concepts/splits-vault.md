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

## First-time split (lineage 3+, D44)

From lineage 3 on, every lineage adds brand-new tasks, and Jane is also scored on how she does a task **the first
time she ever sees it**. The exam key `first_time` turns it on; without it nothing on this page changes.

| split | what | who sees what |
|---|---|---|
| **first-time-dev** | the drawn dev tasks' scenarios `<TID>/<cond>/<profile>`, R L2-off cells each (offsets +0..+R-1 of the task's own 20-seed blocks in the dev range) and rep 0 L2 on | Jane, cold: scored dev shifts only. Never a day shift, a night, a rehearsal, the library or the guard. The drafter sees **F only** (one aggregate number). |
| **first-time-held-out** | max(2, round(0.4 n)) of the n ≥ 4 validated tasks, drawn by the Vault at the freeze; R Vault seeds (970000-979999) per scenario behind `F<lineage>-…` tokens | **nobody** until `final`: the packages are sealed in the Vault and removed from the repo and every box bundle. |
| validation | each task's validation runs (offsets +16..+19, D41), `/data/jane-hegemon/sealed/ft-validate/<TID>/` (0700) | nobody but ft-tasks' checks: exposure data, archived only to the deny-read `vault-sealed/ft-validate/`; never scored. |

The exam key (Hegemon writes `tasks`; the freeze fills the rest before the digest):

```json
"first_time": {
  "tasks":  {"T301": {"conditions": ["nominal", "v:<challenge>"], "profiles": ["reg", "hard"],
                      "backend": {"nominal": "isaac", "v:<challenge>": "isaac"}}},
  "dev_on_reps": [0],
  "draw":   {"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4},
  "power":  {"sd": 0.215, "se_k": 0.0123, "budget_frac": 0.4, "max_reps": 10, "min_reps": 2, "z_ni": 2.56},
  "dev": ["T301", "..."], "reps": 4, "heldout_reps": 4,
  "heldout_tokens_file": "vault/digests/lineage-3.ft-tokens.json",
  "split_draw": {"n": 6, "heldout": 2, "dev": 4, "seed_sha256": "…", "vault": "…/…", "method": "…"},
  "plan": {"R": 4, "se_k": 0.0123, "se_f": 0.0269, "tol_k": 0.0315, "tol_f": 0.0688,
           "se_k_heldout": 0.0135, "se_f_heldout": 0.038, "tol_k_heldout": 0.0347, "tol_f_heldout": 0.0973, "…": "…"}
}
```

- **Seeds are per (task, seed)**: a seed sets a layout only within one task. Cell index inside a task = condition
  index × 2 + profile index (reg 0, hard 1); seed = 960000 + 20 × index + offset. `stage/seedcheck.py` checks
  first-time and graduated cells by (task, seed) (P4a stays raw-seed).
- **The Vault** (`python -m vault ft-draw | ft-release | ft-verify | ft-carry`, `vault/firsttime.py`): the split seed is
  secret until the final's release (its sha256 is in the digest and the exam), so the draw is checkable afterwards and
  unknowable before. The repo keeps `vault/digests/lineage-N.ft.json` (counts, sha256s, the blob's location) and
  `lineage-N.ft-tokens.json`.
- **K, F, O.** K = the known dev objective (D40), F = the first-time-dev scenario mean of L2-off success,
  O = ½ K + ½ F. Selection and the final use the paired bootstrap on ΔO plus non-inferiority on ΔK and ΔF with
  tol = 2.56 × the planned SE (hegemon core `rule.parts`, one code path). The final scores the known held-out and the
  first-time-held-out together (held-out O, and non-inferiority on both held-out parts).
- **Graduation**: at the end of lineage m, its first-time-dev tasks and its held-out tasks scored at its final become
  known tasks of lineage m+1 (`graduated`: train, dev, guard, fresh (task, seed) offsets); held-out tasks never
  scored stay first-time and are carried into m+1's draw. The fresh batch is the **ready pool** (D52): every task
  package on main whose `task.json` says `"pool": "ready"` and that no exam names yet joins m+1's batch at the
  boundary; the task worker runs continuously alongside training. Boundaries never wait: with fewer than 4 first-time
  tasks, m+1 starts at once without a first-time block, and its tasks (carried ones still sealed, pool ones never
  shown to Jane) move to `first_time_carry` and join lineage m+2's batch.
