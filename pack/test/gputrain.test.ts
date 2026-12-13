// D53: exam night.gpu_train (lineage 4+) freezes night/trainset.py into the digest, allows the recipe's gpu_train knobs
// (bounded) and adds one dossier line; without the key (lineages 1-3, and lineage 4 until Hegemon adds it) nothing changes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, gpuTrainDossierLine, gpuTrainFiles, gpuTrainOn, lintCandidate, noveltyDossier, REPO } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const KEY = { max_usd_per_night: 2.5, max_min: 60, max_job_min: 30, box_class: "gpu", min_gpu_gb: 8, max_library_mb: 200 };
// lineage 4 pre-registers the key (D53, the operator's standing instruction): "without" = its night block minus gpu_train
// (and the keys that ride on gpu_train: D67 vlm_refresh, D68 frames_extra, both in lineage 4 since Nov 19)
const noKey = (n: number) => { const e = exam(n); const { gpu_train: _g, vlm_refresh: _r, frames_extra: _f, ...night } = e.night ?? {}; return { ...e, night }; };
const withKey = (n: number) => { const e = noKey(n); return { ...e, night: { ...(e.night ?? {}), gpu_train: KEY } }; };

test("D53: no key, no change: lineages 2-4 freeze exactly what they did; lineage 4 pre-registers the key", { skip: examSkip(3, 4) }, () => {
  assert.deepEqual(exam(4).night.gpu_train, KEY);
  assert.equal(gpuTrainOn(exam(4)), true);
  for (const n of [2, 3, 4]) {
    const e = noKey(n);
    assert.equal(gpuTrainOn(e), false);
    assert.deepEqual(gpuTrainFiles(e), []);
    assert.ok(!frozenFiles(e, "/lab").some((f) => f.startsWith(join(REPO, "night/"))), `lineage ${n}`);
  }
});

test("D53: the key freezes the train-only checks", { skip: examSkip(3, 4) }, () => {
  for (const n of [3, 4]) {
    const before = frozenFiles(noKey(n), "/lab");
    const after = frozenFiles(withKey(n), "/lab");
    assert.deepEqual([...after].sort(), [...before, join(REPO, "night/trainset.py")].sort());
  }
});

test("D53: recipe gpu_train knobs are bounded and exist only with the key", () => {
  const recipe = (g: unknown) => ({ "skills/crystallizer/recipe.json": JSON.stringify({ night_max_min: 120, gpu_train: g }) });
  assert.deepEqual(lintCandidate(recipe({ max_jobs: 3, job_max_min: 20 }), { gpuTrain: true }), []);
  assert.ok(lintCandidate(recipe({ max_jobs: 3, job_max_min: 20 }))[0].includes("no GPU machine"));
  assert.ok(lintCandidate(recipe({ max_jobs: 9 }), { gpuTrain: true })[0].includes("outside"));
  assert.ok(lintCandidate(recipe({ job_max_min: 2 }), { gpuTrain: true })[0].includes("outside"));
  assert.ok(lintCandidate(recipe({ max_usd: 99 }), { gpuTrain: true })[0].includes("want"));
  // a recipe without gpu_train lints as before, key or not
  const plain = { "skills/crystallizer/recipe.json": JSON.stringify({ night_max_min: 120, max_rehearsals: 3 }) };
  assert.deepEqual(lintCandidate(plain), []);
  assert.deepEqual(lintCandidate(plain, { gpuTrain: true }), []);
});

test("D53: the dossier says it only when the key is on", { skip: examSkip(4) }, () => {
  const without = noveltyDossier(noKey(4), [], {});
  const withK = noveltyDossier(withKey(4), [], {});
  assert.ok(!without.join("\n").includes("GPU training is on"));
  assert.deepEqual(withK.filter((l) => !l.includes("GPU training is on")), without);
  assert.ok(gpuTrainDossierLine(KEY as never).includes("60 min and [cost] per night"));
});
