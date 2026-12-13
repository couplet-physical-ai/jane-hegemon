// D92 addendum: a candidate a rig defect voided, which the operator's ruling (rounds/<id>/instrument-void.json
// `carry: {gen}`) puts into generation `gen` as a required draft, rebased onto the current champion, once.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { F_NEED_MESSAGE } from "../fsteer.ts";
import {
  _internal, _resetNoveltyDraft, carriedBefore, carriedDrafts, carriedRounds, carryDossier, carryRationalePrefix, carryRuled,
  carryRulings, championFilesById, championIdAt, HARNESS_FILES, noveltyLint, noveltyProblems, pendRequired, type PriorCandidate,
  rebaseOnto, REPO, shortReason, START_LIBRARY, startLibraryDossier, takeRequired, takeRequiredDraft, veilHits, voidedRounds,
} from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

type Files = Record<string, string>;
const SK = "skills/crystallizer/SKILL.md";
const RC = "skills/crystallizer/recipe.json";
const RT = "skills/realtime/SKILL.md";
const BASE: Files = Object.fromEntries(HARNESS_FILES.map((f) => [f, readFileSync(join(REPO, "pack", "test", "fixtures", "jane-l7-seed", f), "utf8")]));
const MECH = "\n## Night time plan\n\n- training: none (10 min max)\n\nWhen a rung fails, write recovery code that moves the seat by the lip's height.\n" +
  "When the item is turned, set the approach yaw to the observed yaw.\nWhen the item sits under another, clear the top item first.\n" +
  "When the reach fails, try the other arm before the other approach.\n";
const VOIDED: Files = { ...BASE, [SK]: `${BASE[SK]}${MECH}`, [RC]: BASE[RC].replace('"full_set_frac": 1.0', '"full_set_frac": 0.5') };
const REASON = "both nights SIGKILLed at 553 s / 621 s by the 3G night memory slice (agent rc -9; rig defect fixed by D92): never measured";
const COMBINES = ["l4/g2/a/crystallizer-skill", "l2/g2/b/crystallizer-skill"];
const ROUND = "g3-9bda000000000001";

function put(dir: string, files: Files): void {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
}

/** A run dir: gen 1's champion g1-base (BASE) promoted, gen 3 drafted against it (dossier heading), the voided candidate
 * ROUND of gen 3 and its ruling. `ruling`: instrument-void.json (undefined = none). */
