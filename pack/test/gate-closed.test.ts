// node --test pack/test/gate-closed.test.ts  (D113 rules 2-4, branch l10-gate-closed: the same-generation champion gate,
// closed. Unit tests of pack/repeatgate.ts with an injected clock, then the offline pack (JH_FAKE=1) through every path
// that produces a selection verdict under the gate key. Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import * as coreLoop from "../../../hegemon/core/loop.ts";
import type { RunScore } from "../../../hegemon/core/pack.ts";
import { armComplete, clock, gateRows, lastArmAt, materializeVoidCarries, missingCells, REPEAT_BOUND_MS, readVoid, repeatRows,
  type RepeatRows, settleRepeat } from "../repeatgate.ts";

const H = 3600 * 1000;
const row = (s: string, rep: number, valid = true, score = 1): RunScore =>
  ({ scenarioId: s, rep, runId: `g1-champ-repeat:${s}#${rep}`, score, valid, metrics: { nights: 2, night_scores: [score, score] } });
const exam10 = { dev: ["a", "b", "c", "d", "e"], guard: ["g"], heldout: [], reps: 2 } as never;   // 10 expected dev runs
const cells = (validN: number): RunScore[] => ["a", "b", "c", "d", "e"].flatMap((s) => [0, 1].map((r) => row(s, r)))
  .map((r, i) => (i < validN ? r : { ...r, valid: false, score: 0 }));

test("D113 rule 2: the repeat's bar is the core's arm bar (90 % of the expected runs valid), one definition", () => {
  assert.equal(armComplete(exam10, cells(9)), true);
  assert.equal(armComplete(exam10, cells(8)), false);
  const core = coreLoop as { armComplete?: unknown; ARM_COMPLETE_FRAC?: number };
  if (typeof core.armComplete === "function") assert.equal(core.ARM_COMPLETE_FRAC, 0.9);   // the core PR: the pack calls it
  else {   // an older core: the pack's fallback is exactly its inline expression (so the two cannot drift)
    const src = readFileSync(join(realpathSync(join(REPO, "..", "hegemon")), "core", "loop.ts"), "utf8");
    assert.match(src, /const complete = \(ctx: Context, runs: RunScore\[\], split: Split\) => valid\(runs\)\.length >= 0\.9 \* expectedRuns\(ctx\.pack\.exam, split\);/);
  }
});

function runWith(files: Record<string, unknown>): string {
  const run = join(mkdtempSync(join(tmpdir(), "jh-gc-")), "runs", "lineage-77");
  for (const [p, v] of Object.entries(files)) {
    mkdirSync(join(run, p, ".."), { recursive: true });
    writeFileSync(join(run, p), typeof v === "string" ? v : JSON.stringify(v));
  }
  return run;
}

test("D113 rules 2-3: the gate's rows: stored cells kept, a cell not valid replaced by the one rerun's; 90 % per the merged rows", () => {
  const stored = cells(7);   // 7 of 10: short
  const run = runWith({ "evals/g1-champ-repeat.json": stored });
  let rr = repeatRows(run, 1, exam10);
  assert.deepEqual([rr.found, rr.rerun, rr.valid, rr.expected, rr.complete], [true, false, 7, 10, false]);
  assert.deepEqual(missingCells(rr), ["d#1", "e#0", "e#1"]);
  writeFileSync(join(run, "evals", "g1-champ-repeat-r1.json"), JSON.stringify([row("d", 1), row("e", 0), row("e", 1, false), row("a", 0, true, 0)]));
  rr = repeatRows(run, 1, exam10);
  assert.deepEqual([rr.rerun, rr.valid, rr.complete], [true, 9, true]);
  assert.equal(rr.rows.find((r) => r.scenarioId === "a" && r.rep === 0)?.score, 1);   // a stored valid cell is never replaced
});

function fakeClock(start: number) {
  const t = { now: start };
  const saved = { now: clock.now, wait: clock.wait };
  // wait: the promise if it settles "now" (a microtask), else the clock jumps by ms (the bound passes)
  clock.now = () => t.now;
  clock.wait = async (ms: number, p?: Promise<unknown>) => {
    const done = await Promise.race([p?.then(() => true, () => true) ?? Promise.resolve(false), new Promise((r) => setTimeout(() => r(false), 20))]);
    if (!done) t.now += ms;
  };
  return { t, restore: () => Object.assign(clock, saved) };
}

