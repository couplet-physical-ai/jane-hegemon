// node --test pack/test/stackbase.test.ts  (the base to stack on: overseer, Nov 19; Node >= 22.18, no deps)
// The strongest partial win in the ledger (any kind, a combination too) leads the D62 section; this generation's
// candidates start from it, and the D51 near-duplicate checks compare what each adds on top of its lines.
import assert from "node:assert/strict";
import { test } from "node:test";
import { type Effect, type Ledger, type LedgerCandidate, stackBase, stackBaseDossier } from "../components.ts";
import { changeSet, noveltyProblems } from "../pack.ts";

const cand = (id: string, lineage: number, gen: number, effect: Partial<Effect>, kind: LedgerCandidate["kind"] = "new"): LedgerCandidate =>
  ({ id, label: id, lineage, gen, components: [`l${lineage}/g${gen}/${id}/crystallizer-skill`], kind,
    effect: { status: "measured", nights: [true, false], ...effect } as Effect });

const COMBO = cand("combo", 3, 2, { dO: 0.008, lowerO: 0, dK: 0.003, dF: 0.014, ciO: [-0.001, 0.019] }, "combination");
const ledger = (cs: LedgerCandidate[]): Ledger => ({
  version: 1, rule: { category_min: 0.1, category_cells: 6, include_min: 0.6, coverage_min: 0.3 }, candidates: cs,
  components: cs.map((c) => ({ id: c.components[0], candidate: c.id, label: c.label, lineage: c.lineage, gen: c.gen,
    area: "crystallizer-skill", file: "skills/crystallizer/SKILL.md", layer: "night", sections: ["The procedure"], tags: [],
    bundle: [], effect: c.effect, promising: null, adds: [], removes: [], rawAdds: ["Mark a group open when its answer failed again."],
    rawRemoves: [] })),
});

test("stackBase: the strongest measured, unpromoted, gate-clean, shipped partial win; the newest lineage first", () => {
  const others = [
    cand("llm-gate", 3, 2, { dO: 0.02, lowerO: 0.005, dK: 0.02, dF: 0.02, gates: ["LLM calls"] }),
    cand("no-night", 3, 2, { dO: 0.02, lowerO: 0.005, dK: 0.02, dF: 0.02, nights: [false, false] }),
    cand("k-down", 3, 2, { dO: 0.01, lowerO: 0.001, dK: -0.012, dF: 0.03 }),
    cand("promoted", 3, 1, { dO: 0.03, lowerO: 0.01, dK: 0.03, dF: 0.03, promoted: true }),
    cand("regression", 3, 1, { dO: 0.03, lowerO: 0.01, dK: 0.03, dF: 0.03, regressionFailed: true }),
    cand("weaker", 3, 1, { dO: 0.012, lowerO: -0.004, dK: 0.01, dF: 0.014 }),
    cand("older-lineage", 2, 3, { dO: 0.05, lowerO: 0.02, dK: 0.05 }),
    cand("screened", 3, 2, { status: "screened" }),
  ];
  assert.equal(stackBase(ledger([...others, COMBO]))?.id, "combo");
  assert.equal(stackBase(ledger(others.filter((c) => c.id !== "weaker")))?.id, "older-lineage");
  assert.equal(stackBase(ledger([cand("flat", 3, 2, { dO: 0, dK: 0, dF: 0 })])), null);
  assert.equal(stackBase(ledger([])), null);
});

