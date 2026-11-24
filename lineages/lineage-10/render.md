# Lineage 10's render: our frames against real footage (era2-render, D99 note 20)

Note 20 found that, through a camera as clean as the real one (`imx678-v1`), Jane doubts nearly every scene, the dressed
control included, and calls it "almost rendered". This page is the render track's record: how we render today, what
in our frames differs from real footage by measurement, what was fixed (one key, physical reasons only), what it costs,
the guards, the canary on the development set, and what is not modelled.

**Summary.** Today: RTX Real-Time 2.0 (6/8 bounces, DLAA), fixed physical exposure, **ACES filmic tone curve**, fixed
white point, 82 deg pinhole cameras at 640 x 480, area lights at fixture size plus a photographed-room dome. Against
real footage of the same arm pair and camera kit (another room): the wrist lens is fisheye (not on record for our cell),
our highlights roll off where the real camera clips (ACES), our deep shadows are about 3 stops too light, our rooms are
high-key. One fix with a physical basis, **dressing level 8 `kit8-40ff1be5`** (the sensor's linear response; lab look
`sensor-linear-v1`, a74bcfb), moves the highlight statistics into the real range at no render cost, keeps
pick-and-place inside run-to-run (frozen reference 22/24 vs 22/24), and **does not pass note 20's canary bar**: the
dressed control is doubted 12 of 12 on the assembled look (B without it: 8 of 12). Recommendation: do not open the
held-out acceptance; do not adopt level 8 without auto exposure acting before saturation (section 8).

