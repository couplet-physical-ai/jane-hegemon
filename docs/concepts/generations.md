# Generations & parallelism

## A generation with K candidates

1. Hegemon drafts K harness candidates (the core's drafter: Opus 5.5, effort `high` as the lineages run; surgical, one mechanism each, weakest
   category first: the L20/L21 lesson).
2. Lint (allowlist, Veil vocabulary, exam leaks), at most 2 repair rounds.
3. **Screen** (cheap tier): each candidate dreams on a small train slice and runs a short dev slice at
   low resolution; clear losers drop.
4. For each survivor, in parallel across the fleet: day shifts on the train pool → crystallizer night →
   dev shifts L2-on and L2-off → guard shifts.
5. Gate vs the champion's unbiased dev runs; guard vs the gen-0 incumbent; promote and re-score the new
   champion once before it becomes the bar.
   With first-time tasks (lineage 3+, D44) the gate is on O = ½ K + ½ F (known and first-time parts, one
   bootstrap) with non-inferiority on each part; the guard stays on known tasks and the bar on K. F (cold: the tasks
   never enter a day, a night or a rehearsal) is reported every generation (log line, dossier aggregate, `first-time`
   events, STATUS, `lineages/FIRST-TIME.md`). See [Splits & the Vault](splits-vault.md#first-time-split-lineage-3-d44).
6. Exam diagnostics (pinned ceiling, saturation, unreachable bar, bimodal/racy scenario, variant
   everyone fails, variant everyone passes, low discrimination). A critical finding makes the next stack
   cycle an exam fix: the duty to look, act and track.

## Throughput is the binding constraint

~10 shifts/h per GPU box (P4a ~6–9 min wall per lane), so one Jane round is ~400–500 shifts ≈ 40–50
box-hours. The fleet controller packs lanes onto the boxes the quota allows, keeps every box tagged with
an owner and `exowatt:shutoff-at`, stops idle boxes, and never touches a box it did not launch.

What a round is made of, from E1 (`PREREG_E1.md`): train 168 + validation 2 × 105 + the r_k vs r_{k-1}
gate. What one box does, measured (physical-ai-lab, `learning/arch/INFRA.md`, `PLATFORM.md`):

| fact | value |
|---|---|
| lanes per box | one GPU per lane; ≤ 6 lanes per g7.8xlarge for the Jane loop; arch-bench `--lanes` default 12 (2 boxes × 6) |
| episode wall time | P4a ~6–9 min per lane |
| Isaac server | fresh server per counted episode (`sim.reset` does not restore equipment joints); GPU PhysX asserted or the row is invalid |
| box boot to first lane | `uv sync` 4–7 min (`UV_CONCURRENT_DOWNLOADS=2`, CPU torch first) |
| scripted eval episode cost | ≈ $0.05 on g7e.4xlarge spot |
| learned-policy episode cost | ≈ $1 |

## What the core gives, and what the pack must add

The hegemon core evaluates **one arm at a time** (`evaluateArm`). The site-EMS original overlapped
lanes and the panel, and the dodo pack ran arch-bench `--lanes 12` per arm, but nothing in the core runs
K candidates' rounds concurrently. The Jane pack's `evaluate.ts` is where parallelism lives: it takes the
candidate's whole round (day → night → dev L2-on / L2-off → guard), schedules its shifts across the
fleet's lanes, and returns per-cell `RunScore[]`. Pairing rules:

- every candidate in a generation dreams on the **same train pool** and is scored on the **same dev
  cells**, so the gate compares paired cells;
- pair results only within one GPU class (the GPU is part of the cell);
- an outage is not a measurement: invalid rows are retried or dropped from both arms, never counted as a
  failure; < 90 % valid fails the arm;
- a wedged lane must not abort a wave.

## Stops and budget

- `STOP` file in the run dir (its text is the reason), `--max-usd`, plateau (3 generations without
  promotion), `--bar`.
- Every GPU run needs an explicit go from Felipe; `--max-usd` is mandatory.
- Priced spend: the core prices drafter tokens; the pack reports `metrics.usd` per shift (box share +
  model spend). Hegemon's own drafting cost ~$0.13 per dodo round; GPU boxes are the whole cost.

## Operations that carry over (dodo rounds, Ender lineages)

- Never relaunch Hegemon mid-bench: a detached box batch keeps running.
- Watch box-file age for liveness, not process lists.
- The `gpubox-autooff` 12 h cap killed boxes in both dodo rounds: re-tag `exowatt:shutoff-at` with a new
  value before it fires.
- Run under systemd, not a shell; lane caps, ownership files, `STOP`/`RELOAD`, resumable caches, flock
  locks and a launch-SHA check.
