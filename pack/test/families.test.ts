// node --test pack/test/families.test.ts  (D99: Era 2's per-family dossier aggregates; Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type { RunScore } from "../../../hegemon/core/pack.ts";
import { era1Scenarios, era2Dossier, familyOf, FAMILIES, perFamily } from "../families.ts";
import { veilHits } from "../pack.ts";

const L8 = JSON.parse(readFileSync(join(import.meta.dirname, "..", "exams", "lineage-8.json"), "utf8"));
const spec = (family: number) => ({ family, conditions: ["nominal"], profiles: ["reg", "hard"] });
const exam = {
  era: 2, families: [0, 1, 3], task: "P4a", conditions: ["nominal"], profiles: ["reg"],
  graduated: { tasks: { T501: spec(0), T901: spec(1) } },
  first_time: { tasks: { T911: spec(1), T913: spec(3) } },
};
const r = (scenarioId: string, score: number, part: "known" | "first_time", rep = 0): RunScore =>
  ({ scenarioId, rep, score, valid: true, part } as unknown as RunScore);

test("Era 1 (lineage 8): no Era-2 section", () => {
  assert.deepEqual(era2Dossier([r("P4a/nominal/reg", 1, "known")], L8), []);
});

test("family of a scenario: base task, spec, sealed token", () => {
  assert.equal(familyOf("P4a/nominal/reg", exam), 0);
  assert.equal(familyOf("T901/nominal/reg", exam), 1);
  assert.equal(familyOf("T913/nominal/hard", exam), 3);
  assert.equal(familyOf("F9-0123abcd", exam), null);
});

test("per-family K, F, O and the Era-1 line; aggregates only, Veil-clean", () => {
  const runs = [r("P4a/nominal/reg", 1, "known"), r("T501/nominal/reg", 0, "known"), r("T901/nominal/hard", 1, "known"),
    r("T911/nominal/reg", 0, "first_time"), r("T913/nominal/reg", 1, "first_time"), r("T913/nominal/reg", 0, "first_time", 1)];
  const rows = perFamily(runs, exam);
  assert.deepEqual(rows.map((x) => [x.family, x.K, x.F, x.O]), [[0, 0.5, null, null], [1, 1, 0, 0.5], [3, null, 0.5, null]]);
  assert.deepEqual(era1Scenarios(exam), ["P4a/nominal/reg", "T501/nominal/reg", "T501/nominal/hard"]);
  const text = era2Dossier(runs, exam).join("\n");
  assert.match(text, /## Era 2 by task family/);
  assert.match(text, /\| insertion and assembly \| 1\.000 \| 0\.000 \| 0\.500 \| 1 \| 1 \|/);
  assert.match(text, /Era-1 line \(pick-and-place only, on the 3 retained pick-and-place cases\): K 0\.500/);
  assert.doesNotMatch(text, /T\d{3}|F9-/);
  assert.deepEqual(veilHits("jane/x.md", text), []);
  assert.deepEqual(veilHits("jane/x.md", Object.values(FAMILIES).join("\n")), []);
});
