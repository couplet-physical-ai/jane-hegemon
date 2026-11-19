# Lineage 4 adoption rule (Hegemon ↔ Jane)

Pre-registered 2026-11-19T11:27:36Z by Hegemon (the lineage driver, `scripts/lineages.py`), before gen 0 and before any number of lineage 4.
Exam digest `594a3a34a67794f0` (pack `jane`, domain `harness`; `pack/exams/lineage-4.json`, `pack/promotion.json`,
`pack/scoring.json`, `stage/variants/*.toml`, `veil/vocabulary.txt` and the frozen paths listed in `pack/pack.ts`
`frozenFiles`, including the router, the MuJoCo gate verdicts and the MuJoCo world code; digested by repo-relative
path, so it is the same in any checkout, D29). Held-out sets drawn and sealed by the Vault: digest `fc6d3fff417819e5/d72fb4ac35610d3a`
(42 opaque scenario tokens × 4 reps; ids and seeds are not written here). Repo commit
`cdf913a`, hegemon core `4a03b87`.

**Seed:** lineage 3's seed harness (jane/ on main) with skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json from the override `seed-override-lineage-4.json`; seed-text fix D73 in skills/crystallizer/SKILL.md, library `2c7c6cb5` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-4.json` by hegemon: jlseed r1-rs-5079e1d8-0c1368641a8d: jane-lib 5079e1d8 (origin/main), r1-rs, module 0c1368641a8d, gates passed, box check g7.8xlarge; from `/data/jane-hegemon/libs/jl-seed-5079e1d8-r1-rs`); note: jane/ on main differs from it in skills/crystallizer/SKILL.md (changed on main since; the core seeds from jane/). **Budget:** `--max-usd 8063` (GPU + tokens, all of lineage 4 including final); the
honest-total budget stop (D38) applies as well.

Applied mechanically to `final.json` (the one held-out touch: the champion on dev, guard and held-out and the gen-0
seed on held-out, one pass) and the seed's gen-0 dev and guard runs. The rule is the code that produced
`final.json`: hegemon core `finalPass` (830a363+: `rule.weighting`, `exam.expected`) with the Jane pack's `gate`
(`pack/pack.ts` `janeGate` with the regression gate).

## What is measured

<!-- lineages.py: what changed -->
Lineage 4 runs lineage 3's instrument with these exam changes (`pack/exams/lineage-3.json` → `pack/exams/lineage-4.json`):

