# The multi-scene set: built, and the leave-room-out evidence (Nov 19)

**Question.** Every learned model of the stack was fit on one P4a bench under one light. First-time tasks run in other
rooms. Does fitting the same recipes on frames from more rooms help in a room the model never saw, and does it cost
anything on P4a? The design is [the multi-scene set](../concepts/multiscene.md), decision D68. Worker ms-data, Feads
robot-p31, campaign `jh-msdata`.

## The set

`bda3a832da8dc6ba7900f2a2230b31233911f465fbc250aedc4a024c1941f6b7` is the sha256 of its manifest.

- **Where it is.** `/data/jane-hegemon/msdata/sets/bda3a832da8dc6ba/`, and the archive copy at
  `s3://exowatt-jane-hegemon-archive/data/multiscene/bda3a832da8dc6ba/`: 56,984 objects, 815 MB.
- **What produced it.** Recording run `full1`: 452 episodes on 2 g7.8xlarge spot boxes, 6 Isaac servers each,
  01:52-03:45Z. 23 episodes ended with fewer than 3 labelled frames and were dropped, which left 429 episodes.

| | rows (frame triples) | episodes | with teacher actions |
|---|---|---|---|
| dressed P4a (6 conditions, train offsets 2..15) | 2,714 | 73 | (not in the hand-skill archive: the lab bench is already there) |
| 23 dropped first-time tasks (T401-T417, T420, T422-T426) | 16,216 | 356 | 191 (the routine succeeded) |
| **total** | **18,930** | **429** | **191** |

