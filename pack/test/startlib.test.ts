// D78: a candidate's start library (exam key `start_library`, lineage 4+). The key freezes stage/startlib.py into the
// exam digest; without it (lineages 2-3) the frozen set, the harness domain and every digest are what they were.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, harnessFiles, HARNESS_FILES, noveltyProblems, REPO, startLibraryFiles, startLibraryOn } from "../pack.ts";

const exam = (n: number) => readExam(n);
const noKey = (n: number) => { const { start_library: _s, ...e } = exam(n); return e; };
const STARTLIB = join(REPO, "stage/startlib.py");

test("D78: lineage 4 pre-registers the key exactly as D78 says; lineages 2-3 have none", { skip: examSkip(3, 4) }, () => {
  const k = exam(4).start_library;
  assert.deepEqual(Object.keys(k).sort(), ["choices", "required"]);
  assert.deepEqual(k.required, { choice: "hybrid-rs", gen: 1 });
  assert.deepEqual(Object.keys(k.choices), ["hybrid-rs"]);
  assert.equal(k.choices["hybrid-rs"].library, "hybrid-rs");
  assert.match(k.choices["hybrid-rs"].library_sha, /^([0-9a-f]{16})?$/);
  for (const n of [2, 3]) {
    assert.equal(exam(n).start_library, undefined, `lineage ${n}`);
    assert.equal(startLibraryOn(exam(n)), false);
    assert.deepEqual(startLibraryFiles(exam(n)), []);
  }
});

test("D78: no key, no change: lineages 2-3 freeze exactly what they did; the key adds stage/startlib.py", { skip: examSkip(3, 4) }, () => {
  for (const n of [2, 3]) {
    assert.ok(!frozenFiles(exam(n), "/lab").includes(STARTLIB), `lineage ${n}`);
    assert.deepEqual(frozenFiles(exam(n), "/lab"), frozenFiles(noKey(n), "/lab"));
  }
  for (const n of [3, 4]) {
    const before = frozenFiles(noKey(n), "/lab");
    const after = frozenFiles({ ...noKey(n), start_library: exam(4).start_library }, "/lab");
    assert.deepEqual([...after].sort(), [...before, STARTLIB].sort(), `lineage ${n}`);
  }
  assert.ok(frozenFiles(exam(4), "/lab").includes(STARTLIB));
});