- `first_time.dev` removed (was `["T302", "T306"]`)
- `first_time.draw` added: `{"heldout_frac": 0.4, "min_heldout": 2, "min_tasks": 4, "fallback": {"min_tasks": 3, "min_dev": 1, "sealed_carried": "heldout"}}`
- `first_time.heldout_reps` removed (was `6`)
- `first_time.heldout_tokens_file` removed (was `"vault/digests/lineage-3.ft-tokens.json"`)
- `first_time.plan` removed (was `{"R": 6, "heldout_reps": 6, "k_f": 12, "k_f_heldout": 8, "sd": 0.215, "ft_dev_cells_per_library": 84, "known_dev_cells_per_library": 224, "cost_frac": 0.375, "budget_frac": 0.4, "over_budget": false, "se_k": 0.0111, "se_f": 0.0253, "se_o": 0.0138, "tol_k": 0.0283, "tol_f": 0.0649, "se_k_heldout": 0.0135, "se_f_heldout": 0.031, "tol_k_heldout": 0.0347, "tol_f_heldout": 0.0794, "mde80_f": 0.0538, "mde80_o": 0.0293, "z_ni": 2.56, "formula": "tol = z_ni x SE; SE_F = sd / sqrt(R k_F); SE_O = 0.5 sqrt(SE_K^2 + SE_F^2)"}`)
- `first_time.reps` removed (was `6`)
- `first_time.split_draw` removed (was `{"n": 4, "heldout": 2, "dev": 2, "seed_sha256": "0d42ca7ed207ec068f8c072efbd8ae88a0153c4f073d0ce57117485cd7fc7f7c", "vault": "a22172e6736929eb/7e81dce6d4e7b84d", "method": "random.Random(split_seed).sample(sorted(validated TIDs), heldout); the seed is sealed, published at the final's release"}`)
- `first_time.tasks.T302` removed (was `{"conditions": ["nominal", "v:offset", "v:full"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:offset": "isaac", "v:full": "isaac"}}`)
- `first_time.tasks.T303` added: `{"conditions": ["nominal", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:taken": "isaac"}}`
- `first_time.tasks.T306` removed (was `{"conditions": ["nominal", "v:glare", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:glare": "isaac", "v:taken": "isaac"}}`)
- `first_time.tasks.T308` added: `{"conditions": ["nominal", "v:occupied"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:occupied": "isaac"}}`
- `first_time.tasks.T419` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`
- `first_time.tasks.T429` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`
- `first_time.tasks.T430` added: `{"conditions": ["nominal", "v:tipped"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:tipped": "isaac"}}`
- `first_time.tasks.T444` added: `{"conditions": ["nominal", "v:snag"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:snag": "isaac"}}`
- `graduated` added: `{"tasks": {"T302": {"conditions": ["nominal", "v:offset", "v:full"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:offset": "isaac", "v:full": "isaac"}, "from_lineage": 3, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}, "T306": {"conditions": ["nominal", "v:glare", "v:taken"], "profiles": ["reg", "hard"], "backend": {"nominal": "isaac", "v:glare": "isaac", "v:taken": "isaac"}, "from_lineage": 3, "was": "first-time-dev", "offsets": {"dev": [6, 11], "guard": [0, 3], "train": [0, 1]}}}}`
- `lab_commit`: `"cb81121"` → `"cce64b7"`
- `night.frames_extra` added: `{"set": "bda3a832da8dc6ba7900f2a2230b31233911f465fbc250aedc4a024c1941f6b7", "labels": ["hand"]}`
- `night.gpu_train` added: `{"max_usd_per_night": 2.5, "max_min": 60, "max_job_min": 30, "box_class": "gpu", "min_gpu_gb": 8, "max_library_mb": 200}`
- `night.library` added: `{"lang": "rust"}`
- `night.local_end` added: `true`
- `night.vlm_refresh` added: `{"max_min": 10, "max_usd": 0.75}`
- `routing` removed (was `{"stack": "jane", "mujoco": "gate", "scene_sha256": "4ef1f048297e1a88fb822ae4eee624bf374ff874404518f6aa472d80989596dc"}`)
- `seed_scheme.owned.dev`: +`10`, +`15`, −`4`, −`9`
- `seed_scheme.owned.guard`: +`8`, +`11`, −`4`, −`7`
- `seeds.dev_base`: `960004` → `960010`
- `seeds.guard_base`: `961004` → `961008`
- `start_library` added: `{"choices": {"hybrid-rs": {"jane_lib": "f21cf6887b51d583c7eb7e328bf4ecc3528ced0e", "library": "hybrid-rs", "library_sha": "c501d0ad31204fbb"}}, "required": {"choice": "hybrid-rs", "gen": 1}}`
- `tasks_kit` added: `{"restore_branch": true, "_doc": "D58: a supervisor decision restores the first-time kit routine's withheld branch on the next attempt (stage/round.py exam_kit_restore -> params.kit.restore_branch). Lineages 1-3 lack it, so their first-time F is nominal-only."}`
- `veil.lab_dressing` added: `"p4a-6bdcf7b1"`
- `vla` added: `{"_doc": "D59 (vla-l4, pre-registered before lineage 4's freeze): the hand skill, a small VLA (microVLA-style, ~10M trainable parameters) a candidate may train instead of changing code, invoked by decide() for a recovery or a last attempt (docs/concepts/vla-skill.md). train: the gen-level training job of one VLA candidate, before its day, on our GPU boxes in the D53 sandbox, capped per candidate (a failed or overrun job = the candidate is invalid, never scored); per_gen: at most one candidate a generation may change vla/config.json (D51 layer vla, combinations counted, D62); chunk: 16 joint-target rows at 15 Hz, 5 executed, then replan; decision_p95_ms: the 50 ms gate applies to decide(), chunk latency is reported; encoder: the frozen distilled SigLIP-B/16 ViT (4x192, 96 px) + SigLIP per-word text table, built once (vla/encoder.py), /data/jane-hegemon/models/vla-encoder/<sha256>; record: train cells (day shifts, rehearsals) record cameras + state at 15 Hz, 96 px (floor/vla.py, never in Jane's workspace); archive: vla/archive.json (bakeoff_p2a + dagger_r1_all, train only: seeds < 900000, P1 and the chaos v2 physics/compound/restart_* classes dropped; 1058 kept, 63 of them held back for evaluation). The hook, network, episode format, key schema and leak check join the digest with this key.", "train": {"max_usd_per_candidate": 15, "max_gpu_min": 120, "box_class": "gpu", "min_gpu_gb": 16}, "per_gen": 1, "chunk": {"horizon": 16, "execute": 5, "action_hz": 15}, "decision_p95_ms": 50, "encoder": {"name": "siglip-b16-distill-v1", "sha256": "a44bb8129c4826d311e0c1d0574c3ba913acfc6f1a161f28df736c7e2b1832d6"}, "record": {"train_cells": true, "hz": 15, "px": 96}, "archive": {"manifest_sha256": "dad1ad448a63021868754823f75b0abcc621571a01da2274bb2b17f90c80844a"}}`
- `vlm` added: `{"_doc": "D61 (vlm-l4, pre-registered before lineage 4's freeze): the look skill, a small vision-language model (Qwen3.5-2B, LoRA) a candidate may fine-tune instead of changing code: a typed judge in front of Jev (monitor, hand, next, go_on inline: one question per ask, p95 37 ms on the lane GPU with 3 cameras at 256 px, timed into l1_ms) and a background perception cache (where, placed) libraries read (docs/concepts/vlm-skill.md). train: one SageMaker training job per VLM candidate before its day (ml.g5.xlarge on-demand: ml.g6.xlarge had no capacity on Nov 18, spot or on-demand), capped per candidate; a failed or overrun job = the candidate is invalid, never scored; per_gen: at most one candidate a generation may change vlm/config.json (D51 layer vlm, combinations counted, D62); base: the pinned Hugging Face snapshot (deterministic tarball by sha256 in the models store and the archive); data: whole scenes (scenario#seed) held back for the job's offline eval against the untuned base, 600 rows per question.", "train": {"backend": "sagemaker-job", "instance": "ml.g5.xlarge", "spot": false, "max_usd_per_candidate": 6, "max_minutes": 90, "region": "us-east-1"}, "per_gen": 1, "serve": {"where": "lane-gpu", "decision_p95_ms": 50, "inline": ["monitor", "hand", "next", "go_on"], "background": ["where", "placed"], "background_every": 3}, "base": {"name": "qwen3.5-2b", "hf": "Qwen/Qwen3.5-2B", "revision": "15852e8c16360a2fea060d615a32b45270f8a8fc", "sha256": "bff7c59a847820d3c47315836107c11251eb6a328d6935258a9c0ad0e4694183"}, "data": {"holdback_mod": 7, "min_examples": 200, "holdback_per_question": 600, "multiscene_set": "bda3a832da8dc6ba7900f2a2230b31233911f465fbc250aedc4a024c1941f6b7"}}`

