// node --test pack/test/queue.test.ts  (era2-l11-gate-fix, review items 8b/8c; exam key candidates_tested): the deferred
// candidates form ONE persisted queue in the run dir, first in, first out; the drafter's explicit first_choice field ranks
// its own drafts (a `carried-` label or any label text never does); a carried idea keeps its queue place when it is
// deferred again; an idea with no carry slot waits, never dropped. Through the offline pack (JH_FAKE=1): screen,
// requiredDrafts, the dossier.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";

const base = mkdtempSync(join(tmpdir(), "jh-queue-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, conditions: ["nominal"], profiles: ["reg"], candidates_tested: 1,
  null_candidate: { from_gen: 1 } }));
process.env.JH_EXAM = join(base, "exam.json");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");
process.env.JH_CANDIDATES = "4";

type Files = Record<string, string>;
const write = (dir: string, files: Files) => {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
};
const SK = "skills/crystallizer/SKILL.md";
const SEEDF: Files = { "settings.json": "{}\n", [SK]: "# skill\n", "skills/crystallizer/recipe.json": "{}" };

async function setup(name: string) {
  const run = join(base, name, "runs", "lineage-77");
  const { default: janePack } = await import(`../pack.ts?${name}=${Date.now()}`);
  const pack = janePack();
  write(join(run, "seed"), SEEDF);
  write(join(run, "gens", "gen-0", "cands", "g0-seed"), { ...SEEDF, "candidate.json": JSON.stringify({ id: "g0-seed", label: "seed" }) });
  write(run, { "state.json": JSON.stringify({ champion: { id: "g0-seed" }, championRuns: [], gen: 0 }) });
  return { run, pack, seed: { id: "g0-seed", label: "seed", dir: join(run, "seed"), files: SEEDF } };
}

/** one generation's candidates as the core writes them: required.json (the null and any carries), drafted.json, cands */
function generation(run: string, gen: number, cands: { id: string; label: string; required?: boolean; first?: boolean; line: string;
  rationale?: string }[]) {
  write(join(run, "gens", `gen-${gen}`), { "record.json": JSON.stringify({ gen, championBefore: "g0-seed", candidates: [] }),
    "drafted.json": JSON.stringify({ gen, ids: cands.map((c) => c.id) }),
    "required.json": JSON.stringify({ candidates: cands.filter((c) => c.required).map((c) => ({ label: c.label, id: c.id, kept: true,
      problems: [], changed: [SK] })) }) });
  return cands.map((c) => {
    const dir = join(run, "gens", `gen-${gen}`, "cands", c.id);
    const files = { ...SEEDF, [SK]: `${SEEDF[SK]}${c.line}\n` };
    write(dir, { ...files, "candidate.json": JSON.stringify({ id: c.id, label: c.label, rationale: c.rationale ?? `r ${c.label}`, changed: [SK],
      ...(c.first ? { first_choice: "yes" } : {}) }) });
    return { id: c.id, label: c.label, dir, files };
  });
}

test("the drafter's first_choice field ranks; a carried- label does not; the deferred ones enter the queue in that order (persisted)", async () => {
  const { run, pack, seed } = await setup("rank");
  const cands = generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-aaaaaaaaaaaaaaaa", label: "carried-looks-old", line: "When A, do A." },   // a drafter's label gaming the old rank
    { id: "g1-bbbbbbbbbbbbbbbb", label: "plain B", line: "When B, do B." },
    { id: "g1-cccccccccccccccc", label: "plain C", first: true, line: "When C, do C." },
  ]);
  await pack.screen!(cands, seed, 1);
  const d = (id: string) => JSON.parse(readFileSync(join(run, "rounds", id, "deferred.json"), "utf8"));
  assert.equal(existsSync(join(run, "rounds", "g1-cccccccccccccccc", "deferred.json")), false);   // tested: its first choice
  assert.deepEqual(d("g1-aaaaaaaaaaaaaaaa").origin, { round: "g1-aaaaaaaaaaaaaaaa", gen: 1, choice: 1 });   // listing order, not 0
  assert.deepEqual(d("g1-bbbbbbbbbbbbbbbb").origin, { round: "g1-bbbbbbbbbbbbbbbb", gen: 1, choice: 2 });
  const q = JSON.parse(readFileSync(join(run, "candidate-queue.json"), "utf8"));
  assert.deepEqual(q.tested, ["g1-cccccccccccccccc"]);
  assert.deepEqual(q.queue.map((x: { round: string }) => x.round), ["g1-aaaaaaaaaaaaaaaa", "g1-bbbbbbbbbbbbbbbb"]);
  assert.deepEqual(JSON.parse(readFileSync(join(run, "gens", "gen-1", "queue.json"), "utf8")).queue, q.queue);
});

test("without a first_choice the listing order decides; labels never", async () => {
  const { run, pack, seed } = await setup("order");
  const cands = generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-bbbbbbbbbbbbbbbb", label: "zzz last by label", line: "When B, do B." },
    { id: "g1-aaaaaaaaaaaaaaaa", label: "carried-aaa", line: "When A, do A." },
  ]);
  await pack.screen!(cands, seed, 1);
  assert.equal(existsSync(join(run, "rounds", "g1-bbbbbbbbbbbbbbbb", "deferred.json")), false);
  assert.equal(JSON.parse(readFileSync(join(run, "rounds", "g1-aaaaaaaaaaaaaaaa", "deferred.json"), "utf8")).origin.choice, 2);
});

