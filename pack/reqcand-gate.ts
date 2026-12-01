// node pack/reqcand-gate.ts --exam EXAM --run RUN [--cache DIR] [--min-train-sets N] [--root JH_ROOT]
//
// Pre-write gate for the frozen required candidate (D134 item 5 + D133, jh-l12-redtests): runs scripts/dossier_check.py
// on the frozen candidate exactly as pack.ts requiredFrozen -> requiredCandidateDraft does at generation `gen` (the texts
// frozen:<file> for every SHA256SUMS file in order, the label and the fixed rationale; --stdin-json --run RUN --cache
// RUN/dossier-check), with --min-train-sets N (default 1): the allow-set must hold at least N train sets, never an
// empty one. The frozen dir is only READ (its sha256s are verified, as at load).
// Prints COUNTS only (allow-set stats, the hit count by kind): never a task id, a term or an excerpt.
// Exit: 0 clean, 3 a hit (the candidate would be withdrawn), 1 an error (a missing allow-set source, fewer than N train
// sets, a frozen file changed, no required_candidate key).
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { parseInsert, readFrozenCandidate, REQCAND_LABEL, requiredCandidateOf, requiredCandidateRationale } from "./reqcand.ts";

const REPO = join(dirname(new URL(import.meta.url).pathname), "..");
const harnessPath = (p: string): string => p.replace(/^jane\//, "");

function arg(name: string, dflt?: string): string | undefined {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : dflt;
}

function main(): number {
  const exam = arg("--exam");
  const run = arg("--run");
  if (!exam || !run) {
    console.error("usage: node pack/reqcand-gate.ts --exam EXAM --run RUN [--cache DIR] [--min-train-sets N] [--root JH_ROOT]");
    return 1;
  }
  const cache = arg("--cache", join(run, "dossier-check"))!;
  const min = arg("--min-train-sets", "1")!;
  const root = arg("--root", process.env.JH_ROOT ?? "/data/jane-hegemon")!;
  const key = requiredCandidateOf(JSON.parse(readFileSync(exam, "utf8")) as { required_candidate?: unknown });
  if (!key) {
    console.error(`reqcand-gate: ${exam} has no required_candidate key`);
    return 1;
  }
  const frozen = readFrozenCandidate(key, root);   // verifies every file's sha256 and the combined sha
  // the files the insert changes, in its order (= Object.keys(applyInsert(champion, frozen)) for any champion it applies to)
  const ops = parseInsert(frozen.texts[frozen.insert], frozen.order.filter((n) => n !== frozen.insert));
  const changed = [...new Set(ops.map((o) => harnessPath(o.file)))];
  const texts: Record<string, string> = Object.fromEntries(frozen.order.map((n) => [`frozen:${n}`, frozen.texts[n]]));
  texts.label = REQCAND_LABEL;
  texts.rationale = requiredCandidateRationale(key, changed);
  const r = spawnSync(process.env.JH_PYTHON ?? "python3",
    [join(REPO, "scripts", "dossier_check.py"), "--exam", exam, "--stdin-json", "--run", run, "--cache", cache, "--min-train-sets", min],
    { cwd: REPO, encoding: "utf8", timeout: 600_000, input: JSON.stringify({ texts }), maxBuffer: 256 * 1024 * 1024,
      env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1", GIT_TERMINAL_PROMPT: "0" } });
  for (const l of String(r.stderr ?? "").split("\n")) if (l.trim()) console.error(l.replace(/T\d{3,4}/g, "<t>"));
  if (r.status !== 0 && r.status !== 3) {
    console.error(`reqcand-gate: the dossier check could not run (exit ${r.status ?? r.signal}): the gate FAILS`);
    return 1;
  }
  const out = JSON.parse(r.stdout) as { hits: { kind: string }[]; stats: Record<string, unknown>; checked: number };
  const byKind: Record<string, number> = {};
  for (const h of out.hits) byKind[h.kind] = (byKind[h.kind] ?? 0) + 1;
  console.log(JSON.stringify({ frozen_sha256: key.sha256.slice(0, 12), texts_checked: out.checked, changed,
    allow_set: Object.fromEntries(Object.entries(out.stats).filter(([k]) => k.startsWith("train_") || k === "allowed_terms" || k === "seed_sources")),
    exam_side: { dev_tasks: out.stats.dev_tasks, sealed_tasks: out.stats.sealed_tasks, prefreeze_tasks: out.stats.prefreeze_tasks,
      terms_dev: out.stats.terms_dev, terms_sealed: out.stats.terms_sealed },
    hits: out.hits.length, hits_by_kind: byKind }));
  console.log(out.hits.length ? `reqcand-gate: ${out.hits.length} hit(s): the frozen candidate WOULD BE WITHDRAWN` : "reqcand-gate: clean");
  return out.hits.length ? 3 : 0;
}

process.exit(main());