The exam's own notes (`_doc`): Lineage-4 exam (hand-written by Hegemon, Nov 18, D49): lineage 3's exam (same task, conditions, profiles, reps and instrument) with (0) Rust nights on the r1-rs seed (D74 C2 rule; D56 night.library; seed jl-seed-5079e1d8-r1-rs, library_sha 2c7c6cb521d2bab9, gated and box-checked Nov 19, driver/seed-override-lineage-4.json); (0000000) start_library (D78; hybrid-rs pinned Nov 19: jane-lib f21cf688 PR #10, package jl-seed-f21cf688-hybrid-rs library_sha c501d0ad31204fbb, gated, box-checked, replay 3824/3824 = r1-rs on P4a and = generic-rs elsewhere, overseer, Nov 19, pre-registered before the freeze): the hybrid start library hybrid-rs (r1-rs on the known procedure, generic-rs on every other, dispatched by procedure; built by scripts/jlseed.py from one jane-lib commit) is a choice a candidate selects with its harness file start-library.json {"start": "hybrid-rs"} (absent = the seed library), and Hegemon's required candidate in generation 1 (the champion + start-library.json, nothing else; the first generation after the package is ready if it is not at generation 1); library_sha = the package's files sha (16 hex), pinned once built (empty = not yet built: refused at lint, never a round); stage/startlib.py joins the digest with the key; (000000) the multi-scene train-only set bda3a832 (D68, ms-data, Nov 19): night.frames_extra (Jane's night gets frames from other lab stations with hand labels for her hand checker; leave-scene-out AUROC 0.870 vs P4a-only 0.601 on unseen rooms, 0.876 vs 0.814 on dressed P4a) and vlm.data.multiscene_set (a VLM candidate may opt in; default weight 0: unseen rooms gain, P4a placed -0.03); VLA archive-ms not pinned (no leave-scene-out); (00000) lab_commit cce64b7 (nan-planner, Nov 19, overseer ruling: fix the hand_block_path NaN at its source; physical-ai-lab cb81121 + the chaos hand's exit teleport waits until it is 10 cm clear of the arms, withdrawing the hand only, never touching the robot; train-seed check: 940680's physics blow-up gone, other cells neutral; docs/findings/2026-11-19-hand-exit-blowup.md); (0000) first_time.draw.fallback (D72, Nov 19, overseer order, pre-registered before the boundary): exactly 3 first-time tasks at the 3 -> 4 boundary still make a block, sealed carried tasks held out first, F's wider MDE recorded; <= 2: D52, >= 4: D44 unchanged; (000) night.vlm_refresh (D67, Nov 19, overseer order: Jane may refresh a VLM candidate's look adapter from the day's train answers once a night, <= 10 min / $0.75 inside gpu_train; ships only by the pre-registered rule, the candidate opts in through vlm/config.json); (00) night.local_end (D73, Nov 19, from veil-unprompted's read of lineage 2-3 transcripts, never a score): the README and task prompt print the night's end time in the night's own zone (night.tz), the clock `date` shows, not UTC (13 of lineage 3's 23 clock remarks came from that mismatch); (0) NO routing (D65, Nov 19, overseer ruling from mj-rehearse and mj-sense evidence, never from a score): every cell, night rehearsal, dev, guard and held-out, runs on Isaac, so D33's MuJoCo routing (and with it lineage 3's note (2) below) does not apply here. MuJoCo has no camera frames: on the same rehearsal orders new and old libraries tied in 699 of 702 (Isaac 17 non-ties), its routed dev cells showed 0 of 56 discordant pairs against a changed library (deterministic), its rows carry no would-defer count, and lineage-4 learned skills (VLA/VLM) act through the cameras. Cost: about 1.6x Isaac rehearsal lane-minutes and +310 lane-min per dev library; (1) seeds moved to the next owned offsets (dev +10..+15, guard +8..+11); (2) the P4a lab dressing veil.lab_dressing p4a-6bdcf7b1 (D48, a visual-only USD layer; in by overseer override: Jane must never know outranks the <=1/6 canary bar; doubt 10/12 -> 5/12, physics identical, no effect on the champion's success); (3) night.gpu_train (D53, pre-registered by Felipe's standing instruction: the night may train small models on a shared GPU box from train-split data only, <= $2.50 and 60 GPU-min per night; checkpoints by sha256, archived); (4) first_time.tasks: lineage 4's fresh batch (T4xx), each with a canary pass against the dressed P4a control, added as validated; lineage 3's graduated and carried tasks are merged by the driver at the 3 -> 4 boundary (D44). The Vault draws a fresh held-out set at the freeze. Lineage 3's notes: Lineage-3 exam (frozen into the digest when lineage 3 is frozen, selected with JH_EXAM). Same task, conditions, profiles, nights 2 and per-cell seed scheme as lineage 2 (D26/D27); reps 4 on guard and held-out (dev L2-off: dev_reps, (7)); fresh dev/guard seed offsets (7); the Vault draws a fresh held-out set. Changes from lineage 2, all instrument/apparatus decisions made from lineage-1/2 evidence, none tuned on any arm's score: (1) digest_paths relative (D29): the exam digest is checkout-independent. (2) routing (D33): L2-off cells of the 8 conditions that passed the Jane-stack MuJoCo gate at n=20 (nominal, v1 different_ball/friction_low/distractors_near/nudge_boat, v2 stall_short/stall_long/missing_object) run on MuJoCo CPU lanes, in every split and in the night's rehearsals; L2-on, camera-dependent and pose_far cells stay on Isaac; routing is a pure function of (scenario, l2) so both arms of every comparison route identically. On MuJoCo there is no RGB (the hand checker abstains) and hard = reg. (3) blowup invalid (D30): a physics blow-up is apparatus (invalid, no retry). (4) veil reflex_key plan (D31): the reflex record's key reaches Jane as `plan`. (5) escalation_triggers repeat_family (D32/D36): Jane is asked when the same failure family repeats at attempt >= escalation.repeat_family_after, whether Jev or the fast layer settled the decision (harness knob, seed 2). (6) night rerun_discordant 2 / ship_floor 2 (D34): a rehearsal re-runs every discordant order twice on both libraries and ships only at majority wins - losses >= 2. (7) fresh dev/guard layouts and the dev allocation (D40), decided from lineage-2 gen-1 evidence (D39: every measured arm passed 14 of 42 dev scenarios), never from a lineage-3 score: dev_base 960004 / guard_base 961004 with the per-cell stride 20, so lineage 3 owns block offsets +4..+9 (dev) and +4..+7 (guard) of every cell (seed_scheme.owned; lineages 1-2 used +0..+3, lineage 4 takes +10..+15); stage/exam.py's split ranges are unchanged. dev_reps: dev L2-off runs the 14 saturated scenarios 1 rep each (a regression gate) and the 28 others 6 reps: 182 cells per library (was 168); dev-on keeps dev_on_reps [0] (offset +4, the layout of dev-off rep 0, paired as in lineage 2); guard and held-out keep reps 4 uniform. objective scenario-mean: every dev scenario weighs 1/42 whatever its reps (= the cell mean when reps are uniform; the objective's meaning and the 0.95 bar's are lineage 2's). regression_gate: on the regression scenarios, (cell, night) pairs the champion passed and the candidate failed minus the reverse may not exceed max_lost_per_28 per 28 planned cell-nights (dev: 14 x 1 x 2 = 28 -> net <= 1; held-out 14 x 4 x 2 = 112 -> net <= 4); a secondary gate in selection and final. seed_check: scripts/freeze.sh refuses the freeze when a dev/guard seed of this exam was ever used (stage/seedcheck.py, /data/jane-hegemon/seeds/used.json) or the Vault's held-out draw touches a used seed. Power (docs/findings/data/l3_power.py): MDE at 80 % power 0.032 -> 0.026 (objective units). (8) night hard_cap (D42), decided from lineage-2 night timings (6 of 14 nights ran 3-40 min past their wall cap waiting for a rehearsal Jane started late), never from a score: the night's wall cap is hard and includes in-flight rehearsals. One deadline, start + night_max_min: Jane stops there, every rehearsal job (first pass and repeats) is bounded by it, a rehearsal not finished by then ends cutoff and does not count toward shipping (the ship decision takes the last rehearsal that finished), and the driver waits for rehearsals only until the deadline + 2 min. D28 (a candidate whose nights changed nothing is not measured) applies as in lineage 2. (9) night defer_gate (D43), decided from lineage-2 gen 1-2 evidence (every shipped night library raised the fast layer's handing-on to Jev in dev L2-on, 2.30-5.94 LLM calls/shift against r1's 0.27, and the adoption gate then refused the arm) and calibrated on lineage-2 libraries on train cells (docs/decisions D43), never on a lineage-3 score: the deciding rehearsal must also show, over every shift pair it ran (first pass + repeats, both libraries valid on the same order, Isaac rows: MuJoCo has no camera images and carries no count), the new library's mean would-defer per shift (stage row l1_unsure: the library's monitor + decide answers L2 on would hand to Jev, counted with L2 off by floor/escalation.py) <= the old library's x ratio 1.25 + slack 0.5 (the adoption gate's LLM-calls numbers); otherwise the night does not ship. Jane's README and rehearsal table state the rule and both rates. (10) first_time (D44; ONLY once Hegemon adds the block; absent = everything above unchanged): first-time tasks, scored the first time Jane ever sees them. Hegemon writes first_time.tasks {TID: {conditions, profiles, backend}} (n >= 4 validated tasks, packages in tasks/<TID>/), optionally dev_on_reps [0], draw {heldout_frac 0.4, min_heldout 2, min_tasks 4}, power {sd 0.215, se_k 0.0123, budget_frac 0.4, max_reps 10, min_reps 2, z_ni 2.56}. scripts/freeze.sh (vault ft-draw) then draws max(2, round(0.4 n)) first-time-held-out tasks with a sealed seed, seals their packages and cells (Vault seeds 970000-979999, tokens F3-...), removes them from the repo, and writes dev, reps (R), heldout_reps, heldout_tokens_file, split_draw and plan {R, se_k, se_f, tol_k = 2.56 se_k, tol_f = 2.56 se_f, held-out SEs and tols} before the digest. R = the largest in [2, 10] with first-time dev cells per library <= 40 % of the known 224; se_f = 0.215 / sqrt(R k_F). First-time-dev cells: <TID>/<cond>/<profile>, seed 960000 + 20 x (cond index x 2 + profile index) + rep, offsets +0..+R-1 (validation +16..+19 never score), L2 off R reps + L2 on rep 0, Isaac, cold (never a day shift, night, rehearsal, guard, library, dossier detail or diagnostic). Objective O = 1/2 K + 1/2 F (hegemon core rule.parts): selection and final need the lower bound of dO > 0 and of dK > -tol_k and dF > -tol_f (held-out: the held-out tols); secondary gates on K, L2-on drop and LLM calls on F too; guard and the 0.95 bar on K. Graduation at the 3 -> 4 boundary (scripts/lineages.py): first-time-dev and final-scored held-out tasks become known (exam graduated) in lineage 4. stage/firsttime.py has the schema; docs/decisions D44; the rule's First-time section. (11) night tz America/New_York (D46): the night's clock (`date` in the workspace, every process Jane starts) reads the lab's local time, the zone of the shift logs, not the sandbox UTC (a Veil consistency fix from the lineage 1-2 night transcripts, never a score). (12) the first_time block (D47): four validated tasks (Hegemon's first batch; the Vault draws 2 dev / 2 held-out at freeze); jane/AGENT.md widened to Exowatt's other sites (rule item 12).

The Vault draws a fresh held-out set. **Seed:** lineage 3's seed harness (jane/ on main) with skills/crystallizer/SKILL.md, skills/crystallizer/recipe.json from the override `seed-override-lineage-4.json`; seed-text fix D73 in skills/crystallizer/SKILL.md, library `2c7c6cb5` (operator seed override `/data/jane-hegemon/driver/seed-override-lineage-4.json` by hegemon: jlseed r1-rs-5079e1d8-0c1368641a8d: jane-lib 5079e1d8 (origin/main), r1-rs, module 0c1368641a8d, gates passed, box check g7.8xlarge; from `/data/jane-hegemon/libs/jl-seed-5079e1d8-r1-rs`); note: jane/ on main differs from it in skills/crystallizer/SKILL.md (changed on main since; the core seeds from jane/). **Budget:** `--max-usd 8063` = $8,213.06 remaining of the $10,000 programme budget (`scripts/spend.py remaining`) − a $150 reserve for the final. (Generated from lineage 3's rule by the lineage driver at the lineage-3 boundary.)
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
   unchanged. Lineage 4 owns offsets **+4..+9 (dev)** and **+4..+7 (guard)** of every cell's 20-seed block
   (`seed_scheme.owned`). A seed outside those offsets is refused at run time. Lineages 1 and 2 used +0..+3, and
   **lineage 4 takes +10..+15**.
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
| **after (lineage 4): 28 × 6 + 14 × 1** | **182 (+8 %)** | **0.0123** | **0.016** | **0.026** |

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
is re-run. If no candidate was ever promoted, the champion is the seed and lineage 4 is not adopted.

