// node --test pack/test/startlib-d104.test.ts  (D104: no start-library requirement when the lineage's library already
// descends from it; a choice of such an ancestor is refused at lint; the dossier says choosing one is a reset; a base the
// seed library already contains is not offered as the base. Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { cpSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { containedBases, libraryAncestry, lintCandidate, REPO, requiredStartLibrary, seedDescendsFrom, seedDesigns, seedLibraryDir,
  START_LIBRARY, startLibraryAncestorProblems, startLibraryDossier, veilHits } from "../pack.ts";
import { type Ledger, stackBase, stackBaseDossier, stackBaseLines } from "../components.ts";
import { examOrNull, examSkip, readExam } from "./withheld.ts";

const FIX = join(REPO, "pack", "test", "fixtures", "d104");
const ROOT = mkdtempSync(join(tmpdir(), "jh-d104-"));
after(() => rmSync(ROOT, { recursive: true, force: true }));
// the fixtures name /data/jane-hegemon/...: a copy with that prefix rewritten to ROOT (read-only originals stay put)
function rewrite(dir: string): void {
  for (const e of readdirSync(dir)) {
    const p = join(dir, e);
    if (statSync(p).isDirectory()) rewrite(p);
    else if (e.endsWith(".json")) writeFileSync(p, readFileSync(p, "utf8").replaceAll("/data/jane-hegemon", ROOT));
  }
}
cpSync(join(FIX, "libs"), join(ROOT, "libs"), { recursive: true });
cpSync(join(FIX, "run-dirs"), join(ROOT, "runs"), { recursive: true });   // "runs/" is git-ignored: kept as run-dirs/
rewrite(ROOT);

const exam = (n: number) => readExam(n);
// lineage 8's exam: hybrid-rs-2 required at gen 1 (the key that reset lineage 8's generation 1)
const key = examOrNull(8)?.start_library;
const ready = () => null;   // the package check (stage/startlib.py resolve) is not under test here
const champion = { "settings.json": "{}\n" };

test("D104: lineage 8's seed 21ad94f6 descends from hybrid-rs-2 (f881c6c4) through lineage 7's promoted round", { skip: examSkip(8) }, () => {
  const a = libraryAncestry(join(ROOT, "runs", "lineage-8", "seed-library"));
  assert.deepEqual(a.shas.map((s) => s.slice(0, 8)), ["21ad94f6", "f881c6c4"]);
  assert.match(a.chain[1], /lineage-7 round g1-338a32324d4277b0 start library/);
  // lineage 9's seed (written before D104, touch-grafted onto lineage 8's) is read the same way
  const b = libraryAncestry(join(ROOT, "runs", "lineage-9", "seed-library"));
  assert.deepEqual(b.shas.map((s) => s.slice(0, 8)), ["4e311201", "21ad94f6", "f881c6c4"]);
  assert.deepEqual(Object.keys(seedDescendsFrom(key, join(ROOT, "runs", "lineage-9", "seed-library"))), ["hybrid-rs-2"]);
  assert.deepEqual(seedDesigns(key, join(ROOT, "runs", "lineage-9", "seed-library")), { "hybrid-rs": "hybrid-rs-2" });
});

test("D104 (a): lineage 8's real case: no requirement, and the log says why", { skip: examSkip(8) }, () => {
  const r = requiredStartLibrary(exam(8), 1, champion, join(ROOT, "runs", "lineage-8"), ready);
  assert.equal(r.draft, null);
  assert.match(r.why, /seed library already descends from hybrid-rs-2 \(21ad94f6 .*<- f881c6c4 .*\): choosing it would discard/);
});

