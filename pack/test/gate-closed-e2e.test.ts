// node --test pack/test/gate-closed-e2e.test.ts  (D113 rule 3 end to end, branch l10-gate-closed: the real hegemon core
// (`core/cli.ts run`, scripted drafter) drives the offline pack (JH_FAKE=1) under the gate key through generation 0, a
// void generation 1 and generation 2. With a core that has Pack.voidGeneration (hegemon PR d113-void-generation) the void
// is no verdict: record.void, no "champion retained", the streak unchanged, the loop goes straight on and generation 2
// carries generation 1's candidates (two of three: the drafter keeps a slot). With an older core the same run shows what
// is missing: the generation is recorded as champion retained and the streak moves (the lineage.log line says so).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import * as corePack from "../../../hegemon/core/pack.ts";
import type { RunScore } from "../../../hegemon/core/pack.ts";

test("D113 rule 3 end to end: a void generation is no verdict and the lineage goes straight on (core run, offline pack)", { timeout: 900_000 }, () => {
  const hook = (corePack as { VOID_GENERATION_HOOK?: unknown }).VOID_GENERATION_HOOK === true;
  const base = mkdtempSync(join(tmpdir(), "jh-gate-closed-e2e-"));
  try {
    const run = join(base, "runs", "lineage-77");
    const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
    // jane/settings.json sets escalation.repeat_family_after, which the lint allows only with the trigger (D32)
    writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, escalation_triggers: ["repeat_family"],
      champion_repeat: { gate: true, from_gen: 1, guard: true, lanes: "first" } }));
    const env = { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(base, "exam.json"), JH_FAKE: "1", JH_LIBS: join(base, "libs"),
      JH_DRIVER_DIR: join(base, "driver"), JH_REPEAT_POLL_S: "0.2", JH_PAIRING_POLL_S: "0.2" };
    const core = join(realpathSync(join(REPO, "..", "hegemon")), "core", "cli.ts");
    const runCore = (gens: number) => execFileSync(process.execPath, [core, "run", "--pack", join(REPO, "pack"), "--domain", "harness",
      "--out", run, "--generations", String(gens), "--candidates", "3", "--drafter", "scripted"],
    { env, cwd: REPO, timeout: 600_000, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
    runCore(0);   // generation 0 only
    // generation 1's repeat as a run that lost half its cells left it, and its one rerun already done (it ran nothing)
    const g0 = JSON.parse(readFileSync(join(run, "evals", "g0-dev.json"), "utf8")) as RunScore[];
    writeFileSync(join(run, "evals", "g1-champ-repeat.json"), JSON.stringify(g0.map((r, i) => ({ ...r, runId: r.runId.replace(/^g0-dev/, "g1-champ-repeat"),
      ...(i % 2 ? { valid: false, score: 0 } : {}) }))));
    writeFileSync(join(run, "evals", "g1-champ-repeat-r1.json"), "[]");
    let out = "";
    try {
      runCore(2);
    } catch (e) {
      out = String((e as { stderr?: string }).stderr ?? e);
      throw new Error(`core run failed: ${out.slice(-3000)}`);
    }
    const log = readFileSync(join(run, "lineage.log"), "utf8");
    const v = JSON.parse(readFileSync(join(run, "gens", "gen-1", "void.json"), "utf8")) as { cause: string; carry: { gen: number; ids: string[] } };
    assert.match(v.cause, /after its missing cells were run once more/);
    assert.equal(v.carry.ids.length, 3);
    const ev = readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);
    assert.ok(ev.some((e) => e.event === "generation-void" && e.gen === 1));
    const rec1 = JSON.parse(readFileSync(join(run, "gens", "gen-1", "record.json"), "utf8")) as { void?: string; winner: string | null; candidates: { gate?: string[] }[] };
    assert.equal(rec1.winner, null);
    assert.ok(rec1.candidates.every((c) => !c.gate || c.gate.some((r) => /generation 1 is void \(D113 rule 3\)/.test(r)) || c.gate.some((r) => /fewer than 90%/.test(r))));
    const ledger = readFileSync(join(run, "change-ledger.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l) as { kind: string; generation?: number; summary: string });
    // generation 2 carries generation 1's candidates (D92 rulings), two of three: the drafter keeps one slot
    const req2 = JSON.parse(readFileSync(join(run, "gens", "gen-2", "required.json"), "utf8")) as { candidates: { label: string; kept: boolean }[] };
    assert.equal(req2.candidates.filter((c) => c.kept && c.label.startsWith("carried-")).length, 2, JSON.stringify(req2));
    for (const id of v.carry.ids) assert.ok(existsSync(join(run, "rounds", id, "instrument-void.json")));
    const rec2 = JSON.parse(readFileSync(join(run, "gens", "gen-2", "record.json"), "utf8")) as { void?: string };
    assert.equal(rec2.void, undefined);
    assert.ok(existsSync(join(run, "evals", "g2-champ-repeat.json")));
    const state = JSON.parse(readFileSync(join(run, "state.json"), "utf8")) as { gen: number; streak: number; promotions: unknown[] };
    assert.equal(state.gen, 2);
    if (hook) {
      assert.match(String(rec1.void), /^D113 rule 3: the same-generation champion repeat was short/);
      assert.match(log, /gen 1 VOID \(D113 rule 3\): .*the plateau count does not move; carried to generation 2/);
      assert.doesNotMatch(log, /NOT honoured/);
      assert.ok(!ledger.some((e) => e.generation === 1 && (e.kind === "champion-retained" || e.kind === "champion-promoted")));
      assert.ok(ledger.some((e) => e.generation === 1 && e.kind === "note" && /gen 1 void/.test(e.summary)));
      // the streak moved only by generation 2 (0 if it promoted, 1 if not): generation 1 did not count
      assert.equal(state.streak, state.promotions.length ? 0 : 1);
    } else {
      assert.equal(rec1.void, undefined);
      assert.match(log, /NOT honoured by this hegemon core/);
      assert.ok(ledger.some((e) => e.generation === 1 && e.kind === "champion-retained"));
    }
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});
