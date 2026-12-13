// node --test pack/test/pack.test.ts  (Node >= 22.18 strips types; no deps)
import assert from "node:assert/strict";
import { test } from "node:test";
import { janeGate, lintCandidate, pairedMetric } from "../pack.ts";
import { examFile, examPath, examSkip, withheld } from "./withheld.ts";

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
      if (!existsSync(join(co, "pack", "exams", "lineage-2.json"))) {   // withheld from the public release: the stand-in
        mkdirSync(join(co, "pack", "exams"), { recursive: true });
        writeFileSync(join(co, "pack", "exams", "lineage-2.json"), readFileSync(examPath(2)!, "utf8"));
      }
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

test("lineage 2 is frozen: its instrument, frozen set, objective and lint are unchanged by the lineage-3 flags",
  { skip: withheld("the lineage-2 exam (the pinned fingerprint hashes the real file)", examFile(2)) }, async () => {
  const { execFileSync } = await import("node:child_process");
  const { join, dirname } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const here = dirname(fileURLToPath(import.meta.url));
  const out = execFileSync(process.execPath, [join(here, "l2-fingerprint.ts")], {
    env: { ...process.env, JH_EXAM: join(here, "..", "exams", "lineage-2.json") }, timeout: 60_000, encoding: "utf8",
  });
  const r = JSON.parse(out.trim().split("\n").pop()!);
  // 79fc89244b8bb94a = the lineage-2 instrument at 04966b7 (path-independent; the core digest is 8f733e677d6e442c only in
  // ~/src/jane-hegemon), held for as long as lineage 2 ran. Lineage 2 ended at 07:22:46Z Nov 18 (plateau; ended.json
  // keeps 8f733e677d6e442c) and can no longer restart; D47 then widened jane/AGENT.md, one of its frozen files, for
  // lineage 3: d2e8d794acc6ba20. D81: lineage 5's boundary patch (stage/exam.py SPLIT_PAGES, applied by the driver at
  // the 4 -> 5 boundary, after lineage 4 ended) moves it to 5c0f5ff916674db2. D99 note 2: lineage 9's boundary patch
  // (stage/exam.py dev pages 966000-967999, guard 968000-968999, da0ee7f at the 8 -> 9 boundary; D98's digest note)
  // moves it to ce0b2a38c5d3b495. D110: lineage 10's boundary patch (cde18cb3 at the 9 -> 10 boundary) adds 3 words to
  // veil/vocabulary.txt, the `veil` instrument domain hashed here (that file alone moves it): 29238f5c4a2356e7;
  // ce0b2a38c5d3b495 verifies at 7d0bc680 (= cde18cb3^). L12 boundary (l12-boundary, jh-l12-force's touch record):
  // floor/hook.py, a frozen file of every exam, gains `_touch_keys` (a no-op without the exam key touch_record):
  // e78e3e4949d38e15 (29238f5c4a2356e7 verifies with main's floor/hook.py). L13 boundary (673456b2, stage/exam.py
  // SPLIT_PAGES dev page 969000-969999): 694c23b0e7e73c6d. L14 Gate 3 (a8e4642d, delta vs 7917a716 adds only the
  // 941000-941999 practice train page in stage/exam.py SPLIT_PAGES, same as L9_DIGEST_AFTER_L14_PATCH):
  // f454f19f76840b02. Any other change here is a lineage-2 drift.
  const { readFileSync } = await import("node:fs");
  const ex = readFileSync(join(here, "..", "..", "stage", "exam.py"), "utf8");
  const d81 = ex.includes("SPLIT_PAGES");
  const d110 = /^\\bpxr\\b$/m.test(readFileSync(join(here, "..", "..", "veil", "vocabulary.txt"), "utf8"));
  const l12 = readFileSync(join(here, "..", "..", "floor", "hook.py"), "utf8").includes("def _touch_keys(");
  assert.equal(r.fingerprint, !d81 ? "d2e8d794acc6ba20" : !ex.includes("966000") ? "5c0f5ff916674db2"
    : !d110 ? "ce0b2a38c5d3b495" : !l12 ? "29238f5c4a2356e7"
    : ex.includes("941000") ? "f454f19f76840b02" : ex.includes("969000") ? "694c23b0e7e73c6d" : "e78e3e4949d38e15");
  assert.ok(!r.frozen.includes("floor/escalation.py"));
  assert.equal(r.objectiveIsBase, true);
  assert.equal(r.lintRepeat, 1, "repeat_family_after must stay 0 in lineage 2");
});

