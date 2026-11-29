// D134 item … (Hegemon fills the number; overseer ruling 11:05Z Nov 29, must-rule 5 of l12-world/exam.md): the exam key
// `required_candidate` puts a HAND-WRITTEN, FROZEN harness change into one generation as a required draft (lineage 12:
// the force bet's generation-1 candidate, research/L12/candidate). It takes the generation's tested slot against the
// null (candidates_tested stays 1); the drafter's own drafts of that generation wait in the queue.
//
//   "required_candidate": {"gen": 1, "dir": "research/L12/candidate", "sha256": "<combined sha256>", "insert": "INSERT.md"}
//
// - dir: the frozen candidate directory (relative = under JH_ROOT, default /data/jane-hegemon). Its SHA256SUMS lists the
//   frozen files; each file must match its line, and sha256 of the files' bytes concatenated in the SHA256SUMS order must
//   equal `sha256` (FROZEN.txt's "combined sha256").
// - insert: the file (one of SHA256SUMS) that says where each frozen section goes. It is read mechanically: three
//   instruction forms only (parseInsert); anything that names a frozen section and is not one of them is refused.
// - The text is never edited: a sha mismatch, an instruction that does not apply cleanly to the champion's files, or a
//   first-time leak hit of the dossier check (D133, scripts/dossier_check.py, as FROZEN.txt says: a hit WITHDRAWS the
//   text) stops the generation with an error. Nothing else is put in its place.
// Without the key nothing here runs (lineages 1-11: no key, no change, digests unchanged).
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { basename, isAbsolute, join, resolve } from "node:path";

type Files = Record<string, string>;

export const REQCAND_KEY_FIELDS = ["gen", "dir", "sha256", "insert"] as const;
export interface RequiredCandidateKey { gen: number; dir: string; sha256: string; insert: string }
/** The required draft's label (the core records it in gens/gen-K/required.json; testedSplit finds its id by it). */
export const REQCAND_LABEL = "frozen-required-candidate";
/** Every refusal starts so (the generation stops; the text is never edited). */
export const REQCAND_ERR = "required_candidate (D134 item …)";

/** The exam key, validated (null without it). Throws on a malformed key: the pack does not load. */
export function requiredCandidateOf(exam: { required_candidate?: unknown }): RequiredCandidateKey | null {
  const k = exam.required_candidate;
  if (k === undefined || k === null) return null;
  if (typeof k !== "object" || Array.isArray(k)) throw new Error(`${REQCAND_ERR}: want an object {gen, dir, sha256, insert}`);
  const o = k as Record<string, unknown>;
  const extra = Object.keys(o).filter((x) => !(REQCAND_KEY_FIELDS as readonly string[]).includes(x));
  if (extra.length) throw new Error(`${REQCAND_ERR}: unknown field(s) ${extra.join(", ")} (the key is {gen, dir, sha256, insert})`);
  if (!Number.isInteger(o.gen) || (o.gen as number) < 1) throw new Error(`${REQCAND_ERR}: gen ${JSON.stringify(o.gen)}: want an integer >= 1`);
  if (typeof o.dir !== "string" || !o.dir.trim()) throw new Error(`${REQCAND_ERR}: dir ${JSON.stringify(o.dir)}: want the frozen directory`);
  if (typeof o.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(o.sha256)) {
    throw new Error(`${REQCAND_ERR}: sha256 ${JSON.stringify(o.sha256)}: want the combined sha256 (64 lower-case hex)`);
  }
  if (typeof o.insert !== "string" || !o.insert.trim() || basename(o.insert) !== o.insert) {
    throw new Error(`${REQCAND_ERR}: insert ${JSON.stringify(o.insert)}: want a file name in the frozen directory`);
  }
  return { gen: o.gen as number, dir: o.dir, sha256: o.sha256, insert: o.insert };
}

/** The frozen directory: an absolute dir as is, a relative one under JH_ROOT (default /data/jane-hegemon). */
export function requiredCandidateDir(key: RequiredCandidateKey, root: string = process.env.JH_ROOT ?? "/data/jane-hegemon"): string {
  return isAbsolute(key.dir) ? resolve(key.dir) : resolve(root, key.dir);
}

/** The files that join the exam digest with the key: every regular file of the frozen directory, sorted. Throws when the
 * directory is missing or empty (a missing frozen candidate is never digested as "(missing)" by accident). */
