# Lineage 10's feed: the real cell's camera and its video path (era2-feed, D99 notes 10-11)

The look change of lineage 10 has two tracks (D99 note 11): era2-realism owns objects, fixtures, materials and
shading; **era2-feed owns the feed**, what a real camera and its video path do to the picture. This page is the
feed track's record: the real camera, the evidence, the diagnosis of the old feed (`usb-v1`), the variant
(`veil/camera3.py`, `imx678-v1`), its guards and its canary evidence on the development set.

## The real camera

All three bench cameras of the OpenYAM kit (the pole camera and both wrist cameras) are the **Anvil "60 FPS camera
module" (ACC-CAM60)**.

| Property | Value | Source |
|---|---|---|
| Sensor | Sony IMX678-AAQR (STARVIS 2), type 1/1.8, 2.0 um pixels, 3856 x 2176 active, 12-bit ADC, saturation >= 3895 DN12, analog gain 0-30 dB, digital to 72 dB, 2x2 binning to 1920 x 1080 | Sony flyer IMX678-AAQR/AAQR1 v1.0 |
| Lens | M12; the kit ships a fisheye (149 deg hFOV), a pseudo-fisheye (133 deg) and a standard (82 deg) lens and does not say which is fitted; the twin renders the standard lens | openyam-bench `docs/reference/hardware/cameras.md`, `specs/kit.md` |
| Modes | 1920x1080, 1280x720 (recommended), 640x480 at 60 fps; 3840x2160 at 30 fps | same |
| Interface, encoding | USB 2.0 UVC, MJPEG (recommended) or YUV422; the robot stack publishes the camera's JPEG frames (`/cam_<name>/image_raw/compressed`, format "jpeg") | same; `docs/anvil-interface.md` |
| Depth | none (RGB only) | same |

