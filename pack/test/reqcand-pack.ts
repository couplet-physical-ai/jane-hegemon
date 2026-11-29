// D134 item 5 (exam required_candidate): the pack object's dossier, required drafts and their lint as the core runs them,
// for one generation (a subprocess: the pack reads JH_EXAM at import). Prints one JSON line; a refusal is
// {error, stage: load | dossier | required}.
//   JH_EXAM=<exam> JH_LIBS=<libs> JH_RUNS=<runs> JH_CANDIDATES=3 node pack/test/reqcand-pack.ts <runDir> <champion.json> <generation>
import { readFileSync } from "node:fs";

type Files = Record<string, string>;
const [runDir, champFile, genArg] = process.argv.slice(2);
const champion = JSON.parse(readFileSync(champFile, "utf8")) as Files;
const generation = Number(genArg);
const log: string[] = [];
const err = console.error;
console.error = (...a: unknown[]) => { log.push(a.map(String).join(" ")); };
const done = (o: Record<string, unknown>) => {
  console.error = err;
  console.log(JSON.stringify({ ...o, log: log.join("\n") }));
};
let stage = "load";
try {
  const { default: janePack, _ftLeakFixtureRuns, _resetNoveltyDraft } = await import("../pack.ts");
  _ftLeakFixtureRuns();   // a fixture run dir (no round ever had a night) at generation >= 1: the D133 check is off, as at gen 0
  const pack = janePack();
  const harness = pack.domains.find((d) => d.name === "harness")!;
  const changed = (files: Files): Files => Object.fromEntries(Object.entries(files).filter(([p, t]) => champion[p] !== t));
  _resetNoveltyDraft();
  stage = "dossier";
  const dossier = await pack.dossier!({ generation, domain: harness, champion: { id: "g0-champion", label: "champion", dir: runDir, files: champion },
    championRuns: [], memory: [], runDir });
  stage = "required";
  const req = (await pack.requiredDrafts!({ generation, domain: harness, champion, runDir })) as { label: string; rationale: string; files: Files }[];
  stage = "lint";
  const lintRequired = req.map((d) => pack.lint!(changed(d.files), champion, harness));
  // the required candidate's change a second time (a drafter's copy): not exempt
  const rq = req.find((d) => d.label === "frozen-required-candidate");
  const lintCopy = rq ? pack.lint!(changed(rq.files), champion, harness) : null;
  // the required change with one more line (not exactly it): linted as any draft, never exempt
  const SK = "skills/realtime/SKILL.md";
  const lintNear = rq ? pack.lint!({ ...changed(rq.files), [SK]: `${rq.files[SK]}\nWhen the hand is unsure, look again before moving.\n` },
    champion, harness) : null;
  done({ lintNear,  required: req.map((d) => ({ label: d.label, changed: Object.keys(changed(d.files)), rationale: d.rationale })), lintRequired, lintCopy, dossier });
} catch (e) {
  done({ error: e instanceof Error ? e.message : String(e), stage, required: [], dossier: "" });
}
