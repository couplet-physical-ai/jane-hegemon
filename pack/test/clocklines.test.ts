// jh-l12-nightclock: exam night.clock_lines (lineage 12+, overseer ruling 12:45Z Nov 29) freezes night/clock.py (the
// clock in Jane's `rehearse` lines and the README's end paragraph) into the digest; without the key (lineages 2-11 as
// committed) the frozen list is exactly as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { clockLinesFiles, frozenFiles, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const withKey = (n: number) => {
  const e = exam(n);
  return { ...e, night: { ...(e.night ?? {}), clock_lines: true } };
};
const FILE = join(REPO, "night/clock.py");

test("no key, no change: lineages 2-11 freeze exactly what they did", { skip: examSkip(3, 4, 5, 6, 7, 8, 9, 10, 11) }, () => {
  for (const n of [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]) {
    assert.equal(exam(n).night?.clock_lines, undefined, `lineage ${n}`);
    assert.deepEqual(clockLinesFiles(exam(n)), []);
    assert.ok(!frozenFiles(exam(n), "/lab").includes(FILE), `lineage ${n}`);
  }
});

test("the key freezes night/clock.py, nothing else", { skip: examSkip(10, 11) }, () => {
  for (const n of [10, 11]) {
    assert.deepEqual([...frozenFiles(withKey(n), "/lab")].sort(), [...frozenFiles(exam(n), "/lab"), FILE].sort());
  }
});
