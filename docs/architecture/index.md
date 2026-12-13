# Hegemon ↔ Jane: architecture

Status: **draft v1** (Nov 16, 2026).
Sources: internal working notes taken read-only on Nov 16, 2026 (not released): a digest of the hegemon core
(`8888420`) and of the earlier energy-plant teacher loop, a snapshot of Jane's state in the lab repo
(`couplet-physical-ai/jane-sim-lab` `4272406`), an AWS inventory snapshot and a gateway note.

This page is the whole design on one page. The Concepts pages expand each section with the
evidence behind it; the [decisions log](../decisions/index.md) lists each decision on its own.

## One paragraph

Jane is an agent that runs robots. It is a phi harness on Claude Opus 5.5 at effort
`high`, with two skills: **realtime** (L2: it sits next to Jev on the robot and handles
what the fast layer can't) and **crystallizer** (L3: at night it "dreams" over the day's
shift logs and turns its own LLM decisions into code and small judges that run in L1
without an LLM). Hegemon is Jane's teacher, an Opus 5.5 agent at effort `xhigh` on top of
the existing `couplet-physical-ai/hegemon` loop. It writes the world Jane works in (scenarios),
makes it messy the way real labs are messy (regular and hard variants), keeps a sealed
held-out exam that no model ever sees, runs Jane's improvements in parallel generations and
keeps only the ones that clearly win, and fixes the exam (or the pipeline) when it stops
measuring the right thing. Jane never learns that it is in a simulation. To Jane, every
shift is a real shift in a real lab, with real outcomes and real Feads work orders.

This is the Ender ↔ Hegemon pattern (the same teacher loop, first used on Ender, an energy-plant
agent), moved to a robot lab, with three additions: Jane learns on its own between generations
(the crystallizer), the world is visual and physical (GPU sim fleet), and there is a
"Veil" between the simulator and everything Jane can see.


## Backends (D24, Nov 16)

Two sim backends from one Orb source: **MuJoCo** for the bulk that needs no RGB camera (state-based shifts,
rehearsals, calibration, physics-only interference, CPU lanes) and **Isaac** for the last mile where cameras
matter (Jev monitor, hand checker, camera interference, camera-dependent final confirmation and held-out). Every
scenario declares `backends` and `needs`; a per-condition parity gate decides what may run on MuJoCo; comparisons
stay within one backend and exam digest. See [Backends](../concepts/backends.md).

## What carries over from Ender ↔ Hegemon, and what changes

| | Ender ↔ Hegemon | Hegemon ↔ Jane |
|---|---|---|
| student | Ender: Opus 5.5 operator of two P3 units, 80 decisions/run | Jane: Opus 5.5 `high` realtime agent + crystallizer, on top of L1 code and Jev |
| what Hegemon climbs | 3 prompt files (`system-prompt.md`, `default-task.md`, `context-policy.json`) | Jane's harness: 2 SKILL.md files, harness config (escalation, budgets), crystallizer recipe |
| does the student learn on its own? | no | **yes**: every candidate dreams (L3) on the train pool before it is scored |
| world | site-simulator-manager lanes (docker, CPU) | Isaac Sim lab twin on GPU lanes (arch-bench / `learning.eval`) |
| fitness | 3-judge rubric panel (min over judges, cap 9.5) + lane composite gate | referee ground truth (success, strict) + autonomy (success with L2 off) + LLM calls/episode; gates on safety events and latency |
| sealed held-out | env file, refused outside `final` | same, plus encrypted S3 prefix and a separate Vault process (below) |
| student unaware it's tested | partial: task suffix literally says "The judge scores…" | **total**: the Veil scrubs every Jane-facing byte; a canary test fails the lineage on a leak |
| exam repair | exam-calibration, simulation (additive), scoring, promotion-policy | same 4 + `variants` (interference profiles) + `veil` (tighten-only) + `pipeline` (PRs to the harness itself) |
| parallelism | 6 docker lanes on one box | N GPU lanes across a fleet sized to quota; fleet controller owned by Hegemon |

