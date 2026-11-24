# Lineage 9 adoption rule (Hegemon ↔ Jane)

Pre-registered 2026-11-24T06:51:08Z by Hegemon (the lineage driver, `scripts/lineages.py`), before gen 0 and before any number of lineage 9.
Exam digest `acde8da4dc8fe2ab` (pack `jane`, domain `harness`; `pack/exams/lineage-9.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`
`frozenFiles`, including the router, the MuJoCo gate verdicts and the MuJoCo world code; digested by repo-relative
path, so it is the same in any checkout, D29). Held-out sets drawn and sealed by the Vault: digest `cbf18dbe68ea56cf/f21f827c3a709992`
(12 opaque scenario tokens × 4 reps; ids and seeds are not written here). Repo commit
`e0410ac`, hegemon core `4c960f8`.

**Seed:** lineage 8's seed harness (jane/ on main) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-9.json`, library `4e311201` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-9.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 step 1 (Era 2): lineage 8 ends at generation 1's verdict, the first generation verdict after the step-1 exam is ready (Era-2 tasks READY, Era-2 pack shipped, smoke green), promoted or not. Retained: no final (the held-out stays sealed), not adopted. Promoted: the unit stops (gen 2's draft is void), lineage 8's FINAL runs, adopted exactly as the final's normal test says. Either way lineage 9 seeds from lineage 8's champion: its harness and the library of its round's first night that shipped a new library (else the round's input library), adopted or not (scripts/lineages.py end_rule -> end_rule_retained; proved by scripts/tests/test_end_rule_l8.py). Written by Hegemon before gen 1's record.json exists.): lineage 8 gen 1 retained the champion -> lineage 8 ends at this verdict; lineage 9 seeds from lineage 8 champion g0-jane-harness-seed "seed" + its round's inpu; touch wire grafted onto `21ad94f6` (jltouch touch-21ad94f6-ae999b2da2b6, reused, code gate passed; box identity 10750/10750 answers identical on jh-jh-era2-jl-touch-1); from `/data/jane-hegemon/libs/jl-touch-21ad94f6`).

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (830a363+: `rule.weighting`, `exam.expected`) with the Jane pack's `gate`
(`pack/pack.ts` `janeGate` with the regression gate).

## What is measured

<!-- lineages.py: what changed -->
Lineage 9 runs lineage 8's instrument with these exam changes (`pack/exams/lineage-8.json` → `pack/exams/lineage-9.json`):

