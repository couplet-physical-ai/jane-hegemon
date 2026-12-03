// The static-only path's parts, exam and numbers (pack/test/toplines.test.ts). The fixture
// pack/test/fixtures/toplines-static-baseline.json was written by this code against the base commit e2bb06b2 (before the
// L13 top-lines): `node pack/test/toplines-baseline.ts <checkout of e2bb06b2> > pack/test/fixtures/toplines-static-baseline.json`.
// For every exam in pack/exams: the core's exam (buildExam), partsFor, promotionFor, the dev reps; for three of them a
// fixed synthetic pair of arms through janeGate (dev, held-out), the core's compare, objective and selection gate.
import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

export async function baseline(root: string): Promise<Record<string, unknown>> {
  // never read the Vault's token files: held-out lists stay empty (the static parts and numbers do not depend on them)
  process.env.JH_HELDOUT_TOKENS = process.env.JH_FT_HELDOUT_TOKENS = "/nonexistent/no-tokens.json";
  const P = await import(join(root, "pack", "pack.ts"));
  const S = await import(join(root, "..", "hegemon", "core", "stats.ts"));
  const promo = JSON.parse(readFileSync(join(root, "pack", "promotion.json"), "utf8"));
  const out: Record<string, unknown> = {};
  let seed = 12345;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
  const synth = (e: any, x: any, shift: number) => {
    const grad = e.graduated?.tasks ?? {};
    const rs: any[] = [];
    for (const s of x.dev) {
      const t = /^(T\d{3,4})\//.exec(s)?.[1];
      const part = e.first_time?.dev?.length ? (t && !(t in grad) ? "first_time" : "known") : undefined;
      for (let rep = 0; rep < P.devRepsOf(e, s); rep++) {
        const v = rnd() < 0.7 + shift ? 1 : 0;
        rs.push({ scenarioId: s, rep, runId: `g1-x-dev:${s}#${rep}`, score: v, valid: rnd() > 0.02, ...(part ? { part } : {}),
          metrics: { strict: v, success_on: rnd() < 0.8 ? 1 : 0, llm_calls_on: Math.floor(rnd() * 4), l1_ms_p95: 20 + rnd() * 10,
            night_scores: [v, rnd() < 0.7 ? 1 : 0] } });
      }
    }
    return rs;
  };
  for (const f of readdirSync(join(root, "pack", "exams")).filter((n) => n.endsWith(".json")).sort()) {
    const e = P.loadExamFile(join(root, "pack", "exams", f));
    if ((e as any).dynamics && Object.keys((e as any).dynamics.tasks ?? {}).length > 0) continue; // static-only baseline skips dynamics exams (L13+)
    const x = P.buildExam(e);
    const rec: Record<string, unknown> = { exam: x };
    try {
      rec.parts = P.partsFor(e) ?? null;
    } catch (err) {
      rec.parts = `throws: ${(err as Error).message}`;
    }
    rec.promotion = P.promotionFor(e, promo);
    rec.devReps = x.dev.reduce((n: number, s: string) => n + P.devRepsOf(e, s), 0);
    if (["lineage-11.json", "lineage-12.json", "lineage-5.json"].includes(f)) {
      seed = 777;
      const inc = synth(e, x, 0), cand = synth(e, x, -0.05);
      const rule = { ...(rec.promotion as object) } as any;
      const opts = { regression: P.regressionGateFor(e), ftL2On: P.ftL2OnGateFor(e) };
      const v = (rs: any[]) => rs.filter((r) => r.valid);
      rec.gate_dev = P.janeGate(v(cand), v(inc), { split: "dev", phase: "selection" }, opts);
      rec.gate_heldout = P.janeGate(v(cand), v(inc), { split: "heldout", phase: "final" }, opts);
      rec.compare = S.compare(v(cand), v(inc), rule);
      rec.objective = S.ruleObjective(v(cand), rule);
      rec.selection = S.selectionGate(rec.compare, rule);
    }
    out[f] = rec;
  }
  return out;
}

if (import.meta.main) console.log(JSON.stringify(await baseline(resolve(process.argv[2] ?? join(import.meta.dirname, "..", "..")))));