function runWith(opts: { ruling?: Record<string, unknown>; record?: boolean; extra?: (run: string) => void } = {}): string {
  const run = mkdtempSync(join(tmpdir(), "jh-carry-run-"));
  put(join(run, "gens", "gen-1", "cands", "g1-base"), { ...BASE, "candidate.json": JSON.stringify({ id: "g1-base", label: "base" }) });
  put(join(run, "seed"), { ...BASE, [RT]: `${BASE[RT]}\nfirst champion\n`, "candidate.json": "{}" });
  mkdirSync(join(run, "gens", "gen-3"), { recursive: true });
  writeFileSync(join(run, "gens", "gen-3", "dossier.md"), '## Champion g1-base "base" (since gen 1)\n\nDev objective 0.9.\n');
  if (opts.record) writeFileSync(join(run, "gens", "gen-3", "record.json"), JSON.stringify({ gen: 3, championBefore: "g1-base", candidates: [] }));
  put(join(run, "gens", "gen-3", "cands", ROUND), { ...VOIDED, "candidate.json": JSON.stringify({ combines: COMBINES, id: ROUND,
    label: "combo-every-rung-carries-code", rationale: "Combination (D62), night layer. The original hypothesis.", changed: [SK, RC] }) });
  if (opts.ruling) put(join(run, "rounds", ROUND), { "instrument-void.json": JSON.stringify(opts.ruling) });
  opts.extra?.(run);
  return run;
}
const RULING = (gen = 4) => ({ reason: REASON, by: "hegemon", ts: "2026-11-22T15:43:20Z", decision: "D92", carry: { gen, why: "a slot next generation" } });
const withRun = (opts: Parameters<typeof runWith>[0], f: (run: string) => void) => {
  const run = runWith(opts);
  try {
    f(run);
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
};

test("D92 carry: generation n only, the voided candidate's files exactly when the champion is its base, label and rationale", () => {
  withRun({ ruling: RULING(4) }, (run) => {
    assert.deepEqual(carryRulings(run).map((r) => [r.round, r.gen, r.carryGen]), [[ROUND, 3, 4]]);
    const c = carriedDrafts(4, BASE, run, 2, { log: false });
    assert.equal(c.drafts.length, 1);
    const d = c.drafts[0];
    assert.deepEqual(d.files, VOIDED);                                // an exact copy (candidate.json is not a file of it)
    assert.equal(d.label, "carried-combo-every-rung-carries-code");
    assert.ok(d.rationale.startsWith(`${carryRationalePrefix(ROUND)} (both nights SIGKILLed at 553 s / 621 s by the 3G night memory ` +
      "slice), its mechanism never measured. Unchanged from generation 3 except rebased onto the current champion.\n\nCombination (D62)"), d.rationale);
    assert.equal(d.fields, undefined);                                // combines kept only where the drafter may declare it
    assert.deepEqual(carriedDrafts(4, BASE, run, 2, { log: false, fields: true }).drafts[0].fields, { combines: COMBINES });
    for (const g of [3, 5]) assert.deepEqual(carriedDrafts(g, BASE, run, 2, { log: false }).drafts, [], `generation ${g}`);
  });
});

test("D92 carry: the base is gen g's champion (record.json championBefore, else gen g's dossier heading); g0 is the run's first", () => {
  withRun({ ruling: RULING() }, (run) => {
    assert.equal(championIdAt(run, 3), "g1-base");                   // from the dossier heading (verdict pending)
    assert.equal(championIdAt(run, 2), null);
    assert.deepEqual(championFilesById(run, "g1-base"), BASE);
    assert.equal(championFilesById(run, "g2-missing"), null);
    assert.equal(championFilesById(run, "g0-jane-harness-seed")?.[RT], `${BASE[RT]}\nfirst champion\n`);   // <runDir>/seed
    writeFileSync(join(run, "state.json"), JSON.stringify({ seed: { id: "g0-jane-harness-seed", dir: join(run, "gens", "gen-1", "cands", "g1-base") } }));
    assert.deepEqual(championFilesById(run, "g0-jane-harness-seed"), BASE);   // state.json's seed.dir wins
  });
  withRun({ ruling: RULING(), record: true }, (run) => {
    writeFileSync(join(run, "gens", "gen-3", "dossier.md"), '## Champion g1-other "x" (since gen 1)\n');
    assert.equal(championIdAt(run, 3), "g1-base");                   // the verdict's record wins
  });
  // a base the candidate differs from outside its recorded changes is the wrong base: not carried
  withRun({ ruling: RULING(), extra: (run) => writeFileSync(join(run, "gens", "gen-1", "cands", "g1-base", RT), "other\n") }, (run) => {
    const c = carriedDrafts(4, BASE, run, 2, { log: false });
    assert.deepEqual(c.drafts, []);
    assert.match(c.skipped[0].why, /outside its recorded changes \(skills\/realtime\/SKILL\.md\): wrong base/);
  });
});

test("D92 carry: rebased onto a newer champion (clean), identical changes taken, a conflict skips it with a dossier ask", () => {
  withRun({ ruling: RULING() }, (run) => {
    // only the champion changed the realtime skill: the carry keeps the champion's realtime skill and its own night files
    const champ = { ...BASE, [RT]: `${BASE[RT]}\nWhen the item slips, name the finger.\n`, [START_LIBRARY]: '{"start": "hybrid-rs-2"}\n' };
    const c = carriedDrafts(4, champ, run, 2, { log: false });
    assert.deepEqual(c.drafts[0].files, { ...champ, [SK]: VOIDED[SK], [RC]: VOIDED[RC] });
    assert.deepEqual(c.conflicts, []);
    // both changed the recipe identically: taken; the skill change still carries it
    const same = { ...BASE, [RC]: VOIDED[RC], [RT]: champ[RT] };
    assert.deepEqual(carriedDrafts(4, same, run, 2, { log: false }).drafts[0].files, { ...same, [SK]: VOIDED[SK] });
    // both changed the crystallizer skill, differently: a conflict, not carried, and the dossier asks for it (soft)
    const other = { ...BASE, [SK]: `${BASE[SK]}\nA different night mechanism.\n` };
    const k = carriedDrafts(4, other, run, 2, { log: false });
    assert.deepEqual(k.drafts, []);
    assert.deepEqual(k.conflicts, [{ round: ROUND, gen: 3, label: "combo-every-rung-carries-code", files: [SK] }]);
    assert.match(k.skipped[0].why, /^conflict: it and the current champion both changed skills\/crystallizer\/SKILL\.md/);
    const lines = carryDossier(k, 3, 0).join("\n");
    assert.match(lines, /## A voided mechanism to build again \(D92\): combo-every-rung-carries-code/);
    assert.match(lines, /build it again in one of your slots/);
    assert.ok(!/already taken/.test(lines));
    // the champion already holds every change of it: nothing to carry
    assert.match(carriedDrafts(4, VOIDED, run, 2, { log: false }).skipped[0].why, /changes nothing/);
  });
  assert.deepEqual(rebaseOnto({ a: "1", b: "x" }, { a: "1", b: "2" }, { a: "3", b: "2", c: "n" }), { files: { a: "3", b: "x", c: "n" }, conflicts: [] });
  assert.deepEqual(rebaseOnto({ a: "x" }, { a: "1" }, { a: "y" }), { files: {}, conflicts: ["a"] });
});

test("D92 carry: never twice; at most count - 1 required drafts; no ruling or no carry key: nothing changes", () => {
  // an earlier generation carried it (its rationale's first words): a later ruling for the same round carries nothing
  withRun({ ruling: RULING(5), extra: (run) => put(join(run, "gens", "gen-4", "cands", "g4-c"), { ...VOIDED,
    "candidate.json": JSON.stringify({ label: "carried-x", rationale: `${carryRationalePrefix(ROUND)} (x), its mechanism never measured.`, required: true }) }) }, (run) => {
    assert.ok(carriedBefore(run, ROUND, 5));
    assert.ok(!carriedBefore(run, ROUND, 4));                        // only earlier generations count
    const c = carriedDrafts(5, BASE, run, 2, { log: false });
    assert.deepEqual(c.drafts, []);
    assert.match(c.skipped[0].why, /carried it already/);
    assert.deepEqual([...carriedRounds(run, 5)], [ROUND]);           // the dossier's voided list leaves it out
  });
  // slots: the drafter keeps one (count 3: two carries; with the start library one); the rest is skipped
  const more = (run: string) => {
    for (const id of ["g3-9bda000000000002", "g3-9bda000000000003"]) {
      put(join(run, "gens", "gen-3", "cands", id), { ...VOIDED, [SK]: `${VOIDED[SK]}Mechanism ${id}.\n`,
        "candidate.json": JSON.stringify({ label: `m-${id.slice(-1)}`, rationale: "r", changed: [SK, RC] }) });
      put(join(run, "rounds", id), { "instrument-void.json": JSON.stringify(RULING()) });
    }
  };
  withRun({ ruling: RULING(), extra: more }, (run) => {
    const c = carriedDrafts(4, BASE, run, 3 - 1, { log: false });
    assert.deepEqual(c.drafts.map((d) => d.round), [ROUND, "g3-9bda000000000002"]);
    assert.match(c.skipped.map((s) => s.why).join(" "), /no slot left/);
    assert.deepEqual(carriedDrafts(4, BASE, run, 3 - 1 - 1, { log: false }).drafts.map((d) => d.round), [ROUND]);
    assert.deepEqual(carriedDrafts(4, BASE, run, 0, { log: false }).drafts, []);
  });
  withRun({}, (run) => {
    assert.deepEqual(carryRulings(run), []);
    assert.deepEqual(carriedDrafts(4, BASE, run, 2, { log: false }), { drafts: [], conflicts: [], skipped: [] });
  });
  withRun({ ruling: { reason: REASON, by: "hegemon", ts: "t" } }, (run) => {
    assert.deepEqual(carryRulings(run), []);
    assert.deepEqual(carriedDrafts(4, BASE, run, 2, { log: false }).drafts, []);
    assert.deepEqual([...carriedRounds(run, 4)], []);
    assert.deepEqual(carryRuled([{ id: ROUND, label: "x", lineage: run.split("/").pop()!, gen: 3, files: {} }], join(run, "..")), []);
  });
  withRun({ ruling: RULING() }, (run) => {
    assert.deepEqual(carryRuled([{ id: ROUND, label: "x", lineage: run.split("/").pop()!, gen: 3, files: {} }], join(run, "..")), [ROUND]);
  });
});

test("D92 lint: each required draft exempt exactly once by exact contents; a near-copy is linted; F only per fTarget", () => {
  const champ = BASE;
  const diff = (f: Files) => Object.fromEntries(Object.entries(f).filter(([p, t]) => champ[p] !== t));
  const HYB = '{"start": "hybrid-rs"}\n';
  _resetNoveltyDraft();
  pendRequired("start-library", "hybrid-start-library", { ...champ, [START_LIBRARY]: HYB }, champ);
  pendRequired("carry", "carried-x", VOIDED, champ);
  const near = { ...diff(VOIDED), [SK]: `${VOIDED[SK]}When a rung runs out, say which rung it was.\n` };
  assert.equal(takeRequiredDraft({ ...champ, ...near }, champ), null);                   // a near-copy is no required draft
  assert.equal(takeRequiredDraft({ ...champ, [SK]: VOIDED[SK] }, champ), null);          // nor a part of one
  assert.equal(takeRequiredDraft({ ...VOIDED }, { ...champ, [RT]: "other\n" }), null);   // nor one against another champion
  assert.equal(takeRequiredDraft({ ...champ, ...diff(VOIDED) }, champ)?.kind, "carry");  // either order
  assert.equal(takeRequired({ ...champ, ...diff(VOIDED) }, champ), false);               // once
  assert.ok(takeRequired({ ...champ, [START_LIBRARY]: HYB }, champ));
  assert.equal(takeRequired({ ...champ, [START_LIBRARY]: HYB }, champ), false);
  // the lint: the carry (not an F candidate: no generic lines) joins the set; the drafter's last slot must then be F
  const day = (s: string) => ({ [RT]: `${champ[RT]}\n${s}\n${s.replace("When", "Also when")} Say it twice.\n${s.replace("When", "Before")} Name the frame that decided it.\n` });
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint(diff(VOIDED), champ, () => [], 1000, { count: 3, firstTime: true, required: true, requiredF: false }), []);
  const nearP = noveltyLint(near, champ, () => [], 1001, { count: 3, firstTime: true });
  assert.ok(nearP.some((p) => /near-duplicate of this generation's candidate #1/.test(p)), nearP.join(" | "));
  // a long draft: past the window the carry is still in the set (and still not the F candidate)
  const late = 1000 + 31 * 60 * 1000;
  assert.deepEqual(noveltyLint(day("When the item slips, say which finger lost it first."), champ, () => [], late, { count: 3, firstTime: true }), []);
  assert.deepEqual(noveltyLint(day("When a person walks by, wait two seconds."), champ, () => [], late + 1, { count: 3, firstTime: true }), [F_NEED_MESSAGE]);
  // the start library stays the F candidate (D78), with a carry beside it
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint({ [START_LIBRARY]: HYB }, champ, () => [], 2000, { count: 3, firstTime: true, required: true }), []);
  assert.deepEqual(noveltyLint(diff(VOIDED), champ, () => [], 2001, { count: 3, firstTime: true, required: true, requiredF: false }), []);
  assert.deepEqual(noveltyLint(day("When the item slips, say which finger lost it first."), champ, () => [], late + 2000, { count: 3, firstTime: true }), []);
  _resetNoveltyDraft();
});

test("D92 dossier: the taken slot and the voided list; the Veil's words, task ids and reserved numbers stay out", async () => {
  withRun({ ruling: RULING() }, (run) => {
    const c = carriedDrafts(4, BASE, run, 2, { log: false });
    const lines = carryDossier(c, 3, 1).join("\n");
    assert.match(lines, /## One slot of this generation is already taken: carried-combo-every-rung-carries-code \(D92\)/);
    assert.match(lines, /carried after a rig defect voided it in generation 3/);
    assert.match(lines, /Draft the other 2 slots, each a different mechanism from it and from each other; do not resubmit it\./);
    assert.match(carryDossier(c, 3, 2).join("\n"), /Draft the other 1 slot,/);
    const conflict = carryDossier({ drafts: [], conflicts: [{ round: ROUND, gen: 3, label: "combo-x", files: [SK] }], skipped: [] }, 3, 0);
    for (const t of [...carryDossier(c, 3, 1), ...conflict, c.drafts[0].rationale.split("\n\n")[0]]) {
      assert.deepEqual(veilHits("jane/x.md", t), [], t);
      assert.ok(!/\bT\d{3,4}\b|(?<![\w.])9\d{5}(?!\w)/.test(t), t);
    }
  });
  assert.equal(shortReason(REASON), "both nights SIGKILLed at 553 s / 621 s by the 3G night memory slice");
  assert.equal(shortReason("bad lane: x"), "bad lane");
  assert.equal(shortReason(""), "no reason recorded");
  assert.ok(shortReason("x".repeat(400)).length <= 160);
  // D78's text is unchanged with only the start library; with a carry beside it, the drafter's count is right
  const KEY = { choices: { "hybrid-rs": { jane_lib: "5079e1d8cdda80a056474e719cb9345d70acd2c4", library: "hybrid-rs", library_sha: "0123456789abcdef" } },
    required: { choice: "hybrid-rs", gen: 1 } };
  const sl = { label: "hybrid-start-library", rationale: "r", files: { ...BASE, [START_LIBRARY]: '{"start": "hybrid-rs"}\n' } };
  assert.deepEqual(startLibraryDossier({ start_library: KEY }, BASE, sl, 3, 1), startLibraryDossier({ start_library: KEY }, BASE, sl, 3));
  assert.match(startLibraryDossier({ start_library: KEY }, BASE, sl, 3).join("\n"), /takes one of the 3 slots: draft the other 2,/);
  const both = startLibraryDossier({ start_library: KEY }, BASE, sl, 3, 2).join("\n");
  assert.match(both, /takes one of the 3 slots \(the operator's carried candidate below takes 1 more\): draft the other 1,/);
  assert.deepEqual(veilHits("jane/x.md", both), []);
  // the voided list: a carried round is not offered for resubmission; an uncarried one still is
  const run = runWith({ ruling: RULING() });
  try {
    const ctx = { generation: 4, domain: {} as never, champion: { id: "g1-base", label: "base", dir: run, files: BASE }, championRuns: [], memory: [], runDir: run };
    assert.match(await _internal.dossier(ctx), new RegExp(`combo-every-rung-carries-code \\(${ROUND}\\): not measured`));
    assert.ok(!(await _internal.dossier(ctx, undefined, new Set([ROUND]))).includes(ROUND));
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- the pack object end to end (subprocess)
function packRun(champion: Files, generation: number, withStartLibrary: boolean, more?: (run: string) => void, rulingGen = generation): Record<string, any> {
  const t = mkdtempSync(join(tmpdir(), "jh-carry-pack-"));
  try {
    const libs = join(t, "libs");
    const pkg = join(libs, "jl-seed-5079e1d8-hybrid-rs");
    mkdirSync(join(pkg, "library"), { recursive: true });
    mkdirSync(join(pkg, "models"), { recursive: true });
    writeFileSync(join(pkg, "library", "__init__.py"), "");
    writeFileSync(join(pkg, "library", "r1.py"), "# hybrid loader\n");
    const sha = execFileSync("python3", ["-c", "import sys; from stage.startlib import files_sha_full; print(files_sha_full(sys.argv[1])[:16])", pkg],
      { cwd: REPO, encoding: "utf8", timeout: 60_000 }).trim();
    const e = readExam(4);
    e.start_library.choices["hybrid-rs"] = { jane_lib: "5079e1d8cdda80a056474e719cb9345d70acd2c4", library: "hybrid-rs", library_sha: sha };
    e.start_library.required.gen = withStartLibrary ? 1 : 99;
    e.night = { ...e.night, library: { lang: "rust" } };
    mkdirSync(join(t, "exams"));
    writeFileSync(join(t, "exams", "lineage-4.json"), JSON.stringify(e));
    writeFileSync(join(t, "champion.json"), JSON.stringify(champion));
    const run = join(t, "runs", "lineage-4");
    mkdirSync(run, { recursive: true });
    put(join(run, "gens", "gen-1", "cands", "g1-base"), { ...BASE, "candidate.json": JSON.stringify({ id: "g1-base", label: "base" }) });
    mkdirSync(join(run, "gens", "gen-3"), { recursive: true });
    writeFileSync(join(run, "gens", "gen-3", "dossier.md"), '## Champion g1-base "base" (since gen 1)\n');
    put(join(run, "gens", "gen-3", "cands", ROUND), { ...VOIDED, "candidate.json": JSON.stringify({ combines: COMBINES, id: ROUND,
      label: "combo-every-rung-carries-code", rationale: "Combination (D62), night layer. The original hypothesis.", changed: [SK, RC] }) });
    put(join(run, "rounds", ROUND), { "instrument-void.json": JSON.stringify(RULING(rulingGen)) });
    more?.(run);
    const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "carry-pack.ts"), run, join(t, "champion.json"), String(generation)], {
      env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(t, "exams", "lineage-4.json"), JH_LIBS: libs, JH_RUNS: join(t, "runs"),
        JH_FAKE: "", JH_CANDIDATES: "3", JH_TIMING_EVENTS: "" },
      timeout: 120_000, encoding: "utf8",
    });
    return JSON.parse(out.trim().split("\n").pop()!);
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
}

test("D92 pack object: requiredDrafts puts the start library first, then the carry; each exempt once; the dossier says so", { skip: examSkip(4) }, () => {
  const r = packRun(BASE, 4, true);
  assert.deepEqual(r.required.map((d: { label: string }) => d.label), ["hybrid-start-library", "carried-combo-every-rung-carries-code"]);
  assert.deepEqual(r.required[0].changed, [START_LIBRARY]);
  assert.deepEqual(r.required[1].changed, [SK, RC].sort());
  assert.deepEqual(r.required[1].fields, { combines: COMBINES });
  assert.deepEqual(r.lintRequired, [[], []]);
  assert.ok(r.lintNear.some((p: string) => /near-duplicate of this generation's candidate #2/.test(p)), r.lintNear.join(" | "));
  assert.ok(r.lintCopy.some((p: string) => /near-duplicate of this generation's candidate #2/.test(p)), r.lintCopy.join(" | "));
  assert.match(r.dossier, /takes one of the 3 slots \(the operator's carried candidate below takes 1 more\): draft the other 1,/);
  assert.match(r.dossier, /## One slot of this generation is already taken: carried-combo-every-rung-carries-code \(D92\)/);
  assert.match(r.dossier, /Draft the other 1 slot,/);
  assert.ok(!r.dossier.includes(`(${ROUND}): not measured`), "a carried round is not offered for resubmission");
  // the champion already starts from the library (lineage 7's case): the carry alone, the drafter keeps two slots
  const champ = { ...BASE, [START_LIBRARY]: '{"start": "hybrid-rs"}\n' };
  const only = packRun(champ, 4, true, (run) => {
    for (const d of [join(run, "gens", "gen-1", "cands", "g1-base"), join(run, "gens", "gen-3", "cands", ROUND)]) writeFileSync(join(d, START_LIBRARY), champ[START_LIBRARY]);
  });
  assert.deepEqual(only.required.map((d: { label: string }) => d.label), ["carried-combo-every-rung-carries-code"]);
  assert.deepEqual(only.lintRequired, [[]]);
  assert.match(only.dossier, /Draft the other 2 slots,/);
  // a generation the ruling does not name: D78 alone, byte for byte as before
  const other = packRun(BASE, 5, true, undefined, 4);
  assert.deepEqual(other.required.map((d: { label: string }) => d.label), ["hybrid-start-library"]);
  assert.match(other.dossier, /takes one of the 3 slots: draft the other 2,/);
  assert.ok(!/\(D92\)/.test(other.dossier));
  assert.ok(other.dossier.includes(`(${ROUND}): not measured`), "an uncarried voided round may still be resubmitted");
  // no start library this generation: the carry is the only required draft
  const noSl = packRun(BASE, 4, false);
  assert.deepEqual(noSl.required.map((d: { label: string }) => d.label), ["carried-combo-every-rung-carries-code"]);
});

test("R3 (D133): a voided round, with or without a carry, or of a void generation, is exempt from the near-duplicate check", () => {
  const prior = (run: string): PriorCandidate[] => [{ id: ROUND, label: "combo-every-rung-carries-code", lineage: run.split("/").pop()!, gen: 3,
    files: VOIDED }];
  const dup = (run: string, untested: Set<string>) => noveltyProblems(VOIDED, BASE, prior(run), [], { untested })
    .some((p) => /near-duplicate/.test(p));
  withRun({}, (run) => {
    assert.deepEqual(voidedRounds(prior(run), join(run, "..")), []);
    assert.equal(dup(run, new Set(voidedRounds(prior(run), join(run, "..")))), true);
  });
  withRun({ ruling: { reason: "apparatus: a teacher leak; draft it again", by: "hegemon", ts: "t" } }, (run) => {
    assert.deepEqual(voidedRounds(prior(run), join(run, "..")), [ROUND]);
    assert.equal(dup(run, new Set(voidedRounds(prior(run), join(run, "..")))), false);
  });
  withRun({ record: true, extra: (run) => {
    const rp = join(run, "gens", "gen-3", "record.json");
    writeFileSync(rp, JSON.stringify({ ...JSON.parse(readFileSync(rp, "utf8")), void: "operator void: apparatus" }));
  } }, (run) => assert.deepEqual(voidedRounds(prior(run), join(run, "..")), [ROUND]));
  withRun({ extra: (run) => writeFileSync(join(run, "gens", "gen-3", "void.json"), JSON.stringify({ void: true })) },
    (run) => assert.deepEqual(voidedRounds(prior(run), join(run, "..")), [ROUND]));
});
