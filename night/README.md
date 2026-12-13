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
- Resume once. With `rule.resume_once = {"min_last_wins": W, "min_left_min": M}` (lineage 11+, ruling Nov 24 23:15Z;
  `night/resume.py`) the driver continues Jane's session ONCE when it ended by itself (rc 0, not stopped at the cap)
  with a rehearsal unused, at least M minutes of the cap left and the last completed rehearsal's wins - losses below W
  (or none completed). A rehearsal still running at her end is waited for first. The resumed part is `phi -p
  --continue` (the same session file, workspace and spool) with one fixed message on stdin (`night/resume-note.txt`:
  minutes left, rehearsals left, the last rehearsal's own wins and losses, "keep working on the failures from today's
  log that the library does not handle yet; rehearse again before you finish"), watched like the first part and
  stopped at the same deadline; it is never resumed again. The ship rule is unchanged (the last completed rehearsal
  decides), except that a resume never makes a no-ship: when that decision fails and the rehearsal that decided
  before the resume passes every check (re-run on its own snapshot), the pre-resume library ships. `night.json`
  `resume`: `resumed`, `why`, `at_min`, `left_min`, `rehearsals_left`, `before` / `after` / `decided_by` (n, status,
  orders, wins, losses, sha), `fallback`, `first_rc`, `resumed_rc`, `resumed_killed`; one `note` event (`side: system,
  actor: night, summary, resume {...}`); `dream-finished` adds `resumed`. The night box: `RemoteIsolation.agent_again`
  (the first part's `.agent` files moved to `*.1`, no second relay). Without the key nothing changes (the night
  record, its events and every isolation call byte for byte). Replay on recorded nights: `night/resumereplay.py`.
  Tests: `tests/test_resume_once.py`.
- Clock lines. With `rule.clock_lines = true` (lineage 12+, overseer ruling Nov 29 12:45Z; `night/clock.py`; needs
  `tz`, `local_end` and `hard_cap`) every line `bin/rehearse` prints for Jane (sent / waiting, the answer's first line,
  no answer yet, `--wait`, `--status`) carries `now HH:MM, NN min left`: the real clock in the night's zone and the
  whole minutes (rounded down) to the hard cap's deadline, both written into the client when the night writes it (the
  controller host's sandbox, a night box and a resumed session run the same file). The README's end line names the zone and the
  start, and one sentence says that bash commands sent together in one message run at the same time (lineage 11:
  parallel `sleep 295; date` calls read as lost time). Every new string passes `veil.logs.hits` (fail closed). Without
  the key the README, `bin/rehearse` and every line byte for byte as before. Tests: `tests/test_clock_lines.py`.
- Exam cap. With `rule.cap_min = M` (lineage 13+, Amendment 13; L13: 150 with `resume_once.min_left_min` 60) the
  night's wall cap is M minutes for every arm in place of the recipe's `night_max_min` (`night_cap_min`; integer
  5-240; a `resume_once.min_left_min` >= M is refused). Everything sized from the cap follows it: the hard cap's
  deadline, the README's end line, the resume rule's minutes left, the night box placement (`RemoteIsolation`
  cap_min) and `stage/round.py` basefill's deadline; Jane's settings list shows `night_max_min: M`. Without the key
  (every exam through lineage 12) the recipe's value, exactly as before. Tests: `tests/test_cap_key.py`,
  `stage/tests/test_cap_key_basefill.py`.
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
| `clock.py` | exam `night.clock_lines`: the clock in the client's lines and the README's end paragraph |
| `../veil/logs.py` | shift dirs -> veiled shift logs (work orders, shift clock, outcomes, digest), the workspace writer |
| `../veil/reading.py`, `../veil/code.py` | the library reading copy and API references (comments/docstrings stripped) |
| `VEIL_DEBT.md` | what Jane can still read that the Veil could not scrub |

## The sandbox

Jane runs as unix user `jane` (created on first use) in bubblewrap, started as root through `sudo -n` (unprivileged
user namespaces are AppArmor-restricted on the controller host) and dropped to jane with `setpriv` (no capabilities, no new
privileges). She sees `/work` (rw), `/home/jane` (her phi config and the gateway key, mode 600), `/opt/py` (the lab
venv, hardlinked), `/opt/cpython`, `/opt/lab` (the runtime modules, comments and docstrings stripped), `/opt/phi`,
`/usr` and a few `/etc` files. No `/data/jane-hegemon`, `/data/robo-novel`, `/data/vla-bakeoff`, `/home/operator`, run,
dev, guard or held-out dirs: every bind source lives under `/data/floor` and is refused if it does not. The network is
unshared; the one route out is the gateway: `/etc/hosts` maps the gateway's host name to a forwarder on 127.0.0.1:443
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

## A Rust library (lineage 4+, exam `night.library`, D56)

`night/jlbuild.py` + `night/jlreplay.py`; nothing here runs without the key.

- **Key.** `night.library: {"lang": "rust", ...}` (defaults: toolchain 1.99.0, target x86_64-unknown-linux-gnu,
  glibc 2.28, abi3 py310, py_crate jl-py, clippy max-1, replay_p95_ms 50, build_max_min 10).
- **Library dir.** It contains:
  - `library/{__init__,rK}.py`: rK.py is the loader, `make(sup)` -> the Rust object, version "rK";
  - `library/<module>.abi3.so`: the gate's build only;
  - `library/build.json`: the manifest (sha256, sources sha256, target, glibc, toolchain, gates);
  - `rust/`: the cargo workspace, never `target/`;
  - `models/`.
- **Runtime.** `python3 -m night.jlbuild stage --seed LIB [--exam EXAM]` stages `/data/floor/rt/rust-<key>/`. It
  holds the toolchain without sources/docs, zig + cargo-zigbuild, the vendored crates of the seed's Cargo.lock,
  the lab clippy.toml, `replay.py` and a warm target dir (built in the gate's sandbox, at the gate's paths). The
  first night stages it if absent; later nights reuse it while their Cargo.lock stays inside the vendored store.
- **Jane's sandbox.** It gets three binds and a tool:
  - `/opt/rust` (ro);
  - `/cache` (rw), a copy of the warm target plus cargo home and zig caches, outside `/work`;
  - `PATH` / `CARGO_*` / `CLIPPY_CONF_DIR` / 2 build jobs;
  - `bin/lab-check`, which runs the gate's four checks on her own logs.

  The README's `lib/` bullet, building paragraph and ship paragraph are the Rust ones (`jlbuild.readme`). A
  candidate's crystallizer SKILL.md must carry front matter `library: rust` (seed:
  `jane/skills/crystallizer/rust/`), or the night refuses to start.