export function requiredCandidateFiles(exam: { required_candidate?: unknown }): string[] {
  const key = requiredCandidateOf(exam);
  if (!key) return [];
  const dir = requiredCandidateDir(key);
  let names: string[];
  try {
    names = readdirSync(dir).filter((n) => statSync(join(dir, n)).isFile()).sort();
  } catch (e) {
    throw new Error(`${REQCAND_ERR}: the frozen directory ${dir} cannot be read (${e instanceof Error ? e.message : String(e)})`);
  }
  if (!names.length) throw new Error(`${REQCAND_ERR}: the frozen directory ${dir} holds no file`);
  return names.map((n) => join(dir, n));
}

export interface FrozenCandidate {
  dir: string;
  /** SHA256SUMS order (the combined sha's order) */
  order: string[];
  texts: Record<string, string>;
  combined: string;
  insert: string;
}

const sha256 = (b: Buffer | string): string => createHash("sha256").update(b).digest("hex");

/** Read and verify the frozen candidate: SHA256SUMS lines, each file's sha, the combined sha against the key, the insert
 * file among them. Throws (never repairs). */
export function readFrozenCandidate(key: RequiredCandidateKey, root?: string): FrozenCandidate {
  const dir = requiredCandidateDir(key, root);
  const sums = join(dir, "SHA256SUMS");
  if (!existsSync(sums)) throw new Error(`${REQCAND_ERR}: ${sums} is missing (the frozen files and their order)`);
  const order: string[] = [];
  const bytes: Buffer[] = [];
  const texts: Record<string, string> = {};
  for (const [i, line] of readFileSync(sums, "utf8").split("\n").entries()) {
    if (!line.trim()) continue;
    const m = /^([0-9a-f]{64}) [ *]([^/\\]+)$/.exec(line);
    if (!m) throw new Error(`${REQCAND_ERR}: SHA256SUMS line ${i + 1} is not "<sha256>  <file>"`);
    const [, want, name] = m;
    if (order.includes(name)) throw new Error(`${REQCAND_ERR}: SHA256SUMS lists ${name} twice`);
    const p = join(dir, name);
    if (!existsSync(p)) throw new Error(`${REQCAND_ERR}: ${name} (SHA256SUMS) is missing from ${dir}`);
    const b = readFileSync(p);
    if (sha256(b) !== want) throw new Error(`${REQCAND_ERR}: ${name} has sha256 ${sha256(b)}, SHA256SUMS says ${want}: the frozen text changed; refused`);
    order.push(name);
    bytes.push(b);
    texts[name] = b.toString("utf8");
  }
  if (!order.length) throw new Error(`${REQCAND_ERR}: SHA256SUMS lists no file`);
  const combined = sha256(Buffer.concat(bytes));
  if (combined !== key.sha256) {
    throw new Error(`${REQCAND_ERR}: the combined sha256 of ${order.join(" + ")} is ${combined}, the exam key says ${key.sha256}: refused`);
  }
  if (!order.includes(key.insert)) throw new Error(`${REQCAND_ERR}: insert ${key.insert} is not one of the frozen files (${order.join(", ")})`);
  return { dir, order, texts, combined, insert: key.insert };
}

// ---------------------------------------------------------------- the INSERT file, read mechanically

export type InsertOp =
  | { kind: "section-before"; file: string; section: string; heading: string; after: string }
  | { kind: "bullet-after"; file: string; section: string; bullet: string; under: string }
  | { kind: "numbered-append"; file: string; section: string; heading: string };

