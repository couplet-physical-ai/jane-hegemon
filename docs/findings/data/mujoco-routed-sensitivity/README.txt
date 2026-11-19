# MuJoCo-routed cells: library sensitivity (mj-sense, Nov 19)

For docs/findings/2026-11-19-mujoco-routed-sensitivity.md. Scripts ran from /data/jane-hegemon/mjsense (paths are
hard-coded there); they read runs/lineage-{2,3} read-only. Only aggregates are kept here; pairs.json (per-cell dev pairs)
stays in the scratch dir.

- libs.py -> libs.json: files_sha of every round's night libraries, shipped flags, rehearsal W/L.
- paired.py -> pairs.json (scratch): dev-off cells, candidate night k vs champion night k (+ cross-night), backend, library-differs.
- stats.py -> stats.json: discordance / W / L / mean delta per backend x library status x D33, per condition; excess (cluster bootstrap).
- kboot.py -> kboot.json: dK with the core's statistic (scenario-mean, per-arm stratified bootstrap 4000, one-sided 90 %),
  as run / D33 blinded (candidate rows := champion's) / Isaac-only.
- lanetime.py -> lanetime.json: lane-minutes per cell by lineage, phase, backend, D33/other/F.
- rehasym.py -> rehasym.json: lineage-2 rehearsal D33 orders: cached baseline vs new-library rows (the W/L asymmetry).
