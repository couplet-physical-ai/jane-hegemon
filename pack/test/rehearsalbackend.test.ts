// mj-sense: exam night.rehearsal_backend (lineage 4+) freezes stage/rehearsalroute.py into the digest; without the key
// (lineages 1-4 as committed) the frozen list is exactly as before. Option (iii) (no `routing`) drops the MuJoCo files.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, rehearsalBackendFiles, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const withKey = (n: number) => { const e = exam(n); return { ...e, night: { ...(e.night ?? {}), rehearsal_backend: "isaac" } }; };
const RR = join(REPO, "stage/rehearsalroute.py");

test("no key, no change: lineages 2-4 freeze exactly what they did", { skip: examSkip(3, 4) }, () => {
  for (const n of [2, 3, 4]) {
    assert.equal(exam(n).night?.rehearsal_backend, undefined);
    assert.deepEqual(rehearsalBackendFiles(exam(n)), []);
    assert.ok(!frozenFiles(exam(n), "/lab").includes(RR), `lineage ${n}`);
  }
});

test("the key freezes the rehearsal router, nothing else", { skip: examSkip(3, 4) }, () => {
  for (const n of [3, 4]) {
    assert.deepEqual([...frozenFiles(withKey(n), "/lab")].sort(), [...frozenFiles(exam(n), "/lab"), RR].sort());
  }
});

test("option (iii): an exam without routing freezes no MuJoCo file", { skip: examSkip(4) }, () => {
  const { routing: _r, ...e } = exam(4);
  const f = frozenFiles(e, "/lab");
  assert.ok(!f.some((p) => p.includes("/sim/mujoco/") || p.endsWith("stage/routing.py")));
  assert.deepEqual(f, frozenFiles(exam(4), "/lab").filter((p) => !p.includes("/sim/") && !p.endsWith("stage/routing.py")));
});
