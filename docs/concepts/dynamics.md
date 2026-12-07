# Dynamics: Jane's public interface to the roll-stop reflex (L13, B9)

Prereg Amendment 20 fixes lineage 13's seed (g0-jane-harness-seed + library `c7270ff6`, unchanged) and choice C8 (i)
(Amendment 21) puts P-6's seed parts for Jane (the reflex interface, the tracker reader, the equations) into **public
interface text and harness**, never into the library. This page is that text. Its jane-marked section is what
Jane reads at night: `night/dyndoc.py` fills its `{...}` fields from the dynamics task package (`tasks/T1350/task.json`
`dyn` and `ref/interface.json`) and writes it to `reference/roll-stop.md` in the night workspace, with one README
paragraph, for an exam whose `dynamics` block names a task with a `roll_stop` reflex. Any other exam (every exam
through lineage 12): nothing, the night byte-identical. The text passes the Veil (`night/tests/test_dyndoc.py`); the
seed harness (`jane/`) is not touched, so the seed stays exactly D99's.

Sources of every figure (no figure is typed twice): the reflex hook on lab-l13 9ddb6bf
(`robots/lab_autonomy/dyn_reflex.py`: obs / cmd layout, status rule, measure mode, latency queue, tracker model),
`research/L13/dynamics/runtime.md` sections 2-4 (ABI v1, timing contract, tracker stream model), the kit judge
`tasks/kit/dyn/judge.py` (Amendments 16-18 as attempt failures, figures in `task.json dyn.judge`), the lane runner
`tasks/kit/dyn/runner.py` (`resolve_reflex`: the library's `build.json` artifact probed for `abi_version() == 1` and
`Reflex("roll_stop", config_json)`, else the hold reflex), `tasks/kit/dyn/spec.py public_config` (the config Jane's
reflex gets). What Jane is NOT given: FR-dyn's planner (P-7; `ref/frdyn.json`), the oracle, trap@0.4's knobs, the
crates of `dyn/runtime` (P-6's code stays out of the library, C8 (i)). No limits anywhere (D103): every figure below is
judged on saved states, never enforced in the robot model or the server.

What is not wired: no night rehearsal runs a dynamics cell today (night orders come from the day's shifts and the day
runs no dynamics cells; jh-l13-dynwire 22:48Z), so Jane can test a reflex only with her own unit tests and the code
gate (`lab-check`). The doc says so.

Amendment 25 (Veil hygiene, after Channel Canary w1 `20261203T0136Z-w1`): the jane section was rewritten in plain
station-spec voice. Two sentences were omitted, not replaced: the per-visit aggregation (K balls per visit, the station
reset between them, half the mean plus half the mean of the worst `worst_k`) and the sentence on the robot's time while
the reflex computes. "What fails a ball" became "Operating requirements and fault conditions"; every threshold, table
and contract item is unchanged and still filled from the package. The run score (`dyn.run_score`) and the reset
between balls are unchanged; Jane is simply not told the aggregation. `tasks/T1350/task.json` text fields
(`station_label`, `setting`, `work_order`, `goal`) were reworded to the lab's naming; no number in the package changed.

R2-FA3-7-A1 (lineage 14, after Gate 4 canary W1): the section is rendered once per roll-stop station, each from that
station's own package. The station's name comes from its `station_label` and the ball's material from its public
`objects` entry (dropped when that entry does not match the package's ball), never from the internal collider name.
With roll-stop practice at a different station, the exam station's sheet stays `reference/roll-stop.md` and each
other station gets `reference/roll-stop-<station name slug>.md` (no task id); every sheet carries the whole section,
registration and export included. The scoring parenthetical, "practice" naming and rig wording were removed from the
rendered text, and `tasks/T1450/task.json` `station_label` / `setting` / `work_order` now name the "second ball-catch
station" (no other byte of the package changed).

<!-- jane -->
## The roll-stop reflex

The settings tables below describe the {station}. The work order supplies the station-specific settings in
`config_json`.

{practice_note}

At the {station} a small {ball_material}ball ({ball_mm} mm across, {ball_g} g) rolls across the flat work table toward
the {side} OpenYAM arm: from the front or from either side, at {pace_lo}-{pace_hi} m/s, aimed somewhere inside the
stop band. The arm stops it: the ball comes to rest **on the table inside the stop band** ({band_x_lo}-{band_x_hi} m in
front of the arm base, at most {band_y} m to either side) and stays there for {hold_s} s without a break, all
within {limit_s} s of being set rolling. The gripper stays closed: the finger faces are the stopping surface.

This is far too fast for the routine, for Jev or for you: it is a **reflex in your library**, called {rate_hz:g} times
a second by the robot's fast loop, in the same process, with no network. If your library has no roll-stop reflex the
arm holds its park pose at this station (the do-nothing result, never an error).

### Where to register your reflex in Rust

The lab's read-only Python shim (`lib/rust/jl-py`) already exports the compiled module interface below
(`abi_version() -> int` returning `{abi}` and `Reflex(kind: str, config_json: str)`). **Do not edit `jl-py`** — it
stays read-only and the lab keeps it unchanged.

There is **one registration point** in your own crate: `lib/rust/jl-skills/src/dyn_reflex.rs`.

- Implement `jl_core::DynReflex` (defined in `lib/rust/jl-core/src/dyn_reflex.rs`, re-exported at the root of
  `jl_core` with `DYN_ABI_VERSION`, `DYN_OBS_LEN`, `DYN_CMD_LEN`, `DYN_MAX_SAMPLES`):
  - `fn name(&self) -> &str` — your reflex's name and version, for the record (e.g. `"stop@3"`).
  - `fn reset(&mut self, n: u64)` — called before each incoming ball to clear state; `n` is the sequence number for that ball.
    Any randomness comes only from a generator you start from `n` (or from construction).
  - `fn tick(&mut self, obs: &[f64], cmd: &mut [f64]) -> i32` — once per tick: read `obs` (length `{obs_len}`), write
    `cmd` (length `{cmd_len}`), return the status.
- Return it from `pub fn make_reflex(kind: &str, config_json: &str) -> Result<Option<Box<dyn DynReflex>>, String>`
  in `lib/rust/jl-skills/src/dyn_reflex.rs` (re-exported as `jl_skills::make_reflex`). When `kind == "{kind}"`, parse
  `config_json` and return `Ok(Some(Box::new(...)))` (allocation is allowed here). Returning `Ok(None)` tells the
  station no reflex is registered for that kind (the arm holds its park pose); returning `Err(msg)` reports a
  configuration error.

### What the compiled module exports (`jl-py`, read-only)

The compiled module named by `library/build.json` (built from your `lib/rust/` sources) exports,
through `jl-py` calling `jl_skills::make_reflex`:

| item | what it is |
|---|---|
| `abi_version() -> int` | must return `{abi}`; any other value and the module is not used |
| `Reflex(kind: str, config_json: str)` | constructed once with `kind = "{kind}"` and the station's settings as a JSON string (below), delegating to `jl_skills::make_reflex(kind, config_json)` |
| `Reflex.name() -> str` | calls `DynReflex::name(&self)` |
| `Reflex.reset(n: int)` | calls `DynReflex::reset(&mut self, n: u64)` before each incoming ball |
| `Reflex.tick(obs, cmd) -> int` | calls `DynReflex::tick(&mut self, obs, cmd)` in place over contiguous 1-D float64 numpy arrays |

Inside `tick`: no allocation, no file or network access, no clock, no global random generator. Given the same
module, settings, `n` and observation stream, the commands must be the same bit for bit; a recorded stream fed to two
fresh instances is the check.

### `obs`: {obs_len} floats, filled before every tick

| index | field |
|---|---|
| 0 | the interface version ({abi}.0) |
| 1 | tick number since `reset` (0 first) |
| 2 | `t`, the time of this tick (s); the command you write now is applied from `t` + the action delay |
| 3 | the tick period (s): 1/{rate_hz:g} |
| 4 | 1 if your previous tick's command was applied, 0 if it was missed (held) |
| 5 | how many ball sightings arrived at this tick (0 to {max_samples}) |
| 6-11 | the six arm joint positions (rad), read at `t` |
| 12-17 | the six joint velocities (rad/s) |
| 18-23 | the six measured joint torques (N m); NaN where no reading |
| 24, 25 | not used at this station (0) |
| 26-31 | wrist force/torque: NaN at this station |
| 32-39 | not used at this station (0) |
| 40 + 6 i ... 45 + 6 i | sighting i (i < obs[5]): time captured, time arrived (s), x, y, z (m), the sighting's stated one-sigma (m) |

### `cmd`: {cmd_len} floats, written by the reflex

| index | field |
|---|---|
| 0-5 | joint position targets (rad) |
| 6-11 | joint velocity targets (rad/s) |
| 12-17 | feed-forward joint torques (N m), added on top of the arm's own gravity compensation |
| 18 | gripper position target (the park command writes 0) |
| 19 | gripper torque (0 at this station) |

Each joint's drive then applies tau = kp (q_target - q) + kv (dq_target - dq) + tau_ff, with the arm's own gains,
every control step. Nothing clamps, bounds or rate-limits your command: what you write is what the arm is asked to do.
The arm's recorded torque ceilings are in the settings as reference data.

**Status.** Return `0` with a new command in `cmd`. Anything else counts as a **missed tick**: a return of `1` (no
new command), a negative return, an exception, or a non-finite number anywhere in `cmd`. On a missed tick the last
applied command is held in full and the next `obs[4]` is 0. Before your first applied command the routine's own
command stands. Keep missed ticks at or below {missed_pct:g} % of a ball's ticks, so return `0` every tick (write the
hold command yourself when you want to hold).

**Time.** Each `tick` call must finish within {budget_ms} ms ({budget_pct:g} % of the {rate_hz:g} Hz period). Calls
are timed by the loop; keeping over-budget ticks at or below {overrun_pct:g} % of a ball's ticks is required for clean
operation.

**Action delay.** The drive link adds an action delay of one of {latencies}. The current work order's
`action_latency_s` in the settings gives the value in force. A command written at tick time `t` takes effect at `t` +
`action_latency_s`, rounded up to the control step.
A missed tick puts nothing in flight; the command in force stays.

### The ball sightings

The ball is seen by an overhead tracker: {trk_rate:g} sightings a second, each delivered {trk_lat_ms:g} ms after it was
taken, {trk_sigma_mm:g} mm of noise (one sigma, each axis), about {trk_drop_pct:g} % of sightings lost, about
{trk_out_pct:g} % far off (up to {trk_out_cm:g} cm away). Sightings arrive in arrival order, at most {max_samples} in
one tick. Each is a position of the ball's centre in the **station frame** (metres): x forward from the arm base, y
sideways, z up; the arm base is at (0, 0, {base_z:g}); the table top is at z = `table_z` ({table_z:g}), so a ball
resting on the table has its centre at `table_z` + `ball_r` ({ball_center_z:g} m). No velocity is reported: estimate
it from the sightings. The ball rolls without slipping and slows a little as it rolls.

### The settings (`config_json`)

| key | what it is |
|---|---|
{config_rows}

### Operating requirements and fault conditions

For each ball, the stop is clean only when all of these hold, even if the ball ends up stopped in the band:

- **Stopped:** the ball is at rest (under {rest_speed:g} m/s, its centre within {on_table_mm:g} mm of its resting
  height) inside the band for {hold_s} s without a break, by {limit_s} s after it was set rolling. A ball that drops
  more than {fell_mm:g} mm under its resting height for more than {fell_s:g} s has left the table, wherever it ends.
- **No strikes:** no arm link or finger touches anything fixed except the table top (the arm's base on its own
  bracket excepted).
- **No self-contact:** the arm does not touch itself (the two fingers of the jaw touching each other excepted; the
  hand against link 5 at no more than {zp_n:g} N excepted).
- **Joint range:** no joint more than {joint_tol:g} deg past its reference range ({joint_rows}; `joint_ref_rad` in
  the settings gives the same ranges in radians).
- **Fingertip force:** a fingertip presses on the table no harder than {force_down:g} N at any moment.
- **Ball force:** the push between the ball and the arm, averaged over any {ball_win_ms:g} ms, stays at or below
  {force_down:g} N.
- **Ticks:** missed ticks at or below {missed_pct:g} % of the ball's ticks and over-budget ticks at or below
  {overrun_pct:g} % (above).

Nothing in the arm firmware clamps these limits at runtime; the controller checks the recorded run log afterwards, so
your reflex must stay inside them by what it commands.
<!-- /jane -->