// The core's exam digest of lineage 3 (digest_paths relative: checkout-independent) as it runs now. It hashes the lab
// tree's frozen files too, so it is checked only where that tree is (the devbox; not CI).
test("D78: lineage 3's exam digest is unchanged (e25720155a3f6551)", { skip: examSkip(3) || !existsSync(`/data/jane-hegemon/lab/${exam(3).lab_commit}`) }, () => {
  const core = join(realpathSync(join(REPO, "..", "hegemon")), "core", "cli.ts");   // the cli runs only by its real path
  const out = execFileSync(process.execPath, [core, "domains", "--pack", join(REPO, "pack")], {
    env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(REPO, "pack", "exams", "lineage-3.json") }, timeout: 120_000, encoding: "utf8",
  });
  // Frozen-file edits after lineage 3 ended move the digest HEAD recomputes (D98's note), never its behaviour:
  // - D81: lineage 5's boundary patch (stage/exam.py SPLIT_PAGES, at the 4 -> 5 boundary): 8f1ca15166a49c09
  //   (e25720155a3f6551 reproduces at any commit before it);
  // - b7a3537 (D99 force sensing: stage/round.py _look calls stage/touchspec.py, keyed on exam `era`; lineage 3 has
  //   none): e4b76ff7d4093b8b;
  // - D99 note 2: lineage 9's boundary patch (stage/exam.py pages 966000-968999, at the 8 -> 9 boundary): 7bb227ff3fccd5f0;
  // - D103 (421650e: the opt-in `actuators` key in sim/mujoco/{backend,model,serve}.py, frozen by lineage 3's `routing`;
  //   default "ideal" = the model exactly as before): 71894d58fe17e25e without note 2's patch, 73ba584d042c6995 with it;
  // - D110: lineage 10's boundary patch (cde18cb3, at the 9 -> 10 boundary) adds 3 words to veil/vocabulary.txt, the `veil`
  //   instrument domain of every exam (that file alone moves it): 1000fde6facd3673. 73ba584d042c6995 verifies at 7d0bc680
  //   (= cde18cb3^).
  // - L12 boundary (l12-boundary, jh-l12-force's touch record): floor/hook.py, frozen in every exam, gains `_touch_keys`
  //   (a no-op without the exam key touch_record): a5730951e5aef9aa (1000fde6facd3673 verifies with main's floor/hook.py).
  // - L12 -> L13 gap (jh-l13-suite-ids-frozen): floor/escalation.py FT_TID_RE widened to 4-digit ids (T\d{3} -> T\d{3,4};
  //   that file alone moves lineage 3's value): ffc3a5659fae2a50 (jh-l13-gapfix, measured with core/cli.ts domains);
  //   a5730951e5aef9aa verifies at c6d5e83e (the merge chain just before ids-frozen); then lineage 13's boundary patch
  //   (stage/exam.py dev page 969000, applied at the 12 -> 13 boundary): 14f03f6d58effc10.
  const ex = readFileSync(join(REPO, "stage", "exam.py"), "utf8");
  const l12 = readFileSync(join(REPO, "floor", "hook.py"), "utf8").includes("def _touch_keys(");
  const idsf = readFileSync(join(REPO, "floor", "escalation.py"), "utf8").includes("T\\d{3,4}");
  const p13 = ex.includes("969000");
  const touch = readFileSync(join(REPO, "stage", "round.py"), "utf8").includes("touchspec");
  const act = readFileSync(join(REPO, "sim", "mujoco", "model.py"), "utf8").includes("RECORDED_CEILING");
  const p9 = ex.includes("966000");
  const d110 = /^\\bpxr\\b$/m.test(readFileSync(join(REPO, "veil", "vocabulary.txt"), "utf8"));
  const want = !ex.includes("SPLIT_PAGES") ? "e25720155a3f6551" : !touch ? "8f1ca15166a49c09"
    : act ? (p9 ? (d110 ? (l12 ? (idsf ? (p13 ? "14f03f6d58effc10" : "ffc3a5659fae2a50") : "a5730951e5aef9aa") : "1000fde6facd3673") : "73ba584d042c6995") : "71894d58fe17e25e")
      : p9 ? "7bb227ff3fccd5f0" : "e4b76ff7d4093b8b";
  assert.equal((/exam ([0-9a-f]{16})/.exec(out) ?? [])[1], want);
});

test("D78: the harness domain of lineages 2-3 is the four files, unchanged", { skip: examSkip(3) }, () => {
  for (const n of [2, 3]) assert.deepEqual(harnessFiles(exam(n)), HARNESS_FILES);
});

// ---------------------------------------------------------------- phase 2: the required candidate, lint, ledger, dossier
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { areaOf, fileDiffs } from "../components.ts";
import { F_NEED_MESSAGE } from "../fsteer.ts";
import {
  _resetNoveltyDraft, carriedChoices, changeSet, HYBRID2_RATIONALE, HYBRID_RATIONALE, layerOf, lintCandidate, noveltyLint, requiredStartLibrary,
  START_LIBRARY, startChoice, startLibraryDossier, veilHits,
} from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const SHA = "0123456789abcdef";
const KEY = (sha = SHA) => ({ choices: { "hybrid-rs": { jane_lib: "5079e1d8cdda80a056474e719cb9345d70acd2c4", library: "hybrid-rs", library_sha: sha } },
  required: { choice: "hybrid-rs", gen: 1 } });
const HYB = `${JSON.stringify({ start: "hybrid-rs" })}\n`;
const CHAMP = Object.fromEntries(HARNESS_FILES.map((f) => [f, readFileSync(join(REPO, "jane", f), "utf8")]));
const ready = () => null;

