# Repo layout

`Exowatt-Labs/jane-hegemon` (private). What exists today and what each directory will hold.

```
jane-hegemon/
  docs/                 this site (architecture, concepts, infra, decisions)
  pack/                 hegemon pack: pack.ts, evaluate.ts, dossier.ts, lint.ts, exam.json, promotion.json
    domains/            student: realtime-skill, crystallizer-skill, harness-config, crystallizer-recipe
                        instrument: scenarios, variants, veil, scoring, exam-calibration, promotion-policy, pipeline
  jane/                 the Jane phi harness: AGENT.md, skills/realtime/SKILL.md, skills/crystallizer/SKILL.md, config
  veil/                 the sanitizer proxy + vocabulary + canary
  vault/                split drawing, sealing, release-on-final
  stage/                scenario + variant compiler → arch-bench / learning.eval specs
  fleet/                GPU fleet controller (quota-aware, tag-owned)
  scripts/veil-lint.sh  CI: nothing under jane/ may use veil/vocabulary.txt
  scripts/lineages.py   the lineage driver (unit jane-lineages): end, final, freeze, start, forever (D35)
  ADOPTION-RULE.md      template; pre-registered copy goes in each run dir
```

| path | state |
|---|---|
| `README.md`, `AGENTS.md` | written: what this is, hard rules |
| `docs/`, `mkdocs.yml`, `docs-requirements.txt` | written; published to `jane-hegemon.docs.exowatt.com` |
| `jane/AGENT.md`, `jane/skills/{realtime,crystallizer}/SKILL.md` | first drafts, written in-world; the seed of lineage 1 |
| `pack/README.md`, `pack/domains/*/SKILL.md` | the pack contract and 11 domain stubs (artifact, levers, cheating rules); no code |
| `veil/vocabulary.txt`, `veil/allow.txt` | live, enforced in CI |
| `veil/README.md`, `vault/README.md`, `stage/README.md` | design only, no code |
| `fleet/` | the GPU fleet controller, `python -m fleet` (audit, quota, plan, up, status, extend, down, idle-sweep); tests in CI; live smoke 2026-11-16 |
| `ADOPTION-RULE.md` | template |
| `scripts/archive.sh`, `scripts/systemd/jh-archive*` | the permanent S3 archive of all run data and its user units: [Data archive](../operations/data-archive.md) |
| `.woodpecker/ci.yaml` | Roadrunner CI: Veil lint and fleet tests (PRs and main), strict docs build (PRs touching docs) |
| `.woodpecker/docs.yaml` | Roadrunner docs publish on main |
| `.github/workflows/deploy-docs.yml` | emergency manual docs publish via GitHub Actions |

The hegemon core is used as is (`node ~/src/hegemon/core/cli.ts run --pack ./pack …`).
`physical-ai-lab` stays the home of Jane's L1 library, Jev and arch-bench.

## Checks

```bash
bash scripts/veil-lint.sh --self-test && bash scripts/veil-lint.sh
uvx --index-url https://pypi.dev.exowatt.com/exowatt/stable/+simple/ \
  --with exowatt-mkdocs --from exowatt-mkdocs exowatt-mkdocs build --strict
```

CI and docs publish run on Roadrunner; check them with `gh rr status` / `gh rr watch` (not `gh run`).
