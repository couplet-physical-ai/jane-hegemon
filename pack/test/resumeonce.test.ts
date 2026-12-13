// jh-night-resume: exam night.resume_once (lineage 11+) freezes the resume rule (night/resume.py) and its one fixed
// message to Jane (night/resume-note.txt) into the digest; without the key (lineages 2-10 as committed) the frozen list
// is exactly as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, REPO, resumeOnceFiles } from "../pack.ts";
import { examSkip, readExam } from "./withheld.ts";

const exam = (n: number) => readExam(n);
const withKey = (n: number) => {
  const e = exam(n);
  return { ...e, night: { ...(e.night ?? {}), resume_once: { min_last_wins: 8, min_left_min: 30 } } };
};
const FILES = [join(REPO, "night/resume.py"), join(REPO, "night/resume-note.txt")];

test("no key, no change: lineages 2-10 freeze exactly what they did", { skip: examSkip(3, 4, 5, 6, 7, 8, 9, 10) }, () => {
  for (const n of [2, 3, 4, 5, 6, 7, 8, 9, 10]) {
    assert.equal(exam(n).night?.resume_once, undefined, `lineage ${n}`);
    assert.deepEqual(resumeOnceFiles(exam(n)), []);
    const f = frozenFiles(exam(n), "/lab");
    assert.ok(!FILES.some((p) => f.includes(p)), `lineage ${n}`);
  }
});

test("the key freezes the rule and the message, nothing else", { skip: examSkip(9, 10) }, () => {
  for (const n of [9, 10]) {
    assert.deepEqual([...frozenFiles(withKey(n), "/lab")].sort(), [...frozenFiles(exam(n), "/lab"), ...FILES].sort());
  }
});
