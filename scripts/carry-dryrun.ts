// D92 addendum: what generation N of a run would carry after a rig defect voided a candidate (read-only: writes nothing
// in the run dir). It calls the pack's own Pack.requiredDrafts for generation N against a champion, then lints each
// required draft once (exempt) and again (a copy: linted like a draft), as the core does.
// D92 addendum 2: when the carry conflicts with the champion and no clean 3-way merge exists, the generation has a merge
// slot instead: the dry run prints it, its dossier section, and the merge lint on three probe drafts (a non-merge first
// draft, the champion with only the carried candidate's non-conflicting files, and a union merge of the conflicting files).
//
//   JH_EXAM=pack/exams/lineage-7.json node scripts/carry-dryrun.ts /data/jane-hegemon/runs/lineage-7 4 [--champion <id>]
//     [--dossier-out <file outside the run dir>]
//
// --champion (or a third positional argument): default the run's current champion (state.json); else a candidate id
// (gens/gen-K/cands/<id>/: a simulated promotion) or the run's first champion (g0-...). Prints one JSON object.
import { writeFileSync } from "node:fs";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import janePack, {
  carriedDrafts, carriedRounds, carryDossier, championFilesById, championIdAt, draftCount, mergeFile3, mergeSlotState,
} from "../pack/pack.ts";

delete process.env.JH_TIMING_EVENTS;   // no events.jsonl lines from a dry run
const args = process.argv.slice(2);
const flag = (name: string): string | undefined => {
  const i = args.indexOf(name);
  if (i < 0) return undefined;
  const v = args[i + 1];
  args.splice(i, 2);
  return v;
};
const champFlag = flag("--champion");
const dossierOut = flag("--dossier-out");
const [runDir, genArg, champPos] = args;
if (!runDir || !Number.isInteger(Number(genArg))) {
  console.error("usage: JH_EXAM=<exam> node scripts/carry-dryrun.ts <runDir> <generation> [--champion <id>] [--dossier-out <file>]");
  process.exit(2);
}
if (dossierOut && resolve(dossierOut).startsWith(resolve(runDir))) {
  console.error("--dossier-out must be outside the run dir (the dry run writes nothing there)");
  process.exit(2);
}
const champArg = champFlag ?? champPos;
const generation = Number(genArg);
type Files = Record<string, string>;
const state = JSON.parse(readFileSync(join(runDir, "state.json"), "utf8")) as { champion: { id: string; files: Files } };
const championId = champArg ?? state.champion.id;
const champion = champArg ? championFilesById(runDir, champArg) : state.champion.files;
if (!champion) throw new Error(`no files for champion ${championId}`);

const pack = janePack();
const harness = pack.domains.find((d) => d.name === "harness")!;
const changedVs = (files: Files) => Object.keys(files).filter((p) => files[p] !== champion[p]).sort();
const diff = (files: Files) => Object.fromEntries(changedVs(files).map((p) => [p, files[p]]));
const required = pack.requiredDrafts!({ generation, domain: harness, champion, runDir }) as { label: string; rationale: string; files: Files; fields?: Record<string, unknown> }[];
const lintFirst = required.map((d) => pack.lint!(diff(d.files), champion, harness, { label: d.label, rationale: d.rationale, fields: d.fields ?? {} }));
const lintCopy = required.map((d) => pack.lint!(diff(d.files), champion, harness, { label: d.label, rationale: d.rationale, fields: d.fields ?? {} }));
const outcome = carriedDrafts(generation, champion, runDir, draftCount() - 1, { log: false, merge: true, championId });
const dossier = carryDossier(outcome, draftCount(), required.length).join("\n");
if (dossierOut) writeFileSync(dossierOut, dossier);

// D92 addendum 2: the merge lint on probe drafts, in the order a drafter's slots reach it (state is in memory only)
const m = outcome.merges?.[0];
let mergeProbe: Record<string, unknown> | null = null;
if (m) {
  const meta = (fields: Record<string, unknown>) => ({ label: "probe", rationale: "probe", fields });
  const rt = "skills/realtime/SKILL.md";
  const nonMerge = { [rt]: `${champion[rt]}\nWhen a person stands in the aisle, wait until they step away before reaching.\n` };
  const vOnly = Object.fromEntries(Object.entries(m.rebased).filter(([p, t]) => champion[p] !== t));
  const union: Files = { ...vOnly };
  for (const p of m.conflicts) union[p] = mergeFile3(m.champion[p], m.base[p], m.carried[p], { union: true })?.text ?? champion[p];
  const r1 = pack.lint!(nonMerge, champion, harness, meta({}));
  const r2 = pack.lint!(vOnly, champion, harness, meta({ merges: m.round }));
  const r3 = pack.lint!(diff({ ...champion, ...union }), champion, harness, meta({ merges: m.round }));
  const r4 = pack.lint!(nonMerge, champion, harness, meta({}));
  mergeProbe = {
    round: m.round, baseId: m.baseId, championId: m.championId, conflicts: m.conflicts, hunks: m.hunks,
    onlyCarriedFiles: Object.keys(vOnly).sort(),
    "1 non-merge first draft": r1,
    "2 merges, but only the carried candidate's non-conflicting files": r2,
    "3 merges, union 3-way merge of the conflicting files": r3,
    "4 the non-merge again, after the merge": r4,
    state: mergeSlotState(),
  };
}

console.log(JSON.stringify({
  runDir, generation, champion: championId, count: draftCount(),
  base: Object.fromEntries([...outcome.drafts, ...(outcome.merges ?? [])].map((d) => [d.round, championIdAt(runDir, d.gen)])),
  draftFields: Object.keys(pack.draftFields!(harness)),
  required: required.map((d, i) => ({
    label: d.label, changedVsChampion: changedVs(d.files), fields: d.fields ?? null,
    rationaleHead: d.rationale.split("\n\n")[0], lintFirst: lintFirst[i], lintCopy: lintCopy[i],
  })),
  conflicts: outcome.conflicts, skipped: outcome.skipped, mergeSlot: mergeProbe,
  voidedListDrops: [...carriedRounds(runDir, generation, [...outcome.drafts, ...(outcome.merges ?? [])].map((d) => d.round))],
  dossierLines: dossier.split("\n").length,
  dossier: dossier.length > 4000 ? `${dossier.slice(0, 4000)}\n... (${dossier.length} chars${dossierOut ? `; all of it in ${dossierOut}` : ""})` : dossier,
}, null, 1));
