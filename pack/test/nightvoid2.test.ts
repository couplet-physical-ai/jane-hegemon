// node --test pack/test/nightvoid2.test.ts  (era2-l11-gate-fix: review items 2, 7a, 8a and 13; exam keys night_gate,
// null_candidate, candidates_tested). The offline pack (JH_FAKE=1) end to end on a FOUR-night exam (the fake round
// scores every night, so the stored rows carry night_scores and night_ids), through the real stage/round.py:
// - the repeat's request names the stored positions AND the libraries they hold (night_ids), and the term's n and m are
//   the counted nights (4 and 4 + 2), checked against fixed numbers, not against the rows they came from;
// - a candidate with too few kept nights is not judged and the generation is VOID (never "champion retained");
// - a candidate whose dev arm is below the core's 90 % bar (the core never calls the gate) voids the generation;
// - a screen that throws tests nothing (evaluate returns no rows, deferred candidates included) and voids the generation.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import type { RunScore } from "../../../hegemon/core/pack.ts";
import { readVoid } from "../repeatgate.ts";

const base = mkdtempSync(join(tmpdir(), "jh-nightvoid2-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, nights: 4, conditions: ["nominal", "v1:nudge_ball"], profiles: ["reg"],
  night_counts: { candidate: 4, champion_g0: 4, null: 2 },
  champion_repeat: { gate: true, from_gen: 1, lanes: "first" }, null_candidate: { from_gen: 1 }, candidates_tested: 1,
  night_gate: { sigma_n: 0.02, repeat_nights: 2, min_baseline_nights: 6, min_candidate_nights: 3 } }));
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
const NULL = "g1-1111111111111111", CAND = "g1-2222222222222222", CAND2 = "g1-3333333333333333";

async function lineage(name: string, ids = [NULL, CAND]) {
  const run = join(base, name, "runs", "lineage-77");
  const { default: janePack } = await import(`../pack.ts?${name}=${Date.now()}`);
  const pack = janePack();
  const seedDir = join(run, "seed");
  write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
  const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
  const ev = (c: { id: string; dir: string }, tag: string) => pack.evaluate({ domain: pack.domains[0], candidate: c, split: "dev",
    scenarios: pack.exam.dev, reps: pack.exam.reps, tag, runDir: run } as never) as Promise<RunScore[]>;
  const g0 = (await ev(seed, "g0-dev")).filter((r) => r.valid);
  write(run, { "evals/g0-dev.json": JSON.stringify(g0), "state.json": JSON.stringify({ championRuns: g0, champion: { id: seed.id } }) });
  const cands = ids.map((id, i) => {
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": i === 0 ? "{}\n\n" : `{"escalation": {"escalate_below": 0.${7 - i}}}\n` };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: i === 0 ? "null-candidate" : `c${i}`, changed: ["settings.json"] }) });
    return { id, label: i === 0 ? "null-candidate" : `c${i}`, dir: cdir, files };
  });
  write(join(run, "gens", "gen-1"), { "drafted.json": JSON.stringify({ gen: 1, ids }),
    "dossier.md": `## Champion ${seed.id} "seed" (since gen 0)\n`,
    "required.json": JSON.stringify({ candidates: [{ label: "null-candidate", id: NULL, kept: true, problems: [], changed: ["settings.json"] }] }) });
  const ctx = { phase: "selection", split: "dev", rule: { ...pack.promotion, resamples: 300 } };
  // the core's own step: a dev arm below 90 % valid is never gated (core/loop.ts evaluateGeneration)
  const expected = (pack.exam.dev.length as number) * (pack.exam.reps as number);
  const coreGate = (rows: RunScore[]) => (rows.filter((r) => r.valid).length >= 0.9 * expected
    ? pack.gate!(rows.filter((r) => r.valid), g0, ctx as never) as string[] : null);
  return { run, pack, seed, cands, g0, ev, ctx, coreGate };
}

