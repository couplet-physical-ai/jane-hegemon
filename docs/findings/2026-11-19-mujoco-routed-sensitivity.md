# MuJoCo-routed cells: are they blind to library changes? Lineage-4 routing options (Nov 19)

**Question** (Hegemon, after [MuJoCo rehearsal parity](2026-11-19-mujoco-rehearsal-parity.md)). D33 sends the L2-off
cells of 8 conditions to MuJoCo in every split: 32 of 84 night-rehearsal orders, and 56 of 182 dev-off cells and 32 of
84 guard cells per library. On MuJoCo the new and old libraries almost always tie. Is dev K on those cells blind to
library changes? If so, how much of K's sensitivity is lost, and is K biased? What would each lineage-4 option cost in
Isaac lanes? Worker mj-sense, Feads robot-t0d. Existing data only: no boxes, no new runs.

## Answer

- **MuJoCo dev cells are library-blind.** In lineage 3, 224 MuJoCo dev-off pairs (candidate vs champion on the same
  cell, seed and rep) showed **0 discordant pairs**. That includes the 56 where the candidate's library differed from
  the champion's (3a9f5030 vs ca293f89; 95 % CI 0–6.4 %). MuJoCo is deterministic, so a library effect would show as
  any discordance at all, and none shows. The rehearsal data (train cells, ~21 libraries) agrees: on the same orders
  MuJoCo shows 3 non-ties in 702 (all in v2:stall_long, which Isaac shows too), and Isaac shows 17. The mechanism is
  known: on MuJoCo, every frame-judge question goes unanswered (6,597 of 6,597).
- **But Isaac sees no library effect on those cells either, for the libraries so far.** In lineage 2 (everything on
  Isaac), a changed library made dev cells disagree with the champion no more often than an unchanged one did. In the
  8 D33 conditions: 5.7 % vs 7.0 %, an excess of **−1.3 pp (95 % CI −4.7 to +2.1)**. In the other conditions: +1.5 pp
  (−1.8 to +4.7). So the dilution has cost nothing measurable yet. The loss is structural and applies to the next
  library that acts through the cameras: about **38 % of K's scenario weight** cannot register it. For a uniform
  effect that is **~37 % of K's z** (MDE ×1.58).
- **K bias is not detectable.** Measured on Isaac as library-differs minus library-same, the D33 effect is −1.3 pp per
  cell. If the dev cells were blind, K would read 16/42 × 1.3 = **+0.5 pp optimistic (CI −0.8 to +1.8 pp)**.
  mj-rehearse's Isaac loss asymmetry on these conditions (3 wins / 14 losses) is the signature of a single cached
  baseline row, not evidence of a library effect: the baseline succeeded in 31 of its 32 cells, so a new library
  could only lose there. Even taken at face value, it implies +0.6 pp.
- **F is all Isaac.** All 288 first-time dev pairs (T302, T306) ran on Isaac. The router sends every kit task to Isaac
  (also T4xx), and the kit refuses MuJoCo.
