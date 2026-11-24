# era2-render's tools (record of what was run, Nov 24 2026; not imported by anything)

Paths point at /data/jane-hegemon/scratch/era2-render; run from a jane-hegemon worktree root. See `../render.md`.
- `rawframes.py`, `rawcontrol.py` (era2-feed's, + `RAW_CELLS`, `--env`): raw 640 px frames of the canary probe cells and
  of the dressed P4a control on a box.
- `processR.py`: raw -> usb-v1 / imx678-v1 / level 8's response (`aces_to_linear_lut.json`: the measured inverse of Kit's
  op-6 curve to exposed linear light, clipped, sRGB) -> the 256 px log.
- `measure_ours.py`, `table.py`: section 2's statistics (scripts/render_measure.py) on our frames through the recordings'
  AV1 encode, and the real-vs-ours tables.
- `canaryrender.py` (+ autoblind), `pnpfeed.py` (+ `imx678lin` arm = imx678-v1 + LAB_RENDER_LOOK): canary windows and the
  pick-and-place guard.
