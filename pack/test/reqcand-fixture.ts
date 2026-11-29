// D134 item … (exam required_candidate): a synthetic frozen candidate directory for the tests, in the frozen layout of
// research/L12/candidate (SHA256SUMS in the combined order, the insert file last, FROZEN.txt), written with the same
// three instruction forms as the real INSERT.md. The champion is jane/ on this commit (it has every anchor).
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { HARNESS_FILES, REPO } from "../pack.ts";

export type Files = Record<string, string>;
export const JANE: Files = Object.fromEntries(HARNESS_FILES.map((f) => [f, readFileSync(join(REPO, "jane", f), "utf8")]));

export const SECTIONS: Record<string, string> = {
  "a-section.md": "## A test section\n\nThe hand reads a plain test value. Read it next to the frames.\n\n1. **First.** Look.\n2. **Second.** Then act.\n",
  "b-section.md": "- the test reading: per arm `<arm>_test_value_n`, one number in newtons; after a test move, its\n  summary block.\n",
  "c-rule.md": "6. **Test before you choose.** Read the test value with the frames, then pick the step that changes the\n   contact rather than one that repeats it.\n",
};
export const INSERT = `# How the frozen sections enter the candidate (applied to the champion's own files)
- jane/skills/crystallizer/SKILL.md: a-section.md inserted as a new section immediately before the heading
  "## How the library is built" (after "## What you may read").
- jane/skills/realtime/SKILL.md: b-section.md inserted as the next bullet after the \`sensors\` bullet of the list
  under "Every call during the shift also carries what the robot sees and feels:"; c-rule.md appended as the next
  numbered item at the end of the "## How to decide" list.
- Nothing else in the candidate changes. The null arm keeps the champion's files unchanged.
`;

/** Write a frozen directory; -> its combined sha256 (the sections in order, then the insert file). */
export function writeFrozen(dir: string, sections: Record<string, string> = SECTIONS, insert: string = INSERT,
  insertName = "INSERT.md"): string {
  mkdirSync(dir, { recursive: true });
  const order = [...Object.keys(sections), insertName];
  const texts: Record<string, string> = { ...sections, [insertName]: insert };
  for (const n of order) writeFileSync(join(dir, n), texts[n]);
  const sha = (s: string) => createHash("sha256").update(s).digest("hex");
  writeFileSync(join(dir, "SHA256SUMS"), order.map((n) => `${sha(texts[n])}  ${n}\n`).join(""));
  const combined = sha(order.map((n) => texts[n]).join(""));
  writeFileSync(join(dir, "FROZEN.txt"), `FROZEN (test fixture)\ncombined sha256: ${combined}\n`);
  return combined;
}

export const keyFor = (dir: string, sha256: string, gen = 1) => ({ gen, dir, sha256, insert: "INSERT.md" });
