# lab_arm_factory_mlp plates: mlp-bcA@a5, lab arm, PhysX 960 Hz

Learned roll-stop MLP `mlp-bcA@a5` (registry `r1-arm-stop/mlp-bc-oracle-s0@a5`) on the lab arm in PhysX 960 Hz
(`lab-l13` `9ddb6bf`, T1350, clean 6-lane run on set-1). Every plate is an Isaac Sim 6.1 RTX replay of audited
PhysX states (`render_lab.py`, no text), or a split screen of such a plate with the MLP's real recorded per-tick
forward pass (`render_act.py`, 30 -> 512 -> 512 -> 18). Attempts were picked by rule, first qualifying attempt in seed
order (`select_plates.py`, `actjobs.py`), never by look. No joint-range-excess attempt is on any plate. Gate
980000 k1 is not used as a stop plate (it is a fail in the worse-of-two headline: overrun in the void16 launch);
the front stop plate is 980000 k2. Card: `/data/jane-hegemon/scratch/jh-l13-a5/CARD-r1-arm-stop-learned-physx.md`.

Spec check: every file is h264, 1920x1080, 60/1 fps, yuv420p (ffprobe, counted frames). `traj_sha` comes from the
attempt record the plate was rendered from, checked against the judged `result.json` attempt.