const rrOf = (validN: number | null, rerun = false): RepeatRows => {
  const rows = validN === null ? [] : cells(validN);
  return { found: validN !== null, rerun, rows, valid: rows.filter((r) => r.valid).length, expected: 10, complete: validN !== null && validN >= 9 };
};

test("D113 rule 3: complete at once: no wait, no rerun (the lanes-first normal case)", async () => {
  const c = fakeClock(1000);
  try {
    let reran = 0;
    const s = await settleRepeat({ rows: () => rrOf(10), lastArmAt: () => 1000, running: () => null, resume: async () => undefined,
      rerun: async () => { reran += 1; } });
    assert.equal(s.kind, "ok");
    assert.equal(reran, 0);
    assert.equal(c.t.now, 1000);
  } finally {
    c.restore();
  }
});

test("D113 rule 3: short -> exactly its missing cells run once more; complete then -> verdict; still short -> void, no second rerun", async () => {
  const c = fakeClock(5 * H);
  try {
    let state: RepeatRows = rrOf(6);
    const asked: string[][] = [];
    const ok = await settleRepeat({ rows: () => state, lastArmAt: () => 5 * H, running: () => null, resume: async () => assert.fail("no resume"),
      rerun: async (cs) => { asked.push(cs); state = rrOf(9, true); } });
    assert.equal(ok.kind, "ok");
    assert.deepEqual(asked, [["d#0", "d#1", "e#0", "e#1"]]);
    state = rrOf(6);
    asked.length = 0;
    const v = await settleRepeat({ rows: () => state, lastArmAt: () => 5 * H, running: () => null, resume: async () => assert.fail("no resume"),
      rerun: async (cs) => { asked.push(cs); state = rrOf(8, true); } });
    assert.equal(v.kind, "void");
    assert.equal(asked.length, 1);
    assert.match((v as { cause: string }).cause, /short: 8 of 10 expected cells valid, needs 9 \(90 %\) after its missing cells were run once more/);
    assert.ok(c.t.now < 5 * H + REPEAT_BOUND_MS);   // nothing more can come: void at once, not at the bound
  } finally {
    c.restore();
  }
});

