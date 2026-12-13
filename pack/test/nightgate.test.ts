// node --test pack/test/nightgate.test.ts  (D122 items 3-4, exam key `night_gate`; worker era2-l11-gate): the pooled
// baseline, the night term (hand-computed bounds), n != m, D113 for n nights (fail closed), the regression gate's mean form
// and its equivalence with today's index pairing at n = m. Node >= 22.18, no deps; nothing here starts a round.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import type { PromotionRule, RunScore } from "../../../hegemon/core/pack.ts";
import { compare } from "../../../hegemon/core/stats.ts";
import { armNights, baselineStatus, compareRaw, driftCheck, type NightGate, nightGateDecision, nightGateFor, nightGateFromGenProblems,
  nightTerm, nightVerdict, normInv, offsetOf, pooledBaseline, repeatPositions } from "../nightgate.ts";
import { regressionAllowed, regressionGateFor, regressionNet } from "../pack.ts";

const G: NightGate = { sigmaN: 0.02, repeatNights: 2, minBaselineNights: 4, minCandidateNights: 2, maxBaselineDrift: 0.05, driftVoid: false,
  repeatAll: false };
const RULE = { confidence: 0.9, resamples: 400, seed: 7, guardTol: 0.05, plateau: 3, paired: true, weighting: "scenario" } as PromotionRule;
const close = (a: number, b: number, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b} (±${eps})`);

/** rows of one arm: `vals(s, rep)` gives its per-night values (null = that night's cell not valid) */
function arm(tag: string, scen: string[], reps: number, vals: (s: string, rep: number) => (number | null)[], extra: Record<string, number> = {}): RunScore[] {
  return scen.flatMap((s) => [...Array(reps).keys()].map((rep) => {
    const ns = vals(s, rep);
    const valid = ns.every((x) => x !== null);
    const xs = ns.filter((x): x is number => x !== null);
    return { scenarioId: s, rep, runId: `${tag}:${s}#${rep}`, valid, score: valid ? xs.reduce((a, b) => a + b, 0) / xs.length : 0,
      metrics: { nights: ns.length, night_scores: ns as unknown as number, ...extra } } as RunScore;
  }));
}
const SC = ["a/x/reg", "b/x/reg", "c/x/reg", "d/x/reg", "e/x/reg"];

test("normInv: the rule's z (D122: 1.2816 at 0.9)", () => {
  close(normInv(0.9), 1.2815516, 1e-6);
  close(normInv(0.95), 1.6448536, 1e-6);
  close(normInv(0.1), -1.2815516, 1e-6);
});

test("night term, hand-computed (jh-l11-nights section 4: lineage 9's 1e69 at n 2 / m 2, against stored and repeat; n 10 / m 12)", () => {
  // against the stored champion: SE = 0.015 / 1.2816 = 0.0117041; sqrt(0.0001370 + 0.02^2 * 1) = 0.0231730; x 1.2816 = 0.0296985
  close(nightTerm(0.030, 0.015, 2, 2, 1.2816, 0.02).lowerN, 0.0003015, 2e-7);
  // against the repeat: SE 0.0085830; sqrt(0.00007367 + 0.0004) = 0.0217639; x 1.2816 = 0.0278926 -> -0.0048926 (a fail)
  close(nightTerm(0.023, 0.012, 2, 2, 1.2816, 0.02).lowerN, -0.0048926, 2e-7);
  // D122's design: n 10 / m 12: SE 0.0062422; sigma term 0.0004 x 0.1833333 = 0.0000733; sqrt 0.0105971; -> +0.0064188
  close(nightTerm(0.020, 0.012, 10, 12, 1.2816, 0.02).lowerN, 0.0064188, 2e-7);
  // the term shrinks with n and m: the same cells pass at 10/12 and fail at 2/2
  assert.ok(nightTerm(0.020, 0.012, 2, 2, 1.2816, 0.02).lowerN < 0);
  assert.throws(() => nightTerm(0.02, 0.01, 0, 12, 1.2816, 0.02), /n, m >= 1/);
});

