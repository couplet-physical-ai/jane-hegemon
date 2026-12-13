# Lineage 12 final: NOT ADOPTED, no sealed final (aggregates only)

Lineage 12 ran from 02:30:14Z Nov 30 to 19:17:04Z Dec 2 (`runs/lineage-12/lineage.log`, `ended.json`). It ended under
the D99 era-2 end rule (step 4: the lineage ends at gen 1's verdict, with a final only if gen 1 promotes). Gen 1's
verdict (19:15:56Z Dec 2) retained the champion `g0-jane-harness-seed`. Nothing was promoted, so there was no sealed
final and the held-out set stays sealed. Exam digest `74b5f09007209159` (Amendment A1; it was `06ee191c19c7bb7f` before
06:34Z Dec 1). Rule: `runs/lineage-12/ADOPTION-RULE.md`, registered 2026-11-30T02:28:34Z (sha256 `94e4a475…`) and
again after A1 at 2026-12-01T07:15:50Z (sha256 `157dff2d…`).

## Result

**The champion `g0-jane-harness-seed` was retained, and neither gen-1 arm was promoted. The frozen required candidate
`g1-4b4c3444` (the force bet) scored ΔO +0.001 [-0.002, +0.003] (90 % interval) against the pooled champion. With the
night term its lower bound was -0.0096, so it failed the gate. The null `g1-9df0f27e` (the champion's own files plus one
line break) scored ΔO +0.004 [+0.001, +0.006]. By D122 the null is never promoted. Lineage 12 is NOT ADOPTED and has no
sealed final. What it means: the bet's candidate came out below the null, which shows how much an unchanged harness
moves between nights. Both arms' first-time gain (+0.006) is the same number, so it says nothing about the idea. The
candidate's nights shipped no library change that reads the wrist force, so by the bet's own pre-registered rule the
force bet was not tested. It did not fail.**

## Numbers (gen-1 verdict, `gens/gen-1/record.json`, `gens/gen-1/night-gate.json`, events `generation-verdict` 19:15:56Z)

Help off, 443 kept dev runs per arm (359 known, 84 first-time). The champion side is the pooled baseline: the champion's
13 stored nights plus the null's 2 (m 15).

| arm | O | K | F | ΔO [90 %] | ΔK [90 %] | ΔF [90 %] | gate |
|---|---|---|---|---|---|---|---|
| champion (pooled) | 0.936 | 0.938 | 0.934 | - | - | - | - |
| required `g1-4b4c3444` | 0.937 | 0.933 | 0.940 | +0.001 [-0.002, +0.003] | -0.005 [-0.008, -0.002] | +0.006 [+0.004, +0.009] | fail |
| null `g1-9df0f27e` | 0.940 | 0.940 | 0.940 | +0.004 [+0.001, +0.006] | +0.001 [-0.002, +0.005] | +0.006 [+0.004, +0.009] | null, never promoted |

- Required candidate gate line: "objective lower bound -0.001 <= 0"; "vs the pooled baseline (D122): objective lower
  bound with the night term -0.0096 <= 0 (delta 0.0015, lower -0.0002 unrounded, SE_cells 0.0013, sigma_N 0.023, n 14,
  m 15)". Invalid-task gate: 0 tasks dropped (limit 5 %).
- Against the same-generation champion repeat (reporting only): required +0.002 [+0.000, +0.004], null +0.005
  [+0.003, +0.008].
- The third gen-1 draft, `g1-8c9a88e30f7e6741` "turn-the-item-when-the-routine-has-no-move-for-its-pose", was deferred
  to gen 2 by D122 (the frozen candidate took the one tested slot). It was never scored, because the lineage ended at
  gen 1.
- Why both arms show the same F +0.006: each arm's F is 0.9405. The start library `243b26b7` scored F 0.9405 on its own
  (research/L12/g0-improving.md). The pooled champion's F is 0.934 because one of its 13 stored nights, the night-1
  library `c7270ff6`, lost 7 first-time runs and won none back. So the F gain measures the pool, not the idea.

Per-family dev scores, champion on `g0-dev` vs the required candidate (lineage.log, 19:15Z Dec 2; K / F as printed):

| family | champion | required | null |
|---|---|---|---|
| pick-and-place | K 0.908, F 0.917 | K 0.908, F 0.917 | K 0.908, F 0.917 |
| insertion and assembly | K 0.792 | K 0.768 | K 0.792 |
| articulated objects | K 1.000 | K 1.000 | K 1.000 |
| tool use | K 0.994 | K 0.996 | K 0.986 |
| wiping and cleaning | K 1.000 | K 1.000 | K 1.000 |
| in-hand reorienting | K 0.968 | K 0.967 | K 0.961 |
| precise lab handling | K 0.853, F 0.978 | K 0.826, F 1.000 | K 0.885, F 1.000 |
| long multi-step jobs | K 0.946 | K 0.946 | K 0.925 |

## The exam

- `pack/exams/lineage-12.json`, scored throughout under digest `74b5f09007209159`. Pack `jane`, domain harness, 8
  generations allowed (`--generations 8 --candidates 3 --bar 0.95`). The era-2 step is 4 and the lineage ends after
  gen 1.
- Splits per library at the start (event `lineage-started`): train 24, dev 620, guard 364, held-out 240 runs.
  First-time dev: 3 tasks, 14 scenarios, R 6, 84 runs. Held-out first-time: 6 sealed tasks (32 tokens). Known: 32
  graduated tasks plus P4a, for 182 known scenarios over 8 families. The 14 first-time scenarios are in 2 families
  (pick-and-place 10, precise lab handling 4).
- Nights: 14 for the champion at gen 0, 14 for the candidate, and 2 for the null. Night gate: sigma_N 0.023, at least 14
  baseline nights and 12 candidate nights.
- Required candidate (D134): `research/L12/candidate`, combined sha256 `39931767f69e…`. It changes
  `skills/crystallizer/SKILL.md` and `skills/realtime/SKILL.md` only. The exam also carries `touch_record: true`, so the
  shift log records the touch calls and wrist load for every arm.
- World: lab `83bd936` (world-l12-guarded). That is PhysX at 480 Hz with 64 position iterations (128 on the 11
  furnace-bench lab stages); the wrist force/torque reads the Newton force on the hand, the gripper effort and arm
  torque read the motor law, J4-J6 and the gripper are capped at the motor peak (7 N m) and J1-J3 at 28 N m, the kit
  colours are decoded to linear, and lane servers boot paused. Not comparable with lineage 11's numbers (world marker
  `world-l12`; l12-world/L12-NOTES.md).
