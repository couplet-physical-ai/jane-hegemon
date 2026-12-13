// node --test pack/test/pairing.test.ts  (D105 items 1, 3, 4: per-night reporting, the champion's repeat noise, the shared
// base, the same-generation champion; reporting only. Fixtures: lineage 8 generation 1's stored dev cells. Node >= 22.18)
import assert from "node:assert/strict";
import { cpSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import type { PromotionRule, RunScore } from "../../../hegemon/core/pack.ts";
import { promotionFor, REPO, veilHits } from "../pack.ts";
import { championRepeatSwitch, devStarted, nightView, pairingDossier, pairingLines, pairingReport, repeatTag } from "../pairing.ts";
import { examOrNull, examSkip } from "./withheld.ts";

const T = mkdtempSync(join(tmpdir(), "jh-pairing-"));
after(() => rmSync(T, { recursive: true, force: true }));
const RUN = join(T, "runs", "lineage-8");
cpSync(join(REPO, "pack", "test", "fixtures", "d105", "run-dirs", "lineage-8"), RUN, { recursive: true });
(function rewrite(dir: string) {
  for (const e of readdirSync(dir)) {
    const p = join(dir, e);
    if (statSync(p).isDirectory()) rewrite(p);
    else if (e.endsWith(".json")) writeFileSync(p, readFileSync(p, "utf8").replaceAll("/data/jane-hegemon/runs", join(T, "runs")));
  }
})(RUN);
const exam8 = examOrNull(8);
const RULE = (exam8 && promotionFor(exam8, JSON.parse(readFileSync(join(REPO, "pack", "promotion.json"), "utf8")))) as unknown as PromotionRule;
const E178 = "g1-e1787556e91e96dc", E24 = "g1-24e52c9ffeb41b3c", B919 = "g1-b91946183cbce709";

test("D105: lineage 8 gen 1 per night: the shipped night is level with the champion, the kept raw-library night carries the loss", { skip: examSkip(8) }, () => {
  const r = pairingReport(RUN, 1, RULE);
  assert.ok(r);
  assert.equal(r.complete, true);
  assert.equal(r.champion.stored, "g0-dev");
  assert.deepEqual(r.champion.nights.map((n) => [n.library, n.shipped]), [["21ad94f6", false], ["21ad94f6", false]]);
  // the official (both nights' mean) delta is the one the gate recorded
  const rec = JSON.parse(readFileSync(join(RUN, "gens", "gen-1", "record.json"), "utf8"));
  for (const c of r.candidates) {
    const o = rec.candidates.find((x: { id: string }) => x.id === c.id).compare.objective;
    assert.equal(c.official?.delta, o.delta, c.id);
    assert.deepEqual(c.official?.ci90, o.ci90, c.id);
  }
  const e = r.candidates.find((c) => c.id === E178)!;
  assert.deepEqual(e.nights.map((n) => [n.library, n.shipped]), [["e81448c9", true], ["f881c6c4", false]]);
  assert.ok(Math.abs(e.official!.delta - -0.028) < 0.001);
  assert.ok(e.nights[0].vsChampion!.delta > 0.003, `shipped night ${e.nights[0].vsChampion!.delta}`);   // diagnosis: +0.0075
  assert.ok(e.nights[1].vsChampion!.delta < -0.05, `kept night ${e.nights[1].vsChampion!.delta}`);    // diagnosis: -0.063
  for (const id of [E24, B919]) {
    const c = r.candidates.find((x) => x.id === id)!;
    assert.deepEqual(c.nights.map((n) => [n.library, n.shipped]).find((x) => x[1] === false), ["f881c6c4", false]);
    const kept = c.nights.find((n) => !n.shipped)!, shipped = c.nights.find((n) => n.shipped)!;
    assert.ok(kept.vsChampion!.delta < shipped.vsChampion!.delta - 0.03, id);
  }
});

test("D105: the champion's repeat noise (its two nights ran the same library) and the shared base", { skip: examSkip(8) }, () => {
  const r = pairingReport(RUN, 1, RULE)!;
  assert.ok(r.champion.noise);
  assert.ok(Math.abs(r.champion.noise.delta) < 0.01, `noise ${r.champion.noise.delta}`);   // diagnosis: +0.0025 (n1 vs the mean)
  // both drafted candidates carried the start-library candidate's only change: each is paired with it
  const e = r.candidates.find((c) => c.id === E178)!;
  assert.equal(e.base, undefined);
  for (const id of [E24, B919]) {
    const c = r.candidates.find((x) => x.id === id)!;
    assert.equal(c.base?.id, E178, id);
    assert.deepEqual(c.base?.shared, ["start-library.json"]);
    assert.ok(Math.abs(c.base!.d!.delta) < 0.01, `${id} vs base ${c.base!.d!.delta}`);   // the reset is shared: ~0
  }
  // no repeat without the switch or its arm
  assert.equal(r.repeat, undefined);
  const lines = pairingLines(r);
  assert.equal(lines.length, 4);
  assert.match(lines[0], /gen 1 pairing \(D105, reporting only; the gate is unchanged\): champion g0-jane-harness-seed on g0-dev: night 0 21ad94f6 kept its input O 0\.8\d\d \| night 1 21ad94f6/);
  assert.match(lines[1], /g1-e1787556e91e96dc "hybrid-start-library-2": ΔO -0\.028 \[-0\.035, -0\.021\] \(mean of nights, the gate's\) = night 0 e81448c9 shipped/);
  assert.match(lines[2], /vs base-only g1-e1787556e91e96dc \(shares start-library\.json\)/);
  const d = pairingDossier(r).join("\n");
  assert.match(d, /## The last generation per night/);
  assert.deepEqual(veilHits("jane/x.md", d), []);
});

// the champion repeat (D105 item 1): a same-generation score of the champion; drift against its stored cells
const repeatOf = (shift: number): RunScore[] => {
  const g0 = JSON.parse(readFileSync(join(RUN, "evals", "g0-dev.json"), "utf8")) as RunScore[];
  let i = 0;
  return g0.map((r) => {   // night 0's outcome on both nights (a same-config repeat), minus `shift` of the cells
    const s = nightView([r], 0)[0];
    const drop = shift > 0 && s.valid && s.score === 1 && (i++ % Math.round(1 / shift)) === 0;
    const v = drop ? 0 : s.score;
    return { ...r, score: v, metrics: { night_scores: [v, v] } };
  });
};

test("D105 item 1: drift and each candidate against the same-generation champion; 'unsafe: rig drift' only beyond the noise", { skip: examSkip(8) }, () => {
  writeFileSync(join(RUN, "evals", `${repeatTag(1)}.json`), JSON.stringify(repeatOf(0)));
  const r = pairingReport(RUN, 1, RULE, { repeatOn: true })!;
  assert.equal(r.repeat?.status, "done");
  assert.ok(Math.abs(r.repeat!.drift!.delta) < 0.01);
  assert.equal(r.repeat?.unsafe, false);
  assert.equal(r.unsafe, undefined);
  for (const c of r.candidates) assert.ok(c.vsRepeat && typeof c.vsRepeat.delta === "number", c.id);
  // the official numbers do not move with the repeat
  const before = pairingReport(RUN, 1, RULE)!;
  assert.deepEqual(r.candidates.map((c) => c.official), before.candidates.map((c) => c.official));
  // a rig that lost a tenth of the champion's successes: drift beyond the noise
  writeFileSync(join(RUN, "evals", `${repeatTag(1)}.json`), JSON.stringify(repeatOf(0.1)));
  const bad = pairingReport(RUN, 1, RULE, { repeatOn: true })!;
  assert.ok(bad.repeat!.drift!.ci90[1] < 0);
  assert.equal(bad.unsafe, "rig drift");
  assert.match(pairingLines(bad)[0], /unsafe: rig drift/);
  assert.ok(pairingLines(bad).slice(1).every((l) => /vs the same-generation champion: ΔO/.test(l) && /unsafe: rig drift/.test(l)));
  rmSync(join(RUN, "evals", `${repeatTag(1)}.json`));
  // switch on, arm not yet done: the report is not complete (its log block waits for the repeat); no verdict: neither
  const pend = pairingReport(RUN, 1, RULE, { repeatOn: true })!;
  assert.equal(pend.repeat?.status, "pending");
  assert.equal(pend.complete, false);
  const recP = join(RUN, "gens", "gen-1", "record.json");
  const rec = readFileSync(recP, "utf8");
  writeFileSync(recP, JSON.stringify({ ...JSON.parse(rec), at: undefined }));
  const early = pairingReport(RUN, 1, RULE)!;
  assert.equal(early.complete, false);
  // before the verdict the official delta is recomputed with the gate's rule: the record's numbers exactly
  assert.deepEqual(early.candidates.map((c) => c.official?.delta), JSON.parse(rec).candidates.map((c: { compare: { objective: { delta: number } } }) => c.compare.objective.delta));
  writeFileSync(recP, rec);
});

test("D105 item 1: the operator's switch and the start trigger", { skip: examSkip(8) }, () => {
  const drv = join(T, "driver");
  mkdirSync(drv, { recursive: true });
  assert.equal(championRepeatSwitch(RUN, { JH_DRIVER_DIR: drv }), null);
  writeFileSync(join(drv, "champion-repeat-lineage-8.json"), JSON.stringify({ from_gen: 1, why: "D105 measurement" }));
  assert.deepEqual(championRepeatSwitch(RUN, { JH_DRIVER_DIR: drv }), { fromGen: 1, why: "D105 measurement", path: join(drv, "champion-repeat-lineage-8.json") });
  writeFileSync(join(drv, "champion-repeat-lineage-8.json"), JSON.stringify({ from_gen: 0 }));
  assert.equal(championRepeatSwitch(RUN, { JH_DRIVER_DIR: drv }), null);
  // the trigger: a candidate's dev arm started (its shifts dir), never the speculative arm; or every round ended
  const ids = ["g2-a", "g2-b"];
  for (const id of ids) mkdirSync(join(RUN, "rounds", id, "shifts", "spec-dev-off"), { recursive: true });
  assert.equal(devStarted(RUN, ids), false);
  mkdirSync(join(RUN, "rounds", "g2-b", "shifts", "dev-off-n1"), { recursive: true });
  assert.equal(devStarted(RUN, ids), true);
  for (const id of ["g3-a", "g3-b"]) {
    mkdirSync(join(RUN, "rounds", id), { recursive: true });
    writeFileSync(join(RUN, "rounds", id, "round.json"), JSON.stringify({ done: true }));
  }
  assert.equal(devStarted(RUN, ["g3-a", "g3-b"]), true);
});

test("R2 (D133): a voided candidate gets no numbers: its round's instrument-void ruling, or a void generation", { skip: examSkip(8) }, () => {
  const V = join(T, "runs-void", "lineage-8");
  cpSync(RUN, V, { recursive: true });
  // a round voided by an operator ruling: that candidate only
  mkdirSync(join(V, "rounds", E178), { recursive: true });
  writeFileSync(join(V, "rounds", E178, "instrument-void.json"), JSON.stringify({ reason: "apparatus", by: "test" }));
  let r = pairingReport(V, 1, RULE)!;
  const e = r.candidates.find((c) => c.id === E178)!;
  assert.equal(e.void, true);
  assert.equal(e.official, null);
  assert.deepEqual(e.nights, []);
  assert.ok(r.candidates.filter((c) => c.id !== E178).every((c) => c.official !== null && !c.void));
  let d = pairingDossier(r).join("\n");
  const row = d.split("\n").find((l) => l.includes(E178))!;
  assert.match(row, /void \(apparatus\): not measured/);
  assert.ok(!/ΔO [+-]\d/.test(row), row);
  assert.ok(!pairingLines(r).find((l) => l.includes(E178))!.match(/ΔO [+-]\d/));
  // no voided candidate is anyone's base-only comparison
  assert.ok(r.candidates.every((c) => c.base?.id !== E178));
  // R7: the ruling's withhold_label: the row names "withdrawn candidate", never the label
  const label = e.label;
  writeFileSync(join(V, "rounds", E178, "instrument-void.json"), JSON.stringify({ reason: "apparatus", by: "test", withhold_label: true }));
  const rw = pairingReport(V, 1, RULE)!;
  const dw = pairingDossier(rw).join("\n") + pairingLines(rw).join("\n");
  assert.ok(dw.includes(`withdrawn candidate (${E178})`) && !dw.includes(label));
  // a void generation (record.json `void`): every candidate of it
  rmSync(join(V, "rounds", E178, "instrument-void.json"));
  const rp = join(V, "gens", "gen-1", "record.json");
  writeFileSync(rp, JSON.stringify({ ...JSON.parse(readFileSync(rp, "utf8")), void: "operator void: apparatus" }));
  r = pairingReport(V, 1, RULE)!;
  assert.ok(r.candidates.length > 0 && r.candidates.every((c) => c.void === true && c.official === null));
  d = pairingDossier(r).join("\n");
  assert.ok(!d.split("\n").filter((l) => l.startsWith("| ") && l.includes("(g1-")).some((l) => /ΔO [+-]\d/.test(l)));
});
