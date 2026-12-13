# Neural Net Factory registry (FACTORY v1)

Canonical machine-readable registry: `REGISTRY.json` (schema `factory-registry/2`, `registry.schema.json`). One row per net; every net has its own model card under `cards/nets/`. Built 2026-12-03T12:30Z by `tools/build_nets.py` from the audited factory registry (`tools/build_registry.py`). Every cited file with its sha256: [SOURCES.md](SOURCES.md). Pipeline: [PIPELINE.md](PIPELINE.md). Release numbers: [FACT-SHEET.md](FACT-SHEET.md).

**36 entries over 7 skills: 32 learned nets and 4 compiled lab-arm reflexes (reference / baseline rows, kept apart so comparisons stay apples-to-apples). 21 entries are debug-only stand-in nets.** Learned nets with a PhysX 960 Hz card: 1 (`mlp-bc-oracle-s0-a5`, preliminary — below compiled `rust:trap@0.4` overall).

## Evidence classes (never mixed in one sentence, caption or chart)

| class | what it is | may be called the lab arm? |
|---|---|---|
| `LAB_ARM_PHYSX_960HZ` | the lab's 6-joint arm in the lab server's PhysX world at 960 Hz, lab-l13 @ 9ddb6bf, T1350. The reported / filmed truth | yes |
| `LAB_ARM_MUJOCO` | the lab arm's model in MuJoCo (the second engine) | only as "lab arm model in MuJoCo"; never as PhysX |
| `STANDIN_3AXIS_STAGE` | STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling | **no** |

The previous registry spelled the first class `LAB_ARM_PHYSX_960`; `evidence_class_legacy` in REGISTRY.json maps it.

## Picking a net (Jane / tools)

```
python3 -m nets.select --skill r1-arm-stop --engine physx-960          # production: eligible, never debug-only
python3 -m nets.select --skill r6a-standin-wall-rally --all --allow-debug --json   # stand-in, debug use only
python3 -m nets.train_skill --list-skills
```

`nets.select` refuses every `debug_only: true` net unless `--allow-debug` is passed, and by default returns only `production_selectable` entries (eligible and not debug-only). Eligible is not deployed: `in_jane_library` is false for every entry.

## A. Compiled lab-arm reflexes (reference / baseline rows)

Hand-written compiled Rust, ABI v1, no learned weights. `rust:oracle@1` is privileged (reference only); FR-dyn is the frozen gate baseline; `rust:trap@0.4` and `rust:cupcatch@0.5` are the eligible compiled skills. Cup-catch scores are lob success rates out of 1 (MuJoCo test bed), not T1350 run scores.

