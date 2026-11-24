// D122 items 3-4 (lineage 11+, exam key `night_gate`; worker era2-l11-gate): the selection gate on ONE pooled baseline
// with a night-variance term. Nothing here runs without the key (lineages 1-10: pack.ts never calls it).
//
// The baseline (m nights) = the champion's stored nights (the core's state.championRuns, `metrics.night_scores` per
// night) with the stored libraries the same-generation repeat re-scored replaced by the repeat's values (D105/D113; the
// re-scored indexes rotate with the generation, never chosen), plus this generation's null candidate's fresh nights
// (D120 addendum, `null_candidate`). A cell's baseline value is the mean over its m night values.
//
//   lower_N = ΔO − z·√(SE_cells² + σ_N²·(1/n + 1/m)),  SE_cells = (ΔO − lower_core) / z
//
// with ΔO and lower_core the core's own compare() of the candidate against the pooled rows (rounded as the core rounds
// them), z the rule's one-sided z (1.2816 at confidence 0.9), σ_N the exam's, n and m the COUNTED kept night libraries.
// The part checks (non-inferiority, D119 tolerances) are the core's own partsGate on the same comparison; no night term
// there (D122 item 3). The core's own gate against the stored rows still runs first (the core is read-only): this is
// an AND on top of it.
//
// D113 for n nights (Hegemon 19:06Z): arm bar per arm (candidate: the core's; null and repeat: >= 90 % of the expected
// dev cells valid); a pooled cell needs every component valid; the pooled arm needs >= 90 % of the expected dev cells;
// m >= min_baseline_nights; n >= min_candidate_nights (else not judged, carried); a short or missing null is a void; the
// stored-vs-repeat drift is recorded every generation and voids only with `drift_void` (fail closed).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import * as coreLoop from "../../hegemon/core/loop.ts";
import type { Pack, PromotionRule, RunScore } from "../../hegemon/core/pack.ts";
import { compare, selectionGate } from "../../hegemon/core/stats.ts";
import { championOf, repeatTag } from "./pairing.ts";
import { gateRows } from "./repeatgate.ts";

type Exam = Pack["exam"];

export interface NightGate {
  /** σ_N, one night's SD of the dev objective (D122: 0.020; 0.021 with the lean night library) */
  sigmaN: number;
  /** the one-sided z; default: from the rule's confidence */
  z?: number;
  /** stored libraries the champion repeat re-scores per generation (D122: 2), indexes (k·g + i) mod stored */
  repeatNights: number;
  /** the baseline is void below this many kept night libraries (default 10) */
  minBaselineNights: number;
  /** a candidate with fewer kept night libraries is not judged and is carried (default 8) */
  minCandidateNights: number;
  /** |stored − repeat| above this AND an interval at the gate's z excluding 0 is a drift trip (null: record only) */
  maxBaselineDrift: number | null;
  /** a drift trip voids the generation (default false: record and report only) */
  driftVoid: boolean;
}

const num = (v: unknown, d: number): number => {
  if (v === undefined || v === null) return d;
  if (typeof v !== "number" || !Number.isFinite(v)) throw new Error(`exam night_gate: ${JSON.stringify(v)} is not a number`);
  return v;
};

/** The exam's `night_gate` block, or undefined (no key: today's gate). A malformed block throws (fail closed). */
export function nightGateFor(exam: { night_gate?: unknown }): NightGate | undefined {
  const g = exam.night_gate as Record<string, unknown> | undefined;
  if (g === undefined || g === null) return undefined;
  if (typeof g !== "object" || Array.isArray(g)) throw new Error("exam night_gate must be an object");
  const sigmaN = num(g.sigma_n, Number.NaN);
  if (!(sigmaN > 0)) throw new Error("exam night_gate.sigma_n must be a number > 0 (D122: 0.020)");
  const out: NightGate = {
    sigmaN,
    repeatNights: num(g.repeat_nights, 2),
    minBaselineNights: num(g.min_baseline_nights, 10),
    minCandidateNights: num(g.min_candidate_nights, 8),
    maxBaselineDrift: g.max_baseline_drift === undefined || g.max_baseline_drift === null ? null : num(g.max_baseline_drift, 0),
    driftVoid: g.drift_void === true,
  };
  if (g.z !== undefined) out.z = num(g.z, 0);
  if (!Number.isInteger(out.repeatNights) || out.repeatNights < 1) throw new Error("exam night_gate.repeat_nights must be an integer >= 1");
  if (out.driftVoid && out.maxBaselineDrift === null) throw new Error("exam night_gate.drift_void needs max_baseline_drift");
  return out;
}

