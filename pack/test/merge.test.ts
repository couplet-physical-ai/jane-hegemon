// D92 addendum 2 (overseer ruling, Nov 22): a carried rig-voided candidate whose files conflict with the current champion
// is 3-way merged first (git merge-file); when hunks still conflict, the drafter's first slot rebuilds it merged onto the
// champion's change (`merges: "<id>"`), linted as a merge (a)-(d), never as a near-duplicate; waived after 4 misses.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { buildLedger, ledgerJson, ledgerMarkdown } from "../components.ts";
import {
  _resetNoveltyDraft, carriedBefore, carriedDrafts, carriedRounds, carryDossier, conflictHunks, currentChampionId, HARNESS_FILES,
  MERGE_MISSES_MAX, MERGES_FIELD_DOC, mergeFile3, mergeMissesMax, mergeNeedMessage, mergeProblems, mergeSlotState, noveltyLint,
  pendMerge, priorCandidates, REPO, START_LIBRARY, unifiedDiff, veilHits,
} from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

type Files = Record<string, string>;
const SK = "skills/crystallizer/SKILL.md";
const RC = "skills/crystallizer/recipe.json";
const RT = "skills/realtime/SKILL.md";
const ST = "settings.json";
const JANE: Files = Object.fromEntries(HARNESS_FILES.map((f) => [f, readFileSync(join(REPO, "pack", "test", "fixtures", "jane-l7-seed", f), "utf8")]));
// the base champion: Jane's files with a night time plan (the pack's time-plan check wants one in a night-layer candidate)
const BASE: Files = { ...JANE, [SK]: `${JANE[SK]}\n## Night time plan\n\n- training: none (10 min max); the rehearsal starts at minute 40\n` };
const RULE = "- **No committing or pushing.** Lab ops reviews and ships the library you leave in place.";
const TOP = "## What you may read";
assert.ok(BASE[SK].includes(RULE) && BASE[SK].includes(TOP) && BASE[RC].includes('"full_set_frac": 1.0'));

// the carried candidate V: rewrites the rule line (two lines of it), appends its mechanism, changes the recipe
const V_RULE = "- **No committing or pushing; every rung carries code.** A rung that only labels a failure is no fix.\n" +
  "- **Geometry before timing.** When a rung fails twice, change the seat, the yaw or the arm before the timing.";
const MECH = "\n## Rung code\n\nWhen a rung fails, write recovery code that moves the seat by the lip's height.\n" +
  "When the item is turned, set the approach yaw to the observed yaw.\nWhen the item sits under another, clear the top item first.\n" +
  "When the reach fails, try the other arm before the other approach.\n";
const V: Files = { ...BASE, [SK]: `${BASE[SK].replace(RULE, V_RULE)}${MECH}`, [RC]: BASE[RC].replace('"full_set_frac": 1.0', '"full_set_frac": 0.5') };
// the champion's own change near the top (far from V's): merges cleanly with V
const C_TOP = `${TOP}\n\nBefore you read, list the three groups the floor lost most orders to yesterday.\nKeep that list open all night.\n`;
const C_CLEAN: Files = { ...BASE, [SK]: BASE[SK].replace(`${TOP}\n`, C_TOP) };
// the champion's change at V's rule line too: conflicting hunks
const C_RULE = "- **No committing or pushing.** Lab ops reviews the library you leave in place and ships it after the morning check.\n" +
  "- **A step chooser, sure or silent.** Learn the step from the typed decisions, and stay silent where the rows disagree.";
const C: Files = { ...C_CLEAN, [SK]: C_CLEAN[SK].replace(RULE, C_RULE) };
// a good merge M: the champion's file with V's rule lines after the champion's, V's mechanism appended, V's recipe
const M: Files = { ...C, [SK]: `${C[SK].replace(C_RULE, `${C_RULE}\n${V_RULE}`)}${MECH}`, [RC]: V[RC] };
const REASON = "both nights SIGKILLed at 553 s / 621 s by the 3G night memory slice (agent rc -9; rig defect fixed by D92): never measured";
const ROUND = "g3-9bda000000000001";
const LABEL = "combo-every-rung-carries-code";
const COMBINES = ["l4/g2/a/crystallizer-skill", "l2/g2/b/crystallizer-skill"];
const diffOf = (f: Files, base: Files = C): Files => Object.fromEntries(Object.entries(f).filter(([p, t]) => base[p] !== t));