| reflex (card) | skill | evidence class | role / claim status | nominal / 0 ms / 20 ms | audit / frames / clean re-run | object sha256 |
|---|---|---|---|---|---|---|
| [`rust-oracle-1`](cards/nets/rust-oracle-1.md) | `r1-arm-stop` | `LAB_ARM_PHYSX_960HZ` | `reference_only`, reference-only | 0.7812 / 0.65 / 0.6937 | pass / not on disk / not on disk | `5870984cbd27cd62…` |
| [`fr-dyn-r1`](cards/nets/fr-dyn-r1.md) | `r1-arm-stop` | `LAB_ARM_PHYSX_960HZ` | `frozen_reference`, accepted | 0.4062 / 0.3688 / 0.425 | pass / pass / not on disk | `852455026ba04752…` |
| [`rust-trap-0.4`](cards/nets/rust-trap-0.4.md) | `r1-arm-stop` | `LAB_ARM_PHYSX_960HZ` | `verified_physx`, accepted | 0.5625 / 0.3187 / 0.5813 | pass / pass / pass | `852455026ba04752…` |
| [`rust-cupcatch-0.5`](cards/nets/rust-cupcatch-0.5.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | `verified_mujoco_only`, accepted | 0.75 / 0.79 / 0.71 | pass / pass / pass | `d9661bba643c7d5b…` |

## B. Learned nets, lab arm in PhysX 960 Hz

First learned net carded, contact-audited, bit-exact reproduced, and filmed on the real lab arm in PhysX 960 Hz (`lab-l13` `9ddb6bf`, T1350). **Honest note:** it scores below compiled `rust:trap@0.4` overall (`0.3688` worse-of-two headline / `0.3833` clean vs `0.4875`), and is not production-eligible (`carded_physx_below_reference`). Handoff test vs `rust:trap@0.4`: [HANDOFF-TEST-A5.md](HANDOFF-TEST-A5.md). HD plates + primary real activations: rendered for internal film production (plate manifest not released).

| net (card) | skill | evidence class | claim status | params | nominal / 0 ms / 20 ms (overall) | audit / frames / clean re-run | weights sha256 |
|---|---|---|---|---:|---|---|---|
| [`mlp-bc-oracle-s0-a5`](cards/nets/mlp-bc-oracle-s0-a5.md) | `r1-arm-stop` | `LAB_ARM_PHYSX_960HZ` | preliminary (`carded_physx_below_reference`) | 287,762 | 0.3187 / 0.4375 / 0.3500 (**0.3688** worse-of-two; 0.3833 clean) | pass / pass / pass | `e1f209e5043bb3fa…` |

## C. Learned nets, lab arm model in MuJoCo (not PhysX)

| net (card) | skill | evidence class | claim status | params | 0 ms / 20 ms | teacher 0 / 20 ms | audit / frames / clean re-run | weights sha256 |
|---|---|---|---|---:|---|---|---|---|
| [`r1l13-s0`](cards/nets/r1l13-s0.md) | `r1-arm-stop` | `LAB_ARM_MUJOCO` | awaiting-physx | 101,378 | 0.5677 / 0.5703 | 0.5859 / 0.5833 | pass / pass / pass | `ae46f63438c12993…` |
| [`r1l13-s1`](cards/nets/r1l13-s1.md) | `r1-arm-stop` | `LAB_ARM_MUJOCO` | awaiting-physx | 101,378 | 0.487 / 0.5 | 0.5729 / 0.5703 | pass / pass / pass | `8693bf1725dfdddc…` |
| [`r1l13-s2`](cards/nets/r1l13-s2.md) | `r1-arm-stop` | `LAB_ARM_MUJOCO` | awaiting-physx | 101,378 | 0.5156 / 0.5703 | 0.5547 / 0.5964 | pass / pass / pass | `61519ff1eb322a98…` |
| [`r2arm2-catch-s0`](cards/nets/r2arm2-catch-s0.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.2328 / 0.2344 | 0.1594 / 0.1781 | pass / pass / not on disk | `31555c869c2cf9c5…` |
| [`r2arm-catch-s1`](cards/nets/r2arm-catch-s1.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.2984 / 0.2562 | 0.175 / 0.1766 | pass / not on disk / not on disk | `9f9722983b197880…` |
| [`r2arm-catch-s2`](cards/nets/r2arm-catch-s2.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.3016 / 0.2672 | 0.1891 / 0.1516 | pass / not on disk / not on disk | `926b087cfd36aa8c…` |
| [`r2a17-s0`](cards/nets/r2a17-s0.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.2344 / 0.2266 | 0.2018 / 0.1628 | not on disk / not on disk / not on disk | `c9f33f502f9d6820…` |
| [`r2a17-s1`](cards/nets/r2a17-s1.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.2891 / 0.2591 | 0.1914 / 0.1875 | pass / pass / partial | `1c79b0a80ff4246a…` |
| [`r2a17-s2`](cards/nets/r2a17-s2.md) | `r2-arm-cup-catch` | `LAB_ARM_MUJOCO` | preliminary | 101,891 | 0.2279 / 0.2409 | 0.1836 / 0.1576 | not on disk / not on disk / not on disk | `096bd835a50a338e…` |
| [`r6a-arm-wall-rally`](cards/nets/r6a-arm-wall-rally.md) | `r6a-arm-wall-rally` | `LAB_ARM_MUJOCO` | awaiting-physx (`M3 NOT MET`) | 71,176 | 0.1406 / 0.0000 (arm-safe+ang; 0/64 w/ H1 creep) | 0.8516 / 0.7734 (0/128 w/ H1 creep) | pass / pass / pass (6/6) | `4c7411bf90b7180d…` |

## D. Learned nets, stand-in 3-axis stage (STANDIN_3AXIS_STAGE — INTERNAL DEBUG ONLY, RETIRED AS REPORTED/FILMED SURFACE per Dec 3 ruling)

| net (card) | skill | evidence class | claim status | params | 0 ms / 20 ms | teacher 0 / 20 ms | audit / frames / clean re-run | weights sha256 |
|---|---|---|---|---:|---|---|---|---|
| [`r2cpu-catch-s0`](cards/nets/r2cpu-catch-s0.md) | `r2-standin-cup-catch` | `STANDIN_3AXIS_STAGE` | debug-only | 101,891 | 0.8469 / 0.825 | 0.6375 / 0.6516 | pass (stand-in) / pass (stand-in) / pass | `7f22ccf643768a7a…` |
| [`r2cpu-catch-s1`](cards/nets/r2cpu-catch-s1.md) | `r2-standin-cup-catch` | `STANDIN_3AXIS_STAGE` | debug-only | 101,891 | 0.7812 / 0.7562 | 0.6344 / 0.6547 | pass (stand-in) / not on disk / not on disk | `2324ed2f9be93dda…` |
| [`r2cpu-catch-s2`](cards/nets/r2cpu-catch-s2.md) | `r2-standin-cup-catch` | `STANDIN_3AXIS_STAGE` | debug-only | 101,891 | 0.6469 / 0.6445 | 0.6844 / 0.6523 | pass (stand-in) / not on disk / not on disk | `7334c486aabfe0c9…` |
| [`paddle2-slow-s0`](cards/nets/paddle2-slow-s0.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 86,277 | 0.9656 / 0.9555 | 0.9828 / 0.9832 | pass (stand-in) / pass (stand-in) / not on disk | `b653b9ed809d8a71…` |
| [`paddle2-slow-s1`](cards/nets/paddle2-slow-s1.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 86,277 | 0.9766 / 0.9742 | 0.9863 / 0.9824 | pass (stand-in) / pass (stand-in) / not on disk | `0e6985b2f857047d…` |
| [`paddle2-slow-s2`](cards/nets/paddle2-slow-s2.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 86,277 | 0.9742 / 0.9809 | 0.9836 / 0.9828 | pass (stand-in) / pass (stand-in) / partial | `dd2ee894494a5346…` |
| [`midv3-s0`](cards/nets/midv3-s0.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.8512 / 0.8004 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `274566d0b130608b…` |
| [`midv3-s1`](cards/nets/midv3-s1.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.9105 / 0.8867 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `46411731ff72df76…` |
| [`midv3-s2`](cards/nets/midv3-s2.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.973 / 0.9535 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `71a6db3049c98bbe…` |
| [`fastv3-s0`](cards/nets/fastv3-s0.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.7668 / 0.7738 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `d9a3dbad9ca5bc30…` |
| [`fastv3-s1`](cards/nets/fastv3-s1.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.8309 / 0.7906 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `1d889fc7aeba084a…` |
| [`fastv3-s2`](cards/nets/fastv3-s2.md) | `r4-standin-paddle-target` | `STANDIN_3AXIS_STAGE` | debug-only | 106,501 | 0.8781 / 0.8195 | n/a / n/a | pass (stand-in) / pass (stand-in) / pass | `3c4ab742e6bef26f…` |
| [`keepup-s0`](cards/nets/keepup-s0.md) | `r5-standin-keepup` | `STANDIN_3AXIS_STAGE` | debug-only | 93,445 | 1 / 1 | 1 / 1 | pass (stand-in) / pass (stand-in) / pass | `740da8f5a7e1b1c4…` |
| [`keepup-s1`](cards/nets/keepup-s1.md) | `r5-standin-keepup` | `STANDIN_3AXIS_STAGE` | debug-only | 93,445 | 1 / 1 | 1 / 1 | pass (stand-in) / pass (stand-in) / pass | `a2925d1429764f7d…` |
| [`keepup-s2`](cards/nets/keepup-s2.md) | `r5-standin-keepup` | `STANDIN_3AXIS_STAGE` | debug-only | 93,445 | 0.9912 / 0.9929 | 1 / 1 | pass (stand-in) / pass (stand-in) / pass | `e355d4b5650d183d…` |
| [`wallta-s0`](cards/nets/wallta-s0.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 103,941 | 0.948 / 0.8371 | 0.8408 / 0.7953 | pass (stand-in) / pass (stand-in) / pass | `679ff83a9b7a54ff…` |
| [`wallta-s1`](cards/nets/wallta-s1.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 103,941 | 0.9166 / 0.8573 | 0.8558 / 0.7798 | pass (stand-in) / not on disk / pass | `435b3e7465811e4e…` |
| [`wallta-s2`](cards/nets/wallta-s2.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 103,941 | 0.9288 / 0.8149 | 0.8844 / 0.7674 | pass (stand-in) / not on disk / pass | `dafffc83b641acf7…` |
| [`wallbadw-s0`](cards/nets/wallbadw-s0.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 105,221 | 0.7799 / 0.6593 | 0.7228 / 0.6416 | pass (stand-in) / pass (stand-in) / pass | `be5467146e1fd6eb…` |
| [`wallbadw-s1`](cards/nets/wallbadw-s1.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 105,221 | 0.7192 / 0.6068 | 0.7453 / 0.6832 | pass (stand-in) / pass (stand-in) / pass | `4cef1f200274dacd…` |
| [`wallbadw-s2`](cards/nets/wallbadw-s2.md) | `r6a-standin-wall-rally` | `STANDIN_3AXIS_STAGE` | debug-only | 105,221 | 0.7838 / 0.7379 | 0.7535 / 0.6753 | pass (stand-in) / pass (stand-in) / pass | `1eb9dd94d663faa0…` |

## E. Skill overviews

- [cards/r1-arm-stop-learned.md](cards/r1-arm-stop-learned.md) (`r1-arm-stop`): [`mlp-bc-oracle-s0-a5`](cards/nets/mlp-bc-oracle-s0-a5.md) (PhysX 960 Hz), [`r1l13-s0`](cards/nets/r1l13-s0.md), [`r1l13-s1`](cards/nets/r1l13-s1.md), [`r1l13-s2`](cards/nets/r1l13-s2.md) (MuJoCo)
- [cards/r1-arm-stop-physx-reflexes.md](cards/r1-arm-stop-physx-reflexes.md) (`r1-arm-stop`): [`rust-oracle-1`](cards/nets/rust-oracle-1.md), [`fr-dyn-r1`](cards/nets/fr-dyn-r1.md), [`rust-trap-0.4`](cards/nets/rust-trap-0.4.md)
- [cards/r2-arm-cup-catch.md](cards/r2-arm-cup-catch.md) (`r2-arm-cup-catch`): [`rust-cupcatch-0.5`](cards/nets/rust-cupcatch-0.5.md), [`r2arm2-catch-s0`](cards/nets/r2arm2-catch-s0.md), [`r2arm-catch-s1`](cards/nets/r2arm-catch-s1.md), [`r2arm-catch-s2`](cards/nets/r2arm-catch-s2.md), [`r2a17-s0`](cards/nets/r2a17-s0.md), [`r2a17-s1`](cards/nets/r2a17-s1.md), [`r2a17-s2`](cards/nets/r2a17-s2.md)
- [cards/r2-standin-cup-catch.md](cards/r2-standin-cup-catch.md) (`r2-standin-cup-catch`): [`r2cpu-catch-s0`](cards/nets/r2cpu-catch-s0.md), [`r2cpu-catch-s1`](cards/nets/r2cpu-catch-s1.md), [`r2cpu-catch-s2`](cards/nets/r2cpu-catch-s2.md)
- [cards/r4-paddle-target-standin.md](cards/r4-paddle-target-standin.md) (`r4-standin-paddle-target`): [`paddle2-slow-s0`](cards/nets/paddle2-slow-s0.md), [`paddle2-slow-s1`](cards/nets/paddle2-slow-s1.md), [`paddle2-slow-s2`](cards/nets/paddle2-slow-s2.md), [`midv3-s0`](cards/nets/midv3-s0.md), [`midv3-s1`](cards/nets/midv3-s1.md), [`midv3-s2`](cards/nets/midv3-s2.md), [`fastv3-s0`](cards/nets/fastv3-s0.md), [`fastv3-s1`](cards/nets/fastv3-s1.md), [`fastv3-s2`](cards/nets/fastv3-s2.md)
- [cards/r5-keepup-standin.md](cards/r5-keepup-standin.md) (`r5-standin-keepup`): [`keepup-s0`](cards/nets/keepup-s0.md), [`keepup-s1`](cards/nets/keepup-s1.md), [`keepup-s2`](cards/nets/keepup-s2.md)
- [cards/r6a-arm-wall-rally.md](cards/r6a-arm-wall-rally.md) (`r6a-arm-wall-rally`, lab arm model in MuJoCo, slow pace — real table-tennis pace needs hardware changes): [`r6a-arm-wall-rally`](cards/nets/r6a-arm-wall-rally.md)
- [cards/r6a-wall-rally-standin.md](cards/r6a-wall-rally-standin.md) (`r6a-standin-wall-rally`): [`wallta-s0`](cards/nets/wallta-s0.md), [`wallta-s1`](cards/nets/wallta-s1.md), [`wallta-s2`](cards/nets/wallta-s2.md), [`wallbadw-s0`](cards/nets/wallbadw-s0.md), [`wallbadw-s1`](cards/nets/wallbadw-s1.md), [`wallbadw-s2`](cards/nets/wallbadw-s2.md)

## F. Every other checkpoint on disk (not carded, not selectable)

250 further `.pt` files in 202 run dirs under `dyn/ckpt` and `dyn/train/runs`: smoke tests, VOID / superseded cards, intermediate warm starts and byte copies. They are listed with sha256 and a reason in `REGISTRY.json` → `uncarded_inventory`. None of them may be quoted as a result; carding one means running the full PIPELINE.md loop and registering it.

| reason | files |
|---|---:|
| trained but not carded in the factory registry (superseded, intermediate or tier not carded); see training-loop.md | 176 |
| byte copy of a registered net | 33 |
| smoke / speed / numerics test run; never a skill | 15 |
| VOID | 13 |
| superseded | 6 |
| DAgger warm start inside a registered net's run dir (the carded file is the other one) | 4 |
| NOT REPORTABLE | 3 |

## G. Rebuild

```
cd /data/jane-hegemon && OPENBLAS_NUM_THREADS=1 timeout 900 scratch/jh-l13-dyn/train/venv/bin/python factory/tools/build_registry.py
cd <repo> && timeout 600 python3 docs/reference/factory/tools/build_nets.py && PYTHONPATH=. timeout 60 python3 -m unittest discover -s nets/tests
```
