// node --test pack/test/repeat-gate.test.ts  (D105 item 2, branch d105-gate, lineage 10+: exam `champion_repeat: {gate:
// true}`: the champion is scored again every generation and selection also needs the candidate to pass the statistic
// against that same-generation score. The offline pack (JH_FAKE=1). Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";

const base = mkdtempSync(join(tmpdir(), "jh-repeat-gate-"));
const run = join(base, "runs", "lineage-77");
const exam = JSON.parse(readFileSync(process.env.JH_EXAM ?? join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, champion_repeat: { gate: true, from_gen: 1 } }));
process.env.JH_EXAM = join(base, "exam.json");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");   // no operator switch: the exam key alone turns the repeat on
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";

test("D105 item 2 (d105-gate): the exam key runs the repeat with no switch; the gate compares with it; D113: it throws without it", async () => {
  try {
    const { default: janePack, janeRepeatGate } = await import(`../pack.ts?gate=${Date.now()}`);
    const write = (dir: string, files: Record<string, string>) => {
      for (const [p, t] of Object.entries(files)) {
        mkdirSync(join(dir, p, ".."), { recursive: true });
        writeFileSync(join(dir, p), t);
      }
    };
    const seedDir = join(run, "seed");
    write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
    const pack = janePack();
    const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
    const ev = (c: typeof seed, tag: string) => pack.evaluate({ domain: pack.domains[0], candidate: c, split: "dev", scenarios: pack.exam.dev,
      reps: pack.exam.reps, tag, runDir: run } as never);
    const g0 = await ev(seed, "g0-dev");
    mkdirSync(join(run, "evals"), { recursive: true });
    writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));
    const id = "g1-aaaaaaaaaaaaaaaa";
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: "c", changed: ["settings.json"] }) });
    writeFileSync(join(run, "gens", "gen-1", "drafted.json"), JSON.stringify({ gen: 1, ids: [id] }));
    writeFileSync(join(run, "gens", "gen-1", "dossier.md"), `## Champion ${seed.id} "seed" (since gen 0)\n`);
    const cand = { id, label: "c", dir: cdir, files };
    await pack.screen!([cand], seed, 1);
    const g1 = await ev(cand, `g1-${id}-dev`);   // returns only once the same-generation champion is in
    assert.ok(existsSync(join(run, "evals", "g1-champ-repeat.json")));
    const rule = { ...pack.promotion, resamples: 500 };
    const ctx = { phase: "selection", split: "dev", rule };
    const reasons = pack.gate!(g1.filter((r: { valid: boolean }) => r.valid), g0, ctx as never) as string[];
    // the fake world scores the candidate and the champion alike: no gain against the same-generation champion either
    assert.ok(reasons.some((r) => /^vs the same-generation champion \(D105\): objective lower bound/.test(r)), reasons.join(" | "));
    // the champion against itself (same cells) is no gain; final and guard calls are unaffected
    assert.deepEqual((pack.gate!(g0, g0, { ...ctx, phase: "final" } as never) as string[]).filter((r) => /D105/.test(r)), []);
    // D113 rule 4 (was: "not measured", a no-winner verdict): rows it cannot find stop the gate with the reason
    rmSync(join(run, "evals", "g1-champ-repeat.json"));
    assert.throws(() => janeRepeatGate(g1, run, 1, rule, pack.exam), /D113 rule 4: the same-generation champion's rows .* are not there/);
    assert.throws(() => pack.gate!(g1.filter((r: { valid: boolean }) => r.valid), g0, ctx as never), /D113 rule 4/);
    assert.deepEqual(janeRepeatGate(g0, run, 1, rule, pack.exam), []);   // g0 runs: no generation >= from_gen
    // jh-gate-review: rows whose run id names no generation do not skip the comparison (it returned [] before)
    const anon = g1.map((r: { runId: string }) => ({ ...r, runId: r.runId.replace(/^g1-/, "x-") }));
    assert.throws(() => janeRepeatGate(anon, run, 1, rule, pack.exam), /D113 rule 4: the selection gate cannot tell the generation/);
    assert.throws(() => janeRepeatGate([], run, 1, rule, pack.exam), /D113 rule 4: the selection gate cannot tell the generation/);
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});
