// D113 rules 2-4 (lineage 10+, exam champion_repeat.gate): the same-generation champion repeat the selection gate reads,
// closed. Nothing here runs without the exam key (lineages 1-9: pack.ts never calls it).
//
// Rule 2: the repeat counts only when its rows pass the core's own arm bar (core/loop.ts armComplete: >= 90 % of the dev
//   split's expected runs valid, the bar a candidate's dev arm passes); the paired comparison uses the cells valid on both
//   sides (core/stats.ts compare pairs valid rows by scenario and rep).
// Rule 3: a repeat missing or short when the candidates are scored has its missing cells run once more (stored cells
//   kept), bounded: 6 h after the last candidate's dev arm finished. Still short: the generation is void (no promotion,
//   not "champion retained", the plateau count unchanged, its candidates carried to the next generation by D92's ruling
//   file rounds/<id>/instrument-void.json `carry`).
// Rule 4: the gate never judges without the repeat: rows it cannot find, or a short repeat with no void decided, throw.
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import * as coreLoop from "../../hegemon/core/loop.ts";
import * as corePack from "../../hegemon/core/pack.ts";
import type { Pack, RunScore } from "../../hegemon/core/pack.ts";
import { repeatTag } from "./pairing.ts";

/** D113 rule 3: the repeat's bound after the last candidate's dev arm finished. */
export const REPEAT_BOUND_MS = 6 * 3600 * 1000;
/** The one rerun of the repeat's missing cells (evals/<tag>.json; its stage arms under the same name). */
export const rerunTag = (gen: number): string => `${repeatTag(gen)}-r1`;
/** gens/gen-K/void.json: the pack's void record (written once, when the void is decided). */
export const voidPath = (runDir: string, gen: number): string => join(runDir, "gens", `gen-${gen}`, "void.json");

type Exam = Pack["exam"];
const key = (r: Pick<RunScore, "scenarioId" | "rep">): string => `${r.scenarioId}#${r.rep}`;

/** The core's arm bar (core/loop.ts armComplete, ARM_COMPLETE_FRAC 0.9 of expectedRuns). A core older than the D113 PR
 * has no export; then the expression its `complete` has inline (pinned by pack/test/gate-closed.test.ts against that
 * core's source, so the two cannot drift). */
export function armComplete(exam: Exam, runs: RunScore[]): boolean {
  const f = (coreLoop as { armComplete?: (e: Exam, r: RunScore[], s: "dev") => boolean }).armComplete;
  if (typeof f === "function") return f(exam, runs, "dev");
  return runs.filter((r) => r.valid).length >= 0.9 * coreLoop.expectedRuns(exam, "dev");
}

/** Does the core record a void generation (Pack.voidGeneration)? An older core records it as "champion retained". */
export const coreVoidHook = (): boolean => (corePack as { VOID_GENERATION_HOOK?: unknown }).VOID_GENERATION_HOOK === true;

export interface RepeatRows {
  /** evals/g<K>-champ-repeat.json exists */
  found: boolean;
  /** evals/g<K>-champ-repeat-r1.json exists */
  rerun: boolean;
  /** the rows the gate reads: the stored repeat's, each cell not valid there replaced by the rerun's row where it has one */
  rows: RunScore[];
  valid: number;
  expected: number;
  complete: boolean;
}

function readRows(path: string): RunScore[] | null {
  if (!existsSync(path)) return null;
  try {
    const v = JSON.parse(readFileSync(path, "utf8")) as unknown;
    return Array.isArray(v) ? (v as RunScore[]) : null;
  } catch {
    return null;
  }
}

export function repeatRows(runDir: string, gen: number, exam: Exam): RepeatRows {
  const stored = readRows(join(runDir, "evals", `${repeatTag(gen)}.json`));
  const again = readRows(join(runDir, "evals", `${rerunTag(gen)}.json`));
  const byKey = new Map(again?.map((r) => [key(r), r] as const) ?? []);
  const rows = stored ? stored.map((r) => (r.valid ? r : byKey.get(key(r)) ?? r)) : [];
  const expected = coreLoop.expectedRuns(exam, "dev");
  return { found: stored !== null, rerun: again !== null, rows, valid: rows.filter((r) => r.valid).length, expected,
    complete: stored !== null && armComplete(exam, rows) };
}

