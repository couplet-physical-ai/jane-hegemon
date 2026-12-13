// node --test pack/test/novelty.test.ts  (D51: generations worth running; Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { _resetNoveltyDraft, changeSet, libraryDossier, libraryErrorFiles, libraryErrorsDossier, libraryStructure, examLineage, layerOf, noveltyDossier, noveltyLint, noveltyOn, noveltyProblems, priorCandidates } from "../pack.ts";

const champ = {
  "skills/realtime/SKILL.md": "# realtime\nRead the frames.\nDecide.\n",
  "skills/crystallizer/SKILL.md": "# night\nMine the day.\nWrite the library.\nRehearse.\n",
  "settings.json": '{\n "escalation": {\n  "escalate_below": 0.55\n }\n}\n',
  "skills/crystallizer/recipe.json": '{\n "max_rehearsals": 3\n}\n',
};
const night = (extra: string) => ({ "skills/crystallizer/SKILL.md": `${champ["skills/crystallizer/SKILL.md"]}${extra}` });
const day = (extra: string) => ({ "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}${extra}`, "settings.json": '{\n "escalation": {\n  "escalate_below": 0.9\n }\n}\n' });
const learned = "Train a small vision checker on every train frame of the day.\nUse it before Jev.\nKeep the band.\n";

test("gating: lineage 3 on, lineages 1-2 off", () => {
  assert.equal(examLineage("/x/pack/exams/lineage-3.json"), 3);
  assert.equal(examLineage("/x/pack/exam.json"), null);
  assert.equal(noveltyOn("/x/pack/exams/lineage-2.json"), false);
  assert.equal(noveltyOn("/x/pack/exam.json"), false);
  assert.equal(noveltyOn("/x/pack/exams/lineage-3.json"), true);
  assert.equal(noveltyOn("/x/pack/exams/lineage-4.json"), true);
});

test("change sets and layers", () => {
  assert.equal(layerOf(changeSet(night(learned), champ)), "night");
  assert.equal(layerOf(changeSet(day("Ask when the same failure repeats.\n"), champ)), "day");
  assert.equal(changeSet({ "settings.json": champ["settings.json"] }, champ).size, 0);
});

test("knob-only, nothing-changed and near-duplicates of earlier candidates are rejected; a new mechanism passes", () => {
  assert.match(noveltyProblems({ "skills/crystallizer/recipe.json": '{\n "max_rehearsals": 4\n}\n' }, champ, []).join(), /JSON-knob-only/);
  assert.match(noveltyProblems({ "settings.json": champ["settings.json"] }, champ, []).join(), /changes nothing/);
  const prior = [{ id: "g1-a", label: "learned-checker", lineage: "lineage-2", gen: 1, files: { ...champ, ...night(learned) }, base: champ }];
  assert.match(noveltyProblems(night(`${learned}Also log it.\n`), champ, prior).join(), /near-duplicate of an earlier candidate "learned-checker" \(lineage-2 gen 1/);
  assert.deepEqual(noveltyProblems(night("Cluster the lost orders by the failing stage.\nWrite one recovery per cluster.\nRehearse those first.\n"), champ, prior), []);
});

test("one draft: a near-duplicate slot and a third same-layer slot go back for repair; the repaired slot passes", () => {
  _resetNoveltyDraft();
  const t = 1_000_000;
  assert.deepEqual(noveltyLint(night(learned), champ, () => [], t), []);
  assert.match(noveltyLint(night(learned), champ, () => [], t + 1).join(), /near-duplicate of this generation's candidate #1/);
  assert.deepEqual(noveltyLint(night("Cluster the lost orders by the failing stage.\nWrite one recovery per cluster.\nRehearse those first.\n"), champ, () => [], t + 2), []);
  assert.match(noveltyLint(night("Rehearse only the orders the new code touches.\nShip on two clean wins.\nReport the rest.\n"), champ, () => [], t + 3).join(), /already all night-side; this one must change the day/);
  assert.deepEqual(noveltyLint(day("When the same failure repeats, ask Jane before retrying.\nName the frame that decided.\n"), champ, () => [], t + 4), []);
  // a new draft (30 min later) starts a new set
  assert.deepEqual(noveltyLint(night(learned), champ, () => [], t + 31 * 60 * 1000), []);
});

test("prior candidates come from lineage run dirs (seed as base, verdicts from state.json); the dossier lists them with the MDE", () => {
  const root = mkdtempSync(join(tmpdir(), "jh-novelty-"));
  const put = (dir: string, files: Record<string, string>) => {
    for (const [p, t] of Object.entries(files)) {
      mkdirSync(join(dir, p, ".."), { recursive: true });
      writeFileSync(join(dir, p), t);
    }
  };
  put(join(root, "lineage-2", "seed"), champ);
  const c = join(root, "lineage-2", "gens", "gen-1", "cands", "g1-x");
  put(c, { ...champ, ...night(learned) });
  writeFileSync(join(c, "candidate.json"), JSON.stringify({ id: "g1-x", label: "learned-checker" }));
  writeFileSync(join(root, "lineage-2", "state.json"), JSON.stringify({ memory: [{ id: "g1-x", verdict: "kept champion", delta: -0.01 }] }));
  put(join(root, "smoke-l3", "gens", "gen-1", "cands", "g1-y"), champ);   // not a lineage
  const prior = priorCandidates(root);
  assert.equal(prior.length, 1);
  assert.equal(prior[0].verdict, "kept champion");
  const text = noveltyDossier({ first_time: { plan: { se_k: 0.0111, se_f: 0.0253 } } } as never, prior, champ).join("\n");
  assert.match(text, /ΔK ≈ 0\.031/);
  assert.match(text, /ΔF ≈ 0\.071/);
  assert.match(text, /\| learned-checker \| 2, 1 \| night \| 3 \| kept champion \(Δ -0\.010\) \|/);
  assert.ok(!/T\d{3}/.test(text));
});

test("library structure: task gates, work-id gates, stacked classes and swallowed errors, from the sources", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-libst-"));
  mkdirSync(join(d, "library"));
  writeFileSync(join(d, "library", "r1.py"), [
    "class R1(Library):", "    def accept(self, wid, reason):", '        if wid not in ("A.x", "B.x"):', "            return None",
    "    def decide(self, task, verdict):", '        if task != "P4a":', "            return None", "        try:", "            pass",
    "        except Exception:", "            return None", "        try:", "            x = 1", "        except Exception as e:", "            log(e)",
  ].join("\n"));
  writeFileSync(join(d, "library", "r2.py"), "class R2(R1):\n    pass\n");
  writeFileSync(join(d, "library", "test_r1.py"), 'if task != "Q":\n    pass\n');
  const st = libraryStructure(d);
  assert.ok(st);
  assert.deepEqual(st.files, ["r1.py", "r2.py"]);
  assert.deepEqual(st.classes, ["R1(Library)", "R2(R1)"]);
  assert.equal(st.taskGates.length, 1);
  assert.match(st.taskGates[0], /r1\.py:6 decide: task != "P4a"/);
  assert.match(st.workIdGates[0], /accept: answers 2 named work ids only/);
  assert.equal(st.broadExcepts, 2);
  assert.equal(st.swallowing, 1);
  const text = libraryDossier(st).join("\n");
  assert.match(text, /task-agnostic library/);
  assert.match(text, /stacked by inheritance/);
  assert.deepEqual(libraryDossier(null), []);
  assert.deepEqual(libraryDossier(libraryStructure(join(d, "nope"))), []);
});

test("D56: a Rust library's structure: task names outside jl-tasks, check ids, _ arms, discarded errors, versioned units", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-rustlib-"));
  const w = (rel: string, text: string) => { mkdirSync(dirname(join(d, rel)), { recursive: true }); writeFileSync(join(d, rel), text); };
  w("rust/Cargo.toml", "[workspace]\n");
  w("rust/jl-skills/Cargo.toml", "[package]\n");
  w("rust/jl-skills/src/lib.rs", 'fn decide(task: &str) {\n    if task == "P4a" { return; }\n    match s {\n        _ => {}\n    }\n    let _ = f();\n}\nfn accept(id: &str) -> bool { id == "T1.recentre_iterate" }\n');
  w("rust/jl-tasks/p4a/Cargo.toml", "[package]\n");
  w("rust/jl-tasks/p4a/src/lib.rs", 'pub const NAME: &str = "P4a";\n');
  w("rust/jl-r1/Cargo.toml", "[package]\n");
  w("rust/jl-r1/src/lib.rs", "#[expect(clippy::too_many_lines, reason = \"one table\")]\nfn x() {}\n");
  w("rust/target/release/x.rs", 'fn y() { "P4a"; }\n');
  const st = libraryStructure(d);
  assert.ok(st);
  assert.equal(st.lang, "rust");
  assert.deepEqual(st.files, ["jl-r1", "jl-skills", "jl-tasks/p4a"]);
  assert.equal(st.taskGates.length, 1);
  assert.match(st.taskGates[0], /jl-skills\/src\/lib\.rs:2 decide: if task == "P4a"/);
  assert.equal(st.workIdGates.length, 1);
  assert.deepEqual(st.wildcardArms, ["jl-skills/src/lib.rs:4 decide: _ =>"]);
  assert.equal(st.swallowing, 1);
  assert.equal(st.allows, 1);
  assert.deepEqual(st.classes, ["jl-r1"]);
  const text = libraryDossier(st).join("\n");
  assert.match(text, /Rust, from its sources/);
  assert.match(text, /generic skill set/);
  assert.match(text, /Catch-all/);
});

test("library structure: the L2-off semantics of an unsure hold are stated when the library answers monitor / hold", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-libhold-"));
  mkdirSync(join(d, "library"));
  writeFileSync(join(d, "library", "r1.py"), "class R1(Library):\n    def monitor(self, frames):\n        pass\n    def hold(self, frames):\n        pass\n");
  const st = libraryStructure(d);
  assert.ok(st);
  assert.deepEqual(st.holdHooks, ["r1.py:2 monitor", "r1.py:4 hold"]);
  const text = libraryDossier(st).join("\n");
  assert.match(text, /even when the library marks it unsure/);
  assert.match(text, /unsure votes cost time/);
  const plain = mkdtempSync(join(tmpdir(), "jh-libhold0-"));
  mkdirSync(join(plain, "library"));
  writeFileSync(join(plain, "library", "r1.py"), "class R1(Library):\n    def decide(self, task):\n        pass\n");
  assert.doesNotMatch(libraryDossier(libraryStructure(plain)).join("\n"), /marks it unsure/);
});

test("D56: the dossier's library error counters: train (day) and dev arms only, per library; none without a count", () => {
  const d = mkdtempSync(join(tmpdir(), "jh-liberr-"));
  const arms = join(d, "rounds", "g1-x", "arms");
  mkdirSync(arms, { recursive: true });
  writeFileSync(join(d, "rounds", "g1-x", "round.json"), JSON.stringify({ library_in: "/l/r1-aaaa", library_out: "/l/r2-bbbb" }));
  const row = (t: number, k: Record<string, number>) => ({ valid: true, l1_errors: k, l1_errors_total: t });
  writeFileSync(join(arms, "day.json"), JSON.stringify([row(2, { panic: 2 }), row(0, {})]));
  writeFileSync(join(arms, "dev-off.json"), JSON.stringify([row(5, { checker_error: 4, panic: 1 })]));
  writeFileSync(join(arms, "g1-guard.json"), JSON.stringify([row(99, { panic: 99 })]));
  writeFileSync(join(arms, "rehearse-1-new.json"), JSON.stringify([row(7, { panic: 7 })]));
  const text = libraryErrorsDossier(d).join("\n");
  assert.match(text, /\| r1-aaaa \| train \| 2 \| 1 \| 2 \| 1\.00 \| panic 2 \|/);
  assert.match(text, /\| r2-bbbb \| dev \| 1 \| 1 \| 5 \| 5\.00 \| checker_error 4, panic 1 \|/);
  assert.doesNotMatch(text, /99|guard|rehearse/);
  const plain = mkdtempSync(join(tmpdir(), "jh-liberr0-"));
  mkdirSync(join(plain, "rounds", "g0", "arms"), { recursive: true });
  writeFileSync(join(plain, "rounds", "g0", "arms", "day.json"), JSON.stringify([{ valid: true }]));
  assert.deepEqual(libraryErrorsDossier(plain), []);
  assert.deepEqual(libraryErrorFiles({ night: {} }), []);
  assert.match(libraryErrorFiles({ night: { library: { lang: "rust" } } })[0], /floor\/liberrors\.py$/);
});
