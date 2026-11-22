// D92 addendum: what generation N of a run would carry after a rig defect voided a candidate (read-only: writes nothing).
// It calls the pack's own Pack.requiredDrafts for generation N against a champion, then lints each required draft
// once (exempt) and again (a copy: linted like a draft), as the core does.
//
//   JH_EXAM=pack/exams/lineage-7.json node scripts/carry-dryrun.ts /data/jane-hegemon/runs/lineage-7 4 [champion-id]
//
// champion-id: default the run's current champion (state.json); else a candidate id (gens/gen-K/cands/<id>/) or the
// run's first champion (g0-...). Prints one JSON object.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import janePack, { carriedDrafts, carriedRounds, carryDossier, championFilesById, championIdAt, draftCount } from "../pack/pack.ts";

const [runDir, genArg, champArg] = process.argv.slice(2);
if (!runDir || !Number.isInteger(Number(genArg))) {
  console.error("usage: JH_EXAM=<exam> node scripts/carry-dryrun.ts <runDir> <generation> [champion-id]");
  process.exit(2);
}
const generation = Number(genArg);
const state = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { champion: { id: string; files: Record<string, string> } };
const championId = champArg ?? state.champion.id;
const champion = champArg ? championFilesById(runDir, champArg) : state.champion.files;
if (!champion) throw new Error(`no files for champion ${championId}`);

const pack = janePack();
const harness = pack.domains.find((d) => d.name === "harness")!;
const changedVs = (files: Record<string, string>) => Object.keys(files).filter((p) => files[p] !== champion[p]).sort();
const required = pack.requiredDrafts!({ generation, domain: harness, champion, runDir }) as { label: string; rationale: string; files: Record<string, string>; fields?: Record<string, unknown> }[];
const diff = (files: Record<string, string>) => Object.fromEntries(changedVs(files).map((p) => [p, files[p]]));
const lintFirst = required.map((d) => pack.lint!(diff(d.files), champion, harness, { label: d.label, rationale: d.rationale, fields: d.fields ?? {} }));
const lintCopy = required.map((d) => pack.lint!(diff(d.files), champion, harness, { label: d.label, rationale: d.rationale, fields: d.fields ?? {} }));
const outcome = carriedDrafts(generation, champion, runDir, draftCount() - 1, { log: false });
console.log(JSON.stringify({
  runDir, generation, champion: championId, count: draftCount(),
  base: Object.fromEntries(outcome.drafts.map((d) => [d.round, championIdAt(runDir, d.gen)])),
  required: required.map((d, i) => ({
    label: d.label, changedVsChampion: changedVs(d.files), fields: d.fields ?? null,
    rationaleHead: d.rationale.split("\n\n")[0], lintFirst: lintFirst[i], lintCopy: lintCopy[i],
  })),
  conflicts: outcome.conflicts, skipped: outcome.skipped,
  voidedListDrops: [...carriedRounds(runDir, generation, outcome.drafts.map((d) => d.round))],
  dossier: carryDossier(outcome, draftCount(), required.length).join("\n"),
}, null, 1));
