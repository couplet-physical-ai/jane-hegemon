// node --test pack/test/ftleak.test.ts  (D133: the first-time leak check in the pack: dossier guard + lint)
// Synthetic hits come from a stub check; the real check (scripts/dossier_check.py) runs on the devbox's lineage-11
// leak when that run is there. No first-time word is written here: the stubs match on placeholders.
import assert from "node:assert/strict";
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { test } from "node:test";
import { _ftLeakFixtureRuns, _internal, FT_LEFT_OUT, type FtLeakHit, ftLeakCheck, ftLeakGuard, ftLeakLint, ftLeakOn, ftLeakReady, NIGHT_HEAD, textBlocks } from "../pack.ts";
import { examFile, examSkip } from "./withheld.ts";

const RUN11 = "/data/jane-hegemon/runs/lineage-11";
const EXAM11 = examFile(11);
const DIAG = join(import.meta.dirname, "..", "..", "lineages", "diagnosis.md");
// the check's term cache is a tmp dir, never RUN/dossier-check. The real check needs the run as it was: the dossier AND
// every round's train set (the allow-set). The L11 tier-A prune of Nov 29 removed the shift logs from disk; the sets
// live on in the run's per-round term cache (RUN/dossier-check/train-terms-v3-*.json), so a COPY of it goes into the tmp
// cache (the run dir is only read); without it the real tests skip
process.env.JH_DOSSIER_CHECK_CACHE = mkdtempSync(join(tmpdir(), "jh-ftleak-"));
const CACHE11 = join(RUN11, "dossier-check");
if (existsSync(CACHE11)) {
  for (const f of readdirSync(CACHE11)) if (/^train-terms-v\d+-.*\.json$/.test(f)) copyFileSync(join(CACHE11, f), join(process.env.JH_DOSSIER_CHECK_CACHE, f));
}
const real = existsSync(join(RUN11, "gens", "gen-1", "dossier.md")) && (() => {
  try { return ftLeakReady(RUN11, { exam: EXAM11, generation: 1 }); } catch { return false; }
})();

// a stub check: a block that holds the placeholder WORD is a hit on the line that holds it
const stub = (word = "ZZLEAK") => (texts: Record<string, string>): FtLeakHit[] =>
  Object.entries(texts).flatMap(([path, t]) => t.split("\n").flatMap((l, i) => l.includes(word)
    ? [{ path, line: i + 1, kind: "first-time-dev" as const, task: "F1", terms: [word.toLowerCase()] }] : []));

test("ftLeakOn: on with first-time dev tasks only", { skip: examSkip(11) }, () => {
  assert.equal(ftLeakOn({ first_time: { dev: ["x"] } }), true);
  assert.equal(ftLeakOn({ first_time: { dev: [] } }), false);
  assert.equal(ftLeakOn({}), false);
  assert.equal(ftLeakOn(JSON.parse(readFileSync(EXAM11, "utf8"))), true);
});

/** A fixture run dir: a seed, and rounds whose nights ran (night.json) with live train shift logs; a first-time dev task
 * whose title the train log holds (so a cached or restored train set is visibly the allow-set). */
function ftRun(rounds: string[] = ["g0-a"]): { run: string; exam: string; tasks: string } {
  const t = mkdtempSync(join(tmpdir(), "jh-ftready-"));
  const tasks = join(t, "tasks");
  mkdirSync(join(tasks, "kit"), { recursive: true });
  mkdirSync(join(tasks, "TX1"));
  writeFileSync(join(tasks, "TX1", "task.json"), JSON.stringify({ title: "Seat the copper ferrule in the gasket groove" }));
  writeFileSync(join(tasks, "TX1", "routine.py"), "pass\n");
  const exam = join(t, "exam.json");
  writeFileSync(exam, JSON.stringify({ first_time: { dev: ["TX1"] }, graduated: { tasks: {} } }));
  const run = join(t, "run");
  mkdirSync(join(run, "seed"), { recursive: true });
  writeFileSync(join(run, "seed", "SKILL.md"), "Look first.\n");
  for (const r of rounds) {
    const n = join(run, "rounds", r, "night");
    mkdirSync(join(n, "workspace", "shiftlogs", "WO-1"), { recursive: true });
    writeFileSync(join(n, "workspace", "shiftlogs", "WO-1", "shift.log"), "WO-1: seat the copper ferrule in the gasket groove; done\n");
    mkdirSync(join(n, "train"));
    writeFileSync(join(n, "train", "trainset.json"), "{}");
    writeFileSync(join(n, "night.json"), JSON.stringify({ workspace: { files: 1 } }));
  }
  return { run, exam, tasks };
}
/** The tier-A prune (era2/disk/l11-prune.md): every round's night/workspace and night/train go, night.json stays. */
const prune = (run: string): void => {
  for (const r of readdirSync(join(run, "rounds"))) {
    rmSync(join(run, "rounds", r, "night", "workspace"), { recursive: true, force: true });
    rmSync(join(run, "rounds", r, "night", "train"), { recursive: true, force: true });
  }
};
const stderrOf = (f: () => unknown): { value: unknown; err: string } => {
  const lines: string[] = [];
  const e = console.error;
  console.error = (...a: unknown[]) => { lines.push(a.map(String).join(" ")); };
  try { return { value: f(), err: lines.join("\n") }; } finally { console.error = e; }
};
const RESTORE = /aws s3 sync s3:\/\/example-jane-hegemon-archive\/runs\/<lineage>\/rounds\/ DIR\/rounds\/.*JH_DOSSIER_CHECK_TRAINLOGS=DIR/s;