test("four nights: stored rows carry night ids; the repeat re-scores the libraries its request names; n 4, m 6 (fixed numbers)", async () => {
  const { run, pack, seed, cands, g0, ev, coreGate } = await lineage("ok");
  assert.ok(g0.every((r) => JSON.stringify(r.metrics?.night_ids) === "[0,1,2,3]"), JSON.stringify(g0[0].metrics));
  await pack.screen!(cands, seed, 1);
  const spec = JSON.parse(readFileSync(join(run, "rounds", seed.id, "g1-champ-repeat.scenarios.json"), "utf8"));
  assert.deepEqual(spec.night_positions, [2, 3]);   // (2 * 1 + i) mod 4
  assert.deepEqual(spec.night_ids, [2, 3]);
  const rep = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat.json"), "utf8")) as RunScore[];
  assert.ok(rep.filter((r) => r.valid).every((r) => JSON.stringify(r.metrics?.night_ids) === "[2,3]"));
  for (const c of cands) writeFileSync(join(run, "evals", `g1-${c.id}-dev.json`), JSON.stringify(await ev(c, `g1-${c.id}-dev`)));
  const rows = (id: string) => JSON.parse(readFileSync(join(run, "evals", `g1-${id}-dev.json`), "utf8")) as RunScore[];
  assert.match((coreGate(rows(NULL)) as string[]).join(" | "), /^null candidate \(D122\)/);
  const rc = coreGate(rows(CAND)) as string[];
  assert.ok(!rc.some((r) => /is void|not judged/.test(r)), rc.join(" | "));
  const ng = JSON.parse(readFileSync(join(run, "gens", "gen-1", "night-gate.json"), "utf8"));
  assert.equal(ng.candidates[CAND].term.n, 4);
  assert.equal(ng.candidates[CAND].term.m, 6);
  assert.equal(ng.candidates[CAND].baseline.m, 6);
  assert.equal(ng.candidates[CAND].baseline.mode, "stored+repeat+null");
  assert.deepEqual(ng.candidates[CAND].baseline.night_ids, [2, 3]);
  assert.ok(ng.candidates[CAND].baseline.offset.cells > 0, JSON.stringify(ng.candidates[CAND].baseline.offset));
  assert.equal(typeof ng.candidates[CAND].raw.delta, "number");
  assert.equal(await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] }), null);
});

test("review item 7a: a candidate with too few kept nights is not judged and the generation is VOID (carried), never champion retained", async () => {
  const { run, pack, seed, cands, ev, coreGate } = await lineage("few");
  await pack.screen!(cands, seed, 1);
  // two of the candidate's four nights rig-voided (D95): 2 kept, below min_candidate_nights 3
  writeFileSync(join(run, "rounds", CAND, "night-void.json"), JSON.stringify({ nights: { 0: { reason: "rig" }, 1: { reason: "rig" } } }));
  for (const c of cands) writeFileSync(join(run, "evals", `g1-${c.id}-dev.json`), JSON.stringify(await ev(c, `g1-${c.id}-dev`)));
  const rows = (id: string) => JSON.parse(readFileSync(join(run, "evals", `g1-${id}-dev.json`), "utf8")) as RunScore[];
  coreGate(rows(NULL));
  const rc = coreGate(rows(CAND)) as string[];
  assert.match(rc.join(" | "), /not judged: 2 kept night libraries, below the exam's 3/);
  assert.equal(existsSync(join(run, "rounds", CAND, "instrument-void.json")), false);   // no "instrument" ruling any more
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] });
  assert.match(String(why), /^D122\/D113: no verdict on g1-2222222222222222 \(not judged: 2 kept night libraries/);
  const v = readVoid(run, 1);
  assert.equal(v?.rule, "D122/D113 (pooled baseline)");
  assert.deepEqual(v?.carry.ids, [CAND]);
  assert.deepEqual(v?.carry.skipped.map((s) => s.id), [NULL]);
});

test("review item 7a: a tested candidate whose dev arm is below the core's 90 % bar (never gated) voids the generation", async () => {
  const { run, pack, seed, cands, ev, coreGate } = await lineage("short");
  await pack.screen!(cands, seed, 1);
  const nul = await ev(cands[0], `g1-${NULL}-dev`);
  writeFileSync(join(run, "evals", `g1-${NULL}-dev.json`), JSON.stringify(nul));
  coreGate(nul);
  const cand = (await ev(cands[1], `g1-${CAND}-dev`)).map((r, i) => (i % 4 === 0 ? { ...r, valid: false } : r));
  assert.equal(coreGate(cand), null);   // the core never calls the gate for it
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] });
  assert.match(String(why), /no verdict on g1-2222222222222222 \(not judged by the core: fewer than 90 %/);
  assert.deepEqual(readVoid(run, 1)?.carry.ids, [CAND]);
});

test("review item 8a: a screen that throws tests nothing (no rows, the deferred one included) and the generation is void, never 'test all'", async () => {
  const { run, pack, seed, cands, ev } = await lineage("screenfail", [NULL, CAND, CAND2]);
  // the deferred candidate's round dir cannot be made: testedSplit throws inside the screen
  mkdirSync(join(run, "rounds"), { recursive: true });
  writeFileSync(join(run, "rounds", CAND2), "not a dir");
  await assert.rejects(pack.screen!(cands, seed, 1));
  assert.ok(existsSync(join(run, "gens", "gen-1", "screen-failed.json")));
  rmSync(join(run, "rounds", CAND2));   // (the blocker goes; the marker still says the generation tested nothing)
  for (const c of cands) assert.deepEqual(await ev(c, `g1-${c.id}-dev`), []);   // the core's "evaluate every candidate" runs nothing
  assert.equal(existsSync(join(run, "rounds", CAND, "round.json")), false);
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND, CAND2] });
  assert.match(String(why), /^D122\/D113: the pack's screen failed: .*nothing was tested/);
  const v = readVoid(run, 1);
  assert.equal(v?.rule, "D122/D113 (nothing tested: the screen failed)");
  assert.deepEqual(v?.carry.ids.sort(), [CAND, CAND2].sort());
});

