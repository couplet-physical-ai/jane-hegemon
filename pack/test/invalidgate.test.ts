// node --test pack/test/invalidgate.test.ts  (L12 boundary, exam key `invalid_task_gate`, overseer ruling Nov 28;
// jh-l12-boundary-js): per task and arm the INVALID fraction of a generation's scored episodes; a task above max_frac in
// ANY arm leaves the night gate's comparison for BOTH arms and is named with each arm's count. Node >= 22.18, no deps.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import type { PromotionRule, RunScore } from "../../../hegemon/core/pack.ts";
import { dropTasks, invalidGateFor, invalidTaskFilter, invalidTaskLines, taskCounts, taskOf } from "../invalidgate.ts";
import { type NightGate, nightGateDecision } from "../nightgate.ts";

const G: NightGate = { sigmaN: 0.02, repeatNights: 2, minBaselineNights: 4, minCandidateNights: 2, maxBaselineDrift: 0.05, driftVoid: false,
  repeatAll: false };
const RULE = { confidence: 0.9, resamples: 400, seed: 7, guardTol: 0.05, plateau: 3, paired: true, weighting: "scenario" } as PromotionRule;
const SC = ["T781/x/reg", "b/x/reg", "c/x/reg", "d/x/reg", "e/x/reg"];

/** rows of one arm: per-night values (null = that night's episode INVALID), with the key's counts (stage/round.py) */
function arm(tag: string, scen: string[], reps: number, vals: (s: string, rep: number) => (number | null)[], counts = true): RunScore[] {
  return scen.flatMap((s) => [...Array(reps).keys()].map((rep) => {
    const ns = vals(s, rep);
    const valid = ns.every((x) => x !== null);
    const xs = ns.filter((x): x is number => x !== null);
    const bad = ns.filter((x) => x === null).length;
    return { scenarioId: s, rep, runId: `${tag}:${s}#${rep}`, valid, score: valid ? xs.reduce((a, b) => a + b, 0) / xs.length : 0,
      metrics: { nights: ns.length, night_scores: ns as unknown as number,
        ...(counts ? { episodes: ns.length, episodes_invalid: bad, ...(bad ? { invalid_reason: "apparatus: cap over-turn: 63.0 deg past its seat > 50" } : {}) } : {}) } } as RunScore;
  }));
}

test("exam key: absent = undefined; {max_frac} in (0, 1); anything else throws", () => {
  assert.equal(invalidGateFor({}), undefined);
  assert.deepEqual(invalidGateFor({ invalid_task_gate: { max_frac: 0.05 } }), { maxFrac: 0.05 });
  for (const bad of [true, {}, { max_frac: "0.05" }, { max_frac: 0 }, { max_frac: 1 }, [0.05]]) {
    assert.throws(() => invalidGateFor({ invalid_task_gate: bad }), /invalid_task_gate/);
  }
});

