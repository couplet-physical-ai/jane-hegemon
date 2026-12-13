// L13 build item B12: the dynamics cells' measurement joins the exam digest with the exam's `dynamics` block; an exam
// without it (lineages 1-12) freezes exactly what it did.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { DYN_PACKAGE_FILES, dynamicsFiles, frozenFiles, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const real = (n: number) => readExam(n);

test("no dynamics block, no change: lineages 10-12 freeze no dynamics file", { skip: examSkip(10, 11, 12) }, () => {
  for (const n of [10, 11, 12]) {
    assert.deepEqual(dynamicsFiles(real(n), "/lab"), [], `lineage ${n}`);
    assert.ok(!frozenFiles(real(n), "/lab").some((p) => p.includes("tasks/kit/dyn") || p.includes("dyn_reflex")), `lineage ${n}`);
  }
  assert.deepEqual(dynamicsFiles({ dynamics: { tasks: {} } }, "/lab"), []);
});

test("a dynamics block freezes the kit's dynamics code, every file of the package and the lab hook", { skip: examSkip(12) }, () => {
  const e = { ...real(12), dynamics: { tasks: { T1350: { category: "roll-stop", task_type: "trap" } } } };
  const f = frozenFiles(e, "/lab9ddb6bf");
  for (const p of ["tasks/kit/dyn/judge.py", "tasks/kit/dyn/runner.py", "tasks/kit/dyn/spec.py", "tasks/kit/dynbatch.py",
    "tasks/T1350/task.json", "tasks/T1350/ref/jldyn_rs.abi3.so", "tasks/T1350/ref/frdyn.json"]) {
    assert.ok(f.includes(join(REPO, p)), p);
    assert.ok(existsSync(join(REPO, p)), p);
  }
  assert.ok(f.includes("/lab9ddb6bf/robots/lab_autonomy/dyn_reflex.py"));
  for (const p of DYN_PACKAGE_FILES) assert.ok(existsSync(join(REPO, "tasks/T1350", p)), p);
});

test("the package file list is the python digest's (tasks/kit/dyn/spec.py PACKAGE_FILES)", () => {
  const py = readFileSync(join(REPO, "tasks/kit/dyn/spec.py"), "utf8");
  const m = /PACKAGE_FILES = \(([^)]*)\)/s.exec(py);
  assert.ok(m);
  const list = [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]);
  assert.deepEqual(list, DYN_PACKAGE_FILES);
});
