# Veil debt of the night (what Jane could still read)

The night builds Jane's workspace through the Veil (`veil/logs.py`, `veil/reading.py`): every file in `/work` passes
`veil.core.lint` plus an outside-path check, and a dirty line or JSON value is redacted and recorded
(`veil-violation`, surface `night-workspace`). What follows is what the night could **not** scrub, because it is code
that runs: Jane's library executes on the robot against the real modules, so nothing Jane must call is renamed.

Regenerated per runtime build in `/data/floor/rt/<key>/debt.json` (the stripped mirror, after comments and docstrings
are removed). Lab tree `cb81121`, openyam-bench `5e60d08`:

| file (read-only at `/opt/lab` in the sandbox) | words left in identifiers / string literals |
|---|---|
| `learning/novel/crystal.py` | `sim_` (`sim_s` result key), `withheld` (`att["withheld_fired"]`) |
| `learning/novel/judges.py` | the module name itself, `class Judge`, `random.seed`, `"episodes"` (a report key) |
| `learning/vla/jev/supervisor.py`, `test_supervisor.py` | `withheld` (the ablation bookkeeping: `withheld_ids`, `withheld_fired`) |
| `robots/lab_autonomy/executor.py`, `transfer.py` | `bench.simulated`, `seed=` (planner restarts), `scored` (a local list) |
| `robots/lab_autonomy/planner.py` | `seed`/`seeds` (IK restart seeds) |
| `vendor/openyam_bench/{client/*,protocol,description}.py` | `sim`, `simulat`, `seed`, `episod` (the bench protocol) |
| `vendor/openyam_bench/control/kinematics.py` | `seed`/`seeds` (IK seeds) |
| `vendor/openyam_bench/models/openyam_arm_kinematic.urdf` | `twin` |

Known, accepted, and where it shows up:

1. **`learning.novel.judges`** (the checker module's name) appears in Jane's own library (`from learning.novel.judges
   import HandJudge`), in the workspace README and in `reference/checkers.md`. It is the one phrase the workspace
   writer allows (`code_debt` / `allow`), and it is recorded in `night.json` (`workspace.code_debt`). Renaming it would
   break the library on the robot.
2. **Runtime mirror** (`/opt/lab`): Jane can `cat` these files. Comments and docstrings are stripped (that removed
   most leaks, e.g. crystal.py's "verified in sim", "chaos", "referee"); identifiers and string literals stay.
   Only the import closure of crystal + judges + the P4a transfer routine is there (no furnace, balance, thermal,
   carton, machines, phase, run_transfer, mainline or chaos code); `resume.py`'s furnace/balance branches therefore
   do not import offline.
3. **API references** (`/work/reference/*.md`) are built from signatures + veiled docstrings: any docstring line that
   hits the vocabulary or names an outside path is dropped (counted in `night.json` `workspace.references`).
4. **Library reading copy** (`/work/lib`): comments/docstrings stripped; a fixed table of behaviour-free rewrites
   (`veil/reading.py` `LIB_REWRITES`): r1's note text "enumerated grasp seeds" -> "starts", its reflex-record key
   `"variant"` -> `"plan"`, test_r1's `learning.novel.library` imports -> `library`, the lab-tree path ->
   `/opt/lab`, and the `withheld:` marker in test strings (the branch ids stay). The day's logs still carry r1's raw
   `"variant"` key in `reflex_run`; the log writer redacts it (`[redacted]` value).
5. **Failure text ids.** r1's `cluster()` keys on ids such as `put_back_bad_spot` and `recentre_iterate` that the
   robot's raw failure text carries after a `withheld:<id>:` prefix; the shift logs strip the whole prefix
   (veil.core), so Jane sees the reason text only. Library code keyed on the visible text still matches at run time
   (the raw text contains it).
6. **Frames** are rendered images (leak R3): no text cue survives (JPEG metadata is stripped), but a vision model
   could infer "rendered". The canary (`veil/canary.py`) is the check.
7. **The sandbox itself.** `ps` shows pid 1 = `bwrap` (root) with its arguments (bind sources under `/data/floor`,
   clean). `/proc/self/mountinfo` shows bind sources relative to their filesystem (`/floor/rt/<key>/...`), which is
   why everything Jane sees is staged under `/data/floor` (no `/data/robo-novel`, `/home/operator`, `/data/jane-hegemon`
   path ever appears). `/usr` is the host's (system tools; no lab code).
8. **phi** adds only the cwd (`/work`) and the date/model line (`lab/claude-opus-5-5`) to the system prompt; the
   provider is named `lab`. phi's built-in workspace classifier logs "Unknown side-question model" to stderr (not
   Jane-facing).
9. **Rehearsal shift logs are not shown.** Jane gets the per-order table only; the lane runner's rows carry no
   episode dirs to veil (a gap, not a leak).