/** The cells the one rerun runs: every stored repeat cell that is not valid ("scenario#rep"). */
export const missingCells = (rr: RepeatRows): string[] => rr.rows.filter((r) => !r.valid).map(key).sort();

/** When the last candidate's dev arm finished: the newest of its round's dev arm files (rounds/<id>/arms/dev-off|on
 * [-nK][.plan].json, written when the arm completes; .plan under a scoring plan), over `ids`. null: no candidate
 * has a dev arm. */
export function lastArmAt(runDir: string, ids: string[]): number | null {
  let last: number | null = null;
  for (const id of ids) {
    const arms = join(runDir, "rounds", id, "arms");
    if (!existsSync(arms)) continue;
    for (const f of readdirSync(arms)) {
      if (!/^dev-(off|on)(-n\d+)?(\.plan)?\.json$/.test(f)) continue;   // .plan: an arm under a scoring plan
      const t = statSync(join(arms, f)).mtimeMs;
      if (last === null || t > last) last = t;
    }
  }
  return last;
}

export interface VoidRecord {
  gen: number;
  void: true;
  rule: string;
  cause: string;
  repeat: { tag: string; found: boolean; valid: number; expected: number; need: number; rerun: { tag: string; ran: boolean; cells: number } };
  last_arm_at: string;
  deadline: string;
  decided_at: string;
  candidates: string[];
  carry: { gen: number; ids: string[]; skipped: { id: string; why: string }[] };
  core_records_void: boolean;
  /** D122 (exam night_gate): the void is a drift trip of the stored nights; the next generation re-scores all of them */
  drift?: boolean;
}

export function readVoid(runDir: string, gen: number): VoidRecord | null {
  try {
    const v = JSON.parse(readFileSync(voidPath(runDir, gen), "utf8")) as VoidRecord;
    return v?.void === true ? v : null;
  } catch {
    return null;
  }
}

/** D113 rule 8: is `generation` the run-again of a void generation (a void record whose carry names it, with at least one
 * candidate)? Then its carries take every slot, the drafter's included; the generation after drafts normally. */
export function voidCarriedInto(runDir: string, generation: number): boolean {
  const gens = join(runDir, "gens");
  if (!runDir || !existsSync(gens)) return false;
  return readdirSync(gens).filter((d) => /^gen-\d+$/.test(d)).some((g) => {
    const v = readVoid(runDir, Number(g.slice(4)));
    return v !== null && v.carry?.gen === generation && (v.carry.ids?.length ?? 0) > 0;
  });
}

/** The clock D113 rule 3 runs on (tests and the replay inject one). `wait(ms, p)`: until `p` settles or `ms` pass. */
export const clock = {
  now: (): number => Date.now(),
  wait: (ms: number, p?: Promise<unknown>): Promise<void> => new Promise<void>((res) => {
    const t = setTimeout(res, Math.max(0, ms));
    void p?.finally(() => {
      clearTimeout(t);
      res();
    });
  }),
};

export interface SettleDeps {
  rows(): RepeatRows;
  /** when the last candidate's dev arm finished (ms), or null: no candidate has one */
  lastArmAt(): number | null;
  /** the stored repeat's run in flight in this process, or null */
  running(): Promise<unknown> | null;
  /** run the repeat again under its own tag (a run that ended without its file; stage keeps its finished arms) */
  resume(): Promise<unknown>;
  /** run `cells` once more under rerunTag (evals/<rerunTag>.json) */
  rerun(cells: string[]): Promise<unknown>;
  boundMs?: number;
}

export type Settled =
  | { kind: "ok"; rows: RepeatRows }
  | { kind: "no-candidate"; rows: RepeatRows }
  | { kind: "void"; rows: RepeatRows; cause: string; lastArmAt: number; deadline: number; rerunCells: number };

/** D113 rule 3: wait for the repeat until it passes the arm bar, running its missing cells once more, never past the
 * bound. A stored repeat that is short gets one rerun of exactly its cells that are not valid; a repeat that ended
 * without its file is run once more under its own tag (its finished arms are kept). After that one attempt, or at the
 * bound, a repeat that is still short makes the generation void. Already complete: returns at once (no wait). */
