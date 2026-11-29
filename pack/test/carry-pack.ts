// D92 addendum: the pack object carrying a rig-voided candidate (run as a subprocess: the pack reads JH_EXAM at import).
// Prints one JSON line: the required drafts of the generation in order, the lint of each one as the core runs it
// (exempt, once), a drafter's near-copy and an exact copy of the carry (both linted like any draft), and the dossier.
//   JH_EXAM=<dir>/lineage-4.json JH_LIBS=<libs> JH_RUNS=<runs> node pack/test/carry-pack.ts <runDir> <champion.json> <generation>
import { readFileSync } from "node:fs";
import janePack, { _ftLeakFixtureRuns, _resetNoveltyDraft } from "../pack.ts";

type Files = Record<string, string>;
const [runDir, champFile, genArg] = process.argv.slice(2);
const champion = JSON.parse(readFileSync(champFile, "utf8")) as Files;
const generation = Number(genArg);
const pack = janePack();
const harness = pack.domains.find((d) => d.name === "harness")!;
const changed = (files: Files): Files => Object.fromEntries(Object.entries(files).filter(([p, t]) => champion[p] !== t));

// a fixture run dir (no round ever had a night) at generation >= 1: the D133 check is off here, as at generation 0
_ftLeakFixtureRuns();
_resetNoveltyDraft();
const dossier = await pack.dossier!({ generation, domain: harness, champion: { id: "g9-champion", label: "champion", dir: runDir, files: champion },
  championRuns: [], memory: [], runDir });
const req = pack.requiredDrafts!({ generation, domain: harness, champion, runDir }) as { label: string; rationale: string; files: Files; fields?: Record<string, unknown> }[];
// as the core's requiredCandidates: validate(files, meta) when the draft has fields, else validate(files)
const lintRequired = req.map((d) => (d.fields ? pack.lint!(changed(d.files), champion, harness, { label: d.label, rationale: d.rationale, fields: d.fields })
  : pack.lint!(changed(d.files), champion, harness)));
const carry = req.find((d) => d.label.startsWith("carried-"));
let lintNear: string[] | null = null;
let lintCopy: string[] | null = null;
if (carry) {
  const sk = "skills/crystallizer/SKILL.md";
  lintNear = pack.lint!({ ...changed(carry.files), [sk]: `${carry.files[sk]}When a rung runs out, say which rung it was.\n` }, champion, harness);
  lintCopy = pack.lint!(changed(carry.files), champion, harness);
}
console.log(JSON.stringify({
  required: req.map((d) => ({ label: d.label, changed: Object.keys(changed(d.files)).sort(), fields: d.fields ?? null, rationale: d.rationale })),
  lintRequired, lintNear, lintCopy, dossier,
}));
