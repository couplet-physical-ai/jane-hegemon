// node --test pack/test/toplines.test.ts  (L13: OVERALL / STATIC / DYNAMICS parts and gates, pack/toplines.ts; Node >= 22.18)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type { PromotionRule, RunScore } from "../../../hegemon/core/pack.ts";
import { compare, ruleObjective } from "../../../hegemon/core/stats.ts";
import { buildExam, devRepsOf, dynRegressionGateFor, janeGate, loadExamFile, partsFor, promotionFor, regressionGateFor } from "../pack.ts";
import { B8_INPUTS, dynOn, PART, partVoid, plannedByPart, staticNodeOf, staticView, topLineGate, topLineGuard, topLineReport,
  topLineRule, topLines, topLineTols } from "../toplines.ts";
import { baseline } from "./toplines-baseline.ts";
import { gateKind } from "../components.ts";
import { allExamsSkip, examSkip } from "./withheld.ts";

const REPO = join(import.meta.dirname, "..", "..");
const EXAMS = join(REPO, "pack", "exams");
const PROMO = JSON.parse(readFileSync(join(REPO, "pack", "promotion.json"), "utf8"));

// placeholders only: the real values come from the noise measurement (l13-build.md B8)
const PLAN = { tol_kd: 0.111, tol_kd_heldout: 0.122, tol_static: 0.033, tol_static_heldout: 0.044, tol_dynamics: 0.111,
  tol_dynamics_heldout: 0.122, guard_tol_static: 0.05, guard_tol_dynamics: 0.07 };
const DYN = {
  tasks: {
    T1390: { conditions: ["nominal", "v:lat20"], profiles: ["reg", "hard"], guard_profiles: ["reg"], category: "roll-stop", task_type: "trap" },
    T1391: { conditions: ["nominal"], profiles: ["reg"], category: "roll-stop", task_type: "zone" },
  },
  reps: 3,
  regression: { scenarios: ["T1391/nominal/reg"], reps: 4 },
  plan: PLAN,
};
const l12 = () => loadExamFile(join(EXAMS, "lineage-12.json"));
const withDyn = (plan: Record<string, unknown> = PLAN) => ({ ...l12(), dynamics: { ...DYN, plan } });

test("no dynamics cells: every exam's parts, exam, reps, gates and numbers are exactly the base commit's (e2bb06b2)", { skip: allExamsSkip() || examSkip(12) }, async () => {
  const want = JSON.parse(readFileSync(join(import.meta.dirname, "fixtures", "toplines-static-baseline.json"), "utf8"));
  const got = JSON.parse(JSON.stringify(await baseline(REPO)));
  assert.deepEqual(Object.keys(got).sort(), Object.keys(want).sort());
  for (const f of Object.keys(want)) assert.deepEqual(got[f], want[f], f);
  // the parts are still known / first_time, 1/2 each, with the freeze's tolerances
  assert.deepEqual(Object.keys(want["lineage-12.json"].parts), ["known", "first_time"]);
});

test("an empty dynamics block is no dynamics: the very same objects", { skip: examSkip(12) }, () => {
  const e = { ...l12(), dynamics: { tasks: {} } };
  assert.equal(dynOn(e), false);
  assert.deepEqual(buildExam(e), buildExam(l12()));
  assert.deepEqual(partsFor(e), partsFor(l12()));
  assert.deepEqual(promotionFor(e, PROMO), promotionFor(l12(), PROMO));
  assert.equal(dynRegressionGateFor(e), undefined);
  assert.equal(topLineTols(e), undefined);
  assert.deepEqual(topLineReport([], e, () => null), []);
});