/** Jane's harness paths are relative to jane/ (the harness domain root): "jane/skills/x/SKILL.md" -> "skills/x/SKILL.md". */
const harnessPath = (p: string): string => p.replace(/^jane\//, "");

const OP_FORMS: [RegExp, (m: RegExpExecArray, file: string) => InsertOp][] = [
  [/^(\S+) inserted as a new section immediately before the heading "([^"]+)" \(after "([^"]+)"\)\.?$/,
    (m, file) => ({ kind: "section-before", file, section: m[1], heading: m[2], after: m[3] })],
  [/^(\S+) inserted as the next bullet after the `([^`]+)` bullet of the list under "([^"]+)"\.?$/,
    (m, file) => ({ kind: "bullet-after", file, section: m[1], bullet: m[2], under: m[3] })],
  [/^(\S+) appended as the next numbered item at the end of the "([^"]+)" list\.?$/,
    (m, file) => ({ kind: "numbered-append", file, section: m[1], heading: m[2] })],
];

/** The INSERT file's operations. A top-level bullet "- <path>: <op>; <op>" is an instruction for that harness file; each
 * <op> must be one of the three forms (OP_FORMS). Other bullets are prose, but a prose bullet that names a frozen section
 * is refused (an instruction the reader would otherwise skip). Every section (the frozen files but the insert file) is
 * placed exactly once. Throws on anything else. */
export function parseInsert(text: string, sections: string[]): InsertOp[] {
  const bullets: string[] = [];
  let cur: string | null = null;
  for (const line of text.split("\n")) {
    if (/^- /.test(line)) {
      if (cur !== null) bullets.push(cur);
      cur = line.slice(2).trim();
    } else if (/^\s+\S/.test(line) && cur !== null) {
      cur += ` ${line.trim()}`;
    } else {
      if (cur !== null) bullets.push(cur);
      cur = null;
    }
  }
  if (cur !== null) bullets.push(cur);
  const ops: InsertOp[] = [];
  for (const b of bullets) {
    const head = /^(\S+\/\S+\.(?:md|json)): (.+)$/.exec(b);
    if (!head) {
      const named = sections.filter((s) => b.includes(s));
      if (named.length) throw new Error(`${REQCAND_ERR}: the insert line "${b.slice(0, 120)}" names ${named.join(", ")} but is no instruction it can apply`);
      continue;
    }
    const file = harnessPath(head[1]);
    const parts = head[2].split(/; (?=\S+\.md )/);
    for (const part of parts) {
      const form = OP_FORMS.map(([re, mk]) => { const m = re.exec(part.trim()); return m ? mk(m, file) : null; }).find(Boolean);
      if (!form) throw new Error(`${REQCAND_ERR}: cannot read the insert instruction "${part.slice(0, 160)}" (for ${head[1]})`);
      ops.push(form);
    }
  }
  for (const s of sections) {
    const n = ops.filter((o) => o.section === s).length;
    if (n !== 1) throw new Error(`${REQCAND_ERR}: the insert file places ${s} ${n} times (want exactly once)`);
  }
  for (const o of ops) {
    if (!sections.includes(o.section)) throw new Error(`${REQCAND_ERR}: the insert file places ${o.section}, which is not a frozen section`);
  }
  return ops;
}

const headingLevel = (l: string): number => (/^(#{1,6}) /.exec(l)?.[1].length ?? 0);
const eq = (a: string, b: string): boolean => a.trimEnd() === b.trimEnd();
/** The section text's lines without its final line break(s); never edited otherwise. */
const sectionLines = (t: string): string[] => t.replace(/\n+$/, "").split("\n");

function one(lines: string[], pred: (l: string) => boolean, what: string, file: string): number {
  const at = lines.flatMap((l, i) => (pred(l) ? [i] : []));
  if (at.length !== 1) throw new Error(`${REQCAND_ERR}: ${file}: ${what} found ${at.length} times (want exactly once): the insert does not apply cleanly`);
  return at[0];
}

/** One operation on one file's text. Throws when it does not apply cleanly (an anchor missing or not unique, the section
 * already there, the numbering not continuing the list). */
export function applyOp(text: string, op: InsertOp, section: string): string {
  const lines = text.split("\n");
  const sec = sectionLines(section);
  const f = op.file;
  if (sec.some((l) => l.trim()) && lines.some((l) => eq(l, sec[0]) && l.trim())) {
    throw new Error(`${REQCAND_ERR}: ${f}: the first line of ${op.section} is already in the file: the insert does not apply cleanly`);
  }
  if (op.kind === "section-before") {
    const lvl = headingLevel(op.heading);
    if (!lvl) throw new Error(`${REQCAND_ERR}: "${op.heading}" is not a heading`);
    if (headingLevel(sec[0]) !== lvl) throw new Error(`${REQCAND_ERR}: ${op.section} does not open with a level-${lvl} heading (a new section)`);
    const at = one(lines, (l) => eq(l, op.heading), `the heading "${op.heading}"`, f);
    const prev = [...lines.slice(0, at)].reverse().find((l) => headingLevel(l) > 0 && headingLevel(l) <= lvl);
    if (prev === undefined || !eq(prev, op.after)) {
      throw new Error(`${REQCAND_ERR}: ${f}: the section before "${op.heading}" is ${JSON.stringify(prev ?? null)}, not "${op.after}": the insert does not apply cleanly`);
    }
    return [...lines.slice(0, at), ...sec, "", ...lines.slice(at)].join("\n");
  }
  if (op.kind === "bullet-after") {
    if (!/^- /.test(sec[0]) || sec.slice(1).some((l) => l.trim() && !/^\s/.test(l))) {
      throw new Error(`${REQCAND_ERR}: ${op.section} is not one bullet (a "- " line and indented continuation lines)`);
    }
    const intro = one(lines, (l) => eq(l, op.under), `the list intro "${op.under}"`, f);
    let i = intro + 1;
    while (i < lines.length && !lines[i].trim()) i++;
    const items: [number, number][] = [];   // [first line, last line] of each bullet of the list
    while (i < lines.length && /^- /.test(lines[i])) {
      const s = i;
      i++;
      while (i < lines.length && /^\s+\S/.test(lines[i])) i++;
      items.push([s, i - 1]);
    }
    if (!items.length) throw new Error(`${REQCAND_ERR}: ${f}: no bullet list under "${op.under}": the insert does not apply cleanly`);
    const hit = items.filter(([s]) => lines[s].startsWith(`- \`${op.bullet}\``));
    if (hit.length !== 1) throw new Error(`${REQCAND_ERR}: ${f}: the \`${op.bullet}\` bullet found ${hit.length} times under "${op.under}": the insert does not apply cleanly`);
    const end = hit[0][1];
    return [...lines.slice(0, end + 1), ...sec, ...lines.slice(end + 1)].join("\n");
  }
  // numbered-append
  const h = one(lines, (l) => eq(l, op.heading), `the heading "${op.heading}"`, f);
  const lvl = headingLevel(op.heading);
  let stop = lines.findIndex((l, i) => i > h && headingLevel(l) > 0 && headingLevel(l) <= Math.max(lvl, 1));
  if (stop < 0) stop = lines.length;
  const lists: { start: number; end: number; last: number }[] = [];
  for (let i = h + 1; i < stop;) {
    if (/^\d+\. /.test(lines[i])) {
      const start = i;
      let end = i;
      let last = Number(/^(\d+)\. /.exec(lines[i])?.[1]);
      i++;
      while (i < stop && (/^\d+\. /.test(lines[i]) || /^\s+\S/.test(lines[i]))) {
        if (/^\d+\. /.test(lines[i])) last = Number(/^(\d+)\. /.exec(lines[i])?.[1]);
        end = i;
        i++;
      }
      lists.push({ start, end, last });
    } else i++;
  }
  if (lists.length !== 1) throw new Error(`${REQCAND_ERR}: ${f}: ${lists.length} numbered lists under "${op.heading}" (want exactly one): the insert does not apply cleanly`);
  const { end, last } = lists[0];
  const n = Number(/^(\d+)\. /.exec(sec[0])?.[1]);
  if (n !== last + 1) throw new Error(`${REQCAND_ERR}: ${op.section} is item ${Number.isNaN(n) ? "(not numbered)" : n}, the list under "${op.heading}" ends at ${last}: the insert does not apply cleanly`);
  if (sec.slice(1).some((l) => l.trim() && !/^\s/.test(l))) throw new Error(`${REQCAND_ERR}: ${op.section} is not one numbered item`);
  return [...lines.slice(0, end + 1), ...sec, ...lines.slice(end + 1)].join("\n");
}