## First-time tasks (D44; active because the exam has a `first_time` block)

Felipe's standing duty (Nov 18, 2026): Jane is also scored on how she does a task **the first time she ever sees
it**. This section amends "What is measured", the statistic, selection and adoption above; everything above that it
does not change stands.

1. **The split, drawn at the freeze.** 6 new tasks passed the five validation checks (learnability,
   not everyone-passes / everyone-fails, Veil and camera canary, seed check, MuJoCo parity where routed). The Vault drew
   **2 first-time-held-out** (max(2, round(0.4 n))) and **4 first-time-dev** tasks
   (T303, T419, T430, T444) with a secret seed: `random.Random(seed).sample(sorted(TIDs), 2)`. The seed's sha256
   `278c8447a06fbde0…` is published; the seed itself is revealed at the final's release, so the draw can be checked. The
   held-out tasks' packages and cells are sealed in the Vault (first-time digest `03eb614921d81bec/31116209705fef88`), removed from the
   repo at the freeze and from every box bundle, and released only inside the final.
2. **Cold exposure.** Every first-time cell is a first exposure: first-time tasks never enter a day shift, a night, a
   rehearsal, the library, Jane's night workspace, the drafter's dossier (aggregate F only: no task, scenario or
   per-scenario number; the core refuses a dossier that names one) or a diagnostic the drafter sees. Validation runs
   live sealed under `/data/jane-hegemon/sealed/ft-validate/` and use only the offsets +16..+19, which never score.