- **Verdict for the ruling:** blind, so **(iii) is taken with (ii)**. Both together are one exam change: **delete the
  `routing` key from lineage-4.json**. That puts every cell on Isaac by the lineage 1–2 path. It needs ≥ 70 Isaac
  lanes (80 is D64's plan) to keep the 6 nights unqueued, and costs about **+23–31 min of dev** per generation.

## A. Paired sensitivity, per backend

**Data.** Every measured candidate's dev-off cells in lineages 2 and 3, paired with the champion's on the same
(scenario, rep, seed) and the same night (candidate night k vs champion night k; the champion in every generation is
the seed `g0-jane-harness-seed`, library ca293f89 on both nights). Both rows valid. The backend is the row's `backend`
field (D24). "Library differs" means `files_sha` of the night's `library_out` ≠ the champion's. A night that shipped
differs, and one that kept ca293f89 does not.

- Lineage 2: 6 measured candidates, 12 night arms, 6 differing. Every cell ran on Isaac.
- Lineage 3: 2 measured candidates, 4 night arms, 1 differing (g1-2a68, night 1, 3a9f5030, shipped). The D33 cells ran
  on MuJoCo.
- **Guard:** no candidate reached guard, so only the champion's own guard exists and nothing can be paired.
- **Dev-on:** L2 on is always Isaac.

| backend | library | conditions | pairs | discordant | rate (95 % CI) | W / L | mean Δ |
|---|---|---|---|---|---|---|---|
| Isaac (L2) | differs | D33 8 | 384 | 22 | 5.7 % (3.8–8.5) | 6 / 16 | −0.026 |
| Isaac (L2) | same | D33 8 | 384 | 27 | 7.0 % (4.9–10.0) | 11 / 16 | −0.013 |
| Isaac (L2) | differs | other 13 | 624 | 75 | 12.0 % (9.7–14.8) | 39 / 36 | +0.005 |
| Isaac (L2) | same | other 13 | 624 | 77 | 12.3 % (10.0–15.2) | 35 / 42 | −0.011 |
| Isaac (L3) | differs | other P4a + F | 196 | 13 | 6.6 % (3.9–11.0) | 5 / 8 | −0.015 |
| Isaac (L3) | same | other P4a + F | 588 | 25 | 4.3 % (2.9–6.2) | 12 / 13 | −0.002 |
| **MuJoCo (L3)** | **differs** | D33 8 | 56 | **0** | **0 % (0–6.4)** | 0 / 0 | 0 |
| **MuJoCo (L3)** | **same** | D33 8 | 168 | **0** | **0 % (0–2.2)** | 0 / 0 | 0 |

**|Δ| per scenario** (per arm, the mean over reps):

| backend, library | scenarios | Δ = 0 | p90 | max |
|---|---|---|---|---|
| Isaac, D33, differs | 96 | 80 | 0.25 | 0.25 |
| Isaac, D33, same | 96 | 70 | 0.25 | 0.50 |
| Isaac, other, differs | 194 | 130 | 0.25 | 0.75 |
| Isaac, other, same | 270 | 197 | 0.25 | 1.00 |
| MuJoCo, D33, either | 64 | 64 | 0 | 0 |

**Library-induced discordance** (library differs − library same; cluster bootstrap over arm × scenario, 4,000
resamples):

| | excess discordance (95 % CI) | difference in mean Δ (95 % CI) |
|---|---|---|
| Isaac, D33 conditions (L2) | −1.3 pp (−4.7, +2.1) | −1.3 pp (−4.7, +2.1) |
| Isaac, other P4a (L2 + L3) | +1.5 pp (−1.8, +4.7) | +0.6 pp (−2.6, +3.9) |
| Isaac, F tasks (L3) | +0.9 pp (−1.4, +4.2) | +1.9 pp (0.0, +5.1) |
| MuJoCo, D33 conditions (L3) | 0 (exactly; deterministic) | 0 |

**The test.** With no library effect, MuJoCo's discordance is exactly 0 (deterministic: 0 of 168 same-library pairs
here, and 80 of 80 cells identical over 3 runs in mj-rehearse). The observed 0 of 56 is that value. On dev alone, at
matched library-differs status, Isaac cannot be told apart from "no library effect" either (CI above). Dev data alone
therefore cannot separate "MuJoCo is blind" from "the libraries did nothing there". Three things separate them:
1. **The rehearsal data.** The same 21 or so libraries on the same train orders: MuJoCo 3 non-ties in 702, Isaac 17.
2. **The mechanism.** Frame judges abstain on every MuJoCo shift.
3. **The one MuJoCo order type MuJoCo does show** (v2:stall_long, no camera path): MuJoCo reproduces Isaac's 3 wins.

MuJoCo responds to library changes only through non-camera code paths. Jane's library changes mostly act through the
camera.

**Per condition** (discordant pairs / pairs, W / L; L3 = the backend each cell actually ran on):

