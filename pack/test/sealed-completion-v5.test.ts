// R2-AS4-S2 v5 (Astra, council/reviews/astra-g4-static-completeness-v4.md, "One S2-only mismatch"): the seed arm's
// first night reads, through the REAL stage.round.arm cache reader, a valid JSON arm cache of the 64 rows plus ONE entry
// that is no row object (null, an array, a string, a number) or an empty object {}. With S2 v4 ON the stage raised
// AttributeError in sealedcomplete._project before the validator: no seed eval, no integrity record, no final. v5: the
// two arms' rows, with S2 ON and OFF, are identical, and through the REAL hegemon core finalPass they commit ONE final,
// NOT ADOPTED, "64 of 64 paired cells; 1 malformed row", the integrity occurrence carried. The rows come from
// stage/tests/test_sealed_completion_v5.py `rows <case> <on|off>`.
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
const SE = "final-seed-heldout";
/** The rehearsal sandbox shape (48 + 16) with the stage test's synthetic public token files. */
function rehearsal() {
  const e = { ...readExam(13), dynamics_dropped: MARKER } as Record<string, unknown>;
  delete e.dynamics;
  const d = mkdtempSync(join(tmpdir(), "sc5-"));
  writeFileSync(join(d, "s.tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 12 }, (_, i) => `H13-${i.toString(16).padStart(8, "0")}`) }));
  writeFileSync(join(d, "f.ft-tokens.json"), JSON.stringify({ reps: 4, tokens: Array.from({ length: 4 }, (_, i) => `F13-${(0xa0 + i).toString(16).padStart(8, "0")}`) }));
  e.heldout_tokens_file = join(d, "s.tokens.json");
  e.first_time = { ...(e.first_time as object), heldout_tokens_file: join(d, "f.ft-tokens.json"), heldout_reps: 4 };
  return e;
}

/** The two final held-out arms' rows of one case, from the REAL stage path and the REAL arm cache reader. */
function stageRows(c: string, mode: "on" | "off"): Record<string, RunScore[]> {
  const env = { ...process.env, PYTHONDONTWRITEBYTECODE: "1" };
  delete env.JH_HELDOUT_TOKENS;
  delete env.JH_FT_HELDOUT_TOKENS;
  const out = execFileSync("python3", ["-m", "stage.tests.test_sealed_completion_v5", "rows", c, mode], { cwd: REPO, encoding: "utf8", timeout: 120_000, env, stdio: ["ignore", "pipe", "pipe"] });
  return JSON.parse(out) as Record<string, RunScore[]>;
}

function toy(exam: Record<string, unknown>, heldout: Record<string, RunScore[]>): Pack {
  const root = mkdtempSync(join(tmpdir(), "sc5-toy-"));
  mkdirSync(join(root, "knob"), { recursive: true });
  writeFileSync(join(root, "knob/config.json"), `${JSON.stringify({ x: 2 })}\n`);
  writeFileSync(join(root, "SKILL.md"), "# toy\n");
  const x = buildExam(exam as never) as Pack["exam"];
  return {
    name: "toy-static-only-v5", dir: root,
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
  const runDir = mkdtempSync(join(tmpdir(), "sc5-run-"));
  const ctx = makeContext(pack, "knob", runDir, () => undefined);
  await climb(ctx, { generations: 1, count: 1, model: scriptedModel(pack.scriptedDraft!(ctx.domain, { "config.json": `${JSON.stringify({ x: 2 })}\n` }, 1, 1)) });
  writeFileSync(join(runDir, "ADOPTION-RULE.md"), "adopt if every criterion holds\n");
  let err: unknown;
  try { await finalPass(ctx); } catch (e) { err = e; }
  const p = join(runDir, "final.json");
  return { err, onDisk: existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : undefined };
}

const LABEL = "NOT ADOPTED: final incomplete (64 of 64 paired cells; 1 malformed row)";

for (const c of ["null", "array", "string", "number", "object"] as const) {
  test(`stage (real arm cache, ${c} entry on the first seed night) -> real core: S2 ON = OFF, ONE final, "1 malformed row"`, { skip: examSkip(13) }, async () => {
    const on = stageRows(c, "on");    // v4: python3 exits 1, AttributeError in sealedcomplete._project (not for {})
    const off = stageRows(c, "off");
    assert.equal(JSON.stringify(on), JSON.stringify(off), "S2 ON and OFF give other rows");
    const carriers = on[SE].filter((r) => (r.metrics as { quarantined?: string } | undefined)?.quarantined === "malformed");
    assert.equal(carriers.length, 1);
    const ev = (carriers[0].metrics as { integrity: { kind: string; night: number; occurrence: number } }).integrity;
    assert.deepEqual([ev.kind, ev.night, ev.occurrence], ["malformed", 0, 1]);
    const finals = [];
    for (const rows of [on, off]) {
      const r = await finalOf(rows);
      assert.equal(r.err, undefined, `the core refused: ${String(r.err)}`);
      assert.ok(r.onDisk, "final.json committed");
      assert.equal(r.onDisk.adopt, false);
      assert.equal(r.onDisk.finalIncomplete.label, LABEL);
      for (const arm of ["champ-heldout", "seed-heldout"]) {
        assert.equal(r.onDisk.arms[arm].objective, null);
        for (const part of ["known", "first_time"]) assert.equal(r.onDisk.arms[arm].parts[part], null);
      }
      finals.push(JSON.stringify({ fi: r.onDisk.finalIncomplete, arms: r.onDisk.arms, adopt: r.onDisk.adopt }));
    }
    assert.equal(finals[0], finals[1], "the committed finals differ between S2 ON and OFF");
  });
}
