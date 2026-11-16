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
  classDef default fill:#f7f7f7,stroke:#9a9a9a,color:#1f1f1f
  classDef held fill:#ffffff,stroke:#9a9a9a,stroke-dasharray:4 3,color:#1f1f1f
  F["Felipe: objective, bar, budget, GPU go"]
  subgraph outer["Hegemon lineage (days), Opus 5.5 xhigh"]
    direction TB
    D["gen n: dossier, draft K candidates, lint, screen"]
    G["paired gate vs champion, guard, promote"]
    X["exam diagnostics; repairs between lineages"]
    D ~~~ G --> X
  end
  subgraph inner["Jane round, per candidate, Opus 5.5 high"]
    direction TB
    Day["day: shifts on train, L2 on"] --> N["night: crystallizer writes rK+1, rehearses"] --> S["score: dev with L2 on and off, then guard"]
  end
  V["Vault: sealed held-out"]:::held
  F --> D
  D -- "each candidate" --> Day
  S -- "per-cell rows" --> G
  X -- "next generation" --> D
  V -. "final only" .-> G
  style outer fill:#ffffff,stroke:#cfcfcf
  style inner fill:#ffffff,stroke:#cfcfcf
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
architecture, Jane's first skill drafts, the domain stubs, the Veil lint and the GPU fleet controller
(`fleet/`, smoke-tested on one box). No pack code, Vault, Veil proxy or stage compiler exists yet; each page
says what is built and what is not.

The sources behind every number on this site, with exact revisions, are in the
[source index](reference/sources.md).
