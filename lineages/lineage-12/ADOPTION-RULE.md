# Lineage 12 adoption rule (Hegemon ↔ Jane)

Pre-registered 2026-11-30T02:28:34Z by Hegemon (the lineage driver, `scripts/lineages.py`), before gen 0 and before any number of lineage 12.
Exam digest `74b5f09007209159` (amended from `06ee191c19c7bb7f`, Amendment A1) (pack `jane`, domain `harness`; `pack/exams/lineage-12.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`
`frozenFiles`, including the router, the MuJoCo gate verdicts and the MuJoCo world code; digested by repo-relative
path, so it is the same in any checkout, D29). Held-out sets drawn and sealed by the Vault: digest `37b6cc69fc3b3a43/9c199f719f1f108d`
(12 opaque scenario tokens × 4 reps; ids and seeds are not written here). Repo commit
`8aa8c3b3`, hegemon core `78d374e`.

**Seed:** harness `g2-77aae20fee97cc56` "untyped-failures-change-something-first" (lineage 11's adopted champion) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-12.json`, library `243b26b7` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-12.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 era 2 step 3: the lineage ends at gen 1's verdict (final if promoted)): lineage 11 gen 2 promoted the champion -> lineage 11 ends at this verdict (the final runs: it promoted); lineage 12 seeds from lineage 11 champion g2-77aae20fee97cc56 "untyped-failures-change-something-first" + its night-0 library `243b26b7a8cc3d33` (D99), adopted or not; from `/data/jane-hegemon/libs/rounds/lineage-11/g2-77aae20fee97cc56`).

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (830a363+: `rule.weighting`, `exam.expected`) with the Jane pack's `gate`
(`pack/pack.ts` `janeGate` with the regression gate).

## What is measured

<!-- lineages.py: what changed -->
Lineage 12 runs lineage 11's instrument with these exam changes (`pack/exams/lineage-11.json` → `pack/exams/lineage-12.json`):

