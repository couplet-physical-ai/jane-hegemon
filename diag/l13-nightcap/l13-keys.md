# L13 exam keys: every key lineage 12 carried, its lineage-13 value and the ruling it comes from (jh-l13-nightcap, Dec 2 2026)

Worker jh-l13-nightcap for Hegemon (brief `briefs/jh-l13-build-common2.md`; gap procedure step 5c, checklist item 2 of
`diag/l11-l12-gap-procedure.md`). This is the content of the ruled-values file for lineage 13, not the file itself:
**Hegemon writes the values** (`scratch/jh-l13-write/keys-ruled.lineage-13.json`, the tool `gap-keys.py` / a lineage-13
`l13_keys.py` modelled on `scratch/gap/l12_keys.py`). Basis: the dry diff of my step-5 plan exam
(`scratch/jh-l13-nightcap/lineage-13.DRY-plan-only.json`, written in `wt/jh-l13-nightcap` at e2bb06b2, lab 9ddb6bf,
132 lanes) against `pack/exams/lineage-12.json`. No first-time task id is named here.

Status words: **plan** = the step-5 plan writes the lineage-13 value itself; **same** = carried unchanged and the
ruling that made it still binds lineage 13 (no new ruling needed, Hegemon confirms "same"); **recheck** = the night
recheck decides (`scratch/jh-l13-nightcap/l13recheck.py`, variance-plan.md section 6); **OPEN** = needs a ruling or
a build item before the freeze; **new** = a key lineage 12 did not have.

## 0. The open ones first