test("with dynamics cells: static_known 1/4 (bar), static_first_time 1/4 (opaque), dyn_known 1/2 and their tolerances", { skip: examSkip(12) }, () => {
  const e = withDyn();
  const p = partsFor(e) as Record<string, { weight: number; tol: number; heldoutTol: number; bar?: boolean; opaque?: boolean }>;
  const ft = l12().first_time?.plan as { tol_k: number; tol_f: number; tol_k_heldout: number; tol_f_heldout: number };
  assert.deepEqual(p, {
    static_known: { weight: 0.25, tol: ft.tol_k, heldoutTol: ft.tol_k_heldout, bar: true },
    static_first_time: { weight: 0.25, tol: ft.tol_f, heldoutTol: ft.tol_f_heldout, opaque: true },
    dyn_known: { weight: 0.5, tol: 0.111, heldoutTol: 0.122 },
  });
  assert.equal(Object.values(p).reduce((s, x) => s + x.weight, 0), 1);
  assert.ok(!("dyn_first_time" in p), "no first-time dynamics part in L13");
  const rule = promotionFor(e, PROMO) as { parts: unknown; weighting: string };
  assert.deepEqual(rule.parts, p);
  assert.equal(rule.weighting, "scenario");
  // without a frozen first-time block: STATIC = K_S, 1/2 + 1/2, K_S takes the STATIC top-line's tolerance
  const { first_time: _f, ...noFt } = e;
  assert.deepEqual(partsFor(noFt as typeof e), {
    static_known: { weight: 0.5, tol: 0.033, heldoutTol: 0.044, bar: true }, dyn_known: { weight: 0.5, tol: 0.111, heldoutTol: 0.122 } });
});

test("the B8 tolerances are named inputs: a missing or null one refuses the rule (never a default)", { skip: examSkip(12) }, () => {
  for (const k of B8_INPUTS) {
    const plan: Record<string, unknown> = { ...PLAN, [k]: null };
    const e = withDyn(plan);
    assert.throws(() => { partsFor(e); topLineTols(e); }, new RegExp(`dynamics\\.plan\\.${k} is null.*B8`));
  }
  assert.throws(() => partsFor({ ...l12(), dynamics: { tasks: DYN.tasks } }), /dynamics\.plan\.tol_kd is null/);
});

test("the exam: dynamics dev and guard scenarios join, their reps and the expected dev count", { skip: examSkip(12) }, () => {
  const base = buildExam(l12()), x = buildExam(withDyn());
  const dd = ["T1390/nominal/reg", "T1390/nominal/hard", "T1390/v:lat20/reg", "T1390/v:lat20/hard", "T1391/nominal/reg"];
  assert.deepEqual(x.dev, [...base.dev, ...dd]);
  assert.deepEqual(x.guard, [...base.guard, "T1390/nominal/reg", "T1390/v:lat20/reg"]);
  assert.equal(devRepsOf(withDyn(), "T1390/nominal/reg"), 3);
  assert.equal(devRepsOf(withDyn(), "T1391/nominal/reg"), 4, "a dynamics regression scenario runs its own reps");
  assert.equal(x.expected?.dev, (base.expected?.dev as number) + 4 * 3 + 4);
  // the static scenarios keep their reps
  for (const s of base.dev) assert.equal(devRepsOf(withDyn(), s), devRepsOf(l12(), s), s);
  // the static regression gate is the static one; the dynamics one has its own scenarios and allowance
  assert.deepEqual(regressionGateFor(withDyn()), regressionGateFor(l12()));
  assert.deepEqual(dynRegressionGateFor(withDyn()), { scenarios: ["T1391/nominal/reg"], maxLostPer28: 3, unit: 2,
    planned: { dev: 1 * 4 * 2, heldout: 1 * l12().reps * 2 } });
});

// ---------------------------------------------------------------- synthetic arms
const R = (s: string, rep: number, score: number, part: string, metrics: Record<string, number> = {}, valid = true): RunScore =>
  ({ scenarioId: s, rep, runId: `g1-c-dev:${s}#${rep}`, score, valid, part, metrics });
const arm = (o: { ks: number; fs: number; kd: number }, n = 8) => {
  const rs: RunScore[] = [];
  for (let i = 0; i < n; i++) {
    for (let rep = 0; rep < 4; rep++) {
      rs.push(R(`P4a/c${i}/reg`, rep, rep < o.ks * 4 ? 1 : 0, PART.SK, { strict: 1, success_on: 1, llm_calls_on: 1 }));
      rs.push(R(`T901/c${i}/reg`, rep, rep < o.fs * 4 ? 1 : 0, PART.SF, { success_on: 1, llm_calls_on: 1 }));
      rs.push(R(`T1390/c${i}/reg`, rep, o.kd, PART.DK, { night_scores: [o.kd, o.kd] }));
    }
  }
  return rs;
};
const RULE = (examSkip(12) ? {} : { ...PROMO, weighting: "scenario", parts: partsFor(withDyn()) }) as unknown as PromotionRule;