| condition | L3 backend | L2 Isaac, library differs | L2 Isaac, same library | L3, library differs | L3, same library |
|---|---|---|---|---|---|
| nominal (D33) | mujoco | 0/48 (0 W, 0 L) | 0/48 (0 W, 0 L) | 0/2 | 0/6 |
| v1:different_ball (D33) | mujoco | 4/48 (2 W, 2 L) | 5/48 (4 W, 1 L) | 0/7 | 0/21 |
| v1:distractors_near (D33) | mujoco | 2/48 (0 W, 2 L) | 0/48 (0 W, 0 L) | 0/7 | 0/21 |
| v1:friction_low (D33) | mujoco | 0/48 (0 W, 0 L) | 0/48 (0 W, 0 L) | 0/2 | 0/6 |
| v1:nudge_boat (D33) | mujoco | 4/48 (0 W, 4 L) | 8/48 (0 W, 8 L) | 0/12 | 0/36 |
| v2:missing_object (D33) | mujoco | 7/48 (1 W, 6 L) | 8/48 (3 W, 5 L) | 0/12 | 0/36 |
| v2:stall_long (D33) | mujoco | 5/48 (3 W, 2 L) | 6/48 (4 W, 2 L) | 0/12 | 0/36 |
| v2:stall_short (D33) | mujoco | 0/48 (0 W, 0 L) | 0/48 (0 W, 0 L) | 0/2 | 0/6 |
| v1:camera_dropout | isaac | 2/48 (0 W, 2 L) | 1/48 (0 W, 1 L) | 0/7 | 0/21 |
| v1:camera_noise | isaac | 7/48 (6 W, 1 L) | 7/48 (6 W, 1 L) | 1/12 (0 W, 1 L) | 1/36 (1 W, 0 L) |
| v1:cart_offset | isaac | 0/48 (0 W, 0 L) | 1/48 (0 W, 1 L) | 1/12 (0 W, 1 L) | 3/36 (1 W, 2 L) |
| v1:light_change | isaac | 3/48 (0 W, 3 L) | 0/48 (0 W, 0 L) | 1/7 (0 W, 1 L) | 2/21 (0 W, 2 L) |
| v1:nudge_ball | isaac | 15/48 (11 W, 4 L) | 18/48 (13 W, 5 L) | 5/12 (2 W, 3 L) | 9/36 (7 W, 2 L) |
| v1:obstacle_mid_reach | isaac | 10/48 (8 W, 2 L) | 9/48 (6 W, 3 L) | 3/12 (1 W, 2 L) | 2/36 (1 W, 1 L) |
| v1:pose_far | isaac | 14/48 (0 W, 14 L) | 14/48 (0 W, 14 L) | 1/12 (1 W, 0 L) | 1/36 (1 W, 0 L) |
| v2:camera_dropouts | isaac | 1/48 (0 W, 1 L) | 1/48 (0 W, 1 L) | 0/2 | 0/6 |
| v2:cart_parked_badly | isaac | 1/48 (0 W, 1 L) | 1/48 (0 W, 1 L) | 0/7 | 1/21 (0 W, 1 L) |
| v2:hand_block_path | isaac | 11/48 (10 W, 1 L) | 8/48 (4 W, 4 L) | 0/10 | 2/30 (1 W, 1 L) |
| v2:hand_steal_relocate | isaac | 7/48 (2 W, 5 L) | 9/48 (1 W, 8 L) | 0/12 | 1/36 (0 W, 1 L) |
| v2:light_flicker | isaac | 1/48 (0 W, 1 L) | 1/48 (0 W, 1 L) | 0/7 | 0/21 |
| v2:pose_far | isaac | 3/48 (2 W, 1 L) | 7/48 (5 W, 2 L) | 0/12 | 2/36 (0 W, 2 L) |
| T302 (F) | isaac | – | – | 1/36 (1 W, 0 L) | 1/108 (0 W, 1 L) |
| T306 (F) | isaac | – | – | 0/36 | 0/108 |

Where the Isaac discordance is not library-driven, it is the champion's single realization against fresh draws.
v1:pose_far shows 14 losses whether or not the library changed, and v1:nudge_ball shows more wins in both columns.

**Did the differing libraries ship?** Yes, by construction: a night whose library differs is a night that shipped.
Lineage 2: 7 of 12 night arms shipped (20ee n0, ab61 n0, bf50 n0 + n1, af01 n0, cd9e n1). Lineage 3: 1 of 4 (2a68
n1). None was promoted. Dev K per arm (P4a part, the core's statistic: scenario-mean, per-arm stratified bootstrap,
4,000 resamples, one-sided 90 % lower bound):

