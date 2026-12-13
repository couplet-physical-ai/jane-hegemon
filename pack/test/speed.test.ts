// node --test pack/test/speed.test.ts  (Node >= 22.18 strips types; no deps)
// D63 (JH_GUARD_WITH_DEV, lineage 4+): gen 0's evaluate(g0-dev) writes the core's own guard request next to the seed's
// round, the fake round runs the guard arms next to the dev arms, and the core's guard call is served from that cache
// with exactly the cells it asked for. Without the flag: no request file, the guard arm runs at the guard call.
import assert from "node:assert/strict";
import { test } from "node:test";
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

async function gen0(flag: boolean) {
  const base = mkdtempSync(join(tmpdir(), "jh-speed-pack-"));
  const run = join(base, "lineage-t");
  const seedDir = join(base, "seed");
  mkdirSync(join(seedDir, "skills", "crystallizer"), { recursive: true });
  writeFileSync(join(seedDir, "skills", "crystallizer", "recipe.json"), "{}");
  process.env.JH_FAKE = "1";
  process.env.JH_LIBS = join(base, "libs");
  if (flag) process.env.JH_GUARD_WITH_DEV = "1";
  else delete process.env.JH_GUARD_WITH_DEV;
  const { default: janePack } = await import("../pack.ts");
  const pack = janePack();
  const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: {} };
  const ev = (split: "dev" | "guard", tag: string) => pack.evaluate({ domain: pack.domains[0], candidate: seed, split, scenarios: pack.exam[split], reps: pack.exam.reps, tag, runDir: run } as never);
  const dev = await ev("dev", "g0-dev");
  const rd = join(run, "rounds", seed.id);
  const early = existsSync(join(rd, "arms", "g0-guard.json"));
  const req = existsSync(join(rd, "g0-guard.scenarios.json")) ? JSON.parse(readFileSync(join(rd, "g0-guard.scenarios.json"), "utf8")) : null;
  const guard = await ev("guard", "g0-guard");
  return { base, dev, guard, early, req, exam: pack.exam };
}

test("JH_GUARD_WITH_DEV: gen 0's guard runs inside the seed's round and serves the core's guard call", async () => {
  const on = await gen0(true);
  const off = await gen0(false);
  try {
    assert.deepEqual(on.req, { scenarios: on.exam.guard, reps: on.exam.reps });
    assert.equal(on.early, true);
    assert.equal(off.early, false);
    assert.equal(off.req, null);
    const strip = (rows: { scenarioId: string; rep: number; score: number; valid: boolean }[]) =>
      rows.map((r) => [r.scenarioId, r.rep, r.score, r.valid]);
    assert.deepEqual(strip(on.guard), strip(off.guard));
    assert.deepEqual(strip(on.dev), strip(off.dev));
    assert.equal(on.guard.length, on.exam.guard.length * on.exam.reps);
  } finally {
    delete process.env.JH_GUARD_WITH_DEV;
    rmSync(on.base, { recursive: true, force: true });
    rmSync(off.base, { recursive: true, force: true });
  }
});
