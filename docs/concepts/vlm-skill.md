# The look skill: a small VLM as a learned Jane skill (lineage 4+, D61)

Status: **design v1** (Nov 18, 2026, worker `vlm-l4`, Feads `robot-5gx`); night distillation **v2 built** (Nov 19,
D67, below); one look server per box and fail-closed VLM cells (Nov 19, D76, below). Gated by the lineage-4 exam key `vlm`;
without the key nothing on this page exists for a lineage (lineages 1-3 are byte-identical, and so is lineage 4
without the key or without a VLM candidate). Decision: [D61](../decisions/index.md). Sister skill: the hand skill
([D59](vla-skill.md)); the two share the gen-level job phase, the models store, the spend scheme and the decide wire.

## What it is, and what it is not

Felipe's directive (Nov 18): one candidate per generation may fine-tune a small vision-language model (VLM) as a
Jane skill for **perception and judgement**, alongside the VLA track. It answers typed questions about the robot's
camera frames:

- is the item placed (and upright);
- where is the item (in the gripper, at its source, at its target, loose on the bench, out of view);
- what went wrong in this failure frame (the next step a supervisor would take);
- is a person's hand, or an obstacle, in view;
- what a label says (unfamiliar scenes).

It is a **crystallized replacement for expensive LLM calls**: the fast layer (L1, the library) answers in
milliseconds but only where it was taught; Jev (L2) answers anything but costs 0.1-2 s and money per question. The
look skill sits between them: a small model distilled from Jev's and Jane's realtime answers (L2 -> L1) and from the
lab's ground truth on train cells, so it generalizes where the library's hand-written judges do not (first-time
tasks are the target). It never moves the robot.

Jane sees it as **"the look skill"** (`skill: look`). Nothing she reads names a model, data, training or the lab.

## The exam key

Pre-registered in `pack/exams/lineage-4.json` before the lineage starts (d907b91, Nov 18). Schema and bounds:
`vlm/key.py check_key`.

```json
"vlm": {
  "train": {"backend": "sagemaker-job", "instance": "ml.g5.xlarge", "spot": false,
            "max_usd_per_candidate": 6, "max_minutes": 90, "region": "us-east-1"},
  "per_gen": 1,
  "serve": {"where": "lane-gpu", "decision_p95_ms": 50, "inline": ["monitor", "hand", "next", "go_on"],
            "background": ["where", "placed"], "background_every": 3},
  "base": {"name": "qwen3.5-2b", "hf": "Qwen/Qwen3.5-2B", "revision": "15852e8c16360a2fea060d615a32b45270f8a8fc",
           "sha256": "bff7c59a847820d3c47315836107c11251eb6a328d6935258a9c0ad0e4694183"},
  "data": {"holdback_mod": 7, "min_examples": 200, "holdback_per_question": 600}
}
```

`ml.g5.xlarge` (A10G 24 GB, $1.408/h on demand), not the cheaper `ml.g6.xlarge`: on Nov 18 g6.xlarge had no
capacity in us-east-1, spot or on demand (two probes waited 13+ min and never started); g5.xlarge started in about
2 minutes every time.