| lineage | candidate | night | library | shipped | ΔK | SE | lower | ΔK if D33 blind | ΔK Isaac-only |
|---|---|---|---|---|---|---|---|---|---|
| 2 | g1-20ee | 0 | 0f608520 | yes | −0.036 | 0.031 | −0.077 | −0.018 | −0.029 |
| 2 | g1-20ee | 1 | ca293f89 | no | +0.006 | 0.032 | −0.036 | +0.000 | +0.000 |
| 2 | g1-bca3 | 0 | ca293f89 | no | −0.042 | 0.031 | −0.077 | −0.024 | −0.038 |
| 2 | g1-bca3 | 1 | ca293f89 | no | +0.018 | 0.033 | −0.024 | +0.012 | +0.019 |
| 2 | g2-ab61 | 0 | fd9bac66 | yes | +0.006 | 0.029 | −0.030 | +0.006 | +0.010 |
| 2 | g2-ab61 | 1 | ca293f89 | no | −0.006 | 0.034 | −0.048 | −0.006 | −0.010 |
| 2 | g2-bf50 | 0 | 1f1f6402 | yes | +0.012 | 0.030 | −0.024 | +0.024 | +0.038 |
| 2 | g2-bf50 | 1 | c4246970 | yes | −0.006 | 0.034 | −0.048 | −0.006 | −0.010 |
| 2 | g3-af01 | 0 | ac85590c | yes | −0.018 | 0.031 | −0.059 | +0.000 | +0.000 |
| 2 | g3-af01 | 1 | ca293f89 | no | +0.000 | 0.034 | −0.042 | +0.000 | +0.000 |
| 2 | g3-cd9e | 0 | ca293f89 | no | −0.048 | 0.032 | −0.089 | −0.024 | −0.038 |
| 2 | g3-cd9e | 1 | f69de319 | yes | +0.000 | 0.034 | −0.042 | +0.012 | +0.019 |
| 3 | g1-2a68 | 0 | ca293f89 | no | +0.000 | 0.025 | −0.032 | +0.000 | +0.000 |
| 3 | g1-2a68 | 1 | 3a9f5030 | yes | −0.016 | 0.026 | −0.050 | −0.016 | −0.026 |
| 3 | g1-76f1 | 0 | ca293f89 | no | +0.004 | 0.025 | −0.028 | +0.004 | +0.006 |
| 3 | g1-76f1 | 1 | ca293f89 | no | −0.024 | 0.025 | −0.056 | −0.024 | −0.038 |

The column "ΔK if D33 blind" replaces the candidate's D33 rows with the champion's: what a library-blind,
deterministic backend returns.

## Dilution and bias

**Dilution.** K is the mean over 42 scenarios. The 16 D33 scenarios (38 %) return Δ ≡ 0 on MuJoCo. The core's
bootstrap resamples each arm's runs independently inside a scenario, so those scenarios still add variance even
though their paired Δ is exactly 0. In lineage 2, blinding them changed the SE from 0.0316 to 0.0309. For a library
whose Isaac effect δ is the same in every scenario:

- all on Isaac: ΔK = δ, SE ≈ 0.0316;
- D33 on MuJoCo: ΔK = 0.62 δ, SE ≈ 0.0309, so z falls to **0.63×**, a **37 % loss of sensitivity**, and the MDE
  rises **1.58×** (at 80 % power, one-sided 90 %: 0.067 → 0.106 per-scenario effect at lineage 2's per-night SE).

For an effect only in the 13 Isaac conditions, nothing is lost. For an effect only in the D33 conditions, everything
is lost. So far the realized loss is nil, because Isaac shows no library effect in dev for any lineage-2/3 library (A
above).

**Bias.** Blindness makes K optimistic when libraries hurt in the D33 conditions on Isaac, by 16/42 × that harm.

- **Dev, difference-in-differences on Isaac** (lineage 2): −1.3 pp per cell in D33 (95 % CI −4.7, +2.1), so a K
  optimism of **+0.5 pp (CI −0.8 to +1.8 pp)**. Not detectable.
- **mj-rehearse's Isaac asymmetry** (34 W / 93 L over the H11 orders; on the 8 D33 conditions alone, 3 W / 14 L of 702
  labels, or 4 W / 22 L over all 1,041 distinct new-library Isaac rows): the rehearsal baseline is one cached Isaac
  row per order, reused by every night. It succeeded in 31 of the 32 D33 train cells, so a new library could only
  lose there. A new library failing 2–8 % of the time in those cells (its success there: 0.92–1.00 per condition,
  0.69 on v2:stall_long) produces this W ≪ L pattern **whether or not it differs from the base**. The asymmetry
  carries no information about a library effect. The informative comparison is the new library's success against
  the base library's true success, and the base has only one draw per train cell, so dev's difference-in-differences
  above is the estimate to use. Taken at face value instead, (3 − 14) / 702 = −1.6 pp per order, giving K **+0.6 pp**
  optimistic.
