// D67: exam `night.vlm_refresh` (lineage 4+, with `vlm` and `night.gpu_train`) lets a VLM candidate's night refresh its
// adapter: the config's `night` block (vlm/night.py checks it; refused without the key), the frozen file vlm/night.py,
// the dossier line, and the time plan lint; without the key nothing changes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, lintCandidate, noveltyDossier, REPO, VLM_CONFIG, vlmRefreshFiles, vlmRefreshOn } from "../pack.ts";
import { lookRefreshOn, timeBudgetDossier, timePlanProblems } from "../timebudget.ts";

// lineage n's exam without the D67 key (lineage 4 carries it since Hegemon added it, Nov 19): the "no key" baseline
const exam = (n: number) => {
  const e = JSON.parse(readFileSync(join(REPO, "pack", "exams", `lineage-${n}.json`), "utf8"));
  if (e.night) delete e.night.vlm_refresh;
  return e;
};
const real = (n: number) => JSON.parse(readFileSync(join(REPO, "pack", "exams", `lineage-${n}.json`), "utf8"));
const KEY = { base: { name: "qwen3.5-2b", hf: "Qwen/Qwen3.5-2B", revision: "b".repeat(40), sha256: "a".repeat(64) } };
const REFRESH = { max_min: 10, max_usd: 0.5 };
const withRefresh = (n: number) => ({ ...exam(n), night: { ...exam(n).night, vlm_refresh: REFRESH } });

test("D67: no key, no change: lineages 2-4 freeze and lint what they did", () => {
  for (const n of [2, 3, 4]) {
    const e = exam(n);
    assert.equal(vlmRefreshOn(e), false);
    assert.deepEqual(vlmRefreshFiles(e), []);
    assert.ok(!frozenFiles(e, "/lab").includes(join(REPO, "vlm/night.py")), `lineage ${n}`);
    assert.ok(!noveltyDossier(e, [], {}).join("\n").includes("refresh the adapter"));
  }
});

test("D67: the key freezes vlm/night.py and adds the dossier line (with the look skill)", () => {
  const e = withRefresh(4);
  assert.ok(vlmRefreshOn(e));
  assert.deepEqual(vlmRefreshFiles(e), [join(REPO, "vlm/night.py")]);
  assert.deepEqual([...frozenFiles(e, "/lab")].sort(), [...frozenFiles(exam(4), "/lab"), join(REPO, "vlm/night.py")].sort());
  const d = noveltyDossier(e, [], {}).join("\n");
  assert.ok(d.includes("refresh the adapter") && d.includes("at most 10 min of training"));
});

test("D67: lineage 4 carries the key (Hegemon, Nov 19); lineages 2-3 do not", () => {
  assert.ok(vlmRefreshOn(real(4)));
  assert.deepEqual(real(4).night.vlm_refresh, { max_min: 10, max_usd: 0.75 });
  for (const n of [2, 3]) assert.equal(vlmRefreshOn(real(n)), false);
});

test("D67: the config's night block is refused without the key and checked with it", () => {
  const on = { [VLM_CONFIG]: JSON.stringify({ night: { on: true } }) };
  assert.ok(lintCandidate(on, { vlm: KEY })[0].includes("cannot refresh the look model"));
  assert.deepEqual(lintCandidate(on, { vlm: KEY, vlmRefresh: REFRESH }), []);
  assert.ok(lintCandidate({ [VLM_CONFIG]: JSON.stringify({ night: { on: true, epochs: 9 } }) },
    { vlm: KEY, vlmRefresh: REFRESH })[0].includes("epochs"));
  assert.deepEqual(lintCandidate({ [VLM_CONFIG]: "{}" }, { vlm: KEY }), []);   // the v1 config lints as before
});

test("D67: a candidate turning the refresh on budgets it in its night time plan", () => {
  const champ = { "skills/crystallizer/SKILL.md": "# Skill\n", "vlm/config.json": "{}" };
  const NIGHT = ["skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json"];
  assert.equal(lookRefreshOn('{"night": {"on": true}}'), true);
  assert.equal(lookRefreshOn('{"night": {"on": false}}'), false);
  assert.equal(lookRefreshOn("{"), false);
  const on = { ...champ, "vlm/config.json": '{"night": {"on": true}}' };
  assert.match(timePlanProblems(on, champ, NIGHT)[0], /Night time plan/);
  const plan = "# Skill\n\n## Night time plan\n- mining: 15 min\n- full rehearsal from 30 min\n";
  assert.match(timePlanProblems({ ...on, "skills/crystallizer/SKILL.md": plan }, champ, NIGHT)[0], /refresh-look/);
  const plan2 = plan + "- refresh-look in the background at 5 min (about 15 min)\n";
  assert.deepEqual(timePlanProblems({ ...on, "skills/crystallizer/SKILL.md": plan2 }, champ, NIGHT), []);
  assert.deepEqual(timePlanProblems({ ...champ, "vlm/config.json": '{"settle": {}}' }, champ, NIGHT), []);
});

test("D67: the time budget dossier names the refresh only when asked", () => {
  assert.deepEqual(timeBudgetDossier("/nonexistent", 120, 10), []);   // no recorded night: no section at all
});
