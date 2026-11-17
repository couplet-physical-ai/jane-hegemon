// node --test pack/test/pack.test.ts  (Node >= 22.18 strips types; no deps)
import assert from "node:assert/strict";
import { test } from "node:test";
import { janeGate, lintCandidate, pairedMetric } from "../pack.ts";

const run = (s: string, rep: number, score: number, metrics: Record<string, number> = {}) => ({
  scenarioId: s, rep, runId: `${s}#${rep}`, score, valid: true, metrics,
});

test("the Veil lint rejects forbidden words and reserved numbers in Jane's files", () => {
  assert.equal(lintCandidate({ "skills/realtime/SKILL.md": "Look at the frames before you report.\n" }).length, 0);
  const bad = lintCandidate({ "skills/realtime/SKILL.md": "In the simulation, episode 3 used seed 960001.\n" });
  assert.ok(bad.some((p) => p.includes("simulat")));
  assert.ok(bad.some((p) => /episod/i.test(p)));
  assert.ok(bad.some((p) => p.includes("960001")));
  assert.ok(lintCandidate({ "skills/crystallizer/SKILL.md": "Rehearse on the digital twin.\n" }).length === 0, "allow-listed phrase");
  assert.ok(lintCandidate({ "skills/realtime/SKILL.md": "the twin\n" }).length > 0);
});

test("JSON bounds are enforced", () => {
  assert.equal(lintCandidate({ "settings.json": JSON.stringify({ escalation: { escalate_below: 0.5 } }) }).length, 0);
  assert.ok(lintCandidate({ "settings.json": JSON.stringify({ escalation: { escalate_below: 0.99 } }) })[0].includes("outside"));
  assert.ok(lintCandidate({ "settings.json": "{not json" })[0].includes("invalid JSON"));
});

test("paired metrics only use cells valid in both arms with the metric", () => {
  const a = [run("s", 0, 1, { success_on: 1 }), run("s", 1, 1, { success_on: 0 }), run("s", 2, 0)];
  const b = [run("s", 0, 0, { success_on: 1 }), run("s", 2, 1, { success_on: 1 })];
  assert.deepEqual(pairedMetric(a, b, "success_on"), [[1], [1]]);
});

test("the secondary gates", () => {
  const inc = [0, 1, 2, 3].map((r) => run("s", r, 1, { success_on: 1, llm_calls_on: 10, strict: 1, l1_ms_p95: 5 }));
  assert.deepEqual(janeGate(inc, inc, { split: "dev", phase: "selection" }), []);
  const worse = inc.map((r, i) => ({ ...r, metrics: { ...r.metrics, success_on: i < 2 ? 0 : 1 } }));
  assert.ok(janeGate(worse, inc, { split: "dev", phase: "selection" })[0].includes("L2-on success"));
  const chatty = inc.map((r) => ({ ...r, metrics: { ...r.metrics, llm_calls_on: 20 } }));
  assert.ok(janeGate(chatty, inc, { split: "dev", phase: "selection" })[0].includes("LLM calls"));
  const slow = inc.map((r) => ({ ...r, metrics: { ...r.metrics, l1_ms_p95: 80 } }));
  assert.ok(janeGate(slow, inc, { split: "dev", phase: "selection" })[0].includes("fast layer"));
  const sloppy = inc.map((r, i) => ({ ...r, metrics: { ...r.metrics, strict: i < 1 ? 0 : 1 } }));
  assert.ok(janeGate(sloppy, inc, { split: "heldout", phase: "final" })[0].includes("strict"));
});