/** Φ⁻¹(p) (Acklam's rational approximation, relative error < 1.2e-9): the rule's one-sided z. */
export function normInv(p: number): number {
  if (!(p > 0 && p < 1)) throw new Error(`normInv(${p})`);
  const a = [-3.969683028665376e1, 2.209460984245205e2, -2.759285104469687e2, 1.38357751867269e2, -3.066479806614716e1, 2.506628277459239];
  const b = [-5.447609879822406e1, 1.615858368580409e2, -1.556989798598866e2, 6.680131188771972e1, -1.328068155288572e1];
  const c = [-7.784894002430293e-3, -3.223964580411365e-1, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783];
  const d = [7.784695709041462e-3, 3.224671290700398e-1, 2.445134137142996, 3.754408661907416];
  const lo = 0.02425;
  if (p < lo) {
    const q = Math.sqrt(-2 * Math.log(p));
    return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
  }
  if (p > 1 - lo) return -normInv(1 - p);
  const q = p - 0.5;
  const r = q * q;
  return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
}

export const zOf = (g: NightGate, rule: Pick<PromotionRule, "confidence">): number => g.z ?? normInv(rule.confidence);

/** A row's per-night values (D27 `metrics.night_scores`; a one-night arm has none: its score). null = not valid. */
export function nightsOf(r: RunScore): (number | null)[] {
  const ns = r.metrics?.night_scores as unknown;
  if (Array.isArray(ns)) return (ns as unknown[]).map((x) => (typeof x === "number" && Number.isFinite(x) ? x : null));
  return [r.valid ? r.score : null];
}

/** The arm's kept night count: every valid row must carry the same number (else the rows are not one arm: throw). */
export function armNights(rows: RunScore[], what: string): number {
  const counts = new Set(rows.filter((r) => r.valid).map((r) => nightsOf(r).length));
  if (counts.size === 0) return 0;
  if (counts.size > 1) throw new Error(`D122: ${what} rows carry different night counts (${[...counts].sort().join(", ")}): not one arm`);
  return [...counts][0];
}

/** The stored libraries the repeat re-scores in generation `gen`: (k·gen + i) mod stored, i < k (Hegemon 19:06Z: the
 * indexes rotate with the generation, fixed by rule). `all`: every stored library (the generation after a drift void). */
export function repeatPositions(gen: number, stored: number, k: number, all = false): number[] {
  if (stored <= 0) return [];
  if (all || k >= stored) return [...Array(stored).keys()];
  const out: number[] = [];
  for (let i = 0; i < k; i += 1) {
    const p = (k * gen + i) % stored;
    if (!out.includes(p)) out.push(p);
  }
  return out;
}

const keyOf = (r: Pick<RunScore, "scenarioId" | "rep">): string => `${r.scenarioId}#${r.rep}`;
const fin = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const avg = (xs: number[]): number => xs.reduce((a, b) => a + b, 0) / xs.length;
const r4 = (x: number): number => Math.round(x * 10000) / 10000;
/** secondary metrics pooled as the night-weighted mean of the stored and the null rows (per-night values of these are
 * not kept: the repeat's replacement applies to the objective's night values only) */
const POOLED_METRICS = ["strict", "l1_ms_p95", "success_on", "llm_calls_on", "realtime_calls_on", "subgoal_frac"] as const;
const ON_METRICS: ReadonlySet<string> = new Set(["success_on", "llm_calls_on", "realtime_calls_on"]);

export interface Pooled {
  rows: RunScore[];
  /** kept night libraries of the baseline: stored + null */
  m: number;
  stored: number;
  nul: number;
  positions: number[];
  cells: { stored: number; repeat: number; nul: number; pooled: number };
}

/** The pooled baseline (D122 item 3). `stored`: the champion's stored rows (the core's state.championRuns); `repeat`:
 * the same-generation repeat's rows over the stored libraries at `positions` (night_scores in that order); `nul`: the
 * null candidate's dev rows ([] when the lineage has no null). A cell is in the pool only when it is valid in every
 * component. Throws when a component's rows are not one arm or the repeat does not cover `positions`. */
