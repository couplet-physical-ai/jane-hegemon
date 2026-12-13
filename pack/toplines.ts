/**
 * L13 (prereg Amendment 8, scoring.md sections 4, 7, 9, ruling P-14): the three top-lines OVERALL / STATIC / DYNAMICS in
 * the core's existing `rule.parts` (no core change), their per-top-line gates, the 10 % per-part void and the report by
 * category and task type. stage/toplines.py is the python side (the same names, the same arithmetic).
 *
 * Everything here is keyed on the exam's `dynamics` block with at least one task: without it (every exam up to lineage
 * 12, and a lineage 13 exam without dynamics cells) every helper returns "nothing" and the pack builds exactly the
 * parts, the scenarios, the gates and the numbers it built before (tested in pack/test/toplines.test.ts).
 *
 * Parts (scoring.md section 7, "no first-time dynamics part yet"): with a frozen first-time block
 *   static_known ¼ (bar), static_first_time ¼ (opaque), dyn_known ½        OVERALL = ½ STATIC + ½ DYNAMICS
 * without one (no F_S) static_known ½, dyn_known ½. STATIC = ½ K_S + ½ F_S, DYNAMICS = K_D (no F_D in L13).
 *
 * Tolerances are NAMED INPUTS filled from the noise measurement (l13-build.md B8: tol = 2.56 x SE per part and per
 * top-line); null / absent = not measured, and the pack refuses to build the rule (fail closed, never a default).
 */

import type { PromotionRule, RunScore } from "../../hegemon/core/pack.ts";
import { compare } from "../../hegemon/core/stats.ts";
import { type Era2Exam, FAMILIES, familyOf } from "./families.ts";
import { tidOf } from "./tid.ts";

export const PART = { SK: "static_known", SF: "static_first_time", DK: "dyn_known" } as const;
export const STATIC_PARTS: readonly string[] = [PART.SK, PART.SF];
export const DYN_PARTS: readonly string[] = [PART.DK];

export interface DynTask {
  conditions: string[];
  profiles: string[];
  /** guard profiles of the task; absent = the task has no guard cells */
  guard_profiles?: string[];
  /** DYNAMICS category (scoring.md section 2: roll-stop, balance, catch, ...) and task type (trap, zone, ...) */
  category?: string;
  task_type?: string;
}

/** The B8 inputs (l13-build.md section 3.3, G-D9). Every one is required once the block is in the rule. */
export interface DynPlan {
  tol_kd?: number | null;
  tol_kd_heldout?: number | null;
  tol_static?: number | null;
  tol_static_heldout?: number | null;
  tol_dynamics?: number | null;
  tol_dynamics_heldout?: number | null;
  guard_tol_static?: number | null;
  guard_tol_dynamics?: number | null;
  [k: string]: unknown;
}

export interface DynamicsKey {
  tasks: Record<string, DynTask>;
  /** dev reps per dynamics scenario; absent = dev_reps.default, else reps */
  reps?: number;
  /** R2-AS1 rev 2: per-lineage legal-page split bases for dynamics dev/guard (absent = {dev: 960000, guard: 961000}) */
  split_bases?: { dev?: number; guard?: number };
  /** R2-AS4: opaque Vault stratum tokens file for separately drawn known-dynamics held-out (3 strata x 16 reps = 48 cells) */
  heldout_tokens_file?: string;
  heldout_reps?: number;
  /** the dynamics regression scenarios (their own allowance, counted per top-line) */
  regression?: { scenarios: string[]; reps: number };
  plan?: DynPlan;
}

export interface DynExam {
  dynamics?: DynamicsKey;
  first_time?: { repeated_dev?: boolean; [k: string]: unknown };
}

/** Opaque Vault dynamics held-out stratum token (D<lineage>-<8 hex>, R2-AS4). */
export const isDynToken = (s: string): boolean => /^D[A-Za-z0-9-]+-[0-9a-f]{8}$/.test(s);

