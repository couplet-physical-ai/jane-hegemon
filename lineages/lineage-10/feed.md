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
  (one world change, D99 note 10).