- Speed changes during the lineage (l12-world/exam.md):
  - **Amendment A1, 06:34Z Dec 1** (the operator's speed order, 05:25Z Dec 1). This changed scoring volume only: a uniform
    seed cut U(2,2) chosen from no result (known dev keeps 2 of 3 seeds, guard keeps 2 of 4, first-time and regression
    runs untouched) plus R1 (one scoring per distinct library per arm per generation). Runs per library went from dev
    620 to 443 and guard 364 to 182. Backtest on five earlier generations: all 11 verdicts and every gate outcome
    unchanged. Kept list sha256 `45e2afba…`. The digest went from `06ee191c19c7bb7f` to `74b5f09007209159` during
    gen 0, before its digest froze.
  - **More lanes:** 132 to 160 lanes (06:07Z Dec 1), then 170 (11:32Z Dec 1). This was scheduling only.
  - **Per-night scoring on, plus the night-reserve handover fix, 13:40Z Dec 1**, before the first gen-1 night.
  - **Night box hold, 19:52Z Dec 1:** no new scoring lane starts on a box still running a night lane. It held from gen-1
    night 4 (null night 1) on. Candidate nights 0-1 and null night 0 ran without it. This was scheduling only, and the
    digest did not change.

## Generation 0 (verdict 12:04:11Z Dec 1)

- Seed `g0-jane-harness-seed`: lineage 11's champion harness `g2-77aae20fee97cc56` with the lineage-12 override files,
  plus library `243b26b7`.
- Dev O **0.936** (K 0.938, F 0.934), score 0.9380, guard 0.9429, family-mean O 0.914. The era-1 line (pick-and-place,
  38 scenarios) has K 0.908; lineage 11's champion had K 0.947 on the same 38 scenarios in its own world.
- Frozen reference on the same 84 first-time runs: F_ref 0.4048 (84 of 84 valid), so F - F_ref = +0.529.
- Nights: 14. Night 0 was voided (apparatus, see Incidents). Of the 13 kept nights, 6 shipped and 7 did not. These
  figures are the pool over the 13 kept nights. On its own the start library scored K 0.9368, F 0.9405, guard 0.9396.
  None of the six shipped libraries was measurably better (research/L12/g0-improving.md).

| night | wall min | shipped | library | last rehearsal W-L (first pass) |
|---:|---:|---|---|---|
| 0 | 16.8 | no (void) | 243b26b7 | none completed |
| 1 | 102.0 | yes | c7270ff6 | 3-1 (5-1) |
| 2 | 101.6 | no | 243b26b7 | 2-1 (2-1) |
| 3 | 91.3 | yes | d512a75d | 4-0 (4-0) |
| 4 | 91.2 | yes | 58807f4f | 4-0 (5-0) |
| 5 | 75.5 | no | 243b26b7 | 0-0 (0-0) |
| 6 | 70.6 | no | 243b26b7 | 0-0 (0-0) |
| 7 | 53.5 | no | 243b26b7 | 0-0 (0-0) |
| 8 | 91.7 | yes | b0c31405 | 4-0 (4-0) |
| 9 | 97.0 | yes | 2b0bd98b | 4-0 (4-1) |
| 10 | 91.6 | no | 243b26b7 | 0-0 (1-0) |
| 11 | 104.7 | yes | 9df737f2 | 6-1 (7-1) |
| 12 | 92.9 | no | 243b26b7 | 0-0 (1-0) |
| 13 | 10.3 | no | 243b26b7 | none completed |

## Generation 1 (12:04:11Z Dec 1 to 19:15:56Z Dec 2)

16 nights ran one after another (k = 1). The arms alternated at the start, then the candidate ran its remaining nights.
The ship rule is that the last rehearsal must have wins minus losses of at least 2. The night cap is 120 min.

| order | arm | night | wall min | shipped | library | last rehearsal W-L (first pass) | rehearsals cut | ΔO of the night [90 %] |
|---:|---|---:|---:|---|---|---|---:|---|
| 1 | required | 0 | 109.4 | no | 243b26b7 | 0-0 (3-0) | 0 | -0.002 [-0.005, +0.001] |
| 2 | null | 0 | 120.0 | yes | e42cbe5c | 4-0 (4-0) | 0 | +0.001 [-0.002, +0.005] |
| 3 | required | 1 | 88.0 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |
| 4 | null | 1 | 113.3 | yes | cb775073 | 4-0 (4-0) | 0 | +0.007 [+0.005, +0.009] |
| 5 | required | 2 | 121.0 | yes | 2ea8efb7 | 4-0 (4-0) | 1 | +0.005 [+0.002, +0.009] |
| 6 | required | 3 | 70.1 | yes | c8ddc51c | 7-1 (7-1) | 0 | +0.002 [-0.002, +0.006] |
| 7 | required | 4 | 99.4 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |
| 8 | required | 5 | 90.0 | yes | db212001 | 5-0 (5-0) | 0 | +0.005 [+0.003, +0.008] |
| 9 | required | 6 | 85.3 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |
| 10 | required | 7 | 108.8 | yes | e5eec04e | 5-1 (5-1) | 0 | +0.004 [+0.000, +0.008] |
| 11 | required | 8 | 118.3 | no | 243b26b7 | 0-0 (1-0) | 0 | -0.002 [-0.005, +0.001] |
| 12 | required | 9 | 106.5 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |
| 13 | required | 10 | 103.3 | yes | 5ed970be | 6-0 (6-0) | 0 | +0.008 [+0.006, +0.010] |
| 14 | required | 11 | 120.7 | no | 243b26b7 | 0-0 (1-0) | 1 | -0.002 [-0.005, +0.001] |
| 15 | required | 12 | 87.0 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |
| 16 | required | 13 | 112.7 | no | 243b26b7 | 0-0 (0-0) | 0 | -0.002 [-0.005, +0.001] |

- Nights per arm: required 14 (5 shipped, 9 kept the start library), null 2 (2 shipped). Mean wall: required 101.5 min,
  null 116.7 min.
- The two cuts (events `rehearsal-cutoff`; l12-world/cap-cuts.md): both were rehearsal 2 of a required-candidate night.
  - Night 2 (23:46:52Z Dec 1): first pass 84 of 84 runs, 5-0; repeats 18 of 20, with 2 cut; undecided. The night
    shipped rehearsal 1 (4-0). This cut rehearsal had a better first pass than the shipped one.
  - Night 11 (14:52:26Z Dec 2): first pass 51 of 51 runs, 4-0; repeats 8 of 16, with 8 cut; undecided. The night kept
    the start library.
  - 10 runs were left undone in all. That stayed under the overseer's re-raise line (a cut on 2 of 4 nights, or 2 cut
    rehearsals with a better first pass than the shipped one).
