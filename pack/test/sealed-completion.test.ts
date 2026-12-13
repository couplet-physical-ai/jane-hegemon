// R2-AS4-S2: the static-only exam's freeze manifest (the sealed-completion switch) is frozen in the exam digest;
// every other exam freezes exactly what it did.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const real = (n: number) => readExam(n);
const MANIFEST = join(REPO, "pack", "freeze-manifest.lineage-14.json");

test("the static-only exam freezes its freeze manifest (switch ON)", { skip: examSkip(13) }, () => {
  const e = { ...real(13), dynamics_dropped: "R2-FA3-7-A2 fallback B" };
  delete (e as { dynamics?: unknown }).dynamics;
  assert.ok(frozenFiles(e, "/lab").includes(MANIFEST));
  const m = JSON.parse(readFileSync(MANIFEST, "utf8"));
  assert.deepEqual([m.lineage, m.sealed_completion, m.rule], [14, "on", "R2-AS4-S2"]);
});

test("lineages 10-13 freeze no freeze manifest", { skip: examSkip(10, 11, 12, 13) }, () => {
  for (const n of [10, 11, 12, 13]) assert.ok(!frozenFiles(real(n), "/lab").some((p) => p.includes("freeze-manifest")), `lineage ${n}`);
});
