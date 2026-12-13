# floor/: the box-side runtime hook

`floor.hook:make_hook(spec)` returns `FloorSupervisor`, a subclass of physical-ai-lab
`learning.novel.crystal.CrystalSupervisor` (L1 library first, Jev when L1 is not confident). It adds three things and
touches nothing in the robot, the sim or their models (no limits, no clamps, anywhere). Interface:
`pack/CONTRACT.md`, "Episode spec additions".

| file | what |
|---|---|
| `hook.py` | `FloorSupervisor`: wraps Jev with the cell's faults, faults `_frames()` / `_sensors()`, escalates to Jane, reports `hook_results["floor"]` |
| `faults.py` | seeded L2 path faults (latency, outage, 429) and sensing faults (JPEG, blur, frozen frames, gripper noise and bias, effort noise). Stdlib at import |
| `realtime.py` | Jane realtime: the gateway client (Opus 5.5, effort `high`), the veiled decision state, reply parsing, triggers, budget |
| `escalation.py` | lineage 3+ (exam `"escalation_triggers": ["repeat_family"]`, D32/D36): `RepeatFloorSupervisor`, which also asks Jane when the same failure family repeats at attempt ≥ `escalation.repeat_family_after`, whether Jev answered or the fast layer settled the decision; 0/absent = `hook.py` exactly |
| `liberrors.py` | lineage 4+ (exam `night.library`, D56): `LibErrorsFloorSupervisor` = `RepeatFloorSupervisor` + the compiled library's error counter: after_policy adds `l1_errors` {kind: n} and `l1_errors_total` to hook_results["crystal"] when the library has `take_errors()` (a failing or malformed counter counts as `take_errors_failed`); a library without it = `escalation.py` exactly. Frozen with the key |
| `tests/` | offline unit tests with fakes (real `CrystalSupervisor` when physical-ai-lab imports, else a stub); `live_gateway.py` is the one live check (not in CI) |

## Episode spec

```json
"hooks": ["floor.hook:make_hook"],
"jev": {"mode": "jev"},
"crystal": {"library": "jhlib_1a2b3c4d.library.r2", "l2": "on", "log_frames": true, "log_side": 256, "log_l1_every": 6},
"floor": {"scenario": "P4a/v2:stall_long/hard", "profile": "hard", "cell_seed": 960001,
          "realtime": {"on": true, "settings": {"escalation": {"escalate_below": 0.55, "on_give_up": true, "on_error": true,
                                                               "accept_band": [0.35, 0.65], "max_calls_per_shift": 6,
                                                               "timeout_s": 45, "max_images": 3, "image_side": 512,
                                                               "max_tokens": 8000}},
                       "jane_dir": "/home/ubuntu/jh/cand/c3"},
          "faults": {"l2": {...}, "sense": {...}}, "split": "dev", "phase": "dev-on", "shift_id": "r1-c3-dev-on-0007"}
```

`realtime.settings` is the content of the candidate's `settings.json` (its `escalation` block; a `realtime` block or
flat keys are read too). `jane_dir` (optional) is the candidate harness dir on the box: `skills/realtime/SKILL.md` is
taken from it, `AGENT.md` too when present, else from the `jane/` next to this package (default dir:
`$JH_JANE_DIR`, then that `jane/`). The box needs `JH_GATEWAY_KEY` in the episode process environment (never on disk)
and the repo root on `PYTHONPATH` (`floor` imports `veil.core`).

`crystal.l2 = "off"`: no Jev client, no Jane, nothing injected on L2. Sensing faults still apply (they are the world).
`realtime.on = false`: Jev only, with the L2 faults.

## Faults (`faults.py`)

RNG: `sha256(f"{scenario}|{cell_seed}")` + a per-stream salt, 64-bit uniforms straight from sha256 (no Python RNG
state), so both arms of a paired comparison see the same world whatever each arm does.

- **latency**: keyed on (cell, question kind, index within that kind): the i-th decide waits the same drawn latency in
  every arm. `floor + lognormal`, fitted so the median is `p50` and the 95th percentile `p95` (reg: 120 / 210 ms,
  floor 96 ms); with probability `tail_p` uniform in `tail_ms` instead (hard: 8 %, 0.4-1.5 s). The real call still
  happens; its result carries the drawn latency (the robot waits that) and the measured one in `latency_ms_wall`.
- **outage**: Poisson windows over policy time (sim seconds since the policy clock started), `rate_per_min`, durations
  uniform in `dur_s`. A call inside a window is skipped and returns the client's own timeout result (`ok: false`,
  `TimeoutError`, latency = the client's `timeout_s`, 4 s): the fail-open path a hung connection takes.
