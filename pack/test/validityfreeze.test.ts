// Lineage 12+ (overseer 09:20Z Nov 29): the validity rules join the exam digest with their keys; lineages 1-11 (no key)
// freeze exactly what they did.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, REPO, validityFiles } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const real = (n: number) => readExam(n);
const BC = join(REPO, "stage/blowupcheck.py");
const PW = join(REPO, "tasks/kit/propwatch.py");
const DF = join(REPO, "stage/deepflag.py");
const DC = join(REPO, "stage/deepcontact.py");

test("no key, no change: lineages 9-11 freeze none of the validity files", { skip: examSkip(9, 10, 11) }, () => {
  for (const n of [9, 10, 11]) {
    assert.deepEqual(validityFiles(real(n)), [], `lineage ${n}`);
    const f = frozenFiles(real(n), "/lab");
    assert.ok(![BC, PW, DF, DC].some((p) => f.includes(p)), `lineage ${n}`);
  }
});

test("blowup_check freezes the blow-up check; deep_contact_audit v2 freezes the flag rule and its reader", { skip: examSkip(11) }, () => {
  const e = { ...real(11), blowup_check: "v2", deep_contact_audit: "v2" };
  const f = frozenFiles(e, "/lab");
  for (const p of [BC, PW, DF, DC]) {
    assert.ok(f.includes(p), p);
    assert.ok(existsSync(p), p);
  }
  assert.deepEqual(validityFiles({ blowup_check: "v1" }), [BC, PW]);
  assert.deepEqual(validityFiles({ deep_contact_audit: "v1" }), []);   // v1 is report-only: it decides nothing
  assert.deepEqual(validityFiles({ deep_contact_audit: "v2" }), [DF, DC]);
});