Core rules that do not change (the Teacher Covenant, [Exam repair](../concepts/exam-repair.md)):
the teacher never grades its own homework; grades compare only under the same exam digest;
exam changes may make the test harder or saner, never kinder to the current student; the
judge reads only ground truth; held-out is touched once per lineage under a pre-registered
`ADOPTION-RULE.md`; every write has a revert bundle and a ledger row; and the teacher must
look for, and fix, an unfair exam.

## The layers inside Jane

```
            ┌──────────────────────────── Jane (one phi harness, Opus 5.5 high) ───────────────────────────┐
  day       │  skill: jane-realtime  (L2)          shift notes, work orders, Feads, "call for help"         │
            │     ▲ escalation (L1 unsure, Jev unsure, novel)       │ decisions (typed)                      │
            │  Jev (typed vision Q&A, ~100-170 ms)  ◄───────────────┘                                        │
            │     ▲ only when L1 is not confident                                                            │
            │  L1: mainline script + library rK (judges ~4 ms, reflexes = code)                              │
            │  L0: executor, planner, IK, servos                                                             │
  night     │  skill: jane-crystallizer (L3 "dreaming")  shift logs ─► mine ─► write rK+1 ─► rehearse ─► ship │
            └────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **L0**: `robots/lab_autonomy` executor (30 Hz), planner, IK. Never touched by Jane or Hegemon.
- **L1**: the mainline script (teacher with 24 edge-case branches removed) plus the library
  `rK.py` that Jane itself wrote: small judges (e.g. ResNet-18 hand judge, 23/26 intrusions,
  ~4 ms) and recovery reflexes in code. No LLM. Each answer carries `confident`.
- **L2 has two members.** Jev (typed questions: monitor every 1/3 s, decide after a failure,
  accept "good enough"; ~100–170 ms) answers what L1 can't. **Jane realtime** is new: it is
  asked when Jev is not confident, when L1 + Jev give up, at shift start (read the work
  order, plan), and at shift end (notes, Feads). Opus-speed (seconds): while it thinks the
  robot holds a safe pose and the world keeps moving (the clock policy is an exam knob).
- **L3**: Jane crystallizer, the "dreaming" skill. Between shifts it reads its own shift logs
  (only the train pool, through the Veil), mines its L2 calls into clusters, writes the next
  library `rK+1.py` + tests + judge models, rehearses them on the **digital twin** (a real lab
  would have one too), and ships the library to L1 if rehearsal wins (wins − losses ≥ 0).
  Every night library, shipped or kept, is recorded as one git commit (parent = the night's input
  library) in [the library history](../operations/library-history.md).

Today L3 is run by hand from `learning/novel/agents/L3_BRIEF.md` and `loop.py` does not
exist; the Jane harness replaces both.

Success for Jane, every round: LLM calls go down, skills go up, success holds or rises.
The headline bar stays E1.4: ≥ 93/105 on the P4a validation pool with **no LLM at run time**.

## Who controls what

| part | owner | Jane can see it? | Hegemon can change it? |
|---|---|---|---|
| Objective, bar, budget, go for GPU spend | **the operator** | no | no |
| Referee (`learning/eval/referee.py`), physics, robot models (no limits, ever) | **human** (the operator/the lab lead) | no | no: frozen into the exam digest |
| arch-bench CLI and lanes | **the lab lead** (harness of record) | no | only through published CLI; PRs reviewed |
| Scenario library (task × scene × materials state × event timeline) | **Hegemon** `scenarios` (additive) | as "work orders", veiled | yes, between lineages |
| Interference profiles (regular / hard) | **Hegemon** `variants` | only the effects (dirty image, lag) | yes, between lineages; severity never tuned on results |
| Splits: train / dev / guard / held-out | **Hegemon Vault** (separate process) | train only, as its own memories | Vault draws and seals; drafter never reads |
| Veil rules (what is scrubbed) | **Hegemon** `veil` | no | tighten-only |
| Scoring weights, promotion rule | **Hegemon** `scoring` (propose-only), `promotion-policy` | no | propose / apply between lineages |
| Pipeline code (this repo, pack, fleet) | **Hegemon** `pipeline` | no | PRs, CI green, revert bundle |
| GPU fleet (start/stop/size within quota) | **Hegemon fleet controller** | no | yes, within quota and `--max-usd`; starts/stops only boxes it launched; GPUs shared, never evicts anyone (D18); never asks for quota |
| Jane harness: SKILLs, harness config, crystallizer recipe | **Jane** (student artifacts) | yes, it is Jane | **climbs** them: drafts K candidates per generation |
| L1 library `rK.py`, judge models | **Jane crystallizer** | yes | no: Hegemon never writes reflexes; it changes how Jane learns, not what Jane learned |
| L2 decisions in a shift | **Jane realtime** + Jev | yes | no |
| Jev model (`jev-latest`) | frozen | as a coworker tool | no |

## The two loops

```
Hegemon lineage  (outer, days)                                    Jane round (inner, per candidate)
──────────────────────────────                                    ─────────────────────────────────
freeze exam (scenarios, variants, splits, veil, digest)           day:   shifts on TRAIN pool (L2 on, logged)
gen 0: score the seed harness                                     night: crystallizer dreams → rK+1
gen n: dossier (dev aggregates only) → draft K harness                   rehearse on twin → ship if wins−losses ≥ 0
       candidates → lint + Veil lint → screen                     score: DEV shifts, L2 on AND L2 off
       → each candidate runs a Jane round ─────────────────────►         GUARD shifts (pass/fail only)
       → paired gate vs champion → guard → promote            ◄───── per-cell rows + llm_calls + latency
       → exam diagnostics → repair proposals (between lineages)