test("D113 rule 3: the rerun still running at the bound -> void at 6 h after the last candidate's dev arm (clock injected)", async () => {
  const last = 100 * H;
  const c = fakeClock(last + 1 * H);
  try {
    const never = new Promise<void>(() => undefined);
    const v = await settleRepeat({ rows: () => rrOf(5), lastArmAt: () => last, running: () => null, resume: async () => undefined, rerun: () => never });
    assert.equal(v.kind, "void");
    assert.equal((v as { deadline: number }).deadline, last + 6 * H);
    assert.ok(c.t.now >= last + 6 * H);
    assert.match((v as { cause: string }).cause, /6 h after the last candidate's dev arm finished \(its missing cells were run once more, unfinished\)/);
  } finally {
    c.restore();
  }
});

test("D113 rule 3: the repeat still running -> wait (bounded); finished in time -> verdict; never -> void at the bound", async () => {
  const c = fakeClock(10 * H);
  try {
    let state = rrOf(null);
    let resolveRun: () => void = () => undefined;
    const run = new Promise<void>((r) => { resolveRun = r; });
    setTimeout(() => { state = rrOf(10); resolveRun(); }, 5);
    const ok = await settleRepeat({ rows: () => state, lastArmAt: () => 10 * H, running: () => (state.found ? null : run),
      resume: async () => assert.fail("no resume"), rerun: async () => assert.fail("no rerun") });
    assert.equal(ok.kind, "ok");
    const never = new Promise<void>(() => undefined);
    const v = await settleRepeat({ rows: () => rrOf(null), lastArmAt: () => 10 * H, running: () => never, resume: async () => undefined,
      rerun: async () => undefined });
    assert.equal(v.kind, "void");
    assert.match((v as { cause: string }).cause, /still running and missing: no rows 6 h after/);
  } finally {
    c.restore();
  }
});

test("D113 rule 3: a repeat that ended without its file is run once more under its own tag; a rerun an earlier process finished is the one rerun", async () => {
  const c = fakeClock(0);
  try {
    let state = rrOf(null);
    let resumed = 0;
    const ok = await settleRepeat({ rows: () => state, lastArmAt: () => 0, running: () => null,
      resume: async () => { resumed += 1; state = rrOf(10); }, rerun: async () => assert.fail("no rerun") });
    assert.deepEqual([ok.kind, resumed], ["ok", 1]);
    const v = await settleRepeat({ rows: () => rrOf(7, true), lastArmAt: () => 0, running: () => null, resume: async () => assert.fail("no resume"),
      rerun: async () => assert.fail("the rerun ran already (evals/g1-champ-repeat-r1.json)") });
    assert.equal(v.kind, "void");
    const none = await settleRepeat({ rows: () => rrOf(null), lastArmAt: () => null, running: () => null, resume: async () => undefined,
      rerun: async () => undefined });
    assert.equal(none.kind, "no-candidate");   // no candidate has a dev arm: nothing is gated, nothing waits
  } finally {
    c.restore();
  }
});

test("D113 rule 4: gateRows never judges without the repeat: no run dir, no rows, a short repeat with no void decided all throw", () => {
  assert.throws(() => gateRows(null, 1, exam10), /D113 rule 4: the selection gate of generation 1 has no run directory/);
  const run = runWith({ "gens/gen-1/drafted.json": { gen: 1, ids: [] } });
  assert.throws(() => gateRows(run, 1, exam10), /rows .*g1-champ-repeat\.json\) are not there and no void was decided/);
  mkdirSync(join(run, "evals"), { recursive: true });
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(cells(8)));
  assert.throws(() => gateRows(run, 1, exam10), /has 8 of 10 expected cells valid \(needs 90 %\) and no void was decided/);
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(cells(9)));
  const ok = gateRows(run, 1, exam10);
  assert.ok("rows" in ok && ok.rows.length === 9);
});

test("lastArmAt: the newest dev arm file of the generation's rounds (not the speculative spec-dev-* or other arms)", () => {
  const run = runWith({ "rounds/g1-a/arms/dev-off.json": "[]", "rounds/g1-a/arms/dev-on-n1.json": "[]", "rounds/g1-b/arms/spec-dev-off.json": "[]",
    "rounds/g1-b/arms/day.json": "[]" });
  utimesSync(join(run, "rounds/g1-a/arms/dev-off.json"), 1000, 1000);
  utimesSync(join(run, "rounds/g1-a/arms/dev-on-n1.json"), 2000, 2000);
  assert.equal(lastArmAt(run, ["g1-a", "g1-b"]), 2000 * 1000);
  assert.equal(lastArmAt(run, ["g1-b"]), null);
});

// ---------------------------------------------------------------- the offline pack: every verdict path under the key
const base = mkdtempSync(join(tmpdir(), "jh-gate-closed-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, champion_repeat: { gate: true, from_gen: 1, guard: true, lanes: "first" } }));
process.env.JH_EXAM = join(base, "exam.json");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";

type Files = Record<string, string>;
const write = (dir: string, files: Files) => {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
};

/** gen 0 (the seed's dev arm in the core's cache) + generation 1 with `ids` drafted; returns what the core would call with */
async function lineage(name: string, ids: string[]) {
  const run = join(base, name, "runs", "lineage-77");
  const { default: janePack, carriedDrafts } = await import(`../pack.ts?${name}=${Date.now()}`);
  const pack = janePack();
  const seedDir = join(run, "seed");
  write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
  const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
  const ev = (p: typeof pack, c: { id: string; dir: string }, tag: string) => p.evaluate({ domain: p.domains[0], candidate: c, split: "dev",
    scenarios: p.exam.dev, reps: p.exam.reps, tag, runDir: run } as never) as Promise<RunScore[]>;
  const g0 = await ev(pack, seed, "g0-dev");
  mkdirSync(join(run, "evals"), { recursive: true });
  writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));
  const cands = ids.map((id, i) => {
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": `{"escalation": {"escalate_below": 0.${6 + i}}}\n` };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: `c${i}`, changed: ["settings.json"] }) });
    return { id, label: `c${i}`, dir: cdir, files };
  });
  write(join(run, "gens", "gen-1"), { "drafted.json": JSON.stringify({ gen: 1, ids }), "dossier.md": `## Champion ${seed.id} "seed" (since gen 0)\n` });
  const rule = { ...pack.promotion, resamples: 300 };
  const ctx = { phase: "selection", split: "dev", rule };
  return { run, pack, janePack, seed, cands, g0, ev, ctx, carriedDrafts };
}
const valid = (rs: RunScore[]) => rs.filter((r) => r.valid);
/** The same-generation champion made unbeatable (every cell a success), so the D105 comparison shows in the reasons whenever
 * it is applied (the fake world otherwise scores some candidates above the champion: no reason at all) */
