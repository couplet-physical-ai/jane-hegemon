// node --test pack/test/repeat.test.ts  (D105 item 1 through the pack object on the offline path (JH_FAKE=1, the fake
// round): the operator's switch, the champion repeat arm, its events and report; resume-safe. Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const base = mkdtempSync(join(tmpdir(), "jh-repeat-pack-"));
const run = join(base, "runs", "lineage-77");
const drv = join(base, "driver");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = drv;
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";
delete process.env.JH_GUARD_WITH_DEV;
const events = () => (existsSync(join(run, "events.jsonl")) ? readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []);
const until = async (ok: () => boolean, s = 240) => {
  for (let i = 0; i < s * 5 && !ok(); i += 1) await new Promise((r) => setTimeout(r, 200));
  assert.ok(ok(), "timed out");
};

test("D105 item 1 (offline pack): switch off: no repeat; on: the champion's dev re-run in the generation, its report and events; a restart re-runs no arm", async () => {
  try {
    const { default: janePack } = await import("../pack.ts");
    const write = (dir: string, files: Record<string, string>) => {
      for (const [p, t] of Object.entries(files)) {
        mkdirSync(join(dir, p, ".."), { recursive: true });
        writeFileSync(join(dir, p), t);
      }
    };
    const seedDir = join(base, "seed");
    write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
    const pack = janePack();
    const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
    const ev = (c: typeof seed, tag: string) => pack.evaluate({ domain: pack.domains[0], candidate: c, split: "dev", scenarios: pack.exam.dev,
      reps: pack.exam.reps, tag, runDir: run } as never);
    const g0 = await ev(seed, "g0-dev");
    mkdirSync(join(run, "evals"), { recursive: true });
    writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));   // as the core caches it
    // generation 1: one candidate (the core writes its dir and drafted.json)
    const id = "g1-aaaaaaaaaaaaaaaa";
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: "earlier", changed: ["settings.json"] }) });
    writeFileSync(join(run, "gens", "gen-1", "drafted.json"), JSON.stringify({ gen: 1, ids: [id] }));
    writeFileSync(join(run, "gens", "gen-1", "dossier.md"), `## Champion ${seed.id} "seed" (since gen 0)\n`);   // the core's heading
    const cand = { id, label: "earlier", dir: cdir, files };
    // switch off: screen starts the round only
    await pack.screen!([cand], seed, 1);
    const g1 = await ev(cand, `g1-${id}-dev`);
    writeFileSync(join(run, "evals", `g1-${id}-dev.json`), JSON.stringify(g1));
    assert.ok(!existsSync(join(run, "gens", "gen-1", "pairing.json")), "nothing before the verdict");
    writeFileSync(join(run, "gens", "gen-1", "record.json"), JSON.stringify({ gen: 1, championBefore: seed.id, candidates: [{ id }], winner: null, at: new Date().toISOString() }));
    await until(() => existsSync(join(run, "gens", "gen-1", ".pairing-logged")));
    assert.ok(!events().some((e) => e.event === "champion-repeat"));
    const rep = JSON.parse(readFileSync(join(run, "gens", "gen-1", "pairing.json"), "utf8"));
    assert.equal(rep.repeat, undefined);
    assert.equal(rep.complete, true);
    assert.ok(events().some((e) => e.event === "generation-pairing" && e.gen === 1));
    assert.match(readFileSync(join(run, "lineage.log"), "utf8"), /gen 1 pairing \(D105, reporting only/);
    // switch on from generation 2: the repeat runs, interleaved with the candidate's round, and is reported
    mkdirSync(drv, { recursive: true });
    writeFileSync(join(drv, "champion-repeat-lineage-77.json"), JSON.stringify({ from_gen: 2, why: "D105 measurement" }));
    const id2 = "g2-bbbbbbbbbbbbbbbb";
    const c2dir = join(run, "gens", "gen-2", "cands", id2);
    const files2 = { "settings.json": '{"escalation": {"escalate_below": 0.65}}\n' };
    write(c2dir, { ...files2, "candidate.json": JSON.stringify({ id: id2, label: "later", changed: ["settings.json"] }) });
    writeFileSync(join(run, "gens", "gen-2", "drafted.json"), JSON.stringify({ gen: 2, ids: [id2] }));
    writeFileSync(join(run, "gens", "gen-2", "dossier.md"), `## Champion ${seed.id} "seed" (since gen 0)\n`);
    const cand2 = { id: id2, label: "later", dir: c2dir, files: files2 };
    await pack.screen!([cand2], seed, 2);
    const g2 = await ev(cand2, `g2-${id2}-dev`);
    writeFileSync(join(run, "evals", `g2-${id2}-dev.json`), JSON.stringify(g2));
    writeFileSync(join(run, "gens", "gen-2", "record.json"), JSON.stringify({ gen: 2, championBefore: seed.id, candidates: [{ id: id2 }], winner: null, at: new Date().toISOString() }));
    await until(() => existsSync(join(run, "gens", "gen-2", ".pairing-logged")));
    const repeat = JSON.parse(readFileSync(join(run, "evals", "g2-champ-repeat.json"), "utf8"));
    assert.equal(repeat.length, g0.length);
    const arms = join(run, "rounds", seed.id, "arms");
    for (const a of ["g2-champ-repeat-off", "g2-champ-repeat-on"]) assert.ok(existsSync(join(arms, `${a}.json`)), a);
    const ce = events().filter((e) => e.event === "champion-repeat");
    assert.deepEqual(ce.map((e) => e.state), ["started", "finished"]);
    assert.equal(ce[1].n, g0.length);
    const gp = events().filter((e) => e.event === "generation-pairing" && e.gen === 2);
    assert.equal(gp.length, 1);
    assert.equal(gp[0].repeat.status, "done");
    assert.equal(typeof gp[0].repeat.drift.delta, "number");
    assert.equal(typeof gp[0].candidates[0].vs_repeat.delta, "number");
    // the fake world is deterministic per cell and library: the same champion measured again does not drift
    assert.equal(gp[0].repeat.drift.delta, 0);
    assert.equal(gp[0].repeat.unsafe, false);
    // the core's records are untouched: no g2-champ.json, and its evals cache only gets the repeat's own file
    assert.ok(!existsSync(join(run, "evals", "g2-champ.json")));
    // a restarted unit (a new pack object) with the arms cached but the evals file lost: no arm re-runs
    rmSync(join(run, "evals", "g2-champ-repeat.json"));
    rmSync(join(run, "gens", "gen-2", ".pairing-logged"));
    const started = events().filter((e) => e.event === "arm-started").length;
    const again = janePack();
    await again.screen!([cand2], seed, 2);
    await until(() => existsSync(join(run, "gens", "gen-2", ".pairing-logged")));
    assert.equal(events().filter((e) => e.event === "arm-started").length, started, "no arm re-ran");
    assert.deepEqual(JSON.parse(readFileSync(join(run, "evals", "g2-champ-repeat.json"), "utf8")), repeat);
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});