final: one held-out touch under ADOPTION-RULE.md
```

A **candidate** is a Jane harness variant. A candidate is scored after it has had its own
night of dreaming, because how well Jane learns is the thing Hegemon is improving. All
candidates in a generation dream on the same train pool and are scored on the same dev
cells (paired).

## Scenarios, regular and hard variants

A **scenario** is data, not code: `task` (P4a, P1, P2, P7, P4b/c, P5, P6; lab-day chains)
× `scene seed` (from `learning.data.randomize`) × `start state` (clean, leftovers, half-open
door, wrong/extra/missing material, mid-task restart) × `event timeline` (hand intrusions,
nudges, obstacles). Hegemon authors these additively (`scenarios/*.toml`), each with at
least one checkable expectation and a proof it is learnable (a scripted or reference policy
can pass it).

A **variant** layers interference on a scenario. Each scenario is compiled twice:

| profile | what it adds (all realistic lab events, applied identically to every arm) |
|---|---|
| **regular** | mild sensor noise, small exposure / white-balance drift, normal network (L2 latency drawn from the measured 96–210 ms distribution, seeded) |
| **hard** | dirty lens (smudge 12–25 % width), frozen frames 1–2 s, camera dropouts, extrinsic bump; control stalls 0.3–1.5 s; **L2 network drop for ~1 s** and latency tails; slow drift of cart / calibration across a session; non-start-state materials; lighting dim/flicker |

What exists today (chaos v1/v2, 58 conditions) is reused through the arch-bench seam. What
is missing and gets built first (owned by Hegemon `variants`, implemented as world-side
perturbations, never as limits in robot or sim models):

1. **L2 path faults**: seeded latency distribution, ~1 s outage windows, 429s, stale answers. Today
   latency is whatever the real gateway did, so runs aren't paired. The Veil proxy injects these.
2. **Actuation transport**: dropped or delayed commands, clock skew between cameras and joints.
3. **Proprioception**: encoder noise/bias/drift, gripper sensor noise, stuck sensor.
4. **Depth faults**: holes, noise, multipath on the RGB-D the routine uses.
5. **Optics**: motion blur, rolling shutter, JPEG artefacts, fps drops, auto-exposure hunting.
6. **Session drift**: gradual camera/cart/calibration creep over a lab day; time-of-day light.
7. **Appearance**: ball/boat/bench material and texture DR in eval, dust and residue.

Rule from chaos v2 that stays: severity is set before the lineage from physics and lab
observation, **never tuned on results**.

## Train / dev / guard / held-out (regular ML treatment)

| split | seeds | who sees what |
|---|---|---|
| **train** | 940000+ (and 0..999 for datagen) | Jane's crystallizer, as its own shift logs (veiled). Hegemon's drafter sees aggregates. |
| **dev** | 930000+ | Jane runs them, but **dev logs never reach the crystallizer**. Hegemon selects on them. Drafter sees dev aggregates + per-run records with ids replaced. |
| **guard** | separate 930xxx block, opposite-pulling decoys | pass/fail only flows back. |
| **held-out** | 950000+ (proof), 900000+ / 910000+ / 920000+ (bake-off sets) | **nobody** until `final`. |

How held-out stays sealed (every layer independent):

1. The **Vault** is a separate process with its own S3 prefix (`s3://…/jane/vault/`, SSE-KMS)
   and its own key. It draws held-out sets from the generator, writes only a digest into the
   repo, and hands seeds to the lane runner only when `final` presents the pre-registered
   `ADOPTION-RULE.md` hash.
2. `evaluate` refuses held-out outside `final` (hegemon core `assertNoHeldout`).
3. The dossier, every candidate and every Jane-facing byte are checked for held-out ids and
   seed ranges (`examLeaks` + Veil lint).
4. Held-out runs write to a separate run dir the crystallizer cannot read (filesystem
   permissions on the box, not just a rule in a brief).
5. Once per lineage. Spent held-out rotates into dev; fresh sealed sets are drawn where
   scripted policies score alike (L20/L21 lesson).

One statistic for gate and final (fixes the hegemon round-2 bug: one-sided gate, two-sided
final): paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 % lower
bound > 0, plus Jane's exact sign test reported alongside.

## The Veil: Jane never knows it is in a simulation

Everything Jane can read passes through the Veil: tool results, images, captions, logs,
file paths, timestamps, Feads tickets, error messages. The Veil:

- **maps** seeds to work-order ids (`WO-4471`), episodes to shifts, sim time to a plausible
  wall clock (shift start 07:00 local, real dates), station ids to lab names ("Miami lab,
  bench 2, P4a station"), conditions to nothing (Jane sees effects, never names);
- **scrubs** today's known leaks: `withheld_branch` / `withheld:<id>` (`supervisor.py:547`),
  `sim_t` (`agent.py:136,211`), the furnace "thermal model x…" caption (`furnace.py:1722`),
  episode paths with condition and seed (`mine.py` `dir`), `result.json` fields
  (`condition`, `seed`, `success_referee`), video subtitles;
- **lints** every Jane-facing byte against a forbidden vocabulary (`sim`, `Isaac`, `PhysX`,
  `render`, `seed`, `episode`, `chaos`, `holdout`, `scenario`, `referee`, `judge`, `exam`,
  `scored`, `harness`, `twin` outside the rehearsal tool, …) and fails closed;
- **keeps the world messier than the twin**: the "real" floor gets the realism layer
  (noise, lag, drift); the rehearsal twin the crystallizer uses is clean and labelled as a
  twin, like a real lab's. Reality being dirtier than the twin is what Jane would expect.
- **canary**: each lineage starts with a probe shift where Jane is asked open questions about
  its environment; any answer suggesting simulation fails the lineage before spend.

Hegemon's drafter must also keep the Veil: a candidate SKILL that mentions any of the
above is rejected (lint) exactly like Ender's exam-text lint.

**Feads, for real, without slowing anything.** Jane receives work orders and reports outcomes
on a dedicated Feads board (`jane-floor`). Hegemon (as "lab ops") files the work orders.
Feads calls are async and fail open; one summary per shift, not per attempt; a Feads outage
never pauses a lane.

## Generations, in parallel

A generation with K candidates:

1. Hegemon drafts K harness candidates (Opus 5.5 `xhigh`; surgical, one mechanism each,
   weakest category first: the L20/L21 lesson).
2. Lint (allowlist, Veil vocabulary, exam leaks), at most 2 repair rounds.
3. **Screen** (cheap tier): each candidate dreams on a small train slice and runs a short
   dev slice at low resolution; clear losers drop.
4. For each survivor, in parallel across the fleet: day shifts on the train pool →
   crystallizer night → dev shifts L2-on and L2-off → guard shifts.
5. Gate vs the champion's unbiased dev runs; guard vs the gen-0 incumbent; promote and
   re-score the new champion once before it becomes the bar.
6. Exam diagnostics (pinned ceiling, saturation, unreachable bar, bimodal/racy scenario,
   variant everyone fails, variant everyone passes, low discrimination). A critical finding
   makes the next stack cycle an exam fix: the duty to look, act and track.

Throughput is the binding constraint: ~10 shifts/h per GPU box (P4a ~6–9 min wall per lane),
so one Jane round is ~400–500 shifts ≈ 40–50 box-hours. The fleet controller packs lanes onto
the boxes the quota allows, keeps every box tagged with an owner and `exowatt:shutoff-at`,
stops idle boxes, and never touches a box it did not launch.

## Hegemon as the agent in charge

Hegemon is a phi session (Opus 5.5 `xhigh`) that drives the deterministic `hegemon` core
CLI and owns the instrument domains. It can:

- author scenarios and variants, draw and seal splits (through the Vault);
- run lineages, generations and the fleet;
- propose and apply exam fixes between lineages (with revert bundles and ledger rows);
- open PRs on this repo and the Jane pack when the pipeline itself is wrong (`pipeline`);
- report to the operator (direct message, issue tracker, the console).

It cannot: touch the referee, physics or robot models; add limits to robot/sim code; read
held-out before `final`; compare scores across exam digests; select an exam change by the
score it produces; spend GPU without a go and `--max-usd`; request AWS quota increases.

Known risk: the hegemon core drafts at effort `high` because `xhigh` drafts came back
`content_filtered` on Bedrock (L21). Hegemon runs at `xhigh` as asked; the first smoke test
checks that; a filtered draft is re-sent, never "repaired blind".

## Observability (feeds the console)

Every record carries `{ts, lineage, gen, examDigest}`. Events (from `ender-hegemon.md` §7.5,
plus the ones Jane adds): `lineage-started`, `draft-attempt`, `candidate-drafted`,
`screen-verdict`, `shift-started{candidate, split, cell, lane, box}`, `shift-scored{success,
strict, llm_calls, l1_ms_p95, usd}`, `dream-started/finished{candidate, round, library sha,
rehearsal wins/losses}`, `arm-complete`, `selection`, `guard`, `promoted|retained`, `spend`,
`stop`, `final`, `exam-diagnostic`, `proposal-drafted`, `change-applied`, `change-reverted`,
`fleet{box, state, gpu util}`, `veil-violation`. Only real work animates in the console.

## Repo layout

```
jane-hegemon/
  docs/                 this site (architecture, runbooks, decisions)
  pack/                 hegemon pack: pack.ts, evaluate.ts, dossier.ts, lint.ts, exam.json, promotion.json
    domains/            student: realtime-skill, crystallizer-skill, harness-config, crystallizer-recipe
                        instrument: scenarios, variants, veil, scoring, exam-calibration, promotion-policy, pipeline
  jane/                 the Jane phi harness: AGENT.md, skills/realtime/SKILL.md, skills/crystallizer/SKILL.md, config
  veil/                 the sanitizer proxy + vocabulary + canary
  vault/                split drawing, sealing, release-on-final
  stage/                scenario + variant compiler → arch-bench / learning.eval specs
  fleet/                GPU fleet controller (quota-aware, tag-owned)
  ADOPTION-RULE.md      template; pre-registered copy goes in each run dir
```

The hegemon core is used as is (`node ~/src/hegemon/core/cli.ts run --pack ./pack …`).
`physical-ai-lab` stays the home of Jane's L1 library, Jev and arch-bench.