test("per task and arm: counts, fractions, the 5 % rule (strictly above), any arm drops the task for every arm", () => {
  assert.equal(taskOf("T781/nominal/reg"), "T781");
  // 20 episodes per task per arm (5 scenarios x 2 reps x 2 nights); T781: candidate 2 INVALID (10 %), b: 1 (5 %: kept)
  const cand = arm("g1-c-dev", SC, 2, (s, r) => (s === "T781/x/reg" && r === 0 ? [null, null] : s === "b/x/reg" && r === 1 ? [1, null] : [1, 1]));
  const rep = arm("g1-champ-repeat", SC, 2, () => [1, 1]);
  const c = taskCounts(cand);
  assert.deepEqual(c?.get("T781"), { invalid: 2, episodes: 4, frac: 0.5, reasons: ["apparatus: cap over-turn: 63.0 deg past its seat > 50"] });
  const r = invalidTaskFilter({ candidate: cand, "champion repeat": rep, null: null }, { maxFrac: 0.05 });
  assert.deepEqual(r.dropped.map((d) => d.task), ["T781", "b"]);   // b: 1 of 4 in its own task = 25 %
  assert.equal(r.dropped[0].arms["champion repeat"].invalid, 0);   // named with every arm's count
  assert.deepEqual(r.uncounted, []);
  // one INVALID episode in 20 of a task = 5 %: not above the bound
  const many = arm("g1-c-dev", ["T9/a/reg", "T9/b/reg", "T9/c/reg", "T9/d/reg", "T9/e/reg"], 2, (s, rr) => (s === "T9/a/reg" && rr === 0 ? [1, null] : [1, 1]));
  assert.equal(taskCounts(many)?.get("T9")?.frac, 0.05);
  assert.deepEqual(invalidTaskFilter({ candidate: many }, { maxFrac: 0.05 }).dropped, []);
  // the champion repeat's INVALID drops the task for the candidate too (either arm)
  const repBad = arm("g1-champ-repeat", SC, 2, (s, rr) => (s === "c/x/reg" && rr === 0 ? [null, 1] : [1, 1]));
  assert.deepEqual(invalidTaskFilter({ candidate: rep, "champion repeat": repBad }, { maxFrac: 0.05 }).dropped.map((d) => d.task), ["c"]);
  // rows from before the key: uncounted, they drop nothing
  const old = arm("g1-c-dev", SC, 2, () => [null, 1], false);
  const u = invalidTaskFilter({ candidate: old, "champion repeat": rep }, { maxFrac: 0.05 });
  assert.deepEqual([u.dropped, u.uncounted], [[], ["candidate"]]);
  assert.equal(dropTasks(cand, new Set(["T781"])).length, 8);
  // a cap task's judge reading rides along in the record and the line (blowup_check v2 makes > 50 deg INVALID)
  const capRows = cand.map((x) => (x.scenarioId === "c/x/reg" ? { ...x, metrics: { ...x.metrics, cap_turn_past_seat_deg_max: 20.04 } } : x));
  const rc = invalidTaskFilter({ candidate: capRows }, { maxFrac: 0.05 });
  assert.equal(rc.tasks.c.candidate.cap_turn_max, 20.04);
  assert.deepEqual(rc.dropped.map((d) => d.task), ["T781", "b"]);
  const lines = invalidTaskLines(r, 1, "g1-c");
  assert.match(lines[0], /^gen 1 invalid-task gate \(g1-c\): T781 left out of the gate for both arms \(an arm above 5 % INVALID\): candidate 2 of 4 INVALID \(50.0 %\), champion repeat 0 of 4 INVALID \(0.0 %\); reasons: apparatus: cap over-turn/);
});

test("episode_wall: TIMED-OUT attempts per cause, per task and per arm; policy-caused = scored failures, not INVALID", () => {
  const withTo = (rows: RunScore[], s: string, to: Record<string, number>) =>
    rows.map((x) => (x.scenarioId === s && x.rep === 0 ? { ...x, metrics: { ...x.metrics, timed_out: to } } : x));
  // candidate: a policy time-out (valid, scored 0) on T781 and an apparatus retry on b; champion repeat: 2 unattributed on c
  let cand = arm("g1-c-dev", SC, 2, () => [1, 1]);
  cand = withTo(withTo(cand, "T781/x/reg", { policy: 1 }), "b/x/reg", { apparatus: 1 });
  const rep = withTo(arm("g1-champ-repeat", SC, 2, () => [1, 1]), "c/x/reg", { unattributed: 2, bogus: 9 });
  assert.deepEqual(taskCounts(cand)?.get("T781"), { invalid: 0, episodes: 4, frac: 0, reasons: [], timed_out: { policy: 1 } });
  assert.deepEqual(taskCounts(cand)?.get("d"), { invalid: 0, episodes: 4, frac: 0, reasons: [] });   // unchanged without a cut
  const r = invalidTaskFilter({ candidate: cand, "champion repeat": rep, null: null }, { maxFrac: 0.05 });
  assert.deepEqual(r.dropped, []);                              // no INVALID episode: nothing leaves the gate
  assert.deepEqual(Object.keys(r.tasks).sort(), ["T781", "b", "c"]);
  assert.deepEqual(r.timed_out, { candidate: { policy: 1, apparatus: 1 }, "champion repeat": { unattributed: 2 } });
  const lines = invalidTaskLines(r, 3, "g3-c");
  assert.deepEqual(lines, [
    "gen 3 invalid-task gate (g3-c): time-outs in candidate: policy 1 (scored failures), apparatus 1, unattributed 0 (INVALID attempts, retried)",
    "gen 3 invalid-task gate (g3-c): time-outs in champion repeat: policy 0 (scored failures), apparatus 0, unattributed 2 (INVALID attempts, retried)"]);
  // no time-out anywhere: no timed_out field, no line (the record exactly as before)
  const plain = invalidTaskFilter({ candidate: arm("g1-c-dev", SC, 2, () => [1, 1]) }, { maxFrac: 0.05 });
  assert.equal("timed_out" in plain, false);
  assert.deepEqual(invalidTaskLines(plain, 3, "g3-c"), []);
});

