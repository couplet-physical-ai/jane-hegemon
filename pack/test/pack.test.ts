// node --test pack/test/pack.test.ts  (Node >= 22.18 strips types; no deps)
import assert from "node:assert/strict";
import { test } from "node:test";
import { janeGate, lintCandidate, pairedMetric } from "../pack.ts";

const run = (s: string, rep: number, score: number, metrics: Record<string, number> = {}) => ({
  scenarioId: s, rep, runId: `${s}#${rep}`, score, valid: true, metrics,
});

test("the Veil lint rejects forbidden words and reserved numbers in Jane's files", () => {
  assert.equal(lintCandidate({ "skills/realtime/SKILL.md": "Look at the frames before you report.\n" }).length, 0);
  const bad = lintCandidate({ "skills/realtime/SKILL.md": "In the simulation, episode 3 used seed 960001.\n" });
  assert.ok(bad.some((p) => p.includes("simulat")));
  assert.ok(bad.some((p) => /episod/i.test(p)));
  assert.ok(bad.some((p) => p.includes("960001")));
  assert.ok(lintCandidate({ "skills/crystallizer/SKILL.md": "Rehearse on the digital twin.\n" }).length === 0, "allow-listed phrase");
  assert.ok(lintCandidate({ "skills/realtime/SKILL.md": "the twin\n" }).length > 0);
});

test("JSON bounds are enforced", () => {
  assert.equal(lintCandidate({ "settings.json": JSON.stringify({ escalation: { escalate_below: 0.5 } }) }).length, 0);
  assert.ok(lintCandidate({ "settings.json": JSON.stringify({ escalation: { escalate_below: 0.99 } }) })[0].includes("outside"));
  assert.ok(lintCandidate({ "settings.json": "{not json" })[0].includes("invalid JSON"));
});

test("paired metrics only use cells valid in both arms with the metric", () => {
  const a = [run("s", 0, 1, { success_on: 1 }), run("s", 1, 1, { success_on: 0 }), run("s", 2, 0)];
  const b = [run("s", 0, 0, { success_on: 1 }), run("s", 2, 1, { success_on: 1 })];
  assert.deepEqual(pairedMetric(a, b, "success_on"), [[1], [1]]);
});

test("the secondary gates", () => {
  const inc = [0, 1, 2, 3].map((r) => run("s", r, 1, { success_on: 1, llm_calls_on: 10, strict: 1, l1_ms_p95: 5 }));
  assert.deepEqual(janeGate(inc, inc, { split: "dev", phase: "selection" }), []);
  const worse = inc.map((r, i) => ({ ...r, metrics: { ...r.metrics, success_on: i < 2 ? 0 : 1 } }));
  assert.ok(janeGate(worse, inc, { split: "dev", phase: "selection" })[0].includes("L2-on success"));
  const chatty = inc.map((r) => ({ ...r, metrics: { ...r.metrics, llm_calls_on: 20 } }));
  assert.ok(janeGate(chatty, inc, { split: "dev", phase: "selection" })[0].includes("LLM calls"));
  const slow = inc.map((r) => ({ ...r, metrics: { ...r.metrics, l1_ms_p95: 80 } }));
  assert.ok(janeGate(slow, inc, { split: "dev", phase: "selection" })[0].includes("fast layer"));
  const sloppy = inc.map((r, i) => ({ ...r, metrics: { ...r.metrics, strict: i < 1 ? 0 : 1 } }));
  assert.ok(janeGate(sloppy, inc, { split: "heldout", phase: "final" })[0].includes("strict"));
});

test("D28: the screen drops a no-change round and the dossier lists it as not measured", async () => {
  const { mkdtempSync, mkdirSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const janePack = (await import("../pack.ts")).default;
  const run = mkdtempSync(join(tmpdir(), "jh-d28-"));
  for (const id of ["g1-a", "g1-b"]) {
    mkdirSync(join(run, "gens", "gen-1", "cands", id), { recursive: true });
    writeFileSync(join(run, "gens", "gen-1", "cands", id, "candidate.json"), JSON.stringify({ label: `label-${id}` }));
    mkdirSync(join(run, "rounds", id), { recursive: true });
    writeFileSync(join(run, "rounds", id, "round.json"), JSON.stringify({ done: true, nights: [{ shipped: false }, { shipped: false }] }));
  }
  writeFileSync(join(run, "rounds", "g1-b", "no-change.json"), JSON.stringify({ reason: "no change: test" }));
  // never call pack.screen here: it starts real rounds (fleet lanes) for its candidates
  const { dropNoChange } = await import("../pack.ts");
  assert.deepEqual(dropNoChange(run, ["g1-a", "g1-b"]), ["g1-a"]);
  const pack = janePack();
  const text = await pack.dossier!({ runDir: run, championRuns: [], champion: { id: "seed", label: "seed", dir: join(run, "seed"), files: {} } } as never);
  assert.match(text, /nights changed nothing \(D28/);
  assert.match(text, /label-g1-b \(g1-b\): not measured, not falsified\. night 0: kept the champion's library, night 1: kept/);
  assert.doesNotMatch(text, /label-g1-a/);
});
