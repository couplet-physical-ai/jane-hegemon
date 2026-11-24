// node --test pack/test/firstchoice.test.ts  (era2-l11-gate-review2; exam key candidates_tested only): Hegemon's ruling of
// Nov 24 (~22:30Z) on which candidate a generation tests, replacing "the oldest queued first". The drafter is shown the
// queue (labels and their own words, oldest first, no ids) and names ONE first_choice among its new drafts AND the queued
// ideas; that one is tested. Named none or an invalid one: its first new draft. Drafted nothing valid: the oldest queued.
// Everything not tested stays in, or enters, the queue in order. The record says which was chosen, from where (new /
// queued, its age in generations) and why a fallback fired. Through the offline pack (JH_FAKE=1), as queue.test.ts.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO } from "../pack.ts";

const base = mkdtempSync(join(tmpdir(), "jh-firstchoice-"));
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

function generation(run: string, gen: number, cands: { id: string; label: string; required?: boolean; first?: unknown; line: string;
  rationale?: string }[]) {
  write(join(run, "gens", `gen-${gen}`), { "record.json": JSON.stringify({ gen, championBefore: "g0-seed", candidates: [] }),
    "drafted.json": JSON.stringify({ gen, ids: cands.map((c) => c.id) }),
    "required.json": JSON.stringify({ candidates: cands.filter((c) => c.required).map((c) => ({ label: c.label, id: c.id, kept: true,
      problems: [], changed: [SK] })) }) });
  return cands.map((c) => {
    const dir = join(run, "gens", `gen-${gen}`, "cands", c.id);
    const files = { ...SEEDF, [SK]: `${SEEDF[SK]}${c.line}\n` };
    write(dir, { ...files, "candidate.json": JSON.stringify({ id: c.id, label: c.label, rationale: c.rationale ?? `r ${c.label}`, changed: [SK],
      ...(c.first !== undefined ? { first_choice: c.first } : {}) }) });
    return { id: c.id, label: c.label, dir, files };
  });
}

test("resolveFirstChoice: every branch of the ruling", async () => {
  const { resolveFirstChoice } = await import("../pack.ts");
  const q = [{ id: "q1", label: "carried-idea B" }, { id: "q2", label: "carried-idea C" }];
  const own = (first?: unknown, first2?: unknown) => [{ id: "n1", label: "idea D", first_choice: first }, { id: "n2", label: "idea E", first_choice: first2 }];
  // a new draft named (yes): tested, no fallback
  assert.deepEqual(resolveFirstChoice(own(undefined, "yes"), q), { id: "n2", from: "new", named: "yes", fallback: null });
  // a queued idea named by its label, with or without the carried- prefix, case and quotes ignored
  assert.equal(resolveFirstChoice(own("carried-idea C"), q)?.id, "q2");
  assert.equal(resolveFirstChoice(own(" Idea C "), q)?.from, "queued");
  assert.equal(resolveFirstChoice(own(undefined, "'idea B'"), q)?.id, "q1");
  // its own other draft named by label
  assert.equal(resolveFirstChoice(own("idea E"), q)?.id, "n2");
  // the same target said twice is one choice
  assert.equal(resolveFirstChoice(own("idea C", "carried-idea C"), q)?.fallback, null);
  // none named: its first new draft
  const none = resolveFirstChoice(own(), q);
  assert.equal(none?.id, "n1");
  assert.match(none?.fallback ?? "", /named no first_choice: its first new draft/);
  assert.equal(resolveFirstChoice(own("no", false), q)?.fallback?.startsWith("the drafter named no first_choice"), true);
  // an invalid name (no such label): its first new draft, the reason recorded
  const bad = resolveFirstChoice(own(undefined, "idea Z"), q);
  assert.equal(bad?.id, "n1");
  assert.match(bad?.fallback ?? "", /invalid first_choice: "idea Z" names no candidate/);
  // two different targets: invalid, first new draft
  assert.match(resolveFirstChoice(own("yes", "idea B"), q)?.fallback ?? "", /names 2 different candidates/);
  // a label two queued ideas share: invalid
  assert.match(resolveFirstChoice(own("idea B"), [...q, { id: "q3", label: "idea B" }])?.fallback ?? "", /names 2 candidates/);
  // drafted nothing valid: the oldest queued
  const empty = resolveFirstChoice([], q);
  assert.equal(empty?.id, "q1");
  assert.equal(empty?.from, "queued");
  assert.match(empty?.fallback ?? "", /no valid new draft: the oldest queued idea/);
  assert.equal(resolveFirstChoice([], []), null);
});

