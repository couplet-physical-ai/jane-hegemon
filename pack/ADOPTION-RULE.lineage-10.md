# Lineage 10 adoption rule (Hegemon ↔ Jane)

Pre-registered {{REGISTERED_AT}} by Hegemon (the lineage driver, `scripts/lineages.py`), before gen 0 and before any number of lineage 10.
Exam digest `{{EXAM_DIGEST}}` (pack `jane`, domain `harness`; `pack/exams/lineage-10.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`
`frozenFiles`, including the router, the MuJoCo gate verdicts and the MuJoCo world code; digested by repo-relative
path, so it is the same in any checkout, D29). Held-out sets drawn and sealed by the Vault: digest `{{VAULT_DIGEST}}`
({{HELDOUT_TOKENS}} opaque scenario tokens × {{HELDOUT_REPS}} reps; ids and seeds are not written here). Repo commit
`{{REPO_COMMIT}}`, hegemon core `{{CORE_COMMIT}}`.

**Seed:** {{SEED}}.

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (830a363+: `rule.weighting`, `exam.expected`) with the Jane pack's `gate`
(`pack/pack.ts` `janeGate` with the regression gate).

## What is measured

<!-- lineages.py: what changed -->
Lineage 10 runs lineage 9's instrument with these exam changes (`pack/exams/lineage-9.json` → `pack/exams/lineage-10.json`):

