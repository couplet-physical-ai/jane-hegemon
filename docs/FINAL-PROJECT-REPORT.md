# Jane and Hegemon: final project report

**The experiment ended on December 13, 2026.** Hegemon selected three changes on development tasks. Two passed the adoption rule, in lineages 7 and 11. One failed its final comparison, in lineage 9. Both adoptions have weaker evidence of test isolation than the original reports implied. They are results in a simulator, not demonstrations on a physical robot.

The strongest result was in **lineage 11**. On first encounters in its final, the new system scored **0.972 against 0.694** for the starting system. After excluding the two tasks implicated by a wording check, the difference was still **+0.231**. The familiar-task score did not move. The exclusion is a sensitivity check, not a fresh test. A separate exposure rule cannot be reconstructed from those two numbers.

**The last lineage did not establish an improvement.** Its tested change fell short on development. Under the rule set before launch, the final ran anyway. It compared the same baseline against itself. One of 276 paired cells could not be scored, so **both held-out scores and all part averages are withheld**. There was no second attempt and no lineage 15.

## What the experiment measured

During a shift, Jane ran a library of robot skills. She could ask a language model for help when the fast code ran out of answers. At night, she studied the day's work, edited her library, and rehearsed the changes. *Shipping a library* meant keeping a night’s edits. That was not an adoption.

Hegemon tested changes to how Jane worked and learned. A *lineage* kept a particular exam and decision rule. Generation 0 measured its starting system, the *seed*. Later generations compared candidates with the current best system, the *champion*. A *promotion* replaced the champion within a lineage. *Adoption* required a separate comparison with the seed, including the held-out test. What passed to the next lineage sometimes followed a different rule.

- **Development** was used for selection. The guard checked for regressions. Neither was a held-out test. A run with help available was a separate check from a run of the library on its own.
- **Known** (`K`) measured familiar tasks on different layouts. **First-time** (`F`) measured the library without help on tasks assigned to the first-encounter part. The scoring code averaged repetitions within a scenario, then scenarios within a part. From L3 the static objective (`O`) gave the two parts equal weight. A task can contain several scenarios. A score of 0.900 is not necessarily nine successes in ten tasks.
- **Held-out** means reserved for the final under that lineage's protocol. It does not mean no one could have obtained the task definitions. See the [exposure disclosure](#disclosure-held-out-task-packages-in-git-history).
- **Reference runs** used a fixed, older library to show how difficult a new batch was. It was not Jane's seed and it did not vote. **Controls, rehearsals, demonstrations and probes** tested particular mechanisms. They did not count toward adoption.

The exams, world model, starting libraries and number of nights changed. In particular, L14's two nominally first-time development tasks were repeats. **Do not read down the scores as a learning curve.** The useful comparison is between arms on the same exam.

## All fourteen lineages

Across 14 baselines there were 24 numbered candidate-generation records with 72 slots. Only 60 slots contain a numerical comparison, and that count includes controls and the voided L11 generation. It is not 60 independent ideas. Four lineages produced a final record. Scores below are rounded from the underlying records; differences are computed before rounding.

| Lineage | Development evidence | Disposition and lesson |
|---|---|---|
| **1** | 126 seed runs, 42 scenarios, mean 0.849 | **Superseded.** Seed reuse gave just three layouts. Stopped at the generation 2 draft. More rows had not bought more variety. D26–27. |
| **2** | 168 seed runs, mean 0.857 | **No promotion in three generations.** A one-order rehearsal win was within repeat noise. More calls for help did not establish an improvement without help. D28, D34. |
| **3** | First split exam. Starting F 0.507. | **No promotion in three generations.** Six comparisons, none with a positive objective lower bound. Saturated cases became regression checks. Physics blow-ups could invalidate a measurement rather than score as task failures. D30, D40, D44. |
| **4** | Starting F 0.469. One generation 2 candidate had a +0.103 objective lower bound. | **Not promoted.** It failed the first-time help-on check, 0.781 against 0.875 on 16 paired keys. The rule stood. The next exam addressed the small sample’s resolution. D80. |
| **5** | Starting F 0.922, fixed reference 0.500. | **No promotion in two generations.** A strong starting score left little room. This prompted the fixed-reference comparison for new batches. D83–84. |
| **6** | Starting F 0.813, reference 0.385. | **No promotion in two generations.** All six objective lower bounds were negative. The lower starting score came on a harder batch for the reference too. D89. |
| **7** | F 0.960 to 0.971. Generation 1 promoted. | **Adopted.** Final F 0.900 against 0.865 on the six-task restatement. The final needed a targeted repair. D97, D132. |
| **8** | Starting F 0.851. Candidate objectives 0.846, 0.847 and 0.842 against 0.874. | **No promotion.** All three candidates shared a starting-library reset. The loss does not show that three different ideas failed. D104. |
| **9** | F 0.715 to 0.738. Generation 1 promoted. | **Not adopted.** Final objective 0.9200 against 0.9205. An unusually weak baseline night had made development look better. D120–123. |
| **10** | Starting F 0.976, reference 0.347. | **No promotion.** Three comparisons, none with a positive objective lower bound. Little headroom on this split, even with the reference far behind. D105, D109, D124. |
| **11** | F 0.501 to 0.928. Generation 1 void, generation 2 promoted. | **Adopted.** Final F 0.972 against 0.694 on seven tasks. The gain was entirely in the first-time part. D122, D126, D131–133. |
| **12** | Starting F 0.934, reference 0.405. Tested change +0.001 in O, negative control +0.004. | **No promotion.** The proposed force-sensing mechanism never ran in a shipped change. The idea was not tested. D134 and `lineages/lineage-12/FINAL.md`. |
| **13** | Static O 0.9672 under the conservative reading. Static F 1.000, reference 0.500. | **Stopped after the baseline.** The interface could not expose a student reflex. Dynamics was not tested. No final draw was released for L13. |
| **14** | Static O 0.958 at baseline. F 1.000 on two repeated development tasks, reference 0.500. | **No promotion, incomplete final, not adopted.** Static only. 275/276 valid pairs. No held-out level. `lineages/lineage-14/FINAL.md`. |

