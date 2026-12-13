// D68: the multi-scene train-only set (data/multiscene) is offered to Jane's night by exam night.frames_extra and to
// the look skill by vlm.data.multiscene_set; either key freezes the set's checks into the digest (with the night's
// stations/ writer for the first). Without them (lineages 2-4 as committed) the frozen list is exactly as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, multisceneFiles, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const real = (n: number) => readExam(n);
// lineage n's exam without the D68 keys (lineage 4 carries both since Hegemon added them, Nov 19): the "no key" baseline
const exam = (n: number) => {
  const e = real(n);
  if (e.night) delete e.night.frames_extra;
  if (e.vlm?.data) delete e.vlm.data.multiscene_set;
  return e;
};
const BDA = "bda3a832da8dc6ba7900f2a2230b31233911f465fbc250aedc4a024c1941f6b7";
const SHA = "0".repeat(64);
const SET = ["data/__init__.py", "data/multiscene/__init__.py", "data/multiscene/leak.py", "data/multiscene/build.py"]
  .map((p) => join(REPO, p));
const FX = join(REPO, "night/framesextra.py");

test("no key, no change: lineages 2-4 freeze exactly what they did", { skip: examSkip(3, 4) }, () => {
  for (const n of [2, 3, 4]) {
    assert.equal(exam(n).night?.frames_extra, undefined);
    assert.deepEqual(multisceneFiles(exam(n)), []);
    assert.ok(!frozenFiles(exam(n), "/lab").some((p) => p.includes("/data/multiscene/") || p === FX), `lineage ${n}`);
  }
});

test("lineage 4 carries both keys on the set bda3a832 (Hegemon, Nov 19); lineages 2-3 do not", { skip: examSkip(3, 4) }, () => {
  assert.deepEqual(real(4).night.frames_extra, { set: BDA, labels: ["hand"] });
  assert.equal(real(4).vlm.data.multiscene_set, BDA);
  assert.deepEqual([...frozenFiles(real(4), "/lab")].sort(), [...frozenFiles(exam(4), "/lab"), FX, ...SET].sort());
  for (const n of [2, 3]) assert.deepEqual(multisceneFiles(real(n)), []);
});

test("night.frames_extra freezes the stations writer and the set's checks, nothing else", { skip: examSkip(4) }, () => {
  const e = exam(4);
  const k = { ...e, night: { ...e.night, frames_extra: { set: SHA, labels: ["hand"] } } };
  assert.deepEqual([...frozenFiles(k, "/lab")].sort(), [...frozenFiles(e, "/lab"), FX, ...SET].sort());
});

test("vlm.data.multiscene_set freezes the set's checks only", { skip: examSkip(4) }, () => {
  const e = exam(4);
  const k = { ...e, vlm: { ...e.vlm, data: { ...(e.vlm?.data ?? {}), multiscene_set: SHA } } };
  assert.deepEqual([...frozenFiles(k, "/lab")].sort(), [...frozenFiles(e, "/lab"), ...SET].sort());
  const empty = { ...e, vlm: { ...e.vlm, data: { ...(e.vlm?.data ?? {}), multiscene_set: "" } } };
  assert.deepEqual(multisceneFiles(empty), []);
});
