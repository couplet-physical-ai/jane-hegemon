# era2-floor's tools (record of what was run, Nov 24 2026; not imported by anything except each other)

Run from a jane-hegemon worktree root. Paths point at /data/jane-hegemon/scratch/era2-floor (frames) and
/data/jane-hegemon/sealed/ft-validate/_floor (windows, plans). See `../floor.md`.
- `floor.py`: Part 1. `frames` (real frames from the public recordings + our control arms; needs numpy, PIL, pandas,
  pyarrow), `ask` (one canary_probes call per set, exactly 7 calls per question), `blind`, `auto` (mechanical first pass),
  `full`, `unblind`, `tally`.
- `expose.py`: Part 2. `frames` (era2-render's raw level-7 probes -> veil/camera4.py imx678-v2 -> the canary container),
  `ask`, `verdict` (per task pooled D86 rule against each arm's own dressed control).
- `decide.py` (blind decisions: auto labels + read borderlines + cites), `cues.py` (what doubting answers name),
  `show.py` (print a tally).