test("D33: an exam with `routing` freezes the router, the gate verdicts and the MuJoCo world code; without it nothing", async () => {
  const { frozenFiles, loadExamFile, REPO } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { existsSync } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  const l2 = loadExamFile(examPath(2)!);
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

test("D45: an exam with veil.camera_model usb-v2 freezes veil/camera2.py and floor/escalation.py; lineage 2 freezes neither", async () => {
  const { frozenFiles, loadExamFile, REPO, cameraV2On } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const l2 = loadExamFile(examPath(2)!);
  const base = frozenFiles(l2, "/lab").map((p) => relative(REPO, p));
  assert.ok(!base.includes("veil/camera2.py") && !base.includes("floor/escalation.py"));
  assert.equal(cameraV2On(l2), false);
  const v2 = frozenFiles({ ...l2, veil: { camera_model: "usb-v2" } }, "/lab").map((p) => relative(REPO, p));
  assert.deepEqual(v2.filter((p) => !base.includes(p)).sort(), ["floor/escalation.py", "veil/camera2.py"]);
  assert.equal(cameraV2On({ veil: { camera_model: "usb-v1" } }), false);
});

test("D99 notes 10-11: an exam with veil.camera_model imx678-v1 freezes veil/camera3.py and floor/escalation.py; lineage 2 freezes neither", async () => {
  const { frozenFiles, loadExamFile, REPO, cameraImx678On } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const l2 = loadExamFile(examPath(2)!);
  const base = frozenFiles(l2, "/lab").map((p) => relative(REPO, p));
  assert.ok(!base.includes("veil/camera3.py"));
  assert.equal(cameraImx678On(l2), false);
  const v3 = frozenFiles({ ...l2, veil: { camera_model: "imx678-v1" } }, "/lab").map((p) => relative(REPO, p));
  assert.deepEqual(v3.filter((p) => !base.includes(p)).sort(), ["floor/escalation.py", "veil/camera3.py"]);
  assert.equal(cameraImx678On({ veil: { camera_model: "usb-v2" } }), false);
});

test("D48: an exam with veil.lab_dressing freezes the layer's files and the code that applies it; lineages 2-3 freeze neither", { skip: examSkip(3) }, async () => {
  const { frozenFiles, loadExamFile, REPO, labDressingFiles } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const { readdirSync } = await import("node:fs");
  const ex = (n: number) => loadExamFile(examPath(n)!);
  for (const n of [2, 3]) {
    const e = ex(n);
    assert.deepEqual(labDressingFiles(e), []);
    assert.ok(!frozenFiles(e, "/lab").some((p) => relative(REPO, p).startsWith("veil/dressing")));
  }
  const l3 = ex(3);
  const base = frozenFiles(l3, "/lab").map((p) => relative(REPO, p));
  const dressed = frozenFiles({ ...l3, veil: { ...(l3.veil ?? {}), lab_dressing: "p4a-00000000" } }, "/lab").map((p) => relative(REPO, p));
  assert.deepEqual(dressed.filter((p) => !p.startsWith("veil/dressing/")), base);
  const extra = dressed.filter((p) => p.startsWith("veil/dressing/"));
  const tex = readdirSync(join(REPO, "veil/dressing/layers/p4a/textures")).map((f) => `veil/dressing/layers/p4a/textures/${f}`);
  assert.deepEqual(extra.slice(0, 2), ["veil/dressing/__init__.py", "veil/dressing/batch.py"]);
  assert.deepEqual(extra.slice(2).sort(), ["veil/dressing/layers/p4a/dressing.usda", ...tex].sort());
  assert.throws(() => labDressingFiles({ veil: { lab_dressing: "nope-00000000" } }));
  assert.throws(() => labDressingFiles({ veil: { lab_dressing: "p4a" } }));
});

test("D54: an exam with veil.lab_lighting freezes the lighting layer's files and the code that applies it; lineages 2-4 freeze none", { skip: examSkip(3, 4) }, async () => {
  const { frozenFiles, loadExamFile, REPO, labLightingFiles } = await import("../pack.ts");
  const { join, dirname, relative } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const ex = (n: number) => loadExamFile(examPath(n)!);
  for (const n of [2, 3, 4]) {
    const e = ex(n);
    assert.deepEqual(labLightingFiles(e), []);
    assert.ok(!frozenFiles(e, "/lab").some((p) => relative(REPO, p).startsWith("veil/lighting")));
  }
  const l4 = ex(4);
  const base = frozenFiles(l4, "/lab").map((p) => relative(REPO, p));
  const lit = frozenFiles({ ...l4, veil: { ...(l4.veil ?? {}), lab_lighting: "p4a-00000000" } }, "/lab").map((p) => relative(REPO, p));
  assert.deepEqual(lit.filter((p) => !p.startsWith("veil/lighting/")), base);
  const extra = lit.filter((p) => p.startsWith("veil/lighting/"));
  assert.deepEqual(extra, ["veil/lighting/__init__.py", "veil/lighting/batch.py", "veil/lighting/layers/p4a/lighting.usda",
    "veil/lighting/layers/p4a/render.json"]);
  assert.throws(() => labLightingFiles({ veil: { lab_lighting: "nope-00000000" } }));
  assert.throws(() => labLightingFiles({ veil: { lab_lighting: "p4a" } }));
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

test("D40: the lineage-2 exam gives exactly the old promotion rule, gates and counts (no dev_reps / objective / regression keys)", async () => {
  const { buildExam, devRepsOf, loadExamFile, promotionFor, regressionGateFor } = await import("../pack.ts");
  const { join, dirname } = await import("node:path");
  const { readFileSync } = await import("node:fs");
  const { fileURLToPath } = await import("node:url");
  const here = dirname(fileURLToPath(import.meta.url));
  const l2 = loadExamFile(examPath(2)!);
  const promo = JSON.parse(readFileSync(join(here, "..", "promotion.json"), "utf8"));
  assert.equal(promotionFor(l2, promo), promo, "the very object: promotion.json unchanged");
  assert.ok(!("weighting" in promotionFor(l2, promo)));
  assert.equal(regressionGateFor(l2), undefined);
  const ex = buildExam({ ...l2, heldout_tokens_file: "" });
  assert.deepEqual(Object.keys(ex), ["dev", "guard", "heldout", "reps"], "no `expected` key");
  assert.equal(ex.dev.length * ex.reps, 168);
  assert.ok(ex.dev.every((s) => devRepsOf(l2, s) === 4));
  // janeGate without the regression option: exactly the old reasons
  const inc = [0, 1].map((r) => run("P4a/nominal/reg", r, 1, { success_on: 1, llm_calls_on: 10, strict: 1, l1_ms_p95: 5 }));
  const lost = inc.map((r) => ({ ...r, score: 0, metrics: { ...r.metrics, night_scores: [0, 0] as unknown as number } }));
  assert.deepEqual(janeGate(lost, inc, { split: "dev", phase: "selection" }), []);
});

test("D40: the lineage-3 exam: 182 dev L2-off cells, scenario-equal objective, regression gate 1/28 (dev 1, held-out 4)", { skip: examSkip(3) }, async () => {
  const { buildExam, devRepsOf, loadExamFile, promotionFor, regressionAllowed, regressionGateFor } = await import("../pack.ts");
  const { join, dirname } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const l3 = loadExamFile(examPath(3)!);
  const ex = buildExam(l3);
  // lineage 3 is frozen with its first-time-dev scenarios (D47); the known P4a part is D40's 182 cells
  const known = ex.dev.filter((s) => !/^T\d{3,4}\//.test(s));
  assert.equal(known.reduce((a, s) => a + devRepsOf(l3, s), 0), 182);
  assert.equal(known.filter((s) => devRepsOf(l3, s) === 1).length, 14);
  assert.equal(known.filter((s) => devRepsOf(l3, s) === 6).length, 28);
  assert.equal(ex.reps, 4, "guard and held-out keep 4 uniform reps");
  assert.equal(promotionFor(l3, { confidence: 0.9 }).weighting, "scenario");
  const g = regressionGateFor(l3)!;
  assert.deepEqual(g.planned, { dev: 28, heldout: 112 });
  assert.equal(regressionAllowed(g, "dev"), 1);
  assert.equal(regressionAllowed(g, "heldout"), 4);
  assert.equal(regressionAllowed(g, "guard"), undefined);
});

test("D40: the regression gate counts (cell, night) losses minus wins on the regression scenarios, dev and held-out", async () => {
  const { regressionNet } = await import("../pack.ts");
  const g = { scenarios: ["P4a/nominal/reg", "P4a/nominal/hard"], maxLostPer28: 1, planned: { dev: 28, heldout: 112 } };
  const cell = (s: string, rep: number, ns: (number | null)[], extra: Record<string, number> = {}) =>
    ({ ...run(s, rep, ns.every((x) => x !== null) ? ns.reduce((a: number, b) => a + (b ?? 0), 0) / ns.length : 0, { ...extra }),
      valid: ns.every((x) => x !== null), metrics: { ...extra, night_scores: ns as unknown as number } });
  const inc = [cell("P4a/nominal/reg", 0, [1, 1]), cell("P4a/nominal/hard", 0, [1, 1]), cell("P4a/v1:pose_far/reg", 0, [1, 1])];
  // one night lost on a regression cell: net 1 = allowed -> pass
  const one = [cell("P4a/nominal/reg", 0, [1, 0]), cell("P4a/nominal/hard", 0, [1, 1]), cell("P4a/v1:pose_far/reg", 0, [0, 0])];
  assert.deepEqual(regressionNet(one, inc, g), { lost: 1, won: 0, net: 1, cellNights: 4, lostIn: ["P4a/nominal/reg"] });
  assert.ok(!janeGate(one, inc, { split: "dev", phase: "selection" }, { regression: g }).some((r) => r.startsWith("regression")));
  // two lost: net 2 > 1 -> fail (the non-regression scenario never counts)
  const two = [cell("P4a/nominal/reg", 0, [0, 1]), cell("P4a/nominal/hard", 0, [1, 0])];
  const reasons = janeGate(two, inc, { split: "dev", phase: "selection" }, { regression: g });
  assert.ok(reasons[0].startsWith("regression: net 2 lost"), reasons.join());
  // a won night offsets a lost one
  const incMixed = [cell("P4a/nominal/reg", 0, [0, 1]), cell("P4a/nominal/hard", 0, [1, 1])];
  const mixed = [cell("P4a/nominal/reg", 0, [1, 0]), cell("P4a/nominal/hard", 0, [1, 0])];
  assert.equal(regressionNet(mixed, incMixed, g).net, 1);
  // invalid cells never pair; guard is never gated
  const inv = [cell("P4a/nominal/reg", 0, [0, null]), cell("P4a/nominal/hard", 0, [0, 0])];
  assert.equal(regressionNet(inv, inc, g).cellNights, 2);
  assert.deepEqual(janeGate(two, inc, { split: "guard", phase: "selection" }, { regression: g }), []);
  // held-out: tokens, marked by metrics.regression; allowed 4 of 112
  const tok = (i: number, ns: number[], reg: boolean) => cell(`H3-${i}`, 0, ns, reg ? { regression: 1 } : {});
  const hInc = [1, 2, 3, 4, 5].map((i) => tok(i, [1, 1], i <= 4));
  const hFour = [1, 2, 3, 4, 5].map((i) => tok(i, i <= 2 ? [0, 0] : [1, 1], i <= 4));
  assert.ok(!janeGate(hFour, hInc, { split: "heldout", phase: "final" }, { regression: g }).some((r) => r.startsWith("regression")));
  const hFive = [1, 2, 3, 4, 5].map((i) => tok(i, i <= 3 ? [0, 0] : [1, 1], i <= 4));
  assert.ok(janeGate(hFive, hInc, { split: "heldout", phase: "final" }, { regression: g })[0].startsWith("regression: net 6 lost"));
});

test("D40: the dossier shows the regression gate (champion record + each measured candidate's count)", async () => {
  const { mkdtempSync, mkdirSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { regressionDossier } = await import("../pack.ts");
  const dir = mkdtempSync(join(tmpdir(), "jh-d40-"));
  const g = { scenarios: ["P4a/nominal/reg"], maxLostPer28: 1, planned: { dev: 28, heldout: 112 } };
  const r = (score: number, ns: number[]) => ({ ...run("P4a/nominal/reg", 0, score), metrics: { night_scores: ns as unknown as number } });
  mkdirSync(join(dir, "evals"), { recursive: true });
  mkdirSync(join(dir, "gens", "gen-1"), { recursive: true });
  writeFileSync(join(dir, "evals", "g0-dev.json"), JSON.stringify([r(1, [1, 1])]));
  writeFileSync(join(dir, "evals", "g1-g1-a-dev.json"), JSON.stringify([r(0, [0, 0])]));
  writeFileSync(join(dir, "gens", "gen-1", "record.json"), JSON.stringify({ gen: 1, championBefore: "g0-jane-harness-seed",
    candidates: [{ id: "g1-a", label: "ask earlier", compare: {} }, { id: "g1-b", label: "screened", screenedOut: true }] }));
  const text = regressionDossier(dir, [r(1, [1, 0])], g).join("\n");
  assert.match(text, /Champion: 1 of 2 regression cell-nights succeeded; failures in P4a\/nominal\/reg/);
  assert.match(text, /\| 1 \| ask earlier \(g1-a\) \| 2 \| 0 \| 2 \| FAIL \(lost in P4a\/nominal\/reg\) \|/);
  assert.doesNotMatch(text, /screened/);
});

test("D56: the harness domains read the lineage's seed harness only when JH_SEED_HARNESS is set (scripts/lineage.sh)", { skip: examSkip(3) }, async () => {
  const { execFileSync } = await import("node:child_process");
  const { join, dirname } = await import("node:path");
  const { fileURLToPath, pathToFileURL } = await import("node:url");
  const { harnessRoot, REPO } = await import("../pack.ts");
  assert.equal(harnessRoot({}), join(REPO, "jane"));
  assert.equal(harnessRoot({ JH_SEED_HARNESS: "/x/runs/lineage-4/seed-harness" }), "/x/runs/lineage-4/seed-harness");
  const packTs = pathToFileURL(join(dirname(fileURLToPath(import.meta.url)), "..", "pack.ts")).href;
  const roots = (env: Record<string, string>) => {
    const { JH_SEED_HARNESS: _drop, ...base } = process.env;
    const out = execFileSync(process.execPath, ["--input-type=module", "-e",
      `import p from ${JSON.stringify(packTs)}; console.log(JSON.stringify(p().domains.map((d) => [d.name, d.kind, d.root])));`],
    { env: { ...base, JH_EXAM: join(REPO, "pack", "exams", "lineage-3.json"), ...env }, timeout: 60_000, encoding: "utf8" });
    return JSON.parse(out.trim().split("\n").pop()!) as [string, string, string][];
  };
  const plain = roots({});
  const seeded = roots({ JH_SEED_HARNESS: "/tmp/jh-seed-harness" });
  for (const [name, kind, root] of plain) {
    const other = seeded.find((d) => d[0] === name)!;
    if (kind === "student") {
      assert.equal(root, join(REPO, "jane"), name);
      assert.equal(other[2], "/tmp/jh-seed-harness", name);
    } else {
      assert.equal(other[2], root, `${name}: instrument domains never move`);
    }
  }
  assert.ok(plain.some((d) => d[0] === "harness"));
});
