// R2-AS4-S1 v4 (Astra, council/reviews/astra-g4-static-completeness-v3.md 3d4a19d1, point 1): the stage's rows of an
// arm with ONE unexpected lane row (a token of no released cell) go through the REAL hegemon core finalPass. On night 0
// (v3: the stage returned the foreign RunScore AND its carrier, 66 rows; the core's evaluateArm refused the scenario
// "outside split" and NO final.json was committed) and on night 1, the same final is committed once: NOT ADOPTED,
// "64 of 64 paired cells; 1 unexpected row". The core's generic outside-split guard is unchanged and still refuses a
// foreign row handed to it directly. The rows come from the real stage path (stage/tests/test_static_complete_v4.py
// `rows <case>`: the real _do_eval / D27 / do_eval with a fake lane arm, S2 off).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { climb, finalPass, makeContext } from "../../../hegemon/core/loop.ts";
import type { Pack, RunScore } from "../../../hegemon/core/pack.ts";
import { scriptedModel } from "../../../hegemon/core/drafter.ts";
import * as P from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const { buildExam, promotionFor, REPO } = P;
const MARKER = "R2-FA3-7-A2 fallback B";

/** The rehearsal sandbox shape (48 + 16) with the stage test's synthetic public token files. */
function rehearsal() {
  const e = { ...readExam(13), dynamics_dropped: MARKER } as Record<string, unknown>;
  delete e.dynamics;
  const d = mkdtempSync(join(tmpdir(), "sc4-"));
  writeFileSync(join(d, "s.tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 12 }, (_, i) => `H13-${i.toString(16).padStart(8, "0")}`) }));
  writeFileSync(join(d, "f.ft-tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 4 }, (_, i) => `F13-${(0xa0 + i).toString(16).padStart(8, "0")}`) }));
  e.heldout_tokens_file = join(d, "s.tokens.json");
  e.first_time = { ...(e.first_time as object), heldout_tokens_file: join(d, "f.ft-tokens.json"), heldout_reps: 4 };
  return e;
}

/** The two final held-out arms' rows of one case, from the REAL stage path. */
function stageRows(c: string): Record<string, RunScore[]> {
  const env = { ...process.env, PYTHONDONTWRITEBYTECODE: "1" };
  delete env.JH_HELDOUT_TOKENS;
  delete env.JH_FT_HELDOUT_TOKENS;
  const out = execFileSync("python3", ["-m", "stage.tests.test_static_complete_v4", "rows", c], { cwd: REPO, encoding: "utf8", timeout: 120_000, env });
  return JSON.parse(out) as Record<string, RunScore[]>;
}

function toy(exam: Record<string, unknown>, heldout: Record<string, RunScore[]>): Pack {
  const root = mkdtempSync(join(tmpdir(), "sc4-toy-"));
  mkdirSync(join(root, "knob"), { recursive: true });
  writeFileSync(join(root, "knob/config.json"), `${JSON.stringify({ x: 2 })}\n`);
  writeFileSync(join(root, "SKILL.md"), "# toy\n");
  const x = buildExam(exam as never) as Pack["exam"];
  return {
    name: "toy-static-only-v4", dir: root,
    domains: [{ name: "knob", kind: "student", skill: join(root, "SKILL.md"), root: join(root, "knob"), artifacts: ["config.json"] }],
    exam: { ...x, dev: ["dev-a", "dev-b-ft"], guard: ["guard-a"], expected: undefined },
    promotion: promotionFor(exam as never, { resamples: 300 }),
    async evaluate(req) {
      if (req.split === "heldout") return heldout[req.tag];
      const k = (JSON.parse(req.candidate.files["config.json"]) as { x: number }).x;
      const rows: RunScore[] = [];
      for (const s of req.scenarios) for (let rep = 0; rep < req.reps; rep += 1) {
        rows.push({ scenarioId: s, rep, runId: `${req.tag}:${s}#${rep}`, score: Math.max(0, 1 - Math.abs(k - 7) / 10), valid: true,
          metrics: {}, part: s.endsWith("-ft") ? "first_time" : "known" } as RunScore);
      }
      return rows;
    },
    scriptedDraft(_d, champion, count) {
      const v = (JSON.parse(champion["config.json"]) as { x: number }).x;
      return [{ label: "toward-seven", rationale: "r", files: { "config.json": `${JSON.stringify({ x: v + 4 })}\n` } }].slice(0, count);
    },
  } as Pack;
}

async function finalOf(heldout: Record<string, RunScore[]>) {
  const pack = toy(rehearsal(), heldout);
  const runDir = mkdtempSync(join(tmpdir(), "sc4-run-"));
  const ctx = makeContext(pack, "knob", runDir, () => undefined);
  await climb(ctx, { generations: 1, count: 1, model: scriptedModel(pack.scriptedDraft!(ctx.domain, { "config.json": `${JSON.stringify({ x: 2 })}\n` }, 1, 1)) });
  writeFileSync(join(runDir, "ADOPTION-RULE.md"), "adopt if every criterion holds\n");
  let err: unknown;
  try { await finalPass(ctx); } catch (e) { err = e; }
  const p = join(runDir, "final.json");
  return { err, onDisk: existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : undefined };
}

for (const [c, label] of [
  ["night0", "NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 unexpected row)"],
  ["night1", "NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 unexpected row)"],
  ["both", "NOT ADOPTED: final incomplete (64 of 64 paired cells; 2 unexpected rows)"],
  ["rep075", "NOT ADOPTED: final incomplete (63 of 64 paired cells; 1 malformed row), ambiguous 1"],
  ["reptrue", "NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)"],
  ["gapblowup", "NOT ADOPTED: final incomplete (63 of 64 paired cells), ambiguous 1"],
] as const) {
  test(`stage -> real core: an unexpected lane row (${c}) commits ONE final, NOT ADOPTED, named`, { skip: examSkip(13) }, async () => {
    const rows = stageRows(c);
    const r = await finalOf(rows);
    assert.equal(r.err, undefined, `the core refused: ${String(r.err)}`);   // v3, night0: "outside split heldout"
    assert.ok(r.onDisk, "final.json committed");
    assert.equal(r.onDisk.adopt, false);
    assert.equal(r.onDisk.finalIncomplete.label, label);
    assert.equal(r.onDisk.arms["champ-heldout"].objective, null);
    for (const part of ["known", "first_time"]) assert.equal(r.onDisk.arms["champ-heldout"].parts[part], null);
  });
}

test("stage -> real core: a clean final is complete (guard)", { skip: examSkip(13) }, async () => {
  const r = await finalOf(stageRows("clean"));
  assert.equal(r.err, undefined);
  assert.equal(r.onDisk.finalIncomplete, undefined);
  assert.equal(typeof r.onDisk.arms["champ-heldout"].objective, "number");
});

test("the core's generic outside-split guard is unchanged: a foreign row handed to it directly is refused", { skip: examSkip(13) }, async () => {
  const rows = stageRows("clean");
  rows["final-champ-heldout"] = [...rows["final-champ-heldout"], { ...rows["final-champ-heldout"][0], scenarioId: "H13-deadbeef", runId: "x" }];
  const r = await finalOf(rows);
  assert.match(String(r.err), /outside split heldout/);
  assert.equal(r.onDisk, undefined);
});
