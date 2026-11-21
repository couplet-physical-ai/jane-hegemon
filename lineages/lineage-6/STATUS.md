# Lineage 6 — status

Started Nov 20, 21:01Z by the lineage driver (`scripts/lineages.py`) from checkout `/home/farce/src/jane-hegemon` @ `caeeafc` (unit `jane-lineage-6`, run dir `/data/jane-hegemon/runs/lineage-6`).
`scripts/lineage.sh start 6 --generations 8 --candidates 3 --max-usd 6805 --bar 0.95`.

| | |
|---|---|
| Exam | `d148f952444dd28e` (`pack/exams/lineage-6.json`) |
| Vault | 42 held-out tokens × 4 reps, sealed (`530e53adcf4d7deb/aa545d4b8e3ed752`) |
| Rule | `ADOPTION-RULE.md` sha256 `690449732dbf91f1…`, registered 2026-11-20T21:01:32Z |
| Seed | lineage 5's seed harness (jane/ on main) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-6.json`, library `2a51ad46` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-6.json` by hegemon (D84 end rule): D84 end rule (pre-registered D84 b90a9e5, written 2026-11-20T15:25Z before any lineage 5 gen-2 dev or guard cell was scored (gen 2 drafted 14:57Z; day shifts only)): lineage 5 gen 2 retained the champion -> lineage 5 ends at this verdict; lineage 6 starts at once on lineage 5 champion g0-jane-harness-seed "seed" + its night-0 library `2a51ad466a9a189e` (D84); from `/data/jane-hegemon/libs/rounds/lineage-5/g0-jane-harness-seed`) |
| Changes from lineage 5 | `first_time.dev`: +`"T456"`, +`"T457"`, +`"T461"`, +`"T464"`, +`"T469"`, +`"T474"`, +`"T478"`, +`"T482"`, +`"T483"`, +`"T490"`, +`"T491"`, −`"T308"`, −`"T429"`, −`"T458"`, −`"T459"`; `first_time.heldout_reps`: `8` → `2`; `first_time.heldout_tokens_file`: `"vault/digests/lineage-5.ft-tokens.json"` → `"vault/digests/lineage-6.ft-tokens.json"`; `first_time.plan.R`: `8` → `2`; `first_time.plan.cost_frac`: `0.381` → `0.3609`; `first_time.plan.ft_dev_cells_per_library`: `160` → `192`; `first_time.plan.heldout_reps`: `8` → `2`; `first_time.plan.k_f`: `16` → `48`; `first_time.plan.k_f_heldout`: `8` → `32`; `first_time.plan.known_dev_cells_per_library`: `420` → `532`; `first_time.plan.mde80_f`: `0.0403` → `0.0466`; `first_time.plan.mde80_o`: `0.0225` → `0.025`; `first_time.plan.se_f`: `0.019` → `0.0219`; `first_time.plan.se_k`: `0.0094` → `0.0087`; `first_time.plan.se_k_heldout`: `0.0115` → `0.0106`; `first_time.plan.se_o`: `0.0106` → `0.0118`; `first_time.plan.tol_f`: `0.0486` → `0.0562`; `first_time.plan.tol_k`: `0.024` → `0.0222`; `first_time.plan.tol_k_heldout`: `0.0294` → `0.0272`; `first_time.reps`: `8` → `2`; `first_time.split_draw.dev`: `4` → `11`; `first_time.split_draw.heldout`: `2` → `8`; `first_time.split_draw.n`: `6` → `19`; `first_time.split_draw.seed_sha256`: `"27886ab98b94f4026be2956589ffa3043ad02833a2f29ed9fc0e77f70e891465"` → `"6f7bd34368a44e11fddaf2daa105974aee5afaf671b6c9ebbc431d70bf8bc105"`; `first_time.split_draw.vault`: `"e2ae9c24d27e379b/08344cb02b10df1a"` → `"179bdc087ca98923/e9369f37f278fe1d"`; `first_time.tasks.T308` removed (was `{"conditions": ["nominal", "v:occupied"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac"}}`); `first_time.tasks.T429` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`); `first_time.tasks.T456` added: `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}}`; `first_time.tasks.T457` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`; `first_time.tasks.T458` removed (was `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}}`); `first_time.tasks.T459` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`); `first_time.tasks.T461` added: `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`; `first_time.tasks.T464` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`; `first_time.tasks.T469` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}`; `first_time.tasks.T474` added: `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`; `first_time.tasks.T478` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}`; `first_time.tasks.T482` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`; `first_time.tasks.T483` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`; `first_time.tasks.T490` added: `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}}`; `first_time.tasks.T491` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}`; `graduated.tasks.T302.offsets.dev`: +`6`, +`11`, −`0`, −`5`; `graduated.tasks.T302.offsets.guard`: +`8`, +`11`, −`4`, −`7`; `graduated.tasks.T302.offsets.train`: +`4`, +`5`, −`2`, −`3`; `graduated.tasks.T303.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T303.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T303.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T303.pages` added: `{"dev": 1}`; `graduated.tasks.T306.offsets.dev`: +`6`, +`11`, −`0`, −`5`; `graduated.tasks.T306.offsets.guard`: +`8`, +`11`, −`4`, −`7`; `graduated.tasks.T306.offsets.train`: +`4`, +`5`, −`2`, −`3`; `graduated.tasks.T308` added: `{"conditions": ["nominal", "v:occupied"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T419.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T419.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T419.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T419.pages` added: `{"dev": 1}`; `graduated.tasks.T429` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T430.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T430.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T430.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T430.pages` added: `{"dev": 1}`; `graduated.tasks.T444.offsets.dev`: +`0`, +`5`, −`6`, −`11`; `graduated.tasks.T444.offsets.guard`: +`4`, +`7`, −`0`, −`3`; `graduated.tasks.T444.offsets.train`: +`2`, +`3`, −`0`, −`1`; `graduated.tasks.T444.pages` added: `{"dev": 1}`; `graduated.tasks.T458` added: `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [0, 3], "train": [0, 1]}}`; `graduated.tasks.T459` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [0, 3], "train": [0, 1]}}`; `seed_scheme.owned.dev`: +`6`, +`11`, −`0`, −`5`; `seed_scheme.owned.guard`: +`0`, +`3`, −`12`, −`15`; `seeds.dev_base`: `963000` → `963006`; `seeds.guard_base`: `961012` → `965000` |
| Budget | `--max-usd 6805`: $6,955.84 remaining (`scripts/spend.py remaining`) − $150 final reserve |

## Boundary notes (Hegemon, Nov 20 21:10Z)

- **Why lineage 5 ended:** by D84 (pre-registered b90a9e5): gen 2 retained the champion, streak 2.
  - Gen 2 candidates against the champion: ΔO −.004 / −.011 / −.012; K −.012 / −.021 / −.027; F +.004 / 0 / +.004.
  - Lineage 5's final: champion g0-jane-harness-seed, O .891, K .861, F .922, F_ref .500.
- **Seed:** the lineage-5 champion (D84 hand-off: seed harness + its night-0 library `2a51ad46`). It was not adopted
  (no final ran).
- **Batch:** 19 validated tasks (17 ready + T456/T457 carried as sealed), randomly split into 11 dev and 8 held-out
  (seed sealed).
  - **Rooms:** the stores cage dominates, with 7 of 11 dev tasks (T456, T457, T461, T464, T469, T474, T483). Dev
    elsewhere: dock T478, cold room T482, kitting T490/T491.
  - **Held-out:** cage T462/T463/T475/T502, records store T498/T501, cold room T503, battery room T504.
  - **Planned reps:** R = 2 per scenario (11 tasks), F's MDE80 .047, against lineage 5's R 8 over 4 tasks (MDE80 .040).
- **Caveats:** every hero is a box mesh (the realism limit in the first-time contract; D87 is testing authored props),
  and the batch is room-concentrated. Read F against F_ref (D83, the reference arm spawns after gen 0) and per room.

<!-- lineages.py: first-time -->
## First-time score F (D44; updated every generation by the driver)

- After gen 2: champion `g0-jane-harness-seed` F dev **0.812**; the seed's gen-0 F dev 0.812 (11 first-time-dev task(s) x R 2, 8 sealed for the final). Aggregate only: no task or scenario.
- **F_ref 0.385** (D83: the frozen reference r1-rs 2c7c6cb5 + lineage 4's seed harness, L2 off, on the same first-time dev cells; 96/96 valid): F − F_ref +0.427 (champion), +0.427 (seed gen 0). The yardstick for cross-lineage claims; never read by the core, the gate, the dossier or the drafter.
- **Caveat: room-concentrated batch: 7 of 11 dev tasks (and 4 of 8 held-out) in one room, the electrical stores cage at night; every hero is a box mesh (the object axis is capped at boxes: procedural non-carton heroes fail the dressed canary, D87 tests authored props).** Read F against F_ref (D83) and per room; a gain concentrated in the cage is a narrow gain.
<!-- /lineages.py: first-time -->

<!-- lineages.py: spend -->
## Spend and runway (all lineages; updated every generation by the driver)

- spend (honest, scripts/spend.py as of 2026-11-21T14:46:43Z): $3,901.28 of $10,000; remaining $6,098.72; budget stop at $9,200 [ALERT-BURN45]
- runway: 4.5 days at $49/h (6 h burn; fleet $23/h, LLM $26/h) → hard stop ~Nov 25 10 PM ET; $8,000 alert in 3.5 days; burn over $45/h (ALERT-BURN45) (24 h burn $49/h; fleet run-rate now $22/h)
<!-- /lineages.py: spend -->

<!-- lineages.py: verdicts -->
## Generations (updated every generation by the driver)

- gen 1: champion retained (best ΔO +0.004)
- gen 2: champion retained (best ΔO +0.006)
<!-- /lineages.py: verdicts -->

## Ended — Nov 21, 14:49Z: not adopted

<!-- lineages.py: lineage-6 ended -->
Recorded by the lineage driver (`scripts/lineages.py`, checkout `/home/farce/src/jane-hegemon`).

- **First-time score F** (tasks Jane never saw before; L2 off): held-out not scored (no final); dev: seed gen 0 0.812, final champion 0.812 (11 dev / 8 held-out task(s), R 2). F_ref (D83 frozen reference, same dev cells) 0.385: F − F_ref +0.427. **Caveat: room-concentrated batch: 7 of 11 dev tasks (and 4 of 8 held-out) in one room, the electrical stores cage at night; every hero is a box mesh (the object axis is capped at boxes: procedural non-carton heroes fail the dressed canary, D87 tests authored props).** F held-out by lineage: none yet; target ≥ 0.90 on first-time-held-out by lineage 7, ≥ +0.10 per lineage (a target, not a gate)
- **Stop**: `operator: D84 end rule (pre-registered D89, written 2026-11-21T09:19:57Z before any lineage 6 gen-2 dev cell was read (gen 2 drafted 09:07Z; day shifts and speculative dev only) and before gen 2's nights): lineage 6 gen 2 retained the champion -> lineage 6 ends at this verdict; lineage 7 starts at once on lineage 6 champion g0-jane-harness-seed "seed" + its round's input library (no night shipped) `2a51ad466a9a189e` (D84)` after gen 2.
- **Promotions**: none.
- **Final**: not adopted: no promotion, so the champion is the seed; no final, the held-out stays sealed.
- **Spend** (core ledger): $373.90.
- **Next**: lineage 7, frozen and started by the driver.
