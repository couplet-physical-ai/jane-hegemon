# jane-hegemon

**The experiment ended with lineage 14 on December 13, 2026.** Read the
[final project report](docs/FINAL-PROJECT-REPORT.md) for all 14 results, the limits on the two
adoptions, the incomplete final, and the disclosure about held-out task packages in Git history.
There is no lineage 15.

**Status:** research code, published as it ran, with no support promise. Apache-2.0 (see [NOTICE](NOTICE) for
third-party assets). The public history starts with a scrubbed snapshot of the private source; held-out task
packages, sealed exam material, run archives and cost records are not included.

Companion repositories: [hegemon](https://github.com/couplet-physical-ai/hegemon) (the teacher's core loop),
[jane-lib](https://github.com/couplet-physical-ai/jane-lib) (Jane's Rust skill library),
[jane-library](https://github.com/couplet-physical-ai/jane-library) (each lineage's champion L1 library, tagged `champion/lineage-N`),
[jane-sim-lab](https://github.com/couplet-physical-ai/jane-sim-lab) (the lab twin and episode harness),
[openyam-bench](https://github.com/couplet-physical-ai/openyam-bench) (the OpenYAM arm SDK, MuJoCo twin and portal),
[orb](https://github.com/couplet-physical-ai/orb) (the scene language the MuJoCo station is built with).

## Quickstart: a demo lineage on one machine

A small, real Jane + Hegemon lineage on the MuJoCo twin: one Linux machine (x86_64 or arm64, 4-8 cores), no GPU,
no cloud account. Hegemon drafts a harness change, Jane's rounds run as MuJoCo episodes, the paired gate decides and
the final touches the sealed held-out set once. Details: [docs/quickstart-demo.md](docs/quickstart-demo.md).

```bash
sudo apt-get update && sudo apt-get -y install git curl openssl python3.12-venv libosmesa6 libgl1 libegl1
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt-get -y install nodejs   # Node >= 22.18
mkdir jh-demo && cd jh-demo
git clone https://github.com/couplet-physical-ai/jane-hegemon.git && cd jane-hegemon
scripts/setup-workspace.sh               # ../hegemon and ../jane-sim-lab at their pins, ResNet-18 weights
python3.12 -m venv .venv && . .venv/bin/activate
pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
pip install -e '.[demo]'

python scripts/demo.py --offline --preset smoke                  # no API key; about 5-10 min on 4 vCPU
python scripts/demo_check.py runs/demo-smoke/runs/demo-1         # the structure checks CI runs
```

Live, with any OpenAI-compatible or Anthropic endpoint (the drafter, Jane realtime and Jane's night all use it):

```bash
export JANE_LLM_API=openai JANE_LLM_BASE_URL=https://api.openai.com/v1 JANE_LLM_API_KEY=... JANE_LLM_MODEL=<model>
python scripts/demo.py --preset demo --lanes 6
```

The run ends with `runs/demo-<preset>/runs/demo-1/DEMO-SUMMARY.md`: the phases and their wall time, the gate's
verdict on each drafted candidate, the final's adoption criteria, the episodes and Jane's calls. A demo exam has a
handful of cells, so "not promoted" and "not adopted" are the expected results: the gate is the production rule (a
one-sided 90 % lower bound above zero), not loosened for the demo.

## How the experiment worked

Hegemon teaching Jane. **Jane** is an agent that runs lab robots: a phi agent on Claude Opus 5.5
(effort `high`) with two skills, **realtime** (L2: next to Jev on the robot, handles what the fast
layer can't) and **crystallizer** (L3: after each shift it turns its own LLM decisions into code and
small checkers that run in L1 without an LLM). **Hegemon** is Jane's teacher: an Opus 5.5 agent
(effort `xhigh`) on top of the [`couplet-physical-ai/hegemon`](https://github.com/couplet-physical-ai/hegemon) core
loop. It builds simulated lab environments, tests changes to Jane's skills in parallel, and reserves
part of the exam for a final comparison. The design aims to keep Jane unaware of the simulation.
The report describes where isolation and measurement fell short.

This is the same teacher pattern, first used on an energy-plant agent, moved to a robot lab.

```mermaid
flowchart LR
  classDef default fill:#f7f7f7,stroke:#9a9a9a,color:#1f1f1f
  F["Operator: objective, bar, budget, GPU go"] --> H
  subgraph H["Hegemon (Opus 5.5 xhigh): hegemon core + pack/"]
    D["draft K Jane candidates"] --> G["gates: paired bootstrap, guard, promote"]
    E["exam: scenarios, variants, splits, scoring"]
  end
  VA[("Vault: sealed held-out")] -. "final only" .-> G
  H --> FL["fleet/: GPU lanes within quota"]
  FL --> S["Isaac Sim lab twin lanes, referee ground truth"]
  S <--> VE{{"Veil: map, scrub, lint, canary"}}
  VE <--> J["Jane (Opus 5.5 high): realtime L2 + crystallizer L3"]
  J --> L1["L1 library rK + Jev"]
  S -. "events" .-> C["console"]
```

## Read

- Docs: the mkdocs site under `docs/` (build it with the command below). Start with the
  [architecture](docs/architecture/index.md).
- Hard rules for every agent working here: [AGENTS.md](AGENTS.md).

## Layout

| path | what | initial state, not the final inventory |
|---|---|---|
| `docs/` | this site: architecture, concepts, infra, decisions | written |
| `jane/` | Jane's `AGENT.md` and two skills, written from the lab floor (no simulator words) | first drafts |
| `pack/` | the hegemon pack: domain skills for the student and instrument domains | domain stubs, no code yet |
| `veil/` | the forbidden vocabulary, its allow-list, and the Veil's design | vocabulary + lint live; proxy not built |
| `vault/` | sealed held-out: draw, seal, release on `final` | design only |
| `stage/` | scenario + variant compiler to arch-bench / `learning.eval` specs | design only |
| `fleet/` | quota-aware, tag-owned GPU fleet controller (`python -m fleet audit\|quota\|plan\|up\|status\|extend\|down\|idle-sweep`) | built, unit-tested in CI |
| `ADOPTION-RULE.md` | template; the pre-registered copy goes into each run dir | template |
| `scripts/veil-lint.sh` | CI check: nothing under `jane/` may use `veil/vocabulary.txt` | live in CI |

The hegemon core is used as is (`node ~/src/hegemon/core/cli.ts run --pack ./pack …`).
`couplet-physical-ai/jane-sim-lab` stays the home of Jane's L1 library, Jev and arch-bench.

## Checks

```bash
bash scripts/veil-lint.sh --self-test && bash scripts/veil-lint.sh     # the Veil lint, as CI runs it
python3 -m unittest discover -s fleet/tests -t .                        # the fleet controller tests, as CI runs them
pip install -r docs-requirements.txt && mkdocs build --strict           # the docs site
```

The source repository is public. The private archive, raw runs, reserved tasks and credentials
are not release materials. See the [release exclusions](docs/FINAL-PROJECT-REPORT.md#never-public).
