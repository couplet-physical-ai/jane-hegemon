// D92 addendum 2: the pack object with a merge slot (run as a subprocess: the pack reads JH_EXAM at import). Prints one
// JSON line: the required drafts (none), the draft fields, the dossier, and the lint as the core runs it on the drafter's
// slots in order: a non-merge first draft, the merge (declared), a copy of the merge (undeclared), another slot.
//   JH_EXAM=<dir>/lineage-4.json JH_RUNS=<runs> node pack/test/merge-pack.ts <runDir> <champion.json> <generation> <merge.json> <round>
import { readFileSync } from "node:fs";
import janePack, { _ftLeakFixtureRuns, _resetNoveltyDraft } from "../pack.ts";

type Files = Record<string, string>;
const [runDir, champFile, genArg, mergeFile, round] = process.argv.slice(2);
const champion = JSON.parse(readFileSync(champFile, "utf8")) as Files;
const merge = JSON.parse(readFileSync(mergeFile, "utf8")) as Files;
const generation = Number(genArg);
const logs: string[] = [];
const orig = console.error;
console.error = (...a: unknown[]) => { logs.push(a.join(" ")); };
const pack = janePack();
const harness = pack.domains.find((d) => d.name === "harness")!;
const rt = "skills/realtime/SKILL.md";
const meta = (fields: Record<string, unknown>) => ({ label: "x", rationale: "x", fields });

// a fixture run dir (no round ever had a night) at generation >= 1: the D133 check is off here, as at generation 0
_ftLeakFixtureRuns();
_resetNoveltyDraft();
const dossier = await pack.dossier!({ generation, domain: harness, champion: { id: "g9-champion", label: "champion", dir: runDir, files: champion },
  championRuns: [], memory: [], runDir });
const req = pack.requiredDrafts!({ generation, domain: harness, champion, runDir }) as { label: string }[];
const fields = Object.keys(pack.draftFields!(harness));
const day1 = { [rt]: `${champion[rt]}\nWhen a person stands in the aisle, wait until they step away before reaching.\n` };
const day2 = { [rt]: `${champion[rt]}\nWhen the item slips, say which finger lost it first.\nAlso when it slips twice, say it twice.\n` };
const lintFirst = pack.lint!(day1, champion, harness, meta({}));
const lintMerge = pack.lint!(merge, champion, harness, meta({ merges: round }));
const lintCopy = pack.lint!(merge, champion, harness, meta({}));
const lintOther = pack.lint!(day2, champion, harness, meta({}));
console.error = orig;
console.log(JSON.stringify({ required: req.map((d) => d.label), fields, dossier, lintFirst, lintMerge, lintCopy, lintOther, log: logs.join("\n") }));
