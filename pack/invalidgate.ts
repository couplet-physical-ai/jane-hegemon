// L12 boundary (exam key `invalid_task_gate`, overseer ruling Nov 28 05:39Z: "a sim fault must not quietly decide a
// verdict"; jh-l12-boundary-js). Per task and per arm, the INVALID fraction of a generation's scored episodes; when ANY
// arm exceeds the exam's max_frac (0.05) on a task, that task is left out of the gate for BOTH arms, and it is named in
// the generation's record (gens/gen-K/night-gate.json `invalid_tasks`, lineage.log) with each arm's count.
//
// Generic: keyed on each episode's own invalid flag and reason (stage/round.py writes `metrics.episodes`,
// `metrics.episodes_invalid` and `metrics.invalid_reason` on every RunScore under the key: an episode that ran and came
// back invalid for any reason (a blow-up, apparatus integrity, a cap over-turn past 50 deg, a wall-cap time-out, ...);
// a cell that never ran (cut off) is no episode), never on a list of task ids. The task of a row is its scenario id's
// first part (`T781/nominal/reg` -> T781). Without the key nothing here runs (pack.ts never calls it).
import type { RunScore } from "../../hegemon/core/pack.ts";

export interface InvalidGate {
  /** a task whose INVALID fraction in any arm is above this is left out of the gate for both arms (ruling: 0.05) */
  maxFrac: number;
}

/** The exam's `invalid_task_gate` block ({"max_frac": 0.05}), or undefined. A malformed block throws (fail closed). */
export function invalidGateFor(exam: { invalid_task_gate?: unknown }): InvalidGate | undefined {
  const g = exam.invalid_task_gate as Record<string, unknown> | undefined | null;
  if (g === undefined || g === null) return undefined;
  if (typeof g !== "object" || Array.isArray(g)) throw new Error("exam invalid_task_gate must be an object {\"max_frac\": 0.05}");
  const f = g.max_frac;
  if (typeof f !== "number" || !Number.isFinite(f) || !(f > 0 && f < 1)) {
    throw new Error(`exam invalid_task_gate.max_frac ${JSON.stringify(f)}: want a number in (0, 1) (the ruling: 0.05)`);
  }
  return { maxFrac: f };
}

export const taskOf = (scenarioId: string): string => scenarioId.split("/")[0];

export interface ArmCount { invalid: number; episodes: number; frac: number; reasons: string[];
  /** the largest cap turn past its seat a cap task's judge recorded in the arm's cells of the task (blowup_check v2) */
  cap_turn_max?: number;
  /** exam episode_wall (stage/wallcap.py "TIMED-OUT split"): the arm's TIMED-OUT attempts on the task per cause, absent
   * when none was cut. policy = scored failures (not INVALID); apparatus and unattributed = INVALID attempts (retried;
   * only a cell whose last attempt was cut stays INVALID and counts in `invalid`) */
  timed_out?: TimedOut }

/** TIMED-OUT attempts per cause (stage/round.py `metrics.timed_out`) */
export type TimedOut = Partial<Record<"policy" | "apparatus" | "unattributed", number>>;

const CAUSES = ["policy", "apparatus", "unattributed"] as const;

function addTimedOut(into: TimedOut | undefined, v: unknown): TimedOut | undefined {
  if (!v || typeof v !== "object") return into;
  let out = into;
  for (const c of CAUSES) {
    const n = int((v as Record<string, unknown>)[c]);
    if (n) out = { ...(out ?? {}), [c]: (out?.[c] ?? 0) + n };
  }
  return out;
}

const int = (v: unknown): number | null => (typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null);

/** Per task: the arm's INVALID episodes, its episodes and their fraction (rows carrying the key's counts only).
 * null when no row of the arm carries them (rows from before the key: the arm is "uncounted", never guessed). */
export function taskCounts(rows: RunScore[]): Map<string, ArmCount> | null {
  if (!rows.some((r) => int(r.metrics?.episodes) !== null)) return null;
  const out = new Map<string, ArmCount>();
  for (const r of rows) {
    const n = int(r.metrics?.episodes);
    if (n === null) continue;
    const bad = Math.min(n, int(r.metrics?.episodes_invalid) ?? 0);
    const t = taskOf(r.scenarioId);
    const c = out.get(t) ?? { invalid: 0, episodes: 0, frac: 0, reasons: [] };
    c.invalid += bad;
    c.episodes += n;
    const turn = r.metrics?.cap_turn_past_seat_deg_max;
    if (typeof turn === "number" && Number.isFinite(turn)) c.cap_turn_max = Math.max(c.cap_turn_max ?? turn, turn);
    const to = addTimedOut(c.timed_out, r.metrics?.timed_out);
    if (to) c.timed_out = to;
    const why = r.metrics?.invalid_reason;
    if (bad && typeof why === "string") {
      for (const w of why.split("; ")) if (w && !c.reasons.includes(w) && c.reasons.length < 5) c.reasons.push(w.slice(0, 160));
    }
    out.set(t, c);
  }
  for (const c of out.values()) c.frac = c.episodes ? Math.round((c.invalid / c.episodes) * 10000) / 10000 : 0;
  return out;
}

