// node --test pack/test/repeat-lanes.test.ts  (D105, branch l10-repeat-first, lineage 10+: exam
// `champion_repeat.lanes: "first"` makes the champion repeat's eval call ask for `--lanes-first` (stage/lanes.py
// `lanes_first`: its dev arms first among scored arms); without the key the call is exactly as before. The offline pack
// (JH_FAKE=1) with a recording python wrapper (JH_PYTHON). Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { REPO, repeatLaneArgs } from "../pack.ts";

const base = mkdtempSync(join(tmpdir(), "jh-repeat-lanes-"));
const exam0 = JSON.parse(readFileSync(join(REPO, "pack", "exam.json"), "utf8"));
process.env.JH_FAKE = "1";
process.env.JH_REPEAT_POLL_S = "0.2";
process.env.JH_PAIRING_POLL_S = "0.2";
delete process.env.JH_GUARD_WITH_DEV;

test("repeatLaneArgs: absent = [], \"first\" = [--lanes-first], anything else refused", () => {
  assert.deepEqual(repeatLaneArgs({}), []);
  assert.deepEqual(repeatLaneArgs({ champion_repeat: { gate: true, from_gen: 1 } }), []);
  assert.deepEqual(repeatLaneArgs({ champion_repeat: { gate: true, lanes: "first" } }), ["--lanes-first"]);
  assert.throws(() => repeatLaneArgs({ champion_repeat: { lanes: "last" } }), /want "first"/);
  assert.throws(() => repeatLaneArgs({ champion_repeat: { lanes: true } }), /want "first"/);
});

test("the lineage exams on main: none has champion_repeat.lanes except by an explicit edit (lineage 9 has no champion_repeat)", () => {
  const l9 = JSON.parse(readFileSync(join(REPO, "pack", "exams", "lineage-9.json"), "utf8"));
  assert.equal(l9.champion_repeat, undefined);
  assert.deepEqual(repeatLaneArgs(l9), []);
});

/** One offline generation 1 (seed + one candidate) under `repeat`; returns every stage.round argv the pack ran. */
async function generation(name: string, repeat: Record<string, unknown>): Promise<string[][]> {
  const dir = join(base, name);
  const run = join(dir, "runs", "lineage-76");
  const argvLog = join(dir, "argv.jsonl");
  mkdirSync(dir, { recursive: true });
  const wrap = join(dir, "py.sh");
  writeFileSync(wrap, `#!/bin/sh\npython3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' "$@" >> ${JSON.stringify(argvLog)}\nexec python3 "$@"\n`);
  chmodSync(wrap, 0o755);
  writeFileSync(join(dir, "exam.json"), JSON.stringify({ ...exam0, champion_repeat: repeat }));
  process.env.JH_EXAM = join(dir, "exam.json");
  process.env.JH_LIBS = join(dir, "libs");
  process.env.JH_DRIVER_DIR = join(dir, "driver");   // no operator switch: the exam key alone runs the repeat
  process.env.JH_PYTHON = wrap;
  const { default: janePack } = await import(`../pack.ts?repeat-lanes=${name}-${Date.now()}`);
  const write = (d: string, files: Record<string, string>) => {
    for (const [p, t] of Object.entries(files)) {
      mkdirSync(join(d, p, ".."), { recursive: true });
      writeFileSync(join(d, p), t);
    }
  };
  const seedDir = join(run, "seed");
  write(seedDir, { "skills/crystallizer/recipe.json": "{}", "settings.json": "{}\n" });
  const pack = janePack();
  const seed = { id: "g0-jane-harness-seed", label: "seed", dir: seedDir, files: { "settings.json": "{}\n" } };
  const ev = (c: typeof seed, tag: string) => pack.evaluate({ domain: pack.domains[0], candidate: c, split: "dev", scenarios: pack.exam.dev,
    reps: pack.exam.reps, tag, runDir: run } as never);
  const g0 = await ev(seed, "g0-dev");
  mkdirSync(join(run, "evals"), { recursive: true });
  writeFileSync(join(run, "evals", "g0-dev.json"), JSON.stringify(g0));
  const id = "g1-bbbbbbbbbbbbbbbb";
  const cdir = join(run, "gens", "gen-1", "cands", id);
  const files = { "settings.json": '{"escalation": {"escalate_below": 0.6}}\n' };
  write(cdir, { ...files, "candidate.json": JSON.stringify({ id, label: "c", changed: ["settings.json"] }) });
  writeFileSync(join(run, "gens", "gen-1", "drafted.json"), JSON.stringify({ gen: 1, ids: [id] }));
  writeFileSync(join(run, "gens", "gen-1", "dossier.md"), `## Champion ${seed.id} "seed" (since gen 0)\n`);
  const cand = { id, label: "c", dir: cdir, files };
  await pack.screen!([cand], seed, 1);
  await ev(cand, `g1-${id}-dev`);   // with gate: true it returns once the same-generation champion is in
  assert.ok(existsSync(join(run, "evals", "g1-champ-repeat.json")));
  delete process.env.JH_PYTHON;
  return readFileSync(argvLog, "utf8").trim().split("\n").map((l) => JSON.parse(l) as string[]);
}

const evals = (calls: string[][]) => calls.filter((a) => a.includes("eval"));
const tagOf = (a: string[]) => a[a.indexOf("--tag") + 1];

test("exam champion_repeat.lanes \"first\": only the champion repeat's eval asks for --lanes-first", async () => {
  try {
    const calls = evals(await generation("first", { gate: true, from_gen: 1, lanes: "first" }));
    const rep = calls.filter((a) => tagOf(a) === "g1-champ-repeat");
    assert.equal(rep.length, 1, JSON.stringify(calls));
    assert.ok(rep[0].includes("--lanes-first"));
    for (const a of calls.filter((x) => tagOf(x) !== "g1-champ-repeat")) assert.ok(!a.includes("--lanes-first"), JSON.stringify(a));
  } finally {
    delete process.env.JH_EXAM;
  }
});

test("without the key: the repeat's eval call is the old one (no --lanes-first anywhere)", async () => {
  try {
    const calls = evals(await generation("absent", { gate: true, from_gen: 1 }));
    assert.ok(calls.some((a) => tagOf(a) === "g1-champ-repeat"), JSON.stringify(calls));
    for (const a of calls) assert.ok(!a.includes("--lanes-first"), JSON.stringify(a));
  } finally {
    delete process.env.JH_EXAM;
    rmSync(base, { recursive: true, force: true });
  }
});
