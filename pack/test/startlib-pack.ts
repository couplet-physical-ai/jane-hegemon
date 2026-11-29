// D78: the pack object with a start_library exam (run as a subprocess: the pack reads JH_EXAM at import). Prints one JSON
// line: the harness domain, the required drafts per generation, and the lint of the required candidate (exempt exactly
// once), of a copy of it, and of a drafted candidate that carries start-library.json with a skill change.
//   JH_EXAM=<dir>/lineage-4.json JH_LIBS=<libs> JH_RUNS=<runs> node pack/test/startlib-pack.ts <runDir> <champion.json>
import { readFileSync } from "node:fs";
import janePack, { _ftLeakFixtureRuns, _resetNoveltyDraft, START_LIBRARY } from "../pack.ts";

const [runDir, champFile] = process.argv.slice(2);
const champion = JSON.parse(readFileSync(champFile, "utf8")) as Record<string, string>;
const pack = janePack();
const harness = pack.domains.find((d) => d.name === "harness")!;
const realtime = pack.domains.find((d) => d.name === "realtime-skill")!;
const req = (generation: number, champ = champion) =>
  (pack as unknown as { requiredDrafts: (c: unknown) => { label: string; rationale: string; files: Record<string, string> }[] })
    .requiredDrafts({ generation, domain: harness, champion: champ, runDir });
const changed = (files: Record<string, string>) => Object.fromEntries(Object.entries(files).filter(([p, t]) => champion[p] !== t));

// a fixture run dir (no round ever had a night) at generation >= 1: the D133 check is off here, as at generation 0
_ftLeakFixtureRuns();
_resetNoveltyDraft();
const g1 = req(1);
const lintRequired = g1.length ? pack.lint!(changed(g1[0].files), champion, harness) : ["(none)"];
const lintCopy = g1.length ? pack.lint!(changed(g1[0].files), champion, harness) : ["(none)"];
const sk = champion["skills/crystallizer/SKILL.md"] ?? "";
const combo = {
  [START_LIBRARY]: `${JSON.stringify({ start: "hybrid-rs" })}\n`,
  "skills/crystallizer/SKILL.md": `${sk}\n## Night time plan\n\n- training: none (10 min max)\n\nWhen a recovery for one procedure wins, write its generic stage version for every procedure too.\nKeep the current answers for the known procedure byte for byte.\n`,
};
const lintCombo = pack.lint!(combo, champion, harness);
const lintUnknown = pack.lint!({ [START_LIBRARY]: '{"start": "other-rs"}\n' }, champion, harness);
// the lint takes the drafted candidate's meta (core Pack.draftFields): an undeclared meta changes nothing (a fresh draft)
_resetNoveltyDraft();
const lintComboMeta = pack.lint!(combo, champion, harness, { label: "x", rationale: "y", fields: {} } as never);
console.log(JSON.stringify({
  harnessArtifacts: harness.artifacts,
  required: g1.map((d) => ({ label: d.label, rationale: d.rationale, changed: changed(d.files) })),
  requiredGen0: req(0).length,
  requiredOtherDomain: (pack as unknown as { requiredDrafts: (c: unknown) => unknown[] })
    .requiredDrafts({ generation: 1, domain: realtime, champion, runDir }).length,
  requiredChampionHasIt: req(2, { ...champion, [START_LIBRARY]: `${JSON.stringify({ start: "hybrid-rs" })}\n` }).length,
  lintRequired, lintCopy, lintCombo, lintUnknown,
  // D62 addendum (Nov 20): the harness domain asks for the `combines` manifest field; other domains ask for none
  draftFields: (pack as unknown as { draftFields: (d: unknown) => Record<string, string> }).draftFields(harness),
  draftFieldsOther: (pack as unknown as { draftFields: (d: unknown) => Record<string, string> }).draftFields(realtime),
  lintComboMeta,
}));
