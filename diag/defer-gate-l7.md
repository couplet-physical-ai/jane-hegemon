# Defer gate in lineage 7: why 3 nights stopped (read-only diagnosis, 2026-11-22)

Gate: exam `night.defer_gate {ratio 1.25, slack 0.5}` (night/run.py `ship_check`). The value is the mean of the
stage row `l1_unsure` per paired shift, over first pass and repeats (night/spool.py `defer_score`). `l1_unsure` is
the number of monitor and decide answers in one shift that are None or not confident (floor/escalation.py `_timed`).
It is a **sum per shift**, so a shift that runs 6x longer asks about 6x as many questions.
Data: `rounds/<cand>[.n1]/night/rehearsals/rehearsal-*.json` rows. I recomputed every pair the way `defer_score` does
and reproduced every gate value exactly.

## 1. Stopped vs shipped: deciding rehearsals

| night | ship | pairs | new / old per shift | worst order (new vs old unsure, shifts) | without that order | shifts new>old / new<old |
|---|---|---|---|---|---|---|
| g1-e1787556 n1 | defer gate | 110 | **3.25 / 0.87** | WO-1282 `<held-out task>`/nominal/hard: 316 vs 34 (x1) | **0.38 / 0.57** | 8 / 34 |
| g2-e8208c4a n1 | defer gate | 106 | **3.38 / 0.93** | WO-1282 `<held-out task>`/nominal/hard: 280 vs 34 (x1) | **0.74 / 0.62** | 12 / 31 |
| g3-8d13a092 n1 | defer gate | 71 | **4.20 / 0.68** | WO-6473 T491/v:stacked/hard s940160: 279 vs 7 (x3: 206+72+1) | **0.28 / 0.60** | 6 / 28 |
| g3-8d13a092 n0 | shipped | 66 | 0.44 / 0.50 | WO-6473: 7 vs 1 | 0.34 / 0.49 | 8 / 16 |
| g2-32814787 n0 | shipped | 98 | 0.94 / 0.58 | WO-5209 `<held-out task>`/`<challenge>`/hard: 28 vs 4 | 0.66 / 0.55 | 12 / 26 |
| g2-32814787 n1 | shipped | 98 | 0.69 / 0.57 | WO-3557 T482/v:snag/hard: 21 vs 3 | 0.48 / 0.55 | 7 / 20 |
| g1-338a3232 n0 | shipped | 77 | 0.44 / 0.57 | WO-1104: 6 vs 5 | 0.37 / 0.51 | 12 / 21 |
| g1-338a3232 n1 | shipped | 76 | 0.41 / 0.62 | WO-8956: 7 vs 4 | 0.32 / 0.57 | 7 / 26 |

- In each stopped night, **one order accounts for 95-109 % of the excess**. With that order removed, all three
  pass the gate: 0.38 vs a bound of 1.21, 0.74 vs 1.28, and 0.28 vs 1.25.
- On every other shift, the stopped libraries are less unsure than r1, just like the shipped ones. New is lower on
  28-34 shifts and higher on only 6-12. The median is 0 for both libraries.
- With each shift capped at 5, the stopped nights read 0.37/0.61, 0.46/0.66 and 0.39/0.68. Those are the same as the
  shipped nights.
- Shipped nights have a worst order too, but at only 7-28 unsure per shift.
- By scenario, all the excess sits in `hard` and in one variant per night. g1: `nominal` 24.7 vs 3.5 per shift, 13
  shifts. g2: `nominal` 40.3 vs 5.9, 7 shifts. g3: `v:stacked` 14.1 vs 0.6, 20 shifts. On `reg` the new library is
  lower in all three: 0.02/0.27, 0.14/0.22 and 0.10/0.32.

## 2. What happens on the runaway order

| shift | wall s new / old | questions new / old | unsure new / old | outcome new / old |
|---|---|---|---|---|
| g1 n1 WO-1282 | 1932 / 312 | 657 / 105 | 316 / 34 | done (robot_verify_miss) / done |
| g2 n1 WO-1282 | 1713 / 312 | 799 / 105 | 280 / 34 | done (robot_verify_miss) / done |
| g3 n1 WO-6473 fp | 1068 / 160 | 347 / 67 | 206 / 1 | not done / done |
| g3 n1 WO-6473 repeat 0 / repeat 1 | 867 / 284; 184 / 278 | 321 / 67; 67 / 67 | 72 / 3; 1 / 3 | not done / done; done / done |

Mechanism: the same change shows up in all three night-1 libraries. Diff of `workspace/lib/rust/jl-skills/src/
{failures,ladder}.rs` against jl-seed-083a1035 shows new "posed" failure causes, each with a longer recovery ladder:
- g2: NotSeated(OnLip/Turned), OffLine, Covered, Toppled, mapped to LookAgain->Regrasp/Replan.
- g3: NotSeated, Stacked, OffLine, OnSide, mapped to Settle->LookAgain->Regrasp->WristLook->RegraspDeeper.
- g1 also had "lost sight of the item" -> NotSeen. In her final library, Jane reverted that change and moved
  Unknown back to settle-first.

