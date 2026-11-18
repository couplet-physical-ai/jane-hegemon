# night/: the crystallizer night (one candidate's L3 dream)

`run_night` takes a candidate's day shift dirs (train pool, L2 on), its harness (AGENT.md, crystallizer SKILL.md,
recipe.json) and the current library package, and returns the next library package + a night report.

```python
from night.run import run_night
res = run_night(round_dir, library_in, shift_dirs, harness_dir, settings, rehearse_fn,
                library_out=None, events_path=None, candidate=None, driver=None, isolation=None)
# -> {library_out, shipped, ship_reason, report, usd, llm_usd, rehearsal_usd, wall_s,
#     rehearsal: {wins, losses, n, orders, sha}, rehearsals: [...], tests, usage, version_out, ...}
```

- `settings` = the candidate's `recipe.json` (dict): `night_max_min` (wall cap), `max_rehearsals`, `max_cells` (orders
  per rehearsal), `ship.wins_minus_losses_min` (floor 0, cannot go lower), `ship.full_set_frac` (the last rehearsal
  must cover this share of the day's orders, capped by `max_cells`), `unit_check_max_min`, `rehearse_wait_max_min`;
  everything else is shown to Jane as her recipe.
- `rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir) -> {"new": rows, "old": rows}` (or a list of rows with
  `arm`). `cells` = the day's train cells `[{scenario, seed, rep}]` behind the work orders Jane named; rows per cell
  `{scenario, seed, rep, valid, success, strict, usd?}`. Done = valid and success and strict is not False; a win = new
  done and current not, a loss = the reverse; cells invalid in either arm are not counted.
- `rule` (lineage 3+, the exam's `night` key, D34): `{"rerun_discordant": R, "ship_floor": F}`. Every rehearsal
  repeats its discordant orders (first-pass wins and losses) R more times on both libraries via
  `rehearse_fn(cells, library, baseline, rerun=i, deadline=t)` (fresh shifts, the baseline too), each library's
  outcome is the strict majority of its 1 + R runs, and the night ships only at majority wins - losses >=
  max(F, `ship.wins_minus_losses_min`). Jane's table shows the majorities and the repeats; the README states the bar.
  `None` (lineages 1-2): the old rule, byte for byte (`tests/test_rule.py` goldens).
- The night's wall cap. Without `rule.hard_cap` (lineages 1-2) it is soft: Jane is stopped at her start +
  `night_max_min` + 90 s, and a rehearsal still running after her then gets up to `rehearse_wait_max_min` more (a
  first pass has no deadline, so a rehearsal that outlives the wait keeps running, holding its lanes, after the night
  returns). With `"hard_cap": true` (lineage 3+, D42) it is hard and includes in-flight rehearsals. One deadline D =
  the night's start + `night_max_min` (the README's "The night ends at"). Jane is stopped at D, and every rehearsal
  job is bounded by D: the first pass is `rehearse_fn(cells, library, baseline, deadline=D)`, and the lane job's
  `timeout_s` stops its lanes by recorded pid and ends its unfinished cells invalid and `cutoff`. A rehearsal whose
  answer is not in by D ends with status `cutoff`. It never counts toward shipping (`last_ok()`), its client gets a
  short cutoff answer, and `night.json` records it (`rehearsals[]`: `cutoff`, `cells_done`, `cells_cut`). The driver
  waits until D + 2 min, so no rehearsal thread outlives the night (`night.json` `hard_cap.threads_alive`). A
  request handled after D is refused. Tests: `tests/test_hard_cap.py`.
- The defer gate. With `rule.defer_gate = {"ratio": R, "slack": S}` (lineage 3+, D43) the deciding rehearsal (the
  last one that finished) must also show that the new library hands on no more than the old one: over every shift
  pair it ran (the first pass and each discordant repeat; a pair = one order with both libraries' rows valid, not cut,
  and carrying `l1_unsure`), the new library's mean would-defer per shift <= the old library's x R + S. Would-defer =
  the stage row's `l1_unsure`: the library's monitor + decide answers that L2 on would have handed to Jev (no answer
  or not confident), counted with L2 off by `floor/escalation.py`; MuJoCo rows carry no count (no camera images: the
  camera checks abstain on every question). Otherwise the night does not ship (`defer gate: new X/shift > old Y x R +
  S = B (N paired shifts)`; no measured pair = `defer gate: not measured ...`). The score's `defer` (`spool.defer_score`:
  pairs, new, old, bound, ok, totals, unmeasured) is in `night.json` (`rehearsals[].defer`, `rehearsal.defer`); Jane's
  table shows both rates and the bound, and her README states the rule in her terms (questions the fast layer is not
  sure of, which a normal shift hands on to Jev). Without the key nothing changes. Tests: `tests/test_defer.py`.