/** The names of the B8 inputs, in the order the error lists them. */
export const B8_INPUTS = ["tol_kd", "tol_kd_heldout", "tol_static", "tol_static_heldout", "tol_dynamics",
  "tol_dynamics_heldout", "guard_tol_static", "guard_tol_dynamics"] as const;

export const dynOn = (exam: DynExam): boolean => Boolean(exam.dynamics && Object.keys(exam.dynamics.tasks ?? {}).length);

export const dynTids = (exam: DynExam): string[] => (dynOn(exam) ? Object.keys(exam.dynamics?.tasks ?? {}).sort() : []);

/** A dynamics scenario: its task id is in `dynamics.tasks`, OR it is an opaque Vault dynamics held-out stratum token (R2-AS4). */
export function isDynScenario(scenario: string, exam: DynExam): boolean {
  if (!dynOn(exam)) return false;
  if (isDynToken(scenario)) return true;
  const t = tidOf(scenario);
  return t !== undefined && t in (exam.dynamics?.tasks ?? {});
}

export function dynScenarios(exam: DynExam, split: "dev" | "guard"): string[] {
  if (!dynOn(exam)) return [];
  const ts = exam.dynamics?.tasks ?? {};
  return Object.keys(ts).sort().flatMap((t) => {
    const profs = split === "guard" ? (ts[t].guard_profiles ?? []) : ts[t].profiles;
    return ts[t].conditions.flatMap((c) => profs.map((p) => `${t}/${c}/${p}`));
  });
}

/** Dev reps of a dynamics scenario (stage/toplines.py dyn_reps is the same rule). */
export function dynReps(exam: DynExam & { reps: number; dev_reps?: { default: number } }, scenario: string): number {
  const d = exam.dynamics as DynamicsKey;
  if (d.regression?.scenarios.includes(scenario)) return d.regression.reps;
  return d.reps ?? exam.dev_reps?.default ?? exam.reps;
}

const need = (plan: DynPlan | undefined, k: (typeof B8_INPUTS)[number]): number => {
  const v = plan?.[k];
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) {
    throw new Error(`exam dynamics.plan.${k} is ${JSON.stringify(v ?? null)}: the dynamics tolerances come from the noise ` +
      `measurement (l13-build.md B8, tol = 2.56 x SE); fill ${B8_INPUTS.join(", ")} before the rule is built`);
  }
  return v;
};

export interface Part { weight: number; tol: number; heldoutTol: number; bar?: boolean; opaque?: boolean }

/** The core's rule.parts with dynamics cells (scoring.md section 7): ¼ K_S (bar), ¼ F_S (opaque), ½ K_D; without a frozen
 * first-time block ½ K_S, ½ K_D. `ft` = the freeze's first-time plan (tol_k, tol_f, ...) or undefined (no F_S). */
export function dynParts(exam: DynExam, ft: { tol_k: number; tol_f: number; tol_k_heldout: number; tol_f_heldout: number } | undefined): Record<string, Part> {
  const p = exam.dynamics?.plan;
  const dk: Part = { weight: 0.5, tol: need(p, "tol_kd"), heldoutTol: need(p, "tol_kd_heldout") };
  // without F_S, K_S is STATIC itself: its tolerance is the STATIC top-line's
  if (!ft) return { [PART.SK]: { weight: 0.5, tol: need(p, "tol_static"), heldoutTol: need(p, "tol_static_heldout"), bar: true }, [PART.DK]: dk };
  return {
    [PART.SK]: { weight: 0.25, tol: ft.tol_k, heldoutTol: ft.tol_k_heldout, bar: true },
    [PART.SF]: { weight: 0.25, tol: ft.tol_f, heldoutTol: ft.tol_f_heldout, opaque: true },
    [PART.DK]: dk,
  };
}

export interface TopLineTols { static: number; staticHeldout: number; dynamics: number; dynamicsHeldout: number;
  guardStatic: number; guardDynamics: number }

