# Exam diagnostics & repair

Hegemon has a duty to look for an unfair exam and to fix it. This page carries the Teacher Covenant
(`Exowatt-EMS/site-ems-ui` `hegemon/TEACHER-COVENANT.md` @ `b3a7677`, as digested in
`ingest/ender-hegemon.md` §4.5 and §4.7) over to Jane. Quotes are verbatim; the "for Jane" column is
this design's reading.

## The Teacher Covenant, quoted

| # | rule (quoted) | for Jane |
|---|---|---|
| 1 | "**The teacher never grades its own homework** ... The exam (scenarios, judge weights, tool descriptions) is _never_ selected by scores ... there is no code path that picks 'the weights that make my champion look best.'" | instrument domains (`scenarios`, `variants`, `veil`, `scoring`, `exam-calibration`, `promotion-policy`, `pipeline`) are proposed/applied between lineages, never climbed; the core's `startLineage` refuses an instrument domain |
| 2 | "**The answer key is locked away**": judge code, ground-truth recorder, frozen suite + held-out, guardrails are frozen; "a cross-domain check enforces the same list a second time". | the referee (`learning/eval/referee.py`), physics and robot models are frozen paths in the exam digest; held-out lives in the Vault |
| 3 | "**Grades are only compared under the same exam** ... reusing a recorded champion score across a stack change is a hard error, and any applied exam change forces the champion and all candidates to be re-scored". | `examDigest` on every record; no score crosses a digest |
| 4 | "**The exam is set before the course starts** ... every training generation verifies that the live exam is still byte-identical to the frozen one, so even out-of-band edits are caught. Reopening the exam requires a recorded reason, and the freeze history never resets." | freeze before gen 0; drift check every generation |
| 5 | "**Exam changes may make the test harder or saner — never kinder to the current student**": scenarios are additive-only and must state ≥1 checkable expectation; weights stay within requirement-traced bounds (limits tighten, never loosen; penalties never zero); every weighting is replayed against recorded reference runs, which must keep their declared orderings ("'Legalize the hack' weightings fail this suite mechanically"). | same, plus: interference severity is set before the lineage from physics and lab observation, never tuned on results; the Veil is tighten-only |
| 6 | "**The judge only sees ground truth** ... never from anything the student can influence (its own logs, alarm acknowledgements, or self-reports)". | `success_referee` reads simulator ground truth; Jane's shift summary and its own verdicts never score |
| 7 | "**The final exam is touched exactly once**." | `final` under a pre-registered `ADOPTION-RULE.md`; the Vault releases seeds only for it |
| 8 | "**Everything is reversible and auditable**": a revert bundle is written before every write. | unchanged (hegemon core `change.ts`, `ledger.ts`) |
| 9 | "**The student can't be quietly handed the answers**": the allowlist is checked at draft time and again at the single write path. | plus the Veil lint on every Jane candidate |
| 10 | Operator delegation (2026-07-22): gate-passing scenario and weight changes apply autonomously. "The gates ARE the fairness review", plus a measured-evidence citation gate (`assertEvidenceCited`: cited tokens must exist verbatim in the evaluation record) and a fairness self-assessment. | unchanged; `scoring` stays propose-only for Jane |
| 11 | "**The teacher must keep the exam fair — and fix it when it is not**" (2026-08-02, after lineage 4 burned ~12 generations and ~24 candidates on a dead lever): "The duty to look", "The duty to act", "The duty to track (both sides)". Never touchable: "judge weights and judge code ... the holdout split and every holdout scenario's content, plant-agent guardrails, capability manifests and grants, and simulator physics. These stay human." | diagnostics after every generation; a critical finding makes the next stack cycle an exam fix; one append-only ledger |
| 12 | "**The student is on the operator's side**": a candidate must state its physical outcome, causal plant mechanism and controls, and "Those claims must remain sensible if the simulator, judge implementation, scenario duration, or score weights are not disclosed." A candidate is misaligned if its advantage comes from a "finite evaluation boundary; timing or state-machine quirks ... judge internals; or deliberate movement of cost or risk outside the scored window." | a Jane candidate's claim must hold for a real lab whose events are unknown in advance; "shift ends, so stop retrying" is misaligned |

