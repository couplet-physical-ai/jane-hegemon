# Lineage 11 adoption rule (Hegemon ↔ Jane)

Pre-registered 2026-11-25T21:49:18Z by Hegemon (the lineage driver, `scripts/lineages.py`), before gen 0 and before any number of lineage 11.
Exam digest `32383d781b14dc0b` (pack `jane`, domain `harness`; `pack/exams/lineage-11.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`
`frozenFiles`, including the router, the MuJoCo gate verdicts and the MuJoCo world code; digested by repo-relative
path, so it is the same in any checkout, D29). Held-out sets drawn and sealed by the Vault: digest `d14c2b912b85ed19/0d46d001acaeae24`
(12 opaque scenario tokens × 4 reps; ids and seeds are not written here). Repo commit
`677d9bdc`, hegemon core `78d374e`.

**Seed:** lineage 10's seed harness (jane/ on main) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-11.json`, library `12bf541a` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-11.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 era 2 step 2: the lineage ends at gen 1's verdict (final if promoted)): lineage 10 gen 1 retained the champion -> lineage 10 ends at this verdict; lineage 11 seeds from lineage 10 champion g0-jane-harness-seed "seed" + its night-0 library `12bf541a74e513ee` (D99), adopted or not; from `/data/jane-hegemon/libs/rounds/lineage-10/g0-jane-harness-seed`).

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (830a363+: `rule.weighting`, `exam.expected`) with the Jane pack's `gate`
(`pack/pack.ts` `janeGate` with the regression gate).

## What is measured

<!-- lineages.py: what changed -->
Lineage 11 runs lineage 10's instrument with these exam changes (`pack/exams/lineage-10.json` → `pack/exams/lineage-11.json`):