test("D104 (a): lineage 5's real case (seed = raw hybrid-rs v1, choice v2): still required", { skip: examSkip(8) }, () => {
  const r = requiredStartLibrary(exam(8), 1, champion, join(ROOT, "runs", "lineage-5"), ready);
  assert.equal(r.draft?.label, "hybrid-start-library-2");
  assert.equal(r.draft?.files[START_LIBRARY], '{"start":"hybrid-rs-2"}\n');
  // no seed library on disk (lineages 1-3, the offline smoke): exactly as before
  const none = requiredStartLibrary(exam(8), 1, champion, join(ROOT, "runs", "nowhere"), ready);
  assert.equal(none.draft?.label, "hybrid-start-library-2");
});

test("D104 (b): choosing an ancestor is refused at lint, in plain words; a non-ancestor choice stays allowed", { skip: examSkip(8) }, () => {
  const desc = seedDescendsFrom(key, join(ROOT, "runs", "lineage-9", "seed-library"));
  const bad = startLibraryAncestorProblems('{"start": "hybrid-rs-2"}', desc);
  assert.equal(bad.length, 1);
  assert.match(bad[0], /already descends from "hybrid-rs-2".*throwing that learning away.*Leave start-library\.json out/);
  assert.deepEqual(startLibraryAncestorProblems('{"start": "hybrid-rs"}', desc), []);
  const opts = { startLibrary: key, rustNight: true, startLibraryDescends: desc };
  assert.ok(lintCandidate({ [START_LIBRARY]: '{"start": "hybrid-rs-2"}' }, opts).some((p) => /already descends/.test(p)));
  assert.ok(!lintCandidate({ [START_LIBRARY]: '{"start": "hybrid-rs"}' }, opts).some((p) => /already descends/.test(p)));
  // without the descent (lineage 5's seed), hybrid-rs-2 is the required, allowed choice
  const l5 = seedDescendsFrom(key, join(ROOT, "runs", "lineage-5", "seed-library"));
  assert.deepEqual(startLibraryAncestorProblems('{"start": "hybrid-rs-2"}', l5), []);
});

