// node --test pack/test/firsttime.test.ts  (D44: the first-time block in the pack; Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { _internal, buildExam, ftDevScenarios, ftL2OnGateFor, janeGate, loadExamFile, partsFor, promotionFor } from "../pack.ts";
import { examFile, examPath, examSkip } from "./withheld.ts";

const L3 = examFile(3);
const L4 = examFile(4);   // D49: hand-written, no first-time block yet
const L2 = examPath(2)!;   // the public stand-in where lineage 2's exam is withheld
const tmp = mkdtempSync(join(tmpdir(), "jh-ft-"));
const tokFile = join(tmp, "ft-tokens.json");
writeFileSync(tokFile, JSON.stringify({ tokens: ["Ft3-0123abcd", "Ft3-4567cdef"], reps: 4 }));
const plan = { R: 4, tol_k: 0.0315, tol_f: 0.0688, tol_k_heldout: 0.0347, tol_f_heldout: 0.0973 };
const frozen = (e: ReturnType<typeof loadExamFile>) => ({
  ...e,
  first_time: {
    tasks: { T901: { conditions: ["nominal", "v:slip"], profiles: ["reg", "hard"] }, T902: { conditions: ["nominal"], profiles: ["reg", "hard"] } },
    dev: ["T901", "T902"], reps: 4, dev_on_reps: [0], heldout_tokens_file: tokFile, plan,
  },
});

// lineage 4's exam without its first-time / graduated blocks (the 3->4 boundary added them, a3c03b5/6584b56)
const l4NoBlock = () => {
  const { first_time: _f, graduated: _g, ...rest } = loadExamFile(L4) as Record<string, unknown>;
  return rest as ReturnType<typeof loadExamFile>;
};