const perfectRepeat = (run: string, tag = "g1-champ-repeat") => {
  const p = join(run, "evals", `${tag}.json`);
  const rs = JSON.parse(readFileSync(p, "utf8")) as RunScore[];
  writeFileSync(p, JSON.stringify(rs.map((r) => ({ ...r, score: 1, metrics: { ...r.metrics, night_scores: ((r.metrics?.night_scores as number[]) ?? [1]).map(() => 1),
    strict: 1, ...(r.metrics && "success_on" in r.metrics ? { success_on: 1 } : {}) } }))));
};
const events = (run: string) => readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);

test("path 1, fresh generation: screen settles the repeat (accepted, rule 2), each candidate's evaluate returns, the gate compares; no void", async () => {
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("fresh", ["g1-aaaaaaaaaaaaaaaa", "g1-bbbbbbbbbbbbbbbb"]);
  const kept = await pack.screen!(cands, seed, 1);
  assert.deepEqual(kept.sort(), cands.map((c) => c.id).sort());
  assert.ok(events(run).some((e) => e.event === "champion-repeat" && e.state === "accepted"));
  perfectRepeat(run);
  for (const c of cands) {
    const g1 = await ev(pack, c, `g1-${c.id}-dev`);
    const reasons = pack.gate!(valid(g1), g0, ctx as never) as string[];
    assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\)/.test(r)), `reasons: ${reasons.join(" | ")}`);
  }
  assert.equal(await pack.voidGeneration!({ generation: 1, runDir: run, candidates: cands.map((c) => c.id) }), null);
  assert.equal(existsSync(join(run, "gens", "gen-1", "void.json")), false);
});

test("path 2 (finding d), restart with a cached candidate arm: reproduced (no screen, no evaluate -> it used to skip); now it throws; with the core's screen the gate applies", async () => {
  const { run, pack, seed, cands, g0, ev, ctx, janePack } = await lineage("restart", ["g1-cccccccccccccccc"]);
  await pack.screen!(cands, seed, 1);
  perfectRepeat(run);
  const g1 = valid(await ev(pack, cands[0], `g1-${cands[0].id}-dev`));   // the core caches this arm (evals/g1-<id>-dev.json)
  // a new pack process (the core restarted): its evaluate is never called for the cached arm
  const fresh = janePack();
  // finding (d) on 9d9c51e: here the gate returned janeGate's reasons only, with no D105 comparison at all (lastRunDir unset)
  assert.throws(() => fresh.gate!(g1, g0, ctx as never), /D113 rule 4: the selection gate of generation 1 has no run directory/);
  // the core calls screen in every evaluateGeneration, a resumed one too: it settles from disk and the gate applies
  await fresh.screen!(cands, seed, 1);
  const reasons = fresh.gate!(g1, g0, ctx as never) as string[];
  assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\)/.test(r)), reasons.join(" | "));
  // the repeat's rows moved away after a restart (a moved run dir): the gate stops with the reason, no fallback to g0's cells
  const fresh2 = janePack();
  await fresh2.screen!(cands, seed, 1);
  rmSync(join(run, "evals", "g1-champ-repeat.json"));
  assert.throws(() => fresh2.gate!(g1, g0, ctx as never), /D113 rule 4: the same-generation champion's rows/);
});