test("the dossier section: the base, how this generation builds on it, its files in full; none without a base", () => {
  const led = ledger([COMBO]);
  const base = { "skills/crystallizer/SKILL.md": "# night\nMark a group open when its answer failed again.\nT302 was here.\n" };
  const d = stackBaseDossier(led, {}, undefined, base).join("\n");
  assert.match(d, /## The base to stack on/);
  assert.match(d, /\*\*combo "combo"\*\*/);
  assert.match(d, /ΔO \+0\.008 \(CI90 -0\.001, \+0\.019\)/);
  assert.match(d, /This generation builds on it/);
  assert.match(d, /Mark a group open when its answer failed again\./);
  assert.ok(!d.includes("T302"), "a first-time task id never reaches the drafter");
  assert.match(d, /\[line withheld\]/);
  assert.match(stackBaseDossier(led, {}).join("\n"), /```diff/);   // without the files: its changed lines
  assert.deepEqual(stackBaseDossier(ledger([cand("flat", 3, 2, { dO: 0 })]), {}), []);
});

test("D51 with a base: two stacks on it are not near-duplicates of each other; the base alone is refused; no base, no change", () => {
  const champion = { "skills/crystallizer/SKILL.md": "# night\nMine the day's logs.\n" };
  const baseText = `${champion["skills/crystallizer/SKILL.md"]}${Array.from({ length: 12 }, (_, i) => `Base step ${i}: count reach per arm.`).join("\n")}\n`;
  const baseFiles = { "skills/crystallizer/SKILL.md": baseText };
  const a = { "skills/crystallizer/SKILL.md": `${baseText}Group failures by generic stage, never by procedure name.\n` };
  const b = { "skills/crystallizer/SKILL.md": `${baseText}Fit the hand checker head-only on cached features.\n` };
  const baseLines = changeSet(baseFiles, champion);
  const prior = [{ id: "combo", label: "combo", lineage: "lineage-3", gen: 2, files: baseFiles, base: champion }] as never;
  // without the base's lines: the second stack reads as a near-duplicate of the first and of the base itself
  assert.ok(noveltyProblems(b, champion, prior, [changeSet(a, champion)]).some((p) => /near-duplicate/.test(p)));
  // with them: what each adds on top is compared
  assert.deepEqual(noveltyProblems(b, champion, prior, [changeSet(a, champion)], { baseLines }), []);
  assert.match(noveltyProblems(baseFiles, champion, prior, [], { baseLines })[0], /only the base's lines/);
  assert.deepEqual(noveltyProblems(a, champion, [], [], {}), noveltyProblems(a, champion, [], [], { baseLines: new Set() }));
});

test("stackBase (Nov 19): a significant win stopped only by the first-time Jev-on gate, with a start library, is the base", () => {
  const hybrid = cand("hybrid", 4, 1, { dO: 0.123, lowerO: 0.112, dK: 0.007, dF: 0.24, nights: [false, false],
    gates: ["first-time L2-on success"] });
  const led = ledger([COMBO, hybrid]);
  led.components.push({ ...led.components[1], id: "l4/g1/hybrid/start-library", file: "start-library.json" });
  assert.equal(stackBase(led)?.id, "hybrid");
  // without the start library and without a shipped night: not a new library, not a base
  assert.equal(stackBase(ledger([COMBO, hybrid]))?.id, "combo");
  // not significant, or another gate too: not a base
  const weak = cand("weak", 4, 1, { dO: 0.01, lowerO: -0.002, dK: 0.0, dF: 0.02, gates: ["first-time L2-on success"] });
  const kgate = cand("k", 4, 1, { dO: 0.11, lowerO: 0.1, dK: 0.0, dF: 0.2, gates: ["K non-inferiority", "first-time L2-on success"] });
  assert.equal(stackBase(ledger([COMBO, weak, kgate]))?.id, "combo");
  const d = stackBaseDossier(led, {}, undefined, { "start-library.json": '{"start":"hybrid-rs"}', "skills/crystallizer/SKILL.md": "x" }).join("\n");
  assert.match(d, /\*\*hybrid "hybrid"\*\*/);
  assert.match(d, /only the first-time L2-on success gate stopped it/);
  assert.match(d, /\{"start":"hybrid-rs"\}/);
});

test("lab diagnoses (Nov 19): shown with ids, seeds and Veil words withheld; none without the file", async () => {
  const { diagnosisDossier } = await import("../components.ts");
  assert.deepEqual(diagnosisDossier(null), []);
  assert.deepEqual(diagnosisDossier("<!-- header only -->\n"), []);
  const d = diagnosisDossier("<!-- how to write -->\n### A mechanism\nThe stand-in is planted from a widened look.\nT430 was here.\nseed 960040\n").join("\n");
  assert.match(d, /## Lab diagnoses/);
  assert.match(d, /The stand-in is planted from a widened look\./);
  assert.ok(!d.includes("T430") && !d.includes("960040") && !d.includes("how to write"));
  assert.match(d, /2 line\(s\) withheld/);
});