export function topLineTols(exam: DynExam): TopLineTols | undefined {
  if (!dynOn(exam)) return undefined;
  const p = exam.dynamics?.plan;
  return { static: need(p, "tol_static"), staticHeldout: need(p, "tol_static_heldout"), dynamics: need(p, "tol_dynamics"),
    dynamicsHeldout: need(p, "tol_dynamics_heldout"), guardStatic: need(p, "guard_tol_static"),
    guardDynamics: need(p, "guard_tol_dynamics") };
}

/** True when some run carries a top-line part name (the dynamics exam's tagging). */
export const topLineTagged = (rs: RunScore[]): boolean => rs.some((r) => r.part !== undefined && [...STATIC_PARTS, ...DYN_PARTS].includes(r.part));

/** The static half in the old part names (known / first_time), so every pre-L13 code path (secondary gates, families,
 * dossier, components) reads it unchanged. Rows without a top-line part are returned as they are (the very array). */
export function staticView(rs: RunScore[]): RunScore[] {
  if (!topLineTagged(rs)) return rs;
  return rs.filter((r) => !DYN_PARTS.includes(r.part as string))
    .map((r) => (r.part === PART.SK ? { ...r, part: "known" } : r.part === PART.SF ? { ...r, part: "first_time" } : r));
}

export const dynRuns = (rs: RunScore[]): RunScore[] => rs.filter((r) => DYN_PARTS.includes(r.part as string));

/** The rule of one top-line: its own parts with their weights renormalized (STATIC ½ K_S + ½ F_S, DYNAMICS K_D). */
export function topLineRule(rule: PromotionRule, line: "static" | "dynamics"): PromotionRule {
  const names = line === "static" ? STATIC_PARTS : DYN_PARTS;
  const own = Object.entries(rule.parts ?? {}).filter(([k]) => names.includes(k));
  const w = own.reduce((s, [, p]) => s + p.weight, 0);
  return { ...rule, parts: Object.fromEntries(own.map(([k, p]) => [k, { ...p, weight: p.weight / w }])) };
}

const linesOf = (line: "static" | "dynamics") => (line === "static" ? STATIC_PARTS : DYN_PARTS);
const onLine = (rs: RunScore[], line: "static" | "dynamics") => rs.filter((r) => linesOf(line).includes(r.part as string));

export interface SealedDynCompleteness {
  expectedCells: number;
  validPairedCells: number;
  complete: boolean;
  label?: string;
  partialMean?: number | null;
  reasons: string[];
}

const isLawfulScore = (score: unknown): score is number =>
  typeof score === "number" && Number.isFinite(score) && score >= 0 && score <= 1;

/** R2-AS4-A1 (ratified 3/3) + Gate 6 #2: evaluate sealed dynamics held-out paired completeness against the exact
 * expected manifest (3 strata x 16 reps = 48 cells). Never substitutes a reduced-denominator headline:
 * if any of the 48 paired cells is missing, invalid, duplicated, extra/out-of-range rep, or carries a
 * non-finite/unlawful score on either arm, marks the sealed dynamics block `"incomplete (n of 48 paired cells)"`
 * and records the n-cell partial mean separately (never called the `K_D` level). */