test("era2-l11-gate-review2 (item 2a): carried once. A candidate a void already carried whose dev arm falls short again is not carried a second time (a round that always crashes cannot void every generation); a first-time short arm is carried as before", async () => {
  const { run, pack, seed, cands, ev, coreGate } = await lineage("again");
  const meta = join(run, "gens", "gen-1", "cands", CAND, "candidate.json");
  writeFileSync(meta, JSON.stringify({ id: CAND, label: "carried-c1", changed: ["settings.json"],
    rationale: "Carried by the operator (D92): g0-2222222222222222 was voided for a rig defect (the generation was void), its mechanism never measured." }));
  await pack.screen!(cands, seed, 1);
  const nul = await ev(cands[0], `g1-${NULL}-dev`);
  writeFileSync(join(run, "evals", `g1-${NULL}-dev.json`), JSON.stringify(nul));
  coreGate(nul);
  assert.equal(coreGate([]), null);   // its round crashed: no dev rows, the core never gates it
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] });
  assert.match(String(why), /no verdict on g1-2222222222222222/);
  const v = readVoid(run, 1);
  assert.deepEqual(v?.carry.ids, []);
  assert.match(v?.carry.skipped.find((s) => s.id === CAND)?.why ?? "", /carried once \(D113 rule 8\), not again/);
  assert.equal(existsSync(join(run, "rounds", CAND, "instrument-void.json")), false);
});

test("Hegemon (Nov 24 23:11Z): voided twice in a row, the candidate goes to the END of the queue (reason in the record and the dossier); the next generation is a normal drafting generation", async () => {
  const { run, pack, seed, cands, ev, coreGate } = await lineage("twice", [NULL, CAND, CAND2]);
  writeFileSync(join(run, "gens", "gen-1", "cands", CAND, "candidate.json"), JSON.stringify({ id: CAND, label: "carried-c1", changed: ["settings.json"],
    rationale: "Carried by the operator (D92): g0-2222222222222222 was voided for a rig defect (the generation was void), its mechanism never measured." }));
  await pack.screen!(cands, seed, 1);   // CAND tested (the first new draft), CAND2 queued
  assert.ok(existsSync(join(run, "rounds", CAND2, "deferred.json")));
  const nul = await ev(cands[0], `g1-${NULL}-dev`);
  writeFileSync(join(run, "evals", `g1-${NULL}-dev.json`), JSON.stringify(nul));
  coreGate(nul);
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND, CAND2] });
  assert.match(String(why), /no verdict on g1-2222222222222222/);
  const v = readVoid(run, 1);
  assert.deepEqual(v?.carry.ids, []);   // nothing carried: the next generation is no void rerun
  assert.match(v?.carry.skipped.find((s) => s.id === CAND)?.why ?? "", /to the END of the queue/);
  const d = JSON.parse(readFileSync(join(run, "rounds", CAND, "deferred.json"), "utf8"));
  assert.deepEqual([d.origin.gen, d.origin.choice > 1000, d.carry.gen], [1, true, 2]);
  const { voidCarriedInto } = await import("../repeatgate.ts");
  assert.equal(voidCarriedInto(run, 2), false);
  const harness = pack.domains[0];
  const req2 = pack.requiredDrafts!({ generation: 2, domain: harness, champion: seed.files, runDir: run }) as { label: string; note?: string }[];
  // a normal drafting generation (one carry slot, the drafter keeps its own): the older queued idea first, c1 waits at the end
  assert.deepEqual(req2.map((r) => r.label), ["null-candidate", "carried-c2"]);
  const waiting = JSON.parse(readFileSync(join(run, "gens", "gen-2", "carries.json"), "utf8")).waiting as { round: string; note?: string; gen: number;
    label: string; origin?: { round: string; gen: number; choice: number } }[];
  assert.deepEqual(waiting.map((w) => w.round), [CAND]);
  assert.match(waiting[0].note ?? "", /two generations in a row .* end of the queue/);
  const { testedDossier, veilHits } = await import("../pack.ts");
  const text = testedDossier(1, waiting, [{ label: "carried-c2", gen: 1 }], 2).join("\n");
  assert.match(text, /carried-c1 \(queued since generation 1, 1 generation ago; its test ended without a verdict in two generations in a row/);
  assert.deepEqual(veilHits("pack/dossier", text), []);
});
