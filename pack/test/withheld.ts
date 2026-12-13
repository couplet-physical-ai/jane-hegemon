// Skips for pack tests that read material withheld from the public release (ci/withheld.py is the Python twin): the
// frozen exams (pack/exam.json, pack/exams/*), the Vault digests (vault/digests/*) and lineage 14's freeze manifest. A
// test that needs one passes `{ skip: withheld(...) }` (or examSkip) to node:test, so its TAP line reads
// "# SKIP withheld from the public release: ..." and ci/suite.py lists it. Lineages 1 and 2 have public stand-ins
// (ci/fixtures/exam-lineage-{1,2}.standin.json: the structural keys stage/exam.py documents), so a test that only
// needs them runs on the public tree. On a checkout with the real files nothing changes.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { isAbsolute, join, relative } from "node:path";

const REPO = join(import.meta.dirname, "..", "..");
export const WITHHELD = "withheld from the public release";
const STANDINS: Record<number, string> = {
  1: join(REPO, "ci", "fixtures", "exam-lineage-1.standin.json"),
  2: join(REPO, "ci", "fixtures", "exam-lineage-2.standin.json"),
};

const abs = (p: string) => (isAbsolute(p) ? p : join(REPO, p));

/** Lineage n's frozen exam file in this checkout (1: pack/exam.json). */
export const examFile = (n: number): string => join(REPO, "pack", n === 1 ? "exam.json" : join("exams", `lineage-${n}.json`));

/** The skip reason when any of `paths` (repo-relative or absolute) is missing, else false. */
export function withheld(what: string, ...paths: string[]): string | false {
  const gone = paths.map(abs).filter((p) => !existsSync(p));
  return gone.length ? `${WITHHELD}: ${what} (${gone.map((p) => relative(REPO, p)).join(", ")})` : false;
}

/** Lineage n's exam when this checkout has it, else the public stand-in (lineages 1-2), else null. */
export function examPath(n: number): string | null {
  const f = examFile(n);
  return existsSync(f) ? f : (STANDINS[n] ?? null);
}

/** The skip reason when one of the lineages' exams is withheld (and has no stand-in), else false. */
export function examSkip(...ns: number[]): string | false {
  const gone = ns.filter((n) => examPath(n) === null);
  if (!gone.length) return false;
  return `${WITHHELD}: the lineage ${gone.join(", ")} exam${gone.length > 1 ? "s" : ""} ` +
    `(${gone.map((n) => relative(REPO, examFile(n))).join(", ")})`;
}

/** Lineage n's exam as JSON (examPath's rules); throws naming the withheld file when there is none: call it inside a
 * test that carries `{ skip: examSkip(n) }`, never at a file's top level. */
export function readExam(n: number): any {
  const p = examPath(n);
  if (p === null) throw new Error(examSkip(n) as string);
  return JSON.parse(readFileSync(p, "utf8"));
}

/** For a file-level constant: readExam(n), or null when withheld (the tests that use it carry examSkip(n)). */
export const examOrNull = (n: number): any => (examPath(n) === null ? null : readExam(n));

/** For a test that walks every pack/exams/lineage-*.json: the skip reason when this checkout has none, else false. */
export function allExamsSkip(): string | false {
  const d = join(REPO, "pack", "exams");
  const any = existsSync(d) && readdirSync(d).some((f) => /^lineage-\d+\.json$/.test(f));
  return any ? false : `${WITHHELD}: every frozen exam (pack/exams/lineage-*.json)`;
}