| file | what | source episode / k / attempt seed | outcome (judged) | traj_sha | frames | s | MB | spec |
|---|---|---|---|---|---|---|---|---|
| `act_repro_s980000_k0_left_stop_close_slow025.mp4` | clean repro run, source plate of the 0.25x activation split, close-pair camera | repro 980000 k0 / 7840000 | stop (credit 1, no rule fired) | `e9c289319b65f00acdab` | 1032 | 17.20 | 8.8 | ok |
| `act_repro_s980000_k0_left_stop_wide_rt.mp4` | clean repro run, source plate of the real-time activation split, wide | repro 980000 k0 / 7840000 | stop (credit 1, no rule fired) | `e9c289319b65f00acdab` | 258 | 4.30 | 2.0 | ok |
| `mlp_a5_activations_split_rt.mp4` | split screen: `act_repro_s980000_k0_left_stop_wide_rt` + the real recorded forward pass from `box/px/acts/act_7840000.npz` (x_norm 30, h1 512, h2 512, joint targets), real time, all 1,032 ticks; labelled 'lab arm, PhysX 960 Hz' and mlp-bcA@a5 | repro 980000 k0 / 7840000 | stop (credit 1, no rule fired); 0 range excess, 4 overrun ticks of 1,032 from the activation file flushes (0.4 %, under 1 %) | `e9c289319b65f00acdab` | 258 | 4.30 | 1.9 | ok |
| `mlp_a5_activations_stop_split_slow025.mp4` | split screen: `act_repro_s980000_k0_left_stop_close_slow025` + the real recorded forward pass from `box/px/acts/act_7840000.npz` (x_norm 30, h1 512, h2 512, joint targets), 0.25x, ticks 300-780 (1.25-3.25 s: intercept and stop); labelled 'lab arm, PhysX 960 Hz' and mlp-bcA@a5 | repro 980000 k0 / 7840000 | stop (credit 1, no rule fired); 0 range excess, 4 overrun ticks of 1,032 from the activation file flushes (0.4 %, under 1 %) | `e9c289319b65f00acdab` | 481 | 8.02 | 2.4 | ok |
| `mlp_s980000_continuous_wide_rt.mp4` | continuous nominal episode 980000, 5 attempts with hard cuts, wide, real time (cuts.txt in the frame dir) | gate 980000 k0-k4 / 7840000-7840004 | k0 stop; k1 stop in the clean run, counted as a FAIL in the headline (overrun in the void16 launch, same trajectory); k2 stop; k3 stop; k4 miss | `e9c289319b65f00acdab, 4fa1adf8174b734d3ebd, c59da507eff30f986791, 33b09edcc0593f9a86a9, 5ee4fdc184b4ae197009` | 1253 | 20.88 | 9.7 | ok |
| `mlp_s980000_k0_left_stop_close_slow025.mp4` | first clean nominal left stop, close, 0.25x | gate 980000 k0 / 7840000 | stop (credit 1, no rule fired); void16 record of this attempt: 1 overrun tick in 1,032 (under 1 %), same traj_sha | `e9c289319b65f00acdab` | 1032 | 17.20 | 9.6 | ok |
| `mlp_s980000_k0_left_stop_wide_rt.mp4` | first clean nominal left stop, wide, real time | gate 980000 k0 / 7840000 | stop (credit 1, no rule fired); void16 record of this attempt: 1 overrun tick in 1,032 (under 1 %), same traj_sha | `e9c289319b65f00acdab` | 258 | 4.30 | 2.0 | ok |
| `mlp_s980000_k2_front_stop_close_slow025.mp4` | first clean nominal front stop after dropping 980000 k1, close, 0.25x | gate 980000 k2 / 7840002 | stop (credit 1, no rule fired) | `c59da507eff30f986791` | 1016 | 16.93 | 8.4 | ok |
| `mlp_s980000_k2_front_stop_wide_rt.mp4` | first clean nominal front stop after dropping 980000 k1, wide, real time (frames shared with the montage's k2 render) | gate 980000 k2 / 7840002 | stop (credit 1, no rule fired) | `c59da507eff30f986791` | 254 | 4.23 | 2.0 | ok |
| `mlp_s980000_k4_right_miss_wide_rt.mp4` | first nominal miss, wide, real time | gate 980000 k4 / 7840004 | miss (credit 0; task) | `5ee4fdc184b4ae197009` | 249 | 4.15 | 2.0 | ok |
| `mlp_s980001_k2_right_stop_close_slow025.mp4` | first clean nominal right stop, close, 0.25x | gate 980001 k2 / 7840010 | stop (credit 1, no rule fired) | `538a83b01a491177169e` | 1005 | 16.75 | 8.8 | ok |
| `mlp_s980001_k2_right_stop_wide_rt.mp4` | first clean nominal right stop, wide, real time | gate 980001 k2 / 7840010 | stop (credit 1, no rule fired) | `538a83b01a491177169e` | 252 | 4.20 | 2.0 | ok |
| `pair_s980000_k3_front_mlp_stop_close_slow025.mp4` | same-seed pair, frdyn close-pair camera, 0.25x | gate 980000 k3 / 7840003 | stop (credit 1, no rule fired) | `33b09edcc0593f9a86a9` | 975 | 16.25 | 8.1 | ok |
| `pair_s980000_k3_front_mlp_stop_wide_rt.mp4` | same-seed pair with the factory's frdyn / oracle / trap04 plates, wide, real time | gate 980000 k3 / 7840003 | stop (credit 1, no rule fired) | `33b09edcc0593f9a86a9` | 244 | 4.07 | 1.9 | ok |

QA: 5-frame contact sheets (0 / 30 / 60 / 85 / 100 %) for every plate in `/data/jane-hegemon/scratch/jh-l13-a5/box/render/qa/`
(Isaac plates) and `/data/jane-hegemon/scratch/jh-l13-a5/qa/` (split screens); each was looked at.
Look: dark studio layout, neutral grey hairlines, no borders or tinted boxes; colour in the activation cells encodes
the recorded value only (orange positive, blue negative, grey zero); motion only where the record moves.

Not delivered: `mlp_s980000_k1_front_stop_wide_rt` (rendered by the automatic chain; gate 980000 k1 counts as a fail in
the worse-of-two headline, so it is not shown as a stop plate) and its 0.25x close version (render stopped).

Headline numbers for captions (T1350 run score, 24 gate episodes, worse of two PhysX runs): nominal 0.3187, 0 ms
0.4375, 20 ms 0.3500, overall 0.3688 (71 / 120); the compiled `rust:trap@0.4` scores 0.4875 on the same episodes, so
the learned net is below it overall. Clean run alone: 0.3833 (72 / 120).

Source files on the devbox: frames' `render.json` in `/data/jane-hegemon/scratch/jh-l13-a5/box/render/frames/`,
per-plate provenance in `/data/jane-hegemon/scratch/jh-l13-a5/qa/final/src/`, judged attempts in
`/data/jane-hegemon/scratch/jh-l13-a5/box/px/`. On set-1: `~/jh-l13-a5/render/`.