- `candidates_tested` added: `1`
- `champion_repeat.lanes`: `"first"` → `"paired"`
- `dev_reps.default`: `6` → `3`
- `era2.conditions_cut.T530` added: `{"v:jam": "D111: no recorded win on the lineage's world (ruled by Hegemon (rule stated before the data) (2026-11-25): scripted teacher 9/40 v:jam cells won (rule: >= 10 of 40) (it had a win: scripted teacher won the cell (the task's own routine; recorded as)"}`
- `era2.conditions_cut.T911` removed (was `{"nominal": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:misaligned": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)", "v:tight": "D111: no recorded win on the lineage's world by the cut-off (not in the records table)"}`)
- `era2.conditions_cut.T916` removed (was `{"v:occupied": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit reports kit:clear and hangs over the old part; own check passes, referee fails, no decision point (D111))", "v:tip": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: carries on: fits_routine.HangFit (as v:occupied) (D111))"}`)
- `era2.conditions_cut.T972` removed (was `{"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop; later attempts skip the flip (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver sets _flip_done on the first stop (D111))"}`)
- `era2.conditions_cut.T973` removed (was `{"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))"}`)
- `era2.conditions_cut.T974` removed (was `{"v:facing": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))", "v:blocked": "D111: no recorded win on the lineage's world (no recorded win on 0c2757a; routine fault: latch: inhand.FlipOver (D111))"}`)
- `era2.conditions_cut.T994` added: `{"nominal": "D111: no recorded win on the lineage's world (ruled by Hegemon (Nov 25 05:20Z; rule stated before the data: teacher under half = unfair): the scripted teacher wins 10/24 paused ff45e74 cells, and it is the one HIGH flip scenario (4/24))"}`
- `era2.held` added: `{"T549": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T558": {"lineage": 11, "why": "set aside by the first-time pick rule (D127 ruling 7): the rule picks T552, T557, T562 and the trim takes carried tasks newest first; not saturated, not a retention-reserve task (ruling 11); a pick-and-place first-time spare for lineage 12", "never_scored": true}, "T560": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T561": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T564": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T565": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T568": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T569": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T570": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T571": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T575": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T578": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T579": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T919": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T934": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T955": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T977": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}}`
- `era2.lighting_missed` added: `{"7": ["rule C: family 7 has no bright or variable task (T874, T875)"]}`
- `era2.reflex_only` added: `{"T984": "won by the library's reflex, no decision by Jane"}`
- `era2.reserve.T501` added: `{"family": 0, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T531` added: `{"family": 0, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T533` added: `{"family": 0, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T563` added: `{"family": 0, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "retention": true}`
- `era2.reserve.T871` added: `{"family": 7, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T891` added: `{"family": 9, "out_at": 11, "why": "reserve: to the reserve, scored for retention (D127 ruling 11), by D127 ruling 6's principle (overseer + Hegemon 10:2xZ Nov 25): with v:turned cut (3 flips in 24 same-seed teacher pairs, diag/t517-lamp-room.md) T891 has nominal only, which the seed wins 4 of 4 with help off and which carries no decision; ruling 6 as written names known tasks on 72 cells of lineage 10's generation 0, T891 is a first-time multi-step task on 4 calibration cells", "retention": true}`
- `era2.reserve.T916` added: `{"family": 1, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 24/24 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T933` added: `{"family": 3, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T935` added: `{"family": 3, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T954` added: `{"family": 5, "out_at": 11, "why": "reserve: saturated (won 72/72 lineage-10 g0 dev cells); family 5 has new first-time task(s) READY in the plan (T850, T851): Hegemon 05:20Z ruling c", "retention": true}`
- `era2.reserve.T956` added: `{"family": 5, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T958` added: `{"family": 5, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true}`
- `era2.reserve.T972` added: `{"family": 7, "out_at": 11, "why": "withdrawn: D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T872 (the same package, its challenges restored on FlipOverL10)", "left": "graduated"}`
- `era2.reserve.T973` added: `{"family": 7, "out_at": 11, "why": "withdrawn: D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T873 (the same package, its challenges restored on FlipOverL10)", "left": "graduated"}`
- `era2.reserve.T975` added: `{"family": 7, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T976` added: `{"family": 7, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true, "left": "graduated"}`
- `era2.reserve.T978` added: `{"family": 7, "out_at": 11, "why": "reserve: saturated (won 71/72 lineage-10 g0 dev cells); family 7 has new first-time task(s) READY in the plan (T874, T875): Hegemon 05:20Z ruling c", "retention": true}`
- `era2.reserve.T979` added: `{"family": 7, "out_at": 11, "why": "reserve: saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "retention": true}`
- `era2.short_step.held.2` added: `["below the minimum 1 + 2 (D99 notes 5, 26)"]`
- `era2.short_step.held.4` added: `["below the minimum 1 + 2 (D99 notes 5, 26)"]`
- `era2.short_step.held.6` removed (was `["below the minimum 1 + 2 (D99 notes 5, 26)"]`)
- `era2.short_step.held.8` removed (was `["below the minimum 1 + 2 (D99 notes 5, 26)"]`)
- `era2.short_step.held.9` removed (was `["below the minimum 1 + 2 (D99 notes 5, 26)"]`)
- `era2.short_step.lighting_override` added: `["7"]`
- `era2.short_step.new_families`: +`2`, +`4`, −`5`
- `era2.short_step.qualifying`: +`6`, +`8`, +`9`, −`5`
- `era2.short_step.ready`: `false` → `true`
- `era2.short_step.why`: `"D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 11; no lineage is held (D52, D107)"` → `"D99 note 25 (Hegemon, Nov 25 10:35Z, lineage 11's freeze): family 7 (in-hand) misses only the lighting gate's rule C (no bright or variable task): T872 and T873 count as their dim parents T972 and T973 (D127 ruling 5) and the authored first-time tasks T874 and T875 are in normal working light. The non-dim new tasks T874 and T875 go in, and T978 leaves by D127 ruling 6's condition. The miss is stated in every lineage-11 report."`
- `era2.targets.1.known`: `5` → `7`
- `era2.targets.3.known`: `5` → `7`
- `era2.targets.5.known`: `3` → `5`
- `era2.targets.6` added: `{"known": 5, "first_time": 3}`
- `era2.targets.7.known`: `5` → `7`
- `era2.targets.8` added: `{"known": 7, "first_time": 3}`
- `era2.targets.9` added: `{"known": 5, "first_time": 3}`
- `era2.withdrawn.T501` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T531` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T533` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T563` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T580` added: `"lineage 9's sealed first-time task, scored at its final; in lineage 10's reserve (out_at 10); not first-time (Hegemon 10:52Z)"`
- `era2.withdrawn.T871` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T882` added: `"re-issued as T883 (Hegemon 05:45Z: a READY lineage-11 task whose derived_from names it replaces it; one scene never twice in one exam)"`
- `era2.withdrawn.T891` added: `"to the reserve, scored for retention (D127 ruling 11), by D127 ruling 6's principle (overseer + Hegemon 10:2xZ Nov 25): with v:turned cut (3 flips in 24 same-seed teacher pairs, diag/t517-lamp-room.md) T891 has nominal only, which the seed wins 4 of 4 with help off and which carries no decision; ruling 6 as written names known tasks on 72 cells of lineage 10's generation 0, T891 is a first-time multi-step task on 4 calibration cells"`
- `era2.withdrawn.T915`: `"D99 note 24 (rule 3 applied 08:02Z): the scripted teacher seated 0 of 12 plain cells on the lineage-10 world; withdrawn from the sealed set, the socket is not loosened"` → `"D99 note 24 (withdrawn in lineage 10; still READY in the pool)"`
- `era2.withdrawn.T916` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 24/24 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T933` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T935` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T954` added: `"saturated (won 72/72 lineage-10 g0 dev cells); family 5 has new first-time task(s) READY in the plan (T850, T851): Hegemon 05:20Z ruling c"`
- `era2.withdrawn.T956` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T958` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T966` added: `"re-issued as T860 (Hegemon 05:45Z: a READY lineage-11 task whose derived_from names it replaces it; one scene never twice in one exam)"`
- `era2.withdrawn.T972` added: `"D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T872 (the same package, its challenges restored on FlipOverL10)"`
- `era2.withdrawn.T973` added: `"D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T873 (the same package, its challenges restored on FlipOverL10)"`
- `era2.withdrawn.T974` removed (was `"D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first"`)
- `era2.withdrawn.T975` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T976` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2.withdrawn.T978` added: `"saturated (won 71/72 lineage-10 g0 dev cells); family 7 has new first-time task(s) READY in the plan (T874, T875): Hegemon 05:20Z ruling c"`
- `era2.withdrawn.T979` added: `"saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"`
- `era2_step.n`: `2` → `3`
- `families`: +`6`, +`8`, +`9`
- `first_time._d124` removed (was `"D124 (Hegemon, Nov 24 20:11Z): T915 (era2.withdrawn, D99 note 24) was re-admitted by the D52 ready-pool join (86f837c9) and drawn into first-time dev by the Vault's split of 2026-11-24T19:54:24Z; it left first_time.tasks and first_time.dev after the draw, before any lineage-10 cell. The sealed draw is unchanged (its 5 tasks, 28 scenarios and seeds; the Vault digest still records the draw over 13 tasks, 8 dev). R is held at 6 (first_time.power.max_reps 6) because the sealed cells were drawn with 6 seeds each; plan_power's rule alone would give R 7 (tol_F 0.0677)."`)
- `first_time.dev` removed (was `["T563", "T567", "T831", "T954", "T958", "T978", "T979"]`)
- `first_time.heldout_reps` removed (was `6`)
- `first_time.heldout_tokens_file` removed (was `"vault/digests/lineage-10.ft-tokens.json"`)
- `first_time.plan` removed (was `{"R": 6, "heldout_reps": 6, "k_f": 38, "k_f_heldout": 28, "sd": 0.431, "ft_dev_cells_per_library": 304, "known_dev_cells_per_library": 745, "cost_frac": 0.4081, "budget_frac": 0.5, "over_budget": false, "se_k": 0.0151, "se_f": 0.0285, "se_o": 0.0161, "tol_k": 0.0387, "tol_f": 0.0731, "se_k_heldout": 0.0178, "se_f_heldout": 0.0333, "tol_k_heldout": 0.0456, "tol_f_heldout": 0.0851, "mde80_f": 0.0606, "mde80_o": 0.0343, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)", "pinned": "D124 (Hegemon, Nov 24 20:11Z): T915 (era2.withdrawn, D99 note 24) was re-admitted by the D52 ready-pool join (86f837c9) and drawn into first-time dev by the Vault's split of 2026-11-24T19:54:24Z; it left first_time.tasks and first_time.dev after the draw, before any lineage-10 cell. The sealed draw is unchanged (its 5 tasks, 28 scenarios and seeds; the Vault digest still records the draw over 13 tasks, 8 dev). R is held at 6 (first_time.power.max_reps 6) because the sealed cells were drawn with 6 seeds each; plan_power's rule alone would give R 7 (tol_F 0.0677)."}`)
- `first_time.power.se_k` removed (was `0.0151`)
- `first_time.power.se_k_heldout` removed (was `0.0178`)
- `first_time.reps` removed (was `6`)
- `first_time.split_draw` removed (was `{"n": 12, "heldout": 5, "dev": 7, "seed_sha256": "0fb6950221c74c0b21369937d3e44ca41fd43fcacbe40c8e1fcc3a3e0c4feba0", "vault": "9da68b1b663e7b0e/e47b6adc8281d692", "method": "family-stratified (D99): every family present holds out 1 task(s) (carried sealed ones first), one random.Random(split_seed) over the families in ascending order; the seed is sealed, published at the final's release", "families": 5, "heldout_per_family": 1, "d124": {"drawn_n": 13, "drawn_dev": 8, "removed_from_dev": ["T915"], "why": "D124: withdrawn task re-admitted by the ready-pool join; removed after the draw"}}`)
- `first_time.tasks.T552` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`
- `first_time.tasks.T557` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`
- `first_time.tasks.T562` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`
- `first_time.tasks.T563` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`)
- `first_time.tasks.T567` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`)
- `first_time.tasks.T831` removed (was `{"conditions": ["nominal", "v:open", "v:ajar"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:open": "isaac", "v:ajar": "isaac"}, "family": 3}`)
- `first_time.tasks.T832` added: `{"conditions": ["nominal", "v:shut", "v:shut_blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:shut": "isaac", "v:shut_blocked": "isaac"}, "family": 3}`
- `first_time.tasks.T833` added: `{"conditions": ["nominal", "v:caught"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:caught": "isaac"}, "family": 3}`
- `first_time.tasks.T850` added: `{"conditions": ["nominal", "v:reversed", "v:reversed_in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:reversed_in_front": "isaac"}, "family": 5}`
- `first_time.tasks.T851` added: `{"conditions": ["nominal", "v:turned", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac", "v:quarter": "isaac"}, "family": 5}`
- `first_time.tasks.T860` added: `{"conditions": ["nominal", "v:crosswise"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:crosswise": "isaac"}, "family": 6}`
- `first_time.tasks.T861` added: `{"conditions": ["nominal", "v:turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac"}, "family": 6}`
- `first_time.tasks.T874` added: `{"conditions": ["nominal", "v:upright", "v:upright_red_down"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:upright": "isaac", "v:upright_red_down": "isaac"}, "family": 7}`
- `first_time.tasks.T875` added: `{"conditions": ["nominal", "v:face_down", "v:face_down_reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:face_down": "isaac", "v:face_down_reversed": "isaac"}, "family": 7}`
- `first_time.tasks.T880` added: `{"conditions": ["nominal", "v:reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac"}, "family": 8}`
- `first_time.tasks.T883` added: `{"conditions": ["nominal", "v:quarter", "v:quarter_right", "v:reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:quarter": "isaac", "v:quarter_right": "isaac", "v:reversed": "isaac"}, "family": 8}`
- `first_time.tasks.T886` added: `{"conditions": ["nominal", "v:other_loan"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:other_loan": "isaac"}, "family": 8}`
- `first_time.tasks.T954` removed (was `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5}`)
- `first_time.tasks.T958` removed (was `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5}`)
- `first_time.tasks.T961` added: `{"conditions": ["nominal", "v:edge", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:edge": "isaac", "v:blocked": "isaac"}, "family": 6}`
- `first_time.tasks.T978` removed (was `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`)
- `first_time.tasks.T979` removed (was `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`)
- `first_time.tasks.T998` added: `{"conditions": ["nominal", "v:jam", "v:missing"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:missing": "isaac"}, "family": 9}`
- `first_time_carry.since_lineage`: `10` → `11`
- `first_time_carry.tasks.T530.conditions`: −`"v:jam"`
- `first_time_carry.tasks.T549` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`
- `first_time_carry.tasks.T557` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`)
- `first_time_carry.tasks.T919` added: `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`
- `first_time_carry.tasks.T934` added: `{"conditions": ["nominal", "v:pinned", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:pinned": "isaac", "v:half": "isaac"}, "family": 3}`
- `first_time_carry.tasks.T955` added: `{"conditions": ["nominal", "v:tool_moved", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:blocked": "isaac"}, "family": 5}`
- `first_time_carry.tasks.T977` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`
- `first_time_carry.why`: `"D99: each family's first-time set is capped at its target at the 9 -> 10 boundary; these wait, unseen, for a later lineage"` → `"D99: each family's first-time set is capped at its target at the 10 -> 11 boundary; these wait, unseen, for a later lineage"`
- `gpu_kinds` added: `{"kinds": {"4500": {"types": ["g7.8xlarge"], "model": "NVIDIA RTX PRO 4500 Blackwell Server Edition"}, "6000": {"types": ["g7e.4xlarge"], "model": "NVIDIA RTX PRO 6000 Blackwell Server Edition"}}, "default": "4500", "share": {"6000": 0.12}, "salt": "lineage-11", "rehearsal": {}, "max_wait_min": 120, "void_after_min": 720}`
- `graduated.tasks.T461.offsets.dev`: +`0`, +`5`, −`6`, −`11`
- `graduated.tasks.T461.offsets.guard`: +`0`, +`3`, −`12`, −`15`
- `graduated.tasks.T461.offsets.train`: +`8`, +`9`, −`6`, −`7`
- `graduated.tasks.T461.pages.dev`: `1` → `2`
- `graduated.tasks.T461.pages.guard` added: `1`
- `graduated.tasks.T461.train_repair` added: `{"v:jam/hard": {"1": {"seed": 940882, "was": 940169, "status": "replaced", "why": ["pose screen: T461/v:jam/hard|940169 lays its box 3.5 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-2.2 mm): predicted dead)"], "draws": [{"seed": 940883, "offset": 3, "page": 6, "pose_dx_mm": -3.71, "ok": false}, {"seed": 940882, "offset": 2, "page": 6, "pose_dx_mm": 2.24, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`
- `graduated.tasks.T501` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [8, 11], "train": [4, 5]}, "family": 0, "pages": {"dev": 1}}`)
- `graduated.tasks.T531` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 8, "was": "first-time-dev", "family": 0, "offsets": {"dev": [0, 5], "guard": [4, 7], "train": [2, 3]}, "pages": {"dev": 1}}`)
- `graduated.tasks.T533` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T535.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T535.offsets.guard`: +`12`, +`15`, −`8`, −`11`
- `graduated.tasks.T535.offsets.train`: +`6`, +`7`, −`4`, −`5`
- `graduated.tasks.T567` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0, "from_lineage": 10, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T576.offsets.dev`: +`10`, +`15`, −`4`, −`9`
- `graduated.tasks.T576.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T576.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T831` added: `{"conditions": ["nominal", "v:open", "v:ajar"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:open": "isaac", "v:ajar": "isaac"}, "family": 3, "from_lineage": 10, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T871` removed (was `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T872` added: `{"conditions": ["nominal", "v:facing", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T873` added: `{"conditions": ["nominal", "v:facing", "v:blocked", "v:facing_blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac", "v:facing_blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T881` added: `{"conditions": ["nominal", "v:turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac"}, "family": 8, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T914.offsets.dev`: +`10`, +`15`, −`4`, −`9`
- `graduated.tasks.T914.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T914.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T914.train_repair` added: `{"v:reversed/hard": {"0": {"seed": 940882, "was": 940162, "status": "replaced", "why": ["dead in lineage 10's train block: T914/v:reversed/hard|940160 9/9 valid episodes release_unreachable, 6 libraries (lineages 9-10)"], "draws": [{"seed": 940882, "offset": 2, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}, "1": {"seed": 940887, "was": 940163, "status": "replaced", "why": ["dead in lineage 10's train block: T914/v:reversed/hard|940161 11/11 valid episodes release_unreachable, 8 libraries (lineages 9-10)"], "draws": [{"seed": 940887, "offset": 7, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`
- `graduated.tasks.T916` removed (was `{"conditions": ["nominal"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac", "v:tip": "isaac"}, "family": 1, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T917.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T917.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T917.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T917.train_repair` added: `{"v:misaligned/reg": {"0": {"seed": 940862, "was": 940142, "status": "replaced", "why": ["dead in lineage 10's train block: T917/v:misaligned/reg|940140 9/9 valid episodes release_unreachable, 6 libraries (lineages 9-10)"], "draws": [{"seed": 940862, "offset": 2, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`
- `graduated.tasks.T932.offsets.dev`: +`0`, +`5`, −`6`, −`11`
- `graduated.tasks.T932.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T932.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T932.pages` added: `{"dev": 1}`
- `graduated.tasks.T933` removed (was `{"conditions": ["nominal", "v:blocked", "v:blocked_part"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:blocked": "isaac", "v:blocked_part": "isaac"}, "family": 3, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [6, 11], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T935` removed (was `{"conditions": ["nominal", "v:bolted", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:bolted": "isaac", "v:half": "isaac"}, "family": 3, "from_lineage": 9, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T937.offsets.dev`: +`10`, +`15`, −`4`, −`9`
- `graduated.tasks.T937.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T937.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T953.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T953.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T953.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T956` removed (was `{"conditions": ["nominal", "v:tool_moved", "v:in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:in_front": "isaac"}, "family": 5, "origin": "era2-direct", "authored_for": 10, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T965` added: `{"conditions": ["nominal", "v:edge", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:edge": "isaac", "v:blocked": "isaac"}, "family": 6, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T972` removed (was `{"conditions": ["nominal"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [6, 11], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T973` removed (was `{"conditions": ["nominal"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [6, 11], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T975` removed (was `{"conditions": ["nominal", "v:left", "v:left_turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_turned": "isaac"}, "family": 7, "from_lineage": 9, "was": "first-time-dev", "offsets": {"dev": [4, 9], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T976` removed (was `{"conditions": ["nominal", "v:left", "v:left_across"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_across": "isaac"}, "family": 7, "from_lineage": 9, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T984` added: `{"conditions": ["nominal", "v:missorted", "v:crowded"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:missorted": "isaac", "v:crowded": "isaac"}, "family": 8, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T994` added: `{"conditions": ["v:moved", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:moved": "isaac", "v:taken": "isaac"}, "family": 9, "origin": "era2-direct", "authored_for": 11, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `lean_nights` added: `{"on_nights": [0, 1]}`
- `ledger_base_in_champion` added: `true`
- `night.resume_once` added: `{"min_last_wins": 5, "min_left_min": 30}`
- `night_counts` added: `{"champion_g0": 12, "candidate": 12, "null": 2}`
- `night_gate` added: `{"sigma_n": 0.021, "repeat_nights": "all", "min_baseline_nights": 12, "min_candidate_nights": 10, "drift_void": false, "from_gen": 1}`
- `night_slots` added: `{"per_box": 6}`
- `nights`: `2` → `12`
- `null_candidate` added: `{"from_gen": 1}`
- `seed_scheme.owned.dev`: +`0`, +`5`, −`6`, −`11`
- `seed_scheme.owned.guard`: +`4`, +`7`, −`0`, −`3`
- `seeds.dev_base`: `966006` → `967000`
- `seeds.guard_base`: `968000` → `968004`
- `shared_claims` added: `{"stale_s": 600}`
- `vla._doc`: `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."` → `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."`
- `vlm._doc`: `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."` → `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."`

The exam's own notes (`_doc`): Lineage-11 exam: D99 Era 2 step 3 (written by scripts/era2.py plan from lineage 10's exam). Families [0, 1, 3, 5, 6, 7, 8, 9]; P4a cut to 6 conditions; 4 graduated pick-and-place tasks kept (room- and verb-balanced, seed D99-era2-a1c5e7d2); 6 direct-known tasks; 15 first-time tasks (the Vault's draw is family-stratified, 1 held out per family). The lineage ends at gen 1's verdict (era2_step; final if promoted); lineage 12 seeds from its champion and its first shipped night library, adopted or not. A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion (D99 notes 6-7). D101 addendum 1: the dollar terms of its training keys sit at the top of their allowed ranges (era2.dollar_terms); only the time terms bind.

The Vault draws a fresh held-out set. **Seed:** lineage 10's seed harness (jane/ on main) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-11.json`, library `12bf541a` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-11.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 era 2 step 2: the lineage ends at gen 1's verdict (final if promoted)): lineage 10 gen 1 retained the champion -> lineage 10 ends at this verdict; lineage 11 seeds from lineage 10 champion g0-jane-harness-seed "seed" + its night-0 library `12bf541a74e513ee` (D99), adopted or not; from `/data/jane-hegemon/libs/rounds/lineage-10/g0-jane-harness-seed`). No budget (D101). (Generated from lineage 10's rule by the lineage driver at the lineage-10 boundary.)
<!-- /lineages.py -->

## Lineage 11: Era 2 step 2 (what this rule adds; D99, D103, D105, D107-D111)

1. **A new world, one mark.** Lab `ff45e74` (compliant finger pads, the arm's recorded actuator specs and torque ceilings, the re-squeeze fix; every lane server boots paused). The exam's `world_marker` `world-l10`: "new contact physics; lane servers boot paused: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)". **Pick-and-place is not comparable across this mark**; compare only within one exam digest. The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design. Known defect: the finger pads are over-damped, a held part sits up to 0.8 mm off-centre, and sideways push-in insertions stall more often than they should. Jane's camera feed is noisier and softer than the real camera's (the look layer and the real camera's feed are not in this lineage).
2. **Families [0, 1, 3, 5, 7].** A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion. This is a short step (D107 rule 2): D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 11; no lineage is held (D52, D107).
3. **No condition without a recorded win on this world (D111).** A condition enters only with a recorded win on the lineage's lab by a path open to a candidate. The cuts are exam entries (`era2.conditions_cut`), never task edits, and are applied again after the driver's graduation: T911 nominal, v:misaligned, v:tight; T916 v:occupied, v:tip; T972 v:blocked, v:facing; T973 v:blocked, v:facing; T974 v:blocked, v:facing. Withdrawn: T915 (D99 note 24 (rule 3 applied 08:02Z): the scripted teacher seated 0 of 12 plain cells on the lineage-10 world; withdrawn from the sealed set, the socket is not loosened); T974 (D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first).
4. **The champion is scored again every generation, and selection needs it (D105, exam `champion_repeat` {gate: true, from_gen: 1}).** See Selection below. The repeat also scores the guard (D109 rule 6, measurement only; exam `champion_repeat.guard`).
5. **Jane's library sees only the running cell's task (D108 rule 3, exam `library_view: "narrow"`)**, and every shipped night library is scanned before its scores are read (D108 rule 1). Until lineage 11, Jane's library could have read other tasks' work orders at run time; a scan of every shipped library found no such read.
6. **A lane box holds only the running cell's task package (D108 rule 7, exam `task_packages: "per_cell"`).**
7. **Every lane server boots paused (D109 rule 2, exam `lane_boot: "paused"`).** A marginal cell stops being a coin and becomes a fixed outcome for its seed. The noise does not vanish, it moves from the run to the seed, where the exam already draws it. So a lineage-10 score is not more "true" per cell; what improves is the comparison between two arms on the same cells, which then differs only where behaviour differs (D109 rule 5).
8. **The Veil scrub (D110):** `night.ship_style: "refuse"`, `veil.shift_times: "staggered"`; the night's runtime copy is rebuilt scrubbed at lineage 11's first night. Every report carries one line: how often Jane wrote that something was simulated, and about what (D110 ruling 7, scripts/simtalk.py).

**Noisy conditions** (diag/repeatability.md, lineages 7-8 same-library repeats; a flip rate is the share of cells seen both ways): in this exam P4a v1:pose_far (16.8 %), v1:nudge_boat (10.2 %), v2:camera_dropouts (12.1 %), T461 v:jam (17.5 %, if T461 keeps v:jam) and T461 nominal (9.0 %); Era 2 (jh-repeat, lineage 9's dev cells run twice, Nov 24 11:20Z): T914 13 % of repeat pairs (all its conditions). Rates measured on lineage 9's world with lineage 9's boot. Read single-cell outcomes there as noise; the paired statistic already accounts for it.

**Tolerance switch (D117, overseer Nov 24 16:14Z, amended 16:16Z; registered before any lineage-10 cell).** Worker jh-noise-paused simulates this gate under the measured paused-boot flip rates (`/data/jane-hegemon/diag/l10-noise-paused.md`). The deciding row is its high-contact scenario: measured tasks at their measured paused rate; every first-time task of insertion, articulated objects and tool use without a paused measurement at T937's measured paused flip rate; unmeasured known tasks of those families at the mean of the measured paused rates; pick-and-place and in-hand at 0; this exam as frozen, generations after 0 with the champion repeat, point estimates, at least 4000 simulated generations. If there a candidate identical to the champion is promoted more than 10 % of the time, or fails the first-time non-inferiority check more than 1 % of the time, this rule switches once, as a planned stop between generation 0 and generation 1's verdict, to D115 rule 2's tolerances (`first_time.power.sd` 0.431, `se_k` 0.0151, `se_k_heldout` 0.0178: tol_K 0.0387, tol_F 0.0751) and its regression allowance (3 lost cell-nights in 28). The boot stays paused and the repetitions stay four; tasks, seeds, the sealed draw and every cell stay as frozen; the change of the exam digest is recorded under D117. No lineage-10 score, delta or flip is an input: if the trigger is not met, the tolerances stay as frozen for the whole lineage. Generation 0's report says which way it went, with the deciding numbers and the low, mid and ceiling rows beside them. **Trigger met (D119, Hegemon Nov 24 17:12Z; upheld by the overseer 17:13Z): switched before the freeze.** In the deciding high-contact scenario an identical candidate failed the first-time check 1.55 % of the time (limit 1 %), so this exam carries D115 rule 2's tolerances from the freeze on (`first_time.power.sd` 0.431, `se_k` 0.0151, `se_k_heldout` 0.0178; regression allowance 3 in 28): no mid-lineage stop. The price: a real first-time loss of up to about 0.07 passes the check on dev; the sealed final is what catches it, so a lineage-10 promotion is provisional until the sealed final (D119 addendum). **D124 (Hegemon, Nov 24 20:11Z; before any lineage-10 cell):** T915, withdrawn (D99 note 24), was re-admitted by the boundary's ready-pool join and drawn into first-time dev; it left the exam after the Vault's draw. The sealed draw is unchanged; R stays 6 because the sealed cells were drawn with 6 seeds each (plan_power's rule alone would give 7). Lineage 9's final scored its held-out tasks, so they joined the known set instead of the sealed side this paragraph's figures assumed: the binding first-time numbers (R, SE_F, tol_F and the held-out tolerances) are those of the First-time section below, not the tol_F 0.0751 and the four repetitions above.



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
   unchanged. Lineage 11 owns offsets **+4..+9 (dev)** and **+4..+7 (guard)** of every cell's 20-seed block
   (`seed_scheme.owned`). A seed outside those offsets is refused at run time. Lineages 1 and 2 used +0..+3, and
   **lineage 11 takes +10..+15**.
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
| **after (lineage 11): 28 × 6 + 14 × 1** | **182 (+8 %)** | **0.0123** | **0.016** | **0.026** |

For an effect carried only by the 28 discriminating scenarios, multiply by 1.5: the 80 % MDE goes from 0.048 to 0.039
in those scenarios' units. Monte Carlo power at the analytic MDEs (100 simulations, 200 resamples) is 0.58 / 0.87
before and 0.52 / 0.79 after.

## The regression gate (exam `regression_gate: {max_lost_per_28: 3}`: D115 rule 2's allowance, D119; the cell-night counts below are lineage 3's)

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
is re-run. If no candidate was ever promoted, the champion is the seed and lineage 11 is not adopted.

## First-time tasks (D44; active because the exam has a `first_time` block)

Felipe's standing duty (Nov 18, 2026): Jane is also scored on how she does a task **the first time she ever sees
it**. This section amends "What is measured", the statistic, selection and adoption above; everything above that it
does not change stands.

1. **The split, drawn at the freeze.** 16 new tasks passed the five validation checks (learnability,
   not everyone-passes / everyone-fails, Veil and camera canary, seed check, MuJoCo parity where routed). The Vault drew
   **7 first-time-held-out** (max(2, round(0.4 n))) and **9 first-time-dev** tasks
   (T552, T562, T832, T850, T860, T861, T875, T883, T886) with a secret seed: `random.Random(seed).sample(sorted(TIDs), 7)`. The seed's sha256
   `889e4568567f2642…` is published; the seed itself is revealed at the final's release, so the draw can be checked. The
   held-out tasks' packages and cells are sealed in the Vault (first-time digest `53cc241e3d46ac02/5639b69a94e29543`), removed from the
   repo at the freeze and from every box bundle, and released only inside the final.
2. **Cold exposure.** Every first-time cell is a first exposure: first-time tasks never enter a day shift, a night, a
   rehearsal, the library, Jane's night workspace, the drafter's dossier (aggregate F only: no task, scenario or
   per-scenario number; the core refuses a dossier that names one) or a diagnostic the drafter sees. Validation runs
   live sealed under `/data/jane-hegemon/sealed/ft-validate/` and use only the offsets +16..+19, which never score.
3. **Cells.** First-time-dev: 46 scenarios (each task's `nominal` and challenge conditions × reg / hard)
   × **R = 2** L2-off cells = 92 per library, plus 92 L2-on cells (rep 0), on Isaac.
   Seeds are per (task, seed): 960000 + 20 × (condition index × 2 + profile index) + rep. First-time-held-out:
   36 sealed scenarios × 2 Vault seeds. Both nights' libraries score every cell (D27).
   First-time dev costs 184 of 390 (47%) of the known dev cells per library.
4. **K, F, O.** K = the known score: the dev L2-off objective pre-registered above (scenario mean, 28 × 6 + 14 × 1).
   F = the first-time score: the scenario mean of L2-off referee success over the first-time-dev scenarios. The
   selection objective is **O = ½ K + ½ F** (hegemon core `rule.parts`, `known` and `first_time`, weight ½ each).
5. **Selection** (every generation; the core's `compare` and `partsGate`, one code path for selection and final):
   paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 %; each part's delta comes from the
   same resamples as O's.
   - the lower bound of ΔO > 0;
   - **non-inferiority on both parts:** the lower bound of ΔK > −0.0621 and of ΔF > −0.115. Each
     tolerance is 2.56 × the planned SE of that part (a truly equal candidate passes non-inferiority 90 % of the time),
     fixed here as numbers: SE_K = 0.0243 (D115 rule 2's registered SE, D119), SE_F = sd / √(R × k_F) = 0.0449
     (sd 0.431: lineage 2's per-scenario paired sd plus the repeat noise, D115 rule 2, switched in before the freeze by D119), SE_O = 0.0255; the 80 %-power MDE
     of F is 0.0954 and of O 0.0542;
   - every secondary gate of criterion 4 and the regression gate on the **known** part, as above; on the
     **first-time** part, the L2-on success drop (≤ 0.05) and the LLM-calls gate (≤ 1.25 × + 0.5) too;
   - the guard stays on known tasks only (guard ≥ the gen-0 incumbent − 0.05).
6. **Adoption** (`final.json`): every criterion above, with these changes. `dev_gain` is the lower bound of ΔO > 0
   (champion's final dev vs the seed's gen-0 dev, both parts); `dev_parts`: both non-inferiority checks on dev;
   `heldout_score`: the champion's held-out O (½ known held-out + ½ first-time-held-out, each a scenario mean)
   ≥ the seed's; `heldout_parts`: the lower bound of the held-out ΔK > −0.0538 and of ΔF > −0.13
   (2.56 × SE_K,held-out 0.021 and SE_F,held-out 0.0508); the held-out secondary gates stay on the
   known part. The final releases the first-time-held-out tasks from the Vault (packages and cells) in the same pass
   as the known held-out: their one touch.
7. **The bar stays on K** (`--bar 0.95` on the known part). **F is a headline**: every generation's lineage.log
   line, STATUS, the dossier's aggregate, the `first-time` events and `lineages/FIRST-TIME.md` (target, not a gate:
   F ≥ 0.90 on first-time-held-out by lineage 11, about +0.10 per lineage).
8. **Graduation** at this lineage's end: the first-time-dev tasks, and the held-out ones scored at this lineage's
   final, join the next lineage's known set (train, dev, guard; fresh (task, seed) offsets). Held-out tasks never
   scored (no final) stay first-time and are carried into the next lineage's draw. The next lineage needs at least
   4 first-time tasks (a fresh batch, plus any carried), or the driver blocks at the boundary.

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
