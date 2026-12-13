// D59: exam `vla` (lineage 4+) adds the hand skill: the harness domain's vla/config.json, the student domain vla-skill,
// the novelty layer "vla" (one a generation, exempt from the JSON-knob rule), the config lint (vla/key.py), the dossier
// lines, the invalid-round screen and the frozen files; without the key (lineages 2-3, lineage 4 until it is
// registered) nothing changes.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import {
  changeSet, dropNoChange, frozenFiles, HARNESS_FILES, harnessFiles, layerOf, lintCandidate, noveltyDossier, noveltyProblems,
  REPO, VLA_CONFIG, vlaDossierLines, vlaFiles, vlaOn,
} from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const KEY = { encoder: { name: "siglip-b16-distill-v1", sha256: "a".repeat(64) } };
const withKey = (n: number) => ({ ...noKey(n), vla: KEY });
// without a learned-skill key at all (D61's `vlm` is also pre-registered in lineage 4 and adds its own config)
// D78's start_library (lineage 4, Nov 19) adds its own harness file: stripped here like the look skill
const noKey = (n: number) => { const { vla: _v, vlm: _m, start_library: _s, ...e } = exam(n); return e; };
const CHAMP = Object.fromEntries(HARNESS_FILES.map((f) => [f, `${f} line one\n${f} line two\n`]));

test("D59: lineage 4 pre-registers the key (the frozen encoder and the audited archive by sha256)", { skip: examSkip(3, 4) }, () => {
  const k = exam(4).vla;
  assert.equal(k.encoder.sha256, "a44bb8129c4826d311e0c1d0574c3ba913acfc6f1a161f28df736c7e2b1832d6");
  assert.equal(k.archive.manifest_sha256, createHash("sha256").update(readFileSync(join(REPO, "vla", "archive.json"))).digest("hex"));
  assert.deepEqual([k.per_gen, k.chunk, k.decision_p95_ms, k.train.max_usd_per_candidate], [1, { horizon: 16, execute: 5, action_hz: 15 }, 50, 15]);
  assert.equal(vlaOn(exam(4)), true);
  for (const n of [2, 3]) assert.equal(vlaOn(exam(n)), false);
});

test("D59: no key, no change: lineages 2-4 freeze, list and lint exactly what they did", { skip: examSkip(3, 4) }, () => {
  for (const n of [2, 3, 4]) {
    const e = noKey(n);
    assert.equal(vlaOn(e), false);
    assert.deepEqual(vlaFiles(e), []);
    assert.deepEqual(harnessFiles(e), HARNESS_FILES);
    const keyed = vlaFiles(withKey(n));
    assert.ok(!frozenFiles(e, "/lab").some((f) => keyed.includes(f)), `lineage ${n}`);
    assert.ok(!noveltyDossier(e, [], {}).join("\n").includes("hand skill"));
  }
});

test("D59: the key adds the config to the harness artifacts and freezes the skill's files", { skip: examSkip(4) }, () => {
  const e = withKey(4);
  assert.deepEqual(harnessFiles(e), [...HARNESS_FILES, VLA_CONFIG]);
  const before = frozenFiles(noKey(4), "/lab"), after = frozenFiles(e, "/lab");
  assert.deepEqual([...after].sort(), [...before, ...["floor/vla.py", "floor/vlanet.py", "floor/vlaio.py", "vla/key.py", "vla/manifest.py"].map((p) => join(REPO, p))].sort());
});