test("ftLeakReady (a): no round has had a night yet -> off, said on stderr, not remembered; generation >= 1 -> throws", () => {
  const { run, exam } = ftRun([]);
  const off = stderrOf(() => ftLeakReady(run, { exam }));
  assert.equal(off.value, false);
  assert.match(off.err, /D133: no round under .* has had a night yet \(no night\/night\.json\): the first-time leak check is OFF/);
  assert.equal(stderrOf(() => ftLeakReady(null)).value, false);
  // a round with a night arrives: on (off was not remembered)
  const { run: later } = ftRun(["g0-a"]);
  cpSync(join(later, "rounds"), join(run, "rounds"), { recursive: true });
  assert.equal(ftLeakReady(run, { exam }), true);
  // generation >= 1: "nothing yet" is impossible, so it is an error, never off
  const { run: none } = ftRun([]);
  assert.throws(() => ftLeakReady(none, { exam, generation: 1 }),
    /D133: the first-time leak check cannot be turned on for the generation 1 dossier or lint \(no round under .* has had a night/);
  assert.throws(() => ftLeakReady(null, { exam, generation: 2 }), /generation 2 dossier or lint \(no run dir\)/);
  // the pack-object harnesses (pack/test/*-pack.ts) drive fixture run dirs at generation >= 1: there "no night" is off,
  // as at generation 0; a round with a night whose train set is found nowhere still throws
  const pruned = ftRun(["g0-a"]);
  prune(pruned.run);
  _ftLeakFixtureRuns(true);
  try {
    const fx = stderrOf(() => ftLeakReady(none, { exam, generation: 1 }));
    assert.equal(fx.value, false);
    assert.match(fx.err, /the first-time leak check is OFF/);
    assert.throws(() => ftLeakReady(pruned.run, { exam, generation: 1 }), RESTORE);
  } finally {
    _ftLeakFixtureRuns(false);
  }
  assert.throws(() => ftLeakReady(none, { exam, generation: 1 }), /cannot be turned on for the generation 1/);
});

test("ftLeakReady (b): nights + live train shift logs -> on (generation 0 and >= 1); a missing run dir or seed throws", () => {
  const { run, exam } = ftRun(["g0-a", "g1-b"]);
  assert.equal(ftLeakReady(run, { exam, generation: 1 }), true);
  assert.equal(ftLeakReady(run, { exam }), true);
  assert.throws(() => ftLeakReady(join(run, "nope"), { exam }), /D133: the first-time leak check cannot find its allow-set .*not a directory/);
  const noSeed = ftRun(["g0-a"]);
  rmSync(join(noSeed.run, "seed"), { recursive: true });
  assert.throws(() => ftLeakReady(noSeed.run, { exam }), /has nights but no seed/);
});

test("ftLeakReady (c): nights + logs pruned + the run's v3 term cache -> on, the sets found in the cache", () => {
  const { run, exam, tasks } = ftRun(["g0-a", "g1-b"]);
  const prev = process.env.JH_TASKS_DIR;
  process.env.JH_TASKS_DIR = tasks;
  try {
    // a check while the logs are live caches each round's set (as lineage 11's did before its prune)
    assert.deepEqual(ftLeakCheck({ x: "nothing here" }, { exam, runDir: run }), []);
    prune(run);
    assert.equal(ftLeakReady(run, { exam, generation: 1 }), true);
    // the check itself reads the sets from the cache: the train log's words are still allowed
    assert.deepEqual(ftLeakCheck({ x: "seat the copper ferrule in the gasket groove" }, { exam, runDir: run }), []);
  } finally {
    if (prev === undefined) delete process.env.JH_TASKS_DIR; else process.env.JH_TASKS_DIR = prev;
  }
});

test("ftLeakReady (d): nights + logs pruned + no cache -> throws with the restore command, never off", () => {
  const { run, exam } = ftRun(["g0-a", "g1-b"]);
  prune(run);
  assert.throws(() => ftLeakReady(run, { exam }), (e: Error) => /D133: the first-time leak check cannot find its allow-set/.test(e.message)
    && /2 of 2 round\(s\) .* had a night but their train shift logs are gone/.test(e.message) && RESTORE.test(e.message));
  // a restored copy (JH_DOSSIER_CHECK_TRAINLOGS) is found
  const { run: copy } = ftRun(["g0-a", "g1-b"]);
  process.env.JH_DOSSIER_CHECK_TRAINLOGS = copy;
  try {
    assert.equal(ftLeakReady(run, { exam }), true);
  } finally {
    delete process.env.JH_DOSSIER_CHECK_TRAINLOGS;
  }
});

test("ftLeakReady (e): generation >= 1 with (d) -> throws with the restore command", () => {
  const { run, exam } = ftRun(["g0-a"]);
  prune(run);
  for (const generation of [1, 2]) {
    assert.throws(() => ftLeakReady(run, { exam, generation }), (e: Error) =>
      /D133: the first-time leak check cannot find its allow-set/.test(e.message) && RESTORE.test(e.message));
  }
  if (real) assert.equal(ftLeakReady(RUN11, { exam: EXAM11, generation: 2 }), true);
});

test("textBlocks: blank lines split, a fenced block stays one block", () => {
  const lines = ["", "## A", "one", "", "```diff", "+x", "", "+y", "```", "", "two"];
  assert.deepEqual(textBlocks(lines), [[1, 3], [4, 9], [10, 11]]);
});

test("ftLeakGuard: off or clean = the pieces joined unchanged", () => {
  const pieces: ["lab" | "cands", string][] = [["lab", "## A\nx"], ["cands", "\n\n## B\ny\n"]];
  assert.equal(ftLeakGuard(pieces, { on: false, exam: "e" }), "## A\nx\n\n## B\ny\n");
  assert.equal(ftLeakGuard(pieces, { on: true, exam: "e", check: stub() }), "## A\nx\n\n## B\ny\n");
});

test("ftLeakGuard: a hit in the lab's own text stops the pack, without quoting the words", () => {
  assert.throws(() => ftLeakGuard([["lab", "\n## Lab diagnoses\n\n- a line with ZZLEAK in it\n"], ["cands", "\nok\n"]],
    { on: true, exam: "e", check: stub() }), (e: Error) => /D133: the dossier names a first-time task's situation/.test(e.message)
    && /Lab diagnoses/.test(e.message) && !/ZZLEAK|zzleak/.test(e.message));
});

test("ftLeakGuard: a hit in the champion's files stops the pack", () => {
  assert.throws(() => ftLeakGuard([["lab", "ok"]], { on: true, exam: "e", check: stub(), extra: { "skills/x.md": "a\nZZLEAK\n" } }),
    /D133: .*skills\/x\.md line 2/);
});

test("ftLeakGuard: a hit in an earlier candidate's own words leaves that block out, the rest stays", () => {
  const cands = "\n## Component ledger\n\nintro\n\n#### l11/g1/x/crystallizer-skill\n```diff\n+ok\n\n+ZZLEAK here\n```\n\nafter";
  const out = ftLeakGuard([["lab", "## A\nx"], ["cands", cands]], { on: true, exam: "e", check: stub() });
  assert.equal(out, `## A\nx\n## Component ledger\n\nintro\n\n${FT_LEFT_OUT}\n\nafter`);
});

test("ftLeakLint: the changed files, label and rationale; the problem names places, never the words", () => {
  const champion = { "skills/a.md": "same ZZLEAK", "skills/b.md": "old" };
  assert.deepEqual(ftLeakLint({ "skills/a.md": "same ZZLEAK", "skills/b.md": "new" }, champion, { label: "l", rationale: "r" },
    { exam: "e", check: stub() }), []);
  const p = ftLeakLint({ "skills/b.md": "new\nZZLEAK" }, champion, { label: "l", rationale: "why\nZZLEAK" }, { exam: "e", check: stub() });
  assert.equal(p.length, 1);
  assert.match(p[0], /D133: the candidate names a first-time task's situation \(skills\/b\.md line 2, its rationale \(line 2\)\)/);
  assert.match(p[0], /rewrite every line named above completely, in different words/);   // a chance match can be repaired
  assert.match(p[0], /the matched words are never shown/);
  assert.ok(!/ZZLEAK|zzleak/.test(p[0]));
});

test("the champion's last night (Jane's night report) is its own piece: the dossier emits NIGHT_HEAD before it", async () => {
  const run = mkdtempSync(join(tmpdir(), "jh-ftnight-"));
  mkdirSync(join(run, "rounds", "g0-x", "night"), { recursive: true });
  writeFileSync(join(run, "rounds", "g0-x", "round.json"), JSON.stringify({ night: { shipped: true } }));
  writeFileSync(join(run, "rounds", "g0-x", "night", "report.md"), "# Night report\n\nJane's words ZZLEAK\n");
  const text = await _internal.dossier({ generation: 1, domain: {} as never, champion: { id: "g0-x", label: "seed", dir: run, files: {} },
    championRuns: [], memory: [], runDir: run });
  const cut = text.indexOf(NIGHT_HEAD);
  assert.ok(cut > 0);
  assert.ok(text.slice(cut).includes("ZZLEAK") && !text.slice(0, cut).includes("ZZLEAK"));
  // as the pack splits it: the report's block is left out, the pack does not stop
  const out = ftLeakGuard([["lab", text.slice(0, cut)], ["cands", text.slice(cut)]], { on: true, exam: "e", check: stub() });
  assert.ok(out.includes(FT_LEFT_OUT) && !out.includes("ZZLEAK"));
  assert.ok(!text.includes("Dev failures by kind"));
});

const files = (dir: string): Record<string, string> => {
  const out: Record<string, string> = {};
  const walk = (d: string) => {
    for (const f of readdirSync(d)) {
      const p = join(d, f);
      if (statSync(p).isDirectory()) walk(p);
      else if (f !== "candidate.json") out[relative(dir, p)] = readFileSync(p, "utf8");
    }
  };
  walk(dir);
  return out;
};

test("real check, lineage 11: the gen-1 dossier stops the pack at the leak; the fixed diagnosis passes", { skip: examSkip(11) || !real }, () => {
  const opts = { on: true, exam: EXAM11, runDir: RUN11 };
  const gen1 = readFileSync(join(RUN11, "gens", "gen-1", "dossier.md"), "utf8");
  const hits = ftLeakCheck({ dossier: gen1 }, opts);
  assert.deepEqual([...new Set(hits.map((h) => h.line))].sort((a, b) => a - b), [1291, 1292]);
  assert.throws(() => ftLeakGuard([["lab", gen1]], opts), /D133: the dossier names a first-time task's situation/);
  const diag = readFileSync(DIAG, "utf8");
  assert.equal(ftLeakGuard([["lab", diag]], opts), diag);
});

test("real check, lineage 11: the lint refuses the voided and the deferred candidate, passes the null", { skip: examSkip(11) || !real }, () => {
  const seed = files(join(RUN11, "seed"));
  const cands = join(RUN11, "gens", "gen-1", "cands");
  const opts = { exam: EXAM11, runDir: RUN11 };
  for (const id of ["g1-189d7ae3b18e99b4", "g1-b8535f681b537c21"]) {
    const meta = JSON.parse(readFileSync(join(cands, id, "candidate.json"), "utf8")) as { label: string; rationale: string };
    const p = ftLeakLint(files(join(cands, id)), seed, meta, opts);
    assert.equal(p.length, 1, id);
    assert.match(p[0], /skills\/crystallizer\/SKILL\.md line/);
    assert.ok(!/quarter|label down|across/i.test(p[0]), "the problem quotes the words");
  }
  const nul = JSON.parse(readFileSync(join(cands, "g1-9df0f27eba88b39c", "candidate.json"), "utf8")) as { label: string; rationale: string };
  assert.deepEqual(ftLeakLint(files(join(cands, "g1-9df0f27eba88b39c")), seed, nul, opts), []);
});