- `conditions`: −`"v1:nudge_ball"`, −`"v1:distractors_near"`, −`"v1:light_change"`, −`"v1:camera_noise"`, −`"v1:camera_dropout"`, −`"v1:friction_low"`, −`"v1:cart_offset"`, −`"v1:obstacle_mid_reach"`, −`"v2:cart_parked_badly"`, −`"v2:hand_block_path"`, −`"v2:hand_steal_relocate"`, −`"v2:light_flicker"`, −`"v2:pose_far"`, −`"v2:stall_long"`, −`"v2:stall_short"`
- `dev_reps.regression.scenarios`: −`"P4a/v1:distractors_near/reg"`, −`"P4a/v1:light_change/hard"`, −`"P4a/v1:camera_dropout/hard"`, −`"P4a/v1:friction_low/reg"`, −`"P4a/v1:friction_low/hard"`, −`"P4a/v2:cart_parked_badly/hard"`, −`"P4a/v2:light_flicker/hard"`, −`"P4a/v2:stall_short/reg"`, −`"P4a/v2:stall_short/hard"`
- `era` added: `2`
- `era2` added: `{"known_cap": 7, "ft_split": {"dev": 2, "heldout": 1}, "targets": {"0": {"known": 7, "first_time": 3}, "1": {"known": 3, "first_time": 3}, "3": {"known": 3, "first_time": 3}, "7": {"known": 3, "first_time": 3}}, "reserve": {"T302": {"family": 0, "out_at": 9, "from_lineage": 3, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T303": {"family": 0, "out_at": 9, "from_lineage": 4, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T308": {"family": 0, "out_at": 9, "from_lineage": 5, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T419": {"family": 0, "out_at": 9, "from_lineage": 4, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T429": {"family": 0, "out_at": 9, "from_lineage": 5, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T430": {"family": 0, "out_at": 9, "from_lineage": 4, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T444": {"family": 0, "out_at": 9, "from_lineage": 4, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T456": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T457": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T458": {"family": 0, "out_at": 9, "from_lineage": 5, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T459": {"family": 0, "out_at": 9, "from_lineage": 5, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T462": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T463": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T464": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T469": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T474": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T475": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T478": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T482": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T483": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T490": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T491": {"family": 0, "out_at": 9, "from_lineage": 6, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T498": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T502": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T503": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T504": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T506": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T507": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T509": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T510": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T511": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T514": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T515": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T517": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T519": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T522": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T523": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T525": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T526": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T532": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T536": {"family": 0, "out_at": 9, "from_lineage": 7, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T537": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T540": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T544": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T545": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T553": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}, "T559": {"family": 0, "out_at": 9, "from_lineage": 8, "why": "D99 step 1: the pick-and-place retirement (P4a + 6 graduated kept)"}}, "dollar_terms": {"_doc": "D101 addendum 1: only the time term binds: each key's dollar term is at the top of its validator's allowed range; its time terms are lineage m's.", "night.gpu_train.max_usd_per_night": {"from": 2.5, "to": 50.0, "bound": [0.0, 50.0], "time": {"max_min": 60, "max_job_min": 30}, "_doc": "D101 addendum 1: only the time term binds"}, "night.vlm_refresh.max_usd": {"from": 0.75, "to": 5.0, "bound": [0.05, 5.0], "time": {"max_min": 10}, "_doc": "D101 addendum 1: only the time term binds"}, "vla.train.max_usd_per_candidate": {"from": 15, "to": 50.0, "bound": [0.5, 50.0], "time": {"max_gpu_min": 120}, "_doc": "D101 addendum 1: only the time term binds"}, "vlm.train.max_usd_per_candidate": {"from": 6, "to": 60.0, "bound": [0.5, 60.0], "time": {"max_minutes": 90}, "_doc": "D101 addendum 1: only the time term binds"}}}`
- `era2_step` added: `{"n": 1, "end_after_gen": 1}`
- `families` added: `[0, 1, 3, 7]`
- `first_time.dev` removed (was `["T506", "T507", "T510", "T522", "T531", "T537", "T538", "T540", "T544", "T545", "T553", "T559"]`)
- `first_time.heldout_reps` removed (was `7`)
- `first_time.heldout_tokens_file` removed (was `"vault/digests/lineage-8.ft-tokens.json"`)
- `first_time.plan` removed (was `{"R": 7, "heldout_reps": 7, "k_f": 58, "k_f_heldout": 34, "sd": 0.215, "ft_dev_cells_per_library": 522, "known_dev_cells_per_library": 1442, "cost_frac": 0.362, "budget_frac": 0.4, "over_budget": false, "se_k": 0.0058, "se_f": 0.0107, "se_o": 0.0061, "tol_k": 0.0148, "tol_f": 0.0273, "se_k_heldout": 0.0071, "se_f_heldout": 0.0139, "tol_k_heldout": 0.0181, "tol_f_heldout": 0.0357, "mde80_f": 0.0227, "mde80_o": 0.0129, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}`)
- `first_time.reps` removed (was `7`)
- `first_time.split_draw` removed (was `{"n": 20, "heldout": 8, "dev": 12, "seed_sha256": "1bc007a923e6a282d38b2f70f90c9ca2224b383db56c62008c91475eabd99b9c", "vault": "10d867b3a509a853/e96377fb9b7a8b9b", "method": "random.Random(split_seed).sample(sorted(validated TIDs), heldout); the seed is sealed, published at the final's release"}`)
- `first_time.tasks.T506` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T507` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T510` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`)
- `first_time.tasks.T522` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T531` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T533` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "family": 0}`
- `first_time.tasks.T537` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`)
- `first_time.tasks.T538` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`)
- `first_time.tasks.T540` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T544` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`)
- `first_time.tasks.T545` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T553` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`)
- `first_time.tasks.T559` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}`)
- `first_time.tasks.T576` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "family": 0}`
- `first_time.tasks.T580` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "family": 0}`
- `first_time.tasks.T914` added: `{"conditions": ["nominal", "v:reversed", "v:quarter"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:reversed": "isaac", "v:quarter": "isaac"}, "family": 1}`
- `first_time.tasks.T915` added: `{"conditions": ["nominal", "v:short", "v:stub"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:short": "isaac", "v:stub": "isaac"}, "family": 1}`
- `first_time.tasks.T916` added: `{"conditions": ["nominal", "v:occupied", "v:tip"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac", "v:tip": "isaac"}, "family": 1}`
- `first_time.tasks.T935` added: `{"conditions": ["nominal", "v:bolted", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:bolted": "isaac", "v:half": "isaac"}, "family": 3}`
- `first_time.tasks.T937` added: `{"conditions": ["nominal", "v:bolted", "v:half"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:bolted": "isaac", "v:half": "isaac"}, "family": 3}`
- `first_time.tasks.T975` added: `{"conditions": ["nominal", "v:left", "v:left_turned"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_turned": "isaac"}, "family": 7}`
- `first_time.tasks.T976` added: `{"conditions": ["nominal", "v:left", "v:left_across"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:left": "isaac", "v:left_across": "isaac"}, "family": 7}`
- `first_time_carry` added: `{"tasks": {"T520": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T521": {"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}, "T530": {"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}}, "T541": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T543": {"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}, "T556": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}, "T557": {"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}, "T558": {"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}}}, "since_lineage": 9, "why": "D99: each family's first-time set is capped at its target at the 8 -> 9 boundary; these wait, unseen, for a later lineage"}`
- `graduated.tasks.T302` removed (was `{"conditions": ["nominal", "v:offset", "v:full"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:offset": "isaac", "v:full": "isaac"}, "from_lineage": 3, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [8, 9]}, "pages": {"dev": 2, "guard": 1}}`)
- `graduated.tasks.T303` removed (was `{"conditions": ["nominal", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:taken": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [0, 5], "guard": [12, 15], "train": [6, 7]}, "pages": {"dev": 2}}`)
- `graduated.tasks.T306.family` added: `0`
- `graduated.tasks.T306.offsets.dev`: +`0`, +`5`, −`6`, −`11`
- `graduated.tasks.T306.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T306.offsets.train`: +`10`, +`11`, −`8`, −`9`
- `graduated.tasks.T306.pages.dev`: `2` → `3`
- `graduated.tasks.T308` removed (was `{"conditions": ["nominal", "v:occupied"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [8, 11], "train": [4, 5]}, "pages": {"dev": 1}}`)
- `graduated.tasks.T419` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [0, 5], "guard": [12, 15], "train": [6, 7]}, "pages": {"dev": 2}}`)
- `graduated.tasks.T429` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [8, 11], "train": [4, 5]}, "pages": {"dev": 1}}`)
- `graduated.tasks.T430` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [0, 5], "guard": [12, 15], "train": [6, 7]}, "pages": {"dev": 2}}`)
- `graduated.tasks.T444` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 4, "was": "first-time-dev", "offsets": {"dev": [0, 5], "guard": [12, 15], "train": [6, 7]}, "pages": {"dev": 2}}`)
- `graduated.tasks.T456` removed (was `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T457` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T458` removed (was `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [8, 11], "train": [4, 5]}, "pages": {"dev": 1}, "train_repair": {"v:jam/hard": {"1": {"seed": 940961, "was": 940165, "status": "replaced", "why": ["pose screen: T458/v:jam/hard|940165 lays its box 3.0 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-0.6 mm): predicted dead)"], "draws": [{"seed": 940961, "offset": 1, "page": 10, "pose_dx_mm": 2.39, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}, "v:jam/reg": {"0": {"seed": 940942, "was": 940144, "status": "replaced", "why": ["pose screen: T458/v:jam/reg|940144 lays its box 3.7 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-0.6 mm): predicted dead)"], "draws": [{"seed": 940942, "offset": 2, "page": 10, "pose_dx_mm": 1.82, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}, "1": {"seed": 940949, "was": 940145, "status": "replaced", "why": ["pose screen: T458/v:jam/reg|940145 lays its box 2.4 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-0.6 mm): predicted dead)"], "draws": [{"seed": 940949, "offset": 9, "page": 10, "pose_dx_mm": 3.83, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}}`)
- `graduated.tasks.T459` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 5, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [8, 11], "train": [4, 5]}, "pages": {"dev": 1}}`)
- `graduated.tasks.T461.family` added: `0`
- `graduated.tasks.T461.offsets.dev`: +`0`, +`5`, −`8`, −`13`
- `graduated.tasks.T461.offsets.guard`: +`8`, +`11`, −`4`, −`7`
- `graduated.tasks.T461.offsets.train`: +`4`, +`5`, −`2`, −`3`
- `graduated.tasks.T461.pages` added: `{"dev": 1}`
- `graduated.tasks.T461.train_repair` added: `{"v:jam/reg": {"1": {"seed": 940875, "was": 940145, "status": "replaced", "why": ["pose screen: T461/v:jam/reg|940145 lays its box 3.0 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-2.3 mm): predicted dead)"], "draws": [{"seed": 940875, "offset": 15, "page": 6, "pose_dx_mm": -0.07, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}`
- `graduated.tasks.T462` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T463` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T464` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T469` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T474` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}, "train_repair": {"v:jam/hard": {"0": {"seed": 940881, "was": 940162, "status": "replaced", "why": ["pose screen: T474/v:jam/hard|940162 lays its box 1.2 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (+0.1 mm): predicted dead)"], "draws": [{"seed": 940880, "offset": 0, "page": 6, "pose_dx_mm": 0.09, "ok": false}, {"seed": 940891, "offset": 11, "page": 6, "pose_dx_mm": -0.2, "ok": false}, {"seed": 940887, "offset": 7, "page": 6, "pose_dx_mm": -2.83, "ok": false}, {"seed": 940881, "offset": 1, "page": 6, "pose_dx_mm": 2.71, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}}`)
- `graduated.tasks.T475` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T478` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T482` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T483` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}}`)
- `graduated.tasks.T490` removed (was `{"conditions": ["nominal", "v:jam"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}, "train_repair": {"v:jam/hard": {"0": {"seed": 940973, "was": 940162, "status": "replaced", "why": ["pose screen: T490/v:jam/hard|940162 lays its box 3.8 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-3.4 mm): predicted dead)"], "draws": [{"seed": 940973, "offset": 13, "page": 10, "pose_dx_mm": 0.3, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}, "v:jam/reg": {"0": {"seed": 940946, "was": 940142, "status": "replaced", "why": ["pose screen: T490/v:jam/reg|940142 lays its box 3.5 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success (-3.4 mm): predicted dead)"], "draws": [{"seed": 940946, "offset": 6, "page": 10, "pose_dx_mm": -1.76, "ok": true}], "pose_screen": "pass", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}}`)
- `graduated.tasks.T491` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 6, "was": "first-time-dev", "offsets": {"dev": [8, 13], "guard": [4, 7], "train": [2, 3]}, "train_repair": {"v:stacked/reg": {"0": {"seed": 940950, "was": 940142, "status": "replaced", "why": ["dead in lineage 7's train block: T491/v:stacked/reg|940140 35/35 valid episodes release_unreachable, 30 libraries (lineages 6-7)"], "draws": [{"seed": 940950, "offset": 10, "page": 10, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}, "1": {"seed": 940946, "was": 940143, "status": "replaced", "why": ["dead in lineage 7's train block: T491/v:stacked/reg|940141 34/34 valid episodes release_unreachable, 29 libraries (lineages 6-7)"], "draws": [{"seed": 940946, "offset": 6, "page": 10, "pose_dx_mm": null, "ok": true}], "pose_screen": "n/a (not a jam cell or no task package)", "teacher": "pending (the scripted teacher runs in Isaac on a box; not run at the boundary)", "rule": "D90"}}}}`)
- `graduated.tasks.T498` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T501.family` added: `0`
- `graduated.tasks.T501.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T501.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T501.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T502` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T503` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T504` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T509` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T511` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T514` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T515` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T517` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T519` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T523` removed (was `{"conditions": ["nominal", "v:jam", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:jam": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}, "train_repair": {"v:jam/hard": {"0": {"seed": null, "was": 940160, "status": "dropped", "why": ["pose screen: T523/v:jam/hard|940160 lays its box 2.8 mm short of the dock centre (>= 1.0 mm short, and shorter than any recorded success: predicted dead)"], "draws": [{"seed": 940895, "offset": 15, "page": 6, "pose_dx_mm": -0.68, "ok": false}, {"seed": 940881, "offset": 1, "page": 6, "pose_dx_mm": -0.27, "ok": false}, {"seed": 940893, "offset": 13, "page": 6, "pose_dx_mm": -3.84, "ok": false}, {"seed": 940882, "offset": 2, "page": 6, "pose_dx_mm": -2.95, "ok": false}, {"seed": 940888, "offset": 8, "page": 6, "pose_dx_mm": 0.45, "ok": false}], "pose_screen": "no draw passed", "teacher": null, "rule": "D90"}}}}`)
- `graduated.tasks.T525` removed (was `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T526` removed (was `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}, "from_lineage": 7, "was": "first-time-held-out", "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T531` added: `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 8, "was": "first-time-dev", "family": 0, "offsets": {"dev": [7, 12], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T532` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T535.family` added: `0`
- `graduated.tasks.T535.offsets.dev`: +`6`, +`11`, −`0`, −`5`
- `graduated.tasks.T535.offsets.guard`: +`4`, +`7`, −`0`, −`3`
- `graduated.tasks.T535.offsets.train`: +`2`, +`3`, −`0`, −`1`
- `graduated.tasks.T536` removed (was `{"conditions": ["nominal", "v:stacked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:stacked": "isaac"}, "from_lineage": 7, "was": "first-time-dev", "offsets": {"dev": [5, 10], "guard": [0, 3], "train": [0, 1]}}`)
- `graduated.tasks.T538` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}, "from_lineage": 8, "was": "first-time-dev", "family": 0, "offsets": {"dev": [7, 12], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T911` added: `{"conditions": ["nominal", "v:misaligned", "v:tight"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:misaligned": "isaac", "v:tight": "isaac"}, "family": 1, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T932` added: `{"conditions": ["nominal", "v:blocked", "v:blocked_low"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:blocked": "isaac", "v:blocked_low": "isaac"}, "family": 3, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T933` added: `{"conditions": ["nominal", "v:blocked", "v:blocked_part"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:blocked": "isaac", "v:blocked_part": "isaac"}, "family": 3, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T972` added: `{"conditions": ["nominal", "v:facing", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T973` added: `{"conditions": ["nominal", "v:facing", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `graduated.tasks.T974` added: `{"conditions": ["nominal", "v:facing", "v:blocked"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:facing": "isaac", "v:blocked": "isaac"}, "family": 7, "origin": "era2-direct", "authored_for": 9, "offsets": {"dev": [0, 5], "guard": [0, 3], "train": [0, 1]}}`
- `lab_commit`: `"cce64b7"` → `"b069f37"`
- `night.gpu_train.max_usd_per_night`: `2.5` → `50.0`
- `night.vlm_refresh._doc` added: `"D101 addendum 1: only the time term binds: max_usd 0.75 -> 5.0 (the top of vlm/night.py's range); max_min binds."`
- `night.vlm_refresh.max_usd`: `0.75` → `5.0`
- `seed_scheme.owned.dev`: +`0`, +`5`, −`6`, −`11`
- `seed_scheme.owned.guard`: +`12`, +`15`, −`8`, −`11`
- `seeds.dev_base`: `964006` → `966000`
- `seeds.guard_base`: `965008` → `965012`
- `sense_touch` added: `{"reg": {"bias_n": 0.0, "bias_nm": 0.0, "drift_n_per_min": 0.0, "drift_nm_per_min": 0.0, "noise_n": 0.0, "noise_nm": 0.0, "spike_per_s": 0.0, "spike_n": [0.0, 0.0], "spike_nm": [0.0, 0.0], "dropout_per_min": 0.0, "dropout_s": [0.8, 1.2], "lag_frames": 0}, "hard": {"bias_n": 1.0, "bias_nm": 0.02, "drift_n_per_min": [0.5, 1.0], "drift_nm_per_min": [0.01, 0.02], "noise_n": 0.2, "noise_nm": 0.005, "spike_per_s": 0.05, "spike_n": [2.0, 8.0], "spike_nm": [0.05, 0.2], "dropout_per_min": 0.5, "dropout_s": [0.8, 1.2], "lag_frames": [1, 2]}}`
- `task_family` added: `0`
- `vla._doc`: `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key."` → `"D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 15 -> 50.0 (the top of vla/key.py's range); train.max_gpu_min binds."`
- `vla.train.max_usd_per_candidate`: `15` → `50.0`
- `vlm._doc`: `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question."` → `"D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question. D101 addendum 1: only the time term binds: train.max_usd_per_candidate 6 -> 60.0 (the top of vlm/key.py's range); train.max_minutes binds."`
- `vlm.train.max_usd_per_candidate`: `6` → `60.0`

The exam's own notes (`_doc`): Lineage-9 exam: D99 Era 2 step 1 (written by scripts/era2.py plan from lineage 8's exam). Families [0, 1, 3, 7]; P4a cut to 6 conditions; 6 graduated pick-and-place tasks kept (room- and verb-balanced, seed D99-era2-a1c5e7d2); 6 direct-known tasks; 10 first-time tasks (the Vault's draw is family-stratified, 1 held out per family). The lineage ends at gen 1's verdict (era2_step; final if promoted); lineage 10 seeds from its champion and its first shipped night library, adopted or not. A family score measures Jane's decisions and recoveries on top of a scripted motion, not Jane inventing the motion (D99 notes 6-7). D101 addendum 1: the dollar terms of its training keys sit at the top of their allowed ranges (era2.dollar_terms); only the time terms bind.

The Vault draws a fresh held-out set. **Seed:** lineage 8's seed harness (jane/ on main) with settings.json, skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json, skills/realtime/SKILL.md from the override `seed-override-lineage-9.json`, library `4e311201` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-9.json` by hegemon (D99 era-2 step end rule): D99 era-2 step end rule (D99 step 1 (Era 2): lineage 8 ends at generation 1's verdict, the first generation verdict after the step-1 exam is ready (Era-2 tasks READY, Era-2 pack shipped, smoke green), promoted or not. Retained: no final (the held-out stays sealed), not adopted. Promoted: the unit stops (gen 2's draft is void), lineage 8's FINAL runs, adopted exactly as the final's normal test says. Either way lineage 9 seeds from lineage 8's champion: its harness and the library of its round's first night that shipped a new library (else the round's input library), adopted or not (scripts/lineages.py end_rule -> end_rule_retained; proved by scripts/tests/test_end_rule_l8.py). Written by Hegemon before gen 1's record.json exists.): lineage 8 gen 1 retained the champion -> lineage 8 ends at this verdict; lineage 9 seeds from lineage 8 champion g0-jane-harness-seed "seed" + its round's inpu; touch wire grafted onto `21ad94f6` (jltouch touch-21ad94f6-ae999b2da2b6, reused, code gate passed; box identity 10750/10750 answers identical on jh-jh-era2-jl-touch-1); from `/data/jane-hegemon/libs/jl-touch-21ad94f6`). No budget (D101). (Generated from lineage 8's rule by the lineage driver at the lineage-8 boundary.)
<!-- /lineages.py -->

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
   unchanged. Lineage 9 owns offsets **+4..+9 (dev)** and **+4..+7 (guard)** of every cell's 20-seed block
   (`seed_scheme.owned`). A seed outside those offsets is refused at run time. Lineages 1 and 2 used +0..+3, and
   **lineage 9 takes +10..+15**.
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
| **after (lineage 9): 28 × 6 + 14 × 1** | **182 (+8 %)** | **0.0123** | **0.016** | **0.026** |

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

- the statistic above on dev against the champion;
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
is re-run. If no candidate was ever promoted, the champion is the seed and lineage 9 is not adopted.

## First-time tasks (D44; active because the exam has a `first_time` block)

Felipe's standing duty (Nov 18, 2026): Jane is also scored on how she does a task **the first time she ever sees
it**. This section amends "What is measured", the statistic, selection and adoption above; everything above that it
does not change stands.

1. **The split, drawn at the freeze.** 10 new tasks passed the five validation checks (learnability,
   not everyone-passes / everyone-fails, Veil and camera canary, seed check, MuJoCo parity where routed). The Vault drew
   **4 first-time-held-out** (max(2, round(0.4 n))) and **6 first-time-dev** tasks
   (T533, T576, T914, T916, T937, T975) with a secret seed: `random.Random(seed).sample(sorted(TIDs), 4)`. The seed's sha256
   `0e6462354a2d713d…` is published; the seed itself is revealed at the final's release, so the draw can be checked. The
   held-out tasks' packages and cells are sealed in the Vault (first-time digest `d0476d34fd4a06f4/ab2eec614addf693`), removed from the
   repo at the freeze and from every box bundle, and released only inside the final.
2. **Cold exposure.** Every first-time cell is a first exposure: first-time tasks never enter a day shift, a night, a
   rehearsal, the library, Jane's night workspace, the drafter's dossier (aggregate F only: no task, scenario or
   per-scenario number; the core refuses a dossier that names one) or a diagnostic the drafter sees. Validation runs
   live sealed under `/data/jane-hegemon/sealed/ft-validate/` and use only the offsets +16..+19, which never score.
3. **Cells.** First-time-dev: 32 scenarios (each task's `nominal` and challenge conditions × reg / hard)
   × **R = 4** L2-off cells = 128 per library, plus 64 L2-on cells (rep 0), on Isaac.
   Seeds are per (task, seed): 960000 + 20 × (condition index × 2 + profile index) + rep. First-time-held-out:
   22 sealed scenarios × 4 Vault seeds. Both nights' libraries score every cell (D27).
   First-time dev costs 192 of 507 (38%) of the known dev cells per library.
4. **K, F, O.** K = the known score: the dev L2-off objective pre-registered above (scenario mean, 28 × 6 + 14 × 1).
   F = the first-time score: the scenario mean of L2-off referee success over the first-time-dev scenarios. The
   selection objective is **O = ½ K + ½ F** (hegemon core `rule.parts`, `known` and `first_time`, weight ½ each).
5. **Selection** (every generation; the core's `compare` and `partsGate`, one code path for selection and final):
   paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 %; each part's delta comes from the
   same resamples as O's.
   - the lower bound of ΔO > 0;
   - **non-inferiority on both parts:** the lower bound of ΔK > −0.0249 and of ΔF > −0.0486. Each
     tolerance is 2.56 × the planned SE of that part (a truly equal candidate passes non-inferiority 90 % of the time),
     fixed here as numbers: SE_K = 0.0097 (the power table above), SE_F = 0.215 / √(R × k_F) = 0.019
     (lineage 2's per-scenario paired sd, `docs/findings/data/l3_power.py`), SE_O = 0.0107; the 80 %-power MDE
     of F is 0.0403 and of O 0.0227;
   - every secondary gate of criterion 4 and the regression gate on the **known** part, as above; on the
     **first-time** part, the L2-on success drop (≤ 0.05) and the LLM-calls gate (≤ 1.25 × + 0.5) too;
   - the guard stays on known tasks only (guard ≥ the gen-0 incumbent − 0.05).
6. **Adoption** (`final.json`): every criterion above, with these changes. `dev_gain` is the lower bound of ΔO > 0
   (champion's final dev vs the seed's gen-0 dev, both parts); `dev_parts`: both non-inferiority checks on dev;
   `heldout_score`: the champion's held-out O (½ known held-out + ½ first-time-held-out, each a scenario mean)
   ≥ the seed's; `heldout_parts`: the lower bound of the held-out ΔK > −0.0305 and of ΔF > −0.0587
   (2.56 × SE_K,held-out 0.0119 and SE_F,held-out 0.0229); the held-out secondary gates stay on the
   known part. The final releases the first-time-held-out tasks from the Vault (packages and cells) in the same pass
   as the known held-out: their one touch.
7. **The bar stays on K** (`--bar 0.95` on the known part). **F is a headline**: every generation's lineage.log
   line, STATUS, the dossier's aggregate, the `first-time` events and `lineages/FIRST-TIME.md` (target, not a gate:
   F ≥ 0.90 on first-time-held-out by lineage 9, about +0.10 per lineage).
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