function put(dir: string, files: Files): void {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
}

/** A run dir: gen 1's champion g1-base (BASE), gen 3 drafted against it (dossier heading), the voided candidate ROUND of
 * gen 3 with a carry ruling for gen 4, and two gen-3 candidates that may be promoted: g3-cad1... (C) and g3-clean... */
function runWith(extra?: (run: string) => void, ruling = true): string {
  const run = mkdtempSync(join(tmpdir(), "jh-merge-run-"));
  put(join(run, "gens", "gen-1", "cands", "g1-base"), { ...BASE, "candidate.json": JSON.stringify({ id: "g1-base", label: "base" }) });
  mkdirSync(join(run, "gens", "gen-3"), { recursive: true });
  writeFileSync(join(run, "gens", "gen-3", "dossier.md"), '## Champion g1-base "base" (since gen 1)\n\nDev objective 0.9.\n');
  put(join(run, "gens", "gen-3", "cands", ROUND), { ...V, "candidate.json": JSON.stringify({ combines: COMBINES, id: ROUND, label: LABEL,
    rationale: "Combination (D62), night layer. The original hypothesis.", changed: [SK, RC] }) });
  put(join(run, "gens", "gen-3", "cands", "g3-cad1000000000001"), { ...C, "candidate.json": JSON.stringify({ id: "g3-cad1000000000001", label: "step-chooser" }) });
  put(join(run, "gens", "gen-3", "cands", "g3-c1ea000000000001"), { ...C_CLEAN, "candidate.json": JSON.stringify({ id: "g3-c1ea000000000001", label: "top-list" }) });
  if (ruling) {
    put(join(run, "rounds", ROUND), { "instrument-void.json": JSON.stringify({ reason: REASON, by: "hegemon", ts: "2026-11-22T15:43:20Z",
      decision: "D92", carry: { gen: 4, why: "a slot next generation" } }) });
  }
  extra?.(run);
  return run;
}
const withRun = (f: (run: string) => void, extra?: (run: string) => void, ruling = true) => {
  const run = runWith(extra, ruling);
  try {
    f(run);
  } finally {
    rmSync(run, { recursive: true, force: true });
  }
};
const slotOf = (run: string) => {
  const c = carriedDrafts(4, C, run, 2, { log: false, merge: true });
  assert.equal(c.merges?.length, 1);
  return c.merges![0];
};

test("D92 merge: a clean 3-way merge carries the candidate as a required draft with the merged files", () => {
  withRun((run) => {
    const c = carriedDrafts(4, C_CLEAN, run, 2, { log: false, merge: true });
    assert.deepEqual(c.conflicts, []);
    assert.equal(c.merges, undefined);
    assert.equal(c.drafts.length, 1);
    const d = c.drafts[0];
    // the champion's line near the top and every one of V's changes, in one file; V's recipe; the rest the champion's
    const merged = mergeFile3(C_CLEAN[SK], BASE[SK], V[SK]);
    assert.equal(merged?.conflicts, 0);
    assert.deepEqual(d.files, { ...C_CLEAN, [SK]: merged!.text, [RC]: V[RC] });
    assert.ok(d.files[SK].includes(C_TOP) && d.files[SK].includes(V_RULE) && d.files[SK].endsWith(MECH));
    assert.deepEqual(d.merged, [SK]);
    // the champion's id: found by its files (no gen-4 dossier, no state.json); `championId` wins
    assert.ok(d.rationale.includes("Unchanged from generation 3 except 3-way merged onto champion g3-c1ea000000000001, no conflicting " +
      "hunks (skills/crystallizer/SKILL.md; every other file rebased).\n\nCombination (D62)"), d.rationale);
    assert.match(carriedDrafts(4, C_CLEAN, run, 2, { log: false, merge: true, championId: "g9-x" }).drafts[0].rationale,
      /3-way merged onto champion g9-x, no conflicting hunks/);
    assert.equal(currentChampionId(run, 4, C_CLEAN), "g3-c1ea000000000001");
    assert.equal(currentChampionId(run, 4, { ...C_CLEAN, [RT]: "x" }), null);
    // lint-exempt as today: the same rule as any required draft (merge on or off, the same draft)
    assert.deepEqual(carriedDrafts(4, C_CLEAN, run, 2, { log: false }).drafts, c.drafts);
    const lines = carryDossier(c, 3, 1).join("\n");
    assert.match(lines, /unchanged except merged onto the current champion \(skills\/crystallizer\/SKILL\.md: both changed different passages\)/);
    assert.deepEqual(veilHits("jane/x.md", lines), []);
  });
});