test("path 3, a partial repeat: its missing cells run once more (only those, rule 3), then the gate compares on the merged rows", async () => {
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("partial", ["g1-dddddddddddddddd"]);
  // the stored repeat (as a run that lost lanes would leave it): a quarter of its cells not valid
  await pack.screen!(cands, seed, 1);
  const full = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat.json"), "utf8")) as RunScore[];
  const broken = full.map((r, i) => (i % 4 === 0 ? { ...r, valid: false, score: 0 } : r));
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(broken));
  const fresh = (await import(`../pack.ts?partial2=${Date.now()}`)).default();
  await fresh.screen!(cands, seed, 1);
  const spec = JSON.parse(readFileSync(join(run, "rounds", seed.id, "g1-champ-repeat-r1.scenarios.json"), "utf8")) as { cells: string[] };
  assert.deepEqual(spec.cells, broken.filter((r) => !r.valid).map((r) => `${r.scenarioId}#${r.rep}`).sort());
  const r1 = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat-r1.json"), "utf8")) as RunScore[];
  assert.deepEqual(r1.map((r) => `${r.scenarioId}#${r.rep}`).sort(), spec.cells);   // stage ran exactly those cells
  const ev2 = events(run);
  assert.ok(ev2.some((e) => e.event === "champion-repeat" && e.state === "rerun-started" && e.cells === spec.cells.length));
  assert.ok(ev2.some((e) => e.event === "champion-repeat" && e.state === "accepted" && e.rerun === true));
  assert.match(readFileSync(join(run, "lineage.log"), "utf8"), /gen 1 champion repeat rerun \(D113 rule 3\): \d+ cells not valid run once more/);
  perfectRepeat(run);
  perfectRepeat(run, "g1-champ-repeat-r1");
  const g1 = valid(await ev(fresh, cands[0], `g1-${cands[0].id}-dev`));
  const reasons = fresh.gate!(g1, g0, ctx as never) as string[];
  assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\)/.test(r)), reasons.join(" | "));
});

test("path 4, void (clock injected): short after the rerun and past the bound -> void record, event, lineage.log; every candidate fails with the cause; the hook voids; carries for gen 2", async () => {
  const ids = ["g1-eeeeeeeeeeeeeeee", "g1-ffffffffffffffff", "g1-0000000000000000"];
  const { run, pack, seed, cands, g0, ev, ctx, janePack, carriedDrafts } = await lineage("void", ids);
  await pack.screen!(cands, seed, 1);
  const full = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat.json"), "utf8")) as RunScore[];
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(full.map((r, i) => (i % 2 ? { ...r, valid: false } : r))));
  const c = fakeClock(Date.now() + 7 * H);   // the bound has passed: no rerun is even started
  try {
    const fresh = janePack();
    await fresh.screen!(cands, seed, 1);
    const v = readVoid(run, 1);
    assert.ok(v, "gens/gen-1/void.json");
    assert.match(v!.cause, /the same-generation champion repeat was short: \d+ of \d+ expected cells valid, needs \d+ \(90 %\) 6 h after the last candidate's dev arm finished/);
    assert.deepEqual(v!.carry, { gen: 2, ids, skipped: [] });
    assert.equal(existsSync(join(run, "evals", "g1-champ-repeat-r1.json")), false);
    assert.ok(events(run).some((e) => e.event === "generation-void" && e.gen === 1 && e.rule === "D113 rule 3"));
    assert.match(readFileSync(join(run, "lineage.log"), "utf8"), /gen 1 VOID \(D113 rule 3\): .*no promotion, the champion is not recorded as retained, the plateau count does not move.*carried to generation 2: /);
    const cached = new Map<string, RunScore[]>();   // the core's evals/g1-<id>-dev.json
    for (const cand of cands) {
      const g1 = valid(await ev(fresh, cand, `g1-${cand.id}-dev`));
      cached.set(cand.id, g1);
      const reasons = fresh.gate!(g1, g0, ctx as never) as string[];
      assert.ok(reasons.some((r) => /^generation 1 is void \(D113 rule 3\): /.test(r)), reasons.join(" | "));
    }
    const why = await fresh.voidGeneration!({ generation: 1, runDir: run, candidates: ids });
    assert.match(String(why), /^D113 rule 3: the same-generation champion repeat was short/);
    // the void's candidates are D92 carry rulings for generation 2: two of three carried (the drafter keeps a slot)
    for (const id of ids) assert.equal((JSON.parse(readFileSync(join(run, "rounds", id, "instrument-void.json"), "utf8")) as { carry: { gen: number } }).carry.gen, 2);
    const plan = carriedDrafts(2, { "settings.json": "{}\n" }, run, 2, { log: false });
    assert.deepEqual(plan.drafts.map((d: { round: string }) => d.round).sort(), [...ids].sort().slice(0, 2));
    assert.match(plan.skipped[0]?.why ?? "", /no slot left/);
    // a restart after the void: read back, never re-decided, the gate still says void
    c.t.now = Date.now();
    const again = janePack();
    await again.screen!(cands, seed, 1);
    assert.equal(readVoid(run, 1)?.decided_at, v!.decided_at);
    assert.match((again.gate!(cached.get(cands[0].id) ?? [], g0, ctx as never) as string[]).join(), /is void/);
    assert.deepEqual(materializeVoidCarries(run), []);   // written once
  } finally {
    c.restore();
  }
});