test("the core's objective is 1/4 K_S + 1/4 F_S + 1/2 K_D, OVERALL = 1/2 STATIC + 1/2 DYNAMICS (no core change)", { skip: examSkip(12) }, () => {
  const rs = arm({ ks: 0.75, fs: 0.5, kd: 0.2 });
  assert.ok(Math.abs(ruleObjective(rs, RULE) - (0.25 * 0.75 + 0.25 * 0.5 + 0.5 * 0.2)) < 1e-12);
  const t = topLines(rs);
  assert.deepEqual([t.ks, t.fs], [0.75, 0.5]);
  assert.ok(Math.abs((t.kd as number) - 0.2) < 1e-12);
  assert.ok(Math.abs((t.static as number) - 0.625) < 1e-12 && t.dynamics === t.kd);
  assert.ok(Math.abs((t.overall as number) - ruleObjective(rs, RULE)) < 1e-12);
  // each top-line's own rule: STATIC 1/2 + 1/2, DYNAMICS 1
  assert.deepEqual(Object.fromEntries(Object.entries(topLineRule(RULE, "static").parts ?? {}).map(([k, v]) => [k, v.weight])),
    { static_known: 0.5, static_first_time: 0.5 });
  assert.deepEqual(Object.fromEntries(Object.entries(topLineRule(RULE, "dynamics").parts ?? {}).map(([k, v]) => [k, v.weight])),
    { dyn_known: 1 });
});

const OPTS = () => ({ regression: regressionGateFor(withDyn()), topLines: { rule: RULE, tols: topLineTols(withDyn()) as NonNullable<ReturnType<typeof topLineTols>>,
  dynRegression: dynRegressionGateFor(withDyn()) } });

test("janeGate: today's gates on the static half only; dynamics has none of the L2-on / LLM / strict gates", { skip: examSkip(12) }, () => {
  const inc = arm({ ks: 0.75, fs: 0.5, kd: 0.4 });
  const cand = arm({ ks: 0.75, fs: 0.5, kd: 0.4 }).map((r) => (r.part === PART.DK
    ? { ...r, metrics: { ...r.metrics, strict: 0, success_on: 0, llm_calls_on: 99, l1_ms_p95: 900 } } : r));
  assert.deepEqual(janeGate(cand, inc, { split: "dev", phase: "selection" }, OPTS()), []);
  // a static collapse is today's reason, word for word
  const bad = cand.map((r) => (r.part === PART.SK ? { ...r, metrics: { ...r.metrics, strict: 0 } } : r));
  const want = janeGate(staticView(bad), staticView(inc), { split: "dev", phase: "selection" }, { regression: regressionGateFor(l12()) });
  assert.ok(want.length === 1 && /^strict success/.test(want[0]));
  assert.deepEqual(janeGate(bad, inc, { split: "dev", phase: "selection" }, OPTS()), want);
  // tagged runs without the top-line options: the gate refuses (never judges half the exam)
  assert.throws(() => janeGate(cand, inc, { split: "dev", phase: "selection" }, {}), /no top-line gate/);
  // staticView maps back to the old names and drops dynamics
  const v = staticView(cand);
  assert.deepEqual([...new Set(v.map((r) => r.part))].sort(), ["first_time", "known"]);
  const plain = [R("P4a/x/reg", 0, 1, "known")];
  assert.equal(staticView(plain), plain, "rows without top-line parts: the very array");
});

