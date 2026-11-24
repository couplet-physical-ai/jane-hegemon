// D113 replay, step 2 (branch l10-gate-closed): the real hegemon core's runGeneration drives the pack, in one process,
// over the copy replay_setup.py made of lineage 9's live generation 1 (gate key on), offline (JH_FAKE=1: stage's eval
// reads the repeat's arms from their cache; a rerun's cells come from the offline stage, never from lanes).
//
//   node lineages/lineage-10/gate-closed-tools/replay.ts <checkout> <run dir of the copy> <case>
//
// cases: void      the partial repeat as it stands: its missing cells are asked once more (the rerun starts), the clock
//                  is then moved past the bound (6 h after the last candidate's dev arm) before the rerun ends -> void
//        complete  the real clock: the rerun ends (offline cells) -> the repeat passes the bar -> the normal verdict
//        restart   every candidate dev arm is in the core's cache, as after a restart: shows whether the gate compared
//                  with the same-generation champion (run it with the base checkout too: finding d)
// Prints one JSON summary: the record (void, winner, each candidate's D105/D113 reasons), the streak, the events and
// lineage.log lines of D113, the rerun's cells.
import { existsSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

const [coArg, runArg, kase] = process.argv.slice(2);
const co = resolve(coArg);
const run = resolve(runArg);
const home = dirname(dirname(run));
Object.assign(process.env, { JH_EXAM: join(home, "exam.json"), JH_FAKE: "1", JH_LIBS: join(home, "libs"), JH_DRIVER_DIR: join(home, "driver"),
  JH_RUNS: dirname(run), JH_REPEAT_POLL_S: "0.2", JH_PAIRING_POLL_S: "0.2" });
const coreDir = join(realpathSync(join(co, "..", "hegemon")), "core");
const { loadState, makeContext, runGeneration } = await import(join(coreDir, "loop.ts"));
const { examDigest } = await import(join(coreDir, "fairness.ts"));
const { default: janePack } = await import(join(co, "pack", "pack.ts"));
const rg = existsSync(join(co, "pack", "repeatgate.ts")) ? await import(join(co, "pack", "repeatgate.ts")) : null;
const alive = setInterval(() => undefined, 1000);
const lines: string[] = [];
try {
  const pack = janePack();
  const ctx = makeContext(pack, "harness", run, (l: string) => lines.push(l));
  const state = await loadState(ctx);
  state.examDigest = await examDigest(pack);   // the copy runs lineage 10's rule: its digest is the new exam's
  writeFileSync(join(run, "state.json"), `${JSON.stringify(state, null, 1)}\n`);
  const champ = state.champion.id;
  if (kase === "void" && rg) {
    // the injected clock: once the rerun has been asked for, any wait jumps to its bound (the rerun cannot finish in time)
    const t = { off: 0 };
    rg.clock.now = () => Date.now() + t.off;
    const realWait = rg.clock.wait;
    rg.clock.wait = async (ms: number, p?: Promise<unknown>) => {
      // the rerun writes its cells file within milliseconds, before its eval process starts (which takes far longer)
      const f = join(run, "rounds", champ, "g1-champ-repeat-r1.scenarios.json");
      for (let i = 0; i < 30 && !existsSync(f); i += 1) await new Promise((r) => setTimeout(r, 5));
      if (existsSync(f)) t.off += ms;
      else await realWait(ms, p);
    };
  }
  let err: string | null = null;
  try {
    await runGeneration(ctx, (await loadState(ctx))!, { count: 3, model: async () => { throw new Error("no drafting in a replay"); },
      screen: pack.screen?.bind(pack) });
  } catch (e) {
    err = e instanceof Error ? e.message : String(e);
  }
  const rec = existsSync(join(run, "gens", "gen-1", "record.json")) ? JSON.parse(readFileSync(join(run, "gens", "gen-1", "record.json"), "utf8")) : null;
  const after = JSON.parse(readFileSync(join(run, "state.json"), "utf8"));
  const ev = existsSync(join(run, "events.jsonl")) ? readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)) : [];
  const r1 = join(run, "rounds", champ, "g1-champ-repeat-r1.scenarios.json");
  const evals = (tag: string) => (existsSync(join(run, "evals", `${tag}.json`)) ? JSON.parse(readFileSync(join(run, "evals", `${tag}.json`), "utf8")) as { valid: boolean }[] : null);
  const rep = evals("g1-champ-repeat");
  const rep1 = evals("g1-champ-repeat-r1");
  // what generation 2 would carry (the pack's own required drafts, D92 rulings; the drafter keeps one slot)
  const gen2 = rec?.void && pack.requiredDrafts ? (await pack.requiredDrafts({ generation: 2, domain: ctx.domain, champion: state.champion.files,
    runDir: run })).map((d: { label: string }) => d.label) : null;
  console.log(JSON.stringify({ gen2_required: gen2,
    checkout: co, case: kase, error: err,
    repeat: rep ? { n: rep.length, valid: rep.filter((r) => r.valid).length } : null,
    rerun: existsSync(r1) ? { asked_cells: (JSON.parse(readFileSync(r1, "utf8")) as { cells: string[] }).cells.length, rows: rep1 ? rep1.length : null,
      valid: rep1 ? rep1.filter((r) => r.valid).length : null } : null,
    record: rec ? { void: rec.void ?? null, winner: rec.winner, candidates: rec.candidates.map((c: { id: string; passed?: boolean; gate?: string[] }) =>
      ({ id: c.id, passed: c.passed, d105_d113: (c.gate ?? []).filter((r) => /D105|D113/.test(r)).map((r) => r.slice(0, 160)) })) } : null,
    state: { gen: after.gen, streak: after.streak, champion: after.champion.id },
    void_json: existsSync(join(run, "gens", "gen-1", "void.json")),
    carry_rulings: (rec?.candidates ?? []).filter((c: { id: string }) => existsSync(join(run, "rounds", c.id, "instrument-void.json"))).map((c: { id: string }) => c.id),
    events: ev.filter((e) => e.event === "generation-void" || (e.event === "champion-repeat" && e.gen === 1)).map((e) => ({ event: e.event, state: e.state,
      cells: e.cells, valid: e.valid, expected: e.expected, cause: typeof e.cause === "string" ? e.cause.slice(0, 200) : undefined })),
    lineage_log: existsSync(join(run, "lineage.log")) ? readFileSync(join(run, "lineage.log"), "utf8").split("\n").filter((l) => /D113|VOID/.test(l)).map((l) => l.slice(0, 300)) : [],
    core_log: lines.filter((l) => /gen 1 (done|g1-)/.test(l)).map((l) => l.slice(0, 300)),
  }, null, 1));
} finally {
  clearInterval(alive);
}
process.exit(0);