**How to check the table.** `L` means lineage. `D` numbers refer to the [decision log](decisions/index.md). Public records are `lineages/lineage-N/{ADOPTION-RULE,STATUS}.md` and, where present, `FINAL.md`. The component ledger is `lineages/COMPONENTS.md`. The private evidence root for each row is `runs/lineage-N/`: `evals/g0-dev.json` for the baseline, `gens/gen-*/record.json` for the generation and slot counts, `state.json` for promotions, `ended.json` for the end rule and reference comparison (L2 onward), and `final.json` for L7, L9, L11 and L14. L1 predates the end record. End and correction records take precedence over intermediate status pages. The L7 status page in particular still describes the first, broken final.

## What changed the verdicts

### L7: the first adoption just reached the target

The winning change asked Jane to try different geometry where previous attempts had never worked. The first final looked like a rejection. In fact the lane bundles had omitted the packages for **every** first-time final cell. They failed before producing any outcomes. D97 fixed the delivery path and specified, before those results existed, exactly which 510 executions to repeat: 170 cells for each of two champion nights and the seed. The existing known, development and guard measurements stayed. The corrected final passed all eight checks.

A later audit found that two of eight task identifiers had been present on lane machines. The D132 restatement removed both tasks and reran the decision calculation, not the episodes. On the remaining six tasks, the champion succeeded on **234 of 260** first-time attempts across two nights. F was **0.900**, exactly the target, against the seed's **0.865** and the fixed reference's **0.431**. On all eight the corresponding values were 0.909, 0.879 and 0.447. The known score was 0.827 on both sides. With the exclusions, the objective advantage was +0.017 with a +0.008 one-sided lower bound. All eight checks still passed. That is a modest advantage over the seed, not the much larger gap to the historical reference.

Sources: D97 and D132 including its gate addendum, `runs/lineage-7/final.json`, `diag/l7-gate-6-tasks.md` and `reference/results/lineage-7-heldout.json` (private).

### L9: a comparison can reward the wrong thing

A different night can produce a different library even when the learning instructions do not change. L9 passed the final development check by +0.042 with a +0.028 lower bound, but the seed had an unusually weak night. In the final the promoted system gained 0.010 on known tasks and lost 0.011 on first-time tasks. It missed the required overall gain. D132 later identified exposure on three of four reserved tasks. A remaining one-task estimate was not computed. The subsequent lineage inherited the promoted system under a pre-existing transfer rule, **not** because the final passed.

D120–123 describe why later comparisons included a same-generation repeat, a negative control that changed no behavior by design, and an allowance for variation across nights. Counting thousands of episodes cannot turn a handful of independent training nights into thousands of training experiments.

### L11: the largest increase came on first encounters

The winning night instructions asked Jane to change something after an unclassified failure rather than wait for a familiar error label. The first attempt at generation 0 had to be reset after the nights shipped nothing. Generation 1 was voided after a diagnostic passed first-time development wording to the drafter. Its outcome is not evidence for the win. Generation 2 used a checked input and promoted `g2-77aa`. In the final, eight of eight checks passed:

| L11 final | Champion | Seed |
|---|---:|---:|
| Known | 0.833 | 0.833 |
| First-time, all seven tasks | 0.972 | 0.694 |
| Overall objective | 0.903 | 0.764 |
| First-time, excluding two tasks implicated by wording | 0.962 | 0.731 |

The last row is a retrospective sensitivity analysis. The first three are the recorded final, 120 paired keys. The fixed comparison was easier for both sides than development. Read the change against the seed. Do not attribute the whole improvement to one sentence of the instructions: the treatment includes the libraries built under them. The checks do not separate every internal mechanism.