/** The champion's files with every operation applied in the insert file's order: only the files it names change. */
export function applyInsert(champion: Files, frozen: FrozenCandidate): Files {
  const sections = frozen.order.filter((n) => n !== frozen.insert);
  const ops = parseInsert(frozen.texts[frozen.insert], sections);
  const out: Files = {};
  for (const op of ops) {
    const base = out[op.file] ?? champion[op.file];
    if (typeof base !== "string") throw new Error(`${REQCAND_ERR}: the champion has no ${op.file}: the insert does not apply`);
    const next = applyOp(base, op, frozen.texts[op.section]);
    if (next === base) throw new Error(`${REQCAND_ERR}: ${op.section} changed nothing in ${op.file}`);
    out[op.file] = next;
  }
  return out;
}

/** The required draft's rationale (fixed words, Veil-clean, no frozen text: the drafter is told the slot is taken). */
export function requiredCandidateRationale(key: RequiredCandidateKey, changed: string[]): string {
  return "Required candidate (D134), put in by the operator, not drafted: a change to the champion's files, written by hand " +
    `and frozen before this run began (combined sha256 ${key.sha256.slice(0, 12)}). Its passages are inserted into the champion's files ` +
    `exactly as frozen, nothing else changes (${changed.join(", ")}). It takes this generation's tested slot and is measured ` +
    "against the null like any candidate, under the same gate. Its day and nights are its own.";
}

/** The dossier's paragraph in the generation that carries it (Veil-clean; checked by pack/test/reqcand.test.ts). */
export function requiredCandidateDossier(count: number): string[] {
  return ["", "## The tested slot of this generation is taken by a required candidate (D134)", "",
    `One of the ${count} slots holds a change to the champion's files that the operator wrote by hand and froze before ` +
      "this run began. It is " +
      "the candidate this generation tests against the null. Do not draft it and do not copy it. Your own candidates are " +
      "kept, untested here: they wait in the queue for a later generation, in the order you give them (the one you mark " +
      "first_choice first)."];
}
