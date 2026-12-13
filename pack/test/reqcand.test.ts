// node --test pack/test/reqcand.test.ts  (D134 item 5, exam key `required_candidate`; worker jh-l12-reqcand): a frozen,
// hand-written harness change enters ONE generation as a required draft after the null. Absent key = today (lineages
// 1-11: no file, no root, no draft); its generation gets it, the others do not; a sha mismatch, an insert that does not
// apply cleanly and a dossier-check hit refuse it (the generation stops, the text is never edited); the lint exempts
// exactly it, once.
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, frozenRootsFor, ftLeakCheck, REPO, requiredCandidateDraft, requiredCandidateLoad, requiredIdAt, testedDossier,
  veilHits } from "../pack.ts";
import { applyInsert, applyOp, parseInsert, readFrozenCandidate, REQCAND_LABEL, requiredCandidateDir, requiredCandidateDossier,
  requiredCandidateFiles, requiredCandidateOf, requiredCandidateRationale } from "../reqcand.ts";
import { INSERT, JANE, keyFor, SECTIONS, writeFrozen } from "./reqcand-fixture.ts";
import { examOrNull, examSkip, readExam } from "./withheld.ts";

const real = (n: number) => readExam(n);
const tmp = (p: string) => mkdtempSync(join(tmpdir(), `jh-reqcand-${p}-`));
const SECTION_NAMES = Object.keys(SECTIONS);

test("absent key = today: lineages 2-11 have no key, freeze no candidate file and keep their digest roots", { skip: examSkip(3, 4, 5, 6, 7, 8, 9, 10, 11) }, () => {
  for (const n of [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]) {
    const e = real(n);
    assert.equal(requiredCandidateOf(e), null, `lineage ${n}`);
    assert.deepEqual(requiredCandidateFiles(e), [], `lineage ${n}`);
    assert.equal(requiredCandidateLoad(e), null, `lineage ${n}`);
    const roots = frozenRootsFor(e, "/lab");
    assert.deepEqual(roots, e.digest_paths === "relative" ? { repo: REPO, lab: "/lab" } : undefined, `lineage ${n}`);
    assert.ok(!frozenFiles(e, "/lab").some((p) => p.includes("research/L12") || /\/(SHA256SUMS|FROZEN\.txt|INSERT\.md)$/.test(p)), `lineage ${n}`);
  }
});

