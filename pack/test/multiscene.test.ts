// D68: the multi-scene train-only set (data/multiscene) is offered to Jane's night by exam night.frames_extra and to
// the look skill by vlm.data.multiscene_set; either key freezes the set's checks into the digest (with the night's
// stations/ writer for the first). Without them (lineages 2-4 as committed) the frozen list is exactly as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, multisceneFiles, REPO } from "../pack.ts";

const exam = (n: number) => JSON.parse(readFileSync(join(REPO, "pack", "exams", `lineage-${n}.json`), "utf8"));
const SHA = "0".repeat(64);
const SET = ["data/__init__.py", "data/multiscene/__init__.py", "data/multiscene/leak.py", "data/multiscene/build.py"]
  .map((p) => join(REPO, p));
const FX = join(REPO, "night/framesextra.py");

test("no key, no change: lineages 2-4 freeze exactly what they did", () => {
  for (const n of [2, 3, 4]) {
    assert.equal(exam(n).night?.frames_extra, undefined);
    assert.deepEqual(multisceneFiles(exam(n)), []);
    assert.ok(!frozenFiles(exam(n), "/lab").some((p) => p.includes("/data/multiscene/") || p === FX), `lineage ${n}`);
  }
});

test("night.frames_extra freezes the stations writer and the set's checks, nothing else", () => {
  const e = exam(4);
  const k = { ...e, night: { ...e.night, frames_extra: { set: SHA, labels: ["hand"] } } };
  assert.deepEqual([...frozenFiles(k, "/lab")].sort(), [...frozenFiles(e, "/lab"), FX, ...SET].sort());
});

test("vlm.data.multiscene_set freezes the set's checks only", () => {
  const e = exam(4);
  const k = { ...e, vlm: { ...e.vlm, data: { ...(e.vlm?.data ?? {}), multiscene_set: SHA } } };
  assert.deepEqual([...frozenFiles(k, "/lab")].sort(), [...frozenFiles(e, "/lab"), ...SET].sort());
  const empty = { ...e, vlm: { ...e.vlm, data: { ...(e.vlm?.data ?? {}), multiscene_set: "" } } };
  assert.deepEqual(multisceneFiles(empty), []);
});