Sources: D131–133, `lineages/lineage-11/FINAL.md`, `runs/lineage-11/gens/gen-1/void.json`, `gens/gen-2/record.json` and `final.json` in the same run.

### L12 and L13: a system has to invoke a skill before it can test it

In L12 the required candidate's objective interval was [−0.002, +0.003]. Including night variation gave a lower bound of −0.0096. Its +0.006 first-time difference was also achieved by the negative control. One weak night in the baseline explained the apparent advantage. No shipped library change read the proposed force signal. This is evidence against crediting the intervention, not evidence that sensing force would be useless.

In L13 the code that exposed a reflex to the simulator was locked. A permitted student edit could not provide the required interface. All 624 valid dynamic cells from 13 shipped libraries and all 48 seed cells used the same fallback. **Dynamics was not tested.** Counting those zeros in a mixed score would give 0.4836 or 0.4838 under the two readings below. Neither number estimates a learned controller's performance.

| L13 static baseline | Known | First-time | Objective | Guard |
|---|---:|---:|---:|---:|
| Count the interrupted night as unchanged, 14 nights | 0.9344 | 1.0000 | 0.9672 | 0.9234 |
| Exclude the gateway outage under D95, 13 nights | 0.9352 | 1.0000 | 0.9676 | 0.9253 |

Use the first row as the conservative result. Both describe the baseline, not a gain. L13 ended before any candidate generation. The repair for L14 did route a test routine through the real simulation engine, five times out of five, and a negative control stayed in the fallback five times out of five. Both scored zero; a separate reference scored 0.1. This proved that routing worked. The independent check that the new tasks could be communicated failed, including its final predeclared retry. Those tasks did **not** enter the last exam.

Sources: `lineages/lineage-12/FINAL.md`, `council/evidence/L13-g0-{AS3-dual-report,dynamics-ABI}.md`, `pilots/ne1-abi/physx-x86-control/RECEIPT.md`, `l14-prep/gate4-a2/campaign-R/VERDICTS.md`. The latter records are private. D135 is a proposed research program, not a list of completed experiments.

## L14: where the experiment stopped

L14 ran from December 8 at 16:11:26 to December 13 at 05:37:23 UTC. The fallback was static only. Development and guard layouts were fresh, the two first-time development tasks were repeats, and the static held-out draw was inherited from L13. The extra L13 static gate was removed **before** the run. The ordinary D44 part checks remained. The retired held-out objective lower-bound threshold was greater than −0.0447. The L14 bound is **unavailable**, not a pass at that threshold.

The one tested idea changed how Jane handled an unsuitable pose. Its objective was 0.958333333. Against the baseline formed from 14 same-generation repeat nights and two control nights, its difference was **−0.000055408**, with a one-sided lower bound of **−0.010851508**. Promotion required a positive bound. The negative control had a rounded +0.002 difference and could not win. A third proposal was deferred and never scored. The recorded rejection is defensible. It does not prove that the proposed behavior can never help.

### Why the final has no score

There was one final start and no restart. Each side ran 14 night libraries on 276 cells, 3,864 slots per side. The 7,745 released events represent 7,728 distinct slots plus 17 lost launches, all requeued successfully. **One known cell** produced the physics blow-up code on every night on both sides, 28 invalid events. It left 47 of 48 known pairs and 228 of 228 first-time pairs. The prefix of that code says apparatus, but a motion can also cause it. The frozen classifier counted one ambiguous loss, zero apparatus losses and zero learner losses.

The extra completion step did not permit that ambiguity to be retried: **zero launches, zero retries, zero recovered, zero remaining invalid among retries, 0.0 seconds**. The original cell is still missing. The rule suppresses *both* parts in this case. No partial average, imputation, replacement cell or performance estimate follows. A complete final would still have compared two executions of the same 14 libraries, not an improvement. The optional generation was declined: the registered horizon was one candidate generation, and a further generation on these pages could not provide an independent confirmation or repair the run.

Source: `lineages/lineage-14/FINAL.md` (terminal receipt at `867ba087`), `ADOPTION-RULE.md` alongside it, and private `runs/lineage-14/{final,ended}.json`, `gens/gen-1/{record,night-gate}.json` and the released aggregate event audit. Classification: `stage/lanes.py` (`final_invalid`), `stage/staticcomplete.py` (`atom_class`) and `stage/sealedcomplete.py`.

### What did not go to plan

The independent review could reproduce the no-promotion decision. It could not certify an uninterrupted or perfectly symmetric experiment. These distinctions matter if the record is used again.