export function pooledBaseline(stored: RunScore[], repeat: RunScore[], positions: number[], nul: RunScore[], tag: string,
  onNights: number | null = null): Pooled {
  const S = armNights(stored, "the champion's stored");
  const N = armNights(nul, "the null candidate's");
  const R = armNights(repeat, "the champion repeat's");
  if (positions.length && R !== positions.length) {
    throw new Error(`D122: the champion repeat carries ${R} night(s), the gate replaces ${positions.length} (${positions.join(", ")})`);
  }
  if (positions.some((p) => p < 0 || p >= S)) throw new Error(`D122: repeat positions ${positions.join(", ")} outside the ${S} stored nights`);
  const rep = new Map(repeat.filter((r) => r.valid).map((r) => [keyOf(r), r] as const));
  const nm = new Map(nul.filter((r) => r.valid).map((r) => [keyOf(r), r] as const));
  const rows: RunScore[] = [];
  for (const s of stored.filter((r) => r.valid)) {
    const k = keyOf(s);
    const rr = rep.get(k);
    const nr = nm.get(k);
    if (positions.length && !rr) continue;
    if (N > 0 && !nr) continue;
    const vals = nightsOf(s).slice();
    if (rr) nightsOf(rr).forEach((v, i) => { vals[positions[i]] = v; });
    if (nr) vals.push(...nightsOf(nr));
    if (vals.some((v) => v === null)) continue;
    const xs = vals as number[];
    const metrics: Record<string, number | string | null> = { nights: xs.length, night_scores: xs as unknown as number };
    for (const name of POOLED_METRICS) {
      const a = fin(s.metrics?.[name]);
      const b = nr ? fin(nr.metrics?.[name]) : null;
      // D122 item 4 (lean_nights): a help-on metric is the mean over the on-nights of each arm, so its weights are those
      const on = onNights !== null && ON_METRICS.has(name);
      const wS = on ? Math.min(S, onNights as number) : S;
      const wN = on ? Math.min(N, onNights as number) : N;
      if (a !== null && (N === 0 || b !== null)) metrics[name] = N === 0 ? a : (a * wS + (b as number) * wN) / (wS + wN);
    }
    if (s.metrics?.regression !== undefined) metrics.regression = s.metrics.regression;
    rows.push({ scenarioId: s.scenarioId, rep: s.rep, runId: `${tag}:${k}`, score: avg(xs), valid: true, metrics,
      ...(s.part !== undefined ? { part: s.part } : {}) });
  }
  return { rows, m: S + N, stored: S, nul: N, positions,
    cells: { stored: stored.filter((r) => r.valid).length, repeat: rep.size, nul: nm.size, pooled: rows.length } };
}

/** The stored rows restricted to the re-scored libraries (score = their mean): the drift comparison's stored side. */
export function storedAt(stored: RunScore[], positions: number[]): RunScore[] {
  return stored.filter((r) => r.valid).flatMap((r) => {
    const v = positions.map((p) => nightsOf(r)[p]);
    if (v.some((x) => x === null || x === undefined)) return [];
    const xs = v as number[];
    return [{ ...r, score: avg(xs), metrics: { ...(r.metrics ?? {}), nights: xs.length, night_scores: xs as unknown as number } }];
  });
}

export interface Drift {
  /** repeat − stored on the re-scored libraries (the core's objective, its compare()) */
  delta: number;
  /** the two-sided interval at the gate's one-sided confidence: [lower(repeat − stored), −lower(stored − repeat)] */
  interval: [number, number];
  excludesZero: boolean;
  trip: boolean;
  positions: number[];
}

export function driftCheck(stored: RunScore[], repeat: RunScore[], positions: number[], rule: PromotionRule, g: NightGate): Drift | null {
  if (!positions.length) return null;
  const sub = storedAt(stored, positions);
  const rep = repeat.filter((r) => r.valid);
  const up = compare(rep, sub, rule);
  const down = compare(sub, rep, rule);
  const excludesZero = up.objective.lower > 0 || down.objective.lower > 0;
  const delta = up.objective.delta;
  return { delta, interval: [up.objective.lower, -down.objective.lower], excludesZero, positions,
    trip: excludesZero && g.maxBaselineDrift !== null && Math.abs(delta) > g.maxBaselineDrift };
}

export interface NightTerm { n: number; m: number; z: number; sigmaN: number; delta: number; lowerCore: number; seCells: number;
  lowerN: number }