export function assessSealedDynCompleteness(
  cand: RunScore[],
  inc: RunScore[],
  expected: Record<string, number>,
  partName: string = PART.DK,
): SealedDynCompleteness {
  const reasons = validatePairedManifest(cand, inc, expected, partName);
  const expectedCells = Object.values(expected).reduce((s, n) => s + n, 0);
  const validMap = (rows: RunScore[]) => {
    const m = new Map<string, number>();
    for (const r of rows) {
      if (r.part !== partName || !r.valid) continue;
      if (!(r.scenarioId in expected)) continue;
      const reps = expected[r.scenarioId];
      if (!Number.isInteger(r.rep) || r.rep < 0 || r.rep >= reps) continue;
      if (!isLawfulScore(r.score)) continue;
      const k = `${r.scenarioId}#${r.rep}`;
      if (!m.has(k)) m.set(k, r.score);
    }
    return m;
  };
  const cm = validMap(cand), im = validMap(inc);
  const pairedScores: number[] = [];
  for (const [sid, reps] of Object.entries(expected)) {
    for (let rep = 0; rep < reps; rep += 1) {
      const k = `${sid}#${rep}`;
      if (cm.has(k) && im.has(k)) pairedScores.push(cm.get(k) as number);
    }
  }
  const validPairedCells = pairedScores.length;
  const complete = reasons.length === 0 && validPairedCells === expectedCells;
  const partialMean = validPairedCells > 0 ? pairedScores.reduce((s, x) => s + x, 0) / validPairedCells : null;
  return {
    expectedCells,
    validPairedCells,
    complete,
    ...(complete
      ? {}
      : {
          label: `incomplete (${validPairedCells} of ${expectedCells} paired cells)`,
          partialMean,
        }),
    reasons,
  };
}

/** Gate 6 / R2-AS4 paired-manifest completeness, exact-coordinate, and finite-score validator.
 * Must run BEFORE `compare()` on held-out dynamics (or any strict paired manifest) so that:
 *   - missing 1 row FAILS CLOSED (never silently grades 47:47),
 *   - extra/unexpected rep (e.g. rep 16 / 17th rep or negative/non-integer rep in a valid stratum) FAILS CLOSED,
 *   - duplicate `(scenarioId, rep)` row FAILS CLOSED (never silently collapses to 48:48 via Map overwrite),
 *   - non-finite (`NaN`, `Infinity`, `-Infinity`) or out-of-range (`< 0` or `> 1`) score FAILS CLOSED,
 *   - wrong stratum count / rep structure (e.g., 48x1 instead of 3x16) FAILS CLOSED,
 *   - unknown part tag FAILS CLOSED.
 */
export function validatePairedManifest(
  cand: RunScore[],
  inc: RunScore[],
  expected: Record<string, number>,
  partName?: string,
): string[] {
  const reasons: string[] = [];
  const entries = Object.entries(expected);
  if (entries.length === 0) {
    reasons.push("manifest: expected coordinate table is empty (fail closed)");
    return reasons;
  }
  for (const [sid, reps] of entries) {
    if (!Number.isInteger(reps) || reps <= 0) {
      reasons.push(`manifest: invalid expected rep count ${JSON.stringify(reps)} for ${JSON.stringify(sid)}`);
    }
  }
  const checkArm = (rows: RunScore[], label: string) => {
    const filtered = partName ? rows.filter((r) => r.part === partName) : rows;
    const seen = new Map<string, number>();
    for (const r of filtered) {
      if (!(r.scenarioId in expected)) {
        reasons.push(`${label}: unexpected scenarioId ${JSON.stringify(r.scenarioId)} in ${partName ?? "manifest"}`);
        continue;
      }
      const expectedReps = expected[r.scenarioId];
      if (!Number.isInteger(r.rep) || r.rep < 0 || r.rep >= expectedReps) {
        reasons.push(
          `${label}: unexpected/out-of-range rep ${JSON.stringify(r.rep)} for ${r.scenarioId} (expected 0..${expectedReps - 1}; fail closed)`,
        );
        continue;
      }
      const key = `${r.scenarioId}#${r.rep}`;
      seen.set(key, (seen.get(key) ?? 0) + 1);
      if ((seen.get(key) ?? 0) > 1) {
        reasons.push(`${label}: duplicate (scenarioId, rep) row ${key} (fail closed)`);
      }
      if (!r.valid) {
        reasons.push(`${label}: invalid row ${key} in strict paired manifest`);
      }
      if (!isLawfulScore(r.score)) {
        reasons.push(`${label}: non-finite or unlawful score ${String(r.score)} on ${key} (must be finite in [0, 1]; fail closed)`);
      }
    }
    for (const [sid, reps] of entries) {
      for (let rep = 0; rep < reps; rep += 1) {
        const key = `${sid}#${rep}`;
        if (!seen.has(key)) {
          reasons.push(`${label}: missing expected row ${key} (${sid} requires ${reps} paired reps)`);
        }
      }
    }
  };
  checkArm(cand, "candidate");
  checkArm(inc, "champion");
  return reasons;
}