- `blowup_check` added: `"v2"`
- `deep_contact_audit` added: `"v2"`
- `episode_wall` added: `"480x64"`
- `era2.conditions_cut.T530` removed (was `{"v:jam": "D111: no recorded win on the lineage's world (ruled by Hegemon (rule stated before the data) (2026-11-25): scripted teacher 9/40 v:jam cells won (rule: >= 10 of 40) (it had a win: scripted teacher won the cell (the task's own routine; recorded as)"}`)
- `era2.conditions_cut.T883` added: `{"v:quarter": "D111: no recorded win on the lineage's world (D111-4 (lineage 12, overseer 11:55Z): no win on cd693aa by a candidate path: cd693aa valid cells: dev-off 0/2 won, dev-on 0/1 won (0 after a Jane call))"}`
- `era2.conditions_cut.T981` added: `{"v:crowded": "D111: no recorded win on the lineage's world (lineage 11 ruling stands (ff45e74): ruled by Hegemon (2026-11-25T00:58Z): the D83 reference wins it 8 of 8, so it measures nothing new; without it T981's reference mean is 7/16 = 0.44, under the 0.60 )"}`
- `era2.conditions_cut.T988` added: `{"v:occupied": "D111: no recorded win on the lineage's world (lineage 11 ruling stands (ff45e74): ruled by Hegemon (Nov 25 05:20Z; rule stated before the data: teacher under half = unfair): the scripted teacher wins 9/24 paused ff45e74 cells; cause on record (er)"}`
- `era2.conditions_cut.T994` removed (was `{"nominal": "D111: no recorded win on the lineage's world (ruled by Hegemon (Nov 25 05:20Z; rule stated before the data: teacher under half = unfair): the scripted teacher wins 10/24 paused ff45e74 cells, and it is the one HIGH flip scenario (4/24))"}`)
- `era2.held` removed (was `{"T549": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T558": {"lineage": 11, "why": "set aside by the first-time pick rule (D127 ruling 7): the rule picks T552, T557, T562 and the trim takes carried tasks newest first; not saturated, not a retention-reserve task (ruling 11); a pick-and-place first-time spare for lineage 12", "never_scored": true}, "T560": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T561": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T564": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T565": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T568": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T569": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T570": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T571": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T575": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T578": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T579": {"lineage": 11, "why": "not a pick (D127 ruling 7); stays unseen for lineage 12 (READY pick-and-place first-time task the draw takes once withdrawn tasks leave the pool; the picks are T552, T557, T562); not saturated, not a retention task", "never_scored": true}, "T919": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T934": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T955": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}, "T977": {"lineage": 11, "why": "lineage 10's sealed first-time task, never scored (no final); carried to lineage 12 as a never-scored first-time candidate (overseer, Nov 25; D127 pool line 11:30Z: nothing uncalibrated enters after it)", "never_scored": true}}`)
- `era2.lighting_missed` removed (was `{"7": ["rule C: family 7 has no bright or variable task (T874, T875)"]}`)
- `era2.put_back` added: `{"T978": "D127 r11: lineage 11's champion retention run fell 0.083 > 0.05 (era2/retention-l11/champion/REPORT.md)"}`
- `era2.reflex_only.T984` removed (was `"won by the library's reflex, no decision by Jane"`)
- `era2.reflex_only.T988` added: `"won by the library's reflex, no decision by Jane"`
- `era2.reserve.T557` added: `{"family": 0, "out_at": 12, "from_lineage": 11, "why": "D99 known cap 7 per family: rotated out at the 11 -> 12 boundary"}`
- `era2.reserve.T978` removed (was `{"family": 7, "out_at": 11, "why": "reserve: saturated (won 71/72 lineage-10 g0 dev cells); family 7 has new first-time task(s) READY in the plan (T874, T875): Hegemon 05:20Z ruling c", "retention": true}`)
- `era2.short_step` removed (was `{"why": "D99 note 25 (Hegemon, Nov 25 10:35Z, lineage 11's freeze): family 7 (in-hand) misses only the lighting gate's rule C (no bright or variable task): T872 and T873 count as their dim parents T972 and T973 (D127 ruling 5) and the authored first-time tasks T874 and T875 are in normal working light. The non-dim new tasks T874 and T875 go in, and T978 leaves by D127 ruling 6's condition. The miss is stated in every lineage-11 report.", "ready": true, "qualifying": [6, 8, 9], "new_families": [2, 4, 6, 8, 9], "min_families": 2, "held": {"2": ["below the minimum 1 + 2 (D99 notes 5, 26)"], "4": ["below the minimum 1 + 2 (D99 notes 5, 26)"]}, "lighting_override": ["7"]}`)
- `era2.withdrawn` removed (was `{"T501": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "T531": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "T533": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "T563": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 48/48 cells of every condition: no information; to the reserve", "T580": "lineage 9's sealed first-time task, scored at its final; in lineage 10's reserve (out_at 10); not first-time (Hegemon 10:52Z)", "T871": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T882": "re-issued as T883 (Hegemon 05:45Z: a READY lineage-11 task whose derived_from names it replaces it; one scene never twice in one exam)", "T891": "to the reserve, scored for retention (D127 ruling 11), by D127 ruling 6's principle (overseer + Hegemon 10:2xZ Nov 25): with v:turned cut (3 flips in 24 same-seed teacher pairs, diag/t517-lamp-room.md) T891 has nominal only, which the seed wins 4 of 4 with help off and which carries no decision; ruling 6 as written names known tasks on 72 cells of lineage 10's generation 0, T891 is a first-time multi-step task on 4 calibration cells", "T915": "D99 note 24 (withdrawn in lineage 10; still READY in the pool)", "T916": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 24/24 cells of every condition: no information; to the reserve", "T933": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T935": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T954": "saturated (won 72/72 lineage-10 g0 dev cells); family 5 has new first-time task(s) READY in the plan (T850, T851): Hegemon 05:20Z ruling c", "T956": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T958": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T966": "re-issued as T860 (Hegemon 05:45Z: a READY lineage-11 task whose derived_from names it replaces it; one scene never twice in one exam)", "T972": "D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T872 (the same package, its challenges restored on FlipOverL10)", "T973": "D111 ruling 5 + D127 (Hegemon 02:52Z route B): replaced by T873 (the same package, its challenges restored on FlipOverL10)", "T975": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T976": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve", "T978": "saturated (won 71/72 lineage-10 g0 dev cells); family 7 has new first-time task(s) READY in the plan (T874, T875): Hegemon 05:20Z ruling c", "T979": "saturated (Hegemon 05:20Z ruling b): lineage 10 g0 dev, help off, won 72/72 cells of every condition: no information; to the reserve"}`)
- `era2_step.n`: `3` → `4`
- `first_time.dev` removed (was `["T552", "T562", "T832", "T850", "T860", "T861", "T875", "T883", "T886"]`)
- `first_time.heldout_reps` removed (was `2`)
- `first_time.heldout_tokens_file` removed (was `"vault/digests/lineage-11.ft-tokens.json"`)
- `first_time.plan` removed (was `{"R": 2, "heldout_reps": 2, "k_f": 46, "k_f_heldout": 36, "sd": 0.431, "ft_dev_cells_per_library": 184, "known_dev_cells_per_library": 390, "cost_frac": 0.4718, "budget_frac": 0.5, "over_budget": false, "se_k": 0.0243, "se_f": 0.0449, "se_o": 0.0255, "tol_k": 0.0621, "tol_f": 0.115, "se_k_heldout": 0.021, "se_f_heldout": 0.0508, "tol_k_heldout": 0.0538, "tol_f_heldout": 0.13, "mde80_f": 0.0954, "mde80_o": 0.0542, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}`)
- `first_time.reps` removed (was `2`)
- `first_time.split_draw` removed (was `{"n": 16, "heldout": 7, "dev": 9, "seed_sha256": "889e4568567f2642f2e31b905c1a29b9f74585792aa03914bac355fe82067a25", "vault": "53cc241e3d46ac02/5639b69a94e29543", "method": "family-stratified (D99): every family present holds out 1 task(s) (carried sealed ones first), one random.Random(split_seed) over the families in ascending order; the seed is sealed, published at the final's release", "families": 7, "heldout_per_family": 1}`)
- `first_time.tasks.T552` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`)
- `first_time.tasks.T561` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "family": 0}`
- `first_time.tasks.T562` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`)
- `first_time.tasks.T570` added: `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}, "family": 0}`
- `first_time.tasks.T579` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "family": 0}`
- `first_time.tasks.T832` removed (was `{"conditions": ["nominal", "v:shut", "v:shut_blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:shut": "isaac", "v:shut_blocked": "isaac"}, "family": 3}`)
- `first_time.tasks.T850` removed (was `{"conditions": ["nominal", "v:reversed", "v:reversed_in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:reversed_in_front": "isaac"}, "family": 5}`)
- `first_time.tasks.T860` removed (was `{"conditions": ["nominal", "v:crosswise"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:crosswise": "isaac"}, "family": 6}`)
- `first_time.tasks.T861` removed (was `{"conditions": ["nominal", "v:turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac"}, "family": 6}`)
- `first_time.tasks.T875` removed (was `{"conditions": ["nominal", "v:face_down", "v:face_down_reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:face_down": "isaac", "v:face_down_reversed": "isaac"}, "family": 7}`)
- `first_time.tasks.T883` removed (was `{"conditions": ["nominal", "v:quarter", "v:quarter_right", "v:reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:quarter": "isaac", "v:quarter_right": "isaac", "v:reversed": "isaac"}, "family": 8}`)
- `first_time.tasks.T886` removed (was `{"conditions": ["nominal", "v:other_loan"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:other_loan": "isaac"}, "family": 8}`)
- `first_time.tasks.T919` added: `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`
- `first_time.tasks.T934` added: `{"conditions": ["nominal", "v:pinned", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:pinned": "isaac", "v:half": "isaac"}, "family": 3}`
- `first_time.tasks.T955` added: `{"conditions": ["nominal", "v:tool_moved", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:blocked": "isaac"}, "family": 5}`
- `first_time.tasks.T977` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`
- `first_time.tasks.T981` added: `{"conditions": ["nominal", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:taken": "isaac", "v:crowded": "isaac"}, "family": 8}`
- `first_time.tasks.T988` added: `{"conditions": ["nominal", "v:turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac", "v:occupied": "isaac"}, "family": 8}`
- `first_time_carry.since_lineage`: `11` → `12`
- `first_time_carry.tasks.T919` removed (was `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`)
- `first_time_carry.tasks.T934` removed (was `{"conditions": ["nominal", "v:pinned", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:pinned": "isaac", "v:half": "isaac"}, "family": 3}`)
- `first_time_carry.tasks.T955` removed (was `{"conditions": ["nominal", "v:tool_moved", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tool_moved": "isaac", "v:blocked": "isaac"}, "family": 5}`)
- `first_time_carry.tasks.T977` removed (was `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7}`)
- `first_time_carry.why`: `"D99: each family's first-time set is capped at its target at the 10 -> 11 boundary; these wait, unseen, for a later lineage"` → `"D99: each family's first-time set is capped at its target at the 11 -> 12 boundary; these wait, unseen, for a later lineage"`
- `gpu_kinds.salt`: `"lineage-11"` → `"lineage-12"`
- `graduated.tasks.T461.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T461.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T461.offsets.train`: +`10`, +`11`, −`8`, −`9`
- `graduated.tasks.T461.train_repair.v:jam/hard.0` added: `{"seed": 940884, "was": 940170, "status": "replaced", "why": ["pose screen: T461/v:jam/hard|940170 lays its box 4.9 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-3.7 mm): predicted dead)"], "draws": [{"seed": 940887, "offset": 7, "page": 6, "pose_dx_mm": -4.7, "ok": false}, {"seed": 940890, "offset": 10, "page": 6, "pose_dx_mm": -4.81, "ok": false}, {"seed": 940891, "offset": 11, "page": 6, "pose_dx_mm": -6.69, "ok": false}, {"seed": 940884, "offset": 4, "page": 6, "pose_dx_mm": -3.1, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}`
- `graduated.tasks.T461.train_repair.v:jam/hard.1.draws`: +`{"seed": 940881, "offset": 1, "page": 6, "pose_dx_mm": -2.93, "ok": true}`, −`{"seed": 940883, "offset": 3, "page": 6, "pose_dx_mm": -3.71, "ok": false}`, −`{"seed": 940882, "offset": 2, "page": 6, "pose_dx_mm": 2.24, "ok": true}`
- `graduated.tasks.T461.train_repair.v:jam/hard.1.seed`: `940882` → `940881`
- `graduated.tasks.T461.train_repair.v:jam/hard.1.was`: `940169` → `940171`
- `graduated.tasks.T461.train_repair.v:jam/hard.1.why`: +`"pose screen: T461/v:jam/hard|940171 lays its box 4.5 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-3.7 mm): predicted dead)"`, −`"pose screen: T461/v:jam/hard|940169 lays its box 3.5 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-2.2 mm): predicted dead)"`
- `graduated.tasks.T461.train_repair.v:jam/reg` added: `{"0": {"seed": 940863, "was": 940150, "status": "replaced", "why": ["pose screen: T461/v:jam/reg|940150 lays its box 5.8 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-3.7 mm): predicted dead)"], "draws": [{"seed": 940869, "offset": 9, "page": 6, "pose_dx_mm": -6.03, "ok": false}, {"seed": 940863, "offset": 3, "page": 6, "pose_dx_mm": -0.81, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}`
- `graduated.tasks.T535.offsets.dev`: +`12`, +`14`, −`6`, −`11`
- `graduated.tasks.T535.offsets.guard`: +`0`, +`3`, −`12`, −`15`
- `graduated.tasks.T535.offsets.train`: +`8`, +`9`, −`6`, −`7`
- `graduated.tasks.T535.pages.guard` added: `1`
- `graduated.tasks.T552` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T562` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T567.offsets.dev`: +`12`, +`14`, −`6`, −`11`
- `graduated.tasks.T567.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T567.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T576.offsets.dev`: +`0`, +`2`, −`10`, −`15`
- `graduated.tasks.T576.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T576.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T576.pages` added: `{"dev": 1}`
- `graduated.tasks.T831.offsets.dev`: +`12`, +`14`, −`6`, −`11`
- `graduated.tasks.T831.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T831.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T832` added: `{"conditions": ["nominal", "v:shut", "v:shut_blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:shut": "isaac", "v:shut_blocked": "isaac"}, "family": 3, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T833` added: `{"conditions": ["nominal", "v:caught"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:caught": "isaac"}, "family": 3, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T850` added: `{"conditions": ["nominal", "v:reversed", "v:reversed_in_front"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:reversed_in_front": "isaac"}, "family": 5, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T851` added: `{"conditions": ["nominal", "v:turned", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac", "v:quarter": "isaac"}, "family": 5, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T860` added: `{"conditions": ["nominal", "v:crosswise"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:crosswise": "isaac"}, "family": 6, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T861` added: `{"conditions": ["nominal", "v:turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:turned": "isaac"}, "family": 6, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T872.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T872.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T872.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T873.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T873.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T873.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T874` added: `{"conditions": ["nominal", "v:upright", "v:upright_red_down"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:upright": "isaac", "v:upright_red_down": "isaac"}, "family": 7, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T875` added: `{"conditions": ["nominal", "v:face_down", "v:face_down_reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:face_down": "isaac", "v:face_down_reversed": "isaac"}, "family": 7, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T880` added: `{"conditions": ["nominal", "v:reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac"}, "family": 8, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T881.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T881.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T881.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T883` added: `{"conditions": ["nominal", "v:quarter_right", "v:reversed"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:quarter": "isaac", "v:quarter_right": "isaac", "v:reversed": "isaac"}, "family": 8, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T886` added: `{"conditions": ["nominal", "v:other_loan"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:other_loan": "isaac"}, "family": 8, "from_lineage": 11, "was": "first-time-dev", "offsets": {"dev": [2, 4], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T914.offsets.dev`: +`0`, +`2`, −`10`, −`15`
- `graduated.tasks.T914.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T914.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T914.pages` added: `{"dev": 1}`
- `graduated.tasks.T914.train_repair` removed (was `{"v:reversed/hard": {"0": {"seed": 940882, "was": 940162, "status": "replaced", "why": ["dead in lineage 10's train block: T914/v:reversed/hard|940160 9/9 valid episodes release_unreachable, 6 libraries (lineages 9-10)"], "draws": [{"seed": 940882, "offset": 2, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}, "1": {"seed": 940887, "was": 940163, "status": "replaced", "why": ["dead in lineage 10's train block: T914/v:reversed/hard|940161 11/11 valid episodes release_unreachable, 8 libraries (lineages 9-10)"], "draws": [{"seed": 940887, "offset": 7, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`)
- `graduated.tasks.T917.offsets.dev`: +`12`, +`14`, −`6`, −`11`
- `graduated.tasks.T917.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T917.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T917.train_repair.v:misaligned/reg.0` removed (was `{"seed": 940862, "was": 940142, "status": "replaced", "why": ["dead in lineage 10's train block: T917/v:misaligned/reg|940140 9/9 valid episodes release_unreachable, 6 libraries (lineages 9-10)"], "draws": [{"seed": 940862, "offset": 2, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}`)
- `graduated.tasks.T917.train_repair.v:misaligned/reg.1` added: `{"seed": 940870, "was": 940145, "status": "replaced", "why": ["dead in lineage 11's train block: T917/v:misaligned/reg|940143 39/39 valid episodes release_unreachable, 34 libraries (lineages 10-11)"], "draws": [{"seed": 940870, "offset": 10, "page": 6, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}`
- `graduated.tasks.T932.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T932.offsets.guard`: +`12`, +`15`, −`8`, −`11`
- `graduated.tasks.T932.offsets.train`: +`6`, +`7`, −`4`, −`5`
- `graduated.tasks.T937.offsets.dev`: +`0`, +`2`, −`10`, −`15`
- `graduated.tasks.T937.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T937.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T937.pages` added: `{"dev": 1}`
- `graduated.tasks.T953.offsets.dev`: +`12`, +`14`, −`6`, −`11`
- `graduated.tasks.T953.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T953.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T961` added: `{"conditions": ["nominal", "v:edge", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:edge": "isaac", "v:blocked": "isaac"}, "family": 6, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T965.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T965.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T965.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T978` added: `{"conditions": ["nominal", "v:facing", "v:facing_left"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:facing_left": "isaac"}, "family": 7, "from_lineage": 10, "was": "put-back", "offsets": {"dev": [6, 8], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T984.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T984.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T984.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T994.offsets.dev`: +`6`, +`8`, −`0`, −`5`
- `graduated.tasks.T994.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T994.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T998` added: `{"conditions": ["nominal", "v:jam", "v:missing"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:missing": "isaac"}, "family": 9, "from_lineage": 11, "was": "first-time-held-out", "offsets": {"dev": [0, 2], "guard": [0, 3], "train": [0, 1]}}`
- `invalid_task_gate` added: `{"max_frac": 0.05}`
- `lab_commit`: `"ff45e74"` → `"83bd936"`
- `night.clock_lines` added: `true`
- `night.resume_once.min_last_wins`: `5` → `7`
- `night_counts.candidate`: `12` → `14`
- `night_counts.champion_g0`: `12` → `14`
- `night_gate.min_baseline_nights`: `12` → `14`
- `night_gate.min_candidate_nights`: `10` → `12`
- `night_gate.sigma_n`: `0.021` → `0.023`
- `nights`: `12` → `14`
- `required_candidate` added: `{"gen": 1, "dir": "research/L12/candidate", "sha256": "39931767f69eee4fad0ebec3197ed993081a47994c28ca7066d3a557a2a9bece", "insert": "INSERT.md"}`
- `seed_scheme.owned.dev`: +`6`, +`11`, −`0`, −`5`
- `seed_scheme.owned.guard`: +`8`, +`11`, −`4`, −`7`
- `seeds.dev_base`: `967000` → `967006`
- `seeds.guard_base`: `968004` → `968008`
- `tasks_kit.colour` added: `"linear"`
- `touch_record` added: `true`
- `vla._doc`: `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."` → `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 50.0 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."`
- `vlm._doc`: `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."` → `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 60.0 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."`
- `world_marker.detail`: `"compliant finger pads, the re-squeeze fix, the arm's recorded torque ceilings, and every lane server booted paused so each run of a cell starts from the same state (lab ff45e74 = 0c2757a + the D109 boot flag). Pick-and-place is not comparable across this marker. The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design."` → `"Lab world-l12-guarded 83bd936 (= world-l12-named cd693aa (559f33f + ftfix ff1d113 + p4fix 51fd9bf + peak 82873e5 + flagrule 5bf591f) + a read-out-only wrist guard, physics bit-identical): PhysX at 480 Hz (2 steps per 1/240 s tick) with 64 position iterations scene-wide, 128 on the 11 furnace-bench lab stages (P4a / P4b / P4c / P5); the wrist F/T reads the Newton force on the hand, the gripper effort and arm torque read the motor law (the real driver's reading; peak-torque ratios and thermal states are not comparable with earlier numbers); J4-J6 and the gripper are capped at the DM-J4310 motor peak 7 N m (400.1 N on finger_joint1), J1-J3 28 N m; the kit's colours are decoded sRGB -> linear; lane servers still boot paused (lineage 11's compliant pads, recorded actuators and re-squeeze fix kept). Every number of lineage 12 is measured in this world."`
- `world_marker.id`: `"world-l10"` → `"world-l12"`
- `world_marker.label`: `"new contact physics; lane servers boot paused: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)"` → `"480 Hz x 64 lab-wide, true read-outs, motor-peak ceilings, kit colours decoded: not comparable with lineage 11's numbers"`
- `world_marker.refs`: +`"D134"`, +`"l12-world/L12-NOTES.md"`
- `world_marker.values.kit_colour` added: `"linear"`
- `world_marker.values.physics_hz` added: `480`
- `world_marker.values.position_iterations` added: `64`

The exam's own notes (`_doc`): Lineage-12 exam: D99 Era 2 step 4 (written by scripts/era2.py plan from lineage 11's exam). Families [0, 1, 3, 5, 6, 7, 8, 9]; P4a cut to 6 conditions; 6 graduated pick-and-place tasks kept (room- and verb-balanced, seed D99-era2-a1c5e7d2); 0 direct-known tasks; 5 first-time tasks (the Vault's draw is family-stratified, 1 held out per family). The lineage ends at gen 1's verdict (era2_step; final if promoted); lineage 13 seeds from its champion and its first shipped night library, adopted or not. A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion (D99 notes 6-7). D101 addendum 1: the dollar terms of its training keys sit at the top of their allowed ranges (era2.dollar_terms); only the time terms bind. D127 ruling 11: T978 put back from lineage 11's retention reserve into the known set, on top of the family's target (era2.put_back). Lineage 12 world (lab 83bd936 = cd693aa + the wrist guard, world_marker world-l12): P4a's strict / station metric stays in the secondary gate but is inert while it reads false in both arms (as on every L12 tree); the reports print it beside the no-robot baseline (dish 0.565 / boat 0.452 mm) (D134). P4a canary C11 takes a new baseline on cd693aa; canary C9 (T984) is re-referenced on main's 32-gon tube. The lanes leave LAB_WRIST_FT, LAB_GRIP_EFFORT and LAB_ARM_TAU unset (the true read-outs). The lanes leave LAB_WRIST_GUARD unset (default on): Jane's wrist F/T falls back to the motor-law estimate when the two disagree beyond the pre-registered tolerance (l12-world/wristguard-tolerance.md sha256 8965c45a782d3f06); its checked / unchecked / fired counts per arm per night are in the night reports (stage/wristguard.py). The validity rules are frozen with their keys (pack.ts validityFiles: stage/blowupcheck.py and tasks/kit/propwatch.py with blowup_check; stage/deepflag.py and stage/deepcontact.py with deep_contact_audit v2). Night-1 report-only items: amendment B's validation, A-only flags, catch-up and still-freeze counts, and the max commanded gripper torque per episode (> 3 / > 7 N m). One day per arm in lineage 12 (D134, overriding D130 ruling 7 for this lineage only: no k-day code or model exists yet); the reports give the day contrast; k-day arms are built for lineage 13. Night count 14 / 16 with sigma_N 0.023 (D134: lineage 11's weak nights judged per arm, the D133-voided g1 arm left out); the stated shortfall: the first-time dev set is 3 tasks / 16 scenarios.

The Vault draws a fresh held-out set. **Seed:** harness `g2-77aae20fee97cc56` "untyped-failures-change-something-first" (lineage 11's adopted champion) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-12.json`, library `243b26b7` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-12.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 era 2 step 3: the lineage ends at gen 1's verdict (final if promoted)): lineage 11 gen 2 promoted the champion -> lineage 11 ends at this verdict (the final runs: it promoted); lineage 12 seeds from lineage 11 champion g2-77aae20fee97cc56 "untyped-failures-change-something-first" + its night-0 library `243b26b7a8cc3d33` (D99), adopted or not; from `/data/jane-hegemon/libs/rounds/lineage-11/g2-77aae20fee97cc56`). No budget (D101). (Generated from lineage 11's rule by the lineage driver at the lineage-11 boundary.)
<!-- /lineages.py -->

## Lineage 12: Era 2 step 2 (what this rule adds; D99, D103, D105, D107-D111)

1. **A new world, one mark.** Lab `ff45e74` (compliant finger pads, the arm's recorded actuator specs and torque ceilings, the re-squeeze fix; every lane server boots paused). The exam's `world_marker` `world-l10`: "new contact physics; lane servers boot paused: pick-and-place about 0.04 to 0.07 easier (81 against 77 and 72 of 96)". **Pick-and-place is not comparable across this mark**; compare only within one exam digest. The gain comes from removing a simulator artefact (the rigid pads' force chatter), so the new world is more faithful, not easier by design. Known defect: the finger pads are over-damped, a held part sits up to 0.8 mm off-centre, and sideways push-in insertions stall more often than they should. Jane's camera feed is noisier and softer than the real camera's (the look layer and the real camera's feed are not in this lineage).
2. **Families [0, 1, 3, 5, 7].** A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion. This is a short step (D107 rule 2): D107 rule 2: one new family qualified at the cut-off; wiping, lab handling and multi-step are each one task short and wait for lineage 12; no lineage is held (D52, D107).
3. **No condition without a recorded win on this world (D111).** A condition enters only with a recorded win on the lineage's lab by a path open to a candidate. The cuts are exam entries (`era2.conditions_cut`), never task edits, and are applied again after the driver's graduation: T911 nominal, v:misaligned, v:tight; T916 v:occupied, v:tip; T972 v:blocked, v:facing; T973 v:blocked, v:facing; T974 v:blocked, v:facing. Withdrawn: T915 (D99 note 24 (rule 3 applied 08:02Z): the scripted teacher seated 0 of 12 plain cells on the lineage-10 world; withdrawn from the sealed set, the socket is not loosened); T974 (D99 notes 9+25, Hegemon's dim ruling (Nov 24 11:58Z): family 7 over half dim counting its sealed carried tasks; a carried public dim task with no challenge condition left (D111), highest id first).
4. **The champion is scored again every generation, and selection needs it (D105, exam `champion_repeat` {gate: true, from_gen: 1}).** See Selection below. The repeat also scores the guard (D109 rule 6, measurement only; exam `champion_repeat.guard`).
5. **Jane's library sees only the running cell's task (D108 rule 3, exam `library_view: "narrow"`)**, and every shipped night library is scanned before its scores are read (D108 rule 1). Until lineage 12, Jane's library could have read other tasks' work orders at run time; a scan of every shipped library found no such read.
6. **A lane box holds only the running cell's task package (D108 rule 7, exam `task_packages: "per_cell"`).**
7. **Every lane server boots paused (D109 rule 2, exam `lane_boot: "paused"`).** A marginal cell stops being a coin and becomes a fixed outcome for its seed. The noise does not vanish, it moves from the run to the seed, where the exam already draws it. So a lineage-10 score is not more "true" per cell; what improves is the comparison between two arms on the same cells, which then differs only where behaviour differs (D109 rule 5).
8. **The Veil scrub (D110):** `night.ship_style: "refuse"`, `veil.shift_times: "staggered"`; the night's runtime copy is rebuilt scrubbed at lineage 12's first night. Every report carries one line: how often Jane wrote that something was simulated, and about what (D110 ruling 7, scripts/simtalk.py).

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
   unchanged. Lineage 12 owns offsets **+4..+9 (dev)** and **+4..+7 (guard)** of every cell's 20-seed block
   (`seed_scheme.owned`). A seed outside those offsets is refused at run time. Lineages 1 and 2 used +0..+3, and
   **lineage 12 takes +10..+15**.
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
| **after (lineage 12): 28 × 6 + 14 × 1** | **182 (+8 %)** | **0.0123** | **0.016** | **0.026** |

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
is re-run. If no candidate was ever promoted, the champion is the seed and lineage 12 is not adopted.

## First-time tasks (D44; active because the exam has a `first_time` block)

Felipe's standing duty (Nov 18, 2026): Jane is also scored on how she does a task **the first time she ever sees
it**. This section amends "What is measured", the statistic, selection and adoption above; everything above that it
does not change stands.

1. **The split, drawn at the freeze.** 9 new tasks passed the five validation checks (learnability,
   not everyone-passes / everyone-fails, Veil and camera canary, seed check, MuJoCo parity where routed). The Vault drew
   **6 first-time-held-out** (max(2, round(0.4 n))) and **3 first-time-dev** tasks
   (T570, T579, T988) with a secret seed: `random.Random(seed).sample(sorted(TIDs), 6)`. The seed's sha256
   `ffcd51e5d002d809…` is published; the seed itself is revealed at the final's release, so the draw can be checked. The
   held-out tasks' packages and cells are sealed in the Vault (first-time digest `ad67f8bbea364843/9624a5e52e44ad3d`), removed from the
   repo at the freeze and from every box bundle, and released only inside the final.
2. **Cold exposure.** Every first-time cell is a first exposure: first-time tasks never enter a day shift, a night, a
   rehearsal, the library, Jane's night workspace, the drafter's dossier (aggregate F only: no task, scenario or
   per-scenario number; the core refuses a dossier that names one) or a diagnostic the drafter sees. Validation runs
   live sealed under `/data/jane-hegemon/sealed/ft-validate/` and use only the offsets +16..+19, which never score.
3. **Cells.** First-time-dev: 14 scenarios (each task's `nominal` and challenge conditions × reg / hard)
   × **R = 6** L2-off cells = 84 per library, plus 28 L2-on cells (rep 0), on Isaac.
   Seeds are per (task, seed): 960000 + 20 × (condition index × 2 + profile index) + rep. First-time-held-out:
   32 sealed scenarios × 6 Vault seeds. Both nights' libraries score every cell (D27).
   First-time dev costs 112 of 718 (16%) of the known dev cells per library.
4. **K, F, O.** K = the known score: the dev L2-off objective pre-registered above (scenario mean, 28 × 6 + 14 × 1).
   F = the first-time score: the scenario mean of L2-off referee success over the first-time-dev scenarios. The
   selection objective is **O = ½ K + ½ F** (hegemon core `rule.parts`, `known` and `first_time`, weight ½ each).
5. **Selection** (every generation; the core's `compare` and `partsGate`, one code path for selection and final):
   paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 %; each part's delta comes from the
   same resamples as O's.
   - the lower bound of ΔO > 0;
   - **non-inferiority on both parts:** the lower bound of ΔK > −0.0466 and of ΔF > −0.1204. Each
     tolerance is 2.56 × the planned SE of that part (a truly equal candidate passes non-inferiority 90 % of the time),
     fixed here as numbers: SE_K = 0.0182 (D115 rule 2's registered SE, D119), SE_F = sd / √(R × k_F) = 0.047
     (sd 0.431: lineage 2's per-scenario paired sd plus the repeat noise, D115 rule 2, switched in before the freeze by D119), SE_O = 0.0252; the 80 %-power MDE
     of F is 0.0998 and of O 0.0535;
   - every secondary gate of criterion 4 and the regression gate on the **known** part, as above; on the
     **first-time** part, the L2-on success drop (≤ 0.05) and the LLM-calls gate (≤ 1.25 × + 0.5) too;
   - the guard stays on known tasks only (guard ≥ the gen-0 incumbent − 0.05).
6. **Adoption** (`final.json`): every criterion above, with these changes. `dev_gain` is the lower bound of ΔO > 0
   (champion's final dev vs the seed's gen-0 dev, both parts); `dev_parts`: both non-inferiority checks on dev;
   `heldout_score`: the champion's held-out O (½ known held-out + ½ first-time-held-out, each a scenario mean)
   ≥ the seed's; `heldout_parts`: the lower bound of the held-out ΔK > −0.0403 and of ΔF > −0.0796
   (2.56 × SE_K,held-out 0.0158 and SE_F,held-out 0.0311); the held-out secondary gates stay on the
   known part. The final releases the first-time-held-out tasks from the Vault (packages and cells) in the same pass
   as the known held-out: their one touch.
7. **The bar stays on K** (`--bar 0.95` on the known part). **F is a headline**: every generation's lineage.log
   line, STATUS, the dossier's aggregate, the `first-time` events and `lineages/FIRST-TIME.md` (target, not a gate:
   F ≥ 0.90 on first-time-held-out by lineage 12, about +0.10 per lineage).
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

## Amendment A1: SPEED ORDER scoring volume (registered 2026-12-01T06:34Z, during generation 0, before state.json)

Felipe's order via the overseer (l12-world/exam.md, "SPEED ORDER", Dec 1 05:29Z; overseer ruling 05:50Z): scoring
VOLUME only. Gates, tolerances, night counts, seed values, the sealed final and the 3 GB night cap are unchanged.
- **Kept list (uniform, no result used):** `kept-U22.json` sha256 `45e2afba7f39ce8f3059acf54e8b28d490671317c03c67f950bf7a724fadbec2`: every known dev scenario keeps its
  lowest-numbered seeds, every guard scenario likewise; regression and first-time dev cells untouched; every scenario
  stays in the scenario-mean objective. Expected cells per library: dev 443 (was 620 ), guard 182 (was 364 ).
  The same list for every library and arm for the rest of the lineage (gen 0 and every later generation).
- **R1:** within a generation each distinct (library bytes + harness files + world) is scored once per cell; every
  night with that key takes those rows (rounds/<cand>/scoring-plan/<arm>.json records scored / cached-from / excluded).
  Gen 0: night 2 scores 243b26b7 for nights 2, 5, 6, 7, 10, 12, 13 (night 0 stays D95-voided; with a uniform list its
  already-finished cells of 243b26b7 are valid rows).
- **Uniform exclusion:** a row of a cell outside the list is in no score and no gate.
- **R4 and R5 are not applied.**
- Plan: `RUN/scoring-plan.json` sha256 `00b20da3c7e7cff796e0a0035e28a600903ec414b580eae6f3ac2003a119fb8c` (stage/scoringplan.py); the plan and the list are frozen files of the
  digest. **Exam digest `06ee191c19c7bb7f` -> `74b5f09007209159`** (generation 0 had not frozen its digest; the whole lineage is scored
  under `74b5f09007209159`).
