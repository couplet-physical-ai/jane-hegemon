// Finding (d) of jh-repeat-first, reproduced on any checkout (D113 rule 4):
//   node lineages/lineage-10/gate-closed-tools/repro-d.ts <checkout>      (offline pack, JH_FAKE=1; writes only under /tmp)
// A generation-1 candidate's dev arm is cached; the core restarts; the new pack process gets no evaluate call for it. Its
// gate is called as the core calls it, before and after the core's screen. The same-generation champion is made
// unbeatable, so a D105 comparison that is applied shows as a reason. Prints what the gate did in each case.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const co = resolve(process.argv[2] ?? ".");
const base = mkdtempSync(join(tmpdir(), "jh-repro-d-"));
const run = join(base, "runs", "lineage-77");
const exam = JSON.parse(readFileSync(join(co, "pack", "exam.json"), "utf8"));
writeFileSync(join(base, "exam.json"), JSON.stringify({ ...exam, champion_repeat: { gate: true, from_gen: 1 } }));
Object.assign(process.env, { JH_EXAM: join(base, "exam.json"), JH_FAKE: "1", JH_LIBS: join(base, "libs"), JH_DRIVER_DIR: join(base, "driver"),
  JH_REPEAT_POLL_S: "0.2", JH_PAIRING_POLL_S: "0.2" });
const write = (dir: string, files: Record<string, string>) => {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
};
type R = { runId: string; valid: boolean; score: number; metrics?: Record<string, unknown> };
const alive = setInterval(() => undefined, 1000);   // as the core's process: the pack's polls use unref'd timers
try {
  const mod = await import(join(co, "pack", "pack.ts"));
  const pack = mod.default();
  const seedDir = join(run, "seed");
  write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
  const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
  const ev = (p: typeof pack, c: { id: string; dir: string }, tag: string) => p.evaluate({ domain: p.domains[0], candidate: c, split: "dev",
    scenarios: p.exam.dev, reps: p.exam.reps, tag, runDir: run }) as Promise<R[]>;
  const g0 = await ev(pack, seed, "g0-dev");
  mkdirSync(join(run, "evals"), { recursive: true });
  writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));
  const id = "g1-cccccccccccccccc";
  const cdir = join(run, "gens", "gen-1", "cands", id);
  const files = { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' };
  write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: "c", changed: ["settings.json"] }) });
  write(join(run, "gens", "gen-1"), { "drafted.json": JSON.stringify({ gen: 1, ids: [id] }), "dossier.md": `## Champion ${seed.id} "seed" (since gen 0)\n` });
  const cand = { id, label: "c", dir: cdir, files };
  await pack.screen([cand], seed, 1);
  const g1 = (await ev(pack, cand, `g1-${id}-dev`)).filter((r) => r.valid);
  const rp = join(run, "evals", "g1-champ-repeat.json");
  writeFileSync(rp, JSON.stringify((JSON.parse(readFileSync(rp, "utf8")) as R[]).map((r) => ({ ...r, score: 1,
    metrics: { ...r.metrics, night_scores: ((r.metrics?.night_scores as number[]) ?? [1]).map(() => 1) } }))));
  const ctx = { phase: "selection", split: "dev", rule: { ...pack.promotion, resamples: 300 } };
  const show = (what: string, p: typeof pack) => {
    try {
      const rs = p.gate(g1, g0, ctx) as string[];
      const d105 = rs.filter((r) => /D105|D113/.test(r));
      console.log(`${what}: ${d105.length ? `D105 applied: ${d105[0].slice(0, 120)}` : `NO D105 comparison (gate reasons: ${rs.length ? rs.join(" | ").slice(0, 160) : "none"})`}`);
    } catch (e) {
      console.log(`${what}: throws: ${(e instanceof Error ? e.message : String(e)).slice(0, 200)}`);
    }
  };
  show("same process (evaluate ran)", pack);
  const fresh = (await import(`${join(co, "pack", "pack.ts")}?restart=1`)).default();
  show("restarted process, cached arm, before the core's screen", fresh);
  await fresh.screen([cand], seed, 1);
  show("restarted process, cached arm, after the core's screen", fresh);
} finally {
  clearInterval(alive);
  rmSync(base, { recursive: true, force: true });
}
