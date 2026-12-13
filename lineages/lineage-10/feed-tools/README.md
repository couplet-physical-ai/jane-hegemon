# era2-feed's experiment tools (record of what was run, Nov 24 2026; not imported by anything)

Paths inside point at the worker's scratch dir (/data/jane-hegemon/scratch/era2-feed, removed at the end); run from a
jane-hegemon worktree root. See `../feed.md` for what each produced.

- `av1_noise_cal.py`, `av1_jpeg_cal.py`: known white noise / known IJG JPEG quality through the LeRobot encode (SVT-AV1
  crf 30, gop 2) -> what the real recordings' temporal noise and 8x8 grid mean upstream of that encode.
- `model_cal.py`: edge spread / overshoot and temporal noise of `veil/camera3.py` against the real numbers.
- `rawframes.py` (from era2-realism's frames7.py), `rawcontrol.py`: the canary probe cells and the dressed P4a control
  re-rendered with the camera model off, logged at 640 px.
- `process.py`: raw frames -> usb-v1 / imx678-v1 -> the 256 px / q88 logging chain.
- `canaryfeed.py` (from era2-realism's canary7.py), `compact.py`: canary windows, blind review, verdicts, pooling.
- `pnpfeed.py`, `guard2.sh`, `guard3.sh`: the pick-and-place guard (usb-v1 vs imx678-v1 paired per box; the imx678 arm's
  bundle is built with `../boundary.patch` applied in the worktree and reverted right after).
- `canaryagent.py`: D99 note 18's agent-arm measurement (arms A usb-v1 + old camera paragraph, B imx678-v1 + old,
  C imx678-v1 + the new paragraph of `../agent-camera.patch`); plan `sealed/ft-validate/_feed/agent-arm-plan.md`.