test("D59: the config exists only with the key, is checked by vla/key.py, and changes alone", () => {
  const good = { [VLA_CONFIG]: JSON.stringify({ scope: "recovery", invoke: { on: ["give_up"], goal: "regrasp" } }) };
  assert.ok(lintCandidate(good)[0].includes("no hand skill"));
  assert.deepEqual(lintCandidate(good, { vla: KEY }), []);
  const bad = { [VLA_CONFIG]: JSON.stringify({ model: { width: 4096 } }) };
  assert.ok(lintCandidate(bad, { vla: KEY })[0].includes("model.width"));
  assert.ok(lintCandidate({ [VLA_CONFIG]: "{not json" }, { vla: KEY })[0].includes("invalid JSON"));
  // a combination (D62): the config together with other harness changes is allowed (layer "combo")
  const mixed = { ...CHAMP, ...good, "settings.json": "changed\n" };
  assert.deepEqual(lintCandidate(mixed, { vla: KEY, champion: CHAMP }).filter((p) => p.includes(VLA_CONFIG)), []);
  assert.equal(layerOf(changeSet(mixed, CHAMP)), "combo");
  // Veil: the config is a Jane file
  assert.ok(lintCandidate({ [VLA_CONFIG]: JSON.stringify({ scope: "recovery", note: "a sim" }) }, { vla: KEY }).length > 0);
});

test("D59 + D51: a VLA candidate is its own layer, exempt from the JSON-knob rule, one a generation", () => {
  const vla = { ...CHAMP, [VLA_CONFIG]: JSON.stringify({ scope: "attempt" }, null, 1) };
  const ch = changeSet(vla, CHAMP);
  assert.equal(layerOf(ch), "vla");
  assert.deepEqual(noveltyProblems(vla, CHAMP, []), []);
  const knob = { ...CHAMP, "settings.json": "a knob\n" };
  assert.ok(noveltyProblems(knob, CHAMP, [])[0].includes("JSON-knob-only"));
  const other = { ...CHAMP, [VLA_CONFIG]: JSON.stringify({ scope: "recovery", max_s: 9, model: { width: 192 } }, null, 1) };
  assert.ok(noveltyProblems(other, CHAMP, [], [ch]).some((p) => p.includes("at most 1 candidate per generation may change vla/config.json")));
  assert.ok(noveltyProblems(other, CHAMP, [], [ch], { perGen: { vla: 0 } }).some((p) => p.includes("at most 0")));
  // a combination that trains a new VLA counts toward the same per-generation limit
  const combo = { ...other, "settings.json": "x\n" };
  assert.ok(noveltyProblems(combo, CHAMP, [], [ch]).some((p) => p.includes("at most 1")));
  assert.deepEqual(noveltyProblems(combo, CHAMP, [], []), []);
  // two day-side candidates drafted: a VLA third is a different layer
  const day = (s: string) => changeSet({ ...CHAMP, "skills/realtime/SKILL.md": s }, CHAMP);
  assert.ok(!noveltyProblems(vla, CHAMP, [], [day("a\n"), day("b\n")]).some((p) => p.includes("already all")));
});

test("D59: the dossier says what the skill can do, its budget and the honest prior, only with the key", { skip: examSkip(4) }, () => {
  const without = noveltyDossier(noKey(4), [], {});
  const withK = noveltyDossier(withKey(4), [], {});
  assert.deepEqual(withK.filter((l) => !vlaDossierLines(KEY).includes(l)), without);
  const text = vlaDossierLines({ ...KEY, train: { max_usd_per_candidate: 15, max_gpu_min: 90 } }).join("\n");
  for (const s of ["[cost]", "90 GPU-min", "19/90", "invalid", "`combo`", "verb"]) assert.ok(text.includes(s), s);
});

test("D59: a round whose training job failed is screened out like a no-change round", () => {
  const run = mkdtempSync(join(tmpdir(), "jh-vla-"));
  for (const id of ["g1-a", "g1-b", "g1-c"]) mkdirSync(join(run, "rounds", id), { recursive: true });
  writeFileSync(join(run, "rounds", "g1-b", "vla-invalid.json"), "{}");
  writeFileSync(join(run, "rounds", "g1-c", "no-change.json"), "{}");
  assert.deepEqual(dropNoChange(run, ["g1-a", "g1-b", "g1-c"]), ["g1-a"]);
});
