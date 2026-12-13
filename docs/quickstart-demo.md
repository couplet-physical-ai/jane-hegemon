# Quickstart: a demo lineage on one machine

This runs a small, real Jane + Hegemon lineage on one Linux machine: CPU only, no GPU, no cloud account, no
internal service. Hegemon drafts a change to Jane's harness, Jane's rounds run on the MuJoCo twin of the lab, the
paired gate decides, and the final touches the sealed held-out set once. It is the production code path with three
transports switched by environment (lanes, night isolation, the model endpoint); the exam is demo-sized.

Tested on Ubuntu 24.04 (x86_64 and arm64), Python 3.12, Node 22.18 or later.

## 1. Install

```bash
sudo apt-get update && sudo apt-get -y install git curl openssl python3.12-venv libosmesa6 libgl1 libegl1
# Node >= 22.18 (runs the hegemon core's TypeScript directly); NodeSource's 22.x line, or nvm / nodejs.org
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt-get -y install nodejs

mkdir jh-demo && cd jh-demo                      # the workspace: three checkouts side by side
git clone https://github.com/couplet-physical-ai/jane-hegemon.git
cd jane-hegemon
scripts/setup-workspace.sh                       # clones ../hegemon and ../jane-sim-lab (with its openyam-bench
                                                 # submodule) at the pins in scripts/workspace.lock, and fetches
                                                 # the ResNet-18 weights (sha256-pinned) into ~/.cache/jane-hegemon
python3.12 -m venv .venv && . .venv/bin/activate
pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu   # CPU wheels
pip install -e '.[demo]'                         # numpy, scipy, mujoco 4.0.1, usd-core, ... (pyproject.toml)
```

The workspace layout is fixed: `pack/pack.ts` imports the core as `../../hegemon/core`, and the episodes run the lab
tree in `../jane-sim-lab`. `HEGEMON_CORE` and `JH_LAB_DIR` point elsewhere if you keep them somewhere else.

## 2. Offline run (no API key)

```bash
python scripts/demo.py --offline --preset smoke
python scripts/demo_check.py runs/demo-smoke/runs/demo-1     # the structure checks CI runs
```

