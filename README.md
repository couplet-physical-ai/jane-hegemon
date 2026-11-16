# jane-hegemon

Hegemon teaching Jane. **Jane** is an agent that runs lab robots: a phi agent on Claude Opus 5.5
(effort `high`) with two skills, **realtime** (L2: next to Jev on the robot, handles what the fast
layer can't) and **crystallizer** (L3: after each shift it turns its own LLM decisions into code and
small checkers that run in L1 without an LLM). **Hegemon** is Jane's teacher: an Opus 5.5 agent
(effort `xhigh`) on top of the [`Exowatt-Labs/hegemon`](https://github.com/Exowatt-Labs/hegemon) core
loop. It writes the world Jane works in, makes it messy the way real labs are, keeps a sealed held-out
exam nobody sees, climbs Jane's skills in parallel generations, keeps only clear wins, and fixes the
exam when it stops measuring the right thing. Jane never learns that it is in a simulation.

This is the Ender ↔ Hegemon pattern (site-EMS lineages 17–21) moved from a solar plant to a robot lab.

```mermaid
flowchart LR
  classDef default fill:#f7f7f7,stroke:#9a9a9a,color:#1f1f1f
  F["Felipe: objective, bar, budget, GPU go"] --> H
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

- Docs site: <https://jane-hegemon.docs.exowatt.com> (internal network). Start with the
  [architecture](docs/architecture/index.md).
- Hard rules for every agent working here: [AGENTS.md](AGENTS.md).

## Layout

| path | what | state |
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
`Exowatt-ExoDyne/physical-ai-lab` stays the home of Jane's L1 library, Jev and arch-bench.

## Checks

```bash
bash scripts/veil-lint.sh --self-test && bash scripts/veil-lint.sh     # the Veil lint, as CI runs it
python3 -m unittest discover -s fleet/tests -t .                        # the fleet controller tests, as CI runs them
uvx --index-url https://pypi.dev.exowatt.com/exowatt/stable/+simple/ \
  --with exowatt-mkdocs --from exowatt-mkdocs exowatt-mkdocs build --strict   # the docs site
```

Private repo. Nothing here is ever published outside Exowatt's internal infrastructure.
