# Decisions log

The decisions in the [architecture](../architecture/index.md) (draft v1, Nov 16, 2026, Feads epic
`robot-cdc`), one per entry, ADR-style: what was decided, why, and what it costs. Status uses the house
proposal lifecycle words; every entry is **accepted** as part of draft v1 unless it says otherwise. A
decision changes only by a new entry that supersedes it; old entries are never deleted.

| # | decision | status |
|---|---|---|
| [D1](#d1-reuse-the-hegemon-core-as-is-jane-is-a-pack) | Reuse the hegemon core as is; Jane is a pack | accepted |
| [D2](#d2-jane-is-one-phi-harness-with-two-skills) | Jane is one phi harness with two skills | accepted |
| [D3](#d3-models-jane-opus-55-high-hegemon-opus-55-xhigh-never-fable) | Models: Jane Opus 5.5 `high`, Hegemon Opus 5.5 `xhigh`, never Fable | accepted, **open risk** |
| [D4](#d4-hegemon-climbs-how-jane-learns-not-what-jane-learned) | Hegemon climbs how Jane learns, not what Jane learned | accepted |
| [D5](#d5-a-candidate-is-scored-after-its-own-night-of-dreaming) | A candidate is scored after its own night of dreaming | accepted |
| [D6](#d6-fitness-referee-ground-truth-plus-autonomy-and-llm-calls-gates-on-safety-and-latency) | Fitness: referee ground truth + autonomy + LLM calls; gates on safety and latency | accepted |
| [D7](#d7-scenarios-are-data-each-compiled-regular-and-hard) | Scenarios are data, each compiled regular and hard | accepted |
| [D8](#d8-build-the-missing-interference-knobs-first-as-world-side-perturbations) | Build the missing interference knobs first, world-side only | accepted |
| [D9](#d9-four-splits-and-a-separate-vault) | Four splits and a separate Vault | accepted |
| [D10](#d10-one-statistic-for-gate-and-final) | One statistic for gate and final | accepted |
| [D11](#d11-jane-never-learns-it-is-in-a-simulation-the-veil) | Jane never learns it is in a simulation (the Veil) | accepted |
| [D12](#d12-a-clean-digital-twin-for-rehearsal-a-messier-floor) | A clean digital twin for rehearsal; a messier floor | accepted |
| [D13](#d13-real-feads-work-orders-on-jane-floor-fail-open) | Real Feads work orders on `jane-floor`, fail open | accepted |
| [D14](#d14-three-new-instrument-domains-variants-veil-pipeline) | Three new instrument domains: `variants`, `veil`, `pipeline` | accepted |
| [D15](#d15-hegemon-owns-a-quota-bound-tag-owned-gpu-fleet) | Hegemon owns a quota-bound, tag-owned GPU fleet | accepted; tenancy superseded by D18 |
| [D16](#d16-only-real-work-moves-in-the-console) | Only real work moves in the console | accepted |
| [D17](#d17-this-repo-is-separate-from-physical-ai-lab) | This repo is separate from physical-ai-lab | accepted |
| [D18](#d18-gpus-are-shared-we-need-cycles-not-exclusivity) | GPUs are shared; we need cycles, not exclusivity | accepted |

## D1. Reuse the hegemon core as is; Jane is a pack

**Decision.** Use `Exowatt-Labs/hegemon` core unchanged (`node ~/src/hegemon/core/cli.ts run --pack
./pack …`); the Jane-specific parts are a pack: `evaluate.ts`, `dossier.ts`, `lint.ts`, `exam.json`,
`promotion.json` and the domain skills.
**Why.** The core already gives the drafter, gates, ledger, revert bundles, spend and the held-out
discipline, and it ran on robots twice (dodo).
**Costs.** The pack must add what the core dropped: parallel evaluation, per-run events, the missing ledger
emits, a console feed.

## D2. Jane is one phi harness with two skills

**Decision.** Jane is a phi harness on Opus 5.5 `high` with **realtime** (L2, beside Jev) and
**crystallizer** (L3, "dreaming" between shifts). The harness replaces today's hand-run
`L3_BRIEF.md` and the missing `loop.py`.
**Why.** One agent that both handles the floor and learns from it; L2 calls become L1 code and judges.
**Costs.** Jane realtime is an Opus-speed L2 path (seconds) that does not exist in code yet; the clock
policy (what the world does while Jane thinks) becomes an exam knob.

## D3. Models: Jane Opus 5.5 high, Hegemon Opus 5.5 xhigh, never Fable

**Decision.** Jane on Opus 5.5 at `high`; Hegemon (agent in charge and drafter) on Opus 5.5 at `xhigh`.
Fable never drafts or writes code.
**Open risk.** The hegemon core drafts at `high` because `xhigh` drafts came back `content_filtered` on
Bedrock (L21; lineages 15–21 per the site-EMS evidence). Hegemon runs at `xhigh` as asked; **the first
smoke test checks that**; a filtered draft is re-sent, never "repaired blind". If `xhigh` keeps
filtering, a new entry decides the fallback; this one does not pre-decide it.

## D4. Hegemon climbs how Jane learns, not what Jane learned

**Decision.** Student domains are Jane's harness: two SKILL.md files, harness config (escalation,
budgets), crystallizer recipe. Hegemon never writes the L1 library `rK.py`, reflexes or judge models.
**Why.** The library is Jane's own output; writing it for Jane would hand the student the answers.

## D5. A candidate is scored after its own night of dreaming

**Decision.** Each candidate runs a full Jane round: day shifts on train (L2 on) → crystallizer night →
dev L2-on and L2-off → guard. All candidates dream on the same train pool and are scored on the same dev
cells (paired).
**Why.** How well Jane learns is the thing Hegemon improves.
**Costs.** One round ≈ 400–500 shifts ≈ 40–50 box-hours; throughput is the binding constraint.

## D6. Fitness: referee ground truth plus autonomy and LLM calls; gates on safety and latency

**Decision.** Fitness = referee ground truth (success, strict) + autonomy (success with L2 off) + LLM
calls per episode; gates on safety events and latency. The headline bar stays E1.4: ≥ 93/105 on the P4a
validation pool with no LLM at run time. Every round: LLM calls down, skills up, success holds or rises.
**Why.** The referee reads only ground truth (Covenant §6); Ender's lesson that a saturated fitness needs
a second axis is built in from the start.

## D7. Scenarios are data, each compiled regular and hard

**Decision.** A scenario is task × scene seed × start state × event timeline, authored additively by
Hegemon, each with a checkable expectation and a learnability proof. Each compiles twice: regular and
hard, applied identically to every arm. Severity is set before the lineage from physics and lab
observation, never tuned on results.

## D8. Build the missing interference knobs first, as world-side perturbations

**Decision.** Reuse chaos v1/v2 (58 conditions) through the arch-bench seam; build first: L2 path faults
(injected by the Veil proxy), actuation transport, proprioception, depth faults, optics, session drift,
appearance. Never as limits in robot or sim models.
**Why.** Today L2 latency is whatever the real gateway did, so runs are not paired; all sensing faults
are camera-only; drift is per-episode only.

## D9. Four splits and a separate Vault

**Decision.** Train (940000+, Jane's crystallizer only) / dev (930000+, selection; never reaches the
crystallizer) / guard (separate 930xxx block, opposite-pulling decoys, pass/fail only) / held-out
(950000+ proof, 900000+/910000+/920000+ bake-off; nobody until `final`). Held-out lives in a separate
Vault process with its own SSE-KMS S3 prefix and key, released only against the pre-registered
`ADOPTION-RULE.md` hash; held-out runs land where the crystallizer cannot read (filesystem permissions).
Once per lineage; spent held-out rotates into dev.

## D10. One statistic for gate and final

**Decision.** Paired, scenario-stratified bootstrap, 4000 resamples, seed 7, one-sided 90 % lower
bound > 0, plus Jane's exact sign test reported alongside, for both the gate and the final.
**Why.** Hegemon dodo round 2: the gate used a one-sided lower bound (+0.01) and the final a two-sided
CI90 (−0.021) on the same data.

## D11. Jane never learns it is in a simulation (the Veil)

**Decision.** Every Jane-facing byte passes the Veil: map (seeds → work orders, episodes → shifts, sim
time → wall clock, stations → lab names, conditions → nothing), scrub (the known leaks), lint (forbidden
vocabulary, fail closed), and a canary probe shift that fails the lineage before spend. Hegemon's
drafter is linted the same way.
**Why.** Ender's unawareness was partial (its task suffix named the judge); Jane's must be total.
**State.** The vocabulary and the CI lint over `jane/` are live in this repo; the proxy and canary are not
built.

## D12. A clean digital twin for rehearsal; a messier floor

**Decision.** The crystallizer rehearses its new library on the **digital twin**, a tool a real lab would
have too, clean and labelled as a twin. The "real" floor gets the realism layer (noise, lag, drift).
"Twin" is forbidden vocabulary everywhere except inside the rehearsal tool.
**Why.** Reality being dirtier than the twin is what Jane would expect, so the gap itself does not reveal
the simulation.
**In the repo.** `veil/allow.txt` permits exactly "digital twin" in `jane/skills/crystallizer/`.

## D13. Real Feads work orders on jane-floor, fail open

**Decision.** Jane receives work orders and reports outcomes on a dedicated Feads board (`jane-floor`);
Hegemon (as "lab ops") files them. Calls are async and fail open; one summary per shift, not per
attempt; a Feads outage never pauses a lane.

## D14. Three new instrument domains: variants, veil, pipeline

**Decision.** Exam repair keeps Ender's four (`exam-calibration`, `scenarios` (was `simulation`,
additive), `scoring`, `promotion-policy`) and adds `variants` (interference profiles), `veil`
(tighten-only) and `pipeline` (PRs to the harness itself). All are instruments: proposed and applied
between lineages, never selected by the score they define.

## D15. Hegemon owns a quota-bound, tag-owned GPU fleet

**Decision.** N GPU lanes across a fleet sized to quota, run by a controller Hegemon owns. It packs lanes
onto what the quota allows, keeps every box tagged with an owner and `exowatt:shutoff-at`, stops idle
boxes, and never touches a box it did not launch. It never requests quota and never spends without
Felipe's go and `--max-usd`.
**Runbook.** [GPU fleet](../infra/gpu-fleet.md).
**Superseded in part by [D18](#d18-gpus-are-shared-we-need-cycles-not-exclusivity)** (Nov 16, 2026): boxes are
shared, not exclusive. Ownership still gates every lifecycle change (start, stop, terminate, re-tag).

## D16. Only real work moves in the console

**Decision.** Every record carries `{ts, lineage, gen, examDigest}`; events from the hegemon set plus
`shift-*`, `dream-*`, `fleet`, `veil-violation`. Only real work animates.
**State.** Console not built (Feads `robot-wlj`).

## D17. This repo is separate from physical-ai-lab

**Decision.** `Exowatt-Labs/jane-hegemon` holds the pack, Jane's harness, the Veil, the Vault, stage and
the fleet. `physical-ai-lab` stays the home of Jane's L1 library, Jev and arch-bench; evals go through
arch-bench / `learning.eval` (Collin's harness of record) via published CLIs only.

## D18. GPUs are shared; we need cycles, not exclusivity

**Date.** Nov 16, 2026. **Decided by.** Felipe: "our GPUs are shared — it's OK to share as long as we are
still getting cycles in."
**Decision.** Shared tenancy replaces the exclusive-box model of D15:

- Co-tenancy is normal, not an error. Another user's GPU process, an ssh user or a DCV desktop on a box doesn't
  fail the health gate and doesn't block our lanes there. We don't evict anyone: no killing or disabling other
  users' processes, services or sessions. The AMI's autostarted Isaac units are stopped on our own boxes only
  when they're provably idle.
- Capacity, not exclusivity: lanes per box = what fits in free vCPU and free GPU memory right now, measured on
  every probe.
- Throughput is the signal. A box is starved when our lanes make < 50 % of their expected rate for 15 min.
  Then lanes move elsewhere or capacity is added; the other tenant keeps the box.
- Our lanes may run on shared boxes we don't own (an opt-in guest pool, empty by default) as a non-mutating
  guest: ssh in, run under our own dir, clean up only our own processes.
- Lifecycle safety is unchanged: the controller starts, stops, terminates and re-tags only boxes it owns
  (controller tag + state file + deny-list). A box we own that another tenant is actively using isn't
  stopped: our lanes stop, the box stays up for them, the deferral is recorded, and it still auto-offs on its
  shutoff tag. Idle means no work from anyone.

**Why.** The GPUs are a shared Exowatt pool and quota is the binding constraint. Waiting for an empty box, or
clearing one, wastes cycles we could use and breaks other people's work. What we need is progress on our lanes.
**Costs.** Throughput per lane varies with the neighbours, so results are paired only within one GPU class and
starvation has to be measured, not assumed. Lanes have to report progress (`~/jane-lanes/<lane>/progress`). A box
we own can stay up after `down` until its shutoff tag while someone else works on it.
**In the repo.** `fleet/share.py`, `fleet/health.py` (probe, idle-only autostart cleanup, stop-our-lanes),
`ops.observe`, `guard.guest_reason`; runbook [GPU fleet → Shared GPUs](../infra/gpu-fleet.md#shared-gpus).
