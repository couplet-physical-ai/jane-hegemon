# stage/: scenario + variant compiler

Design only; nothing is built. Design: [docs/concepts/scenarios.md](../docs/concepts/scenarios.md).

Compiles the scenario library (`scenarios/*.toml`, authored additively by Hegemon's `scenarios`
domain) × the interference profiles (`variants/*.toml`, regular and hard) into specs the existing
runners take: arch-bench (`learning/arch`, Collin's harness of record) and `learning.eval.batch`
with the Jane hook (`learning.novel.crystal:make_hook`), on the same referee.

- A scenario is data: task × scene seed × start state × event timeline, with at least one checkable
  expectation and a learnability proof.
- Each scenario compiles twice, regular and hard; the profile is applied identically to every arm.
- Chaos v1/v2 knobs are reused through the arch-bench seam; the missing knobs (L2 path faults,
  actuation transport, proprioception, depth, optics, session drift, appearance) are built first as
  world-side perturbations, never as limits in robot or sim models.
- Severity is set before the lineage, never tuned on results.
