// D78: a candidate's start library (exam key `start_library`, lineage 4+). The key freezes stage/startlib.py into the
// exam digest; without it (lineages 2-3) the frozen set, the harness domain and every digest are what they were.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { frozenFiles, harnessFiles, HARNESS_FILES, REPO, startLibraryFiles, startLibraryOn } from "../pack.ts";

const exam = (n: number) => JSON.parse(readFileSync(join(REPO, "pack", "exams", `lineage-${n}.json`), "utf8"));
const noKey = (n: number) => { const { start_library: _s, ...e } = exam(n); return e; };
const STARTLIB = join(REPO, "stage/startlib.py");

test("D78: lineage 4 pre-registers the key exactly as D78 says; lineages 2-3 have none", () => {
  const k = exam(4).start_library;
  assert.deepEqual(Object.keys(k).sort(), ["choices", "required"]);
  assert.deepEqual(k.required, { choice: "hybrid-rs", gen: 1 });
  assert.deepEqual(Object.keys(k.choices), ["hybrid-rs"]);
  assert.equal(k.choices["hybrid-rs"].library, "hybrid-rs");
  assert.match(k.choices["hybrid-rs"].library_sha, /^([0-9a-f]{16})?$/);
  for (const n of [2, 3]) {
    assert.equal(exam(n).start_library, undefined, `lineage ${n}`);
    assert.equal(startLibraryOn(exam(n)), false);
    assert.deepEqual(startLibraryFiles(exam(n)), []);
  }
});

test("D78: no key, no change: lineages 2-3 freeze exactly what they did; the key adds stage/startlib.py", () => {
  for (const n of [2, 3]) {
    assert.ok(!frozenFiles(exam(n), "/lab").includes(STARTLIB), `lineage ${n}`);
    assert.deepEqual(frozenFiles(exam(n), "/lab"), frozenFiles(noKey(n), "/lab"));
  }
  for (const n of [3, 4]) {
    const before = frozenFiles(noKey(n), "/lab");
    const after = frozenFiles({ ...noKey(n), start_library: exam(4).start_library }, "/lab");
    assert.deepEqual([...after].sort(), [...before, STARTLIB].sort(), `lineage ${n}`);
  }
  assert.ok(frozenFiles(exam(4), "/lab").includes(STARTLIB));
});

// The core's exam digest of lineage 3 (digest_paths relative: checkout-independent) as it runs now. It hashes the lab
// tree's frozen files too, so it is checked only where that tree is (the devbox; not CI).
test("D78: lineage 3's exam digest is unchanged (e25720155a3f6551)", { skip: !existsSync(`/data/jane-hegemon/lab/${exam(3).lab_commit}`) }, () => {
  const core = join(realpathSync(join(REPO, "..", "hegemon")), "core", "cli.ts");   // the cli runs only by its real path
  const out = execFileSync(process.execPath, [core, "domains", "--pack", join(REPO, "pack")], {
    env: { ...process.env, NODE_TEST_CONTEXT: "", JH_EXAM: join(REPO, "pack", "exams", "lineage-3.json") }, timeout: 120_000, encoding: "utf8",
  });
  assert.equal((/exam ([0-9a-f]{16})/.exec(out) ?? [])[1], "e25720155a3f6551");
});

test("D78: the harness domain of lineages 2-3 is the four files, unchanged", () => {
  for (const n of [2, 3]) assert.deepEqual(harnessFiles(exam(n)), HARNESS_FILES);
});