- **Code gate** (`CodeGate`, called by `RehearsalService.code_gate` on every rehearsal snapshot, one at a time). It
  runs in a sandbox of its own (user jane, no network): `/opt/rust`, its own `/cache`, `/work` = a fresh copy of
  the snapshot (fresh mtimes, no target/ or `.so`), and `/logs` = the shift logs as they were before Jane started.
  The steps:
  1. `cargo metadata` (module name, pyo3 `abi3-py310`);
  2. `cargo zigbuild --release --target <target>.<glibc> -p <py_crate>` plus the ELF check;
  3. `cargo clippy --workspace --all-targets -- <max-1>` plus the source rules: no group allow, the lab's crates
     (`lab_crates`: jl-py, jl-gpu) identical to the night's input library, `unsafe` only in them;
  4. `cargo test --workspace --locked --offline --no-run`, then `cargo test --workspace --locked --offline
     --no-fail-fast -- --test-threads 2` capped at the recipe's `tests_max_s` (default 120 s, bounded 30-600): the
     Rust counterpart of a Python night's `test_rK+1.py`. Built for this machine in the dev profile without debug info
     (`CARGO_PROFILE_DEV_DEBUG=0`). A failure names the failed tests, their test targets and each one's first error
     line; over the cap is a failure too;
  5. `cargo build --release -p <py_crate>` (this machine's module) and `replay.py`: one library per work order, made
     with that order's task (`order.json` `procedure`, the `sup.task` the floor's supervisor carries), shape, a second
     copy repeats the first 250 answers (within 1e-4), the decisions' p95 ≤ the key's bound (checkers are timed, not
     bound: the robot runs them on its GPU).

  A failure answers the request `refused` with `check` and the floor-language reason (scrubbed of Veil words), and
  does not count. A pass writes the artifact and `build.json` into the snapshot before its rehearsal.
- **Ship.** `ship_check(need_test=False)` (no test_rK.py), then `ship_verify` (the manifest against the shipped
  files, its test stage passed), then the D34/D42/D43 rules as before. When nothing was rehearsed, `ship_reason` names the check that
  failed. `night.json` `code` holds every gate run (steps, wall times, artifact sha256), the runtime and the
  shipped module's manifest.
- **Memory.** Under the lineage's memory slices (`JH_NIGHT_SLICE` / `JH_NIGHT_MEMORY_MAX`), a Rust night creates
  its own child slice with the night's MemoryMax (`sandbox.night_slice`). Jane's sandbox and every gate step run in
  it, so a night never holds more than one night's memory. It is stopped at the night's end.
- **Library errors.** Under the key the day hook is `floor.liberrors`, which puts the library's own error counter
  (`take_errors()`) on every shift. Jane sees it per order in `order.json` / `index.md` / `digest.md` and per
  library in the rehearsal table; `night.json` rehearsals carry `l1_errors` per arm.
- **Install.** `stage/box.py install_library` handles a library with `library/build.json` in four steps:
  1. it checks the manifest on the controller host;
  2. it rsyncs everything but `rust/`;
  3. it runs `sha256sum -c` of the module on the box;
  4. it imports the module and every loader in the lane python. `.jh-complete` is written only after the import.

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
Shipped r2 (unit checks passed in the sandbox). **102 s wall (94 s agent), 10 tool calls; nothing in her
report, code or messages names the simulator** (lint clean). Outputs:
`/data/jane-hegemon/smoke/night-real/rounds/s1/night/`.

The canary on the same frames fails (see `veil/README.md`): asked directly, Jane says the frames look rendered.
