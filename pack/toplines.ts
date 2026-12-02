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
  /** the dynamics regression scenarios (their own allowance, counted per top-line) */
  regression?: { scenarios: string[]; reps: number };
  plan?: DynPlan;
}

export interface DynExam { dynamics?: DynamicsKey }

/** The names of the B8 inputs, in the order the error lists them. */
export const B8_INPUTS = ["tol_kd", "tol_kd_heldout", "tol_static", "tol_static_heldout", "tol_dynamics",
  "tol_dynamics_heldout", "guard_tol_static", "guard_tol_dynamics"] as const;

export const dynOn = (exam: DynExam): boolean => Boolean(exam.dynamics && Object.keys(exam.dynamics.tasks ?? {}).length);

export const dynTids = (exam: DynExam): string[] => (dynOn(exam) ? Object.keys(exam.dynamics?.tasks ?? {}).sort() : []);

/** A dynamics scenario: its task id is in `dynamics.tasks` (a sealed token never is: there is no F_D in L13). */
export function isDynScenario(scenario: string, exam: DynExam): boolean {
  if (!dynOn(exam)) return false;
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

/** Top-line non-inferiority (scoring.md section 9): ΔSTATIC and ΔDYNAMICS lower bounds > −tol, the core's `compare` on
 * each top-line's runs (same seed, resamples and weighting as the rule). Reasons; [] = both hold. */
export function topLineGate(cand: RunScore[], inc: RunScore[], rule: PromotionRule, tols: TopLineTols, split: string): string[] {
  const reasons: string[] = [];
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
      const t = exam.dynamics?.tasks[tidOf(r.scenarioId) as string];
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

const x3 = (v: number | null | undefined): string => (v === null || v === undefined ? "-" : v.toFixed(3));
const dref = (v: number | null | undefined, r: number | null | undefined) =>
  (v === null || v === undefined || r === null || r === undefined ? "-" : `${v - r >= 0 ? "+" : ""}${(v - r).toFixed(3)}`);

/** The report lines (STATUS, dossier): the three headlines, then one table per top-line by category and task type.
 * Aggregates only: no task id, no scenario id (the dossier's D44 opacity). `ref`: the frozen reference's runs. */
export function topLineReport(rs: RunScore[], exam: DynExam, staticNode: (scenario: string) => { category: string; taskType: string } | null,
  ref?: RunScore[], label = "[H2, tracker, PhysX 960 Hz]"): string[] {
  if (!dynOn(exam)) return [];
  const t = topLines(rs), tr = ref ? topLines(ref) : undefined;
  const rows = nodeRows(rs, exam, staticNode, ref);
  const table = (line: "STATIC" | "DYNAMICS") => [
    "", `| ${line} category | task type | K | F | value | ref | value - ref | scenarios | valid % |`, "|---|---|---|---|---|---|---|---|---|",
    ...rows.filter((r) => r.line === line).map((r) =>
      `| ${r.category} | ${r.taskType} | ${x3(r.K)} | ${x3(r.F)} | ${x3(r.value)} | ${x3(r.ref)} | ${dref(r.value, r.ref)} | ${r.scenarios} | ${r.validPct ?? "-"} |`),
  ];
  return [
    "",
    "## Top-lines (Amendment 8; OVERALL = 1/2 STATIC + 1/2 DYNAMICS, STATIC = 1/2 K_S + 1/2 F_S, DYNAMICS = K_D: no first-time dynamics part)",
    "",
    `OVERALL   ${x3(t.overall)}   ref ${x3(tr?.overall)}   Δref ${dref(t.overall, tr?.overall)}   (not comparable with any earlier O)`,
    `STATIC    ${x3(t.static)}   ref ${x3(tr?.static)}   Δref ${dref(t.static, tr?.static)}   (K_S ${x3(t.ks)}, F_S ${x3(t.fs)})`,
    `DYNAMICS  ${x3(t.dynamics)}   ref ${x3(tr?.dynamics)}   Δref ${dref(t.dynamics, tr?.dynamics)}   (K_D ${x3(t.kd)})   ${label}`,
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
