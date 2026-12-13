# Lineage 14: no promotion, final incomplete

**Not adopted.** The only tested change missed the promotion threshold. The two final arms therefore ran the same baseline. One known cell was invalid on both sides: **275 of 276 paired cells were valid**. There is no reportable held-out score, part average, difference, spread or lower bound. This is not a score of zero. Nothing was adopted, and there is no next lineage.

The final began Dec 11, 2026 at 21:12:08 UTC. The core wrote `final.json` Dec 13 at 05:36:54 and the driver wrote `ended.json` at 05:37:23. One final start, zero final restarts. The [registered rule](ADOPTION-RULE.md) was recorded Dec 8 at 15:58:37, before the first generation. Paths beginning with `R/` below denote the private `runs/lineage-14/` evidence, not files to publish.

## Why there is no number

| Paired static cells | Valid | Required |
|---|---:|---:|
| Known | 47 | 48 |
| First encounter | 228 | 228 |
| Both parts | **275** | **276** |

Each arm assigned 14 night libraries to each of 276 cells, or 3,864 cell-nights per arm. Counting only the released event records gives 7,745 events for 7,728 distinct slots. Seventeen lost launches were requeued and all 17 recovered. The other 28 invalid events belong to **one cell on every night on both arms**. All 28 reported the physics blow-up code. This is a failure of the measurement, not 28 scored task failures or 28 different missing cells.

Despite its `apparatus:` prefix, the code is terminal in `stage/lanes.py` (`final_invalid`) and **ambiguous** under `stage/staticcomplete.py` (`atom_class`): motion can also cause it. The result does not identify the cause. There were no conflicting, duplicate, malformed or unexpected extra rows. Loss by class: ambiguous 1, apparatus 0, learner 0. The frozen extra completion step was on, restricted to missing or explicitly eligible apparatus rows. Neither arm had an eligible row: **0 completion launches, 0 scored retries, 0 recovered, 0 still invalid among retries, 0.0 seconds**, no retry families. These counts exclude ordinary lane requeues. The original invalid cell remains invalid. See `R/final.json` (`finalIncomplete`, `heldoutIncomplete`), `R/ended.json` (`sealed_completion`, `sealed_feed_released`), the released portion of `R/events.jsonl`, and `stage/sealedcomplete.py`.

The strict paired rule suppressed both parts, even the complete one. No imputation, complete-case average, substitute layout, redraw or second final. The frozen baseline and champion had the same 14 library assignments. Even a complete comparison would have measured repeatability, not improvement.

## What was tested

The planned dynamics tasks failed the communication check before admission. A successful export-path test in the physics engine established that a student routine could run, not that it could solve these tasks. Fallback B retained static conditions, fresh development and guard layouts, and the prior static held-out set by reference. No dynamics result. The two development tasks in the first-encounter category were repeats, not new tasks.

L14 used D44 alone: equal weights for known and first-encounter performance, with part-specific checks. L13's additional static gate was dropped prospectively with the dynamics block. On development it was weaker than the existing positive-bound requirement, and on guard it duplicated the same check. Its held-out lower-bound test was an additional constraint. **L14 held-out objective lower bound: unavailable. Retired L13 threshold: greater than −0.0447**, for context only. This is not a pass of that test.

| Development evidence | Nights | New libraries shipped | Objective |
|---|---:|---:|---:|
| Original baseline | 14 | 12 | 0.958143364 |
| Same-generation repeat of that baseline | 14 | Reused | 0.958206687 |
| Negative control `9df0` | 2 | 2 | 0.959663121 |
| Skill change `f58e` | 14 | 12 | 0.958333333 |

These are development measurements only. Each has 602 unique rows, 554 known and 48 repeated. The objective averages repetitions within scenario, then scenarios within part, then parts equally. The negative control could not win. `33ee` was deferred, not tested. Against the D122 comparison (14 repeat nights plus 2 control nights), the skill change was **−0.000055408**, with a one-sided lower bound of **−0.010851508**. The bound had to exceed zero. Dropping the two baseline nights affected by setup refusals as a sensitivity check gives a point change of −0.000506586, not a revised official estimate. The baseline stayed champion at Dec 11 20:53:58 UTC.

`R/evals/{g0-dev,g1-champ-repeat,g1-g1-9df0f27eba88b39c-dev,g1-g1-f58e42bbb82ba920-dev}.json`, `R/gens/gen-1/{queue,record,night-gate}.json`, `pack/nightgate.ts`. The auxiliary `pairing.json` snapshot predates the verdict and never marked itself complete. The extra guard repeat was cut after three cached rows across 14 arms; there is no estimate from it. The actual terminal guard evaluation had 376 valid rows, 5,264 episodes, no invalid episodes.

