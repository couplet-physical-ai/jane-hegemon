// node --test pack/test/toplines-pack.test.ts  (L13 top-lines through the pack object, offline: JH_FAKE=1, no evaluate;
// the rule's parts, the exam, the gate's per-top-line reasons, the P-14 void and the final's guard per top-line)
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import type { PromotionRule, RunScore } from "../../../hegemon/core/pack.ts";

const base = mkdtempSync(join(tmpdir(), "jh-toplines-pack-"));
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = join(base, "driver");
const PLAN = { tol_kd: 0.111, tol_kd_heldout: 0.122, tol_static: 0.033, tol_static_heldout: 0.044, tol_dynamics: 0.111,
  tol_dynamics_heldout: 0.122, guard_tol_static: 0.05, guard_tol_dynamics: 0.07 };   // placeholders (B8)
const DYN = { tasks: { T1390: { conditions: ["nominal"], profiles: ["reg", "hard"], category: "roll-stop", task_type: "trap" } }, reps: 2, plan: PLAN };

const packWith = async (extra: Record<string, unknown>) => {
  const { REPO } = await import("../pack.ts");
  const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
  const p = join(base, `exam-${Date.now()}-${Math.random()}.json`);
  writeFileSync(p, JSON.stringify({ ...exam, ...extra }));
  process.env.JH_EXAM = p;
  const { default: janePack } = await import(`../pack.ts?toplines=${Date.now()}-${Math.random()}`);
  return janePack();
};
const R = (s: string, rep: number, score: number, part?: string, valid = true): RunScore =>
  ({ scenarioId: s, rep, runId: `g1-c-dev:${s}#${rep}`, score, valid, ...(part ? { part } : {}), metrics: { strict: score } });

test("pack object: without dynamics the rule has no parts; with them static_known 1/2 + dyn_known 1/2 (no first-time block)", async () => {
  const plain = await packWith({});
  assert.equal("parts" in (plain.promotion ?? {}), false);
  assert.ok(!plain.exam.dev.some((s: string) => s.startsWith("T1390/")));
  const pk = await packWith({ dynamics: DYN });
  assert.deepEqual(pk.promotion?.parts, { static_known: { weight: 0.5, tol: 0.033, heldoutTol: 0.044, bar: true },
    dyn_known: { weight: 0.5, tol: 0.111, heldoutTol: 0.122 } });
  assert.deepEqual(pk.exam.dev.slice(-2), ["T1390/nominal/reg", "T1390/nominal/hard"]);
  assert.equal(pk.exam.expected?.dev, plain.exam.dev.length * plain.exam.reps + 2 * 2);
  await assert.rejects(packWith({ dynamics: { ...DYN, plan: { ...PLAN, tol_dynamics: null } } }), /dynamics\.plan\.tol_dynamics is null/);
});

test("pack object gate: per-top-line non-inferiority, the P-14 void, and the final's guard per top-line (fail closed)", async () => {
  const pk = await packWith({ dynamics: DYN });
  const rule = { ...(pk.promotion as object), resamples: 400 } as unknown as PromotionRule;
  const st = pk.exam.dev.filter((s: string) => !s.startsWith("T1390/"));
  const arm = (ks: number, kd: number, lose = 0) => [
    ...st.flatMap((s: string) => [0, 1].map((rep) => R(s, rep, rep < ks * 2 ? 1 : 0, "static_known"))),
    ...["T1390/nominal/reg", "T1390/nominal/hard"].flatMap((s, i) => [0, 1].map((rep) => R(s, rep, kd, "dyn_known", i >= lose))),
  ];
  const ctx = { phase: "selection" as const, split: "dev" as const, rule };
  assert.deepEqual(pk.gate!(arm(0.5, 0.5).filter((r) => r.valid), arm(0.5, 0.5), ctx), []);
  const r = pk.gate!(arm(1, 0.2), arm(0.5, 0.5), ctx);
  assert.ok(r.some((x: string) => /^top-line DYNAMICS lower bound/.test(x)), r.join("; "));
  // one of the two dynamics scenarios lost in the candidate: 50 % > 10 %: the P-14 void reason (fail closed without a run)
  const v = pk.gate!(arm(0.5, 0.5, 1).filter((x) => x.valid), arm(0.5, 0.5), ctx);
  assert.match(v[0], /^P-14 per-part void: part dyn_known lost 1 of 2 planned scenarios/);
  // the final's dev gate judges the guard per top-line from the core's guard arms; unreadable = not judged (a reason)
  const f = pk.gate!(arm(0.5, 0.5), arm(0.5, 0.5), { phase: "final", split: "dev", rule });
  assert.ok(f.some((x: string) => /^top-line guard: the final's guard arms are not readable/.test(x)), f.join("; "));
  // without dynamics: untagged runs, the gate is today's (no top-line reason, no void)
  const plain = await packWith({});
  const strip = (rs: RunScore[]) => rs.map(({ part: _p, ...x }) => x as RunScore);
  const g = plain.gate!(strip(arm(1, 0.2)), strip(arm(0.5, 0.5)), { phase: "final", split: "dev", rule: plain.promotion as unknown as PromotionRule });
  assert.ok(!g.some((x: string) => /top-line|P-14/.test(x)), g.join("; "));
});