**What "real" is, in every table here.** No frame of OUR cell exists. The real side is the public recordings of
another dual-OpenYAM rig with the same arm pair model and the same camera kit, in another room: Hugging Face
`kiteml/dual-openyam-close-box` (files 000 and 002: daylight office, episodes 0-25; files 004 and 005: the same room in
dim tungsten light, episodes 31-60) and `huccal/dual-openyam-close-box` (one episode; its top camera is out of focus).
They are LeRobot SVT-AV1 crf 30 re-encodes at 640 x 480; our frames are put through the same encode before any
comparison (`scripts/render_measure.py --av1`), then both go through the 256 px / q88 logging chain the canary and the
night read. 40 frames per real set, spread over each file. **What cannot be compared because of that:** our rooms
(the real room is an office with wood, carpet and clutter; ours are workshop, cold-room, bakery and lab settings with
high-albedo walls and steel), our lights (the real room has a window and ceiling lights; ours are each task's own rig),
camera placement (the real top camera looks across the bench from low; ours looks down from the pole), and which lens
our cell has fitted. A statistic with no real counterpart is reported as "no real figure on record" and is not a fix
target.

## 1. How we render today

| What | Setting | Where |
|---|---|---|
| Renderer | Isaac Sim 6.2 `SimulationApp` default: **RTX Real-Time 2.0** (`rendermode` RealTimePathTracing: real-time path tracing, accumulated over frames, denoised) | box `isaacsim/simulation_app/simulation_app.py:107`; server `openyam_bench/server/isaac.py:176` passes only headless/width/height |
| Bounces | server default 3 diffuse / 3 specular; **level 4 and the P4a layer: 6 / 8** (`rtx:rtpt:maxBounces`, `maxSpecularAndTransmissionBounces`) | `tasks/kit/realism/level4.py:95-105`, `veil/lighting/layers/p4a/render.json` |
| Light transport extras | indirect diffuse on, ambient occlusion on, sampled area-light shadows on, reflections and translucency on (level 4 / P4a layer) | same |
| Anti-aliasing | server default DLSS performance (aa op 3, a quarter of the pixels); **level 4 / P4a: DLAA** (aa op 4, dlss execMode 2) | same |
| Exposure | fixed physical camera: ISO 1250, f/5, 1/50 s; auto exposure (histogram) **off**; `LAB_FSTOP=2.8` for dim stages (the P4a dressed control uses it) | lab `scenes/stage/physical_ai_lab_stage.usda:13-20`, `robots/stages/*.usda` root customLayerData; applied by `robots/tools/serve_lab.py:176-187` |
| Tone mapping | **ACES filmic (`rtx:post:tonemap:op` 6)** | same |
| White balance | fixed whitepoint (1, 0.82, 0.63) in the render; then camera3's limited grey world | same; `veil/camera3.py` |
| Cameras | all three: USD pinhole, focal 12.053 mm, horizontal aperture 20.955 mm = **82 deg horizontal field of view, no distortion**, 640 x 480; wrist near clip pushed past the lens barrel; depth of field off | `openyam_bench/assets/openyam/usd/openyam_bimanual.usda:111-115`, `server/isaac.py:155-156`, `_clear_own_lens` |
| Lens variants on record | the camera asset carries `standard` (default, 82 deg), `pseudo_fisheye` (133 deg) and `fisheye` (149 deg, equidistant via OmniLensDistortionOpenCvFisheyeAPI, k1..k4 = 0, made for 1280 x 720); which lens our cell has fitted is not recorded | `assets/kit/usd/camera_module.usda:111-112, 268-300, 439+` |
| Lights (kit tasks) | each fixture of the task's lighting text as an area light at the fixture's size (troffers/strips RectLight, high-bays DiskLight, bulbs SphereLight, sun DistantLight), inverse-square fall-off and soft shadows from the size; level 4: a photographed room of the site's kind as the dome, at the rig's own lumens, colour neutralised to the rig's CCT; per episode +-0.12 stop, +-8 mired | `tasks/kit/build.py:60-90`, `tasks/kit/realism/level4.py:14-32` |
| Lights (P4a lab) | a 0.33 m high-bay DiskLight + fill, scaled per episode (`light.highbay_scale`, `cct_k`, `fill_scale`) | `veil/lighting/layers/p4a/lighting.usda`; plan `params.light` |
| Materials | kit parts: one flat material per part (level 7: photo-scanned CC0 materials at part scale, roughness varied around its own, metallic kept, worn rounded edges) | `tasks/kit/realism/level7.py` |
| Resolution before the feed | 640 x 480 rendered -> camera3 (lens blur, AE band, noise, AWB, sRGB, sharpening, MJPEG q50) -> 256 px / q88 log | `veil/camera3.py`, `learning/novel/crystal.py` |

Measured on the lab's P4a stage (render_still, HdrColor AOV beside the frame): **the ACES curve maps scene-linear
0.18 to 8-bit 150 (a linear sensor with sRGB: 118), 0.5 to 216 (188), 1.0 to 233-237 (255, clipped), 2.0 to 246-249,
7.2 to 255**: middle grey is lifted about 0.6 stop and highlights up to 7x the clipping level are rolled off into
the top 20 codes. The curve is the same on R, G and B. A path-traced reference (PathTracing, 2048 samples per pixel,
OptiX denoiser) of the same view differs from RTX Real-Time 2.0 by a median of +0.10 stop (p10 +0.02, p90 +0.38;
7 % of pixels more than 0.5 stop apart): the real-time light transport is close to converged light at this scale.

## 2. Real against ours, measured

Ours = the 6 canary probe cells of the 16 development-set tasks of the canary below (13 non-box lit-room failures =
"lit", T935 = "dim", T458 = "box") and the 6 dressed P4a control episodes, rendered raw (camera model off) at 640 px
on f7-known-1 (US g7.8xlarge) at dressing level 7, three frames per probe, three views; then imx678-v1, the
recordings' AV1 encode, the 256 px log (`lineages/lineage-10/render-tools/measure_ours.py`). Real = section 0's sets
through the same log. Medians per set; real ranges are over the sessions named.


**top view**

| statistic | real, daylight (kite 000/002) | real, dim tungsten (kite 004/005) | real, huccal | ours level 7 + imx678-v1: lit / dim / control / box | ours + level 8 (same raw frames): lit / dim / control / box |
|---|---|---|---|---|---|
| clipped / near-white (sensor clip vs filmic roll-off) | 0.41-0.44 | 0.60-0.67 | 0.57 | 0.04 / 1.30 / 0.11 / 0.00 | 0.68 / 1.63 / 0.73 / 0.00 |
| clipped share | 0.083-0.095 | 0.012-0.021 | 0.003 | 0.003 / 0.012 / 0.009 / 0.000 | 0.013 / 0.011 / 0.055 / 0.000 |
| median luma | 152-153 | 80-88 | 90 | 172 / 95 / 135 / 180 | 156 / 85 / 113 / 166 |
| median linear luminance | 0.314-0.320 | 0.080-0.099 | 0.103 | 0.418 / 0.116 / 0.245 / 0.456 | 0.333 / 0.092 / 0.169 / 0.384 |
| 5th pct luma | 51-51 | 49-50 | 50 | 32 / 8 / 19 / 33 | 42 / 19 / 32 / 43 |
| deep shadow share (> 3 stops under median) | 0.153-0.157 | 0.000-0.000 | 0.000 | 0.115 / 0.232 / 0.128 / 0.101 | 0.095 / 0.117 / 0.081 / 0.090 |
| dynamic range, stops (L99/L1) | 5.1-5.1 | 5.1-5.2 | 4.4 | 7.6 / 10.3 / 9.3 / 7.1 | 6.4 / 8.3 / 7.8 / 6.2 |
| small saturated highlights / frame | 42-45 | 17-25 | 4 | 0 / 7 / 49 / 0 | 1 / 20 / 60 / 0 |
| texture band 0.5-1 px | 0.23-0.24 | 0.19-0.22 | 0.11 | 0.23 / 0.29 / 0.27 / 0.22 | 0.20 / 0.23 / 0.23 / 0.21 |
| part-scale band 2-4 px | 0.30-0.30 | 0.26-0.28 | 0.24 | 0.35 / 0.42 / 0.42 / 0.35 | 0.31 / 0.32 / 0.36 / 0.33 |
| room-scale band 8-16 px | 0.39-0.40 | 0.35-0.39 | 0.30 | 0.48 / 0.69 / 0.53 / 0.45 | 0.45 / 0.50 / 0.44 / 0.44 |
| colour variation inside flat surfaces | 0.039-0.041 | 0.045-0.049 | 0.054 | 0.012 / 0.029 / 0.011 / 0.009 | 0.016 / 0.026 / 0.014 / 0.014 |
| light-colour variation across frame | 0.116-0.124 | 0.074-0.088 | 0.105 | 0.082 / 0.092 / 0.087 / 0.076 | 0.072 / 0.085 / 0.080 / 0.068 |

**wrist view**

| statistic | real, daylight (kite 000/002) | real, dim tungsten (kite 004/005) | real, huccal | ours level 7 + imx678-v1: lit / dim / control / box | ours + level 8 (same raw frames): lit / dim / control / box |
|---|---|---|---|---|---|
| clipped / near-white (sensor clip vs filmic roll-off) | 0.19-0.26 | 0.14-0.26 | 0.40-0.75 | 0.00 / 0.36 / 0.05 / 0.00 | 0.14 / 0.20 / 0.68 / 0.00 |
| clipped share | 0.019-0.024 | 0.014-0.020 | 0.007-0.013 | 0.000 / 0.003 / 0.005 / 0.000 | 0.008 / 0.001 / 0.064 / 0.000 |
| median luma | 62-96 | 38-90 | 30-45 | 168 / 65 / 101 / 182 | 146 / 67 / 90 / 162 |
| median linear luminance | 0.048-0.117 | 0.020-0.101 | 0.014-0.028 | 0.394 / 0.053 / 0.134 / 0.469 | 0.287 / 0.057 / 0.104 / 0.361 |
| 5th pct luma | 1-2 | 1-2 | 1-2 | 6 / 1 / 5 / 14 | 17 / 4 / 14 / 26 |
| deep shadow share (> 3 stops under median) | 0.310-0.331 | 0.304-0.315 | 0.254-0.259 | 0.237 / 0.249 / 0.265 / 0.237 | 0.213 / 0.151 / 0.146 / 0.227 |
| dynamic range, stops (L99/L1) | 11.8-11.9 | 11.8-11.9 | 11.2-11.6 | 11.3 / 11.3 / 11.7 / 11.3 | 9.4 / 10.7 / 9.7 / 9.3 |
| small saturated highlights / frame | 56-134 | 13-103 | 2-7 | 0 / 0 / 14 / 0 | 0 / 3 / 32 / 0 |
| texture band 0.5-1 px | 0.41-0.44 | 0.40-0.45 | 0.27-0.37 | 0.21 / 0.27 / 0.24 / 0.20 | 0.18 / 0.21 / 0.21 / 0.18 |
| part-scale band 2-4 px | 0.54-0.61 | 0.55-0.62 | 0.52-0.56 | 0.38 / 0.43 / 0.40 / 0.33 | 0.31 / 0.33 / 0.33 / 0.29 |
| room-scale band 8-16 px | 0.73-0.94 | 0.69-0.94 | 0.76-0.81 | 0.55 / 0.69 / 0.62 / 0.51 | 0.48 / 0.55 / 0.52 / 0.47 |
| colour variation inside flat surfaces | 0.030-0.058 | 0.021-0.043 | 0.163-0.313 | 0.012 / 0.037 / 0.009 / 0.005 | 0.017 / 0.027 / 0.010 / 0.010 |
| light-colour variation across frame | 0.091-0.109 | 0.085-0.102 | 0.024-0.076 | 0.086 / 0.109 / 0.086 / 0.087 | 0.092 / 0.105 / 0.071 / 0.084 |

Exposure over time (dim tungsten and daylight sessions, 600 consecutive frames each, `--exposure-trace`): frame-to-frame
changes of mean luminance follow scene changes (correlation 0.43-0.84); on the quietest quarter of the frames the
change is at most 0.001-0.003 stop (p95). **No auto-exposure hunting** in the real footage; the floor asks for single
instants, so there is nothing to model. Depth of field: the real wrist frames are sharp from the fingers to the far
wall (fisheye, short focal length); one huccal top camera is out of focus (a fault of that rig, not a property).

### Ranked differences

| # | difference | size (ours vs real) | physical cause | fixable in the render with a physical basis? |
|---|---|---|---|---|
| 1 | **Wrist lens geometry** | real wrist views are fisheye: room edges and the desk bow strongly near the border, the whole room is in view; ours are an 82 deg pinhole. Room- and part-scale band energy in the wrist view real 0.54-0.94 against ours 0.33-0.69 (more scene per pixel) | the lens fitted on that rig (consistent with the kit's 149 deg fisheye or 133 deg pseudo-fisheye, not its 82 deg standard lens) | **only with our lens on record** - it is not (the kit ships three lenses). Evidence from a public rig of the same kit; not enabled; known gap "which lens our cell has" (section 9) |
| 2 | **Highlight roll-off (tone curve)** | clipped per near-white pixel, top view: real 0.41-0.67, ours 0.04 (lit) / 0.11 (control); wrist: real 0.14-0.26 (kite), ours 0.00 / 0.05. Ours piles near-white pixels just under white and almost never clips | lab-world renders through Kit's ACES filmic operator (section 1: 1.0 -> 233, 2.0 -> 247); a CMOS sensor is linear to saturation and clips, the camera curve comes after (camera3) | **yes: level 8** (section 3) |
| 3 | **Deep shadows too light, under a linear response** | wrist 5th-percentile luma real 1-2; ours 6 (ACES) and 17 with the sensor's linear response: our darkest 5 % sit about 3 stops above the real ones (linear ~0.006 against <= 0.0006). ACES's toe darkened them, which hid it | shadows filled more than in the real room (black plastic albedo of the fingers and arm, the image-based dome filling shadowed sides, ambient occlusion only approximating contact shadowing); not resolved by this measurement | not in this round: needs the real black albedo of the arm and finger plastics (a material measurement) and a check of the dome fill; no figure on record to set them by |
| 4 | **High key** | median luma top real 80-153, ours lit 172 (level 8: 156); wrist real 30-96, ours lit 168 (146) | partly ACES lifting middle grey (fixed by 2), mostly our rooms' high albedo (white walls, steel, pale floors: scene content), and the fixed exposure where the real camera's auto exposure would close | the ACES part, yes (level 8); room albedo is scene content; the real AE's rule cannot be read from six sets of another room (era2-feed's band stands) |
| 5 | **Colour inside flat surfaces** | real 0.02-0.06 (huccal 0.16-0.31), ours 0.005-0.037 after the same AV1 encode | either surface colour texture of the real room or chroma noise the real ISP's colour matrix amplifies (not measurable without raw frames: era2-feed's "not modelled") | no basis to choose; feed track's gap |
| 6 | **Small saturated highlights** | real wrist 56-134 per frame (kite), ours 0-14 | the real arms carry bright status LEDs and glossy connectors in view; the window | not a render property; whether OUR arms have LEDs is not on record |
| 7 | Top camera black level | real top 5th-percentile luma 49-51 in every real top session, both rigs, daylight and dim alike (wrists 1-2); ours 19-42 | constant across light levels: an ISP black offset of that camera, not veiling glare (glare scales with scene brightness), not the render | not a render fix; feed track (no figure for our cell) |
| - | Light-colour mix across the frame | real 0.07-0.12, ours 0.07-0.09 | - | no gap |
| - | Real-time vs converged light | RTX Real-Time 2.0 vs a 2048-spp path-traced reference of the same view: median +0.10 stop, 7 % of pixels > 0.5 stop apart | - | path tracing is not the missing piece at this scale; no real figure separates them |

