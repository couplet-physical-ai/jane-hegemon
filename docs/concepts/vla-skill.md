# The hand skill: a small VLA as a learned Jane skill (lineage 4+, D59)

Status: **design v1** (Nov 18, 2026, worker `vla-l4`, Feads `robot-shr`). Gated by the lineage-4 exam key `vla`;
without the key nothing on this page exists for a lineage (lineages 1-3 are byte-identical, and so is lineage 4
without the key or without a VLA candidate). Decision: [D59](../decisions/index.md).

## What it is, and what it is not

Felipe's directive (Nov 18): one candidate per generation may train a small vision-language-action model (VLA)
instead of changing code. The reference is [microVLA](https://github.com/KhushiJ2911/microVLA) (MIT): a ~10M-parameter
pi0.5-style model (a ViT distilled from SigLIP, a prefix transformer, a flow-matching action expert; 16-action chunks,
5 executed, then replan) that reached 90 % on LIBERO-Spatial from ~430 demos in ~25 min of laptop GPU, at 79 ms a chunk.

**The prior result here is against end-to-end VLAs.** In the Nov 14-16 bake-off (physical-ai-lab
`learning/vla/BAKEOFF.md`, `LESSONS.md`, `report/`), four open VLAs trained on the same data; only Flex-π learned
anything (best checkpoint s22000: 19/90 on the suite, nominal primary 13.1 vs the scripted teacher's 86.9), and five
hours of post-training did not beat it. Scripted + Jev won (197/296 paired chaos cells vs 110 for the stripped script).

So the bet is narrow: **a small, task-conditioned VLA as a recovery / generalization skill of the scripted stack, not
end-to-end control.** The routine stays in charge. The library's `decide()` can hand one recovery (a regrasp, a
re-orient, a place retry) or, after the routine gave up, one whole attempt, to the skill; the skill moves the arms
for a bounded time; then control returns to the routine, which looks again and goes on.

## The exam key

Pre-registered in `pack/exams/lineage-4.json` before the lineage starts (lineage 3's exam, domains and night are
frozen; it cannot host this). Schema and bounds: `vla/key.py check_key`. As registered (Nov 18):

```json
"vla": {
  "train": {"max_usd_per_candidate": 15, "max_gpu_min": 120, "box_class": "gpu", "min_gpu_gb": 16},
  "per_gen": 1,
  "chunk": {"horizon": 16, "execute": 5, "action_hz": 15},
  "decision_p95_ms": 50,
  "encoder": {"name": "siglip-b16-distill-v1",
              "sha256": "a44bb8129c4826d311e0c1d0574c3ba913acfc6f1a161f28df736c7e2b1832d6"},
  "record": {"train_cells": true, "hz": 15, "px": 96},
  "archive": {"manifest_sha256": "dad1ad448a63021868754823f75b0abcc621571a01da2274bb2b17f90c80844a"}
}
```

`max_gpu_min` 120 (not 90): the job's box-side steps (upload of a ~4 GB bundle, checksum, pull) are metered inside the
cap and reserved from it, leaving ~91 min for training; the default config trains in ~10 min on an unshared RTX PRO
4500.

| field | meaning |
|---|---|
| `train` | the gen-level training job of one VLA candidate: its own dollar and GPU-minute cap, box class, GPU memory |
| `per_gen` | new VLA candidates per generation (a candidate whose `vla/config.json` differs from the champion's) |
| `chunk` | 16 joint-target rows at 15 Hz (1.07 s), the first 5 executed (0.33 s), then a new chunk |
| `decision_p95_ms` | the 50 ms gate on the **decision** (`decide()`); a chunk is not a decision (below) |
| `encoder` | the frozen instrument asset: the image encoder (a ViT distilled once from SigLIP-B/16) and the SigLIP text tower, one file, by sha256 |
| `record` | train cells only (day shifts, rehearsals): the hook records the robot's cameras, state and joint targets at 15 Hz, 96 px |
| `archive` | the audited, train-only manifest of the earlier recordings (below), by sha256 |

The key's files (the hook `floor/vla.py`, the network `floor/vlanet.py`, the leak check `vla/manifest.py`, the key
schema `vla/key.py`) join the exam digest (`pack/pack.ts frozenFiles`) when the key is on.

## The candidate and its artifact

A VLA candidate is a harness candidate that adds or changes one file, `vla/config.json` (in Jane's harness, so
the Veil lint applies: no sim words, no reserved numbers). With the key on, the harness domain's artifacts include it;
the student domain `vla-skill` (`pack/domains/vla-skill/SKILL.md`) documents it for the drafter.

```json
{
  "scope": "recovery",
  "invoke": {"on": ["give_up", "repeat"], "after_attempt": 2, "max_per_shift": 2, "goal": "work_order"},
  "max_s": 20,
  "data": {"sources": {"teacher": 1.0, "shifts": 1.0, "recovered": 2.0, "archive": 0.5, "corrections": 0.5},
           "tasks": "all", "rebalance": "scene"},
  "model": {"cams": ["top", "wrist_l", "wrist_r"], "width": 256, "layers": 6, "expert_width": 128,
            "flow_steps": 10, "steps": 8000, "batch": 64, "lr": 0.0003, "ema": 0.999}
}
```

- **scope**: `recovery` (the skill runs in the retry slot after the back-off; the routine's next attempt follows) or
  `attempt` (one whole attempt after the routine has given up or used its attempts; the shift then ends as usual).
- **invoke**: when the hook offers the skill if the library did not ask for it itself: on a give-up (from the
  library, Jev or Jane), on a repeated failure (attempt >= `after_attempt`), at most `max_per_shift` times a shift.
  `goal` is the instruction the model is conditioned on: `work_order` (the shift's work order, verb included),
  or a sub-goal (`regrasp`, `reorient`, `place`) prefixed to it.
- **data**: train-only sources and weights (below), `tasks` (`all` or `same`), and `rebalance: scene` (subsample the
  dominant scene before training, see "Diversity").
- **model**: knobs within fixed bounds (`vla/key.py CONFIG_BOUNDS`); the encoder is fixed by the exam, not by the
  candidate. ~10M trainable parameters at the defaults.

**Novelty (D51).** A VLA candidate is its own layer, `vla`: `layerOf` returns `vla` when the change touches
`vla/config.json`, the JSON-only rule does not apply to it (it is a learned model, not a knob), at most one VLA
candidate per generation (`per_gen`), and it never counts as the generation's second day-side or night-side
candidate. The drafter's dossier says what the skill can do, its budget, and the bake-off result above.

## The gen-level training job (`stage/round.py`, before the candidate's day)

The night's `gpu_train` (D53: <= 60 GPU-min, $2.50 a night) is too short for this, so a VLA candidate's round has
its own phase, **before its day shifts** (the day runs with the skill installed, so the night sees it used):

1. **cache**: the checkpoint is keyed by the sha256 of `vla/config.json`. A candidate that carries the champion's
   unchanged config (a promoted VLA) reuses its checkpoint: no new job, no spend.
2. **data**: `vla/data.py` builds the train-only manifest (`vla/manifest.py`, the same checks as
   `night/trainset.py`: every lineage cell through `cell_problem`, every archive episode through the archive's seed
   rules, every file by sha256; anything else is a `LeakError` and the job is refused).
3. **diversity**: the effective number per axis and the Vendi score of the selected clips (the shared math of D60,
   `night/diversity.py`), then the rebalance the config asks for. Logged in the job log and `checkpoints.json`.
4. **train**: the bundle (shards + manifest + the frozen encoder + `vla/train.py`) goes to one of our GPU boxes
   through the D53 `BoxRunner` (bubblewrap as `jtrain`, no network, only the bundle; sha256-verified on the box).
   The job budgets its own steps to finish inside its grant (`max_gpu_min`, `max_usd_per_candidate` at the box's
   $/h minus the reserve); the box's `timeout` is the hard stop.
5. **store**: the checkpoint goes to `/data/jane-hegemon/models/<run>/vla/<config sha8>/<sha256>` (read-only,
   `index.jsonl`; `scripts/archive.sh` carries the tree to S3), and `rounds/<id>/vla.json` records the manifest,
   the diversity numbers, the offline eval on held-back train shifts, the cost and the box.
6. **meter**: box time from acquisition to clean-up at the box's $/h into the round's `overhead_usd`, the
   `vla-train` event and `scripts/spend.py`'s `vla_train` category.

**If the job fails or overruns, the candidate is invalid** (`rounds/<id>/vla-invalid.json`, screened out like a
D28 no-change round: no day, no night, no dev, never a score). Not "measured without the skill": without its model
a VLA candidate is the champion's harness plus an unused file, so its round would re-measure the champion at full
price, and a noisy draw could promote a "VLA" that never ran. An invalid candidate costs only its job.

## How decide() invokes it

**On the wire.** A decision may carry a skill call. jl-core gets a new step
`Step::RunSkill { skill: Skill::Vla, goal: Goal, then: RetryKind }` (exhaustive: every match in Jane's library must
handle it); jl-py renders it as the supervisor's decision dict
`{"action": "RETRY_STAGE", "skill": {"name": "vla", "goal": "place"}, ...}`. A Python library returns the same dict.
**Without the skill hook the call is a plain retry** (the frozen supervisor ignores the extra key): a library that
asks for the skill never breaks a lineage without it.

**The hook.** `floor/vla.py` adds `VlaSupervisor`, a subclass of `floor.escalation`'s supervisor, selected by
`stage/round.py exam_hooks` only when the key is on **and** the cell carries a skill (`floor.vla`, compiled from a
VLA candidate's config and checkpoint) or a train cell records. No frozen file changes (`floor/hook.py`,
`floor/realtime.py`, `floor/faults.py`, `veil/core.py`, `veil/camera.py`, `stage/exam.py`, `jane/AGENT.md`, the lab
tree). It:

- wraps `lib.decide` (the timed call) to read the raw answer: a `skill` field is kept aside, the answer goes on as
  its retry, so the decision's latency (the 50 ms gate, `l1_ms_p95`) is the library's alone;
- applies the config's `invoke` rule to the final decision (L1, Jev, Jane or the default): a give-up or a repeated
  failure becomes a retry carrying the skill, while `max_per_shift` lasts;
- runs the skill in the crystal supervisor's own slot for recovery code (`_pending_reflex`, after the back-off,
  right before the next attempt); `scope: attempt` runs it once after the attempt loop ends without success.

**Executing chunks.** Through the robot's own action interface, as the lab's chunked policies run
(`learning/eval/episode.py run_vla`): every chunk reads the cameras (the same Veil camera model Jane's frames pass
through) and the joint state, the model returns 16 joint-target rows (14 = 2 x (6 joints + finger)), and the first 5
are streamed one executor frame at a time with `bench.act(row)` + `ex.frame()`, linearly interpolated between rows
(30 Hz frames, 15 Hz rows). The executor's capacity monitor (the controls layer) stays in force; the skill adds no
limits, clamps or bounds of its own (Felipe's rule). The skill ends at `max_s` of robot time, when the model's
chunk is still (all rows within a small joint-space distance of the current pose: it has finished), or on a
capacity trip. The arms are stopped, the routine's next attempt starts with its own park + observe ("verify, then
go on"), and the attempt's record carries `{"skill": "vla", "goal", "chunks", "ms_p50", "ms_p95", "s", "end"}`.

**Latency.** A chunk is not a decision: the decision gate (50 ms p95) applies to `decide()`; the chunk latency is
measured and reported (p50/p95 per shift, in the attempt record and the row's `vla` block). In the lab the sim is
paused while the model computes; on a real robot a chunk must arrive within the 5 executed rows (333 ms), which
the report checks.

**MuJoCo cells.** MuJoCo lanes have no camera images (D33, D43), so the skill abstains there (the decision stays as
it was, counted as `vla_abstain`); the routing is the exam's and is not changed for a VLA candidate.

## The Veil

The model is not Jane, but everything around it that Jane can see is Veil-clean:

- the instruction is the shift's work order as Jane gets it (P4a: `floor/realtime.py TASK_TEXT`; first-time
  tasks: the Veil-checked `floor.work_order`), verb included; the archive's prompts pass `veil.core` before they
  are tokenised, and a prompt with a hit is dropped (the verb list is checked to survive);
- Jane sees the skill as "the hand skill" in events and shift logs (`skill: hand`), with chunks and times: no
  model, data or training words; the recordings (`vla_rec/`) never enter the night workspace;
- `vla/config.json` is a Jane harness file: the CI Veil lint (`scripts/veil-lint.sh`) and the pack lint apply.

## The data (train split only)

| source (config name) | what | where | leak rule |
|---|---|---|---|
| `teacher` | the full scripted teacher on train cells, recorded at 15 Hz | a data job on train seeds (lineage 4 train blocks) | `night/trainset.py cell_problem` |
| `shifts` | the lineage's own train shifts and night rehearsals, recorded by `record.train_cells` | `runs/<lineage>/shared/day-*/`, rehearsal shift dirs | `cell_problem` + spec split/phase = train/day or rehearse |
| `recovered` | the train shifts in which Jev's (or Jane's) decision led to success (weighted up) | same | same |
| `archive` | the Nov 15 recordings `bakeoff_p2a` (1,026 episodes, 13.1 h): nominal, chaos-DR, lab-day | `s3://exowatt-ml-models-340752802981/physical-ai-lab/vla/data/bakeoff_p2a/` | the builder's seed guards (`build_p2a.py`): seeds < 900000 and not in `learning/data/holdout`; + task P1 dropped; + the forbidden chaos classes dropped |
| `corrections` | `dagger_r1_all` (305 DAgger episodes; correction rows only as targets) | `.../vla/data/dagger_r1_all/` | same, seeds 400000-499999 |

**Never**: dev, guard, held-out or first-time task packages or cells, parity seeds, anything under
`/data/jane-hegemon/sealed`, the Vault. The archive manifest (`vla/archive.json`, sha256 in the exam key) lists
every episode kept with its source, task, seed, seed block and the reason for every exclusion; it is audited once
and frozen.

**Audited Nov 18** (`vla/archive.json` sha256 `dad1ad448a63021868754823f75b0abcc621571a01da2274bb2b17f90c80844a`): of 1,331
episodes, **1,058 kept** (995 train + 63 holdback, the bake-off's `val_p2` seeds, never trained on; 752,211 train rows),
273 excluded (task P1: 177; chaos v2 physics class: 92; restart_*: 4); kept per subset: nominal 378, chaos-DR 285,
lab day 140, DAgger 255. Shards (`vla/shards.py`): 1,058 files, 3.92 GB, 96 px, in
`/data/jane-hegemon/vla/shards/archive-dad1ad44/` (`index.json`). The leak check is `vla/manifest.py`; the lineage
sources, the selection and the diversity numbers are `vla/data.py`.

## Diversity (Scale AI Labs, "Measuring Robot Data Diversity")

Vision-only encoders encode the scene, not the action; conditioning on the verb in language keeps actions
separable (π0.5's verb κ 0.76). So:

1. **Condition on the verb.** The instruction is the whole work order, verb included, through the frozen SigLIP
   text tower; a test checks the verb survives the Veil for every training prompt.
2. **Before every job**: the effective number (Hill q = 1, exp of the Shannon entropy) per axis over the manifest
   (task, verb, object, scene/lighting, condition) and a Vendi score over clip embeddings, with the shared math and
   the pinned encoder of D60 (`night/diversity.py`). Logged with the checkpoint (`checkpoints.json`, the job log).
   `rebalance: scene` subsamples the dominant scene (the archive is one lab; the lineage's shifts are the dressed
   lab) so no scene holds more than its share.
3. **Generalization check** (train data only): κ-style nearest-neighbour agreement on held-back train clips,
   by scene and by verb, for the vision-only embedding and for the model's prefix (vision + language). The report
   says which one the embeddings cluster by.

## The model

`floor/vlanet.py` (shared by training and inference): microVLA's architecture with our inputs.

| part | size |
|---|---|
| vision | the frozen distilled ViT (4 layers, width 192, 8 px patches, 96 px images -> 12 x 12 tokens a camera), shared by 2-3 cameras + a camera embedding; `model.vision` "tune" fine-tunes it from the asset, "frozen" keeps it |
| language | the asset's word table: the SigLIP text tower's pooled embedding (768-d) of each word of a generic vocabulary (17,778 words); lowercase, split on non-alphanumerics, <= 64 words, an unknown word -> a learned `<unk>`; one linear projection. A new work order is readable as long as its words are in the table; the verb reaches the model (test) |
| state | 14 bench14 values (2 x (finger + 6 joints)), normalised with the training set's q01/q99, each in 256 bins, as tokens |
| prefix transformer | 6 layers, width 256, GeGLU 1024 |
| action expert | 6 layers, width 128, adaRMSNorm on the flow time; shared attention with the prefix |
| output | 16 x 14 joint targets, flow matching, 10 Euler steps; learned relative to the current state (`action_mode` delta), returned as absolute bench14 targets, never clipped |
| trainable | 11.07M parameters at the defaults (vision 1.84M of them with `vision: tune`; the frozen encoder asset is not paid for by a candidate) |

**Inference** runs in torch on the lane box's GPU, in the episode process, with the prefix cached across the flow
steps. Not candle in the Rust library: the library answers a decision in microseconds and is rebuilt every night;
the skill is a 10M-parameter GPU model run a few times a shift, trained in torch; a candle port would be a second
implementation to keep bit-compatible for no latency gain on the GPU (the bake-off's servers were torch too).

**The encoder asset** (`vla/encoder.py`, built once on Nov 18): sha256
`a44bb8129c4826d311e0c1d0574c3ba913acfc6f1a161f28df736c7e2b1832d6` (35 MB, `siglip-b16-distill-v1`): the student ViT
distilled from `google/siglip-base-patch16-224` (revision `7fd15f06`) patch features at 192 px, 3,000 steps of 128 on
77,634 train frames (71,640 from the 995 train archive episodes, never `holdback`; 5,994 lineage-3 crystal frames of
252 train cells, each through `cell_problem`), val loss 0.838 (1 - cos + MSE), 3.7 min on the box; and the word table.

**Smoke (Nov 18, archive shards only, the default config, P4a sampled x3):** 8,000 steps of 64 in 15.8 min on the
RTX PRO 4500 (9.9 min when the GPU is not shared). On the 63 held-back archive episodes (449 chunks): mean |error| of
the executed 5 rows 0.0133 rad (joints) / 0.85 mm (fingers), of all 16 rows 0.0347 rad / 1.05 mm, against 0.0152 rad
/ 1.67 mm and 0.0475 rad / 2.31 mm for "hold the current pose". (Predicting absolute targets instead was worse than
holding still on the executed rows, 0.039 rad: hence `action_mode` delta.) Chunk latency at batch 1, preprocessing
included: 12.6 ms p50 as one CUDA graph (75 ms eager, 129 ms without the prefix cache); 38 ms p50 while another
tenant held the GPU at 98 %. Nearest neighbours of held-back clips agree by verb (Cohen's kappa 0.98 for the frozen
ViT, 0.90 for the model's prefix) and only weakly by lighting (0.25 / 0.42); the archive has one scene ("lab bench"),
so scene vs verb is not testable on it: the lineage's dressed-lab recordings will be the first scene contrast.
Checkpoint `/data/jane-hegemon/models/vla-smoke/71753a55...` (+ metrics, eval, config, log).

## End-to-end smoke (Nov 18, train cells, `python3 -m vla.smoke`)

A toy candidate on one lane box (`jh-jh-vla-1`, g7.8xlarge, RTX PRO 4500, shared by up to ten Isaac servers): Jane's
harness plus a `vla/config.json` (scope recovery, goal regrasp, `max_s` 20, the archive sources only: the run had no
recordings yet, model defaults), and a library `r2` = the base r1 whose `decide()` adds
`{"skill": {"name": "vla", "goal": "regrasp"}}` to every retry or regrasp it decides. The same 16 train cells
(lineage 4's train block; 8 picked by scenario, 8 whose lineage-3 day shift failed) ran with the plain r1 and no
skill, L2 off (no LLM).

**The gen-level job, for real** (`vla/job.py` through the D53 sandbox, `stage/round.py`'s path): 995 train episodes
(758 archive + 237 corrections; 63 held back), a 3.92 GB bundle checked file by file by `vla/manifest.py` and by
`sha256sum` on the box, the D60 pre-step (pinned DINOv2-small: Vendi 17.1 over 512 frames; effective numbers task
6.9, verb 3.7, object 4.2, scene/lighting 3.2, condition 9.7), 8,000 steps in 586 s (13.7 steps/s), val loss 0.037;
metered 10.8 GPU-min, $0.16 of the $15 cap; checkpoint `effa5b2c...` in the models store with `data_diversity`.

**Offline eval of that checkpoint** (`vla/evaluate.py`, the 63 held-back train episodes, 449 chunks): executed 5 rows
0.0121 rad / 0.86 mm against 0.0152 rad / 1.67 mm for holding the current pose; all 16 rows 0.0317 rad / 1.07 mm
against 0.0475 / 2.31. Nearest-neighbour kappa: verb 0.98 (vision) / 0.97 (prefix), task 0.88 / 0.86, lighting
0.25 / 0.30; scene not testable (one scene in the archive).

| | hand skill (toy r2) | plain r1 |
|---|---|---|
| cells / valid / success | 16 / 16 / 11 | 16 / 16 / 10 |
| cells where decide() asked for the skill | 7 (12 runs, the per-shift limit of 2) | - |
| success on those 7 cells | 2 | 2 |
| decide() latency, 19 calls | p50 0.01 ms, p95 2.2 ms | - |
| fast-layer `l1_ms_p95`, median over cells | 9.2 ms | 9.9 ms |
| chunk latency, 726 chunks (GPU shared) | p50 32 ms, p95 94 ms; the first chunk of each episode 0.64-0.73 s (load + CUDA graph capture) | - |
| chunks executed | 726: 60-61 a run, each streamed over its 5 rows | - |
| arm motion inside a run (trace.json) | 600 executor frames; left arm 10.6-23.5 rad of joint travel; the item moved 0-7.6 mm | - |
| control back to the routine | 12 of 12 runs (the next attempt started) | - |
| how runs ended | 12 of 12 at `max_s` (20 s); no run produced a "still" chunk | - |

**What it shows.** The wiring is real end to end: candidate config, gen-level job, models store, skill spec, box
install by sha256, `decide()`'s request on the wire, the hook running the policy in the recovery slot, the arms
executing every chunk, control returning to the scripted routine, train-cell recordings (174-906 rows a cell) for
the next job. The decision gate is the library's alone (microseconds). **What it does not show:** that the skill
helps. Trained on whole archive episodes, it never decides it is done and spends its full 20 s moving without
grasping the item (2 of 7 recovered with it, 2 of 7 without; n is tiny). That is the honest starting point for a
candidate: a shorter `max_s`, goal-specific data (`recovered` episodes once the lineage records them), or `scope:
attempt`. Chunk latency on a box shared with ten Isaac servers is ~2.5x the idle-GPU 12.6 ms; it is not on the
decision path (robot time does not advance during inference in the sim; on hardware the arm holds).

## The archive

Checkpoints by sha256 in the models store (`/data/jane-hegemon/models/<run>/vla/...`), the frozen encoder in
`/data/jane-hegemon/models/vla-encoder/<sha256>`, the archive manifest in the repo (`vla/archive.json`), the
shards by sha256 in `/data/jane-hegemon/vla/shards/`. `scripts/archive.sh` (prefix `models`) carries the store.

## Shared with the other learned skills (D61 judge / VLM, D62 combinations)

The hand skill was designed first, so its plumbing is the shared one. A second learned skill plugs in at these
points (vlm-l4 for the VLM judge; combos for candidates that carry several):

| piece | where | how a skill plugs in |
|---|---|---|
| exam key | `pack/exams/lineage-N.json` `<skill>` | its own key (schema in its own `<skill>/key.py`); `pack.ts SKILL_CONFIGS[<skill>] = "<skill>/config.json"` turns its config into a harness artifact when the key is on |
| candidate artifact | `jane/<skill>/config.json` | a harness file (Veil lint); a candidate may change several skills' configs and harness files at once (a combination) |
| training phase | `stage/round.py skill_phase` + `SKILL_JOBS` | one entry `<skill>: (exam key, artifact, job module)`; the module's `run_for_round(run, cand_id, cand_dir, exam, fake=False, event=None)` returns None (key off / no artifact) or a record written as `rounds/<id>/<skill>.json` ({"ok", "usd", "gpu_min", "ckpt_sha256", "why", ...}) or `<skill>-invalid.json`. All of a candidate's jobs run in parallel before its day, each within its own per-candidate cap; **any** failed job makes the candidate invalid (screened out, never scored). The shared day is keyed by every trained artifact's sha256 |
| invalid screen | `pack.ts dropNoChange` | `rounds/<id>/<skill>-invalid.json` for any skill in `SKILL_CONFIGS` |
| novelty (D51) | `pack.ts layerOf`, `noveltyProblems` | a change that touches only `<skill>/config.json` is layer `<skill>`; a skill config plus anything else is `combo`; a skill's JSON is never a "knob-only" change; at most the key's `per_gen` candidates per generation may change each skill's config (combinations included) |
| decide wire | jl-core `Step::RunSkill { skill: Skill, goal, then }`, `Skill` = {`Vla`, `Vlm`, ...} | rendered as `{"action": <then>, "skill": {"name": "<skill>", ...}}`: a plain retry where the hook is absent |
| hook | one supervisor subclass (`floor/vla.py`, a runner per skill name) | the hook keeps a `skill` field of the library's answer aside and hands it to that skill's runner; a skill that is a judge (no motion) answers in the decision itself |
| models store | `/data/jane-hegemon/models/<run>/<skill>/<config sha256[:16]>/<sha256>` + `index.jsonl` + `checkpoints.json` | the frozen encoders under `/data/jane-hegemon/models/<skill>-encoder/<sha256>` |
| spend | `scripts/spend.py` `SKILLS`, `<skill>_train` (and `<skill>_infer` when billed apart) | jobs on our boxes are itemised inside `gpu_boxes`; a job billed elsewhere sets `billing: "service"` in its record |
