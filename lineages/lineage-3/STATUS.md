# Lineage 3 — status

Started Nov 18, 11:46Z by the lineage driver (`scripts/lineages.py`) from checkout `/home/farce/src/jane-hegemon` @ `edc81cd` (unit `jane-lineage-3`, run dir `/data/jane-hegemon/runs/lineage-3`).
`scripts/lineage.sh start 3 --generations 8 --candidates 3 --max-usd 4086 --bar 0.95`.

| | |
|---|---|
| Exam | `e25720155a3f6551` (`pack/exams/lineage-3.json`) |
| Vault | 42 held-out tokens × 4 reps, sealed (`e0e46b73de6e914f/a18bfd7a174a9257`) |
| Rule | `ADOPTION-RULE.md` sha256 `eb96daebea4b7fdf…`, registered 2026-11-18T11:46:41Z |
| Seed | lineage 2's seed harness (jane/ on main), library `ca293f89` (lineage 2 was not adopted, so its seed library; from `/data/jane-hegemon/libs/base-r1`); note: jane/ on main differs from it in skills/crystallizer/SKILL.md, settings.json (changed on main since; the core seeds from jane/) |
| Changes from lineage 2 | `blowup` added: `"invalid"`; `dev_reps` added: `{"default": 6, "regression": {"reps": 1, "scenarios": ["P4a/nominal/reg", "P4a/nominal/hard", "P4a/v1:distractors_near/reg", "P4a/v1:light_change/hard", "P4a/v1:camera_dropout/hard", "P4a/v1:different_ball/reg", "P4a/v1:friction_low/reg", "P4a/v1:friction_low/hard", "P4a/v2:camera_dropouts/reg", "P4a/v2:camera_dropouts/hard", "P4a/v2:cart_parked_badly/hard", "P4a/v2:light_flicker/hard", "P4a/v2:stall_short/reg", "P4a/v2:stall_short/hard"]}}`; `digest_paths` added: `"relative"`; `escalation_triggers` added: `["repeat_family"]`; `first_time` added: `{"tasks": {"T302": {"conditions": ["nominal", "v:offset", "v:full"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:offset": "isaac", "v:full": "isaac"}}, "T306": {"conditions": ["nominal", "v:glare", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:glare": "isaac", "v:taken": "isaac"}}}, "dev": ["T302", "T306"], "reps": 6, "heldout_reps": 6, "dev_on_reps": [0], "plan": {"R": 6, "heldout_reps": 6, "k_f": 12, "k_f_heldout": 8, "sd": 0.215, "ft_dev_cells_per_library": 84, "known_dev_cells_per_library": 224, "cost_frac": 0.375, "budget_frac": 0.4, "over_budget": false, "se_k": 0.0111, "se_f": 0.0253, "se_o": 0.0138, "tol_k": 0.0283, "tol_f": 0.0649, "se_k_heldout": 0.0135, "se_f_heldout": 0.031, "tol_k_heldout": 0.0347, "tol_f_heldout": 0.0794, "mde80_f": 0.0538, "mde80_o": 0.0293, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}, "split_draw": {"n": 4, "heldout": 2, "dev": 2, "seed_sha256": "0d42ca7ed207ec068f8c072efbd8ae88a0153c4f073d0ce57117485cd7fc7f7c", "vault": "a22172e6736929eb/7e81dce6d4e7b84d", "method": "random.Random(split_seed).sample(sorted(validated TIDs), heldout); the seed is sealed, published at the final's release"}, "heldout_tokens_file": "vault/digests/lineage-3.ft-tokens.json"}`; `night` added: `{"tz": "America/New_York", "rerun_discordant": 2, "ship_floor": 2, "hard_cap": true, "defer_gate": {"ratio": 1.25, "slack": 0.5}}`; `objective` added: `"scenario-mean"`; `regression_gate` added: `{"max_lost_per_28": 1}`; `routing` added: `{"stack": "jane", "mujoco": "gate", "scene_sha256": "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"}`; `seed_check` added: `true`; `seed_scheme.owned` added: `{"dev": [4, 9], "guard": [4, 7]}`; `seeds.dev_base`: `960000` → `960004`; `seeds.guard_base`: `961000` → `961004`; `veil` added: `{"reflex_key": "plan"}` |
| Budget | `--max-usd 4086`: $4,236.10 remaining (`scripts/spend.py remaining`) − $150 final reserve. **Raised to 9086 at the next restart** (D57, Felipe, Nov 18: total $10,000, alert $8,000, budget stop $9,200; change-ledger `max-usd`) |

<!-- lineages.py: first-time -->
## First-time score F (D44; updated every generation by the driver)

- After gen 2: champion `g0-jane-harness-seed` F dev **0.507**; the seed's gen-0 F dev 0.507 (2 first-time-dev task(s) x R 6, 2 sealed for the final). Aggregate only: no task or scenario.
- **Caveat: kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before _allowed() read it; fixed from lineage 4 behind an exam key).** Read this lineage's F as nominal-only; never as a trend point against the next lineage's F.
<!-- /lineages.py: first-time -->

<!-- lineages.py: spend -->
## Spend and runway (all lineages; updated every generation by the driver)

- spend (honest, scripts/spend.py as of 2026-11-19T06:46:02Z): $1,552.53 of $10,000; remaining $8,447.47; budget stop at $9,200 [ALERT-BURN45]
- runway: 5.6 days at $56/h (6 h burn; fleet $26/h, LLM $29/h, VLM jobs $1/h) → hard stop ~Nov 24 5 PM ET; $8,000 alert in 4.8 days; burn over $45/h (ALERT-BURN45) (24 h burn $36/h; fleet run-rate now $30/h)
<!-- /lineages.py: spend -->

## Ended — Nov 19, 11:26Z: not adopted

<!-- lineages.py: lineage-3 ended -->
Recorded by the lineage driver (`scripts/lineages.py`, checkout `/home/farce/src/jane-hegemon`).

- **First-time score F** (tasks Jane never saw before; L2 off): held-out not scored (no final); dev: seed gen 0 0.507, final champion 0.507 (2 dev / 2 held-out task(s), R 6). **Caveat: kit bug: challenge recovery impossible, nominal-only F (tasks/kit routine.run() cleared the decision before _allowed() read it; fixed from lineage 4 behind an exam key).** F held-out by lineage: none yet; target ≥ 0.90 on first-time-held-out by lineage 7, ≥ +0.10 per lineage (a target, not a gate)
- **Stop**: `plateau: 3 generations without a promotion` after gen 3.
- **Promotions**: none.
- **Final**: not adopted: no promotion, so the champion is the seed; no final, the held-out stays sealed.
- **Spend** (core ledger): $214.79.
- **Next**: lineage 4, frozen and started by the driver.
