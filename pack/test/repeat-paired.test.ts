// node --test pack/test/repeat-paired.test.ts  (era2-l11-interleave, exam champion_repeat.lanes = "paired", lineage 11+:
// the repeat is not first in line any more, so D113 rule 1 is kept as the verdict-time check of settleRepeat: 90 % valid
// per arm, the one rerun of the missing cells (never paired: it runs after the candidate's arms; no --lanes-first either,
// repeatLaneArgs("paired") = [], repeat-lanes.test.ts), the void at the bound.
// The offline pack (JH_FAKE=1) through the gate paths of gate-closed.test.ts under "paired". Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import type { RunScore } from "../../../hegemon/core/pack.ts";
import { clock, readVoid } from "../repeatgate.ts";

const H = 3600 * 1000;
const base = mkdtempSync(join(tmpdir(), "jh-repeat-paired-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, champion_repeat: { gate: true, from_gen: 1, lanes: "paired" } }));
process.env.JH_EXAM = join(base, "exam.json");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";
process.env.JH_PAIR_POLL_S = "0.2";
delete process.env.JH_GUARD_WITH_DEV;

const write = (dir: string, files: Record<string, string>) => {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
};
const events = (run: string) => readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);
const valid = (rs: RunScore[]) => rs.filter((r) => r.valid);

async function lineage(name: string, ids: string[]) {
  const run = join(base, name, "runs", "lineage-78");
  const { default: janePack } = await import(`../pack.ts?${name}=${Date.now()}`);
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
  const ctx = { phase: "selection", split: "dev", rule: { ...pack.promotion, resamples: 300 } };
  return { run, pack, janePack, seed, cands, g0, ev, ctx };
}

test("paired, fresh generation: the repeat names the tested rounds, its nights are released, settleRepeat accepts it (rule 2), the gate compares", async () => {
  const ids = ["g1-aaaaaaaaaaaaaaaa", "g1-bbbbbbbbbbbbbbbb"];
  const { run, pack, seed, cands, g0, ev, ctx } = await lineage("fresh", ids);
  await pack.screen!(cands, seed, 1);
  const scen = JSON.parse(readFileSync(join(run, "rounds", seed.id, "g1-champ-repeat.scenarios.json"), "utf8")) as { pair_with?: string[] };
  assert.deepEqual(scen.pair_with, ids);
  const evs = events(run);
  assert.ok(evs.some((e) => e.event === "repeat-paired-release" && e.tag === "g1-champ-repeat" && e.night === 0));
  assert.ok(evs.some((e) => e.event === "champion-repeat" && e.state === "accepted"));
  for (const c of cands) {
    const reasons = pack.gate!(valid(await ev(pack, c, `g1-${c.id}-dev`)), g0, ctx as never) as string[];
    assert.ok(Array.isArray(reasons));
  }
  assert.equal(await pack.voidGeneration!({ generation: 1, runDir: run, candidates: ids }), null);
});

test("paired, a short repeat: only its missing cells run once more, unpaired and not first; accepted at 90 % on the merged rows", async () => {
  const { run, pack, seed, cands } = await lineage("partial", ["g1-dddddddddddddddd"]);
  await pack.screen!(cands, seed, 1);
  const full = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat.json"), "utf8")) as RunScore[];
  const broken = full.map((r, i) => (i % 4 === 0 ? { ...r, valid: false, score: 0 } : r));
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(broken));
  const fresh = (await import(`../pack.ts?partial2=${Date.now()}`)).default();
  await fresh.screen!(cands, seed, 1);
  const spec = JSON.parse(readFileSync(join(run, "rounds", seed.id, "g1-champ-repeat-r1.scenarios.json"), "utf8")) as { cells: string[]; pair_with?: string[] };
  assert.deepEqual(spec.cells, broken.filter((r) => !r.valid).map((r) => `${r.scenarioId}#${r.rep}`).sort());
  assert.equal(spec.pair_with, undefined);   // the rerun runs after the candidate's arms: never paired
  assert.ok(events(run).some((e) => e.event === "champion-repeat" && e.state === "accepted" && e.rerun === true));
});

test("paired, short past the bound: the generation is void by D113 (rule 1 as a verdict-time check, not an order)", async () => {
  const ids = ["g1-eeeeeeeeeeeeeeee"];
  const { run, pack, seed, cands, janePack } = await lineage("void", ids);
  await pack.screen!(cands, seed, 1);
  const full = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat.json"), "utf8")) as RunScore[];
  writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(full.map((r, i) => (i % 2 ? { ...r, valid: false } : r))));
  const t = { now: Date.now() + 7 * H };
  const saved = { now: clock.now, wait: clock.wait };
  clock.now = () => t.now;
  clock.wait = async (ms: number) => { t.now += ms; };
  try {
    await janePack().screen!(cands, seed, 1);
    const v = readVoid(run, 1);
    assert.ok(v, "gens/gen-1/void.json");
    assert.match(v!.cause, /short: \d+ of \d+ expected cells valid, needs \d+ \(90 %\)/);
  } finally {
    Object.assign(clock, saved);
    rmSync(base, { recursive: true, force: true });
  }
});
