# Lineage 1: status

Updated by Hegemon after every generation. Run dir `/data/jane-hegemon/runs/lineage-1` (live on the Ansible console).

| | |
|---|---|
| started | 2026-11-17 00:34Z (systemd user unit `jane-lineage-1`) |
| exam | `57ad792e569a01be`: P4a, 21 conditions × reg/hard, Isaac, lab `cb81121`; dev 960000+ (L2 off 3 reps, L2 on rep 0), guard 961000+ (reg), train 940100-940101 |
| held-out | Vault `15f7f3cc23d635ff/5e3477936aa492f9`, 42 tokens × 3, sealed, released 0× |
| rule | `ADOPTION-RULE.md` sha `d14350c479de8c11…` (registered 00:34:36Z; commit `7050224`) |
| canary | PASS on box-pipeline frames (camera model `usb-v1`), `canary.json` in the run dir |
| seed | Jane r1 library (`be72532c`) + the current harness (`jane/`) |
| settings | 8 generations, K = 3, drafter Opus 5.5 xhigh (Bedrock), Jane Opus 5.5 high (gateway), `--max-usd 3000`, bar 0.95 |
| fleet | campaign `jh-l1`: 8 GPU spot boxes (us-east-2, us-west-2), ≤ 12 L2-on lanes (shared Jev cap) |

## Generations

| gen | candidates | champion | dev L2-off | guard | verdict |
|---|---|---|---|---|---|
| 0 | seed | seed | running | | |

## Gen 0 (seed) — scored Nov 17, 07:07Z

Seed = Jane r1 library + the lineage-1 harness; one round: day (84 train shifts, L2 on) → night → dev → guard.

| | result |
|---|---|
| Night | shipped **r2** (rehearsal 2: 10 wins / 2 losses on 84 paired orders), 69 min, $10.10 (LLM $4.97) |
| Dev, L2 off (the score) | **107/126 = 0.849** (reg 0.84, hard 0.86), 126/126 valid |
| Dev, L2 on | 34/42 = 0.81; Jane asked 0 times (D25) |
| Guard (incumbent) | 38/63 = 0.603 (reg only); rep 0 = seed 961000 passes 5/21 (mostly no_contact), reps 1-2 0.90/0.67 |
| Weakest | v2:pose_far 0/6 L2 off, v1:obstacle_mid_reach 2/6, v2:cart_parked_badly 3/6 |
| Spend (core ledger) | $20.61 (dev $17.39, guard $2.72, draft $0.50); fleet campaign cap $1500 |

Diagnostics (gen-0.json): `seed-dominated` warning on guard (rep 0's layout fails across conditions: that guard
mostly measures one layout; kept, frozen; lineage 2 should draw guard layouts with a feasibility check or more seeds);
`llm-errors` warning (one real Jev error in an 86-call dev-on shift).

The night was re-run once (void at 03:43Z: two rehearsals shared a lane-job id, cfbeeb2). Instrument fixes during gen
0 (stage/fleet/night only, digest unchanged): Jane endpoint 589ea64; L2/canary/night preflights 6949281; port cooldown
880a94a; false starvation 3bd2da4, 5ecc2e2; job-id collision cfbeeb2 + test 5671aaa; duplicate rehearsal orders
1c13732; lane stall watchdog c6b78a4/5ecc2e2. Finding for physical-ai-lab: obstacle_mid_reach freeze (issue #2).

## Gen 1 — drafted 07:07Z (K=3, all crystallizer-side; none touched realtime, as D25 advised)

- `g1-f91e5e8d5fea9941` never-worked-groups-change-geometry (crystallizer SKILL): groups that only ever RETRY
  (the 18-decision "no arm reaches both the pick and a free place spot") must change geometry, not retry.
- `g1-5e75b793f5513691` night-budget-revise-cycle (recipe + SKILL): more rehearsal room so the night can iterate
  (night cap 240 min).
- `g1-15f4a18c78dcab6f` mine-first-failure-per-order (crystallizer SKILL): mine the first failure of a cascade, not
  every downstream text.

## Gen 1 — verdict Nov 17, 10:19Z: champion retained (streak 1)

| candidate | dev L2-off | paired vs champion | verdict |
|---|---|---|---|
| g1-f91e never-worked-groups-change-geometry | 104/126 = 0.825 | 5 W / 8 L, lower −0.048 | fail |
| g1-15f4 mine-first-failure-per-order | 101/126 = 0.802 | 3 W / 9 L, lower −0.071 | fail (+ strict, L2-on gates) |
| g1-5e75 night-budget-revise-cycle | void (0/126 valid) | — | instrument void: ship gate unreachable (fix 48db2ef); resubmittable |

Diagnostics (gen-1): **critical** everyone-passes (24/42 dev scenarios pass every cell in every arm: 72 of 126 cells
carry no information); **critical** unreachable-bar (0.849 + ~0.057 resolvable gain > 0.897 ceiling of cells any arm
passed); warning everyone-fails (v2:pose_far 0/24 in all arms). Free measurement: r1 vs r2 (the seed night's library)
on the same dev cells = 2 W / 8 L, so the night carries the gain and each candidate is measured through one stochastic
night. Repair goes to lineage 2 (the core refuses instrument changes mid-lineage); lineage 1 runs on to its plateau.

Lineage restarted 10:20Z at the gen-2 draft (lane-free) to load the voided-round dossier section (43810a9).

## Closed — Nov 17, 10:33Z: not adopted, superseded by lineage 2 (exam defect D26)

Stopped at the gen-2 draft, as the overseer directed: a gen-2 promotion under an exam that measures 3 layouts would
mean nothing. The three gen-2 rounds were abandoned unscored and marked instrument-void. The champion is the seed, so
there is no final, and the lineage-1 Vault set stays sealed and unused. Events: `lineage-not-adopted`; change ledger:
`lineage-superseded`. Spend ≈ $100 of $3000.

What lineage 1 established:
- r1 → r2 (one night) = +8/−2 cells.
- Jane realtime is barely reached (D25).
- Night luck rivals a harness change (D27).
- The exam's layout confound (D26).
- Apparatus fixes: Jane endpoint, preflights, job ids, stall watchdog, night dedupe, ship rule.
- obstacle_mid_reach freeze (physical-ai-lab#2).
