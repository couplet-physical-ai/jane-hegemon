// R2-AS4-S1 (fallback B, R2-FA3-7-A2): the one final of the static-only exam counts every sealed STATIC cell.
// Before: with the dynamics block dropped no strict part was left, the core's valid() dropped an invalid sealed static
// row silently and the final was ADOPTED (Part B `b4s`, c3f5fd36). Now buildExam gives the core its strict static parts
// (known + first_time, from the pinned public manifests) and the real hegemon finalPass fails the criterion, says
// "incomplete (n of 48 paired static cells)" / "... paired first-time cells" and does not adopt. The faults are made in
// the arm's rows as the evaluator returns them (the pack's evaluate = stage.round eval stdout after _do_eval); the
// stage's own report line on the same rows is stage/tests/test_static_complete.py.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { climb, finalPass, makeContext } from "../../../hegemon/core/loop.ts";
import type { Pack, RunScore } from "../../../hegemon/core/pack.ts";
import { scriptedModel } from "../../../hegemon/core/drafter.ts";
import * as P from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

// a namespace import, so this file also RUNS (and fails on its assertions, not on an import) on the unpatched pack
const { buildExam, promotionFor, REPO } = P;
const staticSealedParts = (e: never) => (P as unknown as { staticSealedParts?: (x: never) => Record<string, Record<string, number>> | undefined })
  .staticSealedParts?.(e);
const STATIC_STRICT_LABELS = (P as unknown as { STATIC_STRICT_LABELS?: unknown }).STATIC_STRICT_LABELS;
const STATIC_ONLY_MARKER = (P as unknown as { STATIC_ONLY_MARKER?: string }).STATIC_ONLY_MARKER;

const real = (n: number) => readExam(n);
const MARKER = "R2-FA3-7-A2 fallback B";

/** lineage 13's exam without its dynamics block and with fallback B's marker (the static-only L14 shape). */
function staticOnly(over: Record<string, unknown> = {}) {
  const e = { ...real(13), dynamics_dropped: MARKER, ...over } as Record<string, unknown>;
  delete e.dynamics;
  return e;
}

