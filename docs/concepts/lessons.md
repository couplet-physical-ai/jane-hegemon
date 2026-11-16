# Lessons carried from Ender (L17–L21)

Hegemon climbed Ender, the site-EMS plant operator, through 21 lineages. Lineages 17–21 are the ones
with full launch evidence (`site-ems-ui` `hegemon/docs/lineage-{18..21}-launch-evidence.md` @ `b3a7677`,
`hegemon` `packs/ender/LEARNINGS.md` and the harness priors @ `8888420`). This page lists what they
taught and where each lesson lands in the Jane design.

## What happened in each lineage

| lineage | outcome |
|---|---|
| **L17** | plateau; nothing promoted; held-out never run. Scores were 0.69 or 0.87 on the same commands because of a debounce race, and the drafter chased the lucky runs |
| **L18** | adopted (#497, `7237e29`), champion `g3-5830179552edbbb6`; dev 0.979, held-out 0.979, guard 0.982. Scenarios re-timed so the decisive moment is ≥ 60 s from the race |
| **L19** | adopted (#499). Found Ender timing plant events from wall-clock stamps; the plant-clock readout (#500) took dev 0.944 → 1.000 on 24/24 paired runs, after which "A lane exam no longer separates candidates" |
| **L20** | first rubric-panel climb; gen 1 promoted `g1-0e91b20ae5339ea4` (command readiness), gens 2–4 kept it, plateau; final passed, adopted (#504) |
| **L21** | gen 1 promoted `g1-151bd7463bd56ed6` (objective +0.312, CI90 +0.208..+0.410; a ~30-line fault sweep, fault 7.29 → 8.67); gen 2 retained. No adoption commit on site-ems-ui main through `b3a7677` |

## The lessons, and where they land for Jane

| # | lesson (evidence) | in the Jane design |
|---|---|---|
| 1 | **Saturated fitness → change the fitness, keep the old one as a hard gate.** Lanes hit ~0.98–1.0, so L20 moved to the panel; the lane composite stayed a non-regression floor | fitness = referee success + strict + autonomy (L2 off) + LLM calls; gates on safety events and latency. When success saturates, autonomy and LLM calls still separate |
| 2 | **Min over diverse judges, capped mean**; dropTol set from **measured** re-score noise (0.21 → 0.25) | Jane is scored by the referee's ground truth, not an LLM panel; tolerances in `promotion.json` come from measured noise |
| 3 | **Surgical, one-category edits win.** "nine of nine candidates that rewrote or added rules lowered Communication" (L20); "Every one of the 18 later candidates lowered communication, including a 300-line restructuring" | drafting is surgical, one mechanism per candidate, weakest category first (generation step 1) |
| 4 | **More rules → more private deliberation → silent turns → worse.** Silent turns predicted Communication across every harness. "Make each edit remove load, not add it." | the `realtime-skill` domain stub says it: remove load rather than add rules |
| 5 | **Runtime nudges backfire.** The injected `operator_note_missing` notice: comm 7.62 → 7.12, silent turns 6.0 → 9.3, lanes 0.9819 → 0.9631. "The nudge is net negative." | Jane's runtime is frozen during a lineage; no injected coaching |
| 6 | **Distrust lucky runs; design race-free exams.** L17's debounce race; L19 dropped one-ended scenarios that were bimodal by run. "Build on effects that hold across replicates." | diagnostics flag bimodal/racy scenarios; scenarios need a learnability proof; reps per cell |
| 7 | **Give the drafter the signal it needs, not the answer.** L18 added Hive states from ground truth to the dossier without changing Ender's tools | the dossier carries per-cell outcomes, `llm_calls`, latency and dream reports, never doctrine |
| 8 | **Fix the student's perception before tuning its policy.** The plant-clock readout was a tool-readout change, not a prompt change | the Veil maps sim time to a plausible wall clock; perception problems go to `pipeline`/`variants`, not into SKILL prose |
| 9 | **Guard pulls the other way.** Decoys where the opposite action is right; only pass/fail flows back. "A gate failure means the gain did not generalize: do not re-propose the same mechanism with a different constant." | guard = a separate 930xxx block with opposite-pulling decoys |
| 10 | **Re-evaluate the promoted champion** before it becomes the bar (winner's curse). The seed's gen-0 runs are the adoption baseline | generation step 5 |
| 11 | **Held-out rotation.** Spent held-out becomes the next dev when it exposes a gap; fresh sealed sets where scripted policies score alike | the Vault rotates and redraws |
| 12 | **Pre-register everything.** ADOPTION-RULE before any final number, bounded re-test clause, bar separate from adoption | `ADOPTION-RULE.md` template; `final` refuses without it |
| 13 | **Prove learnability before freezing.** A scripted rule reaches best known on each dev scenario; a cheap incumbent probe matches the proxy; never probe held-out | scenario rule: a scripted or reference policy can pass it |
| 14 | **Model outages are not measurements** (#502); a single wedged lane must not abort a wave (#398) | outage ≠ measurement, 90 % valid floor; the Veil proxy's injected L2 faults are part of the exam and paired, real gateway outages are invalid rows |
| 15 | **Use the memory as binding evidence.** "do not re-propose a falsified mechanism without new evidence" | the candidate memory in the dossier |
| 16 | **Operations.** Lane caps, ownership files, STOP/RELOAD, resumable caches, flock locks, launch-SHA check; run under systemd, not a shell | carried into `fleet/` and the run dir; the dodo rounds added: never relaunch mid-bench, watch box-file age, re-tag `exowatt:shutoff-at` before 12 h |
| 17 | **Drafter effort `high`, not `xhigh`**: content filtering. Re-send filtered output; never "repair blind" | **deliberately not followed**: Hegemon runs at `xhigh` as asked; the first smoke test checks it (an open risk in the [decisions log](../decisions/index.md)) |

## What Ender never had

Ender did not learn on its own, its task suffix told it about the judge and the simulator, and it ran
on six CPU docker lanes on one box. Jane learns overnight, must never know it is tested, and runs on
GPU lanes across a fleet. Those three differences are why the design adds the train split, the Veil and
the fleet controller; the lessons above are what stays the same.