test("per-top-line non-inferiority: a DYNAMICS loss beyond tol fails even when OVERALL rises; STATIC likewise", { skip: examSkip(12) }, () => {
  const inc = arm({ ks: 0.5, fs: 0.5, kd: 0.5 });
  const dynDrop = arm({ ks: 1, fs: 1, kd: 0.3 });   // OVERALL +0.15, DYNAMICS -0.2
  assert.ok(compare(dynDrop, inc, RULE).objective.delta > 0);
  const r = topLineGate(dynDrop, inc, RULE, OPTS().topLines.tols, "dev");
  assert.equal(r.length, 1);
  assert.match(r[0], /^top-line DYNAMICS lower bound -0\.2 <= -0\.111/);
  assert.ok(janeGate(dynDrop, inc, { split: "dev", phase: "selection" }, OPTS()).some((x) => x.startsWith("top-line DYNAMICS")));
  const statDrop = arm({ ks: 0.25, fs: 0.5, kd: 1 });
  assert.match(topLineGate(statDrop, inc, RULE, OPTS().topLines.tols, "dev").join(";"), /^top-line STATIC lower bound/);
  assert.deepEqual(topLineGate(arm({ ks: 0.5, fs: 0.5, kd: 0.45 }), inc, RULE, OPTS().topLines.tols, "dev"), [], "within tol");
  // held-out uses the held-out tolerances
  const t = { ...OPTS().topLines.tols, dynamicsHeldout: 0.25 };
  assert.deepEqual(topLineGate(dynDrop, inc, RULE, t, "heldout"), []);
  // a top-line with no runs in an arm is named, never silently passed
  assert.match(topLineGate(dynDrop.filter((x) => x.part !== PART.DK), inc, RULE, OPTS().topLines.tols, "dev").join(";"), /DYNAMICS: no paired runs/);
});

test("regression allowance per top-line: dynamics losses never spend the static allowance, and fail on their own", { skip: examSkip(12) }, () => {
  const inc = arm({ ks: 0.5, fs: 0.5, kd: 0.5 });
  const g = dynRegressionGateFor(withDyn()) as NonNullable<ReturnType<typeof dynRegressionGateFor>>;
  const regInc = [R("T1391/nominal/reg", 0, 1, PART.DK, { night_scores: [1, 1] }), R("T1391/nominal/reg", 1, 1, PART.DK, { night_scores: [1, 1] })];
  const regCand = regInc.map((r) => ({ ...r, score: 0, metrics: { night_scores: [0, 0] } }));
  const reasons = janeGate([...inc, ...regCand], [...inc, ...regInc], { split: "dev", phase: "selection" }, OPTS());
  // 2 cells x 2-night unit = 4 lost > 3 x 8 / 28 allowed
  assert.ok(reasons.some((x) => /^DYNAMICS: regression: net 4 lost/.test(x)), reasons.join("; "));
  assert.ok(Math.abs((g.maxLostPer28 * (g.planned.dev as number)) / 28 - 6 / 7) < 1e-12);
  // the static regression gate sees none of them
  assert.ok(!reasons.some((x) => /^regression:/.test(x)));
});

test("guard per top-line: STATIC and DYNAMICS each against the incumbent minus its own tolerance", () => {
  const tols = { guardStatic: 0.05, guardDynamics: 0.07 };
  const inc = arm({ ks: 0.75, fs: 0, kd: 0.5 }).filter((r) => r.part !== PART.SF);
  assert.deepEqual(topLineGuard(arm({ ks: 0.75, fs: 0, kd: 0.44 }).filter((r) => r.part !== PART.SF), inc, tols).reasons, []);
  const r = topLineGuard(arm({ ks: 1, fs: 0, kd: 0.42 }).filter((x) => x.part !== PART.SF), inc, tols);
  assert.deepEqual(r.reasons, ["guard DYNAMICS 0.4200 < incumbent 0.5000 - 0.07"]);
  assert.match(topLineGuard(inc.filter((x) => x.part !== PART.DK), inc, tols).lines.join(";"), /guard DYNAMICS: no guard runs/);
});