test("with the key: every file of the frozen directory joins the digest list, under its own root (reqcand:<name>)", { skip: examSkip(11) }, () => {
  const d = tmp("digest");
  try {
    const sha = writeFrozen(d);
    const e = { ...real(11), required_candidate: keyFor(d, sha) };
    const before = frozenFiles(real(11), "/lab");
    const after = frozenFiles(e, "/lab");
    const files = ["FROZEN.txt", "INSERT.md", "SHA256SUMS", ...SECTION_NAMES].sort().map((n) => join(d, n));
    assert.deepEqual([...after].sort(), [...before, ...files].sort());
    assert.deepEqual(frozenRootsFor(e, "/lab"), { repo: REPO, lab: "/lab", reqcand: d });
    // a missing frozen directory is never digested as "(missing)": the pack does not load
    assert.throws(() => frozenFiles({ ...e, required_candidate: keyFor(join(d, "nope"), sha) }, "/lab"), /cannot be read/);
    // relative dir: under JH_ROOT
    assert.equal(requiredCandidateDir({ ...keyFor("research/L12/candidate", sha) }, "/root"), "/root/research/L12/candidate");
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("key schema: an object {gen, dir, sha256, insert}; anything else refuses the exam", () => {
  const ok = { gen: 1, dir: "research/L12/candidate", sha256: "a".repeat(64), insert: "INSERT.md" };
  assert.deepEqual(requiredCandidateOf({ required_candidate: ok }), ok);
  for (const bad of [true, [], { ...ok, gen: 0 }, { ...ok, gen: "1" }, { ...ok, dir: "" }, { ...ok, sha256: "A".repeat(64) },
    { ...ok, sha256: "abc" }, { ...ok, insert: "x/INSERT.md" }, { ...ok, label: "x" }]) {
    assert.throws(() => requiredCandidateOf({ required_candidate: bad }), /required_candidate/, JSON.stringify(bad));
  }
});

test("sha: the combined sha256 (SHA256SUMS order) must equal the key; a changed file or a wrong key refuses", { skip: examSkip(11) }, () => {
  const d = tmp("sha");
  try {
    const sha = writeFrozen(d);
    const f = readFrozenCandidate(keyFor(d, sha));
    assert.equal(f.combined, sha);
    assert.deepEqual(f.order, [...SECTION_NAMES, "INSERT.md"]);
    assert.throws(() => readFrozenCandidate(keyFor(d, "0".repeat(64))), /combined sha256 .* the exam key says 0{64}: refused/);
    assert.throws(() => readFrozenCandidate({ ...keyFor(d, sha), insert: "OTHER.md" }), /not one of the frozen files/);
    writeFileSync(join(d, "c-rule.md"), `${SECTIONS["c-rule.md"]} `);   // one byte more in a frozen file
    assert.throws(() => readFrozenCandidate(keyFor(d, sha)), /c-rule\.md has sha256 .* the frozen text changed; refused/);
    // and the pack does not load with it
    assert.throws(() => requiredCandidateLoad({ ...real(11), required_candidate: keyFor(d, sha) }), /frozen text changed/);
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("the key rides with D122: a null in its generation, candidates_tested 1, a lineage that reaches it", { skip: examSkip(11) }, () => {
  const d = tmp("rel");
  try {
    const sha = writeFrozen(d);
    const e = { ...real(11), required_candidate: keyFor(d, sha) };
    assert.equal(requiredCandidateLoad(e)?.key.gen, 1);
    assert.throws(() => requiredCandidateLoad({ ...e, null_candidate: undefined }), /no null candidate/);
    assert.throws(() => requiredCandidateLoad({ ...e, null_candidate: { from_gen: 2 } }), /no null candidate/);
    assert.throws(() => requiredCandidateLoad({ ...e, candidates_tested: undefined }), /candidates_tested null: want 1/);
    assert.throws(() => requiredCandidateLoad({ ...e, candidates_tested: 2 }), /want 1/);
    assert.throws(() => requiredCandidateLoad({ ...e, required_candidate: keyFor(d, sha, 2), era2_step: { n: 4, end_after_gen: 1 } }),
      /ends before it/);
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("insert applied mechanically: only the named files change, each section verbatim, nothing else", () => {
  const d = tmp("apply");
  try {
    const f = readFrozenCandidate(keyFor(d, writeFrozen(d)));
    const out = applyInsert(JANE, f);
    assert.deepEqual(Object.keys(out).sort(), ["skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"]);
    const cr = out["skills/crystallizer/SKILL.md"], rt = out["skills/realtime/SKILL.md"];
    const strip = (t: string) => t.replace(/\n+$/, "");
    assert.ok(cr.includes(`${strip(SECTIONS["a-section.md"])}\n\n## How the library is built`));
    assert.ok(cr.indexOf("## What you may read") < cr.indexOf("## A test section"));
    assert.ok(rt.includes("`arm_moving`; at the furnace also `furnace_door_lift_mm` (0 = shut).\n" + strip(SECTIONS["b-section.md"]) + "\n- `stage`"));
    assert.ok(rt.includes(`One question, one answer.\n${strip(SECTIONS["c-rule.md"])}\n\n## Shift summary`));
    // exactly the champion with the sections inserted at their anchors (nothing edited, nothing moved)
    const C = JANE["skills/crystallizer/SKILL.md"], R = JANE["skills/realtime/SKILL.md"];
    const H = "## How the library is built", S = "(0 = shut).\n", Q = "One question, one answer.\n";
    assert.equal(cr, C.replace(H, `${strip(SECTIONS["a-section.md"])}\n\n${H}`));
    assert.equal(rt, R.replace(S, `${S}${strip(SECTIONS["b-section.md"])}\n`).replace(Q, `${Q}${strip(SECTIONS["c-rule.md"])}\n`));
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("an insert that does not apply cleanly refuses (never a repair): anchors, order, numbering, a section already there", () => {
  const d = tmp("conflict");
  try {
    const f = readFrozenCandidate(keyFor(d, writeFrozen(d)));
    const CR = "skills/crystallizer/SKILL.md", RT = "skills/realtime/SKILL.md";
    const without = (p: string, from: string, to: string) => ({ ...JANE, [p]: JANE[p].replace(from, to) });
    assert.throws(() => applyInsert(without(CR, "## How the library is built", "## How the library grows"), f), /found 0 times .* does not apply cleanly/);
    assert.throws(() => applyInsert(without(CR, "## What you may read", "## What you may look at"), f), /not "## What you may read": the insert does not apply cleanly/);
    assert.throws(() => applyInsert(without(RT, "- `sensors`:", "- `sensor_data`:"), f), /the `sensors` bullet found 0 times/);
    assert.throws(() => applyInsert(without(RT, "5. **Be quick.**", "5. **Be quick.**\n6. **Extra.** One more."), f), /is item 6, the list .* ends at 6/);
    // applied twice: the section is already in the file
    const once = { ...JANE, ...applyInsert(JANE, f) };
    assert.throws(() => applyInsert(once, f), /already in the file: the insert does not apply cleanly/);
    // the champion lacks a named file
    const { [CR]: _gone, ...noCr } = JANE;
    assert.throws(() => applyInsert(noCr, f), /the champion has no skills\/crystallizer\/SKILL\.md/);
    // a section that is no new section / no bullet
    assert.throws(() => applyOp(JANE[CR], { kind: "section-before", file: CR, section: "x.md", heading: "## How the library is built",
      after: "## What you may read" }, "plain text, no heading\n"), /does not open with a level-2 heading/);
    assert.throws(() => applyOp(JANE[RT], { kind: "bullet-after", file: RT, section: "x.md", bullet: "sensors",
      under: "Every call during the shift also carries what the robot sees and feels:" }, "not a bullet\n"), /is not one bullet/);
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("the insert file is read strictly: an unreadable instruction, a skipped section, a section placed twice refuse", () => {
  assert.equal(parseInsert(INSERT, SECTION_NAMES).length, 3);
  assert.throws(() => parseInsert(INSERT.replace("appended as the next\n  numbered item at the end of", "goes near"), SECTION_NAMES),
    /cannot read the insert instruction/);
  assert.throws(() => parseInsert(`${INSERT}- Also put c-rule.md somewhere nice.\n`, SECTION_NAMES), /names c-rule\.md but is no instruction/);
  assert.throws(() => parseInsert(INSERT, [...SECTION_NAMES, "d-extra.md"]), /places d-extra\.md 0 times/);
  const twice = INSERT.replace("c-rule.md appended", "a-section.md appended");
  assert.throws(() => parseInsert(twice, SECTION_NAMES), /places a-section\.md 2 times|places c-rule\.md 0 times/);
});

test("the dossier check: a hit WITHDRAWS the frozen text (the generation stops, nothing edited); clean = the draft", () => {
  const d = tmp("leak");
  try {
    const key = keyFor(d, writeFrozen(d));
    const frozen = readFrozenCandidate(key);
    const seen: Record<string, string>[] = [];
    const draft = requiredCandidateDraft({ key, frozen, champion: JANE, check: (t) => { seen.push(t); return []; } });
    assert.equal(draft.label, REQCAND_LABEL);
    // what the check reads: every frozen file, the label and the rationale
    assert.deepEqual(Object.keys(seen[0]).sort(), [...[...SECTION_NAMES, "INSERT.md"].map((n) => `frozen:${n}`), "label", "rationale"].sort());
    assert.throws(() => requiredCandidateDraft({ key, frozen, champion: JANE,
      check: () => [{ path: "frozen:c-rule.md", line: 1, kind: "first-time-dev", task: "F1", terms: ["x"] }] }),
    /WITHDRAWN: the dossier check .* \(c-rule\.md line 1\)\. As FROZEN\.txt says, a hit withdraws the text; it is never edited/);
    // a check that cannot run stops it too (ftLeakCheck throws)
    assert.throws(() => requiredCandidateDraft({ key, frozen, champion: JANE, check: () => { throw new Error("D133: could not run"); } }), /could not run/);
    // what the core would refuse is refused here (never dropped for a drafted candidate): an exam scenario id in the text
    const leaky = tmp("leaky");
    try {
      const k2 = keyFor(leaky, writeFrozen(leaky, { ...SECTIONS, "c-rule.md": "6. **Test.** Watch T999/nominal/reg closely.\n" }));
      assert.throws(() => requiredCandidateDraft({ key: k2, frozen: readFrozenCandidate(k2), champion: JANE, check: () => [],
        exam: { dev: ["T999/nominal/reg"], guard: [], heldout: [], reps: 1 } as never }), /the core would refuse it: .*names exam scenario/);
    } finally {
      rmSync(leaky, { recursive: true, force: true });
    }
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("the dossier check end to end (scripts/dossier_check.py): a first-time dev task's wording in a frozen section withdraws it", () => {
  const d = tmp("leak-e2e");
  const prev = process.env.JH_TASKS_DIR;
  try {
    const tasks = join(d, "tasks");
    mkdirSync(join(tasks, "T999"), { recursive: true });
    writeFileSync(join(tasks, "T999", "task.json"), JSON.stringify({ title: "the glass lid jams halfway on its brass rail" }));
    writeFileSync(join(tasks, "T999", "routine.py"), "pass\n");
    const exam = join(d, "t-reqcand-exam.json");
    writeFileSync(exam, JSON.stringify({ first_time: { dev: ["T999"] }, graduated: { tasks: {} } }));
    process.env.JH_TASKS_DIR = tasks;
    // the allow-set's source: a run dir with one night's train logs and a seed (a missing source is an error, never an
    // empty allow-set: jh-l12-redtests)
    const run = join(d, "run");
    mkdirSync(join(run, "rounds", "g0-x", "night", "workspace", "shiftlogs", "WO-1"), { recursive: true });
    writeFileSync(join(run, "rounds", "g0-x", "night", "workspace", "shiftlogs", "WO-1", "shift.log"), "the box was placed\n");
    mkdirSync(join(run, "seed"), { recursive: true });
    writeFileSync(join(run, "seed", "SKILL.md"), "Look first.\n");
    assert.throws(() => ftLeakCheck({ x: "ok" }, { exam, runDir: null }), /no run dir .*give --run RUN, or --no-run/);
    const check = (t: Record<string, string>) => ftLeakCheck(t, { exam, runDir: run });
    const clean = keyFor(join(d, "clean"), writeFrozen(join(d, "clean")));
    assert.equal(requiredCandidateDraft({ key: clean, frozen: readFrozenCandidate(clean), champion: JANE, check }).label, REQCAND_LABEL);
    const hit = keyFor(join(d, "hit"), writeFrozen(join(d, "hit"), { ...SECTIONS,
      "c-rule.md": "6. **Test.** When the glass lid jams halfway, pick the step that changes the contact.\n" }));
    assert.throws(() => requiredCandidateDraft({ key: hit, frozen: readFrozenCandidate(hit), champion: JANE, check }),
      /WITHDRAWN: .*\(c-rule\.md line 1\)/);
  } finally {
    if (prev === undefined) delete process.env.JH_TASKS_DIR;
    else process.env.JH_TASKS_DIR = prev;
    rmSync(d, { recursive: true, force: true });
  }
});

test("the words that reach the drafter are Veil-clean and quote no frozen text", () => {
  const r = requiredCandidateRationale(keyFor("/x", "b".repeat(64)), ["skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"]);
  for (const t of [REQCAND_LABEL, r, ...requiredCandidateDossier(3), ...testedDossier(1, [], [], 1, true)]) {
    assert.deepEqual(veilHits("pack/dossier", t), [], t);
  }
  // the D122 paragraph is today's without the required candidate, and says the slot is taken with it
  assert.deepEqual(testedDossier(1, [], [], 1), testedDossier(1, [], [], 1, false));
  assert.match(testedDossier(1, [], [], 1, true).join("\n"), /the tested slot is taken by the required candidate described above/);
  assert.doesNotMatch(testedDossier(1, [], [], 1, true).join("\n"), /the one you name with the field first_choice/);
  assert.match(r, /put in by the operator, not drafted/);
  assert.match(r, /combined sha256 bbbbbbbbbbbb/);
  assert.match(requiredCandidateDossier(3).join("\n"), /Do not draft it and do not copy it/);
});

test("requiredIdAt reads the id the core kept (gens/gen-K/required.json), never a dropped one", () => {
  const run = tmp("id");
  try {
    mkdirSync(join(run, "gens", "gen-1"), { recursive: true });
    const put = (kept: boolean) => writeFileSync(join(run, "gens", "gen-1", "required.json"), JSON.stringify({ candidates: [
      { label: "null-candidate", id: "g1-aaaa", kept: true }, { label: REQCAND_LABEL, id: "g1-bbbb", kept }] }));
    put(true);
    assert.equal(requiredIdAt(run, 1), "g1-bbbb");
    assert.equal(requiredIdAt(run, 2), null);
    put(false);
    assert.equal(requiredIdAt(run, 1), null);
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
});

// ---- the pack object, as the core drives it (a subprocess: the pack reads JH_EXAM at import)
function packRun(exam: Record<string, unknown>, generation: number, frozenDir: string): Record<string, any> {
  const t = tmp("pack");
  try {
    mkdirSync(join(t, "exams"));
    mkdirSync(join(t, "libs"));
    // lineage-99: the novelty lint is on (lineage >= 3) and no exam of that name has a git history (no sealed side)
    writeFileSync(join(t, "exams", "lineage-99.json"), JSON.stringify(exam));
    writeFileSync(join(t, "champion.json"), JSON.stringify(JANE));
    const run = join(t, "runs", "lineage-99");
    mkdirSync(join(run, "gens", `gen-${generation}`), { recursive: true });
    const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "reqcand-pack.ts"), run, join(t, "champion.json"), String(generation)], {
      env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(t, "exams", "lineage-99.json"), JH_LIBS: join(t, "libs"), JH_RUNS: join(t, "runs"),
        JH_FAKE: "", JH_CANDIDATES: "3", JH_TIMING_EVENTS: "", JH_DRIVER_DIR: join(t, "driver") },
      timeout: 180_000, encoding: "utf8",
    });
    return JSON.parse(out.trim().split("\n").pop()!);
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
}
const L10 = examOrNull(10);
const D122 = { null_candidate: { from_gen: 1 }, candidates_tested: 1 };

test("pack object: generation 1 gets the frozen candidate right after the null, lint-exempt once; generations 0 and 2 do not; no key: none", { skip: examSkip(10) }, () => {
  const d = tmp("obj");
  try {
    const sha = writeFrozen(d);
    const exam = { ...L10, ...D122, required_candidate: keyFor(d, sha) };
    const g1 = packRun(exam, 1, d);
    assert.equal(g1.error, undefined, g1.error);
    assert.deepEqual(g1.required.map((r: { label: string }) => r.label), ["null-candidate", REQCAND_LABEL]);
    assert.deepEqual(g1.required[1].changed.sort(), ["skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"]);
    assert.deepEqual(g1.lintRequired, [[], []]);
    // the lint exempts exactly it: the same change linted again (a drafter's copy) is refused; a different drafted change
    // is linted as any draft (not exempt: the novelty lint runs on it)
    assert.ok(Array.isArray(g1.lintCopy) && g1.lintCopy.length > 0, JSON.stringify(g1.lintCopy));
    assert.match(g1.dossier, /## The tested slot of this generation is taken by a required candidate \(D134\)/);
    assert.match(g1.dossier, /In this generation the tested slot is taken by the required candidate described above/);
    // exactly it: the same change with one line more is not exempt (linted as a draft: a near-duplicate of the slot)
    assert.ok(Array.isArray(g1.lintNear) && g1.lintNear.some((p: string) => /near-duplicate/.test(p)), JSON.stringify(g1.lintNear));
    assert.match(g1.log, /D134: generation 1 carries the frozen required candidate/);
    for (const g of [0, 2]) {
      const r = packRun(exam, g, d);
      assert.equal(r.error, undefined, r.error);
      assert.ok(!r.required.some((x: { label: string }) => x.label === REQCAND_LABEL), `generation ${g}`);
      assert.doesNotMatch(r.dossier, /taken by a required candidate/, `generation ${g}`);
    }
    const none = packRun({ ...L10, ...D122 }, 1, d);
    assert.deepEqual(none.required.map((r: { label: string }) => r.label), ["null-candidate"]);
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("pack object: a refusal stops the generation (an insert conflict at generation 1; a sha mismatch already at load)", { skip: examSkip(10) }, () => {
  const d = tmp("obj-refuse");
  try {
    // an insert that names a heading the champion lacks: loads (the insert reads), refuses at generation 1 (in the dossier,
    // before any draft) with the error, never a quiet drop
    const bad = INSERT.replace("## How the library is built", "## How the library grows");
    const sha = writeFrozen(d, SECTIONS, bad);
    const r = packRun({ ...L10, ...D122, required_candidate: keyFor(d, sha) }, 1, d);
    assert.match(r.error ?? "", /required_candidate .*found 0 times .*does not apply cleanly/);
    assert.equal(r.stage, "dossier");
    const g2 = packRun({ ...L10, ...D122, required_candidate: keyFor(d, sha) }, 2, d);
    assert.equal(g2.error, undefined, g2.error);   // its generation only
    // the core runs the pack's lint on every required draft: a refusal of the frozen text (here a Veil word) stops the
    // generation instead of a quiet drop (the core would drop it and let the drafter fill the slot)
    const v = join(d, "veil");
    const vsha = writeFrozen(v, { ...SECTIONS, "c-rule.md": "6. **Test.** Read the exam notes first.\n" });
    const rv = packRun({ ...L10, ...D122, required_candidate: keyFor(v, vsha) }, 1, v);
    assert.match(rv.error ?? "", /the frozen candidate is refused by the lint .*"exam" is on the Veil's list/);
    assert.equal(rv.stage, "lint");
    const m = packRun({ ...L10, ...D122, required_candidate: keyFor(d, "1".repeat(64)) }, 1, d);
    assert.match(m.error ?? "", /combined sha256 .* the exam key says 1{64}: refused/);
    assert.equal(m.stage, "load");
  } finally {
    rmSync(d, { recursive: true, force: true });
  }
});

test("the real frozen candidate (research/L12/candidate) applies to lineage 11's champion g2-77aae20fee97cc56",
  { skip: !existsSync("/data/jane-hegemon/research/L12/candidate/SHA256SUMS") ||
    !existsSync("/data/jane-hegemon/runs/lineage-11/gens/gen-2/cands/g2-77aae20fee97cc56/settings.json")
    ? "needs /data/jane-hegemon (the frozen candidate and lineage 11's public run dir): devbox only" : false }, () => {
  const C = "/data/jane-hegemon/runs/lineage-11/gens/gen-2/cands/g2-77aae20fee97cc56";
  const champ = Object.fromEntries(Object.keys(JANE).map((p) => [p, readFileSync(join(C, p), "utf8")]));
  const key = { gen: 1, dir: "research/L12/candidate", sha256: "39931767f69eee4fad0ebec3197ed993081a47994c28ca7066d3a557a2a9bece", insert: "INSERT.md" };
  const f = readFrozenCandidate(key, "/data/jane-hegemon");
  const out = applyInsert(champ, f);
  assert.deepEqual(Object.keys(out).sort(), ["skills/crystallizer/SKILL.md", "skills/realtime/SKILL.md"]);
  const strip = (t: string) => t.replace(/\n+$/, "");
  assert.ok(out["skills/crystallizer/SKILL.md"].includes(`${strip(f.texts["crystallizer-section.md"])}\n\n## How the library is built`));
  assert.ok(out["skills/realtime/SKILL.md"].includes(strip(f.texts["realtime-section.md"])));
  assert.ok(out["skills/realtime/SKILL.md"].includes(`${strip(f.texts["realtime-rule.md"])}\n\n## Shift summary`));
});

test("pack/reqcand-gate.ts: the pre-write gate runs the check as requiredFrozen does, prints counts only, fails on a missing allow-set", () => {
  const d = tmp("gate");
  const prev = process.env.JH_TASKS_DIR;
  try {
    const tasks = join(d, "tasks");
    mkdirSync(join(tasks, "T995"), { recursive: true });
    writeFileSync(join(tasks, "T995", "task.json"), JSON.stringify({ title: "the glass lid jams halfway on its brass rail" }));
    writeFileSync(join(tasks, "T995", "routine.py"), "pass\n");
    const run = join(d, "run");
    mkdirSync(join(run, "rounds", "g0-x", "night", "workspace", "shiftlogs", "WO-1"), { recursive: true });
    writeFileSync(join(run, "rounds", "g0-x", "night", "workspace", "shiftlogs", "WO-1", "shift.log"), "the box was placed\n");
    writeFileSync(join(run, "rounds", "g0-x", "night", "night.json"), JSON.stringify({ workspace: { files: 1 } }));
    mkdirSync(join(run, "seed"), { recursive: true });
    writeFileSync(join(run, "seed", "SKILL.md"), "Look first.\n");
    const gate = (frozen: string, examExtra: Record<string, unknown>, extra: string[] = []) => {
      const sha = writeFrozen(frozen, (examExtra.sections as Record<string, string> | undefined) ?? SECTIONS);
      const exam = join(d, `exam-${Math.random().toString(16).slice(2)}.json`);
      // a PRE-FREEZE exam (first_time.tasks, no dev): its first-time tasks are checked, a hit is a location only
      writeFileSync(exam, JSON.stringify({ first_time: { tasks: { T995: {} } }, graduated: { tasks: {} }, required_candidate: keyFor(frozen, sha) }));
      return spawnSync(process.execPath, [join(REPO, "pack", "reqcand-gate.ts"), "--exam", exam, "--run", run, "--cache", join(d, "cache"),
        "--root", d, ...extra], { encoding: "utf8", env: { ...process.env, JH_TASKS_DIR: tasks }, timeout: 120_000 });
    };
    const clean = gate(join(d, "clean"), {});
    assert.equal(clean.status, 0, clean.stderr);
    const s = JSON.parse(clean.stdout.split("\n")[0]);
    assert.equal(s.allow_set.train_sets, 1);
    assert.equal(s.exam_side.prefreeze_tasks, 1);
    assert.equal(s.hits, 0);
    const hit = gate(join(d, "hit"), { sections: { ...SECTIONS, "c-rule.md": "6. **Test.** When the glass lid jams halfway, stop.\n" } });
    assert.equal(hit.status, 3, hit.stderr);
    assert.match(hit.stdout, /"hits":1,"hits_by_kind":\{"sealed":1\}/);
    assert.ok(!/T995|glass|jams/.test(hit.stdout + hit.stderr), "the gate prints counts only");
    const few = gate(join(d, "few"), {}, ["--min-train-sets", "2"]);
    assert.equal(few.status, 1);
    assert.match(few.stderr, /fewer than --min-train-sets 2/);
    rmSync(join(run, "rounds", "g0-x", "night", "workspace"), { recursive: true });
    rmSync(join(d, "cache"), { recursive: true, force: true });
    const pruned = gate(join(d, "pruned"), {});
    assert.equal(pruned.status, 1);
    assert.match(pruned.stderr, /had a night but their train shift logs are gone/);
  } finally {
    if (prev === undefined) delete process.env.JH_TASKS_DIR;
    else process.env.JH_TASKS_DIR = prev;
    rmSync(d, { recursive: true, force: true });
  }
});