test("without the block, lineage 2 and 4 exams build exactly as before (no parts, no first-time ids)", { skip: examSkip(4) }, () => {
  for (const e of [loadExamFile(L2), l4NoBlock()]) {
    const x = buildExam(e);
    assert.ok(!x.dev.some((s) => /^T\d{3,4}\//.test(s)));
    assert.equal(partsFor(e), undefined);
    assert.equal("parts" in promotionFor(e, { confidence: 0.9 }), false);
  }
  const x4 = buildExam(l4NoBlock());
  assert.equal(x4.dev.length, 42);
  assert.deepEqual(x4.expected, { dev: 182 });
  // an undrawn block (Hegemon's integration commit, before the freeze) changes nothing either
  const undrawn = { ...l4NoBlock(), first_time: { tasks: { T901: { conditions: ["nominal"], profiles: ["reg"] } } } };
  assert.deepEqual(buildExam(undrawn), x4);
  assert.equal(partsFor(undrawn), undefined);
});

test("a frozen block adds the first-time-dev scenarios, the sealed tokens, R reps and the two-part rule", { skip: examSkip(3) }, () => {
  const e = frozen(loadExamFile(L3));
  const x = buildExam(e);
  assert.deepEqual(ftDevScenarios(e), ["T901/nominal/reg", "T901/nominal/hard", "T901/v:slip/reg", "T901/v:slip/hard", "T902/nominal/reg", "T902/nominal/hard"]);
  assert.equal(x.dev.length, 42 + 6);
  assert.deepEqual(x.expected, { dev: 182 + 6 * 4 });
  assert.ok(x.heldout.includes("Ft3-0123abcd"));
  const rule = promotionFor(e, { confidence: 0.9 }) as { parts: Record<string, { weight: number; tol: number; heldoutTol: number; opaque?: boolean; bar?: boolean }>; weighting: string };
  assert.equal(rule.weighting, "scenario");
  assert.deepEqual(rule.parts.known, { weight: 0.5, tol: 0.0315, heldoutTol: 0.0347, bar: true });
  assert.deepEqual(rule.parts.first_time, { weight: 0.5, tol: 0.0688, heldoutTol: 0.0973, opaque: true });
});

const run = (s: string, rep: number, score: number, part: string, metrics: Record<string, number> = {}) => ({
  scenarioId: s, rep, runId: `${s}#${rep}`, score, valid: true, part, metrics,
});

test("secondary gates: known gates see only known runs; first-time gets the L2-on drop and LLM-calls gates", () => {
  const inc = [run("P4a/nominal/reg", 0, 1, "known", { strict: 1, success_on: 1, llm_calls_on: 1 }),
    run("T901/nominal/reg", 0, 1, "first_time", { strict: 1, success_on: 1, llm_calls_on: 1 })];
  // first-time strict collapses (not a first-time gate), first-time L2-on drops and calls explode (gates)
  const cand = [run("P4a/nominal/reg", 0, 1, "known", { strict: 1, success_on: 1, llm_calls_on: 1 }),
    run("T901/nominal/reg", 0, 1, "first_time", { strict: 0, success_on: 0, llm_calls_on: 9 })];
  const r = janeGate(cand, inc, { split: "dev", phase: "selection" });
  assert.equal(r.length, 2, r.join("; "));
  assert.ok(r.every((x) => x.startsWith("first-time: ")));
  assert.ok(r.some((x) => /L2-on success/.test(x)) && r.some((x) => /LLM calls/.test(x)));
  assert.deepEqual(janeGate(cand, inc, { split: "heldout", phase: "final" }), []);
  // no parts: unchanged behaviour (strict on everything)
  const strip = (rs: typeof cand) => rs.map(({ part: _p, ...x }) => x);
  assert.ok(janeGate(strip(cand), strip(inc), { split: "dev", phase: "selection" }).some((x) => /strict/.test(x)));
});

test("D80: lineage 4's 0.05 drop on 16 cells means zero losses; the lineage-5 net-cells gate allows max(1, 0.05n)", { skip: examSkip(4) }, () => {
  const cells = (n: number, ones: number, halves = 0) => Array.from({ length: n }, (_, i) =>
    run(`T90${Math.floor(i / 4)}/c${i % 4}/reg`, 0, 1, "first_time", { success_on: i < ones ? 1 : i < ones + halves ? 0.5 : 0, llm_calls_on: 1 }));
  const champ16 = cells(16, 14), hybrid16 = cells(16, 12, 2);   // lineage 4 gen 1: 14/16 vs 13/16
  const ftOnly = (r: string[]) => r.filter((x) => /L2-on/.test(x));
  assert.equal(ftOnly(janeGate(hybrid16, champ16, { split: "dev", phase: "selection" })).length, 1);   // L4: fails
  const g = ftL2OnGateFor({ gates: { first_time_l2on: { mode: "net-cells", tol: 0.05, min_cells: 1 } } });
  assert.deepEqual(g, { mode: "net-cells", tol: 0.05, min_cells: 1 });
  assert.deepEqual(ftOnly(janeGate(hybrid16, champ16, { split: "dev", phase: "selection" }, { ftL2On: g })), []);   // 1 <= 1
  const champ32 = cells(32, 28), c32a = cells(32, 26, 1), c32b = cells(32, 26);
  assert.deepEqual(ftOnly(janeGate(c32a, champ32, { split: "dev", phase: "selection" }, { ftL2On: g })), []);   // 1.5 <= 1.6
  const r = ftOnly(janeGate(c32b, champ32, { split: "dev", phase: "selection" }, { ftL2On: g }));   // 2 > 1.6
  assert.equal(r.length, 1);
  assert.match(r[0], /first-time: L2-on success .*net 2\.0 cells lost of 32 paired cells > 1\.6 allowed/);
  assert.equal(ftL2OnGateFor({}), undefined);
  assert.throws(() => ftL2OnGateFor({ gates: { first_time_l2on: { mode: "drop" as "net-cells" } } }));
});

test("the dossier shows first-time as one aggregate F, never a task or scenario", { skip: examSkip(3) }, async () => {
  const runDir = mkdtempSync(join(tmpdir(), "jh-ft-run-"));
  const champ = [run("P4a/nominal/reg", 0, 1, "known"), run("T901/nominal/reg", 0, 1, "first_time"),
    run("T901/v:slip/hard", 0, 0, "first_time"), run("T902/nominal/reg", 1, 0.5, "first_time")];
  const text = await _internal.dossier({ generation: 1, domain: {} as never, champion: { id: "g0-x", label: "seed", dir: runDir, files: {} }, championRuns: champ, memory: [], runDir });
  assert.match(text, /First-time score F \(the champion, L2 off, tasks it never saw before; aggregate only\): 0\.500/);
  assert.ok(!/T90\d/.test(text), text);
  assert.ok(text.includes("P4a/nominal/reg"));
  // lineage 3 is frozen (D47, freeze 51ef3eb): its block keeps only the first-time-dev tasks (the held-out ones are sealed
  // and named nowhere in the repo), with the plan; the dossier of a real run names no task either (above)
  const l3ft = JSON.parse(readFileSync(L3, "utf8")).first_time;
  assert.deepEqual(Object.keys(l3ft.tasks).sort(), [...l3ft.dev].sort());
  assert.equal(l3ft.dev.length, 2);
  assert.equal(l3ft.plan.R, l3ft.reps);
});