- **429**: Poisson windows, `burst` = the window length in seconds. A call inside is skipped and fails fast (`http_429`,
  latency = `floor`). An outage wins when both overlap.
- **sensing** (hard): per camera and 30 Hz frame index: Gaussian blur `blur_px`, JPEG re-encode at `jpeg_q`; frozen
  frames in Poisson windows per camera (`freeze_p_per_s`, `freeze_s`) repeat the frame captured at the window's start
  (with the same artefacts). Gripper opening: per-arm bias `grip_bias_mm` (sign drawn per cell) + Gaussian
  `grip_noise_mm` per frame; effort: additive Gaussian `effort_noise` in the reading's own units.

The monitor's async client fixes the plan at submit time (sim clock); a skipped call never starts a request.
Real errors of real calls are kept as measured and counted in `jev_real_errors` (report any real 429).

## Jane realtime (`realtime.py`)

`POST <gateway>/v1/chat/completions` (an OpenAI-compatible model gateway: URL from `JH_GATEWAY_URL`, key from
`JH_GATEWAY_KEY`), `model: claude-opus-5-5`, `reasoning_effort: high` (the gateway
validates it: an invalid value is a 400 listing `minimal..max`; on a 400 naming the parameter the client switches to
`thinking: adaptive` + `output_config.effort`). System = AGENT.md + realtime SKILL.md. User = the veiled decision state
(work order `WO-nnnn` from `shift_id`, station, local shift clock 07:00 + policy time on today's date, procedure,
scrubbed caption and failure text, attempt history with who chose each step, sensors as the robot reads them, Jev's
answer, p and probabilities) + up to 3 frames (top, wrist_l, wrist_r; longest side 512, JPEG data URLs). Never seeds,
scenario, condition, split, phase, branch ids or sim time. `veil.core.lint` runs on the final text: a hit skips Jane
(fail closed), Jev's answer stands, `hook_results["floor"].veil_violations` counts it.

Triggers: decide after Jev (L1 not confident) when Jev errored or was out, chose `GIVE_UP`, or its p <
`escalate_below`; accept when Jev's `p_go_on` is inside `accept_band`. Never on the monitor or the hold loop. At most
`max_calls_per_shift` sent calls. Reply: typed JSON `{"action", "why"}`; an error, timeout or unparseable reply fails
open to Jev's answer. The robot waits the call's wall latency (`ex.settle`), exactly like a Jev decide.

## Results

- `jev_calls.jsonl`: Jane calls are rows with `src: "l2j"` (choice, why, trigger, Jev's answer, latency, usd, the
  prompt text, `log` = the frames Jane saw in `crystal_frames/`).
- `hook_results["crystal"]`: CrystalSupervisor's accounting; `llm_calls` = Jev questions + Jane calls, also apart as
  `llm_calls_jev` / `llm_calls_jane`; `questions` has `decide:l2j` / `accept:l2j`.
- `hook_results["floor"]`: `realtime_calls, realtime_ok, realtime_by_kind, realtime_ms_p50, realtime_ms_p95,
  realtime_usd, realtime_skipped{budget, filtered, notes}, realtime_effort_param, jev_injected{latency, outage, r429},
  jev_real_errors{errors, r429}, faults_applied{jpeg, blur, freeze, grip, effort, outage_windows, r429_windows},
  veil_violations, veil_violation_words, work_order, profile, fault_digest, l2, realtime_on`.

The hook refuses cells whose seed lies in another owner's reserved block (900000-929999, 930000-930999,
950000-959999).

## Tests

```bash
python -m unittest discover -s floor/tests -t . -v            # CI (stub, no numpy needed)
# optional, needs the companion lab repo (couplet-physical-ai/jane-sim-lab) and its Python environment:
PYTHONPATH=<lab>:<lab>/robots python -m unittest discover -s floor/tests -t . -v   # real CrystalSupervisor
JH_GATEWAY_URL=<gateway chat-completions URL> JH_GATEWAY_KEY=<key for your gateway> \
  timeout 180 python floor/tests/live_gateway.py                                # one live call
```

Live (Nov 16, 2026, 5 calls, 3 frames at 512 px, ~4.3 k prompt tokens, ~230 completion tokens): 3.4-4.1 s wall,
`reasoning_effort: high` accepted (Bedrock
`global.anthropic.claude-opus-5-5`).