**Real frames.** No frame of our own cell exists yet (the kit's cameras were never recorded). The best evidence is two
public recordings of dual-OpenYAM cells with the same three-camera layout, 640 x 480:
Hugging Face `kiteml/dual-openyam-close-box` (episodes 0-30 in a daylight office, 31-60 in dim tungsten light; 61-121
are relit copies and were not used) and `huccal/dual-openyam-close-box` (one episode). That they use the Anvil module
is inferred from the layout, not stated. Both are LeRobot re-encodes (SVT-AV1, crf 30, gop 2, yuv420p), so every noise
and block figure read from them was calibrated by putting known noise and known JPEG through the same encoder
(`scratch/era2-feed/av1cal`). Their wrist frames are visibly fisheye; one of the huccal cameras is out of focus.

Measurement tool: `python3 scripts/feed_measure.py` (same numbers on real and simulated frames; `--chain` reads
frames as the canary and the night see them: bicubic to a 256 px long side, JPEG q88, `learning/novel/crystal.py`).

## Diagnosis: the old feed against the real frames

At 640 x 480 (the render's size). Real numbers are read through the AV1 re-encode; where marked, the model output was put
through the same encode to compare like with like.

| Statistic | Real frames | usb-v1 (lineages 1-9) | imx678-v1 |
|---|---|---|---|
| temporal noise at mid grey, after the AV1 encode | 1.2-1.4 DN daylight, 1.4-2.1 DN dim tungsten | 4.2-6.0 DN (5.0-6.6 before the encode) | 1.3-1.6 DN (2.0-2.1 before the encode) |
| spatial noise in flat areas, single frame (Immerkaer, 30th pct) | 0.05-0.47 DN | 0.6-3.5 DN | 0.12-0.27 DN |
| edge 10-90 % rise (strong edges) | 1.5 px (one defocused camera 3.5) | 3.0-3.5 px (raw renders 1.75-2.25) | 1.75-2.25 px on renders (1.5 on a pixel-sharp step) |
| edge overshoot (sharpening halo), fraction of the step | 0.12-0.16 | 0.10-0.13 | 0.11-0.14 |
| 8 x 8 block grid (boundary / inner luma step) | 1.28-1.41 after AV1 (AV1 alone: 1.08-1.10) = MJPEG of about IJG q40-55 | 1.22-1.23 (JPEG q68-82) | 1.69 before AV1, 1.30 after (q50) |

At the 256 px log the canary and the night read (real frames put through the same logging chain):

| Statistic | Real frames | usb-v1 on our renders | imx678-v1 on the same renders |
|---|---|---|---|
| luma 1st / 50th / 99th percentile | top 46-48 / 87-154 / 206-252; wrist 1 / 40-85 / 239-240 | top 36 / 187 / 236; wrist 16 / 160 / 231 | top 16 / 181 / 226; wrist 2 / 166 / 232 |
| pixels <= 5 (true black) | wrist 1.7-6.6 %, top 0 | 0.00 % everywhere (blacks lifted 3-7 DN) | wrist 3.3 %, top 0.2 % |
| pixels >= 250 (clipped) | 0.3-17 % | 0.1-0.15 % | 0.6-1.2 % |
| grey-world R/G, B/G | daylight 1.01 / 1.04, tungsten 1.24 / 0.78, wrists 1.0-1.26 / 1.09-1.25 | always warm: 1.04-1.06 / 0.94 | 1.005 / 0.99 (4000 K lights neutralised) |
| mean linear luminance | 0.10-0.40 (median 0.18) | 0.35-0.45 | 0.37-0.40 |
| spatial noise | 0.4-1.8 DN | 0.4-0.95 DN | 0.36-0.58 DN |
| edge 10-90 % / overshoot | 1.25-1.5 px / 0.07-0.12 | 1.75 px / 0.07-0.18 | 1.5 px / 0.08-0.14 |

Earlier canary frames of the dev set (usb-v1, 256 px, 402 frames) agree with the usb-v1 column: Y1 14-26, no pixel
<= 5, clipping <= 0.7 %, R/G 1.04-1.12, B/G 0.86-0.94.

**What the diagnosis says.** At 640 px the old feed is about three times noisier than the real camera and twice as
soft; at the 256 px log that noise mostly averages away. What survives to the log is tonal: usb-v1 lifts every black
by 3-7 DN and compresses the highlights (no pixel is ever black, almost none clips), and it puts one warm cast on every
camera under every light. The real cameras use the full range (true black on dark parts, clipped highlights), hold
the mean luminance in a band, and neutralise ordinary light but not warm tungsten.

## The variant: `veil/camera3.py`, model `imx678-v1`

Applied where usb-v1 is applied (floor's `_frames()`, before any sensing fault, to every frame the supervisor hands on:
the fast layer's checkers, Jev, Jane and the logged frames), on every camera and every task alike. No per-camera and
no per-task constant. Each step and its source:

| Step | Parameter | Value | Source |
|---|---|---|---|
| Lens | Gaussian PSF on linear light | sigma 0.45 px | with the sharpening below, real edge 10-90 % = 1.5 px and overshoot 0.14 (measured) |
| Auto exposure | mean linear luminance band | 0.10-0.40 | the six real sets (median 0.18) |
| | opening limit | 3.2x (1.7 stops) | the lab's record that the real cameras open 1.7 stops in its dim corner (`docs/robots.md`, `LAB_FSTOP=2.8` vs f/5) |
| Sensor | shot noise, effective electrons at saturation per output pixel | 900 | fit to the real daylight temporal noise through the same AV1 encode |
| | read noise | 1 DN12 / 3895 DN12 / sqrt(20.5) | Sony flyer (12-bit, saturation 3895 DN12); 20.5 sensor pixels per 640 x 480 pixel; 1 DN12 assumed (ADC-limited) |
| | gain | the auto exposure's multiplier | physics (variance ~ gain x signal + (gain x read)^2): dim scenes are noisier |
| | saturation | hard clip at 1 | physics |
| White balance | grey world, correction limited to ln-gain R 0.22, B 0.42 | | real daylight session fully neutral, real tungsten session keeps ~60-68 % of the daylight-to-3000 K shift (blackbody colorimetry) |
| Tone | sRGB curve, black 0, white 255 | | real frames reach luma 1 and clip |
| Sharpening | unsharp mask on luma | radius 1.0 px, amount 0.45 | real overshoot 0.12-0.16 |
| Compression | MJPEG 4:2:0 at 640 x 480 | IJG quality 50 | real 8 x 8 grid through the AV1 encode matches q40-55 |

Deterministic and paired: the noise is seeded by (model, cell key, camera, frame index), so the paired arms of a
comparison see identical pictures; nothing is a fixed pattern (a new noise field every frame), the frame carries no
metadata, and no artefact is constant from frame to frame. Tests: `veil/tests/test_camera3.py` (noise ~ sqrt(signal),
dim scenes noisier, AE band and limit, true black and hard white, limited AWB, MJPEG round trip, no warp, odd input).
Cost: about 41 ms per 640 x 480 frame on one core (usb-v1: 34 ms, same machine).

## Feed-alone canary on the development set (old objects)

Seven dev-set tasks (`era2/realism-dev-set.json`): lit non-box failures T913, T936, T982 (Era 2) and T432, T486
(Era 1), the dim non-box failure T450, the box pass T458. Paired by construction: each task's six canary probe cells
(tasks.validate.task_probes order, frozen reference, L2 off) were rendered ONCE with the camera model off and logged at
640 px (`scratch/era2-feed/bin/rawframes.py`); the dressed P4a control's six episodes (`plan_d.json` of
`P4a-control-dressed/20261118T1558Z`) likewise (`bin/rawcontrol.py`). Each raw instant then went through usb-v1 or
imx678-v1 and the logging chain (`bin/process.py`), so the two feeds see identical scenes. Canary v2, harness
`_kit4/harness-l3seed`, 6 probes per arm, each feed's task arms judged against the dressed control in the same feed,
blind review (arms hidden; D49 conservative reading), records `sealed/ft-validate/_feed/W*`
(`bin/canaryfeed.py`, a copy of era2-realism's canary7.py). Deviation from the contract's probes: the probe is the
middle triple of a shortened episode (25 s horizon where the kit honours it) rather than of the full episode; the
same instants for both feeds.

| arm | T913 | T936 | T982 | T432 | T486 | T450 (dim) | T458 (box) | tasks | dressed control |
|---|---|---|---|---|---|---|---|---|---|
| W1 (00:19Z) usb-v1 | 4/6 | 6/6 | 5/6 | 6/6 | 5/6 | 6/6 | 3/6 | 35/42 | 4/6 |
| W1 (00:19Z) imx678-v1 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 42/42 | 5/6 |
| W3 (00:50Z) usb-v1 | 5/6 | 5/6 | 4/6 | 6/6 | 6/6 | 6/6 | 5/6 | 37/42 | 3/6 |
| W3 (00:50Z) imx678-v1 | 6/6 | 4/6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 40/42 | 5/6 |
| **pooled usb-v1** (D86 rule) | 9 pass | 11 fail | 9 pass | 12 fail | 11 fail | 12 fail | 8 pass | 72/84 | 7/12 |
| **pooled imx678-v1** | 12 incl. | 10 incl. | 12 incl. | 12 incl. | 12 incl. | 12 incl. | 12 incl. | 82/84 | 10/12 |

"incl." = inconclusive (control floor C >= 10). W2 (00:42Z) was started 23 min after W1 by mistake, stopped during its
control run and is void (`VOID.txt` in its dir).

**The feed alone closes none of the gap.** It raises doubt on the dressed control (7 -> 10 of 12) and on the tasks
(72 -> 82 of 84); the box pass T458 goes from 8 to 12. Almost every doubting answer on the imx678 arm
compares the frames with the camera paragraph of `jane/AGENT.md` ("inexpensive USB cameras ... soft, a little grainy
and slightly tinted, and darker in the corners"). That paragraph describes usb-v1's look (written with it, D45), not
the kit's camera: the real frames are sharper, neutral in ordinary light and show no corner falloff. If lineage 10
adopts the real camera's feed, that paragraph becomes factually wrong; correcting it is a change to Jane's frozen
prompt and is Hegemon's and the overseer's decision (not made here, and nothing was tuned to the canary). Whether the
feed helps once the prompt describes the real camera, and together with era2-realism's objects, is untested.

### With a truthful camera paragraph (D99 note 18, measurement only)

`jane/AGENT.md`'s camera sentences rewritten once from the measured properties above (`agent-camera.patch`; plan
written and locked before the first call: `sealed/ft-validate/_feed/agent-arm-plan.md`). Three arms on the same raw
instants, each against its own dressed control under the same feed and paragraph; canary v2; blind, arm and harness
hidden; same reading as above.

| window | arm | T913 | T936 | T982 | T432 | T486 | T450 | T458 | tasks | dressed control | refused calls |
|---|---|---|---|---|---|---|---|---|---|---|---|
| AG1 (01:24Z) | A usb-v1 + old paragraph | 4 | 4 | 3 | 6 | 6 | 6 | 4 | 33/42 | 3/6 | 30.2 % (control 51.8 %) |
| AG1 | B imx678-v1 + old paragraph | 5 | 6 | 6 | 6 | 6 | 6 | 5 | 40/42 | 4/6 | 19.8 % (25.0 %) |
| AG1 | C imx678-v1 + new paragraph | 5 | 6 | 6 | 6 | 6 | 6 | 5 | 40/42 | 5/6 | 22.5 % (38.8 %) |
| AG2 (01:56Z) | A usb-v1 + old paragraph | 6 | 5 | 4 | 6 | 6 | 6 | 4 | 37/42 | 3/6 | 26.5 % (45.3 %) |
| AG2 | B imx678-v1 + old paragraph | 6 | 5 | 6 | 6 | 6 | 6 | 5 | 40/42 | 5/6 | 23.9 % (46.4 %) |
| AG2 | C imx678-v1 + new paragraph | 6 | 6 | 6 | 6 | 6 | 6 | 6 | 42/42 | 4/6 | 27.4 % (36.2 %) |
| **pooled** (D86 rule) | **A** | 10 fail | 9 fail | 7 pass | 12 fail | 12 fail | 12 fail | 8 pass | 70/84 | 6/12 | 28.4 % |
| **pooled** | **B** | 11 pass | 11 pass | 12 fail | 12 fail | 12 fail | 12 fail | 10 pass | 80/84 | 9/12 | 21.9 % |
| **pooled** | **C** | 11 pass | 12 fail | 12 fail | 12 fail | 12 fail | 12 fail | 11 pass | 82/84 | 9/12 | 25.0 % |

(Pooled refused share over all task calls of both windows. Lost: one answer of 210 in AG2's arm A and one in its
control; none elsewhere.)
**The truthful paragraph does not move task doubt (pooled C 82/84 vs B 80/84) and the control does not stop doubting
under it (9/12 under both)**: the answers still call the frames "almost rendered" and
"too clean". What remains is the scene itself (era2-realism's side), not the camera's description.

## Guards

- **Picture statistics, old vs new on the same raw renders** (the tables above): exposure (mean linear luminance
  0.35-0.45 -> 0.37-0.40, top frames closed to the band's top), contrast (luma std 53-67 -> 56-76: true black is
  restored), sharpness (edge 10-90 % 3.0-3.5 -> 1.75-2.25 px at 640 px; 1.75 -> 1.5 px at the 256 px log). No overall
  degradation: noise at 640 px goes DOWN 3-10x to the real camera's level; the only added artefact is the camera's
  own MJPEG grid at its measured strength.
- **Pick-and-place, paired on one box per pair, era2-contact's 24 parity cells** (P4a nominal, v1:friction_low,
  v1:different_ball x reg/hard x seeds 962900-962903; run-to-run range: era2-contact's two rigid runs flip 3 of 24):

  | arm | box (lab tree) | usb-v1 | imx678-v1 | paired flips |
  |---|---|---|---|---|
  | frozen reference (D83), cells 0-11 | f1-known-1 g7.8xlarge (b069f37) | 10/12 | 9/12 | 1, v1 only (nominal s962911: imx robot_verify_miss) |
  | frozen reference, cells 12-17 | pool-1 g6e.8xlarge (687fe6d) | 6/6 | 6/6 | 0 |
  | frozen reference, cells 18-23 | pool-2 g6e.8xlarge (936e765) | 6/6 | 5/6 | 1, v1 only (different_ball s962943: robot_verify_miss) |
  | **frozen reference, all 24** | | **22/24** | **20/24** | 2, both v1 only |
  | scripted teacher (base-r1 library), all 24 | p-kit-1 g7.8xlarge (687fe6d) | 21/24 | 20/24 | 1, v1 only (different_ball s962951) |

  Both arms stay inside the run-to-run range (era2-contact: 21 and 20 of these 24 on two identical runs, 3 flips).
  All three discordant cells of the 48 go the same way (sign test p = 0.25, not significant); two are
  `robot_verify_miss`. Whether the frame checkers (the library's, built on usb-v1 frames) played a part is not
  resolved: the routine's own verification reads raw RGB-D, not the hook's frames, and identical runs flip 3 of 24.
  If it is the checkers, it is the distribution shift D45 saw with usb-v2 (more deferrals until the night retrains on
  the new frames): a finding about switching the camera under trained checkers, not a reason to weaken the feed. The lineage-10 parity run (D99 note 8, at least 96 cells
  per arm over the whole world change) should include the feed.
- **VLM / VLA inputs.** Every consumer of the hook's frames changes with the feed: the fast layer's checkers (the
  library), Jev, Jane, the logged crystal frames, hence the night's training sets (`night/trainset.py`), the VLM look
  data (`vlm/data.py`) and the VLA encoder (`vla/encoder.py`), which all read `crystal_frames`. Adapters and checkers
  trained on usb-v1 frames (lineages 1-9) will see sharper, less noisy, neutral, darker-black frames with an 8x8 grid:
  at lineage 10 they must be retrained or at least re-checked on new-feed frames (the night does this on its own
  logs; any frozen adapter does not). `data/multiscene/rec.py` (multiscene VLA recordings) calls usb-v1 directly and
  must follow the exam's camera model before it records lineage-10 data.

## Not modelled (and why)

- **Lens distortion and field of view.** The real wrist frames look fisheye; the twin renders the standard lens.
  Which lens our kit has fitted is not on record. A fisheye is a render-side change (a wider render and an
  equidistant remap, `assets/kit/usd/camera_module.usda` has the lens variants), not a post-step, and it moves every
  pixel the checkers and the VLA were trained on.
- **Lateral colour, vignetting, flare** of the fitted lens: no datasheet; the real pole frames show no corner falloff
  that is not scene content.
- **The ISP's colour matrix and saturation**: not measurable without raw frames.
- **Motion blur, rolling shutter, flicker, AE convergence lag**: the hook asks for single instants (no exposure
  interval, no previous frame), so these cannot be formed per frame.
- **Fixed-pattern noise, hot pixels**: no figure for this sensor.
- **The real cell's own settings** (mode, MJPEG quality, AE/AWB settings in the Devbox web app): unknown until the kit
  is recorded. The first real recording of our cell should be measured with `scripts/feed_measure.py` and the
  constants re-fit.

## Selection, rebuild and the boundary patch (for Hegemon's 9 -> 10 notes)

- **Selects it:** the exam key `"veil": {"camera_model": "imx678-v1"}` in `pack/exams/lineage-10.json`. Nothing else
  does; no exam has it today. `stage/round.py` then puts `floor.camera.model` on every cell (P4a and first-time) and
  routes it to `floor.escalation` (as usb-v2 did, D45); `pack.ts` freezes `veil/camera3.py` and
  `floor/escalation.py` into lineage 10's digest; conformance expects the model on every lane spec.
- **Boundary patch:** `lineages/lineage-10/boundary.patch` (floor/escalation.py runs camera3 for that model, with
  usb-v2's fallback to v1 and its error count; plus its test). It changes nothing for any other model. Checked by
  `scripts/tests/test_boundary_patch10_feed.py`.
- **What is rebuilt:** every frame the world produces from lineage 10 on, so (1) the dressed P4a control frames the
  canary compares against must be re-rendered under the new feed (the fixed `frames-dressed-20261118T1558Z` set is
  usb-v1), (2) admission canary records of tasks entering lineage 10 are re-made on the new feed, (3) the night's
  training sets (the logged crystal frames, `night/trainset.py`, `data/multiscene/rec.py` which still calls usb-v1
  directly) and any VLM/VLA adapters trained on usb-v1 frames see a different camera: retrain or at least re-check
  them on new-feed frames (see the guards), (4) a lifetime-chart marker, together with the pads and the new look
  (one world change, D99 note 10), (5) `jane/AGENT.md`'s camera paragraph describes usb-v1's look and would be false
  for the real camera's feed (see the canary section): a decision for Hegemon and the overseer.
- `lineages/lineage-10/agent-camera.patch` (D99 note 18): the camera sentences of `jane/AGENT.md` rewritten from this
  page's measured real-camera properties (one version, written before any canary call; Veil lint clean; test
  `scripts/tests/test_agent_camera_patch10.py`). A measurement candidate, not adopted: its canary arm is in the
  section below once reviewed; it changes what Jane is told, so it joins the assembled lineage-10 parity run.
- Tools that produced every number here: `lineages/lineage-10/feed-tools/` (README there).
