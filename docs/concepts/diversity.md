# Data diversity (D60)

How varied are the tasks Hegemon authors, and the data Jane trains on? We answer with **effective numbers**, not raw
counts, after Scale AI Labs' *Measuring Robot Data Diversity* (Nov 17, 2026). Decision:
[D60](../decisions/index.md#d60-data-diversity-measured-as-effective-numbers-the-task-ledger-and-every-gpu-training-job-nov-18).

## The math (`night/diversity.py`)

There is one module, imported by the task ledger, the night GPU jobs and the VLA job (D59). It is plain Python
(numpy is optional) and Veil-clean, because Jane gets a copy as `bin/diversity.py`.

| function | what | known values |
|---|---|---|
| `effective_number(counts)` | Hill number of order 1: `exp(-Σ pᵢ ln pᵢ)` over the shares. It counts how many equally common groups give the same variety | k equal groups → k; one group → 1 |
| `vendi(vectors, center=False)` | the same idea over pairwise similarity: `exp` of the entropy of the eigenvalues of `K/n`, with `K[i,j] = cos(xᵢ, xⱼ)`. `center=True` subtracts the mean vector first, which image features need (Scale centres too) | identical vectors → 1; n orthonormal → n |
| `rebalance(items, axis, max_share, rng=0)` | the largest subsample where no group of `axis` holds more than `max_share`. Big groups are cut and small ones kept whole: fewer, more varied examples rather than more of the same. With fewer groups than 1/max_share the groups are evened out | 80/10/10 at 0.5 → 20/10/10 |
| `measure(items, axes, vectors=None)` | all of it at once: `{n, axes: {axis: {effective, distinct, total, largest}}, vendi}` | |

A list value (a task that needs two verbs) counts under each of its values. A Vendi score compares only sets embedded
by the same model.

## The task diversity ledger (`tasks/diversity-ledger.json`)

The ledger has one entry per task ever authored, the known task P4a included. It holds **authoring metadata only**,
read from each task's spec (setting, lighting, objects, goal, challenges):

| field | values |
|---|---|
| `verbs` | the actions the goal needs, from the ledger's `vocabulary`: place, stack, insert, hang, push/slide, open/close, hand-off, reorient/stand-up, pour, wipe, sort, fold, press/turn |
| `objects` | each object the robot acts on, challenge items included: `{class, colour, material, state}` |
| `scene_type` | lab bench, warehouse, factory floor, workshop, retail backroom, kitchen, office/clinic, greenhouse, utility room, home, outdoor |
| `lighting_label` | normal, dim, bright, variable (Scale's four labels) |
| `challenge_recovery` | the kit recovery the challenge calls for: look_again, regrasp, reorient, unstack, none |
| `status`, `lineage`, `batch` | ready / dropped / pending / in-exam / graduated (`sync` takes them from task.json `pool` and the exams); the authoring batch |

**Held-out tasks** are entered only in the sealed supplement `/data/jane-hegemon/sealed/diversity/heldout.json`
(dir 0700). They are never in the repo and never named where Jane or the drafter read. The computation merges both
and outputs **aggregate numbers only**. No task id, title or label of a set that holds a sealed entry is ever
printed. `labels` shows per-label counts of the public part only.

    python3 -m tasks.diversity check          # vocabulary, fields, one entry per package (CI: tasks/tests)
    python3 -m tasks.diversity sync           # status from task.json pool + the exams
    python3 -m tasks.diversity report [--write] [--json]
    python3 -m tasks.diversity labels         # public ledger only
    python3 -m tasks.diversity reseal [--dry-run]   # held-out entries -> sealed, returned ones back (the freeze runs it)
    python3 -m tasks.diversity unsealed       # public entries without a package (the freeze's post-check)

The report covers three sets: (a) every task ever authored, (b) the tasks that entered an exam (in-exam or graduated,
held-out included), and (c) the ready pool. It also gives each authoring batch. For each it shows the effective number
and the distinct count on every axis: task, verb, object (class), scene, lighting and recovery. Each task weighs 1, so
`task` is the task count and is never the weakest axis. `--write` puts this into
[lineages/FIRST-TIME.md](https://github.com/couplet-physical-ai/jane-hegemon/blob/main/lineages/FIRST-TIME.md), "Task
diversity". The lineage driver does the same whenever the aggregates change, and emits the console's
[`task-diversity` event](observability.md#task-diversity-d60).

**Target and steering.** This is a target, not a gate. Over the tasks in exams, the effective number should grow every
lineage on every axis: verb +1, object +2, scene +1, lighting +0.5, recovery +0.5, until an axis nears its vocabulary's
size. Every authoring batch names the weakest axis and authors toward it: at least half the batch adds a value on that
axis that is rare or absent among the tasks in exams.

**The contract.** Every new task adds its ledger entry in the same commit as its package
(`/data/jane-hegemon/briefs/first-time-contract.md`, "Task diversity ledger").

## Training-data diversity (lineage 4, `night.gpu_train`)

Before a night GPU training job runs, two measurements are taken. They are measurement only and never a gate:

1. **Labels** (`night/divjob.py`, on the devbox). These are the effective numbers per axis over the job manifest's
   frames, each frame weighing 1:
   - task, condition and profile from its work order's cell;
   - scene type, lighting label and verb from the ledger, by task;
   - clips (work orders).

   The manifest is already train-only (`night/trainset.py`).
2. **Pictures** (`night/embed.py`, on the GPU box). This is a Vendi score over embeddings of up to 512 frames (the top
   camera's, spread evenly over the clips). The score is computed over the frames (centred and raw cosine) and over the
   clips (one mean vector per work order). It runs as a pre-step inside the job's own bubblewrap sandbox:
   - no network;
   - the encoder bound read-only at `/opt/enc`;
   - `PYTHONPATH=/opt/enc`, so nothing of the bundle is imported;
   - it fails open: a box without the encoder or a failed pre-step logs "not measured".

   The encoder is **DINOv2-small** (ViT-S/14, 384-d CLS after the final layer norm) in plain torch, with a fixed recipe:
   shorter side 256, centre crop 224, ImageNet mean/std. It is an instrument asset pinned by sha256:

       /data/jane-hegemon/models/encoders/dinov2-small/weights.npz   sha256 355206ce962e4a43dcc4b892d48f2dd0cde391066eede9cb800ab3d854962aca
       /data/jane-hegemon/models/encoders/dinov2-small/encoder.json  source facebook/dinov2-small@ed25f3a3, safetensors sha256 ae1e99fc…

   It was built by `python3 -m night.embed convert` and matches HF `Dinov2Model` to 3e-5. `night/embed.py` refuses any
   other weights file.

Both measurements are logged in four places:

- the **job's printout** (its first line, in plain words; Jane reads it);
- **night.json** (`gpu_train.jobs[].diversity` and the `gpu-train-finished` event, numbers only);
- `RUN/rounds/<c>/night/train/<id>/diversity.json` (driver side, labels kept);
- `models/checkpoints.json` (`files.<rel>.data_diversity`, numbers only), next to every checkpoint a GPU job wrote.

A real printout line, from a g7.8xlarge on Nov 18 (smoke-models-l4 shift logs: 4 P4a work orders, 66 frames, of
which 22 are top-camera frames embedded on cuda):

    data variety (66 pictures; effective number = how many equally common groups): kinds of work 1.0, actions 1.0, rooms 1.0, light 1.0, situations 1.0, conditions 1.0, work orders 4.0; picture variety (Vendi, fixed image model, 22 pictures from 4 work orders): 10.8 (per work order 2.8)

Every label axis is 1.0 because today's training data is one task in one room. The pictures still differ, with a Vendi
score of 10.8 over 22 frames, but that difference comes from within the room and the motion, not from new scenes.

Cost: 2.6 s of box time per job when warm, about 25 s on a box's first job (torch import and CUDA init, which also
warm the job's own start).

**What Jane is told** (the lineage-4 night README, "Variety of training data"; lineage 3's README is byte-identical):

- the variety is measured;
- a model fit on pictures of one room learns the room, not the action (her r1 hand checker: frozen ImageNet features
  fit on 80 positives from one lab, confidently wrong elsewhere);
- `bin/diversity.py` has `rebalance`.

These are facts about her own stack.

**The VLA job (D59)** calls the same code:

```python
from night import divjob
m = divjob.measure_cells(cells, weights=frames_per_cell)   # or divjob.measure_manifest(manifest)
m["visual"] = <the night/embed.py result>                  # python3 embed.py --enc DIR --root FRAMES [--vectors-out F.npz]
divjob.public(m)    # numbers only, for checkpoints.json
divjob.log_line(m)  # one line for the log
```

## Leak rule

The numbers come from task specs (authoring metadata) and from a job's own train-only manifest and frames. They never
come from a scored result. Aggregates only.