function runWith(files: Record<string, unknown>): string {
  const run = join(mkdtempSync(join(tmpdir(), "jh-ig-")), "runs", "lineage-77");
  for (const [p, v] of Object.entries(files)) {
    mkdirSync(join(run, p, ".."), { recursive: true });
    writeFileSync(join(run, p), typeof v === "string" ? v : JSON.stringify(v));
  }
  return run;
}
const exam10 = { dev: SC, guard: [], heldout: [], reps: 2 } as never;

test("nightGateDecision: the dropped task leaves the comparison for every arm, the bars shrink by its cells; no key = as before", () => {
  // the null candidate's T781 is INVALID in 1 of 4 episodes (25 %): T781 leaves the gate. On T781 the candidate's valid
  // cells all succeed and the baseline's fail, so with T781 the candidate would look far better than it is.
  const stored = arm("g0-dev", SC, 2, (s) => (s === "T781/x/reg" ? [0, 0, 0, 0] : [1, 1, 1, 1]));
  const repeat = arm("g1-champ-repeat", SC, 2, (s) => (s === "T781/x/reg" ? [0, 0] : [1, 1]));
  const nul = arm("g1-g1-nul-dev", SC, 2, (s, r) => (s === "T781/x/reg" ? (r === 0 ? [null, 0] : [0, 0]) : [1, 1]));
  const cand = arm("g1-g1-cand-dev", SC, 2, (s) => (s === "T781/x/reg" ? [1, 1, 1, 1] : [1, 1, 1, 1]));
  const run = runWith({ "gens/gen-1/record.json": { championBefore: "g0-seed" }, "evals/g1-champ-repeat.json": repeat,
    "evals/g1-g1-nul-dev.json": nul, "rounds/g0-seed/g1-champ-repeat.scenarios.json": { night_positions: [1, 2] } });
  const args = { runDir: run, gen: 1, id: "g1-cand", nullId: "g1-nul", cand, inc: stored, exam: exam10, rule: RULE, g: G, secondary: () => [] };
  // without the key: today's decision, T781 is in it (only 1 of its 2 cells survives the null's INVALID: 9 of 10 pooled)
  const before = nightGateDecision(args);
  assert.equal(before.record.invalid_tasks, undefined);
  assert.equal((before.record.baseline as { cells: { pooled: number } }).cells.pooled, 9);
  // with the key: T781 is out for the candidate, the stored, the repeat and the null rows; expected 10 -> 8 cells
  const after = nightGateDecision({ ...args, invalidGate: { maxFrac: 0.05 } });
  const inv = after.record.invalid_tasks as { dropped: { task: string; arms: Record<string, { invalid: number; episodes: number }> }[] };
  assert.deepEqual(inv.dropped.map((d) => d.task), ["T781"]);
  assert.deepEqual(inv.dropped[0].arms.null, { invalid: 1, episodes: 4, frac: 0.25, reasons: ["apparatus: cap over-turn: 63.0 deg past its seat > 50"] });
  assert.equal(after.void, undefined);
  assert.equal((after.record.baseline as { cells: { pooled: number } }).cells.pooled, 8);
  const cb = (before.record.compare as { delta: number }).delta;
  const ca = (after.record.compare as { delta: number }).delta;
  assert.ok(cb > 0 && ca === 0, `with T781 the candidate gains ${cb}; without it ${ca}`);
  // a clean generation under the key: nothing dropped, the same decision as without it (plus the empty record)
  const cleanNul = arm("g1-g1-nul-dev", SC, 2, (s) => (s === "T781/x/reg" ? [0, 0] : [1, 1]));
  const run2 = runWith({ "gens/gen-1/record.json": { championBefore: "g0-seed" }, "evals/g1-champ-repeat.json": repeat,
    "evals/g1-g1-nul-dev.json": cleanNul, "rounds/g0-seed/g1-champ-repeat.scenarios.json": { night_positions: [1, 2] } });
  const a2 = nightGateDecision({ ...args, runDir: run2 });
  const b2 = nightGateDecision({ ...args, runDir: run2, invalidGate: { maxFrac: 0.05 } });
  assert.deepEqual((b2.record.invalid_tasks as { dropped: unknown[] }).dropped, []);
  assert.deepEqual(b2.reasons, a2.reasons);
  assert.deepEqual(b2.record.compare, a2.record.compare);
});