- The rest of the 93 losses are in v1:pose_far (44), v2:pose_far and v2:cart_parked_badly. Those conditions are
  scored on Isaac in dev, so they do not bias K.

**Beyond lineages 2-3 libraries.**
- Lineage 4 carries the hand skill (`vla`, D59) and the look skill (`vlm`, D61). Both act through camera images.
  `vla/smoke.py` already removes `routing` for that reason.
- The MuJoCo lanes (`stage/mjlanes.py`) do not install a candidate's learned skill (only `stage/lanes.py` BoxOps
  does). So under D33, a VLA/VLM candidate's D33 dev-off cells would run without the skill it is being measured on.
  This was not run end to end here.
- The lineage-4 `vla` key records train cells (day shifts and rehearsals) for training. A MuJoCo rehearsal order
  records no camera images.
- Each of these points the same way as the blindness.

## B. Lineage-4 options

Per-cell Isaac lane-minutes from the run rows (`lane_s`): rehearsal 5.45 (D63; the D33 conditions measured 5.52),
dev-off D33 5.53, guard D33 5.42. Lineage-4 exam: per library, 56 dev-off D33 cells and 32 guard D33 cells. A full
rehearsal pass is 84 orders.

- **Nights.** The capacity plan (`scripts/capacity_plan.py`, D63) counts both libraries: lanes per night =
  ⌈2 × Isaac orders × 5.45 / 60⌉, starved below ⌈… / 90⌉. Then `nights_max` = min(6, lanes // starved-min).
- **Measured in lineage 3.** The old library's rows come from the shared baseline cache, which runs once per base
  library: 58 Isaac + 32 MuJoCo "old" first-pass shifts against 1,101 "new". So a steady-state first pass is
  84 × 5.45 = 458 Isaac lane-min under (ii)/(iii), against 52 × 5.45 = 283 today.
- **Generation** = draft 4 + night 120 (the D42 cap; every lineage-3 night ran to it) + dev (D63: ~9,000 Isaac
  lane-min for 3 measured candidates × 2 libraries).

| | (i) status quo (D33) | (ii) rehearsals all-Isaac | (iii) rehearsals + dev + guard all-Isaac | (iv) MDE rule only |
|---|---|---|---|---|
| exam change | none | `night.rehearsal_backend: "isaac"` (one line, below) | **delete `routing`** (6 lines) | a core / pack statistic change |
| code | none | shipped, 6b07389 | none (lineage 1–2 path) | core `stats.ts` + pack (not built) |
| L4 exam digest | adb963484b38b00e | **2cee8f2141bc766b** | **19bdd835bf6183ad** | – |
| Isaac rehearsal orders per full pass | 52 | 84 | 84 | 52 |
| Isaac lane-min per full pass (plan model, both libraries) | 567 | 920 | 920 | 567 |
| same, steady state (cached baseline) | 283 | 458 | 458 | 283 |
| Isaac lane-min added per night | 0 | +545 to +890 (lineage-3 nights: 886–1,442 → ×1.6) | same | 0 |
| Isaac lanes per night (plan: target / starved-min) | 10 / 7 | 16 / 11 | 16 / 11 | 10 / 7 |
| `nights_max` at 60 / 70 / 80 lanes | 6 / 6 / 6 | **5** / 6 / 6 | **5** / 6 / 6 | 6 / 6 / 6 |
| full pass at 60 / 70 / 80 lanes (6 nights, plan model) | 57 / 49 / 43 min | 92* / 79 / 69 min | 92* / 79 / 69 min | as (i) |
| same, steady state | 28 / 24 / 21 min | 46 / 39 / 34 min | 46 / 39 / 34 min | as (i) |
| Isaac cells per dev library (dev-off + dev-on + F) | ~250 | ~250 | ~306 (+56) | ~250 |
| Isaac lane-min per dev library | ~1,500 | ~1,500 | **~1,810 (+310)** | ~1,500 |
| Isaac lanes for a 60-min dev library | 25 | 25 | 30 | 25 |
| guard per library (only with a passer; gen 0) | – | – | +32 cells, +173 lane-min | – |
| dev stage at 60 / 70 / 80 lanes (3 measured) | 150 / 129 / 113 min | same | **181 / 155 / 136 min** | same |
| MuJoCo CPU lanes | 18 | 0 for nights (dev/guard still MuJoCo) | **0, no MuJoCo boxes at all** | 18 |
| generation at 60 / 70 / 80 lanes (3 measured) | 4.6 / 4.2 / 3.9 h | 4.6† / 4.2 / 3.9 h | **5.1† / 4.7 / 4.3 h** | as (i) |
| same, 2 measured (D28 screens one) | 3.8 / 3.5 / 3.3 h | 3.8† / 3.5 / 3.3 h | **4.1† / 3.8 / 3.6 h** | as (i) |
| ≤ 2.5 h target | no | no | no | no |
| validity gain | none | the ship decision sees all 84 orders: no "tie by blindness" (3 of 21 lineage-2 rehearsals flip toward shipping under D33); the D43 defer gate gets every order; the VLA train recordings get frames from every rehearsal | (ii) plus K sees every scenario: 37 % of K's z back for camera-path effects, no hidden regressions in 38 % of K's weight, VLA/VLM candidates measured with their skill on every cell, held-out the same backend as dev | none: it cannot recover the lost signal or remove the bias (below) |

\* With 6 nights forced onto 60 lanes (10 per night), the plan-model pass takes 92 min and a typical night (pass +
repeats + Jane's own time) runs ~126 min, past the 120-min cap. That is lineage 3 gen 1's cut-pass failure.
`capacity_plan` therefore sets `nights_max` 5 at 60 lanes.

† At 60 lanes under the plan model, the 6th night queues whole and adds ~120 min (6.6 h / 7.1 h). Under the measured
cached-baseline load, the 6 nights fit (46-min passes at 10 lanes), and the generation is as shown, less D64's
speculative dev, which needs the idle lanes (~8 min on 60 lanes).

**On the 3.5–4 h acceptance.** On D64's 80-lane plan:
- (ii) costs nothing on the critical path. The night is capped at 120 min either way. Only the passes inside it get
  slower (34–69 min instead of 21–43).
- (iii) adds +23 min of dev: 4.3 h with 3 measured candidates, 3.6 h with 2.
- If 8 lanes per g7.8xlarge holds ([lanes per box](2026-11-19-lanes-per-box.md)), the extra dev is ~17 min.

**(iv) is not meaningful as a validity fix.**
- The adoption statistic is the per-arm stratified bootstrap's one-sided lower bound > 0. Counting the MuJoCo cells as
  library-blind (dropping them, or pairing them so they contribute exactly 0 to Δ and its variance) is the
  "Isaac-only K" column above. It scales Δ and SE by about the same 42/26, so the lower bound's sign barely moves.
  For g1-2a68 n1: z −0.62 as run, −0.69 Isaac-only.
- It cannot bring back a camera-path effect that MuJoCo never produced. It cannot remove the optimism when libraries
  hurt there.
- It would change a core statistic for one pack.
- Its only use is honest reporting, for example a K_isaac line in the eval record. That can be done without an exam
  key.

## Recommendation

1. **Take (ii) and (iii) together for lineage 4: delete `routing` from `pack/exams/lineage-4.json`.**
   - Every cell then runs on Isaac by the lineage 1–2 code path, the one with the most mileage. The night key is not
     needed. If both are written, the digest is 26e0730fa67463ec, which is redundant.
   - Expected L4 digest at 6b07389: **19bdd835bf6183ad**. It moves again if any other frozen file changes before the
     freeze.
   - `routing`'s files leave the frozen list (stage/routing.py, sim/mujoco/*, the parity results), and no MuJoCo box
     runs in lineage 4.
2. **If Hegemon wants rehearsals only (ii):** add the line below to the `night` block, after `"hard_cap": true,`.
   Expected L4 digest at 6b07389: **2cee8f2141bc766b**.

   ```json
     "rehearsal_backend": "isaac",
   ```
3. **Fleet:** keep D64's 80-lane plan; at least 70 keeps all 6 nights running at once.
   - At 60 lanes the plan's both-libraries model queues one night (+~2 h).
   - Better: count the cached baseline once in `scripts/capacity_plan.py`. That gives 8 / 6 lanes per night under
     (ii), so `nights_max` is 6 even at 60. The change is measurement-neutral, but it is speed-l4b's file. Proposed,
     not made.
4. **Keep D33's MuJoCo work for later lineages**, where a backend that renders frames, or a library diff known not to
   touch a frame judge, can make MuJoCo cells library-sensitive (mj-rehearse's list). Do not use (iv).

## The key (shipped, not added to any exam)

Commit `6b07389`. The key is ready to add, gated, and byte-identical without it.

- **`stage/rehearsalroute.py`** (new):
  - `check(night)` validates `night.rehearsal_backend` ("isaac" only; absent → None).
  - `routing_for(exam, phase)` returns the exam's `routing` except for phase `rehearse` under the key, where it returns
    None.
  - Pure function of the exam: both arms, the D34 repeats and the shared baseline always share a backend.
- **`stage/round.py`:** `run_cells` takes the job's routing from `routing_for`, and `arm_backends(cells, l2_on, phase)`
  makes the arm events match the job.
- **`night/run.py` `night_rule`:**
  - accepts and validates the key;
  - leaves it out of the returned rule, so no night surface (README, table, night.json rule) can carry a backend name;
  - stays Veil-safe by construction.
- **`scripts/capacity_plan.py` `pass_orders`:** counts the rehearsal orders under the key (84 Isaac, 0 MuJoCo).
- **`pack/pack.ts`:** `rehearsalBackendFiles` freezes `stage/rehearsalroute.py` into the digest only with the key.
- **Tests.**
  - `stage/tests/test_rehearsal_backend.py` (16):
    - no key, no change (L2–L4 every phase);
    - only the rehearsal loses routing;
    - the key without routing is a no-op;
    - the exam files carry no key;
    - the rehearsal job is identical but for `routing`;
    - scored jobs keep it;
    - arm events follow the job;
    - option (iii) puts every phase on Isaac;
    - `night_rule` accepts and drops the key, and refuses other values;
    - the lineage-3 rule is unchanged;
    - capacity numbers 52/32 → 84/0, lanes 10/7 → 16/11, `nights_max` 5/6/6 at 60/70/80.
  - `pack/test/rehearsalbackend.test.ts` (3): frozen list unchanged without the key, +1 file with it, no MuJoCo file
    without `routing`.
  - Suites green: stage 278, night 161, capacity plan 16, pack 64; Veil lint passes.
- **Digests** (same worktree, before = 56e24e0, after = 6b07389):
  - unchanged: L2 d69d198af70a7405, L3 e25720155a3f6551, L4 adb963484b38b00e;
  - L4 + key: 2cee8f2141bc766b; L4 − routing: 19bdd835bf6183ad; both: 26e0730fa67463ec;
  - computed on a copy of the tree with the exam edited as text.

## Limits

- Only one lineage-3 library differed from the champion on MuJoCo dev cells (56 pairs). Blindness rests on that, on
  determinism and on the rehearsal parity data (702 orders, ~21 libraries).
- Lineage 3's guard has no candidate arm, so guard sensitivity is inferred from dev (same cells, same router).
- Lane-minute figures are per-cell means from lineages 2–3. Lineage 4's Rust library (D56), the lab dressing and the
  VLA recording may shift them.

Data and scripts: `docs/findings/data/mujoco-routed-sensitivity/` (aggregates only; the per-cell pairs stay in the
scratch dir `/data/jane-hegemon/mjsense`).
