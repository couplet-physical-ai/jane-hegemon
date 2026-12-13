// node --test pack/test/carry-d104.test.ts  (D104 addendum: the operator's carry file puts lineage 8's untested
// generation-1 ideas into lineage 9's generation 1, rebuilt on lineage 9's seed without their start library; Node >= 22.18)
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { type CarryOutcome, carryDossier, lintCandidate, operatorCarries, operatorCarryFile, REPO, START_LIBRARY,
  stripStartLibrarySentences, veilHits } from "../pack.ts";
import { examOrNull, examSkip } from "./withheld.ts";

type Files = Record<string, string>;
const FIX = join(REPO, "pack", "test", "fixtures", "d104-carry");
const SRC = { planner: join(FIX, "l8-gen1", "g1-24e52c9ffeb41b3c"), combo: join(FIX, "l8-gen1", "g1-b91946183cbce709") };
const BASE = join(FIX, "l8-champion");
const SK = "skills/crystallizer/SKILL.md", RT = "skills/realtime/SKILL.md";
const WHY = "lineage 8 generation 1 measured it on a reset start library, so it was never tested";
function tree(dir: string, root = dir): Files {
  const out: Files = {};
  for (const e of readdirSync(dir)) {
    const p = join(dir, e);
    if (statSync(p).isDirectory()) Object.assign(out, tree(p, root));
    else if (e !== "candidate.json") out[p.slice(root.length + 1)] = readFileSync(p, "utf8");
  }
  return out;
}
const L9 = tree(join(FIX, "l9-seed-harness"));
const exam9 = examOrNull(9);
const T = mkdtempSync(join(tmpdir(), "jh-carry-d104-"));
after(() => rmSync(T, { recursive: true, force: true }));
const RUN = join(T, "runs", "lineage-9");
mkdirSync(RUN, { recursive: true });
const FILE = { path: "x", gen: 1, why: WHY, decision: "D104", carry: [
  { from: SRC.planner, base: BASE, drop: [START_LIBRARY] }, { from: SRC.combo, base: BASE, drop: [START_LIBRARY] }] };
const carried = (slots = 2, file: typeof FILE | null = FILE, generation = 1): CarryOutcome => {
  const out: CarryOutcome = { drafts: [], conflicts: [], skipped: [] };
  operatorCarries(generation, L9, RUN, slots, out, { file, log: false, fields: true });
  return out;
};
const changed = (f: Files) => Object.keys(f).filter((p) => f[p] !== L9[p]).sort();

test("D104 addendum: lineage 9's seed harness equals lineage 8's champion in every file (the rebase is exact)", () => {
  assert.deepEqual(L9, tree(BASE));
});

