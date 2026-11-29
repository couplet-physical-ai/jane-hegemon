// D122 (exam null_candidate): the pack object's required drafts, their lint as the core runs it, and the dossier, for one
// generation (run as a subprocess: the pack reads JH_EXAM at import). Prints one JSON line.
//   JH_EXAM=<exam> JH_LIBS=<libs> JH_RUNS=<runs> JH_CANDIDATES=4 node pack/test/null-pack.ts <runDir> <champion.json> <generation>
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
const dossier = await pack.dossier!({ generation, domain: harness, champion: { id: "g0-champion", label: "champion", dir: runDir, files: champion },
  championRuns: [], memory: [], runDir });
const req = pack.requiredDrafts!({ generation, domain: harness, champion, runDir }) as { label: string; rationale: string; files: Files }[];
const lintRequired = req.map((d) => pack.lint!(changed(d.files), champion, harness));
// after the null was taken: the SAME change again (a drafter that copies the null: the champion + one line break) is not
// exempt: the lint must refuse it (era2-l11-gate-fix, review item 13: the old check linted {} and asserted nothing)
const lintAgain = req.length ? pack.lint!(changed(req[0].files), champion, harness) : null;
console.log(JSON.stringify({ required: req.map((d) => ({ label: d.label, changed: Object.keys(changed(d.files)), rationale: d.rationale })),
  lintRequired, lintAgain, dossier }));
