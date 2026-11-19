# The multi-scene set (D68)

Every learned model in the stack was fit on frames from one P4a bench under one light:

- Jane's hand checker: the r1 L1 checker, a frozen ImageNet ResNet-18 with a logistic head fit on 80 Jev positives.
- The look skill (D61): its data had an effective number of 1 of 1 for scene and for lighting.
- The hand skill (D59): its archive came from one room.

First-time tasks run in other rooms. A vision model fit on one room learns that room, not the action ([D60](diversity.md)).
`data/multiscene/` builds a **train-only** frame set from many rooms, with simulator ground truth. Each model can
opt in to it. Without the opt-in, nothing changes. Results are in the
[findings note](../findings/2026-11-19-multiscene-set.md).

## What is in it

| source | episodes | seeds |
|---|---|---|
| P4a, dressed (D48 lab dressing, the layer the lineage-4 exam pins) | 6 conditions (nominal, the two person conditions `v2:hand_block_path` and `v2:hand_steal_relocate`, `v1:light_change`, `v2:light_flicker`, `v1:distractors_near`) x 14 seeds | train-block offsets 2..15 of each scenario. Offsets 0..1 are the lineages' own train cells and 16..19 are the D41 reserve. |
| every authored first-time task whose `task.json` says `"pool": "dropped"` (23 on Nov 19, about 20 room types, every lighting label) | every condition x 8 seeds, profile `reg` | block **880000-889999**: `880000 + 200 x (task - 400) + 20 x (2 x condition + profile) + offset` |

The routine runs as the teacher: the kit's scripted station routine (or the P4a scripted policy) with every branch on.
There is no supervisor, no Jane and no Jev.

A box hook (`data/multiscene/rec.py`) records the following.

- **Frames.** The three bench cameras every 10th executor frame (3 Hz), after the lineage's camera model, saved the
  way Jane's shift logs save them: longest side 256 px, JPEG quality 88.
- **Hand-skill episodes.** Bench14 state every 2nd frame (15 Hz). The action is the next row's state, as in recorded
  shifts, and the 96 px images sit on the labelled frames (`floor/vlaio` format).
- **Ground truth** per labelled frame:
    - `where`: gripper, source, target, bench or unseen, from the item's pose, its start, both TCPs and the task's
      target regions.
    - `placed`: inside every target region, at rest, not held.
    - `upright`: for tasks with an upright check.
    - The routine's step: its caption, scrubbed by the Veil, plus a coarse step word.
    - `hand`: see below.
- **The person's hand, in every room.** This is the chaos-hand body of the lab's person conditions, a gloved hand and
  forearm (`learning/chaos/v2/ops_hand.py`). It is authored over every episode stage, kit and P4a alike, by the same
  stage wrapper the lab uses. `chaos.hand_go` drives it into the work area three times an episode, from the person's
  side of the bench, to 8-18 cm above the item, the target or the path between them. It holds there for 1.5-3.5 s and
  never comes within 15 cm of a TCP. One kit episode in four runs without it.
    - `hand` is labelled by projecting the hand's sample points into the top camera, with its own intrinsics and pose.
      Occlusion is tested on its depth image.
    - Yes: at least 8 points and 10 % of the hand visible. No: none visible. Anything in between gets no label.
    - The P4a person conditions bring the lab's own hand, and the hook only observes it.
- No limits, clamps or rate limits anywhere. The hand is part of the world.

## Leak rules

`data/multiscene/leak.py` runs when the plan is made, when the set is built, and again in every consumer at use time.

- **A task is a source only while its `task.json` says `"pool": "dropped"`.** These are refused:
    - a ready task;
    - a pending task;
    - a task with no pool field (lineage 3's own first-time tasks);
    - a task that any lineage exam names.

  A task that later turns ready is **left out** of every consumer: its rows are dropped and counted, and never used.
- **Kit seeds come from the block.** No split, forbidden range, Vault held-out block, first-time base, kit validation
  seed or lab archive recording seed falls in it. `data/multiscene/tests` proves this against every authored task's
  compiled seeds. P4a seeds are train cells of the exam at offsets 2..15.
- **No path under `/data/jane-hegemon/sealed` or the Vault** is ever opened.
- **Work orders and step captions pass the Veil.** A caption that fails is dropped from its row.
- **The set dir is content-addressed.** Frames are named by sha256. The manifest lists every file with its sha256, and
  the set id is the sha256 of `manifest.json`. A consumer re-hashes every file before use.

## Diversity (D60)

The build writes `diversity.json`:

- the effective number (Hill q=1, `night/diversity.py`) per scene, lighting, object, verb, task, condition and clip;
- the largest scene's share of rows, which must be at most 50 %, P4a included, or the build refuses;
- the Vendi score over top frames, using the pinned DINOv2-small (`night/embed.py`, weights sha `355206ce…`), centred
  and raw, over frames and over clips (one mean per episode).

## How each model opts in

| model | how | default |
|---|---|---|
| the look skill (VLM, D61) | the exam pins the set with `vlm.data.multiscene_set: "<manifest sha256>"`, and a candidate's `vlm/config.json` gives `data.sources.multiscene` a weight > 0. `data.max_scene_share` (at most 0.5) caps each room per question, before and after the per-question cap, which keeps each room's share. | weight 0: nothing changes |
| the hand skill (VLA, D59) | the exam pins `vla/archive-ms.json`'s sha256 in `vla.archive.manifest_sha256`. That file is the audited archive plus the set's successful teacher episodes, and its shards are at `/data/jane-hegemon/vla/shards/archive-<sha8>/`. `vla/job.py` finds the archive file by the pinned sha. A candidate's `rebalance: scene` keeps the lab bench at most `max_share`. | the audited archive |
| Jane's hand checker (night, D53) | exam key `night.frames_extra: {"set": "<manifest sha256>", "labels": ["hand"]}` puts `stations/` into the night workspace: "frames from other lab stations", in floor words only. It holds picture triples with the answers, at most 4,000 triples, no room above half. A GPU job reads it read-only at `/work/stations`, and `night/trainset.py` accepts exactly this morning's station files. | no `stations/` |

Every key that offers the set freezes its checks into the exam digest (`pack.ts multisceneFiles`).

Since Nov 19 (findings), the leave-room-out evidence stands as follows:

- **The hand checker gains clearly.** The recommendation is to offer `night.frames_extra`.
- **The look skill gains in unseen rooms.** It loses a little on P4a `placed`, so its default weight stays 0.
- **The hand skill has not been tested.** Its archive is not pinned.

## Operations

```bash
# plan (pools re-read), run on our Isaac boxes (jh-msdata, <= 6 servers a box), build, archive
python3 -m data.multiscene.plan --lab /data/jane-hegemon/lab/<commit> --out PLAN.json
python3 -m data.multiscene.run --plan PLAN.json --run NAME --box i-... --box i-... --lanes 6
python3 -m data.multiscene.build build --raw /data/jane-hegemon/msdata/raw/NAME --into /data/jane-hegemon/msdata/sets
python3 -m data.multiscene.build check --set /data/jane-hegemon/msdata/sets/<sha16>      # the use-time check
python3 -m data.multiscene.build archive --set /data/jane-hegemon/msdata/sets/<sha16>    # s3://exowatt-jane-hegemon-archive/data/multiscene/
python3 -m data.multiscene.vla --set /data/jane-hegemon/msdata/sets/<sha16>              # vla/archive-ms.json + shards
python3 -m data.multiscene.vlmlso build|train|report --set SHA --job P|A|B           # the look skill's leave-room-out
# leave-room-out tests
python3 -m data.multiscene.handfit features|lso ...
```
