# Jane

Jane is an agent that runs robots. It is a phi agent on Claude Opus 5.5 at effort `high` with two
skills: **realtime** (L2: it sits next to Jev on the robot and handles what the fast layer can't) and
**crystallizer** (L3: between shifts it "dreams" over the day's shift logs and turns its own LLM
decisions into code and small judges that run in L1 without an LLM).

Jane is H1 of the robo-novel thread in `couplet-physical-ai/jane-sim-lab` (`learning/novel/`). It was
called "Crystallize", then "Rooster", and was renamed Jane on Nov 16 (`c199394`, `665bdd8`). "Jev" here
always means TypeSafe Jev (System One, model `jev-latest` = jev-1.14.0), a typed-question LLM service,
not a coding agent.

## The layers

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

| layer | what it is today (physical-ai-lab `4272406`) | who changes it |
|---|---|---|
| **L0** | `robots/lab_autonomy` executor (30 Hz frames), planner, IK; Isaac Sim GPU PhysX (TGS, 240 Hz). The episode is driven by the referee `learning/eval/episode.py`; hooks `on_start`, `before_policy`, `on_frame`, `after_policy` (`episode.py:224`) | nobody: never touched by Jane or Hegemon |
| **L1** | the **mainline** (the scripted teacher with its 24 edge-case branches withheld: `learning/vla/jev/mainline_t1t2.py`, `mainline_t3.py`; lists in `WITHHELD_t1t2.md`, `WITHHELD_t3.md`) plus the **library** `learning/novel/library/r{k}.py`. No LLM. Every answer carries `confident` | Jane's crystallizer |
| **L2** | **Jev**, asked only when L1 is not confident. **Jane realtime** is new: asked when Jev is not confident, when L1 + Jev give up, at shift start and at shift end | Jane realtime is a student artifact Hegemon climbs; Jev is frozen |
| **L3** | the **crystallizer**: mines its L2 calls, writes `rK+1.py` + tests + judge models, rehearses on the digital twin, ships if rehearsal wins (wins − losses ≥ 0) | Jane's crystallizer skill (climbed by Hegemon) |

The runtime is `learning/novel/crystal.py`: an episode hook (`learning.novel.crystal:make_hook`) that
subclasses the frozen `learning.vla.jev.supervisor.JevSupervisor` and puts the library in front of every
Jev question. Config lives in the episode spec:

```json
"hooks": ["learning.novel.crystal:make_hook"],
"jev": {"mode": "jev", "...": "frozen DEFAULTS"},
"crystal": {"library": "learning.novel.library.r1", "l2": "on", "log_frames": true, "log_side": 256, "log_l1_every": 6}
```

### L1: the library API

`make(sup) -> Library` (subclass of `crystal.Library`). Each method returns a typed answer plus
`confident: bool`, or `None`:

| method | returns | used for |
|---|---|---|
| `monitor(frames, sensors, stage)` | `{probs{CONTINUE,PAUSE,ABORT_STAGE}, hand, confident}` | watching the work area every 1/3 s |
| `hold(frames, sensors, stage)` | `{hand, confident}` | is the hand still there during a pause |
| `accept(wid, reason, sensors, frames, stage)` | `{go_on, p, confident, rule, run?}` | inline "good enough" checks |
| `decide(task, verdict, att, history, sensors, frames, stage)` | `{action, reflex, confident, run?, pre?, skip_back_off?}` | the next step after a failed attempt; `run(sup, ex)` is recovery code run after the back-off |
| `default_decide(task, verdict, att)` | an action | the answer with L2 off and no reflex |

- **r0** is the empty library: with L2 on it is exactly Scripted + Jev; with L2 off it is exactly the
  mainline.
- **r1** (670 lines, written by the crystallizer from the r0 train-pool log): a hand judge (frozen
  ImageNet ResNet-18 on the top frame + a logistic head fit to Jev's "hand" answers; grouped 6-fold CV
  AUROC 0.92, 23/26 intrusions caught, ~2–4 ms on the box GPU), an accept rule for
  `recentre_iterate` (≤ 4.0 mm go on, ≥ 6.0 mm stop, in between not confident), and reflexes keyed on
  the routine's own failure text (`approach`, `no_ball`, `slip`, `no_arm`, `place`/`verify`,
  `recentre`, `walls`). `default_decide` = `RETRY_STAGE` (r0 evidence: a retry recovered 23/182;
  giving up never scores). P4a only: `decide` returns `None` for other tasks.
