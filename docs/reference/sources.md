# Source index

Every claim on this site traces to one of these sources at the revision listed. The four ingests were
written read-only on 2026-11-16 (nothing run, committed or started) and live on the devbox at
`/data/jane-hegemon/ingest/`; they are working notes, not part of this repo.

## Ingests

| ingest | what it covers | snapshot |
|---|---|---|
| `ender-hegemon.md` | the hegemon core and the Ender ↔ Hegemon loop: lineage mechanics, gates, exam integrity, Teacher Covenant (§4.5), exam repair (§4.7), unawareness (§5), observability (§7, events §7.5), lessons L17–L21 (§8) | 2026-11-16 |
| `jane-state.md` | Jane today: layers, L1 library API, Jev, the crystallizer by hand, E1 numbers, tasks, chaos v1/v2, missing knobs, seeds and pools, scoring, the leak list (§7), the deck | 2026-11-16 ~21:00Z |
| `aws-infra.md` | AWS GPU runbook: accounts, quotas, fleet, AMIs, recipes, autooff, cost, the controller sketch, gotchas | 2026-11-16 ~21:13Z |
| `switchyard.md` | build brief for the generations console from Switchyard | 2026-11-16 |

## Repositories

| repo | revision | used for |
|---|---|---|
| `Exowatt-Labs/hegemon` | `8888420ea12a6fd9ddc828710066c67ab30a881f` (main, 2026-11-15, #8) | the core (`core/*.ts`), `AGENTS.md`, `packs/ender`, `packs/dodo` (domain SKILL shapes, ADOPTION-RULE) |
| `Exowatt-EMS/site-ems-ui` | `b3a7677e050d7b339a48f034ff6dc9ee389e402d` (2026-11-14, #523) | original Hegemon: `hegemon/TEACHER-COVENANT.md`, `docs/exam-integrity.md`, `docs/lineage-{6..21}-launch-evidence.md`, `governed-changes/lineage-12-drafter-high.json`; Ender (`plant-agent/`) |
| `Exowatt-Labs/run-command-center` (Appogee) | `e54e59b74df31437e6d85a383acaa7215e7bde17` | dashboard feed schemas (`backend/src/app/schemas/evolution.py`) |
| `Exowatt-ExoDyne/physical-ai-lab` | `4272406389e5481be81668a448dfad5c34734136` (origin/main, 2026-11-16 20:58Z); `learning/novel/**` last touched `301bee8` | Jane: `learning/novel/` (`crystal.py`, `library/r1.py`, `mine.py`, `judges.py`, `score.py`, `plans.py`, `agents/L3_BRIEF.md`, `PREREG_E1.md`, `results/`), Jev (`learning/vla/jev/supervisor.py`, `mainline_*.py`, `WITHHELD_*.md`), referee (`learning/eval/referee.py`, `episode.py`), chaos (`learning/chaos/`, `v2/`), arch-bench (`learning/arch/`) |
| `Exowatt-Labs/showcase` | `d08ea64631cd29069bdcbc68e098d6b0b84bd352` | the Jane deck (`jane.html`, Rooster → Jane rename) |
| `couplet-physical-ai/switchyard` | `4b31de991f95bd267f0648a8a14dcf02ffcbef09` (2026-11-14) | console patterns (via `switchyard.md`) |
| `Exowatt-Labs/switchyard-deploy` | `d7b704a20740b2aacb3c39f511270b309c0b6aa2` | the Roadrunner `deploy-docs` pattern for upstream docs |

Key frozen references inside physical-ai-lab: bake-off bench tree `a53b124`; Scripted + Jev config
`f1e618a`; chaos v1 frozen `1f04642`; chaos v2 code hash `97512c5e54084c22`, re-frozen at A18 `f4ed199`
(params sha `cef6229e3c37459c`); arch-bench merged in `3589a6f` / `6461bdd`; Jane rename `c199394`,
`665bdd8`.

## How this site was built

| piece | source |
|---|---|
| `docs/architecture/index.md` | the lead's architecture, draft v1 (Nov 16, 2026), Feads epic `robot-cdc`; content and decisions unchanged |
| concept pages | split from the architecture and expanded with the ingests above; quotes are verbatim from the source named next to them |
| docs build | `exowatt-mkdocs` via `INHERIT` (`docs-requirements.txt`), published by Roadrunner `.woodpecker/docs.yaml` (`ci-dagger v0.10.1 deploy-docs`, org secret `docs_deploy_key`), same pattern as `Exowatt-ExoDyne/openyam-bench` |
| docs conventions | `org-management.docs.exowatt.com/reference/docs-conventions` |

## Feads

| id | what |
|---|---|
| `robot-cdc` | Hegemon ↔ Jane architecture epic |
| `robot-94q` | the epic it follows |
| `robot-8fg` | this repo and its docs site |
| `robot-8sr` | the GPU fleet runbook |
| `robot-wlj` | the generations console |
| `emu-xd6` | the hegemon dodo pack owner thread; the gate-vs-final statistic inconsistency is open there |
| `emu-6ab` | lineage 21 learnings |
| `robot-8ew` (`robot-xab` r1, `robot-y7z` r2) | Hegemon dodo rounds on robots |
| `robot-jy7` | Jane proof |
| `robot-eoo` | arch-bench epic |
