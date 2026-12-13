// D61: exam `vlm` (lineage 4+) adds the look skill: the harness domain's vlm/config.json, the student domain vlm-skill,
// the novelty layer "vlm" (one a generation, exempt from the JSON-knob rule), the config lint (vlm/key.py), the dossier
// lines, the invalid-round screen and the frozen files; without the key nothing changes.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
  changeSet, dropNoChange, frozenFiles, HARNESS_FILES, harnessFiles, layerOf, lintCandidate, noveltyDossier, noveltyProblems,
  REPO, VLM_CONFIG, vlmDossierLines, vlmFiles, vlmOn,
} from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

// lineage n's exam without D67's night.vlm_refresh (lineage 4 carries it since Nov 19; its dossier line rides on the
// look skill, tested in vlmrefresh.test.ts)
const exam = (n: number) => { const e = readExam(n); if (e.night) delete e.night.vlm_refresh; return e; };
const KEY = { base: { name: "qwen3.5-2b", hf: "Qwen/Qwen3.5-2B", revision: "b".repeat(40), sha256: "a".repeat(64) } };
const withKey = (n: number) => { const { start_library: _s, ...e } = exam(n); return { ...e, vlm: KEY }; };
// D78's start_library (lineage 4, Nov 19) adds its own harness file: stripped here
const noKey = (n: number) => { const { vlm: _v, start_library: _s, ...e } = exam(n); return e; };
const CHAMP = Object.fromEntries(HARNESS_FILES.map((f) => [f, `${f} line one\n${f} line two\n`]));
const VLM_FILES = ["floor/vlm.py", "floor/vlmnet.py", "floor/lookserve.py", "vlm/key.py", "vlm/manifest.py"].map((p) => join(REPO, p));

test("D61: no key, no change: lineages 2-4 freeze, list and lint exactly what they did", { skip: examSkip(3, 4) }, () => {
  for (const n of [2, 3, 4]) {
    const e = noKey(n);
    assert.equal(vlmOn(e), false);
    assert.deepEqual(vlmFiles(e), []);
    assert.ok(!harnessFiles(e).includes(VLM_CONFIG));
    assert.ok(!frozenFiles(e, "/lab").some((f) => VLM_FILES.includes(f)), `lineage ${n}`);
    assert.ok(!noveltyDossier(e, [], {}).join("\n").includes("look skill"));
  }
  for (const n of [2, 3]) assert.equal(vlmOn(exam(n)), false);
});

test("D61: lineage 4 pre-registers the key (Qwen3.5-2B pinned; g5 on-demand; one question inline per ask)", { skip: examSkip(4) }, () => {
  const k = exam(4).vlm;
  assert.ok(k && vlmOn(exam(4)));
  assert.equal(k.base.hf, "Qwen/Qwen3.5-2B");
  assert.match(k.base.sha256, /^[0-9a-f]{64}$/);
  assert.match(k.base.revision, /^[0-9a-f]{40}$/);
  assert.deepEqual(k.train, { backend: "sagemaker-job", instance: "ml.g5.xlarge", spot: false, max_usd_per_candidate: 6,
    max_minutes: 90, region: "us-east-1" });
  assert.equal(k.serve.decision_p95_ms, 50);
  assert.deepEqual(vlmFiles(exam(4)), VLM_FILES);
  assert.deepEqual(lintCandidate({ [VLM_CONFIG]: "{}" }, { vlm: k }), []);
});

test("D61: the key adds the config to the harness artifacts and freezes the skill's files", { skip: examSkip(4) }, () => {
  const e = withKey(4);
  assert.deepEqual(harnessFiles(e), [...harnessFiles(noKey(4)), VLM_CONFIG]);
  const before = frozenFiles(noKey(4), "/lab"), after = frozenFiles(e, "/lab");
  assert.deepEqual([...after].sort(), [...before, ...VLM_FILES].sort());
});

test("D61: the config exists only with the key and is checked by vlm/key.py", () => {
  const good = { [VLM_CONFIG]: JSON.stringify({ settle: { kinds: ["monitor"], min_p: 0.9 } }) };
  assert.ok(lintCandidate(good)[0].includes("no look skill"));
  assert.deepEqual(lintCandidate(good, { vlm: KEY }), []);
  assert.ok(lintCandidate({ [VLM_CONFIG]: JSON.stringify({ model: { lora_r: 4096 } }) }, { vlm: KEY })[0].includes("lora_r"));
  assert.ok(lintCandidate({ [VLM_CONFIG]: "{not json" }, { vlm: KEY })[0].includes("invalid JSON"));
  // Veil: the config is a Jane file
  assert.ok(lintCandidate({ [VLM_CONFIG]: JSON.stringify({ settle: {}, note: "a sim" }) }, { vlm: KEY }).length > 0);
  // a combination (D62): with other harness changes it is allowed, layer "combo"
  const mixed = { ...CHAMP, ...good, "settings.json": "changed\n" };
  assert.equal(layerOf(changeSet(mixed, CHAMP)), "combo");
});

test("D61 + D51: a VLM candidate is its own layer, exempt from the JSON-knob rule, one a generation", () => {
  const vlm = { ...CHAMP, [VLM_CONFIG]: JSON.stringify({ settle: { min_p: 0.9 } }, null, 1) };
  const ch = changeSet(vlm, CHAMP);
  assert.equal(layerOf(ch), "vlm");
  assert.deepEqual(noveltyProblems(vlm, CHAMP, []), []);
  const other = { ...CHAMP, [VLM_CONFIG]: JSON.stringify({ settle: { min_p: 0.95 }, model: { lora_r: 32 } }, null, 1) };
  assert.ok(noveltyProblems(other, CHAMP, [], [ch]).some((p) => p.includes("at most 1 candidate per generation may change vlm/config.json")));
  assert.ok(noveltyProblems(other, CHAMP, [], [ch], { perGen: { vlm: 0 } }).some((p) => p.includes("at most 0")));
  // a VLA candidate in the same draft does not count against the VLM's limit
  const vla = changeSet({ ...CHAMP, "vla/config.json": "{}\n" }, CHAMP);
  assert.deepEqual(noveltyProblems(other, CHAMP, [], [vla]).filter((p) => p.includes("per generation")), []);
});

test("D61: the dossier says what the skill answers, its budget and the honest prior, only with the key", { skip: examSkip(4) }, () => {
  const without = noveltyDossier(noKey(4), [], {});
  const withK = noveltyDossier(withKey(4), [], {});
  assert.deepEqual(withK.filter((l) => !vlmDossierLines(KEY).includes(l)), without);
  const text = vlmDossierLines({ ...KEY, train: { max_usd_per_candidate: 6, max_minutes: 60 } }).join("\n");
  for (const s of ["$6", "60 min", "invalid", "`combo`", "Qwen/Qwen3.5-2B", "untuned base", "sup.look"]) assert.ok(text.includes(s), s);
});

test("D61: a round whose training job failed is screened out like a no-change round", () => {
  const run = mkdtempSync(join(tmpdir(), "jh-vlm-"));
  for (const id of ["g1-a", "g1-b"]) mkdirSync(join(run, "rounds", id), { recursive: true });
  writeFileSync(join(run, "rounds", "g1-b", "vlm-invalid.json"), "{}");
  assert.deepEqual(dropNoChange(run, ["g1-a", "g1-b"]), ["g1-a"]);
});
