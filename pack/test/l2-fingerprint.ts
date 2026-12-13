// The lineage-2 instrument as the pack builds it, independent of the checkout path (the core's examDigest hashes
// frozen files by absolute path, so it differs per directory). Run with JH_EXAM=<repo>/pack/exams/lineage-2.json;
// prints one JSON line. pack.test.ts pins it: lineage 2 is frozen (exam digest 8f733e677d6e442c in ~/src/jane-hegemon).
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { relative } from "node:path";
import { loadDomainFiles } from "../../../hegemon/core/fairness.ts";
import janePack, { OBJECTIVE, REPO } from "../pack.ts";

const pack = janePack();
const h = createHash("sha256");
h.update(JSON.stringify(pack.exam));
const frozen: string[] = [];
for (const p of [...(pack.frozen ?? [])].sort()) {
  const inRepo = p.startsWith(REPO + "/");
  const rel = inRepo ? relative(REPO, p) : `lab:${p.split("/learning/")[1] ?? p}`;
  frozen.push(rel);
  // lab files are pinned by the exam's lab_commit; their bytes live outside this repo (absent in CI)
  if (inRepo) h.update(`\0${rel}\0${existsSync(p) ? readFileSync(p, "utf8") : "(missing)"}`);
}
for (const d of pack.domains.filter((x) => x.kind === "instrument").sort((a, b) => a.name.localeCompare(b.name))) {
  const files = await loadDomainFiles(d);
  for (const k of Object.keys(files).sort()) h.update(`\0${d.name}:${k}\0${files[k]}`);
}
console.log(JSON.stringify({ fingerprint: h.digest("hex").slice(0, 16), frozen, objectiveIsBase: pack.objective === OBJECTIVE,
  lintRepeat: pack.lint!({ "settings.json": JSON.stringify({ escalation: { repeat_family_after: 2 } }) }).length }));