export interface InvalidTasks {
  max_frac: number;
  /** every task with any INVALID episode in any arm: each arm's count */
  tasks: Record<string, Record<string, ArmCount>>;
  /** the tasks left out of the gate for both arms (any arm above max_frac), sorted */
  dropped: { task: string; arms: Record<string, ArmCount> }[];
  /** arms whose rows carry no counts (from before the key): they drop nothing */
  uncounted: string[];
  /** exam episode_wall: each arm's TIMED-OUT attempts per cause over every task (only arms with any; absent when none) */
  timed_out?: Record<string, TimedOut>;
}

/** The ruling over the arms of one comparison (`arms`: name -> rows; a null entry is an arm the lineage does not have). */
export function invalidTaskFilter(arms: Record<string, RunScore[] | null>, g: InvalidGate): InvalidTasks {
  const counts: [string, Map<string, ArmCount>][] = [];
  const uncounted: string[] = [];
  for (const [name, rows] of Object.entries(arms)) {
    if (rows === null) continue;
    const c = taskCounts(rows);
    if (c === null) uncounted.push(name);
    else counts.push([name, c]);
  }
  const tasks: InvalidTasks["tasks"] = {};
  const dropped: InvalidTasks["dropped"] = [];
  const all = [...new Set(counts.flatMap(([, c]) => [...c.keys()]))].sort();
  for (const t of all) {
    const per: Record<string, ArmCount> = {};
    for (const [name, c] of counts) per[name] = c.get(t) ?? { invalid: 0, episodes: 0, frac: 0, reasons: [] };
    if (Object.values(per).some((c) => c.invalid > 0 || c.cap_turn_max !== undefined || c.timed_out !== undefined)) tasks[t] = per;
    if (Object.values(per).some((c) => c.frac > g.maxFrac)) dropped.push({ task: t, arms: per });
  }
  const timedOut: Record<string, TimedOut> = {};
  for (const [name, c] of counts) {
    let to: TimedOut | undefined;
    for (const x of c.values()) to = addTimedOut(to, x.timed_out);
    if (to) timedOut[name] = to;
  }
  return { max_frac: g.maxFrac, tasks, dropped, uncounted, ...(Object.keys(timedOut).length ? { timed_out: timedOut } : {}) };
}

/** The rows without the dropped tasks' cells. */
export function dropTasks(rows: RunScore[], dropped: ReadonlySet<string>): RunScore[] {
  return dropped.size ? rows.filter((r) => !dropped.has(taskOf(r.scenarioId))) : rows;
}

const pct = (c: ArmCount) => `${c.invalid} of ${c.episodes} INVALID (${(100 * c.frac).toFixed(1)} %)` +
  (c.cap_turn_max !== undefined ? `, cap turn past seat up to ${c.cap_turn_max} deg` : "");

/** The generation report's lines: one per dropped task, each arm's count (lineage.log; the record holds the rest). */
export function invalidTaskLines(r: InvalidTasks, gen: number, id: string): string[] {
  const out = r.dropped.map((d) => `gen ${gen} invalid-task gate (${id}): ${d.task} left out of the gate for both arms ` +
    `(an arm above ${(100 * r.max_frac).toFixed(0)} % INVALID): ${Object.entries(d.arms).map(([a, c]) => `${a} ${pct(c)}`).join(", ")}` +
    `${[...new Set(Object.values(d.arms).flatMap((c) => c.reasons))].length ? `; reasons: ${[...new Set(Object.values(d.arms).flatMap((c) => c.reasons))].slice(0, 3).join(" | ")}` : ""}`);
  if (r.uncounted.length) out.push(`gen ${gen} invalid-task gate (${id}): no INVALID counts in ${r.uncounted.join(", ")} (rows from before the key): those arms drop nothing`);
  for (const [a, t] of Object.entries(r.timed_out ?? {})) {   // exam episode_wall: every arm's time-outs, per cause
    out.push(`gen ${gen} invalid-task gate (${id}): time-outs in ${a}: policy ${t.policy ?? 0} (scored failures), ` +
      `apparatus ${t.apparatus ?? 0}, unattributed ${t.unattributed ?? 0} (INVALID attempts, retried)`);
  }
  return out;
}