On r1, these texts were Unknown and the shift ended after Settle/LookAgain. On the new library, the order keeps
cycling through the extra steps for 15-30 min, and every monitor tick is asked again. On WO-1282, r1's hand checker
already sits in the unsure band: 32 % of its questions are unsure even on r1. The new library asks 6-8x as many
questions, and 35-48 % of them are unsure. The row carries no `l1_kinds`, so monitor and decide cannot be split from
the stored data. Jane read that the decide answers are confident, which points to monitor ticks during the extra
recovery steps.

On the same order, the shipped g1-e1787 n0 library took 608 s, asked 174 questions and had 60 unsure. That is a
milder version of the same pattern, and it stayed within the bound.

## 3. What Jane saw, and when

- Her report table prints one line: "not sure ..., per order: new X, current Y over N runs". That is the mean.
  `table_repeated` / `table` in night/spool.py have **no per-order not-sure column**. The README paragraph
  (night/run.py, "Handing on") still says the rig "shows them per order next to wins and losses".
- **g1 n1**
  - Rehearsal 1 (8 orders, result about 15:49): 34.8 vs 4.6. Jane guessed WO-1282 from her day logs.
  - Her memory note `rehearsal-not-sure-gate.md`: "rehearsal tables give no per-order not-sure counts".
  - She reverted the lost-sight change, then sent rehearsal 3 at 15:53.
  - Rehearsal 3: 2.02 vs 0.89. WO-1282 had 174 unsure. Without that order, 0.40 vs 0.58.
  - Rehearsal 3 was cut at 16:51 with all 84 cells done and 1 repeat pair missing. The decision went back to
    rehearsal 2.
- **g2 n1**
  - Rehearsal 1 (result about 02:18): 3.38 vs 0.93. She blamed WristLook (wrongly placed) and replaced it with Replan.
  - Rehearsal 2 (46 orders) brought WO-1282 down to 72 questions / 13 unsure. The gate **passed: 0.70 vs 1.27**,
    with W-L 5-1.
  - It was cut at 03:08 with all 46 cells done and 1 repeat pair missing, so rehearsal 1 decided. Jane also noted
    that lab-check's replay shows no confidences, so she could not estimate the count before rehearsing.
- **g3 n1**
  - Rehearsal 1 (14 runs): 1.50 vs 0.43. She suspected holds or give-up paths and never found the order.
  - Rehearsal 2: 4.20, driven by WO-6473. That order was discordant, so it ran 3 times and was counted 3 times.

## 4. Verdict: mostly (b), with a narrow real core (a), made unfixable in time by (c)

- **(b) Measurement.** A per-shift mean of a per-shift sum has no robustness. The ~4-6x is one runaway shift out of
  71-110. The denominators are identical, since the pairs are shared. Repeats amplify the effect only when the
  runaway order is discordant: g3, x3.
- **(a) Real, but local.** On that one order, the new ladder loops 6x longer and really would hand on 280-316
  questions. That is worth catching. It is not "more unsure on the same questions": on matched questions elsewhere
  the new library is less unsure.
- **(c) Visibility.** The README promises per-order counts that the table does not show. Jane had to guess the
  culprit from day logs: right in g1 and g2, wrong in g3. In g1 and g2 her fixes were cut by the hard cap, and the
  g2 fix had already passed.

## 5. Options (night tools and README only; no gate or threshold change)

1. **Show per-order not-sure counts in the rehearsal table** (night/spool.py, both table functions).
   - Add new/current unsure per order, plus a line naming the top 3 orders and their share of the excess.
   - Carry `l1_kinds` on the stage row, so the table can split monitor from decide.
   - This makes the README's "per order" true. Jane would have seen WO-1282 or WO-6473 at about 90 % of the excess
     after her first rehearsal, in all 3 nights.
   - Expected effect: a correct culprit in g3 and about 1 h of guessing saved in g1 and g2. g2's fixed variant had
     already passed; g1's still needed one more pass on WO-1282, at 174 unsure.
2. **README "Handing on" paragraph.** Say that the count is a sum over each shift.
   - An order that loops in recovery asks on every monitor tick, so a single order can carry the whole mean.
   - New ladder steps (LookAgain/Regrasp/Replan/WristLook) re-pose the monitor question on stations where r1 is
     already unsure.
   - Suggest checking the top order with a targeted `rehearse --orders WO-…` before a full rehearsal.
   - Expected effect: Jane bounds ladder length or step count on new causes up front, as in g3 n0, which shipped
     with WO-6473 at 7.
3. **Expose would-defer before rehearsing, plus a cap ETA** (night tools).
   - lab-check/replay prints each library's unsure count per order. The monitor is already called there; only the
     `confident` flag is missing from the output.
   - `rehearse --status` warns when the repeat stage will not finish before the hard cap. g1 and g2 each lost a
     finished first pass to one missing repeat pair.
   - Expected effect: the culprit is caught offline in minutes, and the last rehearsal is sized to finish.
     g2 n1 would have shipped on its passing rehearsal 2.