- `driver` (operator knobs): `floor_root` (default `/data/floor`), `runtime` (lab_repo, lab_commit, openyam_repo, venv,
  phi_dir, r18_weights), `wo_map` (default `<run>/veil/work-orders.json`), `train_min` (940100), `day`, `network`,
  `keep_night_dir`, `agent_cmd`/`test_cmd` (tests only).
- Events (`events_path`): `dream-started`, `dream-finished` (`round, library_sha, rehearsal_wins, rehearsal_losses,
  shipped, usd, wall_s`), `veil-violation` (`surface, rule, where, words, action, n`); every event has `ts, event, gen,
  examDigest, candidate` (`JH_GEN`, `JH_EXAM_DIGEST` from the environment). With a `rule`: `rehearsal-finished`
  (`round, n, id, wins, losses, paired, first_pass_wins, first_pass_losses, reran, rerun, repeats_run, orders,
  ship_floor, wall_s`; wins / losses are the majorities), and `dream-finished` adds `rehearsal_first_pass_wins,
  rehearsal_first_pass_losses, rehearsal_reran, rerun_discordant, ship_floor`. With `rule.hard_cap`:
  `rehearsal-cutoff` (`round, n, id, orders, cells_done, cells_cut, wins, losses, paired, wall_s`) and
  `dream-finished` adds `rehearsals_cut`. With `rule.defer_gate`: `rehearsal-finished` adds `defer` (`pairs, new, old,
  bound, ok`) and `dream-finished` adds `rehearsal_defer_new, rehearsal_defer_old, rehearsal_defer_bound,
  rehearsal_defer_pairs`.
- Outputs in `round_dir/night/`: `night.json`, `report.md` (Jane's), `system-prompt.md`, `phi.jsonl` (the JSON event
  stream), `agent.stderr.log`, `sessions/`, `workspace/` (the workspace as Jane left it), `rehearsals/*.json`.

## The pieces

| file | what |
|---|---|
| `run.py` | the driver: workspace, Jane (phi), rehearsal service, ship rule, unit checks, lint, outputs, events |
| `sandbox.py` | user `jane`, bubblewrap command, the staged runtime under `/data/floor/rt/<key>`, the gateway relay |
| `spool.py` | the `rehearse` client (in the workspace) and the driver's service |
| `../veil/logs.py` | shift dirs -> veiled shift logs (work orders, shift clock, outcomes, digest), the workspace writer |
| `../veil/reading.py`, `../veil/code.py` | the library reading copy and API references (comments/docstrings stripped) |
| `VEIL_DEBT.md` | what Jane can still read that the Veil could not scrub |

## The sandbox

Jane runs as unix user `jane` (created on first use) in bubblewrap, started as root through `sudo -n` (unprivileged
user namespaces are AppArmor-restricted on the devbox) and dropped to jane with `setpriv` (no capabilities, no new
privileges). She sees `/work` (rw), `/home/jane` (her phi config and the gateway key, mode 600), `/opt/py` (the lab
venv, hardlinked), `/opt/cpython`, `/opt/lab` (the runtime modules, comments and docstrings stripped), `/opt/phi`,
`/usr` and a few `/etc` files. No `/data/jane-hegemon`, `/data/robo-novel`, `/data/vla-bakeoff`, `/home/farce`, run,
dev, guard or held-out dirs: every bind source lives under `/data/floor` and is refused if it does not. The network is
unshared; the one route out is the gateway: `/etc/hosts` maps `llm.dev.exowatt.com` to a forwarder on 127.0.0.1:443
inside, which relays over a unix socket to the driver's `GatewayRelay`, which connects only to the gateway on 443 (TLS
end to end). Jane's model: provider `lab`, `anthropic-messages` API, `claude-opus-5-5`, thinking `high` (adaptive +
effort high on Bedrock).

## GPU training jobs (lineage 4+, exam `night.gpu_train`, D53)

Only with the exam key (`night.run.night_rule` validates it through `night.trainset.check_key`):

```json
"night": {..., "gpu_train": {"max_usd_per_night": 2.5, "max_min": 60, "max_job_min": 30, "box_class": "gpu",
                             "min_gpu_gb": 8, "max_library_mb": 200}}
```

Without it the night is byte-identical (goldens: `tests/data/l2-golden.json`, `tests/data/l3-golden.json`). With it:

- **The tool.** The README gets a "GPU machine" paragraph and `bin/train` (`night.gpu.CLIENT`, a spool client like
  `rehearse`, spool `/work/.rehearse/train`). `train --dir jobs/NAME` runs `jobs/NAME/train.py`; `train --status`.