- A first from-scratch ~0.1 M-param CNN monitor judge had 97 % agreement but pause recall 0 on rare
  hand rows, so it was dropped. Agreement is not the metric that matters for rare events.

### L2: Jev, and the new Jane realtime

Jev answers typed questions (it has no tools; the harness acts on its answers):

| question | when | answers and gates |
|---|---|---|
| `MONITOR_Q` | async, every 1/3 s sim time | CONTINUE / PAUSE / ABORT_STAGE + Noul "a person's hand in the work area". PAUSE needs P ≥ 0.5 and hand ≥ 0.65; resume after 2 clear votes; `max_hold_s` 8. ABORT needs P ≥ 0.8 on 2 votes |
| `DECIDE_Q` | sync, after a failed attempt | RETRY_STAGE / REGRASP / REPLAN_TO_OBSERVED / WAIT_CLEAR / GIVE_UP (GIVE_UP only at P ≥ 0.7). Every action except GIVE_UP backs off (grippers open, 5 cm up, park) and reruns the mainline from its own look. Budget: 3 motion attempts, 3 look-agains |
| `accept_q` | sync, inline | GO_ON / STOP for `door_topup` and `recentre_iterate`. STOP or an error fails closed |

Jev sees the three cameras (top pole camera, left and right wrist; raw RGB JPEGs one 30 Hz frame old),
per-arm sensors (`gripper_opening_mm`, `gripper_effort`, `gripper_closed_on_object`, `arm_moving`;
`furnace_door_lift_mm` at the furnace), a one-line task, the routine's own caption and, at a decision
point, the failure text and attempt history. Measured latency: p50 96–167 ms, p95 ~210 ms. Answers are
applied latency-faithfully: a monitor answer takes effect only once sim time passes
`t_obs + measured wall latency`.

**Jane realtime does not exist in code yet.** In code, L2 is only Jev; the deck's "Jev / Opus · 0.1–10 s"
label has no Opus runtime path behind it. Jane realtime is Opus-speed (seconds): while it thinks the
robot holds a safe pose and the world keeps moving. What the world does during that time is the clock
policy, an exam knob owned by Hegemon's `variants` domain.

### L3: the crystallizer, today and in this design

Today L3 is run by hand from `learning/novel/agents/L3_BRIEF.md`: the thread lead plus one Opus coding
agent. `learning/novel/loop.py` is named in `crystal.py`'s docstring but does not exist. A round is:

1. **Mine** (`mine.py`): `calls.jsonl` (one row per question), `episodes.jsonl`, `accepts.jsonl`,
   `digest.md` (clusters of task × failure kind × Jev action, with next-attempt outcomes).
2. **Distil judges** (`judges.py`): `train` (CNN) or `train_hand` (ResNet-18 + logistic).
3. **Write the library** `library/r{k}.py` + `test_r{k}.py`, iterating on single failing train cells
   with L2 off, then an A/B on the train pool.
4. **Gate**: r_k L2-off vs r_{k-1} L2-off on paired train cells; adopt if wins − losses ≥ 0; one
   revision allowed.
5. **Score** (`score.py`): Wilson 95 %, paired discordants and sign test, share handled without the LLM,
   LLM calls per episode, L1 p50/p95 ms, next-attempt success after L1 vs after L2.

The Jane harness replaces both the brief and the missing `loop.py`. The crystallizer skill drives the
same steps, reading only the train pool through the Veil, and rehearses on the **digital twin** (a real
lab would have one too).

