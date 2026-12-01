// node --test pack/test/tid.test.ts  (4-digit task ids for the L13 suite, T1000-T1999; research/L13/tasks/ids.md)
import assert from "node:assert/strict";
import { test } from "node:test";
import { categoryOf } from "../components.ts";
import { familyOf } from "../families.ts";
import { devRepsOf, isFtScenario } from "../pack.ts";
import { isTid, tidOf, TID_RE } from "../tid.ts";

test("tid.ts: T + 3 or 4 digits; every 3-digit result as before", () => {
  assert.equal(tidOf("T1301/v:x/reg"), "T1301");
  assert.equal(tidOf("T994/nominal/reg"), "T994");
  assert.equal(tidOf("T12345/nominal/reg"), undefined);
  assert.equal(tidOf("P4a/nominal/reg"), undefined);
  assert.ok(isTid("T1301") && isTid("T994") && !isTid("T12") && !isTid("T12345"));
  for (let n = 0; n < 1000; n++) {
    const s = `T${String(n).padStart(3, "0")}`;
    assert.equal(TID_RE.test(s), /^T\d{3}$/.test(s));
    assert.equal(tidOf(`${s}/a/b`), /^(T\d{3})\//.exec(`${s}/a/b`)?.[1]);
  }
});

test("pack.ts: isFtScenario and devRepsOf take a 4-digit first-time task", () => {
  assert.ok(isFtScenario("T1301/v:x/reg") && isFtScenario("T994/nominal/reg"));
  assert.ok(!isFtScenario("T12345/nominal/reg") && !isFtScenario("P4a/nominal/reg"));
  const exam = { reps: 3, first_time: { tasks: {}, reps: 2 }, graduated: { tasks: { T994: {} } } } as never;
  assert.equal(devRepsOf(exam, "T1301/v:x/reg"), 2);   // first-time dev
  assert.equal(devRepsOf(exam, "T874/v:x/reg"), 2);
  assert.equal(devRepsOf(exam, "T994/v:x/reg"), 3);    // graduated: the uniform reps
});

test("families.ts familyOf: a 4-digit task gets its spec's family (it got the base task's before)", () => {
  const spec = (family: number) => ({ family, conditions: ["nominal"], profiles: ["reg", "hard"] });
  const exam = { era: 2, families: [0, 1, 9], task: "P4a", conditions: ["nominal"], profiles: ["reg"],
    graduated: { tasks: { T994: spec(9) } }, first_time: { tasks: { T1301: spec(9) } } } as never;
  assert.equal(familyOf("T1301/nominal/reg", exam), 9);
  assert.equal(familyOf("T994/nominal/reg", exam), 9);
  assert.equal(familyOf("P4a/nominal/reg", exam), 0);
});

test("components.ts categoryOf: a 4-digit task id is 'other tasks' as a 3-digit one", () => {
  assert.equal(categoryOf("T1301/nominal/reg"), "other tasks");
  assert.equal(categoryOf("T994/nominal/reg"), "other tasks");
});