- **Rehearsal and freeze.** Two rehearsals were void: one never dispatched and one ran out of memory. Attempt 3 produced 759 matched dispatch, start and completion records on 22 boxes, with two real nights and one ship. It passed with exceptions, including incomplete remote proof, a time-limit record gap, and reviewed text alerts. An occurrence count covered 14,233 entries, not 14,233 distinct values. A deleted probe artifact and an unreadable copy of a rehearsal home remained unverified. A file-size field that resembled a seed was not a draw. The sealed inventory check reported a reserved block of 603 with zero new entries. The known-side comparison was 0/48. A separate older number-only comparison against rehearsal values had **one match in 228**. The documented resolution relied on task identity and provenance, not on claiming every integer was distinct.
- **Launch authority.** The order to start superseded a review hold. It did not complete all the requested sign-offs. Missing evidence included independent pre-draw signatures, alternate counts under a discarded policy, the full advance credential window, and literal enforcement of control hashes in the freeze manifest. An early freeze attempt stopped before consumption. Standing rules were updated and the driver retried. The registered rule, executable exam and seed inputs were checked against the run. Stale boilerplate about the number of nights, fresh tasks and a next lineage did not describe this run. Six stopped rehearsal hosts needed explicit cleanup and verification; this was not a certification of every stopped disk.
- **Different opportunities to improve.** The baseline and tested idea each shipped 12 of 14 libraries, but for different reasons. A stale permission in our scanner rejected the first two baseline nights. The update did not give them back. The candidate lost one night to changed permissions and one to the rehearsal threshold. Leaving out the two affected baseline nights in a sensitivity check gave −0.000506586 instead of −0.000055408. Neither is a gain. The two control nights both shipped.
- **Interruption.** On December 10 at 05:04:19 UTC a full disk cost the control a rehearsal. Three queued workers died, nine stalled. After a queue fix an operator stopped the candidate round at 09:09:15 and the core at 15:34:36 to avoid a projected repeat timeout. The driver resumed at 15:35:32, reusing the first two candidate nights. That changed the deadline path. There was one recorded crash, no replacement candidate, and 30 distinct completed nights. Capacity targets changed and were not all reached. The concurrency ceiling rose from one to two before the first night, not at freeze.
- **Help-on shortfall.** `stage/round.py` requested repetition 0 instead of 0 and 1 for the repeated development tasks in the repeat and final branches. The final development rows confirm **196 of 204** help-on keys: 188 known plus 8 instead of 16 repeated. Across two help-on nights that is 16 missing measurements. All 602 primary development rows and 376 terminal guard rows are valid. The shortened extra guard repeat and unfinished pairing snapshot cannot stand in for complete measurements. The defect limits secondary claims; it cannot turn the negative primary lower bound positive.
- **Isolation and monitoring.** The pre-final audit counted 39,200 distinct episode receipts declaring process isolation. Two hosts had historical conformance mismatches. There were 607 vocabulary-control events, 600 workspace redactions and seven output flags, not 607 demonstrated leaks. Jane encountered names associated with the optional hook. Triage rules changed during the run, including handling of repeated text, filenames and edits outside matched lines. Symlink checks were tightened after a blind spot was shown. Checks of the 30 library outputs found no new matching lines for that vocabulary. This was a text test, not a binary audit.
- **Limits of observation.** Automated checks ran through interruptions to operator coverage, including a delayed alert on December 8, two gaps on December 10 of uncertain total duration and about 21:15–23:39 UTC on December 11. Disk sampling started after the storage incident. The memory monitor sampled 28 GiB at the parent and 8 GiB at night slices; scopes were raised reactively. Neither the readings nor the original 3 GB student-facing description prove a continuous limit. The final waited 17 minutes for the library scan. It covered 13 distinct trees across 28 assignments, with zero own-package findings and 28 matching source rechecks. Every scan returned 4 for the same inherited loader-change advisory rather than a clean zero exit.

Private checks: `council/reviews/astra-l14-independent-validity.md`, `council/evidence/ASTRA-L14-VERIFY-F.log`, `council/DECISIONS.md`, `l14-prep/gate5-rehearsal/RECEIPT-G5-run3.final-draft.md` (including its superseding rulings and addenda), `runs/lineage-14/{lineage.log,events.jsonl,evals/final-champ-dev.json}`. Public fixes include `3e36d77a` and `3ad4ef58`.

### Night memory and operator interventions

**Night memory (operator ruling B).** Jane was told **3 GB** for every L14 night (`night/run.py:676–682`, `scripts/lineage.sh:43`). The `jh-night-mem-hold` service for lineage 14 attempted to raise each night slice and each sandbox scope in it from 3G to **8G**, and held the lineage slice at **28G** instead of the 8G set by `scripts/lineage.sh:105,120`. All nights ran on the development host, at most two at once. The extra memory was not disclosed to Jane.

These were configured ceilings, not guaranteed RAM. There were 7,193 parent readings at 28 GiB and 3,411 night-slice readings at 8 GiB in the standing and event checks. The monitor checked each night by identity, checked every minute and required an effective parent reading within two minutes of a start. The start checks passed at +4 seconds for generation 0, +1 second for the resume and +1 second for the final. The generation 0 time check (December 8, 16:31:46 UTC) and generation 1 day-completion check (December 10, 02:35:38) each passed on the first read, exit 0. The resume check passed in the start window. No second read or memory halt was required. The separate disk-related interruptions above were operator actions.

