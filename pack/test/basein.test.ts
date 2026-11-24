// node --test pack/test/basein.test.ts  (D122 item 8.5, exam key ledger_base_in_champion; worker era2-l11-gate): a ledger
// base whose changes the champion already has (all its changed lines, or declared combined by a champion ancestor) is
// never the base to stack on, with a truthful note. The real case (lineage 10's champion and lineage 4's base) is in
// scratch/era2-l11-gate/basecheck.out.
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Ledger } from "../components.ts";
import { stackBase } from "../components.ts";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { championChainIds, championContainedBases, type PriorCandidate } from "../pack.ts";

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
  const chain = new Set(["lineage-9/g1-cccc"]);   // era2-l11-gate-fix: g1-cccc was PROMOTED in the champion's chain
  const cc = championContainedBases(ledger(), [A, B, anc], champion, new Set(), chain);
  assert.deepEqual([...cc.skip], ["g1-aaaa"]);
  assert.match(cc.notes[0], /the champion's own ancestor g1-cccc combined it/);
  // by component ids too (every component of the base declared)
  const anc2 = { ...anc, combines: ["l6/g1/idea-a/realtime-skill", "l6/g1/idea-a/crystallizer-skill"] };
  assert.deepEqual([...championContainedBases(ledger(), [A, B, anc2], champion, new Set(), chain).skip], ["g1-aaaa"]);
  // one component only: still a base
  const anc3 = { ...anc, combines: ["l6/g1/idea-a/realtime-skill"] };
  assert.deepEqual([...championContainedBases(ledger(), [A, B, anc3], champion, new Set(), chain).skip], []);
  // the same candidate NOT in the promotion chain (content alone): no ancestor, its declaration counts for nothing
  assert.deepEqual([...championContainedBases(ledger(), [A, B, anc], champion).skip], []);
});

test("partly in the champion (a line missing, or a removed line still there): still the base", () => {
  assert.deepEqual([...championContainedBases(ledger(), [A, B], { [SK]: `${seed[SK]}note the floor\n`, [CR]: seed[CR] }).skip], []);
  const R: PriorCandidate = { ...A, files: { [SK]: "# realtime\nnote the floor\n", [CR]: A.files[CR] } };   // removes "say what you see"
  const champ = { [SK]: `${seed[SK]}note the floor\n`, [CR]: A.files[CR] };
  assert.deepEqual([...championContainedBases(ledger(), [R, B], champ).skip], []);
});

// era2-l11-gate-review item 10 (scratch/era2-l11-gate-review/basein-fp.test.ts), turned green by era2-l11-gate-fix: a
// never-promoted candidate whose single changed line happens to be in the champion is NOT a champion ancestor, so its own
// (unverified) `combines` declaration does not hide the strongest ledger base.
test("review item 10: a rejected candidate that shares a line with the champion is no ancestor; the strongest base stays", () => {
  const led = { version: 1, rule: {}, candidates: [cand("g1-aaaa", 6, 0.12), cand("g1-bbbb", 5, 0.05)],
    components: [{ id: "l6/g1/idea-a/crystallizer-skill", candidate: "g1-aaaa", file: CR }, { id: "l5/g1/idea-b/realtime-skill", candidate: "g1-bbbb", file: SK }] } as unknown as Ledger;
  const A2: PriorCandidate = { id: "g1-aaaa", label: "idea-g1-aaaa", lineage: "lineage-6", gen: 1, base: seed,
    files: { ...seed, [CR]: `${seed[CR]}release the routine's own branch first\n` } };
  const B2: PriorCandidate = { id: "g1-bbbb", label: "idea-g1-bbbb", lineage: "lineage-5", gen: 1, base: seed, files: { ...seed, [SK]: `${seed[SK]}count the reaches\n` } };
  const D: PriorCandidate = { id: "g2-dddd", label: "floor-note-plus-a", lineage: "lineage-9", gen: 2, base: seed, combines: ["g1-aaaa"],
    verdict: "not promoted", files: { ...seed, [SK]: `${seed[SK]}note the floor\n` } };
  const champion: Files = { ...seed, [SK]: `${seed[SK]}note the floor\nkeep the hand low\n` };
  const cc = championContainedBases(led, [A2, B2, D], champion, new Set(), new Set(["lineage-9/g1-eeee"]));
  assert.deepEqual([...cc.skip], []);
  assert.equal(stackBase(led, cc.skip)?.id, "g1-aaaa");
  assert.equal(cc.notes.length, 0);
});

test("championChainIds: this lineage's promotions and the seed's recorded chain (from_lineage, the champion it names), each lineage once", () => {
  const root = mkdtempSync(join(tmpdir(), "jh-chain-"));
  try {
    const put = (lin: string, state: unknown, seedLib?: unknown) => {
      mkdirSync(join(root, lin), { recursive: true });
      writeFileSync(join(root, lin, "state.json"), JSON.stringify(state));
      if (seedLib) writeFileSync(join(root, lin, "seed-library.json"), JSON.stringify(seedLib));
    };
    put("lineage-11", { promotions: [{ gen: 2, id: "g2-1111111111111111" }] },
      { from_lineage: 10, label: "lineage 10 champion g3-aaaaaaaaaaaaaaaa \"x\" + its night-0 library" });
    put("lineage-10", { promotions: [{ gen: 1, id: "g1-bbbbbbbbbbbbbbbb" }, { gen: 3, id: "g3-aaaaaaaaaaaaaaaa" }] },
      { from_lineage: 9, label: "lineage 9 champion g1-1e6933dc7fcfa331 ..." });
    put("lineage-9", { promotions: [{ gen: 1, id: "g1-1e6933dc7fcfa331" }] }, { from_lineage: 10, label: "a loop back" });
    put("lineage-8", { promotions: [{ gen: 1, id: "g1-8888888888888888" }] });
    const ids = championChainIds(join(root, "lineage-11"));
    assert.deepEqual([...ids].sort(), ["lineage-10/g1-bbbbbbbbbbbbbbbb", "lineage-10/g3-aaaaaaaaaaaaaaaa", "lineage-11/g2-1111111111111111",
      "lineage-9/g1-1e6933dc7fcfa331"].sort());
    assert.deepEqual([...championChainIds(null)], []);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
