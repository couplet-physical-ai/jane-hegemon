/**
 * The Jane pack for the hegemon core (couplet-physical-ai/hegemon core/pack.ts).
 *
 *   node ~/src/hegemon/core/cli.ts run --pack ~/src/jane-hegemon/pack --domain harness \
 *        --out /data/jane-hegemon/runs/lineage-1 --generations 8 --candidates 3 --effort xhigh --max-usd N
 *
 * A candidate is a Jane harness variant (the realtime and crystallizer skills, settings.json, recipe.json).
 * Its score is earned after its own night: `stage/round.py` runs the whole Jane round (day shifts on train,
 * crystallizer night, dev L2 on + L2 off, guard on demand) on the GPU fleet and returns per-cell rows.
 * The core evaluates arm by arm; parallelism lives in `screen`, which starts every candidate's round at
 * once, so the per-arm `evaluate` calls afterwards read finished rounds.
 *
 * JH_FAKE=1 swaps the fleet, the night and the vault for deterministic stand-ins (offline smoke, $0).
 */

import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { appendFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { appendFile, mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { assertDomainFiles, examDigest, examLeaks } from "../../hegemon/core/fairness.ts";
import type { CandidateRef, Domain, DossierContext, DraftedCandidate, EvaluateRequest, Files, GateContext, Pack, PromotionRule, RunScore } from "../../hegemon/core/pack.ts";
import { timeBudgetDossier, timePlanProblems } from "./timebudget.ts";
import { tidOf } from "./tid.ts";
import { type DynamicsKey, dynOn, dynParts, dynReps, dynRuns, dynScenarios, isDynScenario, isDynToken, partVoid, plannedByPart, staticNodeOf, staticView,
  topLineGate, topLineGuard, topLineReport, topLineTagged, type TopLineTols, topLineTols, validatePairedManifest } from "./toplines.ts";
import { F_MISSES_MAX, F_NEED_MESSAGE, fTarget, firstTimeDossier } from "./fsteer.ts";
import { type Era2Exam, era2Dossier } from "./families.ts";
import { championOf, championRepeatSwitch, devStarted, pairingDossier, pairingLines, pairingReport, repeatTag, writePairing } from "./pairing.ts";
import { compare, selectionGate } from "../../hegemon/core/stats.ts";
import { genVoided, roundVoided, shownLabel, VOID_TXT, WITHHELD_LABEL } from "./withhold.ts";
import { coreVoidHook, gateRows, lastArmAt, materializeVoidCarries, readVoid, repeatRows, rerunTag, type Settled, settleRepeat, voidCarriedInto, voidPath, type VoidRecord } from "./repeatgate.ts";
import { candidateId } from "../../hegemon/core/drafter.ts";
import { armNights, type NightGate, nightGateDecision, nightGateFor, nightGateFromGenProblems, nightIdsOf, repeatPositions } from "./nightgate.ts";
import { type InvalidGate, invalidGateFor, type InvalidTasks, invalidTaskLines } from "./invalidgate.ts";
import { areaOf, type Classification, classify, combinationNeed, componentsDossier, type ContainedBases, declaredCombination, diagnosisDossier, type Ledger, ledgerFor, ledgerJson, stackBase, stackBaseLines } from "./components.ts";
import { applyInsert, type FrozenCandidate, parseInsert, readFrozenCandidate, REQCAND_ERR, REQCAND_LABEL, requiredCandidateDir, requiredCandidateDossier,
  requiredCandidateFiles, requiredCandidateOf, requiredCandidateRationale, type RequiredCandidateKey } from "./reqcand.ts";

const PACK_DIR = dirname(fileURLToPath(import.meta.url));
export const REPO = resolve(PACK_DIR, "..");
const JANE = join(REPO, "jane");
const PY = process.env.JH_PYTHON ?? "python3";

export const HARNESS_FILES = [
  "skills/realtime/SKILL.md",
  "skills/crystallizer/SKILL.md",
  "settings.json",
  "skills/crystallizer/recipe.json",
];

// ---------------------------------------------------------------- exam

interface ExamFile {
  task: string;
  conditions: string[];
  profiles: string[];
  guard_profiles: string[];
  reps: number;
  seeds: { train?: number[]; train_base?: number; train_reps?: number; dev_base: number; guard_base: number };
  seed_scheme?: { kind: string; stride?: number };
  nights?: number;
  lab_commit: string;
  /** lineage 10+ (D109 rule 2): every lane boots its server paused (stage/round.py exam_job_keys -> lane.sh LAB_BOOT);
   * with it the champion repeat also covers the guard (D109 rule 6, measurement only). Absent: lineages 1-9 exactly. */
  lane_boot?: "paused";
  // lineage 3+ (D30-D32); absent in lineages 1-2, which keeps their behaviour, lint, objective and digest unchanged
  blowup?: "invalid";
  veil?: { reflex_key?: string; camera_model?: string; lab_dressing?: string; lab_lighting?: string };
  escalation_triggers?: string[];
  heldout_tokens_file: string;
  /** "relative" (lineage 3+): frozen files digest by repo-/lab-relative path, so the digest is checkout-independent. */
  digest_paths?: "relative";
  /** lineage 3+ (D33): per-cell sim-backend routing, stage/routing.py; absent = every cell on Isaac. */
  routing?: { stack: string; mujoco: string; scene_sha256: string };
  /** lineage 3+ (D40): dev L2-off reps per scenario (stage/round.py dev_reps_of); absent = `reps` for every scenario. */
  dev_reps?: { default: number; regression?: { reps: number; scenarios: string[] } };
  /** lineage 3+ (D40): "scenario-mean" = every dev scenario weighs the same whatever its reps (core rule.weighting). */
  objective?: "scenario-mean";
  /** lineage 3+ (D40): the regression gate on dev_reps.regression.scenarios (a secondary gate, `regressionGateFor`). */
  regression_gate?: { max_lost_per_28: number };
  /** lineage 3+ (D40): scripts/freeze.sh runs stage/seedcheck.py and the Vault's overlap check. */
  seed_check?: boolean;
  dev_on_reps?: number[];
  /** lineage 3+ (D44): first-time tasks (stage/firsttime.py has the schema); scored only once frozen (dev + reps set). */
  first_time?: FirstTimeBlock;
  /** lineage 4+ (D44): the previous lineage's first-time tasks, now known (train / dev / guard, their own offsets). */
  graduated?: { tasks: Record<string, FirstTimeTask>; offsets?: Record<string, [number, number]> };
  /** lineage 3+ (D34, D42, D43, D46): the night rule; `gpu_train` (lineage 4+, D53): GPU training jobs from the night. */
  night?: { gpu_train?: GpuTrainKey; vlm_refresh?: VlmRefreshKey; [k: string]: unknown };
  /** lineage 4+ (D59): the hand skill (a small VLA trained per candidate); vla/key.py check_key has the schema. */
  vla?: VlaKey;
  /** lineage 4+ (D61): the look skill (a small VLM fine-tuned per candidate); vlm/key.py check_key has the schema. */
  vlm?: VlmKey;
  /** lineage 4+ (D78): start libraries a candidate may choose (start-library.json); stage/startlib.py has the schema. */
  start_library?: StartLibraryKey;
  /** lineage 10+ (D105 item 2, pre-registered): the champion is scored again in every generation from `from_gen` (default
   * 1) on the candidates' dev cells, interleaved with their dev arms; `gate: true` makes selection also require the
   * candidate to pass the statistic against that same-generation score. Absent: lineages 1-9 exactly as before.
   * `lanes: "first"` (lineage 10+): the repeat's dev arms go first among scored arms for lanes and L2-on slots
   * (stage/lanes.py `lanes_first`; a night's rehearsal stays ahead). Absent: the repeat competes as an ordinary arm. */
  champion_repeat?: { gate?: boolean; from_gen?: number; guard?: boolean; lanes?: "first" };
  /** lineage 13+ (Amendment 8, scoring.md section 7; pack/toplines.ts has the schema): the DYNAMICS known tasks. With at
   * least one task the rule's parts are static_known / static_first_time / dyn_known (1/4, 1/4, 1/2). Absent: exactly as
   * before (known / first_time). */
  dynamics?: DynamicsKey;
}

/** D78: exam `start_library` (stage/startlib.py check_key has the schema). library_sha "" = not yet built. */
export interface StartLibraryKey {
  choices: Record<string, { jane_lib: string; library: string; library_sha: string }>;
  required?: { choice: string; gen: number };
}

/** D67: exam `night.vlm_refresh` (vlm/night.py check_key): the night may refresh a VLM candidate's adapter. */
export interface VlmRefreshKey { max_min?: number; max_usd?: number }

/** D61: exam `vlm` (vlm/key.py check_key has the schema, defaults and bounds). */
export interface VlmKey {
  train?: { backend?: "sagemaker-job" | "sagemaker-serverless"; instance?: string; spot?: boolean;
    max_usd_per_candidate?: number; max_minutes?: number; region?: string };
  per_gen?: number;
  serve?: { where?: "lane-gpu"; decision_p95_ms?: number; inline?: string[]; background?: string[]; background_every?: number };
  base: { name: string; hf: string; revision: string; sha256: string };
  data?: { holdback_mod?: number; min_examples?: number };
  [k: string]: unknown;
}

/** D59: exam `vla` (vla/key.py check_key has the schema, defaults and bounds). */
export interface VlaKey {
  train?: { max_usd_per_candidate?: number; max_gpu_min?: number; box_class?: "gpu"; min_gpu_gb?: number };
  per_gen?: number;
  chunk?: { horizon?: number; execute?: number; action_hz?: number };
  decision_p95_ms?: number;
  encoder: { name: string; sha256: string };
  record?: { train_cells?: boolean; hz?: number; px?: number };
  archive?: { manifest_sha256: string };
  [k: string]: unknown;
}

/** D53: exam `night.gpu_train` (night/trainset.py check_key has the schema and bounds). */
export interface GpuTrainKey {
  max_usd_per_night: number;
  max_min: number;
  max_job_min?: number;
  box_class?: "gpu";
  min_gpu_gb?: number;
  max_library_mb?: number;
}

export interface FirstTimeTask {
  conditions: string[];
  profiles: string[];
  backend?: Record<string, string>;
}

export interface FirstTimeBlock {
  tasks: Record<string, FirstTimeTask>;
  dev?: string[];
  reps?: number;
  heldout_reps?: number;
  dev_on_reps?: number[];
  heldout_tokens_file?: string;
  plan?: { tol_k: number; tol_f: number; tol_k_heldout: number; tol_f_heldout: number; [k: string]: unknown };
  [k: string]: unknown;
}

/** D44: the first-time block was drawn at the freeze (dev TIDs and R set), so first-time cells score. */
export const ftFrozen = (exam: Pick<ExamFile, "first_time">): boolean =>
  Boolean(exam.first_time?.tasks && exam.first_time.dev?.length && (exam.first_time.reps ?? 0) > 0);

export const isFtScenario = (s: string): boolean => tidOf(s) !== undefined || /^F[A-Za-z0-9-]+-[0-9a-f]{8}$/.test(s);

/** First-time-dev scenarios, exam order (stage/firsttime.py dev_scenarios). */
export function ftDevScenarios(exam: Pick<ExamFile, "first_time">): string[] {
  if (!ftFrozen(exam)) return [];
  const b = exam.first_time as FirstTimeBlock;
  return (b.dev ?? []).flatMap((t) => b.tasks[t].conditions.flatMap((c) => b.tasks[t].profiles.map((p) => `${t}/${c}/${p}`)));
}

/** Graduated (known) scenarios of a split; guard uses reg only (stage/firsttime.py graduated_scenarios). */
export function gradScenarios(exam: Pick<ExamFile, "graduated">, split: "dev" | "guard"): string[] {
  const g = exam.graduated?.tasks ?? {};
  return Object.keys(g).sort().flatMap((t) => {
    const profs = split === "guard" ? (g[t].profiles.filter((p) => p === "reg").length ? ["reg"] : g[t].profiles.slice(0, 1)) : g[t].profiles;
    return g[t].conditions.flatMap((c) => profs.map((p) => `${t}/${c}/${p}`));
  });
}

/** The core's rule.parts for a frozen first-time block: O = 1/2 K + 1/2 F, the freeze's tolerances (D44). With exam
 * `dynamics` tasks (L13, Amendment 8): static_known 1/4, static_first_time 1/4, dyn_known 1/2 (no first-time dynamics;
 * without a frozen first-time block static_known 1/2, dyn_known 1/2), the dynamics tolerances from dynamics.plan (B8). */
export function partsFor(exam: Pick<ExamFile, "first_time" | "dynamics">): Record<string, { weight: number; tol: number; heldoutTol: number; bar?: boolean; opaque?: boolean }> | undefined {
  if (dynOn(exam)) {
    if (!ftFrozen(exam)) return dynParts(exam, undefined);
    const fp = exam.first_time?.plan;
    if (!fp) throw new Error("exam first_time is drawn but has no plan (tolerances): re-run the freeze");
    return dynParts(exam, fp);
  }
  if (!ftFrozen(exam)) return undefined;
  const p = exam.first_time?.plan;
  if (!p) throw new Error("exam first_time is drawn but has no plan (tolerances): re-run the freeze");
  return {
    known: { weight: 0.5, tol: p.tol_k, heldoutTol: p.tol_k_heldout, bar: true },
    first_time: { weight: 0.5, tol: p.tol_f, heldoutTol: p.tol_f_heldout, opaque: true },
  };
}

/** Hegemon core `Pack.frozenRoots` for the exam: only when the exam opts in (absent = legacy absolute-path digest, which
 * keeps lineages 1-2 byte-identical). */
/** D109 rule 6: under the exam key `lane_boot` the champion repeat also scores the guard (its own tag, measurement only). */
export function guardRepeatOn(examFile: { lane_boot?: string; champion_repeat?: { guard?: boolean } }): boolean {
  // D109 rule 6 does not depend on the boot: champion_repeat.guard turns it on without lane_boot (D112 rule 1's fallback)
  return examFile.lane_boot === "paused" || examFile.champion_repeat?.guard === true;
}

/** D105 (exam champion_repeat.lanes = "first", lineage 10+): stage.round eval's extra arguments for the champion repeat:
 * ["--lanes-first"] (its dev arms first among scored arms, stage/lanes.py `lanes_first`), else [] (as before). Any other
 * value is refused when the pack loads. */
export function repeatLaneArgs(examFile: { champion_repeat?: { lanes?: unknown } }): string[] {
  const v = examFile.champion_repeat?.lanes;
  if (v === undefined) return [];
  if (v === "paired") return [];   // era2-l11-interleave: ordinary arms, each night released beside a tested night (repeatPairWith)
  if (v !== "first") throw new Error(`exam champion_repeat.lanes ${JSON.stringify(v)}: want "first" or "paired" (or no key)`);
  return ["--lanes-first"];
}

/** era2-l11-interleave (exam champion_repeat.lanes = "paired", lineage 11+): the champion repeat's scenarios-file field
 * `pair_with` = the generation's tested rounds (the candidate's and the null's). stage/round.py PairedRelease then starts
 * the repeat's i-th re-scored night only once i + 1 of their night dev arms have started (or all of them ended), as
 * ordinary arms, so the repeat and the candidate are scored over the same window on the same boxes. D113 rule 1 is then
 * the verdict-time check of settleRepeat (90 % valid per arm, one rerun, the 6 h bound). Any other value: {} (the
 * scenarios file exactly as before). The rerun never pairs (it runs after the candidate's arms). */
export function repeatPairWith(examFile: { champion_repeat?: { lanes?: unknown } }, ids: string[]): { pair_with?: string[] } {
  if (examFile.champion_repeat?.lanes !== "paired") return {};
  if (!ids.length) throw new Error("champion_repeat.lanes \"paired\": the generation has no tested round to pair the repeat with");
  return { pair_with: [...ids] };
}

/** The guard repeat's tag (evals/<tag>.json, which the core never reads). */
export const guardRepeatTag = (gen: number): string => `${repeatTag(gen)}-guard`;

export function frozenRootsFor(examFile: Pick<ExamFile, "digest_paths"> & { required_candidate?: unknown }, labDir: string): Record<string, string> | undefined {
  if (examFile.digest_paths !== "relative") return undefined;
  // D134 item 5: the frozen required candidate's files digest as reqcand:<name> (checkout-independent); only with the key
  const req = requiredCandidateOf(examFile);
  return { repo: REPO, lab: labDir, ...(req ? { reqcand: requiredCandidateDir(req) } : {}) };
}

export const EXAM_PATH = process.env.JH_EXAM ? resolve(process.env.JH_EXAM) : join(PACK_DIR, "exam.json");

export function loadExamFile(path = EXAM_PATH): ExamFile {
  return JSON.parse(readFileSync(path, "utf8")) as ExamFile;
}

/** D32: the exam allows the harness setting `escalation.repeat_family_after` (floor/escalation.py). */
export const repeatFamilyOn = (exam: Pick<ExamFile, "escalation_triggers">): boolean =>
  (exam.escalation_triggers ?? []).includes("repeat_family");

/** D45: the bench cameras' sensor model v2 (veil/camera2.py, run by floor/escalation.py) is on in this exam. */
export const cameraV2On = (exam: Pick<ExamFile, "veil">): boolean => exam.veil?.camera_model === "usb-v2";
/** D99 notes 10-11 (lineage 10+): the real cell's camera and MJPEG (veil/camera3.py "imx678-v1", run by floor/escalation.py
 * after lineages/lineage-10/boundary.patch) is what every frame passes through in a lineage whose exam turns it on. */
export const cameraImx678On = (exam: Pick<ExamFile, "veil">): boolean => exam.veil?.camera_model === "imx678-v1";

/** D48: the lab dressing layer (veil/dressing/layers/<name>, id "<name>-<sha8>") that every P4a cell's server stage
 * sublayers; its files plus the code that applies it (veil/dressing/__init__.py, veil/dressing/batch.py). [] when the
 * exam has no veil.lab_dressing (lineages 1-3). */
export function labDressingFiles(exam: Pick<ExamFile, "veil">): string[] {
  const id = exam.veil?.lab_dressing;
  if (!id) return [];
  const m = /^([a-z0-9][a-z0-9_]*)-([0-9a-f]{8})$/.exec(id);
  if (!m) throw new Error(`exam veil.lab_dressing ${JSON.stringify(id)}: want <name>-<sha8>`);
  const dir = join(REPO, "veil", "dressing", "layers", m[1]);
  if (!existsSync(join(dir, "dressing.usda"))) throw new Error(`exam veil.lab_dressing ${id}: no layer ${m[1]}`);
  const walk = (d: string): string[] =>
    readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(join(d, e.name)) : [join(d, e.name)]));
  const layer = walk(dir).filter((f) => !f.endsWith("/README.md") && !f.includes("__pycache__")).sort();
  return [join(REPO, "veil/dressing/__init__.py"), join(REPO, "veil/dressing/batch.py"), ...layer];
}

/** D54: the lab lighting layer (veil/lighting/layers/<name>, id "<name>-<sha8>": light overs + renderer settings) over
 * the dressed P4a stage; its files plus the code that applies it (veil/lighting/__init__.py, veil/lighting/batch.py).
 * [] when the exam has no veil.lab_lighting (lineages 1-4). */
export function labLightingFiles(exam: Pick<ExamFile, "veil">): string[] {
  const id = exam.veil?.lab_lighting;
  if (!id) return [];
  const m = /^([a-z0-9][a-z0-9_]*)-([0-9a-f]{8})$/.exec(id);
  if (!m) throw new Error(`exam veil.lab_lighting ${JSON.stringify(id)}: want <name>-<sha8>`);
  const dir = join(REPO, "veil", "lighting", "layers", m[1]);
  if (!existsSync(join(dir, "lighting.usda"))) throw new Error(`exam veil.lab_lighting ${id}: no layer ${m[1]}`);
  const walk = (d: string): string[] =>
    readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(join(d, e.name)) : [join(d, e.name)]));
  const layer = walk(dir).filter((f) => !f.endsWith("/README.md") && !f.includes("__pycache__")).sort();
  return [join(REPO, "veil/lighting/__init__.py"), join(REPO, "veil/lighting/batch.py"), ...layer];
}

/** D59: the hand skill (a small VLA a candidate may train, vla/key.py) exists in a lineage whose exam has `vla`. */
export const vlaOn = (exam: Pick<ExamFile, "vla">): boolean => Boolean(exam.vla);
export const VLA_CONFIG = "vla/config.json";

/** Learned skills a candidate may train before its day (D59 hand skill / VLA; D61 judge / VLM; D62 combinations carry
 * several): skill name = the exam key that turns it on -> the candidate's config file (a harness file). Each has its
 * own round marker rounds/<id>/<name>-invalid.json, novelty layer <name> and spend category <name>_train. */
export const SKILL_CONFIGS: Record<string, string> = { vla: VLA_CONFIG, vlm: "vlm/config.json" };

/** D61: the look skill (a small VLM a candidate may fine-tune, vlm/key.py) exists in a lineage whose exam has `vlm`. */
export const vlmOn = (exam: Pick<ExamFile, "vlm">): boolean => Boolean(exam.vlm);
export const VLM_CONFIG = "vlm/config.json";

/** The learned skills this exam turns on (their keys present). */
export function skillsOn(exam: object): string[] {
  return Object.keys(SKILL_CONFIGS).filter((k) => Boolean((exam as Record<string, unknown>)[k]));
}

/** The harness domain's artifacts: the four harness files, plus the config of every learned skill the exam turns on. */
export function harnessFiles(exam: object): string[] {
  // D78: a candidate's start-library.json (its start library) is a harness file in a lineage whose exam has start_library
  const extra = [...skillsOn(exam).map((k) => SKILL_CONFIGS[k]), ...(startLibraryOn(exam as Pick<ExamFile, "start_library">) ? [START_LIBRARY] : [])];
  return extra.length ? [...HARNESS_FILES, ...extra] : HARNESS_FILES;
}

/** D59: what decides how the hand skill is invoked, executed and trained (the hook, the network, the episode format,
 * the key schema and the train-only manifest check) joins the exam digest when the exam has `vla`; [] otherwise. */
export function vlaFiles(exam: Pick<ExamFile, "vla">): string[] {
  return vlaOn(exam)
    ? ["floor/vla.py", "floor/vlanet.py", "floor/vlaio.py", "vla/key.py", "vla/manifest.py"].map((p) => join(REPO, p))
    : [];
}

/** D61: what decides how the look skill is asked and what it answers (the hook, the network, the key schema with the
 * question enum and the prompt, the train-only manifest check) joins the exam digest when the exam has `vlm`. D76: and
 * the box's look server every episode asks (floor/lookserve.py: the frames it is sent, the adapter it answers with). */
export function vlmFiles(exam: Pick<ExamFile, "vlm">): string[] {
  return vlmOn(exam)
    ? ["floor/vlm.py", "floor/vlmnet.py", "floor/lookserve.py", "vlm/key.py", "vlm/manifest.py"].map((p) => join(REPO, p))
    : [];
}

/** D67: the night may refresh a VLM candidate's adapter (night/lookrefresh.py) in a lineage whose exam has
 * `night.vlm_refresh`. */
export const vlmRefreshOn = (exam: Pick<ExamFile, "night">): boolean => Boolean(exam.night?.vlm_refresh);

/** D67: what the night may train the look skill on (the day's train cells, the frozen manifest checks), when a refreshed
 * adapter replaces the current one, and which adapter a library's cells run with joins the exam digest when the exam
 * has `night.vlm_refresh`; [] otherwise (every lineage before the key). */
export function vlmRefreshFiles(exam: Pick<ExamFile, "night">): string[] {
  return vlmRefreshOn(exam) ? [join(REPO, "vlm/night.py")] : [];
}

/** D61: a candidate's vlm/config.json against the exam key (vlm/key.py check_config, the one schema; D67: its `night`
 * block by vlm/night.py, refused without `night.vlm_refresh`): [] or the problem. */
export function vlmConfigProblems(text: string, key: VlmKey | undefined, refresh?: VlmRefreshKey): string[] {
  const r = spawnSync(PY, ["-m", "vlm.night", "check-config"], {
    cwd: REPO, input: JSON.stringify({ config: text, key: key ?? null, refresh: refresh ?? null }), encoding: "utf8",
    timeout: 60_000,
  });
  if (r.status === 0) return [];
  const msg = `${r.stdout ?? ""}\n${r.stderr ?? ""}`.trim().split("\n").filter((l) => l.trim()).pop();
  return [msg ? (msg.startsWith(VLM_CONFIG) ? msg : `${VLM_CONFIG}: ${msg}`) : `${VLM_CONFIG}: the check did not run`];
}

/** scripts/rehearse.py (JH_REHEARSE_CAP): {dev, guard} complete-arm counts under the rehearsal's cell cap. Throws when
 * the helper refuses (a lineage run dir, no rehearsal marker) or fails: a rehearsal never runs on a guessed count. */
export function rehearseExpected(): { dev: number; guard: number } {
  const r = spawnSync(PY, ["-m", "stage.rehearsecap", "expected"], {
    cwd: REPO, encoding: "utf8", timeout: 120_000,
    env: { ...process.env, PYTHONPATH: [REPO, process.env.PYTHONPATH].filter(Boolean).join(":") },
  });
  const last = (r.stdout ?? "").trim().split("\n").pop() ?? "";
  if (r.status !== 0 || !last.startsWith("{")) throw new Error(`JH_REHEARSE_CAP: stage.rehearsecap expected failed: ${(r.stderr || r.stdout || "").trim().slice(-400)}`);
  const e = JSON.parse(last) as { dev: number; guard: number };
  return { dev: e.dev, guard: e.guard };
}

/** D59: a candidate's vla/config.json against the exam key (vla/key.py check_config, the one schema): [] or the problem. */
export function vlaConfigProblems(text: string, key: VlaKey | undefined): string[] {
  const r = spawnSync(PY, ["-m", "vla.key", "check-config"], {
    cwd: REPO, input: JSON.stringify({ config: text, key: key ?? null }), encoding: "utf8", timeout: 60_000,
  });
  if (r.status === 0) return [];
  const msg = `${r.stdout ?? ""}\n${r.stderr ?? ""}`.trim().split("\n").filter((l) => l.trim()).pop();
  return [msg ? (msg.startsWith(VLA_CONFIG) ? msg : `${VLA_CONFIG}: ${msg}`) : `${VLA_CONFIG}: the check did not run`];
}

/** D53: the night may send training jobs to a GPU box (night/gpu.py) in a lineage whose exam has `night.gpu_train`. */
export const gpuTrainOn = (exam: Pick<ExamFile, "night">): boolean => Boolean(exam.night?.gpu_train);

/** D53: what decides which files a night's GPU training job may read (the train-only manifest and its leak checks)
 * joins the exam digest in a lineage whose exam turns GPU training on; [] otherwise (lineages 1-3). */
export function gpuTrainFiles(exam: Pick<ExamFile, "night">): string[] {
  return gpuTrainOn(exam) ? [join(REPO, "night/trainset.py")] : [];
}

/** D78: a candidate may choose its start library in a lineage whose exam has `start_library`. */
export const startLibraryOn = (exam: Pick<ExamFile, "start_library">): boolean => Boolean(exam.start_library);
/** D56: the lineage's nights evolve a compiled (Rust) library (exam night.library); D78's start libraries need it. */
export const rustNightOn = (exam: Pick<ExamFile, "night">): boolean => (exam.night?.library as { lang?: string } | undefined)?.lang === "rust";
/** D78: the harness file that chooses it: `{"start": "<choice>"}`; absent = the lineage's seed library. */
export const START_LIBRARY = "start-library.json";

/** D78: the choice a start-library.json names, or null when it is not exactly `{"start": "<name>"}`. */
export function startChoice(text: string | undefined): string | null {
  if (typeof text !== "string") return null;
  try {
    const v = JSON.parse(text) as unknown;
    if (v && typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 1 && typeof (v as { start?: unknown }).start === "string")
      return (v as { start: string }).start;
  } catch {
    // not JSON
  }
  return null;
}

/** D78: a candidate's start-library.json against the exam key: [] or the problems. Only an exam choice whose package
 * is pinned (library_sha set) in a lineage whose nights evolve a Rust library (exam night.library) may be named. */
export function startLibraryProblems(text: string, key: StartLibraryKey | undefined, rustNight: boolean): string[] {
  if (!key) return [`${START_LIBRARY}: this lineage has no start libraries (exam start_library)`];
  const choice = startChoice(text);
  if (choice === null) return [`${START_LIBRARY}: want exactly {"start": "<choice>"}`];
  const rec = key.choices?.[choice];
  if (!rec) return [`${START_LIBRARY}: "${choice}" is not one of this lineage's start libraries (${Object.keys(key.choices ?? {}).join(", ")})`];
  if (!rec.library_sha) return [`${START_LIBRARY}: "${choice}" is not built yet; it cannot be chosen until it is`];
  if (!rustNight) return [`${START_LIBRARY}: "${choice}" is a compiled library and this lineage's nights evolve a Python one`];
  return [];
}

/** D78: what decides which library a candidate's day, nights and dev start from (the choice's package, checked against
 * the exam's pin, fail closed) joins the exam digest when the exam has `start_library`; [] otherwise (lineages 1-3). */
export function startLibraryFiles(exam: Pick<ExamFile, "start_library">): string[] {
  return startLibraryOn(exam) ? [join(REPO, "stage/startlib.py")] : [];
}

/** D99 (exam `era` >= 2): the wrist reading, the force moves' wiring and the wrist sensor's faults (the hook, its fault
 * module, and what puts both and the exam's `sense_touch` table on a cell) join the exam digest; [] for lineages 1-8. */
export const ERA2_TOUCH_FILES = ["floor/touch.py", "floor/touchfaults.py", "stage/touchspec.py"];
/** Lineage 12+ (exam `touch_record: true`, the force bet's part 1): the fixed estimator of every force move's physics
 * block joins them (it decides what the shift log and Jane's realtime sensors carry). */
export const TOUCH_RECORD_FILES = ["floor/touchphysics.py"];
export function era2TouchFiles(exam: { era?: unknown; touch_record?: unknown }): string[] {
  if (Number(exam.era ?? 1) < 2) return [];
  return [...ERA2_TOUCH_FILES, ...(exam.touch_record === true ? TOUCH_RECORD_FILES : [])].map((p) => join(REPO, p));
}

/** Lineage 12+ (overseer 09:20Z Nov 29: "validity rules are measurement"): what decides whether a cell is VALID joins the
 * exam digest with the key that turns it on, so the rule cannot change between nights of a lineage (a night-1 finding goes
 * report-only, to the next lineage, or through the void plan): the fail-loud blow-up check with `blowup_check`, and the
 * deep-contact FLAG / INVALID rule (and the audit reader it decides from) with `deep_contact_audit: "v2"`. [] without. */
export const BLOWUP_CHECK_FILES = ["stage/blowupcheck.py", "tasks/kit/propwatch.py"];   // + the prop-series read-out it reads on non-kit cells (P4a)
export const DEEP_FLAG_FILES = ["stage/deepflag.py", "stage/deepcontact.py"];
export function validityFiles(exam: { blowup_check?: unknown; deep_contact_audit?: unknown }): string[] {
  return [...(exam.blowup_check ? BLOWUP_CHECK_FILES : []), ...(exam.deep_contact_audit === "v2" ? DEEP_FLAG_FILES : [])]
    .map((p) => join(REPO, p));
}

/** L13 (build item B12): the DYNAMICS cells' measurement, with the exam's `dynamics` block (at least one task): the kit's
 * dynamics code (package reader, launcher and seeds, judge, box runner, hold reflex, lane batch), every file of each
 * dynamics package (task.json, the public interface, the frozen FR-dyn / oracle object and manifests: tasks.kit.dyn.spec
 * PACKAGE_FILES) and the lab's per-tick hook, episode reset, contact report and rolling-resistance law in the exam's lab
 * tree. Without the key: nothing (every earlier exam's digest is unchanged). */
export const DYN_KIT_FILES = ["tasks/kit/dyn/__init__.py", "tasks/kit/dyn/spec.py", "tasks/kit/dyn/judge.py",
  "tasks/kit/dyn/runner.py", "tasks/kit/dyn/hold.py", "tasks/kit/dynbatch.py"];
export const DYN_PACKAGE_FILES = ["task.json", "ref/interface.json", "ref/trap04_knobs.json", "ref/frdyn.json", "ref/oracle.json",
  "ref/trap04.json", "ref/jldyn_rs.abi3.so", "ref/oracle_rs.abi3.so", "__init__.py"];
export const DYN_LAB_FILES = ["robots/lab_autonomy/dyn_reflex.py", "robots/lab_autonomy/episode_reset.py",
  "robots/lab_autonomy/contact_trace.py", "robots/lab_autonomy/rolling_resistance.py"];
export function dynamicsFiles(exam: { dynamics?: { tasks?: Record<string, unknown> } }, labDir: string): string[] {
  const tids = Object.keys(exam.dynamics?.tasks ?? {}).sort();
  if (!tids.length) return [];
  return [
    ...DYN_KIT_FILES.map((p) => join(REPO, p)),
    ...tids.flatMap((t) => DYN_PACKAGE_FILES.map((p) => join(REPO, "tasks", t, p))),
    ...DYN_LAB_FILES.map((p) => join(labDir, p)),
  ];
}

/** The drafter's objective: the lineage objective plus, only when the exam allows it, the repeat-family lever's text. */
export function objectiveFor(exam: Pick<ExamFile, "escalation_triggers">): string {
  if (!repeatFamilyOn(exam)) return OBJECTIVE;
  return `${OBJECTIVE}\n\n${readFileSync(join(PACK_DIR, "domains", "harness", "repeat-family.md"), "utf8").trim()}`;
}

export const scenarioId = (task: string, cond: string, profile: string) => `${task}/${cond}/${profile}`;

/** Dev L2-off reps of one scenario: the exam's `dev_reps` (lineage 3+, D40), else the uniform `reps` (stage/round.py
 * dev_reps_of is the same rule on the python side). */
export function devRepsOf(exam: Pick<ExamFile, "reps" | "dev_reps" | "first_time" | "graduated" | "dynamics">, scenario: string): number {
  if (isDynScenario(scenario, exam)) return dynReps(exam, scenario);   // L13 dynamics (toplines.ts); never without the key
  const tid = tidOf(scenario);
  if (tid && !(tid in (exam.graduated?.tasks ?? {}))) return exam.first_time?.reps ?? 0;   // first-time-dev (D44)
  const dr = exam.dev_reps;
  if (!dr) return exam.reps;
  return dr.regression?.scenarios.includes(scenario) ? dr.regression.reps : dr.default;
}

const readTokens = (file: string | undefined): string[] => {
  const tokensPath = file ? resolve(REPO, file) : "";
  return tokensPath && existsSync(tokensPath) && statSync(tokensPath).isFile()
    ? (JSON.parse(readFileSync(tokensPath, "utf8")) as { tokens: string[] }).tokens : [];
};

const readTokensMeta = (file: string | undefined): { tokens: string[]; reps?: number } | null => {
  const tokensPath = file ? resolve(REPO, file) : "";
  return tokensPath && existsSync(tokensPath) && statSync(tokensPath).isFile()
    ? (JSON.parse(readFileSync(tokensPath, "utf8")) as { tokens: string[]; reps?: number }) : null;
};

const DYN_TOKEN_RE = /^D[A-Za-z0-9-]+-[0-9a-f]{8}$/;
const EXPECTED_DYN_STRATA = 3;
const EXPECTED_DYN_REPS = 16;

/** R2-AS4 (Gate 6 #2): strict registered 3x16 public dynamics held-out manifest `{opaqueToken: 16}`.
 * - Absent on exams WITHOUT sealed dynamics configured (`!heldout_tokens_file && !JH_DYN_HELDOUT_TOKENS && !heldout_draw`):
 *   returns `undefined` (L1-L13 legacy behavior 100% unchanged).
 * - Configured on L14+ (when `heldout_tokens_file` or `JH_DYN_HELDOUT_TOKENS` is set, or `heldout_draw: true`
 *   with a non-empty tokens path): FAILS CLOSED (throws Error) on missing/empty/unreadable/malformed file,
 *   non-3 stratum count, duplicate or invalid opaque tokens, or `reps !== 16`! Never silently downgrades. */
export function dynHeldoutManifest(exam: Pick<ExamFile, "dynamics">): Record<string, number> | undefined {
  const configuredFile = process.env.JH_DYN_HELDOUT_TOKENS ?? exam.dynamics?.heldout_tokens_file;
  const hasDrawFlag = Boolean((exam.dynamics as { heldout_draw?: boolean } | undefined)?.heldout_draw);
  if (!configuredFile) {
    if (hasDrawFlag) {
      throw new Error("dynHeldoutManifest: dynamics.heldout_draw is enabled but dynamics.heldout_tokens_file is missing/empty (fail-closed)");
    }
    return undefined;
  }
  const tokensPath = resolve(REPO, configuredFile);
  if (!existsSync(tokensPath) || !statSync(tokensPath).isFile()) {
    throw new Error(`dynHeldoutManifest: configured dynamics held-out manifest file is missing or unreadable: ${tokensPath} (fail-closed)`);
  }
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(tokensPath, "utf8"));
  } catch (err) {
    throw new Error(`dynHeldoutManifest: malformed JSON in ${tokensPath}: ${err instanceof Error ? err.message : String(err)}`);
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} must be a JSON object (fail-closed)`);
  }
  const meta = raw as { tokens?: unknown; reps?: unknown; strata_count?: unknown; n_cells?: unknown };
  if (!Array.isArray(meta.tokens) || meta.tokens.length === 0) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} has missing or empty tokens array (fail-closed)`);
  }
  if (meta.tokens.length !== EXPECTED_DYN_STRATA) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} must register exactly ${EXPECTED_DYN_STRATA} opaque strata (got ${meta.tokens.length})`);
  }
  const tokens: string[] = [];
  for (const t of meta.tokens) {
    if (typeof t !== "string" || !DYN_TOKEN_RE.test(t)) {
      throw new Error(`dynHeldoutManifest: invalid opaque dynamics token ${JSON.stringify(t)} in ${tokensPath}`);
    }
    tokens.push(t);
  }
  if (new Set(tokens).size !== EXPECTED_DYN_STRATA) {
    throw new Error(`dynHeldoutManifest: duplicate opaque dynamics tokens in ${tokensPath} (must have ${EXPECTED_DYN_STRATA} distinct tokens)`);
  }
  if (typeof meta.reps !== "number" || !Number.isInteger(meta.reps) || meta.reps !== EXPECTED_DYN_REPS) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} must register exact reps=${EXPECTED_DYN_REPS} (got ${JSON.stringify(meta.reps)})`);
  }
  if (meta.strata_count !== undefined && meta.strata_count !== EXPECTED_DYN_STRATA) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} strata_count=${JSON.stringify(meta.strata_count)} != ${EXPECTED_DYN_STRATA}`);
  }
  if (meta.n_cells !== undefined && meta.n_cells !== EXPECTED_DYN_STRATA * EXPECTED_DYN_REPS) {
    throw new Error(`dynHeldoutManifest: ${tokensPath} n_cells=${JSON.stringify(meta.n_cells)} != ${EXPECTED_DYN_STRATA * EXPECTED_DYN_REPS}`);
  }
  if (exam.dynamics?.heldout_reps !== undefined && exam.dynamics.heldout_reps !== EXPECTED_DYN_REPS) {
    throw new Error(`dynHeldoutManifest: exam dynamics.heldout_reps=${exam.dynamics.heldout_reps} != ${EXPECTED_DYN_REPS}`);
  }
  return Object.fromEntries(tokens.map((t) => [t, EXPECTED_DYN_REPS]));
}

/** The core's exam. With `dynamics` tasks (L13) the dynamics dev / guard scenarios join the static exam and the expected
 * dev count; with `dynamics.heldout_tokens_file` (R2-AS4) the opaque dynamics stratum tokens also join `exam.heldout`
 * (3 strata x 16 reps = 48 cells). Without the key it is buildStaticExam exactly (the very object). */
/** R2-AS4-S1 (fallback B, R2-FA3-7-A2): the static-only exam's exact marker (= stage/staticcomplete.py MARKER). */
export const STATIC_ONLY_MARKER = "R2-FA3-7-A2 fallback B";
/** The core's label noun and level name per strict static part (hegemon core/loop.ts strictHeldoutLabels). */
export const STATIC_STRICT_LABELS: Record<string, { cells: string; level: string }> = {
  known: { cells: "paired static cells", level: "K (static known)" },
  first_time: { cells: "paired first-time cells", level: "F (first-time)" },
};

function sealedTokens(file: string | undefined, what: string): { reps: Record<string, number>; path: string } {
  if (typeof file !== "string" || !file.trim()) throw new Error(`staticSealedParts: ${what}: no token manifest named (fail-closed)`);
  const path = resolve(REPO, file);
  let raw: unknown;
  try {
    raw = JSON.parse(readFileSync(path, "utf8"));
  } catch (err) {
    throw new Error(`staticSealedParts: ${what}: unreadable token manifest ${path}: ${err instanceof Error ? err.message : String(err)}`);
  }
  const m = raw as { tokens?: unknown; reps?: unknown } | null;
  if (!m || typeof m !== "object" || Array.isArray(m)) throw new Error(`staticSealedParts: ${what}: ${path} must be a JSON object`);
  if (!Array.isArray(m.tokens) || m.tokens.length === 0 || !m.tokens.every((t) => typeof t === "string" && t.trim() !== "")) {
    throw new Error(`staticSealedParts: ${what}: ${path} has a missing, empty or malformed tokens list`);
  }
  if (new Set(m.tokens).size !== m.tokens.length) throw new Error(`staticSealedParts: ${what}: ${path} has duplicate tokens`);
  if (typeof m.reps !== "number" || !Number.isInteger(m.reps) || m.reps <= 0) {
    throw new Error(`staticSealedParts: ${what}: ${path} has no positive integer reps (${JSON.stringify(m.reps)})`);
  }
  const n = m.reps;
  // the Vault's public digest beside the token file carries n_cells (the historical 13-ft scalar: 228); it must agree
  const name = basename(path);
  const sib = name.endsWith(".ft-tokens.json") ? name.slice(0, -".ft-tokens.json".length) + ".ft.json"
    : name.endsWith(".tokens.json") ? name.slice(0, -".tokens.json".length) + ".json" : null;
  if (sib && existsSync(join(dirname(path), sib))) {
    let d: { n_cells?: unknown };
    try {
      d = JSON.parse(readFileSync(join(dirname(path), sib), "utf8")) as { n_cells?: unknown };
    } catch (err) {
      throw new Error(`staticSealedParts: ${what}: unreadable digest ${sib}: ${err instanceof Error ? err.message : String(err)}`);
    }
    if (d && typeof d === "object" && "n_cells" in d && d.n_cells !== m.tokens.length * n) {
      throw new Error(`staticSealedParts: ${what}: digest ${sib} n_cells=${JSON.stringify(d.n_cells)} != tokens x reps = ${m.tokens.length * n}`);
    }
  }
  return { reps: Object.fromEntries((m.tokens as string[]).map((t) => [t, n])), path };
}

/** R2-AS4-S1 (fallback B): the sealed static parts of the one final of the static-only exam (exact marker, no
 * `dynamics` key), for the core's strict paired completeness (hegemon core/loop.ts checkStrictHeldoutParts): every
 * (token, rep) of `known` and of `first_time` must be present, unique and valid on BOTH final held-out arms, else the
 * criterion fails, the final is NOT ADOPTED and final.json says "incomplete (n of N paired static cells)" / "... paired
 * first-time cells". The cells come from the pinned public token manifests the exam names (tokens x their reps; the
 * JH_*_TOKENS overrides as buildStaticExam reads them), never from a constant: production L14 48 + 228, the rehearsal
 * sandbox 48 + 16. Fail closed (throws) on a missing / empty / malformed manifest, reps that disagree with the exam, a
 * sibling digest whose n_cells disagrees, or a malformed marker. undefined on every other exam (L1-L13, R shape).
 * stage/staticcomplete.py manifest is the same rule; a test holds the two equal. */
export function staticSealedParts(exam: ExamFile): Record<string, Record<string, number>> | undefined {
  const x = exam as ExamFile & { dynamics_dropped?: unknown };
  if (!("dynamics_dropped" in x)) return undefined;
  if (x.dynamics_dropped !== STATIC_ONLY_MARKER) {
    throw new Error(`staticSealedParts: malformed dynamics_dropped marker ${JSON.stringify(x.dynamics_dropped)} (fail-closed)`);
  }
  if ("dynamics" in x) throw new Error("staticSealedParts: dynamics_dropped marker beside a `dynamics` key (fail-closed)");
  const known = sealedTokens(process.env.JH_HELDOUT_TOKENS || exam.heldout_tokens_file, "static known");
  if (!Object.values(known.reps).every((r) => r === exam.reps)) {
    throw new Error(`staticSealedParts: static known: manifest reps != exam reps ${exam.reps}`);
  }
  if (!exam.first_time) throw new Error("staticSealedParts: the static-only exam has no first_time block (fail-closed)");
  const ft = sealedTokens(process.env.JH_FT_HELDOUT_TOKENS || exam.first_time.heldout_tokens_file, "first-time");
  const want = (exam.first_time as { heldout_reps?: number }).heldout_reps;
  if (want !== undefined && want !== null && !Object.values(ft.reps).every((r) => r === Number(want))) {
    throw new Error(`staticSealedParts: first-time: manifest reps != exam first_time.heldout_reps ${want}`);
  }
  if (Object.keys(known.reps).some((t) => t in ft.reps)) throw new Error("staticSealedParts: static known and first-time manifests share a token");
  return { known: known.reps, first_time: ft.reps };
}

/** R2-AS4-S2: the lineage number of the static-only exam's freeze manifest: the exam file's own name (JH_EXAM =
 * pack/exams/lineage-N.json); 14 otherwise (the only static-only lineage). */
export function freezeManifestLineage(_exam: unknown): number {
  const m = /lineage-(\d+)\.json$/.exec(process.env.JH_EXAM ?? "");
  return m ? Number(m[1]) : 14;
}

export function buildExam(exam: ExamFile) {
  const x0 = buildStaticExam(exam);
  const sealed = staticSealedParts(exam);   // R2-AS4-S1: the static-only exam only; undefined (x0 itself) elsewhere
  const x = sealed ? { ...x0, strictHeldoutParts: sealed, strictHeldoutLabels: STATIC_STRICT_LABELS } : x0;
  if (!dynOn(exam)) return x;
  const dd = dynScenarios(exam, "dev"), dg = dynScenarios(exam, "guard");
  const dynManifest = dynHeldoutManifest(exam);
  const dh = dynManifest ? Object.keys(dynManifest) : [];
  const base = x.expected?.dev ?? x.dev.reduce((n, s) => n + devRepsOf(exam, s), 0);
  const heldout = dh.length ? [...x.heldout, ...dh] : x.heldout;
  return { ...x, dev: [...x.dev, ...dd], guard: [...x.guard, ...dg], heldout,
    ...(dynManifest ? { strictHeldoutParts: { dyn_known: dynManifest } } : {}),
    expected: { ...(x.expected ?? {}), dev: base + dd.reduce((n, s) => n + devRepsOf(exam, s), 0) } };
}

function buildStaticExam(exam: ExamFile) {
  const dev = exam.conditions.flatMap((c) => exam.profiles.map((p) => scenarioId(exam.task, c, p)));
  const guard = exam.conditions.flatMap((c) => exam.guard_profiles.map((p) => scenarioId(exam.task, c, p)));
  // Held-out ids are the Vault's opaque tokens (they name nothing); without a drawn Vault the lineage cannot start.
  // An exam not frozen yet (heldout_tokens_file "") has none.
  const heldout = readTokens(process.env.JH_HELDOUT_TOKENS ?? exam.heldout_tokens_file);
  // D44 (lineage 3+): graduated tasks are known (dev + guard); first-time-dev scenarios join dev and the sealed
  // first-time held-out tokens join held-out. Without the keys nothing changes (lineages 1-2, lineage 3 w/o the block).
  if (ftFrozen(exam) || exam.graduated) {
    dev.push(...gradScenarios(exam, "dev"), ...ftDevScenarios(exam));
    guard.push(...gradScenarios(exam, "guard"));
    if (ftFrozen(exam)) heldout.push(...readTokens(process.env.JH_FT_HELDOUT_TOKENS ?? exam.first_time?.heldout_tokens_file));
    return { dev, guard, heldout, reps: exam.reps, expected: { dev: dev.reduce((n, s) => n + devRepsOf(exam, s), 0) } };
  }
  // Lineage 3+ (D40): uneven dev reps -> the core's exact expected dev count (absent in lineages 1-2: no key at all)
  if (exam.dev_reps) return { dev, guard, heldout, reps: exam.reps, expected: { dev: dev.reduce((n, s) => n + devRepsOf(exam, s), 0) } };
  return { dev, guard, heldout, reps: exam.reps };
}

/** The promotion rule: pack/promotion.json, plus (lineage 3+, exam `objective: "scenario-mean"`, D40) the core's
 * scenario-equal weighting. Without the exam key the rule is promotion.json exactly. */
export function promotionFor(exam: Pick<ExamFile, "objective" | "first_time" | "dynamics">, promotion: Record<string, unknown>): Record<string, unknown> {
  const p = exam.objective === "scenario-mean" ? { ...promotion, weighting: "scenario" } : promotion;
  const parts = partsFor(exam);   // D44: O = 1/2 K + 1/2 F with the freeze's non-inferiority tolerances
  return parts ? { ...p, parts } : p;
}

// ---------------------------------------------------------------- objective, gates

export const OBJECTIVE = `## Lineage objective (Jane, lineage 1)

Jane runs two-arm lab robots. Success is the referee's ground truth: the ball at rest in the boat (strict: and no
station disturbed by more than 3 mm). The primary score is success with the language model switched OFF: what the
robot can do on its own after Jane's night of learning (autonomy). A harness earns promotion only when the robot,
after the night that harness produced, completes more work orders without any LLM, on paired cells, by a margin the
one-sided 90 % paired bootstrap resolves; and it must not lose success with the LLM on as a backup, must not need
more LLM calls per shift, must keep the fast layer under 50 ms (p95) and must not disturb more stations.

You change how Jane learns and escalates, never what it learned: the library, its reflexes and checkers are
Jane's own output and you never write them. Every word you write into Jane's files is read by Jane on a real lab
floor; it must never mention simulation, seeds, episodes, scoring, exams or anything on the Veil's list.`;

/** The pre-registered secondary gates: pack/scoring.json (an instrument file, so it is in the exam digest). */
const SCORING = JSON.parse(readFileSync(join(PACK_DIR, "scoring.json"), "utf8")) as { gates: Record<string, number> };
export const GATES = {
  assistedDropTol: SCORING.gates.assisted_drop_tol, // L2-on success (paired cells) may not fall more than this
  strictDropTol: SCORING.gates.strict_drop_tol, // strict success may not fall more than this
  llmCallsRatio: SCORING.gates.llm_calls_ratio, // L2-on LLM calls per shift <= incumbent x ratio + slack
  llmCallsSlack: SCORING.gates.llm_calls_slack,
  l1MsP95Max: SCORING.gates.l1_ms_p95_max, // median over cells of the fast layer's p95 latency
};

/** The regression gate (lineage 3+, exam `regression_gate` + `dev_reps.regression`, D40): on the regression scenarios,
 * (cell, night) pairs the incumbent passed and the candidate failed, minus the reverse, may not exceed
 * max_lost_per_28 per 28 PLANNED cell-nights of the split (dev: 14 x 1 rep x 2 nights = 28 -> 1; held-out:
 * 14 x 4 x 2 = 112 -> 4). Cells pair by (scenario, rep), valid in both arms; nights pair by index
 * (RunScore.metrics.night_scores). A held-out run is a regression cell by metrics.regression (its id is a Vault token). */
export interface RegressionGate {
  scenarios: string[];
  maxLostPer28: number;
  /** planned regression cell-nights per split (the gate applies only to these splits) */
  planned: Partial<Record<"dev" | "heldout", number>>;
  /** D122 item 4 (exam `night_gate` only): the mean form in units of `unit` nights (2: today's scale). Per cell valid in
   * both arms, net = unit x (incumbent's mean over its m nights - candidate's mean over its n nights); `planned` counts
   * cells x unit. For n = m and 0/1 night values its verdict equals the index pairing exactly; it is defined for n != m.
   * Absent: nights pair by index (lineages 3-10). */
  unit?: number;
}

export function regressionGateFor(exam: ExamFile): RegressionGate | undefined {
  const reg = exam.dev_reps?.regression;
  if (!exam.regression_gate || !reg?.scenarios.length) return undefined;
  if ((exam as { night_gate?: unknown }).night_gate !== undefined) {   // D122 item 4: the mean form, 2-night unit
    const unit = 2;
    return { scenarios: reg.scenarios, maxLostPer28: exam.regression_gate.max_lost_per_28, unit,
      planned: { dev: reg.scenarios.length * reg.reps * unit, heldout: reg.scenarios.length * exam.reps * unit } };
  }
  const nights = exam.nights ?? 1;
  return {
    scenarios: reg.scenarios,
    maxLostPer28: exam.regression_gate.max_lost_per_28,
    planned: { dev: reg.scenarios.length * reg.reps * nights, heldout: reg.scenarios.length * exam.reps * nights },
  };
}

/** L13 (exam dynamics.regression): the DYNAMICS regression scenarios with their own allowance (scoring.md section 9:
 * counted per top-line), the exam's max_lost_per_28 (D119's 3 per 28 when the exam has none) and the static gate's
 * form (the mean form under night_gate: continuous run scores). Absent: undefined. */
export function dynRegressionGateFor(exam: ExamFile): RegressionGate | undefined {
  const reg = exam.dynamics?.regression;
  if (!dynOn(exam) || !reg?.scenarios.length) return undefined;
  const per28 = exam.regression_gate?.max_lost_per_28 ?? 3;
  const unit = (exam as { night_gate?: unknown }).night_gate !== undefined ? 2 : undefined;
  const k = unit ?? exam.nights ?? 1;
  return { scenarios: reg.scenarios, maxLostPer28: per28, ...(unit !== undefined ? { unit } : {}),
    planned: { dev: reg.scenarios.length * reg.reps * k, heldout: reg.scenarios.length * exam.reps * k } };
}

const nightScores = (r: RunScore): number[] => {
  const ns = r.metrics?.night_scores as unknown;
  return Array.isArray(ns) ? (ns as number[]) : [r.score];
};

export function regressionNet(cand: RunScore[], inc: RunScore[], g: Pick<RegressionGate, "scenarios" | "unit">) {
  const isReg = (r: RunScore) => g.scenarios.includes(r.scenarioId) || r.metrics?.regression === 1;
  const other = new Map(inc.filter((r) => r.valid && isReg(r)).map((r) => [key(r), r] as const));
  let lost = 0, won = 0, cellNights = 0;
  const lostIn = new Set<string>();
  if (g.unit !== undefined) {   // D122 item 4: the mean form (exam night_gate only)
    const u = g.unit;
    for (const r of cand.filter((x) => x.valid && isReg(x))) {
      const o = other.get(key(r));
      if (!o) continue;
      const a = nightScores(r).filter((x) => typeof x === "number"), b = nightScores(o).filter((x) => typeof x === "number");
      if (!a.length || !b.length) continue;
      const d = u * (mean(b) - mean(a));
      cellNights += u;
      if (d > 1e-12) {
        lost += d;
        lostIn.add(r.scenarioId);
      } else if (d < -1e-12) won -= d;
    }
    const rd = (x: number) => Math.round(x * 1e9) / 1e9;   // float noise of the means never decides a verdict
    return { lost: rd(lost), won: rd(won), net: rd(lost - won), cellNights, lostIn: [...lostIn].sort() };
  }
  for (const r of cand.filter((x) => x.valid && isReg(x))) {
    const o = other.get(key(r));
    if (!o) continue;
    const a = nightScores(r), b = nightScores(o);
    for (let k = 0; k < Math.min(a.length, b.length); k += 1) {
      if (a[k] === null || b[k] === null || a[k] === undefined || b[k] === undefined) continue;
      cellNights += 1;
      if (b[k] >= 1 && a[k] <= 0) {
        lost += 1;
        lostIn.add(r.scenarioId);
      } else if (a[k] >= 1 && b[k] <= 0) won += 1;
    }
  }
  return { lost, won, net: lost - won, cellNights, lostIn: [...lostIn].sort() };
}

export function regressionAllowed(g: RegressionGate, split: string): number | undefined {
  const planned = g.planned[split as "dev" | "heldout"];
  return planned === undefined ? undefined : (g.maxLostPer28 * planned) / 28;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const key = (r: RunScore) => `${r.scenarioId}#${r.rep}`;
const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : Number.NaN);
const median = (xs: number[]) => {
  if (!xs.length) return Number.NaN;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor((s.length - 1) / 2)];
};

/** Paired values of one metric: cells valid in both arms that carry it in both. */
export function pairedMetric(cand: RunScore[], inc: RunScore[], metric: string): [number[], number[]] {
  const other = new Map(inc.filter((r) => r.valid).map((r) => [key(r), r] as const));
  const a: number[] = [];
  const b: number[] = [];
  for (const r of cand.filter((x) => x.valid)) {
    const o = other.get(key(r));
    const x = num(r.metrics?.[metric]);
    const y = num(o?.metrics?.[metric]);
    if (o && x !== null && y !== null) {
      a.push(x);
      b.push(y);
    }
  }
  return [a, b];
}

/** The pre-registered secondary gates (ADOPTION-RULE.md criteria 2 and 5; the same code in selection and final).
 * `opts.regression` (lineage 3+, D40): the regression gate, on dev and held-out. */
/** D80 (lineage 5+, exam `gates.first_time_l2on`): the first-time Jev-on gate in net cells. Without it: the 0.05 drop. */
export type FtL2OnGate = { mode: "net-cells"; tol: number; min_cells: number };

export function ftL2OnGateFor(examFile: { gates?: { first_time_l2on?: Partial<FtL2OnGate> } }): FtL2OnGate | undefined {
  const g = examFile.gates?.first_time_l2on;
  if (!g) return undefined;
  if (g.mode !== "net-cells") throw new Error(`exam gates.first_time_l2on.mode ${JSON.stringify(g.mode)}: want "net-cells"`);
  return { mode: "net-cells", tol: Number(g.tol ?? 0.05), min_cells: Number(g.min_cells ?? 1) };
}

/** D105 item 2 (exam champion_repeat.gate, lineage 10+): selection also requires the candidate to pass the core's own
 * statistic (compare + selectionGate, the registered rule) against the champion scored again in the same generation
 * (evals/g<K>-champ-repeat.json, K from the candidate's run ids). D113: closed (pack/repeatgate.ts gateRows): the repeat
 * counts only with the core's arm bar (rule 2; its cells not valid replaced by the one rerun's, rule 3); a void
 * generation fails every candidate with its cause; rows it cannot find, or a short repeat with no void decided, throw
 * (rule 4: it never judges without the repeat, never skips, never falls back to the generation-0 cells). */
export function janeRepeatGate(cand: RunScore[], runDir: string | null, fromGen: number, rule: PromotionRule, exam: Pack["exam"]): string[] {
  const gen = Number(/^g(\d+)-/.exec(cand[0]?.runId ?? "")?.[1] ?? Number.NaN);
  // D113 rule 4 (jh-gate-review): a run id with no generation must not skip the comparison (it used to return [])
  if (!Number.isInteger(gen)) {
    throw new Error(`D113 rule 4: the selection gate cannot tell the generation of the candidate's rows (run id ` +
      `${JSON.stringify(cand[0]?.runId ?? null)}): it does not judge without the same-generation champion`);
  }
  if (gen < fromGen) return [];
  const got = gateRows(runDir, gen, exam);
  if ("void" in got) return [`generation ${gen} is void (D113 rule 3): ${got.void.cause}: no selection`];
  const rep = got.rows;
  try {
    const g = selectionGate(compare(cand, rep, rule), rule);
    return g.reasons.map((r) => `vs the same-generation champion (D105): ${r}`);
  } catch (e) {
    return [`vs the same-generation champion (D105): ${e instanceof Error ? e.message : String(e)}`];
  }
}

/** The champion's dir generation `gen` faced: the seed dir for g0-*, else gens/gen-K/cands/<id>. */
export function championDirOf(runDir: string, gen: number): string {
  const id = championOf(runDir, gen) ?? "";
  if (id.startsWith("g0-")) return join(runDir, "seed");
  const k = Number(/^g(\d+)-/.exec(id)?.[1] ?? 0);
  return join(runDir, "gens", `gen-${k}`, "cands", id);
}

export interface TopLineGateOpts { rule: PromotionRule; tols: TopLineTols; dynRegression?: RegressionGate;
  planned?: Record<string, string[]>; expectedHeldoutDyn?: Record<string, number> }

export function janeGate(cand: RunScore[], inc: RunScore[], context: Pick<GateContext, "split" | "phase">,
  opts: { regression?: RegressionGate; ftL2On?: FtL2OnGate; topLines?: TopLineGateOpts } = {}): string[] {
  // L13 (Amendment 8; toplines.ts): runs tagged static_known / static_first_time / dyn_known. The static half goes
  // through every gate below unchanged (in the old part names); the dynamics half has its own regression allowance
  // (per top-line) and no L2-on / LLM / latency gate (dynamics cells run L2 off only); then the per-top-line
  // non-inferiority. Untagged or known / first_time rows never reach this branch.
  if (topLineTagged(cand) || topLineTagged(inc)) {
    const { topLines, ...rest } = opts;
    if (!topLines) throw new Error("top-line parts on the runs but no top-line gate (exam dynamics): the gate does not judge");
    const reasons = janeGate(staticView(cand), staticView(inc), context, rest);   // today's gates, today's words
    const g = topLines.dynRegression;
    const allowed = g ? regressionAllowed(g, context.split) : undefined;
    if (g && allowed !== undefined) {
      const n = regressionNet(dynRuns(cand), dynRuns(inc), g);
      if (n.net > allowed) {
        reasons.push(`DYNAMICS: regression: net ${n.net} lost (${n.lost} lost, ${n.won} won) of ${n.cellNights} paired cell-nights on the ${g.scenarios.length} regression scenarios > ${allowed} allowed (${g.maxLostPer28} per 28)`);
      }
    }
    const rule = (context as Partial<GateContext>).rule ?? topLines.rule;   // the core's rule when it asks
    reasons.push(...topLineGate(cand, inc, rule, topLines.tols, context.split, topLines.expectedHeldoutDyn));
    return reasons;
  }
  // D44: with parts, every existing secondary gate is on the known part; the first-time part has the L2-on drop and
  // the LLM-calls gates (prefixed "first-time:"), on dev. Without parts (no run carries `part`) nothing changes.
  if (cand.some((r) => r.part !== undefined) || inc.some((r) => r.part !== undefined)) {
    const known = (rs: RunScore[]) => rs.filter((r) => r.part !== "first_time");
    const ft = (rs: RunScore[]) => rs.filter((r) => r.part === "first_time");
    const reasons = knownGate(known(cand), known(inc), context, opts);
    if (context.split !== "heldout") reasons.push(...l2OnGates(ft(cand), ft(inc), opts.ftL2On).map((r) => `first-time: ${r}`));
    return reasons;
  }
  return knownGate(cand, inc, context, opts);
}

function l2OnGates(cand: RunScore[], inc: RunScore[], netCells?: FtL2OnGate): string[] {
  const reasons: string[] = [];
  const [oa, ob] = pairedMetric(cand, inc, "success_on");
  if (oa.length && netCells) {   // D80: net cells lost (each cell's value: its mean over the nights) vs max(min, tol x n)
    const lost = oa.length * (mean(ob) - mean(oa));
    const allowed = Math.max(netCells.min_cells, netCells.tol * oa.length);
    if (lost > allowed + 1e-9) {
      reasons.push(`L2-on success ${mean(oa).toFixed(3)} < ${mean(ob).toFixed(3)}: net ${lost.toFixed(1)} cells lost of ${oa.length} paired cells > ${allowed.toFixed(1)} allowed`);
    }
  } else if (oa.length && mean(oa) < mean(ob) - GATES.assistedDropTol) {
    reasons.push(`L2-on success ${mean(oa).toFixed(3)} < ${mean(ob).toFixed(3)} - ${GATES.assistedDropTol} (${oa.length} paired cells)`);
  }
  const [ca, cb] = pairedMetric(cand, inc, "llm_calls_on");
  if (ca.length && mean(ca) > mean(cb) * GATES.llmCallsRatio + GATES.llmCallsSlack) {
    reasons.push(`LLM calls/shift ${mean(ca).toFixed(2)} > ${mean(cb).toFixed(2)} x ${GATES.llmCallsRatio} + ${GATES.llmCallsSlack}`);
  }
  return reasons;
}

function knownGate(cand: RunScore[], inc: RunScore[], context: Pick<GateContext, "split" | "phase">,
  opts: { regression?: RegressionGate } = {}): string[] {
  const reasons: string[] = [];
  const allowed = opts.regression ? regressionAllowed(opts.regression, context.split) : undefined;
  if (opts.regression && allowed !== undefined) {
    const n = regressionNet(cand, inc, opts.regression);
    if (n.net > allowed) {
      reasons.push(`regression: net ${n.net} lost (${n.lost} lost, ${n.won} won) of ${n.cellNights} paired cell-nights on the ${opts.regression.scenarios.length} regression scenarios > ${allowed} allowed (${opts.regression.maxLostPer28} per 28)`);
    }
  }
  const [sa, sb] = pairedMetric(cand, inc, "strict");
  if (sa.length && mean(sa) < mean(sb) - GATES.strictDropTol) {
    reasons.push(`strict success ${mean(sa).toFixed(3)} < ${mean(sb).toFixed(3)} - ${GATES.strictDropTol} (${sa.length} paired cells)`);
  }
  if (context.split === "heldout") return reasons; // held-out runs are L2 off only: strict is the secondary there
  const [oa, ob] = pairedMetric(cand, inc, "success_on");
  if (oa.length && mean(oa) < mean(ob) - GATES.assistedDropTol) {
    reasons.push(`L2-on success ${mean(oa).toFixed(3)} < ${mean(ob).toFixed(3)} - ${GATES.assistedDropTol} (${oa.length} paired cells)`);
  }
  const [ca, cb] = pairedMetric(cand, inc, "llm_calls_on");
  if (ca.length && mean(ca) > mean(cb) * GATES.llmCallsRatio + GATES.llmCallsSlack) {
    reasons.push(`LLM calls/shift ${mean(ca).toFixed(2)} > ${mean(cb).toFixed(2)} x ${GATES.llmCallsRatio} + ${GATES.llmCallsSlack}`);
  }
  const lat = cand.filter((r) => r.valid).map((r) => num(r.metrics?.l1_ms_p95)).filter((x): x is number => x !== null);
  if (lat.length && median(lat) > GATES.l1MsP95Max) reasons.push(`fast layer p95 ${median(lat).toFixed(1)} ms > ${GATES.l1MsP95Max} ms`);
  return reasons;
}

// ---------------------------------------------------------------- the Veil on candidates

function loadVocabulary(): RegExp[] {
  const text = readFileSync(join(REPO, "veil/vocabulary.txt"), "utf8");
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("#"))
    .map((l) => new RegExp(l, "gi"));
}

function loadAllow(): [string, string][] {
  const p = join(REPO, "veil/allow.txt");
  if (!existsSync(p)) return [];
  return readFileSync(p, "utf8")
    .split("\n")
    .filter((l) => l.trim() && !l.trimStart().startsWith("#") && l.includes("\t"))
    .map((l) => {
      const i = l.indexOf("\t");
      return [l.slice(0, i), l.slice(i + 1).trim()] as [string, string];
    });
}

/** Veil hits in one Jane-facing file (path relative to the repo, e.g. jane/settings.json). */
export function veilHits(repoPath: string, text: string): string[] {
  let t = text;
  for (const [prefix, phrase] of loadAllow()) {
    if (repoPath.startsWith(prefix)) t = t.replace(new RegExp(phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), "");
  }
  const hits: string[] = [];
  const lines = t.split("\n");
  for (const re of loadVocabulary()) {
    lines.forEach((line, i) => {
      for (const m of line.matchAll(re)) hits.push(`${repoPath}:${i + 1}: "${m[0]}" is on the Veil's list (Jane reads this file)`);
    });
  }
  return hits;
}

const BOUNDS: Record<string, Record<string, [number, number]>> = {
  "settings.json": {
    escalate_below: [0.2, 0.9],
    max_calls_per_shift: [0, 20],
    timeout_s: [5, 120],
    max_images: [1, 3],
    image_side: [256, 1024],
  },
  "skills/crystallizer/recipe.json": {
    night_max_min: [30, 240],
    max_rehearsals: [1, 5],
    max_cells: [21, 168],
    // D53 (lineage 4+, exam night.gpu_train): recipe `gpu_train.max_jobs` / `gpu_train.job_max_min` (night/gpu.py
    // RECIPE_KNOBS); the exam's per-job and per-night caps always win
    max_jobs: [0, 8],
    job_max_min: [5, 120],
  },
};

function walkNumbers(obj: unknown, path: string, out: [string, number][]): void {
  if (typeof obj === "number") out.push([path, obj]);
  else if (Array.isArray(obj)) obj.forEach((v, i) => walkNumbers(v, `${path}[${i}]`, out));
  else if (obj && typeof obj === "object") for (const [k, v] of Object.entries(obj)) walkNumbers(v, path ? `${path}.${k}` : k, out);
}

/** Content checks on a candidate: Veil vocabulary on every Jane-facing file, JSON shape and bounds, no sealed seeds. */
/** D28: candidate ids minus those whose round wrote rounds/<id>/no-change.json (the screen's only filter). */
export function dropNoChange(runDir: string, ids: string[]): string[] {
  // D59: a candidate whose learned-skill training job failed or overran (rounds/<id>/<skill>-invalid.json) is invalid:
  // it ran no day, night or dev and is never scored (the file exists only in a lineage whose exam has the skill key)
  return ids.filter((id) => !existsSync(join(runDir, "rounds", id, "no-change.json")) &&
    !Object.keys(SKILL_CONFIGS).some((k) => existsSync(join(runDir, "rounds", id, `${k}-invalid.json`))));
}

// ---------------------------------------------------------------- D51: generations worth running (the operator, Nov 18)
// From lineage 3 gen 1 on, the three candidates of a generation are materially different from each other and from
// every earlier candidate, and big enough to beat the MDE. Drafting rules, not instrument: nothing here is in the exam
// digest (that hashes the exam, the instrument domains and the frozen files). The lint sends a violation back to the
// drafter's repair round; the dossier lists what was tried and the MDE.
export const NOVELTY_FROM_LINEAGE = 3;
export const NEAR_DUPLICATE_JACCARD = 0.5;
const DAY_FILES = ["skills/realtime/SKILL.md", "settings.json"];
const NIGHT_FILES = ["skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json"];

/** The lineage number of an exam file path (pack/exams/lineage-N.json), else null (pack/exam.json: lineage 1). */
export function examLineage(path: string = EXAM_PATH): number | null {
  const m = /lineage-(\d+)\.json$/.exec(path);
  return m ? Number(m[1]) : null;
}

export const noveltyOn = (path: string = EXAM_PATH): boolean => (examLineage(path) ?? 1) >= NOVELTY_FROM_LINEAGE;

const normLines = (text: string): string[] =>
  text.split("\n").map((l) => l.trim().replace(/\s+/g, " ").toLowerCase()).filter((l) => l.length > 0);

/** The lines a candidate adds or removes against a base, per file ("<file>:+<line>" / "<file>:-<line>"). */
export function changeSet(files: Files, base: Files): Set<string> {
  const out = new Set<string>();
  for (const path of new Set([...Object.keys(files), ...Object.keys(base)])) {
    if (!(path in files)) continue;   // a file the candidate does not carry is the base's (unchanged)
    const a = normLines(files[path] ?? "");
    const b = normLines(base[path] ?? "");
    const sa = new Set(a);
    const sb = new Set(b);
    for (const x of sa) if (!sb.has(x)) out.add(`${path}:+${x}`);
    for (const x of sb) if (!sa.has(x)) out.add(`${path}:-${x}`);
  }
  return out;
}

export function jaccard(a: Set<string>, b: Set<string>): number {
  if (a.size === 0 && b.size === 0) return 1;
  let inter = 0;
  for (const x of a) if (b.has(x)) inter += 1;
  return inter / (a.size + b.size - inter);
}

/** The learned skills (D59, D61) whose config a change touches. */
export function skillsTouched(change: Set<string>): string[] {
  const files = new Set([...change].map((x) => x.slice(0, x.indexOf(":"))));
  return Object.entries(SKILL_CONFIGS).filter(([, f]) => files.has(f)).map(([k]) => k);
}

/** day (realtime skill / settings), night (crystallizer skill / recipe) or both, by the files a change touches; a
 * learned skill's name (D59 "vla", D61 "vlm") when it touches only that skill's config; "combo" (D62) when it touches
 * a skill's config and anything else (another skill's config or harness files). */
export function layerOf(change: Set<string>): string {
  const files = new Set([...change].map((x) => x.slice(0, x.indexOf(":"))));
  // D78: the start library is its own layer; chosen together with anything else, the candidate is a combination
  if (files.has(START_LIBRARY)) return files.size === 1 ? "start-library" : "combo";
  const sk = skillsTouched(change);
  if (sk.length) return sk.length === 1 && files.size === 1 ? sk[0] : "combo";
  const day = DAY_FILES.some((f) => files.has(f));
  const night = NIGHT_FILES.some((f) => files.has(f));
  return day && night ? "both" : day ? "day" : night ? "night" : "none";
}

export interface PriorCandidate {
  id: string; label: string; lineage: string; gen: number; files: Files;
  /** The harness it was drafted against (its lineage's seed/; promotions there change later bases only slightly). */
  base?: Files;
  verdict?: string; delta?: number;
  /** D62 addendum (Nov 20): the earlier candidates / components it declared it stacks (candidate.json `combines`) */
  combines?: string[];
  /** D92 addendum 2: the carried candidate it merged onto its champion (candidate.json `merges`) */
  merges?: string;
}

function readTree(dir: string, root = dir): Files {
  const out: Files = {};
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) Object.assign(out, readTree(p, root));
    else if (e.name !== "candidate.json") out[p.slice(root.length + 1)] = readFileSync(p, "utf8");
  }
  return out;
}

/** Every candidate drafted in the lineage run dirs under `runsRoot` (runs/lineage-N/gens/gen-G/cands/<id>/), with the
 * core's verdict from that lineage's state.json memory. Smoke and rehearsal runs are not lineages and are skipped. */
export function priorCandidates(runsRoot: string = process.env.JH_RUNS ?? "/data/jane-hegemon/runs"): PriorCandidate[] {
  const out: PriorCandidate[] = [];
  if (!existsSync(runsRoot)) return out;
  for (const lin of readdirSync(runsRoot).filter((d) => /^lineage-\d+$/.test(d)).sort()) {
    const gens = join(runsRoot, lin, "gens");
    if (!existsSync(gens)) continue;
    const mem = new Map<string, { verdict?: string; delta?: number }>();
    const seedDir = join(runsRoot, lin, "seed");
    const base = existsSync(seedDir) ? readTree(seedDir) : undefined;
    try {
      const st = JSON.parse(readFileSync(join(runsRoot, lin, "state.json"), "utf8")) as { memory?: { id: string; verdict?: string; delta?: number }[] };
      for (const m of st.memory ?? []) mem.set(m.id, { verdict: m.verdict, delta: m.delta });
    } catch {
      // a lineage without state yet
    }
    for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d))) {
      const cands = join(gens, g, "cands");
      if (!existsSync(cands)) continue;
      for (const id of readdirSync(cands)) {
        const dir = join(cands, id);
        try {
          const meta = JSON.parse(readFileSync(join(dir, "candidate.json"), "utf8")) as { label?: string; combines?: unknown; merges?: unknown };
          const combines = Array.isArray(meta.combines) && meta.combines.every((x) => typeof x === "string") ? meta.combines as string[] : undefined;
          const merges = typeof meta.merges === "string" && meta.merges.trim() ? meta.merges.trim() : undefined;
          // R7 (D133): a ruling's withhold_label: the novelty table, the component ledger (its path) and every message
          // built from this list name it "withdrawn candidate (<id>)"
          const shown = shownLabel(join(runsRoot, lin), id, String(meta.label ?? id));
          out.push({ id, label: shown === WITHHELD_LABEL ? `${WITHHELD_LABEL} (${id})` : shown, lineage: lin, gen: Number(g.slice(4)), files: readTree(dir), base, ...mem.get(id),
            ...(combines?.length ? { combines } : {}), ...(merges ? { merges } : {}) });
        } catch {
          // a half-written candidate dir: not a prior candidate
        }
      }
    }
  }
  return out;
}

/** The drafting rules a harness candidate must meet (D51); [] when it does. `sameDraft`: the changes of this
 * generation's candidates already accepted. */
export function noveltyProblems(files: Files, champion: Files, prior: PriorCandidate[], sameDraft: Set<string>[] = [],
  opts: { vlaPerGen?: number; perGen?: Record<string, number>; novel?: NovelExemption; untested?: Set<string>;
    comboSlot?: boolean; baseLines?: Set<string> } = {}): string[] {
  const change = changeSet(files, champion);
  if (change.size === 0) return ["D51: the candidate changes nothing against the champion"];
  const problems: string[] = [];
  // the base to stack on (overseer, Nov 19): its lines are shared by design; the near-duplicate checks compare what each
  // candidate adds on top of them. Without a base (opts.baseLines empty or absent) every set is unchanged
  const base = opts.baseLines?.size ? opts.baseLines : undefined;
  const own = (x: Set<string>) => (base ? new Set([...x].filter((l) => !base.has(l))) : x);
  const mine = own(change);
  if (base && mine.size === 0) {
    return ["D51: the candidate is only the base's lines (the base is measured already): stack one more mechanism on it"];
  }
  const touched = new Set([...change].map((x) => x.slice(0, x.indexOf(":"))));
  // D59/D61: a candidate that changes a learned skill's config trains a model; that JSON is not a knob change. Each
  // skill: at most its exam per_gen candidates (combinations included, D62) per generation.
  const sk = skillsTouched(change);
  for (const k of sk) {
    const perGen = opts.perGen?.[k] ?? (k === "vla" ? opts.vlaPerGen : undefined) ?? 1;
    const already = sameDraft.filter((o) => skillsTouched(o).includes(k)).length;
    if (already >= perGen) {
      problems.push(`D59: at most ${perGen} candidate${perGen === 1 ? "" : "s"} per generation may change ${SKILL_CONFIGS[k]} ` +
        "(it trains a model); this generation already has one: change something else instead");
    }
  }
  if (!sk.length && touched.has(START_LIBRARY) && [...touched].every((f) => f.endsWith(".json"))) {
    problems.push("D78: a candidate that only chooses a start library is the one the operator puts in itself (once a " +
      "lineage, never drafted); a drafted candidate may carry start-library.json only together with a change to how Jane " +
      "decides or learns (a skill)");
  } else if (!sk.length && [...touched].every((f) => f.endsWith(".json"))) {
    problems.push(`D51: a JSON-knob-only change (${[...touched].join(", ")}) is too small to be detectable: lineages 1-2 knob ` +
      "candidates never moved dev beyond noise. Change how Jane decides or learns (a skill), or add a learned model, " +
      "and move the knobs it needs with it");
  }
  // D62: a combination of earlier components, or an ablation of a combination, shares lines with earlier candidates
  // by design: it is novel (the component ledger says what it stacks)
  for (const p of opts.novel?.exemptPrior ? [] : prior.filter((x) => !opts.untested?.has(x.id))) {
    const j = jaccard(mine, own(changeSet(p.files, p.base ?? champion)));
    if (j >= NEAR_DUPLICATE_JACCARD) {
      problems.push(`D51: near-duplicate of an earlier candidate "${p.label}" (${p.lineage} gen ${p.gen}, ${p.id}): ` +
        `${Math.round(j * 100)}% of the changed lines are the same. Draft a different mechanism`);
      break;
    }
  }
  sameDraft.forEach((other, i) => {
    if (opts.novel?.exemptSameDraft.includes(i)) return;   // D62: this generation's combination and its ablation
    const j = jaccard(mine, own(other));
    if (j >= NEAR_DUPLICATE_JACCARD) problems.push(`D51: near-duplicate of this generation's candidate #${i + 1} (${Math.round(j * 100)}% of the changed lines)`);
  });
  const layer = layerOf(change);
  // D62: a combination's layer is its components'; it and an ablation are exempt from the third-same-layer rule (the
  // promising components decide where a stack lands), and still count as their layer for the others. So is the slot that
  // D62 asks to be the combination (opts.comboSlot): the components' layer decides it, not the balance rule
  if (!opts.novel && !opts.comboSlot && sameDraft.length >= 2 && layer !== "both" && sameDraft.every((o) => layerOf(o) === layer)) {
    problems.push(`D51: this generation's other candidates are already all ${layer}-side; this one must change the ` +
      `${layer === "day" ? "night (crystallizer skill / recipe, or a learned model the night trains)" : "day (realtime skill + the settings that make Jane be asked)"} layer`);
  }
  return problems;
}

const DRAFT_WINDOW_MS = 30 * 60 * 1000;
let draftSeen: { at: number; champion: string; changes: Set<string>[]; kinds: (Classification | undefined)[]; comboMisses: number;
  fCands: boolean[]; fMisses: number } =
  { at: 0, champion: "", changes: [], kinds: [], comboMisses: 0, fCands: [], fMisses: 0 };

/** D62 never fails a generation closed (L3 gen 2, Nov 19: the drafter's stacks were not recognized twice, then the
 * balance rule refused the night-side slot and authoring failed closed): after this many refused attempts at the
 * combination slot in one draft, the requirement is waived for that draft (recorded in the problems-free result's log). */
export const COMBO_MISSES_MAX = 2;

/** The drafter's line for the `combines` manifest field (D62 addendum, Nov 20). */
export const COMBINES_FIELD_DOC = "only for a combination (D62): a JSON list of the earlier candidates whose mechanisms it " +
  "stacks, as candidate ids (e.g. g1-541bb9b9c2523d11) or component ids from the dossier's component ledger " +
  "(l<lineage>/g<gen>/<label>/<area>), at least two candidates. For each one, change at least one of the files its " +
  "components changed; rewording and merging their lines is fine. Leave the field out for a new mechanism.";

/** era2-l11-gate-fix (D122 item 2, exam candidates_tested only): the drafter names the candidate it wants tested first in
 * an explicit field; labels never rank. Veil-clean (pack/test/queue.test.ts). */
export const FIRST_CHOICE_FIELD_DOC = "names the ONE candidate tested in this generation: yes on that candidate of yours, " +
  "or, to test a queued idea instead, its label exactly as the queue lists it (on any one of your candidates). Set it once. " +
  "Without it your first candidate is tested; every other one waits in the queue.";
/** Does a candidate.json declare the drafter's first choice (first_choice: yes / true)? */
export const firstChoiceOf = (meta: { first_choice?: unknown } | null | undefined): boolean =>
  meta?.first_choice === true || (typeof meta?.first_choice === "string" && /^(yes|true|1|first)$/i.test(meta.first_choice.trim()));

/** Which candidate a generation tests (D122 item 2; Hegemon's ruling of Nov 24 ~22:30Z, exam candidates_tested only).
 * `own`: the drafter's new drafts in its listing order, each with its raw first_choice value; `queued`: the ideas carried
 * from the queue into this generation, oldest first. The drafter names ONE: yes on a draft of its own, or a queued (or its
 * own) label in the field of any one draft. Named none or an invalid one: its first new draft; no valid new draft: the
 * oldest queued. A label matches with or without the carried- prefix, case and outer space ignored; a label two ideas
 * share is invalid. `fallback` says why the drafter's choice was not taken (null when it was). */
export interface FirstChoice { id: string; from: "new" | "queued" | "required"; named: unknown; fallback: string | null }
export function resolveFirstChoice(own: { id: string; label: string; first_choice?: unknown }[],
  queued: { id: string; label: string }[]): FirstChoice | null {
  const norm = (s: string) => s.trim().replace(/^["']|["']$/g, "").trim().toLowerCase().replace(/^(carried-)+/, "");
  const said = own.filter((c) => c.first_choice !== undefined && c.first_choice !== null && c.first_choice !== false &&
    !(typeof c.first_choice === "string" && /^(no|false|0|)$/i.test(c.first_choice.trim())));
  const targets = new Set<string>();
  const bad: string[] = [];
  for (const c of said) {
    if (firstChoiceOf(c)) { targets.add(c.id); continue; }
    const v = typeof c.first_choice === "string" ? norm(c.first_choice) : "";
    const hit = v ? [...queued, ...own].filter((x) => norm(x.label) === v) : [];
    if (hit.length === 1) targets.add(hit[0].id);
    else bad.push(`${JSON.stringify(c.first_choice)} ${hit.length ? `names ${hit.length} candidates` : "names no candidate of this generation"}`);
  }
  const named = said.length === 1 ? said[0].first_choice : said.length ? said.map((c) => c.first_choice) : null;
  if (said.length && !bad.length && targets.size === 1) {
    const id = [...targets][0];
    return { id, from: own.some((c) => c.id === id) ? "new" : "queued", named, fallback: null };
  }
  const why = !said.length ? "the drafter named no first_choice" : bad.length ? `invalid first_choice: ${bad.join("; ")}`
    : `first_choice names ${targets.size} different candidates`;
  if (own.length) return { id: own[0].id, from: "new", named, fallback: `${why}: its first new draft` };
  if (queued.length) return { id: queued[0].id, from: "queued", named, fallback: `${why}; no valid new draft: the oldest queued idea` };
  return null;
}

/** D62: what the D51 near-duplicate checks skip for a combination or an ablation (indices into this draft). */
export interface NovelExemption { kind: "combination" | "ablation"; exemptPrior: boolean; exemptSameDraft: number[] }

export function novelExemption(cls: Classification | undefined, sameDraft: (Classification | undefined)[]): NovelExemption | undefined {
  if (!cls || cls.kind === "new") return undefined;
  const exemptSameDraft: number[] = [];
  sameDraft.forEach((o, i) => {
    if (!o) return;
    // an ablation and the combination it ablates, in either order (one component apart)
    const sub = (a: string[], b: string[]) => b.length - a.length === 1 && a.length > 0 && a.every((x) => b.includes(x));
    if (cls.of === `#${i + 1}` || sub(o.components, cls.components) || sub(cls.components, o.components)) exemptSameDraft.push(i);
  });
  return { kind: cls.kind, exemptPrior: true, exemptSameDraft };
}

/** D62: how many candidates this process drafts a generation (lineage.sh --candidates; core cli argv), default 3. */
export function draftCount(argv: string[] = process.argv, env: NodeJS.ProcessEnv = process.env): number {
  const fromEnv = Number(env.JH_CANDIDATES);
  if (Number.isInteger(fromEnv) && fromEnv > 0) return fromEnv;
  const i = argv.indexOf("--candidates");
  const fromArgv = i >= 0 ? Number(argv[i + 1]) : Number.NaN;
  return Number.isInteger(fromArgv) && fromArgv > 0 ? fromArgv : 3;
}

/** D51 lint for one drafted candidate; remembers the accepted ones of the current draft (one process drafts one
 * generation at a time; a draft older than 30 min or against another champion starts a new set).
 * D62 (`opts.ledger`): a combination or ablation of earlier components is novel, and once all but one of this
 * generation's `count` candidates are accepted without a combination, the last one must be a combination when the
 * ledger has >= 2 promising components from >= 2 candidates. A ledger that cannot be built fails open (D51 only). */
export function noveltyLint(files: Files, champion: Files, prior: () => PriorCandidate[] = () => priorCandidates(), now = Date.now(),
  opts: { vlaPerGen?: number; perGen?: Record<string, number>; ledger?: () => Ledger | undefined; allowed?: string[]; count?: number;
    commit?: boolean; firstTime?: boolean; required?: boolean; requiredF?: boolean; declared?: unknown;
    /** D92 addendum 2: the manifest's `merges` declaration (core Pack.draftFields) */
    merges?: unknown;
    /** internal (the merge gate's look at a refused slot): no merge gate, no slot-count steering, nothing committed */
    probe?: boolean;
    /** D104: the exam's start libraries (a base the seed library already contains is no base) */
    startKey?: StartLibraryKey;
    /** D122 (exam ledger_base_in_champion): nor a base the champion already contains */
    baseInChampion?: boolean;
    /** Hegemon's ruling 2 (exam candidates_tested): the previous lineage's never-tested ideas (priorIdeaIds), which a
     * re-draft may repeat */
    neverTested?: Set<string> } = {}): string[] {
  const champ = championDigest(champion);
  if (now - draftSeen.at > DRAFT_WINDOW_MS || draftSeen.champion !== champ) {
    draftSeen = { at: now, champion: champ, changes: [], kinds: [], comboMisses: 0, fCands: [], fMisses: 0 };
    // D78/D92: the generation's required candidates stay in it however long the drafter takes (linted before the drafter)
    if (requiredSeen?.champion === champ) {
      draftSeen = { ...draftSeen, changes: requiredSeen.entries.map((e) => e.change), kinds: requiredSeen.entries.map((e) => e.kind),
        fCands: requiredSeen.entries.map((e) => e.f) };
    }
  }
  // D92 addendum 2 (overseer, Nov 22): a carried candidate that conflicts with the champion is the drafter's merge slot.
  // Until the merge is accepted no other drafted slot is; the merge itself is checked as a merge (mergeProblems), never
  // by D51 / D62 / D75 / first-time steering. null: no merge slot here, or it is settled (accepted or waived)
  if (!opts.required && !opts.probe) {
    const gate = mergeGate(files, champion, champ, prior, now, opts);
    if (gate !== null) return gate;
  }
  let led: Ledger | undefined;
  let cls: Classification | undefined;
  try {
    led = opts.ledger?.();
    cls = led ? classify(files, champion, led.components, draftSeen.kinds) : undefined;
  } catch {
    led = undefined;
    cls = undefined;
  }
  // D62 addendum (overseer, Nov 20): a combination declared by reference (the manifest's `combines`), checked against
  // the ledger (named candidates exist; the draft changes a file each one's components changed). A verbatim ablation
  // stays an ablation; a bad declaration goes back for repair, waived like the combination slot after COMBO_MISSES_MAX
  let declProblems: string[] = [];
  if (opts.declared !== undefined && led && !opts.required) {
    try {
      const dec = declaredCombination(opts.declared, files, champion, led.components);
      if (dec.cls) {
        const need0 = combinationNeed(led, champion, opts.allowed);
        const prom = need0 ? new Set(need0.components.map((c) => c.candidate)) : undefined;
        const n = prom ? dec.candidates.filter((c) => prom.has(c)).length : 2;
        if (n < 2) declProblems = [`combines names ${dec.candidates.length} earlier candidate(s), ${n} of them with promising ` +
          "components: a D62 combination stacks promising components of at least two candidates (the dossier's list)"];
        else if (cls?.kind !== "ablation") cls = dec.cls;
      } else declProblems = dec.problems;
    } catch {
      declProblems = [];   // fails open: the verbatim classification stands
    }
  }
  // D78: the operator's required candidate (pack requiredDrafts; the lint exempts exactly it, matched by takeRequired):
  // no D51 / D62 / D75 / first-time refusal applies to it; it joins this draft's set as the generation's F candidate,
  // so the drafter's slots are counted and checked against it. D92: a carried candidate likewise, an F candidate only
  // when fTarget says so (opts.requiredF)
  if (opts.required) {
    if (opts.commit !== false) {
      const change = changeSet(files, champion);
      const f = opts.requiredF ?? true;
      draftSeen = { ...draftSeen, at: now, changes: [...draftSeen.changes, change], kinds: [...draftSeen.kinds, cls],
        fCands: [...draftSeen.fCands, f] };
      requiredSeen = { champion: champ, entries: [...(requiredSeen?.champion === champ ? requiredSeen.entries : []), { change, kind: cls, f }] };
    }
    return [];
  }
  // D62: is this the slot that must be the combination (the last one, none accepted yet, a need exists)?
  let need: ReturnType<typeof combinationNeed> = null;
  const lastSlot = !opts.probe && led && cls?.kind !== "combination" && !draftSeen.kinds.some((k) => k?.kind === "combination") &&
    draftSeen.changes.length >= (opts.count ?? 3) - 1;
  if (lastSlot && led) {
    try {
      need = combinationNeed(led, champion, opts.allowed);
    } catch {
      need = null;
    }
  }
  const waived = need !== null && draftSeen.comboMisses >= COMBO_MISSES_MAX;
  const pri = prior();
  let baseLines: Set<string> | undefined;
  try {
    // the base to stack on (overseer, Nov 19); fails open to none. D104: never a base the seed library already contains
    let skip = led && opts.startKey ? containedBases(led, pri, opts.startKey, seedLibraryDir()).skip : undefined;
    if (led && opts.baseInChampion) {   // D122 (exam ledger_base_in_champion): nor one the champion already contains
      skip = new Set([...(skip ?? []), ...championContainedBases(led, pri, champion, skip, championChainIds(lastSeedRunDir())).skip]);
    }
    baseLines = stackBaseLines(led, pri, champion, skip);
  } catch {
    baseLines = undefined;
  }
  const problems = noveltyProblems(files, champion, pri, draftSeen.changes,
    { vlaPerGen: opts.vlaPerGen, perGen: opts.perGen, novel: novelExemption(cls, draftSeen.kinds), comboSlot: need !== null, baseLines,
      // a candidate whose nights were cut off before any rehearsal finished was never measured: carrying it again is no
      // near-duplicate (Hegemon, Nov 18). D92: nor is a rig-voided one the operator ruled to carry. R3 (D133): nor any
      // voided round or a candidate of a void generation (a void result measured nothing)
      untested: new Set([...(led?.candidates ?? []).filter((c) => c.effect.status === "not-measured").map((c) => c.id),
        ...carryRuled(pri), ...voidedRounds(pri), ...(opts.neverTested ?? [])]) });
  // first-time steering (overseer, Nov 19): one F candidate a generation (lineages with first-time tasks); the last slot
  // is sent back once none is, and the requirement is waived after F_MISSES_MAX refused attempts in a draft
  const isF = fTarget(files, champion);
  if (problems.length === 0 && !opts.probe && opts.firstTime && !isF && !draftSeen.fCands.some(Boolean) &&
    draftSeen.changes.length >= (opts.count ?? 3) - 1) {
    if (draftSeen.fMisses < F_MISSES_MAX) {
      problems.push(F_NEED_MESSAGE);
      draftSeen.fMisses += 1;
    } else {
      console.error(`first-time steering waived for this draft after ${draftSeen.fMisses} refused attempts`);
    }
  }
  if (declProblems.length > 0) {
    if (draftSeen.comboMisses < COMBO_MISSES_MAX) {
      problems.push(...declProblems.map((x) => `D62: ${x}`));
      draftSeen.comboMisses += 1;
    } else {
      console.error(`D62: the combines declaration is ignored for this draft after ${draftSeen.comboMisses} refused attempts ` +
        `(${declProblems.join("; ")})`);
    }
  }
  if (problems.length === 0 && need && !waived) {
    problems.push(need.message);
    draftSeen.comboMisses += 1;
  } else if (problems.length === 0 && need && waived) {
    console.error(`D62: combination requirement waived for this draft after ${draftSeen.comboMisses} refused attempts ` +
      "(the drafter's stacks were not recognized); the slot is accepted as a new candidate");
  }
  if (problems.length === 0 && opts.commit !== false) {
    draftSeen = { ...draftSeen, at: now, changes: [...draftSeen.changes, changeSet(files, champion)], kinds: [...draftSeen.kinds, cls],
      fCands: [...draftSeen.fCands, isF] };
  }
  return problems;
}

/** D92: the prior candidates whose round was voided with a carry ruling (rounds/<id>/instrument-void.json `carry`):
 * never measured, so a drafter's own build of the mechanism is no near-duplicate of them (a copy of the carried
 * candidate still is: it is in this draft's set). Fails open to none. */
export function carryRuled(prior: PriorCandidate[], runsRoot: string = process.env.JH_RUNS ?? "/data/jane-hegemon/runs"): string[] {
  const out: string[] = [];
  for (const p of prior) {
    const v = join(runsRoot, p.lineage, "rounds", p.id, "instrument-void.json");
    try {
      if (existsSync(v) && (JSON.parse(readFileSync(v, "utf8")) as { carry?: unknown }).carry) out.push(p.id);
    } catch {
      // not a ruling
    }
  }
  return out;
}

/** R3 (D133): the prior candidates whose round was voided: an instrument-void ruling (rounds/<id>/instrument-void.json,
 * with or without a carry) or a void generation (gens/gen-K/record.json `void`, gens/gen-K/void.json `void: true`). A void
 * result measured nothing, so a faithful re-draft of the mechanism is no near-duplicate. */
export function voidedRounds(prior: PriorCandidate[], runsRoot: string = process.env.JH_RUNS ?? "/data/jane-hegemon/runs"): string[] {
  const readJ = (p: string): Record<string, unknown> | null => {
    try {
      return JSON.parse(readFileSync(p, "utf8")) as Record<string, unknown>;
    } catch {
      return null;
    }
  };
  return prior.filter((p) => {
    if (existsSync(join(runsRoot, p.lineage, "rounds", p.id, "instrument-void.json"))) return true;
    const g = join(runsRoot, p.lineage, "gens", `gen-${p.gen}`);
    return Boolean(readJ(join(g, "record.json"))?.void) || readJ(join(g, "void.json"))?.void === true;
  }).map((p) => p.id);
}

const championDigest = (champion: Files): string => createHash("sha256").update(JSON.stringify(Object.entries(champion).sort())).digest("hex");

// ---------------------------------------------------------------- D78: the required start-library candidate

/** A required candidate requiredDrafts handed the core (D78's start library, D92's carries), until the lint has seen it
 * once (the exemption is for exactly that candidate: the same champion and exactly the same changed files and bytes;
 * for the start library: start-library.json alone). */
export interface RequiredPending { champion: string; diff: Files; kind: "start-library" | "carry" | "null" | "required"; label: string }
let requiredPending: RequiredPending[] = [];
/** The required candidates the lint accepted this generation (kept in the draft's set across the draft window). */
let requiredSeen: { champion: string; entries: { change: Set<string>; kind: Classification | undefined; f: boolean }[] } | null = null;

/** The files of `files` that differ from the champion's (what the core keeps of a required draft). */
const diffOf = (files: Files, champion: Files): Files => Object.fromEntries(Object.entries(files).filter(([p, t]) => champion[p] !== t));

/** Hand the lint one required candidate (requiredDrafts does, per draft it returns). */
export function pendRequired(kind: RequiredPending["kind"], label: string, files: Files, champion: Files): void {
  requiredPending.push({ champion: championDigest(champion), diff: diffOf(files, champion), kind, label });
}

/** The pending required candidate these files are exactly (then cleared: each is exempt once), or null. */
export function takeRequiredDraft(files: Files, champion: Files): RequiredPending | null {
  if (requiredPending.length === 0) return null;
  const champ = championDigest(champion);
  const changed = Object.keys(files).filter((f) => files[f] !== champion[f]);
  const i = requiredPending.findIndex((p) => p.champion === champ && Object.keys(p.diff).length === changed.length &&
    changed.every((f) => f in p.diff && p.diff[f] === files[f]));
  if (i < 0) return null;
  return requiredPending.splice(i, 1)[0];
}

/** True once, for a candidate requiredDrafts returned (then cleared): the lint exempts exactly it. */
export function takeRequired(files: Files, champion: Files): boolean {
  return takeRequiredDraft(files, champion) !== null;
}

export function _resetRequired(): void {
  requiredPending = [];
  requiredSeen = null;
  mergeSlot = null;
}

/** D120 addendum / D122 (exam key `null_candidate` {from_gen}, lineage 11+): the null candidate, a required draft first
 * in every generation from from_gen. The core refuses a draft that changes no file (hegemon core/fairness.ts
 * assertDomainFiles "candidate changes no files"; the core is read-only), so the null is the champion's files with ONE
 * byte more: a trailing newline on settings.json, whose JSON content is identical (D120's route for lineage 10, made
 * deterministic). The pack knows its id from the core's gens/gen-K/required.json (label NULL_LABEL, kept). Its round gets
 * its own day and nights (rounds/<id>/null-candidate.json, stage/round.py) and is never screened as "no change" (D28).
 * Under `night_gate` its nights join the baseline and it is never a candidate. */
export const NULL_FILE = "settings.json";
/** The null's files against the champion's: settings.json plus one trailing newline (JSON.parse-equal). */
export function nullFiles(champion: Files): Files {
  const t = champion[NULL_FILE];
  if (typeof t !== "string") throw new Error(`D122 null candidate: the champion has no ${NULL_FILE}`);
  JSON.parse(t);   // a champion whose settings.json is not JSON: fail loudly, never a null that changes content
  return { [NULL_FILE]: `${t}\n` };
}
/** The null candidate's id in generation `gen` (gens/gen-K/required.json: the entry labelled NULL_LABEL the core kept),
 * or null when there is none. */
export function nullIdAt(runDir: string, gen: number): string | null {
  try {
    const r = JSON.parse(readFileSync(join(runDir, "gens", `gen-${gen}`, "required.json"), "utf8")) as
      { candidates?: { label?: string; id?: string; kept?: boolean }[] };
    return r.candidates?.find((c) => c.label === NULL_LABEL && c.kept === true && typeof c.id === "string")?.id ?? null;
  } catch {
    return null;
  }
}
export const NULL_LABEL = "null-candidate";
export const NULL_RATIONALE =
  "Null candidate (D120, D122), put in by the operator, not drafted: the champion's files unchanged (settings.json carries " +
  "one more line break; its content is the same). Its day and its own " +
  "nights run again from the same start library as every other candidate of this generation, and its nights join the " +
  "champion's stored nights as the comparison base for the other candidates. It is never promoted and credits " +
  "no idea: it shows how far the nights alone move the result. It takes one slot; you do not draft it.";
export function nullCandidateFrom(exam: { null_candidate?: unknown }): number | null {
  const k = exam.null_candidate as { from_gen?: unknown } | undefined;
  if (k === undefined || k === null) return null;
  if (typeof k !== "object" || Array.isArray(k)) throw new Error("exam null_candidate must be an object ({from_gen})");
  const g = k.from_gen === undefined ? 1 : Number(k.from_gen);
  if (!Number.isInteger(g) || g < 1) throw new Error(`exam null_candidate.from_gen ${JSON.stringify(k.from_gen)}: want an integer >= 1`);
  return g;
}
/** D122 item 2 (exam `candidates_tested`, lineage 11+): candidates tested per generation besides the null; null = all. */
export function candidatesTestedOf(exam: { candidates_tested?: unknown }): number | null {
  const k = exam.candidates_tested;
  if (k === undefined || k === null) return null;
  if (!Number.isInteger(k) || (k as number) < 1) throw new Error(`exam candidates_tested ${JSON.stringify(k)}: want an integer >= 1`);
  return k as number;
}
/** The dossier's paragraph on one tested candidate per generation (D122 item 2). */
export function testedDossier(k: number, waiting: { round: string; gen: number; label: string; origin?: QueueOrigin; note?: string }[] = [],
  queue: { label: string; gen: number; rationale?: string; note?: string }[] = [], generation?: number, requiredTaken = false): string[] {
  const age = (g: number) => (generation === undefined ? `since generation ${g}`
    : `queued since generation ${g}, ${generation - g} generation${generation - g === 1 ? "" : "s"} ago`);
  return ["", `## ${k === 1 ? "One candidate is" : `${k} candidates are`} tested in this generation (D122)`, "",
    // D134 item 5: in the required candidate's generation the tested slot is taken (requiredCandidateDossier says by what)
    requiredTaken ? "In this generation the tested slot is taken by the required candidate described above: none of your " +
      "candidates and no queued idea is tested now. Every candidate not tested is kept unchanged in one queue, oldest first " +
      "(yours in the order you give them, the one you mark first_choice first), and offered again in a later generation, " +
      "rebased onto the champion of that time; none is dropped." :
    `Only ${k === 1 ? "one candidate" : `${k} candidates`} of this generation (after the null candidate) run${k === 1 ? "s its" : " their"} ` +
      "day, nights and development cells now: the one you name with the field first_choice. It may be one of your new " +
      "candidates (first_choice yes on it) or one of the queued ideas listed below (its label, exactly as listed, in the " +
      "first_choice field of any one of your candidates). Name the one whose test you expect to teach the most now. " +
      "Without a valid first_choice your first candidate is tested; if you draft none, the oldest queued idea is. Every " +
      "candidate not tested is kept unchanged in one queue, oldest first, and offered again in the next generation, rebased " +
      "onto the champion of that time; none is dropped.",
    ...(queue.length ? ["", `Queued ideas in this generation, oldest first (${queue.length}; each takes one of its slots):`,
      ...queue.map((q, i) => `${i + 1}. ${q.label} (${age(q.gen)}${q.note ? `; ${q.note}` : ""})${q.rationale ? `: ${q.rationale}` : ""}`)] : []),
    ...(waiting.length ? ["", `${waiting.length} kept idea${waiting.length === 1 ? " has" : "s have"} no slot in this generation and ` +
      `wait${waiting.length === 1 ? "s" : ""} in the queue for the next one, in this order: ` +
      `${waiting.map((w) => `${w.label} (${age(w.origin?.gen ?? w.gen)}${w.note ? `; ${w.note}` : ""})`).join(", ")}.`] : [])];
}
/** A queued idea's own words for the dossier (D122 ruling): its first rationale without the carry paragraphs the pack put
 * in front of it, candidate ids replaced, then safeSummary (no Veil word, task id or reserved number; at most 300 chars). */
export function queueSummary(rationale: string): string {
  const paras = rationale.split(/\n\n+/);
  while (paras.length > 1 && /^Carried by the /.test(paras[0].trim())) paras.shift();
  if (paras.length === 1 && /^Carried by the /.test(paras[0].trim())) return "";
  return safeSummary(paras.join("\n\n").replace(/\bg\d+-[0-9a-f]{4,16}\b/g, "an earlier candidate"), 300);
}
/** Hegemon's ruling 2 (Nov 24, era2-l11-wait-rule; exam candidates_tested): the deferred queue at the END of a lineage is
 * not carried as candidates. The next lineage's first drafting dossier lists those ideas as untested ideas (label and the
 * idea's own words, oldest first, no ids), the drafter may re-draft any of them (the novelty check does not refuse a
 * re-draft as a repeat: priorIdeaIds), and the component ledger records them "never tested" (components.ts). At most
 * PRIOR_IDEAS_MAX ideas, a label of at most PRIOR_IDEA_LABEL_MAX characters, the idea's own words at most
 * PRIOR_IDEA_WORDS_MAX characters; the rest are counted, not listed. */
export const PRIOR_IDEAS_MAX = 6;
export const PRIOR_IDEA_LABEL_MAX = 80;
export const PRIOR_IDEA_WORDS_MAX = 240;
export interface PriorIdea { round: string; lineage: string; gen: number; label: string; words: string }
/** The previous lineage's run dir: the one its seed-library.json names (`from_lineage`, written by the driver at the
 * boundary), else lineage n-1, a sibling of `runDir` under the same runs root. Read only. */
export function previousLineageDir(runDir: string): string | null {
  const m = /^lineage-(\d+)$/.exec(basename(resolve(runDir)));
  if (!m) return null;
  let prev = Number(m[1]) - 1;
  try {
    const sl = JSON.parse(readFileSync(join(runDir, "seed-library.json"), "utf8")) as { from_lineage?: unknown };
    if (Number.isInteger(sl.from_lineage)) prev = sl.from_lineage as number;
  } catch {
    // no seed record: lineage n-1
  }
  return prev >= 1 ? join(dirname(resolve(runDir)), `lineage-${prev}`) : null;
}
/** The ideas still in the previous lineage's persisted queue (candidate-queue.json `queue`, first in, first out) when it
 * ENDED (ended.json): never tested there. [] when it has not ended, has no queue (lineages before 11), or cannot be
 * read. Every idea, oldest first; the dossier caps the list. */
export function priorLineageIdeas(runDir: string | null): PriorIdea[] {
  if (!runDir) return [];
  const prev = previousLineageDir(runDir);
  if (!prev || !existsSync(join(prev, "ended.json"))) return [];
  let queue: { round?: unknown }[] = [];
  try {
    queue = (JSON.parse(readFileSync(join(prev, "candidate-queue.json"), "utf8")) as { queue?: { round?: unknown }[] }).queue ?? [];
  } catch {
    return [];
  }
  const out: PriorIdea[] = [];
  const seen = new Set<string>();
  for (const q of queue) {
    const round = typeof q?.round === "string" ? q.round : "";
    const m = /^g(\d+)-[0-9A-Za-z-]+$/.exec(round);
    if (!m) continue;
    let meta: { label?: unknown; rationale?: unknown } = {};
    try {
      meta = JSON.parse(readFileSync(join(prev, "gens", `gen-${m[1]}`, "cands", round, "candidate.json"), "utf8")) as typeof meta;
    } catch {
      continue;
    }
    const label = safeSummary(String(meta.label ?? "").replace(/^(carried-)+/, "").replace(/\bg\d+-[0-9a-f]{4,16}\b/g, "an earlier candidate"),
      PRIOR_IDEA_LABEL_MAX) || "an unlabelled idea";
    if (seen.has(label)) continue;
    seen.add(label);
    const words = queueSummary(String(meta.rationale ?? ""));
    out.push({ round, lineage: basename(prev), gen: Number(m[1]), label,
      words: words.length > PRIOR_IDEA_WORDS_MAX ? safeSummary(words, PRIOR_IDEA_WORDS_MAX) : words });
  }
  return out;
}
/** The candidate ids of those ideas ("lineage-N/<id>" and the bare id): the novelty check's untested exemption, so a
 * re-draft of one is not refused as a near-duplicate of an earlier candidate. */
export function priorIdeaIds(runDir: string | null): Set<string> {
  return new Set(priorLineageIdeas(runDir).flatMap((i) => [i.round, `${i.lineage}/${i.round}`]));
}
/** The dossier's paragraph on them (the first drafting generation of a lineage only; Veil-clean, no ids). */
export function priorIdeasDossier(ideas: PriorIdea[]): string[] {
  if (!ideas.length) return [];
  const shown = ideas.slice(0, PRIOR_IDEAS_MAX);
  return ["", "## Ideas drafted before this start and never tested (D122)", "",
    `${ideas.length === 1 ? "One idea was" : `${ideas.length} ideas were`} drafted before this start and still waiting for a ` +
      "test when the earlier run ended. They are not candidates here and nothing of them runs on its own. You may draft any " +
      "of them again, written against the current champion: it is then one of your new candidates (the repeat check does " +
      "not refuse it as a copy). Oldest first" + (ideas.length > shown.length ? ` (the first ${shown.length} of ${ideas.length})` : "") + ":",
    ...shown.map((i, k) => `${k + 1}. ${i.label}${i.words ? `: ${i.words}` : ""}`)];
}
/** The dossier's paragraph (the null takes the first slot; Veil-clean, checked by pack/test/nullcand.test.ts). */
export function nullDossier(count: number): string[] {
  return ["", "## One slot of this generation is the null candidate (D120, D122)", "",
    `The first of the ${count} slots holds the champion's files unchanged (settings.json carries one more line break, the same ` +
      "content), put in by the operator. Its day and its own nights " +
      "run again from the same start library as the other candidates, and its nights join the champion's stored nights as " +
      "the comparison base. It is never promoted and credits no idea; it only shows how far the nights alone move the result. " +
      "Do not draft it and do not copy the champion: your slots are the others."];
}

// ---------------------------------------------------------------- D134 item 5: the frozen required candidate
// (exam key required_candidate; pack/reqcand.ts reads the key, the frozen files and the insert file)

/** At pack load, with the key: the key, the frozen files verified against it and the insert file read (not yet applied).
 * The key rides with D122's one tested slot against the null: null_candidate from_gen <= gen and candidates_tested 1.
 * Throws (the pack does not load) on any mismatch. null without the key. */
export function requiredCandidateLoad(examFile: { required_candidate?: unknown; null_candidate?: unknown; candidates_tested?: unknown;
  era2_step?: unknown }, root?: string): { key: RequiredCandidateKey; frozen: FrozenCandidate } | null {
  const key = requiredCandidateOf(examFile);
  if (!key) return null;
  const end = (examFile.era2_step as { end_after_gen?: unknown } | undefined)?.end_after_gen;
  if (Number.isInteger(end) && (end as number) < key.gen) {
    throw new Error(`${REQCAND_ERR}: era2_step.end_after_gen ${end} < gen ${key.gen}: the lineage ends before it`);
  }
  const nullFrom = nullCandidateFrom(examFile);
  if (nullFrom === null || nullFrom > key.gen) {
    throw new Error(`${REQCAND_ERR}: generation ${key.gen} has no null candidate (null_candidate.from_gen ${nullFrom ?? "absent"}): ` +
      "the required candidate is tested against the null (D122)");
  }
  if (candidatesTestedOf(examFile) !== 1) {
    throw new Error(`${REQCAND_ERR}: candidates_tested ${JSON.stringify(examFile.candidates_tested ?? null)}: want 1 (the required ` +
      "candidate takes the generation's one tested slot, D122 item 2)");
  }
  const frozen = readFrozenCandidate(key, root);
  parseInsert(frozen.texts[frozen.insert], frozen.order.filter((n) => n !== frozen.insert));   // read now, applied at gen
  return { key, frozen };
}

/** The required draft in generation `key.gen`: the champion's files with the insert applied (never edited), checked as the
 * core will check it (assertDomainFiles, examLeaks: a draft the core would drop is refused here instead, never replaced by
 * a drafted one), then the dossier check (D133) on the frozen text, its label and rationale: a hit WITHDRAWS it
 * (FROZEN.txt). Every refusal throws: the generation stops. */
export function requiredCandidateDraft(o: { key: RequiredCandidateKey; frozen: FrozenCandidate; champion: Files;
  domain?: Domain; frozenPaths?: string[]; exam?: Parameters<typeof examLeaks>[0];
  check: (texts: Record<string, string>) => FtLeakHit[] }): DraftedCandidate {
  const applied = applyInsert(o.champion, o.frozen);
  const changed = Object.keys(applied).sort();
  const draft: DraftedCandidate = { label: REQCAND_LABEL, rationale: requiredCandidateRationale(o.key, changed), files: { ...o.champion, ...applied } };
  if (o.domain) {
    try {
      assertDomainFiles(o.domain, applied, o.champion, o.frozenPaths ?? []);
    } catch (e) {
      throw new Error(`${REQCAND_ERR}: the core would refuse it: ${e instanceof Error ? e.message : String(e)}`);
    }
  }
  const leaks = o.exam ? examLeaks(o.exam, applied, o.champion) : [];
  if (leaks.length) throw new Error(`${REQCAND_ERR}: the core would refuse it: ${leaks.join("; ")}`);
  const texts: Record<string, string> = Object.fromEntries(o.frozen.order.map((n) => [`frozen:${n}`, o.frozen.texts[n]]));
  texts.label = draft.label;
  texts.rationale = draft.rationale;
  const hits = o.check(texts);
  if (hits.length) {
    const at = [...new Set(hits.map((h) => `${h.path.replace(/^frozen:/, "")} line ${h.line}${h.kind === "sealed" ? " (a sealed task)" : ""}`))];
    throw new Error(`${REQCAND_ERR}: WITHDRAWN: the dossier check (D133, scripts/dossier_check.py) finds a first-time task's ` +
      `situation in the frozen candidate (${at.slice(0, 8).join(", ")}). As FROZEN.txt says, a hit withdraws the text; it is ` +
      "never edited. The generation stops: nothing is put in its place.");
  }
  return draft;
}

/** The required candidate's id in generation `gen` (gens/gen-K/required.json: the entry labelled REQCAND_LABEL the core
 * kept), or null. */
export function requiredIdAt(runDir: string, gen: number): string | null {
  try {
    const r = JSON.parse(readFileSync(join(runDir, "gens", `gen-${gen}`, "required.json"), "utf8")) as
      { candidates?: { label?: string; id?: string; kept?: boolean }[] };
    return r.candidates?.find((c) => c.label === REQCAND_LABEL && c.kept === true && typeof c.id === "string")?.id ?? null;
  } catch {
    return null;
  }
}

/** D78's rationale for the hybrid start library (aggregates only; the Veil's words never appear: the lint checks it). */
export const HYBRID_RATIONALE =
  "Start library choice (D78), put in by the operator, not drafted: the champion's files unchanged plus " +
  "start-library.json {\"start\": \"hybrid-rs\"}. Its day and its nights start from one library that answers the known " +
  "procedure exactly as the current library does (the same code) and every other procedure the procedure-agnostic " +
  "way, chosen by procedure only (no learned switch, no confidence rule). The two designs were measured paired on the " +
  "same development cells with the fast layer alone: the current design K 0.881, F 0.514; the procedure-agnostic " +
  "design K 0.798, F 0.764 (F +0.250, 95% 0.042 to 0.486; K -0.083, 95% -0.167 to -0.012). The agnostic design lost K " +
  "only where the current design's own recoveries act on the known procedure (object -0.250 over 16 cells, person " +
  "-0.286 over 7, moved/reach -0.100 over 20) and won one cell, so the known procedure keeps the current answers " +
  "whole. Expected: K about 0.881, F about 0.764, objective about 0.82: about +0.12 over the current library, about " +
  "four times the smallest detectable effect. A composite of two measured designs: this measurement is its test.";

/** D82: the fixed hybrid (lineage 5's required start library). Aggregates only; the lint checks the Veil's words. */
export const HYBRID2_RATIONALE =
  "Start library choice (D82), put in by the operator, not drafted: the champion's files unchanged plus " +
  "start-library.json {\"start\": \"hybrid-rs-2\"}. The hybrid start library of D78 (the known procedure answered by " +
  "exactly the current code, every other procedure the procedure-agnostic way, chosen by procedure only) with one " +
  "generic fix in its procedure-agnostic part. Its look-again recovery used to put the blob closest to the item's " +
  "size in place of the item after any failure; when the routine had explained the failure itself, that blob " +
  "(a thin wall beside the place) answered for the routine's own look, the routine's own recovery for that " +
  "situation never ran, and every candidate of the generation that carried the first hybrid lost the same " +
  "first-time cells to it. Now such a stand-in is used only after a not-seen or partly-seen failure, and it must be " +
  "at least half the item's footprint on each side and lie in the routine's own pick region; otherwise the routine " +
  "looks again itself. The known procedure's answers are unchanged (every logged question answered identically). " +
  "Checked on reserved cells that never score: where the first hybrid planned on the wrong blob, the fixed one let " +
  "the routine stand the item up and finish.";

const requiredLabel = (choice: string): string => (choice === "hybrid-rs" ? "hybrid-start-library" :
  choice === "hybrid-rs-2" ? "hybrid-start-library-2" : `start-library-${choice}`);
const requiredRationale = (choice: string): string => (choice === "hybrid-rs" ? HYBRID_RATIONALE :
  choice === "hybrid-rs-2" ? HYBRID2_RATIONALE :
  `Start library choice (D78), put in by the operator, not drafted: the champion's files unchanged plus start-library.json {"start": "${choice}"}.`);

/** D78: is the choice's package ready (stage/startlib.py resolve: pinned, present, files equal to the pin, a Rust
 * night)? -> null, or why not. The round runs the same check and fails closed on it. */
export function startLibraryNotReady(choice: string, examPath: string = EXAM_PATH): string | null {
  const r = spawnSync(PY, ["-m", "stage.startlib", "resolve", "--choice", choice, "--exam", examPath], {
    cwd: REPO, encoding: "utf8", timeout: 120_000, env: { ...process.env, PYTHONPATH: REPO },
  });
  if (r.status === 0) return null;
  return `${r.stderr ?? ""}`.trim().split("\n").filter((l) => l.trim()).pop() ?? `the check did not run (${r.error?.message ?? r.status})`;
}

/** The choices earlier generations of this run already carried (gens/gen-K/cands/<id>/start-library.json, K < gen),
 * except a candidate whose round was voided or refused its start library (never measured). */
export function carriedChoices(runDir: string, generation: number): Set<string> {
  const out = new Set<string>();
  const gens = join(runDir, "gens");
  if (!existsSync(gens)) return out;
  for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d) && Number(d.slice(4)) < generation)) {
    const cands = join(gens, g, "cands");
    if (!existsSync(cands)) continue;
    for (const id of readdirSync(cands)) {
      const f = join(cands, id, START_LIBRARY);
      if (!existsSync(f)) continue;
      const rd = join(runDir, "rounds", id);
      if (existsSync(join(rd, "instrument-void.json")) || existsSync(join(rd, "start-library-error.json"))) continue;
      const c = startChoice(readFileSync(f, "utf8"));
      if (c) out.add(c);
    }
  }
  return out;
}

// ---------------------------------------------------------------- D104: does the lineage's library descend from a choice?

/** Two library shas name the same library: one is a prefix of the other, at least 8 hex (manifests keep 8, pins 16). */
export const sameLibrarySha = (a: string, b: string): boolean => {
  const x = a.toLowerCase(), y = b.toLowerCase();
  return Math.min(x.length, y.length) >= 8 && (x.startsWith(y) || y.startsWith(x));
};

/** D104: the libraries a library dir descends from (itself first), read from what is on disk; library build.json files
 * carry no parent, so the provenance is walked: a dir's manifest `<dir>.json` (runs/lineage-K/seed-library.json, libs/
 * jl-seed-*.json, libs/jl-touch-*.json: its `library_sha`, then `touch.base`, `base.dir` and the `library` it was copied
 * from) and a night's library libs/rounds/lineage-K/<cand>[.nN] (that round's round.json: `start_library.library_sha`,
 * then `library_in`), recursively. `chain`: one "sha (where it was read)" per library found, for the log. Bounded; a
 * missing or unreadable file ends that branch (a seed written before D104 is read the same way). */
export function libraryAncestry(lib: string, maxNodes = 64): { shas: string[]; chain: string[] } {
  const shas: string[] = [], chain: string[] = [];
  const seen = new Set<string>();
  const queue = [lib];
  const readJ = (p: string): Record<string, unknown> | undefined => {
    try {
      const v = JSON.parse(readFileSync(p, "utf8")) as unknown;
      return v && typeof v === "object" && !Array.isArray(v) ? v as Record<string, unknown> : undefined;
    } catch {
      return undefined;
    }
  };
  const add = (s: unknown, from: string) => {
    if (typeof s !== "string" || !/^[0-9a-f]{8,64}$/i.test(s) || shas.some((x) => sameLibrarySha(x, s))) return;
    shas.push(s);
    chain.push(`${s.slice(0, 8)} (${from})`);
  };
  const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" ? v as Record<string, unknown> : {});
  while (queue.length && seen.size < maxNodes) {
    const p = (queue.shift() as string).replace(/\/+$/, "");
    if (!p || seen.has(p)) continue;
    seen.add(p);
    const man = readJ(`${p}.json`);
    if (man) {
      add(man.library_sha, basename(`${p}.json`) === "seed-library.json" ? `${basename(dirname(p))} seed` : basename(`${p}.json`));
      for (const n of [obj(man.touch).base, obj(man.base).dir, man.library]) if (typeof n === "string" && n.startsWith("/")) queue.push(n);
    }
    const m = /^(.*)\/libs\/rounds\/(lineage-\d+)\/([^/]+?)(\.n\d+)?$/.exec(p);
    if (m) {
      const r = readJ(join(m[1], "runs", m[2], "rounds", m[3], "round.json"));
      if (r) {
        add(obj(r.start_library).library_sha, `${m[2]} round ${m[3]} start library`);
        if (typeof r.library_in === "string") queue.push(r.library_in);
      }
    }
  }
  return { shas, chain };
}

/** The lineage's seed library dir: RUN/seed-library (scripts/lineage.sh's JH_BASE_LIBRARY: every round's library_in
 * unless it chooses a start library), else JH_BASE_LIBRARY, else the run dir a generation last named; null without. */
let seedRunDir: string | null = null;
export function seedLibraryDir(runDir?: string, env: NodeJS.ProcessEnv = process.env): string | null {
  if (runDir && existsSync(join(runDir, "seed-library.json"))) return join(runDir, "seed-library");
  if (env.JH_BASE_LIBRARY) return resolve(env.JH_BASE_LIBRARY);
  if (seedRunDir && existsSync(join(seedRunDir, "seed-library.json"))) return join(seedRunDir, "seed-library");
  return null;
}
export function _setSeedRunDir(runDir: string | null): void {
  seedRunDir = runDir;
}
/** The run dir a generation last named (for helpers called without one), or null. */
export const lastSeedRunDir = (): string | null => seedRunDir;

/** era2-l11-gate-fix (review item 10): the current champion's real ancestry, "lineage-N/<id>" for every candidate
 * PROMOTED in this lineage (state.json promotions) and, following the seed's recorded harness chain
 * (seed-library.json `from_lineage` and the champion id it names), every promotion of each lineage it seeds from. Content
 * containment never makes an ancestor. Bounded (each lineage once); a lineage without records ends the chain. */
export function championChainIds(runDir: string | null, runsRoot?: string): Set<string> {
  const out = new Set<string>();
  if (!runDir) return out;
  const root = runsRoot ?? dirname(resolve(runDir));
  const seen = new Set<string>();
  let lin: string | null = basename(resolve(runDir));
  let dir: string = resolve(runDir);
  for (let i = 0; lin && i < 64 && !seen.has(lin); i += 1) {
    seen.add(lin);
    try {
      const st = JSON.parse(readFileSync(join(dir, "state.json"), "utf8")) as { promotions?: { id?: string }[] };
      for (const p of st.promotions ?? []) if (typeof p.id === "string") out.add(`${lin}/${p.id}`);
    } catch {
      // no state yet (a lineage that has not run a generation)
    }
    let next: string | null = null;
    try {
      const sl = JSON.parse(readFileSync(join(dir, "seed-library.json"), "utf8")) as { from_lineage?: unknown; label?: unknown; harness?: unknown };
      if (Number.isInteger(sl.from_lineage)) {
        next = `lineage-${sl.from_lineage as number}`;
        // the champion the seed names (its label / harness: "lineage 9 champion g1-1e6933dc7fcfa331 ...")
        for (const t of [sl.label, sl.harness]) {
          for (const m of String(t ?? "").matchAll(/\bg\d+-[0-9a-f]{16}\b/g)) out.add(`${next}/${m[0]}`);
        }
      }
    } catch {
      // no recorded seed: the chain ends here
    }
    lin = next;
    if (next) dir = join(root, next);
  }
  return out;
}

/** D104: the exam choices the lineage's seed library already descends from (choice -> the chain that shows it, for the
 * log). {} without a seed library on disk (lineages seeded before the driver wrote one, the offline smoke). */
export function seedDescendsFrom(key: StartLibraryKey | undefined, seedLib: string | null): Record<string, string> {
  if (!key || !seedLib) return {};
  const anc = libraryAncestry(seedLib);
  const out: Record<string, string> = {};
  for (const [choice, rec] of Object.entries(key.choices ?? {})) {
    const i = rec.library_sha ? anc.shas.findIndex((s) => sameLibrarySha(s, rec.library_sha)) : -1;
    if (i >= 0) out[choice] = anc.chain.slice(0, i + 1).join(" <- ");
  }
  return out;
}

/** D104: the start-library designs (exam `choices.*.library`, e.g. "hybrid-rs") the seed library already contains: it
 * descends from one of that design's packages. design -> the choice it descends from. */
export function seedDesigns(key: StartLibraryKey | undefined, seedLib: string | null): Record<string, string> {
  const d = seedDescendsFrom(key, seedLib);
  const out: Record<string, string> = {};
  for (const choice of Object.keys(d)) {
    const design = key?.choices?.[choice]?.library;
    if (design && !(design in out)) out[design] = choice;
  }
  return out;
}

/** D104 (b): a candidate's start-library.json naming a choice the lineage's library already descends from: it would
 * throw away what the lineage learned on top of it (and, in Era 2, the wrist-reading wire). [] or the problem. */
export function startLibraryAncestorProblems(text: string, descends: Record<string, string>): string[] {
  const choice = startChoice(text);
  if (!choice || !(choice in descends)) return [];
  return [`${START_LIBRARY}: the current library already descends from "${choice}" (it is that package plus ` +
    "what later nights learned on top of it). Choosing it starts the day, the nights and every dev arm from the raw " +
    "package instead, throwing that learning away (D104: an earlier generation lost about 0.03 on every candidate this way). Leave " +
    `${START_LIBRARY} out: the candidate then starts from the current library.`];
}

/** D78: the required start-library candidate for this generation, or null (with why, for the log). Only with the exam's
 * start_library.required, from its generation on, once its package is pinned and resolves, when the champion does not
 * already start from it, no earlier generation of this run carried it (no repeat) and (D104) the run's seed library does
 * not already descend from it. The champion's files plus start-library.json, nothing else. If the package is not ready
 * at the required generation, the first later generation carries it. */
export function requiredStartLibrary(examFile: Pick<ExamFile, "start_library">, generation: number, champion: Files, runDir: string,
  notReady: (choice: string) => string | null = startLibraryNotReady): { draft: DraftedCandidate | null; why: string } {
  const key = examFile.start_library;
  const req = key?.required;
  if (!key || !req) return { draft: null, why: "no required start library in this exam" };
  if (generation < req.gen) return { draft: null, why: `required from generation ${req.gen}` };
  const rec = key.choices?.[req.choice];
  if (!rec?.library_sha) return { draft: null, why: `${req.choice} not built yet (library_sha empty)` };
  if (startChoice(champion[START_LIBRARY]) === req.choice) return { draft: null, why: `the champion already starts from ${req.choice}` };
  if (carriedChoices(runDir, generation).has(req.choice)) return { draft: null, why: `an earlier generation already carried ${req.choice}` };
  const desc = seedDescendsFrom(key, seedLibraryDir(runDir))[req.choice];
  if (desc) return { draft: null, why: `the lineage's seed library already descends from ${req.choice} (${desc}): ` +
    "choosing it would discard what was learned on top of it (D104)" };
  const nr = notReady(req.choice);
  if (nr) return { draft: null, why: `${req.choice} not ready: ${nr}` };
  const text = `${JSON.stringify({ start: req.choice })}\n`;
  return {
    draft: { label: requiredLabel(req.choice), rationale: requiredRationale(req.choice), files: { ...champion, [START_LIBRARY]: text } },
    why: "",
  };
}

/** The dossier lines on start libraries (only with the exam key): the slot the required candidate takes this generation,
 * or that the champion starts from one (candidates inherit it). Words that never reach Jane are kept out. */
export function startLibraryDossier(examFile: Pick<ExamFile, "start_library">, champion: Files, draft: DraftedCandidate | null, count: number,
  taken = 1, descends: Record<string, string> = {}): string[] {
  if (!examFile.start_library) return [];
  const lines: string[] = [];
  const mine = startChoice(champion[START_LIBRARY]);
  // D104: what choosing a start library does, in plain words, whenever a drafter may choose one
  const choices = Object.entries(examFile.start_library.choices ?? {}).filter(([, r]) => r.library_sha).map(([c]) => c);
  const ancestors = choices.filter((c) => c in descends);
  const reset = ["", "## Choosing a start library is a reset, not an add-on (D104)", "",
    `A candidate may name one of the start libraries on offer (${choices.map((c) => `\`${c}\``).join(", ")}) in ` +
      `\`${START_LIBRARY}\` \`{"start": "<choice>"}\`. Its day, its nights and every dev arm then start from that ` +
      "package INSTEAD of the current library: everything the current library learned on top of it is gone " +
      "for that candidate, and its score measures the package, not the candidate's other changes. It is a reset, not " +
      "something to stack a change on. " +
      (ancestors.length ? `The current library already descends from ${ancestors.map((c) => `\`${c}\``).join(" and ")} ` +
        `(${ancestors.map((c) => descends[c].replace(/ \([^)]*\)/g, "")).join("; ")}), so ${ancestors.length > 1 ? "those choices are" : "that choice is"} ` +
        "refused: it would only throw the learning away (an earlier generation lost about 0.03 on every candidate " +
        "this way). " : "") +
      "Leave the file out unless the candidate's whole point is that the package itself beats the current library."];
  if (draft) {
    const choice = startChoice(draft.files[START_LIBRARY]) ?? "";
    lines.push("", `## One slot of this generation is already taken: the ${choice} start library (D78)`, "",
      `The operator puts this candidate in itself; you do not draft it. It is the champion's files unchanged plus ` +
        `\`${START_LIBRARY}\` \`{"start": "${choice}"}\`, nothing else: its day and its nights start from that library ` +
        "instead of the current one. " + (choice === "hybrid-rs" ? "That library answers the known procedure exactly as the " +
        "current library does and every other procedure the procedure-agnostic way (the design measured in the " +
        "first-time section: F 0.764 against 0.514), chosen by procedure only. " : choice === "hybrid-rs-2" ? "That " +
        "library is the hybrid one (the known procedure answered exactly as now, every other procedure the " +
        "procedure-agnostic way) with one generic fix: its look-again recovery no longer puts a size-matched stand-in " +
        "in place of the item after a failure the routine explained itself. " : "") +
        `It counts as this generation's first-time (F) candidate and takes one of the ${count} slots` +
        // D92: a carried candidate takes another (its own section below); taken = 1 is D78's text exactly
        `${taken > 1 ? ` (the operator's carried candidate${taken > 2 ? "s" : ""} below take${taken > 2 ? "" : "s"} ${taken - 1} more)` : ""}` +
        `: draft the other ${Math.max(0, count - taken)}, each a different mechanism from it and from each other. Do not draft another candidate ` +
        "that only chooses a start library.",
      "",
      `**Only a retried untested component may ride on it (overseer, Nov 19; D104).** Every other candidate leaves ` +
        `\`${START_LIBRARY}\` out and starts from the current library. A candidate that retries a component the ` +
        "ledger lists as untested, above all the hand checker's retraining on frames from other stations, may carry the " +
        `same \`${START_LIBRARY}\` \`{"start": "${choice}"}\` plus its own change: a checker swap on its own rarely wins ` +
        "the night's known orders. Its effect is then its score minus the start-library candidate's on the same cells, " +
        "not its score minus the champion's.");
  } else if (mine) {
    lines.push("", `## The champion starts from the ${mine} start library (D78)`, "",
      `The champion's \`${START_LIBRARY}\` chooses \`${mine}\`: every candidate keeps it (leave the file out), so its day ` +
        "and its nights start from that library, and your changes build on it.");
  } else {
    lines.push(...reset);
  }
  return lines;
}

// ---------------------------------------------------------------- D92 addendum: carrying a rig-voided candidate
// An operator ruling rounds/<id>/instrument-void.json {reason, by, ts} may ask for a carry: `"carry": {"gen": n, "why"}`.
// Generation n then puts that candidate in itself (Pack.requiredDrafts, after D78's start library), its files rebased
// onto the current champion, once. Without the key nothing changes.

/** An instrument-void ruling that asks for a carry. `gen`: the voided candidate's generation (its id g<gen>-...). */
export interface CarryRuling { round: string; gen: number; reason: string; carryGen: number; why: string;
  /** D122 (exam candidates_tested): a drafted candidate deferred untested (rounds/<id>/deferred.json), its drafter rank;
   * `origin` (era2-l11-gate-fix): where the idea entered the queue (its first round, generation and the drafter's choice
   * order there), kept when a carried candidate is deferred again, so the queue is first in, first out */
  deferred?: { rank: number; origin?: QueueOrigin; note?: string } }

/** era2-l11-gate-fix (review item 8b/c): an idea's place in the persisted queue of deferred candidates. */
export interface QueueOrigin { round: string; gen: number; choice: number }

/** Every ruling under <runDir>/rounds that has a `carry` with an integer gen (sorted by round id; `numeric`
 * (era2-l11-gate-fix, exam candidates_tested only): by the round's generation as a number, then id, so g10-... never
 * sorts before g2-...). */
export function carryRulings(runDir: string, opts: { numeric?: boolean } = {}): CarryRuling[] {
  const rounds = join(runDir, "rounds");
  if (!existsSync(rounds)) return [];
  const out: CarryRuling[] = [];
  const ids = readdirSync(rounds).sort();
  if (opts.numeric) ids.sort((a, b) => (Number(/^g(\d+)-/.exec(a)?.[1] ?? 0) - Number(/^g(\d+)-/.exec(b)?.[1] ?? 0)) || a.localeCompare(b));
  for (const id of ids) {
    const m = /^g(\d+)-[0-9A-Za-z-]+$/.exec(id);
    const p = join(rounds, id, "instrument-void.json");
    if (!m || !existsSync(p)) continue;
    let v: { reason?: unknown; carry?: { gen?: unknown; why?: unknown } };
    try {
      v = JSON.parse(readFileSync(p, "utf8")) as typeof v;
    } catch {
      console.error(`carry: ${p} is not JSON: no carry`);
      continue;
    }
    if (!v?.carry || typeof v.carry !== "object") continue;
    if (!Number.isInteger(v.carry.gen)) {
      console.error(`carry: ${p} carry.gen ${JSON.stringify(v.carry.gen)} is not a generation: no carry`);
      continue;
    }
    out.push({ round: id, gen: Number(m[1]), reason: String(v.reason ?? ""), carryGen: v.carry.gen as number, why: String(v.carry.why ?? "") });
  }
  return [...out, ...deferredRulings(rounds)];
}

/** D122 (exam candidates_tested, lineage 11+): one candidate is tested per generation; the pack's screen writes
 * rounds/<id>/deferred.json {gen, rank, carry: {gen, why}} for every other one it does not start, and the next
 * generation carries it by D92's mechanism (rebased onto the then champion; an operator withdraws one by deleting the
 * file). Read after the D92 rulings, oldest generation first, then the drafter's rank. None outside lineage 11+. */
export function deferredRulings(rounds: string): CarryRuling[] {
  const out: CarryRuling[] = [];
  for (const id of readdirSync(rounds)) {
    const m = /^g(\d+)-[0-9A-Za-z-]+$/.exec(id);
    const p = join(rounds, id, "deferred.json");
    if (!m || !existsSync(p)) continue;
    let v: { rank?: unknown; carry?: { gen?: unknown; why?: unknown }; origin?: { round?: unknown; gen?: unknown; choice?: unknown }; note?: unknown };
    try {
      v = JSON.parse(readFileSync(p, "utf8")) as typeof v;
    } catch {
      console.error(`carry: ${p} is not JSON: no carry`);
      continue;
    }
    if (!v?.carry || !Number.isInteger(v.carry.gen)) continue;
    const rank = Number.isInteger(v.rank) ? (v.rank as number) : 0;
    const o = v.origin;
    const origin: QueueOrigin = o && typeof o.round === "string" && Number.isInteger(o.gen) && Number.isInteger(o.choice)
      ? { round: o.round, gen: o.gen as number, choice: o.choice as number } : { round: id, gen: Number(m[1]), choice: rank };
    out.push({ round: id, gen: Number(m[1]), reason: "deferred untested: one candidate per generation (D122)",
      carryGen: v.carry.gen as number, why: String(v.carry.why ?? ""),
      deferred: { rank, origin, ...(typeof v.note === "string" && v.note ? { note: v.note } : {}) } });
  }
  // first in, first out: by the generation the idea entered the queue, then the drafter's choice order there
  return out.sort((a, b) => queueOrder(a.deferred?.origin, b.deferred?.origin) || a.round.localeCompare(b.round));
}
const queueOrder = (a?: QueueOrigin, b?: QueueOrigin): number => (a?.gen ?? 0) - (b?.gen ?? 0) || (a?.choice ?? 0) - (b?.choice ?? 0);
/** A queue origin's choice that sorts after every drafter choice of its generation (Hegemon, Nov 24 23:11Z: twice void). */
export const QUEUE_END = 100000;
/** D113 rule 8: is `generation` a void rerun? The void generation and the rounds its void carried (void.json carry.ids). */
export function voidRerunOf(runDir: string, generation: number): { gen: number; rounds: Set<string> } | null {
  if (!runDir || !existsSync(join(runDir, "gens"))) return null;
  for (const g of readdirSync(join(runDir, "gens")).filter((d) => /^gen-\d+$/.test(d))) {
    const v = readVoid(runDir, Number(g.slice(4)));
    if (v && v.carry?.gen === generation && (v.carry.ids?.length ?? 0) > 0) return { gen: Number(g.slice(4)), rounds: new Set(v.carry.ids) };
  }
  return null;
}
/** The rationale's first words of a deferred candidate carried by D122 (carriedBefore knows it by them). */
export const deferredRationalePrefix = (round: string): string => `Carried by the pack (D122): ${round} was drafted and deferred untested`;

/** The rationale's first words, by which a later generation knows the round was carried already. */
export const carryRationalePrefix = (round: string): string => `Carried by the operator (D92): ${round} was voided for a rig defect`;

/** Did a generation before `generation` carry the round (a candidate of gens/gen-K, K < generation, whose rationale
 * starts with carryRationalePrefix(round), or, D92 addendum 2, whose candidate.json declares `merges: <round>`)? */
export function carriedBefore(runDir: string, round: string, generation: number): boolean {
  const gens = join(runDir, "gens");
  if (!existsSync(gens)) return false;
  const prefix = carryRationalePrefix(round);
  const prefixD = deferredRationalePrefix(round);
  for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d) && Number(d.slice(4)) < generation)) {
    const cands = join(gens, g, "cands");
    if (!existsSync(cands)) continue;
    for (const id of readdirSync(cands)) {
      try {
        const meta = JSON.parse(readFileSync(join(cands, id, "candidate.json"), "utf8")) as { rationale?: unknown; merges?: unknown };
        if (typeof meta.rationale === "string" && (meta.rationale.startsWith(prefix) || meta.rationale.startsWith(prefixD))) return true;
        if (meta.merges === round) return true;
      } catch {
        // a half-written candidate dir carried nothing
      }
    }
  }
  return false;
}

/** The id of the champion generation g's candidates were drafted against. The run dir records it twice: the core's
 * gens/gen-g/record.json `championBefore` (written at g's verdict), and the heading the core writes first in
 * gens/gen-g/dossier.md before g drafts ("## Champion <id> \"<label>\" (since gen K)"). The record wins; the dossier
 * heading answers while g's verdict is pending. */
export function championIdAt(runDir: string, g: number): string | null {
  const gdir = join(runDir, "gens", `gen-${g}`);
  try {
    const rec = JSON.parse(readFileSync(join(gdir, "record.json"), "utf8")) as { championBefore?: unknown };
    if (typeof rec.championBefore === "string" && rec.championBefore) return rec.championBefore;
  } catch {
    // no verdict yet
  }
  try {
    const m = /^## Champion (\S+) /m.exec(readFileSync(join(gdir, "dossier.md"), "utf8"));
    if (m) return m[1];
  } catch {
    // no dossier
  }
  return null;
}

/** A champion's files by id (candidate.json is not one of them): a drafted one (gK-...) from gens/gen-K/cands/<id>/,
 * the lineage's first champion (g0-...) from the dir state.json's `seed` names (else <runDir>/seed). */
export function championFilesById(runDir: string, id: string): Files | null {
  let dir: string | null = null;
  const m = /^g(\d+)-/.exec(id);
  if (m && m[1] !== "0") dir = join(runDir, "gens", `gen-${m[1]}`, "cands", id);
  else if (m) {
    try {
      const st = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { seed?: { id?: string; dir?: string } };
      if (st.seed?.id === id && st.seed.dir) dir = st.seed.dir;
    } catch {
      // no state
    }
    dir ??= join(runDir, "seed");
  }
  if (!dir || !existsSync(dir)) return null;
  const files = readTree(dir);
  return Object.keys(files).length ? files : null;
}

const sameFiles = (a: Files, b: Files): boolean =>
  Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((p) => p in b && a[p] === b[p]);

/** Three-way rebase of a candidate drafted against `base` onto `champion`, file by file: changed by the candidate only
 * -> the candidate's; by the champion only (or by neither) -> the champion's; by both identically -> that; by both
 * differently -> a conflict (the path is listed, no files). */
export function rebaseOnto(cand: Files, base: Files, champion: Files): { files: Files; conflicts: string[] } {
  const rb = rebaseParts(cand, base, champion);
  return rb.conflicts.length ? { files: {}, conflicts: rb.conflicts } : rb;
}

/** rebaseOnto's per-file outcome, with the files that did rebase even when others conflict (D92 addendum 2 merges the
 * conflicting ones). */
export function rebaseParts(cand: Files, base: Files, champion: Files): { files: Files; conflicts: string[] } {
  const files: Files = {};
  const conflicts: string[] = [];
  for (const p of [...new Set([...Object.keys(cand), ...Object.keys(base), ...Object.keys(champion)])].sort()) {
    const b = base[p];
    const h = champion[p];
    const c = cand[p];
    const take = (x: string | undefined) => { if (x !== undefined) files[p] = x; };
    if (c === b) take(h);
    else if (h === b) take(c);
    else if (c === h) take(c);
    else conflicts.push(p);
  }
  return { files, conflicts };
}

/** The ruling's reason up to its first parenthesis, colon or semicolon (at most 160 characters). */
export function shortReason(reason: string): string {
  const s = reason.split(/\s\(|[:;](?:\s|$)/)[0].trim().replace(/\s+/g, " ");
  return (s.length > 160 ? `${s.slice(0, 157).trimEnd()}...` : s) || "no reason recorded";
}

export interface CarryOutcome {
  /** in order of round id; each is a DraftedCandidate the core validates and lints like a draft */
  drafts: (DraftedCandidate & { round: string; gen: number; merged?: string[]; operator?: OperatorCarryNote;
    /** D122: deferred untested in generation `gen` (one candidate per generation), not voided */
    deferred?: boolean; origin?: QueueOrigin; note?: string })[];
  /** rulings for this generation that could not be carried because the current champion changed a file differently
   * (D92 addendum 2: and no clean 3-way merge, and no merge slot: opts.merge off, or a second such ruling) */
  conflicts: { round: string; gen: number; label: string; files: string[] }[];
  /** every ruling for this generation that was not carried, and why (for the log) */
  skipped: { round: string; why: string }[];
  /** D92 addendum 2 (only with opts.merge, only when there is one): the carry whose conflicting files have conflicting
   * hunks, which the drafter rebuilds as a merge in its first slot (at most one a generation) */
  merges?: MergeSlot[];
  /** era2-l11-gate-fix (D122 queue): deferred ideas with no slot in this generation; they stay queued, never dropped */
  waiting?: { round: string; gen: number; label: string; origin?: QueueOrigin; note?: string }[];
}

/** D92 addendum: the candidates generation `generation` carries after a rig defect voided them (instrument-void.json
 * `carry.gen` = generation): each one's files (its cands dir but candidate.json) rebased onto the current champion,
 * label `carried-<label>`, the operator's rationale then the original one. Skipped (and logged "carry: ..."): a round
 * carried before, one without files, one whose base cannot be found, a conflict, one that changes nothing, and any
 * beyond `slots` (the drafter keeps at least one slot: slots = count - 1 - the start library's). `fields` keeps the
 * original `combines` declaration (the core records it in candidate.json, so the component ledger reads the carried
 * candidate as the same combination; the lint never needs it: a required draft is exempt).
 * D92 addendum 2: a file both changed differently is 3-way merged (git merge-file, the champion's file as the current
 * one); every such file clean -> carried with the merged files ("3-way merged onto champion <id>, no conflicting hunks"
 * in its rationale; `championId`, else the run dir's). Otherwise, with `merge` (the pack's merge lint is on), the first
 * such ruling becomes `merges` (the drafter's merge slot; no draft); without it, or for a second one, a soft ask as
 * before. */
export function carriedDrafts(generation: number, champion: Files, runDir: string, slots: number,
  opts: { fields?: boolean; log?: boolean; merge?: boolean; championId?: string; drafterSlot?: boolean;
    /** era2-l11-gate-fix (exam candidates_tested only): rulings by numeric generation; one `carried-` prefix on a label */
    queue?: boolean } = {}): CarryOutcome {
  const out: CarryOutcome = { drafts: [], conflicts: [], skipped: [] };
  // era2-l11-gate-fix (review item 8b): a deferred idea (D122) that did not fit an earlier generation's slots stays in the
  // queue (offered again every generation until carried), never dropped; D92 rulings as before
  const rulings = carryRulings(runDir, opts.queue ? { numeric: true } : {})
    .filter((x) => x.carryGen === generation || (x.deferred !== undefined && x.carryGen < generation
      && !carriedBefore(runDir, x.round, generation)));
  for (const r of rulings) {
    const skip = (why: string) => {
      out.skipped.push({ round: r.round, why });
      if (opts.log !== false) console.error(`carry: generation ${generation} does not carry ${r.round}: ${why}`);
    };
    if (carriedBefore(runDir, r.round, generation)) { skip("an earlier generation carried it already"); continue; }
    const dir = join(runDir, "gens", `gen-${r.gen}`, "cands", r.round);
    const cand = existsSync(dir) ? readTree(dir) : {};
    if (Object.keys(cand).length === 0) { skip(`no candidate files in ${dir}`); continue; }
    let meta: { label?: unknown; rationale?: unknown; changed?: unknown; combines?: unknown } = {};
    try {
      meta = JSON.parse(readFileSync(join(dir, "candidate.json"), "utf8")) as typeof meta;
    } catch {
      // label and rationale fall back below
    }
    const label = typeof meta.label === "string" && meta.label.trim() ? meta.label.trim() : r.round;
    const baseId = championIdAt(runDir, r.gen);
    const base = baseId ? championFilesById(runDir, baseId) : null;
    if (!baseId || !base) { skip(`the champion generation ${r.gen} was drafted against (${baseId ?? "not recorded"}) has no files`); continue; }
    // the base is the right one only if the candidate differs from it in its recorded changes alone
    const changed = Array.isArray(meta.changed) ? new Set(meta.changed.map(String)) : null;
    const stray = Object.keys(cand).filter((p) => cand[p] !== base[p] && changed && !changed.has(p));
    if (stray.length) { skip(`it differs from ${baseId} outside its recorded changes (${stray.join(", ")}): wrong base`); continue; }
    let files: Files;
    let merged: string[] | undefined;
    let championId = "";
    if (sameFiles(base, champion)) files = cand;
    else {
      const rb = rebaseParts(cand, base, champion);
      if (rb.conflicts.length) {
        // D92 addendum 2: a 3-way merge of each conflicting file first (git merge-file); all clean -> carried as merged
        championId = opts.championId ?? currentChampionId(runDir, generation, champion) ?? "the current champion";
        const m = threeWay(champion, base, cand, rb.conflicts);
        const what = `it and the current champion both changed ${rb.conflicts.join(", ")} (from ${baseId}), differently`;
        if (m.files) {
          files = { ...rb.files, ...m.files };
          merged = rb.conflicts;
        } else if (opts.merge && !out.merges?.length && m.hunks > 0) {
          out.merges = [{ round: r.round, gen: r.gen, label, reason: r.reason, baseId, championId, base, carried: cand, champion,
            conflicts: rb.conflicts, rebased: rb.files, hunks: m.hunks }];
          skip(`conflict: ${what}, ${m.hunks} conflicting hunk(s) in a 3-way merge: the drafter's merge slot (D92 addendum 2)`);
          continue;
        } else {
          out.conflicts.push({ round: r.round, gen: r.gen, label, files: rb.conflicts });
          skip(`conflict: ${what}${m.error ? ` (3-way merge failed: ${m.error})` : `, ${m.hunks} conflicting hunk(s) in a 3-way merge`}`);
          continue;
        }
      } else files = rb.files;
    }
    if (!Object.keys(files).some((p) => files[p] !== champion[p])) { skip("it changes nothing against the current champion"); continue; }
    if (out.drafts.length >= slots) {
      if (r.deferred) {   // era2-l11-gate-fix: never dropped: it waits in the queue for the next generation's slots
        out.waiting = [...(out.waiting ?? []), { round: r.round, gen: r.gen, label, ...(r.deferred.origin ? { origin: r.deferred.origin } : {}),
          ...(r.deferred.note ? { note: r.deferred.note } : {}) }];
        skip(`queued: no slot left in this generation (${Math.max(0, slots)} for carries); it stays in the queue, first in, first out`);
        continue;
      }
      skip(opts.drafterSlot === false ? `no slot left (${Math.max(0, slots)} for carries: D113 rule 8, every slot of the generation)`
        : `no slot left (the drafter keeps at least one; ${Math.max(0, slots)} for carries)`);
      continue;
    }
    const rationale = `${r.deferred ? `${deferredRationalePrefix(r.round)} (one candidate per generation; the drafter's choice ` +
      `#${r.deferred.rank + 1} of generation ${r.gen})` : `${carryRationalePrefix(r.round)} (${shortReason(r.reason)})`}, its mechanism never measured. Unchanged ` +
      `from generation ${r.gen} except ${merged ? `3-way merged onto champion ${championId}, no conflicting hunks ` +
        `(${merged.join(", ")}; every other file rebased)` : "rebased onto the current champion"}.` +
      (typeof meta.rationale === "string" && meta.rationale.trim() ? `\n\n${meta.rationale}` : "");
    const combines = Array.isArray(meta.combines) && meta.combines.length && meta.combines.every((x) => typeof x === "string")
      ? meta.combines as string[] : undefined;
    // the core has no label rule beyond non-empty (core/drafter.ts), so the label is not truncated
    out.drafts.push({ label: `carried-${opts.queue ? label.replace(/^(carried-)+/, "") : label}`, rationale, files, round: r.round, gen: r.gen,
      ...(r.deferred ? { deferred: true, ...(r.deferred.origin ? { origin: r.deferred.origin } : {}), ...(r.deferred.note ? { note: r.deferred.note } : {}) } : {}),
      ...(opts.fields && combines ? { fields: { combines } } : {}), ...(merged ? { merged } : {}) });
  }
  operatorCarries(generation, champion, runDir, slots, out, opts);   // D104 addendum: the operator's carry file
  return out;
}

// ---------------------------------------------------------------- D104 addendum: the operator's carry file
// driver/carry-candidates-lineage-<n>.json (outside the digest, written by the operator):
//   {"gen": 1, "why": "<the rationale's first words>", "decision": "D104" (optional),
//    "carry": [{"from": "<abs source cand dir>", "base": "<abs dir of the harness it was drafted against>",
//               "drop": ["start-library.json"], "label": "<optional>"}]}
// Generation `gen` puts each source candidate in itself (after D78's start library and the D92 rulings, in file order),
// as the current champion's files plus the source's own changes against its base (D92's rebase / 3-way merge / merge
// slot), without the dropped files (a dropped file is the base's: unchanged). Without the file nothing changes.

/** What the dossier says about an operator carry (D104 addendum). */
export interface OperatorCarryNote { why: string; summary: string; from: string }

export interface OperatorCarryEntry { from: string; base: string; drop: string[]; label?: string }
export interface OperatorCarryFile { path: string; gen: number; why: string; decision: string; carry: OperatorCarryEntry[] }

/** The lineage number of a run dir (runs/lineage-<n>); inside a whole-generation rehearsal (scripts/rehearse.py: its run
 * dir is OUT/run, JH_REHEARSE_OUT set) the lineage it rehearses, JH_REHEARSE_LINEAGE, so the operator files of that
 * lineage (mirrored into its JH_DRIVER_DIR) are read as the lineage reads them. */
export function runLineage(runDir: string, env: NodeJS.ProcessEnv = process.env): string | undefined {
  return /lineage-(\d+)$/.exec(resolve(runDir || "."))?.[1]
    ?? (env.JH_REHEARSE_OUT && /^\d+$/.test(env.JH_REHEARSE_LINEAGE ?? "") ? env.JH_REHEARSE_LINEAGE : undefined);
}

/** The operator's carry file of the run dir's lineage (runs/lineage-<n> -> <driver>/carry-candidates-lineage-<n>.json;
 * JH_DRIVER_DIR, else /data/jane-hegemon/driver), parsed; null without it or when it is malformed (logged). */
export function operatorCarryFile(runDir: string, env: NodeJS.ProcessEnv = process.env): OperatorCarryFile | null {
  const n = runLineage(runDir, env);
  if (!n) return null;
  const path = join(env.JH_DRIVER_DIR ?? "/data/jane-hegemon/driver", `carry-candidates-lineage-${n}.json`);
  if (!existsSync(path)) return null;
  let v: { gen?: unknown; why?: unknown; decision?: unknown; carry?: unknown };
  try {
    v = JSON.parse(readFileSync(path, "utf8")) as typeof v;
  } catch {
    console.error(`carry: ${path} is not JSON: no operator carry`);
    return null;
  }
  if (!Number.isInteger(v.gen) || !Array.isArray(v.carry)) {
    console.error(`carry: ${path} needs an integer gen and a carry list: no operator carry`);
    return null;
  }
  const carry: OperatorCarryEntry[] = [];
  for (const e of v.carry as { from?: unknown; base?: unknown; drop?: unknown; label?: unknown }[]) {
    if (typeof e?.from !== "string" || typeof e.base !== "string" || !e.from.startsWith("/") || !e.base.startsWith("/")) {
      console.error(`carry: ${path}: an entry without absolute from/base is skipped`);
      continue;
    }
    carry.push({ from: e.from.replace(/\/+$/, ""), base: e.base.replace(/\/+$/, ""),
      drop: Array.isArray(e.drop) ? e.drop.filter((x): x is string => typeof x === "string") : [],
      ...(typeof e.label === "string" && e.label.trim() ? { label: e.label.trim() } : {}) });
  }
  return { path, gen: v.gen as number, decision: typeof v.decision === "string" && v.decision.trim() ? v.decision.trim() : "D104",
    why: typeof v.why === "string" && v.why.trim() ? v.why.trim().replace(/[.\s]+$/, "") : "its mechanism was never tested", carry };
}

/** The marker an operator carry's rationale carries, by which a later generation knows it was carried already. */
export const operatorCarryMarker = (id: string): string => `(operator carry of ${id})`;

/** The source rationale without the sentences that build on a start library (the carry drops start-library.json, so
 * its "Base: <start-library candidate>" and "carried as start-library ..." sentences no longer hold). */
export function stripStartLibrarySentences(text: string): string {
  const drop = /start[- ]library|\bhybrid\b|hybrid-rs|stand-in fix|\bthe base\b|\bbase's\b|^Base: |^Its only failure was/i;
  return text.split(/\n\n+/).map((para) => {
    if (/^\s*[-*] /m.test(para)) return para.split("\n").filter((l) => !drop.test(l)).join("\n");
    return para.split(/(?<=[.!?])\s+(?=[A-Z*(])/).filter((x) => !drop.test(x)).join(" ");
  }).filter((x) => x.trim()).join("\n\n");
}

/** A summary of a mechanism the drafter may read: the first sentences of `text` that carry no Veil word, task id or
 * reserved number, at most `max` characters. */
export function safeSummary(text: string, max = 420): string {
  const out: string[] = [];
  let n = 0;
  const prose = text.split(/\n\n+/).filter((p) => !/^\s*[-*] /m.test(p) && !/:\s*$/.test(p.trim())).join(" ");
  for (const sent of prose.replace(/\s+/g, " ").split(/(?<=[.!?])\s+(?=[A-Z(])/)) {
    if (/\bT\d{3,4}\b|\bF[A-Za-z0-9]*-[0-9a-f]{8}\b|(?<![\w.])9\d{5}(?!\w)/.test(sent) || veilHits("jane/x.md", sent).length) continue;
    if (n + sent.length > max) break;
    out.push(sent);
    n += sent.length + 1;
  }
  return out.join(" ");
}

/** D104 addendum: generation `generation` carries the operator file's source candidates (into `out`, sharing `slots`
 * with the D92 carries before them). Each: the source's files (its dir but candidate.json) with the dropped files put
 * back to the base's, rebased onto the current champion as D92 rebases a carry (clean, 3-way merged, or the drafter's
 * merge slot with `opts.merge`); label `carried-<source label>` unless the file names one; rationale = the operator's
 * prefix, the source, then the source's own rationale without its start-library sentences. Skipped (logged): a file
 * for another generation, a source carried before in this run, a missing dir, a source that differs from its base
 * outside its recorded changes, one that changes nothing, and any beyond `slots`. */
export function operatorCarries(generation: number, champion: Files, runDir: string, slots: number, out: CarryOutcome,
  opts: { fields?: boolean; log?: boolean; merge?: boolean; championId?: string; file?: OperatorCarryFile | null } = {}): void {
  const f = opts.file !== undefined ? opts.file : operatorCarryFile(runDir);
  if (!f || f.gen !== generation) return;
  for (const e of f.carry) {
    const id = basename(e.from);
    const skip = (why: string) => {
      out.skipped.push({ round: id, why });
      if (opts.log !== false) console.error(`carry: generation ${generation} does not carry ${id} (operator file): ${why}`);
    };
    if (operatorCarriedBefore(runDir, id, generation)) { skip("an earlier generation carried it already"); continue; }
    if (!existsSync(e.from) || !existsSync(e.base)) { skip(`${existsSync(e.from) ? e.base : e.from} does not exist`); continue; }
    const src = readTree(e.from);
    const base = readTree(e.base);
    if (!Object.keys(src).length || !Object.keys(base).length) { skip("no files"); continue; }
    let meta: { label?: unknown; rationale?: unknown; changed?: unknown; combines?: unknown } = {};
    try {
      meta = JSON.parse(readFileSync(join(e.from, "candidate.json"), "utf8")) as typeof meta;
    } catch {
      // label and rationale fall back below
    }
    const changed = Array.isArray(meta.changed) ? new Set(meta.changed.map(String)) : null;
    const stray = Object.keys(src).filter((p) => src[p] !== base[p] && changed && !changed.has(p));
    if (stray.length) { skip(`it differs from ${e.base} outside its recorded changes (${stray.join(", ")}): wrong base`); continue; }
    const cand: Files = { ...src };
    for (const d of e.drop) {
      if (d in base) cand[d] = base[d];
      else delete cand[d];
    }
    const srcLabel = typeof meta.label === "string" && meta.label.trim() ? meta.label.trim() : id;
    let files: Files;
    let merged: string[] | undefined;
    let championId = "";
    const rb = rebaseParts(cand, base, champion);
    if (rb.conflicts.length) {
      championId = opts.championId ?? currentChampionId(runDir, generation, champion) ?? "the current champion";
      const m = threeWay(champion, base, cand, rb.conflicts);
      const what = `it and the current champion both changed ${rb.conflicts.join(", ")} (from ${e.base}), differently`;
      if (m.files) {
        files = { ...rb.files, ...m.files };
        merged = rb.conflicts;
      } else if (opts.merge && !out.merges?.length && m.hunks > 0) {
        out.merges = [{ round: id, gen: Number(/^g(\d+)-/.exec(id)?.[1] ?? 0), label: srcLabel,
          reason: `${f.why} (${f.decision})`, baseId: e.base, championId, base, carried: cand, champion,
          conflicts: rb.conflicts, rebased: rb.files, hunks: m.hunks }];
        skip(`conflict: ${what}, ${m.hunks} conflicting hunk(s) in a 3-way merge: the drafter's merge slot (D92 addendum 2)`);
        continue;
      } else {
        out.conflicts.push({ round: id, gen: Number(/^g(\d+)-/.exec(id)?.[1] ?? 0), label: srcLabel, files: rb.conflicts });
        skip(`conflict: ${what}${m.error ? ` (3-way merge failed: ${m.error})` : `, ${m.hunks} conflicting hunk(s) in a 3-way merge`}`);
        continue;
      }
    } else files = rb.files;
    if (!Object.keys(files).some((p) => files[p] !== champion[p])) { skip("it changes nothing against the current champion"); continue; }
    if (out.drafts.length >= slots) { skip(`no slot left (the drafter keeps at least one; ${Math.max(0, slots)} for carries)`); continue; }
    const orig = typeof meta.rationale === "string" ? stripStartLibrarySentences(meta.rationale.trim()) : "";
    const dropped = e.drop.filter((d) => src[d] !== base[d]);
    const rationale = `Carried by the operator (${f.decision}): ${f.why} ${operatorCarryMarker(id)}. Its own changes ` +
      `(${[...new Set(Object.keys(files).filter((p) => files[p] !== champion[p]))].sort().join(", ")}) ` +
      `${merged ? `3-way merged onto champion ${championId}, no conflicting hunks (${merged.join(", ")})` : "rebased onto the current champion"}` +
      `${dropped.length ? `, without ${dropped.join(", ")}: its day, nights and dev start from the current library` : ""}.` +
      (orig ? `\n\n${orig}` : "");
    const combines = Array.isArray(meta.combines) && meta.combines.every((x) => typeof x === "string")
      ? (meta.combines as string[]).filter((c) => !e.drop.some((d) => c.endsWith(`/${areaOf(d)}`))) : undefined;
    out.drafts.push({ label: e.label ?? `carried-${srcLabel}`, rationale, files, round: id,
      gen: Number(/^g(\d+)-/.exec(id)?.[1] ?? 0),
      ...(opts.fields && combines?.length ? { fields: { combines } } : {}), ...(merged ? { merged } : {}),
      operator: { why: f.why, summary: safeSummary(orig), from: id } });
  }
}

/** Did a generation of this run before `generation` carry the operator file's source `id` (its rationale's marker)? */
export function operatorCarriedBefore(runDir: string, id: string, generation: number): boolean {
  const gens = join(runDir, "gens");
  if (!existsSync(gens)) return false;
  const mark = operatorCarryMarker(id);
  for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d) && Number(d.slice(4)) < generation)) {
    const cands = join(gens, g, "cands");
    if (!existsSync(cands)) continue;
    for (const c of readdirSync(cands)) {
      try {
        const meta = JSON.parse(readFileSync(join(cands, c, "candidate.json"), "utf8")) as { rationale?: unknown };
        if (typeof meta.rationale === "string" && meta.rationale.includes(mark)) return true;
      } catch {
        // a half-written candidate dir carried nothing
      }
    }
  }
  return false;
}

/** The rounds whose carry is done (an earlier generation carried it) or happens in this generation (`now`): the
 * dossier's voided list leaves them out (they are not to be resubmitted). */
export function carriedRounds(runDir: string, generation: number, now: Iterable<string> = []): Set<string> {
  const out = new Set(now);
  for (const r of carryRulings(runDir)) if (carriedBefore(runDir, r.round, generation)) out.add(r.round);
  return out;
}

/** The dossier lines on carried candidates: the slot each one takes (`taken`: all of this generation's required
 * drafts, the start library's included), and each conflict as a soft ask. Words that never reach Jane are kept out. */
export function carryDossier(outcome: CarryOutcome, count: number, taken: number): string[] {
  const lines: string[] = [];
  const k = Math.max(0, count - taken);
  for (const d of outcome.drafts) {
    if (d.operator) {   // D104 addendum: an operator carry of a mechanism that was never tested
      lines.push("", `## One slot of this generation is already taken: ${d.label} (operator carry)`, "",
        `${d.label} was drafted in an earlier generation (${d.operator.from}) and never tested: that generation started ` +
          "every candidate from a reset start library, so its score measured the reset, not this mechanism. The operator " +
          "puts it in itself, on the current champion and the current library (its start library left out), unchanged " +
          `otherwise${d.merged ? ` (merged onto the current champion: ${d.merged.join(", ")})` : ""}; you do not draft it.` +
          (d.operator.summary ? ` What it does: ${d.operator.summary}` : ""));
      continue;
    }
    if (d.deferred) {   // D122: a drafted candidate deferred untested (one candidate per generation); the ruling: no ids
      lines.push("", `## One slot of this generation is already taken: ${d.label} (D122, queued)`, "",
        `${d.label} was drafted in generation ${d.origin?.gen ?? d.gen} and not tested yet: one candidate is tested per ` +
          "generation, so it is carried, unchanged except " + (d.merged ? `merged onto the current champion (${d.merged.join(", ")}: ` +
          "both changed different passages)" : "rebased onto the current champion") + "; you do not draft it, and you may name " +
          "it as the one tested now (first_choice). Draft the other " +
          `${k} slot${k === 1 ? "" : "s"}, each a different mechanism from it and from each other; do not resubmit it.`);
      continue;
    }
    lines.push("", `## One slot of this generation is already taken: ${d.label} (D92)`, "",
      `${d.label} is carried after a rig defect voided it in generation ${d.gen} (${d.round}): its mechanism was never ` +
        `measured, so the operator puts it in itself, unchanged except ${d.merged ? "merged onto the current champion " +
          `(${d.merged.join(", ")}: both changed different passages)` : "rebased onto the current champion"}; you do not ` +
        `draft it. Draft the other ${k} slot${k === 1 ? "" : "s"}, each a different mechanism from it and from each other; ` +
        "do not resubmit it.");
  }
  const ops = outcome.drafts.filter((x) => x.operator).length;
  if (ops) lines.push("", `Draft the other ${k} slot${k === 1 ? "" : "s"}, ${k === 1 ? "a" : "each a"} different mechanism from ` +
    `${ops > 1 ? `the ${ops} carried ones` : "the carried one"}${k > 1 ? " and from each other" : ""}; do not resubmit ` +
    `${ops > 1 ? "them" : "it"} or a near-copy of ${ops > 1 ? "them" : "it"}.`);
  // D92 addendum 2: the merge slot (the drafter's first slot)
  for (const m of outcome.merges ?? []) lines.push(...mergeSlotDossier(m, count, taken));
  for (const c of outcome.conflicts) {
    lines.push("", `## A voided mechanism to build again (D92): ${c.label}`, "",
      `${c.label} (${c.round}) was voided for a rig defect in generation ${c.gen} and was to be carried into this ` +
        `generation, but the current champion changed ${c.files.join(", ")} differently, so it is not carried. If its ` +
        "mechanism still applies on top of the current champion, build it again in one of your slots, on the " +
        "champion's files (its rationale may cite the round).");
  }
  return lines;
}

// ---------------------------------------------------------------- D92 addendum 2: the merge slot (overseer, Nov 22)
// A carried candidate whose files conflict with the current champion is neither copied (that would undo half the
// champion's change) nor asked for softly: the drafter's first slot rebuilds it merged onto the champion's change
// (`merges: "<carried id>"`), and the lint checks that slot as a merge (mergeProblems), not as a near-duplicate. No
// other drafted slot is accepted before it; after MERGE_MISSES_MAX refused attempts the requirement is waived.

const MERGE_TIMEOUT_MS = 30_000;

/** The current champion's id: gens/gen-<generation>/'s record or dossier heading (championIdAt), else state.json's.
 * With `champion`: only an id whose files are exactly those (else a drafted candidate whose files are), else null. */
export function currentChampionId(runDir: string, generation: number, champion?: Files): string | null {
  const ids: string[] = [];
  const id = championIdAt(runDir, generation);
  if (id) ids.push(id);
  try {
    const st = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { champion?: { id?: unknown } };
    if (typeof st.champion?.id === "string" && st.champion.id) ids.push(st.champion.id);
  } catch {
    // no state
  }
  if (!champion) return ids[0] ?? null;
  const is = (x: string) => {
    const f = championFilesById(runDir, x);
    return f !== null && sameFiles(f, champion);
  };
  const hit = ids.find(is);
  if (hit) return hit;
  const gens = join(runDir, "gens");
  try {
    for (const g of readdirSync(gens).filter((d) => /^gen-\d+$/.test(d))) {
      const cands = join(gens, g, "cands");
      if (!existsSync(cands)) continue;
      for (const c of readdirSync(cands).sort()) if (is(c)) return c;
    }
  } catch {
    // no gens
  }
  return null;
}

/** One file's 3-way merge: `git merge-file -p <champion> <base> <carried>` on temp files under os.tmpdir() (30 s cap),
 * a missing side as an empty file. `conflicts`: git's count of conflicting hunks (0 = clean). `diff3`: conflicts show
 * the base's text too; `union`: both sides' lines kept (no markers). null when git fails. */
export function mergeFile3(champion: string | undefined, base: string | undefined, carried: string | undefined,
  opts: { labels?: [string, string, string]; diff3?: boolean; union?: boolean } = {}): { text: string; conflicts: number } | null {
  let dir = "";
  try {
    dir = mkdtempSync(join(tmpdir(), "jh-merge-"));
    const put = (name: string, text: string | undefined) => {
      const p = join(dir, name);
      writeFileSync(p, text ?? "");
      return p;
    };
    const c = put("champion", champion), b = put("base", base), v = put("carried", carried);
    const [lc, lb, lv] = opts.labels ?? ["champion", "base", "carried"];
    const r = spawnSync("git", ["merge-file", "-p", ...(opts.diff3 ? ["--diff3"] : []), ...(opts.union ? ["--union"] : []),
      "-L", lc, "-L", lb, "-L", lv, c, b, v],
    { encoding: "utf8", timeout: MERGE_TIMEOUT_MS, maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, GIT_TERMINAL_PROMPT: "0" } });
    // exit status: the number of conflicts (at most 127), negative (255) on error
    if (r.error || r.status === null || r.status > 127) return null;
    return { text: r.stdout, conflicts: r.status };
  } catch {
    return null;
  } finally {
    if (dir) rmSync(dir, { recursive: true, force: true });
  }
}

/** 3-way merges of `paths` (the champion's file as the current one): `files` when every one is clean, else the total
 * count of conflicting hunks (or the error). */
function threeWay(champion: Files, base: Files, cand: Files, paths: string[]): { files?: Files; hunks: number; error?: string } {
  const files: Files = {};
  let hunks = 0;
  for (const p of paths) {
    const m = mergeFile3(champion[p], base[p], cand[p]);
    if (!m) return { hunks: 0, error: `git merge-file failed on ${p}` };
    hunks += m.conflicts;
    files[p] = m.text;
  }
  return hunks === 0 ? { files, hunks } : { hunks };
}

/** A unified diff of two texts (`diff -u`, 30 s cap), "" when they are equal. */
export function unifiedDiff(a: string | undefined, b: string | undefined, labelA: string, labelB: string): string {
  if ((a ?? "") === (b ?? "")) return "";
  let dir = "";
  try {
    dir = mkdtempSync(join(tmpdir(), "jh-diff-"));
    writeFileSync(join(dir, "a"), a ?? "");
    writeFileSync(join(dir, "b"), b ?? "");
    const r = spawnSync("diff", ["-u", "--label", labelA, "--label", labelB, join(dir, "a"), join(dir, "b")],
      { encoding: "utf8", timeout: MERGE_TIMEOUT_MS, maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "pipe"] });
    if (r.status === 1) return r.stdout.replace(/\n$/, "");
    return `(no diff: ${r.error ? String(r.error) : (r.stderr || `diff exited ${r.status}`).trim()})`;
  } catch (error) {
    return `(no diff: ${String(error)})`;
  } finally {
    if (dir) rmSync(dir, { recursive: true, force: true });
  }
}

/** The conflict blocks of a merge-file output (from a `<<<<<<<` line to its `>>>>>>>` line). */
export function conflictHunks(merged: string): string[] {
  const out: string[] = [];
  let cur: string[] | null = null;
  for (const line of merged.split("\n")) {
    if (cur === null) {
      if (line.startsWith("<<<<<<<")) cur = [line];
      continue;
    }
    cur.push(line);
    if (line.startsWith(">>>>>>>")) {
      out.push(cur.join("\n"));
      cur = null;
    }
  }
  return out;
}

/** The drafter's merge slot for one carried candidate (carriedDrafts `merges`). */
export interface MergeSlot {
  round: string; gen: number; label: string; reason: string;
  /** the champion the carried candidate was drafted against (B) and the current one (C) */
  baseId: string; championId: string;
  base: Files; carried: Files; champion: Files;
  /** the files both changed differently (a 3-way merge left conflicting hunks in at least one of them) */
  conflicts: string[];
  /** every other file rebased: what the merge holds where only one side changed a file */
  rebased: Files;
  /** conflicting hunks over `conflicts` (git merge-file) */
  hunks: number;
}

/** Refused attempts at the merge slot in one draft before the requirement is waived (never a stalled draft). */
export const MERGE_MISSES_MAX = 4;

/** The waiver point for `drafterSlots` drafted slots: MERGE_MISSES_MAX, but never later than the core's last repair
 * round (core/drafter.ts MAX_REPAIR_ROUNDS = 2: every slot is refused in rounds 0 and 1 while no merge is accepted, so
 * after 2 x slots misses round 2 must accept; with one drafted slot that is 2). */
export const mergeMissesMax = (drafterSlots: number): number => Math.max(1, Math.min(MERGE_MISSES_MAX, 2 * Math.max(1, drafterSlots)));

/** The drafter's line for the `merges` manifest field (D92 addendum 2). */
export const MERGES_FIELD_DOC = "only for the merge slot (D92), when the evidence asks for one: the id of the carried " +
  "candidate whose mechanism this candidate merges onto the champion's files (the id the evidence names). Leave the " +
  "field out otherwise.";

interface MergeState extends MergeSlot {
  digest: string; generation: number; runDir: string; drafterSlots: number;
  misses: number; accepted: boolean; waived: boolean;
}
/** The merge slot requiredDrafts opened for this generation (null: none). */
let mergeSlot: MergeState | null = null;

/** Open the merge slot for this generation (requiredDrafts does; `drafterSlots`: the slots left to the drafter). */
export function pendMerge(slot: MergeSlot, champion: Files, drafterSlots: number, ctx: { generation: number; runDir: string }): void {
  mergeSlot = { ...slot, champion, digest: championDigest(champion), generation: ctx.generation, runDir: ctx.runDir,
    drafterSlots, misses: 0, accepted: false, waived: false };
}

/** The merge slot's state (tests, the dry run). */
export function mergeSlotState(): { round: string; misses: number; accepted: boolean; waived: boolean; max: number } | null {
  return mergeSlot ? { round: mergeSlot.round, misses: mergeSlot.misses, accepted: mergeSlot.accepted, waived: mergeSlot.waived,
    max: mergeMissesMax(mergeSlot.drafterSlots) } : null;
}

const lineSet = (text: string | undefined): Set<string> => new Set(normLines(text ?? ""));
const addedLines = (text: string | undefined, base: string | undefined): string[] => {
  const b = lineSet(base);
  return [...lineSet(text)].filter((l) => !b.has(l));
};
const pct = (kept: number, n: number): string => `${(n ? (100 * kept) / n : 100).toFixed(1)} %`;

/** The merge lint (D92 addendum 2) for a candidate declaring `merges: <round>`; [] when it is the merge. With B the
 * carried candidate's base, C the champion, V the carried candidate (lines: non-blank, normalised as D51's):
 * (a) every file V changed and C did not is V's (a file both changed identically: that text);
 * (b) in every conflicting file, >= 90 % of the lines C added against B are there;
 * (c) >= 70 % of the lines V added against B are there, over the conflicting files together;
 * (d) no other file differs from C; start-library.json always stays C's.
 * Every problem names its letter and carries the measured shares. */
export function mergeProblems(files: Files, champion: Files, slot: Pick<MergeSlot, "round" | "label" | "base" | "carried" | "conflicts" | "rebased">): string[] {
  const full: Files = { ...champion, ...files };
  const B = slot.base, V = slot.carried;
  const conflicts = [...slot.conflicts].sort();
  const vChanged = [...new Set([...Object.keys(V), ...Object.keys(B)])].filter((p) => V[p] !== B[p] && p !== START_LIBRARY).sort();
  const vSet = new Set(vChanged);
  const a = vChanged.filter((p) => !conflicts.includes(p) && full[p] !== slot.rebased[p]);
  const b = conflicts.map((p) => {
    const add = addedLines(champion[p], B[p]);
    const have = lineSet(full[p]);
    return { p, kept: add.filter((l) => have.has(l)).length, n: add.length };
  });
  let cKept = 0, cN = 0;
  for (const p of conflicts) {
    const add = addedLines(V[p], B[p]);
    const have = lineSet(full[p]);
    cKept += add.filter((l) => have.has(l)).length;
    cN += add.length;
  }
  const d = [...new Set([...Object.keys(full), ...Object.keys(champion)])].filter((p) => !vSet.has(p) && full[p] !== champion[p]).sort();
  const measured = `[measured: the champion's added lines kept ${b.map((x) => `${pct(x.kept, x.n)} of ${x.n} in ${x.p}`).join(", ")}; ` +
    `${slot.label}'s added lines kept ${pct(cKept, cN)} of ${cN}]`;
  const fails: string[] = [];
  if (a.length) {
    fails.push(`(a) ${a.join(", ")} must be exactly ${slot.label}'s version (only it changed ${a.length === 1 ? "that file" : "those files"} ` +
      "against the champion's): take it as it is");
  }
  for (const x of b) {
    if (x.n && x.kept / x.n < 0.9) {
      fails.push(`(b) ${x.p} keeps ${pct(x.kept, x.n)} of the ${x.n} non-blank lines the champion added there (needs >= 90 %): ` +
        "start from the champion's file and keep every change it made");
    }
  }
  if (cN && cKept / cN < 0.7) {
    fails.push(`(c) ${conflicts.join(", ")} keep${conflicts.length === 1 ? "s" : ""} ${pct(cKept, cN)} of the ${cN} non-blank lines ` +
      `${slot.label} added there (needs >= 70 %): add its mechanism, combining it with the champion's where both touched ` +
      "the same passage");
  }
  if (d.length) {
    fails.push(`(d) ${d.join(", ")} differ${d.length === 1 ? "s" : ""} from the champion's, but ${slot.label} did not change ` +
      `${d.length === 1 ? "it" : "them"} (start-library.json always stays the champion's): leave ${d.length === 1 ? "it" : "them"} ` +
      "as the champion has them");
  }
  return fails.map((f) => `D92 merge of ${slot.round}: ${f} ${measured}`);
}

/** The refusal of a drafted slot while the merge is pending. */
export function mergeNeedMessage(slot: Pick<MergeSlot, "round" | "label">): string {
  return `D92 merge slot: no slot is accepted before this generation's merge of the carried candidate ${slot.round} ` +
    `("${slot.label}") onto the champion, declared with the field merges: "${slot.round}" (the evidence section ` +
    `"The first of your slots is a merge" says how to build it). Exactly one slot is the merge, the first you draft. If ` +
    "another of your slots already is that merge, resubmit this one unchanged: it is checked as usual once the merge is " +
    "accepted. Otherwise make this slot the merge, and resubmit your other slots unchanged.";
}

function acceptMerge(ms: MergeState, files: Files, champion: Files, champ: string, now: number, waived: boolean): string[] {
  const change = changeSet(files, champion);
  // the merge is one of the generation's slots (D62's combination slot is still asked of the others), never its
  // combination nor its F candidate
  draftSeen = { ...draftSeen, at: now, changes: [...draftSeen.changes, change], kinds: [...draftSeen.kinds, undefined],
    fCands: [...draftSeen.fCands, false] };
  requiredSeen = { champion: champ, entries: [...(requiredSeen?.champion === champ ? requiredSeen.entries : []),
    { change, kind: undefined, f: false }] };
  ms.accepted = true;
  console.error(`D92: generation ${ms.generation} has its merge of ${ms.round} onto ${ms.championId} ` +
    `(${waived ? "after the waiver" : `${ms.misses} refused attempt(s) before it`})`);
  return [];
}

function waiveMerge(ms: MergeState): void {
  ms.waived = true;
  console.error(`carry merge waived for generation ${ms.generation}: ${ms.misses} refused attempts at the merge of ${ms.round} ` +
    `onto ${ms.championId} (D92 addendum 2, max ${mergeMissesMax(ms.drafterSlots)}); the draft goes on without the merge requirement`);
  if (ms.runDir && timingOn()) {
    void event(ms.runDir, { event: "carry-merge-waived", gen: ms.generation, round: ms.round, champion: ms.championId, misses: ms.misses })
      .catch(() => undefined);
  }
}

const declaresMerge = (v: unknown): boolean => v !== undefined && v !== null && !(typeof v === "string" && !v.trim()) &&
  !(Array.isArray(v) && v.length === 0);
const mergeTarget = (v: unknown): string | null => (typeof v === "string" ? v.trim() : Array.isArray(v) && v.length === 1 &&
  typeof v[0] === "string" ? v[0].trim() : null);

/** noveltyLint's merge gate: null = lint as usual (no merge slot, or it is settled); else the problems ([] = the merge,
 * accepted). Every refused attempt while the merge is pending counts toward the waiver. */
function mergeGate(files: Files, champion: Files, champ: string, prior: () => PriorCandidate[], now: number,
  opts: NonNullable<Parameters<typeof noveltyLint>[4]>): string[] | null {
  const ms = mergeSlot && mergeSlot.digest === champ ? mergeSlot : null;
  const declared = declaresMerge(opts.merges);
  if (!ms) {
    return declared ? [`D92: merges: this generation asks for no merge (the field is only for the merge the evidence ` +
      "asks for): leave it out"] : null;
  }
  if (ms.accepted) {
    return declared ? [`D92: merges: this generation's merge of ${ms.round} is already accepted; this slot is another ` +
      "mechanism: leave the field out"] : null;
  }
  const target = declared ? mergeTarget(opts.merges) : null;
  if (!ms.waived && ms.misses >= mergeMissesMax(ms.drafterSlots)) waiveMerge(ms);
  if (ms.waived) {
    // a merge that passes is still the merge; a failing declaration is ignored and the slot linted as usual
    if (target === ms.round) {
      const mp = mergeProblems(files, champion, ms);
      if (mp.length === 0 && opts.commit !== false) return acceptMerge(ms, files, champion, champ, now, true);
      if (mp.length) console.error(`D92: the merges declaration is ignored after the waiver (${mp.join("; ")})`);
    }
    return null;
  }
  let problems: string[];
  if (!declared) {
    // what the usual checks would say of it as well, so its repair fixes everything at once (no counter moves)
    const keep = { comboMisses: draftSeen.comboMisses, fMisses: draftSeen.fMisses };
    let also: string[] = [];
    try {
      also = noveltyLint(files, champion, prior, now, { ...opts, commit: false, probe: true, merges: undefined });
    } catch {
      also = [];
    } finally {
      draftSeen.comboMisses = keep.comboMisses;
      draftSeen.fMisses = keep.fMisses;
    }
    problems = [mergeNeedMessage(ms), ...also];
  } else if (target !== ms.round) {
    problems = [`D92 merge slot: merges names ${JSON.stringify(opts.merges)}, but the merge this generation asks for is of ` +
      `${ms.round} ("${ms.label}"): declare merges: "${ms.round}" on the merge`];
  } else {
    problems = mergeProblems(files, champion, ms);
    if (problems.length === 0) {
      if (opts.commit !== false) return acceptMerge(ms, files, champion, champ, now, false);
      ms.misses += 1;   // refused by another check (the pack's allowlist / Veil / time plan): the pack returns those
      return [];
    }
  }
  ms.misses += 1;
  return problems;
}

const fenceFor = (text: string): string => "`".repeat(Math.max(3, ...[...text.matchAll(/`+/g)].map((m) => m[0].length + 1)));

/** The dossier section on the merge slot: the carried candidate (label, id, reason), the instruction, its changes
 * against its base (the mechanism to rebuild), the champion's own changes in the same files, and the conflicting
 * passages. Words that never reach Jane are kept out of the fixed text. */
export function mergeSlotDossier(m: MergeSlot, count: number, taken: number): string[] {
  const k = Math.max(1, count - taken);
  const vChanged = [...new Set([...Object.keys(m.carried), ...Object.keys(m.base)])].filter((p) => m.carried[p] !== m.base[p]).sort();
  const only = vChanged.filter((p) => !m.conflicts.includes(p) && m.champion[p] === m.base[p] && p !== START_LIBRARY);
  const block = (lang: string, text: string): string[] => {
    const f = fenceFor(text);
    return [`${f}${lang}`, text, f];
  };
  const mine = vChanged.map((p) => unifiedDiff(m.base[p], m.carried[p], `${m.baseId}/${p}`, `${m.round}/${p}`)).filter(Boolean).join("\n");
  const theirs = vChanged.filter((p) => m.champion[p] !== m.base[p])
    .map((p) => unifiedDiff(m.base[p], m.champion[p], `${m.baseId}/${p}`, `${m.championId}/${p}`)).filter(Boolean).join("\n");
  const hunks: string[] = [];
  for (const p of m.conflicts) {
    // git's default style: its blocks are the hunks it counts (--diff3 splits them further); the text both started from
    // is in the two diffs above
    const r = mergeFile3(m.champion[p], m.base[p], m.carried[p], { labels: [`champion ${m.championId}`, m.baseId, `carried ${m.round}`] });
    conflictHunks(r?.text ?? "").forEach((h, i) => hunks.push(`${p}, passage ${i + 1}:`, h, ""));
  }
  const n = hunks.length / 3;
  return ["", `## The first of your slots is a merge (D92): ${m.label}`, "",
    `${m.label} (${m.round}) was voided for a rig defect in generation ${m.gen} (${shortReason(m.reason)}): its mechanism ` +
      `was never measured, so the operator carries it into this generation. It was drafted on ${m.baseId}; the current ` +
      `champion ${m.championId} changed ${m.conflicts.join(", ")} differently since, with ${m.hunks} conflicting ` +
      `passage${m.hunks === 1 ? "" : "s"} no automatic merge resolves, so it is not copied in (that would undo the ` +
      "champion's change there).", "",
    `One of your slots, the first you draft, must be this merge. Start from the champion's files, keep every change the ` +
      `champion made, and add the carried mechanism. Where both touched the same passage, combine them so both behaviours ` +
      `hold. Declare it with the field \`merges: "${m.round}"\`. Leave start-library.json and files neither touched alone. ` +
      "Draft your other slots as usual.", "",
    `It is one of your ${k} slot${k === 1 ? "" : "s"}` +
      (k > 1 ? `; the other ${k - 1} are each a different mechanism from it and from each other` : "") +
      `. It is checked as a merge, not as a new mechanism (never a near-duplicate of ${m.label} or of the champion): ` +
      (only.length ? `${only.join(", ")} exactly as ${m.label} has ${only.length === 1 ? "it" : "them"}; ` : "") +
      `in ${m.conflicts.join(", ")}, at least 90 % of the lines the champion added and, together, at least 70 % of the ` +
      `lines ${m.label} added; every other file as the champion's. No other slot is accepted before it.`, "",
    `### ${m.label}'s changes against ${m.baseId} (the mechanism to rebuild)`, "", ...block("diff", mine), "",
    `### The champion's own changes in the same files against ${m.baseId}`, "",
    ...(theirs ? block("diff", theirs) : ["(none)"]), "",
    `### The conflicting passages (${n})`, "",
    "Each shows the champion's text, then the carried candidate's; the text both started from is in the diffs above.", "",
    ...block("", hunks.join("\n").replace(/\n+$/, ""))];
}

/** The component ledger, or undefined when it cannot be built (the dossier fails open). */
function ledgerOrNone(): Ledger | undefined {
  try {
    return ledgerFor();
  } catch {
    return undefined;
  }
}

/** The champion round's library (round.json library_out, else library_in); null when there is none. */
export function championLibrary(runDir: string, championId: string): LibraryStructure | null {
  const p = join(runDir, "rounds", championId, "round.json");
  if (!existsSync(p)) return null;
  try {
    const r = JSON.parse(readFileSync(p, "utf8")) as { library_out?: string; library_in?: string };
    const dir = r.library_out ?? r.library_in;
    return dir ? libraryStructure(dir) : null;
  } catch {
    return null;
  }
}

/** The champion library's structure (overseer review, Nov 18): facts computed from its sources, never from any task's
 * results, so they leak nothing. A library that answers only for named tasks or work ids gives a never-seen task
 * nothing from its fast layer (decide() returns None, default_decide retries plainly). */
export interface LibraryStructure {
  files: string[];
  taskGates: string[];      // "r1.py:248 decide: task != \"P4a\""
  workIdGates: string[];    // "r1.py:234 accept: wid in (2 work ids)"
  classes: string[];        // "R2(R1)"
  broadExcepts: number;
  swallowing: number;
  /** D56: a Rust library (rust/Cargo.toml): the fields below; `files` = its crates, `classes` = versioned code units. */
  lang?: "rust";
  rsFiles?: number;
  wildcardArms?: string[];   // "jl-skills/src/recovery.rs:31: _ =>"
  allows?: number;           // #[allow(..)] / #[expect(..)] attributes
  /** where the library answers the hand-watching questions (monitor / hold): "r1.py:228 hold" */
  holdHooks?: string[];
}

/** The stack's L2-off semantics for hand watching (overseer, Nov 18): a fact about the frozen supervisor, not a task. */
export const UNSURE_HOLD_LINE = (hooks: string[]): string =>
  `- Hand watching (${hooks.slice(0, 4).join(", ")}): with L2 off, the supervisor applies the library's monitor and ` +
  "hold answer even when the library marks it unsure (`confident: false`), because nobody else is asked. An unsure " +
  "\"hand in the work area\" therefore pauses the arm (up to 8 s, re-armed every cycle) exactly like a sure one: unsure " +
  "votes cost time on every shift. Where the library cannot tell, no answer (the routine's own behaviour) or no hand is " +
  "often better than an unsure hold. A candidate can design for this (a calibrated gate, evidence from more than one " +
  "frame or camera, hand evidence relative to the empty bench), and Jane's crystallizer skill can tell her the same.";

/** D56: a Rust library's structure from its sources (rust/): task-name and check-id string literals outside the
 * per-task crates (jl-tasks/), catch-all `_` match arms, discarded errors (`let _ =`, `.ok();`, `Err(_) =>`),
 * versioned code units (modules or crates named rN), allow/expect attributes. Facts from the sources only. */
export function rustLibraryStructure(libDir: string): LibraryStructure | null {
  const root = join(libDir, "rust");
  if (!existsSync(join(root, "Cargo.toml"))) return null;
  const rs: string[] = [];
  const crates: string[] = [];
  const walk = (d: string): void => {
    for (const e of readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (e.name === "target" || e.name.startsWith(".")) continue;
      const p = join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.name.endsWith(".rs")) rs.push(p);
      else if (e.name === "Cargo.toml" && d !== root) crates.push(d.slice(root.length + 1));
    }
  };
  walk(root);
  const out: LibraryStructure = { files: crates, taskGates: [], workIdGates: [], classes: [], broadExcepts: 0, swallowing: 0,
    lang: "rust", rsFiles: rs.length, wildcardArms: [], allows: 0, holdHooks: [] };
  for (const p of rs) {
    const rel = p.slice(root.length + 1);
    const taskCrate = /(^|\/)jl-tasks\//.test(rel);
    if (/(^|\/)r\d+(\.rs|\/)/.test(rel) || /(^|\/)jl-r\d+\//.test(rel)) {
      const unit = rel.split("/").find((x) => /^(jl-)?r\d+(\.rs)?$/.test(x));
      if (unit && !out.classes.includes(unit)) out.classes.push(unit);
    }
    let fn = "";
    readFileSync(p, "utf8").split("\n").forEach((line, i) => {
      const code = line.replace(/\/\/.*$/, "");
      const def = /\bfn (\w+)/.exec(code);
      if (def) fn = def[1];
      if (def && (def[1] === "monitor" || def[1] === "hold")) out.holdHooks!.push(`${rel}:${i + 1} ${def[1]}`);
      const where = `${rel}:${i + 1}${fn ? ` ${fn}` : ""}`;
      if (!taskCrate) {
        const tg = /"(P\d+[a-z]?|T\d{3,4})"/.exec(code);
        if (tg) out.taskGates.push(`${where}: ${code.trim().slice(0, 80)}`);
        const wg = /"([A-Z]\d*\.[a-z_]+\w*)"/.exec(code);
        if (wg) out.workIdGates.push(`${where}: answers check id "${wg[1]}" by name`);
      }
      if (/^\s*_\s*=>/.test(code) || /\|\s*_\s*=>/.test(code)) out.wildcardArms!.push(`${where}: _ =>`);
      if (/\blet\s+_\s*=|\.ok\(\)\s*;|Err\(_\)\s*=>/.test(code)) out.swallowing += 1;
      if (/#!?\[\s*(allow|expect)\s*\(/.test(code)) out.allows! += 1;
    });
  }
  return out;
}

export function libraryStructure(libDir: string): LibraryStructure | null {
  if (existsSync(join(libDir, "rust", "Cargo.toml"))) return rustLibraryStructure(libDir);   // D56
  const dir = join(libDir, "library");
  if (!existsSync(dir)) return null;
  const files = readdirSync(dir).filter((f) => f.endsWith(".py") && !f.startsWith("test_") && f !== "__init__.py").sort();
  const out: LibraryStructure = { files, taskGates: [], workIdGates: [], classes: [], broadExcepts: 0, swallowing: 0, holdHooks: [] };
  for (const f of files) {
    const lines = readFileSync(join(dir, f), "utf8").split("\n");
    let fn = "";
    lines.forEach((line, i) => {
      const def = /^\s*def (\w+)\(/.exec(line);
      if (def) fn = def[1];
      if (def && (def[1] === "monitor" || def[1] === "hold")) out.holdHooks!.push(`${f}:${i + 1} ${def[1]}`);
      const cls = /^class (\w+)\(([\w.]+)\)/.exec(line);
      if (cls) out.classes.push(`${cls[1]}(${cls[2]})`);
      const tg = /\btask\s*(!=|==)\s*["']([^"']+)["']|\btask\s+(not\s+in|in)\s*[([{]/.exec(line);
      if (tg) out.taskGates.push(`${f}:${i + 1} ${fn}: ${line.trim().replace(/^if\s+/, "").replace(/:$/, "").slice(0, 80)}`);
      const wg = /\bwid\s+(not\s+in|in)\s*\(([^)]*)\)|\bwid\s*(==|!=)\s*["']/.exec(line);
      if (wg) {
        const n = wg[2] ? wg[2].split(",").filter((x) => x.trim()).length : 1;
        out.workIdGates.push(`${f}:${i + 1} ${fn}: answers ${n} named work id${n === 1 ? "" : "s"} only`);
      }
      if (/^\s*except\s*(:|\(?\s*(Exception|BaseException)\b)/.test(line)) {
        out.broadExcepts += 1;
        const next = lines.slice(i + 1).find((x) => x.trim()) ?? "";
        if (/^\s*(pass|continue|break|return( None| False| \[\]| \{\}| ""| 0)?)\s*$/.test(next)) out.swallowing += 1;
      }
    });
  }
  return out;
}

/** The dossier section on the champion library's structure, with the lever it implies for the first-time score. */
export function libraryDossier(st: LibraryStructure | null): string[] {
  if (st?.lang === "rust") return rustLibraryDossier(st);
  if (!st || st.files.length === 0) return [];
  const lines = ["", "## The champion library's structure (from its sources; overseer code review, Nov 18)", ""];
  lines.push(`- Files: ${st.files.join(", ")}. Classes: ${st.classes.join(", ") || "none"}.` +
    (st.classes.length > 1 ? " Each night's version subclasses the one before (stacked by inheritance), so old " +
      "reflexes stay live under new ones and a fix lands only where its subclass overrides." : ""));
  if (st.taskGates.length)
    lines.push(`- Task gates: ${st.taskGates.join("; ")}. On any task not named there the fast layer contributes ` +
      "nothing: decide() returns None and the routine falls to default_decide (a plain retry of the stage).");
  if (st.workIdGates.length)
    lines.push(`- Work-id gates: ${st.workIdGates.join("; ")}. Any other place the routine asks to go on gets no answer.`);
  if (st.holdHooks?.length) lines.push(UNSURE_HOLD_LINE(st.holdHooks));
  if (st.broadExcepts)
    lines.push(`- ${st.broadExcepts} broad \`except Exception\` blocks (${st.swallowing} discard the error outright): ` +
      "a bug inside a reflex looks like \"no answer\" and is never seen in the night report.");
  if (st.taskGates.length || st.workIdGates.length)
    lines.push("", "**The clearest lever for the first-time score is a task-agnostic library.** Failure kinds and fixes " +
      "keyed to the routine's generic stages (approach, grasp, lift, transport, place, verify) and its structured " +
      "reasons, not to one task's strings, so a never-seen task gets every reflex. Jane's crystallizer skill should tell " +
      "her to prefer a general fix over a task-gated one. A candidate that has the night refactor toward one flat, " +
      "generic library (no task gates, no stacked subclasses, errors surfaced not swallowed) is welcome under D51; " +
      "its rationale should say how the night verifies the general fix on the train pool.");
  return lines;
}

/** D56: the dossier section for a Rust champion library. */
export function rustLibraryDossier(st: LibraryStructure): string[] {
  const cap = (xs: string[], n = 8) => xs.slice(0, n).join("; ") + (xs.length > n ? `; and ${xs.length - n} more` : "");
  const lines = ["", "## The champion library's structure (Rust, from its sources; D56)", ""];
  lines.push(`- Crates: ${st.files.join(", ") || "none"} (${st.rsFiles ?? 0} .rs files). ` +
    (st.classes.length ? `Versioned code units: ${st.classes.join(", ")}: if a night's version wraps or calls the one ` +
      "before, old behaviour stays live under new code; one flat codebase refactored in place is the rule." : "No versioned code units."));
  if (st.taskGates.length)
    lines.push(`- Task names outside the per-task crates (jl-tasks/): ${cap(st.taskGates)}. Code keyed to one task's name ` +
      "gives a never-seen task nothing there.");
  if (st.workIdGates.length) lines.push(`- Check ids answered by name outside jl-tasks/: ${cap(st.workIdGates)}.`);
  if (st.wildcardArms?.length)
    lines.push(`- Catch-all \`_ =>\` match arms: ${cap(st.wildcardArms)}. On the failure taxonomy every case must be ` +
      "spelled out (clippy's wildcard_enum_match_arm denies it on enums; other matches still hide unhandled cases).");
  if (st.swallowing)
    lines.push(`- ${st.swallowing} place(s) that discard an error (\`let _ =\`, \`.ok();\`, \`Err(_) =>\`): a bug there looks ` +
      "like \"no answer\" and never reaches the night report.");
  if (st.holdHooks?.length) lines.push(UNSURE_HOLD_LINE(st.holdHooks));
  lines.push(`- ${st.allows ?? 0} allow/expect attribute(s) (each must name one check and give its reason; the code gate ` +
    "refuses an allow of a whole group).");
  if (st.taskGates.length || st.workIdGates.length)
    lines.push("", "**The clearest lever for the first-time score is the generic skill set.** Failure kinds and fixes " +
      "keyed to the routine's generic stages and structured reasons, so a never-seen task gets every skill; task names " +
      "belong only in that task's own crate.");
  return lines;
}

/** D56: every round's library error counters (stage rows l1_errors, from floor.liberrors), aggregated per library over
 * the train (day) and dev (dev-off/dev-on) arms only; [] when no row carries a count (libraries without take_errors). */
export function libraryErrorsDossier(runDir: string): string[] {
  const roundsDir = join(runDir, "rounds");
  if (!existsSync(roundsDir)) return [];
  type Agg = { shifts: number; total: number; withErrors: number; kinds: Record<string, number> };
  const table = new Map<string, Agg>();
  for (const id of readdirSync(roundsDir).sort()) {
    const arms = join(roundsDir, id, "arms");
    if (!existsSync(arms)) continue;
    let libIn = "", libOut = "";
    try {
      const r = JSON.parse(readFileSync(join(roundsDir, id, "round.json"), "utf8")) as { library_in?: string; library_out?: string };
      libIn = basename(r.library_in ?? "");
      libOut = basename(r.library_out ?? r.library_in ?? "");
    } catch { /* a round without round.json: labelled by its id */ }
    const files = readdirSync(arms).sort();
    const seen = new Set<string>();   // scoring plan (stage/scoringplan.py): an R1 copy or a donor row is one episode
    const planRound = files.some((f) => f.endsWith(".plan.json"));   // no plan file: every row counted, as before
    for (const f of files) {
      const split = f === "day.json" ? "train" : /^dev-(off|on)(-n\d+)?(\.plan)?\.json$/.test(f) ? "dev" : null;
      if (!split) continue;
      // an arm scored under a scoring plan: its arms/<name>.plan.json is the arm (never also its pre-plan <name>.json)
      if (split === "dev" && !f.endsWith(".plan.json") && files.includes(f.replace(/\.json$/, ".plan.json"))) continue;
      let rows: Array<Record<string, unknown>>;
      try { rows = JSON.parse(readFileSync(join(arms, f), "utf8")); } catch { continue; }
      if (!Array.isArray(rows)) continue;
      const lib = (split === "train" ? libIn : libOut) || id;
      const key = `${lib}\u0000${split}`;
      for (const row of rows) {
        const e = row.l1_errors;
        if (!e || typeof e !== "object") continue;
        if (row.excluded) continue;
        if (planRound && split === "dev") {   // the same episode read twice (cached copy, donor row): counted once
          const ep = JSON.stringify([key, row.cell_key ?? row.scenario, row.seed, row.box, row.wall_s, row.lane_s]);
          if (seen.has(ep)) continue;
          seen.add(ep);
        }
        const a = table.get(key) ?? { shifts: 0, total: 0, withErrors: 0, kinds: {} };
        const t = Number(row.l1_errors_total ?? 0);
        a.shifts += 1; a.total += t; a.withErrors += t > 0 ? 1 : 0;
        for (const [k, v] of Object.entries(e as Record<string, number>)) a.kinds[k] = (a.kinds[k] ?? 0) + Number(v);
        table.set(key, a);
      }
    }
  }
  if (table.size === 0) return [];
  const lines = ["## The libraries' own error counters (D56: train and dev shifts only)", "",
    "Calls the compiled library absorbed and counted instead of answering (take_errors: a checker that failed or gave " +
      "a non-finite number, a panic caught at the boundary, a bridge or decode error). An error is not an answer: the " +
      "routine's own behaviour ran instead. A library whose counter grows is degrading silently, whatever its score.", "",
    "| library | split | shifts | with errors | errors | per shift | kinds |", "|---|---|---|---|---|---|---|"];
  for (const [key, a] of table) {
    const [lib, split] = key.split("\u0000");
    const kinds = Object.entries(a.kinds).filter(([, v]) => v > 0).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${k} ${v}`).join(", ");
    lines.push(`| ${lib} | ${split} | ${a.shifts} | ${a.withErrors} | ${a.total} | ${(a.total / a.shifts).toFixed(2)} | ${kinds || "-"} |`);
  }
  return lines;
}

/** D56: floor/liberrors.py (floor.escalation + the library's error counter) is the day hook under night.library. */
export function libraryErrorFiles(exam: Pick<ExamFile, "night">): string[] {
  return (exam.night?.library as { lang?: string } | undefined)?.lang === "rust" ? [join(REPO, "floor/liberrors.py")] : [];
}

/** mj-sense (lineage 4+): stage/rehearsalroute.py decides the rehearsal backend in a lineage whose exam has
 * night.rehearsal_backend; absent, the frozen list is unchanged. */
export function rehearsalBackendFiles(exam: Pick<ExamFile, "night">): string[] {
  return exam.night?.rehearsal_backend !== undefined ? [join(REPO, "stage/rehearsalroute.py")] : [];
}

/** night.resume_once (lineage 11+, ruling Nov 24 23:15Z): the rule that resumes an early night once and the one fixed
 * message Jane then reads are part of the measurement, so they are frozen with the key; absent, the list is unchanged. */
export function resumeOnceFiles(exam: Pick<ExamFile, "night">): string[] {
  return (exam.night as { resume_once?: unknown } | undefined)?.resume_once !== undefined
    ? ["night/resume.py", "night/resume-note.txt"].map((p) => join(REPO, p))
    : [];
}

/** night.clock_lines (lineage 12+, overseer ruling 12:45Z Nov 29): the time now and the minutes left in the night tools
 * Jane reads (the `rehearse` client's lines) and the README's end paragraph (its zone, its start, the sentence on
 * commands sent together) are text Jane reads every night, so night/clock.py, which holds all of it, is frozen with the
 * key; absent, the list is unchanged. */
export function clockLinesFiles(exam: Pick<ExamFile, "night">): string[] {
  return (exam.night as { clock_lines?: unknown } | undefined)?.clock_lines !== undefined
    ? [join(REPO, "night/clock.py")]
    : [];
}

/** D68 (lineage 4+): the multi-scene train-only set's code (data/multiscene: its leak checks, set loader and seed
 * rules) decides what a learned skill or Jane's night may see from it, so it is frozen with any key that offers the set:
 * `night.frames_extra` (stations/ in the night workspace, night/framesextra.py with it) or `vlm.data.multiscene_set`.
 * The hand skill's archive with the set's episodes is pinned by its own sha256 (vla.archive). Without them, unchanged. */
export function multisceneFiles(exam: Pick<ExamFile, "night" | "vlm">): string[] {
  const fx = exam.night?.frames_extra !== undefined;
  const vlm = Boolean(((exam.vlm as { data?: { multiscene_set?: string } } | undefined)?.data ?? {}).multiscene_set);
  if (!fx && !vlm) return [];
  const set = ["data/__init__.py", "data/multiscene/__init__.py", "data/multiscene/leak.py", "data/multiscene/build.py"];
  return [...(fx ? ["night/framesextra.py"] : []), ...set].map((p) => join(REPO, p));
}

/** D56: the dossier's line on the Rust library (only in a lineage whose exam has `night.library`). */
export function rustLibraryDossierLine(k: Record<string, unknown>): string {
  return `- **Jane's library is Rust in this lineage** (exam night.library, D56: toolchain ${k.toolchain ?? "1.99.0"}, ` +
    `clippy profile ${k.clippy ?? "max-1"}): the night evolves a cargo workspace; before every rehearsal a code gate ` +
    "builds the x86_64 abi3 module, runs clippy at maximum (-D warnings), runs the workspace's own tests (cargo test, " +
    "time-capped) and replays the day's train shift logs through the library, each order with its own procedure (answers " +
    "in shape, deterministic, p95 bound); a library that fails a check is not rehearsed and ships " +
    "nothing. The night's crystallizer SKILL.md must keep front matter `library: rust` (seed: " +
    "jane/skills/crystallizer/rust/). Recipe knobs are the same as for the Python library.";
}

export function _resetNoveltyDraft(): void {
  draftSeen = { at: 0, champion: "", changes: [], kinds: [], comboMisses: 0, fCands: [], fMisses: 0 };
  requiredPending = [];
  requiredSeen = null;
  mergeSlot = null;
}

// ---------------------------------------------------------------- D133: the first-time leak check
// Lineage 11 generation 1 (voided): lineages/diagnosis.md described two first-time dev tasks' stop situations, the
// dossier carried it to the drafter and a candidate's night text carried it to Jane. First-time tasks reach the drafter
// as AGGREGATES only. scripts/dossier_check.py matches the exam's distinctive first-time terms (dev and sealed task
// definitions and stop sentences, less what the lineage's train shift logs and seed harness hold); the pack runs it on
// the dossier before the drafter call (a hit in the lab's own text stops the pack; a hit in an earlier candidate's own
// words leaves that paragraph out) and in the lint on every candidate (files it changed, label, rationale).
export type FtLeakHit = { path: string; line: number; kind: "first-time-dev" | "sealed"; task?: string; terms?: string[] };
export type FtPiece = "lab" | "cands";
export const FT_LEFT_OUT = "(left out: names a first-time task's situation; D133)";
export const NIGHT_HEAD = "\n## The champion's last night (train pool only)";
export const FT_LEAK_SCRIPT = join(REPO, "scripts", "dossier_check.py");

/** On for an exam with first-time dev tasks (lineage 11+ and every exam with a frozen first-time split). */
export function ftLeakOn(exam: { first_time?: { dev?: unknown } }): boolean {
  const dev = exam.first_time?.dev;
  return Array.isArray(dev) && dev.length > 0;
}

/** The script's allow-set sources for a run dir: the run, its term cache (RUN/dossier-check; JH_DOSSIER_CHECK_CACHE
 * overrides: tests never write into a run dir) and a restored copy of pruned train logs (JH_DOSSIER_CHECK_TRAINLOGS). */
function ftSourceArgs(runDir: string): string[] {
  return ["--run", runDir, "--cache", process.env.JH_DOSSIER_CHECK_CACHE ?? join(runDir, "dossier-check"),
    ...(process.env.JH_DOSSIER_CHECK_TRAINLOGS ? ["--trainlogs", process.env.JH_DOSSIER_CHECK_TRAINLOGS] : [])];
}

/** Is the check on for this dossier or lint? It needs the lineage's train sets (its allow-set), and it FAILS CLOSED
 * (overseer, 12:58Z Nov 29): scripts/dossier_check.py --check-sources resolves every round that had a night
 * (rounds/<r>/night/night.json, kept by every prune) to its train set, live, restored (JH_DOSSIER_CHECK_TRAINLOGS) or
 * from the run's per-round term cache, and checks the seed; it reads no term and writes nothing.
 *  - every round found -> true (remembered for the process: the check itself refuses a source that goes missing later);
 *  - no round has had a night yet (a fixture run, a lineage before its first night) -> false, said on stderr each time
 *    and not remembered: legitimately nothing to check against;
 *  - a round with a night whose train set is found nowhere, a missing run dir, no seed -> THROWS with the script's
 *    reason and the restore command: never a guard switched off (a prune or a move mid-lineage);
 *  - generation >= 1 (`opts.generation`): "nothing yet" is impossible (generation 0's nights ran), so not ready THROWS. */
const ftReadyMemo = new Set<string>();
let ftFixtureRuns = false;
/** Tests only (the pack-object harnesses pack/test/*-pack.ts call it; nothing else does): this process drives fixture run
 * dirs, which never had a night by construction, at generation >= 1. There ftLeakReady takes "no round has had a night"
 * as at generation 0 (off, said on stderr). A round with a night whose train set is found nowhere still throws. */
export function _ftLeakFixtureRuns(on = true): void {
  ftFixtureRuns = on;
}
export function ftLeakReady(runDir: string | null | undefined, opts: { generation?: number; exam?: string } = {}): boolean {
  const gen = opts.generation ?? 0;
  const closed = (why: string): Error => new Error(`D133: the first-time leak check cannot be turned on for the generation ` +
    `${gen} dossier or lint (${why}); at generation >= 1 it is never off: the pack stops`);
  if (!runDir) {
    if (gen >= 1) throw closed("no run dir");
    console.error("D133: no run dir: the first-time leak check is OFF for this dossier or lint (nothing to check against yet)");
    return false;
  }
  const memo = ftSourceArgs(runDir).join("\0");
  if (ftReadyMemo.has(memo)) return true;
  const r = spawnSync(PY, [FT_LEAK_SCRIPT, "--exam", opts.exam ?? EXAM_PATH, "--check-sources", ...ftSourceArgs(runDir)],
    { cwd: REPO, encoding: "utf8", timeout: 300_000, maxBuffer: 16 * 1024 * 1024,
      env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1", GIT_TERMINAL_PROMPT: "0" } });
  if (r.status !== 0) {
    const err = String(r.stderr ?? r.error ?? "").trim().replace(/^dossier_check: error: /, "").slice(-900);
    throw new Error(`D133: the first-time leak check cannot find its allow-set for ${runDir} (exit ${r.status ?? r.signal}): ${err}. ` +
      "It is never switched off for a missing source: restore the train logs, then set JH_DOSSIER_CHECK_TRAINLOGS=DIR for " +
      "the pack (or run scripts/dossier_check.py once with --run RUN --cache RUN/dossier-check --trainlogs DIR --stats: " +
      "the run's cache then holds those rounds)");
  }
  let st: { train_sets_expected?: number; train_sets?: number } = {};
  try {
    st = (JSON.parse(String(r.stdout).trim().split("\n").pop() ?? "{}") as { sources?: typeof st }).sources ?? {};
  } catch {
    throw new Error(`D133: dossier_check.py --check-sources printed no counts for ${runDir}: ${String(r.stdout).slice(-300)}`);
  }
  if (typeof st.train_sets_expected !== "number" || typeof st.train_sets !== "number") {
    throw new Error(`D133: dossier_check.py --check-sources printed no counts for ${runDir}: ${String(r.stdout).slice(-300)}`);
  }
  if (st.train_sets_expected === 0) {
    if (gen >= 1 && !ftFixtureRuns) {
      throw closed(`no round under ${runDir}/rounds has had a night (no night/night.json): generation 0's nights must be ` +
        "there; a moved or pruned run is restored from the stamped archive (s3://example-jane-hegemon-archive/runs/<lineage>/)");
    }
    console.error(`D133: no round under ${runDir}/rounds has had a night yet (no night/night.json): the first-time leak ` +
      "check is OFF for this dossier or lint (nothing to check against yet)");
    return false;
  }
  ftReadyMemo.add(memo);
  return true;
}

/** The check on named texts: its hits (never a sealed word: a sealed hit is a location). Throws when it cannot run. The
 * train-log term cache: RUN/dossier-check (JH_DOSSIER_CHECK_CACHE overrides: tests never write into a run dir). */
export function ftLeakCheck(texts: Record<string, string>, opts: { exam: string; runDir?: string | null; minTrainSets?: number }): FtLeakHit[] {
  if (!Object.keys(texts).length) return [];
  // no run dir: the script refuses (exit 1: the allow-set's source is missing), it never checks against an empty allow-set
  const args = [FT_LEAK_SCRIPT, "--exam", opts.exam, "--stdin-json",
    ...(opts.runDir ? ftSourceArgs(opts.runDir) : []),
    ...(opts.minTrainSets ? ["--min-train-sets", String(opts.minTrainSets)] : [])];
  const r = spawnSync(PY, args, { cwd: REPO, encoding: "utf8", timeout: 600_000, input: JSON.stringify({ texts }),
    maxBuffer: 256 * 1024 * 1024, env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1", GIT_TERMINAL_PROMPT: "0" } });
  if (r.status !== 0 && r.status !== 3) {
    throw new Error(`D133: the first-time leak check could not run (exit ${r.status ?? r.signal}): ${String(r.stderr ?? r.error ?? "").slice(-400)}`);
  }
  for (const l of String(r.stderr ?? "").split("\n")) if (l.startsWith("dossier_check: WARNING")) console.error(`D133: ${l}`);
  return (JSON.parse(r.stdout) as { hits: FtLeakHit[] }).hits;
}

/** Blocks of lines (runs of non-blank lines; a fenced block is one block, blank lines and all): [start, end). */
export function textBlocks(lines: string[]): [number, number][] {
  const out: [number, number][] = [];
  let start = -1, fence = false;
  for (let i = 0; i <= lines.length; i++) {
    const l = i < lines.length ? lines[i] : "";
    if (i < lines.length && /^\s*```/.test(l)) fence = !fence;
    const blank = i === lines.length || (!fence && l.trim() === "" && !/^\s*```/.test(l));
    if (!blank && start < 0) start = i;
    if (blank && start >= 0) { out.push([start, i]); start = -1; }
  }
  return out;
}

/** The dossier's pieces, checked block by block. A hit in a "lab" piece (the lab's own text: evidence, night report,
 * diagnoses, budgets) or in `extra` (the champion's files) stops the pack; a hit in a "cands" piece (earlier
 * candidates' labels, rationales, changed lines, queued and prior ideas) leaves that block out with FT_LEFT_OUT. The
 * joined pieces are the dossier unchanged when nothing hits. */
export function ftLeakGuard(pieces: [FtPiece, string][], opts: { on: boolean; exam: string; runDir?: string | null;
  extra?: Record<string, string>; check?: typeof ftLeakCheck }): string {
  if (!opts.on) return pieces.map(([, s]) => s).join("");
  const split = pieces.map(([k, s]) => { const lines = s.split("\n"); return { k, lines, blocks: textBlocks(lines) }; });
  const texts: Record<string, string> = {};
  for (const [name, t] of Object.entries(opts.extra ?? {})) texts[`extra:${name}`] = t;
  split.forEach((p, i) => p.blocks.forEach(([a, b], j) => { texts[`${i}:${j}`] = p.lines.slice(a, b).join("\n"); }));
  const hits = (opts.check ?? ftLeakCheck)(texts, opts);
  const where = (h: FtLeakHit): string => {
    if (h.path.startsWith("extra:")) return `${h.path.slice(6)} line ${h.line}`;
    const [i, j] = h.path.split(":").map(Number);
    const p = split[i];
    const at = p.blocks[j][0] + h.line - 1;
    const head = [...p.lines.slice(0, at + 1)].reverse().find((l) => /^#{2,4} /.test(l)) ?? "(no heading)";
    return `"${head.slice(0, 100)}" (${h.kind === "sealed" ? "a sealed task" : `first-time dev ${h.task}`})`;
  };
  const stop = hits.filter((h) => h.path.startsWith("extra:") || split[Number(h.path.split(":")[0])]?.k !== "cands");
  if (stop.length) {
    throw new Error(`D133: the dossier names a first-time task's situation (${stop.length} place(s): ${[...new Set(stop.map(where))]
      .slice(0, 6).join("; ")}); the pack stops before the drafter sees it. First-time tasks reach the drafter as aggregates ` +
      "only: take the situation out of its source (lineages/diagnosis.md, a night report, the champion's files) and run " +
      "scripts/dossier_check.py on it.");
  }
  const drop = new Set(hits.map((h) => h.path));
  if (drop.size) console.error(`D133: ${drop.size} block(s) of earlier candidates' own words left out of the dossier: ` +
    [...new Set(hits.map(where))].slice(0, 6).join("; "));
  return split.map((p, i) => {
    const out = [...p.lines];
    for (let j = p.blocks.length - 1; j >= 0; j--) {
      if (!drop.has(`${i}:${j}`)) continue;
      const [a, b] = p.blocks[j];
      out.splice(a, b - a, FT_LEFT_OUT);
    }
    return out.join("\n");
  }).join("");
}

/** The lint's check (D133): the files a candidate changes (against the champion), its label and rationale. The problem
 * never quotes the matched words. */
export function ftLeakLint(candidate: Files, champion: Files | undefined, meta: { label?: string; rationale?: string } | undefined,
  opts: { exam: string; runDir?: string | null; check?: typeof ftLeakCheck }): string[] {
  const texts: Record<string, string> = {};
  for (const [p, t] of Object.entries(candidate)) if (typeof t === "string" && champion?.[p] !== t) texts[`file:${p}`] = t;
  if (meta?.label) texts.label = meta.label;
  if (meta?.rationale) texts.rationale = meta.rationale;
  const hits = (opts.check ?? ftLeakCheck)(texts, opts);
  if (!hits.length) return [];
  const at = [...new Set(hits.map((h) => h.path === "label" ? "its label" : h.path === "rationale" ? `its rationale (line ${h.line})`
    : `${h.path.slice(5)} line ${h.line}`))];
  return [`D133: the candidate names a first-time task's situation (${at.slice(0, 8).join(", ")}). First-time tasks reach ` +
    "the drafter only as aggregates (scores per family); a candidate must not describe a first-time task's failure text, " +
    "scene, object or stop sentence. Write the mechanism in general words, without that situation. To repair: rewrite " +
    "every line named above completely, in different words (keep its meaning; do not just move it or edit other lines). " +
    "The check matches wording, and the matched words are never shown: a line that describes no such situation can still " +
    "match by chance, and it too must be reworded."];
}

/** lineages/diagnosis.md (overseer, Nov 19): read at dossier time, so a new diagnosis needs no restart. */
export function readDiagnosis(path = join(REPO, "lineages", "diagnosis.md")): string | null {
  try {
    return readFileSync(path, "utf8");
  } catch {
    return null;
  }
}

/** D104: the ledger's start-library-only candidates whose design (exam `choices.*.library`) the lineage's seed library
 * already contains: never the base to stack on (their gain was measured against a champion without that design and is
 * already in this lineage's library), with a note for each one that would otherwise have been the base. */
export function containedBases(led: Ledger, prior: PriorCandidate[], key: StartLibraryKey | undefined, seedLib: string | null,
  runsRoot: string = process.env.JH_RUNS ?? "/data/jane-hegemon/runs"): ContainedBases {
  const designs = seedDesigns(key, seedLib);
  const skip = new Set<string>();
  const why = new Map<string, string>();
  if (!Object.keys(designs).length) return { skip, notes: [] };
  const f3 = (x?: number) => (typeof x === "number" ? `${x >= 0 ? "+" : ""}${x.toFixed(3)}` : "-");
  for (const c of led.candidates) {
    const comps = led.components.filter((x) => x.candidate === c.id);
    if (!comps.length || !comps.every((x) => x.file === START_LIBRARY)) continue;
    const p = prior.find((x) => x.id === c.id && x.lineage === `lineage-${c.lineage}`) ?? prior.find((x) => x.id === c.id);
    const choice = startChoice(p?.files[START_LIBRARY]);
    const design = choice ? key?.choices?.[choice]?.library : undefined;
    if (!choice || !design || !(design in designs)) continue;
    skip.add(c.id);
    const run = join(runsRoot, `lineage-${c.lineage}`);
    const then = existsSync(join(run, "seed-library.json")) ? seedDesigns(key, join(run, "seed-library")) : {};
    const e = c.effect;
    why.set(c.id, `${c.id} "${c.label}" (lineage ${c.lineage}, gen ${c.gen}: ΔO ${f3(e.dO)}, ΔF ${f3(e.dF)}) only chose the ` +
      `start library \`${choice}\`. That effect was measured against lineage ${c.lineage}'s champion` +
      `${e.champion ? ` ${e.champion}` : ""}, ${design in then ? `which already started from the ${design} design` :
        `whose library did not contain the ${design} design (a pre-${design} champion)`}. The current seed library ` +
      `already contains the ${design} design (it descends from \`${designs[design]}\`), so that gain is already in this ` +
      "lineage's champion: it is not a base to stack on, and choosing its start library again is a reset (\"Choosing a " +
      "start library is a reset\").");
  }
  const notes: string[] = [];
  const seen = new Set<string>();
  for (let b = stackBase(led); b && skip.has(b.id) && !seen.has(b.id); b = stackBase(led, seen)) {
    seen.add(b.id);
    notes.push(why.get(b.id) as string);
  }
  return { skip, notes };
}

/** D122 item 8.5 (exam key `ledger_base_in_champion: true`, lineage 11+; lineages/diagnosis.md's hand note for lineage
 * 10): a ledger candidate whose every changed line the current champion already has (each added line present in the
 * same file of the champion, each removed line absent from it) is in the champion: never the base to stack on, and the
 * dossier never calls it "not in the champion". Returns the skip set and one note for each such candidate that would
 * otherwise have been the base (followed down the stackBase chain, as D104's containedBases). */
export function championContainedBases(led: Ledger, prior: PriorCandidate[], champion: Files, skip0: ReadonlySet<string> = new Set(),
  chain: ReadonlySet<string> = new Set()): ContainedBases {
  const champLines = new Map<string, Set<string>>();
  const linesOf = (path: string): Set<string> => {
    if (!champLines.has(path)) champLines.set(path, new Set(normLines(champion[path] ?? "")));
    return champLines.get(path) as Set<string>;
  };
  const inChampion = (p: PriorCandidate): number => {   // the number of changed lines, all in the champion; 0: not contained
    const cs = changeSet(p.files, p.base ?? {});
    if (!cs.size) return 0;
    for (const sig of cs) {
      const m = /^(.*?):([+-])(.*)$/s.exec(sig);
      if (!m) return 0;
      const has = linesOf(m[1]).has(m[3]);
      if ((m[2] === "+") !== has) return 0;
    }
    return cs.size;
  };
  // the champion's ancestors (era2-l11-gate-fix, review item 10): ONLY the candidates promoted in this lineage's chain or
  // the seed's recorded harness chain (`chain`, championChainIds: "lineage-N/<id>"); content containment never makes an
  // ancestor (a rejected near-copy of the champion is no ancestor, and its `combines` declaration counts for nothing).
  // What a real ancestor declared it combines (candidate ids or component ids) is in the champion too, even where the
  // text was carried into another skill's own words (a Rust library's crystallizer, D56)
  const ancestors = prior.filter((p) => chain.has(`${p.lineage}/${p.id}`));
  const declared = new Map<string, string>();
  for (const a of ancestors) for (const x of a.combines ?? []) if (!declared.has(x)) declared.set(x, a.id);
  const skip = new Set<string>();
  const notes: string[] = [];
  const seen = new Set<string>(skip0);
  const f3 = (x?: number) => (typeof x === "number" ? `${x >= 0 ? "+" : ""}${x.toFixed(3)}` : "-");
  for (let b = stackBase(led, seen); b; b = stackBase(led, seen)) {
    const p = prior.find((x) => x.id === b.id && x.lineage === `lineage-${b.lineage}`) ?? prior.find((x) => x.id === b.id);
    const n = p ? inChampion(p) : 0;
    const comps = led.components.filter((c) => c.candidate === b.id).map((c) => c.id);
    const by = declared.get(b.id) ?? (comps.length && comps.every((c) => declared.has(c)) ? declared.get(comps[0]) : undefined);
    if (!n && !by) break;
    seen.add(b.id);
    skip.add(b.id);
    notes.push(`${b.id} "${b.label}" (lineage ${b.lineage}, gen ${b.gen}: ΔO ${f3(b.effect.dO)}) is already in the current ` +
      `champion: ${n ? `all ${n} of its changed lines are in the champion's files` : `the champion's own ancestor ${by} ` +
        "combined it (its declaration), and that ancestor was promoted on the way to the current champion"}. It is not a base to ` +
      "stack on; start from the champion's files, and do not re-draft its components.");
  }
  return { skip, notes };
}

/** D62: the dossier's component ledger section (and the pack's snapshot <runDir>/components.json). Fails open: a
 * ledger that cannot be built leaves a one-line note, never a failed generation. `startKey` (D104): the exam's start
 * libraries, so a base the seed library already contains is not offered as the base. */
export function componentsSection(runDir: string, champion: Files, allowed: string[], runsRoot?: string, startKey?: StartLibraryKey,
  carriedNow: ReadonlySet<string> = new Set(), inChampionCheck = false): string[] {
  let led: Ledger;
  try {
    led = ledgerFor(runsRoot, Date.now(), true);
  } catch {
    return ["", "## Component ledger (D62)", "", "Not available this generation (the ledger could not be built)."];
  }
  try {
    writeFileSync(join(runDir, "components.json"), ledgerJson(led));
  } catch {
    // the snapshot is observability only
  }
  let baseFiles: Files | undefined;
  let contained: ContainedBases | undefined;
  try {   // the base to stack on (overseer, Nov 19): its files in full; fails open to its changed lines only
    const pri = priorCandidates(runsRoot);
    try {
      contained = startKey ? containedBases(led, pri, startKey, seedLibraryDir(runDir), runsRoot) : undefined;
    } catch {
      contained = undefined;
    }
    if (inChampionCheck) {   // D122 (exam ledger_base_in_champion): a base the champion already contains is no base
      try {
        const cc = championContainedBases(led, pri, champion, contained?.skip, championChainIds(runDir, runsRoot));
        contained = { skip: new Set([...(contained?.skip ?? []), ...cc.skip]), notes: [...(contained?.notes ?? []), ...cc.notes],
          ...(contained?.carriedNow ? { carriedNow: contained.carriedNow } : {}) };
      } catch {
        // fails open: the D104 set alone
      }
    }
    const b = stackBase(led, contained?.skip);
    baseFiles = b ? pri.find((p) => p.id === b.id)?.files : undefined;
  } catch {
    baseFiles = undefined;
  }
  try {
    return componentsDossier(led, champion, allowed, baseFiles, { skip: new Set(), notes: [], ...contained, carriedNow });
  } catch {
    return ["", "## Component ledger (D62)", "", "Not available this generation (the section could not be written)."];
  }
}

/** The dossier section: the MDE, the rules, and every earlier candidate (lineages 1 on: one seed harness line). */
export function noveltyDossier(examFile: Pick<ExamFile, "first_time" | "night" | "vla" | "vlm">, prior: PriorCandidate[], champion: Files): string[] {
  const plan = (examFile.first_time as { plan?: { se_k?: number; se_f?: number } } | undefined)?.plan;
  const mdeK = plan?.se_k ? 2.8 * plan.se_k : 0.03;
  const mdeF = plan?.se_f ? 2.8 * plan.se_f : 0.06;
  const lines = [
    "", "## What this generation's candidates must be (D51, the operator's standing rule, Nov 18)", "",
    `Lineages 1-2 drafted 15 candidates; none was promoted, and almost all were small edits to the night procedure whose ` +
      `effect is lost in the noise. The smallest effect dev can detect (80% power): **ΔK ≈ ${mdeK.toFixed(3)}** on the ` +
      `known score${plan?.se_f ? `, **ΔF ≈ ${mdeF.toFixed(3)}** on the first-time score` : ""}. A candidate whose plausible ` +
      "effect is smaller than that is a wasted evaluation: do not draft it.",
    "",
    "- The three candidates are three different mechanisms, not all on the same layer (day: realtime skill + the " +
      "settings that make Jane be asked; night: crystallizer skill / recipe, including small models the night trains).",
    "- No JSON-knob-only candidate; no candidate sharing half or more of its changed lines with an earlier one (below). " +
      "The lint enforces both and returns a violation to you for repair.",
    "- Each rationale states the mechanism, the layer, the dev evidence and the expected ΔK (and ΔF) with why it can " +
      "reach the MDE.",
    "- Bigger levers are welcome: a learned model the night trains on the day's train-split frames (CPU in the night " +
      "sandbox) and the library uses, a restructured night procedure, a different division of work between the fast " +
      "layer, Jev and Jane.",
    ...(gpuTrainOn(examFile) ? [gpuTrainDossierLine(examFile.night?.gpu_train as GpuTrainKey)] : []),
    ...(examFile.night?.library ? [rustLibraryDossierLine(examFile.night.library as Record<string, unknown>)] : []),
    ...(vlaOn(examFile) ? vlaDossierLines(examFile.vla as VlaKey) : []),
    ...(vlmOn(examFile) ? vlmDossierLines(examFile.vlm as VlmKey) : []),
    ...(vlmOn(examFile) && vlmRefreshOn(examFile) ? [vlmRefreshDossierLine(examFile.night?.vlm_refresh as VlmRefreshKey)] : []),
    "", "| earlier candidate | lineage, gen | layer | changed lines | verdict |", "|---|---|---|---|---|",
  ];
  for (const p of [...prior].sort((a, b) => a.lineage.localeCompare(b.lineage) || a.gen - b.gen)) {
    const ch = changeSet(p.files, p.base ?? champion);
    const v = p.verdict ? `${p.verdict}${typeof p.delta === "number" && p.delta !== 0 ? ` (Δ ${p.delta >= 0 ? "+" : ""}${p.delta.toFixed(3)})` : ""}` : "-";
    lines.push(`| ${p.label} | ${p.lineage.replace("lineage-", "")}, ${p.gen} | ${layerOf(ch)} | ${ch.size} | ${v.replace(/\|/g, "/").slice(0, 80)} |`);
  }
  return lines;
}

/** D59: the dossier's lines on the hand skill (only in a lineage whose exam has `vla`): what it can do, its budget,
 * the config, and the lab's honest prior (the Nov 14-16 VLA comparison). */
export function vlaDossierLines(k: VlaKey): string[] {
  const usd = k.train?.max_usd_per_candidate ?? 15, min = k.train?.max_gpu_min ?? 90, per = k.per_gen ?? 1;
  const h = k.chunk?.horizon ?? 16, x = k.chunk?.execute ?? 5, hz = k.chunk?.action_hz ?? 15;
  return [
    `- **A hand skill (a small VLA) may be trained in this lineage** (exam vla, D59; at most ${per} such candidate a ` +
      "generation, its own layer `vla` when it changes only `vla/config.json`; with other changes it is a combination, " +
      `layer \`combo\`). Before its day shifts the round trains a ~10M-parameter microVLA-style model (frozen distilled SigLIP ` +
      `image encoder + per-word SigLIP text vectors, prefix transformer, flow-matching action expert) on train-split data ` +
      `only, on a GPU box, capped at $${usd} and ${min} GPU-min; if that job fails or overruns, the candidate is invalid ` +
      "(never scored). A promoted config's model is reused by later candidates that keep it.",
    `  - What it does: conditioned on the cameras, the joint state and the work order (verb included), it emits ${h} ` +
      `joint-target rows at ${hz} Hz, the arm executes ${x}, then it replans; it runs for at most \`max_s\` of robot time, ` +
      "then the routine's next attempt looks again and goes on. It is invoked on a recovery (scope `recovery`, in the " +
      "retry after the back-off) or once after the routine gave up (scope `attempt`), by the config's `invoke` rule " +
      "(`on`: give_up / repeat at `after_attempt`, `max_per_shift`, `goal`: work_order / regrasp / reorient / place) or " +
      "by a library decision carrying `skill` (RunSkill). It abstains on cells without camera images. The decision " +
      "latency gate (50 ms p95) is the library's; chunk latency is reported.",
    "  - Data (`data.sources` weights): `teacher` (scripted teacher on train cells), `shifts` (the lineage's recorded " +
      "train shifts and rehearsals), `recovered` (train shifts Jev or Jane rescued), `archive` (the Nov 15 recordings: " +
      "8 lab tasks, one lab, P1 excluded), `corrections` (305 DAgger recordings); `tasks`: all | same; `rebalance: scene` " +
      "with `max_share` subsamples the dominant scene (diversity is logged before every job). Model knobs: `cams`, " +
      "`width`, `layers`, `expert_width`, `flow_steps`, `steps`, `batch`, `lr`, `ema`, `vision` (tune | frozen).",
    "  - The honest prior: in the Nov 14-16 comparison four open VLAs trained end-to-end on the same lab data; only one " +
      "learned anything (best checkpoint 19/90 on the suite; nominal 13.1 vs the scripted teacher's 86.9), and scripted " +
      "+ Jev beat every VLA (197/296 paired disturbance cells vs 110 for the stripped routine). A VLA candidate is a bet on a " +
      "narrow skill (a recovery, or a last attempt where the routine gives up), not on control; its rationale must say " +
      "which failures it targets in the dev evidence and why the skill can plausibly reach the MDE.",
  ];
}

/** D61: the dossier's lines on the look skill (only in a lineage whose exam has `vlm`): what it answers, how it is
 * used, its budget, the config, and the honest prior. */
export function vlmDossierLines(k: VlmKey): string[] {
  const usd = k.train?.max_usd_per_candidate ?? 6, min = k.train?.max_minutes ?? 60, per = k.per_gen ?? 1;
  const inline = (k.serve?.inline ?? ["monitor", "hand", "next", "go_on"]).join(", ");
  const bg = (k.serve?.background ?? ["where", "placed"]).join(", ");
  return [
    `- **A look skill (a small vision-language model) may be fine-tuned in this lineage** (exam vlm, D61; at most ${per} ` +
      "such candidate a generation, its own layer `vlm` when it changes only `vlm/config.json`; with other changes it is a " +
      `combination, layer \`combo\`). Before its day shifts the round fine-tunes ${k.base?.hf ?? "the exam's base"} (LoRA) ` +
      `on train-split data only, on demand on a managed GPU job, capped at $${usd} and ${min} min; if that job fails or ` +
      "overruns, the candidate is invalid (never scored). A promoted config's adapter is reused by later candidates that keep it.",
    "  - What it answers: typed questions about the robot's camera frames, one forward pass each, with a probability: " +
      "`monitor` (CONTINUE / PAUSE / ABORT_STAGE), `hand` (a person's hand in the work area), `next` (the decision point's " +
      "step), `go_on` (an inline check), `where` (the item: gripper / source / target / bench / unseen), `placed`, `upright`; " +
      "`label` (reads text, untrained). Only the questions on which the tuned model beats the untuned base on held-back " +
      "train shifts are switched on; the base answers the rest.",
    `  - How it is used: in front of Jev, on the questions of \`settle.kinds\` where the library was unsure: at p >= ` +
      `\`settle.min_p\` its answer settles the question (no Jev call); with L2 off (\`l2_off: replace_unsure\`) it replaces ` +
      `the library's unsure answer. Inline questions (${inline}) are timed into the fast layer's latency (the 50 ms p95 ` +
      `gate); background questions (${bg}) are cached every few monitor ticks, and a library reads them with ` +
      "`self.sup.look(question)` (Python) or the routine bridge's Look request (Rust) in microseconds. It abstains on " +
      "cells without camera images.",
    "  - Data (`data.sources` weights): `jev` (Jev's typed answers with the frames they were asked on, train shifts of " +
      "every lineage), `jane` (Jane's realtime decide answers), `gt` (the lab's ground truth of where the item is at " +
      "each logged frame); `questions`, `max_per_cell`, `rebalance` (condition | task) with `max_share` (diversity is " +
      "logged before every job). Model knobs: `lora_r`, `lora_alpha`, `lora_dropout`, `targets`, `epochs`, `lr`, " +
      "`batch`, `image_px`, `cams`, `tune_connector`.",
    "  - The honest prior: a small model distilled from a few thousand Jev answers on one bench copies Jev's mistakes " +
      "and learns the room; fine-tuned failure detectors are known to drift toward 'success'. Its lever is fewer Jev " +
      "calls (cost, latency) and steadier answers where the library is unsure, not a new capability; the rationale must " +
      "name the unsure questions in the dev evidence it would settle and why that can reach the MDE.",
  ];
}

/** D67: the dossier's line on the look model's night refresh (only with `vlm` and `night.vlm_refresh`). */
export function vlmRefreshDossierLine(k: VlmRefreshKey): string {
  return `  - **The night may refresh the adapter** (exam night.vlm_refresh, D67): a VLM candidate's \`vlm/config.json\` ` +
    "`night` block (`on` true; `epochs` 1-3, `lr`, `batch`, `replay` 0-3 x the day's rows from its own training set, " +
    "`max_rows`, `max_min`, `sources` jev/jane/gt) gives Jane `refresh-look`: a LoRA continuation of the current adapter " +
    `on the day's train shifts (the lab's labels, and Jev/Jane answers only where they agree with them) on a lane GPU, ` +
    `at most ${k.max_min ?? 10} min of training and $${k.max_usd ?? 0.5} of box time, inside the night's GPU budget. ` +
    "The refreshed adapter replaces the current one only if it beats it on the day's held-back scenes (the `enabled` " +
    "rule, per question) and does not regress on the candidate's fixed held-back set; it then ships with the library " +
    "(same night, same rehearsal). Default off; Jane decides whether to run it, and the crystallizer's `## Night time " +
    "plan` must budget it (about 15 min, started early).";
}

/** D53: the dossier's line on the GPU machine (only in a lineage whose exam has `night.gpu_train`). */
export function gpuTrainDossierLine(k: GpuTrainKey): string {
  const jobMin = Math.min(k.max_job_min ?? 30, k.max_min);
  return `- **GPU training is on in this lineage** (exam night.gpu_train, D53): the night can send training jobs to a ` +
    `GPU box (\`train --dir jobs/NAME\`; train-split shift logs and frames only, checked file by file) for up to ` +
    `${k.max_min} min and $${k.max_usd_per_night} per night, ${jobMin} min per job; checkpoints ship in the library ` +
    `(<= ${k.max_library_mb ?? 200} MB) and run on the robot's GPU under the 50 ms p95 gate. Recipe knobs: ` +
    "`gpu_train.max_jobs` (0-8), `gpu_train.job_max_min` (5-120).";
}

/** `opts.repeatFamily` (exam `escalation_triggers: ["repeat_family"]`, D32): `repeat_family_after` may be 0 or 2-5;
 * otherwise it must be 0 (the lever does not exist in that lineage). `opts.gpuTrain` (exam `night.gpu_train`, D53):
 * recipe.json may carry `gpu_train: {max_jobs, job_max_min}`; otherwise it must not (no GPU jobs in that lineage). */
export function lintCandidate(candidate: Files, opts: { repeatFamily?: boolean; gpuTrain?: boolean; vla?: VlaKey; vlm?: VlmKey; vlmRefresh?: VlmRefreshKey; champion?: Files;
  startLibrary?: StartLibraryKey; rustNight?: boolean; startLibraryDescends?: Record<string, string> } = {}): string[] {
  const problems: string[] = [];
  // D78: start-library.json names an exam choice whose package is pinned (a Rust night); refused without the key
  if (START_LIBRARY in candidate) problems.push(...startLibraryProblems(candidate[START_LIBRARY] ?? "", opts.startLibrary, Boolean(opts.rustNight)));
  // D104: nor a choice the lineage's library already descends from (a reset that discards what was learned on it)
  if (START_LIBRARY in candidate && opts.startLibraryDescends)
    problems.push(...startLibraryAncestorProblems(candidate[START_LIBRARY] ?? "", opts.startLibraryDescends));
  // D61: the look skill's config exists only with the exam key and is checked by vlm/key.py
  if (VLM_CONFIG in candidate) {
    if (!opts.vlm) problems.push(`${VLM_CONFIG}: this lineage has no look skill (exam vlm)`);
    else problems.push(...vlmConfigProblems(candidate[VLM_CONFIG] ?? "", opts.vlm, opts.vlmRefresh));
  }
  // D59: the hand skill's config exists only with the exam key and is checked by vla/key.py
  // (a candidate may change it together with other files: a combination candidate, D62; its layer is then "combo")
  if (VLA_CONFIG in candidate) {
    if (!opts.vla) problems.push(`${VLA_CONFIG}: this lineage has no hand skill (exam vla)`);
    else problems.push(...vlaConfigProblems(candidate[VLA_CONFIG] ?? "", opts.vla));
  }
  for (const [path, text] of Object.entries(candidate)) {
    problems.push(...veilHits(`jane/${path}`, text));
    for (const m of text.matchAll(/(?<![\w.])\d{6,}(?!\w|\.\d)/g)) {
      if (Number(m[0]) >= 900000) problems.push(`${path}: names ${m[0]}; numbers in that range are reserved, never written into Jane's files`);
    }
    if (path.endsWith(".json")) {
      let value: unknown;
      try {
        value = JSON.parse(text);
      } catch (error) {
        problems.push(`${path}: invalid JSON (${error instanceof Error ? error.message : String(error)})`);
        continue;
      }
      const bounds = BOUNDS[path] ?? {};
      if (path === "skills/crystallizer/recipe.json" && value && typeof value === "object" && "gpu_train" in value) {
        const g = (value as Record<string, unknown>).gpu_train;
        if (!opts.gpuTrain) problems.push(`${path}: gpu_train: this lineage's night has no GPU machine (exam night.gpu_train)`);
        else if (!g || typeof g !== "object" || Array.isArray(g) || Object.keys(g).some((k) => k !== "max_jobs" && k !== "job_max_min"))
          problems.push(`${path}: gpu_train: want {"max_jobs": 0-8, "job_max_min": 5-120}`);
      }
      const nums: [string, number][] = [];
      walkNumbers(value, "", nums);
      for (const [p, v] of nums) {
        const leaf = p.split(".").pop() ?? p;
        const b = bounds[leaf];
        if (b && (v < b[0] || v > b[1])) problems.push(`${path}: ${p} = ${v} outside [${b[0]}, ${b[1]}]`);
        if (path === "settings.json" && leaf === "repeat_family_after") {
          const ok = opts.repeatFamily ? v === 0 || (Number.isInteger(v) && v >= 2 && v <= 5) : v === 0;
          if (!ok) problems.push(`${path}: ${p} = ${v} must be ${opts.repeatFamily ? "0 (off) or an integer 2-5" : "0 (this lineage has no repeat-family trigger)"}`);
        }
      }
    }
  }
  return problems;
}

// ---------------------------------------------------------------- the round driver (python)

/** Event context for the python side (every event carries gen + examDigest; the console needs both). */
const eventEnv: { gen?: number; examDigest?: string } = {};

function genOfTag(tag: string): number | undefined {
  const m = /^g(\d+)-/.exec(tag);
  return m ? Number(m[1]) : undefined;
}

function runPy(args: string[], logPath: string, gen?: number, signal?: AbortSignal): Promise<string> {
  return new Promise((resolvePromise, reject) => {
    const env: Record<string, string | undefined> = { ...process.env, PYTHONPATH: [REPO, process.env.PYTHONPATH].filter(Boolean).join(":") };
    if (gen !== undefined) env.JH_GEN = String(gen);
    if (eventEnv.examDigest) env.JH_EXAM_DIGEST = eventEnv.examDigest;
    const child = spawn(PY, ["-m", "stage.round", ...args], {
      cwd: REPO,
      env,
      stdio: ["ignore", "pipe", "pipe"],
    });
    let out = "";
    const log = (chunk: Buffer) => void appendFile(logPath, chunk).catch(() => undefined);
    child.stdout.on("data", (c: Buffer) => {
      out += c.toString();
    });
    child.stderr.on("data", log);
    // A Jane round is hours long; the round driver bounds every step itself. This is the last-resort cap.
    const cap = setTimeout(() => child.kill("SIGTERM"), Number(process.env.JH_ROUND_CAP_S ?? 36 * 3600) * 1000);
    // D113 rule 3 only (the champion repeat of a generation found void at the bound): stop the run (stage keeps its arms)
    if (signal) signal.addEventListener("abort", () => child.kill("SIGTERM"), { once: true });
    child.on("error", reject);
    child.on("close", (code) => {
      clearTimeout(cap);
      if (code === 0) resolvePromise(out);
      else reject(new Error(`stage.round ${args[0]} exited ${code} (log ${logPath})`));
    });
  });
}

async function event(runDir: string, ev: Record<string, unknown>): Promise<void> {
  const line = { ts: new Date().toISOString(), ...(eventEnv.examDigest ? { examDigest: eventEnv.examDigest } : {}), ...ev };
  await appendFile(join(runDir, "events.jsonl"), `${JSON.stringify(line)}\n`);
}

/** JH_TIMING_EVENTS=1 (scripts/lineage.sh sets it for lineage 4+): the additive generation-timing events
 * (docs/concepts/observability.md "Generation timing"): `process-started` once per core process (a restart is a new
 * pid), `draft-started` when the core asks for the dossier (right before it calls the drafter) and `draft-finished`
 * when the drafted set reaches the screen. Unset (lineages 1-3): nothing. Never throws: timing is never the reason a
 * lineage stops. */
const timingOn = (): boolean => process.env.JH_TIMING_EVENTS === "1";
let processAnnounced = false;
async function timingEvent(runDir: string, ev: Record<string, unknown> | null): Promise<void> {
  if (!timingOn()) return;
  try {
    if (!processAnnounced) {
      processAnnounced = true;
      await event(runDir, { event: "process-started", pid: process.pid, ...(ev?.gen !== undefined ? { gen: ev.gen } : {}) });
    }
    if (ev) await event(runDir, ev);
  } catch {
    // fail open
  }
}

function candArgs(c: CandidateRef, runDir: string): string[] {
  return ["--run", runDir, "--cand-id", c.id, "--cand-dir", c.dir];
}

// ---------------------------------------------------------------- dossier

/** The dev runs the champion `champId` was compared on in generation `gen` (the core's state.championRuns then): the
 * seed's gen-0 dev, else its re-evaluation g<K>-champ (K <= gen, the latest: a promotion is re-evaluated at the next
 * generation's start). */
export function championEvalsAt(runDir: string, gen: number, champId: string): RunScore[] | undefined {
  const read = (f: string) => (existsSync(join(runDir, "evals", f)) ? (JSON.parse(readFileSync(join(runDir, "evals", f), "utf8")) as RunScore[]) : undefined);
  if (champId.startsWith("g0-")) return read("g0-dev.json");
  for (let k = gen; k >= 1; k -= 1) {
    const r = read(`g${k}-champ.json`);
    if (r) return r;
  }
  return undefined;
}

/** The dossier's regression-gate section (lineage 3+, D40): the champion's record on the regression scenarios and, for
 * every measured candidate so far, the gate's count against the champion it faced (gens/gen-N/record.json + evals). */
export function regressionDossier(runDir: string, championRuns: RunScore[], g: RegressionGate): string[] {
  const allowed = regressionAllowed(g, "dev") ?? 0;
  const lines = [
    `## Regression gate (${g.scenarios.length} dev scenarios every measured arm passed in the previous lineage, run as a regression check)`,
    "",
    `A candidate fails selection when, on these scenarios, the cell-nights it loses against the champion minus those it`,
    `wins exceed ${allowed} (${g.maxLostPer28} per 28 planned cell-nights; the final applies the same rule to the champion against the seed).`,
  ];
  let ok = 0, n = 0;
  const failing = new Set<string>();
  for (const r of championRuns.filter((x) => x.valid && g.scenarios.includes(x.scenarioId))) {
    for (const s of nightScores(r)) {
      if (s === null || s === undefined) continue;
      n += 1;
      if (s >= 1) ok += 1;
      else failing.add(r.scenarioId);
    }
  }
  lines.push("", `Champion: ${ok} of ${n} regression cell-nights succeeded${failing.size ? `; failures in ${[...failing].sort().join(", ")}` : ""}.`);
  const rows: string[] = [];
  const gens = join(runDir, "gens");
  const genDirs = existsSync(gens) ? readdirSync(gens).filter((d) => /^gen-\d+$/.test(d)).sort((a, b) => Number(a.slice(4)) - Number(b.slice(4))) : [];
  for (const d of genDirs) {
    const rp = join(gens, d, "record.json");
    if (!existsSync(rp)) continue;
    const rec = JSON.parse(readFileSync(rp, "utf8")) as { gen: number; championBefore: string; candidates: { id: string; label: string; compare?: unknown }[] };
    const champ = championEvalsAt(runDir, rec.gen, rec.championBefore);
    for (const c of rec.candidates.filter((x) => x.compare)) {
      const cf = join(runDir, "evals", `g${rec.gen}-${c.id}-dev.json`);
      if (!champ || !existsSync(cf)) continue;
      // R2 (D133): a voided round or a void generation's candidate: no counts, no pass/fail; R7: its label withheld
      if (genVoided(runDir, rec.gen) || roundVoided(runDir, c.id)) {
        rows.push(`| ${rec.gen} | ${shownLabel(runDir, c.id, c.label)} (${c.id}) | - | - | - | ${VOID_TXT} |`);
        continue;
      }
      const net = regressionNet(JSON.parse(readFileSync(cf, "utf8")) as RunScore[], champ, g);
      rows.push(`| ${rec.gen} | ${shownLabel(runDir, c.id, c.label)} (${c.id}) | ${net.lost} | ${net.won} | ${net.net} | ${net.net > allowed ? "FAIL" : "pass"}${net.lostIn.length ? ` (lost in ${net.lostIn.join(", ")})` : ""} |`);
    }
  }
  if (rows.length) lines.push("", "| gen | candidate | cell-nights lost | won | net | regression gate |", "|---|---|---|---|---|---|", ...rows);
  return lines;
}

async function dossier(context: DossierContext, regression?: RegressionGate, carried: Set<string> = new Set()): Promise<string> {
  const lines: string[] = ["## Jane-specific evidence (dev aggregates; cells are referenced by scenario only)", ""];
  // D44: first-time runs are cold exposure: the drafter sees their aggregate F only (no task, scenario or number per
  // scenario); the core checks the dossier for their ids (rule.parts opaque) as it does for held-out.
  const runs = context.championRuns.filter((r) => r.part !== "first_time");
  const ftRuns = context.championRuns.filter((r) => r.part === "first_time");
  if (ftRuns.length) {
    const by = new Map<string, number[]>();
    for (const r of ftRuns.filter((x) => x.valid)) by.set(r.scenarioId, [...(by.get(r.scenarioId) ?? []), r.score]);
    const f = by.size ? [...by.values()].reduce((s, v) => s + mean(v), 0) / by.size : Number.NaN;
    lines.push(`First-time score F (the champion, L2 off, tasks it never saw before; aggregate only): ${f.toFixed(3)}.`, "");
  }
  const byScen = new Map<string, RunScore[]>();
  for (const r of runs) byScen.set(r.scenarioId, [...(byScen.get(r.scenarioId) ?? []), r]);
  lines.push("| scenario | n | L2-off success | strict | L2-on success | LLM calls/shift (L2 on) | Jane calls/shift |", "|---|---|---|---|---|---|---|");
  for (const [s, rs] of [...byScen.entries()].sort()) {
    const m = (k: string) => {
      const xs = rs.map((r) => num(r.metrics?.[k])).filter((x): x is number => x !== null);
      return xs.length ? mean(xs).toFixed(2) : "-";
    };
    lines.push(`| ${s} | ${rs.length} | ${mean(rs.map((r) => r.score)).toFixed(2)} | ${m("strict")} | ${m("success_on")} | ${m("llm_calls_on")} | ${m("realtime_calls_on")} |`);
  }
  // Rounds the operator voided (an instrument defect decided them): say so, so a good mechanism is not written off
  const voided: string[] = [];
  const roundsDir = join(context.runDir, "rounds");
  if (existsSync(roundsDir)) {
    for (const id of readdirSync(roundsDir)) {
      const v = join(roundsDir, id, "instrument-void.json");
      if (!existsSync(v) || carried.has(id)) continue;   // D92: a carried round is not to be resubmitted
      const cj = join(context.runDir, "gens", `gen-${id.split("-")[0].slice(1)}`, "cands", id, "candidate.json");
      const label = shownLabel(context.runDir, id, existsSync(cj) ? String((JSON.parse(readFileSync(cj, "utf8")) as { label?: string }).label ?? id) : id);
      voided.push(`- ${label} (${id}): not measured. ${String((JSON.parse(readFileSync(v, "utf8")) as { reason?: string }).reason ?? "")}`);
    }
  }
  if (voided.length) lines.push("", "## Candidates whose round was voided (instrument defect; the mechanism was never measured and may be resubmitted)", "", ...voided);
  // D28: candidates whose nights all kept the champion's library (identical to the champion in every scored domain)
  const unchanged: string[] = [];
  if (existsSync(roundsDir)) {
    for (const id of readdirSync(roundsDir).sort()) {
      const v = join(roundsDir, id, "no-change.json");
      if (!existsSync(v)) continue;
      const cj = join(context.runDir, "gens", `gen-${id.split("-")[0].slice(1)}`, "cands", id, "candidate.json");
      const label = shownLabel(context.runDir, id, existsSync(cj) ? String((JSON.parse(readFileSync(cj, "utf8")) as { label?: string }).label ?? id) : id);
      const nights = join(roundsDir, id, "round.json");
      const shipped = existsSync(nights)
        ? ((JSON.parse(readFileSync(nights, "utf8")) as { nights?: { shipped?: boolean; rehearsal?: unknown }[] }).nights ?? [])
            .map((n, k) => `night ${k}: ${n.shipped ? "shipped" : "kept the champion's library"}`)
            .join(", ")
        : "";
      unchanged.push(`- ${label} (${id}): not measured, not falsified. ${shipped}. Its change never reached a scored domain.`);
    }
  }
  if (unchanged.length) {
    lines.push(
      "",
      "## Candidates whose nights changed nothing (D28: identical to the champion in every scored domain, so not measured)",
      "",
      "A night-side change (crystallizer skill or recipe) shows its effect only through the library its nights ship. When",
      "every night kept the champion's library, dev could only measure noise, so the candidate was screened out. The",
      "mechanism is not falsified. Resubmitting it only helps with a reason to expect the night to ship something: one",
      "rehearsal of ~84 paired orders has ~8 discordant pairs from noise alone (docs/findings/2026-11-17-rehearsal-noise-floor.md).",
      "",
      ...unchanged,
    );
  }
  if (regression) lines.push("", ...regressionDossier(context.runDir, runs, regression));
  const libErr = libraryErrorsDossier(context.runDir);
  if (libErr.length) lines.push("", ...libErr);
  const roundPath = join(context.runDir, "rounds", context.champion.id, "round.json");
  if (existsSync(roundPath)) {
    const round = JSON.parse(await readFile(roundPath, "utf8")) as Record<string, unknown>;
    lines.push("", NIGHT_HEAD.slice(1), "", "```json", JSON.stringify(round.night ?? {}, null, 1).slice(0, 4000), "```");
    const report = join(context.runDir, "rounds", context.champion.id, "night", "report.md");
    if (existsSync(report)) lines.push("", "### Its night report (Jane's own words)", "", (await readFile(report, "utf8")).slice(0, 6000));
    // D133: no "Dev failures by kind" table (arms/failures.md): dev failure text can be a first-time task's stop sentence,
    // and the drafter sees first-time tasks as aggregates only (nothing writes that file since D44; it is not read)
  }
  return lines.join("\n");
}

// ---------------------------------------------------------------- scripted drafts (offline smoke, $0)

function scriptedDraft(_domain: Domain, champion: Files, count: number, generation: number): DraftedCandidate[] {
  const settings = JSON.parse(champion["settings.json"] ?? "{}") as Record<string, Record<string, unknown>>;
  const recipe = JSON.parse(champion["skills/crystallizer/recipe.json"] ?? "{}") as Record<string, unknown>;
  const out: DraftedCandidate[] = [];
  const esc = { ...(settings.escalation ?? {}) } as Record<string, unknown>;
  esc.escalate_below = Math.min(0.9, Number(esc.escalate_below ?? 0.55) + 0.05);
  out.push({
    label: `escalate a little earlier (g${generation})`,
    rationale: "Ask Jane when the coworker's next-step confidence is below a slightly higher line.",
    files: { "settings.json": `${JSON.stringify({ ...settings, escalation: esc }, null, 2)}\n` },
  });
  out.push({
    label: `one more practice run at night (g${generation})`,
    rationale: "A third practice run lets a revised routine be checked before it ships.",
    files: { "skills/crystallizer/recipe.json": `${JSON.stringify({ ...recipe, max_rehearsals: Math.min(5, Number(recipe.max_rehearsals ?? 3) + 1) }, null, 2)}\n` },
  });
  const skill = champion["skills/realtime/SKILL.md"] ?? "";
  out.push({
    label: `name the frame first (g${generation})`,
    rationale: "Answers that name the frame they rely on are easier to turn into routines at night.",
    files: { "skills/realtime/SKILL.md": `${skill.trimEnd()}\n\nWhen you answer, name the camera that decided it first.\n` },
  });
  return out.slice(0, count);
}

// ---------------------------------------------------------------- the pack

/** Where the student domains (the harness) are read from: jane/, or the lineage's seed harness when the lineage driver
 * wrote one (D56: RUN/seed-harness = jane/ on main + an operator override's harness patch, e.g. lineage 4's Rust
 * crystallizer skill; scripts/lineage.sh sets JH_SEED_HARNESS only when that dir exists). The core reads it once, for
 * the gen-0 seed; candidates live in the run dir. Student domains are not in the exam digest. */
export function harnessRoot(env: NodeJS.ProcessEnv = process.env): string {
  return env.JH_SEED_HARNESS ? resolve(env.JH_SEED_HARNESS) : JANE;
}

const STUDENT = (name: string, artifacts: string[], skill: string): Domain => ({
  name,
  kind: "student",
  skill: join(PACK_DIR, "domains", skill, "SKILL.md"),
  root: harnessRoot(),
  artifacts,
});

const INSTRUMENT = (name: string, root: string, artifacts: string[], extra: Partial<Domain> = {}): Domain => ({
  name,
  kind: "instrument",
  skill: join(PACK_DIR, "domains", name, "SKILL.md"),
  root,
  artifacts,
  ...extra,
});

/** The files the exam digest hashes besides the instrument domains. With the exam's `routing` key (lineage 3+, D33)
 * also what decides which simulator measures a cell and how MuJoCo simulates it: the router, the gate verdicts it
 * reads and the MuJoCo world code (the scene itself is pinned by routing.scene_sha256 in the exam file). Without the
 * key the list is exactly lineage 1 and 2's. */
export function frozenFiles(examFile: ExamFile, labDir: string): string[] {
  const frozen = [
    // R2-AS4-S2: the static-only exam's freeze manifest (the sealed-completion switch) is part of what is measured
    ...((examFile as { dynamics_dropped?: unknown }).dynamics_dropped !== undefined
      ? [join(REPO, "pack", `freeze-manifest.lineage-${freezeManifestLineage(examFile)}.json`)] : []),
    ...["learning/eval/referee.py", "learning/eval/episode.py", "learning/eval/tasks.py", "learning/eval/plan.py", "learning/eval/batch.py",
      "learning/chaos/__init__.py", "learning/novel/crystal.py", "learning/novel/judges.py", "learning/vla/jev/supervisor.py",
      "learning/vla/jev/mainline_t1t2.py", "learning/vla/jev/client.py"].map((p) => join(labDir, p)),
    // What decides what is measured (the world, its faults, Jane's L2 path, the Veil, the compiler). Orchestration
    // (pack.ts, stage/round.py, stage/lanes.py) is not frozen: fixing a runner bug mid-lineage must not change the exam.
    ...["floor/hook.py", "floor/faults.py", "floor/realtime.py", "veil/core.py", "veil/camera.py", "stage/exam.py", "jane/AGENT.md"].map((p) => join(REPO, p)),
    // D32: the repeat-family trigger is on Jane's L2 path only in a lineage whose exam turns it on
    ...(repeatFamilyOn(examFile) || cameraV2On(examFile) || cameraImx678On(examFile) ? [join(REPO, "floor/escalation.py")] : []),
    // D45: the camera model v2 is what every frame passes through in a lineage whose exam turns it on
    ...(cameraV2On(examFile) ? [join(REPO, "veil/camera2.py")] : []),
    // D122 addendum item 8: the cell -> GPU kind map is part of the measurement in a lineage whose exam has gpu_kinds
    ...((examFile as { gpu_kinds?: unknown }).gpu_kinds ? [join(REPO, "stage/gpukind.py")] : []),
    // D99 notes 10-11: the IMX678 feed model, in a lineage whose exam turns it on
    ...(cameraImx678On(examFile) ? [join(REPO, "veil/camera3.py")] : []),
    // D48: the lab dressing every P4a frame is rendered with, in a lineage whose exam turns it on
    ...labDressingFiles(examFile),
    // D54: the lab lighting (light overs + renderer settings) every P4a frame is rendered with, when the exam turns it on
    ...labLightingFiles(examFile),
    // D53: the train-only checks of the night's GPU training jobs, in a lineage whose exam turns them on
    ...gpuTrainFiles(examFile),
    // D59: the hand skill's hook, network, episode format, key schema and train-only manifest check, with the key
    ...vlaFiles(examFile),
    // D61: the look skill's hook, network, key schema (question enum + prompt) and train-only manifest check, with the key
    ...vlmFiles(examFile),
    // D67: the look model's night refresh (its set, its ship rule, the adapter a library names), with night.vlm_refresh
    ...vlmRefreshFiles(examFile),
    // D56: the day hook that puts the compiled library's error counter on every shift's record, with night.library
    ...libraryErrorFiles(examFile),
    // mj-sense: what decides that the night's rehearsals run on Isaac, with night.rehearsal_backend
    ...rehearsalBackendFiles(examFile),
    // D68: the multi-scene set's checks, with night.frames_extra or vlm.data.multiscene_set
    ...multisceneFiles(examFile),
    // night.resume_once: the resume rule and its fixed message to Jane, with the key
    ...resumeOnceFiles(examFile),
    // night.clock_lines: the clock in Jane's night tools and the README's end paragraph, with the key
    ...clockLinesFiles(examFile),
    // D78: which library a candidate starts from (its start-library.json against the exam's pin), with start_library
    ...startLibraryFiles(examFile),
    // D99: the wrist reading and its faults, with the exam's `era` (2+)
    ...era2TouchFiles(examFile as { era?: unknown; touch_record?: unknown }),
    // lineage 12+: the validity rules (blow-up check, deep-contact FLAG / INVALID), with their exam keys
    ...validityFiles(examFile as { blowup_check?: unknown; deep_contact_audit?: unknown }),
    // D134 item 5: the frozen required candidate (every file of its directory), with the exam key required_candidate
    ...requiredCandidateFiles(examFile as { required_candidate?: unknown }),
    // L13 B12: the dynamics cells' kit code, packages and lab hook, with the exam's `dynamics` block
    ...dynamicsFiles(examFile as { dynamics?: { tasks?: Record<string, unknown> } }, labDir),
  ];
  if (examFile.routing) {
    const parity = examFile.conditions
      .map((c) => `sim/parity/results/${examFile.task}__${(c.startsWith("v1:") ? c.slice(3) : c).replace(":", "_")}.json`)
      .filter((p) => existsSync(join(REPO, p)));
    frozen.push(...["stage/routing.py", "sim/mujoco/routing.py", "sim/parity/jane/results-n20.json", ...parity,
      "sim/mujoco/backend.py", "sim/mujoco/model.py", "sim/mujoco/episode.py", "sim/mujoco/serve.py"].map((p) => join(REPO, p)));
  }
  return frozen;
}

/** The lineage run's scoring plan (stage/scoringplan.py, RUN/scoring-plan.json; SPEED ORDER, l12-world/exam.md Dec 1):
 * null without the file (nothing changes, no python spawned). Rules that cut cells (R2/R3/R4, `cuts`) make the core
 * expect the kept dev and guard counts and put the plan and its kept list into the exam digest (an exam amendment);
 * R1 alone (one scoring per distinct library) changes neither. A refused plan throws (fail closed). */
export interface ScoringPlanInfo { run: string; plan: string; sha256: string; rules: string[]; cuts: boolean;
  kept_file: string | null; dev?: number; guard?: number }
export function scoringPlanFor(examPath: string = EXAM_PATH, env: NodeJS.ProcessEnv = process.env): ScoringPlanInfo | null {
  const n = examLineage(examPath);
  if (n === null) return null;
  const run = join(env.JH_RUNS ?? "/data/jane-hegemon/runs", `lineage-${n}`);
  if (!existsSync(join(run, "scoring-plan.json"))) return null;
  const r = spawnSync(PY, ["-m", "stage.scoringplan", "expected", "--run", run], {
    cwd: REPO, encoding: "utf8", timeout: 120_000,
    env: { ...env, JH_EXAM: examPath, PYTHONPATH: [REPO, env.PYTHONPATH].filter(Boolean).join(":") },
  });
  const last = (r.stdout || "").trim().split("\n").pop() ?? "";
  if (r.status !== 0 || !last.startsWith("{")) {
    throw new Error(`scoring plan ${run}/scoring-plan.json refused: ${(r.stderr || r.stdout || "").trim().slice(-400)}`);
  }
  const info = JSON.parse(last) as Omit<ScoringPlanInfo, "run">;
  if (!info.plan) return null;
  if (info.cuts && (!info.kept_file || !resolve(info.kept_file).startsWith(resolve(run) + "/"))) {
    throw new Error(`scoring plan ${run}/scoring-plan.json: the kept list must live under the run dir (digested as plan:<path>)`);
  }
  return { ...info, run };
}

export default function janePack(): Pack {
  const examFile = loadExamFile();
  const exam = buildExam(examFile);
  // scripts/rehearse.py only (D106 whole-generation rehearsal): under its cell cap the core expects the capped counts of
  // gen 0's dev and guard arms (stage/rehearsecap.py, which refuses to act outside a rehearsal). Unset: nothing changes.
  if (process.env.JH_REHEARSE_CAP) Object.assign(exam, { expected: rehearseExpected() });
  // SPEED ORDER (Dec 1): RUN/scoring-plan.json. Absent: exam, frozen files and roots exactly as before.
  const plan = scoringPlanFor();
  if (plan && process.env.JH_REHEARSE_CAP) throw new Error("scoring plan: refused in a rehearsal (JH_REHEARSE_CAP)");
  if (plan?.cuts) Object.assign(exam, { expected: { ...(exam.expected ?? {}), dev: plan.dev, guard: plan.guard } });
  process.env.JH_SCORING_PLAN = plan ? plan.sha256 : "none";   // stage/round.py refuses a plan this process did not load
  const promotion = promotionFor(examFile, JSON.parse(readFileSync(join(PACK_DIR, "promotion.json"), "utf8")));
  const regression = regressionGateFor(examFile);
  const ftL2On = ftL2OnGateFor(examFile as { gates?: { first_time_l2on?: Partial<FtL2OnGate> } });   // D80, lineage 5+
  // L13 (Amendment 8, P-14; toplines.ts): the per-top-line gates and the per-part void. Without exam dynamics: undefined
  const topLines: TopLineGateOpts | undefined = dynOn(examFile) ? { rule: promotion as unknown as PromotionRule,
    tols: topLineTols(examFile) as TopLineTols, dynRegression: dynRegressionGateFor(examFile),
    expectedHeldoutDyn: dynHeldoutManifest(examFile),
    // the P-14 denominator is the exam's dev list; under a rehearsal cap or a scoring plan's cuts it is not known here
    ...(process.env.JH_REHEARSE_CAP || plan?.cuts ? {} : { planned: plannedByPart(exam.dev, examFile,
      (s) => (tidOf(s) ? !((tidOf(s) as string) in (examFile.graduated?.tasks ?? {})) : isFtScenario(s))) }) } : undefined;
  const partVoids = new Map<string, string>();   // runDir#gen -> the P-14 cause (voidGeneration records it)
  // JH_LAB_DIR, else the sibling ../jane-sim-lab (scripts/setup-workspace.sh), else the pinned lab tree under /data
  const sibLab = join(REPO, "..", "jane-sim-lab");
  const labDir = process.env.JH_LAB_DIR ?? (existsSync(join(sibLab, "learning", "eval", "episode.py")) ? sibLab
    : `/data/jane-hegemon/lab/${examFile.lab_commit}`);
  const frozen = frozenFiles(examFile, labDir);
  if (plan?.cuts) frozen.push(join(plan.run, "scoring-plan.json"), resolve(plan.kept_file as string));   // the amendment
  const fake = process.env.JH_FAKE === "1";
  // D133: the first-time leak check (dossier and lint) for an exam with first-time dev tasks, never in a fake run
  const ftLeak = !fake && ftLeakOn(examFile as { first_time?: { dev?: unknown } });
  let ftRunDir: string | null = null;   // the run dir of the last dossier: the lint reads its train logs too
  let ftGen = 0;                        // ... and its generation (ftLeakReady fails closed at generation >= 1)
  const started = new Map<string, Promise<string>>();
  // D134 item 5 (exam required_candidate): verified at load (key, frozen files, combined sha, insert file); null without it
  const reqCand = requiredCandidateLoad(examFile as { required_candidate?: unknown; null_candidate?: unknown; candidates_tested?: unknown;
    era2_step?: unknown });
  /** The generation's required frozen draft, once per generation, champion and run (the dossier and requiredDrafts ask
   * twice): the draft, or the refusal it throws again (the dossier check runs once). */
  const reqMemo = new Map<string, { draft: DraftedCandidate } | { error: Error }>();
  const requiredFrozen = (generation: number, champion: Files, runDir: string): DraftedCandidate | null => {
    if (!reqCand || generation !== reqCand.key.gen) return null;
    const k = `${generation}|${championDigest(champion)}|${runDir}`;
    let m = reqMemo.get(k);
    if (!m) {
      try {
        m = { draft: requiredCandidateDraft({ key: reqCand.key, frozen: reqCand.frozen, champion,
          domain: pack.domains.find((d) => d.name === "harness"), frozenPaths: pack.frozen ?? [], exam: pack.exam,
          check: (texts) => ftLeakCheck(texts, { exam: EXAM_PATH, runDir: runDir || null }) }) };
      } catch (e) {
        m = { error: e instanceof Error ? e : new Error(String(e)) };
      }
      reqMemo.set(k, m);
    }
    if ("error" in m) throw m.error;
    return m.draft;
  };
  // D78 + D92: a generation's required drafts, the same for the dossier and requiredDrafts: the start library first (only
  // with the exam key), then the carried candidates (as many as leave the drafter one slot). `fields`: a carry keeps its
  // `combines` exactly where the drafter may declare one (draftFields)
  // D92 addendum 2: a carry that conflicts with the champion becomes the drafter's merge slot where the merge lint runs
  // (the novelty lint's lineages, never JH_FAKE); elsewhere the soft ask as before
  const requiredPlan = (generation: number, champion: Files, runDir: string, log: boolean, championId?: string) => {
    if (runDir) _setSeedRunDir(runDir);
    if (runDir && examFile.champion_repeat?.gate) materializeVoidCarries(runDir);   // D113 rule 3 (gate key only)
    // D113 rule 8 (gate key only): the generation after a void one is that generation run again whole: its carries take
    // every slot, the drafter's included (the drafter drafts again in the generation after); else D92's count - 1
    const voidRerun = Boolean(runDir && examFile.champion_repeat?.gate && voidCarriedInto(runDir, generation));
    const startLibrary: { draft: DraftedCandidate | null; why: string } = startLibraryOn(examFile)
      ? requiredStartLibrary(examFile, generation, champion, runDir) : { draft: null, why: "no start libraries in this exam" };
    // D104: the choices the lineage's library already descends from (the dossier's reset paragraph, the lint)
    const descends = startLibraryOn(examFile) ? seedDescendsFrom(examFile.start_library, seedLibraryDir(runDir)) : {};
    // D122: the null candidate takes the first slot of every generation from null_candidate.from_gen (a void's rerun too)
    const nullFromGen = nullCandidateFrom(examFile as { null_candidate?: unknown });
    const nullDraft: DraftedCandidate | null = nullFromGen !== null && generation >= nullFromGen
      ? { label: NULL_LABEL, rationale: NULL_RATIONALE, files: { ...champion, ...nullFiles(champion) } } : null;
    // D134 item 5 (exam required_candidate): the frozen change, in its generation only, right after the null (throws: stops)
    const reqDraft = requiredFrozen(generation, champion, runDir);
    const carry: CarryOutcome = runDir
      ? carriedDrafts(generation, champion, runDir, draftCount() - (voidRerun ? 0 : 1) - (startLibrary.draft ? 1 : 0) - (nullDraft ? 1 : 0) -
        (reqDraft ? 1 : 0),
        { fields: noveltyOn() && !fake, log, merge: noveltyOn() && !fake, ...(championId ? { championId } : {}),
          ...(voidRerun ? { drafterSlot: false } : {}), ...(candidatesTestedOf(examFile as { candidates_tested?: unknown }) !== null
            ? { queue: true } : {}) })
      : { drafts: [], conflicts: [], skipped: [] };
    return { startLibrary, carry, nullDraft, reqDraft,
      taken: (nullDraft ? 1 : 0) + (reqDraft ? 1 : 0) + (startLibrary.draft ? 1 : 0) + carry.drafts.length, descends };
  };

  const digest = async (): Promise<string> => {
    if (!eventEnv.examDigest) eventEnv.examDigest = await examDigest(pack);
    return eventEnv.examDigest;
  };
  // The console's Exam/Lineage pages: one `lineage-started` and gen 0's `generation-started` per run dir (gen >= 1
  // emits generation-started from screen()). A marker file keeps them once across resumes.
  const lineageStarted = async (runDir: string, seed: CandidateRef): Promise<void> => {
    const marker = join(runDir, ".lineage-started");
    if (existsSync(marker)) return;
    await writeFile(marker, new Date().toISOString());
    const reps = examFile.reps;
    // the real cell counts: dev L2-off per scenario (exam dev_reps, lineage 3+), else length x reps
    const nDev = exam.expected?.dev ?? exam.dev.length * reps, nGuard = exam.guard.length * reps;
    const nTrain = exam.dev.filter((s) => !isFtScenario(s)).length * (examFile.seeds.train_reps ?? examFile.seeds.train?.length ?? 0), nHeld = exam.heldout.filter((s) => !isFtScenario(s)).length * reps
      + exam.heldout.filter((s) => isFtScenario(s)).length * Number(examFile.first_time?.heldout_reps ?? examFile.first_time?.reps ?? 0);
    const name = basename(runDir);
    await event(runDir, {
      event: "lineage-started", gen: 0, lineage: name, pack: "jane", backend: (examFile as { backend?: string }).backend ?? "isaac",
      label: `${name.replace("-", " ")} · ${examFile.task}, ${examFile.conditions.length} conditions × ${examFile.profiles.join("/")}, seed ${seed.id}`,
      // JH_SEED_LABEL: set by scripts/lineage.sh for a lineage the driver seeded from the previous one (D35)
      seed: { id: seed.id, label: process.env.JH_SEED_LABEL || "Jane r1 library + current harness" },
      splits: { train: nTrain, dev: nDev, guard: nGuard, heldout: nHeld },
      ...(ftFrozen(examFile) ? { first_time: { dev_scenarios: ftDevScenarios(examFile).length, dev_cells: ftDevScenarios(examFile).length * (examFile.first_time?.reps ?? 0), heldout_tokens: readTokens(examFile.first_time?.heldout_tokens_file).length, reps: examFile.first_time?.reps } } : {}),
      nights: examFile.nights ?? 1,
      seed_scheme: examFile.seed_scheme?.kind ?? "shared",
      max_usd: Number(process.env.JH_MAX_USD ?? 0) || undefined,
    });
    await event(runDir, { event: "generation-started", gen: 0, champion: seed.id, k: 1, candidates: [seed.id] });
  };
  const ensureRound = (c: CandidateRef, runDir: string, gen?: number): Promise<string> => {
    const existing = started.get(c.id);
    if (existing) return existing;
    // D122: the null candidate's round is marked before it starts (its own day key, never "no change"; stage/round.py)
    const g = gen ?? Number(/^g(\d+)-/.exec(c.id)?.[1] ?? Number.NaN);
    const isNull = Number.isInteger(g) && nullIdOf(runDir, g) === c.id;
    const p = mkdir(join(runDir, "rounds", c.id), { recursive: true }).then(async () => {
      if (isNull && !existsSync(join(runDir, "rounds", c.id, "null-candidate.json"))) {
        await writeFile(join(runDir, "rounds", c.id, "null-candidate.json"), `${JSON.stringify({ gen: g, rule: "D120 addendum, D122",
          why: "the champion's files unchanged: its own day and nights, never screened as no change" }, null, 1)}\n`);
      }
    }).then(digest).then(() =>
      runPy(["round", ...candArgs(c, runDir), ...(fake ? ["--fake"] : [])], join(runDir, "rounds", c.id, "round.log"), gen),
    );
    started.set(c.id, p);
    return p;
  };

  // D105 items 3-4 (reporting only): gens/gen-K/pairing.json, refreshed as dev arms land; once the verdict exists (and the
  // champion repeat, when the switch is on, is done) one lineage.log block and one `generation-pairing` event (marker
  // gens/gen-K/.pairing-logged keeps them once across restarts). Fails open: reporting never stops a generation.
  const rule = promotion as unknown as PromotionRule;
  const pairingLogging = new Set<string>();   // in this process: once per generation, even while the marker is written
  const pairingUpdate = async (runDir: string, gen: number, champion?: string): Promise<ReturnType<typeof pairingReport>> => {
    try {
      if (gen < 1 || !runDir) return null;
      const sw = championRepeatSwitch(runDir);
      const r = pairingReport(runDir, gen, rule, { ...(champion ? { champion } : {}), repeatOn: Boolean(sw && gen >= sw.fromGen) });
      if (!r) return null;
      writePairing(runDir, r);
      const marker = join(runDir, "gens", `gen-${gen}`, ".pairing-logged");
      if (r.complete && !existsSync(marker) && !pairingLogging.has(`${runDir}#${gen}`)) {
        pairingLogging.add(`${runDir}#${gen}`);
        const ts = new Date().toISOString();
        await appendFile(join(runDir, "lineage.log"), pairingLines(r).map((l) => `${ts} ${l}\n`).join(""));
        await event(runDir, { event: "generation-pairing", gen, champion: r.champion.id, stored: r.champion.stored,
          champion_nights: r.champion.nights, noise: r.champion.noise,
          candidates: r.candidates.map((c) => ({ id: c.id, label: c.label, official: c.official, nights: c.nights.map(({ vsChampion, ...n }) =>
            ({ ...n, delta: vsChampion?.delta ?? null, ci90: vsChampion?.ci90 ?? null })), base: c.base ? { id: c.base.id, shared: c.base.shared,
            delta: c.base.d?.delta ?? null, ci90: c.base.d?.ci90 ?? null } : null, ...(c.vsRepeat !== undefined ? { vs_repeat: c.vsRepeat } : {}) })),
          ...(r.repeat ? { repeat: r.repeat } : {}), ...(r.unsafe ? { unsafe: r.unsafe } : {}),
          summary: pairingLines(r)[0].slice(0, 600) });
        await writeFile(marker, r.at);   // after the log and the event: a crash before it repeats them, never loses them
      }
      return r;
    } catch (e) {
      console.error(`pairing report gen ${gen}: ${e instanceof Error ? e.message : String(e)} (reporting only)`);
      return null;
    }
  };
  // D105 item 1 (measurement only; the operator's switch driver/champion-repeat-lineage-<n>.json {from_gen, why}): the
  // champion's harness and libraries scored again on the same dev cells, both L2 settings, in the generation's own
  // hours: started once the first candidate of the generation starts a dev arm, as the core's champion re-score runs
  // (stage.round eval, tag g<K>-champ-repeat; its arms are cached, so a restarted unit runs only what is missing). Its
  // runs go to evals/g<K>-champ-repeat.json, which the core never reads.
  // once per generation and process: wait for the core's verdict (gens/gen-K/record.json `at`), then report. Polls with
  // an unref'd timer (never keeps the process up), at most 24 h.
  const sleep = (ms: number) => new Promise<void>((res) => { const t = setTimeout(res, ms); t.unref(); });
  const watching = new Set<string>();
  const VERDICT_POLL_MS = Number(process.env.JH_PAIRING_POLL_S ?? 30) * 1000;
  const watchVerdict = (runDir: string, gen: number): void => {
    const key = `${runDir}#${gen}`;
    if (gen < 1 || watching.has(key) || existsSync(join(runDir, "gens", `gen-${gen}`, ".pairing-logged"))) return;
    watching.add(key);
    void (async () => {
      const rp = join(runDir, "gens", `gen-${gen}`, "record.json");
      for (let t = 0; t < 24 * 3600 * 1000; t += VERDICT_POLL_MS) {
        try {
          if ((JSON.parse(readFileSync(rp, "utf8")) as { at?: string }).at) break;
        } catch {
          // not written yet
        }
        await sleep(VERDICT_POLL_MS);
      }
      await pairingUpdate(runDir, gen);
    })();
  };
  const repeats = new Map<number, Promise<void>>();
  // D105 item 2 (exam key champion_repeat, lineage 10+): the repeat runs every generation from from_gen without the
  // operator's switch; with gate: true the selection gate needs it (janeRepeatGate), so a candidate's dev evaluate waits for it
  const repeatGateFrom: number | null = examFile.champion_repeat ? Math.max(1, Number(examFile.champion_repeat.from_gen ?? 1)) : null;
  const repeatGate = Boolean(examFile.champion_repeat?.gate);
  const repeatLanes = repeatLaneArgs(examFile);   // [] without champion_repeat.lanes: the old eval arguments exactly
  let lastRunDir: string | null = null;
  const REPEAT_POLL_MS = Number(process.env.JH_REPEAT_POLL_S ?? 60) * 1000;
  // D113 (gate on only): the repeat runs of a generation in flight in this process, and their stop switch
  const repeatRunning = new Set<number>();
  const repeatAborts = new Map<number, AbortController>();
  const repeatSignal = (generation: number): AbortSignal | undefined => {
    if (!repeatGate) return undefined;
    if (!repeatAborts.has(generation)) repeatAborts.set(generation, new AbortController());
    return repeatAborts.get(generation)?.signal;
  };
  // D122 items 3-4 (exam night_gate; pack/nightgate.ts): the selection gate is ONE comparison against the pooled baseline
  // (the champion's stored nights, the repeat's re-scored ones in their place, the null candidate's fresh nights) with
  // the night term. Without the key: nothing here runs and every call below is today's.
  const nightGate: NightGate | undefined = nightGateFor(examFile as { night_gate?: unknown });
  if (nightGate && !(repeatGate && repeatGateFrom !== null)) {
    throw new Error("exam night_gate needs champion_repeat.gate (D122: the same-generation repeat is part of the pooled baseline)");
  }
  // era2-l11-gate-fix (review item 7b): no generation can run the old gate by accident (from_gen must agree)
  const fromGenProblems = nightGateFromGenProblems(examFile as { night_gate?: unknown });
  if (fromGenProblems.length) throw new Error(`exam night_gate refused (D122/D113): ${fromGenProblems.join("; ")}`);
  // L12 boundary (exam invalid_task_gate, overseer Nov 28): a task above max_frac INVALID in any arm leaves the night
  // gate's comparison for every arm (pack/invalidgate.ts); it needs the night gate (the only gate that sees every arm)
  const invalidGate: InvalidGate | undefined = invalidGateFor(examFile as { invalid_task_gate?: unknown });
  if (invalidGate && !nightGate) throw new Error("exam invalid_task_gate needs night_gate (the comparison it filters)");
  const invalidLogged = new Set<string>();
  const nullFrom = nullCandidateFrom(examFile as { null_candidate?: unknown });
  const candidatesTested = candidatesTestedOf(examFile as { candidates_tested?: unknown });
  /** era2-l11-gate-fix (review item 8a, exam candidates_tested): the pack's screen failed in this generation: nothing is
   * tested in it (evaluate runs no candidate) and the generation is void (voidGeneration), never "test all". */
  const screenFailedPath = (runDir: string, gen: number): string => join(runDir, "gens", `gen-${gen}`, "screen-failed.json");
  /** D120 addendum / D122: the null candidate's id in generation `gen` (the core's required.json), or null. */
  const nullIdOf = (runDir: string, gen: number): string | null => (nullFrom !== null && gen >= nullFrom ? nullIdAt(runDir, gen) : null);
  /** The champion's stored kept nights (the core's state.championRuns in state.json). */
  const storedNights = (runDir: string): number => {
    const st = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { championRuns?: RunScore[] };
    return armNights(st.championRuns ?? [], "the champion's stored");
  };
  /** The stored libraries the repeat re-scores (D122, Hegemon 19:06Z: (k*g + i) mod stored; every one after a drift
   * void). null without night_gate: the repeat re-scores every kept library, as before. */
  /** era2-l11-gate-fix (review item 2): the night ids (original night indexes, D95) of the champion's stored nights, as
   * stage/round.py recorded them on the stored rows (metrics.night_ids). Rows without ids (scored before the key) map
   * position k to night k only when the champion's round has no D95 ruling; otherwise the libraries cannot be named and
   * the repeat is refused (the generation is then void by D113 rule 3, never a shifted pool). */
  const storedIds = (runDir: string, gen: number): number[] => {
    const st = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { championRuns?: RunScore[] };
    const rows = st.championRuns ?? [];
    const S = armNights(rows, "the champion's stored");
    const ids = nightIdsOf(rows, "the champion's stored");
    if (ids) {
      if (ids.length !== S) throw new Error(`D122: the champion's stored rows carry ${ids.length} night ids for ${S} nights`);
      return ids;
    }
    const champ = championOf(runDir, gen);
    if (champ && existsSync(join(runDir, "rounds", champ, "night-void.json"))) {
      throw new Error(`D122: the champion's stored rows carry no night ids and its round ${champ} has a D95 ruling: the ` +
        "libraries the stored nights came from cannot be named, the repeat is not run");
    }
    return [...Array(S).keys()];
  };
  /** The stored libraries the repeat re-scores (D122, Hegemon 19:06Z: (k*g + i) mod stored; every one after a drift
   * void, and every one in every generation with repeat_nights "all"), by stored position and by night id. null without
   * night_gate: the repeat re-scores every kept library, as before. */
  const repeatRequestFor = (runDir: string, gen: number): { night_positions: number[]; night_ids: number[] } | null => {
    if (!nightGate) return null;
    const positions = repeatPositions(gen, storedNights(runDir), nightGate.repeatNights,
      nightGate.repeatAll || Boolean(readVoid(runDir, gen - 1)?.drift));
    const sids = storedIds(runDir, gen);
    return { night_positions: positions, night_ids: positions.map((p) => sids[p]) };
  };
  const championRepeat = (runDir: string, champion: CandidateRef, generation: number, ids: string[]): void => {
    if (repeats.has(generation) || generation < 1) return;
    const sw = repeatGateFrom !== null ? { fromGen: repeatGateFrom, why: "exam champion_repeat (D105 item 2, pre-registered)", path: "" }
      : championRepeatSwitch(runDir);
    if (!sw || generation < sw.fromGen) return;
    const tag = repeatTag(generation);
    if (repeatGate) repeatRunning.add(generation);
    const p = (async () => {
      const cache = join(runDir, "evals", `${tag}.json`);
      if (!existsSync(cache)) {
        while (!devStarted(runDir, ids)) await sleep(REPEAT_POLL_MS);
        const t0 = Date.now();
        await event(runDir, { event: "champion-repeat", gen: generation, state: "started", champion: champion.id, tag, why: sw.why });
        const scenFile = join(runDir, "rounds", champion.id, `${tag}.scenarios.json`);
        const pos = repeatRequestFor(runDir, generation);   // D122: only under night_gate (positions and night ids)
        await writeFile(scenFile, JSON.stringify({ scenarios: exam.dev, reps: exam.reps, ...(pos ?? {}),
          ...repeatPairWith(examFile, ids) }));   // {} unless champion_repeat.lanes "paired"
        const out = await runPy(["eval", ...candArgs(champion, runDir), "--split", "dev", "--tag", tag, "--scenarios", scenFile,
          ...repeatLanes, ...(fake ? ["--fake"] : [])], join(runDir, "rounds", champion.id, `${tag}.log`), generation,
          repeatSignal(generation));
        const runs = JSON.parse(out.trim().split("\n").pop() ?? "[]") as RunScore[];
        await mkdir(join(runDir, "evals"), { recursive: true });
        await writeFile(`${cache}.tmp`, JSON.stringify(runs));
        await rename(`${cache}.tmp`, cache);
        await event(runDir, { event: "champion-repeat", gen: generation, state: "finished", champion: champion.id, tag, n: runs.length,
          valid: runs.filter((r) => r.valid).length, wall_s: Math.round((Date.now() - t0) / 1000) });
      }
      await pairingUpdate(runDir, generation, champion.id);
    })().catch(async (e) => {
      console.error(`champion repeat gen ${generation}: ${e instanceof Error ? e.message : String(e)} (measurement only)`);
      try {
        await event(runDir, { event: "champion-repeat", gen: generation, state: "failed", champion: champion.id, tag, reason: String(e).slice(0, 300) });
      } catch {
        // reporting only
      }
    }).finally(() => repeatRunning.delete(generation));
    repeats.set(generation, p);
  };
  // D113 rules 2-3 (exam champion_repeat.gate, gen >= from_gen; pack/repeatgate.ts settleRepeat): before the gate reads
  // the repeat, wait for it, bounded 6 h after the last candidate's dev arm finished; a short or missing repeat has its
  // missing cells run once more; still short: the generation is void (gens/gen-K/void.json, a `generation-void` event, a
  // lineage.log line; Pack.voidGeneration hands the cause to the core). Once per generation and process; a restarted
  // process settles again from disk (the arms are cached; a void already decided is read back).
  const settles = new Map<string, Promise<Settled>>();
  const genIds = (runDir: string, gen: number): string[] => {
    try {
      // D122 (candidates_tested): a deferred candidate runs no round in this generation: not one of its rounds
      return ((JSON.parse(readFileSync(join(runDir, "gens", `gen-${gen}`, "drafted.json"), "utf8")) as { ids?: string[] }).ids ?? [])
        .filter((id) => !existsSync(join(runDir, "rounds", id, "deferred.json")));
    } catch {
      return [];
    }
  };
  const repeatChampion = (runDir: string, gen: number): CandidateRef => ({ id: championOf(runDir, gen) ?? "", label: "champion",
    dir: championDirOf(runDir, gen), files: {} });
  const runRerun = async (runDir: string, champion: CandidateRef, gen: number, cells: string[]): Promise<void> => {
    const tag = rerunTag(gen);
    try {
      const scenFile = join(runDir, "rounds", champion.id, `${tag}.scenarios.json`);
      await mkdir(dirname(scenFile), { recursive: true });
      const pos = repeatRequestFor(runDir, gen);   // D122: the rerun scores the same stored libraries as the repeat
      await writeFile(scenFile, JSON.stringify({ scenarios: exam.dev, reps: exam.reps, cells, ...(pos ?? {}) }));
      const why = `D113 rule 3: the same-generation champion repeat is short; its ${cells.length} cells that are not valid run once more`;
      await event(runDir, { event: "champion-repeat", gen, state: "rerun-started", champion: champion.id, tag, cells: cells.length, why });
      await appendFile(join(runDir, "lineage.log"), `${new Date().toISOString()} gen ${gen} champion repeat rerun (D113 rule 3): ` +
        `${cells.length} cells not valid run once more under ${tag}\n`);
      const t0 = Date.now();
      const out = await runPy(["eval", ...candArgs(champion, runDir), "--split", "dev", "--tag", tag, "--scenarios", scenFile,
        ...repeatLanes, ...(fake ? ["--fake"] : [])], join(runDir, "rounds", champion.id, `${tag}.log`), gen, repeatSignal(gen));
      const runs = JSON.parse(out.trim().split("\n").pop() ?? "[]") as RunScore[];
      const cache = join(runDir, "evals", `${tag}.json`);
      await mkdir(join(runDir, "evals"), { recursive: true });
      await writeFile(`${cache}.tmp`, JSON.stringify(runs));
      await rename(`${cache}.tmp`, cache);
      await event(runDir, { event: "champion-repeat", gen, state: "rerun-finished", champion: champion.id, tag, n: runs.length,
        valid: runs.filter((r) => r.valid).length, wall_s: Math.round((Date.now() - t0) / 1000) });
    } catch (e) {
      console.error(`champion repeat rerun gen ${gen}: ${e instanceof Error ? e.message : String(e)}`);
      try {
        await event(runDir, { event: "champion-repeat", gen, state: "rerun-failed", champion: champion.id, tag, reason: String(e).slice(0, 300) });
      } catch {
        // reporting only
      }
    }
  };
  const recordVoid = async (runDir: string, gen: number, ids: string[], s: Extract<Settled, { kind: "void" }>,
    opts: { rule?: string; drift?: boolean; noCarry?: Map<string, string> } = {}): Promise<VoidRecord> => {
    repeatAborts.get(gen)?.abort();   // nothing of this generation's repeat is read any more
    const carry: string[] = [];
    const skipped: { id: string; why: string }[] = [];
    const rule = opts.rule ?? "D113 rule 3";
    for (const id of ids) {
      const rd = join(runDir, "rounds", id);
      if (nullIdOf(runDir, gen) === id) skipped.push({ id, why: "the null candidate (D122): rebuilt in every generation" });
      else if (existsSync(join(rd, "deferred.json"))) skipped.push({ id, why: "deferred untested (D122): already carried" });
      else if (existsSync(join(rd, "no-change.json"))) skipped.push({ id, why: "no change (D28): nothing of its own to measure" });
      else if (existsSync(join(rd, "instrument-void.json"))) skipped.push({ id, why: "an operator's instrument-void ruling governs it" });
      else if (opts.noCarry?.has(id)) {
        // Hegemon (Nov 24 23:11Z): voided twice in a row, it is not tested a third time; with the queue (candidates_tested)
        // it goes to the END of the queue (origin: this generation, after every choice), the reason shown in the dossier
        const why = opts.noCarry.get(id) as string;
        if (candidatesTested !== null) {
          const note = `its test ended without a verdict in two generations in a row (generations ${gen - 1} and ${gen} were void); ` +
            "it waits at the end of the queue";
          mkdirSync(rd, { recursive: true });
          writeFileSync(join(rd, "deferred.json"), `${JSON.stringify({ gen, rank: QUEUE_END, origin: { round: id, gen, choice: QUEUE_END },
            rule: "D113 rule 8 + carried once (Hegemon, Nov 24 23:11Z)", note,
            carry: { gen: gen + 1, why: `voided twice in a row (generations ${gen - 1} and ${gen}): to the end of the queue` },
            ts: new Date().toISOString() }, null, 1)}\n`);
          skipped.push({ id, why: `${why}; to the END of the queue (rounds/${id}/deferred.json), not tested a third time in a row` });
        } else skipped.push({ id, why });
      }
      else carry.push(id);
    }
    const at = new Date().toISOString();
    const rec: VoidRecord = { gen, void: true, rule, cause: s.cause, ...(opts.drift ? { drift: true } : {}),
      repeat: { tag: repeatTag(gen), found: s.rows.found, valid: s.rows.valid, expected: s.rows.expected, need: Math.ceil(0.9 * s.rows.expected),
        rerun: { tag: rerunTag(gen), ran: s.rows.rerun, cells: s.rerunCells } },
      last_arm_at: new Date(s.lastArmAt).toISOString(), deadline: new Date(s.deadline).toISOString(), decided_at: at,
      candidates: ids, carry: { gen: gen + 1, ids: carry, skipped }, core_records_void: coreVoidHook() };
    await mkdir(dirname(voidPath(runDir, gen)), { recursive: true });
    await writeFile(`${voidPath(runDir, gen)}.tmp`, `${JSON.stringify(rec, null, 1)}\n`);
    await rename(`${voidPath(runDir, gen)}.tmp`, voidPath(runDir, gen));
    await appendFile(join(runDir, "lineage.log"), `${at} gen ${gen} VOID (${rule}): ${s.cause}; no promotion, the champion is not ` +
      `recorded as retained, the plateau count does not move${coreVoidHook() ? "" : " (NOT honoured by this hegemon core: it has no " +
        "Pack.voidGeneration and records the generation as champion retained)"}; carried to generation ${gen + 1}: ` +
      `${carry.join(", ") || "none"}${skipped.length ? `; not carried: ${skipped.map((x) => `${x.id} (${x.why})`).join(", ")}` : ""}\n`);
    await event(runDir, { event: "generation-void", gen, rule, cause: s.cause, repeat: rec.repeat, deadline: rec.deadline,
      carry: rec.carry, core_records_void: rec.core_records_void });
    return rec;
  };
  const settleGen = (runDir: string, gen: number): Promise<Settled> => {
    const k = `${runDir}#${gen}`;
    const had = settles.get(k);
    if (had) return had;
    const p = (async (): Promise<Settled> => {
      const ids = genIds(runDir, gen);
      await Promise.allSettled(ids.map((id) => started.get(id) ?? Promise.resolve("")));   // every round of the generation
      const champion = repeatChampion(runDir, gen);
      const v = readVoid(runDir, gen);
      if (v) return { kind: "void", rows: repeatRows(runDir, gen, exam), cause: v.cause, lastArmAt: Date.parse(v.last_arm_at),
        deadline: Date.parse(v.deadline), rerunCells: v.repeat.rerun.cells };
      if (!repeats.has(gen)) championRepeat(runDir, champion, gen, ids);
      const s = await settleRepeat({
        rows: () => repeatRows(runDir, gen, exam),
        lastArmAt: () => lastArmAt(runDir, ids),
        running: () => (repeatRunning.has(gen) ? repeats.get(gen) ?? null : null),
        resume: () => {
          repeats.delete(gen);
          championRepeat(runDir, champion, gen, ids);
          return repeats.get(gen) ?? Promise.resolve();
        },
        rerun: (cells) => runRerun(runDir, champion, gen, cells),
      });
      if (s.kind === "void") await recordVoid(runDir, gen, ids, s);
      else if (s.kind === "ok") {
        await event(runDir, { event: "champion-repeat", gen, state: "accepted", champion: champion.id, tag: repeatTag(gen),
          valid: s.rows.valid, expected: s.rows.expected, rerun: s.rows.rerun, why: "D113 rule 2: >= 90 % of the expected cells valid" });
      }
      return s;
    })();
    settles.set(k, p);
    return p;
  };
  // D109 rule 6 (exam lane_boot, lineage 10+; measurement only): once the generation's champion repeat (dev) is done,
  // the same champion is scored again on the exam's guard split under its own tag (evals/g<K>-champ-repeat-guard.json,
  // never read by the core or the gate). Off when the generation's champion repeat is off, and without the key.
  const guardRepeats = new Map<number, Promise<void>>();
  const championRepeatGuard = (runDir: string, champion: CandidateRef, generation: number): void => {
    if (!guardRepeatOn(examFile) || guardRepeats.has(generation) || generation < 1) return;
    const dev = repeats.get(generation);
    if (!dev) return;
    const tag = guardRepeatTag(generation);
    const p = (async () => {
      await dev;
      const cache = join(runDir, "evals", `${tag}.json`);
      if (existsSync(cache)) return;
      if (repeatGate && readVoid(runDir, generation)) return;   // D113 rule 3: a void generation measures nothing more
      const t0 = Date.now();
      await event(runDir, { event: "champion-repeat", gen: generation, state: "started", champion: champion.id, tag, split: "guard",
        why: "D109 rule 6: the champion repeat also covers the guard (exam lane_boot)" });
      const scenFile = join(runDir, "rounds", champion.id, `${tag}.scenarios.json`);
      await writeFile(scenFile, JSON.stringify({ scenarios: exam.guard, reps: exam.reps }));
      const out = await runPy(["eval", ...candArgs(champion, runDir), "--split", "guard", "--tag", tag, "--scenarios", scenFile, ...(fake ? ["--fake"] : [])],
        join(runDir, "rounds", champion.id, `${tag}.log`), generation, repeatSignal(generation));   // D113: stopped by a void
      const runs = JSON.parse(out.trim().split("\n").pop() ?? "[]") as RunScore[];
      await mkdir(join(runDir, "evals"), { recursive: true });
      await writeFile(`${cache}.tmp`, JSON.stringify(runs));
      await rename(`${cache}.tmp`, cache);
      await event(runDir, { event: "champion-repeat", gen: generation, state: "finished", champion: champion.id, tag, split: "guard",
        n: runs.length, valid: runs.filter((r) => r.valid).length, wall_s: Math.round((Date.now() - t0) / 1000) });
    })().catch(async (e) => {
      console.error(`champion repeat (guard) gen ${generation}: ${e instanceof Error ? e.message : String(e)} (measurement only)`);
      try {
        await event(runDir, { event: "champion-repeat", gen: generation, state: "failed", champion: champion.id, tag, split: "guard",
          reason: String(e).slice(0, 300) });
      } catch {
        // reporting only
      }
    });
    guardRepeats.set(generation, p);
  };

  // D122 items 3-4: the night gate's baseline per generation (decided once per process from the rows on disk; a void it
  // finds is recorded by voidGeneration, which the core calls after every candidate's gate)
  const nightVoids = new Map<string, { cause: string; drift: boolean }>();
  const nightRecord = (runDir: string, gen: number, id: string, rec: Record<string, unknown>): void => {
    try {   // gens/gen-K/night-gate.json: every judged row's numbers (reporting; never read by a gate)
      const p = join(runDir, "gens", `gen-${gen}`, "night-gate.json");
      const cur = existsSync(p) ? (JSON.parse(readFileSync(p, "utf8")) as { candidates?: Record<string, unknown> }) : {};
      const next = { gen, rule: "D122 items 3-4", candidates: { ...(cur.candidates ?? {}), [id]: { ...rec, at: new Date().toISOString() } } };
      writeFileSync(`${p}.tmp`, `${JSON.stringify(next, null, 1)}\n`);
      renameSync(`${p}.tmp`, p);
    } catch (e) {
      console.error(`night-gate record gen ${gen}: ${e instanceof Error ? e.message : String(e)} (reporting only)`);
    }
  };
  /** era2-l11-gate-fix (review item 7a): D113 for n nights. The night gate's verdicts per generation: a tested candidate
   * (not the null, not deferred, not D28 no-change) that has none (fewer than min_candidate_nights kept nights, or a dev
   * arm below the core's 90 % bar, which the core never gates) makes the generation VOID (no verdict, the champion not
   * retained, the plateau count unchanged, every candidate carried: D113 rules 3 and 8), never "champion retained". */
  const nightJudged = new Set<string>();
  const nightNotJudged = new Map<string, string>();
  const unjudgedVoid = (runDir: string, gen: number, ids: string[]): { cause: string; drift: boolean; noCarry: Map<string, string> } | undefined => {
    const nid = nullIdOf(runDir, gen);
    const tested = ids.filter((id) => id !== nid && !existsSync(join(runDir, "rounds", id, "deferred.json"))
      && !existsSync(join(runDir, "rounds", id, "no-change.json")));
    const missing = tested.filter((id) => !nightJudged.has(`${runDir}#${gen}#${id}`));
    if (!missing.length) return undefined;
    // era2-l11-gate-review2 (item 2a): "carried once". A candidate whose dev arm fell short again after a void carried it
    // (its own round ending with too few rows, e.g. a harness that crashes the round) is not carried a second time: else
    // it voids every generation it is tested in, and voids move neither the plateau nor the end rule
    const noCarry = new Map<string, string>();
    for (const id of missing.filter((x) => !nightNotJudged.has(`${runDir}#${gen}#${x}`))) {
      try {
        const r = String((JSON.parse(readFileSync(join(runDir, "gens", `gen-${gen}`, "cands", id, "candidate.json"), "utf8")) as
          { rationale?: unknown }).rationale ?? "");
        if (r.startsWith("Carried by the operator (D92): ")) noCarry.set(id, "no verdict again after a void carried it: carried once (D113 rule 8), not again");
      } catch {
        // no candidate record: carried as before
      }
    }
    return { drift: false, noCarry, cause: `no verdict on ${missing.map((id) => `${id} (${nightNotJudged.get(`${runDir}#${gen}#${id}`) ??
      "not judged by the core: fewer than 90 % of its expected dev cells valid"})`).join("; ")} (D113 for n nights: a generation ` +
      "that judged its tested candidate on too little is void, never champion retained)" };
  };
  /** era2-l11-gate-fix (review items 8b/8c; exam candidates_tested): the queue order of generation `generation`'s
   * candidates (the null excluded). The deferred ideas form ONE persisted queue, first in, first out: a carried candidate
   * keeps the place its idea took when it entered the queue (gens/gen-K/carries.json, written when requiredDrafts
   * carries it: its origin round, generation and choice order); an operator's other required draft (D78) comes after the
   * carries; then the drafter's own drafts of this generation: the one it marked first_choice first, the others in the
   * order it listed them (drafted.json). Label text never ranks (a `carried-` label means nothing here). */
  const queueOrigins = (runDir: string, candidates: CandidateRef[], generation: number): Map<string, QueueOrigin> & { own: string[] } => {
    const gdir = join(runDir, "gens", `gen-${generation}`);
    const readJ = <T,>(p: string, d: T): T => {
      try {
        return JSON.parse(readFileSync(p, "utf8")) as T;
      } catch {
        return d;
      }
    };
    const carried = readJ<{ carried?: Record<string, QueueOrigin> }>(join(gdir, "carries.json"), {}).carried ?? {};
    const req = new Set((readJ<{ candidates?: { id?: string; kept?: boolean }[] }>(join(gdir, "required.json"), {}).candidates ?? [])
      .filter((c) => c.kept && c.id).map((c) => c.id as string));
    const order = readJ<{ ids?: string[] }>(join(gdir, "drafted.json"), {}).ids ?? candidates.map((c) => c.id);
    const own = order.filter((id) => !req.has(id) && !(id in carried));
    const marked = own.filter((id) => {
      const c = candidates.find((x) => x.id === id);
      return c ? firstChoiceOf(readJ<{ first_choice?: unknown }>(join(c.dir, "candidate.json"), {})) : false;
    });
    const first = marked.length === 1 ? marked[0] : null;
    if (marked.length > 1) console.error(`D122: generation ${generation}: ${marked.length} drafts say first_choice; the listing order decides`);
    const out = Object.assign(new Map<string, QueueOrigin>(), { own });
    candidates.forEach((c, i) => {
      if (c.id in carried) out.set(c.id, carried[c.id]);
      else if (req.has(c.id)) out.set(c.id, { round: c.id, gen: generation, choice: -1 });
      else {
        const j = own.indexOf(c.id);
        out.set(c.id, { round: c.id, gen: generation, choice: c.id === first ? 0 : j >= 0 ? 1 + j : 1000 + i });
      }
    });
    return out;
  };
  /** D122 (exam candidates_tested k): the ids screen does NOT start this generation (deferred, each with its
   * rounds/<id>/deferred.json written once, carrying its queue origin). Tested: the null (never counted), then the first
   * k others in queue order (queueOrigins). The queue itself is persisted in the run dir (candidate-queue.json, and
   * gens/gen-K/queue.json as the generation's record). Empty without the key. */
  const testedSplit = (runDir: string, candidates: CandidateRef[], generation: number): Set<string> => {
    const k = candidatesTested;
    if (k === null) return new Set();
    const nid = nullIdOf(runDir, generation);
    const origins = queueOrigins(runDir, candidates, generation);
    const idx = new Map(candidates.map((c, i) => [c.id, i] as const));
    const ordered = candidates.filter((c) => c.id !== nid)
      .sort((a, b) => queueOrder(origins.get(a.id), origins.get(b.id)) || (idx.get(a.id) ?? 0) - (idx.get(b.id) ?? 0));
    // Hegemon's ruling (Nov 24 ~22:30Z, replaces "oldest queued first"): the drafter names ONE first_choice among its new
    // drafts and the queued ideas; that one is tested (resolveFirstChoice: the fallbacks), the rest keep the queue order
    const metaOf = (c: CandidateRef): { first_choice?: unknown } => {
      try {
        return JSON.parse(readFileSync(join(c.dir, "candidate.json"), "utf8")) as { first_choice?: unknown };
      } catch {
        return {};
      }
    };
    const ownIds = new Set(origins.own);
    const own = origins.own.map((id) => candidates.find((c) => c.id === id)).filter((c): c is CandidateRef => Boolean(c) && c?.id !== nid)
      .map((c) => ({ id: c.id, label: c.label, first_choice: metaOf(c).first_choice }));
    const queued = ordered.filter((c) => !ownIds.has(c.id)).map((c) => ({ id: c.id, label: c.label }));
    // Hegemon (Nov 24 23:11Z): in a void rerun (D113 rule 8: the void generation is run again whole) the candidate the void
    // carried is tested first; the first_choice ruling applies only to generations in which the drafter drafts
    const vr = voidRerunOf(runDir, generation);
    const vpick = vr ? ordered.find((c) => vr.rounds.has(origins.get(c.id)?.round ?? "")) : undefined;
    // D134 item 5 (exam required_candidate): in its generation the frozen change is the one tested; the drafter's first_choice
    // only orders the queue its drafts wait in. Without it (the core dropped it) nothing is tested in its place: refused
    const reqGen = reqCand !== null && generation === reqCand.key.gen;
    const rid = reqGen ? requiredIdAt(runDir, generation) : null;
    if (reqGen && (!rid || !ordered.some((c) => c.id === rid))) {
      throw new Error(`${REQCAND_ERR}: generation ${generation} has no frozen required candidate the core kept ` +
        `(gens/gen-${generation}/required.json, label ${REQCAND_LABEL}): nothing is tested in its place`);
    }
    const pick: FirstChoice | null = rid ? { id: rid, from: "required", named: null,
      fallback: `the frozen required candidate takes generation ${generation}'s tested slot (D134); the drafter's drafts wait in the queue` }
      : vr && vpick ? { id: vpick.id, from: "queued", named: null,
        fallback: `void rerun (D113 rule 8): generation ${vr.gen} was void; the candidate it tested is run again first` }
        : resolveFirstChoice(own, queued);
    const others = pick ? [...ordered.filter((c) => c.id === pick.id), ...ordered.filter((c) => c.id !== pick.id)] : ordered;
    const choice = pick ? { id: pick.id, label: candidates.find((c) => c.id === pick.id)?.label ?? "", from: pick.from,
      age_generations: pick.from === "new" ? 0 : Math.max(0, generation - (origins.get(pick.id)?.gen ?? generation)),
      ...(vr && vpick ? { void_generation: vr.gen } : {}),
      ...(origins.get(pick.id) ? { origin: origins.get(pick.id) } : {}), named: pick.named ?? null, fallback: pick.fallback } : null;
    const out = new Set<string>();
    others.slice(k).forEach((c) => {
      out.add(c.id);
      const f = join(runDir, "rounds", c.id, "deferred.json");
      if (existsSync(f)) return;
      mkdirSync(dirname(f), { recursive: true });
      const origin = origins.get(c.id) ?? { round: c.id, gen: generation, choice: 1000 };
      writeFileSync(f, `${JSON.stringify({ gen: generation, rank: origin.choice, origin, rule: "D122 item 2 (one candidate per generation)",
        carry: { gen: generation + 1, why: `deferred untested in generation ${generation}: one candidate per generation (D122)` },
        ts: new Date().toISOString() }, null, 1)}\n`);
    });
    writeQueue(runDir, generation, others.slice(0, k).map((c) => c.id), [...out], choice);
    if (out.size || choice?.fallback) {
      console.error(`D122: generation ${generation} tests ${others.slice(0, k).map((c) => c.id).join(", ") || "none"}` +
        `${choice ? ` (${choice.from}${choice.from === "queued" ? `, ${choice.age_generations} generation(s) in the queue` : ""}; ` +
          `${choice.fallback ?? "the drafter's first_choice"})` : ""}${nid ? ` (and the null ${nid})` : ""}; deferred to generation ` +
        `${generation + 1}: ${[...out].join(", ") || "none"}`);
    }
    return out;
  };
  /** The persisted queue (first in, first out) after generation `generation`'s split: every deferred idea not yet carried,
   * in queue order, in <runDir>/candidate-queue.json, and the generation's record gens/gen-K/queue.json (tested, deferred
   * now, the queue, and the ideas that had no carry slot in this generation: never dropped, said in the record and the
   * next dossier). */
  const writeQueue = (runDir: string, generation: number, tested: string[], deferredNow: string[], choice: unknown = null): void => {
    try {
      const rounds = join(runDir, "rounds");
      const queue = (existsSync(rounds) ? deferredRulings(rounds) : []).filter((r) => !carriedBefore(runDir, r.round, generation + 1))
        .map((r) => ({ round: r.round, origin: r.deferred?.origin ?? null, carry_gen: r.carryGen }));
      let waiting: unknown[] = [];
      try {
        waiting = (JSON.parse(readFileSync(join(runDir, "gens", `gen-${generation}`, "carries.json"), "utf8")) as { waiting?: unknown[] }).waiting ?? [];
      } catch {
        // no carries this generation
      }
      const rec = { gen: generation, rule: "D122 item 2 (era2-l11-gate-fix: one persisted queue, first in, first out; never dropped)",
        tested, choice, deferred_now: deferredNow, queue, waiting_no_slot_this_gen: waiting, at: new Date().toISOString() };
      writeFileSync(join(runDir, "candidate-queue.json"), `${JSON.stringify(rec, null, 1)}\n`);
      mkdirSync(join(runDir, "gens", `gen-${generation}`), { recursive: true });
      writeFileSync(join(runDir, "gens", `gen-${generation}`, "queue.json"), `${JSON.stringify(rec, null, 1)}\n`);
    } catch (e) {
      console.error(`D122 queue record gen ${generation}: ${e instanceof Error ? e.message : String(e)} (reporting only)`);
    }
  };
  const janeNightGate = (cand: RunScore[], inc: RunScore[], context: GateContext, g: NightGate): string[] => {
    const m = /^g(\d+)-(.+)-dev$/.exec((cand[0]?.runId ?? "").split(":")[0]);
    if (!m) {
      throw new Error(`D122/D113 rule 4: the night gate cannot tell the generation and candidate of the rows (run id ` +
        `${JSON.stringify(cand[0]?.runId ?? null)}): it does not judge without the pooled baseline`);
    }
    const gen = Number(m[1]);
    const id = m[2];
    if (gen < (repeatGateFrom as number)) return janeGate(cand, inc, context, { regression, ftL2On, topLines });
    const runDir = lastRunDir;
    if (!runDir) throw new Error(`D122/D113 rule 4: the night gate of generation ${gen} has no run directory: it does not judge`);
    const nullId = nullIdOf(runDir, gen);
    if (nullFrom !== null && gen >= nullFrom && !nullId) {
      throw new Error(`D122/D113 rule 4: generation ${gen} has no null candidate the core kept (gens/gen-${gen}/required.json): ` +
        "the gate does not judge without the pooled baseline's null nights");
    }
    const lean = (examFile as { lean_nights?: { on_nights?: unknown } }).lean_nights?.on_nights;
    const d = nightGateDecision({ runDir, gen, id, nullId, cand, inc, exam, rule, g, onNights: Array.isArray(lean) ? lean.length : null,
      secondary: (c, b) => janeGate(c, b, context, { regression, ftL2On, topLines }), ...(invalidGate ? { invalidGate } : {}) });
    const inv = d.record.invalid_tasks as InvalidTasks | undefined;
    const invKey = `${runDir}#${gen}#${id}#${JSON.stringify(inv?.dropped.map((x) => x.task) ?? [])}#${JSON.stringify(inv?.timed_out ?? {})}`;
    if (inv && (inv.dropped.length || inv.uncounted.length || Object.keys(inv.timed_out ?? {}).length) && !invalidLogged.has(invKey)) {
      invalidLogged.add(invKey);   // once per candidate, generation, drop set and process (the gate can be asked again)
      try {   // the generation report's lines (reporting; the record in gens/gen-K/night-gate.json holds every count)
        const ts = new Date().toISOString();
        appendFileSync(join(runDir, "lineage.log"), invalidTaskLines(inv, gen, id).map((l) => `${ts} ${l}\n`).join(""));
      } catch (e) {
        console.error(`invalid-task gate lines gen ${gen}: ${e instanceof Error ? e.message : String(e)} (reporting only)`);
      }
    }
    if (d.void) nightVoids.set(`${runDir}#${gen}`, d.void);
    if (d.notJudged) nightNotJudged.set(`${runDir}#${gen}#${id}`, d.notJudged);   // the hook voids the generation
    else if (!d.void && id !== nullId) nightJudged.add(`${runDir}#${gen}#${id}`);
    nightRecord(runDir, gen, id, d.record);
    return d.reasons.map((r) => (r.startsWith("generation ") || r.startsWith("null candidate") ? r : `vs the pooled baseline (D122): ${r}`));
  };

  // L13 (scoring.md section 9; exam dynamics only): the guard per top-line in the final (adoption), on the core's own
  // guard arms (evals/final-champ-guard.json vs the seed's evals/g0-guard.json; tagged by round.py). The core's pooled
  // guard stays as it is; at selection the core asks no pack hook after the guard arm, so the per-top-line guard is
  // judged here, in the final's dev gate. A missing arm fails closed.
  const finalGuardReasons = (context: GateContext): string[] => {
    if (!topLines || context.phase !== "final" || context.split !== "dev") return [];
    const rd = lastRunDir;
    const read = (tag: string): RunScore[] | null => {
      try {
        return rd ? (JSON.parse(readFileSync(join(rd, "evals", `${tag}.json`), "utf8")) as RunScore[]).filter((r) => r.valid) : null;
      } catch {
        return null;
      }
    };
    const c = read("final-champ-guard"), b = read("g0-guard");
    if (!c || !b) return [`top-line guard: the final's guard arms are not readable (${rd ?? "no run dir"}): not judged`];
    return topLineGuard(c, b, topLines.tols).reasons;
  };
  const partVoidReasons = (cand: RunScore[], inc: RunScore[], context: GateContext): string[] => {
    if (!topLines?.planned || context.split !== "dev") return [];
    const pv = partVoid(topLines.planned, cand, inc);
    if (!pv) return [];
    const gen = /^g(\d+)-/.exec(cand[0]?.runId ?? "")?.[1];
    if (context.phase === "selection" && lastRunDir && gen !== undefined) partVoids.set(`${lastRunDir}#${Number(gen)}`, pv);
    return [pv];
  };

  const pack: Pack = {
    name: "jane",
    dir: PACK_DIR,
    domains: [
      STUDENT("harness", harnessFiles(examFile), "harness"),
      STUDENT("realtime-skill", ["skills/realtime/SKILL.md"], "realtime-skill"),
      STUDENT("crystallizer-skill", ["skills/crystallizer/SKILL.md"], "crystallizer-skill"),
      STUDENT("harness-config", ["settings.json"], "harness-config"),
      STUDENT("crystallizer-recipe", ["skills/crystallizer/recipe.json"], "crystallizer-recipe"),
      // D59: the hand skill's config, as its own student domain, only in a lineage whose exam has `vla`
      ...(vlaOn(examFile) ? [STUDENT("vla-skill", [VLA_CONFIG], "vla-skill")] : []),
      // D61: the look skill's config, as its own student domain, only in a lineage whose exam has `vlm`
      ...(vlmOn(examFile) ? [STUDENT("vlm-skill", [VLM_CONFIG], "vlm-skill")] : []),
      INSTRUMENT("scenarios", join(REPO, "stage"), ["scenarios/prop-*.toml"], { additiveOnly: true }),
      INSTRUMENT("variants", join(REPO, "stage"), ["variants/reg.toml", "variants/hard.toml", "variants/prop-*.toml"]),
      INSTRUMENT("veil", join(REPO, "veil"), ["vocabulary.txt"]),
      INSTRUMENT("scoring", PACK_DIR, ["scoring.json"], { proposeOnly: "scoring is propose-only for Jane (the covenant's most reward-hack-prone surface)" }),
      // the exam file this lineage runs (JH_EXAM; lineage 1 = pack/exam.json), so its seeds/scheme are in the digest
      INSTRUMENT("exam-calibration", dirname(EXAM_PATH), [basename(EXAM_PATH)]),
      INSTRUMENT("promotion-policy", PACK_DIR, ["promotion.json"]),
      INSTRUMENT("pipeline", REPO, ["pipeline/prop-*.md"], { proposeOnly: "pipeline changes land as pull requests with green CI" }),
    ],
    exam,
    promotion,
    objective: objectiveFor(examFile),
    frozen,
    frozenRoots: plan?.cuts ? { ...(frozenRootsFor(examFile, labDir) ?? {}), plan: plan.run } : frozenRootsFor(examFile, labDir),

    async evaluate(req: EvaluateRequest): Promise<RunScore[]> {
      const { candidate, split, tag, runDir } = req;
      await mkdir(join(runDir, "rounds", candidate.id), { recursive: true });
      // Every dev arm of a drafted candidate (and gen 0) is its round's dev; re-scores and final arms re-run.
      const isRoundDev = split === "dev" && (tag === "g0-dev" || tag === `${tag.split("-")[0]}-${candidate.id}-dev`);
      await digest();
      const gen = genOfTag(tag) ?? (existsSync(join(runDir, "state.json")) ? (JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { gen: number }).gen : 0);
      // era2-l11-gate-fix (review item 8a; exam candidates_tested only): a deferred candidate, and every candidate of a
      // generation whose screen failed, is never tested (the core would otherwise "evaluate every candidate"): no rows,
      // so the core judges nothing and voidGeneration voids the generation
      if (candidatesTested !== null && isRoundDev && gen >= 1) {
        const why = existsSync(screenFailedPath(runDir, gen)) ? "the screen of its generation failed (nothing is tested)"
          : existsSync(join(runDir, "rounds", candidate.id, "deferred.json")) ? "deferred untested (D122)" : null;
        if (why) {
          await event(runDir, { event: "candidate-not-tested", gen, candidate: candidate.id, tag, reason: why });
          return [];
        }
      }
      await timingEvent(runDir, null);   // process-started (JH_TIMING_EVENTS=1 only), once per core process
      if (gen === 0) await lineageStarted(runDir, candidate);
      // D63 (JH_GUARD_WITH_DEV=1, scripts/lineage.sh sets it for lineage 4+): gen 0's guard request, exactly the one the
      // core makes after this dev arm (the exam's guard split and reps), so the seed's round runs the guard arms next to
      // its dev arms; the core's guard call then reads them from the arm cache. Unset (lineages 1-3): nothing.
      if (tag === "g0-dev" && process.env.JH_GUARD_WITH_DEV === "1") {
        await writeFile(join(runDir, "rounds", candidate.id, "g0-guard.scenarios.json"), JSON.stringify({ scenarios: exam.guard, reps: exam.reps }));
      }
      if (isRoundDev) await ensureRound(candidate, runDir, gen);
      const scenFile = join(runDir, "rounds", candidate.id, `${tag}.scenarios.json`);
      await writeFile(scenFile, JSON.stringify({ scenarios: req.scenarios, reps: req.reps }));
      const out = await runPy(
        ["eval", ...candArgs(candidate, runDir), "--split", split, "--tag", tag, "--scenarios", scenFile, ...(fake ? ["--fake"] : [])],
        join(runDir, "rounds", candidate.id, `${tag}.log`),
        gen,
      );
      const runs = JSON.parse(out.trim().split("\n").pop() ?? "[]") as RunScore[];
      // D105 (reporting only): a candidate's dev arm landed: its generation's report follows the core's verdict
      if (isRoundDev && gen >= 1) watchVerdict(runDir, gen);
      // D105 item 2 (exam champion_repeat.gate): the gate reads the same-generation champion: wait for it
      lastRunDir = runDir;
      // D113 rules 2-3: settled (bounded wait, one rerun of missing cells, else void) before the core gates this arm
      if (isRoundDev && repeatGate && repeatGateFrom !== null && gen >= repeatGateFrom) await settleGen(runDir, gen);
      return runs;
    },

    async screen(candidates: CandidateRef[], champion: CandidateRef, generation: number): Promise<string[]> {
      // Not a filter: the parallel start of every candidate's Jane round (day -> night -> dev), so K rounds share
      // the fleet at once. Advisory by contract; on failure the core evaluates every candidate anyway.
      const runDir = dirname(dirname(dirname(dirname(candidates[0]?.dir ?? champion.dir))));
      try {
      await digest();
      await timingEvent(runDir, { event: "draft-finished", gen: generation, k: candidates.length });
      await event(runDir, { event: "generation-started", gen: generation, champion: champion.id, k: candidates.length, candidates: candidates.map((c) => c.id) });
      if (repeatGate) lastRunDir = runDir;   // D113 rule 4: the gate knows the run even when every dev arm is cached
      // D122 (exam candidates_tested): only the null and the first `tested` others start a round; the rest are deferred
      // untested to the next generation (rounds/<id>/deferred.json, carried by D92's mechanism)
      const deferred = testedSplit(runDir, candidates, generation);
      const startNow = candidates.filter((c) => !deferred.has(c.id));
      championRepeat(runDir, champion, generation, startNow.map((c) => c.id));   // D105 item 1: off without the switch
      championRepeatGuard(runDir, champion, generation);   // D109 rule 6: its guard (exam lane_boot or champion_repeat.guard)
      watchVerdict(runDir, generation);   // D105: the generation's per-night report, once its verdict is written
      const results = await Promise.allSettled(startNow.map((c) => ensureRound(c, runDir, generation)));
      results.forEach((r, i) => {
        if (r.status === "rejected") void event(runDir, { event: "candidate-rejected", gen: generation, candidate: startNow[i].id, reason: String(r.reason).slice(0, 300) });
      });
      // D113 rules 2-3: every round (and so every dev arm) has ended: settle the repeat before the core gates anyone (a
      // restarted process with every dev arm cached settles here too; normally the repeat is done and this returns at once)
      if (repeatGate && repeatGateFrom !== null && generation >= repeatGateFrom) await settleGen(runDir, generation);
      // D28: a round whose nights all kept the champion's library, with every scored file equal to the champion's,
      // wrote rounds/<id>/no-change.json and ran no dev: screen it out (the core records it, never as a score)
      return dropNoChange(runDir, startNow.map((c) => c.id));
      } catch (e) {
        // era2-l11-gate-fix (review item 8a; exam candidates_tested only): a failed screen tests nothing (evaluate
        // returns no rows) and voids the generation (voidGeneration); without the key: rethrown exactly as before
        if (candidatesTested !== null && generation >= 1) {
          const cause = `the pack's screen failed: ${e instanceof Error ? e.message : String(e)}`.slice(0, 400);
          mkdirSync(dirname(screenFailedPath(runDir, generation)), { recursive: true });
          writeFileSync(screenFailedPath(runDir, generation), `${JSON.stringify({ gen: generation, cause, at: new Date().toISOString(),
            rule: "era2-l11-gate-fix (D122 item 2, D113): nothing tested, the generation is void" }, null, 1)}\n`);
          try {
            await event(runDir, { event: "screen-failed", gen: generation, cause });
          } catch {
            // reporting only
          }
        }
        throw e;
      }
    },

    dossier: async (context: DossierContext) => {
      if (context.runDir && timingOn()) {
        await digest();
        await timingEvent(context.runDir, { event: "draft-started", gen: context.generation });
      }
      // D78 + D92: the same required drafts requiredDrafts puts in next (the start library, then carries)
      const plan = context.domain?.name === "harness"
        ? requiredPlan(context.generation, context.champion.files, context.runDir, false, context.champion.id) : null;
      // L13 (exam dynamics): the old sections read the static half in the old part names; the top-lines follow
      const dctx = topLines ? { ...context, championRuns: staticView(context.championRuns) } : context;
      const base = await dossier(dctx, regression, plan && context.runDir ? carriedRounds(context.runDir, context.generation,
        [...plan.carry.drafts.map((d) => d.round), ...(plan.carry.merges ?? []).map((m) => m.round)]) : undefined);
      const more = ""
        // D99 (exam `era: 2` only): per-family aggregates of the champion's dev runs
        + era2Dossier(dctx.championRuns, examFile as Era2Exam).map((l) => `\n${l}`).join("")
        // L13 (Amendment 8, exam dynamics only): OVERALL / STATIC / DYNAMICS by category and task type
        + (topLines ? topLineReport(context.championRuns, examFile, (s) => staticNodeOf(s, examFile as Era2Exam)).map((l) => `\n${l}`).join("") : "")
        // D105 (reporting only): the last generation per night, its repeat noise, shared bases, the same-generation champion
        + (context.runDir && context.generation >= 2 && context.domain?.name === "harness"
          ? pairingDossier(await pairingUpdate(context.runDir, context.generation - 1)).map((l) => `\n${l}`).join("") : "");
      // D133: the champion's last night (its summary and Jane's night report: Jane's own words, from the train pool) is
      // checked like an earlier candidate's words: a block that hits is left out, it never stops the pack
      const cut = base.indexOf(NIGHT_HEAD);
      const head: [FtPiece, string][] = cut < 0 ? [["lab", base]] : [["lab", base.slice(0, cut)], ["cands", base.slice(cut)]];
      // D133: every piece is checked for a first-time task's situation before the drafter sees it (ftLeakGuard)
      ftRunDir = context.runDir ?? ftRunDir;
      ftGen = context.generation;
      // the core's own sections (the champion's files, the candidate memory with each rationale's first 600 characters)
      // cannot be filtered here: a hit in them stops the pack
      const guard = { on: ftLeak && ftLeakReady(context.runDir, { generation: context.generation }), exam: EXAM_PATH, runDir: context.runDir ?? null, extra: Object.fromEntries([
        ...Object.entries(context.champion.files ?? {}).map(([p, t]) => [`the champion's ${p}`, t]),
        ...(context.memory ?? []).map((m, i) => [`candidate memory entry ${i + 1}`,
          `${String((m as { label?: unknown }).label ?? "")}\n${String((m as { rationale?: unknown }).rationale ?? "").slice(0, 600)}`]),
      ]) };
      if (!noveltyOn() || context.domain?.name !== "harness") return ftLeakGuard([...head, ["lab", more]], guard);
      return ftLeakGuard([
        ...head, ["lab", more],
        ["cands", `\n${noveltyDossier(examFile, priorCandidates(), context.champion.files).join("\n")}`],
        ["cands", `${componentsSection(context.runDir, context.champion.files, harnessFiles(examFile), undefined, examFile.start_library,
          new Set((plan?.carry.drafts ?? []).map((d) => d.round)),
          (examFile as { ledger_base_in_champion?: unknown }).ledger_base_in_champion === true).map((l) => `\n${l}`).join("")}`],
        ["lab", `${diagnosisDossier(readDiagnosis()).map((l) => `\n${l}`).join("")}`],
        ["lab", `${libraryDossier(championLibrary(context.runDir, context.champion.id)).map((l) => `\n${l}`).join("")}`],
        ["lab", `${(context.runDir ? timeBudgetDossier(context.runDir, 120, vlmOn(examFile) && vlmRefreshOn(examFile)
          ? (examFile.night?.vlm_refresh?.max_min ?? 10) : undefined) : []).map((l) => `\n${l}`).join("")}`],
        ["cands", `${(ftFrozen(examFile) ? firstTimeDossier(ledgerOrNone(), examLineage() ?? 1) : []).map((l) => `\n${l}`).join("")}`],
        ["cands", `${(startLibraryOn(examFile) ? startLibraryDossier(examFile, context.champion.files,
          plan?.startLibrary.draft ?? null, draftCount(), plan?.taken ?? 1, plan?.descends ?? {}) : [])
          .map((l) => `\n${l}`).join("")}`],
        ["cands", `${(plan ? carryDossier(plan.carry, draftCount(), plan.taken) : []).map((l) => `\n${l}`).join("")}`],
        ["lab", `${(plan?.nullDraft ? nullDossier(draftCount()) : []).map((l) => `\n${l}`).join("")}`],
        // D134 item 5: the generation's tested slot is the frozen required candidate
        ["lab", `${(plan?.reqDraft ? requiredCandidateDossier(draftCount()) : []).map((l) => `\n${l}`).join("")}`],
        ["cands", `${(candidatesTestedOf(examFile as { candidates_tested?: unknown }) !== null
          ? testedDossier(candidatesTestedOf(examFile as { candidates_tested?: unknown }) as number, plan?.carry.waiting ?? [],
            // the D122 ruling: the queued ideas of this generation, oldest first, with their own words (no ids)
            (plan?.carry.drafts ?? []).map((d) => ({ d, o: d.origin ?? { round: d.round, gen: d.gen, choice: -1 } }))
              .sort((a, b) => queueOrder(a.o, b.o)).map(({ d, o }) => ({ label: d.label, gen: o.gen, rationale: queueSummary(d.rationale),
                ...(d.note ? { note: d.note } : {}) })),
            context.generation, Boolean(plan?.reqDraft)) : [])
          .map((l) => `\n${l}`).join("")}`],
        // Hegemon's ruling 2 (exam candidates_tested): the previous lineage's never-tested ideas, first drafting dossier only
        ["cands", `${(candidatesTestedOf(examFile as { candidates_tested?: unknown }) !== null && context.generation === 1
          ? priorIdeasDossier(priorLineageIdeas(context.runDir ?? null)) : []).map((l) => `\n${l}`).join("")}`],
      ], guard);
    },
    lint: (candidate: Files, champion?: Files, domain?: Domain, meta?: { label?: string; rationale?: string; fields?: Record<string, unknown> }) => {
      const harness = noveltyOn() && champion && (!domain || domain.name === "harness") && !fake;
      const other = [
        ...lintCandidate(candidate, { repeatFamily: repeatFamilyOn(examFile), gpuTrain: gpuTrainOn(examFile), vla: examFile.vla, vlm: examFile.vlm, vlmRefresh: examFile.night?.vlm_refresh, champion,
          startLibrary: examFile.start_library, rustNight: rustNightOn(examFile),
          ...(START_LIBRARY in candidate && startLibraryOn(examFile)
            ? { startLibraryDescends: seedDescendsFrom(examFile.start_library, seedLibraryDir()) } : {}) }),
        ...(harness && champion ? timePlanProblems(candidate, champion, NIGHT_FILES) : []),
        // D133: every candidate, required ones too (a carried candidate's own words are checked like a new draft's)
        ...(ftLeak && (!domain || domain.name === "harness") && ftLeakReady(ftRunDir, { generation: ftGen })
          ? ftLeakLint(candidate, champion, meta, { exam: EXAM_PATH, runDir: ftRunDir }) : []),
      ];
      // D78: exactly the candidate requiredDrafts put in (once): exempt from D51 / D62 / D75 / first-time steering. D92: so
      // is each carried one, an F candidate only when fTarget says so (the start library is one by D78)
      const pend = champion ? takeRequiredDraft({ ...champion, ...candidate }, champion) : null;
      const required = pend !== null;
      // D134 item 5: the frozen required candidate is never dropped quietly for a drafted one (the core would drop a refused
      // required draft and let the drafter fill the slot): any other check's refusal stops the generation
      if (pend?.kind === "required" && other.length) {
        throw new Error(`${REQCAND_ERR}: the frozen candidate is refused by the lint (${other.join("; ").slice(0, 600)}); ` +
          "it is never edited and nothing is put in its place: the generation stops");
      }
      return [...other,
        ...(harness && champion
          ? noveltyLint(candidate, champion, undefined, undefined, { perGen: Object.fromEntries(skillsOn(examFile).map((k) =>
            [k, Number(((examFile as unknown as Record<string, { per_gen?: number }>)[k])?.per_gen ?? 1)])),
            // D62: the component ledger (combinations / ablations are novel; one combination a generation)
            ledger: () => ledgerFor(), allowed: harnessFiles(examFile), count: draftCount(),
            ...(examFile.start_library ? { startKey: examFile.start_library } : {}),
            ...((examFile as { ledger_base_in_champion?: unknown }).ledger_base_in_champion === true ? { baseInChampion: true } : {}),
            // Hegemon's ruling 2 (exam candidates_tested): the previous lineage's never-tested ideas may be re-drafted
            ...(candidatesTestedOf(examFile as { candidates_tested?: unknown }) !== null
              ? { neverTested: priorIdeaIds(lastSeedRunDir()) } : {}),
            // a candidate refused by another check is not accepted: it never joins this draft's set (Nov 19: a slot refused
            // by the Veil was counted, so its own repair read as a near-duplicate of itself and as a third night candidate)
            commit: other.length === 0, firstTime: ftFrozen(examFile), ...(required ? { required: true } : {}),
            ...(pend?.kind === "carry" ? { requiredF: fTarget(candidate, champion) } : {}),
            // D62 addendum (Nov 20): the manifest's declared combination (core Pack.draftFields)
            ...(meta?.fields && meta.fields.combines !== undefined ? { declared: meta.fields.combines } : {}),
            // D92 addendum 2: the merge slot's declaration
            ...(meta?.fields && meta.fields.merges !== undefined ? { merges: meta.fields.merges } : {}) }) : []),
      ];
    },
    // D62 addendum (overseer, Nov 20; hegemon core 8d70284 Pack.draftFields): a harness candidate declares the earlier
    // candidates it stacks, so the lint recognises a combination by reference instead of by verbatim lines
    // D92 addendum 2: `merges` declares the merge slot's candidate (the carried id it merges onto the champion)
    draftFields: (domain: Domain): Record<string, string> => ({ ...(noveltyOn() && domain?.name === "harness" && !fake ? {
      combines: COMBINES_FIELD_DOC, merges: MERGES_FIELD_DOC } : {}),
      // era2-l11-gate-fix (exam candidates_tested only): the drafter's explicit first choice (ranks; a label never does)
      ...(candidatesTested !== null && domain?.name === "harness" && !fake ? { first_choice: FIRST_CHOICE_FIELD_DOC } : {}) }),
    // D78 (hegemon core Pack.requiredDrafts): the operator's own candidate in a generation, before the drafter's
    // D92 addendum: then the candidates a rig defect voided that the operator ruled to carry into this generation
    requiredDrafts: (rctx: { generation: number; domain: Domain; champion: Files; runDir: string }): DraftedCandidate[] => {
      if (rctx.domain?.name !== "harness") return [];
      ftRunDir = rctx.runDir ?? ftRunDir;   // D133: the lint of these drafts reads this run's train logs
      _resetRequired();   // a new generation
      const plan = requiredPlan(rctx.generation, rctx.champion, rctx.runDir, true);
      const out: DraftedCandidate[] = [];
      if (plan.nullDraft) {   // D122: first, so the core evaluates it before every candidate it is a baseline for
        pendRequired("null", plan.nullDraft.label, plan.nullDraft.files, rctx.champion);
        console.error(`D122: generation ${rctx.generation} carries the null candidate (${candidateId(rctx.generation, nullFiles(rctx.champion))}): ` +
          "the champion's files unchanged (settings.json + one line break, same content), its own day and nights");
        out.push(plan.nullDraft);
      }
      if (plan.reqDraft && reqCand) {   // D134 item 5: the frozen change, right after the null (the generation's tested slot)
        pendRequired("required", plan.reqDraft.label, plan.reqDraft.files, rctx.champion);
        console.error(`D134: generation ${rctx.generation} carries the frozen required candidate (${candidateId(rctx.generation,
          diffOf(plan.reqDraft.files, rctx.champion))}, combined sha256 ${reqCand.frozen.combined.slice(0, 12)}, ${reqCand.frozen.dir}): ` +
          `changes ${Object.keys(diffOf(plan.reqDraft.files, rctx.champion)).sort().join(", ")}; it is the tested candidate`);
        out.push(plan.reqDraft);
      }
      const { draft, why } = plan.startLibrary;
      if (draft) {
        pendRequired("start-library", draft.label, draft.files, rctx.champion);
        console.error(`D78: generation ${rctx.generation} carries the required candidate "${draft.label}"`);
        out.push(draft);
      } else if (startLibraryOn(examFile) && examFile.start_library?.required && rctx.generation >= examFile.start_library.required.gen) {
        console.error(`D78: no required start-library candidate in generation ${rctx.generation}: ${why}`);
      }
      if (candidatesTested !== null && rctx.runDir) {   // era2-l11-gate-fix: each carried id's queue origin (testedSplit reads it)
        const carried: Record<string, QueueOrigin> = {};
        for (const d of plan.carry.drafts) {
          const files = Object.fromEntries(Object.entries(d.files).filter(([p, t]) => rctx.champion[p] !== t));
          carried[candidateId(rctx.generation, files)] = d.origin ?? { round: d.round, gen: d.gen, choice: -1 };
        }
        try {
          mkdirSync(join(rctx.runDir, "gens", `gen-${rctx.generation}`), { recursive: true });
          writeFileSync(join(rctx.runDir, "gens", `gen-${rctx.generation}`, "carries.json"), `${JSON.stringify({ gen: rctx.generation,
            carried, waiting: plan.carry.waiting ?? [] }, null, 1)}\n`);
        } catch (e) {
          console.error(`D122 carries record gen ${rctx.generation}: ${e instanceof Error ? e.message : String(e)}`);
        }
      }
      for (const { round, gen: _g, merged, operator, deferred: dfr, origin: _o, ...d } of plan.carry.drafts) {
        pendRequired("carry", d.label, d.files, rctx.champion);
        console.error(operator
          ? `D104: generation ${rctx.generation} carries "${d.label}" (operator carry of ${round}: ${operator.why}` +
            `${merged ? `; 3-way merged onto the champion: ${merged.join(", ")}` : ""}; changes ` +
            `${Object.keys(d.files).filter((p) => d.files[p] !== rctx.champion[p]).sort().join(", ")})`
          : `${dfr ? "D122" : "D92"}: generation ${rctx.generation} carries "${d.label}" (round ${round}, ` +
            `${dfr ? `deferred untested in generation ${_g}` : "voided for a rig defect"}` +
            `${merged ? `; 3-way merged onto the champion: ${merged.join(", ")}` : ""})`);
        out.push(d);
      }
      // D92 addendum 2: no draft for a conflicting carry; the drafter's first slot is its merge (the lint holds the rest)
      for (const m of plan.carry.merges ?? []) {
        pendMerge(m, rctx.champion, draftCount() - out.length, { generation: rctx.generation, runDir: rctx.runDir });
        console.error(`D92: generation ${rctx.generation} asks the drafter to merge "${m.label}" (round ${m.round}) onto ` +
          `${m.championId}: ${m.hunks} conflicting hunk(s) in ${m.conflicts.join(", ")}; a merge slot ` +
          `(waived after ${mergeMissesMax(draftCount() - out.length)} refused attempts)`);
      }
      return out;
    },
    // D113 rule 4: under the gate key every dev selection call of a generation >= from_gen goes through janeRepeatGate, with
    // or without a run directory in this process (none: it throws), never skipped
    // D122 items 3-4 (exam night_gate): the dev selection gate is one comparison against the pooled baseline instead
    // L13 P-14 (exam dynamics only): a part that lost > 10 % of its planned dev scenarios voids the generation (recorded
    // for voidGeneration; without that hook, or in the final, the reason fails closed)
    gate: (cand: RunScore[], inc: RunScore[], context: GateContext) => [
      ...partVoidReasons(cand, inc, context),
      ...finalGuardReasons(context),
      ...(nightGate && context.phase === "selection" && context.split === "dev"
        ? janeNightGate(cand, inc, context, nightGate)
        : [...janeGate(cand, inc, context, { regression, ftL2On, topLines }),
          ...(repeatGate && repeatGateFrom !== null && context.phase === "selection" && context.split === "dev"
            ? janeRepeatGate(cand, lastRunDir, repeatGateFrom, rule, exam) : [])])],
    scriptedDraft,
    // D113 rule 3 (gate key only; hegemon core Pack.voidGeneration): a void generation is no verdict
    ...(repeatGate && repeatGateFrom !== null ? {
      voidGeneration: async (c: { generation: number; runDir: string; candidates: string[] }): Promise<string | null> => {
        if (c.generation < (repeatGateFrom as number)) return null;
        lastRunDir = c.runDir;
        // era2-l11-gate-fix (review item 8a; exam candidates_tested): a generation whose screen failed tested nothing
        if (candidatesTested !== null && existsSync(screenFailedPath(c.runDir, c.generation))) {
          let cause = "the pack's screen failed";
          try {
            cause = String((JSON.parse(readFileSync(screenFailedPath(c.runDir, c.generation), "utf8")) as { cause?: string }).cause ?? cause);
          } catch {
            // the marker's presence is what counts
          }
          const now = Date.now();
          if (!readVoid(c.runDir, c.generation)) {
            await recordVoid(c.runDir, c.generation, c.candidates, { kind: "void", rows: repeatRows(c.runDir, c.generation, exam), cause,
              lastArmAt: now, deadline: now, rerunCells: 0 }, { rule: "D122/D113 (nothing tested: the screen failed)" });
          }
          materializeVoidCarries(c.runDir);
          return `D122/D113: ${cause}: nothing was tested`;
        }
        const s = await settleGen(c.runDir, c.generation);
        if (s.kind !== "void") {
          // D122/D113 for n nights (exam night_gate): a baseline the gate found void (null short, pool short, too few
          // nights, a drift trip with drift_void) is recorded as the repeat's void is; so is a generation in which a
          // tested candidate got no verdict (too few nights, an arm below the 90 % bar: era2-l11-gate-fix, item 7a)
          const pv = partVoids.get(`${c.runDir}#${c.generation}`);
          const nv = pv ? { cause: pv, drift: false }
            : nightGate ? (nightVoids.get(`${c.runDir}#${c.generation}`) ?? unjudgedVoid(c.runDir, c.generation, c.candidates))
            : undefined;
          if (!nv) return null;
          const now = Date.now();
          await recordVoid(c.runDir, c.generation, c.candidates, { kind: "void", rows: s.rows, cause: nv.cause,
            lastArmAt: lastArmAt(c.runDir, c.candidates) ?? now, deadline: now, rerunCells: 0 },
          { rule: "D122/D113 (pooled baseline)", drift: nv.drift,
            ...("noCarry" in nv && nv.noCarry instanceof Map ? { noCarry: nv.noCarry as Map<string, string> } : {}) });
          materializeVoidCarries(c.runDir);
          return `D122/D113: ${nv.cause}`;
        }
        materializeVoidCarries(c.runDir);
        return `D113 rule 3: ${s.cause}`;
      } } : {}),
  };
  if (repeatGate && repeatGateFrom !== null) {
    console.error(`D113: the selection gate reads the same-generation champion closed from generation ${repeatGateFrom} (rules 2-4); ` +
      (coreVoidHook() ? "this hegemon core records a void generation (Pack.voidGeneration)"
        : "this hegemon core has NO Pack.voidGeneration: a void generation would be recorded as champion retained and move the streak (D113 rule 3 needs hegemon PR #18, Pack.voidGeneration)"));
  }
  return pack;
}

export const _internal = { scriptedDraft, dossier, sha: (s: string) => createHash("sha256").update(s).digest("hex").slice(0, 8) };