- **One memory alert.** At 07:46:20 UTC on December 9, a short scope disappeared between detection and the attempted raise. The two failure lines produced one red check at 07:47. Baseline nights 12 and 13 were active. Both slices read 8 GiB at that check and the 07:48 check passed. The missing scope's raised limit was never established. The alert was reviewed and the nights retained: the scope had ended and there was no out-of-memory event. No night lacked a passing identity-bound slice check.
- **Four provisional pairings were wrong.** Start order swapped the labels for baseline nights 0 and 1 (December 8 at 20:45 and 20:52) and candidate nights 3 and 2 (December 10 at 17:51 and 17:55). The recorded night identities resolved all four. The offline join found **30 of 30** nights matched to passing checks, zero unresolved and zero torn records. No holder restarts were recorded. The parent counter covering its children recorded zero out-of-memory events. Separate lifetime counters for all retired child scopes are not available.
- **Two vocabulary-monitor alerts** at 17:51 on December 10 and 00:11 on December 11 caught candidate nights 3 and 10 during teardown. Both had a completed night, a vanished slice, a last read of 8 GiB and no out-of-memory increment. Neither was counted as an exposure. A listing of the seed's own `DynReflex` type was allowed. Two further scans of night 10 found an edit to a pinned file but no change to its relevant lines. A separate scan still refused that night's shipment because edits had invalidated two pinned file allowances. The other lost candidate shipment missed the rehearsal minimum. A separate drop to 94 GB of free disk at 18:22 on December 10 was traced to another build, which was stopped. No affected night was identified. The unfinished extra guard repeat left at most one of 376 cells per arm and no evaluation.

The service polled once a second. In an idle-host test a raise took 0.64–1.01 seconds. That is not a bound: short scopes could end first (three of twelve went unseen in one test), and scopes outside the night slice stayed at 3G. Local L12 and L13 nights used 3G; remote nights in L6–11 used 8G. For the L14 rehearsals, the first run was void, the second lost night 1 at 3G and was void, and the third measured 8G on both night slices under a 28G parent. The production holder stopped and the idle parent returned to 8G at 15:28:24 UTC on December 13.

Evidence: private `l14-prep/freeze-install/night-memory/L14-NIGHT-MEMORY-PROCEDURE.v3.2.4.md` §§7–13 and `logs/lineage-14/{checks,hold,nightwatch}.log` alongside it, `scratch/astra-l14-close/{final-join,shutdown-night-memory}.log`, `council/{ops.log,l14-holdred.state.json,HANDOFF-TO-ASTRA.md}`, and the rehearsal receipt. The final review retained the nights on this evidence, not on the assumption that every process had 8 GiB from launch.

## Disclosure: held-out task packages in Git history

**Challenge content was exposed.** The freeze process removed task directories from a checkout after assigning the split. It did not remove their parents from Git. Earlier revisions and other refs retained task definitions, routines and assets. The deletion pattern also made membership inferable. This was an internal history problem during L7 and L11. The repository became public on December 3, during L13 and before L14. Making a new commit that omits the files does not undo the disclosure.

The snapshot at `1333211197ff` had 24 branch and eight pull-request refs, 2,404 reachable commits and 17,718 distinct paths. Eleven freezes removed 59 package occurrences, 45 distinct directories and 3,896 file entries. Every directory remained on at least one tip. Thirty-eight had returned to main, including graduated tasks. The seven L13 packages carried into L14 were absent from main, but all seven were present together on three branch tips and three pull-request tips. Eighteen branch and four pull-request tips had at least one of the seven.

**What the audit did not find.** Path checks and a separate scan of 4,280 text blobs outside the protected content found no actual released cell-seed map, draw nonce, Vault ciphertext or usable key. Twenty-one binary blobs were outside that text check. A second, redacted secret scan over 1,516 commits produced 14 generic matches: 13 test fixtures and one passage of prose. Metadata in `vault/digests/` is not the encrypted Vault. These are bounded negative findings, not proof that the entire history is safe to publish. No claim is made about copies held by other people.

### Who could read it?

The operator and selection software could inspect repository history. They also shaped diagnostics and the summaries supplied to the candidate writer. That path matters: L11 generation 1 was voided precisely because development wording crossed it. Public availability alone does not show that Jane read anything.

The candidate writer received a prompt with no shell tools. The intended night environment isolated the network, cleared the environment and exposed a model relay, not a Git checkout. The lane bundle used a source export. Earlier episode code, however, ran under the lane user without per-episode isolation. That changed during L11. Titles from L11 also remained in a tracked ledger. The contemporary review found no use of them in the inspected inputs.

