// node --test pack/test/nullcand.test.ts  (D120 addendum / D122, exam key `null_candidate`; worker era2-l11-gate): the
// null candidate is a required draft with no change, first in every generation from from_gen, exempt from the lint once,
// Veil-clean, its slot counted; the component ledger marks it "null candidate" (no component, never credited).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { candidateId } from "../../../hegemon/core/drafter.ts";
import { candidateEffect, effectCells } from "../components.ts";
import { HARNESS_FILES, NULL_FILE, NULL_LABEL, NULL_RATIONALE, nullCandidateFrom, nullDossier, nullFiles, nullIdAt, REPO, veilHits } from "../pack.ts";

type Files = Record<string, string>;
const BASE: Files = Object.fromEntries(HARNESS_FILES.map((f) => [f, readFileSync(join(REPO, "pack", "test", "fixtures", "jane-l7-seed", f), "utf8")]));

test("exam key: absent = no null (today); from_gen default 1; malformed throws", () => {
  assert.equal(nullCandidateFrom({}), null);
  assert.equal(nullCandidateFrom({ null_candidate: {} }), 1);
  assert.equal(nullCandidateFrom({ null_candidate: { from_gen: 2 } }), 2);
  assert.throws(() => nullCandidateFrom({ null_candidate: { from_gen: 0 } }), /integer >= 1/);
  assert.throws(() => nullCandidateFrom({ null_candidate: true }), /must be an object/);
});

test("the null's words reach the drafter: Veil-clean, and truthful (no carried-idea template)", () => {
  for (const t of [NULL_LABEL, NULL_RATIONALE, ...nullDossier(4)]) assert.deepEqual(veilHits("pack/dossier", t), [], t);
  assert.doesNotMatch(NULL_RATIONALE, /never tested|earlier generation|reset/);
  assert.match(NULL_RATIONALE, /never promoted and credits no idea/);
});

function packRun(exam: Record<string, unknown>, generation: number): Record<string, any> {
  const t = mkdtempSync(join(tmpdir(), "jh-null-pack-"));
  try {
    mkdirSync(join(t, "exams"));
    mkdirSync(join(t, "libs"));
    writeFileSync(join(t, "exams", "lineage-11.json"), JSON.stringify(exam));
    writeFileSync(join(t, "champion.json"), JSON.stringify(BASE));
    const run = join(t, "runs", "lineage-11");
    mkdirSync(join(run, "gens", `gen-${generation}`), { recursive: true });
    const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "null-pack.ts"), run, join(t, "champion.json"), String(generation)], {
      env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(t, "exams", "lineage-11.json"), JH_LIBS: join(t, "libs"), JH_RUNS: join(t, "runs"),
        JH_FAKE: "", JH_CANDIDATES: "4", JH_TIMING_EVENTS: "" },
      timeout: 120_000, encoding: "utf8",
    });
    return JSON.parse(out.trim().split("\n").pop()!);
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
}
const L10 = examOrNull(10);

