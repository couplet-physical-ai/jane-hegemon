# Build contract: lineage 1 (the pieces and how they fit)

Owner: Hegemon (thread hegemon-jane). Feads `robot-ymp` (code), `robot-9e9` (lineage 1). This page is the
interface every piece is built against; when a piece needs to change an interface, change this page in the same
commit. Architecture and rules: `docs/architecture/index.md`, `AGENTS.md`.

## Hard constraints from other owners (enforced in code, refuse at build time)

robo-novel (owns `physical-ai-lab/learning/novel`, E1/E2/proof verdicts) and the bake-off:

- **Never** use seeds 900000-929999 (bake-off held-outs), 930000-930999 (Jane validation), 950000-959999 (proof).
- **Never** task P1; never v2 families `physics`, `compound`, or `restart_*` classes.
- The crystallizer reads **only our own** train shift logs (train seeds 940100-940999); never `learning/chaos/**`,
  `learning/eval/referee.py`, `learning/novel/results/**`, `PREREG_*`, `/data/robo-novel/**`, `/data/vla-bakeoff/**`.
- **≤ 12 concurrent L2-on lanes** (lanes that call Jev) across the whole fleet. L2-off lanes never call Jev.
  L2 latency/outage/429 effects come only from our seeded injection, never from load. Report any real 429.
- Never touch `vla-bench-*` boxes or any box the fleet controller did not launch.
- No edits to `learning/novel/library/r*.py`, `judges.py`, `models/`, `score.py`, `plans.py` pools, `PREREG_*`.
  Additive, default-off changes to `learning/novel` only after messaging robo-novel (agent_message `01a1e546-2e8a0012`).

## Seeds and splits (lineage 1)

| split | seeds | who sees it |
|---|---|---|
| train (day shifts) | 940100 + i (lineage 1: 940100-940101) | Jane's crystallizer, veiled, as its own shift logs |
| rehearsal (twin) | the day's own cells, L2 off | crystallizer, through the `rehearse` tool only (veiled outcome) |
| dev | 960000 + rep (reps 0-2) | Hegemon selects; never reaches Jane |
| guard | 961000 + rep | pass/fail only |
| held-out | sealed by `vault/` (drawn inside 970000-979999, never written in clear on disk before `final`) | nobody until `final` |
| parity | 962000-962999 (D24: scripted teacher on both sim backends, `sim/parity/`) | the parity gate only; never held-out, never Jane |

Task P4a, the 21 E1 conditions: `nominal`; chaos v1 `nudge_ball nudge_boat pose_far distractors_near light_change
camera_noise camera_dropout different_ball friction_low cart_offset obstacle_mid_reach`; chaos v2 `camera_dropouts
cart_parked_badly hand_block_path hand_steal_relocate light_flicker missing_object pose_far stall_long stall_short`.

## Scenario ids and profiles

Scenario id = `P4a/<cond>/<profile>`, `<cond>` = `nominal` | `v1:<name>` | `v2:<name>`, `<profile>` = `reg` | `hard`.
A **cell** = scenario + seed. Both profiles share seeds; each profile seeds its own fault RNG from
`sha256(f"{scenario}|{seed}")`. Profiles (`stage/variants/*.toml`, frozen into the exam digest):

- `reg`: the chaos condition as is + L2 path latency drawn from the measured distribution (p50 ~120 ms, p95 ~210 ms,
  floor 96 ms), seeded. No outages.
- `hard`: `reg` + L2 path faults (outage windows ~1 s at a seeded rate, 429 bursts, latency tails to 1.5 s) +
  supervisor-channel sensing faults (frames handed to L1/L2: JPEG artefacts, mild blur, an occasional frozen frame;
  gripper sensors: noise + small bias). World-side/sensor-side perturbations only; nothing in robot or sim models.

## Episode spec additions (box side, read by `floor/hook.py`)

On top of a `learning.eval.plan` episode (`policy: scripted`, task, seed, chaos):

```json
"hooks": ["floor.hook:make_hook"],
"jev": {"mode": "jev"},
"crystal": {"library": "<pkg>.library.r2", "l2": "on" | "off", "log_frames": true, "log_side": 256, "log_l1_every": 6},
"floor": {"scenario": "P4a/v2:stall_long/hard", "profile": "hard", "cell_seed": 960001,
          "realtime": {"on": true, "settings": { ...jane/settings.json... }},
          "faults": { ...compiled profile... }, "split": "dev", "phase": "dev-on", "shift_id": "<opaque>"}
```