test("across generations (Hegemon's ruling, Nov 24): the new draft named first_choice is tested ahead of the queue; the queued keep their order; one with no slot waits (dossier, record), never dropped", async () => {
  const { run, pack, seed } = await setup("fifo");
  const harness = pack.domains.find((x: { name: string }) => x.name === "harness");
  const g1 = generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-aaaaaaaaaaaaaaaa", label: "idea A", first: true, line: "When A, do A." },
    { id: "g1-bbbbbbbbbbbbbbbb", label: "idea B", line: "When B, do B." },
    { id: "g1-cccccccccccccccc", label: "idea C", line: "When C, do C." },
  ]);
  await pack.screen!(g1, seed, 1);
  // generation 2 with 4 slots: the null, then 2 carry slots (the drafter keeps one): B and C are carried
  const req = pack.requiredDrafts!({ generation: 2, domain: harness, champion: SEEDF, runDir: run }) as { label: string; files: Files;
    rationale: string }[];
  const why = (label: string) => req.find((r) => r.label === label)?.rationale as string;
  assert.deepEqual(req.map((r) => r.label), ["null-candidate", "carried-idea B", "carried-idea C"]);
  const carries = JSON.parse(readFileSync(join(run, "gens", "gen-2", "carries.json"), "utf8"));
  const ids = Object.keys(carries.carried);
  assert.equal(ids.length, 2);
  const byRound = Object.fromEntries(ids.map((id) => [carries.carried[id].round, id]));
  // the core's generation 2: null, the two carries, one new draft that the drafter marks first_choice
  const g2 = generation(run, 2, [
    { id: "g2-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: byRound["g1-bbbbbbbbbbbbbbbb"], label: "carried-idea B", required: true, line: "When B, do B.", rationale: why("carried-idea B") },
    { id: byRound["g1-cccccccccccccccc"], label: "carried-idea C", required: true, line: "When C, do C.", rationale: why("carried-idea C") },
    { id: "g2-dddddddddddddddd", label: "idea D", first: true, line: "When D, do D." },
  ]);
  await pack.screen!(g2, seed, 2);
  const q2 = JSON.parse(readFileSync(join(run, "candidate-queue.json"), "utf8"));
  assert.deepEqual(q2.tested, ["g2-dddddddddddddddd"]);   // the drafter's named first choice (a new draft) goes first
  assert.equal(q2.choice.from, "new");
  assert.equal(q2.choice.fallback, null);
  assert.deepEqual(q2.queue.map((x: { origin: { round: string } }) => x.origin.round),
    ["g1-bbbbbbbbbbbbbbbb", "g1-cccccccccccccccc"]);   // B and C stay queued, in their gen-1 order
  // generation 3 with only ONE carry slot (JH_CANDIDATES 3: null + 1 carry + the drafter's): B is carried, C waits
  process.env.JH_CANDIDATES = "3";
  try {
    const req3 = pack.requiredDrafts!({ generation: 3, domain: harness, champion: SEEDF, runDir: run }) as { label: string; rationale: string }[];
    assert.deepEqual(req3.map((r) => r.label), ["null-candidate", "carried-idea B"]);
    const c3 = JSON.parse(readFileSync(join(run, "gens", "gen-3", "carries.json"), "utf8"));
    assert.deepEqual(c3.waiting.map((w: { round: string }) => w.round), [byRound["g1-cccccccccccccccc"]]);
    // the dossier's D122 paragraph names it (testedDossier with plan.carry.waiting; the sections after the core dossier
    // appear with the novelty dossier on, as in a live lineage: its text is checked in the last test)
    // the core's generation 3 runs C (carried); generation 4 offers D again (not carried in 3): never dropped
    const c3id = Object.keys(c3.carried)[0];
    generation(run, 3, [{ id: "g3-0000000000000000", label: "null-candidate", required: true, line: "" },
      { id: c3id, label: "carried-idea B", required: true, line: "When B, do B.", rationale: req3[1].rationale }]);
    const req4 = pack.requiredDrafts!({ generation: 4, domain: harness, champion: SEEDF, runDir: run }) as { label: string }[];
    assert.ok(req4.some((r) => r.label === "carried-idea C"), req4.map((r) => r.label).join(", "));
  } finally {
    process.env.JH_CANDIDATES = "4";
  }
});

test("the first_choice field: its words reach the drafter Veil-clean; what counts as a first choice", async () => {
  const { FIRST_CHOICE_FIELD_DOC, firstChoiceOf, veilHits, testedDossier } = await import("../pack.ts");
  assert.deepEqual(veilHits("pack/dossier", FIRST_CHOICE_FIELD_DOC), []);
  for (const t of testedDossier(1, [{ round: "g1-aaaa", gen: 1, label: "idea A" }])) assert.deepEqual(veilHits("pack/dossier", t), [], t);
  assert.equal(firstChoiceOf({ first_choice: "yes" }), true);
  assert.equal(firstChoiceOf({ first_choice: " Yes " }), true);
  assert.equal(firstChoiceOf({ first_choice: true }), true);
  assert.equal(firstChoiceOf({ first_choice: "no" }), false);
  assert.equal(firstChoiceOf({}), false);
  assert.equal(firstChoiceOf(null), false);
});