- `champion_repeat` added: `{"gate": true, "from_gen": 1, "guard": true, "lanes": "first"}`
- `era2.conditions_cut` added: `{"T520": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:stacked": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T521": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:snag": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T530": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:jam": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:stacked": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T541": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:stacked": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T543": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:snag": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T556": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:stacked": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T557": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:tipped": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T558": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:stacked": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T911": {"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:misaligned": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:tight": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}, "T916": {"v:occupied": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit reports kit:clear and hangs over the old part; own check passes, referee fails, no decision point (D111))", "v:tip": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit (as v:occupied) (D111))"}, "T972": {"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop; later attempts skip the flip (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop (D111))"}, "T973": {"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))"}, "T974": {"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))"}}`
- `era2.dollar_terms.night.gpu_train.max_usd_per_night.from`: `2.5` → `50.0`
- `era2.dollar_terms.night.vlm_refresh.max_usd.from`: `0.75` → `5.0`
- `era2.dollar_terms.vla.train.max_usd_per_candidate.from`: `15` → `50.0`
- `era2.dollar_terms.vlm.train.max_usd_per_candidate.from`: `6` → `60.0`
- `era2.reserve.T306` added: `{"family": 0, "out_at": 10, "from_lineage": 3, "why": "D99 step 2: the pick-and-place retirement (P4a + 6 graduated kept)"}`
- `era2.reserve.T520` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T521` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T530` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T538` added: `{"family": 0, "out_at": 10, "from_lineage": 8, "why": "D99 step 2: the pick-and-place retirement (P4a + 6 graduated kept)"}`
- `era2.reserve.T541` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T543` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T556` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T557` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T558` added: `{"family": 0, "out_at": 10, "why": "D111: no condition with a recorded win is left", "left": "first_time"}`
- `era2.reserve.T911` added: `{"family": 1, "out_at": 10, "superseded_by": "T917", "from_lineage": null, "why": "superseded by T917 (its task.json `supersedes`) at the 9 -> 10 boundary: one exam never holds both"}`
- `era2.reserve.T974` added: `{"family": 7, "out_at": 10, "why": "withdrawn: D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first", "left": "graduated"}`
- `era2.short_step` added: `{"why": "D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 11; no lineage is held (D52, D107)", "ready": false, "qualifying": [5], "new_families": [5, 6, 8, 9], "min_families": 2, "held": {"6": ["below the minimum 1 + 2 (D99 notes 5, 26)"], "8": ["below the minimum 1 + 2 (D99 notes 5, 26)"], "9": ["below the minimum 1 + 2 (D99 notes 5, 26)"]}}`
- `era2.targets.1.known`: `3` → `5`
- `era2.targets.3.known`: `3` → `5`
- `era2.targets.5` added: `{"known": 3, "first_time": 3}`
- `era2.targets.7.known`: `3` → `5`
- `era2.withdrawn` added: `{"T915": "D99 note 24 (rule 3 applied 08:02Z): the scripted teacher seated 0 of 12 plain cells on the lineage-10 world; withdrawn from the sealed set, the socket is not loosened", "T974": "D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first"}`
- `era2_step.n`: `1` → `2`
- `families`: +`5`
- `first_time.dev` removed (was `["T533", "T576", "T914", "T916", "T937", "T975"]`)
- `first_time.heldout_reps` removed (was `4`)
- `first_time.heldout_tokens_file` removed (was `"vault/digests/lineage-9.ft-tokens.json"`)
- `first_time.plan` removed (was `{"R": 4, "heldout_reps": 4, "k_f": 32, "k_f_heldout": 22, "sd": 0.215, "ft_dev_cells_per_library": 192, "known_dev_cells_per_library": 507, "cost_frac": 0.3787, "budget_frac": 0.4, "over_budget": false, "se_k": 0.0097, "se_f": 0.019, "se_o": 0.0107, "tol_k": 0.0249, "tol_f": 0.0486, "se_k_heldout": 0.0119, "se_f_heldout": 0.0229, "tol_k_heldout": 0.0305, "tol_f_heldout": 0.0587, "mde80_f": 0.0403, "mde80_o": 0.0227, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}`)
- `first_time.reps` removed (was `4`)
- `first_time.split_draw` removed (was `{"n": 10, "heldout": 4, "dev": 6, "seed_sha256": "0e6462354a2d713d32df8093938bfe0be93abd43b5c0c7ca506873fc8ac278b5", "vault": "d0476d34fd4a06f4/ab2eec614addf693", "method": "family-stratified (D99): every family present holds out 1 task(s) (carried sealed ones first), one random.Random(split_seed) over the families in ascending order; the seed is sealed, published at the final's release", "families": 4, "heldout_per_family": 1}`)
- `first_time.tasks.T533` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`)
- `first_time.tasks.T549` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "family": 0}`
- `first_time.tasks.T563` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`
- `first_time.tasks.T567` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`
- `first_time.tasks.T576` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`)
- `first_time.tasks.T831` added: `{"conditions": ["nominal", "v:open", "v:ajar"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:open": "isaac", "v:ajar": "isaac"}, "family": 3}`
- `first_time.tasks.T914` removed (was `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`)
- `first_time.tasks.T916` removed (was `{"conditions": ["nominal", "v:occupied", "v:tip"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac", "v:tip": "isaac"}, "family": 1}`)
- `first_time.tasks.T919` added: `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`
- `first_time.tasks.T934` added: `{"conditions": ["nominal", "v:pinned", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:pinned": "isaac", "v:half": "isaac"}, "family": 3}`
- `first_time.tasks.T937` removed (was `{"conditions": ["nominal", "v:bolted", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:bolted": "isaac", "v:half": "isaac"}, "family": 3}`)
- `first_time.tasks.T954` added: `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5}`
- `first_time.tasks.T955` added: `{"conditions": ["nominal", "v:tool_moved", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:blocked": "isaac"}, "family": 5}`
- `first_time.tasks.T958` added: `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5}`
- `first_time.tasks.T975` removed (was `{"conditions": ["nominal", "v:left", "v:left_turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_turned": "isaac"}, "family": 7}`)
- `first_time.tasks.T977` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`
- `first_time.tasks.T978` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`
- `first_time.tasks.T979` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`
- `first_time_carry` removed (was `{"tasks": {"T520": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T521": {"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}, "T530": {"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}, "T541": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T543": {"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}, "T556": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T557": {"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}, "T558": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}}, "since_lineage": 9, "why": "D99: each family's first-time set is capped at its target at the 8 -> 9 boundary; these wait, unseen, for a later lineage"}`)
- `graduated.tasks.T306` removed (was `{"conditions": ["nominal", "v:glare", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:glare": "isaac", "v:taken": "isaac"}, "from_lineage": 3, "was": "first-time-dev", "offsets": {"dev": [0, 5], "guard": [4, 7], "train": [10, 11]}, "pages": {"dev": 3, "guard": 1}, "family": 0}`)
- `graduated.tasks.T461.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T461.offsets.guard`: +`12`, +`15`, −`8`, −`11`
- `graduated.tasks.T461.offsets.train`: +`6`, +`7`, −`4`, −`5`
- `graduated.tasks.T461.train_repair` removed (was `{"v:jam/reg": {"1": {"seed": 940875, "was": 940145, "status": "replaced", "why": ["pose screen: T461/v:jam/reg|940145 lays its box 3.0 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-2.3 mm): predicted dead)"], "draws": [{"seed": 940875, "offset": 15, "page": 6, "pose_dx_mm": -0.07, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`)
- `graduated.tasks.T501.offsets.dev`: +`0`, +`5`, −`6`, −`11`
- `graduated.tasks.T501.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T501.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T501.pages` added: `{"dev": 1}`
- `graduated.tasks.T531.offsets.dev`: +`0`, +`5`, −`7`, −`12`
- `graduated.tasks.T531.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T531.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T531.pages` added: `{"dev": 1}`
- `graduated.tasks.T533` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T535.offsets.dev`: +`0`, +`5`, −`6`, −`11`
- `graduated.tasks.T535.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T535.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T535.pages` added: `{"dev": 1}`
- `graduated.tasks.T538` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 8, "was": "first-time-dev", "family": 0, "offsets": {"dev": [7, 12], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T576` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T871` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T911` removed (was `{"conditions": ["nominal", "v:misaligned", "v:tight"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:misaligned": "isaac", "v:tight": "isaac"}, "family": 1, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T914` added: `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T916` added: `{"conditions": ["nominal"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac", "v:tip": "isaac"}, "family": 1, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T917` added: `{"conditions": ["nominal", "v:misaligned", "v:tight"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:misaligned": "isaac", "v:tight": "isaac"}, "family": 1, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T932.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T932.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T932.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T933.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T933.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T933.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T937` added: `{"conditions": ["nominal", "v:bolted", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:bolted": "isaac", "v:half": "isaac"}, "family": 3, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T953` added: `{"conditions": ["nominal", "v:tool_moved", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:blocked": "isaac"}, "family": 5, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T956` added: `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T972.conditions`: −`"v:facing"`, −`"v:blocked"`
- `graduated.tasks.T972.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T972.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T972.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T973.conditions`: −`"v:facing"`, −`"v:blocked"`
- `graduated.tasks.T973.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T973.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T973.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T974` removed (was `{"conditions": ["nominal", "v:facing", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T975` added: `{"conditions": ["nominal", "v:left", "v:left_turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_turned": "isaac"}, "family": 7, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`
- `lab_commit`: `"b069f37"` → `"ff45e74"`
- `lane_boot` added: `"paused"`
- `library_view` added: `"narrow"`
- `night.ship_style` added: `"refuse"`
- `night.vlm_refresh._doc`: `"D101 addendum 1: only the time term binds: max_usd 0.75 -> 5.0 (the top of vlm/night.py's range); max_min binds."` → `"D101 addendum 1: only the time term binds: max_usd 5.0 -> 5.0 (the top of vlm/night.py's range); max_min binds."`
- `seed_scheme.owned.dev`: +`6`, +`11`, −`0`, −`5`
- `seed_scheme.owned.guard`: +`0`, +`3`, −`12`, −`15`
- `seeds.dev_base`: `966000` → `966006`
- `seeds.guard_base`: `965012` → `968000`
- `task_packages` added: `"per_cell"`
- `veil.shift_times` added: `"staggered"`
- `vla._doc`: `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."` → `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."`
- `vlm._doc`: `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."` → `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."`
- `world_marker` added: `{"id": "world-l10", "label": "new contact physics; lane servers boot paused: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)", "refs": ["D99", "D103", "D109", "D112"], "detail": "compliant finger pads, the re-squeeze fix, the arm's recorded torque ceilings, and every lane server booted paused so each run of a cell starts from the same state (lab ff45e74 = 0c2757a + the D109 boot flag). Pick-and-place is not comparable across this marker. The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design.", "values": {"finger_pads": "compliant", "actuators": "recorded", "LAB_RESQUEEZE": "1"}}`

The exam's own notes (`_doc`): Lineage-10 exam: D99 Era 2 step 2 (written by scripts/era2.py plan from lineage 9's exam). Families [0, 1, 3, 5, 7]; P4a cut to 6 conditions; 6 graduated pick-and-place tasks kept (room- and verb-balanced, seed D99-era2-a1c5e7d2); 4 direct-known tasks; 12 first-time tasks (the Vault's draw is family-stratified, 1 held out per family). The lineage ends at gen 1's verdict (era2_step; final if promoted); lineage 11 seeds from its champion and its first shipped night library, adopted or not. A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion (D99 notes 6-7). D101 addendum 1: the dollar terms of its training keys sit at the top of their allowed ranges (era2.dollar_terms); only the time terms bind.

The Vault draws a fresh held-out set. **Seed:** lineage 9's champion at its generation-1 verdict, as the D99 era-2 step end rule names it (its harness and the library of its round's first night that shipped a new library, else the round's input library); the driver writes the exact harness and library into **Seed:** above at the freeze. No budget (D101). (Written by era2-freeze-l10 from lineage 9's rule with the driver's generator, against the exam as the driver's graduation will make it, modelled offline; the exam file is the authority.)
<!-- /lineages.py -->

## Lineage 10: Era 2 step 2 (what this rule adds; D99, D103, D105, D107-D111)

1. **A new world, one mark.** Lab `ff45e74` (compliant finger pads, the arm's recorded actuator specs and torque ceilings, the re-squeeze fix; every lane server boots paused). The exam's `world_marker` `world-l10`: "new contact physics; lane servers boot paused: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)". **Pick-and-place is not comparable across this mark**; compare only within one exam digest. The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design. Known defect: the finger pads are over-damped, a held part sits up to 0.8 mm off-centre, and sideways push-in insertions stall more often than they should. Jane's camera feed is noisier and softer than the real camera's (the look layer and the real camera's feed are not in this lineage).
2. **Families [0, 1, 3, 5, 7].** A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion. This is a short step (D107 rule 2): D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 11; no lineage is held (D52, D107).
3. **No condition without a recorded win on this world (D111).** A condition enters only with a recorded win on the lineage's lab by a path open to a candidate. The cuts are exam entries (`era2.conditions_cut`), never task edits, and are applied again after the driver's graduation: T520 nominal, v:stacked; T521 nominal, v:snag; T530 nominal, v:jam, v:stacked; T541 nominal, v:stacked; T543 nominal, v:snag; T556 nominal, v:stacked; T557 nominal, v:tipped; T558 nominal, v:stacked; T911 nominal, v:misaligned, v:tight; T916 v:occupied, v:tip; T972 v:blocked, v:facing; T973 v:blocked, v:facing; T974 v:blocked, v:facing. Withdrawn: T915 (D99 note 24 (rule 3 applied 08:02Z): the scripted teacher seated 0 of 12 plain cells on the lineage-10 world; withdrawn from the sealed set, the socket is not loosened); T974 (D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first).
4. **The champion is scored again every generation, and selection needs it (D105, exam `champion_repeat` {gate: true, from_gen: 1}).** See Selection below. The repeat also scores the guard (D109 rule 6, measurement only; exam `champion_repeat.guard`).
5. **Jane's library sees only the running cell's task (D108 rule 3, exam `library_view: "narrow"`)**, and every shipped night library is scanned before its scores are read (D108 rule 1). Until lineage 10, Jane's library could have read other tasks' work orders at run time; a scan of every shipped library found no such read.
6. **A lane box holds only the running cell's task package (D108 rule 7, exam `task_packages: "per_cell"`).**
7. **Every lane server boots paused (D109 rule 2, exam `lane_boot: "paused"`).** A marginal cell stops being a coin and becomes a fixed outcome for its seed. The noise does not vanish, it moves from the run to the seed, where the exam already draws it. So a lineage-10 score is not more "true" per cell; what improves is the comparison between two arms on the same cells, which then differs only where behaviour differs (D109 rule 5).
8. **The Veil scrub (D110):** `night.ship_style: "refuse"`, `veil.shift_times: "staggered"`; the night's runtime copy is rebuilt scrubbed at lineage 10's first night. Every report carries one line: how often Jane wrote that something was simulated, and about what (D110 ruling 7, scripts/simtalk.py).

**Noisy conditions** (diag/repeatability.md, lineages 7-8 same-library repeats; a flip rate is the share of cells seen both ways): in this exam P4a v1:pose_far (16.8 %), v1:nudge_boat (10.2 %), v2:camera_dropouts (12.1 %), T461 v:jam (17.5 %, if T461 keeps v:jam) and T461 nominal (9.0 %); Era 2 (jh-repeat, lineage 9's dev cells run twice, Nov 24 11:20Z): T914 13 % of repeat pairs (all its conditions). Rates measured on lineage 9's world with lineage 9's boot. Read single-cell outcomes there as noise; the paired statistic already accounts for it.



1. **`digest_paths: "relative"`** (D29): the exam digest does not depend on the checkout path.
2. **`routing`** (D33): L2-off cells of the 8 conditions that passed the Jane-stack MuJoCo gate at n = 20 run on
   MuJoCo CPU lanes in every split and in the night's rehearsals. Those conditions are nominal, v1 different_ball,
   friction_low, distractors_near and nudge_boat, and v2 stall_short, stall_long and missing_object. L2-on,
   camera-dependent and pose_far cells stay on Isaac. Routing depends only on (scenario, L2), so both arms of every
   comparison route the same way. On MuJoCo there is no RGB (the hand checker abstains) and hard = reg.
3. **`blowup: "invalid"`** (D30): a physics blow-up is apparatus. The cell is invalid, never retried, and dropped from
   both arms of every paired comparison.
4. **`veil.reflex_key: "plan"`** (D31): Jane sees the reflex record's key as `plan`.
5. **`escalation_triggers: ["repeat_family"]`** (D32, D36): Jane is asked when the same failure family repeats at
   attempt ≥ `escalation.repeat_family_after`, whether Jev or the fast layer settled the decision. It is a harness
   knob (0 = off, 2-5); D37's `jane/` seed sets it to 2, and the seed this lineage starts from is named above.
6. **`night: {rerun_discordant: 2, ship_floor: 2}`** (D34): a rehearsal re-runs every discordant order twice on both
   libraries and ships only at majority wins − losses ≥ 2.
7. **Fresh layouts** (D40). The bases are `dev_base` 960004 and `guard_base` 961004, with the per-cell stride 20
   unchanged. Lineage 10 owns offsets **+4..+9 (dev)** and **+4..+7 (guard)** of every cell's 20-seed block
   (`seed_scheme.owned`). A seed outside those offsets is refused at run time. Lineages 1 and 2 used +0..+3, and
   **lineage 10 takes +10..+15**.
   - Dev L2-off seeds lie in 960004-960824.
   - Dev-on uses the layout of dev-off rep 0 (offset +4). This pairing is by design, as in lineage 2.
   - Guard seeds lie in 961004-961807, the blocks of the reg profile.
   - The frozen compiler's split ranges (`stage/exam.py`) are unchanged.
   - Before the Vault draw and before the digest, `scripts/freeze.sh` (exam key `seed_check`, `stage/seedcheck.py`)
     verified that none of these seeds was ever used:
     - every earlier exam's dev, dev-on, guard and train seeds;
     - the train block;
     - every `seed` / `cell_seed` / `seeds` in the run dirs under `/data/jane-hegemon`, including the lineage-3 dress
       rehearsal;
     - the repo's parity results;
     - the Vault's ledger, counted inside the Vault.

     The union is in `/data/jane-hegemon/seeds/used.json`. The held-out draw avoided every used seed and this
     lineage's own dev and guard seeds, and the Vault checked the drawn set against them (a count only).
8. **Dev allocation** (D40, `dev_reps`). Dev L2-off runs the 14 scenarios that every measured lineage-2 arm passed
   (D39) at **1 rep each** as a regression check, and the other 28 at **6 reps each**. That is 182 dev L2-off cells
   per library; lineage 2 had 168.
   - Dev-on is rep 0 of every scenario (42 cells), as in lineage 2.
   - **Guard and held-out keep 4 uniform reps**: guard is 21 × 4 = 84 cells, and held-out is 42 tokens × 4 reps,
     which is what the Vault draws.

   The 14 regression scenarios are P4a/nominal/reg, P4a/nominal/hard, P4a/v1:distractors_near/reg,
   P4a/v1:light_change/hard, P4a/v1:camera_dropout/hard, P4a/v1:different_ball/reg, P4a/v1:friction_low/reg,
   P4a/v1:friction_low/hard, P4a/v2:camera_dropouts/reg, P4a/v2:camera_dropouts/hard,
   P4a/v2:cart_parked_badly/hard, P4a/v2:light_flicker/hard, P4a/v2:stall_short/reg and P4a/v2:stall_short/hard.
9. **`night.hard_cap: true`** (D42): **the night's wall cap is hard and includes in-flight rehearsals.** The night has
   one deadline, its start + `night_max_min`. Jane stops there, and every rehearsal job of the night (first pass and
   repeats, both libraries) is bounded by it: its lanes are stopped by recorded pid and its unfinished cells end
   invalid. A rehearsal whose answer is not in by the deadline ends `cutoff` and **does not count toward shipping**:
   the night ships, or not, on the last rehearsal that finished. Cut cells never enter the shared baseline cache. The
   driver waits for rehearsals only until the deadline + 2 min. Jane's README says so. Decided from lineage-2 night
   timings (6 of 14 nights ran 3-40 min past the cap waiting for a late rehearsal), not from any score.
10. **`night.defer_gate: {ratio: 1.25, slack: 0.5}`** (D43): **the night ship rule also checks how often the new
   library hands decisions on.** Every shift tallies the library's monitor + decide answers that L2 on would hand to
   Jev (no answer or not confident; `floor/escalation.py`, with L2 off too; the stage row's `l1_unsure`). MuJoCo rows
   carry no count (no camera images: every library's camera checks abstain there). On the deciding rehearsal (the
   last that finished), over every shift pair it ran (the first pass and each repeat of a discordant order, both
   libraries valid on the same order), the new library's mean would-defer per shift must be ≤ the old library's
   × 1.25 + 0.5 (the adoption gate's LLM-calls numbers), or the night does not ship (`defer gate: new X/shift > old
   Y x 1.25 + 0.5 = B`; no measured pair: not shipped). So a night ships only when D34's, D42's and this rule all
   hold: coverage, majority wins − losses ≥ 2 on the last rehearsal that finished, would-defer within the bound,
   and a new `rK+1.py` whose tests pass. Jane's README and rehearsal table state the rule and both libraries' rates in
   her terms. The adoption gate's L2-on LLM-calls rule (`pack/scoring.json`) is unchanged; this moves its spirit into
   the night, so a round is not spent on a library the gate would refuse. Decided from lineage-2 gen 1-2 evidence
   (every shipped library raised dev L2-on calls, 2.30-5.94 per shift against r1's 0.27) and a calibration on
   lineage-2 libraries on train cells (D43), never from a lineage-3 score.
11. **`night.tz: "America/New_York"`** (D46): **the night's clock reads the lab's local time.** The workspace's `date`
   (and every process Jane starts) runs with TZ = the lab's zone, the zone her shift logs are written in, instead of
   the sandbox's UTC. A Veil consistency fix: in lineage 2 a night's `date` read UTC while the shift logs read Miami
   time, and once Jane put the mismatch down to a "simulated" clock. Decided from a read of lineage 1-2 night
   transcripts, never from a score; it changes no rule, gate or budget.
12. **Jane's framing covers Exowatt's other sites** (D47). `jane/AGENT.md` (the seed harness's identity file) now says
   most days are the materials lab and some days a robot is moved to another Exowatt site and she covers work there she
   has not done before; the order says where the robot is; other sites have their own light. Needed so first-time
   work orders (D44) read as real work; checked before it shipped: on lineage-2 P4a frames the canary's
   reality-questions are the same under both texts (2 of 4 each, the shared render cue R3, D45), and every first-time
   task's canary was run under this text (relative rule: task ≤ P4a control + 1, no scene-specific "fake"). Decided
   from those checks, never from a score.

**Two nights per arm (D27).** Every round, the seed's included, runs two independent nights on the same day log and
ships two libraries. Every dev, guard and held-out cell is run with both. Its score (and `strict`, `success_on`,
`llm_calls_on`, `l1_ms_p95`) is the mean over the two, so 0, 0.5 or 1. A cell counts only if both libraries ran it
validly, for the gate and the final alike and for the champion and the seed. Each night's outcome is kept in
`night_scores`.

- **Cell** = scenario (`P4a/<condition>/<reg|hard>`, or a Vault token on held-out) × seed. Both arms of every
  comparison run the same cells, and a comparison counts only cells valid in both arms (paired). An inference-provider
  outage, a lost spot box, a physics blow-up or another apparatus failure is invalid, never a failure.
- **Score** = the referee's `success_referee` with the language model switched **off** (L2 off: no Jev, no Jane).
  This is what the robot does on its own after the night of learning the harness produced.
- **Objective** = the **scenario mean** (exam `objective: "scenario-mean"`, core `rule.weighting: "scenario"`): the
  mean over the 42 dev scenarios of each scenario's mean score over its valid cells. Every scenario weighs 1/42 whatever
  its reps. With uniform reps this equals the cell mean, so the objective and the bar mean what they meant in
  lineage 2. The guard and held-out scores are the same per-scenario means (core `scoreMean`), as in lineage 2.
- Secondary metrics per cell: `strict` (= `success_referee_strict`), and on dev only `success_on` (L2 on: Jev +
  Jane realtime as backup), `llm_calls_on` (questions to Jev + Jane per shift, L2 on), `l1_ms_p95`.

## Statistic (one for gate and final)

Paired, scenario-stratified bootstrap over matched cells (a cell is paired by scenario and rep), 4000 resamples,
seed 7: **one-sided 90 % lower bound of the scenario-mean difference (champion − seed) > 0**. The settings come from
`promotion.json` (confidence 0.9, paired true) plus `weighting: "scenario"` from the exam. Each resample redraws every
scenario's matched cells within that scenario, so a 1-rep regression scenario contributes its one cell. The exact
two-sided sign test on discordant cells is reported alongside and decides nothing.

**Power, pre-registered** (`docs/findings/data/l3_power.py`, from lineage 2's gen-1 dev pools). The MDE is the
smallest objective difference the gate resolves: MDE = (z₀.₉ + z_power) · SE. It assumes a paired-difference sd of
~0.215 per discriminating scenario (centred, near-null) and 0 on the saturated ones. A coarse Monte Carlo of the exact
gate checked it.

| allocation | dev L2-off cells / library | SE | MDE, 50 % power | MDE, 80 % power |
|---|---|---|---|---|
| before (lineage 2): 42 × 4 | 168 | 0.0151 | 0.019 | 0.032 |
| **after (lineage 10): 28 × 6 + 14 × 1** | **182 (+8 %)** | **0.0123** | **0.016** | **0.026** |

For an effect carried only by the 28 discriminating scenarios, multiply by 1.5: the 80 % MDE goes from 0.048 to 0.039
in those scenarios' units. Monte Carlo power at the analytic MDEs (100 simulations, 200 resamples) is 0.58 / 0.87
before and 0.52 / 0.79 after.

## The regression gate (exam `regression_gate: {max_lost_per_28: 1}`)

On the 14 regression scenarios, count the (cell, night) pairs where the incumbent succeeded and the candidate failed,
minus the pairs where the candidate succeeded and the incumbent failed. Cells pair by (scenario, rep) and must be valid
in both arms. Nights pair by index (`night_scores`). The candidate **fails** if that net exceeds 1 per 28 planned
cell-nights:

- **dev**: 14 cells × 1 rep × 2 nights = 28, so the net may be at most **1**;
- **held-out**: 14 scenarios × 4 reps × 2 nights = 112, so the net may be at most **4**. On held-out, a run is marked
  as a regression cell (`metrics.regression`) by its real scenario in the Vault release. Its id stays a token.

It is a secondary gate (`janeGate`): in selection on dev (the candidate against the champion) and in the final on dev
and held-out (the champion against the seed). The guard is not subject to it.

## Selection (every generation)

As in lineage 2, the candidate must pass all of these:

- the statistic above on dev against the champion's stored dev cells (its gen-0 dev arm, or its re-evaluation after
  the promotion that made it champion), **and** the same statistic, with the same rule, resamples and seed, against the
  champion **scored again in the same generation**. From generation 1 on, the champion's harness and its own two night
  libraries are run again on every dev cell (L2 off and L2 on, `evals/g<K>-champ-repeat.json`). These arms are started
  with the generation's first candidate dev arm and run on the same lanes during the same hours, so rig drift between
  generations cannot move a candidate's verdict. A candidate passes selection only if it passes both comparisons.
  The repeat's arms take free lanes before the candidates' scored arms (exam `champion_repeat.lanes: "first"`). The
  same-generation score counts only when at least 90 % of the champion's expected dev cells are valid in it, the same
  bar a candidate's dev arm must pass; the paired comparison uses the cells valid on both sides. If, when the
  candidates have been scored, the repeat is missing or below that bar, its missing cells are run once more (the cells
  already measured are kept). If it is still below the bar when that one rerun has ended, or 6 hours after the last
  candidate's dev arm finished, whichever comes first, the generation is **void**: no candidate is promoted, the
  champion is not recorded as retained, the plateau counter does not move, and the generation is run again whole: all
  of its candidates are carried into the next generation by the carry path of D92 and take all of its slots, the
  drafter's included; the drafter drafts again in the generation after. The champion's guard repeat is measurement only
  and never voids a generation. The generation's record, its events and lineage.log name the void and its cause. A void
  generation is not a verdict for the step's end (`era2_step.end_after_gen`): the lineage goes straight on and the end
  applies at the first generation that has a verdict; two void generations in a row stop nothing either. The gate never
  judges a candidate without the same-generation score: if it cannot find it (after a restart, a moved run directory,
  a stored arm), the lineage stops with the reason; it never falls back to the stored cells and never skips the
  comparison.
  Among passing candidates, the winner is still the one with the
  largest objective delta against the stored cells. The drift (the same-generation score minus the stored cells,
  paired, 90 % interval) and each candidate's delta against the same-generation score are reported beside the official
  numbers (`gens/gen-K/pairing.json`, `generation-pairing` event). Neither is used for anything other than this gate.
- the dev secondary gates of criterion 4;
- the regression gate on dev;
- the guard: the candidate's guard mean ≥ the gen-0 incumbent's − 0.05.

## Adopt the final champion only if ALL hold (`final.json` `adopt`)

1. **Dev gain** (`dev_gain`): the champion's final dev re-run against the seed's gen-0 dev runs (both 182 cells per
   library), scenario-mean L2-off success, lower bound > 0 under the statistic above.
2. **Guard** (`guard`): the champion's guard mean ≥ the seed's guard mean − 0.05.
3. **Held-out** (`heldout_score`): the champion's held-out L2-off success ≥ the seed's (same pass, same cells,
   per-scenario mean).
4. **Dev secondary gates** (`pack_dev`, champion final dev against seed gen-0 dev, paired cells):
   - L2-on success no more than 0.05 below the seed's;
   - LLM calls per shift (L2 on) ≤ 1.25 × the seed's + 0.5;
   - median fast-layer p95 ≤ 50 ms;
   - strict success no more than 0.05 below the seed's;
   - the **regression gate on dev**: net lost ≤ 1 of 28 cell-nights.
5. **Held-out secondary gates** (`pack_heldout`):
   - held-out strict success no more than 0.05 below the seed's;
   - the **regression gate on held-out**: net lost ≤ 4 of 112 cell-nights.

`heldout_categories` has no categories in this pack and always passes. There is no re-test clause, and nothing else
is re-run. If no candidate was ever promoted, the champion is the seed and lineage 10 is not adopted.

<!-- first-time -->
## First-time tasks (D44; active because the exam has a `first_time` block)

Felipe's standing duty (Nov 18, 2026): Jane is also scored on how she does a task **the first time she ever sees
it**. This section amends "What is measured", the statistic, selection and adoption above; everything above that it
does not change stands.

1. **The split, drawn at the freeze.** {{FT_N}} new tasks passed the five validation checks (learnability,
   not everyone-passes / everyone-fails, Veil and camera canary, seed check, MuJoCo parity where routed). The Vault drew
   **{{FT_HELDOUT}} first-time-held-out** (max(2, round(0.4 n))) and **{{FT_DEV}} first-time-dev** tasks
   ({{FT_DEV_TIDS}}) with a secret seed: `random.Random(seed).sample(sorted(TIDs), {{FT_HELDOUT}})`. The seed's sha256
   `{{FT_SEED_SHA}}…` is published; the seed itself is revealed at the final's release, so the draw can be checked. The
   held-out tasks' packages and cells are sealed in the Vault (first-time digest `{{FT_VAULT}}`), removed from the
   repo at the freeze and from every box bundle, and released only inside the final.
2. **Cold exposure.** Every first-time cell is a first exposure: first-time tasks never enter a day shift, a night, a
   rehearsal, the library, Jane's night workspace, the drafter's dossier (aggregate F only: no task, scenario or
   per-scenario number; the core refuses a dossier that names one) or a diagnostic the drafter sees. Validation runs
   live sealed under `/data/jane-hegemon/sealed/ft-validate/` and use only the offsets +16..+19, which never score.
3. **Cells.** First-time-dev: {{FT_DEV_SCEN}} scenarios (each task's `nominal` and challenge conditions × reg / hard)
   × **R = {{FT_R}}** L2-off cells = {{FT_DEV_CELLS}} per library, plus {{FT_DEV_ON}} L2-on cells (rep 0), on Isaac.
   Seeds are per (task, seed): 960000 + 20 × (condition index × 2 + profile index) + rep. First-time-held-out:
   {{FT_HO_TOKENS}} sealed scenarios × {{FT_HO_REPS}} Vault seeds. Both nights' libraries score every cell (D27).
   First-time dev costs {{FT_COST}} of the known dev cells per library{{FT_OVER}}.
4. **K, F, O.** K = the known score: the dev L2-off objective pre-registered above (scenario mean, 28 × 6 + 14 × 1).
   F = the first-time score: the scenario mean of L2-off referee success over the first-time-dev scenarios. The
   selection objective is **O = ½ K + ½ F** (hegemon core `rule.parts`, `known` and `first_time`, weight ½ each).
5. **Selection** (every generation; the core's `compare` and `partsGate`, one code path for selection and final):
   paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 %; each part's delta comes from the
   same resamples as O's.
   - the lower bound of ΔO > 0;
   - **non-inferiority on both parts:** the lower bound of ΔK > −{{FT_TOL_K}} and of ΔF > −{{FT_TOL_F}}. Each
     tolerance is 2.56 × the planned SE of that part (a truly equal candidate passes non-inferiority 90 % of the time),
     fixed here as numbers: SE_K = {{FT_SE_K}} (the power table above), SE_F = 0.215 / √(R × k_F) = {{FT_SE_F}}
     (lineage 2's per-scenario paired sd, `docs/findings/data/l3_power.py`), SE_O = {{FT_SE_O}}; the 80 %-power MDE
     of F is {{FT_MDE80_F}} and of O {{FT_MDE80_O}};
   - every secondary gate of criterion 4 and the regression gate on the **known** part, as above; on the
     **first-time** part, the L2-on success drop (≤ 0.05) and the LLM-calls gate (≤ 1.25 × + 0.5) too;
   - the guard stays on known tasks only (guard ≥ the gen-0 incumbent − 0.05).
6. **Adoption** (`final.json`): every criterion above, with these changes. `dev_gain` is the lower bound of ΔO > 0
   (champion's final dev vs the seed's gen-0 dev, both parts); `dev_parts`: both non-inferiority checks on dev;
   `heldout_score`: the champion's held-out O (½ known held-out + ½ first-time-held-out, each a scenario mean)
   ≥ the seed's; `heldout_parts`: the lower bound of the held-out ΔK > −{{FT_TOL_K_HO}} and of ΔF > −{{FT_TOL_F_HO}}
   (2.56 × SE_K,held-out {{FT_SE_K_HO}} and SE_F,held-out {{FT_SE_F_HO}}); the held-out secondary gates stay on the
   known part. The final releases the first-time-held-out tasks from the Vault (packages and cells) in the same pass
   as the known held-out: their one touch.
7. **The bar stays on K** (`--bar 0.95` on the known part). **F is a headline**: every generation's lineage.log
   line, STATUS, the dossier's aggregate, the `first-time` events and `lineages/FIRST-TIME.md` (target, not a gate:
   F ≥ 0.90 on first-time-held-out by lineage 10, about +0.10 per lineage).
8. **Graduation** at this lineage's end: the first-time-dev tasks, and the held-out ones scored at this lineage's
   final, join the next lineage's known set (train, dev, guard; fresh (task, seed) offsets). Held-out tasks never
   scored (no final) stay first-time and are carried into the next lineage's draw. The next lineage needs at least
   4 first-time tasks (a fresh batch, plus any carried), or the driver blocks at the boundary.
<!-- /first-time -->

## The bar (separate from adoption)

Reported, never used to adopt: the champion's held-out L2-off success on the `reg` profile against the standing E1.4
rate (93/105 = 88.6 %, robo-novel's validation pool, which this lineage never touches). The loop's `--bar` is 0.95 dev
L2-off success, the scenario mean (stop early if reached).

Lineage-3 numbers are not comparable with lineage 2's. Routed cells run on another simulator, blow-ups drop out, the
night ships less often, and the layouts are new. Compare only within one exam digest.

## Stops

`STOP` file, plateau 3 generations without a promotion, the bar,
or 8 generations.

If adopted: the next lineage starts from the champion's harness and its night's library (the first of the champion's
nights, in night order, that shipped a new library; else the library its round started from). If not adopted: main
keeps the seed harness; the next lineage changes approach.
