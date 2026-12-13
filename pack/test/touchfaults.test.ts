// D99 (exam `era` >= 2): the wrist reading and its faults (floor/touch.py, floor/touchfaults.py, stage/touchspec.py)
// join the exam digest; lineages 2-8 (no `era`) freeze exactly what they did.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { ERA2_TOUCH_FILES, era2TouchFiles, frozenFiles, REPO, TOUCH_RECORD_FILES } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const touch = ERA2_TOUCH_FILES.map((p) => join(REPO, p));

test("D99 touch faults: no era, no change (lineages 2-8)", { skip: examSkip(3, 4, 5, 6, 7, 8) }, () => {
  for (const n of [2, 3, 4, 5, 6, 7, 8]) {
    const e = exam(n);
    assert.equal(e.era, undefined, `lineage ${n}`);
    assert.deepEqual(era2TouchFiles(e), []);
    assert.ok(!frozenFiles(e, "/lab").some((f) => touch.includes(f)), `lineage ${n}`);
  }
});

test("D99 touch faults: an era-2 exam freezes the reading, its faults and the spec wiring", { skip: examSkip(7, 8) }, () => {
  for (const n of [7, 8]) {
    const before = frozenFiles(exam(n), "/lab");
    const after = frozenFiles({ ...exam(n), era: 2 }, "/lab");
    assert.deepEqual([...after].sort(), [...before, ...touch].sort());
  }
  for (const f of touch) assert.ok(existsSync(f), f);
});

test("lineage 12 force record: touch_record: true adds the physics estimator; absent (lineage 11) changes nothing", { skip: examSkip(11) }, () => {
  const e11 = exam(11);
  assert.equal(e11.touch_record, undefined);
  assert.deepEqual(era2TouchFiles(e11), touch);
  for (const v of [false, "true", 1]) assert.deepEqual(era2TouchFiles({ ...e11, touch_record: v }), touch);
  const rec = TOUCH_RECORD_FILES.map((p) => join(REPO, p));
  assert.deepEqual(era2TouchFiles({ ...e11, touch_record: true }), [...touch, ...rec]);
  assert.deepEqual(era2TouchFiles({ era: 1, touch_record: true }), []);
  const before = frozenFiles(e11, "/lab");
  const after = frozenFiles({ ...e11, touch_record: true }, "/lab");
  assert.deepEqual([...after].sort(), [...before, ...rec].sort());
  for (const f of rec) assert.ok(existsSync(f), f);
});
