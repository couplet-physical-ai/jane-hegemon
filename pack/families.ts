/**
 * Era 2 (D99): the dossier's per-family aggregates (stage/families.py is the python side: the same families, the same
 * arithmetic). Keyed on the exam's `era: 2`; an Era-1 exam (lineage 8) gets nothing from here.
 *
 * Aggregates only: a family's K (known scenario mean), F (first-time scenario mean, the champion's cold runs), O and the
 * number of scenarios behind each (called "cases": the section passes the Veil's vocabulary); never a task id, a scenario id or a per-scenario number (D44's opaque first-time
 * part). The family names pass the Veil (tested).
 */

import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { RunScore } from "../../hegemon/core/pack.ts";
import { tidOf } from "./tid.ts";

const REPO = resolve(fileURLToPath(import.meta.url), "..", "..");

export const FAMILIES: Record<number, string> = {
  0: "pick-and-place", 1: "insertion and assembly", 2: "pouring and scooping", 3: "articulated objects",
  4: "soft and deformable", 5: "tool use", 6: "wiping and cleaning", 7: "in-hand reorienting",
  8: "precise lab handling", 9: "long multi-step jobs",
};

export interface Era2Exam {
  era?: number;
  families?: number[];
  task?: string;
  task_family?: number;
  conditions?: string[];
  profiles?: string[];
  graduated?: { tasks?: Record<string, { family?: number; conditions?: string[]; profiles?: string[] }> };
  first_time?: { tasks?: Record<string, { family?: number }> };
}

export const era2On = (exam: Era2Exam): boolean => exam.era === 2;

const tasksDir = (): string => process.env.JH_TASKS_DIR ?? join(REPO, "tasks");

/** stage/families.py family_of for dev scenarios: the base task's `task_family` (0), a task's spec or task.json
 * `family` (absent 0); a sealed token (F...) has none (null). */
export function familyOf(scenario: string, exam: Era2Exam): number | null {
  if (/^F[A-Za-z0-9-]+-[0-9a-f]{8}$/.test(scenario)) return null;
  const tid = tidOf(scenario);
  if (!tid) return exam.task_family ?? 0;
  const spec = exam.graduated?.tasks?.[tid] ?? exam.first_time?.tasks?.[tid];
  if (spec && typeof spec.family === "number") return spec.family;
  const tj = join(tasksDir(), tid, "task.json");
  if (existsSync(tj)) {
    try {
      const f = (JSON.parse(readFileSync(tj, "utf8")) as { family?: number }).family;
      return typeof f === "number" ? f : 0;
    } catch {
      return 0;
    }
  }
  return 0;
}

const smean = (rs: RunScore[]): number | null => {
  const by = new Map<string, number[]>();
  for (const r of rs.filter((x) => x.valid)) by.set(r.scenarioId, [...(by.get(r.scenarioId) ?? []), r.score]);
  return by.size ? [...by.values()].reduce((s, v) => s + v.reduce((a, b) => a + b, 0) / v.length, 0) / by.size : null;
};

export interface FamilyRow { family: number; name: string; K: number | null; F: number | null; O: number | null; k: number; f: number }

/** Per-family K, F, O of a set of runs (RunScore.part: known | first_time; untagged = known). */
export function perFamily(runs: RunScore[], exam: Era2Exam): FamilyRow[] {
  const groups = new Map<number, RunScore[]>((exam.families ?? []).map((f) => [f, []]));
  for (const r of runs) {
    const f = familyOf(r.scenarioId, exam);
    if (f !== null) groups.set(f, [...(groups.get(f) ?? []), r]);
  }
  return [...groups.entries()].sort((a, b) => a[0] - b[0]).map(([f, rs]) => {
    const kn = rs.filter((r) => r.part !== "first_time");
    const ft = rs.filter((r) => r.part === "first_time");
    const K = smean(kn), F = smean(ft);
    return { family: f, name: FAMILIES[f] ?? `family ${f}`, K, F, O: K !== null && F !== null ? 0.5 * K + 0.5 * F : null,
      k: new Set(kn.map((r) => r.scenarioId)).size, f: new Set(ft.map((r) => r.scenarioId)).size };
  });
}

/** The Era-1 line's scenarios: the base task's (when family 0) and every family-0 graduated task's (dev profiles). */
export function era1Scenarios(exam: Era2Exam): string[] {
  const out: string[] = [];
  if ((exam.task_family ?? 0) === 0 && exam.task)
    for (const c of exam.conditions ?? []) for (const p of exam.profiles ?? []) out.push(`${exam.task}/${c}/${p}`);
  for (const [t, s] of Object.entries(exam.graduated?.tasks ?? {}).sort())
    if ((s.family ?? familyOf(`${t}/x/y`, exam)) === 0)
      for (const c of s.conditions ?? []) for (const p of s.profiles ?? []) out.push(`${t}/${c}/${p}`);
  return out;
}

const x3 = (v: number | null): string => (v === null ? "-" : v.toFixed(3));

