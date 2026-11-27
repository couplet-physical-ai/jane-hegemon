// node --test pack/test/withhold.test.ts  (D133 R2 + R7, Hegemon Nov 27: a voided round shows no numbers and no verdict in
// the regression-gate table; an instrument-void ruling with `withhold_label: true` withholds the candidate's label in
// every dossier table: the voided list, the regression and pairing tables, the novelty table and the component ledger)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { candidateEffect } from "../components.ts";
import { _internal, priorCandidates, regressionDossier } from "../pack.ts";
import { pairingDossier, pairingReport } from "../pairing.ts";
import { genVoided, labelWithheld, roundVoided, shownLabel, VOID_TXT, WITHHELD_LABEL } from "../withhold.ts";

const LABEL = "a-label-that-must-not-show";
const run = (s: string, score: number, ns: number[]) => ({ scenarioId: s, rep: 0, runId: `${s}#0`, score, valid: true,
  metrics: { night_scores: ns as unknown as number } });
const G = { scenarios: ["P4a/nominal/reg"], maxLostPer28: 1, planned: { dev: 28, heldout: 112 } };

/** runs/lineage-11 with gen 1: candidate g1-a (measured, label LABEL) and g1-b (deferred), the seed. */
function runDir(opts: { voidA?: Record<string, unknown>; voidB?: Record<string, unknown>; genVoid?: boolean; deferredB?: boolean } = {}): string {
  const root = mkdtempSync(join(tmpdir(), "jh-withhold-"));
  const dir = join(root, "lineage-11");
  mkdirSync(join(dir, "evals"), { recursive: true });
  for (const [id, label] of [["g1-a", LABEL], ["g1-b", `${LABEL}-too`]]) {
    mkdirSync(join(dir, "gens", "gen-1", "cands", id, "skills", "crystallizer"), { recursive: true });
    writeFileSync(join(dir, "gens", "gen-1", "cands", id, "candidate.json"), JSON.stringify({ id, label, rationale: "r", changed: ["skills/crystallizer/SKILL.md"] }));
    writeFileSync(join(dir, "gens", "gen-1", "cands", id, "skills", "crystallizer", "SKILL.md"), `# ${id}\n`);
    mkdirSync(join(dir, "rounds", id), { recursive: true });
  }
  mkdirSync(join(dir, "seed", "skills", "crystallizer"), { recursive: true });
  writeFileSync(join(dir, "seed", "skills", "crystallizer", "SKILL.md"), "# seed\n");
  writeFileSync(join(dir, "evals", "g0-dev.json"), JSON.stringify([run("P4a/nominal/reg", 1, [1, 1])]));
  writeFileSync(join(dir, "evals", "g1-g1-a-dev.json"), JSON.stringify([run("P4a/nominal/reg", 1, [1, 1])]));
  writeFileSync(join(dir, "gens", "gen-1", "record.json"), JSON.stringify({ gen: 1, championBefore: "g0-jane-harness-seed",
    candidates: [{ id: "g1-a", label: LABEL, compare: {} }], ...(opts.genVoid ? { void: "operator void: apparatus" } : {}) }));
  if (opts.voidA) writeFileSync(join(dir, "rounds", "g1-a", "instrument-void.json"), JSON.stringify(opts.voidA));
  if (opts.voidB) writeFileSync(join(dir, "rounds", "g1-b", "instrument-void.json"), JSON.stringify(opts.voidB));
  if (opts.deferredB) writeFileSync(join(dir, "rounds", "g1-b", "deferred.json"), JSON.stringify({ gen: 1 }));
  return dir;
}
const RULING = { reason: "apparatus: a teacher leak", by: "hegemon", ts: "t" };

test("withhold.ts: the ruling's key, a voided round, a void generation", () => {
  const d = runDir({ voidA: { ...RULING, withhold_label: true }, voidB: RULING });
  assert.equal(labelWithheld(d, "g1-a"), true);
  assert.equal(labelWithheld(d, "g1-b"), false);
  assert.equal(shownLabel(d, "g1-a", LABEL), WITHHELD_LABEL);
  assert.equal(shownLabel(d, "g1-b", "x"), "x");
  assert.equal(roundVoided(d, "g1-a") && roundVoided(d, "g1-b"), true);
  assert.equal(genVoided(d, 1), false);
  assert.equal(genVoided(runDir({ genVoid: true }), 1), true);
});

test("R2: the regression-gate row of a voided round or a void generation's candidate has no counts and no pass/fail", () => {
  const plain = regressionDossier(runDir(), [run("P4a/nominal/reg", 1, [1, 1])], G).join("\n");
  assert.match(plain, new RegExp(`\\| 1 \\| ${LABEL} \\(g1-a\\) \\| 0 \\| 0 \\| 0 \\| pass \\|`));
  for (const d of [runDir({ voidA: RULING }), runDir({ genVoid: true })]) {
    const text = regressionDossier(d, [run("P4a/nominal/reg", 1, [1, 1])], G).join("\n");
    const row = text.split("\n").find((l) => l.includes("(g1-a)"))!;
    assert.equal(row, `| 1 | ${LABEL} (g1-a) | - | - | - | ${VOID_TXT} |`);
    assert.doesNotMatch(row, /pass|FAIL/);
  }
});

test("R7: withhold_label: the regression row, the voided list, the pairing table and the novelty list name no label", async () => {
  const d = runDir({ voidA: { ...RULING, withhold_label: true }, voidB: { ...RULING, withhold_label: true } });
  const reg = regressionDossier(d, [run("P4a/nominal/reg", 1, [1, 1])], G).join("\n");
  assert.ok(reg.includes(`| 1 | ${WITHHELD_LABEL} (g1-a) | - | - | - | ${VOID_TXT} |`));
  const dossier = await _internal.dossier({ generation: 2, domain: {} as never, champion: { id: "g0-jane-harness-seed", label: "seed", dir: d, files: {} },
    championRuns: [], memory: [], runDir: d });
  assert.match(dossier, new RegExp(`- ${WITHHELD_LABEL} \\(g1-a\\): not measured`));
  assert.ok(!dossier.includes(LABEL));
  const rule = { metric: "score", minDelta: 0, confidence: 0.9 } as never;
  const pr = pairingReport(d, 1, rule, { champion: "g0-jane-harness-seed" });
  if (pr) assert.ok(!pairingDossier(pr).join("\n").includes(LABEL));
  const prior = priorCandidates(join(d, ".."));
  const a = prior.find((p) => p.id === "g1-a")!, b = prior.find((p) => p.id === "g1-b")!;
  assert.equal(a.label, `${WITHHELD_LABEL} (g1-a)`);
  assert.equal(b.label, `${WITHHELD_LABEL} (g1-b)`);
  // without the key the label stays (an ordinary voided round)
  const plain = priorCandidates(join(runDir({ voidA: RULING }), ".."));
  assert.equal(plain.find((p) => p.id === "g1-a")!.label, LABEL);
});

test("the ledger: a deferred round withdrawn by an instrument-void ruling reads 'voided: never measured', not 'carried'", () => {
  const d = runDir({ voidB: RULING, deferredB: true });
  const e = candidateEffect(d, 1, "g1-b");
  assert.equal(e.status, "voided");
  assert.match(String(e.note), /never measured/);
  assert.doesNotMatch(String(e.note), /carried into the next generation/);
  const only = candidateEffect(runDir({ deferredB: true }), 1, "g1-b");
  assert.equal(only.status, "screened");   // a deferral alone reads as before
});