/** Top-line non-inferiority (scoring.md section 9): ΔSTATIC and ΔDYNAMICS lower bounds > −tol, the core's `compare` on
 * each top-line's runs (same seed, resamples and weighting as the rule). Reasons; [] = both hold.
 * When `expectedHeldoutDyn` is provided on `split === "heldout"`, enforces strict manifest completeness & uniqueness
 * BEFORE calling `compare()` (Astra Gate 6 contract + R2-AS4-A1). */
export function topLineGate(
  cand: RunScore[],
  inc: RunScore[],
  rule: PromotionRule,
  tols: TopLineTols,
  split: string,
  expectedHeldoutDyn?: Record<string, number>,
): string[] {
  const reasons: string[] = [];
  const allowedParts = new Set([...STATIC_PARTS, ...DYN_PARTS]);
  for (const [label, rows] of [["candidate", cand], ["champion", inc]] as const) {
    const bad = rows.find((r) => r.part === undefined || !allowedParts.has(r.part));
    if (bad) {
      reasons.push(`${label}: unknown part tag ${JSON.stringify(bad.part)} on ${bad.scenarioId}#${bad.rep}`);
    }
  }
  if (reasons.length) return reasons;
  if (split === "heldout" && expectedHeldoutDyn && Object.keys(expectedHeldoutDyn).length > 0) {
    const status = assessSealedDynCompleteness(cand, inc, expectedHeldoutDyn, PART.DK);
    if (!status.complete) {
      const nVal = status.partialMean !== null && status.partialMean !== undefined ? ` (n-cell value ${status.partialMean.toFixed(3)}, NOT K_D)` : "";
      return [
        `DYNAMICS held-out: ${status.label} — final apparatus incomplete, NOT ADOPTED${nVal}`,
        ...status.reasons,
      ];
    }
  }
  for (const line of ["static", "dynamics"] as const) {
    const tol = line === "static" ? (split === "heldout" ? tols.staticHeldout : tols.static)
      : (split === "heldout" ? tols.dynamicsHeldout : tols.dynamics);
    const a = onLine(cand, line), b = onLine(inc, line);
    if (!a.length || !b.length) {
      reasons.push(`top-line ${line.toUpperCase()}: no paired runs`);
      continue;
    }
    const sub = topLineRule(rule, line);
    if (!Object.keys(sub.parts ?? {}).length) continue;
    let c;
    try {
      c = compare(a, b, sub);
    } catch (e) {
      reasons.push(`top-line ${line.toUpperCase()}: ${e instanceof Error ? e.message : String(e)}`);
      continue;
    }
    if (!(c.objective.lower > -tol)) {
      reasons.push(`top-line ${line.toUpperCase()} lower bound ${c.objective.lower} <= -${tol} (delta ${c.objective.delta})`);
    }
  }
  return reasons;
}

const smean = (rs: RunScore[]): number | null => {
  const by = new Map<string, number[]>();
  for (const r of rs.filter((x) => x.valid)) by.set(r.scenarioId, [...(by.get(r.scenarioId) ?? []), r.score]);
  return by.size ? [...by.values()].reduce((s, v) => s + v.reduce((x, y) => x + y, 0) / v.length, 0) / by.size : null;
};

/** The guard per top-line (scoring.md section 9): each top-line's guard scenario mean >= the incumbent's − its tol.
 * Guard runs are known-only: STATIC guard = static_known runs, DYNAMICS guard = dyn_known runs. A top-line with no
 * guard runs in either arm is not judged (named). */