- Nights resumed once by the exam's resume-once rule (`resumed: true`): null 0 and 1, and required 2, 3, 4, 9, 10, 11.

## Champion repeat (D105 item 2, D109 rule 6)

- Dev repeat `g1-champ-repeat`: started 17:32:21Z Dec 1 and finished 19:15:26Z Dec 2. 443 of 443 runs were valid, so
  it was accepted (D113 rule 2), with a wall of 84,195 s. It re-scored all 13 stored champion nights. Drift ΔO -0.001
  [-0.003, +0.000] (known -0.003, first-time 0.000), so it did not trip. Its own O was 0.935 (K 0.935, F 0.934).
- Guard repeat `g1-champ-repeat-guard`: started 19:15:26Z Dec 2, after the dev repeat. It was cut when the lineage ended
  (19:16:04Z), with 182 of 364 runs done on each of its 7 arms (n1, n3, n4, n7, n8, n9, n11).
  `evals/g1-champ-repeat-guard.json` was not written. The partial rows are still on disk, untouched, under
  `rounds/g0-jane-harness-seed/shifts/g1-champ-repeat-guard-*/_lanes/state.json`. The gate does not read it.
- Reporting note: the gen-1 pairing line lists the champion's nights 0-12, with night 0 marked voided. Night 13 is not
  in that line. The gate's baseline (`night-gate.json`) used stored nights 1-13 (13) plus the null's 2, so m = 15.

