// The night time budget (overseer, Nov 18): measured night phases in the dossier, and the time-plan lint.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { nightTimes, timeBudgetDossier, timePlanProblems } from "../timebudget.ts";

function night(run: string, name: string, events: object[], extra: object = {}) {
  mkdirSync(join(run, "rounds", name, "night"), { recursive: true });
  writeFileSync(join(run, "rounds", name, "night", "night.json"), JSON.stringify({ events, wall_s: 7200, ...extra }));
}

test("night times: first rehearsal, full-set first pass, re-runs and cuts per generation", () => {
  const run = mkdtempSync(join(tmpdir(), "jh-tb-"));
  night(run, "g0-seed", [
    { t: 600, what: "rehearsal-started", id: "a", orders: 84 },
    { t: 3300, what: "rehearsal-repeats-started", id: "a" },
    { t: 4380, what: "rehearsal-finished", id: "a" }], { shipped: true, ship_reason: "ok" });
  night(run, "g1-x", [
    { t: 3000, what: "rehearsal-started", id: "b", orders: 10 },
    { t: 3100, what: "rehearsal-started", id: "c", orders: 84 },
    { t: 7200, what: "rehearsal-cutoff", id: "c", orders: 84, cells_done: 40 }], { shipped: false, ship_reason: "no completed rehearsal" });
  mkdirSync(join(run, "rounds", "_void-x"), { recursive: true });
  const ns = nightTimes(run);
  assert.equal(ns.length, 2);
  assert.deepEqual(ns[0].fullFirstPassS, [2700]);
  assert.deepEqual(ns[0].fullRepeatsS, [1080]);
  assert.equal(ns[1].firstRehearsalS, 3000);
  assert.deepEqual(ns[1].fullCut, [{ done: 40, orders: 84 }]);
  const text = timeBudgetDossier(run).join("\n");
  assert.match(text, /Gen 0: 1 night\(s\).*first pass took 45 min.*1 of 1 night\(s\) shipped/);
  assert.match(text, /Gen 1: .*cut at the cap \(40\/84 orders done\).*ran out of time/);
  assert.match(text, /## Night time plan/);
  assert.doesNotMatch(text, /\bT\d{3,4}\b|held-out|guard/);
  mkdirSync(join(run, "dossier-notes"));
  writeFileSync(join(run, "dossier-notes", "time-budget.md"), "From gen 2 the lab runs 48 rehearsal lanes.");
  assert.match(timeBudgetDossier(run).join("\n"), /48 rehearsal lanes/);
  assert.deepEqual(timeBudgetDossier(mkdtempSync(join(tmpdir(), "jh-tb0-"))), []);
});

test("time-plan lint: only night-layer candidates, a section with minutes", () => {
  const NIGHT = ["skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json"];
  const champ = { "skills/crystallizer/SKILL.md": "# Skill\n\n## Rules\nx\n", "skills/crystallizer/recipe.json": "{}", "settings.json": "{}" };
  assert.deepEqual(timePlanProblems({ ...champ, "settings.json": '{"a":1}' }, champ, NIGHT), []);   // day layer only
  assert.equal(timePlanProblems({ ...champ, "skills/crystallizer/recipe.json": '{"max_cells":42}' }, champ, NIGHT).length, 1);
  const vague = "# Skill\n\n## Night time plan\nbe quick\n\n## Rules\nx\n";
  assert.match(timePlanProblems({ ...champ, "skills/crystallizer/SKILL.md": vague }, champ, NIGHT)[0], /minutes per phase/);
  const ok = "# Skill\n\n## Night time plan\n- mining and coding: 15 min\n- head-only training: 10 min\n- full rehearsal from 30 min\n\n## Rules\nx\n";
  assert.deepEqual(timePlanProblems({ ...champ, "skills/crystallizer/SKILL.md": ok }, champ, NIGHT), []);
});