export function topLineGuard(cand: RunScore[], inc: RunScore[], tols: Pick<TopLineTols, "guardStatic" | "guardDynamics">): { reasons: string[]; lines: string[] } {
  const reasons: string[] = [], lines: string[] = [];
  for (const line of ["static", "dynamics"] as const) {
    const tol = line === "static" ? tols.guardStatic : tols.guardDynamics;
    const g = smean(onLine(cand, line)), i = smean(onLine(inc, line));
    if (g === null || i === null) {
      lines.push(`guard ${line.toUpperCase()}: no guard runs (not judged)`);
      continue;
    }
    lines.push(`guard ${line.toUpperCase()} ${g.toFixed(4)} vs incumbent ${i.toFixed(4)} - ${tol}`);
    if (!(g >= i - tol)) reasons.push(`guard ${line.toUpperCase()} ${g.toFixed(4)} < incumbent ${i.toFixed(4)} - ${tol}`);
  }
  return { reasons, lines };
}

export const PART_VOID_FRAC = 0.10;   // P-14 (RULINGS 11:04Z Dec 2): the 10 % per-part void

/** P-14: a part that lost more than 10 % of its planned scenarios (no cell valid in both arms: invalid runs, dropped
 * tasks) voids the generation (re-run, no verdict). `planned` = the part's planned dev scenarios. null = no void. */
export function partVoid(planned: Record<string, string[]>, cand: RunScore[], inc: RunScore[], frac = PART_VOID_FRAC): string | null {
  const ok = new Set(inc.filter((r) => r.valid).map((r) => `${r.scenarioId}#${r.rep}`));
  const paired = new Set(cand.filter((r) => r.valid && ok.has(`${r.scenarioId}#${r.rep}`)).map((r) => r.scenarioId));
  const out: string[] = [];
  for (const [part, scen] of Object.entries(planned)) {
    if (!scen.length) continue;
    const lost = scen.filter((s) => !paired.has(s)).length;
    if (lost / scen.length > frac + 1e-12) out.push(`part ${part} lost ${lost} of ${scen.length} planned scenarios (> ${Math.round(frac * 100)} %)`);
  }
  return out.length ? `P-14 per-part void: ${out.join("; ")}` : null;
}

/** The planned dev scenarios of each part of a dynamics exam (P-14's denominator), from the built dev list. */
export function plannedByPart(dev: string[], exam: DynExam, isFt: (s: string) => boolean): Record<string, string[]> {
  const out: Record<string, string[]> = { [PART.SK]: [], [PART.SF]: [], [PART.DK]: [] };
  for (const s of dev) out[isDynScenario(s, exam) ? PART.DK : isFt(s) ? PART.SF : PART.SK].push(s);
  return out;
}

// ---------------------------------------------------------------- report (Amendment 8)

export interface NodeRow { line: "STATIC" | "DYNAMICS"; category: string; taskType: string; K: number | null; F: number | null;
  value: number | null; scenarios: number; validPct: number | null; ref?: number | null }

/** OVERALL / STATIC / DYNAMICS of a set of tagged runs (scenario means inside each part, phase A of P-14). */
export function topLines(rs: RunScore[]): { overall: number | null; static: number | null; dynamics: number | null;
  ks: number | null; fs: number | null; kd: number | null } {
  const ks = smean(rs.filter((r) => r.part === PART.SK)), fs = smean(rs.filter((r) => r.part === PART.SF));
  const kd = smean(rs.filter((r) => r.part === PART.DK));
  const st = ks !== null && fs !== null ? 0.5 * ks + 0.5 * fs : fs === null && !rs.some((r) => r.part === PART.SF) ? ks : null;
  const dy = kd;
  return { overall: st !== null && dy !== null ? 0.5 * st + 0.5 * dy : null, static: st, dynamics: dy, ks, fs, kd };
}

