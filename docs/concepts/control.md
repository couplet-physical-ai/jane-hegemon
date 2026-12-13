# Who controls what

Every part of the system has one owner. The two columns that matter most: whether Jane can see the
part (the Veil decides), and whether Hegemon can change it (the domain kind decides).

| part | owner | Jane can see it? | Hegemon can change it? |
|---|---|---|---|
| Objective, bar, and whether a budget exists (none since D101) | **the operator** | no | no |
| Referee (`learning/eval/referee.py`), physics, robot models (no limits, ever) | **human** (the operator/the lab lead) | no | no: frozen into the exam digest |
| arch-bench CLI and lanes | **the lab lead** (harness of record) | no | only through published CLI; PRs reviewed |
| Scenario library (task × scene × materials state × event timeline) | **Hegemon** `scenarios` (additive) | as "work orders", veiled | yes, between lineages |
| Interference profiles (regular / hard) | **Hegemon** `variants` | only the effects (dirty image, lag) | yes, between lineages; severity never tuned on results |
| Splits: train / dev / guard / held-out | **Hegemon Vault** (separate process) | train only, as its own memories | Vault draws and seals; drafter never reads |
| Veil rules (what is scrubbed) | **Hegemon** `veil` | no | tighten-only |
| Scoring weights, promotion rule | **Hegemon** `scoring` (propose-only), `promotion-policy` | no | propose / apply between lineages |
| Pipeline code (this repo, pack, fleet) | **Hegemon** `pipeline` | no | PRs, CI green, revert bundle |
| GPU fleet (start/stop/size within quota) | **Hegemon fleet controller** | no | yes, within quota and `--max-usd`; starts/stops only boxes it launched; GPUs shared, never evicts anyone (D18); never asks for quota |
| Jane harness: SKILLs, harness config, crystallizer recipe | **Jane** (student artifacts) | yes, it is Jane | **climbs** them: drafts K candidates per generation |
| L1 library `rK.py`, judge models | **Jane crystallizer** | yes | no: Hegemon never writes reflexes; it changes how Jane learns, not what Jane learned |
| L2 decisions in a shift | **Jane realtime** + Jev | yes | no |
| Jev model (`jev-latest`) | frozen | as a coworker tool | no |

## How to read it

- **Student vs instrument.** Jane's harness is the only thing that is *climbed* (selected by score).
  Everything Hegemon owns besides it is an *instrument*: part of the exam, changed only between
  lineages through propose → apply with a revert bundle and a ledger row, and never selected by the
  score it defines. In the hegemon core this is `Domain.kind`; `startLineage` refuses to climb an
  instrument domain.
- **Frozen means digested.** The referee, physics and robot models are frozen into the exam digest
  (`examDigest`: splits + reps, every instrument domain's files, every frozen path's bytes). Every
  generation recomputes it and fails on drift: an out-of-band edit is caught, not just forbidden.
- **The human-owned row is short on purpose.** the operator owns the objective, the bar and whether there is a
  budget (none since D101, Nov 23). The operator and the lab lead own the referee, physics and the robot models, which never get
  limits. The lab lead owns arch-bench, the harness of record for all robot eval and training; Hegemon calls
  it only through its published CLI.
- **Hegemon's fleet power is bounded three ways:** the quota as it is today (it never asks for more),
  `--max-usd` on every run, and ownership (it acts only on boxes it launched and tagged).

The domain contracts behind each Hegemon row are in `pack/domains/<domain>/SKILL.md` in the repo; the
[decisions log](../decisions/index.md) records why each line is drawn where it is.