/** lower_N from the core's comparison (D122 item 3). */
export function nightTerm(delta: number, lowerCore: number, n: number, m: number, z: number, sigmaN: number): NightTerm {
  if (!(n >= 1 && m >= 1)) throw new Error(`D122: night term needs n, m >= 1 (n ${n}, m ${m})`);
  const seCells = (delta - lowerCore) / z;
  const lowerN = delta - z * Math.sqrt(seCells * seCells + sigmaN * sigmaN * (1 / n + 1 / m));
  return { n, m, z, sigmaN, delta, lowerCore, seCells, lowerN };
}

export interface BaselineStatus {
  /** the generation is void (D113 for n nights): the cause; undefined: the baseline can be judged against */
  void?: string;
  pooled?: Pooled;
  drift?: Drift | null;
}

/** D113 for n nights on the baseline side: the pool, its bars and the drift check. `expected`: the exam's expected dev
 * cells (the core's expectedRuns). `nulExpected` is null when the lineage has no null candidate. */
export function baselineStatus(stored: RunScore[], repeat: RunScore[], positions: number[], nul: RunScore[] | null,
  expected: number, rule: PromotionRule, g: NightGate, tag: string, onNights: number | null = null): BaselineStatus {
  const need = Math.ceil(0.9 * expected);
  if (nul !== null) {
    const v = nul.filter((r) => r.valid).length;
    if (v < 0.9 * expected) {
      return { void: `the null candidate's dev arm is short: ${v} of ${expected} expected cells valid, needs ${need} (90 %)` };
    }
  }
  const pooled = pooledBaseline(stored, repeat, positions, nul ?? [], tag, onNights);
  if (pooled.m < g.minBaselineNights) {
    return { pooled, void: `the pooled baseline has ${pooled.m} kept night libraries (${pooled.stored} stored + ${pooled.nul} null), ` +
      `below the exam's ${g.minBaselineNights}` };
  }
  if (pooled.rows.length < 0.9 * expected) {
    return { pooled, void: `the pooled baseline keeps ${pooled.rows.length} of ${expected} expected dev cells valid in every ` +
      `component (stored ${pooled.cells.stored}, repeat ${pooled.cells.repeat}, null ${pooled.cells.nul}), needs ${need} (90 %)` };
  }
  const drift = driftCheck(stored, repeat, positions, rule, g);
  if (drift?.trip && g.driftVoid) {
    return { pooled, drift, void: `the stored nights drifted: repeat − stored ${r4(drift.delta)} on stored libraries ` +
      `${drift.positions.join(", ")} (interval ${r4(drift.interval[0])} to ${r4(drift.interval[1])} excludes 0, |drift| > ` +
      `${g.maxBaselineDrift}); the next generation re-scores every stored night before judging` };
  }
  return { pooled, drift };
}

export interface NightVerdict {
  reasons: string[];
  /** fewer than min_candidate_nights kept libraries: not judged, carried */
  notJudged?: string;
  term?: NightTerm;
  compare?: { delta: number; lower: number; ci90: [number, number]; parts?: Record<string, { delta: number; lower: number }> };
}

/** The candidate's verdict against the pooled baseline (status must not be void). `secondary`: the pack's secondary
 * gates (regression in its mean form, L2-on, LLM calls) on the same pooled rows. */
export function nightVerdict(cand: RunScore[], status: BaselineStatus, rule: PromotionRule, g: NightGate,
  secondary: (cand: RunScore[], base: RunScore[]) => string[]): NightVerdict {
  if (status.void || !status.pooled) throw new Error("D122: nightVerdict on a void baseline");
  const n = armNights(cand, "the candidate's");
  if (n < g.minCandidateNights) {
    const why = `not judged: ${n} kept night librar${n === 1 ? "y" : "ies"}, below the exam's ${g.minCandidateNights} ` +
      "(D122: never judged on few nights; carried to the next generation)";
    return { reasons: [why], notJudged: why };
  }
  const cmp = compare(cand, status.pooled.rows, rule);
  const z = zOf(g, rule);
  const term = nightTerm(cmp.objective.delta, cmp.objective.lower, n, status.pooled.m, z, g.sigmaN);
  const sg = selectionGate(cmp, rule);
  const reasons = sg.reasons.filter((r) => !r.startsWith("objective lower bound "));
  if (!(term.lowerN > 0)) {
    reasons.unshift(`objective lower bound with the night term ${r4(term.lowerN)} <= 0 (delta ${cmp.objective.delta}, ` +
      `core lower ${cmp.objective.lower}, SE_cells ${r4(term.seCells)}, sigma_N ${g.sigmaN}, n ${n}, m ${status.pooled.m})`);
  }
  reasons.push(...secondary(cand, status.pooled.rows));
  return { reasons, term, compare: { delta: cmp.objective.delta, lower: cmp.objective.lower, ci90: cmp.objective.ci90,
    ...(cmp.parts ? { parts: Object.fromEntries(Object.entries(cmp.parts).map(([k, v]) => [k, { delta: v.delta, lower: v.lower }])) } : {}) } };
}