/** Category / task type of a run: DYNAMICS from dynamics.tasks[tid]; STATIC from `staticNode` (the family). */
export function nodeRows(rs: RunScore[], exam: DynExam, staticNode: (scenario: string) => { category: string; taskType: string } | null,
  ref?: RunScore[]): NodeRow[] {
  const groups = new Map<string, { line: "STATIC" | "DYNAMICS"; category: string; taskType: string; runs: RunScore[]; ref: RunScore[] }>();
  const place = (r: RunScore, into: "runs" | "ref") => {
    let n: { line: "STATIC" | "DYNAMICS"; category: string; taskType: string } | null;
    if (isDynScenario(r.scenarioId, exam)) {
      const tid = tidOf(r.scenarioId);
      const tasks = exam.dynamics?.tasks ?? {};
      const t = tid ? tasks[tid] : (Object.keys(tasks).length === 1 ? Object.values(tasks)[0] : undefined);
      n = { line: "DYNAMICS", category: t?.category ?? "uncategorized", taskType: t?.task_type ?? "untyped" };
    } else {
      const s = staticNode(r.scenarioId);
      n = s ? { line: "STATIC", ...s } : null;
    }
    if (!n) return;
    const k = `${n.line}\u0000${n.category}\u0000${n.taskType}`;
    const g = groups.get(k) ?? { ...n, runs: [], ref: [] };
    g[into].push(r);
    groups.set(k, g);
  };
  for (const r of rs) place(r, "runs");
  for (const r of ref ?? []) place(r, "ref");
  const val = (x: RunScore[]) => {
    const k = smean(x.filter((r) => r.part !== PART.SF)), f = smean(x.filter((r) => r.part === PART.SF));
    return { K: k, F: f, value: k !== null && f !== null ? 0.5 * k + 0.5 * f : (f === null ? k : f) };
  };
  return [...groups.values()].sort((a, b) => (a.line + a.category + a.taskType).localeCompare(b.line + b.category + b.taskType))
    .map((g) => {
      const v = val(g.runs);
      return { line: g.line, category: g.category, taskType: g.taskType, ...v, scenarios: new Set(g.runs.map((r) => r.scenarioId)).size,
        validPct: g.runs.length ? Math.round((1000 * g.runs.filter((r) => r.valid).length) / g.runs.length) / 10 : null,
        ...(ref ? { ref: val(g.ref).value } : {}) };
    });
}

const x3 = (v: number | null | undefined, na = "-"): string => (v === null || v === undefined || !Number.isFinite(v) ? na : v.toFixed(3));
const dref = (v: number | null | undefined, r: number | null | undefined, na = "-") =>
  (v === null || v === undefined || r === null || r === undefined || !Number.isFinite(v) || !Number.isFinite(r)
    ? na : `${v - r >= 0 ? "+" : ""}${(v - r).toFixed(3)}`);

/** The report lines (STATUS, dossier): the three headlines, then one table per top-line by category and task type.
 * Aggregates only: no task id, no scenario id (the dossier's D44 opacity). `ref`: the frozen reference's runs.
 * R2-AS1 rev 2: when `exam.first_time?.repeated_dev` is true, F_S carries the explicit "repeated, not first-time" label.
 * R2-AS3: missing/NaN top-line values (e.g. absent `dyn_known` rows) print "N/A" in the headline lines, never 0 or pass.
 * R2-AS4-A1: when `expectedHeldoutDyn` is provided and any of the 48 paired sealed dynamics cells is missing/invalid
 * on either arm (`rs` vs `pairedIncumbent`, or `rs` alone if `pairedIncumbent` is omitted), BOTH `OVERALL` and
 * `DYNAMICS` print `"incomplete (n of 48 paired cells)"` with the n-cell partial value beside it and NEVER call it
 * the `K_D` level (no reduced-denominator headline). */