test("P-14: a part that lost more than 10 % of its planned scenarios voids; 10 % exactly does not", { skip: examSkip(12) }, () => {
  const planned = plannedByPart([...Array.from({ length: 10 }, (_, i) => `T1390/c${i}/reg`), "P4a/a/reg", "T901/a/reg"], withDyn(),
    (s) => s.startsWith("T901/"));
  assert.deepEqual(planned, { static_known: ["P4a/a/reg"], static_first_time: ["T901/a/reg"],
    dyn_known: Array.from({ length: 10 }, (_, i) => `T1390/c${i}/reg`) });
  const all = Object.values(planned).flat().map((s) => R(s, 0, 1, "x"));
  assert.equal(partVoid(planned, all, all), null);
  const one = all.map((r) => (r.scenarioId === "T1390/c0/reg" ? { ...r, valid: false } : r));
  assert.equal(partVoid(planned, one, all), null, "1 of 10 = 10 %: not more than 10 %");
  const two = one.map((r) => (r.scenarioId === "T1390/c1/reg" ? { ...r, valid: false } : r));
  assert.equal(partVoid(planned, all, two), "P-14 per-part void: part dyn_known lost 2 of 10 planned scenarios (> 10 %)");
  // a static part is judged on its own planned count (1 of 1 lost)
  assert.match(partVoid(planned, all.filter((r) => r.scenarioId !== "P4a/a/reg"), all) as string, /part static_known lost 1 of 1/);
});

test("report: OVERALL / STATIC / DYNAMICS, then each top-line by category and task type; aggregates only", { skip: examSkip(12) }, () => {
  const e = withDyn();
  const rs = arm({ ks: 0.75, fs: 0.5, kd: 0.2 }).map((r) => (r.scenarioId.startsWith("T1390/c7") ? { ...r, scenarioId: r.scenarioId.replace("T1390", "T1391") } : r));
  const ref = arm({ ks: 0.5, fs: 0.25, kd: 0.1 });
  const lines = topLineReport(rs, e, (s) => (s.startsWith("P4a/") ? { category: "pick-and-place", taskType: "pick-and-place" }
    : { category: "insertion and assembly", taskType: "insertion and assembly" }), ref);
  const txt = lines.join("\n");
  assert.match(txt, /^OVERALL {3}0\.41[23] {3}ref 0\.23[78] {3}Δref \+0\.175/m);
  assert.match(txt, /^STATIC {4}0\.625 {3}ref 0\.375/m);
  assert.match(txt, /^DYNAMICS {2}0\.200 {3}ref 0\.100 .*\(K_D 0\.200\) {3}\[H2, tracker, PhysX 960 Hz\]/m);
  assert.match(txt, /\| roll-stop \| trap \| 0\.200 \| - \| 0\.200 \| 0\.100 \| \+0\.100 \| 7 \| 100 \|/);
  assert.match(txt, /\| roll-stop \| zone \| 0\.200 \| - \| 0\.200 \| - \| - \| 1 \| 100 \|/);
  assert.match(txt, /\| pick-and-place \| pick-and-place \| 0\.750 \| - \|/);
  assert.ok(!/T1390|T1391|T901|P4a/.test(txt), "no task id or scenario id in the report");
  // the static node of the old suite is the family (D99)
  assert.deepEqual(staticNodeOf("P4a/nominal/reg", l12()), { category: "pick-and-place", taskType: "pick-and-place" });
});

test("the effect ledger names the new gate reasons (gateKind); today's names unchanged", () => {
  assert.equal(gateKind("part dyn_known lower bound -0.2 <= -0.111 (delta -0.2)"), "K_D non-inferiority");
  assert.equal(gateKind("part static_first_time lower bound -0.2 <= -0.12 (delta -0.2)"), "F_S non-inferiority");
  assert.equal(gateKind("part known lower bound -0.2 <= -0.04 (delta -0.2)"), "K non-inferiority");
  assert.equal(gateKind("top-line DYNAMICS lower bound -0.2 <= -0.111 (delta -0.2)"), "DYNAMICS non-inferiority");
  assert.equal(gateKind("top-line STATIC: no paired runs"), "STATIC non-inferiority");
  assert.equal(gateKind("DYNAMICS: regression: net 4 lost (4 lost, 0 won) of 4 paired cell-nights"), "DYNAMICS regression");
  assert.equal(gateKind("regression: net 4 lost"), "regression");
  assert.equal(gateKind("P-14 per-part void: part dyn_known lost 2 of 10 planned scenarios (> 10 %)"), "per-part void");
  assert.equal(gateKind("guard DYNAMICS 0.4200 < incumbent 0.5000 - 0.07"), "top-line guard");
});
