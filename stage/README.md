# stage/: the exam compiler, box provisioning and the lane runner

Interfaces: [pack/CONTRACT.md](../pack/CONTRACT.md) ("Episode spec additions", "Library packages", "Lane runner
API"). Design: [docs/concepts/scenarios.md](../docs/concepts/scenarios.md), [docs/infra/gpu-fleet.md](../docs/infra/gpu-fleet.md).
Python 3.12 stdlib; shells out to `git`, `rsync`, `ssh` (through `fleet.health.ssh_argv`), `aws` and `phi`.
`stage/round.py` (the Jane round driver) is Hegemon's; everything else here is the stage worker's.

| file | what |
|---|---|
| `exam.py` | cells (scenario + seed) → `learning.eval.batch` episode specs: physical-ai-lab's own plan builder (`learning.eval.plan --train-seeds`, as `learning/novel/plans.py` builds P4a), then hooks `floor.hook:make_hook`, `jev`, `crystal`, `floor`; refuses sealed seeds, P1, unknown/held-out-family conditions, held-out without the Vault's release |
| `variants/reg.toml`, `variants/hard.toml` | the fault profiles (keys fixed, implemented by `floor/`); frozen into the exam digest |
| `box.py` | builds the lab tree, prepares a box (`~/jh/…`), installs library packages and harnesses, pipes keys |
| `lanes.py` | `run_job(job) -> rows`: dispatch over the fleet's lanes, L2-on cap, pulls, retries, events, resume |
| `__main__.py` | the CLI below |
| `round.py` | Hegemon's round driver (day → night → dev L2 off/on → guard), calls `exam.compile_cells` + `lanes.run_job` |

## CLI

```bash
cd ~/src/jane-hegemon
python3 -m stage lab [--commit cb81121]          # /data/jane-hegemon/lab/<commit> (git archive of ~/src/physical-ai-lab, read-only)
python3 -m stage prepare --box i-… [--lab-commit C] [--src-ref origin/main | --src-dir DIR] [--lib DIR]… [--jev-check]
python3 -m stage install-library --box i-… DIR   # -> jhlib_<sha8>
python3 -m stage compile --scenarios P4a/nominal/reg P4a/v2:stall_long/hard --seeds 960000 960001 --split dev \
    --phase dev-on --l2 on --library-pkg DIR [--harness-dir CAND] [--candidate ID] [--release RUN/heldout/cells.json] -o plan.json
python3 -m stage run-job JOB.json                # rows JSON on the last stdout line; shift-* events to job.events_path
python3 -m stage status [--reap] [--json]        # our lanes per box + L2-on reservations vs the cap of 12
python3 -m stage smoke --box i-… [--hook floor|crystal]   # 1 real episode: P4a nominal reg, train 940100, L2 off, r1 library
# several libraries on the same dev cells, interleaved in one lane job (jl C2; JH_EXAM = the lineage's exam):
python3 -m stage.libeval cells --known-reps 2 -o CELLS.json [--validation]       # K + F cells (or D41 +16.. offsets)
python3 -m stage.libeval verify --cells CELLS.json --lib DIR --harness DIR --against RUN/rounds/<c>/shifts/dev-off
python3 -m stage.libeval run --run RUN --sealed SEALED --cells CELLS.json --arm NAME=DIR … --harness DIR \
    --campaign C --src-ref <the lineage's JH_SRC_REF> [--validation] [--preflight-only]
python3 -m stage.libeval score --sealed SEALED --arms r1-py,r1-rs,generic-py,generic-rs -o REPORT.json
python3 -m unittest discover -s stage/tests -t . # offline tests (CI: stage-tests)
```

## Seeds, scenarios, profiles (refused at compile time)

| split | seeds | note |
|---|---|---|
| train | 940100-940999 | the only block allowed inside robo-novel's 900000-959999 |
| dev | 960000-960999 | lineage 1: 960000 + rep; lineage 2+: per cell (D26), base + 20 × cell index + rep; lineage 3 owns block offsets +4..+9 (base 960004, D40), lineages 1-2 used +0..+3, lineage 4 takes +10..+15 |
| guard | 961000-961999 | the same scheme (reg blocks); lineage 3 owns +4..+7 (base 961004) |
| parity | 962000-962999 | scripted-teacher sim-backend parity runs (D24), never held-out |
| heldout | 970000-979999 | only with `release=RUN/heldout/cells.json` (mode 600, `RUN/vault-release.json`, `finalStarted`), every token + seed in it; rows keep the token |

A lineage whose exam sets `seed_check` (3+) is frozen only if none of its dev / guard seeds was ever used
(`stage/seedcheck.py`, run by `scripts/freeze.sh`; the union is `/data/jane-hegemon/seeds/used.json`).

Never: 900000-929999, 930000-930999, 940000-940099, 950000-959999; task P1 (any task but P4a); a condition outside the
21 E1 conditions; v2 families `physics`, `compound`, `restart_*`.

Scenario `P4a/<cond>/<profile>`; cell key `P4a-v2_stall_long-hard-s960001`. Each spec carries `cell_key` and `jh`
(`scenario` or held-out token, `rep`, `seed`, `candidate`, `phase`, `split`, `library`, `harness_sha8`); `floor.realtime`
= `{on (= L2 on), settings (harness settings.json), jane_dir: /home/ubuntu/jh/harness/<sha8>, harness_dir, harness_sha8}`;
`floor.shift_id` = sha8(cell_key, phase, candidate). `video` is off by default (render time; `--video` turns it on).

## A box (`python -m stage prepare`)

Own fleet boxes only (in `/data/jane-hegemon/fleet/state.json`, running) or an opted-in guest by name.

```
~/jh/lab/<commit>/       physical-ai-lab at exam.json lab_commit: git archive (LFS smudged), openyam-bench at its gitlink,
                         learning/novel/models/resnet18-f37072fd.pth, REVISION.json; 400 MB, rsync ~5 s from the devbox
~/jh/srcs/<content>/     our bundle: floor/ veil/ jane/{AGENT.md, skills/realtime/SKILL.md, settings.json} at JH_SRC_REF
                         (default origin/main), one dir per content version c<sha8> (box.want_src), written once;
                         IMPORTS.json = its import check (veil.core, floor.hook, floor.escalation at that bundle), written
                         last; a lane's PYTHONPATH has exactly its runner's dir. ~/jh/src is the old single dir that
                         runners from before Nov 17 21:30Z (lineage 2's) sync; this code never writes it
~/jh/libs/jhlib_<sha8>/  library packages (sha = stage/round.py files_sha); ~/jh/harness/<sha8>/ candidate harnesses
~/jh/pydeps/             av mcap mcap-ros2-support pyarrow lz4 zstandard pytest (uv pip --target; the venv has no pip)
~/jh/runs/<job>/<lane>/  lane run dirs;  ~/jane-lanes/<lane>/{pid,progress}: what the fleet counts as our work
~/jh/READY.json          prepare's report (imports, gpu, hydrated, lab commit, `bundle`; `src` is the legacy ~/jh/src's,
                         kept as an older runner wrote it). A job whose cells load floor.escalation needs it ok in its
                         bundle's IMPORTS.json (box.job_import_problem, D36)
```

EBS hydration = a parallel pre-read of `~/isaaclab3`, `~/.cache/ov`, `~/IsaacSim` (16 readers): **278 s** on a fresh
g7e.4xlarge (vs ~25 min for the serial `tar` in `learning/arch/box.sh setup`). It runs detached as a controller job
(`~/.jane-hegemon/jobs/hydrate.pid`), marker `~/.jh-hydrated`. The first Isaac server on a new box still compiles shaders
(~3 min) and its first episode can fail `warm_camera` (infra; the batch retries it).

Keys: the Jev key (Secrets Manager `exo-ani/jev-gate`) and the gateway key (`phi auth token`) go over ssh **stdin** into
`/dev/shm/jh_env_<lane>` (umask 077) right before an L2-on lane starts; the lane sources and deletes it. L2-off lanes
get no key. **The Exowatt gateway is on-prem** (llm.dev.exowatt.com is 192.168.56.10 from the devbox, unresolvable from
AWS): while L2-on lanes run on a box the runner keeps one reverse tunnel (`ssh -N -R 127.0.0.1:18443:llm.dev.exowatt.com:443`,
pid in `/data/jane-hegemon/stage/tunnels/<box>.json`, `timeout 12h`), prepare adds `127.0.0.1 llm.dev.exowatt.com` to
the box's `/etc/hosts`, and lanes get `JH_GATEWAY_URL=https://llm.dev.exowatt.com:18443` (TLS stays valid).

## Measured (jh-jh-l1-1, g7e.4xlarge spot us-east-2b, RTX PRO 6000, $2.25/h, 2026-11-16)

| run | result |
|---|---|
| prepare (fresh box) | lab rsync 400 MB ~5 s, pydeps ~10 s, imports ok; hydration 278 s (parallel pre-read) |
| smoke, floor hook, P4a nominal reg 940100, L2 off, r1 as `jhlib_ca293f89` | valid, success, strict; episode 164 s, lane 173 s (server boot ~9 s warm), $0.11 |
| 4 lanes x 2 cells, L2 off, nominal/v1/v2, train 940100-940101 | 8/8 valid, 8/8 success (7 strict); second cells 180-200 s episode, 195-209 s lane; 935 s for 8 cells |

Per episode (warm box, video off): server boot ~10 s, episode setup ~14 s, ~13 s of sim time stepped in ~140 s (render-
bound: the robot cameras every frame), scoring ~10 s. Server reuse across cells would save ~10 s (5 %) and breaks the
referee's one-fresh-server-per-episode rule (sim.reset does not restore equipment joints): not done. Steady state
~17 episodes/h per lane, 4 lanes per g7e.4xlarge (CPU: 16 vCPU) ≈ 65-70 episodes/h per box.

First use of a scene variant on a new box compiles its shaders: the first server boot of a chaos v1/v2 lane took
> 300 s and the batch's second try came up in ~10 s (lane 650-690 s for that cell). One-time per box and variant;
the batch retries it (infra), it is never an invalid row.

## Lanes (`stage/lanes.py`)

- A lane = one `learning.eval.batch --lanes 1` (one Isaac server at a time, a fresh one per episode) fed ≤ 2 cells
  (`JH_CELLS_PER_LANE`), started `nohup setsid` with its pid in `~/jane-lanes/<lane>/pid` and a box-side loop keeping
  `progress` = `{units, unit: "episode", expected_per_h: 3600/300, ts}`.
- Free lanes per box = fleet `capacity.lanes_fit` (status.json, refreshed when > 10 min old) − every lane our ledger
  holds there. Ledger: `/data/jane-hegemon/fleet/stage-lanes.json`; the fleet-wide L2-on cap of **12**:
  `/data/jane-hegemon/fleet/l2on.json`; both flock'd, shared by every job (threads or processes).
- Starved boxes (status.json `rebalance`) get no new lanes; the advised number of lanes is stopped there (once per box
  per 15 min) and their cells requeued. Lanes are stopped only by recorded pid / process group (and the lane's
  recorded Isaac server pids).
- Lost box (left the fleet: spot interruption, stopped) or a dead lane → its cells go back to the queue, no attempt
  charged (≤ 3 losses per cell). Unreachable for 5 min → requeued too, but its reservations are held until the box
  answers (then its lanes are stopped) or leaves the fleet: it may still be calling Jev.
- Invalid episode → retried once on another lane (another box when one has room); the first attempt moves to
  `out_dir/_attempts/<cell_key>.a1/`. Valid failures are never retried.
- Pulls: `out_dir/<cell_key>/` (rsync, 600 s cap, no `server_*.log`/`*.mp4`).
- Events (`job.events_path`): `shift-started` and `shift-scored` with `ts, event, gen, examDigest, shift, backend,
  candidate, split, phase, cell ("<scenario>#<rep>"), box (instance id), lane`; scored adds `success, strict, valid,
  llm_calls, l1_ms_p95 (when measured), usd, wall_s`. A lost shift is closed with `valid: false`.
- Resume: the same job id reuses pulled results, re-adopts its lanes in flight, runs only what is missing.
- Job end: lanes still open (the last result was pulled while the lane script was finishing) are stopped by recorded
  pid and their reservations released, so nothing of a finished job stays in the ledger.
- Rows: `{scenario, seed, rep, cell_key, phase, valid, success, strict, llm_calls, jev_calls, realtime_calls,
  l1_ms_p95, wall_s, lane_s, box, box_id, gpu, usd, usd_box, usd_realtime, attempts, invalid_reason, failure_mode,
  backend}`; `usd` = box $/h × lane_s / the box's lane slots (`lanes_fit`, or our lanes there if more) + `hook_results.floor.realtime_usd`.
- Backends (D24): `job.backend` defaults to `isaac`; a `mujoco` job needs its own ops (`run_job(job, ops=…)`, CPU lanes
  via `sim/mujoco/batch.py`): the queue, ledger, events and rows are backend-agnostic.