test("D92 merge: conflicting hunks -> the merge slot (no draft) with its dossier section; a non-merge first draft is refused", () => {
  withRun((run) => {
    const c = carriedDrafts(4, C, run, 2, { log: false, merge: true });
    assert.deepEqual(c.drafts, []);
    assert.deepEqual(c.conflicts, []);
    assert.match(c.skipped[0].why, /^conflict: it and the current champion both changed skills\/crystallizer\/SKILL\.md .*conflicting hunk\(s\) in a 3-way merge: the drafter's merge slot/);
    const m = c.merges![0];
    assert.deepEqual([m.round, m.gen, m.label, m.baseId, m.championId], [ROUND, 3, LABEL, "g1-base", "g3-cad1000000000001"]);
    assert.deepEqual(m.conflicts, [SK]);
    assert.ok(m.hunks >= 1);
    assert.equal(m.rebased[RC], V[RC]);
    assert.deepEqual([...carriedRounds(run, 4, [m.round])], [ROUND]);        // the voided list leaves it out
    // merge off (the soft ask of 9180b82, unchanged)
    const soft = carriedDrafts(4, C, run, 2, { log: false });
    assert.deepEqual(soft.conflicts, [{ round: ROUND, gen: 3, label: LABEL, files: [SK] }]);
    assert.equal(soft.merges, undefined);
    assert.match(carryDossier(soft, 3, 0).join("\n"), /## A voided mechanism to build again \(D92\)/);
    // the dossier section: label, id, reason, the instruction, V's diff, the champion's diff, the conflicting hunks
    const lines = carryDossier(c, 3, 0).join("\n");
    assert.match(lines, new RegExp(`## The first of your slots is a merge \\(D92\\): ${LABEL}`));
    assert.ok(lines.includes(`${LABEL} (${ROUND}) was voided for a rig defect in generation 3 (both nights SIGKILLed at 553 s / 621 s by ` +
      "the 3G night memory slice)"));
    assert.ok(lines.includes("One of your slots, the first you draft, must be this merge. Start from the champion's files, keep every " +
      "change the champion made, and add the carried mechanism. Where both touched the same passage, combine them so both behaviours " +
      `hold. Declare it with the field \`merges: "${ROUND}"\`. Leave start-library.json and files neither touched alone. Draft your ` +
      "other slots as usual."));
    assert.match(lines, /It is one of your 3 slots; the other 2 are each a different mechanism/);
    assert.ok(lines.includes(`--- g1-base/${SK}\n+++ ${ROUND}/${SK}`) && lines.includes(`--- g1-base/${RC}\n+++ ${ROUND}/${RC}`));
    for (const l of V_RULE.split("\n")) assert.ok(lines.includes(`+${l}`), l);
    for (const l of MECH.split("\n").filter(Boolean)) assert.ok(lines.includes(`+${l}`), l);
    assert.ok(lines.includes(`--- g1-base/${SK}\n+++ g3-cad1000000000001/${SK}`));
    for (const l of C_RULE.split("\n")) assert.ok(lines.includes(`+${l}`), l);
    assert.ok(lines.includes(`<<<<<<< champion g3-cad1000000000001\n${C_RULE}\n=======\n${V_RULE}\n>>>>>>> carried ${ROUND}`), lines);
    assert.match(lines, new RegExp(`### The conflicting passages \\(${m.hunks}\\)`));
    assert.deepEqual(veilHits("jane/x.md", lines), [], "the Veil's words stay out (the synthetic files are clean)");
    assert.ok(!/\bseeds?\b/i.test(lines));
    // the lint: no slot before the merge, whatever it is
    _resetNoveltyDraft();
    pendMerge(m, C, 3, { generation: 4, runDir: run });
    const day = { [RT]: `${C[RT]}\nWhen a person stands in the aisle, wait until they step away before reaching.\n` };
    const p = noveltyLint(day, C, () => [], 1000, { count: 3 });
    assert.equal(p[0], mergeNeedMessage(m));
    assert.match(p[0], new RegExp(`no slot is accepted before this generation's merge of the carried candidate ${ROUND}`));
    assert.match(p[0], new RegExp(`merges: "${ROUND}"`));
    assert.match(noveltyLint(day, C, () => [], 1001, { count: 3, merges: "g3-other" })[0], /merges names "g3-other", but the merge this generation asks for is of g3-9bda/);
    assert.deepEqual(mergeSlotState(), { round: ROUND, misses: 2, accepted: false, waived: false, max: 4 });
    // a stray `merges` where no merge is asked for is refused
    _resetNoveltyDraft();
    assert.match(noveltyLint(day, C, () => [], 2000, { count: 3, merges: ROUND })[0], /this generation asks for no merge/);
    _resetNoveltyDraft();
  });
});

test("D92 merge: a good merge passes and its D51 near-duplicate is ignored; it counts as a slot, never as the combination", () => {
  withRun((run) => {
    const m = slotOf(run);
    assert.deepEqual(mergeProblems(diffOf(M), C, m), []);
    // a prior candidate with the merge's very lines (as the carried candidate would be without its carry ruling)
    const prior = () => [{ id: "g3-copy0000000001", label: "same-lines", lineage: "lineage-x", gen: 3, files: M, base: C }];
    _resetNoveltyDraft();
    const asNew = noveltyLint(diffOf(M), C, prior, 1000, { count: 3 });
    assert.ok(asNew.some((x) => /D51: near-duplicate of an earlier candidate "same-lines"/.test(x)), asNew.join(" | "));
    _resetNoveltyDraft();
    pendMerge(m, C, 3, { generation: 4, runDir: run });
    assert.deepEqual(noveltyLint(diffOf(M), C, prior, 2000, { count: 3, merges: ROUND, firstTime: true }), []);
    assert.equal(mergeSlotState()?.accepted, true);
    // after it: a second merge declaration is refused, a copy of it is this generation's near-duplicate, another slot is fine
    assert.match(noveltyLint(diffOf(M), C, () => [], 2001, { count: 3, merges: ROUND })[0], /merge of g3-9bda000000000001 is already accepted/);
    assert.ok(noveltyLint(diffOf(M), C, () => [], 2002, { count: 3 }).some((x) => /near-duplicate of this generation's candidate #1/.test(x)));
    const day = (s: string) => ({ [RT]: `${C[RT]}\n${s}\n${s.replace("When", "Also when")} Say it twice.\n${s.replace("When", "Before")} Name the frame that decided it.\n` });
    assert.deepEqual(noveltyLint(day("When the item slips, say which finger lost it first."), C, () => [], 2003, { count: 3, firstTime: true }), []);
    // the merge is a slot but not the F candidate: the last slot is still asked to be one (first-time steering, as today)
    const last = noveltyLint(day("When a person walks by, wait two seconds."), C, () => [], 2004, { count: 3, firstTime: true });
    assert.match(last.join(" "), /First-time steering/);
    // past the draft window the merge is still in the set
    _resetNoveltyDraft();
    pendMerge(m, C, 3, { generation: 4, runDir: run });
    assert.deepEqual(noveltyLint(diffOf(M), C, () => [], 3000, { count: 3, merges: [ROUND] }), []);   // a one-element list is fine
    assert.ok(noveltyLint(diffOf(M), C, () => [], 3000 + 31 * 60 * 1000, { count: 3 }).some((x) => /candidate #1/.test(x)));
    _resetNoveltyDraft();
  });
});

test("D92 merge lint: (b) the champion's lines, (c) the carried lines, (d) other files, (a) carried-only files; percentages named", () => {
  withRun((run) => {
    const m = slotOf(run);
    // (b): V's file with the champion's top lines, but not the champion's rule lines (2 of its 4 added lines lost)
    const noChamp = { ...M, [SK]: `${C_CLEAN[SK].replace(RULE, V_RULE)}${MECH}` };
    const b = mergeProblems(diffOf(noChamp), C, m);
    assert.equal(b.length, 1);
    assert.match(b[0], /^D92 merge of g3-9bda000000000001: \(b\) skills\/crystallizer\/SKILL\.md keeps 50\.0 % of the 4 non-blank lines the champion added there \(needs >= 90 %\)/);
    assert.match(b[0], /\[measured: the champion's added lines kept 50\.0 % of 4 in skills\/crystallizer\/SKILL\.md; combo-every-rung-carries-code's added lines kept 100\.0 % of 7\]/);
    // (c): the champion's file with only V's recipe and two of its mechanism lines (2 of 7)
    const noCarried = { ...C, [SK]: `${C[SK]}\n## Rung code\n\nWhen the item is turned, set the approach yaw to the observed yaw.\n`, [RC]: V[RC] };
    const c = mergeProblems(diffOf(noCarried), C, m);
    assert.equal(c.length, 1);
    assert.match(c[0], /\(c\) skills\/crystallizer\/SKILL\.md keeps 28\.6 % of the 7 non-blank lines combo-every-rung-carries-code added there \(needs >= 70 %\)/);
    // (d): another file, or the start library
    const d1 = mergeProblems(diffOf({ ...M, [ST]: `${C[ST]}\n` }), C, m);
    assert.match(d1.join(), /\(d\) settings\.json differs from the champion's, but combo-every-rung-carries-code did not change it/);
    const withSl = { ...C, [START_LIBRARY]: '{"start": "hybrid-rs-2"}\n' };
    const m2 = { ...m, champion: withSl };
    assert.match(mergeProblems({ ...diffOf(M), [START_LIBRARY]: '{"start": "hybrid-rs"}\n' }, withSl, m2).join(), /\(d\) start-library\.json differs/);
    // (a): the recipe is the champion's, not V's
    assert.match(mergeProblems(diffOf({ ...M, [RC]: C[RC] }), C, m).join(), /\(a\) skills\/crystallizer\/recipe\.json must be exactly combo-every-rung-carries-code's version/);
    // in the lint: each one refused (and counted), then the good merge is accepted
    _resetNoveltyDraft();
    pendMerge(m, C, 3, { generation: 4, runDir: run });
    assert.match(noveltyLint(diffOf(noChamp), C, () => [], 1000, { count: 3, merges: ROUND }).join(), /\(b\)/);
    assert.match(noveltyLint(diffOf(noCarried), C, () => [], 1001, { count: 3, merges: ROUND }).join(), /\(c\)/);
    assert.equal(mergeSlotState()?.misses, 2);
    assert.deepEqual(noveltyLint(diffOf(M), C, () => [], 1002, { count: 3, merges: ROUND }), []);
    _resetNoveltyDraft();
  });
});

test("D92 merge: waived after MERGE_MISSES_MAX refused attempts (sooner with fewer slots, never past the core's last repair)", () => {
  withRun((run) => {
    const m = slotOf(run);
    assert.equal(MERGE_MISSES_MAX, 4);
    assert.deepEqual([1, 2, 3, 5].map(mergeMissesMax), [2, 4, 4, 4]);
    const day = (k: number) => ({ [RT]: `${C[RT]}\nWhen a person stands in aisle ${k}, wait until they step away before reaching.\nThen look again.\n` });
    const errors: string[] = [];
    const orig = console.error;
    console.error = (...a: unknown[]) => { errors.push(a.join(" ")); };
    try {
      _resetNoveltyDraft();
      pendMerge(m, C, 3, { generation: 4, runDir: run });
      for (let i = 0; i < 4; i += 1) assert.equal(noveltyLint(day(i), C, () => [], 1000 + i, { count: 3 })[0], mergeNeedMessage(m), `attempt ${i + 1}`);
      assert.deepEqual(noveltyLint(day(4), C, () => [], 1004, { count: 3 }), [], "the fifth attempt: waived");
      assert.equal(mergeSlotState()?.waived, true);
      assert.ok(errors.some((e) => /^carry merge waived for generation 4: 4 refused attempts at the merge of g3-9bda000000000001/.test(e)), errors.join("\n"));
      // after the waiver: a failing merge declaration is ignored (linted as usual); a good merge is still the merge
      assert.deepEqual(noveltyLint(diffOf({ ...C, [SK]: `${C[SK]}\n## Rung code\n\nWhen the item is turned, set the approach yaw to the observed yaw.\n` }), C,
        () => [], 1005, { count: 3, merges: ROUND }), []);
      assert.ok(errors.some((e) => /merges declaration is ignored after the waiver/.test(e)));
      // one drafted slot: waived after 2 (rounds 0 and 1 refuse it, round 2 accepts)
      _resetNoveltyDraft();
      pendMerge(m, C, 1, { generation: 4, runDir: run });
      assert.equal(noveltyLint(day(10), C, () => [], 2000, { count: 3 })[0], mergeNeedMessage(m));
      assert.equal(noveltyLint(day(10), C, () => [], 2001, { count: 3 })[0], mergeNeedMessage(m));
      assert.deepEqual(noveltyLint(day(10), C, () => [], 2002, { count: 3 }), []);
    } finally {
      console.error = orig;
      _resetNoveltyDraft();
    }
  });
});

test("D92 merge: with no conflict the carry is exactly 9180b82's; with no carry nothing changes", () => {
  withRun((run) => {
    // the champion is the base (exact copy) or changed other files (clean rebase): merge on and off give the same outcome
    const realtime = { ...BASE, [RT]: `${BASE[RT]}\nWhen the item slips, name the finger.\n` };
    for (const champ of [BASE, realtime]) {
      const on = carriedDrafts(4, champ, run, 2, { log: false, merge: true });
      const off = carriedDrafts(4, champ, run, 2, { log: false });
      assert.deepEqual(on, off);
      assert.ok(!("merges" in on) && on.drafts[0].merged === undefined);
      assert.ok(on.drafts[0].rationale.includes("Unchanged from generation 3 except rebased onto the current champion.\n\nCombination (D62)"));
      assert.match(carryDossier(on, 3, 1).join("\n"), /unchanged except rebased onto the current champion; you do not draft it/);
    }
    assert.deepEqual(carriedDrafts(4, BASE, run, 2, { log: false }).drafts[0].files, V);
  });
  withRun((run) => {
    assert.deepEqual(carriedDrafts(4, C, run, 2, { log: false, merge: true }), { drafts: [], conflicts: [], skipped: [] });
    _resetNoveltyDraft();
    const day = { [RT]: `${C[RT]}\nWhen a person stands in the aisle, wait until they step away before reaching.\n` };
    assert.deepEqual(noveltyLint(day, C, () => [], 1000, { count: 3 }), []);
    assert.equal(mergeSlotState(), null);
    _resetNoveltyDraft();
  }, undefined, false);
  // a merge in an earlier generation counts as its carry (never asked twice)
  withRun((run) => {
    assert.ok(!carriedBefore(run, ROUND, 4));
    put(join(run, "gens", "gen-4", "cands", "g4-merge"), { ...M, "candidate.json": JSON.stringify({ id: "g4-merge", label: "m", rationale: "r", merges: ROUND }) });
    assert.ok(carriedBefore(run, ROUND, 5));
  });
  assert.match(MERGES_FIELD_DOC, /^only for the merge slot \(D92\)/);
  assert.deepEqual(veilHits("jane/x.md", MERGES_FIELD_DOC), []);
  assert.equal(unifiedDiff("a\n", "a\n", "x", "y"), "");
  assert.deepEqual(conflictHunks("a\n<<<<<<< c\nx\n=======\ny\n>>>>>>> v\nb\n"), ["<<<<<<< c\nx\n=======\ny\n>>>>>>> v"]);
});

test("D92 merge: the ledger reads a merge as a new measurement of the carried mechanism (and never crashes on it)", () => {
  const root = mkdtempSync(join(tmpdir(), "jh-merge-ledger-"));
  try {
    const run = join(root, "lineage-3");
    put(join(run, "seed"), BASE);
    const A = { ...BASE, [SK]: `${BASE[SK]}\n## Hand checker\nLabel every logged pole frame yourself before fitting.\nCheck the checker by order before any rehearsal.\n` };
    const B = { ...BASE, [RT]: `${BASE[RT]}\nWhen the same failure repeats, let a changing routine stand.\nAsk which step changes something real before answering.\n` };
    const carried = { ...BASE, [SK]: A[SK], [RT]: B[RT] };
    const merge = { ...carried, [SK]: `${carried[SK]}When a rung fails, move the seat.\n` };
    const cand = (g: number, id: string, files: Files, meta: Record<string, unknown>) =>
      put(join(run, "gens", `gen-${g}`, "cands", id), { ...files, "candidate.json": JSON.stringify({ id, label: id, rationale: "x", ...meta }) });
    cand(1, "g1-aaaaaaaa", A, {});
    cand(1, "g1-bbbbbbbb", B, {});
    cand(2, "g2-cccccccc", carried, { combines: ["g1-aaaaaaaa", "g1-bbbbbbbb"] });
    put(join(run, "rounds", "g2-cccccccc"), { "instrument-void.json": JSON.stringify({ reason: "rig", carry: { gen: 3 } }) });
    cand(3, "g3-dddddddd", merge, { merges: "g2-cccccccc" });
    const prior = priorCandidates(root);
    assert.equal(prior.find((p) => p.id === "g3-dddddddd")?.merges, "g2-cccccccc");
    const led = buildLedger(prior, root);
    const row = led.candidates.find((c) => c.id === "g3-dddddddd");
    assert.equal(row?.merges, "g2-cccccccc");
    assert.equal(row?.kind, "combination");                        // the carried candidate's declared combination
    assert.deepEqual(led.candidates.find((c) => c.id === "g2-cccccccc")?.includes, row?.includes);
    assert.equal(led.candidates.find((c) => c.id === "g2-cccccccc")?.effect.status, "voided");
    assert.ok(JSON.parse(ledgerJson(led, "T")).candidates.some((c: { merges?: string }) => c.merges === "g2-cccccccc"));
    assert.match(ledgerMarkdown(led, "T"), /g3-dddddddd \(lineage 3 gen 3, g3-dddddddd\): combination; includes .*; merges g2-cccccccc onto its champion \(D92: a new measurement of that mechanism\)/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- the pack object end to end (subprocess)
test("D92 merge, pack object: no required draft, the dossier's merge section, `merges` in draftFields, the lint through Pack.lint", { skip: examSkip(4) }, () => {
  const t = mkdtempSync(join(tmpdir(), "jh-merge-pack-"));
  try {
    const e = readExam(4);
    e.start_library.required.gen = 99;   // no start-library candidate: the merge slot alone
    mkdirSync(join(t, "exams"));
    writeFileSync(join(t, "exams", "lineage-4.json"), JSON.stringify(e));
    writeFileSync(join(t, "champion.json"), JSON.stringify(C));
    const run = join(t, "runs", "lineage-4");
    mkdirSync(run, { recursive: true });
    put(join(run, "gens", "gen-1", "cands", "g1-base"), { ...BASE, "candidate.json": JSON.stringify({ id: "g1-base", label: "base" }) });
    mkdirSync(join(run, "gens", "gen-3"), { recursive: true });
    writeFileSync(join(run, "gens", "gen-3", "dossier.md"), '## Champion g1-base "base" (since gen 1)\n');
    put(join(run, "gens", "gen-3", "cands", ROUND), { ...V, "candidate.json": JSON.stringify({ combines: COMBINES, id: ROUND, label: LABEL,
      rationale: "Combination (D62), night layer. The original hypothesis.", changed: [SK, RC] }) });
    put(join(run, "rounds", ROUND), { "instrument-void.json": JSON.stringify({ reason: REASON, by: "hegemon", ts: "t", carry: { gen: 4 } }) });
    writeFileSync(join(t, "merge.json"), JSON.stringify(diffOf(M)));
    const out = execFileSync(process.execPath, [join(REPO, "pack", "test", "merge-pack.ts"), run, join(t, "champion.json"), "4", join(t, "merge.json"), ROUND], {
      env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(t, "exams", "lineage-4.json"), JH_RUNS: join(t, "runs"),
        JH_FAKE: "", JH_CANDIDATES: "3", JH_TIMING_EVENTS: "" },
      timeout: 120_000, encoding: "utf8",
    });
    const r = JSON.parse(out.trim().split("\n").pop()!);
    assert.deepEqual(r.required, []);
    assert.deepEqual(r.fields, ["combines", "merges"]);
    assert.match(r.dossier, new RegExp(`## The first of your slots is a merge \\(D92\\): ${LABEL}`));
    assert.ok(!r.dossier.includes(`(${ROUND}): not measured`), "the merged round is not offered for resubmission");
    assert.ok(!/## A voided mechanism to build again/.test(r.dossier));
    assert.equal(r.lintFirst[0], mergeNeedMessage({ round: ROUND, label: LABEL }));
    assert.deepEqual(r.lintMerge, []);
    assert.ok(r.lintCopy.some((p: string) => /near-duplicate of this generation's candidate #1/.test(p)), r.lintCopy.join(" | "));
    assert.deepEqual(r.lintOther, []);
    assert.match(r.log, /D92: generation 4 asks the drafter to merge "combo-every-rung-carries-code" \(round g3-9bda000000000001\) onto the current champion/);
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
});