Rows by room (the task ledger's scene type) and light:

| room | rows | share | light labels |
|---|---|---|---|
| lab bench (P4a, T406, T417) | 4,362 | 23.0 % | normal |
| workshop | 3,838 | 20.3 % | bright, dim, normal |
| retail backroom | 2,518 | 13.3 % | normal, variable |
| office/clinic | 2,405 | 12.7 % | bright, variable |
| kitchen | 1,938 | 10.2 % | dim |
| utility room | 1,892 | 10.0 % | dim, normal |
| factory floor | 758 | 4.0 % | variable |
| warehouse | 753 | 4.0 % | dim |
| greenhouse | 466 | 2.5 % | bright |

The labels are simulator ground truth:

| label | rows by answer |
|---|---|
| `hand` | yes 6,307, no 12,548, unlabelled 75 |
| `where` | source 9,761, target 3,877, gripper 3,569, bench 1,349, unseen 374 |
| `placed` | yes 3,105, no 15,825 |
| `upright` | yes 13,514, no 1,467 |

Hand-present frames occur in every room, from 154 in the greenhouse to 1,262 in the workshop. The chaos-hand body
rendered and was driven in every kit stage; the episode info records `hand_body: true` throughout.

**D60 diversity, against the 50 % target.** The largest room is the lab bench at **23 %** of rows, which meets the
target. The effective numbers (Hill q=1):

| axis | effective number | distinct |
|---|---|---|
| scene | 7.42 | 9 |
| lighting | 3.77 | 4 |
| object | 9.33 | 16 |
| verb | 3.95 | 8 |
| task | 21.4 | 24 |
| condition | 48.3 | 52 |
| clip | 393 | 429 |

Vendi with the pinned DINOv2-small over 1,024 top frames:

| | centred | raw |
|---|---|---|
| frames | 48.7 | 12.0 |
| clips | 34.9 | |

For comparison, the look skill's P4a-only data (D61 smoke 1) scored 1 of 1 on scene and lighting, with a Vendi of 42.3
centred and 4.5 raw.

**Leak check.**

- At plan time, at build time, and again on Nov 19 at 04:10Z after D70 moved T418 and T421 to dropped, all 18,930 rows
  were admitted and none left out.
- Every kit seed falls in 880000-889999. The data-tests prove that block is disjoint from every split, the forbidden
  ranges, the Vault block, the first-time bases, every authored task's compiled seeds at all offsets, and the lab
  archive's seeds.
- Every P4a seed is a train cell at offsets 2..15.
- Nothing under `sealed/` or the Vault was opened.
- Work orders and step captions pass the Veil.
- Lineage 3's first-time tasks (T301, T302, T305, T306) were refused because they have no pool field. T418, T419 and
  T421 were refused as ready at build time.

**Veil check on what Jane would see.** With the night key, `night.framesextra.populate` writes `stations/` through
the Veil writer: 4,000 triples from 24 stations in 9 rooms, with the lab bench at 25 %. The writer recorded no
violation and nothing was left out. The JPEGs carry no metadata beyond JFIF. `veil-lint.sh` flags 10 of 12,002 files.
Every hit is a 3-letter match in compressed JPEG bytes. Jane's own shift-log JPEGs trip it at the same rate: 2 of
565 files in lineage 3's day 1.

## Jane's hand checker: leave-room-out

**Method.** `data/multiscene/handfit.py` uses the r1 recipe: the frozen ImageNet ResNet-18 from the lab's
`judges.r18` on the top frame at short side 224, plus a logistic head (C 0.5, class-balanced). Its target is the set's
ground-truth `hand`. Three models were scored:

- `r1`: the head Jane's library ships;
- `p4a`: the recipe fit on dressed-P4a rows at even offsets, 1,273 rows;
- `ms`: the recipe fit on those rows plus every room except S. That is about 15,000 rows, and no room ever went
  above half.

Test rows are every row of room S, plus the dressed-P4a rows at odd offsets (1,439 rows). The table gives AUROC, then
balanced accuracy at 0.5. "Confidently wrong" uses r1's own band: an answer outside [0.05, 0.5) that is wrong.

| unseen room (tasks) | rows / yes | `ms` (never saw the room) | `p4a` | `r1` |
|---|---|---|---|---|
| factory floor (T422) | 758 / 304 | **0.846** / 0.643 | 0.614 / 0.545 | 0.689 / 0.500 |
| greenhouse (T403) | 466 / 154 | **0.911** / 0.658 | 0.815 / 0.744 | 0.625 / 0.495 |
| kitchen (T405, T416, T423) | 1,928 / 694 | **0.907** / 0.844 | 0.646 / 0.584 | 0.557 / 0.554 |
| lab bench, other stations (T406, T417) | 1,648 / 646 | **0.891** / 0.823 | 0.573 / 0.550 | 0.451 / 0.524 |
| office/clinic (T407, T411, T424) | 2,386 / 814 | **0.894** / 0.612 | 0.464 / 0.474 | 0.499 / 0.488 |
| retail backroom (T402, T409, T413, T426) | 2,517 / 984 | **0.821** / 0.751 | 0.571 / 0.501 | 0.474 / 0.460 |
| utility room (T408, T425) | 1,858 / 573 | **0.848** / 0.650 | 0.488 / 0.500 | 0.533 / 0.493 |
| warehouse (T420) | 753 / 306 | **0.948** / 0.884 | 0.706 / 0.622 | 0.580 / 0.524 |
| workshop (T401, T404, T410, T412, T414, T415) | 3,829 / 1,262 | **0.767** / 0.640 | 0.534 / 0.528 | 0.456 / 0.464 |
| **mean over unseen rooms** | | **0.870** / 0.723 | 0.601 / 0.561 | 0.541 / 0.500 |
| dressed P4a, held-out offsets | 1,439 / 520 | **0.876** / 0.783 (fit on every room) | 0.814 / 0.596 | 0.438 / 0.501 |

**Reading.**

- **In an unseen room, the shipped checker is at chance.** Its mean AUROC is 0.54, and it confidently answers wrong on
  37.5 % of rows. A head fit on P4a alone barely does better, at 0.60.
- **Fit on the other rooms, the same recipe ranks hands well in a room it never saw:** AUROC 0.87.
- **The threshold does not travel.** In four rooms the multi-scene head over-calls hands at 0.5: false alarms of 0.62 to
  0.76 in office/clinic, utility room, workshop and factory floor. That is why its confidently-wrong rate (0.29) is no
  better than the P4a fit's.
- **There is no cost on P4a, and a gain.** On held-out dressed P4a rows the head that saw every room scores 0.876 AUROC
  against 0.814 for the P4a-only head, with balanced accuracy 0.78 against 0.60.
- **The lab dressing alone already breaks r1:** AUROC 0.44 on dressed P4a. Those 80 positives came from the undressed
  bench.

## The look skill (VLM): leave-room-out

**Method.** `data/multiscene/vlmlso.py` ran three SageMaker jobs with the D61 recipe (Qwen3.5-2B, LoRA r16 on attention
and MLP, 2 epochs, the vlm-l4 smoke-2 config).

- **Questions:** `hand`, `where` and `placed`, the three the set labels.
- **Budget:** at most 3,000 training rows a question.
- **Base data:** the lineage cells, plus the offline teacher labels.

The jobs:

- **P**, the P4a-only baseline. It holds back every room of the set, the lab bench included, so it trains on the
  lineage cells alone.
- **A** trains on the set's lab bench plus fold 2 (factory floor, greenhouse, kitchen, retail backroom) and is tested on
  fold 1 (office/clinic, utility room, warehouse, workshop).
- **B** is the reverse.

No room exceeds half of any question. The test rows are fixed:

- P4a: the lineage cells' held-back scenes, the same 600 rows (123 for `hand`) in all three jobs.
- Each unseen room: 120 rows a question, the same rows in P and in the fold that holds the room out.

The table gives balanced accuracy, room by room. `ms` is A or B, whichever never saw the room.

| question | room | `ms` | P (P4a only) | base model |
|---|---|---|---|---|
| hand | factory floor | **0.972** | 0.777 | 0.500 |
| | greenhouse | 0.590 | **0.887** | 0.500 |
| | kitchen | **0.766** | 0.643 | 0.500 |
| | office/clinic | **0.895** | 0.645 | 0.500 |
| | retail backroom | **0.881** | 0.696 | 0.500 |
| | utility room | **0.963** | 0.825 | 0.512 |
| | warehouse | **0.950** | 0.860 | 0.500 |
| | workshop | **0.856** | 0.697 | 0.500 |
| | **mean** | **0.859** | 0.754 | 0.502 |
| where | factory floor | **0.474** | 0.299 | 0.159 |
| | greenhouse | **0.882** | 0.488 | 0.275 |
| | kitchen | **0.561** | 0.385 | 0.179 |
| | office/clinic | **0.568** | 0.425 | 0.252 |
| | retail backroom | **0.472** | 0.372 | 0.155 |
| | utility room | **0.432** | 0.364 | 0.173 |
| | warehouse | **0.529** | 0.260 | 0.217 |
| | workshop | **0.617** | 0.433 | 0.394 |
| | **mean** | **0.567** | 0.378 | 0.226 |
| placed | factory floor | **0.961** | 0.535 | 0.500 |
| | greenhouse | **0.979** | 0.625 | 0.505 |
| | kitchen | **0.947** | 0.623 | 0.542 |
| | office/clinic | 0.517 | **0.570** | 0.598 |
| | retail backroom | **0.737** | 0.603 | 0.711 |
| | utility room | 0.500 | **0.528** | 0.644 |
| | warehouse | **0.769** | 0.500 | 0.561 |
| | workshop | 0.495 | **0.550** | 0.600 |
| | **mean** | **0.738** | 0.567 | 0.583 |

On P4a, measured on the lineage cells' held-back rows (the same rows in all three jobs):

| question | P | A | B |
|---|---|---|---|
| hand (123 rows, 30 yes) | 1.000 | 0.967 | 1.000 |
| where (600) | 0.658 | **0.729** | **0.711** |
| placed (600, 83 yes): balanced accuracy | **0.885** | 0.841 | 0.852 |
| placed: AUROC | **0.985** | 0.976 | 0.975 |

**Reading.**

- **In rooms it never saw, the multi-scene look skill wins on average for every question:**
    - `hand` +0.11 (7 rooms of 8);
    - `where` +0.19 (8 of 8);
    - `placed` +0.17 (5 of 8; in the other three the loss is 0.03 to 0.05 and AUROC is level).
- **It has one bad room.** In the greenhouse (bright, plants), fold B answers `hand` yes on almost everything. Its
  agreement is 0.39 at 96 % coverage above the settle threshold, so it is confidently wrong, where P4a-only scores
  0.94. AUROC stays at 0.93, so the ranking holds and the threshold breaks, as with the hand checker.
- **On P4a it does not come out clean.**
    - `where` improves: 0.66 becomes 0.71 to 0.73.
    - `hand` is level.
    - `placed` loses in both folds: balanced accuracy drops 0.03 to 0.04, and AUROC drops 0.01. With 83 positives, that
      is about one standard error, but it goes the same way twice.
- **One run had a bug, and it was fixed and re-run (disclosed).** In run 1 the room cap kept answers first inside a
  room. That cut the lab bench's `hand` ground truth to zero in A and B, and P4a `hand` fell to 0.72 and 0.53 at
  AUROC 1.0. Commit 4eb5696 scales a capped room's source mix down instead. A and B were re-run on the same folds
  and the same test rows; P did not change, because it has no set rows in training. Run 1's numbers are kept in
  `/data/jane-hegemon/msdata/lso/vlm/v1/`. The fix concerns data selection only and makes no use of scores.

Adapters (sha256), stored in `models/msdata-lso/vlm/`:

| job | adapter | SageMaker job |
|---|---|---|
| P | `31e501e33b500bc3…` | `jh-vlm-msdata-lso-lso-p-t-a1fdc70bd6` |
| A | `a1935144ce6691dc…` | `…-lso-a-t-8ccbf01fec` |
| B | `6551996c4abed3fc…` | `…-lso-br1-t-fc9ddca0fe` |

These are test models, not candidates.

## What it means for each model

- **Jane's hand checker: offer the set.** The leave-room-out result is large and costs nothing on P4a: AUROC 0.87
  against 0.60 in unseen rooms, and 0.88 against 0.81 on dressed P4a. The shipped r1 head is at chance in every new
  room and on the dressed bench.
    - The recommendation is for Hegemon to add `night.frames_extra` to lineage 4.
    - Jane decides at night whether, and how, to use `stations/`.
    - The threshold does not travel between rooms. A new head needs its band re-set, which is Jane's job and not the
      data's.
- **The look skill (VLM): the default weight stays 0, and the source is opt-in.** Hegemon's pre-set rule was "beats
  P4a-only on unseen rooms *without losing on P4a*". The second half fails narrowly: `placed` on P4a drops 0.03 to
  0.04 in both folds, and one unseen room (greenhouse `hand`) goes confidently wrong. A candidate can still opt in
  with `data.sources.multiscene` once the exam pins `vlm.data.multiscene_set`. The table above is what it should
  expect.
- **The hand skill (VLA): no evidence yet, so nothing gets pinned.** `vla/archive-ms.json` (sha256 `ef8c700a…`) is
  built and audited, and its shards are staged. No hand-skill fit was run on it, so the D59 leave-room-out is still
  open. Per Hegemon's condition, `vla.archive.manifest_sha256` stays on the audited archive.

## Cost

| item | $ |
|---|---|
| 2 g7.8xlarge spot boxes (jh-jh-msdata-1 2.24 h at $1.84/h, jh-jh-msdata-2 2.41 h at $0.71/h; smoke + `full1`), terminated 03:36Z and 03:48Z | 6.43 |
| SageMaker run 1: P (g5.xlarge, 52 min) 1.23, A (spot) 0.73, B (g5.2xlarge) 1.29 | 3.25 |
| SageMaker run 2: A (spot) 0.73, B (g5.xlarge) 1.21; a B attempt on g5.2xlarge waited 45 min for capacity and was stopped at $0 | 1.94 |
| S3: the set, 815 MB (about $0.02 a month) | 0.00 |
| **metered total** (campaign `jh-msdata`, cap $120) | **11.62** |

The worker's own LLM tokens are not metered here.