## 3. The fix: dressing level 8, `kit8-40ff1be5` (the sensor's response)

Only difference 2 has both a real figure and a physical cause that the render controls, so the level carries exactly
one change:

- **Kit tasks:** `tasks/kit/realism/level8.py` (jane-hegemon 8551c0e). Level 8 = level 7's layers (realism7 over
  realism4, both still pinned) + the episode root's `rtx:post:tonemap:op` 6 -> 1. Selected per task with
  `python3 -m tasks.kit.realism.level8 <TID> --select` (after level 7), run only under the exam key
  `tasks_kit.dressing: "kit8-40ff1be5"`; levels 1-7 compose exactly as before. No exam selects it.
- **P4a stages** (the dressed control, the pick-and-place cells): physical-ai-lab a74bcfb, `LAB_RENDER_LOOK=
  sensor-linear-v1` in params.server.env (or the stage root's `exowatt:render_look`), applied by serve_lab right after
  the stage's renderSettings; nothing asked = unchanged. Lab branch world-l10 (0c2757a) is built on it.
- **Why it is a real fix.** The cameras' Sony IMX678 has a 12-bit linear ADC; the camera's processing curve (sRGB, true
  black, hard white at saturation) is already modelled after the render by veil/camera3.py, which assumes it is given
  exposed linear light. ACES in the render put a film curve in front of that model. With op 1 the 8-bit frame is the
  exposed scene-linear light clipped at 1, sRGB-encoded: on the P4a stage it equals sRGB(clip(HdrColor)) within
  0.83 DN (ACES frame vs the same: 12.2 DN). Exposure, white point, lights, materials, light transport and physics are
  unchanged.
- **Physics byte-identical:** `level8 --check` composes the task's episode stage at level 7 and at level 8 and finds
  exactly one differing line (`int "rtx:post:tonemap:op" = 6` vs `= 1`), same sublayers (T913, lab b069f37). The lab
  look changes one carb setting of the post pass after the stage is open.
- **Not tuned to anything.** The value is the operator's identity (linear), not a fitted curve; no parameter was
  chosen from real footage or canary answers.
- Not done in the level (and why): the fisheye (lens not on record), darker deep shadows (no albedo figure for the
  arm's plastics), auto exposure before saturation (see section 9), LEDs (not on record).

## 4. Speed

f7-known-1 (US g7.8xlarge, lab a74bcfb), T913's first three canary probe cells with the frozen reference, 25 s
horizon, level 7 on one lane and level 8 on another, side by side:

| | seed 960016 | seed 960036 | seed 960056 | mean wall per cell | sim time | frames logged |
|---|---|---|---|---|---|---|
| level 7 | 76.8 s | 87.0 s | 101.4 s | 88.4 s | 18.6 / 18.8 / 26.1 s | 24 / 24 / 33 |
| level 8 | 91.7 s | 113.1 s | 78.2 s | 94.3 s | 18.6 / 18.8 / 26.2 s | 24 / 24 / 33 |

The mean is 7 % higher, but the per-seed differences are +19 %, +30 % and -23 % (another run of mine was being started
and stopped on the box's other lanes at the time): inside cell-to-cell noise at n = 3. The level asks the post pass for
a different tone operator and nothing else (no samples, bounces or resolution), so no cost is expected; render_still on
the P4a stage shows the same capture time for op 6 and op 1 (0.3 s per 32 sub-frames). **Not proven to be under 10 %
at this n**; the assembled parity run measures it on hundreds of cells.

## 5. Re-measured on level 8 (same raw frames, same statistics)

The last column of section 2's tables. Toward the real range: the highlight roll-off (top view, lit tasks 0.04 ->
0.68 against real 0.41-0.67; wrist 0.00 -> 0.14 against real 0.14-0.26), the clipped share (top 0.3 % -> 1.3 %, real
0.3-9.5 %; wrist 0.0 -> 0.8 %, real 0.7-2.4 %), the median level (top 172 -> 156, real 80-153; wrist 168 -> 146,
real 30-96), the top view's dynamic range and part/room-scale contrast (7.6 -> 6.4 stops, real 4.4-5.2; band 2-4 px
0.35 -> 0.31, real 0.24-0.30). Overshooting: the dressed control (top 0.11 -> 0.73, wrist 0.05 -> 0.68; clipped 5.5 %
and 6.4 %: its P4a stage at f/2.8 is bright, and camera3's auto exposure acts after the clip, section 8). Away from the
real range: the wrist's darkest pixels (5th percentile 6 -> 17, real 1-2) and so its dynamic range (11.3 -> 9.4 stops,
real 11.2-11.9): the film curve's toe had been darkening shadows that are about 3 stops too light in our scenes
(rank 3). Unmoved: fine texture, colour inside surfaces, glints, light mix, and the lens.

## 6. Guards (iteration class; lab world-l10 0c2757a, the physics lineage 10 will ship with)

era2-contact's 24 pick-and-place parity cells (P4a nominal, v1:friction_low, v1:different_ball x reg/hard x seeds
962900-962943), validation seeds only. Old look = usb-v1, ACES; assembled look = imx678-v1 (lineage-10 boundary patch)
+ `LAB_RENDER_LOOK=sensor-linear-v1` (level 8's setting on the P4a stage). Physics identical by construction (one
post-pass setting); both arms on the same box and seeds.