`floor.hook:make_hook(spec)` returns a subclass of `learning.novel.crystal.CrystalSupervisor` that: injects the
seeded L2 path faults on every Jev call (replacing the wall latency the robot waits for); applies the hard-profile
sensing faults to `_frames()` / `_sensors()`; escalates to **Jane realtime** (Opus 5.5 `high` through the Exowatt
gateway, model `claude-opus-5-5`) per `jane/settings.json`; scrubs every Jane-facing byte with `veil.core`; adds
`hook_results["floor"]` = `{realtime_calls, realtime_ms_p50/p95, realtime_usd, faults_applied, jev_injected,
jev_real_errors, veil_violations, ...}`. With `crystal.l2 = "off"` nothing calls Jev or Jane.
`hook_results["crystal"].llm_calls` counts Jev questions + Jane calls (also apart: `llm_calls_jev`, `llm_calls_jane`).
`floor.realtime.settings` = the candidate's `settings.json` (`escalation` block); optional `floor.realtime.jane_dir` =
the candidate harness dir on the box (its `skills/realtime/SKILL.md`; AGENT.md from the repo `jane/`). The
lane needs the repo root on `PYTHONPATH` and `JH_GATEWAY_KEY` in the episode's environment (never on disk). The hook
refuses a reserved seed. Fault semantics (outage = the client's timeout path, 429 `burst` = seconds): `floor/README.md`.

## Library packages

A library is a directory `{library/__init__.py, library/rK.py, library/test_rK.py, models/*}`; code loads models
with `Path(__file__).resolve().parents[1] / "models" / ...` (the r1 convention). On a box it is installed as package
`jhlib_<sha8>` (sha of the directory contents) under `~/jh/libs/`, so `crystal.library = "jhlib_<sha8>.library.rK"`.
The seed library is physical-ai-lab `learning/novel/library/r1.py` (be72532c) + `models/hand_r1.json`,
`models/monitor_r1.json`.

**Start library (D78, lineage 4+, exam key `start_library`).** A candidate may choose the package its round starts from
with the harness file `start-library.json` `{"start": "<choice>"}` (absent = the lineage's seed library). The exam's
`start_library.choices` pin each choice: `{jane_lib, library, library_sha}`, package
`/data/jane-hegemon/libs/jl-seed-<jane_lib[:8]>-<library>` (scripts/jlseed.py build), `library_sha` = the first 16 hex of
its files sha (`""` = not yet built: refused at lint, never a round). `stage/startlib.py` resolves and checks it (frozen
into the digest with the key); the round's day, nights (library_in and the rehearsal baseline), the D64 speculative dev
pair and every dev arm start from it, and the day cache key carries the choice. A choice that does not resolve fails the
round before any lane starts (round.json `start_library_error`, `rounds/<cand>/start-library-error.json`, event
`round-failed`); it never falls back to the seed. `start_library.required` `{choice, gen}`: Hegemon's own candidate in
that generation (the champion + start-library.json; pack.ts `requiredDrafts`, the hegemon core's `Pack.requiredDrafts`
hook: it takes its slot first and the drafter drafts the rest), from `gen` on once the choice is pinned and resolves,
unless the champion already starts from it or an earlier generation of the run carried it. The lint (pack.ts): with the
key `start-library.json` is a harness file that may only name a pinned choice on a Rust night; it is its own D51
layer / D62 area (`start-library`; with a skill change, a combination); a drafted candidate that only chooses a start
library is refused; exactly the required candidate is exempt from D51 / D62 / D75 / first-time steering and counts as
its generation's F candidate. Candidates inherit the champion's `start-library.json`.

## Directories (all Python is stdlib + what the box venv already has)

| dir | owner | what |
|---|---|---|
| `veil/core.py` | Hegemon | vocabulary, `lint`, `scrub_text`, `scrub_obj`, `ensure_clean` (shared by every piece) |
| `floor/` | worker floor | box-side hook (faults, realtime, scrubs), offline tests with fakes |
| `stage/` | worker stage | exam compiler (scenarios → episode plans), box provisioning, lane runner over `fleet/` |
| `night/` + `veil/*.py` (rest) | worker night | Jane workspace builder (veiled logs), rehearsal spool service, the crystallizer night (phi, sandboxed, user `jane`), canary |
| `vault/` | worker vault | draw, seal (S3 SSE-KMS + key in Secrets Manager), digest, register rule, release on `final` |
| `pack/` (TS) + `stage/round.py` | Hegemon | hegemon pack, the Jane round driver, events, ADOPTION-RULE |

## Run dir layout

`/data/jane-hegemon/runs/<lineage>/` is the hegemon core run dir (state.json, evals/, gens/, ledger, spend) plus:

```
events.jsonl                 the pack's + runner's + night's events (docs/concepts/observability.md)
rounds/<cand>/round.json     {cand, library_in, library_out, phases{day,night,dev-on,dev-off,guard}: status/usd}
rounds/<cand>/shifts/<phase>/<cell>/   pulled episode dirs (result.json, jev_calls.jsonl, crystal_frames/, ...)
rounds/<cand>/night/         workspace snapshot, night report, library out, phi session log
rounds/<cand>/arms/<phase>.json        per-cell rows {scenario, seed, rep, valid, success, strict, llm_calls, l1_ms_p95, realtime_calls, usd}
heldout/                     final-only, mode 700, never mounted into a night
```

## Lane runner API (`stage/lanes.py`)

`run_job(job: Job) -> list[CellResult]`: `Job = {id, run_dir, phase, l2_on: bool, cells: [episode spec], out_dir,
events_path, max_attempts: 2}`. Dispatches cells across our ready fleet boxes (and guests) by free lanes, caps
L2-on lanes at 12 fleet-wide (a file lock under `/data/jane-hegemon/fleet/`), writes `~/jane-lanes/<lane>/pid` and
`progress` (`expected_per_h`), pulls each finished episode dir into `out_dir/<cell_key>/`, retries invalid cells
once on another lane, appends `shift-started` / `shift-scored` events, and returns one row per cell (invalid rows
stay `valid: false`). A spot interruption is invalid, never a failure.

## MuJoCo backend (`sim/`, D24)

- **Source:** `orb/lab-p4a/` (OrbLang; the arms from the vendored `orb/anvil-openyam`, Orb Cloud r7; the station
  generated from the Isaac lab tree by `orb/lab-p4a/tools/lab2orb.py`). Build: `sim/mujoco/build.sh` (`orb apply
  --seam mujoco --seam usd` + `orb ir`). The scene sha256 is in every MuJoCo row (`mujoco.scene_sha256`) and belongs
  in the exam digest of any exam that routes cells to MuJoCo.
- **Backend:** `sim.mujoco.backend.MuJoCoBackend` = openyam_bench's server `Backend` (same joint names, Anvil gains,
  position + velocity targets, gravity feed-forward, gripper law; no limits). Depth only: `read_camera(depth=False)`
  raises `Unsupported`; nothing RGB is ever produced for Jane, Jev or judges (a hook's `_frames()` gets nothing).
- **Episode:** `python -m sim.mujoco.episode --spec spec.json` = `learning.eval.episode.run` (unchanged) against an
  in-process MuJoCo server; `result.json` has every learning.eval field plus `backend: "mujoco"`, `mujoco{version,
  scene_sha256, contact_model, applied, stats}`, `needs`, `route`, `t_end` (= `policy_end_s`). Hooks (`spec.hooks`)
  run with the same interface. **Batch:** `python -m sim.mujoco.batch --plan plan.json --out RUN --lanes N` (CPU
  lanes, learning.eval.batch's run-dir layout). Never on devbox-farce beyond capped probes.
- **Routing:** `sim.mujoco.routing.route(task, cond, require_parity=True)` -> `{backend, needs, why}`: `rgb` -> Isaac;
  MuJoCo only for ported conditions that passed the parity gate (`sim/parity/GATE.md`, results in
  `sim/parity/results/P4a__<cond>.json`, stable schema). Cell ids carry `@mujoco` / `@isaac`; gates and scores compare
  only within one backend.

## Night API (`night/run.py`)

`run_night(round_dir, library_in, shift_dirs, settings) -> {library_out, shipped: bool, report, usd, wall_s}`:
builds a veiled workspace for user `jane` (no access to `/data/jane-hegemon`, `/home/farce`, `/data/robo-novel`,
`/data/vla-bakeoff`; bubblewrap), runs `phi -p` as Jane (Opus 5.5 `high`, crystallizer skill, `jane/AGENT.md`),
serves `rehearse` requests through a spool dir (rehearsals run as lane-runner jobs, L2 off, on the day's cells,
outcomes veiled), lints everything Jane wrote, copies the library out, emits `dream-started` / `dream-finished`.

## Vault API (`python -m vault`)

`draw --lineage N --scenarios FILE --reps 3` → sealed blob + `vault/digests/lineage-<N>.json` + `lineage-<N>.tokens.json` (digest only, committed);
`register-rule --lineage N --rule RUN/ADOPTION-RULE.md` (records sha256 + mtime); `release --lineage N --run RUN`
(only if state.json has `finalStarted` and the rule sha matches) → `RUN/heldout/cells.json` (mode 600).