export function topLineReport(rs: RunScore[], exam: DynExam, staticNode: (scenario: string) => { category: string; taskType: string } | null,
  ref?: RunScore[], label = "[H2, tracker, PhysX 960 Hz]",
  opts?: { expectedHeldoutDyn?: Record<string, number>; pairedIncumbent?: RunScore[] }): string[] {
  if (!dynOn(exam)) return [];
  const t = topLines(rs), tr = ref ? topLines(ref) : undefined;
  const rows = nodeRows(rs, exam, staticNode, ref);
  const ftNote = exam.first_time?.repeated_dev ? " (repeated, not first-time)" : "";
  const expDyn = opts?.expectedHeldoutDyn;
  const dynStatus = expDyn && Object.keys(expDyn).length > 0
    ? assessSealedDynCompleteness(rs, opts?.pairedIncumbent ?? rs, expDyn, PART.DK)
    : null;
  const incomplete = dynStatus !== null && !dynStatus.complete;
  const nValStr = dynStatus?.partialMean !== null && dynStatus?.partialMean !== undefined
    ? ` (${dynStatus.validPairedCells}-cell value ${dynStatus.partialMean.toFixed(3)}; not K_D)`
    : "";
  const table = (line: "STATIC" | "DYNAMICS") => [
    "", `| ${line} category | task type | K | F | value | ref | value - ref | scenarios | valid % |`, "|---|---|---|---|---|---|---|---|---|",
    ...rows.filter((r) => r.line === line).map((r) =>
      `| ${r.category} | ${r.taskType} | ${x3(r.K)} | ${x3(r.F)} | ${x3(r.value)} | ${x3(r.ref)} | ${dref(r.value, r.ref)} | ${r.scenarios} | ${r.validPct ?? "-"} |`),
  ];
  const overallLine = incomplete
    ? `OVERALL   ${dynStatus!.label}${nValStr}   (final apparatus incomplete, NOT ADOPTED)`
    : `OVERALL   ${x3(t.overall, "N/A")}   ref ${x3(tr?.overall)}   Δref ${dref(t.overall, tr?.overall)}   (not comparable with any earlier O)`;
  const dynamicsLine = incomplete
    ? `DYNAMICS  ${dynStatus!.label}${nValStr}   ${label}`
    : `DYNAMICS  ${x3(t.dynamics, "N/A")}   ref ${x3(tr?.dynamics)}   Δref ${dref(t.dynamics, tr?.dynamics)}   (K_D ${x3(t.kd, "N/A")})   ${label}`;
  return [
    "",
    "## Top-lines (Amendment 8; OVERALL = 1/2 STATIC + 1/2 DYNAMICS, STATIC = 1/2 K_S + 1/2 F_S, DYNAMICS = K_D: no first-time dynamics part)",
    "",
    overallLine,
    `STATIC    ${x3(t.static, "N/A")}   ref ${x3(tr?.static)}   Δref ${dref(t.static, tr?.static)}   (K_S ${x3(t.ks, "N/A")}, F_S ${x3(t.fs, "N/A")}${ftNote})`,
    dynamicsLine,
    ...table("STATIC"),
    ...table("DYNAMICS"),
  ];
}

/** STATIC category / task type of a scenario: the category is the task family (D99; the old suite's categories), the
 * task type the exam spec's `task_type` when it has one, else the family again (the old suite has one type per family).
 * A sealed token (no family until the Vault's release) has none. */
export function staticNodeOf(scenario: string, exam: Era2Exam): { category: string; taskType: string } | null {
  const f = familyOf(scenario, exam);
  if (f === null) return null;
  const name = FAMILIES[f] ?? `family ${f}`;
  const t = tidOf(scenario);
  const spec = t ? ((exam.graduated?.tasks?.[t] ?? exam.first_time?.tasks?.[t]) as { task_type?: string } | undefined) : undefined;
  return { category: name, taskType: spec?.task_type ?? name };
}