/** The dossier's Era-2 section (only with `era: 2`): the headline, the family table and the Era-1 line. */
export function era2Dossier(runs: RunScore[], exam: Era2Exam): string[] {
  if (!era2On(exam)) return [];
  const kn = runs.filter((r) => r.part !== "first_time"), ft = runs.filter((r) => r.part === "first_time");
  const K = smean(kn), F = smean(ft), O = K !== null && F !== null ? 0.5 * K + 0.5 * F : null;
  const rows = perFamily(runs, exam);
  const want = new Set(era1Scenarios(exam));
  const e1 = smean(runs.filter((r) => want.has(r.scenarioId)));
  return [
    "",
    "## Era 2 by task family (the champion's dev runs; aggregates only)",
    "",
    `Era 2 objective O ${x3(O)} (known K ${x3(K)}, first-time F ${x3(F)}). Families are reporting, not gates: promotion is ` +
      "on O over every case, unchanged. A new family starts near zero; that is the new yardstick, not a regression.",
    "",
    "| family | known K | first-time F | O | known cases | first-time cases |",
    "|---|---|---|---|---|---|",
    ...rows.map((r) => `| ${r.name} | ${x3(r.K)} | ${x3(r.F)} | ${x3(r.O)} | ${r.k} | ${r.f} |`),
    "",
    `Era-1 line (pick-and-place only, on the ${want.size} retained pick-and-place cases): K ${x3(e1)}.`,
    ...chainsDossier(runs),
  ];
}

/** L13 chain judge (tasks/kit/chainjudge.py; reporting): the long chains' aggregates, the same
 * arithmetic as stage/families.py chains. Empty when no run carries `stage_credit` (every dossier before L13 is
 * byte-identical). Aggregates only: no task id, no scenario id, no stage name; styles of work by their plain names. */
export const STYLE_NAMES: Record<string, string> = {
  P: "prep and measure", I: "instrument", X: "fixture and run", H: "hot handling", M: "mechanical test and post",
  R: "record and disposition", "-": "unstyled",
};

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const mmean = (rs: RunScore[], key: string): number | null => {
  const by = new Map<string, number[]>();
  for (const r of rs) {
    const v = num(r.metrics?.[key]);
    if (r.valid && v !== null) by.set(r.scenarioId, [...(by.get(r.scenarioId) ?? []), v]);
  }
  return by.size ? [...by.values()].reduce((s, v) => s + v.reduce((a, b) => a + b, 0) / v.length, 0) / by.size : null;
};

export interface ChainsSummary { cells: number; full: number; starts: number; stageCredit: number | null;
  chainSuccess: number | null; runScore: number | null; startCredit: number | null; firstFailedAt: number | null;
  byStyle: { style: string; stages: number; passed: number }[] }

export function chainsSummary(runs: RunScore[]): ChainsSummary | null {
  const rs = runs.filter((r) => r.valid && num(r.metrics?.stage_credit) !== null);
  if (!rs.length) return null;
  const start = (r: RunScore): number => num(r.metrics?.stage_start) ?? 1;
  const full = rs.filter((r) => start(r) === 1), short = rs.filter((r) => start(r) > 1);
  const style = new Map<string, number[]>();
  const ff: number[] = [];
  for (const r of rs) {
    const ps = String(r.metrics?.stage_pass ?? "").split(",").filter((p) => p !== "");
    const sy = String(r.metrics?.stage_style ?? "");
    ps.forEach((p, i) => { const k = i < sy.length ? sy[i] : "-"; style.set(k, [...(style.get(k) ?? []), Number(p)]); });
    if (ps.length) {
      const k = num(r.metrics?.stage_first_failed);
      ff.push(k !== null ? (k - 1) / ps.length : 1);
    }
  }
  return { cells: rs.length, full: full.length, starts: short.length, stageCredit: mmean(full, "stage_credit"),
    chainSuccess: mmean(full, "chain_success"), runScore: mmean(full, "run_score"), startCredit: mmean(short, "stage_credit"),
    firstFailedAt: ff.length ? ff.reduce((a, b) => a + b, 0) / ff.length : null,
    byStyle: [...style.entries()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
      .map(([s, v]) => ({ style: STYLE_NAMES[s] ?? s, stages: v.length, passed: v.reduce((a, b) => a + b, 0) / v.length })) };
}

export function chainsDossier(runs: RunScore[]): string[] {
  const c = chainsSummary(runs);
  if (!c) return [];
  return [
    "",
    "## Long chains: stage credit",
    "",
    `Stage credit ${x3(c.stageCredit)}, whole-chain success ${x3(c.chainSuccess)} and their even mix ${x3(c.runScore)} on ` +
      `${c.full} full-chain cases; ${c.starts} short cases that start part-way, their credit ${x3(c.startCredit)}; the ` +
      `first missed stage comes at ${x3(c.firstFailedAt)} of the way on average (1.000 = none missed).`,
    "",
    "| style of work | stages run | mean stage credit |",
    "|---|---|---|",
    ...c.byStyle.map((s) => `| ${s.style} | ${s.stages} | ${x3(s.passed)} |`),
  ];
}