A review of L7, L11 and L14 covered 96 retained nights (26, 40 and 30), 14 drafting attempts, 117 candidate files and 25,526 L14 workspace text files. It found no corresponding hidden identifier, project history URL, exam path or GitHub credential in the material checked. Two recorded history queries, one in L7 and one in L14, failed outside a repository. References to the separate library project are not access to this project's history. The review cannot exclude an indirect route through the teacher or a read that left no log.

| Result | Strength of the isolation evidence | What survives |
|---|---|---|
| L7, F 0.900 on six tasks | **Weakened** | Earlier episodes lacked isolation. No use was found. The two-identifier exclusion and the recalculation of all eight criteria support the recorded decision. |
| L9, no adoption | **Weakened; adjusted effect unknown** | Three of four reserved tasks were implicated. No estimate was made for the remaining task. The original comparison already failed. |
| L11, F 0.972 on seven tasks | **Weakened** | Early unsandboxed work was checked retrospectively. Generation 1 was voided. The later final and the +0.231 wording sensitivity survive as qualified measurements. |
| L14 | **Weakened custody; no held-out score to grade** | History was public throughout. The prospective wording check missed the inherited packages. The development rejection is reproducible; an improvement on held-out tasks is unverifiable. |

**L1–6, L8, L10, L12 and L13: no held-out verdict to grade.** L1 and L2 had no first-time draw. History contained task packages for the others. Their development records are not independent held-out evidence. The detailed access-path review covered L7, L11 and L14, not every lineage. The L9 assessment above comes from D132.

**Two different L11 exclusions.** D132 counted two tasks whose identifiers appeared on the lane machines. The final report excluded two whose imported modules contained wording implicated in the voided generation (D133). The records reviewed do not establish that these were the same two. The 0.962 versus 0.731 comparison is for wording, **not** a verified D132 recalculation. The D132-only headline remains unverified. No new crosswalk was made from private exam data.

### L14's missing check and the retrospective test

The D133 checker searched the history of the named exam instead of following `static_heldout_ref` to L13. **Five warnings said that it found 0 of 7** first-encounter packages. Development text was checked, but the system continued without the intended held-out wording coverage. Library scans, process isolation and identifier checks do not fill this gap.

After the final and the end record, a counts-only diagnostic used the seven historical packages and the same checker with three seed sources and 30 training sets (22,762 files). It compared 2,023 terms against the dossier, two draft calls, 15 candidate files, 30 night prompts, 6,075 session messages and 2,158 text files from all 26 shipped libraries. Repeated stream messages are not independent observations. The dossier had no match. One draft input, two draft responses, one candidate file and all 30 night prompts matched. A hit is not by itself evidence of leakage.

- **Class A: 42 of 44 distinct matches had another source.** The original seed/training allow-list already excluded exact members. Thirty-eight matches also occurred in earlier documentation, rules, interfaces or known/development specifications. Four more occurred in public task-kit code. All 90 matched lines in the 30 prompts came from three such terms. All 12 distinct terms across seven shipped files and 11 lines also had a prior source. These are not specific evidence of access.
- **Class B: two two-word matches remained unexplained** relative to that comparison set. Both occurred only in generated night text. Neither appeared in prompts, tool returns, the dossier, draft calls, candidate files or shipped libraries. They do not establish copying. No shipped path remains for a class B scrub.

**There is no claim of a clean seal.** Equally, the audit did not demonstrate a causal leak. The impact on the declared L14 results is bounded: **no promotion and no published held-out number** could have come from this overlap. The candidate was rejected and both final scores are null. A retrospective screen cannot supply the missing prospective check.

Sources: `scripts/freeze.sh`, `scripts/dossier_check.py` (`sealed_ids_of`, `sealed_packages`), `pack/pack.ts`, `stage/box.py`, `night/sandbox.py`, `floor/epsandbox.py`, `hegemon/core/drafter.ts` at `8d702845` in the companion repository, private `council/reviews/astra-l14-access-paths.md` and `scratch/astra-l14-close/{paths-audit,workspace,scan-unsealed,words,extended}.log`. These are audit references, not files to distribute.

## What is worth keeping

1. **Compare the change with what Jane would have done anyway.** L9 showed how a weak baseline night can flatter an idea. L12's unchanged control moved more than the proposed change. Repeat the champion at the same time, include variation across nights, and report how many nights actually put new code into use.
2. **Check that the proposed behavior was exercised.** A passing build, a shipped library and a call that reaches the simulator answer different questions. L12 never established force-signal use. L13 ran a fallback. L14 proved an interface could work without proving a student could understand or solve the new tasks.
3. **Keep a failure of measurement distinct from failure of a skill.** A registered repair was appropriate when no first-time outcome existed in L7. A missing cell in L14 was different: ambiguity was an explicit reason not to retry. Record the absence instead of rewarding whichever incomplete arm looks better.
4. **Keep reserved content out of the authoring repository from the start.** Removing files at freeze does not hide their history. Check coverage as well as matches. A checker that loaded zero of seven expected packages should not allow work to proceed. Treat text passed through a diagnosis as learner input, even when no model has a shell.
5. **Limit the claim to the world that ran.** Early simulator settings changed friction under applied loads and the geometry of some contacts. Gravity-driven tests did not show the same magnitude as the applied-force probes. Solver and contact settings changed in L12. Sharing one simulator between arms helps the local comparison, but it cannot establish transfer to hardware. See the world-artifact note in `lineages/lineage-11/FINAL.md` and the L12 final.