## The harness and its two skills

Jane is one phi harness on Opus 5.5 `high`. Its files live in this repo under `jane/` and are written
**in-world**: Jane is a lab robotics agent at Exowatt's materials lab, and nothing it reads mentions
simulation, seeds, episodes, chaos, holdout, scenarios, referees, judges, exams, scoring or a harness.
CI enforces this with `scripts/veil-lint.sh` against `veil/vocabulary.txt`.

| file | what it is | Hegemon domain |
|---|---|---|
| `jane/AGENT.md` | who Jane is, the layers as Jane knows them, what counts as done, the rules of the floor | none: the architecture climbs the two skills, the config and the recipe, not the identity |
| `jane/skills/realtime/SKILL.md` | the four moments Jane is called in a shift, the typed answers, how to decide, the shift summary | `realtime-skill` |
| `jane/skills/crystallizer/SKILL.md` | the night procedure: mine, checkers, library, rehearse on the digital twin, ship or keep, night report | `crystallizer-skill` |
| `jane/settings.json` (not yet written) | escalation thresholds and budgets | `harness-config` |
| `jane/skills/crystallizer/recipe.json` (not yet written) | mining, distillation and rehearsal parameters | `crystallizer-recipe` |

In Jane's own words the L1 judges are "checkers" and the routine is "the robot's program": the words
change, the mechanism does not. The first drafts in `jane/` are the seed of lineage 1, not a tuned
champion.

## How Jane is measured

Success for Jane, every round: **LLM calls go down, skills go up, success holds or rises.** The
headline bar stays **E1.4: ≥ 93/105 on the P4a validation pool with no LLM at run time** (r0 validation:
Scripted + Jev 93/105).

Where Jane stood on Nov 16 (physical-ai-lab `learning/novel/results/`):

| | n | success | LLM calls/ep |
|---|---|---|---|
| r0 validation, Scripted + Jev (L2 on) | 105 | 93 (88.6 %) | 39.87 |
| r0 validation, mainline (L2 off) | 105 | 49 (46.7 %) | 0 |
| r0 validation, full teacher | 105 | 83 (79.0 %) | 0 |
| r1 train pool, L2 off, **partial** (69 of 168 cells, hardest first) | 69 paired | Jane 41 vs Jev 18 (23 / 0 discordant) | 0 |

The r1 partial is selection-biased (hardest cells first) and on train cells, so it is not an E1 verdict.
Next attempt after a failure: 28/97 after an L1 reflex vs 18/176 after Jev on those cells. L1 p95 in
episode: 11.07 ms (bar PR.5: ≤ 50 ms).

Pre-registered E1 bars (`PREREG_E1.md`, verdict on r2): **E1.1** share handled without the LLM r1 ≥ 50 %
and r2 ≥ 75 %; **E1.2** LLM calls/ep r2 ≤ 15 % of r0; **E1.3** r2 L2-on ≥ r0 L2-on − 3 pts; **E1.4**
r2 L2-off ≥ r0 L2-on (headline); **E1.5** (stretch) r2 L2-off ≥ teacher and ≥ Scripted + Jev + 5.

## What is open

- Jane realtime: built (`floor/realtime.py`, decide + accept moments; Opus 5.5 `high`, ~4 s and ~[cost] per call);
  the shift-start and shift-end moments are not wired yet. The crystallizer night: built (`night/`).
- robo-novel's final library is r1 (`be72532c`; round 2 was stopped and will not exist): the seed of lineage 1.
- L3 wall time and cost per round: required by PREREG_E1, not reported yet.
- r1 reflexes are P4a-only; the hand judge is generic.
- arch-bench's `bench` CLI serves ACT checkpoints only; hook-mounted policies (Jev, Jane) run through
  `learning.eval.batch` on the same referee. The Jane pack needs either a `bench --plugin/--hooks` path
  or a dodo-like pack over `learning.novel.plans` + `novel/box.sh` + `novel/score.py`.