test("D104 (c): the dossier says a start library is a reset when nothing is required; the retry line is softened", { skip: examSkip(8, 9) }, () => {
  const desc = seedDescendsFrom(key, join(ROOT, "runs", "lineage-9", "seed-library"));
  const text = startLibraryDossier(exam(9), champion, null, 3, 0, desc).join("\n");
  assert.match(text, /## Choosing a start library is a reset, not an add-on \(D104\)/);
  assert.match(text, /INSTEAD of the current library/);
  assert.match(text, /already descends from `hybrid-rs-2` \(4e311201 <- 21ad94f6 <- f881c6c4\), so that choice is refused/);
  assert.deepEqual(veilHits("jane/x.md", text), []);   // the drafter's words never carry the Veil's
  assert.deepEqual(veilHits("jane/x.md", startLibraryAncestorProblems('{"start": "hybrid-rs-2"}', desc).join("\n")), []);
  assert.doesNotMatch(text, /rides on it/);
  // with a required candidate (lineage 5): its slot, and the retry line says only a retry may ride on it
  const r = requiredStartLibrary(exam(8), 1, champion, join(ROOT, "runs", "lineage-5"), ready);
  const req = startLibraryDossier(exam(8), champion, r.draft, 3, 1).join("\n");
  assert.match(req, /One slot of this generation is already taken/);
  assert.match(req, /Only a retried untested component may ride on it/);
  assert.match(req, /Every other candidate leaves `start-library\.json` out/);
  // the champion starts from one: unchanged (D78)
  assert.match(startLibraryDossier(exam(9), { [START_LIBRARY]: '{"start": "hybrid-rs"}' }, null, 3).join("\n"), /The champion starts from the hybrid-rs/);
});

// a ledger whose strongest win is lineage 4's hybrid start library (ΔF +0.240 against a pre-hybrid champion) and a plain
// D75 partial win behind it
const eff = (o: Record<string, unknown>) => ({ status: "measured", promoted: false, nights: [true], champion: "g0-jane-harness-seed", ...o });
const LED = {
  version: 1, rule: { category_min: 0.1, category_cells: 6, include_min: 0.6, coverage_min: 0.3 },
  candidates: [
    { id: "g1-hybrid", label: "hybrid-start-library", lineage: 4, gen: 1, components: ["l4/g1/hybrid/start-library"], kind: "new",
      effect: eff({ dO: 0.123, ciO: [0.109, 0.137], lowerO: 0.112, dK: 0.007, dF: 0.24, nights: [false, false], gates: ["first-time L2-on success"] }) },
    { id: "g2-other", label: "a partial win", lineage: 3, gen: 2, components: ["l3/g2/other/realtime"], kind: "new",
      effect: eff({ dO: 0.01, lowerO: -0.002, dK: 0.01, dF: 0.0 }) },
  ],
  components: [
    { id: "l4/g1/hybrid/start-library", candidate: "g1-hybrid", label: "hybrid-start-library", lineage: 4, gen: 1, area: "start-library",
      file: START_LIBRARY, layer: "other", sections: [], tags: [], bundle: [], effect: {}, promising: null, adds: [], removes: [], rawAdds: [], rawRemoves: [] },
    { id: "l3/g2/other/realtime", candidate: "g2-other", label: "a partial win", lineage: 3, gen: 2, area: "realtime",
      file: "skills/realtime/SKILL.md", layer: "day", sections: [], tags: [], bundle: [], effect: {}, promising: null,
      adds: ["skills/realtime/SKILL.md:+look twice."], removes: [], rawAdds: ["Look twice."], rawRemoves: [] },
  ],
} as unknown as Ledger;
const PRIOR = [
  { id: "g1-hybrid", label: "hybrid-start-library", lineage: "lineage-4", gen: 1, files: { [START_LIBRARY]: '{"start": "hybrid-rs"}\n' }, base: {} },
  { id: "g2-other", label: "a partial win", lineage: "lineage-3", gen: 2, files: { "skills/realtime/SKILL.md": "Look twice.\n" }, base: {} },
];

test("D104 (c): a start-library base the seed already contains is no base; the dossier says what it was measured against", { skip: examSkip(8) }, () => {
  assert.equal(stackBase(LED)?.id, "g1-hybrid");   // before D104
  const runs = join(ROOT, "runs");
  const c = containedBases(LED, PRIOR, key, join(runs, "lineage-9", "seed-library"), runs);
  assert.deepEqual([...c.skip], ["g1-hybrid"]);
  assert.equal(c.notes.length, 1);
  assert.match(c.notes[0], /ΔF \+0\.240\) only chose the start library `hybrid-rs`/);
  assert.match(c.notes[0], /measured against lineage 4's champion g0-jane-harness-seed, whose library did not contain the hybrid-rs design \(a pre-hybrid-rs champion\)/);
  assert.match(c.notes[0], /current seed library already contains the hybrid-rs design \(it descends from `hybrid-rs-2`\)/);
  assert.equal(stackBase(LED, c.skip)?.id, "g2-other");
  const text = stackBaseDossier(LED, {}, undefined, undefined, c).join("\n");
  assert.match(text, /## Earlier bases this lineage already contains \(D104\)/);
  assert.match(text, /\*\*g2-other "a partial win"\*\*/);
  assert.deepEqual([...stackBaseLines(LED, PRIOR, {}, c.skip)], ["skills/realtime/SKILL.md:+look twice."]);
  // lineage 5's seed (raw v1) contains the design too: the v1 hybrid is no base there either; no seed: as before
  assert.deepEqual([...containedBases(LED, PRIOR, key, join(runs, "lineage-5", "seed-library"), runs).skip], ["g1-hybrid"]);
  assert.deepEqual([...containedBases(LED, PRIOR, key, null, runs).skip], []);
  assert.equal(seedLibraryDir(join(runs, "lineage-9"), {}), join(runs, "lineage-9", "seed-library"));
  assert.equal(seedLibraryDir(join(runs, "nowhere"), {}), null);
});
