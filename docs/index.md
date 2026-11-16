# Jane ↔ Hegemon

**Jane** runs lab robots. It is a phi agent on Claude Opus 5.5 at effort `high` with two skills:
**realtime** (L2, next to Jev on the robot during a shift) and **crystallizer** (L3, after the shift it
turns its own LLM decisions into code and small judges that run in L1 without an LLM).

**Hegemon** is Jane's teacher: an Opus 5.5 agent at effort `xhigh` on top of the existing
`Exowatt-Labs/hegemon` loop. It writes the world Jane works in, makes it messy the way real labs are
messy, keeps a sealed held-out exam that no model ever sees, runs Jane's improvements in parallel
generations and keeps only the ones that clearly win, and fixes the exam (or the pipeline) when it
stops measuring the right thing.

**Jane never learns that it is in a simulation.** To Jane, every shift is a real shift in a real lab,
with real outcomes and real Feads work orders.

```mermaid
flowchart TB
  subgraph outer["Hegemon lineage (days)"]
    direction LR
    fr["freeze exam"] --> g0["gen 0: score the seed"] --> gn["gen n: dossier, draft K candidates, lint, screen"]
    gn --> gate["paired gate vs champion, guard, promote"] --> diag["exam diagnostics"]
    diag --> gn
    gate --> fin["final: one held-out touch"]
  end
  subgraph inner["Jane round (per candidate)"]
    direction LR
    day["day: shifts on TRAIN, L2 on"] --> night["night: crystallizer dreams, rK+1"] --> sc["score: DEV with L2 on and off, GUARD pass/fail"]
  end
  gn -- "each candidate" --> day
  sc -- "per-cell rows, llm_calls, latency" --> gate
```

## Where to start

| if you want | read |
|---|---|
| the whole design on one page | [Overview](architecture/index.md) |
| what Jane is made of | [Jane](concepts/jane.md) |
| what Hegemon may and may not do | [Hegemon](concepts/hegemon.md), [Who controls what](concepts/control.md) |
| how a lineage runs | [The two loops](concepts/loops.md), [Generations & parallelism](concepts/generations.md) |
| how the exam stays fair and sealed | [Splits & the Vault](concepts/splits-vault.md), [Exam diagnostics & repair](concepts/exam-repair.md) |
| how Jane stays unaware | [The Veil](concepts/veil.md) |
| what Hegemon learned on Ender | [Lessons carried from Ender](concepts/lessons.md) |
| the GPU boxes | [GPU fleet](infra/gpu-fleet.md) |
| why each choice was made | [Decisions log](decisions/index.md) |

## Status

Design: **draft v1** (Nov 16, 2026), Feads epic `robot-cdc` (follows `robot-94q`). The repo holds the
architecture, Jane's first skill drafts, the domain stubs and the Veil lint. No pack code, Vault, Veil
proxy, stage compiler or fleet controller exists yet; each page says what is built and what is not.

The sources behind every number on this site, with exact revisions, are in the
[source index](reference/sources.md).