Every model call has a deterministic stand-in: the hegemon drafter is the pack's `scripted` draft ("escalate a little
earlier"), Jane's realtime calls and the night preflight go to the `scripted` client (`JANE_LLM_API=scripted`), the
night runs the scripted crystallizer (`JANE_NIGHT_AGENT=scripted`: it writes the next library version and its test,
the night's real code gate and rehearsal run, the ship rule decides), and the Vault draws the held-out seeds from a
fixed seed (`JH_VAULT_SEED`). The episodes are real: the robot's scripted routine with Jane's r1 library as its fast layer, in
MuJoCo, one process per cell.

## 3. Live run (any OpenAI-compatible or Anthropic endpoint)

```bash
export JANE_LLM_API=openai                      # or anthropic
export JANE_LLM_BASE_URL=https://api.openai.com/v1   # any OpenAI-compatible server: vLLM, llama.cpp, Ollama /v1, LiteLLM
export JANE_LLM_API_KEY=...                     # never logged or written
export JANE_LLM_MODEL=<model id>
export JANE_LLM_EFFORT=low                      # optional: none|low|medium|high
python scripts/demo.py --preset demo --lanes 6
```

Hegemon's drafter, Jane realtime and Jane's night all read `JANE_LLM_*` (every variable, the providers and the
`scripted` mode: [LLM configuration](reference/llm-config.md)); `HEGEMON_LLM_*` points the drafter at a different
model (see the hegemon README). The night agent is the built-in tool-calling loop (`JANE_NIGHT_AGENT=builtin`, the
default) or upstream pi (`JANE_NIGHT_AGENT=pi`); it runs on this machine (`JH_NIGHT_ISOLATION=local`) for at most
`JH_DEMO_NIGHT_MIN` minutes (3 in the demo). `python3 -m floor.llm check` makes one call to test the endpoint;
the demo makes the same call before it starts. If the live drafter's candidates fail validation twice, the demo drafts that
generation with the scripted drafter and says so in the summary.

## 4. What you get

The output directory (`runs/demo-<preset>/`, or `--out`, or `$JH_DEMO_OUT`) holds:

| path | what |
|---|---|
| `runs/demo-1/DEMO-SUMMARY.md` | the run in one page: phases and their wall time, the gate table, the final, episodes, Jane's calls, the nights |
| `runs/demo-1/ended.json` | the same facts as JSON (mode, preset, champion, adopt, phase seconds) |
| `runs/demo-1/state.json`, `gens/gen-1/record.json` | the hegemon core's lineage state and generation 1's gate verdicts |
| `runs/demo-1/final.json` | the final: the champion on dev, guard and held-out, the seed on held-out, and `adopt` |
| `runs/demo-1/rounds/<candidate>/` | each candidate's day, night and dev arms; `shifts/<arm>/<cell>/` is one MuJoCo episode (`result.json`, `episode.log`) |
| `runs/demo-1/events.jsonl` | every event: lineage, arms, shifts, nights |
| `runs/demo-1/ADOPTION-RULE.md` | the adoption rule, written and registered with the Vault before gen 0 |
| `vault/`, `vault-store/` | the Vault's digest (tokens, hashes) and its local sealed store |
| `logs/` | `freeze.log`, `core-run.log`, `core-final.log` |

How to read it:

- **Gen 0** scores the seed harness (`jane/` as shipped): its day (L2 on), its night, then dev with L2 off and on,
  and guard.
- **Gen 1** drafts candidates; each runs its own day, night and dev arms. A candidate is promoted only if the one-sided
  90 % lower bound of its paired gain over the champion is above 0. On a demo exam of one or two cells this almost
  never happens: "not promoted" is the expected, honest result, and the rule is the production one.
- **The final** runs the champion on dev, guard and held-out and the seed on held-out, once. `adopt` is false unless
  every criterion of `ADOPTION-RULE.md` holds; when nothing was promoted the champion is the seed and `adopt` is false
  (`promoted_candidate`).
- An episode whose spec is identical to one that already ran valid (the final re-running the seed's dev and guard
  cells when the seed is still champion, or the champion's and the seed's held-out cells when they are the same
  harness) is served from that episode (`JH_LOCAL_REUSE=1`, set by the demo): MuJoCo is deterministic on one machine.
  The summary counts them; L2-on cells are reused only with the scripted model.
- MuJoCo has no RGB cameras here: Jane's realtime calls (L2-on cells) get text only. Production runs L2-on cells on
  Isaac; running them on MuJoCo is a demo deviation.

## 5. Time and size

| preset | exam | episodes | wall time |
|---|---|---|---|
| `smoke` (CI) | `pack/exams/demo-smoke.json`: nominal, 1 rep | 12-16 | about 5-10 min on 4 vCPU (6.3 min measured on 4 arm64 cores) |
| `demo` | `pack/exams/demo.json`: nominal + pose_far, 1 rep, 2 train seeds | about 40 | about 12-20 min on 6-8 vCPU (11.7 min offline measured on 6 arm64 cores); live adds the drafting and the nights' model time (each night capped at 3 min) |

An episode takes 1-3 minutes of wall time on one core, almost all of it the scripted routine's motion planning
(physics is about a second). The stages of a lineage run one after another, so more cores widen each stage but do not
shorten the chain; `--lanes` caps how many episodes run at once (default: the preset's, at most the CPU count). The
demo exams use seeds measured to plan quickly. Disk: a few MB per run. A run in the same output directory needs
`--resume` (continue an interrupted run) or `--fresh` (start over).

## 6. Pieces

| piece | where |
|---|---|
| the driver | `scripts/demo.py`, `scripts/demo_check.py` |
| the model client and the local night (`JANE_LLM_*`, `JANE_NIGHT_AGENT`, `JH_NIGHT_ISOLATION=local`) | `floor/llm.py` (`jhllm.py`), `night/agent.py`, `night/scripted_agent.py`: [LLM configuration](reference/llm-config.md) |
| local MuJoCo lanes (`JH_LANES=local`, `JH_LOCAL_LANES`) | `stage/locallanes.py`, hooked in `stage/round.py` `run_cells` |
| the Vault's local store (`JH_VAULT_STORE=local:<dir>`, `JH_VAULT_DIGESTS`, `JH_VAULT_SEED`) | `vault/store.py` `LocalStore` |
| the prebuilt MuJoCo station (scene sha256 pinned in `sim/mujoco/scene.sha256`; `JH_MJ_SCENE` for another build) | `orb/lab-p4a/build/`, `orb/lab-props/build/` |
| the demo exams and rule | `pack/exams/demo-*.json`, `demo/ADOPTION-RULE.demo.md` |
| the workspace pins, weights, Python deps | `scripts/setup-workspace.sh`, `scripts/workspace.lock`, `scripts/fetch_weights.sh`, `pyproject.toml` |
| CI | `.github/workflows/demo-smoke.yml` |

Useful environment: `MUJOCO_GL` (`osmesa` when libOSMesa is installed, else `egl`), `JH_LOCAL_EPISODE_TIMEOUT_S`
(default 600 in the demo), `PRAXIS_PLAN_TIME_SCALE` (the routine's planning budget, 1 in the demo, 3 in production),
`JH_CACHE` (weights cache, default `~/.cache/jane-hegemon`).
