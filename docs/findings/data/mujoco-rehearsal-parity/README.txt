# MuJoCo rehearsal parity: data and scripts

For docs/findings/2026-11-19-mujoco-rehearsal-parity.md. The scripts ran from the scratch dir
`/data/jane-hegemon/mjpar` (paths are hard-coded there); the MuJoCo rows are under `/data/jane-hegemon/mjpar/run/`.

- `inventory.py`: lineage-2/3 rehearsals and the library dirs on `/data` (sha8 = `files_sha`).
- `plan.py`: the MuJoCo re-run plan (each rehearsed library on its ported train cells, the base library on all).
- `run.py`: the driver (`stage.lanes.run_job`, `backend: "mujoco"`, campaign `jh-mjpar`, never autoscales).
- `analyze.py` → `results.json`: Isaac as the night ran it against H11 / H8 / H14, decisions, pairs, κ, per condition.
- `mkreruns.py`: lineage-3 D34 repeats on MuJoCo (2 cells needed).
- `isaac_ref.py` → `isaac_ref.json`: Isaac against Isaac (same library rehearsed twice in one night).
- `noise_ref.py` → `noise_ref_H11.json`, `noise_ref_H8.json`: decision agreement if the moved orders were re-run on Isaac.
- `defer_check.py` → `defer_check.json`: D43 would-defer counts per kind, MuJoCo against Isaac.
- `saving_isaac.py`, `devsave.py`: Isaac lane-seconds per condition (rehearsals; dev-off and guard).