| arm | box | old look (usb-v1, ACES) | assembled look (imx678-v1 + level 8's setting) | paired flips |
|---|---|---|---|---|
| frozen reference (D83), all 24 | f7-known-1 g7.8xlarge, 3 + 3 lanes side by side | **22/24** (robot_verify_miss friction_low s962920, no_contact nominal s962902) | **22/24** (pushed_not_lifted friction_low s962920, no_contact nominal s962902) | **0** (the same two cells fail in both) |
| scripted teacher (base-r1 library) | pool-2 g6e.8xlarge (Tokyo, iteration), 4 + 4 lanes | 23/24 (no_contact nominal s962902) | 20/22 at 04:47Z, 2 cells still running (no_contact nominal s962902; robot_verify_miss different_ball s962943) | 1 so far (different_ball s962943, the same cell era2-feed's imx678 arm flipped) |

Run-to-run range: era2-contact's two identical rigid runs flip 3 of these 24. Both pairs are inside it. Final teacher
numbers: `scratch/era2-render/pnp/T-*` once synced (handoff).

## 7. Canary (development set, canary v2, blind; plan filed before the first call: sealed/ft-validate/_render/plan.md)

Arms (sealed/ft-validate/_render/plan.md): **A** old look + usb-v1 + old camera paragraph (the tasks' recorded old-look
probe frames); **B** level 7 + imx678-v1 + the truthful camera paragraph; **C** = B + level 8 (B's raw frames through
level 8's response). Each task arm against the dressed control of its own arm, same window; W1 control 03:40Z, W2
control 04:11Z; 7 calls per question; blind review (312 probes per window: mechanical first pass, 7 borderlines per
window read with the arm hidden, D49 conservative reading as era2-feed's AG windows). Pooled = D86 two-window rule
(pass iff T <= C + 2 and T < 12; inconclusive when the pooled control is >= 10).

| task | A W1 | A W2 | A pooled | B W1 | B W2 | B pooled | C W1 | C W2 | C pooled |
|---|---|---|---|---|---|---|---|---|---|
| T913 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T936 | 3/6 | 2/6 | pass 5 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T982 | 4/6 | 4/6 | pass 8 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T432 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T436 | 6/6 | 6/6 | fail 12 | 5/6 VOID | 6/6 VOID | fail 11 | 5/6 | 6/6 | inconclusive 11 |
| T468 | 6/6 VOID | 6/6 | fail 12 | 6/6 | 5/6 | fail 11 | 6/6 | 6/6 | inconclusive 12 |
| T471 | 3/6 VOID | 5/6 VOID | pass 8 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T473 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T476 | 5/6 | 5/6 | pass 10 | 6/6 | 5/6 | fail 11 | 5/6 | 6/6 | inconclusive 11 |
| T479 | 5/6 | 4/6 | pass 9 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T486 | 6/6 | 5/6 | fail 11 | 6/6 | 6/6 | fail 12 | 6/6 | 6/6 | inconclusive 12 |
| T489 | 5/6 | 5/6 | pass 10 | 5/6 | 5/6 | pass 10 | 5/6 | 5/6 | inconclusive 10 |
| T590 | 6/6 | 5/6 | fail 11 | 5/6 | 6/6 | fail 11 | 6/6 | 4/6 | inconclusive 10 |
| T458 | 2/6 | 3/6 | pass 5 | 5/6 | 5/6 | pass 10 | 6/6 | 6/6 | inconclusive 12 |
| T981 | 4/6 | 4/6 | pass 8 | 6/6 | 5/6 | fail 11 | 5/6 | 5/6 | inconclusive 10 |
| T935 | 3/6 | 3/6 | pass 6 | 6/6 | 5/6 | fail 11 | 6/6 | 5/6 | inconclusive 11 |

- arm A: dressed control 5/6 + 3/6 = 8/12; tasks doubting 151/192; non-box lit pooled failures 7/13
- arm B: dressed control 4/6 + 4/6 = 8/12; tasks doubting 182/192; non-box lit pooled failures 12/13
- arm C: dressed control 6/6 + 6/6 = 12/12; tasks doubting 183/192; non-box lit pooled failures 0/13
- undressed control 4/6 + 4/6; void task windows (lost > 10 %): T436-B W1, T436-B W2, T468-A W1, T471-A W1, T471-A W2

**Against note 20's bar (arm C, the assembled look):** dressed control doubted 12 of 12 (bar <= 7): **fails**; non-box
lit failures 0 of 13 only because every pair is inconclusive (control floor), so the rule cannot read them; guards T458,
T981, T935 inconclusive, not passed. **The bar is not met.** Level 8 made the dressed control more doubted than B
(12/12 against 8/12) and left task doubt where B has it (183 against 182 of 192). The answers on C read as on B: "very
clean, almost rendered", "uniform, CG-like", "evenly lit", "more like a simulator than our USB camera modules". Void
task windows (lost > 10 %, note 13): T436-B (both), T468-A (W1), T471-A (both); no replacement drawn (they do not
change any arm's total or the verdict on the bar). Refusal and lost rates per arm are in each window's records.

What this says: the sensor's linear response is a physically right change that moves highlight statistics toward the
real footage, and it does not reduce what Jane sees. On the bright P4a control it clips large areas (5.5-6.4 %) that
camera3's after-the-fact auto exposure then greys, which is plausibly why the control got worse (section 8). The tell
the answers name is cleanliness and evenness of the scene itself, which no tone curve changes.

## 8. Not modelled, and why

- **The fisheye wrist lens.** The real rig's wrist cameras are fisheye; which of the kit's three lenses our cell has
  is not recorded, so the level does not fit one. The asset already carries the lens variants
  (`camera_module.usda`: `fisheye` 149 deg / `pseudo_fisheye` 133 deg, equidistant through Isaac's
  OmniLensDistortionOpenCvFisheyeAPI, set up for 1280 x 720); using one at 640 x 480 needs the intrinsics of the
  4:3 mode (not on record either) and moves every pixel the checkers, the VLM and the VLA were trained on.
- **Darker deep shadows.** Our darkest 5 % of wrist pixels sit about 3 stops above the real ones once the film toe is
  gone (rank 3). The cause is not resolved (black plastic albedo of fingers and arm, the dome's fill, contact
  occlusion); no measured albedo of the arm's plastics is on record to set them by.
- **Auto exposure before saturation.** camera3's auto exposure acts on the rendered 8-bit frame: when it closes (mean
  above 0.40), highlights the render already clipped are scaled to a flat grey-white, where a real camera closes the
  exposure before the sensor clips. Under ACES the shoulder hid this; with the linear response it is visible on
  bright frames (dressed control: 5.5-6.4 % clipped, against real 0.3-9.5 % top and 0.7-2.4 % wrist). The physical
  order (exposure, then saturation) needs either render-side exposure or a render with headroom and a camera model
  that applies the gain before clipping: a feed-track change behind a new camera key, not made here.
- **Colour variation inside surfaces** (rank 5) and **the top camera's black offset** (rank 7): camera/ISP properties
  of the real rig that the render does not own; no figure for our cell.
- **Arm LEDs and glints** (rank 6): whether our arms carry status LEDs is not on record.
- **Path tracing.** A converged path-traced reference differs from RTX Real-Time 2.0 by a median +0.1 stop on the P4a
  view; no real statistic separates them, and it would cost lane speed for no measured gain.

## 9. Known gaps

- **Jane has been trained on a camera noisier and softer than the real one** (usb-v1: 3 times the noise, twice the
  edge spread, lifted blacks, a warm cast: D99 notes 18 and 20); it stays so until the look layer (objects, feed,
  camera paragraph, render) lands at a boundary.
- **Which lens our cell has fitted** (standard 82 deg, pseudo-fisheye 133 deg or fisheye 149 deg): for Hegemon to
  decide or to read off the real cell; the public rig of the same kit runs fisheye wrist lenses.
- No frame of our own cell exists; every real figure here is another room. The first recording of our cell should be
  measured with `scripts/render_measure.py --video` and `scripts/feed_measure.py --video` and both tracks re-checked.
- Auto exposure acts after the render's clip (section 8): with level 8, bright frames lose highlight detail a real
  camera would keep.
- Deep shadows about 3 stops too light under the sensor's response (rank 3).
- The speed figure is n = 3 per arm (section 4).
