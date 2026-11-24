// node --test pack/test/basein.test.ts  (D122 item 8.5, exam key ledger_base_in_champion; worker era2-l11-gate): a ledger
// base whose changes the champion already has (all its changed lines, or declared combined by a champion ancestor) is
// never the base to stack on, with a truthful note. The real case (lineage 10's champion and lineage 4's base) is in
// scratch/era2-l11-gate/basecheck.out.
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Ledger } from "../components.ts";
import { stackBase } from "../components.ts";
import { championContainedBases, type PriorCandidate } from "../pack.ts";

type Files = Record<string, string>;
const SK = "skills/realtime/SKILL.md";
const CR = "skills/crystallizer/SKILL.md";
const seed: Files = { [SK]: "# realtime\nsay what you see\n", [CR]: "# night\nrehearse\n" };
const eff = (dO: number) => ({ status: "measured", promoted: false, dO, dK: 0.01, dF: 0.01, lowerO: 0.001, gates: [], nights: [true, true] });
const cand = (id: string, lineage: number, dO: number) => ({ id, label: `idea-${id}`, lineage, gen: 1, kind: "new", effect: eff(dO) });
function ledger(): Ledger {
  return {
    version: 1, rule: {}, candidates: [cand("g1-aaaa", 6, 0.12), cand("g1-bbbb", 5, 0.05)],
    components: [
      { id: "l6/g1/idea-a/realtime-skill", candidate: "g1-aaaa", file: SK }, { id: "l6/g1/idea-a/crystallizer-skill", candidate: "g1-aaaa", file: CR },
      { id: "l5/g1/idea-b/realtime-skill", candidate: "g1-bbbb", file: SK },
    ],
  } as unknown as Ledger;
}
const A: PriorCandidate = { id: "g1-aaaa", label: "idea-g1-aaaa", lineage: "lineage-6", gen: 1, base: seed,
  files: { [SK]: `${seed[SK]}note the floor\n`, [CR]: `${seed[CR]}release the routine's own branch first\n` } };
const B: PriorCandidate = { id: "g1-bbbb", label: "idea-g1-bbbb", lineage: "lineage-5", gen: 1, base: seed,
  files: { [SK]: `${seed[SK]}count the reaches\n` } };

test("no key path: the strongest win is the base (today)", () => {
  assert.equal(stackBase(ledger())?.id, "g1-aaaa");
});

test("all of a base's changed lines in the champion: skipped with a note; the next base is checked the same way", () => {
  const champion = { [SK]: `${seed[SK]}note the floor\n`, [CR]: `${seed[CR]}release the routine's own branch first\n` };
  const cc = championContainedBases(ledger(), [A, B], champion);
  assert.deepEqual([...cc.skip], ["g1-aaaa"]);
  assert.match(cc.notes[0], /^g1-aaaa "idea-g1-aaaa" \(lineage 6, gen 1: ΔO \+0\.120\) is already in the current champion: all 2 of its changed lines/);
  assert.doesNotMatch(cc.notes.join(" "), /not in the champion/);
  assert.equal(stackBase(ledger(), cc.skip)?.id, "g1-bbbb");
});

test("a champion ancestor that declared it combined the base: skipped even where the text was rewritten", () => {
  const anc: PriorCandidate = { id: "g1-cccc", label: "base-combo", lineage: "lineage-9", gen: 1, base: seed, combines: ["g1-aaaa"],
    files: { [SK]: `${seed[SK]}note the floor\n`, [CR]: `${seed[CR]}free a routine's branch before the others\n` } };
  const champion = { ...anc.files };
  const cc = championContainedBases(ledger(), [A, B, anc], champion);
  assert.deepEqual([...cc.skip], ["g1-aaaa"]);
  assert.match(cc.notes[0], /the champion's own ancestor g1-cccc combined it/);
  // by component ids too (every component of the base declared)
  const anc2 = { ...anc, combines: ["l6/g1/idea-a/realtime-skill", "l6/g1/idea-a/crystallizer-skill"] };
  assert.deepEqual([...championContainedBases(ledger(), [A, B, anc2], champion).skip], ["g1-aaaa"]);
  // one component only: still a base
  const anc3 = { ...anc, combines: ["l6/g1/idea-a/realtime-skill"] };
  assert.deepEqual([...championContainedBases(ledger(), [A, B, anc3], champion).skip], []);
});

test("partly in the champion (a line missing, or a removed line still there): still the base", () => {
  assert.deepEqual([...championContainedBases(ledger(), [A, B], { [SK]: `${seed[SK]}note the floor\n`, [CR]: seed[CR] }).skip], []);
  const R: PriorCandidate = { ...A, files: { [SK]: "# realtime\nnote the floor\n", [CR]: A.files[CR] } };   // removes "say what you see"
  const champ = { [SK]: `${seed[SK]}note the floor\n`, [CR]: A.files[CR] };
  assert.deepEqual([...championContainedBases(ledger(), [R, B], champ).skip], []);
});
