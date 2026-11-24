// node --test pack/test/guardrepeat.test.ts  (D109 rule 6 through the pack object on the offline path (JH_FAKE=1, the fake
// round): with the exam key lane_boot "paused" the champion repeat also scores the guard under its own tag, measurement
// only; without the key nothing changes. Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const base = mkdtempSync(join(tmpdir(), "jh-guardrepeat-pack-"));
const run = join(base, "runs", "lineage-78");
const drv = join(base, "driver");
process.env.JH_FAKE = "1";
process.env.JH_LIBS = join(base, "libs");
process.env.JH_DRIVER_DIR = drv;
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";
delete process.env.JH_GUARD_WITH_DEV;
const examPath = join(base, "exam.json");
const events = () => (existsSync(join(run, "events.jsonl")) ? readFileSync(join(run, "events.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []);
const until = async (ok: () => boolean, s = 240) => {
  for (let i = 0; i < s * 5 && !ok(); i += 1) await new Promise((r) => setTimeout(r, 200));
  assert.ok(ok(), "timed out");
};

test("D109 rule 6 (offline pack): guardRepeatOn only with lane_boot paused; its tag is the repeat's own", async () => {
  const { guardRepeatOn, guardRepeatTag } = await import("../pack.ts");
  assert.equal(guardRepeatOn({}), false);
  assert.equal(guardRepeatOn({ lane_boot: "paused" }), true);
  assert.equal(guardRepeatOn({ lane_boot: "realtime" }), false);
  assert.equal(guardRepeatOn({ champion_repeat: { guard: true } }), true);   // without the boot key (D112 rule 1)
  assert.equal(guardRepeatOn({ champion_repeat: { gate: true } }), false);
  assert.equal(guardRepeatTag(3), "g3-champ-repeat-guard");
});

test("D109 rule 6 (offline pack): with lane_boot the generation's champion repeat is followed by its guard repeat", async () => {
  try {
    const { REPO } = await import("../pack.ts");
    const exam = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
    writeFileSync(examPath, JSON.stringify({ ...exam, lane_boot: "paused" }));
    process.env.JH_EXAM = examPath;
    const { default: janePack } = await import(`../pack.ts?lane-boot=${Date.now()}`);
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
    writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));
    mkdirSync(drv, { recursive: true });
    writeFileSync(join(drv, "champion-repeat-lineage-78.json"), JSON.stringify({ from_gen: 1, why: "D105 measurement" }));
    const id = "g1-cccccccccccccccc";
    const cdir = join(run, "gens", "gen-1", "cands", id);
    const files = { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' };
    write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: "c", changed: ["settings.json"] }) });
    writeFileSync(join(run, "gens", "gen-1", "drafted.json"), JSON.stringify({ gen: 1, ids: [id] }));
    writeFileSync(join(run, "gens", "gen-1", "dossier.md"), `## Champion ${seed.id} "seed" (since gen 0)\n`);
    const cand = { id, label: "c", dir: cdir, files };
    await pack.screen!([cand], seed, 1);
    const g1 = await ev(cand, `g1-${id}-dev`);
    writeFileSync(join(run, "evals", `g1-${id}-dev.json`), JSON.stringify(g1));
    await until(() => existsSync(join(run, "evals", "g1-champ-repeat-guard.json")));
    const guard = JSON.parse(readFileSync(join(run, "evals", "g1-champ-repeat-guard.json"), "utf8"));
    assert.equal(guard.length, pack.exam.guard.length * pack.exam.reps);
    assert.ok(existsSync(join(run, "evals", "g1-champ-repeat.json")), "the dev repeat ran first");
    const ce = events().filter((e) => e.event === "champion-repeat");
    assert.deepEqual(ce.map((e) => [e.split ?? "dev", e.state]), [["dev", "started"], ["dev", "finished"], ["guard", "started"], ["guard", "finished"]]);
    assert.equal(ce[3].tag, "g1-champ-repeat-guard");
    // measurement only: the core's own guard files are untouched
    assert.ok(!existsSync(join(run, "evals", "g1-champ.json")));
  } finally {
    delete process.env.JH_EXAM;
    rmSync(base, { recursive: true, force: true });
  }
});