export interface NightDecision {
  reasons: string[];
  /** the generation is void (D113 for n nights): voidGeneration records it */
  void?: { cause: string; drift: boolean };
  /** not judged on too few nights: carried */
  notJudged?: string;
  /** gens/gen-K/night-gate.json's entry for this row set */
  record: Record<string, unknown>;
}

/** D122 items 3-4, the whole selection decision of one candidate of generation `gen` (>= the repeat's from_gen) from the
 * rows on disk: the repeat (D113 rules 2-4, gateRows: void / missing / short as today), the null's dev rows (the core's
 * eval cache evals/g<K>-<null id>-dev.json; missing: throw, rule 4), the stored rows (`inc`, the core's
 * state.championRuns) and the repeat's request (which stored nights it re-scored). Pure apart from reading. */
export function nightGateDecision(o: { runDir: string; gen: number; id: string; nullId: string | null; cand: RunScore[];
  inc: RunScore[]; exam: Exam; rule: PromotionRule; g: NightGate; secondary: (cand: RunScore[], base: RunScore[]) => string[];
  /** D122 item 4 (exam lean_nights): the number of help-on nights per arm; null: every night */
  onNights?: number | null }): NightDecision {
  const { runDir, gen, id, nullId, g } = o;
  const got = gateRows(runDir, gen, o.exam);
  if ("void" in got) {
    return { reasons: [`generation ${gen} is void (D113 rule 3): ${got.void.cause}: no selection`], record: { void: got.void.cause } };
  }
  let nul: RunScore[] | null = null;
  if (nullId) {
    nul = readRowsAt(join(runDir, "evals", `g${gen}-${nullId}-dev.json`));
    if (!nul) {
      throw new Error(`D122/D113 rule 4: the null candidate's rows (evals/g${gen}-${nullId}-dev.json) are not there: the gate ` +
        "does not judge without them");
    }
  }
  const champId = championOf(runDir, gen) ?? "";
  const specPath = join(runDir, "rounds", champId, `${repeatTag(gen)}.scenarios.json`);
  let positions: number[];
  try {
    const spec = JSON.parse(readFileSync(specPath, "utf8")) as { night_positions?: number[] };
    positions = spec.night_positions ?? [...Array(armNights(o.inc, "the champion's stored")).keys()];
  } catch {
    throw new Error(`D122/D113 rule 4: the champion repeat's request (${specPath}) is not there: the gate cannot tell which ` +
      "stored nights it re-scored");
  }
  const status = baselineStatus(o.inc, got.rows, positions, nul, coreLoop.expectedRuns(o.exam, "dev"), o.rule, g, `g${gen}-pooled`,
    o.onNights ?? null);
  const base = { stored: status.pooled?.stored ?? null, nul: status.pooled?.nul ?? null, m: status.pooled?.m ?? null, positions,
    cells: status.pooled?.cells ?? null, drift: status.drift ?? null };
  if (status.void) {
    return { reasons: [`generation ${gen} is void (D122/D113): ${status.void}: no selection`],
      void: { cause: status.void, drift: Boolean(status.drift?.trip) }, record: { void: status.void, baseline: base } };
  }
  if (id === nullId) {
    return { reasons: ["null candidate (D122): its nights are part of the pooled baseline; it is never a candidate, never promoted " +
      "and credits no idea"], record: { null: true, baseline: base } };
  }
  const v = nightVerdict(o.cand, status, o.rule, g, o.secondary);
  return { reasons: v.reasons, ...(v.notJudged ? { notJudged: v.notJudged } : {}),
    record: { reasons: v.reasons, term: v.term ?? null, compare: v.compare ?? null, baseline: base, ...(v.notJudged ? { not_judged: v.notJudged } : {}) } };
}

function readRowsAt(p: string): RunScore[] | null {
  try {
    const v = JSON.parse(readFileSync(p, "utf8")) as unknown;
    return Array.isArray(v) ? (v as RunScore[]) : null;
  } catch {
    return null;
  }
}