| field | meaning |
|---|---|
| `train.backend` | `sagemaker-job`: a SageMaker managed training job on demand (our script in the pinned Hugging Face PyTorch image, `instance`, managed spot when `spot`; billed per second, nothing left running). `sagemaker-serverless`: SageMaker serverless model customization (`ServerlessJobConfig`, a SageMaker Hub VLM, SFT + LoRA, token-metered, as agent-core's `ml/serverless`). Both are on-demand; the first is the default (below). |
| `train.spot` | managed spot (cheaper, but a job may wait for capacity: on Nov 18 ml.g6.xlarge spot sat 13 min in "insufficient capacity" and never started). Default false: a lineage cannot afford a candidate made invalid by a capacity wait, and an on-demand 30 min job costs about $0.56 |
| `train.max_usd_per_candidate`, `max_minutes` | the job's own cap: `MaxRuntimeInSeconds` (and `MaxWaitTimeInSeconds` for spot) are set from it, so AWS stops the job; the job script also budgets its steps to finish inside it |
| `per_gen` | new VLM candidates per generation (a candidate whose `vlm/config.json` differs from the champion's) |
| `serve` | where it runs (`lane-gpu`: in the episode process on the lane box's GPU), the latency gate, which questions run **inline** (in the decision path, timed into `l1_ms`: the existing 50 ms p95 gate covers them) and which run in the **background** (every `background_every`-th monitor tick, cached; read by libraries in microseconds). Set from the smoke's latency measurement before the freeze (below) |
| `base` | the pinned base model: Hugging Face id + commit + the sha256 of the weights tarball in the models store; a candidate never chooses the base (an instrument change, between lineages) |
| `data` | the held-back train scenes (sha256(`scenario#seed`) mod `holdback_mod` == 0: every replay of a scene in one split) for the offline eval, and the minimum training set |

**The base and the recipe** follow Felipe's recipe research (`/data/jane-hegemon/briefs/vlm-research.md`, Nov 18):
**Qwen3.5-2B** (Apache-2.0, natively multimodal, 2.27B parameters) as the student, Qwen3.5-0.8B as the speed
ablation, Qwen3.5-4B as the quality ablation. Typed questions are answered by **option log-likelihood in one
prefill** (the choices are lettered; the probability is the softmax over the letters' logits at the answer position;
no generation). LoRA r16 on every language-model linear layer, the vision tower frozen, 2-3 epochs. Frames are the
logged, Veil-camera-degraded frames Jev saw, at their logged size (256 px long side, about 48 visual tokens each for
Qwen3.5's 32 px per token); serving shrinks a live frame exactly as the logger does. (The research's fixed 512 px
would need new recordings: no labelled 512 px frames exist yet.) Questions the adapter was not taught (`label`,
`obstacle`) and questions it did not win are answered by the base model with the adapter switched off, so the
adapter cannot make them forget; v1 therefore needs no general-VQA rehearsal mix.

**Why `sagemaker-job` is the default, not serverless model customization.** SageMaker's serverless customization
(checked Nov 18 in the SageMaker public hub) fine-tunes VLMs only from Qwen3.5-4B / Gemma 4 E2B up (not the 0.8-2B
students), is billed by token with no instance price, and its image training is unverified (a 16-row probe is the
check). The managed training job runs our own script (the same script runs on our GPU boxes) on an on-demand or
managed-spot GPU instance, and its cost is exact at job end: `BillableTimeInSeconds x` the instance's on-demand
price. The serverless path stays wired (`vlm/sm/submit.py` builds and preflights its request; tests) for the 4B
ablation. SageMaker Serverless *Inference* is CPU-only (<= 6 GB): not usable for serving.

The key's files (the hook `floor/vlm.py`, the network `floor/vlmnet.py`, the leak check `vlm/manifest.py`, the key
schema `vlm/key.py`) join the exam digest (`pack/pack.ts frozenFiles`) when the key is on.

## The questions (a typed enum on the wire)

One enum, `vlm/key.py QUESTIONS`, mirrored by jl-core `LookQuestion` (a small PR to jane-lib, the generic skills'
owner). Every answer is a choice from a closed set plus its probability; the model scores the choices in one forward
pass (no free text), except `label`.

| question | choices | taught from (train cells only) |
|---|---|---|
| `monitor` | CONTINUE, PAUSE, ABORT_STAGE | Jev's monitor answers (`MONITOR_Q.action`, its probabilities as soft labels) |
| `hand` | yes, no | Jev's `hand` (monitor, decide, hold); the hand chaos windows where the trace has them |
| `next` | RETRY_STAGE, REGRASP, REPLAN_TO_OBSERVED, WAIT_CLEAR, GIVE_UP | Jev's and Jane's decide answers (`DECIDE_Q.next`); Jane's when she overrode Jev |
| `go_on` | GO_ON, STOP | Jev's accept answers (door open / door close / ball) |
| `where` | gripper, source, target, bench, unseen | ground truth: the item's region in `trace.json` at the frame's time (`air`, `dish`, `boat`/`boat_rim`, `bench`) |
| `placed` | yes, no | ground truth: the item rests in its target region (region and speed at the frame's time) |
| `upright` | yes, no | ground truth where the task's item has an orientation (kit tasks with a re-orient challenge); none for P4a's ball |
| `obstacle` | yes, no | not taught in v1 (no ground-truth labels yet): the skill abstains |
| `label` | short text | not taught: the base model's own reading, Veil-linted; never used as a judge, only on a library's request |

## The candidate and its artifact

A VLM candidate is a harness candidate that adds or changes one file, `vlm/config.json` (in Jane's harness: the
Veil lint applies). The student domain `vlm-skill` (`pack/domains/vlm-skill/SKILL.md`) documents it for the drafter.

```json
{
  "settle": {"kinds": ["monitor", "hand", "decide", "accept"], "min_p": 0.85, "l2_off": "replace_unsure"},
  "data": {"sources": {"jev": 1.0, "jane": 1.0, "gt": 0.5, "teacher": 1.0}, "questions": "all", "rebalance": "condition",
           "max_share": 0.4},
  "model": {"lora_r": 16, "lora_alpha": 32, "lora_dropout": 0.05, "targets": "attn_mlp", "epochs": 2, "lr": 0.0002,
            "batch": 16, "image_px": 256, "cams": ["top", "wrist_l", "wrist_r"], "tune_connector": false}
}
```

- **judge**: where the hook puts the skill in front of Jev (below): the question kinds, the probability it must
  reach to settle a question, and what it does with L2 off (`replace_unsure`: a confident answer replaces the
  library's unsure one; `off`: only with L2 on).
- **data**: train-only sources and their weights, the questions taught, and `rebalance` (subsample the dominant value
  of an axis to `max_share`, D60).
- **model**: LoRA knobs within fixed bounds (`vlm/key.py CONFIG_BOUNDS`); the base is the exam's.

**Novelty (D51).** Its own layer, `vlm`: `layerOf` returns `vlm` when the change touches `vlm/config.json`; the
JSON-only rule does not apply (a learned model, not a knob); at most `per_gen` a generation; it never counts as the
generation's second day-side or night-side candidate, and a VLM candidate changes nothing else. The dossier says what
the skill can do, its budget and the honest prior (below).

## The gen-level training job (shared with the hand skill)

`stage/round.py` runs one **skill phase** before a candidate's day: for each learned skill whose exam key is on and
whose config the candidate carries (`vla/config.json`, `vlm/config.json`), its job module's `run_for_round` (the same
contract: `None` = not this skill; `rounds/<id>/<skill>.json` ok; `rounds/<id>/<skill>-invalid.json` = screened out).
The day is keyed by every skill's checkpoint sha (`day_key`). For the look skill (`vlm/job.py`):

1. **cache**: keyed by the sha256 of the normalised `vlm/config.json` and the base's sha256. A promoted VLM
   candidate's config reuses its adapter: no job, no spend.
2. **data**: `vlm/data.py` builds the distillation set from the lineage's own train cells and the earlier lineages'
   train cells (below) and its manifest (`vlm/manifest.py`: every cell through `night/trainset.py cell_problem`,
   every file by sha256; anything else is a `LeakError` and the job is refused). Held-back train scenes (hash of
   `scenario#seed` mod `holdback_mod`: rehearsals replay a day's scenes, so every replay lands in one split) never
   enter training; they are the offline eval.
3. **diversity** (D60, measurement and the config's rebalance): effective number per axis (task, condition,
   profile, scene, lighting, question, source, cell) with `night/diversity.py`, and Vendi over the frames with the
   pinned DINOv2-small (`night/embed.py`) on the devbox's CPU slice (<= 512 frames). Logged in `vlm.json` and
   `checkpoints.json`.
4. **train**: the dataset (JSONL + JPEGs, a tarball by sha256) and the code go to the run's S3 prefix
   (`s3://exowatt-jane-hegemon-archive/sagemaker/vlm/<run>/<cand>/`); `vlm/sm/submit.py` creates the training job
   (role `jh-vlm-sagemaker`, the pinned image by digest, network isolation on: the base comes in as an input channel
   from the models store's S3 copy, never from the internet), `vlm/sm/submit.py wait` polls it to its end.
5. **evaluate**: the job itself scores the held-back train frames at its end (`evaluate.json`), for the tuned model
   **and the untuned base** (zero-shot, the same prompt): per question balanced accuracy against the label's argmax
   (Jev's answer or ground truth), AUROC (yes/no questions), ECE, coverage at 95 % precision, the share at p >= min_p
   and its agreement, per condition and on ground-truth rows separately (FailBench: tuned failure detectors overfit
   and drift; the base is the bar). **Only the questions where the tuned model beats the base are enabled**
   (`enabled` in `vlm.json`); the hook judges those, the base answers the rest. Leave-one-scene-out needs a second
   scene (today every train cell is the P4a lab), so v1 reports per condition.
6. **register**: `vlm/sm/finalize.py` downloads the adapter, checks its sha256 against the job's own record, stores it
   by sha in `/data/jane-hegemon/models/<run>/vlm/<config sha16>/<sha256>` (read-only, `index.jsonl`, `checkpoints.json`)
   and copies it to the archive bucket (`models/` prefix, the same key); `rounds/<id>/vlm.json` records the job, the
   manifest, diversity, eval, cost.
7. **meter**: `BillableTimeInSeconds x` the on-demand price of the instance, read at job end (`vlm/sm/config.py
   PRICES`, checked against the AWS Pricing API when reachable), into the round's `overhead_usd`, the `vlm-train`
   event and `scripts/spend.py`'s `vlm_train` category. Every job is tagged `jh:campaign` (the lineage's, or `jh-vlm`
   for smokes), `jh:run`, `jh:candidate`, `exowatt:project=jane-hegemon`.

**If the job fails or overruns, the candidate is invalid** (`rounds/<id>/vlm-invalid.json`, screened out like a D28
no-change round: no day, no night, no dev, never a score). Same reason as D59: without its adapter a VLM candidate is
the champion plus an unused file; measuring it would re-measure the champion at full price and could promote a skill
that never ran. An invalid candidate costs only its job. A failed **load at run time** (a lane box that cannot load the
model) is different: the skill abstains in that cell (counted, `look_abstain`), the decision stays the library's, so
a broken box can only hurt the candidate, never help it.

## How it is used at run time

**In front of Jev (the judge).** `floor/vlm.py` `LookSupervisor` (the shared hook chain: `floor.escalation` ->
`floor.vla` -> `floor.vlm`, each exactly its parent without its spec key) wraps crystal's L1 calls (`_timed`). When
the library's answer to a question of a `settle.kinds` kind is unsure (crystal's own test: what L2 on would hand to
Jev, the D43 tally), the hook asks the look skill the same question on the same frames. An answer at
`p >= settle.min_p` replaces the library's answer, marked confident (src stays L1; the call record carries
`look: {q, choice, p, ms}`), so Jev is not asked. Below `min_p` the library's answer stands and Jev is asked as
before (L2 on), or the library's unsure answer applies (L2 off). With `l2_off: replace_unsure` this also works with
L2 off, where it changes what the robot does; with `off` only Jev calls are saved.

**On a library's request (the wire).** A library may ask a question itself. Python libraries call
`self.sup.look(question, fresh=False)` -> `{"choice", "p", "probs", "age_s"}` or `None` (no skill in this cell, or
it abstained): the latest cached answer (background questions), or with `fresh=True` an inline ask on the frames of
the library call in progress. The Rust library asks through the routine bridge (jane-lib PR #9, 0a2430e):
`RoutineRequest::AskLook(AskLook { question: LookQuestion, fresh })` (wire op `ask_look`; `look` is the routine's own
re-perception request) -> `RoutineReply::LookAnswer(LookAnswer { question, answer: Option<LookChoice>, p, age_s })`,
with `LookQuestion` and `LookChoice` closed enums of exactly `vlm/key.py`'s words (a choice outside its question's set
is a wire error) and `jl_skills::look::ask` as the one-line helper; `python/bridge.py` answers it from `sup.look`.
A fresh call runs inside the library's timed call, so its latency is the library's (the 50 ms gate). Without the skill
hook the answer is `None` (`answer: null`): a library that asks never breaks a lineage without it.

**Latency: what runs inline and what runs in the background.** The research estimates a 2B prefill at 15-45 ms on
the lane GPU (RTX PRO 4500); our frames are a quarter of its 512 px pixels. The rule:

- **Inline** (`serve.inline`, default `monitor`, `hand`, `next`, `go_on`): the judge calls in front of Jev. They run
  only where the library was unsure (a minority of questions) and are timed into `l1_ms`, so the existing gate (the
  median over cells of `l1_ms_p95` <= 50 ms, `scoring.json`) holds them to it. A question goes inline only if its
  measured p95 on the lane GPU (3 frames, 256 px, warm) is under `decision_p95_ms`; otherwise it moves to the L2 slot
  (L2 on only: it replaces the Jev call, its latency charged in robot time like Jev's).
- **Background** (`serve.background`, default `where`, `placed`): asked every `background_every`-th monitor tick
  after the tick's own answer, cached with the frame time; the latency is reported (`look_ms_bg_p50/p95`), not in
  `l1_ms`, because nothing waits for it.
- **Library reads** (`sup.look(q)`): the cached answer (choice, p, age); a dict read, microseconds, inside the gate.
  A library that wants a fresh inline answer may ask for it (`fresh=True`); that call is timed into `l1_ms` like any
  of its own work.
- `label`: background only, base model, on a library's request; never inline.

The row adds `look_calls`, `look_settled` (questions it settled without Jev), `look_abstain`, `look_ms_p50/p95` and
`look_ms_bg_p95`. The smoke's measured numbers set the key's lists before the freeze.

**MuJoCo cells** have no camera images (D33, D43): the skill abstains there, as the hand checker does.

## The Veil

The model is not Jane, but its outputs reach Jane's logs, so:

- Jane sees `skill: look` and the question and choice words of the enum above (the supervisor's own action words
  and plain yes/no), never a model, base, adapter, dataset, training or lab word; the `label` question's text answer
  goes through `veil.core.lint` before it is logged or returned, and a hit is dropped (`look_filtered`).
- The model's prompts are internal (they never reach Jane), but they are written from the Jev question texts, which
  are already Veil-clean; `vlm/key.py` lints them in a test anyway.
- `vlm/config.json` is a Jane harness file: CI's Veil lint and the pack lint apply.
- The training set never enters Jane's night workspace.

## The data (train split only)

| source (config name) | what | where |
|---|---|---|
| `jev` | Jev's typed answers with the frames they were asked on (`jev_calls.jsonl` rows src `l2` with `log` -> `crystal_frames/`) | train cells of every lineage: `runs/lineage-*/shared/day-*`, `runs/lineage-*/rounds/*/shifts/day*`, night rehearsals of train orders |
| `jane` | Jane's realtime decide answers (src `l2j`), with the frames of that decision point | same |
| `gt` | the lab's ground truth on train cells at each logged frame's time (`trace.json`: the item's region and speed -> `where`, `placed`; the hand events `chaos_tick` hand .. hand_done -> `hand`: yes 0.5 s inside a window, no 1 s away from every window, the edges unlabelled, only in cells with hand events), also on frames of L1 answers (logged every 6th) | same |
| `teacher` | an offline Opus relabel of train frame-sets, kept only where it agrees with the ground truth (below) | frames already in a built set |

**Never**: dev, guard, held-out or first-time cells (their seeds, tokens and task ids, `night/trainset.py
cell_problem`), anything under `/data/jane-hegemon/sealed`, the Vault, the night's own workspace. L1 answers are
never labels (the student's own answers), only their frames with ground truth.

`vlm/data.py` builds the set (`python3 -m vlm.data build --into DIR`, `stats --dest DIR`); `vlm/manifest.py` checks
it. A cell counts only on its spec: real path (links resolved) without a split word, not under the sealed dirs or
the Vault, spec split train and phase day or rehearse, `cell_problem` clear for the exam **and** for the cell's own
lineage's exam, not P1 and not a first-time task. Ground truth: the `trace.json` entry nearest the frame's time
(|dt| <= 0.15 s); regions `air` -> gripper, `dish` -> source, `boat` / `boat_rim` -> target, `bench` -> bench,
`floor` -> unseen; placed = in the boat and still (< 5 mm/s). The labels follow geometry, so a ball the gripper
lowers into the boat is already `target`.

**The set as built (Nov 18, default config, lineages 1-3):** 4,410 train cells. The scan refused 4,663 dev and
399 guard shift cells by path, 639 lineage-1 cells by `cell_problem` (their seeds are outside lineage 4's per-cell
train blocks), and 186 voided, superseded or unfinished cells. That gives 53,480 train and 8,796 held-back examples
(553 whole cells), 92,754 frames, 1.07 GB. Ground truth is 99.5 % of it: 26,603 `where` and 26,603 `placed`
examples. Jev and Jane together give only 274 train examples: `hand` 126, `monitor` 97 and `next` 51 (17 Jev, 34
Jane). There are no `go_on` examples, because no Jev accept rows were logged in train cells. Train cells hold 188
Jev / Jane rows with frames in all; most Jev calls ran in dev cells, and those never count. Every cell is the P4a
bench, so the scene and lighting axes are at 1.0, while conditions are 19.8 of 21. The Vendi score over 512 top
frames is 41.

**Honest holdback.** Rehearsals replay the day's (scenario, seed) many times, so holding back by cell path put the
same initial scene in both splits (all 84 held-back scenes also had train cells). `vlm/manifest.py` now holds back
whole scenes: `int(sha256(f"{scenario}#{seed}")[:8], 16) % holdback_mod == 0` (the cell id only for a cell without
them, counted). The manifest records `holdback_by: "scenario#seed"` and `verify` refuses a scene in both splits;
manifests without `holdback_by` keep the old cell rule. The train cells hold only 84 distinct scenes (18 held back
at mod 7), so the offline eval is small.

**Teacher relabel (`teacher`, `vlm/label.py`).** Jev and Jane answers are too few to teach `monitor`, `hand` and
`next`. Opus 5.5 (the realtime model, through `floor.realtime.Gateway`, effort `low`: 8 of 10 probes agreed with the
ground truth at low, 7 of 10 at medium, for less money) labels frame-sets that are already in a built set: one call
per frame-set, the three stored 256 px JPEGs as they are, a system prompt written from Jev's MONITOR_Q / DECIDE_Q
texts, strict JSON out (monitor probabilities, hand p, where, placed, and next at decision points), validated
against the enum (a malformed reply is asked again once, then skipped). The selection is stratified by condition
(hand / steal / block x2, moved things x1.5), 40 % decision-point frames, the rest even over the ground truth's
`where`, spread over cells, deterministic. A label is kept only when its `where` and `placed` match the ground truth
of the same frames (`--teacher-agree occluded` also keeps a frame-set where the teacher sees a hand and calls the
ball hidden). `vlm.data build --labels FILE` turns kept labels into `teacher` examples of the frame's own cell, so
they land in its split; the manifest lists the file by sha256.

As run on Nov 18: 3,658 frame-sets (3,000 stratified + 658 decide-row frames for `next`), $29.84 (+ $0.18 probes),
about $0.008 a call, no malformed reply. Agreement was 61 %: 89 % when the ground truth says `source`, 85 % `gripper`,
but 11 % `target` and `bench` (at 256 px the teacher calls a ball in the boat `source` or `gripper`). The strict rule
drops the frames with a hand in them, because the hand hides the ball. Set v2 (`9525ba2c`, strict): 10,227 train /
2,285 held-back examples, teacher 1,802 monitor + 1,802 hand + 375 next in train. Its minority classes stay small
(hand yes 13, PAUSE 13, WAIT_CLEAR 8). The `occluded` variant (`88893689`) has about 100 of each.

## Diversity (D60)

The look skill's data is one lab and one task family today (P4a, plus the first-time tasks' train cells once they
graduate). Before every job: effective number per axis (task, condition, profile, scene, lighting, question, source)
and Vendi over the frames (pinned DINOv2-small), logged with the adapter; `rebalance` caps the dominant condition (by
default `nominal`, which holds most frames). The offline eval reports agreement per condition, so a skill that only
learned the nominal room shows it.

## Terms

The labels are Jev's (TypeSafe System One) and Jane's (Claude Opus via Bedrock) answers. Training a small internal
robot-perception skill on them is fine: Anthropic's terms bar using outputs to build competing models, which this is
not (research brief, Nov 18).

## The honest prior

Jev itself agrees with ground truth well but not perfectly (its `hand` on train cells is noisy around the
hand-block windows), and a 2B model distilled from a few thousand teacher and Jev answers on one bench will copy their
mistakes and learn the room. The bet is narrow: settle the easy unsure questions (most of them are nominal monitor ticks the library
was not sure of) faster and cheaper than Jev, and give first-time tasks a judge that has seen more than one routine's
frames. The offline eval on held-back train frames is reported before any day runs, and the selection gates (LLM
calls, the 50 ms gate, dev) decide.

## The model as built (worker `model`, measured Nov 18)

**Bases** (`vlm/base.py fetch`: the Hub snapshot at a pinned commit, only what loading needs, every safetensors file
checked against the Hub's LFS sha256, packed as one deterministic tar with one directory `<name>/`; the same command
on the devbox and on the GPU box gave the same sha256). Stored read-only in `/data/jane-hegemon/models/vlm-base/`
(`bases.json`) and at `s3://exowatt-jane-hegemon-archive/sagemaker/vlm/assets/bases/<sha256>.tar`. Apache-2.0.

| name | Hugging Face id @ revision | tarball sha256 | bytes |
|---|---|---|---|
| `qwen3.5-2b` | `Qwen/Qwen3.5-2B` @ `15852e8c16360a2fea060d615a32b45270f8a8fc` | `bff7c59a847820d3c47315836107c11251eb6a328d6935258a9c0ad0e4694183` | 4,571,228,160 |
| `qwen3.5-0.8b` | `Qwen/Qwen3.5-0.8B` @ `2fc06364715b967f1860aea9cf38778875588b17` | `9cf1e3478021e482643f26d5cac02f6b1f4da0f3c559770782abeda65f7f5965` | 1,769,932,800 |

**The readout** (`floor/vlmnet.py`, shared by training and serving). The images (in `cams` order), then
`vlm.key.prompt(q, ctx, cams)` in one user turn, the chat template with the assistant turn opened and thinking off;
the answer is one letter (`A`..`H` are single tokens), p = softmax over the question's letters at the last position,
one prefill, no generation (`label` only: the base model, at most 16 new tokens, Veil-linted, about 4 s, background).
Frames are the logged ones (256 x 192, JPEG q88); `prep` makes a live frame identical (the logger's resize and JPEG
round trip, tested pixel-exact), and the processor never upscales them: 48 visual tokens a frame, 154 tokens for one
camera, 266 for three. Questions the adapter was not taught (`obstacle`, `label`, anything not in its `look.json`)
are answered with the adapter disabled.

**Training** (`vlm/train/entry.py`, the same script on SageMaker and on the box). LoRA r16 / alpha 32 / dropout 0.05
on the language model only (`targets` attn: the full- and linear-attention projections; attn_mlp: also the MLPs),
vision tower frozen, merger trainable only with `tune_connector`; soft-target cross-entropy over the question's
letters at the answer position times the row weight; AdamW, cosine with 3 % warmup, seed 61, bf16 weights with fp32
adapters. Outputs: `adapter/` (+ `look.json`: questions, cams, px, config and base sha), `adapter.sha256`
(sha256sum lines, the form `vlm/sm/finalize.py` verifies), `metrics.json`, `evaluate.json` (tuned and base tables per
question: n, agreement, balanced accuracy, AUROC for yes/no questions, ECE over 10 bins, coverage at 95 % precision,
share and agreement at p >= `min_p`; per condition; ground-truth rows apart; `enabled`; GPU latency).

**SageMaker validation** (`jh-vlm-smoke-vlm-model-val2-t-98c9926cbe`, ml.g5.xlarge on demand: ml.g6.xlarge had no
capacity, spot or on demand, for 15+ min): the pinned DLC (torch 2.11, transformers 5.13.1) with network isolation
ran the entry end to end on the 0.8B base and a 250-row set: channels unpacked, 32 steps in 124 s, 7.4 GB peak, the
adapter verified by `vlm.sm.finalize`; 375 billed seconds, $0.15. The image ships `tilelang`, which breaks
flash-linear-attention's import there; the entry hides it (fla's Triton kernels are used). Wheels vendored in the code
tarball: peft 0.21.3, accelerate 1.16.0, fla-core / flash-linear-attention 0.6.0, einops 0.8.1.

**Recipe measurements** (GPU box, set `104cfbec`, at most 3,000 training rows a question = 6,274 rows, 2 epochs, 786
steps, about 20 min each; held back at most 600 a question; balanced accuracy tuned / untuned base, coverage at 95 %
precision):

| run | placed | where | next (n = 9) | trainable | peak |
|---|---|---|---|---|---|
| 2B, attn | 0.972 / 0.691, cov 1.00 | 0.730 / 0.197, cov 0.77 | 0.33 | 7.4 M | 12.5 GB |
| 2B, attn, `tune_connector` | 0.935, cov 0.96 | 0.575, cov 0.48 | 0.33 | 32.6 M | 12.7 GB |
| 2B, attn_mlp | 0.961, cov 1.00 | 0.788, cov 0.79 | 0.50 | 16.8 M | 14.7 GB |
| 0.8B, attn | 0.950 / 0.500, cov 1.00 | 0.700 / 0.200, cov 0.70 | 0.33 | 5.5 M | 7.7 GB |

A trainable merger lost on both ground-truth questions at the same budget, so `tune_connector` stays false. All
linear layers (`attn_mlp`) won on `where` (+5.8 points) and lost 1.1 on `placed`. The held-back `hand` (17 rows, all
"no"), `monitor` (14) and `next` (9) rows are too few to call; the untuned 2B answers "yes" to `hand` on every frame.

**Latency on the lane GPU** (RTX PRO 4500, idle, warm, 200 calls, synchronised; LoRA loaded, frames prepared from a
640 x 480 array, `vlm/bench.py`). The eager prefill was launch-bound (about 1,500 kernel launches for about 10 ms of GPU
work), so serving replays the decoder and the vision tower from CUDA graphs; graph vs eager on 300 held-back rows:
99.7 % the same choice, |dp| p99 0.031, no answer crossed p = 0.85.

| p50 / p95 ms, 256 px | 1 camera, 1 question | 1 camera, 2 | 3 cameras, 1 | 3 cameras, 2 |
|---|---|---|---|---|
| 2B, CUDA graphs | 26.5 / 26.7 | 35.6 / 35.8 | **36.9 / 37.2** | 58.3 / 58.7 |
| 2B, eager | 58.6 / 59.1 | 62.0 / 62.3 | 63.5 / 64.0 | 74.6 / 75.0 |
| 0.8B, CUDA graphs | 20.3 / 20.5 | 25.6 / 25.8 | 26.7 / 27.1 | 39.8 / 40.2 |

At 512 px (for the record) the 2B with three cameras takes 76.8 / 77.5 ms. The 2B serves one question on three frames
inside the 50 ms gate on an idle GPU, with about 4.3 GB of GPU memory; two questions at once do not fit, and a lane box
running Isaac next to it will be slower. vLLM was not tried (it pins its own torch, and the Isaac venv is never
changed).

## The end-to-end smoke (Nov 18, vlm-l4)

Two candidate rounds through the real code path, `python -m vlm.job run` (the round's skill phase without the day):
config `{}` (the defaults), the train-only set built by `vlm.data` (all lineages, scene holdback, the teacher labels
kept by the `occluded` rule, at most 3,000 rows a question, 600 held back a question), one SageMaker training job
(`ml.g5.xlarge` on demand, the pinned DLC, network isolation), finalize and register by sha256. Both finished `ok`;
every question was enabled (the tuned model beat the untuned base on held-back scenes).

| | smoke 1 | smoke 2 (the registered key's defaults) |
|---|---|---|
| job | `jh-vlm-smoke-vlm-e2e-g0-vlm-t-060a7b4a77` | `jh-vlm-smoke-vlm-e2e2-g0-vlm-t-d658ba22e4` |
| LoRA targets / hand ground truth | attn / no | attn_mlp / yes (the lab's hand events) |
| training rows (train / held back), cells | 10,512 / 2,285, 2,766 / 689 | 11,503 / 2,413, 2,788 / 691 |
| frames | 26,089 | 28,527 |
| billed | 2,903 s = **$1.14** | 3,461 s = **$1.35** |
| adapter sha256 | `74a2bd01a403…` | `61f83acb48fb…` |

Held-back scenes, the tuned model / the untuned Qwen3.5-2B (smoke 2): balanced accuracy, AUROC (yes/no questions),
coverage at 95 % precision.

| question | n | balanced accuracy | AUROC | coverage @ 95 % precision | truth |
|---|---|---|---|---|---|
| `placed` (ground truth) | 600 | **0.879** / 0.711 | 0.977 / 0.757 | 0.943 / 0.007 | 82 yes |
| `where` (ground truth) | 600 | **0.672** / 0.250 | | 0.052 / 0 | 5 classes |
| `hand` (ground truth + teacher + Jev) | 600 | **0.681** / 0.501 | 0.998 / 0.540 | 1.00 / 0 | 36 yes |
| `monitor` (teacher + Jev) | 467 | **0.666** / 0.333 | | 1.00 / 1.00 | 6 PAUSE, 14 ABORT |
| `next` (teacher + Jev + Jane) | 146 | **0.454** / 0.250 | | 0.918 / 0.411 | 130 RETRY_STAGE |

Against the LLM itself on ground truth: Opus 5.5 (the teacher, effort low, the same 256 px frames) agreed with the
lab's ground truth on `where` 62.7 % of 3,658 frame-sets (bench 11 %, target 19 %) and on `placed` 88.1 %; the tuned
2B agrees 76.2 % and 93.3 % on the held-back scenes (different frame samples: indicative, not paired). On `monitor`,
`hand` (in part) and `next` the labels are the teacher's and Jev's own answers, so "beats Jev" cannot be measured there
yet: those questions need ground truth (hand now has it) or a paired Jev-vs-skill check on dev before they are
trusted. The minority classes are still thin (PAUSE 6, ABORT 14, the non-retry `next` choices 5-6 each).

**On the lane GPU** (RTX PRO 4500, `jh-jh-vlm-1`, smoke 1's adapter): `stage/box.py install_skill` copied and checked
both tarballs by sha256 and unpacked them (42 s, the 4.5 GB base included); `floor.vlm.load_look` loaded them in 6.5 s;
`LookSupervisor` (over the stub crystal: no sim) settled unsure library answers on held-back frames: monitor 91 of 120
at p >= 0.85 (95.6 % agreed with the label), hand 119 of 120 (98.3 %), next 0 of 120 (its p never reached 0.85: those
stay with the library or Jev). Inline look time p50 / p95 **35.8 / 40.0 ms** (one question, three cameras).

**SageMaker serverless image probe** (worker `probe`): Qwen3.5-4B SFT LoRA through serverless customization accepts
image rows (the sequence lengths match the tokenizer count with 70 image tokens a frame); 22,879 tokens = $0.011
(docs/operations/vlm-sagemaker.md). Serverless Inference is CPU-only: serving stays on our GPU boxes.

## The archive

Adapters by sha256 in the models store (`/data/jane-hegemon/models/<run>/vlm/...`) and the archive bucket (`models/`);
the pinned base tarball in `/data/jane-hegemon/models/vlm-base/<sha256>` and
`s3://exowatt-jane-hegemon-archive/sagemaker/vlm/assets/bases/<sha256>.tar`; datasets by sha256 under the run's
`sagemaker/vlm/` prefix; every job's record (request, describe at end, billed seconds, price, eval) in `vlm.json` and
`/data/jane-hegemon/vlm/jobs.jsonl`.

## Night distillation (v2, built: D67)

Status: **built** (Nov 19, worker `vlm-distill`, Feads `robot-q79`), off unless the exam has `night.vlm_refresh` and
a VLM candidate's `vlm/config.json` has `night.on`. Decision: [D67](../decisions/index.md).

v1 trains once per candidate, before its day. v2 lets Jane's night continue that adapter on the day's train shifts
(L2 -> L1 for the look skill), inside the night's GPU budget (D53), and ship it with the library through the existing
ship path (D34): same night, same rehearsal.

**Who controls it.** The exam key `night.vlm_refresh: {"max_min": 10, "max_usd": 0.5}` (it needs `vlm` and
`night.gpu_train`; with it `vlm/night.py` joins the exam digest). The candidate's `vlm/config.json` block `night`
(`vlm/night.py` check_config; refused by the pack lint without the key; never part of the trained config or its cache
key): `on` (default false), `epochs` 1-3, `lr` (default 1e-5, below), `batch`, `replay` 0-3, `max_rows`, `max_min`, `sources` (jev, jane,
gt). Jane decides whether to run it: her README gets a "The look model" paragraph and `bin/refresh-look` (once a night;
`--no-wait`, `--wait ID`, `--status`), in floor words.

**The set** (`vlm/night.py` build_set, on the driver, about 4 s for a day). The day's train cells only (`vlm/data.py`
cell_check on the night's shift dirs), their examples distilled: the lab's labels on every logged frame (`where`,
`placed`, and `hand` in cells with hand events) are kept; a Jev or Jane answer to a question the lab labels on that
frame is kept only if it agrees, and then carries the label; the other answers (`monitor`, `next`, `go_on`, `hand`
without a label) carry Jev's (Jane's). The scenes the candidate's job held back (its manifest's `holdback_mod`) are the
**day slice**, never trained on. **Replay**: `replay` x the day's rows from the candidate's own job set (train rows
only, never today's cells), with the weight each had there. The **fixed held-back set**: at most 300 rows a question of
the job set's `holdback.jsonl`, the same rows every night. Both dirs pass the frozen `vlm/manifest.py` checks
(`build_manifest` + `verify`: every cell re-checked against the exam) before anything leaves the driver.

A lineage-3 day (`day-41267e1c3961`, 84 train cells, 18 of them in held-back scenes) yields 1,164 training rows
(`where` 512 and `placed` 512 labels, `hand` 80 labels + 8 Jev answers that agreed (6 that disagreed were dropped),
`monitor` 25 and `next` 9 answers), 1,164 replay rows, a 280-row day slice (`where` / `placed` 131 each, `hand` 11,
`monitor` 5, `next` 2) and a 1,346-row fixed set. The three lineage-3 days give 1,160-1,420 training rows each, about
95 % of them labels: the answers alone (60-90 a day) would not carry a refresh, as the vlm-l4 finding said.

**The refresh** (`night/lookrefresh.py` LookRefresh, polled with the rehearsal and GPU-job services). A lane box from
the night's GPU budget (the D53 runner: our own boxes, the most free GPU memory, at least 12 GB), the run time capped
by the key (`max_min` of training; set-up included, at most `max_usd` of box time at the box's $/h) and by the night's
deadline; the base and the CURRENT adapter installed by sha256 (`stage/box.py install_skill`); `python -m
vlm.nightjob` in the Isaac venv under `timeout` (our code; the vendored peft / accelerate / fla wheels in the upload):
the current adapter scores the day slice and the fixed set, a LoRA continuation trains (`vlm/train/entry.py` build +
train_loop, micro-batch 4, cut at the deadline), the refreshed adapter scores the same rows, and the adapter comes back
with its `adapter.sha256`. No SageMaker: Qwen3.5-2B LoRA training fits a lane GPU (10.6 GB peak).

**The ship rule** (`vlm/night.py` decide, pre-registered). On the day slice the refreshed adapter must win at least
one question by the `enabled` rule (`vlm/train/metrics.py`: enough rows, two classes of at least 5, higher balanced
accuracy, no lower coverage at 95 % precision) and lose none by the same rule reversed; on the fixed held-back set no
question may fall in balanced accuracy by more than max(1 point, one answer of its smallest class) or in coverage by
more than 2 points. Otherwise the current adapter stays.

**The ship path.** A kept adapter is stored by sha256 under `<models>/<run>/vlm-night/` with its record (parent,
root = the candidate's trained adapter, base, config sha, the decision), and the driver writes `lib/models/look.json`
(`{"format": "jh-look/1", "look_model": <sha256>}`) into Jane's library. Every cell a library runs (rehearsals, then
dev, guard and held-out after it ships) runs with the adapter that file names (`stage/round.py` run_cells ->
`vlm/night.py` library_look: only under the key, only for a candidate whose trained adapter is the record's root, the
tarball re-hashed; a pointer to an adapter no refresh kept is refused). A night ships a library with a pointer only if
the pointer names a kept refresh (`night/run.py`, the D34 ship check). Deleting the file goes back to the morning's
adapter; the floor hook (`floor/vlm.py`, frozen) is unchanged: it gets the adapter through the spec, as before.

**Time and memory on the lane GPU** (g7.8xlarge, RTX PRO 4500 32 GB; lineage 3's day-41267e1c3961; Nov 19):

| run | rows | training | job wall | GPU |
|---|---|---|---|---|
| idle box, `lr` 1e-4 | 2,328 | 146 steps in 129 s (18 ex/s) | 4.5 min (load 9 s, scoring 1,626 rows 71 + 61 s) | 10.2 GB peak allocated, 11 GB on the card |
| 4 Isaac lanes running, `replay` 2, `lr` 5e-5 | 3,492 | 160 of 219 steps in 294 s (8.7 ex/s), cut at its deadline | 8.6 min (scoring after 151 s) | 10.1 GB peak; the card at 31.3 of 31.9 GB |
| no training (control) | - | - | 2.1 min | 4.8 GB (scoring only); before = after exactly |

So the refresh fits next to about 4 Isaac lanes on a 32 GB card, at half speed, and not next to 6. The job asks for
12 GB free (`JH_LOOK_MIN_GPU_GB`) and is refused, in floor words, when no box has it. At the key's $0.5 on a $2.02/h
box the training budget is 293 s (`max_usd` binds before `max_min`); $0.75 would let the full 10 minutes run. The
crystallizer skills (Python and Rust) say when to run it and to start it in the background in the first 10 minutes;
a candidate that turns it on must budget it in its `## Night time plan` (pack lint).

**Smoke (D67, Nov 19).** `night/smoke_vlmdist.py`: real nights (bubblewrap sandbox, rehearsal service, the refresh on
the lane box, Isaac rehearsals) with a scripted agent, a temp lineage-4 exam copy with the key and a relaxed ship path,
and vlm-l4's smoke-2 adapter (`61f83acb…`) as the candidate's skill.

- Night 1 (`lr` 1e-4, the first default): the refresh ran (4.7 min, $0.16) and the rule **kept the current adapter** (day slice: losses
  on `placed` and `where`; fixed set: worse on `monitor`, `next`, `where`). Jane's answer and the README paragraph
  are Veil-clean. The night's rehearsal hit the hard cap (23 of 24 orders) and did not ship.
- Night 2 (`--force-ship`, `lr` 5e-5, `replay` 2, the rehearsal started 90 s after the refresh): the rule again said
  keep (fixed set: `monitor`, `placed`, `where`); the smoke kept it anyway to run the ship path. The pointer reached
  Jane's library, rehearsal 2's new arm ran with the refreshed adapter `0ff88c92…` (old arm: `61f83acb…`), the
  night shipped the library with the pointer, and the shipped library resolves to the refreshed adapter for the next
  phase (`vlm/night.py` resolve: "refreshed").
- The refreshed adapter loads in `floor/vlm.py` on the lane box (`load_look` 10 s; inline look p50 39 ms, p95 43 ms;
  settled 220 of 360 held-back answers at 0.99-1.0 precision, the same as the current adapter).
- Controls on an idle box (the same set): no training gives before = after exactly (scoring is deterministic);
  training on the job's own replay rows only, at `lr` 1e-4, loses `where` (fixed 0.65 -> 0.59) just as the day's
  rows do, so the loss comes from restarting the optimizer on a converged adapter, not from the day's data. At
  `lr` 1e-5 (2,328 rows, 130 s) `where` wins on the day slice (balanced 0.65 -> 0.68) and rises on the fixed set
  (0.65 -> 0.69), `hand` (0.70 -> 0.80) and `placed` (0.90 -> 0.91) rise, and only `monitor` falls (0.65 -> 0.52:
  two of the five PAUSE answers), which the rule counts as a regression, so it still keeps the current adapter.
  The default `lr` is now 1e-5. Those two PAUSE answers flipped in every run at every `lr`: `monitor`'s rare classes
  are what a refresh puts at risk, and the rule protects them.
- A day adds about 10 % new rows to an adapter trained on 11,500. The honest prior: a one-day refresh rarely ships;
  the rule is what keeps it from shipping a worse one.

**Two lane faults the smoke found (D61, Nov 19).** (1) Fixed: the lane bundle had no `vlm/key.py`, so every lane's
look skill failed to load ("'NoneType' object has no attribute 'LETTERS'"), and the Isaac venv has no peft /
accelerate / fla: `stage/box.py` now ships `vlm/key.py` in the bundle and `install_skill` installs the vendored
wheels in `~/jh/pydeps`. (2) Fixed by [D76](../decisions/index.md) (next section): every lane process loaded its own copy
of the model (about 5 GB of GPU memory on top of an Isaac lane's 3-5 GB), while the fleet plans 5 GB a lane, so on a
32 GB card most cells of a VLM arm ran without the skill ("CUDA out of memory" in `load_error`) and were scored anyway.

## A VLM arm's lanes: one look server per box, and no cell without its skill (D76, Nov 19)

The D67 smoke found the look skill missing in most cells of a VLM arm: every episode (a process of its own) loaded its
own copy of the model, and six copies do not fit on a 32 GB card next to six Isaac lanes. Those cells ran without the
skill and were scored as if the candidate had its change. [D76](../decisions/index.md) fixes the measurement and the
capacity.

**Fail closed (the measurement).** A cell of an arm whose candidate has the look skill (its spec carries `floor.vlm`)
that ran without the skill is apparatus, never the candidate's score:

- `floor/vlm.py` records in the shift's `vlm` block whether the skill was there: `loaded` (true/false, decided when
  the shift starts), `load_error` (it did not load: out of GPU memory, no look server, missing deps) and `unavailable`
  (a call failed for any reason other than its input: a CUDA error, the server gone). A frame or question the skill
  cannot answer (no top camera) stays an ordinary abstain. The robot always goes on with its library.
- `stage/lanes.py` (`look_problem`) makes such a cell `valid: false`, `invalid_reason: "apparatus: look skill
  unavailable: <cause>"`, and retries it like a lost box (`max_attempts`). A shift that kept no `vlm` record at all
  counts too. MuJoCo cells are exempt (no images there: the skill abstains by design).
- The row carries `look` {loaded, via, adapter, server_pid, asked, settled, bg_asked, abstain, errors, ms_p95,
  bg_ms_p95, problem} and `look_invalid_attempts`; the arm-complete event carries `look_cells`, `look_loaded`,
  `look_invalid` and `look_lost_attempts` (`stage/round.py look_counts`); the exam diagnostics report `look-skill`
  (warning when an arm ends with such invalid cells, info when retries recovered them, critical if a valid row of a VLM
  arm ever says the skill was not there).
- Rows of every other arm are unchanged: no `look` field, the same validity, the same launch script.

**One look server per box (the capacity).** `floor/lookserve.py`: one process per lane box, per base model and lane
bundle, holds the base model once and every adapter in use (peft multi-adapter: an adapter is about 35 MB), and the
episodes ask it over a Unix socket (`~/jh/look/<base sha8>-<bundle>.sock`).

- A VLM lane's `lane.sh` runs `python -m floor.lookserve ensure` before its batch (one starter per box under a flock;
  the others wait for it and register their adapter). The episode connects when its shift starts. Without the server
  the episode records `load_error` and the cell is invalid (above), never silently degraded.
- Its answers are the in-process Look's answers. The client prepares each frame as `vlmnet.prep` would (resize to the
  trained size, JPEG q88) and the server decodes those bytes as they are; a test checks the pixels are identical. The
  server runs the same `vlmnet.Look.ask_many`. CUDA graphs are keyed per active adapter (and the vision graph too when
  an adapter tunes the merger), so one adapter's graph never replays for another. The processor's CPU work runs
  before the GPU lock.
- One GPU lock with priority: an inline question goes before a waiting background pair, which goes before a label.
  The time an episode waits for an answer (prep, socket, queue, GPU) is what `floor/vlm.py` adds to `l1_ms`, as
  before.
- The server is ours, but it is not a lane. Its pid sits under `~/.jane-hegemon/services/`, the fleet probe counts its
  GPU memory as a service (kept out of the per-lane mean), and `fleet lanes-stop` stops it. It exits by itself after
  20 minutes with no request and no client. A newer bundle starts its own server, so a lane never asks an older bundle's
  code.
- Capacity (`fleet/share.py`): with a service on the box, the lanes at their measured size (at least 4 GB each) plus
  the service must fit next to the headroom. A g7.8xlarge keeps **6 lanes**: 6 × 3.7 GB Isaac + 5.0-5.4 GB for the
  server, peak 30,400 MB of 32,623 in the proof below.

**The proof (Nov 19, one g7.8xlarge, train cells, L2 off, vlm-l4's smoke-2 adapter `61f83acb…`).**

| phase | on the box | VLM cells | valid | skill loaded (logged per cell) | invalid: look skill unavailable | silent (valid without the skill) | cells' `l1_ms_p95` median / max | background look p50 / p95 (cell medians) |
|---|---|---|---|---|---|---|---|---|
| A | a VLM arm on 6 lanes, plus a 10x synthetic inline stress on the server for 8 min | 12 | 12 | 12 | 0 | **0** | 13.1 / 27.1 ms | 151 / 455 ms |
| B | a VLM arm (3 lanes) and the champion arm (3 lanes) at once | 6 (+ 6 champion) | 6 (+ 6) | 6 (champion rows: no `look`) | 0 | **0** | 8.6 / 107.8 ms (champion 7.6 / 9.2) | 108 / 222 ms |
| C | option (b)'s configuration: a VLM arm on 3 lanes, a model copy per episode | 6 | 6 | 6 | 0 | **0** | 8.2 / 10.8 ms | 110 / 744 ms |
| D | D67's configuration: 6 lanes, a model copy per episode | 6 | 5 | 5 (6 attempts did not load) | 1 | **0** | 7.7 / 13.9 ms | |

One copy of the model on the GPU (5.0-5.4 GB) served all six lanes; peak GPU memory 30,400 MB of 32,623 (A) and
30,377 (B). The server's own errors: 0 of 1,808 requests. Phase D reproduces the bug with the fail-closed path on:
six attempts ran out of GPU memory, each ended `invalid (apparatus: look skill unavailable:
did not load: OutOfMemoryError: CUDA out of memory …)` and went back to the queue; five loaded on their retry, and one
cell (`v1:camera_noise/hard`) ended invalid with its cause. Before D76 all six would have been scored as the
candidate's.

**Latency under load: the inline gate.** Next to six Isaac lanes the GPU is about 90 % busy and time-sliced between processes.
One look forward then holds the GPU p50 90 ms / p95 212 ms (34 ms on an idle GPU). A low-rate inline probe (6 clients,
one question each about every 10 s, phase B) measured the round trip at p50 105 ms / p95 231 ms; queueing (wait p95
16 ms) and prep plus socket (about 10 ms) are a small part of it. A copy per episode is no faster. With half the lanes
(C), its background p50 is the same (110 vs 108 ms) and its p95 is 3.3 times worse (744 vs 222 ms), because each
episode captures its own CUDA graphs. So D61's per-question rule (a question runs inline only if the look's p95 is
under `decision_p95_ms` = 50 ms) was measured on an idle GPU and does not hold next to six Isaac lanes for any 2B
design. The scoring gate does hold: the median over cells of `l1_ms_p95` stayed at 8-13 ms (one cell 108 ms), because
inline asks are rare (5 in 24 VLM cells with the champion's library). A candidate whose library is often unsure would
ask more often. Moving inline questions to the background or the L2 slot is a change to the exam key (lineage 4's
`vlm.serve`) and is Hegemon's call.

**The night cutoff's survivors (also D76).** The night's cutoff (D42) stopped a lane by killing its leader's process
group. But GNU `timeout` moves itself into a process group of its own, so `timeout <batch>` and the batch under it
survived. The batch then booted a new Isaac server and ran the lane's next cell after its night had ended. `STOP` now
also signals every process of the lane's own session below its leader, each by its exact pid (collected before
anything is signalled). A box service the lane started, such as the look server, has a session of its own and is
left alone.