test("D104 addendum: both carries rebuilt on lineage 9's seed: no start-library.json, exactly the source's skill changes", () => {
  const out = carried();
  assert.deepEqual(out.skipped, []);
  assert.deepEqual(out.drafts.map((d) => d.label), ["carried-planner-searched-geometry-for-never-worked-groups",
    "carried-combo-name-the-item-day-and-night-cross-procedure-checks"]);
  const [p, c] = out.drafts;
  for (const d of out.drafts) assert.ok(!(START_LIBRARY in d.files), d.label);
  assert.deepEqual(changed(p.files), [SK]);
  assert.deepEqual(changed(c.files), [SK, RT].sort());
  const src = (k: keyof typeof SRC) => tree(SRC[k]);
  assert.equal(p.files[SK], src("planner")[SK]);
  assert.equal(c.files[SK], src("combo")[SK]);
  assert.equal(c.files[RT], src("combo")[RT]);
  // the rationale: the operator's plain prefix, then the source's mechanism without its start-library sentences
  for (const d of out.drafts) {
    assert.ok(d.rationale.startsWith(`Carried by the operator (D104): ${WHY} (operator carry of ${d.round}).`), d.rationale.slice(0, 200));
    assert.match(d.rationale, /without start-library\.json: its day, nights and dev start from the current library/);
    const body = d.rationale.split("\n\n").slice(1).join("\n\n");
    assert.doesNotMatch(body, /start[- ]library|hybrid|the base\b/i);
    assert.ok(body.length > 1500, `${d.label}: the mechanism text is kept (${body.length} chars)`);
  }
  assert.match(p.rationale, /For each never-worked group, the night asks the routine's own planner/);
  assert.match(c.rationale, /The day rule fixes the L2-on answer/);
  // the combination keeps its declaration without the start-library component
  assert.deepEqual(c.fields, { combines: ["l5/g1/combo-name-the-item-and-floor-notes/realtime-skill",
    "l5/g1/combo-name-the-item-and-floor-notes/crystallizer-skill", "l4/g2/generic-half-recoveries-checked-across-procedures/crystallizer-skill"] });
  assert.equal(p.fields, undefined);
});

test("D104 addendum: both pass lineage 9's candidate lint (files, Veil, JSON, start library)", { skip: examSkip(9) }, () => {
  for (const d of carried().drafts) {
    const files = Object.fromEntries(changed(d.files).map((k) => [k, d.files[k]]));
    assert.deepEqual(lintCandidate(files, { startLibrary: exam9.start_library, rustNight: true, champion: L9, vla: exam9.vla, vlm: exam9.vlm }), [], d.label);
  }
});

test("D104 addendum: the dossier: two slots taken, the drafter drafts one, what the two are; no Veil word", () => {
  const out = carried();
  const text = carryDossier(out, 3, 2).join("\n");
  assert.match(text, /## One slot of this generation is already taken: carried-planner-searched-geometry-for-never-worked-groups \(operator carry\)/);
  assert.match(text, /## One slot of this generation is already taken: carried-combo-name-the-item-day-and-night-cross-procedure-checks \(operator carry\)/);
  assert.equal((text.match(/Draft the other 1 slot, a different mechanism from the 2 carried ones; do not resubmit them/g) ?? []).length, 1);
  assert.match(text, /never tested: that generation started every candidate from a reset start library/);
  assert.match(text, /What it does: /);
  assert.deepEqual(veilHits("jane/x.md", text), []);
  assert.ok(!/\bT\d{3,4}\b|(?<![\w.])9\d{5}(?!\w)/.test(text));
});

test("D104 addendum: other generations, carried before, one slot, a missing source, no file", { skip: examSkip(9) }, () => {
  assert.equal(carried(2, FILE, 2).drafts.length, 0);
  assert.equal(carried(2, null).drafts.length, 0);
  const one = carried(1);
  assert.equal(one.drafts.length, 1);
  assert.match(one.skipped[0].why, /no slot left/);
  const gone = carried(2, { ...FILE, carry: [{ from: join(T, "nope"), base: BASE, drop: [] }] });
  assert.match(gone.skipped[0].why, /does not exist/);
  // a later generation of the run whose earlier generation carried it: not again
  const c = carried().drafts[0];
  mkdirSync(join(RUN, "gens", "gen-1", "cands", "g1-x"), { recursive: true });
  writeFileSync(join(RUN, "gens", "gen-1", "cands", "g1-x", "candidate.json"), JSON.stringify({ rationale: c.rationale }));
  assert.match(carried(2, { ...FILE, gen: 2 }, 2).skipped[0].why, /carried it already/);
  rmSync(join(RUN, "gens"), { recursive: true, force: true });
  // the file itself: runs/lineage-9 -> <driver>/carry-candidates-lineage-9.json
  const drv = join(T, "driver");
  mkdirSync(drv, { recursive: true });
  writeFileSync(join(drv, "carry-candidates-lineage-9.json"), JSON.stringify({ gen: 1, why: `${WHY}.`, carry: [
    { from: SRC.planner, base: BASE, drop: [START_LIBRARY] }, { from: "relative/path", base: BASE }] }));
  const f = operatorCarryFile(RUN, { JH_DRIVER_DIR: drv });
  assert.equal(f?.gen, 1);
  assert.equal(f?.why, WHY);
  assert.equal(f?.decision, "D104");
  assert.deepEqual(f?.carry.map((e) => e.from), [SRC.planner]);
  assert.equal(operatorCarryFile(join(T, "runs", "lineage-8"), { JH_DRIVER_DIR: drv }), null);
});

test("D104 addendum: the start-library sentences go, the mechanism stays", () => {
  const t = "Layer: night, carried on the base. Base: g1-x hybrid-start-library (ΔF +0.240). It is carried as start-library " +
    "hybrid-rs-2. On top it adds one new mechanism.\n\nComponents:\n- **l5/g1/hybrid-start-library-2/start-library** here.\n- **l4/g2/x** kept.";
  assert.equal(stripStartLibrarySentences(t), "On top it adds one new mechanism.\n\nComponents:\n- **l4/g2/x** kept.");
});

// the pack object as the core runs it (a subprocess: the pack reads JH_EXAM at import): lineage 9's real exam, the
// operator file in JH_DRIVER_DIR, generation 1
test("D104 addendum pack object: requiredDrafts puts both carries first, each lint-exempt once; the dossier says so", { skip: examSkip(9) }, () => {
  const drv = join(T, "driver-pack");
  mkdirSync(drv, { recursive: true });
  writeFileSync(join(drv, "carry-candidates-lineage-9.json"), JSON.stringify({ gen: 1, why: WHY,
    carry: FILE.carry.map((e) => ({ ...e })) }));
  writeFileSync(join(T, "champion.json"), JSON.stringify(L9));
  const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "carry-pack.ts"), RUN, join(T, "champion.json"), "1"], {
    env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(REPO, "pack", "exams", "lineage-9.json"), JH_RUNS: join(T, "runs"),
      JH_DRIVER_DIR: drv, JH_FAKE: "", JH_CANDIDATES: "3", JH_TIMING_EVENTS: "", JH_BASE_LIBRARY: "" },
    timeout: 300_000, encoding: "utf8",
  });
  const r = JSON.parse(out.trim().split("\n").pop()!);
  assert.deepEqual(r.required.map((d: { label: string }) => d.label), ["carried-planner-searched-geometry-for-never-worked-groups",
    "carried-combo-name-the-item-day-and-night-cross-procedure-checks"]);
  assert.deepEqual(r.required.map((d: { changed: string[] }) => d.changed), [[SK], [RT, SK].sort()]);
  assert.deepEqual(r.lintRequired, [[], []]);
  assert.match(r.dossier, /Draft the other 1 slot, a different mechanism from the 2 carried ones/);
});
