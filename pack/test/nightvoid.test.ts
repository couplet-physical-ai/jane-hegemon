// node --test pack/test/nightvoid.test.ts  (D122 items 3-4 + D113 for n nights, exam keys night_gate + null_candidate;
// worker era2-l11-gate): the offline pack (JH_FAKE=1) end to end through the night gate: the repeat re-scores the
// stored nights the rule names, a full null pools, a short null voids the generation (void.json, event, lineage.log),
// the candidate is carried, the null is not, and the void is the hook's answer.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import type { RunScore } from "../../../hegemon/core/pack.ts";
import { readVoid } from "../repeatgate.ts";

const base = mkdtempSync(join(tmpdir(), "jh-nightvoid-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, champion_repeat: { gate: true, from_gen: 1, lanes: "first" },
  null_candidate: { from_gen: 1 }, night_gate: { sigma_n: 0.02, min_baseline_nights: 2, min_candidate_nights: 1 } }));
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
const NULL = "g1-1111111111111111", CAND = "g1-2222222222222222";

async function lineage(name: string) {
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
  const cands = [NULL, CAND].map((id, i) => {
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": i === 0 ? "{}\n\n" : '{"escalation": {"escalate_below": 0.7}}\n' };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: i === 0 ? "null-candidate" : "c1", changed: ["settings.json"] }) });
    return { id, label: i === 0 ? "null-candidate" : "c1", dir: cdir, files };
  });
  write(join(run, "gens", "gen-1"), { "drafted.json": JSON.stringify({ gen: 1, ids: [NULL, CAND] }),
    "dossier.md": `## Champion ${seed.id} "seed" (since gen 0)\n`,
    "required.json": JSON.stringify({ candidates: [{ label: "null-candidate", id: NULL, kept: true, problems: [], changed: ["settings.json"] }] }) });
  const ctx = { phase: "selection", split: "dev", rule: { ...pack.promotion, resamples: 300 } };
  return { run, pack, seed, cands, g0, ev, ctx };
}

test("full null: the repeat re-scores the named stored nights, the null pools (m = stored + null nights), the candidate is judged once; the null fails by rule", async () => {
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("ok");
  await pack.screen!(cands, seed, 1);
  assert.ok(existsSync(join(run, "rounds", NULL, "null-candidate.json")), "the null's round is marked");
  const spec = JSON.parse(readFileSync(join(run, "rounds", seed.id, "g1-champ-repeat.scenarios.json"), "utf8"));
  assert.ok(Array.isArray(spec.night_positions) && spec.night_positions.length >= 1, JSON.stringify(spec));
  for (const c of cands) writeFileSync(join(run, "evals", `g1-${c.id}-dev.json`), JSON.stringify(await ev(c, `g1-${c.id}-dev`)));
  const rows = (id: string) => (JSON.parse(readFileSync(join(run, "evals", `g1-${id}-dev.json`), "utf8")) as RunScore[]).filter((r) => r.valid);
  const rn = pack.gate!(rows(NULL), g0, ctx as never) as string[];
  assert.match(rn.join(" | "), /^null candidate \(D122\)/);
  const rc = pack.gate!(rows(CAND), g0, ctx as never) as string[];
  assert.ok(!rc.some((r) => /is void/.test(r)), rc.join(" | "));
  const ng = JSON.parse(readFileSync(join(run, "gens", "gen-1", "night-gate.json"), "utf8"));
  const nn = (r: RunScore) => (r.metrics?.night_scores as number[] | undefined)?.length ?? 1;   // a one-night exam: no night_scores
  const m = nn(g0[0]) + nn(rows(NULL)[0]);
  assert.equal(ng.candidates[CAND].baseline.m, m);
  assert.equal(ng.candidates[CAND].term.m, m);
  assert.equal(ng.candidates[CAND].term.n, nn(rows(CAND)[0]));
  assert.equal(await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] }), null);
});

test("short null: the gate says void, the hook records it (rule D122/D113), the candidate is carried, the null is not", async () => {
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("short");
  await pack.screen!(cands, seed, 1);
  const nul = await ev(cands[0], `g1-${NULL}-dev`);
  writeFileSync(join(run, "evals", `g1-${NULL}-dev.json`), JSON.stringify(nul.map((r, i) => (i % 3 === 0 ? { ...r, valid: false } : r))));
  const cand = (await ev(cands[1], `g1-${CAND}-dev`)).filter((r) => r.valid);
  const reasons = pack.gate!(cand, g0, ctx as never) as string[];
  assert.match(reasons.join(" | "), /generation 1 is void \(D122\/D113\): the null candidate's dev arm is short/);
  const why = await pack.voidGeneration!({ generation: 1, runDir: run, candidates: [NULL, CAND] });
  assert.match(String(why), /^D122\/D113: the null candidate's dev arm is short/);
  const v = readVoid(run, 1);
  assert.equal(v?.rule, "D122/D113 (pooled baseline)");
  assert.deepEqual(v?.carry.ids, [CAND]);
  assert.deepEqual(v?.carry.skipped.map((s) => s.id), [NULL]);
  assert.match(readFileSync(join(run, "lineage.log"), "utf8"), /gen 1 VOID \(D122\/D113 \(pooled baseline\)\)/);
  assert.equal((JSON.parse(readFileSync(join(run, "rounds", CAND, "instrument-void.json"), "utf8")) as { carry: { gen: number } }).carry.gen, 2);
  assert.equal(existsSync(join(run, "rounds", NULL, "instrument-void.json")), false);
});

test("missing null rows: the gate throws (rule 4: never judged without the pooled baseline)", async () => {
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("missing");
  await pack.screen!(cands, seed, 1);
  const cand = (await ev(cands[1], `g1-${CAND}-dev`)).filter((r) => r.valid);
  assert.throws(() => pack.gate!(cand, g0, ctx as never), /the null candidate's rows .* are not there/);
  void run;
});
