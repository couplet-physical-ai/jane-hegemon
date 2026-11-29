// node --test pack/test/reqcand-queue.test.ts  (D134 item 5, exam key required_candidate): in its generation the frozen
// required candidate is THE tested one (the drafter's first_choice only orders the queue its drafts wait in); a
// generation without it kept by the core tests nothing in its place (the screen fails, the generation is void); other
// generations keep D122's first_choice. Through the offline pack (JH_FAKE=1): screen.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";
import { REQCAND_LABEL } from "../reqcand.ts";
import { keyFor, writeFrozen } from "./reqcand-fixture.ts";

const base = mkdtempSync(join(tmpdir(), "jh-reqcand-queue-"));
const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
const frozen = join(base, "frozen");
const sha = writeFrozen(frozen);
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, conditions: ["nominal"], profiles: ["reg"], candidates_tested: 1,
  null_candidate: { from_gen: 1 }, required_candidate: keyFor(frozen, sha) }));
process.env.JH_EXAM = join(base, "exam.json");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");
process.env.JH_CANDIDATES = "3";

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

/** one generation as the core writes it: required.json (kept required drafts), drafted.json, cands */
function generation(run: string, gen: number, cands: { id: string; label: string; required?: boolean; kept?: boolean; first?: boolean;
  line: string }[]) {
  write(join(run, "gens", `gen-${gen}`), { "record.json": JSON.stringify({ gen, championBefore: "g0-seed", candidates: [] }),
    "drafted.json": JSON.stringify({ gen, ids: cands.filter((c) => c.kept !== false).map((c) => c.id) }),
    "required.json": JSON.stringify({ candidates: cands.filter((c) => c.required).map((c) => ({ label: c.label, id: c.id, kept: c.kept !== false,
      problems: c.kept === false ? ["refused"] : [], changed: [SK] })) }) });
  return cands.filter((c) => c.kept !== false).map((c) => {
    const dir = join(run, "gens", `gen-${gen}`, "cands", c.id);
    const files = { ...SEEDF, [SK]: `${SEEDF[SK]}${c.line}\n` };
    write(dir, { ...files, "candidate.json": JSON.stringify({ id: c.id, label: c.label, rationale: `r ${c.label}`, changed: [SK],
      ...(c.first ? { first_choice: "yes" } : {}) }) });
    return { id: c.id, label: c.label, dir, files };
  });
}

test("generation 1: the frozen candidate is tested, the drafter's first_choice waits in the queue (its order kept)", async () => {
  const { run, pack, seed } = await setup("g1");
  const cands = generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-ffffffffffffffff", label: REQCAND_LABEL, required: true, line: "Frozen passage." },
    { id: "g1-aaaaaaaaaaaaaaaa", label: "idea A", line: "When A, do A." },
    { id: "g1-cccccccccccccccc", label: "idea C", first: true, line: "When C, do C." },
  ]);
  await pack.screen!(cands, seed, 1);
  const q = JSON.parse(readFileSync(join(run, "candidate-queue.json"), "utf8"));
  assert.deepEqual(q.tested, ["g1-ffffffffffffffff"]);
  assert.equal(q.choice.from, "required");
  assert.match(q.choice.fallback, /frozen required candidate takes generation 1's tested slot/);
  assert.equal(existsSync(join(run, "rounds", "g1-ffffffffffffffff", "deferred.json")), false);
  const d = (id: string) => JSON.parse(readFileSync(join(run, "rounds", id, "deferred.json"), "utf8"));
  assert.equal(d("g1-cccccccccccccccc").origin.choice, 0);   // the drafter's first choice heads the queue
  assert.equal(d("g1-aaaaaaaaaaaaaaaa").origin.choice, 1);   // then its listing order
  assert.deepEqual(q.queue.map((x: { round: string }) => x.round), ["g1-cccccccccccccccc", "g1-aaaaaaaaaaaaaaaa"]);
});

test("generation 1 without the frozen candidate kept by the core: nothing is tested in its place (the screen fails: void)", async () => {
  const { run, pack, seed } = await setup("dropped");
  const cands = generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-ffffffffffffffff", label: REQCAND_LABEL, required: true, kept: false, line: "Frozen passage." },
    { id: "g1-cccccccccccccccc", label: "idea C", first: true, line: "When C, do C." },
  ]);
  await assert.rejects(pack.screen!(cands, seed, 1), /no frozen required candidate the core kept .* nothing is tested in its place/);
  assert.ok(existsSync(join(run, "gens", "gen-1", "screen-failed.json")));
});

test("generation 2: no required candidate; D122's first_choice decides as before", async () => {
  const { run, pack, seed } = await setup("g2");
  const cands = generation(run, 2, [
    { id: "g2-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g2-aaaaaaaaaaaaaaaa", label: "idea A", line: "When A, do A." },
    { id: "g2-cccccccccccccccc", label: "idea C", first: true, line: "When C, do C." },
  ]);
  await pack.screen!(cands, seed, 2);
  const q = JSON.parse(readFileSync(join(run, "candidate-queue.json"), "utf8"));
  assert.deepEqual(q.tested, ["g2-cccccccccccccccc"]);
  assert.equal(q.choice.from, "new");
});
