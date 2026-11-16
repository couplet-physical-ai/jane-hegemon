# fleet/: the GPU fleet controller

Design only; nothing is built. Runbook: [docs/infra/gpu-fleet.md](../docs/infra/gpu-fleet.md).

Owned by Hegemon. It packs lanes onto the boxes the quota allows, keeps every box tagged with an owner
and `exowatt:shutoff-at`, stops idle boxes, and never touches a box it did not launch.

Hard rules:

- Acts only on instances tagged `exowatt:controller=jane-hegemon` (plus `exowatt:lane-pool=<campaign>`).
- Starts nothing without an explicit go from Felipe for that run, and stays inside `--max-usd`.
- Never files an AWS quota increase (a human decision, Felipe/Collin).
- Never starts, stops, re-tags or logs into a foreign box (the devboxes pool, Collin's boxes, other
  people's boxes; the list is in the runbook).
- Every box: IMDS tags enabled, `exowatt:shutoff-at` as a Unix epoch, re-tagged with a new value before
  the 12 h `gpubox-autooff` cap for longer jobs.
- One GPU per lane; ≤ 6 lanes per g7.8xlarge for Jane; pair results only within a GPU class.