test("path 5, the core's screen failed (it then evaluates every candidate anyway): the candidate's fresh evaluate settles the repeat; the gate applies", async () => {
  const { run, janePack, cands, g0, ev, ctx } = await lineage("noscreen", ["g1-3333333333333333"]);
  const fresh = janePack();   // no screen call at all in this process
  const g1 = valid(await ev(fresh, cands[0], `g1-${cands[0].id}-dev`));   // returns only once the repeat is settled
  assert.ok(events(run).some((e) => e.event === "champion-repeat" && e.state === "accepted"));
  perfectRepeat(run);
  const reasons = fresh.gate!(g1, g0, ctx as never) as string[];
  assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\)/.test(r)), reasons.join(" | "));
});

test("guard (D109 rule 6) and the final: the guard repeat never feeds a verdict and never blocks; the final and guard gate calls are untouched", async () => {
  const { run, pack, seed, cands, g0 } = await lineage("guard", ["g1-1111111111111111"]);
  await pack.screen!(cands, seed, 1);
  rmSync(join(run, "evals", "g1-champ-repeat-guard.json"), { force: true });
  const rule = { ...pack.promotion, resamples: 300 };
  assert.deepEqual((pack.gate!(g0, g0, { phase: "final", split: "dev", rule } as never) as string[]).filter((r) => /D105|D113/.test(r)), []);
  assert.deepEqual((pack.gate!(g0, g0, { phase: "final", split: "heldout", rule } as never) as string[]).filter((r) => /D105|D113/.test(r)), []);
  assert.equal(await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [cands[0].id] }), null);   // guard repeat absent: no void
});

test("a carried candidate (D92) is gated like any other: the gate keys on the generation of its run ids, not on how it entered", async () => {
  const { run, pack, seed, ctx, g0, ev } = await lineage("carried", ["g1-2222222222222222"]);
  const id = "g1-2222222222222222";
  writeFileSync(join(run, "gens", "gen-1", "cands", id, "candidate.json"), JSON.stringify({ id, label: "carried-x", required: true,
    changed: ["settings.json"], rationale: "Carried by the operator (D92): g0-x was voided for a rig defect" }));
  const cand = { id, label: "carried-x", dir: join(run, "gens", "gen-1", "cands", id), files: { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' } };
  await pack.screen!([cand], seed, 1);
  perfectRepeat(run);
  const reasons = pack.gate!(valid(await ev(pack, cand, `g1-${id}-dev`)), g0, ctx as never) as string[];
  assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\)/.test(r)), reasons.join(" | "));
});

test.after(() => rmSync(base, { recursive: true, force: true }));