## Incidents

- **Restarts:** the driver logged 5 restarts as "crash: exited without a stop line". All five were planned stops of the
  unit, each down about 10 s, and the digest matched after each one:
  - 06:34:10Z Dec 1: the A1 apply.
  - 07:07:54Z Dec 1: code fixes from A1's independent review (`c4b94c60`).
  - 09:10:19Z Dec 1: the plan-check fix (`20a28725`). 45 non-kept rows had been cached as normal rows, and they entered
    no score.
  - 13:40:16Z Dec 1: the night-reserve handover fix plus per-night scoring turned on (`8ceea68a`).
  - 19:52:09Z Dec 1: the night box hold (`4aabb27c`), at a night boundary with no night in flight.
- **Voided nights:** champion gen-0 night 0 was voided (D95, apparatus loss caused by the harness). The lineage slice
  reached its 8 GB memory limit while the orchestrator held about 7 GB, and the kernel killed the night at 16.8 min. The
  baseline uses the other 13 nights. Champion night 13 was voided at 23:28Z Nov 30 and the void was withdrawn at
  23:30Z. Jane's own analysis script went over the 3 GB night cap that its README states, so it counts as a measured,
  unshipped night. No gen-1 night was voided.
- **Lane dips:** 8 capacity incidents closed within about 10 min each, with the fleet down to 126 to 166 of the
  planned lanes. One of them was the step from 132 to 160 planned lanes. At 11:04Z Dec 1 the gen-0 tail waited on the second GPU kind (12 % of
  runs are pinned to it) until a fifth box of that kind was added (11:32Z).
