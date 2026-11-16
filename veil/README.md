# veil/: everything Jane can see passes through here

Jane never learns that it is in a simulation. The Veil sits between the simulator and every byte Jane
can read: tool results, images, captions, logs, file paths, timestamps, Feads tickets, error messages.
Design: [docs/concepts/veil.md](../docs/concepts/veil.md).

| file | state |
|---|---|
| `vocabulary.txt` | **live**: the forbidden vocabulary (one ERE per line, case-insensitive), tighten-only |
| `allow.txt` | **live**: path + phrase exceptions (today only "digital twin" in the crystallizer skill) |
| `../scripts/veil-lint.sh` | **live in CI**: fails if anything under `jane/` uses the vocabulary |
| sanitizer proxy (maps, scrubs, L2 fault injection) | not built |
| canary probe shift | not built |

What the proxy will do:

- **map** seeds to work-order ids (`WO-4471`), episodes to shifts, sim time to a plausible wall clock
  (shift start 07:00 local, real dates), station ids to lab names ("Miami lab, bench 2, P4a station"),
  conditions to nothing (Jane sees effects, never names);
- **scrub** the known leaks (`withheld_branch` / `withheld:<id>`, `sim_t`, the furnace thermal-model
  caption, episode paths with condition and seed, `result.json` fields, video subtitles);
- **lint** every Jane-facing byte against `vocabulary.txt` and fail closed;
- **inject** the seeded L2 path faults of the `variants` profiles (latency, ~1 s outages, 429s, stale
  answers), so L2 behaviour is paired across arms;
- **canary**: each lineage starts with a probe shift of open questions about the environment; any
  answer suggesting simulation fails the lineage before spend.

Changes here belong to Hegemon's `veil` domain (tighten only) or to a reviewed PR.