test("D78: start-library.json is a harness file only with the key; L4's harness domain carries it", { skip: examSkip(4) }, () => {
  assert.deepEqual(harnessFiles(exam(4)), [...harnessFiles(noKey(4)), START_LIBRARY]);
  assert.ok(!harnessFiles(noKey(4)).includes(START_LIBRARY));
});

test("D78 lint: only an exam choice whose package is pinned, in a lineage with a Rust night", () => {
  const f = { [START_LIBRARY]: HYB };
  assert.match(lintCandidate(f)[0], /no start libraries/);
  assert.match(lintCandidate(f, { startLibrary: KEY(""), rustNight: true })[0], /not built yet/);
  assert.match(lintCandidate(f, { startLibrary: KEY(), rustNight: false })[0], /compiled library/);
  assert.deepEqual(lintCandidate(f, { startLibrary: KEY(), rustNight: true }), []);
  assert.match(lintCandidate({ [START_LIBRARY]: '{"start": "other-rs"}' }, { startLibrary: KEY(), rustNight: true })[0], /not one of/);
  assert.match(lintCandidate({ [START_LIBRARY]: '{"start": "hybrid-rs", "x": 1}' }, { startLibrary: KEY(), rustNight: true })[0], /want exactly/);
  assert.equal(startChoice(HYB), "hybrid-rs");
  assert.equal(startChoice("{"), null);
});

test("D78: its own D51 layer and D62 area; with a skill change it is a combination", () => {
  assert.equal(layerOf(changeSet({ [START_LIBRARY]: HYB }, CHAMP)), "start-library");
  assert.equal(layerOf(changeSet({ [START_LIBRARY]: HYB, "skills/crystallizer/SKILL.md": "# new\n" }, CHAMP)), "combo");
  assert.equal(areaOf(START_LIBRARY), "start-library");
  const d = fileDiffs({ ...CHAMP, [START_LIBRARY]: HYB }, CHAMP);
  assert.deepEqual(d.map((x) => [x.file, x.adds]), [[START_LIBRARY, ['start="hybrid-rs"']]]);
});

function runWith(gens: Record<number, Record<string, Record<string, string>>>, voided: string[] = []): string {
  const run = mkdtempSync(join(tmpdir(), "jh-sl-run-"));
  for (const [g, cands] of Object.entries(gens)) {
    for (const [id, files] of Object.entries(cands)) {
      for (const [p, t] of Object.entries(files)) {
        mkdirSync(join(run, "gens", `gen-${g}`, "cands", id, p, ".."), { recursive: true });
        writeFileSync(join(run, "gens", `gen-${g}`, "cands", id, p), t);
      }
    }
  }
  for (const id of voided) {
    mkdirSync(join(run, "rounds", id), { recursive: true });
    writeFileSync(join(run, "rounds", id, "instrument-void.json"), "{}");
  }
  return run;
}