## Archive and shutdown

The final record was written at 05:36:54 UTC and the end record at 05:37:23 on December 13. `driver/PROJECT-TERMINAL` records lineage 14. The terminal branch bypasses the normal handoff to a successor, so the archive boundary and verification had to be run explicitly.

**Legacy exception, L1–8.** The modern check requires a boundary record those runs predate. L1 has neither the modern end file nor a successful named end-sync row and its stamp remains false. L2–8 have true historical stamps but not the modern index entry. The historical reconciliation covered **697,167 local files** (697,034 direct checks plus 133 checked separately) and **4,879,152 pruned records** checked against archived objects and sizes. The reconciled counts are zero lost, missing or mismatched. A size check is not a new content hash. No stamps were synthesized. Sources: `era2/disk/verify-all.md`, `era2/disk/work/verify-all/L{1..8}.summary.json` and `archive/verified/lineage-{1..8}.json`.

**Modern checks.** The L14 boundary read back all 6,148 multi-version JSON files without a truncated or unreadable object. A fresh L13 boundary cleared a previously unfinished sync, with 931 of 931 readable. Both project-wide sync passes reported zero failures. L13's new checksum stamp covered 1,298,148 files with zero missing or mismatched.

**What a successful sync missed.** L14's first checksum pass found two same-size files that differed from their archive copies. Both were derived `deep_contact_audit.json` reports. The archived versions covered 194 rather than 196 episodes and 601 rather than 602. Both local reports could be reproduced byte for byte from the corresponding lane state. The archive received two new versions at the same keys after a secret check. The prior versions were retained. Both readbacks matched. No scores, run records or selection decisions were changed. See `stage/deepcontact.py` (`shift_summary`), `stage/lanes.py` (`save`) and the private `scratch/astra-l14-close/{two-preflight,two-repair,two-confirm}.log`.

**After repair.** A fresh inventory and checksum pass, without reusing the failed pass, covered **3,845,399 regular files** (104,974,163,257 bytes): 3,844,526 MD5 checks, 355 multipart checks and **518 of 518** separate sealed-file checks. There were zero missing, mismatched or still-changing files. The count excludes 54 symlinks. The final stamp at 15:18:55 UTC is newer than all three terminal records. The current `archive-check` passed for L9–14. A monitor still reported the failed 12:40 attempt: its unit-name parser could not associate the retry with the new stamp. The evidence is the successful retry and direct checks, not an all-green monitor. See private `archive/verified/lineage-{9..14}.json`, `archive/INDEX.json`, `archive/archive.log` and `archive/bin/archive.sh` (`lin_of`).

**Compute.** Every one of 7,728 final slots matched a local result path. There were also 14,084 local development and guard results. The sync and verifier read local storage, not the remote machines. The last 20 idle workers, which had returned 4,934 of the final slots, were released before verification by explicit authorization. At 06:01:52 UTC the cloud control plane reported **72 of 72 project machines stopped**, not merely stopping: 19, 40, 8 and 5 in the four regions. There were no ownership anomalies. Stopping did not terminate the instances. No machine images, archive buckets or unrelated machines were removed.

**Shutdown receipt.** At 15:31:31 UTC, with the report awaiting publication, the driver and guard were disabled. The operator checked for active and enabled units, timers, startup links, scheduled jobs and stray processes. All counts were zero except for one feed publisher, retained only for the final flush. The four project schedules were disabled. The operator stopped an orphaned pilot queue and cleared the five old rehearsal slices. The unused rehearsal credential copy and both quarantined rehearsal directories were removed without opening their contents. A later fleet readback still showed 72 stopped and no tag anomalies. The seven checked run records and fourteen archive stamps were unchanged.

The private `council/SHUTDOWN-RECEIPT.md`, Part 1 through its delimiter, has SHA-256 `ab6954a0cd795b3c1b779819b3618240ac1d7b874df38f389b1d32f152698624`. The council had been dissolved, so one authority confirmed the checks rather than two reviewers. Part 2 is the record for the last step, which must follow this report's push: confirm the final feed cursors, disable the publisher and repeat the zero checks. The publisher carries run events and a final-record digest, not this document.

## Appendix: public-release exclusions and history cleanup

This is a scope for review, **not a statement that history has been purged**. Publish reviewed source, appropriately licensed assets, synthetic fixtures and screened aggregates. Never publish a wholesale filesystem, mirror, collection of run logs or backup. The following paths are patterns. `R` means any private `runs/lineage-N` tree, including rehearsals and copies. Paths identify classes of material without disclosing task names or access details.

