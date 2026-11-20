# Lineage 5 — status

Started Nov 20, 04:03Z by the lineage driver (`scripts/lineages.py`) from checkout `/home/farce/src/jane-hegemon` @ `5ad02e6` (unit `jane-lineage-5`, run dir `/data/jane-hegemon/runs/lineage-5`).
`scripts/lineage.sh start 5 --generations 8 --candidates 3 --max-usd 7500 --bar 0.95`.

| | |
|---|---|
| Exam | `b64bf9ff633646a3` (`pack/exams/lineage-5.json`) |
| Vault | 42 held-out tokens × 4 reps, sealed (`ed37dfa1fcce082a/54258717f2e7fee0`) |
| Rule | `ADOPTION-RULE.md` sha256 `c19d1daa8afe2eb8…`, registered 2026-11-20T04:03:03Z |
| Seed | lineage 4's seed harness (jane/ on main) with skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json from the override `seed-override-lineage-5.json`; seed-text fix D73 in skills/crystallizer/SKILL.md, library `c501d0ad` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-5.json` by hegemon (D80 end rule): D80 end rule (pre-registered D80 cdb59dd, written 2026-11-19T22:18Z before lineage 4 gen 2 was drafted or scored): lineage 4 gen 2: g2-0154ea22bf7c6cc0 lowerO +0.103 blocked only by ['first-time L2-on success']; g2-c101fe8c118f9f73 lowerO +0.103 blocked only by ['first-time L2-on success'] -> lineage 5 seeded with hybrid-rs (jane-lib f21cf68; lineage 4 gen 1 g1-541bb9b9c2523d11 ΔO +0.123, lower +0.112) (lowerO +0.112); from `/data/jane-hegemon/libs/jl-seed-f21cf688-hybrid-rs`); note: jane/ on main differs from it in skills/crystallizer/SKILL.md (changed on main since; the core seeds from jane/) |
| Changes from lineage 4 | `first_time.dev`: +`"T308"`, +`"T429"`, +`"T458"`, +`"T459"`, −`"T303"`, −`"T419"`, −`"T430"`, −`"T444"`; `first_time.dev_on_reps`: +`1`; `first_time.heldout_reps`: `6` → `8`; `first_time.heldout_tokens_file`: `"vault/digests/lineage-4.ft-tokens.json"` → `"vault/digests/lineage-5.ft-tokens.json"`; `first_time.plan.R`: `6` → `8`; `first_time.plan.cost_frac`: `0.3636` → `0.381`; `first_time.plan.ft_dev_cells_per_library`: `112` → `160`; `first_time.plan.heldout_reps`: `6` → `8`; `first_time.plan.known_dev_cells_per_library`: `308` → `420`; `first_time.plan.mde80_f`: `0.0466` → `0.0403`; `first_time.plan.mde80_o`: `0.0257` → `0.0225`; `first_time.plan.se_f`: `0.0219` → `0.019`; `first_time.plan.se_f_heldout`: `0.031` → `0.0269`; `first_time.plan.se_k`: `0.0103` → `0.0094`; `first_time.plan.se_k_heldout`: `0.0126` → `0.0115`; `first_time.plan.se_o`: `0.0121` → `0.0106`; `first_time.plan.tol_f`: `0.0562` → `0.0486`; `first_time.plan.tol_f_heldout`: `0.0794` → `0.0688`; `first_time.plan.tol_k`: `0.0263` → `0.024`; `first_time.plan.tol_k_heldout`: `0.0322` → `0.0294`; `first_time.reps`: `6` → `8`; `first_time.split_draw.seed_sha256`: `"278c8447a06fbde05906f01bd06248d0b9203fe0ec0f444c4589afcc5905edb3"` → `"27886ab98b94f4026be2956589ffa3043ad02833a2f29ed9fc0e77f70e891465"`; `first_time.split_draw.vault`: `"03eb614921d81bec/31116209705fef88"` → `"e2ae9c24d27e379b/08344cb02b10df1a"`; `first_time.tasks.T303` removed (was `{"conditions": ["nominal", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:taken": "isaac"}}`); `first_time.tasks.T308` added: `{"conditions": ["nominal", "v:occupied"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac"}}`; `first_time.tasks.T419` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`); `first_time.tasks.T429` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`; `first_time.tasks.T430` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`); `first_time.tasks.T444` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`); `first_time.tasks.T458` added: `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}}`; `first_time.tasks.T459` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`; `gates` added: `{"first_time_l2on": {"mode": "net-cells", "tol": 0.05, "min_cells": 1}}`; `graduated.tasks.T302.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T302.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T302.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T302.pages` added: `{"dev": 1}`; `graduated.tasks.T303` added: `{"conditions": ["nominal", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:taken": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T306.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T306.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T306.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T306.pages` added: `{"dev": 1}`; `graduated.tasks.T419` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T430` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T444` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`; `seed_scheme.owned.dev`: +`0`, +`5`, −`10`, −`15`; `seed_scheme.owned.guard`: +`12`, +`15`, −`8`, −`11`; `seeds.dev_base`: `960010` → `963000`; `seeds.guard_base`: `961008` → `961012`; `start_library.choices.hybrid-rs-2` added: `{"jane_lib": "083a1035264f06fa9f5040da2a3f04e11d58181d", "library": "hybrid-rs", "library_sha": "f881c6c47fa3d3c6"}`; `start_library.required.choice`: `"hybrid-rs"` → `"hybrid-rs-2"`; `tasks_kit._doc`: `"D58: a supervisor decision restores the first-time kit routine's withheld branch on the next attempt (stage/round.py exam_kit_restore -> params.kit.restore_branch). Lineages 1-3 lack it, so their first-time F is nominal-only."` → `"D58: a supervisor decision restores the first-time kit routine's withheld branch on the next attempt (stage/round.py exam_kit_restore -> params.kit.restore_branch). D79/D80: every first-time kit cell carries params.kit.dressing kit4-ea4ba871 (tasks/kit/realism/level4.py key()): T456-T459 were built and judged at level 4 and run only under it; level-1/2 tasks (the carried and graduated ones) ignore the key (tasks/kit/stage.py sublayers); a level-3 or level-5 task would be refused."`; `tasks_kit.dressing` added: `"kit4-ea4ba871"` |
| Budget | `--max-usd 7500`: $7,650.81 remaining (`scripts/spend.py remaining`) − $150 final reserve |

<!-- lineages.py: first-time -->
## First-time score F (D44; updated every generation by the driver)

- After gen 2: champion `g0-jane-harness-seed` F dev **0.922**; the seed's gen-0 F dev 0.922 (4 first-time-dev task(s) x R 8, 2 sealed for the final). Aggregate only: no task or scenario.
- **F_ref 0.500** (D83: the frozen reference r1-rs 2c7c6cb5 + lineage 4's seed harness, L2 off, on the same first-time dev cells; 128/128 valid): F − F_ref +0.422 (champion), +0.422 (seed gen 0). The yardstick for cross-lineage claims; never read by the core, the gate, the dossier or the drafter.
- **Caveat: near-saturated F: an easy batch for the seed (3 of 4 tasks at 0.97-1.00 for the seed, only one task's jam condition has room); F >= 0.90 here is not the lineage-7 goal (a fair, novel batch: D83).** Its generations move mostly on K and the one task with room; read F against F_ref (D83), never as a trend point against another lineage's F.
<!-- /lineages.py: first-time -->

<!-- lineages.py: spend -->
## Spend and runway (all lineages; updated every generation by the driver)

- spend (honest, scripts/spend.py as of 2026-11-20T20:46:11Z): $3,044.16 of $10,000; remaining $6,955.84; budget stop at $9,200 [ALERT-BURN45]
- runway: 5.0 days at $52/h (6 h burn; fleet $21/h, LLM $31/h) → hard stop ~Nov 25 3 PM ET; $8,000 alert in 4.0 days; burn over $45/h (ALERT-BURN45) (24 h burn $38/h; fleet run-rate now $18/h)
<!-- /lineages.py: spend -->

## Note (Hegemon, Nov 20, 08:20Z): first-time score near-saturated

Gen 0's F dev 0.922 is on an easy batch for the seed: three of the four dev tasks score 0.97-1.00, and only one task's jam
condition has room. It is **not** the lineage-7 goal (F >= 0.90 on a fair, novel batch). Lineage 5's generations will
mostly move on K and that headroom. From lineage 6, F is reported next to F_ref, the frozen reference library's score on
the same batch, and new tasks enter only if the reference scores <= 0.60 on them (D83). Lineage 5's F_ref is measured
once, out of band.

## Note (Hegemon, Nov 20, 15:21Z): D84 end rule at gen 2

Gen 1 retained the champion. No candidate moved O (|ΔO| ≤ 0.013), and no night shipped. Lineage 5's F_ref is 0.500, so
F−F_ref = +0.42: F is at its ceiling on this batch.

**D84, written before any gen-2 cell was scored:** if gen 2 also retains the champion, lineage 5 ends at that verdict.
Lineage 6 then starts at once on lineage 5's champion (gen 0's seed harness plus its night-0 library `2a51ad46…`),
with batch 5 (the stores cage) as its first-time pool. If gen 2 promotes a candidate, lineage 5 continues.

<!-- lineages.py: verdicts -->
## Generations (updated every generation by the driver)

- gen 1: champion retained (best ΔO +0.001)
- gen 2: champion retained (best ΔO -0.004)
<!-- /lineages.py: verdicts -->

## Ended — Nov 20, 20:59Z: not adopted

<!-- lineages.py: lineage-5 ended -->
Recorded by the lineage driver (`scripts/lineages.py`, checkout `/home/farce/src/jane-hegemon`).

- **First-time score F** (tasks Jane never saw before; L2 off): held-out not scored (no final); dev: seed gen 0 0.922, final champion 0.922 (4 dev / 2 held-out task(s), R 8). F_ref (D83 frozen reference, same dev cells) 0.500: F − F_ref +0.422. **Caveat: near-saturated F: an easy batch for the seed (3 of 4 tasks at 0.97-1.00 for the seed, only one task's jam condition has room); F >= 0.90 here is not the lineage-7 goal (a fair, novel batch: D83).** F held-out by lineage: none yet; target ≥ 0.90 on first-time-held-out by lineage 7, ≥ +0.10 per lineage (a target, not a gate)
- **Stop**: `operator: D84 end rule (pre-registered D84 b90a9e5, written 2026-11-20T15:25Z before any lineage 5 gen-2 dev or guard cell was scored (gen 2 drafted 14:57Z; day shifts only)): lineage 5 gen 2 retained the champion -> lineage 5 ends at this verdict; lineage 6 starts at once on lineage 5 champion g0-jane-harness-seed "seed" + its night-0 library `2a51ad466a9a189e` (D84)` after gen 2.
- **Promotions**: none.
- **Final**: not adopted: no promotion, so the champion is the seed; no final, the held-out stays sealed.
- **Spend** (core ledger): $301.24.
- **Next**: lineage 6, frozen and started by the driver.
