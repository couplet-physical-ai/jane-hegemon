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
const L10 = JSON.parse(readFileSync(join(REPO, "pack", "exams", "lineage-10.json"), "utf8"));

test("pack object: the null is the first required draft, settings.json + one line break, exempt once; the dossier says so; absent key: none", () => {
  const r = packRun({ ...L10, null_candidate: { from_gen: 1 } }, 1);
  assert.equal(r.required[0].label, NULL_LABEL);
  assert.deepEqual(r.required[0].changed, [NULL_FILE]);
  assert.deepEqual(r.lintRequired[0], []);
  assert.match(r.dossier, /## One slot of this generation is the null candidate \(D120, D122\)/);
  assert.ok(Array.isArray(r.lintAgain));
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