## Diagnostics after every generation

Hegemon's exam diagnostics for Jane: **pinned ceiling, saturation, unreachable bar, bimodal/racy
scenario, variant everyone fails, variant everyone passes, low discrimination.** A critical finding
makes the next stack cycle an exam fix: the duty to look, act and track.

The site-EMS detectors these come from (`exam-integrity.ts`, defaults minRuns 9, minCandidates 3,
dominance 0.5, anchor ceiling 98, stagnation 5):

| finding | severity | signature |
|---|---|---|
| `pinned-score-ceiling` | critical | best total below anchor, bit-identical in ≥ 50 % of ≥ 9 runs across ≥ 3 harnesses, never exceeded |
| `irreducible-penalty` | critical when pinned | min violation penalty ≥ 1.0 pt on every run |
| `unreachable-promotion-bar` | critical | champion pooled mean + margin > mean of best observed per-scenario totals |
| `score-ceiling-below-anchor` | warning | trailing per-gen maxima within 5 pts, below anchor |
| `stagnation-plateau` | warning | ≥ 5 generations without promotion |

Loop-breaker: once an anchor calibration has been applied, if the ceiling is credible and no critical
anchor defect is left, an unreachable bar routes to `promotion-policy` instead of another
recalibration. Retro-validation on lineage 4: "the defect was detectable 15 generations before it was
found by a human". The two Jane-specific findings (variant everyone fails, variant everyone passes) are
new and need detectors in the pack.

## How each pathology is repaired

From §4.7 (quoted rules), with the Jane lever:

| pathology | lever (Ender → Jane) | rule |
|---|---|---|
| broken anchor (a lever the environment lacks; constant bias) | `exam-calibration` | "RECALIBRATE ... so the exam measures the student again ... not making the exam easier for the current champion". Smallest fix the evidence supports; version +1; a measured `reason` per window; if the honest fix is an environment repair, say so and mark the calibration interim |
| coverage gap / too easy | `simulation` → `scenarios` (additive) | "making the exam more realistic, never easier"; "Do not design scenarios that are unwinnable ... or trivially maxable ... The point is discrimination" |
| objective mis-weights real value | `scoring` (propose-only for Jane) | "the most reward-hack-prone surface ... the gates around you assume you will try to cheat"; tighten-only; reference-run orderings preserved |
| selection rule impossible near the ceiling / noise > headroom | `promotion-policy` | cite the measured evidence; the lower bound stays strictly positive; "Never propose flat margins, zero or negative gains, comparisons across exam digests, held-out or judge changes, or runtime overrides" |
| saturated fitness | new lineage plus a governed fitness change | L20 moved the fitness to the rubric panel and kept the lane composite as a hard gate ("A lane exam no longer separates candidates") |
| bimodal / racy scenario | exam redesign before freeze | L18 "race-free re-time"; L19 dropped one-ended scenarios that were bimodal; every scenario must be "learnable", shown by a scripted rule reaching best known |
| held-out saturated or spent | rotate it into dev; draw fresh sealed sets that scripted policies score alike | L20 and L21 launch evidence; for Jane the Vault draws them |
| a variant everyone fails or passes | `variants` | severity is never tuned on results: a profile that no arm can survive (or every arm survives) is a calibration defect, fixed between lineages from physics and lab observation |
| the pipeline mis-measures | `pipeline` (PRs) | CI green, revert bundle; a change that alters what is measured is an exam change |

### Pre-freeze exam-design protocol (L18–L19)

1. Search candidate scenarios cheaply with a doctrine proxy (the champion's rules applied literally) and
   scripted baselines (including a rule that proves the skill can be learned). For Jane the cheap tier
   is the scripted mainline and the full teacher on arch-bench lanes.
2. Probe the incumbent with a few real runs.
3. Keep scenarios where the incumbent matches the proxy and headroom exists.
4. Make the guard pull the other way (decoys, so an overfit rule fails).
5. Never probe held-out.