## Limits on the comparison

- **Unequal opportunities.** A stale scanner permission rejected baseline nights 0 and 1. The fix (`3e36d77a`) did not restore those chances. The skill change lost night 10 after real edits invalidated file permissions and night 12 at the rehearsal floor. All four used unchanged starting libraries. Equal ship counts do not make these histories equivalent.
- **Interruption.** A storage error on Dec 10 cost the control a rehearsal, killed three queued workers and stalled nine. After a queue fix (`3ad4ef58`), an operator stopped the round at 09:09:15 and deliberately stopped the core at 15:34:36 to avoid a projected repeat timeout. The driver resumed at 15:35:32 with the first two candidate nights reused. One crash, 30 unique completed nights, one candidate generation. The restart changed the deadline path. It was not an untouched run.
- **Help-on coverage.** The repeat and final development branch of `stage/round.py` used only repetition 0 instead of 0 and 1 for the repeated tasks. `R/evals/final-champ-dev.json` confirms 188 known plus 8 repeated keys instead of 188 plus 16 on each of two help-on nights: 8,820 rather than 8,836 episodes. All 602 primary rows are valid, but this cannot certify the missing 16 secondary measurements. It cannot turn the negative primary bound positive.
- **Pre-final checks.** The first launch request was refused pending the required library scan. The recorded scan covered 13 distinct trees, 28 role/night assignments, no own-package findings and one inherited loader advisory per tree (exit 4, not 0). All 28 source mappings rehashed correctly. No waiver. These checks establish the compared source identities, not that every path to information was closed.

## Disclosure: public history and missing text coverage

The seven referenced first-encounter packages had been removed at freeze, but prior Git revisions and other public branches retained them. The project had been public since Dec 3. That exposed challenge content and allowed membership to be inferred. It does not imply access to the private draw or actual evaluation rows. The trusted operator and selection software had repository access. The mutation model did not have shell tools, and the intended night view did not mount the repository or provide direct Internet access. The recorded L14 attempt to inspect Git history failed outside a repository. No matching hidden identifier or project history URL was found in the retained learner inputs. None of these checks proves isolation against every possible route.

The D133 wording check searched L14's own history instead of following the L13 reference. **Five warnings in `R/lineage.log` report 0 of 7 packages found.** `scripts/dossier_check.py` and `pack/pack.ts` continued with development coverage. A post-hoc check cannot replace that missing prospective check.

After the terminal record, a counts-only diagnostic used the same checker with the seven historical packages, matching ordinary task memberships, three L14 seed sources and 30 live training sets (22,762 files). It compared 2,023 distinctive terms against the dossier, two draft calls, 15 candidate files, 30 night prompts, 6,075 session messages and the corresponding stream messages, plus 2,158 text files from all 26 shipped libraries. Streams duplicate session evidence; binary weights and encoded images were not text-tested.

- The dossier had no match. One user input, both draft responses, one candidate file and all 30 night prompts matched. Seven shipped files matched on 11 lines.
- Of **44 distinct matched terms**, none survived as an exact member of the checker's seed/training allow-list. A broader specificity check found 38 also in pre-existing documents, rules or known/development specifications and four more in public task-kit code. These 42 are not specific evidence of hidden-task access. All 12 distinct terms found in shipped files had such a source.
- The other **two** were two-word matches in night-generated text only. Neither appeared in the reviewed prompts, tool responses, drafts, candidate files or shipped libraries. They are unresolved against this comparison set, not proof of copying. There is no shipped file with a residual match.

The outcome does not establish a clean seal. The evidence also does not establish a causal leak. No overlap produced a promotion or a published held-out level: the only tested change was rejected and both final levels were suppressed. No discretionary generation was run after the registered horizon.

## Evidence identifiers

Exam digest `bc20aa4bf87c02b9`. Rule SHA-256 `35dae8e72fd57f0203f5cfc3d271f73331a9e91c4126e8d202ac832fb17c00e4`. Final record `529d48f1ad432e961e74f547717b87ae02871d7f4c06eb91981ca918af496e4b`; end record `ac9310dedbe68b806d2231434f33064ace0b392a9adcdffde940b6d99aebd6c1`. The released-feed receipt binds the same final hash.