test("pack object: the null is the first required draft, settings.json + one line break, exempt once; the dossier says so; absent key: none", { skip: examSkip(10) }, () => {
  const r = packRun({ ...L10, null_candidate: { from_gen: 1 } }, 1);
  assert.equal(r.required[0].label, NULL_LABEL);
  assert.deepEqual(r.required[0].changed, [NULL_FILE]);
  assert.deepEqual(r.lintRequired[0], []);
  assert.match(r.dossier, /## One slot of this generation is the null candidate \(D120, D122\)/);
  assert.ok(Array.isArray(r.lintAgain) && r.lintAgain.length > 0, `the null's change a second time is linted: ${JSON.stringify(r.lintAgain)}`);
  const none = packRun(L10, 1);
  assert.ok(!none.required.some((d: { label: string }) => d.label === NULL_LABEL));
  assert.doesNotMatch(none.dossier, /null candidate/);
  const later = packRun({ ...L10, null_candidate: { from_gen: 2 } }, 1);
  assert.ok(!later.required.some((d: { label: string }) => d.label === NULL_LABEL));
});

test("the null's files: the champion's settings.json plus one line break, the same JSON; its id per generation; read back from required.json", () => {
  const f = nullFiles(BASE);
  assert.deepEqual(Object.keys(f), [NULL_FILE]);
  assert.equal(f[NULL_FILE], `${BASE[NULL_FILE]}\n`);
  assert.deepEqual(JSON.parse(f[NULL_FILE]), JSON.parse(BASE[NULL_FILE]));
  assert.throws(() => nullFiles({ ...BASE, [NULL_FILE]: "not json" }));
  assert.match(candidateId(3, f), /^g3-[0-9a-f]{16}$/);
  assert.notEqual(candidateId(3, f), candidateId(4, f));
  const run = mkdtempSync(join(tmpdir(), "jh-null-id-"));
  try {
    mkdirSync(join(run, "gens", "gen-2"), { recursive: true });
    writeFileSync(join(run, "gens", "gen-2", "required.json"), JSON.stringify({ candidates: [
      { label: "carried-x", id: "g2-aaaa", kept: true }, { label: NULL_LABEL, id: "g2-bbbb", kept: true }] }));
    assert.equal(nullIdAt(run, 2), "g2-bbbb");
    assert.equal(nullIdAt(run, 3), null);
    writeFileSync(join(run, "gens", "gen-2", "required.json"), JSON.stringify({ candidates: [{ label: NULL_LABEL, id: "g2-bbbb", kept: false }] }));
    assert.equal(nullIdAt(run, 2), null);   // dropped by the core: no null (the night gate then refuses to judge)
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
});

test("component ledger: a round marked null-candidate.json is 'null candidate' (never measured as an idea)", () => {
  const run = mkdtempSync(join(tmpdir(), "jh-null-led-"));
  try {
    mkdirSync(join(run, "rounds", "g1-0000"), { recursive: true });
    writeFileSync(join(run, "rounds", "g1-0000", "null-candidate.json"), "{}");
    mkdirSync(join(run, "gens", "gen-1"), { recursive: true });
    writeFileSync(join(run, "gens", "gen-1", "record.json"), JSON.stringify({ gen: 1, championBefore: "g0-x", winner: null,
      candidates: [{ id: "g1-0000", label: NULL_LABEL, passed: false, compare: { objective: { delta: 0.01, ci90: [0, 0.02], lower: 0.002 } } }] }));
    const e = candidateEffect(run, 1, "g1-0000");
    assert.equal(e.status, "null candidate");
    assert.match(effectCells(e).verdict, /^null candidate: the champion's files unchanged/);
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
});

// ---- D122 item 2: one candidate tested per generation (exam candidates_tested)
import { candidatesTestedOf, carriedBefore, carriedDrafts, carryRulings, deferredRationalePrefix, testedDossier } from "../pack.ts";
import { examOrNull, examSkip } from "./withheld.ts";

test("candidates_tested: absent = every candidate (today); malformed throws; the dossier paragraph is Veil-clean", () => {
  assert.equal(candidatesTestedOf({}), null);
  assert.equal(candidatesTestedOf({ candidates_tested: 1 }), 1);
  assert.throws(() => candidatesTestedOf({ candidates_tested: 0 }), /integer >= 1/);
  assert.throws(() => candidatesTestedOf({ candidates_tested: "1" }), /integer >= 1/);
  for (const t of testedDossier(1)) assert.deepEqual(veilHits("pack/dossier", t), [], t);
  // Hegemon's ruling (Nov 24, era2-l11-gate-review2): the drafter names the one tested; the queue stays oldest first
  assert.match(testedDossier(1).join("\n"), /one queue, oldest first/);
  assert.match(testedDossier(1).join("\n"), /the one you name with the field first_choice/);
  assert.match(testedDossier(1, [{ round: "g1-aaaa", gen: 1, label: "idea A" }]).join("\n"), /1 kept idea has no slot .* idea A \(since generation 1\)/);
});

test("a deferred candidate (rounds/<id>/deferred.json) is carried into the next generation once, oldest first then rank; its ledger status says so", () => {
  const run = mkdtempSync(join(tmpdir(), "jh-deferred-"));
  try {
    const put = (dir: string, files: Files) => {
      for (const [p, t] of Object.entries(files)) {
        mkdirSync(join(dir, p, ".."), { recursive: true });
        writeFileSync(join(dir, p), t);
      }
    };
    put(join(run, "seed"), { ...BASE, "candidate.json": "{}" });
    mkdirSync(join(run, "gens", "gen-1"), { recursive: true });
    writeFileSync(join(run, "gens", "gen-1", "record.json"), JSON.stringify({ gen: 1, championBefore: "g0-seed", candidates: [] }));
    put(join(run, "gens", "gen-0", "cands", "g0-seed"), { ...BASE, "candidate.json": JSON.stringify({ id: "g0-seed", label: "seed" }) });
    const SK = "skills/crystallizer/SKILL.md";
    for (const [id, rank, extra] of [["g1-bbbb", 1, "B"], ["g1-aaaa", 0, "A"]] as const) {
      put(join(run, "gens", "gen-1", "cands", id), { ...BASE, [SK]: `${BASE[SK]}\nWhen ${extra} happens, do ${extra}.\n`,
        "candidate.json": JSON.stringify({ id, label: `idea ${extra}`, rationale: `mechanism ${extra}`, changed: [SK] }) });
      put(join(run, "rounds", id), { "deferred.json": JSON.stringify({ gen: 1, rank: 1 - rank + 1, carry: { gen: 2, why: "x" } }) });
    }
    // ranks: g1-bbbb rank 1 -> written 1; g1-aaaa rank 0 -> written 2: the order follows the written rank
    const rs = carryRulings(run);
    assert.deepEqual(rs.map((r) => [r.round, r.carryGen, r.deferred?.rank]), [["g1-bbbb", 2, 1], ["g1-aaaa", 2, 2]]);
    const c = carriedDrafts(2, BASE, run, 2, { log: false, championId: "g0-seed" });
    assert.deepEqual(c.drafts.map((d) => [d.round, d.deferred]), [["g1-bbbb", true], ["g1-aaaa", true]]);
    assert.ok(c.drafts[0].rationale.startsWith(`${deferredRationalePrefix("g1-bbbb")} (one candidate per generation; the drafter's choice #2 of generation 1)`),
      c.drafts[0].rationale);
    assert.doesNotMatch(c.drafts[0].rationale, /rig defect/);
    // era2-l11-gate-fix (review item 8b): an idea not carried in the generation it names (no slot) stays in the queue and
    // is offered again in the next one, first in, first out; never dropped
    const one = carriedDrafts(2, BASE, run, 1, { log: false, championId: "g0-seed" });
    assert.deepEqual(one.drafts.map((d) => d.round), ["g1-bbbb"]);
    assert.deepEqual(one.waiting?.map((w) => w.round), ["g1-aaaa"]);
    assert.match(one.skipped.find((x) => x.round === "g1-aaaa")?.why as string, /queued: no slot left .* stays in the queue/);
    assert.deepEqual(carriedDrafts(3, BASE, run, 2, { log: false }).drafts.map((d) => d.round), ["g1-bbbb", "g1-aaaa"]);
    // once carried (a generation-2 candidate with the prefix), never again
    put(join(run, "gens", "gen-2", "cands", "g2-bbbb"), { ...BASE, "candidate.json": JSON.stringify({ rationale: c.drafts[0].rationale }) });
    assert.equal(carriedBefore(run, "g1-bbbb", 3), true);
    assert.deepEqual(carriedDrafts(3, BASE, run, 2, { log: false }).drafts.map((d) => d.round), ["g1-aaaa"]);
    assert.equal(candidateEffect(run, 1, "g1-aaaa").status, "screened");
    assert.match(candidateEffect(run, 1, "g1-aaaa").note as string, /deferred untested \(D122/);
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
});
