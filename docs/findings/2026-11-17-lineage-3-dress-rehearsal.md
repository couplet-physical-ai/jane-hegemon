# Lineage-3 dress rehearsal (Nov 17)

**Question.** Lineage 3's exam (D37, `pack/exams/lineage-3.json` at `f089922`) turns on six flags that were tested one at
a time but never together on real boxes: the relative digest (D29), MuJoCo routing of L2-off cells (D33), blow-ups as
apparatus (D30), the reflex key `plan` (D31), the repeat-family trigger (D32/D36) and the night's repeated discordant
orders (D34). Do they work together on real lanes, before lineage 3 is frozen?

**Answer.** Yes. One small real round of the seed (jane/ at main, r1) ran day, night and dev with every flag on, and
every check passed. The rehearsal found seven runner bugs, all fixed on main (below). D40 (`3aea4f5`, dev allocation
and fresh layouts) landed after the rehearsal ran; its code ran only offline (a `--fake` round), not on boxes.

Run dir: `/data/jane-hegemon/runs/dress-l3` (kept for the archive). The driver is `dress.py` (stage.round's own `arm()`
and `night()` on reduced cell lists), the checks are `verify.py`, and the results are in `verify.json`. The exam is
`exam-dress.json` (= lineage-3.json with lineage 2's token list as a dummy held-out file; no held-out ran). GPU lanes ran
on one own box in campaign `jh-dress` (never `jh-l1`, where lineage 2 runs). MuJoCo lanes ran on `jh-mj` through the
autoscale file.

## What ran

| phase | cells | where | result |
|---|---|---|---|
| day (L2 on) | 12: nominal, v2:stall_long, v1:camera_noise x reg/hard x 2 | Isaac | 12 valid, 10 done |
| night 0 | 3 rehearsals: 2, 1 and 12 orders, + 2 repeats of 1 order | 10 of 15 first-pass cells per library on MuJoCo (nominal, stall_long); camera_noise and its repeats on Isaac | not shipped (majority W-L 0 < 2) |
| dev-off | 16: nominal + v2:stall_short (routed), v1:camera_noise + v1:pose_far | 8 MuJoCo + 8 Isaac | 16 valid |
| dev-on | 4 (rep 0, reg) | Isaac | 4 valid |

## Checks

| check | result | evidence |
|---|---|---|
| (a) split job | PASS | `dev-off`: job `dress-l3-g0-jane-harness-seed-dev-off-1c74e6ef` (Isaac) + `…-mj` (MuJoCo), rows in cell order, `backend` on every row and on all 40 shift events, MuJoCo exactly {nominal, v2:stall_short} (the gated conditions in the arm, L2 off). Every rehearsal arm with both kinds split too. |
| (b) night | PASS | Rehearsal 3 (12 orders): first pass 0W/1L. WO-7586 (camera_noise reg, Isaac) ran twice more on each library: 4 fresh jobs (`rehearse-04ea8bae-{new,old}-r{1,2}`, ids 3ba8ded5 / c07a024e / 1086d905 / b93181e2, baseline repeats not from the shared cache). New done 2 of 3, current 3 of 3, so the majority is 0W/0L. Jane's table shows the repeat line, the note, the first-pass counts and the bar of 2. The night did not ship (`0 < 2`). `rehearsal-finished` and `dream-finished` carry `first_pass_*`, `reran`, `ship_floor`. |
| (c) escalation | PASS | All 12 day specs load `floor.escalation:make_hook`; no tracebacks. Two `trigger: "repeat"` asks: stall_long reg s940860, `asked_after: "l1"` (L1 RETRY_STAGE + reflex `r1:approach:precheck`, Jane chose REPLAN_TO_OBSERVED); camera_noise reg s940340, `asked_after: "l2"` (Jev RETRY_STAGE p 0.73, Jane chose REPLAN_TO_OBSERVED). Accounting: `realtime_calls` = Jane records sent = `llm_calls_jane` (1 and 2); `llm_calls` = Jev + Jane (1 = 0 + 1, 20 = 18 + 2). |
| (d) Veil | PASS | Night workspace inputs: 0 Veil hits, 0 redactions, no `night-workspace` violation (lineage 2's nights had 16, all `variant`). The reflex record shows `"plan": "precheck"` (WO-9470), never `variant`. `scripts/veil-lint.sh` flags only the allowed module name `learning.novel.judges` in the inputs. Jane's own report calls the rehearsal rig "the twin" (as every lineage-2 night report does); the output lint reports it (`veil-violation`, surface `night-output`). |
| (e) blow-ups | n/a | None happened in 63 episodes. Every job carried `blowup: "invalid"`. |
| (f) digest | PASS | The dress exam is `44ee3182dcbdcf76` from two checkout paths. Lineage-3 at `f089922` with the dummy tokens is `dc2166658b8b22c5` from both. After D40 it is `e71709a2490442b0` (no tokens) and `c95957776ecb5453` (dummy tokens) from both. Control: lineage 2 differs by path (absolute digest), as designed. |
| (g) events | PASS | 171 lines, all JSON, no missing fields (console contract 1.1-1.2). 63 shifts started, 63 scored. Every scored cell is declared by an `arm-started` with the same phase and backend. |

## Bugs found and fixed (main)

| commit | bug |
|---|---|
| `56a9464` | One `~/jh/src` per GPU box: two runners with different bundles (lineage 2's rounds at c5baecb11 and any runner from a newer main) re-synced it under each other's live lanes. Bundles are now per content (`~/jh/srcs/<content>/` + `IMPORTS.json`); current code never writes `~/jh/src`. |
| `c97f1bd` | A routed arm sent one `arm-started` naming every cell `isaac`, but the console keys arms by phase and backend. Now there is one pair of arm events per backend. |
| `57c39df` | `prepare` import-checked `origin/main`'s bundle, not `JH_SRC_REF` (a pinned lineage's). |
| `3b886be` | The two arms of a rehearsal installed the same harness on a fresh MuJoCo box at once. rsync's temp-file rename collided (rc 23) and the box sat out for 5 min. Installs are now serialised per box and package. |
| `7386e5c` | MuJoCo boxes also had one `~/jh/src`. A lineage pinned to its checkout and a smoke at main would re-run `prepare_mj` in turn. They are per content now. |
| `781c1ce` | A job that ended while its last lane's script was still finishing kept that lane's ledger entry (dead runner, slot held). A finished job now closes its lanes. |
| `f23b02a` | `stage status --reap` released stale entries on boxes outside the current campaign view without probing them. |

Every fix keeps lineage 2 unchanged: its digest stayed the same before and after in the same directory, and its night
goldens pass.

## Cost and boxes

| item | cost |
|---|---|
| jh-jh-dress-1 (g7.8xlarge spot, 2.2 h) | [cost] |
| jh-jh-mj-6, jh-jh-mj-7 (CPU, autoscale) | [cost] |
| night (Jane's tokens) | [cost] |
| day / dev Jane realtime, preflights | [cost] |
| **total** | **[cost]** |

All three boxes were terminated at 23:32Z. Hydration of the fresh g7.8xlarge (us-east-1) took ~15 min, not ~5. Its
cold EBS read the Isaac shader cache at ~6 MB/s.