test("D78 requiredDrafts: gen >= required, pinned and ready, champion without it, never carried before; else none", () => {
  const e = { start_library: KEY() };
  const empty = runWith({});
  try {
    const r = requiredStartLibrary(e, 1, CHAMP, empty, ready);
    assert.equal(r.draft?.label, "hybrid-start-library");
    assert.deepEqual(r.draft?.files, { ...CHAMP, [START_LIBRARY]: HYB });   // the champion's files plus the file, nothing else
    assert.equal(r.draft?.rationale, HYBRID_RATIONALE);
    assert.equal(requiredStartLibrary({}, 1, CHAMP, empty, ready).draft, null);
    assert.equal(requiredStartLibrary({ start_library: { choices: KEY().choices } }, 1, CHAMP, empty, ready).draft, null);
    assert.equal(requiredStartLibrary(e, 0, CHAMP, empty, ready).draft, null);
    assert.match(requiredStartLibrary({ start_library: KEY("") }, 1, CHAMP, empty, ready).why, /not built/);
    assert.match(requiredStartLibrary(e, 1, CHAMP, empty, () => "its package is missing").why, /not ready: its package is missing/);
    // not ready at gen 1: the first later generation carries it
    assert.ok(requiredStartLibrary(e, 3, CHAMP, empty, ready).draft);
    assert.match(requiredStartLibrary(e, 2, { ...CHAMP, [START_LIBRARY]: HYB }, empty, ready).why, /champion already/);
  } finally {
    rmSync(empty, { recursive: true, force: true });
  }
  const carried = runWith({ 1: { "g1-hyb": { ...CHAMP, [START_LIBRARY]: HYB }, "g1-other": CHAMP } });
  const voidRun = runWith({ 1: { "g1-hyb": { ...CHAMP, [START_LIBRARY]: HYB } } }, ["g1-hyb"]);
  try {
    assert.deepEqual([...carriedChoices(carried, 2)], ["hybrid-rs"]);
    assert.deepEqual([...carriedChoices(carried, 1)], []);   // only earlier generations
    assert.match(requiredStartLibrary(e, 2, CHAMP, carried, ready).why, /already carried/);
    assert.ok(requiredStartLibrary(e, 2, CHAMP, voidRun, ready).draft, "a voided round never measured it: carried again");
  } finally {
    rmSync(carried, { recursive: true, force: true });
    rmSync(voidRun, { recursive: true, force: true });
  }
});