- **Box loss for a teammate's job, 18:18Z Dec 2:** a teammate's job needed us-east-1 on-demand GPU quota, so at the
  overseer's request Hegemon terminated lane box `jh-jh-l1-23` (`i-bd09ce5b442da172f`; terminate sent 18:18:29Z,
  `fleet/mutations.jsonl`) and the stopped spare `jh-jh-l1-26` (`i-48d02f8a759180418`; terminate sent 18:24:09Z). That
  was 5 min after the last gen-1 night ended (18:13:08Z), while the verdict scoring ran. Two lanes on `jh-jh-l1-23` had
  just launched champion-repeat work (2 runs each, 18:16:45Z and 18:17:58Z), and the runner retried them. The fleet
  stayed at 164 of 170 lanes (warm pool 18:19:39Z and 18:49:45Z: "no G on-demand headroom in us-east-1"; capacity
  incident opened 18:28:52Z). The dev repeat still finished 443 of 443 valid.
- **End:** at 19:17:05Z the warm pool released 11 on-demand boxes because the lineage had ended. At 19:18:06Z the
  12 -> 13 boundary was waiting: no `pack/exams/lineage-13.json` existed on origin/main, so nothing was committed.

## The bet: predicted vs what happened (research/L12/bet.md)

| pre-registered | what happened |
|---|---|
| Success = the candidate passes the normal gate | Not passed: ΔO +0.001 [-0.002, +0.003], night-term lower bound -0.0096. Below the null's +0.004. |
| Wiping, articulated and tool use go up | No headroom left: the champion already scored K 1.000, 1.000 and 0.994 in this world. The required candidate scored 1.000, 1.000 and 0.996. The bet's premise (about .33 / .33 / .50) came from reference means in older worlds. |
| No other family down beyond the gate's noise | Insertion K 0.792 to 0.768 and lab-handling K 0.853 to 0.826. Known part ΔK -0.005 [-0.008, -0.002]: the interval excludes zero. |
| Mechanism check: shipped library changes that read force or wrist values | **0 of 5.** I diffed the 5 shipped candidate libraries' sources (`libs/rounds/lineage-12/g1-4b4c3444f00c8848.n2/.n3/.n5/.n7/.n10`) against the start library. 0 added lines name force, torque, the touch wire (`move_until_contact`, `press_and_slide`, `spiral_search`), friction, stiffness, gave-way or load. The only "wrist" hits are the wrist-camera look strategy and the "slipped" failure label. How often such code fires in scored runs was not measured, because there is none. |
| Reading if the mechanism never acted | **"Not tested"**, with that reason. It is not reported as a failed bet. |
| LLM calls per shift up no more than 15 % | Not measured in this report. |

The pipeline part ran in its full form for all arms (`touch_record: true` in the exam). The candidate's harness text
asked the night to key checks on what the hand felt. The night's shipped code still keyed on failure labels and camera
looks only.

## What lineage 13 inherits

- Seed: champion `g0-jane-harness-seed` (lineage 11's champion harness `g2-77aae20fee97cc56` with the lineage-12
  override files) plus its night-1 library `c7270ff6a7605029` (D99: adopted or not; events `lineage-end-rule`
  19:16:04Z, `ended.json`). Note: in gen 0, `c7270ff6` was the one shipped library that did worse than the start
  library on first-time runs. It went 0 up and 7 down, p 0.016 uncorrected over six libraries
  (research/L12/g0-improving.md).
- Rule: D99 era 2 (the end-at-gen-1 rule fired here).
- Not carried as results: the held-out set stays sealed, because there was no final. The deferred gen-2 draft
  `g1-8c9a88e30f7e6741` was never scored.
- Pointers: l12-world/exam.md (the run's chronology and rulings), l12-world/cap-cuts.md, research/L12-speed/ (the speed
  work), research/L12/bet.md (the runner-up ideas ranked for lineage 13).