/** The rehearsal sandbox shape (Part B): 12 x 4 static known + 4 x 4 first-time, synthetic public token files. */
function rehearsal() {
  const d = mkdtempSync(join(tmpdir(), "sc-"));
  writeFileSync(join(d, "s.tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 12 }, (_, i) => `H13-${i.toString(16).padStart(8, "0")}`) }));
  writeFileSync(join(d, "f.ft-tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 4 }, (_, i) => `F13-${(0xa0 + i).toString(16).padStart(8, "0")}`) }));
  const e = staticOnly({ heldout_tokens_file: join(d, "s.tokens.json") });
  e.first_time = { ...(e.first_time as object), heldout_tokens_file: join(d, "f.ft-tokens.json"), heldout_reps: 4 };
  return e;
}

const sum = (m: Record<string, number>) => Object.values(m).reduce((a, b) => a + b, 0);

test("the expected sealed cells come from the pinned manifests: production 48 + 228, rehearsal 48 + 16", { skip: examSkip(13) }, () => {
  delete process.env.JH_HELDOUT_TOKENS;
  delete process.env.JH_FT_HELDOUT_TOKENS;
  const p = staticSealedParts(staticOnly() as never)!;
  assert.deepEqual([Object.keys(p.known).length, sum(p.known), Object.keys(p.first_time).length, sum(p.first_time)], [12, 48, 38, 228]);
  const r = staticSealedParts(rehearsal() as never)!;
  assert.deepEqual([sum(r.known), sum(r.first_time)], [48, 16]);
  const x = buildExam(staticOnly() as never) as { strictHeldoutParts?: unknown; strictHeldoutLabels?: unknown; heldout: string[] };
  assert.deepEqual(x.strictHeldoutParts, p);
  assert.deepEqual(x.strictHeldoutLabels, STATIC_STRICT_LABELS);
  assert.equal(x.heldout.length, 50);
  assert.equal(STATIC_ONLY_MARKER, MARKER);
});

test("every other exam is untouched (L10-L13: no strict static part)", { skip: examSkip(10, 11, 12, 13) }, () => {
  for (const n of [10, 11, 12, 13]) {
    assert.equal(staticSealedParts(real(n) as never), undefined, `lineage ${n}`);
    assert.equal("strictHeldoutLabels" in buildExam(real(n)), false, `lineage ${n}`);
  }
});

test("fail closed: an uncountable manifest or a malformed marker refuses the exam", { skip: examSkip(13) }, () => {
  const d = mkdtempSync(join(tmpdir(), "sc-bad-"));
  writeFileSync(join(d, "empty.tokens.json"), JSON.stringify({ reps: 4, tokens: [] }));
  writeFileSync(join(d, "dup.tokens.json"), JSON.stringify({ reps: 4, tokens: ["H13-00000001", "H13-00000001"] }));
  writeFileSync(join(d, "x.tokens.json"), JSON.stringify({ reps: 4, tokens: ["H13-00000001"] }));
  writeFileSync(join(d, "x.json"), JSON.stringify({ n_cells: 48 }));
  const e = staticOnly();
  const ft = e.first_time as Record<string, unknown>;
  const bad = [
    { ...e, dynamics_dropped: "fallback B" }, { ...e, dynamics: { tasks: {} } }, { ...e, heldout_tokens_file: join(d, "absent.json") },
    { ...e, reps: 3 }, { ...e, first_time: { ...ft, heldout_reps: 4 } }, { ...e, heldout_tokens_file: join(d, "empty.tokens.json") },
    { ...e, heldout_tokens_file: join(d, "dup.tokens.json") }, { ...e, heldout_tokens_file: join(d, "x.tokens.json") },
    { ...e, first_time: undefined },
  ];
  for (const b of bad) assert.throws(() => buildExam(b as never), /staticSealedParts/, JSON.stringify(Object.keys(b)));
});

// ------------------------------------------------------------------------------------------- the real core final
type Fault = { arm: "champ" | "seed"; part: "known" | "first_time"; kind: "invalid" | "missing" | "retried-valid" };

/** A toy student (one JSON knob) under the static-only exam: dev / guard toy scenarios, the exam's held-out tokens
 * tagged known / first_time as stage.round tags them, and the fault applied to the first cell of the part. */
function toyStaticOnly(exam: Record<string, unknown>, faults: Fault[], promote = true): Pack & { root: string } {
  const root = mkdtempSync(join(tmpdir(), "sc-toy-"));
  mkdirSync(join(root, "knob"), { recursive: true });
  writeFileSync(join(root, "knob/config.json"), `${JSON.stringify({ x: 2 })}\n`);
  writeFileSync(join(root, "SKILL.md"), "# toy\n");
  const x = buildExam(exam as never) as Pack["exam"];
  const promotion = promotionFor(exam as never, { resamples: 300 });
  const strict = (x as { strictHeldoutParts?: Record<string, Record<string, number>> }).strictHeldoutParts;
  const partOf = (s: string) => (s.startsWith("F") || s.endsWith("-ft") ? "first_time" : "known");
  return {
    name: "toy-static-only", dir: root, root,
    domains: [{ name: "knob", kind: "student", skill: join(root, "SKILL.md"), root: join(root, "knob"), artifacts: ["config.json"] }],
    exam: { ...x, dev: ["dev-a", "dev-b-ft"], guard: ["guard-a"], expected: undefined },
    promotion,
    async evaluate(req) {
      const k = (JSON.parse(req.candidate.files["config.json"]) as { x: number }).x;
      const rows: RunScore[] = [];
      const base = Math.max(0, 1 - Math.abs(k - 7) / 10);
      for (const s of req.scenarios) {
        const reps = req.split === "heldout" ? (strict?.known[s] ?? strict?.first_time[s] ?? req.reps) : req.reps;
        for (let rep = 0; rep < reps; rep += 1) {
          rows.push({ scenarioId: s, rep, runId: `${req.tag}:${s}#${rep}`, score: base - ((s.length + rep) % 5) / 500, valid: true,
            metrics: { attempts: 1 }, part: partOf(s) } as RunScore);
        }
      }
      if (req.split !== "heldout") return rows;
      const arm = req.tag === "final-champ-heldout" ? "champ" : "seed";
      for (const f of faults.filter((ff) => ff.arm === arm)) {
        const i = rows.findIndex((r) => (r as { part?: string }).part === f.part);
        if (f.kind === "missing") rows.splice(i, 1);
        // v3: the class the stage writes on every invalid sealed row (stage/round.py do_eval), explicit here: on the
        // labelled static path the core counts an absent class as ambiguous (Fable, gate4-fable "Static completeness v2")
        else if (f.kind === "invalid") rows[i] = { ...rows[i], valid: false, score: 0, metrics: { ...rows[i].metrics, invalid_class: "apparatus" } };
        else rows[i] = { ...rows[i], valid: true, metrics: { attempts: 2 } };   // the frozen lane retry came back valid
      }
      return rows;
    },
    scriptedDraft(_d, champion, count) {
      const v = (JSON.parse(champion["config.json"]) as { x: number }).x;
      return [{ label: "toward-seven", rationale: "r", files: { "config.json": `${JSON.stringify({ x: promote ? v + 4 : v - 2 })}\n` } },
        { label: "away", rationale: "c", files: { "config.json": `${JSON.stringify({ x: v - 1 })}\n` } }].slice(0, count);
    },
  } as Pack & { root: string };
}

async function runFinal(exam: Record<string, unknown>, faults: Fault[], promote = true) {
  const pack = toyStaticOnly(exam, faults, promote);
  const runDir = mkdtempSync(join(tmpdir(), "sc-run-"));
  const ctx = makeContext(pack, "knob", runDir, () => undefined);
  const model = scriptedModel(pack.scriptedDraft!(ctx.domain, { "config.json": `${JSON.stringify({ x: 2 })}\n` }, 2, 1));
  await climb(ctx, { generations: 1, count: 2, model });
  writeFileSync(join(runDir, "ADOPTION-RULE.md"), "adopt if every criterion holds\n");
  const fin = await finalPass(ctx);
  const onDisk = JSON.parse(readFileSync(join(runDir, "final.json"), "utf8"));
  const notes = readFileSync(join(runDir, "NOTES.md"), "utf8");
  await assert.rejects(() => finalPass(ctx), /touched once/);   // the final counts as run: the seal opened once
  return { fin, onDisk, notes };
}

function assertIncomplete(r: Awaited<ReturnType<typeof runFinal>>, part: string, label: string) {
  assert.equal(r.onDisk.adopt, false);
  assert.equal(r.onDisk.criteria.heldout_score.pass, false);
  assert.match(r.onDisk.criteria.heldout_score.detail, /OVERALL incomplete/);
  assert.equal(r.onDisk.criteria.heldout_parts.pass, false);
  assert.equal(r.onDisk.heldoutIncomplete[part].label, label);
  assert.ok(r.onDisk.criteria.heldout_parts.detail.includes(label));
  assert.ok(r.onDisk.criteria.heldout_parts.detail.includes("NOT the "), r.onDisk.criteria.heldout_parts.detail);
  assert.equal(r.onDisk.arms["champ-heldout"].objective, null);          // no headline on fewer cells
  assert.equal(r.onDisk.arms["champ-heldout"].parts[part], null);
  assert.ok(r.notes.includes(label), "NOTES.md carries the label");
  assert.ok(!r.notes.includes("lineage-adopted"));
  // Fable (gate4-fable 44f62817 point 2): the final's own apparatus label over both parts, values beside it
  const e = Object.values(r.onDisk.heldoutIncomplete as Record<string, { expectedCells: number }>);
  assert.match(r.onDisk.finalIncomplete.label, /^NOT ADOPTED: final incomplete \((\d+) of (\d+) paired cells\), apparatus$/);
  assert.ok(r.notes.includes(r.onDisk.finalIncomplete.label));
  assert.ok(e.length > 0);
}

const productionCases: [string, Fault[], string, string][] = [
  ["one invalid sealed static cell, champion arm", [{ arm: "champ", part: "known", kind: "invalid" }], "known", "incomplete (47 of 48 paired static cells)"],
  ["one missing sealed static cell, seed arm", [{ arm: "seed", part: "known", kind: "missing" }], "known", "incomplete (47 of 48 paired static cells)"],
  ["one invalid first-time cell, seed arm", [{ arm: "seed", part: "first_time", kind: "invalid" }], "first_time", "incomplete (227 of 228 paired first-time cells)"],
  ["one missing first-time cell, champion arm", [{ arm: "champ", part: "first_time", kind: "missing" }], "first_time", "incomplete (227 of 228 paired first-time cells)"],
];
for (const [name, faults, part, label] of productionCases) {
  test(`production shape (48 + 228): ${name} -> criterion FAIL, NOT ADOPTED, "${label}"`, { skip: examSkip(13) }, async () => {
    delete process.env.JH_HELDOUT_TOKENS;
    delete process.env.JH_FT_HELDOUT_TOKENS;
    const r = await runFinal(staticOnly(), faults);
    assertIncomplete(r, part, label);
    assert.equal(r.onDisk.finalIncomplete.label, "NOT ADOPTED: final incomplete (275 of 276 paired cells), apparatus");
  });
}

test("rehearsal shape (48 + 16): invalid champion static cell AND the same cell missing on the seed -> 47 of 48", { skip: examSkip(13) }, async () => {
  const r = await runFinal(rehearsal(), [{ arm: "champ", part: "known", kind: "invalid" }, { arm: "seed", part: "known", kind: "missing" }]);
  assertIncomplete(r, "known", "incomplete (47 of 48 paired static cells)");
  assert.equal(r.onDisk.heldoutIncomplete.first_time, undefined);
  assert.equal(r.onDisk.finalIncomplete.label, "NOT ADOPTED: final incomplete (63 of 64 paired cells), apparatus");
});

test("rehearsal shape: a missing first-time cell is reported, never a misleading complete 48/48", { skip: examSkip(13) }, async () => {
  const r = await runFinal(rehearsal(), [{ arm: "seed", part: "first_time", kind: "missing" }]);
  assertIncomplete(r, "first_time", "incomplete (15 of 16 paired first-time cells)");
  assert.equal(r.onDisk.heldoutIncomplete.known, undefined);
});

test("a retried-then-valid sealed cell gives a complete final (strict parts checked, nothing incomplete)", { skip: examSkip(13) }, async () => {
  const exam = rehearsal();
  const strict = (buildExam(exam as never) as { strictHeldoutParts?: Record<string, Record<string, number>> }).strictHeldoutParts;
  assert.ok(strict, "the static-only exam carries strict static parts");
  const r = await runFinal(exam, [{ arm: "champ", part: "known", kind: "retried-valid" }, { arm: "seed", part: "first_time", kind: "retried-valid" }]);
  assert.equal(r.onDisk.heldoutIncomplete, undefined);
  assert.equal(r.onDisk.finalIncomplete, undefined);
  assert.equal(r.onDisk.criteria.heldout_score.pass, true);
  assert.equal(typeof r.onDisk.arms["champ-heldout"].objective, "number");
  assert.equal(r.onDisk.adopt, true);
});

test("the final without a promoted change: its label gains \"incomplete\" (R2-AS4-A1 item 3, static)", { skip: examSkip(13) }, async () => {
  const r = await runFinal(rehearsal(), [{ arm: "seed", part: "known", kind: "invalid" }], false);
  assert.equal(r.onDisk.noPromotedChange, true);
  assert.equal(r.onDisk.adopt, false);
  assert.equal(r.onDisk.label, "no promoted change, incomplete");
  assert.equal(r.onDisk.heldoutIncomplete.known.label, "incomplete (47 of 48 paired static cells)");
  assert.equal(r.onDisk.replicateReport.headlineLevel, null);   // no headline level on fewer cells
  assert.ok(r.notes.includes("incomplete (47 of 48 paired static cells)"));
});
