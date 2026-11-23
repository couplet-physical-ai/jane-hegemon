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
  const tid = /^(T\d{3})\//.exec(scenario)?.[1];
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
  ];
}
