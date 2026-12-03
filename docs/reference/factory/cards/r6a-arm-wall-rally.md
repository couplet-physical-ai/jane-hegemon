# Model card: R6a slow-pace wall rally with held paddle on the lab arm (MuJoCo)

**Evidence class: `LAB_ARM_MUJOCO` — lab arm model in MuJoCo (2 kHz CPU, second engine). NOT PhysX 960 Hz.** Never caption any number or plate here as PhysX 960 Hz.

> **Pace statement.** Slow-pace wall rallying (`3.7-4.8 m/s` incoming ball, wall at `1.50 m`) fits the real OpenYAM v2 arm (`TCP accel 2-6 m/s^2`, speed `1.3-2.4 m/s`, level reach `0.485 m`). **Real table-tennis pace (`8-15 m/s`) needs hardware changes**: the arm is `2-7x` short in gross acceleration and `1.3-1.7x` short in speed.

<!-- nets:per-net-cards begin (arm-rally splice) -->
## Per-net model cards

Each net on this skill has its own card (architecture, exact train command, weights sha256, judge numbers, audit / frames / clean re-run status, handoff metadata):

- [`r6a-arm-wall-rally`](nets/r6a-arm-wall-rally.md): `LAB_ARM_MUJOCO`, awaiting-physx (`M3 NOT MET` — far below oracle, collapses at 20 ms, H1 grip fails `<= 2 mm` linear creep check on all 20-return rallies)

Registry: [REGISTRY.md](../REGISTRY.md) · pipeline: [PIPELINE.md](../PIPELINE.md) · full report: [ARM-WALL-RALLY-REPORT.md](../ARM-WALL-RALLY-REPORT.md) · plates: [PLATES-WALL-RALLY-MANIFEST.md](../PLATES-WALL-RALLY-MANIFEST.md)
<!-- nets:per-net-cards end -->

## Summary (strict overseer rules, no spin)

- **Privileged oracle (`oracle@m2`, 128 eps x 2 latencies, 6/6 bit-exact repro):** arm-safe + angular slip `<= 2 deg` **109/128 (85.2 %)** at 0 ms, **99/128 (77.3 %)** at 20 ms (`19` / `27` hard-rule fails: range + torque + strike/self); with the **H1 linear handle-creep check (`<= 2 mm`) counted**, strict all-rules **0/128** at both latencies (p50 `11.17 mm` / `12.69 mm` over 20 returns; grows at 4 kHz / 8 kHz to `17.5 / 20.9 mm`, proving real H1 unpinned grip physics). Fix path: **H2 flange mount**.
- **Learned MLP (`mlp-hit@m3-task`, 71,176 params, 3 seeds x 64 eps, 6/6 bit-exact repro):** **NOT MET**. Pre-fix `s0`: `62/64` torque fails at 0 ms (`2/64` safe at 0 ms, `1/64` at 20 ms, `0/64` with `>= 3` returns). Best seed `s1`: `10/64` arm-safe + angular at 0 ms (`9` clean 20-return rallies, credit `0.1406`), `0/64` at 20 ms. `s2`: `1/64` / `1/64`. Strict all-rules credit with H1 creep counted is `0` everywhere. Controls-layer re-plan fixes were tried on dev seeds `993000-993009` and rejected.
- **PhysX parity:** turnkey kit staged in `/data/jane-hegemon/scratch/jh-l13-arm-rally/physx_kit/`; not yet run on `set-1`.
