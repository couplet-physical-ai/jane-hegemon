# Lineage 11 sealed final: ADOPTED (aggregates only)

Champion `g2-77aae20fee97cc56` (gen 2, promoted 10:07:17Z Nov 28) vs the gen-0 seed `g0-jane-harness-seed`.
Final started 10:22:26Z, `runs/lineage-11/final.json` written 18:15Z Nov 28 under the pre-registered rule
(`runs/lineage-11/ADOPTION-RULE.md`, sha256 13f97732…, registered 2026-11-25T21:49:18Z). adopt = **True**;
all 8 criteria pass. Exam digest 32383d781b14dc0b; held-out sets sealed by the Vault (12 opaque scenario tokens).

## Up front

**1. With and without the 2 sealed tasks whose imported kit modules hold a gen-1 leaked phrase** (of 7 sealed
first-time tasks; rule of diag/dossier-backaudit.md; tool scratch/jh-l11-final/with_without.py, validated: its "all"
F equals the arms' first-time events and final.json exactly).

| held-out first-time F | champion | seed | gain |
|---|---|---|---|
| all 7 tasks (36 scenarios, 864 valid runs per arm) | 0.972 | 0.694 | +0.278 |
| without the 2 (26 scenarios; 240 runs per arm dropped) | 0.962 | 0.731 | +0.231 |

Unresolved runs 0. The gain stays large and positive without the two tasks.

**2. Dev vs sealed first-time gap** (gap = dev F − sealed F, champion): dev F 0.928 (gen-2 verdict, 9 first-time dev
tasks) vs sealed F 0.972 → **gap −0.044** (sealed higher; −0.034 without the 2 tasks). Far inside the 0.15 trigger. The
sealed set is easier than dev for both arms (seed dev F 0.501 vs sealed 0.694), so the paired gain is the number to
read: dev +0.427 (lower bound 0.421), sealed +0.278 (+0.231 without the 2).

**3. Provenance.** g2's candidate was drafted from gen 2's dossier only (gens/gen-2/draft-attempts.jsonl: each attempt is one drafter call
whose inputs are its system and user prompts as recorded). The dossier was built by the pack after the gen-1 void was
settled (08:27Z Nov 27), with jh-dossier-clean's fix (no live diagnosis.md; first-time content as aggregates only); the
in-pack D133 check ran on it before the call, and today's re-check (scripts/dossier_check.py, sealed-inclusive) finds
0 hits on gens/gen-2/dossier.md and on both tested candidates' files (scratch/jh-g2-leakcheck/cands.json). The gen-1
candidates' own words: 0 of 1724 / 1358 8-word shingles in gen 2's dossier (diag/l11-g1-void-plan.md 4.3).
The first three drafts (09:1xZ Nov 27) were REFUSED by the in-pack check: one line each time held a 2-word ordinary term
that is also in the work-order field of 2 of 7 sealed tasks; the core failed closed. Investigated blind and ruled
CHANCE by the overseer (09:27Z / 09:51Z Nov 27: no task content, term absent from train logs and seed text; base rate
of such sealed 2-gram hits 2/60 in L3-10 candidate files); the term is in NONE of the drafter's inputs (re-checked
today: 0 hits on the system and the first user prompt; the repair prompts' hits are the quoted rejected text). Repair
message fix pushed 5e6011be; the fourth draft (10:11:44Z Nov 27, first attempt after the restart) passed with 0 hits;
postdraft word check 0 and semcheck 0 flags on all three candidates. Night libraries: the gen-1 leaked phrases occur 0
times in all 26 shipped libraries; D133 fragments there are at the seed's own rate and no whole sentence is in any
first-time or sealed task text (diag/l11-g2-leak-check.md). final-scan.json PASS (24 libraries, 0 own-package hits).
Public ledger entries (found Nov 28): lineage 11's freeze removed the 7 held-out packages but left their 7 entries
(authoring metadata, titles included) in the public tasks/diversity-ledger.json through the lineage; at lineage 10 such
entries had been moved to the sealed supplement by hand. No input could read them: the drafter is a tool-less prompt
call (its recorded system and user prompts are its whole input) and the pack's dossier code never opens the ledger;
Jane's night sandbox binds no repo path (only its staged runtime, workspace and home under /data/floor); lane bundles
carry floor/, veil/, jane/, the task kit and the allowed packages, never the ledger (0 of the 65 bundles built on the
controller host). Checked read-only, counts only: 0 hits of the 7 ids, their titles or the ledger's file name in the 2 dossiers,
the 32 drafted-candidate and recorded-prompt files, 3,199 night-library files, 280 night prompt and transcript files
(Jane's full session logs, 322 MB) and 19,880 night-workspace text files; 0 title hits in the drafter's skill and
objective text (pack/, jane/). The only other repo files naming them are Hegemon-side (the pre-registered adoption rule,
the exam's planning notes), equally outside every input. From lineage 12 the freeze moves such entries itself
(scripts/freeze.sh runs tasks.diversity reseal), and a test fails if a public entry has no package.

## Numbers (final.json)
| arm | runs | score | objective | known | first-time |
|---|---|---|---|---|---|
| champion dev | 382 | 0.925 | 0.926 | 0.924 | 0.928 |
| champion guard | 200 | 0.910 | - | 0.910 | - |
| champion held-out | 120 | 0.938 | 0.903 | 0.833 | 0.972 |
| seed held-out | 120 | 0.729 | 0.764 | 0.833 | 0.694 |

Criteria: dev_gain PASS (delta 0.216, one-sided 90% lower 0.213 (CI90 0.211..0.221)); guard PASS (0.9104 vs seed 0.9104 - 0.05); heldout_score PASS (objective 0.9028 (known 0.833, first_time 0.972) vs seed 0.7639 (known 0.833, first_time 0.694)); heldout_categories PASS ((no categories)); dev_parts PASS (known delta 0.006, lower 0.001; first_time delta 0.427, lower 0.421); heldout_parts PASS (known delta 0, lower 0; first_time delta 0.278, lower 0.278); pack_dev PASS (ok); pack_heldout PASS (ok)

Held-out known part: champion = seed (0.833 both): the held-out gain is all first-time.

## World-artifacts note (qualifies ABSOLUTE scores; changes no verdict)
- 240 Hz step artifacts (diag/l12-convergence-audit.md): stiff light-part detents, compliant static depth, impacts into
  interferences, free parts released on chamfers resolve differently at 480 Hz; the L12 world moves to 480 x 64.
- HALF-COULOMB FRICTION UNDER APPLIED LOADS (l12-world/mimic-fix.md 6.1): every lineage L1-L11 ran with
  physxScene:enableExternalForcesEveryIteration unauthored (USD default off; PhysX / Isaac Lab default on). With it
  off, friction resisting a load applied as a force or effort (rig pulls and pushes, the gripper's closing effort, a
  weight applied as a force) came out at about HALF of Coulomb (probe seal release 11 N vs Coulomb 20.3 N; held light
  parts mu_eff 0.35-0.5 vs pads' mu_d 0.8), at every iteration count tested; the same flag caused the GPU two-hand
  throws (now INVALID-class in L12). SCOPE IN LANE EPISODES (jh-l12-heavyhold, l12-world/heavyhold.md, 17:39Z): under
  real scene gravity in the lane path, flag-off friction at slip onset was 0.61-0.64 vs 0.69-0.73 flag-on and 0.739 at
  the converged reference (Coulomb 0.8-1.0), i.e. about 0.85 of converged, NOT half; one-hand holds and carries of
  1.0-1.5 kg parts held on both. The "half of Coulomb" applies to loads applied as forces/efforts (rig pulls, the
  probe seal, a weight applied as a force). Separately, flag-off lost a 1.5 kg box held by TWO hands at first touch
  in 4 of 4 runs (the finger pump; pads 147-2202 N), which flag-on holds. The heaviest part a scripted reference picks
  up is 0.7 kg (T932), succeeding either way.
- ROBOT AND KIT COLLIDERS SHRUNK BY CONVEX COOKING (l12-world/gripcook.md; bottle author's finding 16:58Z Nov 28): Isaac's
  convex cooking drops hull points within ~0.7 mm of a hull. In every lineage L1-L11 the OpenYAM's 48 convex hulls per
  arm were cooked 0.03-10 % smaller than authored: finger pad faces sat a median 0.2-0.4 mm behind their authored
  surface (pad centre ~0, inner half ~0.3 mm, edges up to 1.45 mm), arm-link faces up to 0.44 mm short of their authored surface. Effect on a
  pad-centred grasp: hundredths of a mm and ~1 % pad force; on arm-to-scene contacts: up to ~0.4 mm less body. The
  LINEAGE TASK KIT was NOT affected: its packages' colliders are exact PhysX shapes (non-sealed: 7,032 boxes, 56
  capsules, 55 cylinders (exact custom geometry, not cooked), 1 mesh in one package, pending its read-back; the 7
  sealed L11 packages: 283 colliders, all boxes, no mesh, aggregate scan 18:3xZ Nov 28). Shrunken convex task pieces
  were a SET-suite matter (report-only in L11). Same world for every arm: no verdict changes; qualifies the robot's
  absolute contact geometry.
- It hit every arm of every lineage identically (same world, same solver), so paired comparisons and verdicts stand;
  absolute success rates were measured in a world with weaker-than-real friction under applied loads and should be
  read as such (direction per task unknown: weaker friction both helps slides and hurts holds).