export async function settleRepeat(d: SettleDeps): Promise<Settled> {
  const last = d.lastArmAt();
  if (last === null) return { kind: "no-candidate", rows: d.rows() };
  const deadline = last + (d.boundMs ?? REPEAT_BOUND_MS);
  let tried = d.rows().rerun;   // a rerun an earlier process finished is the one rerun
  let rerunCells = 0;
  for (;;) {
    const rr = d.rows();
    if (rr.complete) return { kind: "ok", rows: rr };
    const left = deadline - clock.now();
    const short = rr.found ? `short: ${rr.valid} of ${rr.expected} expected cells valid, needs ${Math.ceil(0.9 * rr.expected)} (90 %)`
      : "missing: no rows";
    const run = d.running();
    if (left <= 0) {
      return { kind: "void", rows: rr, lastArmAt: last, deadline, rerunCells,
        cause: `the same-generation champion repeat was ${run ? "still running and " : ""}${short} 6 h after the last ` +
          `candidate's dev arm finished${tried ? ` (its missing cells were run once more${rr.rerun ? "" : ", unfinished"})` : ""}` };
    }
    if (run) {
      await clock.wait(left, run);
      continue;
    }
    if (tried) {
      return { kind: "void", rows: rr, lastArmAt: last, deadline, rerunCells,
        cause: `the same-generation champion repeat was ${short} after its missing cells were run once more` };
    }
    tried = true;
    if (rr.found) {
      const cells = missingCells(rr);
      rerunCells = cells.length;
      await clock.wait(left, d.rerun(cells));
    } else {
      await clock.wait(left, d.resume());
    }
  }
}

/** D113 rule 4 (and rule 2): the rows the selection gate compares with, or a throw. A void generation: null (the gate
 * then fails every candidate with the void's cause, and Pack.voidGeneration voids the generation). */
export function gateRows(runDir: string | null, gen: number, exam: Exam): { rows: RunScore[] } | { void: VoidRecord } {
  if (!runDir) {
    throw new Error(`D113 rule 4: the selection gate of generation ${gen} has no run directory to read the same-generation ` +
      `champion (${repeatTag(gen)}) from: it does not judge without it (no fallback to the generation-0 cells)`);
  }
  const v = readVoid(runDir, gen);
  if (v) return { void: v };
  const rr = repeatRows(runDir, gen, exam);
  if (!rr.found) {
    throw new Error(`D113 rule 4: the same-generation champion's rows (${join(runDir, "evals", `${repeatTag(gen)}.json`)}) ` +
      `are not there and no void was decided: the gate does not judge without them (no fallback to the generation-0 cells)`);
  }
  if (!rr.complete) {
    throw new Error(`D113 rule 4: the same-generation champion (${repeatTag(gen)}) has ${rr.valid} of ${rr.expected} ` +
      `expected cells valid (needs 90 %) and no void was decided: the gate does not judge a short repeat`);
  }
  return { rows: rr.rows.filter((r) => r.valid) };
}

/** D113 rule 3: a void generation's carried candidates become D92 carry rulings (rounds/<id>/instrument-void.json with
 * `carry` {gen: K+1}), which generation K+1's required drafts read (pack.ts carriedDrafts: rebased onto the champion,
 * once, at most count - 1 of them). Called when the core asks whether the generation is void (after its dev arms are
 * scored, so the ruling never touches an arm of the void generation) and, with a core that has no Pack.voidGeneration,
 * when generation K+1 plans its required drafts. Written once; an existing ruling (an operator's) is never touched. */
export function materializeVoidCarries(runDir: string): string[] {
  const gens = join(runDir, "gens");
  const wrote: string[] = [];
  if (!runDir || !existsSync(gens)) return wrote;
  for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d))) {
    const v = readVoid(runDir, Number(g.slice(4)));
    if (!v) continue;
    for (const id of v.carry.ids) {
      const f = join(runDir, "rounds", id, "instrument-void.json");
      if (existsSync(f) || !existsSync(join(runDir, "rounds", id))) continue;
      writeFileSync(f, `${JSON.stringify({ reason: `the generation was void (D113 rule 3): ${v.cause}`, by: "pack (D113 rule 3)",
        ts: v.decided_at, carry: { gen: v.carry.gen, why: `generation ${v.gen} was void (D113 rule 3): no idea is lost unmeasured` } }, null, 1)}\n`);
      wrote.push(id);
    }
  }
  return wrote;
}