### Never public

- The private model-store prefix `jane-hegemon/vault/**`, including `lineage-N/heldout.enc`, `lineage-N/heldout.spend.json` and `ledger/used-seeds.enc`, their historical versions, encryption and signing material, draw state, nonces, token-to-task mappings and release authorizations. The separately stored **private archive**, including `vault-sealed/**` and `vault-sealed/ft-validate/**`, is not a release artifact. The two stores are not interchangeable.
- `/data/jane-hegemon/sealed/**`, including `exposed-l<N>.json`, supplements, exclusions, seed ledgers and validation copies. All actual reserved task packages and derivative assets, sealed exams, draw inputs or outputs, and reserved known, first-time and dynamic cells. This includes copies outside a directory named `sealed`.
- `R/heldout/**`, `R/**/sealed*`, `**/{cells,ft-cells,dyn-cells}.json`, `**/{vault-release,vault-ft-release,vault-dyn-release}.json`, `**/sealed-shift-audit.jsonl`, `**/sealed-shift-released.json` and all equivalents. Do not distribute raw `R/{rounds,evals,shared,gens}/**`, `R/{events.jsonl,lineage.log,final.json,ended.json}`, dispatch files, feed caches, per-cell traces, observations or videos that identify a protected challenge. Release to the internal feed is not consent to public release.
- Private working and evidence trees under `/data/jane-hegemon/`, especially `archive/`, `runs/`, `library.git/`, `libs/`, `reference/`, `council/`, `diag/`, `l14-prep/`, `pilots/`, `scratch/`, `driver/`, worker homes, archived bundles, session storage, bare mirrors, Git object packs, private reviews and their attachments. A separately audited source export is different from a library history dump.
- `/data/jane-held/**` in its entirety, `**/.phi/**`, `**/gateway.key`, model or gateway credentials, access tokens, cookies, environment files, cloud profiles and account identifiers, instance inventories, private keys, signing secrets, URLs containing credentials, personal information and private financial records. Check logs, build outputs, source maps and history, not just filenames. Keep these exclusions in companion repositories, documentation builds and release media as well.

### Exact selector for the history scrub

For each pair below, use the private pre-scrub mirror. Identify deleted paths of the exact form `tasks/<dir>/task.json` in the **parent to freeze** comparison, with rename detection off. Include each **whole** `tasks/<dir>/` tree, not only its definition. The pairs select roots; **they are not the limits of the removal**. Trace every version, rename, copy and asset across all refs, including reintroduced directories. Check content matches under different names. Do not print the resulting private path list in release logs.

| Draw | Parent | Freeze | Package occurrences | File entries |
|---|---|---|---:|---:|
| L3 | `2b53a8c8b064` | `51ef3eb5df87` | 2 | 21 |
| L4 | `d85fe9572547` | `cdf913aefab6` | 2 | 39 |
| L5 | `e7a288f4bec3` | `a350a9bf43e2` | 2 | 146 |
| L6 | `3dcc0773f62a` | `92acc46cdc81` | 8 | 545 |
| L7 | `d83e19e104b6` | `c0739ac93045` | 8 | 539 |
| L8 | `d27ce2567e31` | `208aaa8c3b67` | 8 | 567 |
| L9 | `8c428854fe57` | `ad9c072a9d33` | 4 | 288 |
| L10 | `effce81bb11a` | `964ea952554f` | 5 | 368 |
| L11 | `94563f4a7840` | `cad90bec9657` | 7 | 431 |
| L12 | `285f7e73c999` | `8aa8c3b38b83` | 6 | 440 |
| L13, reused by L14 | `17ffb7b199c3` | `a52864eb9309` | 7 | 512 |
| **Total** | | | **59** | **3,896** |

L1 and L2 had no first-time draw. L14 did not create a new static package set. The 512 file entries on the last line before the total include routines, definitions and images. The counts above describe freeze deletions, not the number of historical objects to remove.

**Separate tracked-file review:** quarantine and inspect `pack/exam.json`, `pack/exams/**`, `pack/freeze-manifest*`, `vault/digests/**` (including token lists, references and logs), `tasks/diversity-ledger.json`, other ledgers, `lineages/**`, `docs/**`, fixtures, cached assets and generated indexes across history. These are not all private payloads. Retain only independently checked material that cannot reconstruct reserved content, membership, private metadata or credentials. There are **no additional class B shipped-file paths** from the L14 wording check. That does not clear entire libraries for publication.

Check every branch, tag, pull-request ref, fork under project control, release attachment, cached site and downloadable archive. Verify a fresh clone and rescan the exported history and assets before presenting the cleanup as complete. A rewrite of main alone does not remove hosting-provider refs or previously downloaded copies. Historical exposure remains part of the interpretation of these results.