3. **Cells.** First-time-dev: 16 scenarios (each task's `nominal` and challenge conditions × reg / hard)
   × **R = 6** L2-off cells = 96 per library, plus 16 L2-on cells (rep 0), on Isaac.
   Seeds are per (task, seed): 960000 + 20 × (condition index × 2 + profile index) + rep. First-time-held-out:
   8 sealed scenarios × 6 Vault seeds. Both nights' libraries score every cell (D27).
   First-time dev costs 112 of 308 (36%) of the known dev cells per library.
4. **K, F, O.** K = the known score: the dev L2-off objective pre-registered above (scenario mean, 28 × 6 + 14 × 1).
   F = the first-time score: the scenario mean of L2-off referee success over the first-time-dev scenarios. The
   selection objective is **O = ½ K + ½ F** (hegemon core `rule.parts`, `known` and `first_time`, weight ½ each).
5. **Selection** (every generation; the core's `compare` and `partsGate`, one code path for selection and final):
   paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 %; each part's delta comes from the
   same resamples as O's.
   - the lower bound of ΔO > 0;
   - **non-inferiority on both parts:** the lower bound of ΔK > −0.0263 and of ΔF > −0.0562. Each
     tolerance is 2.56 × the planned SE of that part (a truly equal candidate passes non-inferiority 90 % of the time),
     fixed here as numbers: SE_K = 0.0103 (the power table above), SE_F = 0.215 / √(R × k_F) = 0.0219
     (lineage 2's per-scenario paired sd, `docs/findings/data/l3_power.py`), SE_O = 0.0121; the 80 %-power MDE
     of F is 0.0466 and of O 0.0257;
   - every secondary gate of criterion 4 and the regression gate on the **known** part, as above; on the
     **first-time** part, the L2-on success drop (≤ 0.05) and the LLM-calls gate (≤ 1.25 × + 0.5) too;
   - the guard stays on known tasks only (guard ≥ the gen-0 incumbent − 0.05).
6. **Adoption** (`final.json`): every criterion above, with these changes. `dev_gain` is the lower bound of ΔO > 0
   (champion's final dev vs the seed's gen-0 dev, both parts); `dev_parts`: both non-inferiority checks on dev;
   `heldout_score`: the champion's held-out O (½ known held-out + ½ first-time-held-out, each a scenario mean)
   ≥ the seed's; `heldout_parts`: the lower bound of the held-out ΔK > −0.0322 and of ΔF > −0.0794
   (2.56 × SE_K,held-out 0.0126 and SE_F,held-out 0.031); the held-out secondary gates stay on the
   known part. The final releases the first-time-held-out tasks from the Vault (packages and cells) in the same pass
   as the known held-out: their one touch.
7. **The bar stays on K** (`--bar 0.95` on the known part). **F is a headline**: every generation's lineage.log
   line, STATUS, the dossier's aggregate, the `first-time` events and `lineages/FIRST-TIME.md` (target, not a gate:
   F ≥ 0.90 on first-time-held-out by lineage 7, about +0.10 per lineage).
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

`STOP` file, `--max-usd 8063`, the honest budget stop (D38), plateau 3 generations without a promotion, the bar,
or 8 generations.

If adopted: the next lineage starts from the champion's harness and its night's library (the first of the champion's
nights, in night order, that shipped a new library; else the library its round started from). If not adopted: main
keeps the seed harness; the next lineage changes approach.