/** gen 1: null + A (first) + B + C -> A tested, B and C queued; gen 2: null + carried B, C + the drafter's D (first_choice d2) */
async function twoGens(name: string, d2: unknown, drafterDrafts = true) {
  const { run, pack, seed } = await setup(name);
  const harness = pack.domains.find((x: { name: string }) => x.name === "harness");
  await pack.screen!(generation(run, 1, [
    { id: "g1-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: "g1-aaaaaaaaaaaaaaaa", label: "idea A", first: "yes", line: "When A, do A." },
    { id: "g1-bbbbbbbbbbbbbbbb", label: "idea B", line: "When B, do B.", rationale: "Hypothesis B: wait for the gripper." },
    { id: "g1-cccccccccccccccc", label: "idea C", line: "When C, do C.", rationale: "Hypothesis C: re-grasp once." },
  ]), seed, 1);
  const req = pack.requiredDrafts!({ generation: 2, domain: harness, champion: SEEDF, runDir: run }) as { label: string; rationale: string }[];
  assert.deepEqual(req.map((r) => r.label), ["null-candidate", "carried-idea B", "carried-idea C"]);
  const carries = JSON.parse(readFileSync(join(run, "gens", "gen-2", "carries.json"), "utf8"));
  const byRound = Object.fromEntries(Object.keys(carries.carried).map((id) => [carries.carried[id].round, id]));
  const why = (label: string) => req.find((r) => r.label === label)?.rationale as string;
  await pack.screen!(generation(run, 2, [
    { id: "g2-0000000000000000", label: "null-candidate", required: true, line: "" },
    { id: byRound["g1-bbbbbbbbbbbbbbbb"], label: "carried-idea B", required: true, line: "When B, do B.", rationale: why("carried-idea B") },
    { id: byRound["g1-cccccccccccccccc"], label: "carried-idea C", required: true, line: "When C, do C.", rationale: why("carried-idea C") },
    ...(drafterDrafts ? [{ id: "g2-dddddddddddddddd", label: "idea D", first: d2, line: "When D, do D." }] : []),
  ]), seed, 2);
  const q = JSON.parse(readFileSync(join(run, "gens", "gen-2", "queue.json"), "utf8"));
  const deferred = (id: string) => existsSync(join(run, "rounds", id, "deferred.json"));
  return { run, pack, harness, q, byRound, deferred };
}

test("the drafter names its new draft: tested at once, ahead of older queued ideas; the queued stay in order", async () => {
  const { q, byRound, deferred } = await twoGens("new", "yes");
  assert.deepEqual(q.tested, ["g2-dddddddddddddddd"]);
  assert.deepEqual({ from: q.choice.from, age: q.choice.age_generations, named: q.choice.named, fallback: q.choice.fallback, label: q.choice.label },
    { from: "new", age: 0, named: "yes", fallback: null, label: "idea D" });
  assert.equal(deferred(byRound["g1-bbbbbbbbbbbbbbbb"]) && deferred(byRound["g1-cccccccccccccccc"]), true);
  assert.deepEqual(q.queue.map((x: { origin: { round: string } }) => x.origin.round), ["g1-bbbbbbbbbbbbbbbb", "g1-cccccccccccccccc"]);
});

test("the drafter names a queued idea by its label: that one is tested; its age is recorded; the new draft enters the queue behind the older ones", async () => {
  const { q, byRound, deferred } = await twoGens("queued", "carried-idea C");
  assert.deepEqual(q.tested, [byRound["g1-cccccccccccccccc"]]);
  assert.deepEqual({ from: q.choice.from, age: q.choice.age_generations, round: q.choice.origin.round, fallback: q.choice.fallback },
    { from: "queued", age: 1, round: "g1-cccccccccccccccc", fallback: null });
  assert.equal(deferred("g2-dddddddddddddddd"), true);
  assert.deepEqual(q.queue.map((x: { origin: { round: string } }) => x.origin.round), ["g1-bbbbbbbbbbbbbbbb", "g2-dddddddddddddddd"]);
});

test("no first_choice, or an invalid one: the drafter's first new draft, and the record says why", async () => {
  const a = await twoGens("none", undefined);
  assert.deepEqual(a.q.tested, ["g2-dddddddddddddddd"]);
  assert.match(a.q.choice.fallback, /named no first_choice: its first new draft/);
  const b = await twoGens("invalid", "an idea nobody drafted");
  assert.deepEqual(b.q.tested, ["g2-dddddddddddddddd"]);
  assert.match(b.q.choice.fallback, /invalid first_choice: "an idea nobody drafted" names no candidate/);
});

test("the drafter drafted nothing valid: the oldest queued idea is tested, the record says so; the rest stay queued", async () => {
  const { q, byRound, deferred } = await twoGens("empty", undefined, false);
  assert.deepEqual(q.tested, [byRound["g1-bbbbbbbbbbbbbbbb"]]);
  assert.equal(q.choice.from, "queued");
  assert.equal(q.choice.age_generations, 1);
  assert.match(q.choice.fallback, /no valid new draft: the oldest queued idea/);
  assert.equal(deferred(byRound["g1-cccccccccccccccc"]), true);
  assert.deepEqual(q.queue.map((x: { origin: { round: string } }) => x.origin.round), ["g1-cccccccccccccccc"]);
});

test("generation 3 offers the untested ones again in queue order (none dropped); the dossier's queue: labels and own words, oldest first, ages, no ids, Veil-clean", async () => {
  const { run, pack, harness } = await twoGens("gen3", "carried-idea C");
  const req3 = pack.requiredDrafts!({ generation: 3, domain: harness, champion: SEEDF, runDir: run }) as { label: string; rationale: string;
    files: Files }[];
  assert.deepEqual(req3.map((r) => r.label), ["null-candidate", "carried-idea B", "carried-idea D"]);
  const { testedDossier, queueSummary, veilHits, FIRST_CHOICE_FIELD_DOC } = await import("../pack.ts");
  const qs = req3.slice(1).map((r) => queueSummary(r.rationale));
  assert.equal(qs[0], "Hypothesis B: wait for the gripper.");   // its own words, without the carry paragraphs (carried twice)
  const lines = testedDossier(1, [{ round: "g2-eeeeeeeeeeeeeeee", gen: 2, label: "idea E", origin: { round: "g2-eeeeeeeeeeeeeeee", gen: 2, choice: 2 } }],
    [{ label: "carried-idea B", gen: 1, rationale: qs[0] }, { label: "carried-idea D", gen: 2, rationale: qs[1] }], 3);
  const text = lines.join("\n");
  assert.match(text, /1\. carried-idea B \(queued since generation 1, 2 generations ago\): Hypothesis B: wait for the gripper\./);
  assert.match(text, /2\. carried-idea D \(queued since generation 2, 1 generation ago\)/);
  assert.match(text, /idea E \(queued since generation 2, 1 generation ago\)/);
  assert.doesNotMatch(text, /\bg\d+-[0-9a-f]{4,}/);   // no candidate ids
  for (const t of [...lines, FIRST_CHOICE_FIELD_DOC]) assert.deepEqual(veilHits("pack/dossier", t), [], t);
  // a rationale citing ids: replaced, never shown
  assert.equal(queueSummary("Carried by the pack (D122): g2-abcdef0123456789 was drafted.\n\nAfter g1-0123456789abcdef failed, retry."),
    "After an earlier candidate failed, retry.");
});

test("without candidates_tested nothing of this runs: no queue record, no choice", async () => {
  const exam0 = JSON.parse(readFileSync(join(base, "exam.json"), "utf8"));
  delete exam0.candidates_tested;
  writeFileSync(join(base, "exam-nokey.json"), JSON.stringify(exam0));
  const prev = process.env.JH_EXAM;
  process.env.JH_EXAM = join(base, "exam-nokey.json");
  try {
    const { run, pack, seed } = await setup("nokey");
    const cands = generation(run, 1, [
      { id: "g1-aaaaaaaaaaaaaaaa", label: "idea A", line: "When A, do A." },
      { id: "g1-bbbbbbbbbbbbbbbb", label: "idea B", first: "idea A", line: "When B, do B." },
    ]);
    await pack.screen!(cands, seed, 1);
    assert.equal(existsSync(join(run, "candidate-queue.json")), false);
    assert.equal(existsSync(join(run, "gens", "gen-1", "queue.json")), false);
    for (const c of cands) assert.equal(existsSync(join(run, "rounds", c.id, "deferred.json")), false);   // both started
  } finally {
    process.env.JH_EXAM = prev;
  }
});

test("void rerun (Hegemon, Nov 24 23:11Z; D113 rule 8 outranks first_choice): the candidate the void carried is tested first, ahead of older queued ideas; the queue is untouched", async () => {
  const { run, pack, harness, byRound } = await twoGens("voidrerun", "yes");   // gen 2 tested D; B and C (gen 1) queued
  const { materializeVoidCarries } = await import("../repeatgate.ts");
  const at = new Date().toISOString();
  writeFileSync(join(run, "gens", "gen-2", "void.json"), JSON.stringify({ gen: 2, void: true, rule: "D122/D113 (pooled baseline)",
    cause: "no verdict on g2-dddddddddddddddd (test)", repeat: { tag: "g2-champ-repeat", found: true, valid: 0, expected: 0, need: 0,
      rerun: { tag: "x", ran: false, cells: 0 } }, last_arm_at: at, deadline: at, decided_at: at, candidates: ["g2-dddddddddddddddd"],
    carry: { gen: 3, ids: ["g2-dddddddddddddddd"], skipped: [] } }));
  materializeVoidCarries(run);
  const req3 = pack.requiredDrafts!({ generation: 3, domain: harness, champion: SEEDF, runDir: run }) as { label: string; rationale: string }[];
  assert.deepEqual(req3.map((r) => r.label).sort(), ["carried-idea B", "carried-idea D", "null-candidate"]);   // C: no slot, waits
  const c3 = JSON.parse(readFileSync(join(run, "gens", "gen-3", "carries.json"), "utf8")) as { carried: Record<string, { round: string }> };
  const id3 = (round: string) => Object.keys(c3.carried).find((id) => c3.carried[id].round === round) as string;
  const line = (label: string) => `When ${label.slice(-1)}, do ${label.slice(-1)}.`;
  // the drafter drafts nothing in a void rerun (every slot is a carry)
  await pack.screen!(generation(run, 3, [{ id: "g3-0000000000000000", label: "null-candidate", required: true, line: "" },
    ...req3.filter((r) => r.label !== "null-candidate").map((r) => {
      const round = r.label === "carried-idea D" ? "g2-dddddddddddddddd" : "g1-bbbbbbbbbbbbbbbb";
      return { id: id3(round), label: r.label, required: true, line: line(r.label), rationale: r.rationale };
    })]), { id: "g0-seed", label: "seed", dir: join(run, "seed"), files: SEEDF }, 3);
  const q3 = JSON.parse(readFileSync(join(run, "gens", "gen-3", "queue.json"), "utf8"));
  assert.deepEqual(q3.tested, [id3("g2-dddddddddddddddd")]);
  assert.match(q3.choice.fallback, /^void rerun \(D113 rule 8\): generation 2 was void/);
  assert.equal(q3.choice.void_generation, 2);
  // the queue untouched: B (offered, not tested: deferred again with its gen-1 place) and C (waiting) keep their order
  assert.equal(existsSync(join(run, "rounds", id3("g1-bbbbbbbbbbbbbbbb"), "deferred.json")), true);
  const dB = JSON.parse(readFileSync(join(run, "rounds", id3("g1-bbbbbbbbbbbbbbbb"), "deferred.json"), "utf8"));
  assert.deepEqual([dB.origin.round, dB.origin.gen], ["g1-bbbbbbbbbbbbbbbb", 1]);
  assert.deepEqual((JSON.parse(readFileSync(join(run, "gens", "gen-3", "carries.json"), "utf8")).waiting as { round: string }[]).map((w) => w.round),
    [byRound["g1-cccccccccccccccc"]]);
});