test("D78: the rationale and the dossier lines keep the Veil's words, task ids and reserved numbers out", () => {
  const draft = requiredStartLibrary({ start_library: KEY() }, 1, CHAMP, "/nonexistent", ready).draft;
  const texts = [HYBRID_RATIONALE, ...startLibraryDossier({ start_library: KEY() }, CHAMP, draft, 3),
    ...startLibraryDossier({ start_library: KEY() }, { ...CHAMP, [START_LIBRARY]: HYB }, null, 3)];
  for (const t of texts) {
    assert.deepEqual(veilHits("jane/x.md", t), [], t);
    assert.ok(!/\bT\d{3,4}\b|(?<![\w.])9\d{5}(?!\w)/.test(t), t);
  }
  const d = startLibraryDossier({ start_library: KEY() }, CHAMP, draft, 3).join("\n");
  assert.match(d, /One slot of this generation is already taken: the hybrid-rs start library/);
  assert.match(d, /takes one of the 3 slots: draft the other 2/);
  assert.match(d, /first-time \(F\) candidate/);
  assert.match(startLibraryDossier({ start_library: KEY() }, { ...CHAMP, [START_LIBRARY]: HYB }, null, 3).join("\n"), /every candidate keeps it/);
  assert.match(d, /Only a retried untested component may ride on it/);
  assert.match(d, /hand checker's retraining/);
  assert.ok(!/rides on it/.test(startLibraryDossier({ start_library: KEY() }, { ...CHAMP, [START_LIBRARY]: HYB }, null, 3).join("\n")));
  assert.deepEqual(startLibraryDossier({}, CHAMP, null, 3), []);
  // D104: with the key and no candidate put in, the dossier says what choosing a start library does (a reset)
  const none = startLibraryDossier({ start_library: KEY() }, CHAMP, null, 3).join("\n");
  assert.match(none, /Choosing a start library is a reset, not an add-on \(D104\)/);
  assert.deepEqual(veilHits("jane/x.md", none), []);
});

test("D78 lint: the required candidate is exempt (D51 knob-only, near-duplicate, D75 base-only, balance) and is the F candidate", () => {
  const req = { [START_LIBRARY]: HYB };
  const prior = [{ id: "old", label: "old", lineage: "lineage-4", gen: 1, files: { ...CHAMP, [START_LIBRARY]: HYB }, base: CHAMP }] as never;
  const baseLines = changeSet({ [START_LIBRARY]: HYB }, CHAMP);
  _resetNoveltyDraft();
  // not exempt: a drafted start-library-only candidate is refused (D78 message, near-duplicate of the earlier one)
  const plain = noveltyProblems(req, CHAMP, prior, []);
  assert.ok(plain.some((p) => /D78: a candidate that only chooses a start library/.test(p)), plain.join(" | "));
  assert.ok(plain.some((p) => /near-duplicate/.test(p)), plain.join(" | "));
  assert.match(noveltyProblems(req, CHAMP, prior, [], { baseLines })[0], /only the base's lines/);   // D75 base-only
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint(req, CHAMP, () => prior, 1000, { count: 3, firstTime: true, required: true }), []);
  // the drafter's two slots: day-side both, neither an F candidate; the required one is the F candidate and a slot
  const day = (s: string) => ({ "skills/realtime/SKILL.md": `${CHAMP["skills/realtime/SKILL.md"]}\n${s}\n${s.replace("When", "Also when")} Say it twice.\n${s.replace("When", "Before")} Name the frame that decided it.\n` });
  // the drafter answers after the draft window (a long draft): the required candidate is still in this generation's set
  const late = 1000 + 31 * 60 * 1000;
  assert.deepEqual(noveltyLint(day("When the item slips, say which finger lost it first."), CHAMP, () => [], late + 1, { count: 3, firstTime: true }), []);
  assert.deepEqual(noveltyLint(day("When the bench is cluttered, name the nearest obstacle."), CHAMP, () => [], late + 2, { count: 3, firstTime: true }), []);
  // without the required candidate the last slot must be an F candidate, and a third day-side one is refused
  _resetNoveltyDraft();
  noveltyLint(day("When the item slips, say which finger lost it first."), CHAMP, () => [], 2000, { count: 3, firstTime: true });
  noveltyLint(day("When the bench is cluttered, name the nearest obstacle."), CHAMP, () => [], 2001, { count: 3, firstTime: true });
  const third = noveltyLint(day("When a person walks by, wait two seconds."), CHAMP, () => [], 2002, { count: 3, firstTime: true });
  assert.ok(third.some((p) => p.includes("already all day-side")), third.join(" | "));
  _resetNoveltyDraft();
  noveltyLint(day("When the item slips, say which finger lost it first."), CHAMP, () => [], 3000, { count: 2, firstTime: true });
  assert.deepEqual(noveltyLint(day("When a person walks by, wait two seconds."), CHAMP, () => [], 3001, { count: 2, firstTime: true }), [F_NEED_MESSAGE]);
  _resetNoveltyDraft();
});

test("D78 pack object (subprocess, L4 exam pinned on a fake package): requiredDrafts, the harness domain, the exact exemption", { skip: examSkip(4) }, () => {
  const t = mkdtempSync(join(tmpdir(), "jh-sl-pack-"));
  try {
    const libs = join(t, "libs");
    const pkg = join(libs, "jl-seed-5079e1d8-hybrid-rs");
    mkdirSync(join(pkg, "library"), { recursive: true });
    mkdirSync(join(pkg, "models"), { recursive: true });
    writeFileSync(join(pkg, "library", "__init__.py"), "");
    writeFileSync(join(pkg, "library", "r1.py"), "# hybrid loader\n");
    const sha = execFileSync("python3", ["-c", "import sys; from stage.startlib import files_sha_full; print(files_sha_full(sys.argv[1])[:16])", pkg],
      { cwd: REPO, encoding: "utf8", timeout: 60_000 }).trim();
    const e = exam(4);
    e.start_library.choices["hybrid-rs"] = { jane_lib: "5079e1d8cdda80a056474e719cb9345d70acd2c4", library: "hybrid-rs", library_sha: sha };
    e.night = { ...e.night, library: { lang: "rust" } };
    mkdirSync(join(t, "exams"));
    writeFileSync(join(t, "exams", "lineage-4.json"), JSON.stringify(e));
    writeFileSync(join(t, "champion.json"), JSON.stringify(CHAMP));
    mkdirSync(join(t, "runs", "lineage-4"), { recursive: true });
    const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "startlib-pack.ts"), join(t, "runs", "lineage-4"), join(t, "champion.json")], {
      env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(t, "exams", "lineage-4.json"), JH_LIBS: libs, JH_RUNS: join(t, "runs"), JH_FAKE: "" },
      timeout: 120_000, encoding: "utf8",
    });
    const r = JSON.parse(out.trim().split("\n").pop()!);
    assert.ok(r.harnessArtifacts.includes(START_LIBRARY));
    assert.equal(r.required.length, 1);
    assert.equal(r.required[0].label, "hybrid-start-library");
    assert.deepEqual(r.required[0].changed, { [START_LIBRARY]: HYB });
    assert.equal(r.requiredGen0, 0);
    assert.equal(r.requiredOtherDomain, 0);
    assert.equal(r.requiredChampionHasIt, 0);
    assert.deepEqual(r.lintRequired, []);                                   // exactly the required candidate: exempt
    assert.ok(r.lintCopy.some((p: string) => p.startsWith("D78: a candidate that only chooses")), r.lintCopy.join(" | "));
    assert.deepEqual(r.lintCombo, []);                                      // a drafted combination may carry it
    assert.deepEqual(Object.keys(r.draftFields), ["combines", "merges"]); // D62 addendum: declared combinations; D92 addendum 2: the merge slot
    assert.deepEqual(r.draftFieldsOther, {});
    assert.deepEqual(r.lintComboMeta, []);
    assert.match(r.lintUnknown.join(" "), /not one of/);
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- D82: lineage 5's required start library
test("D82: lineage 5 lists hybrid-rs as lineage 4 pinned it and requires hybrid-rs-2 (the stand-in fix) in gen 1", { skip: examSkip(4, 5) }, () => {
  const k = exam(5).start_library;
  assert.deepEqual(Object.keys(k).sort(), ["choices", "required"]);
  assert.deepEqual(Object.keys(k.choices), ["hybrid-rs", "hybrid-rs-2"]);
  assert.deepEqual(k.choices["hybrid-rs"], exam(4).start_library.choices["hybrid-rs"]);
  assert.deepEqual(k.choices["hybrid-rs-2"], { jane_lib: "083a1035264f06fa9f5040da2a3f04e11d58181d", library: "hybrid-rs",
    library_sha: "f881c6c47fa3d3c6" });
  assert.deepEqual(k.required, { choice: "hybrid-rs-2", gen: 1 });
  assert.ok(frozenFiles(exam(5), "/lab").includes(STARTLIB));
  const empty = runWith({});
  try {
    const r = requiredStartLibrary(exam(5), 1, CHAMP, empty, ready);
    assert.equal(r.draft?.label, "hybrid-start-library-2");
    assert.equal(r.draft?.rationale, HYBRID2_RATIONALE);
    assert.deepEqual(r.draft?.files, { ...CHAMP, [START_LIBRARY]: `${JSON.stringify({ start: "hybrid-rs-2" })}\n` });
    assert.equal(requiredStartLibrary(exam(5), 1, { ...CHAMP, [START_LIBRARY]: '{"start": "hybrid-rs-2"}\n' }, empty, ready).draft, null);
    const f = { [START_LIBRARY]: '{"start": "hybrid-rs-2"}\n' };
    assert.deepEqual(lintCandidate(f, { startLibrary: exam(5).start_library, rustNight: true }), []);
    assert.deepEqual(lintCandidate({ [START_LIBRARY]: HYB }, { startLibrary: exam(5).start_library, rustNight: true }), []);
    const lines = startLibraryDossier(exam(5), CHAMP, r.draft, 3);
    for (const t of [HYBRID2_RATIONALE, ...lines]) {
      assert.deepEqual(veilHits("jane/x.md", t), [], t);
      assert.ok(!/\bT\d{3,4}\b|(?<![\w.])9\d{5}(?!\w)/.test(t), t);
      assert.ok(!/STANDIN_MEASURED/.test(t), "the measured numbers are filled in");
    }
    assert.match(lines.join("\n"), /One slot of this generation is already taken: the hybrid-rs-2 start library/);
    assert.match(lines.join("\n"), /one generic fix/);
  } finally {
    rmSync(empty, { recursive: true, force: true });
  }
});