test("exam key: absent = undefined (today); malformed = throw; defaults", () => {
  assert.equal(nightGateFor({}), undefined);
  assert.throws(() => nightGateFor({ night_gate: {} }), /sigma_n/);
  assert.throws(() => nightGateFor({ night_gate: { sigma_n: "0.02" } }), /not a number/);
  assert.throws(() => nightGateFor({ night_gate: { sigma_n: 0.02, drift_void: true } }), /max_baseline_drift/);
  assert.deepEqual(nightGateFor({ night_gate: { sigma_n: 0.02 } }),
    { sigmaN: 0.02, repeatNights: 2, minBaselineNights: 10, minCandidateNights: 8, maxBaselineDrift: null, driftVoid: false, repeatAll: false });
  // era2-l11-gate-fix (item 5, provisional ruling): repeat_nights "all" = every stored night re-scored every generation
  const all = nightGateFor({ night_gate: { sigma_n: 0.02, repeat_nights: "all" } }) as NightGate;
  assert.equal(all.repeatAll, true);
  assert.deepEqual(repeatPositions(1, 10, all.repeatNights), [...Array(10).keys()]);
  assert.throws(() => nightGateFor({ night_gate: { sigma_n: 0.02, repeat_nights: "some" } }), /not a number/);
});

test("repeat positions rotate with the generation, (k*g + i) mod stored; all after a drift void", () => {
  assert.deepEqual(repeatPositions(1, 10, 2), [2, 3]);
  assert.deepEqual(repeatPositions(4, 10, 2), [8, 9]);
  assert.deepEqual(repeatPositions(5, 10, 2), [0, 1]);
  assert.deepEqual(repeatPositions(1, 3, 2), [2, 0]);
  assert.deepEqual(repeatPositions(1, 2, 2), [0, 1]);   // lineage 9's shape: every stored library
  assert.deepEqual(repeatPositions(3, 10, 2, true), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
});

test("pooled baseline: stored nights with the repeat's re-scored ones in their place, plus the null's; per-cell mean over m", () => {
  const stored = arm("g0-dev", SC, 2, (s, r) => [1, 0, 1, s === "a/x/reg" && r === 0 ? 0 : 1], { success_on: 0.5 });
  const repeat = arm("g1-champ-repeat", SC, 2, () => [1, 1]);   // re-scores stored nights 1 and 2
  const nul = arm("g1-null-dev", SC, 2, (s) => (s === "b/x/reg" ? [0, 0] : [1, 1]), { success_on: 1 });
  const p = pooledBaseline(stored, repeat, [1, 2], nul, "g1-pooled");
  assert.deepEqual([p.m, p.stored, p.nul, p.rows.length], [6, 4, 2, 10]);
  const a0 = p.rows.find((r) => r.scenarioId === "a/x/reg" && r.rep === 0) as RunScore;
  assert.deepEqual(a0.metrics?.night_scores, [1, 1, 1, 0, 1, 1]);   // night 1 (0) replaced by the repeat's 1
  close(a0.score, 5 / 6);
  close(Number(a0.metrics?.success_on), (0.5 * 4 + 1 * 2) / 6);   // night-weighted
  const b1 = p.rows.find((r) => r.scenarioId === "b/x/reg" && r.rep === 1) as RunScore;
  assert.deepEqual(b1.metrics?.night_scores, [1, 1, 1, 1, 0, 0]);
  assert.equal(b1.runId, "g1-pooled:b/x/reg#1");
});

test("pooled baseline fails closed: a missing night drops the cell; an arm with mixed night counts or a short repeat throws", () => {
  const stored = arm("g0-dev", SC, 2, () => [1, 1, 1, 1]);
  const repeat = arm("g1-champ-repeat", SC, 2, (s, r) => (s === "c/x/reg" && r === 1 ? [1, null] : [1, 1]));
  const nul = arm("g1-null-dev", SC, 2, (s, r) => (s === "d/x/reg" && r === 0 ? [null, 1] : [1, 1]));
  const p = pooledBaseline(stored, repeat, [0, 1], nul, "t");
  assert.equal(p.rows.length, 8);   // c#1 (repeat night not valid) and d#0 (null night not valid) are out
  assert.ok(!p.rows.some((r) => (r.scenarioId === "c/x/reg" && r.rep === 1) || (r.scenarioId === "d/x/reg" && r.rep === 0)));
  // a stored row carrying an invalid night value but marked valid: never pooled with a hole
  const holed = stored.map((r, i) => (i === 0 ? { ...r, metrics: { ...r.metrics, night_scores: [1, null, 1, 1] as unknown as number } } : r));
  assert.equal(pooledBaseline(holed, repeat, [2, 3], nul, "t").rows.length, 7);
  const mixed = [...stored.slice(1), ...arm("g0-dev", ["a/x/reg"], 1, () => [1, 1])];
  assert.throws(() => pooledBaseline(mixed, repeat, [0, 1], nul, "t"), /different night counts/);
  assert.throws(() => pooledBaseline(stored, repeat, [0, 1, 2], nul, "t"), /carries 2 night\(s\), the gate replaces 3/);
  assert.throws(() => pooledBaseline(stored, repeat, [3, 4], nul, "t"), /outside the 4 stored nights/);
  assert.equal(armNights([], "x"), 0);
});

// ---- the verdict on synthetic arms (a "part"-less exam: the objective is the scenario mean)
const many = [...Array(40).keys()].map((i) => `s${i}/x/reg`);
const bern = (seed: number) => {   // deterministic 0/1 draws
  let x = seed >>> 0;
  return (p: number) => {
    x = (x * 1664525 + 1013904223) >>> 0;
    return x / 2 ** 32 < p ? 1 : 0;
  };
};

test("n != m: the candidate's 10 nights against a 12-night pool (10 stored, 2 null); the term uses the counted n and m", () => {
  const rb = bern(3);
  const stored = arm("g0-dev", many, 4, () => [...Array(10)].map(() => rb(0.7)));
  const repeat = arm("g1-champ-repeat", many, 4, () => [rb(0.7), rb(0.7)]);
  const nul = arm("g1-nul-dev", many, 4, () => [rb(0.7), rb(0.7)]);
  const g = { ...G, minBaselineNights: 10, minCandidateNights: 8 };
  const st = baselineStatus(stored, repeat, [2, 3], nul, many.length * 4, RULE, g, "p");
  assert.equal(st.void, undefined);
  assert.equal(st.pooled?.m, 12);
  const better = arm("g1-c-dev", many, 4, () => [...Array(10)].map(() => rb(0.9)));
  const v = nightVerdict(better, st, RULE, g, () => []);
  assert.equal(v.term?.n, 10);
  assert.equal(v.term?.m, 12);
  assert.deepEqual(v.reasons, []);
  // era2-l11-gate-fix (review item 3): the term is computed from the UNROUNDED delta and lower; the core's rounded ones are shown
  close(v.term?.lowerN as number, nightTerm(v.raw?.delta as number, v.raw?.lower as number, 10, 12, normInv(0.9), 0.02).lowerN, 1e-12);
  assert.equal(Math.round((v.raw?.delta as number) * 1000) / 1000, v.compare?.delta);
  assert.equal(Math.round((v.raw?.lower as number) * 1000) / 1000, v.compare?.lower);
  // an identical-looking candidate fails on the night term
  const same = arm("g1-d-dev", many, 4, () => [...Array(10)].map(() => rb(0.7)));
  const w = nightVerdict(same, st, RULE, g, () => ["regression: x"]);
  assert.match(w.reasons[0], /^objective lower bound with the night term .* n 10, m 12\)$/);
  assert.equal(w.reasons.at(-1), "regression: x");   // the secondary gates follow on the same pooled rows
  // too few kept nights: not judged (carried), never judged on few
  const few = arm("g1-e-dev", many, 4, () => [...Array(7)].map(() => rb(0.9)));
  const f = nightVerdict(few, st, RULE, g, () => []);
  assert.match(f.notJudged as string, /7 kept night libraries, below the exam's 8/);
  assert.equal(f.term, undefined);
});

test("D113 for n nights: the null short, too few baseline nights, the pool short -> void; a drift trip voids only with drift_void", () => {
  const ok = (s: string, r: number) => [1, 1] as (number | null)[];
  const stored = arm("g0-dev", SC, 2, () => [1, 1, 1, 1]);
  const repeat = arm("g1-champ-repeat", SC, 2, ok);
  const nul8 = arm("g1-n-dev", SC, 2, (s, r) => (s === "a/x/reg" ? [null, 1] : [1, 1]));   // 8 of 10 valid
  assert.match(baselineStatus(stored, repeat, [0, 1], nul8, 10, RULE, G, "p").void as string, /null candidate's dev arm is short: 8 of 10 .* needs 9/);
  const nul = arm("g1-n-dev", SC, 2, ok);
  assert.match(baselineStatus(stored, repeat, [0, 1], nul, 10, RULE, { ...G, minBaselineNights: 7 }, "p").void as string,
    /6 kept night libraries \(4 stored \+ 2 null\), below the exam's 7/);
  const rep8 = arm("g1-champ-repeat", SC, 2, (s) => (s === "b/x/reg" ? [1, null] : [1, 1]));
  assert.match(baselineStatus(stored, rep8, [0, 1], nul, 10, RULE, G, "p").void as string, /keeps 8 of 10 expected dev cells/);
  assert.equal(baselineStatus(stored, repeat, [0, 1], nul, 10, RULE, G, "p").void, undefined);
  // drift: stored 0.6 everywhere on the re-scored nights, repeat 1.0
  const rb = bern(5);
  const st2 = arm("g0-dev", many, 4, () => [rb(0.6), rb(0.6), rb(0.7), rb(0.7)]);
  const rp2 = arm("g1-champ-repeat", many, 4, () => [rb(0.95), rb(0.95)]);
  const nu2 = arm("g1-n-dev", many, 4, () => [rb(0.7), rb(0.7)]);
  const d = driftCheck(st2, rp2, [0, 1], RULE, G);
  assert.ok(d && d.trip && d.excludesZero && d.delta > 0.05, JSON.stringify(d));
  assert.ok(d.interval[0] > 0 && d.interval[0] <= d.delta && d.delta <= d.interval[1], JSON.stringify(d.interval));
  assert.equal(baselineStatus(st2, rp2, [0, 1], nu2, 160, RULE, G, "p").void, undefined);   // record only (default)
  assert.match(baselineStatus(st2, rp2, [0, 1], nu2, 160, RULE, { ...G, driftVoid: true }, "p").void as string,
    /stored nights drifted: repeat − stored .* excludes 0, \|drift\| > 0.05\); the next generation re-scores every stored night/);
  // no drift: no trip
  const rp3 = arm("g1-champ-repeat", many, 4, () => [rb(0.6), rb(0.6)]);
  assert.equal(driftCheck(st2, rp3, [0, 1], RULE, { ...G, maxBaselineDrift: 0.05 })?.trip, false);
});

// ---- the regression gate's mean form (D122 item 4)
const regExam = (night_gate?: unknown) => ({ nights: 2, reps: 4, regression_gate: { max_lost_per_28: 3 },
  dev_reps: { default: 6, regression: { scenarios: SC, reps: 1 } }, ...(night_gate ? { night_gate } : {}) }) as never;

test("regression gate: without night_gate exactly today's (index pairing, planned x exam.nights); with it the mean form, unit 2", () => {
  assert.deepEqual(regressionGateFor(regExam()), { scenarios: SC, maxLostPer28: 3, planned: { dev: 10, heldout: 40 } });
  assert.deepEqual(regressionGateFor(regExam({ sigma_n: 0.02 })), { scenarios: SC, maxLostPer28: 3, unit: 2, planned: { dev: 10, heldout: 40 } });
});

test("regression gate: at n = m with 0/1 night values the mean form's verdict equals the index pairing's (2, 4, 10 nights)", () => {
  const rb = bern(9);
  let fails = 0;
  for (const n of [2, 4, 10]) {
    for (let t = 0; t < 400; t += 1) {
      const p = [0.95, 0.8, 0.5][t % 3];
      const c = arm("g1-c-dev", SC, 1, () => [...Array(n)].map(() => rb(p)));
      const b = arm("g0-dev", SC, 1, () => [...Array(n)].map(() => rb(0.95)));
      for (const a of [1, 3]) {
        const idx = { scenarios: SC, maxLostPer28: a, planned: { dev: SC.length * n } };
        const mean = { scenarios: SC, maxLostPer28: a, unit: 2, planned: { dev: SC.length * 2 } };
        const vi = regressionNet(c, b, idx).net > (regressionAllowed(idx, "dev") as number);
        const vm = regressionNet(c, b, mean).net > (regressionAllowed(mean, "dev") as number);
        assert.equal(vm, vi, `n ${n} a ${a} trial ${t}`);
        if (vi) fails += 1;
      }
    }
  }
  assert.ok(fails > 50, `the cases exercised both verdicts (${fails} fails)`);
});

test("regression gate mean form at n != m: every night counts (the index form drops nights past min(n, m))", () => {
  const c = arm("g1-c-dev", SC, 1, (s) => (s === "a/x/reg" ? [1, 1, 0, 0, 0, 0, 0, 0, 0, 0] : Array(10).fill(1)));
  const b = arm("g0-dev", SC, 1, () => [1, 1]);
  const mean = { scenarios: SC, maxLostPer28: 3, unit: 2, planned: { dev: 10 } };
  const r = regressionNet(c, b, mean);
  close(r.net, 1.6);   // 2 x (1 - 0.2) on a/x/reg
  assert.deepEqual(r.lostIn, ["a/x/reg"]);
  assert.ok(r.net > (regressionAllowed(mean, "dev") as number));   // 1.6 > 3 x 10 / 28 = 1.07: caught
  const idx = { scenarios: SC, maxLostPer28: 3, planned: { dev: 10 } };
  assert.equal(regressionNet(c, b, idx).net, 0);   // today's pairing reads nights 0-1 only and misses it
});

// ---- the decision from a run directory (rule 4: fail closed)
function runWith(files: Record<string, unknown>): string {
  const run = join(mkdtempSync(join(tmpdir(), "jh-ng-")), "runs", "lineage-77");
  for (const [p, v] of Object.entries(files)) {
    mkdirSync(join(run, p, ".."), { recursive: true });
    writeFileSync(join(run, p), typeof v === "string" ? v : JSON.stringify(v));
  }
  return run;
}
const exam10 = { dev: SC, guard: [], heldout: [], reps: 2 } as never;

test("nightGateDecision: missing repeat / null / repeat request throw (rule 4); the null is never a candidate; a void is read back", () => {
  const stored = arm("g0-dev", SC, 2, () => [1, 1, 1, 1]);
  const repeat = arm("g1-champ-repeat", SC, 2, () => [1, 1]);
  const nul = arm("g1-g1-nul-dev", SC, 2, () => [1, 1]);
  const cand = arm("g1-g1-cand-dev", SC, 2, () => [1, 1, 1, 1]);
  const base = { "gens/gen-1/record.json": { championBefore: "g0-seed" }, "rounds/g0-seed/g1-champ-repeat.scenarios.json": { night_positions: [1, 2] } };
  const args = (runDir: string, id = "g1-cand") => ({ runDir, gen: 1, id, nullId: "g1-nul", cand, inc: stored, exam: exam10, rule: RULE, g: G,
    secondary: () => [] });
  assert.throws(() => nightGateDecision(args(runWith(base))), /D113 rule 4: the same-generation champion's rows/);
  assert.throws(() => nightGateDecision(args(runWith({ ...base, "evals/g1-champ-repeat.json": repeat }))),
    /the null candidate's rows \(evals\/g1-g1-nul-dev.json\) are not there/);
  const full = { ...base, "evals/g1-champ-repeat.json": repeat, "evals/g1-g1-nul-dev.json": nul };
  const { ["rounds/g0-seed/g1-champ-repeat.scenarios.json"]: _spec, ...noSpec } = full;
  assert.throws(() => nightGateDecision(args(runWith(noSpec))), /the champion repeat's request .* is not there/);
  const run = runWith(full);
  const d = nightGateDecision(args(run));
  assert.equal(d.void, undefined);
  assert.deepEqual((d.record.baseline as { positions: number[]; m: number }).positions, [1, 2]);
  assert.equal((d.record.baseline as { m: number }).m, 6);
  assert.match(nightGateDecision(args(run, "g1-nul")).reasons[0], /^null candidate \(D122\): .* never promoted and credits no idea$/);
  const short = runWith({ ...full, "evals/g1-g1-nul-dev.json": arm("g1-g1-nul-dev", SC, 2, (s) => (s === "e/x/reg" ? [null, 1] : [1, 1])) });
  const v = nightGateDecision(args(short));
  assert.match(v.void?.cause as string, /null candidate's dev arm is short/);
  assert.match(v.reasons[0], /^generation 1 is void \(D122\/D113\)/);
  const voided = runWith({ ...full, "gens/gen-1/void.json": { void: true, gen: 1, cause: "the repeat was short" } });
  assert.match(nightGateDecision(args(voided)).reasons[0], /generation 1 is void \(D113 rule 3\): the repeat was short/);
});

test("lean nights: help-on metrics pooled with the on-night weights (2 stored + 2 null), the rest with S and N", () => {
  const stored = arm("g0-dev", SC, 1, () => Array(10).fill(1), { success_on: 0.5, strict: 0.5 });
  const repeat = arm("g1-champ-repeat", SC, 1, () => [1, 1]);
  const nul = arm("g1-n-dev", SC, 1, () => [1, 1], { success_on: 1, strict: 1 });
  const p = pooledBaseline(stored, repeat, [2, 3], nul, "t", 2);
  close(Number(p.rows[0].metrics?.success_on), (0.5 * 2 + 1 * 2) / 4);
  close(Number(p.rows[0].metrics?.strict), (0.5 * 10 + 1 * 2) / 12);
  const q = pooledBaseline(stored, repeat, [2, 3], nul, "t");
  close(Number(q.rows[0].metrics?.success_on), (0.5 * 10 + 1 * 2) / 12);
});


// ---------------------------------------------------------------------------------------- era2-l11-gate-fix
const FIX = join(import.meta.dirname, "fixtures", "l9-gen1");
const l9 = (f: string) => JSON.parse(readFileSync(join(FIX, f), "utf8")) as RunScore[];

test("review item 3: compareRaw equals the core's compare() up to its rounding (lineage 9's g1-1e69 vs g0-dev and the repeat; synthetic arms)", () => {
  const parts = { known: { weight: 0.5, tol: 0.0387 }, first_time: { weight: 0.5, tol: 0.0731 } };
  const rules = [{ ...RULE, resamples: 4000 }, { ...RULE, resamples: 4000, parts }, { ...RULE, resamples: 1000, weighting: "cell" }] as PromotionRule[];
  const r3 = (x: number) => Math.round(x * 1000) / 1000;
  const g0 = l9("g0-dev.json"), cand = l9("g1-1e69-dev.json"), rep = l9("g1-champ-repeat.json");
  for (const rule of rules) {
    for (const [a, b] of [[cand, g0], [cand, rep], [rep, g0]]) {
      const c = compare(a, b, rule);
      const raw = compareRaw(a, b, rule);
      assert.equal(r3(raw.delta), c.objective.delta);
      assert.equal(r3(raw.lower), c.objective.lower);
      assert.ok(raw.sdBoot > 0);
      for (const [p, v] of Object.entries(c.parts ?? {})) {
        assert.equal(r3(raw.parts?.[p].delta as number), v.delta);
        assert.equal(r3(raw.parts?.[p].lower as number), v.lower);
      }
      assert.equal(Object.keys(raw.parts ?? {}).length, Object.keys(c.parts ?? {}).length);
    }
  }
  // the verdict is taken from the unrounded numbers: a hand pair where rounding moves the bound across 0 (review: rounding
  // alone flips 0.14 to 0.70 % of verdicts); delta 0.0127 / lower 0.0004 -> rounded 0.013 / 0 gives a different lower_N
  const t1 = nightTerm(0.0127, 0.0004, 10, 12, normInv(0.9), 0.02).lowerN;
  const t2 = nightTerm(0.013, 0.000, 10, 12, normInv(0.9), 0.02).lowerN;
  assert.notEqual(Math.sign(t1), 0);
  assert.ok(Math.abs(t1 - t2) > 1e-4);
});

test("review item 2: the pool replaces stored values by night id; a request whose ids do not match the stored rows or the repeat's rows throws", () => {
  const withIds = (rows: RunScore[], ids: number[]) => rows.map((r) => ({ ...r, metrics: { ...r.metrics, night_ids: ids as unknown as number } }));
  // the stored rows were scored on nights 0-3; night 0 is voided later: the stored rows still hold ids [0, 1, 2, 3]
  const stored = withIds(arm("g0-dev", SC, 2, () => [0.1, 0.2, 0.3, 0.4]), [0, 1, 2, 3]);
  const repeat = withIds(arm("g1-champ-repeat", SC, 2, () => [0.5, 0.6]), [0, 1]);
  const p = pooledBaseline(stored, repeat, [0, 1], [], "p", null, { ids: [0, 1] });
  assert.deepEqual(p.rows[0].metrics?.night_scores, [0.5, 0.6, 0.3, 0.4]);
  assert.throws(() => pooledBaseline(stored, repeat, [0, 1], [], "p", null, { ids: [1, 2] }), /asked for night ids 1, 2, the stored rows hold 0, 1/);
  const shifted = withIds(arm("g1-champ-repeat", SC, 2, () => [0.5, 0.6]), [1, 2]);   // what the old kept-list lookup re-scored
  assert.throws(() => pooledBaseline(stored, shifted, [0, 1], [], "p", null, { ids: [0, 1] }), /re-scored night ids 1, 2, not the requested 0, 1/);
  // rows of a candidate whose own night 1 was voided: ids [0, 2, 3], n = 3 counted
  const cand = withIds(arm("g1-c-dev", SC, 2, () => [0.1, 0.3, 0.4]), [0, 2, 3]);
  assert.equal(armNights(cand, "c"), 3);
});

test("item 5 (repeat_nights \"all\"): the baseline is the re-scores (and the null) only; the stored rows' values and cells are not used", () => {
  const gAll = { ...G, repeatAll: true, repeatNights: Number.MAX_SAFE_INTEGER, minBaselineNights: 4 };
  // stored: cell a#0 invalid, values 0; the repeat: every cell valid, values 1
  const stored = arm("g0-dev", SC, 2, (s, r) => (s === "a/x/reg" && r === 0 ? [null, 0, 0, 0] : [0, 0, 0, 0]), { strict: 0 });
  const repeat = arm("g1-champ-repeat", SC, 2, () => [1, 1, 1, 1], { strict: 1 });
  const nul = arm("g1-n-dev", SC, 2, () => [1, 1], { strict: 1 });
  const st = baselineStatus(stored, repeat, [0, 1, 2, 3], nul, SC.length * 2, RULE, gAll, "p");
  assert.equal(st.void, undefined);
  assert.equal(st.pooled?.mode, "repeat+null");
  assert.equal(st.pooled?.m, 6);
  assert.equal(st.pooled?.rows.length, SC.length * 2);   // a#0 is in: the stored rows do not gate the cells
  assert.ok(st.pooled?.rows.every((r) => r.score === 1 && r.metrics?.strict === 1));
  // the default mode: stored nights with two re-scored in place; the stored cell a#0 drops out
  const repeat2 = arm("g1-champ-repeat", SC, 2, () => [1, 1], { strict: 1 });
  const st2 = baselineStatus(stored, repeat2, [0, 1], nul, SC.length * 2, RULE, { ...G, minBaselineNights: 4 }, "p");
  assert.equal(st2.pooled?.mode, "stored+repeat+null");
  assert.equal(st2.pooled?.rows.length, SC.length * 2 - 1);
  assert.ok(st2.pooled?.rows.every((r) => Math.abs(r.score - 4 / 6) < 1e-12));
  // "all" mode refuses a repeat that did not re-score every stored night
  assert.throws(() => pooledBaseline(stored, repeat2, [0, 1], nul, "p", null, { repeatOnly: true }), /needs every stored night/);
});

test("item 5: the offset reading (re-score minus stored on the re-scored nights' common cells) with its SE", () => {
  const stored = arm("g0-dev", SC, 4, (s, r) => [0.5, 0.5 + 0.01 * r, 0.4, 0.4]);
  const repeat = arm("g1-champ-repeat", SC, 4, (s, r) => [0.52, 0.5 + 0.01 * r + (r % 2 ? 0.02 : 0)]);
  const o = offsetOf(stored, repeat, [0, 1]);
  assert.equal(o.cells, SC.length * 4);
  close(o.mean as number, 0.015, 1e-12);   // ((0.02 + 0) + (0.02 + 0.02)) / 2 / 2 ... per cell: 0.01 or 0.02
  close(o.se as number, Math.sqrt(0.005 ** 2 * (20 / 19)) / Math.sqrt(20), 1e-12);
  // lineage 9's own generation 1: its repeat against its stored rows (both nights re-scored)
  const l = offsetOf(l9("g0-dev.json"), l9("g1-champ-repeat.json"), [0, 1]);
  assert.ok(l.cells > 400 && l.se !== null && (l.se as number) > 0);
});

test("review item 7b: night_gate, null_candidate and champion_repeat must start in the same generation", () => {
  const base = { night_gate: { sigma_n: 0.02 }, champion_repeat: { gate: true, from_gen: 1 }, null_candidate: { from_gen: 1 } };
  assert.deepEqual(nightGateFromGenProblems(base), []);
  assert.deepEqual(nightGateFromGenProblems({}), []);
  assert.match(nightGateFromGenProblems({ ...base, champion_repeat: { gate: true, from_gen: 2 } }).join(), /from_gen differs/);
  assert.match(nightGateFromGenProblems({ ...base, null_candidate: { from_gen: 2 } }).join(), /from_gen differs/);
  assert.match(nightGateFromGenProblems({ ...base, night_gate: { sigma_n: 0.02, from_gen: 2 } }).join(), /from_gen differs/);
  assert.match(nightGateFromGenProblems({ ...base, champion_repeat: { from_gen: 1 } }).join(), /needs champion_repeat.gate/);
});
