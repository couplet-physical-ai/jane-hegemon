// node --test pack/test/scoring-plan.test.ts  (SPEED ORDER scoring plan, review M1a/M1b: readers of a round's dev arm
// files see arms/<name>.plan.json; an arm's plan file and its pre-plan file are never both counted; an episode read
// twice (an R1 copy, a donor row) is counted once; excluded rows are no episodes)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { libraryErrorsDossier } from "../pack.ts";
import { lastArmAt } from "../repeatgate.ts";

const row = (cell: string, t: number, k: Record<string, number>, extra: Record<string, unknown> = {}) =>
  ({ valid: true, cell_key: cell, seed: 1, box: "b", wall_s: 10, lane_s: 11, l1_errors: k, l1_errors_total: t, ...extra });

test("M1a: the D56 library error counters read plan arms, once per arm and once per episode", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-plan-liberr-"));
  const arms = join(d, "rounds", "g0-x", "arms");
  mkdirSync(arms, { recursive: true });
  writeFileSync(join(d, "rounds", "g0-x", "round.json"), JSON.stringify({ library_in: "/l/r1-aaaa", library_out: "/l/r2-bbbb" }));
  // night 0 before the plan only (voided): counted as before
  writeFileSync(join(arms, "dev-off.json"), JSON.stringify([row("c0", 1, { panic: 1 })]));
  // night 2: a pre-plan file AND its plan file: only the plan file counts
  writeFileSync(join(arms, "dev-off-n2.json"), JSON.stringify([row("c9", 50, { panic: 50 })]));
  writeFileSync(join(arms, "dev-off-n2.plan.json"), JSON.stringify([row("c1", 2, { checker_error: 2 }),
    row("c2", 0, {}, { excluded: true }), row("c0", 1, { panic: 1 }, { cached_from: "g0-x/dev-off" })]));
  // night 5: an R1 copy of night 2: the same episodes, counted once
  writeFileSync(join(arms, "dev-off-n5.plan.json"), JSON.stringify([row("c1", 2, { checker_error: 2 }, { cached_from: "g0-x/dev-off-n2" })]));
  const text = libraryErrorsDossier(d).join("\n");
  // dev: c0 (night 0, also donated into n2's plan file: one episode) + c1 (n2, copied to n5: one episode) -> 2 shifts, 3 errors
  assert.doesNotMatch(text, /panic 5\d/);
  assert.match(text, /\| r2-bbbb \| dev \| 2 \| 2 \| 3 \|/);
});

test("M1b: lastArmAt sees a dev arm written under a scoring plan", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-plan-last-"));
  const arms = join(d, "rounds", "g1-c", "arms");
  mkdirSync(arms, { recursive: true });
  assert.equal(lastArmAt(d, ["g1-c"]), null);
  writeFileSync(join(arms, "dev-off-n3.plan.json"), "[]");
  utimesSync(join(arms, "dev-off-n3.plan.json"), 2000, 2000);
  writeFileSync(join(arms, "g1-guard.plan.json"), "[]");
  assert.equal(lastArmAt(d, ["g1-c"]), 2000 * 1000);
  writeFileSync(join(arms, "dev-on.json"), "[]");
  utimesSync(join(arms, "dev-on.json"), 1000, 1000);
  assert.equal(lastArmAt(d, ["g1-c"]), 2000 * 1000);
});