test("D28: the screen drops a no-change round and the dossier lists it as not measured", async () => {
  const { mkdtempSync, mkdirSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const janePack = (await import("../pack.ts")).default;
  const run = mkdtempSync(join(tmpdir(), "jh-d28-"));
  for (const id of ["g1-a", "g1-b"]) {
    mkdirSync(join(run, "gens", "gen-1", "cands", id), { recursive: true });
    writeFileSync(join(run, "gens", "gen-1", "cands", id, "candidate.json"), JSON.stringify({ label: `label-${id}` }));
    mkdirSync(join(run, "rounds", id), { recursive: true });
    writeFileSync(join(run, "rounds", id, "round.json"), JSON.stringify({ done: true, nights: [{ shipped: false }, { shipped: false }] }));
  }
  writeFileSync(join(run, "rounds", "g1-b", "no-change.json"), JSON.stringify({ reason: "no change: test" }));
  // never call pack.screen here: it starts real rounds (fleet lanes) for its candidates
  const { dropNoChange } = await import("../pack.ts");
  assert.deepEqual(dropNoChange(run, ["g1-a", "g1-b"]), ["g1-a"]);
  const pack = janePack();
  const text = await pack.dossier!({ runDir: run, championRuns: [], champion: { id: "seed", label: "seed", dir: join(run, "seed"), files: {} } } as never);
  assert.match(text, /nights changed nothing \(D28/);
  assert.match(text, /label-g1-b \(g1-b\): not measured, not falsified\. night 0: kept the champion's library, night 1: kept/);
  assert.doesNotMatch(text, /label-g1-a/);
});

test("digest_paths=relative: two checkouts of the same commit in different dirs give the same exam digest", async () => {
  const { execFileSync } = await import("node:child_process");
  const { existsSync, mkdtempSync, mkdirSync, symlinkSync, readFileSync, writeFileSync, rmSync, realpathSync } = await import("node:fs");
  const { join, resolve, dirname } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const repo = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
  const core = realpathSync(resolve(repo, "..", "hegemon"));          // pack.ts imports ../../hegemon/core
  const git = (cwd: string, ...a: string[]) => execFileSync("git", a, { cwd, env: { ...process.env, GIT_TERMINAL_PROMPT: "0" }, timeout: 60_000 }).toString().trim();
  const head = git(repo, "rev-parse", "HEAD");
  const base = mkdtempSync(join(dirname(repo), ".jh-digest-"));       // a sibling, on the same disk
  const tops = [join(base, "x"), join(base, "y", "deeper")];
  try {
    const digests: Record<string, string[]> = { legacy: [], relative: [] };
    for (const top of tops) {
      mkdirSync(top, { recursive: true });
      symlinkSync(core, join(top, "hegemon"));
      const co = join(top, "jane-hegemon");
      git(repo, "worktree", "add", "-q", "--detach", co, head);
      const l2 = JSON.parse(readFileSync(join(co, "pack", "exams", "lineage-2.json"), "utf8"));
      writeFileSync(join(co, "pack", "exams", "t-relative.json"), JSON.stringify({ ...l2, digest_paths: "relative" }, null, 1));
      for (const [k, f] of [["legacy", "lineage-2.json"], ["relative", "t-relative.json"]] as const) {
        const out = execFileSync("node", [join(core, "core", "cli.ts"), "domains", "--pack", join(co, "pack")], {
          cwd: co, env: { ...process.env, JH_EXAM: join(co, "pack", "exams", f) }, timeout: 120_000 }).toString();
        digests[k].push((/exam ([0-9a-f]{16})/.exec(out) ?? [])[1]);
      }
    }
    assert.ok(digests.relative[0] && digests.relative[0] === digests.relative[1], `relative: ${digests.relative}`);
    assert.notEqual(digests.legacy[0], digests.legacy[1], "legacy digests depend on the checkout path (lineage 1-2 keep that)");
  } finally {
    for (const top of tops) {
      const co = join(top, "jane-hegemon");
      if (existsSync(co)) git(repo, "worktree", "remove", "--force", co);
    }
    rmSync(base, { recursive: true, force: true });
  }
});

test("frozenRootsFor: only when the exam opts in", async () => {
  const { frozenRootsFor } = await import("../pack.ts");
  assert.equal(frozenRootsFor({}, "/lab"), undefined);
  assert.deepEqual(Object.keys(frozenRootsFor({ digest_paths: "relative" }, "/lab") ?? {}), ["repo", "lab"]);
});

test("lineage 2 is frozen: its instrument, frozen set, objective and lint are unchanged by the lineage-3 flags", async () => {
  const { execFileSync } = await import("node:child_process");
  const { join, dirname } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const here = dirname(fileURLToPath(import.meta.url));
  const out = execFileSync(process.execPath, [join(here, "l2-fingerprint.ts")], {
    env: { ...process.env, JH_EXAM: join(here, "..", "exams", "lineage-2.json") }, timeout: 60_000, encoding: "utf8",
  });
  const r = JSON.parse(out.trim().split("\n").pop()!);
  // 79fc89244b8bb94a = the lineage-2 instrument at 04966b7 (path-independent; the core digest is 8f733e677d6e442c only in
  // ~/src/jane-hegemon). A change here means lineage 2's restart would die with "exam drift".
  assert.equal(r.fingerprint, "79fc89244b8bb94a");
  assert.ok(!r.frozen.includes("floor/escalation.py"));
  assert.equal(r.objectiveIsBase, true);
  assert.equal(r.lintRepeat, 1, "repeat_family_after must stay 0 in lineage 2");
});

test("D33: an exam with `routing` freezes the router, the gate verdicts and the MuJoCo world code; without it nothing", async () => {
  const { frozenFiles, loadExamFile, REPO } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { existsSync } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  const l2 = loadExamFile(join(dirname(fileURLToPath(import.meta.url)), "..", "exams", "lineage-2.json"));
  const base = frozenFiles(l2, "/lab");
  assert.ok(!base.some((p) => p.includes("/sim/") || p.endsWith("stage/routing.py")));
  const routed = frozenFiles({ ...l2, routing: { stack: "jane", mujoco: "gate", scene_sha256: "0".repeat(64) } }, "/lab");
  const extra = routed.filter((p) => !base.includes(p)).map((p) => relative(REPO, p));
  for (const f of ["stage/routing.py", "sim/mujoco/routing.py", "sim/parity/jane/results-n20.json", "sim/mujoco/episode.py",
    "sim/mujoco/model.py", "sim/mujoco/backend.py", "sim/mujoco/serve.py", "sim/parity/results/P4a__v2_stall_short.json",
    "sim/parity/results/P4a__nominal.json"]) assert.ok(extra.includes(f), f);
  for (const f of extra) assert.ok(existsSync(join(REPO, f)), f);
  assert.deepEqual(routed.slice(0, base.length), base);
});

test("D32: repeat_family_after bounds and objective text only when the exam has the trigger", async () => {
  const { objectiveFor, OBJECTIVE, repeatFamilyOn } = await import("../pack.ts");
  const s = (v: number) => ({ "settings.json": JSON.stringify({ escalation: { escalate_below: 0.55, repeat_family_after: v } }) });
  assert.equal(lintCandidate(s(0)).length, 0);
  assert.ok(lintCandidate(s(2))[0].includes("must be 0"));
  for (const v of [0, 2, 3, 5]) assert.equal(lintCandidate(s(v), { repeatFamily: true }).length, 0, String(v));
  for (const v of [1, 6, 2.5, -1]) assert.ok(lintCandidate(s(v), { repeatFamily: true }).length > 0, String(v));
  assert.equal(objectiveFor({}), OBJECTIVE);
  assert.equal(repeatFamilyOn({ escalation_triggers: ["repeat_family"] }), true);
  const l3 = objectiveFor({ escalation_triggers: ["repeat_family"] });
  assert.ok(l3.startsWith(OBJECTIVE) && l3.includes("repeat_family_after"));
});