| key | why open | what decides it |
|---|---|---|
| `night_counts`, `nights`, `night_gate.{sigma_n, min_baseline_nights, min_candidate_nights}` | recheck decides 12 / sigma_N 0.021 for STATIC (all 6 draws); half of OVERALL is K_D, spread unmeasured | Hegemon: keep 14 / 16 / 2, 0.023 until B8 (my recommendation), or write 12 / 0.021 |
| `night.resume_once` | W: recheck says 6 (lineage 12: 7); M: 30 -> 60 only with the 150-min cap | Hegemon (W, D125 rule re-applied) + the cap route (below) |
| the night cap (new: `night.cap_min` or a seed override) | the cap lives in the seed recipe (120); Amendment 13 wants it sized: 150 recommended | overseer / Hegemon: route (a) exam key (code) or (b) seed override (conflicts with Amendment 20) |
| `required_candidate` | still lineage 12's `research/L12/candidate` (the force bet, D134 item 5) | Hegemon: lineage 13's gen-1 required candidate, or drop the key |
| `world_marker` | still `world-l12` (lab 83bd936); lab moves to 9ddb6bf (static path inert, G-S4 to prove) | Hegemon: keep world-l12 if G-S4 shows equal static hashes, else a `world-l13` marker; text must name 9ddb6bf |
| `seeds.dev_base` / `seed_scheme` | plan: "NOT moved" (no dev offsets left) | gapfix's `lineages/lineage-13/boundary.patch` (969000-969999) + SEED_PAGES (C3 (i)); guard 968000 +12..+15 |
| `first_time_carry` | plan writes none; lineage 12 carried 8 never-scored tasks | C10 + G-S6 (boundary dry): whether the boundary rebuilds it (the recheck's count is 12 either way) |
| `first_time` (the family-6 extra) | lighting rule C printed for it | Hegemon reads the written exam (C10) |
| `gpu_kinds.salt` | "lineage-12" | Hegemon: "lineage-13" (each lineage salted its own: lineage 11 -> 12 precedent) |
| `era2_step` | plan {n 5, end_after_gen 1} | D99 step 5 (plan): confirm |
| `start_library` | lineage 12's two choices carried | Amendment 20 fixes the start library c7270ff6 by the driver's seed rule; confirm the key is inert or rewrite it |
| `tasks_kit.dressing` | kit4-ea4ba871; the materials lots (kit2, c1, l2) merge into the code base | confirm the static suite's kit digest is unchanged (G-S2 digest match) |
| DYNAMICS keys (new) | `dynamics` block (jh-l13-pack's interface), `rule.parts` ¼ / ¼ / ½ with tolerances, lane physics key 960 Hz | B1-B8 (jh-l13-dynexam, jh-l13-pack); none exists today |

## 1. Every key, lineage 12 -> lineage 13

| key | lineage 12 | lineage 13 | status | ruling / source |
|---|---|---|---|---|
| `_doc` | step-4 text + D134 lines | plan's step-5 text | plan + OPEN | Hegemon adds the lineage-13 lines (world, seed Amendment 20, DYNAMICS, cap) as lineage 12's DOC_LINES did |
| `backend` | isaac | isaac | same | static stages on the lab's PhysX; dynamics cells PhysX 960 Hz (Amendment 14) live in their own key |
| `blowup` | invalid | invalid | same | Hegemon 10:23Z Nov 29 (carried from lineage 11) |
| `blowup_check` | v2 | v2 | same | Hegemon 10:23Z Nov 29; boundary-js 2b |
| `candidates_tested` | 1 | 1 | same | D122 item 2 (one candidate besides the null) |
| `champion_repeat` | {gate, from_gen 1, guard, lanes paired} | same | same | D126 (paired release); D122 |
| `conditions` | P4a's 6 | P4a's 6 | same (plan keeps them) | D99 step 5 plan |
| `deep_contact_audit` | v2 | v2 | same | Hegemon 10:23Z Nov 29 (L12 LANE RULE) |
| `dev_on_reps` | [0] | [0] | same | D122 item 4 (lean night library) |
| `dev_reps` | default 3 + regression 5 P4a scenarios x 1 | same | same | D122 item 4 (recheck section 5 confirmed at lineage 11); the recheck's lean row binds with it |
| `digest_paths` | relative | relative | same | carried since lineage 10 |
| `episode_wall` | 480x64 | 480x64 | same for static | overseer ~11:45Z Nov 28; dynamics cells' wall is their own (B3 / B6) |
| `era` | 2 | 2 | same | D99 |
| `era2` | step-4 bookkeeping | step-5 (reserve +2 pick-and-place retirements, put_back, conditions_cut, reflex_only) | plan | D99 step 5; D101 dollar terms at their tops |
| `era2_step` | {n 4, end_after_gen 1} | {n 5, end_after_gen 1} | plan (confirm) | D99 step end rule (lineage 12 ended at gen 1's verdict) |
| `escalation_triggers` | [repeat_family] | same | same | carried |
| `families` | [0,1,3,5,6,7,8,9] | same | same | D99 (old suite; Amendment 19: no materials suite) |
| `first_time` | 3 tasks, dev list, tokens file | 4 tasks (3 + the family-6 extra), no dev list yet | plan + OPEN (C10) | D99 note 26 (extra not counted); the Vault's draw at the freeze writes dev / held-out |
| `first_time_carry` | 8 never-scored tasks | absent | OPEN | C10 / G-S6 |
| `gates` | first_time_l2on net-cells 0.05 | same | same | carried; per-top-line gates are B4's (new) |
| `gpu_kinds` | 4500 / 6000 kinds, share 0.12, salt lineage-12, max_wait 120, void_after 720 | same except salt | same + OPEN (salt) | D122 addendum items 4, 8; salt per lineage (Hegemon) |
| `graduated` | 32 tasks | plan's 6 (family 0) + the boundary's graduation (families 1-9 + lineage 12's first-time dev) | plan | D99 step 5; scripts/lineages.py rotate_graduation at the boundary |
| `guard_profiles` | [reg] | [reg] | same | carried |
| `heldout_tokens_file` | lineage-12's | "" | plan (freeze writes it) | `vault/digests/lineage-13.tokens.json` at the freeze |
| `invalid_task_gate` | max_frac 0.05 | same | same | overseer 05:39Z Nov 28 |
| `lab_commit` | 83bd936 | 9ddb6bf | plan | dynamics RULINGS 11:04Z Dec 2 (lab-l13); C4 one pin + G-S4 |
| `lane_boot` | paused | paused | same | D109 |
| `lean_nights` | on_nights [0, 1] | same | same | D122 item 4 |
| `ledger_base_in_champion` | true | true | same | D122 item 8.5 |
| `library_view` | narrow | narrow | same | carried |
| `night` | tz, local_end, rerun 2, floor 2, hard_cap, defer_gate 1.25/0.5, gpu_train, vlm_refresh, frames_extra, library rust, ship_style refuse, resume_once {7, 30}, clock_lines | same, with resume_once OPEN | same + recheck + OPEN | D34 / D42 / D43 / D53 / D56 / D67 / D68 / D73 / D110 r5; resume_once D125 item 4: **W = recheck section 3 = 6** (median last w - l of lineages 9-12's shipped nights 13, halved; lineage 12: 7); **M 30 -> 60 with the cap 150** (variance-plan.md section 3) |
| `night_counts` | {14, 14, 2} | recheck: {12, 12, 2}; recommended {14, 14, 2} until B8 | recheck + OPEN | D122 item 1, D127 r10, Nov 25 13:46Z rule 2 (largest any draw decides = 12, all 6 draws) |
| `night_gate` | sigma_n 0.023, repeat_nights all, min_baseline 14, min_candidate 12, drift_void false, from_gen 1 | recheck: 0.021 / 12 / 10; recommended 0.023 / 14 / 12 until B8 | recheck + OPEN | D122 items 3-4 (lean floor 0.021), D134 (per-arm weak nights) |
| `night_slots` | per_box 6 | same | same | D122 item 1 / D92 |
| `nights` | 14 | follows night_counts.candidate | recheck + OPEN | D122 item 1 |
| `null_candidate` | from_gen 1 | same | same | D120 addendum / D122 item 1 |
| `objective` | scenario-mean | scenario-mean (phase A) | same | P-14 phase A (tree weighting only at phase B, not L13) |
| `profiles` | [reg, hard] | same | same | carried |
| `regression_gate` | max_lost_per_28 3 | same | same | D119 |
| `reps` | 4 | 4 | same | carried |
| `required_candidate` | research/L12/candidate (gen 1, sha 39931767...) | carried as is | OPEN | D134 item 5 was lineage 12's force bet; a lineage-13 ruling needed |
| `seed_check` | true | true | same | freeze seed check (G-S5) |
| `seed_scheme` | per-cell, stride 20, owned dev [6, 11], guard [8, 11] | carried; must follow the new dev page | OPEN (gapfix) | C3 (i): boundary.patch 969000-969999 + SEED_PAGES; guard +12..+15 of 968000 |
| `seeds` | train 940100 x 2, dev 967006, guard 968008 | carried (plan: NOT moved) | OPEN (gapfix) | as above; G-S5 |
| `sense_touch` | reg zero / hard faults | same (plan prints the same hard faults) | same | carried (wrist sensor faults) |
| `shared_claims` | stale_s 600 | same | same | jh-night-repeat / lockfix (baseline lock) |
| `start_library` | two hybrid-rs choices | carried | OPEN (confirm) | Amendment 20: start library c7270ff6 by the seed rule |
| `task` / `task_family` | P4a / 0 | same | same | carried |
| `task_packages` | per_cell | same | same | Hegemon 10:23Z Nov 29 |
| `tasks_kit` | restore_branch, dressing kit4-ea4ba871, colour linear | same | same (confirm with G-S2) | D58, D79/D80; L12-NOTES 01:46Z (colour) |
| `touch_record` | true | true | same | Hegemon 10:20Z Nov 29 (force bet) |
| `veil` | reflex_key plan, lab_dressing p4a-6bdcf7b1, shift_times staggered | same | same | carried; a dynamics launcher must pass the canary (B7, Amendment 19) |
| `vla` / `vlm` | lineage-12 bookkeeping | lineage-13 `_doc` | plan | D59 / D61; D101 addendum 1 |
| `world_marker` | world-l12 (lab 83bd936) | carried | OPEN | Hegemon; G-S4 |
| night cap (new key or seed override) | recipe night_max_min 120 | 150 recommended | new + OPEN | Amendment 13; variance-plan.md sections 3-4 |
| `dynamics` + `rule.parts` (new) | - | the R1 block | new + OPEN | Amendments 8, 12, 14, 16-18; B1-B8 |

## 2. Checks for the written exam (before the freeze)
- Re-run the recheck on the WRITTEN exam (after the boundary patch and the ruled keys):
  `cd /data/jane-hegemon/scratch/jh-l13-nightcap && timeout 3100 ./run.sh --exam <written exam> --tag written`,
  then `timeout 5400 ./draws.sh` with the written exam's path (edit `--exam` in draws.sh): want decided n equal on
  every draw, and equal to the count written (or the larger, by the rule).
- `gap-keys.py <exam> keys-ruled.lineage-13.json --code <wt>`: ALL THREE HOLD (G-S9). Its `--recheck-json` part is
  lineage-11 specific: give it the ruled values directly (as lineage 12 did) and keep the recheck's JSON beside it.
- `lineages/lineage-13/capacity-plan.json` `nights_max` 1 (lineage 12's rule) and `override.nights_in_flight` = the
  candidate's count + null (16 if 14 is kept, 14 if 12).