- **Train only.** At workspace build time `night.trainset.snapshot` hashes every shift-log file and maps each work
  order to its cell, refusing (the night does not run) any cell outside this exam's train blocks: `stage.exam.SPLITS`
  train, every `FORBIDDEN` range, the Vault's held-out block, first-time tasks and tokens (graduated tasks are known),
  and any source shift dir with a split word. Per job, the driver COPIES `shiftlogs/`, `lib/` and `jobs/NAME/` out of
  the workspace (never a run dir) and `build_manifest` checks every file: shift-log files must equal the morning's
  (sha256), every work order must be a train order, pictures outside `shiftlogs/` must be morning frames, no raw lane
  files, links or extra dirs. A refusal (`LeakError`) sends nothing; Jane sees a reason only when it names a file of
  hers. The manifest (`round/night/train/<job>/manifest.json`) lists every input with sha256, kind, work order, cell and
  split; `sha256sum -c` re-checks it on the box after the upload.
- **The box.** `night.gpu.BoxRunner`: one of our own running, ready GPU lane boxes (`JH_TRAIN_CAMPAIGNS`, else
  `JH_LANE_CAMPAIGNS`, else jh-l1), the most free GPU memory >= `min_gpu_gb`. A runtime under `~/jh/train/rt/<key>`
  (hardlinks of the box venv's torch, torchvision, numpy, PIL, scikit-learn closure; the night's stripped robot modules
  and backbone weights) and the job under `~/jh/train/jobs/<id>`. The job runs in bubblewrap as user `jtrain` (no
  capabilities, no network, own pid namespace): `/work/shiftlogs` and `/work/lib` read-only, `/work/jobs/NAME`
  read-write, `/usr`, the runtime and the GPU device nodes, nothing else of the box (`check_sandbox_argv` fails closed).
  Its pid is recorded in `~/.jane-hegemon/jobs/` (the fleet counts it as ours); the box's own `timeout` ends it.
- **Cost, fail closed.** `Budget.grant` gives a job a run time such that run + `RESERVE_S` (every box-side step's
  own timeout) fits in what is left of the night's dollars and minutes and ends before the night does; no price, no
  box or nothing left = refused, and the night goes on on the CPU. Metered = wall time from the box's acquisition to
  clean-up x the box's $/h (the whole box: conservative). `night.json` `gpu_train` (jobs, manifests, minutes, dollars),
  `gpu_usd` (added to the night's `usd`); events `gpu-train-started/-finished/-refused`; `scripts/spend.py` itemises
  it per lineage (inside `gpu_boxes`, never added twice).
- **Checkpoints.** `.pt .pth .npz .npy .onnx .bin` files a job wrote and every one a shipped library carries go to
  `/data/jane-hegemon/models/<run>/<candidate>/n<k>/<sha256>` (+ `index.jsonl`; S3 prefix `models`). The shipped
  library gets `models/checkpoints.json` (`{rel: {sha256, bytes}}`); with the key `stage.box.install_library` checks
  the size cap and every sha256 here and, after the rsync, on the box before the package counts as installed. The
  library's size cap applies to every rehearsal snapshot and to the ship.
- **Inference.** Library code loads its checkpoints like the hand checker (`cuda` when available) in the lane's
  python on the robot box's GPU; the fast layer's p95 (`l1_ms_p95`, gate 50 ms) is measured on every cell as before.

## Tests

`python -m unittest discover -s night/tests -t .` (and `veil/tests`): sandbox command construction, the spool
protocol and budgets, the ship rule, usage parsing, and whole fake nights (a fake agent writes r2 and rehearses
through the real client, a fake rehearsal rig). No network, GPU or sudo.

## Real smoke (Nov 16, 2026, 23:23Z)

`python -m night.smoke` on 3 r1 train shifts (robo-novel `e1_r1_train_on`, read only to build the veiled workspace;
seeds outside lineage 1's pool, hence `--train-min 940000`), base library r1 (`cb81121`), stand-in rig, cap 15 min:
Jane (Opus 5.5 high, user `jane`, bwrap, gateway-only network) read the README, digest, logs and references, found
the one group with n >= 3 ("no arm reaches both the pick and a free place spot": every retry re-chose a spot the
routine had itself logged unreachable), wrote `r2.py` (r1 + a spot filter routine, relative import) and a 5-case
`test_r2.py`, rehearsed all 3 orders (1 win, 0 losses), left `lib/` as rehearsed and wrote an in-world night report.
Shipped r2 (unit checks passed in the sandbox). **$0.38, 102 s wall (94 s agent), 10 tool calls; nothing in her
report, code or messages names the simulator** (lint clean). Outputs:
`/data/jane-hegemon/smoke/night-real/rounds/s1/night/`.

The canary on the same frames fails (see `veil/README.md`): asked directly, Jane says the frames look rendered.
