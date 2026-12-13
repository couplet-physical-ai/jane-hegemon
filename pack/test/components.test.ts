// node --test pack/test/components.test.ts  (D62: combinations, not one-offs; Node >= 22.18, no deps)
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { buildLedger, candidateEffect, categoryOf, classify, combinationNeed, componentsDossier, declaredCombination, fileDiffs, gateKind, ledgerJson, ledgerMarkdown, promisingWhy } from "../components.ts";
import { _resetNoveltyDraft, COMBO_MISSES_MAX, componentsSection, draftCount, layerOf, changeSet, noveltyLint, noveltyProblems, priorCandidates } from "../pack.ts";

const champ = {
  "skills/realtime/SKILL.md": "# realtime\n\n## Moments\nRead the frames before you answer.\nDecide on the typed step.\n",
  "skills/crystallizer/SKILL.md": "# night\n\n## The procedure\nMine the day's shift logs first.\nWrite the library from the groups.\nRehearse the new library.\n",
  "settings.json": '{\n "escalation": {\n  "escalate_below": 0.55\n }\n}\n',
  "skills/crystallizer/recipe.json": '{\n "max_rehearsals": 3\n}\n',
};
const NIGHT_A = "## Hand checker from your own look\nLabel every logged pole frame yourself before fitting.\nFine-tune the last backbone block on the night machine.\nCheck the checker by order before any rehearsal.\n";
const NIGHT_C = "## Objects that moved\nWatch the ball and the boat positions from the routine's own perception.\nRe-find on all three cameras when the object is not where expected.\nRe-plan to the observed positions before the next attempt.\n";
const DAY_B = "When the same failure repeats, let a changing routine stand.\nAsk which step changes something real before answering.\nName the frame that decided it.\n";
const night = (extra: string) => ({ "skills/crystallizer/SKILL.md": `${champ["skills/crystallizer/SKILL.md"]}${extra}` });
const candA = { ...night(NIGHT_A), "skills/crystallizer/recipe.json": '{\n "max_rehearsals": 3,\n "backbone": "finetune-last"\n}\n' };
const candB = { "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}${DAY_B}`, "settings.json": '{\n "escalation": {\n  "escalate_below": 0.9\n }\n}\n' };
const candC = night(NIGHT_C);

type Row = { scenarioId: string; rep: number; runId: string; score: number; valid: boolean; part?: string; metrics?: Record<string, number> };
const rows = (scores: Record<string, number[]>, calls = 0, part = (s: string) => (/^T\d{3,4}\//.test(s) ? "first_time" : "known")): Row[] =>
  Object.entries(scores).flatMap(([s, xs]) => xs.map((x, rep) => ({ scenarioId: s, rep, runId: `${s}#${rep}`, score: x, valid: true, part: part(s),
    metrics: { llm_calls_on: calls, success_on: x } })));

function put(dir: string, files: Record<string, string>): void {
  for (const [p, t] of Object.entries(files)) {
    mkdirSync(join(dir, p, ".."), { recursive: true });
    writeFileSync(join(dir, p), t);
  }
}

/** lineage-3 with three measured gen-1 candidates: A (night + recipe, ΔK +0.010, ΔF -0.02), B (day, ΔK -0.02 but the
 * person category +0.25 on 8 cells), C (night, regression gate failed); first-time runs in every arm. */
function fixture(): string {
  const root = mkdtempSync(join(tmpdir(), "jh-combos-"));
  const run = join(root, "lineage-3");
  put(join(run, "seed"), champ);
  const ids = { A: "g1-aaaaaaaa", B: "g1-bbbbbbbb", C: "g1-cccccccc" };
  const labels = { A: "hand-checker-from-own-audit", B: "let-a-changing-routine-stand", C: "watch-the-objects" };
  const files = { A: candA, B: candB, C: candC };
  for (const k of ["A", "B", "C"] as const) {
    const d = join(run, "gens", "gen-1", "cands", ids[k]);
    put(d, { ...champ, ...files[k] });
    writeFileSync(join(d, "candidate.json"), JSON.stringify({ id: ids[k], label: labels[k], rationale: "x" }));
    put(join(run, "rounds", ids[k]), { "round.json": JSON.stringify({ nights: [{ shipped: k !== "B" }, { shipped: false }] }) });
  }
  const champScores = { "P4a/v2:hand_steal_relocate/reg": [0, 0, 0, 0], "P4a/v2:hand_steal_relocate/hard": [0, 0, 0, 0], "P4a/nominal/reg": [1, 1, 1, 1], "T302/nominal/reg": [0, 1, 0, 1] };
  put(join(run, "evals"), {
    "g0-dev.json": JSON.stringify(rows(champScores, 1)),
    [`g1-${ids.A}-dev.json`]: JSON.stringify(rows({ ...champScores, "T302/nominal/reg": [1, 1, 1, 1] }, 1)),
    [`g1-${ids.B}-dev.json`]: JSON.stringify(rows({ ...champScores, "P4a/v2:hand_steal_relocate/reg": [1, 1, 0, 0], "P4a/v2:hand_steal_relocate/hard": [1, 0, 0, 0] }, 2)),
    [`g1-${ids.C}-dev.json`]: JSON.stringify(rows(champScores, 1)),
  });
  const cmp = (dk: number, df: number, lowerK = -0.02) => ({
    objective: { delta: (dk + df) / 2, ci90: [-0.03, 0.03], lower: -0.02 },
    parts: { known: { delta: dk, ci90: [lowerK - 0.01, dk + 0.02], lower: lowerK }, first_time: { delta: df, ci90: [-0.1, 0.1], lower: -0.08 } },
  });
  put(join(run, "gens", "gen-1"), {
    "record.json": JSON.stringify({
      gen: 1, championBefore: "g0-jane-harness-seed", winner: null, guard: null,
      candidates: [
        { id: ids.A, label: labels.A, compare: cmp(0.01, -0.02), gate: ["objective lower bound -0.02 <= 0"], passed: false },
        { id: ids.B, label: labels.B, compare: cmp(-0.02, -0.01), gate: ["first-time: LLM calls/shift 2.00 > 1.00 x 1.25 + 0.5"], passed: false },
        { id: ids.C, label: labels.C, compare: cmp(0.02, 0.01), gate: ["regression: net 3 lost (3 lost, 0 won) of 28 paired cell-nights on the 14 regression scenarios > 1 allowed (1 per 28) lost in P4a/v1:friction_low/reg"], passed: false },
      ],
    }),
  });
  writeFileSync(join(run, "state.json"), JSON.stringify({ memory: [
    { id: ids.A, verdict: "not promoted", delta: -0.005 }, { id: ids.B, verdict: "not promoted", delta: -0.015 }, { id: ids.C, verdict: "not promoted", delta: 0.015 },
  ] }));
  return root;
}

test("categories, gate kinds and file diffs", () => {
  assert.equal(categoryOf("P4a/v2:hand_steal_relocate/reg"), "person");
  assert.equal(categoryOf("P4a/v1:pose_far/hard"), "moved/reach");
  assert.equal(categoryOf("P4a/nominal/reg"), "nominal");
  assert.equal(gateKind("objective lower bound -0.02 <= 0"), null);
  assert.equal(gateKind("first-time: LLM calls/shift 2.00 > 1.00 x 1.25 + 0.5"), "first-time LLM calls");
  assert.equal(gateKind("regression: net 3 lost in P4a/v1:x/reg"), "regression");
  assert.equal(gateKind("part first_time lower bound -0.09 <= -0.0649 (delta -0.02)"), "F non-inferiority");
  const d = fileDiffs(candA, champ);
  assert.deepEqual(d.map((x) => x.file), ["skills/crystallizer/SKILL.md", "skills/crystallizer/recipe.json"]);
  assert.deepEqual(d[1].adds, ['backbone="finetune-last"']);
  assert.deepEqual(d[0].sections, ["Hand checker from your own look"]);
});

test("the ledger: one component per changed file, the bundle's effect, promising by the D62 rule; first-time runs never in a category", () => {
  const root = fixture();
  const led = buildLedger(priorCandidates(root), root);
  assert.deepEqual(led.components.map((c) => c.id), [
    "l3/g1/hand-checker-from-own-audit/crystallizer-skill", "l3/g1/hand-checker-from-own-audit/recipe",
    "l3/g1/let-a-changing-routine-stand/settings", "l3/g1/let-a-changing-routine-stand/realtime-skill",
    "l3/g1/watch-the-objects/crystallizer-skill",
  ]);
  const by = Object.fromEntries(led.components.map((c) => [c.id.split("/").slice(2).join("/"), c]));
  const a = by["hand-checker-from-own-audit/crystallizer-skill"];
  assert.equal(a.effect.status, "measured");
  assert.equal(a.effect.dK, 0.01);
  assert.equal(a.effect.dF, -0.02);
  assert.deepEqual(a.effect.nights, [true, false]);
  assert.deepEqual(a.bundle, ["l3/g1/hand-checker-from-own-audit/recipe"]);
  assert.deepEqual(a.tags, ["learned-model"]);
  assert.match(a.promising ?? "", /ΔK \+0\.010/);
  // B: K and F down, but the person category up 0.375 on 8 paired cells; first-time cells (T302) are never a category
  const b = by["let-a-changing-routine-stand/realtime-skill"];
  assert.equal(b.layer, "day");
  assert.deepEqual(Object.keys(b.effect.categories ?? {}).sort(), ["nominal", "person"]);
  assert.equal(b.effect.categories?.person.n, 8);
  assert.equal(b.effect.dCalls, 1);
  assert.match(b.promising ?? "", /person \+0\.38/);
  assert.deepEqual(b.effect.gates, ["first-time LLM calls"]);
  // C: positive, but the regression gate failed: not promising
  const c = by["watch-the-objects/crystallizer-skill"];
  assert.equal(c.effect.regressionFailed, true);
  assert.equal(c.promising, null);
  assert.equal(promisingWhy({ status: "measured", dK: 0.02, guardFailed: true }), null);
  assert.equal(promisingWhy({ status: "screened" }), null);
  const json = ledgerJson(led, "T");
  assert.ok(!/T302|lost in|friction_low/.test(json), "no first-time task and no raw gate text in components.json");
  assert.equal(JSON.parse(json).totals.promising, 4);
  assert.match(ledgerMarkdown(led, "T"), /5 components from 3 candidates; 4 promising/);
});

test("classify: a combination of components from two candidates, an ablation of a bundle, a re-run, a removal from the champion", () => {
  const root = fixture();
  const led = buildLedger(priorCandidates(root), root);
  const combo = { ...night(NIGHT_A), "skills/realtime/SKILL.md": candB["skills/realtime/SKILL.md"], "settings.json": candB["settings.json"] };
  const cls = classify(combo, champ, led.components);
  assert.equal(cls.kind, "combination");
  assert.deepEqual(cls.components.sort(), ["l3/g1/hand-checker-from-own-audit/crystallizer-skill", "l3/g1/let-a-changing-routine-stand/realtime-skill", "l3/g1/let-a-changing-routine-stand/settings"]);
  assert.equal(layerOf(changeSet(combo, champ)), "both");
  // A without its recipe knob: an ablation of A's bundle
  const abl = classify(night(NIGHT_A), champ, led.components);
  assert.equal(abl.kind, "ablation");
  assert.equal(abl.of, "g1-aaaaaaaa");
  // exactly A again: a re-run, not novel
  assert.equal(classify(candA, champ, led.components).kind, "new");
  // a combination with a little glue is still one; a new mechanism with one borrowed line is not
  const glued = { ...combo, "skills/crystallizer/SKILL.md": `${combo["skills/crystallizer/SKILL.md"]}Keep the hand checker and the changing routine together.\n` };
  assert.equal(classify(glued, champ, led.components).kind, "combination");
  const fresh = night("## Something else\nCluster the lost orders by the failing stage first.\nWrite one recovery per cluster tonight.\nRehearse those clusters before the whole set.\nLabel every logged pole frame yourself before fitting.\n");
  assert.equal(classify(fresh, champ, led.components).kind, "new");
  // a promoted combination in the champion: taking one component out is an ablation
  const champAB = { ...champ, ...combo };
  const minusB = { "skills/realtime/SKILL.md": champ["skills/realtime/SKILL.md"], "settings.json": champ["settings.json"] };
  const rm = classify(minusB, champAB, led.components);
  assert.equal(rm.kind, "new", "removing a whole candidate (two components) is not one component");
  const minusDay = { "skills/realtime/SKILL.md": champ["skills/realtime/SKILL.md"] };
  const rm1 = classify(minusDay, champAB, led.components);
  assert.equal(rm1.kind, "ablation");
  assert.deepEqual(rm1.removed, ["l3/g1/let-a-changing-routine-stand/realtime-skill"]);
});

test("D51 + D62 lint: a combination and an ablation are novel; one combination a generation when >= 2 promising components exist", () => {
  const root = fixture();
  const led = buildLedger(priorCandidates(root), root);
  const prior = () => priorCandidates(root);
  const combo = { ...night(NIGHT_A), "skills/realtime/SKILL.md": candB["skills/realtime/SKILL.md"], "settings.json": candB["settings.json"] };
  // without the ledger (D51 alone) the combination is a near-duplicate of A
  assert.match(noveltyProblems(combo, champ, prior()).join(), /near-duplicate of an earlier candidate/);
  _resetNoveltyDraft();
  const t = 5_000_000;
  const opts = { ledger: () => led, count: 3 };
  assert.deepEqual(noveltyLint(combo, champ, prior, t, opts), []);
  // this generation's combination minus one component: a paired ablation in the same draft
  const ablate = { ...night(NIGHT_A), "skills/realtime/SKILL.md": candB["skills/realtime/SKILL.md"] };
  assert.deepEqual(noveltyLint(ablate, champ, prior, t + 1, opts), []);
  // a new day mechanism: fine (a combination is already in)
  assert.deepEqual(noveltyLint({ "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}Count the bins before you pick.\nSay the count in the shift summary.\nAsk again after a dropped ball.\n` }, champ, prior, t + 2, opts), []);
  // a fresh draft with no combination: the last slot is sent back with the requirement and the promising list
  _resetNoveltyDraft();
  const t2 = t + 60 * 60 * 1000;
  const n1 = night("## Mining\nGroup the lost orders by the failing stage first.\nWrite one recovery per group tonight.\nRehearse the groups before the whole set.\n");
  const d1 = { "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}Count the bins before you pick.\nSay the count in the shift summary.\nAsk again after a dropped ball.\n`, "settings.json": candB["settings.json"] };
  assert.deepEqual(noveltyLint(n1, champ, prior, t2, opts), []);
  assert.deepEqual(noveltyLint(d1, champ, prior, t2 + 1, opts), []);
  const third = night("## Ship rule\nShip only the groups whose own rehearsal won.\nKeep the rest for the next night.\nSay which in the report.\n");
  const msg = noveltyLint(third, champ, prior, t2 + 2, opts).join();
  assert.match(msg, /D62: this generation needs one combination candidate: 4 promising components from 2 earlier candidates/);
  assert.match(msg, /l3\/g1\/hand-checker-from-own-audit\/crystallizer-skill/);
  assert.ok(!/watch-the-objects/.test(msg), "a regression-gate failure is never promising");
  // repaired as a combination: accepted
  assert.deepEqual(noveltyLint(combo, champ, prior, t2 + 3, opts), []);
  // fewer than two promising candidates: no requirement
  _resetNoveltyDraft();
  const one = { ...led, components: led.components.map((c) => (c.candidate === "g1-bbbbbbbb" ? { ...c, promising: null } : c)) };
  const t3 = t2 + 60 * 60 * 1000;
  assert.deepEqual(noveltyLint(n1, champ, prior, t3, { ledger: () => one, count: 3 }), []);
  assert.deepEqual(noveltyLint(d1, champ, prior, t3 + 1, { ledger: () => one, count: 3 }), []);
  assert.deepEqual(noveltyLint(third, champ, prior, t3 + 2, { ledger: () => one, count: 3 }), []);
  // two night candidates, then a night-only combination: the combination is exempt from D51's third-same-layer rule
  _resetNoveltyDraft();
  const t4 = t3 + 60 * 60 * 1000;
  const n2 = night("## Ship rule\nShip only the groups whose own rehearsal won.\nKeep the rest for the next night.\nSay which in the report.\n");
  assert.deepEqual(noveltyLint(n1, champ, prior, t4, opts), []);
  assert.deepEqual(noveltyLint(n2, champ, prior, t4 + 1, opts), []);
  const nightCombo = night(`${NIGHT_A}${NIGHT_C}`);
  assert.equal(classify(nightCombo, champ, led.components).kind, "combination");
  assert.deepEqual(noveltyLint(nightCombo, champ, prior, t4 + 2, opts), []);
  // L3 gen 2 (Nov 19): two night candidates, then the combination slot refused twice (stacks not recognized): the slot
  // is never refused by D51's balance rule (it must sit where the components are), and the third attempt is accepted
  // with D62 waived, so authoring never fails closed on D62
  _resetNoveltyDraft();
  const t5 = t4 + 2 * 60 * 60 * 1000;
  assert.deepEqual(noveltyLint(n1, champ, prior, t5, opts), []);
  assert.deepEqual(noveltyLint(n2, champ, prior, t5 + 1, opts), []);
  const nightNew = night("## Night order\nTry the cheapest recovery first tonight.\nRecord why each one failed.\nRehearse those first.\n");
  const m1 = noveltyLint(nightNew, champ, prior, t5 + 2, opts).join();
  assert.match(m1, /D62: this generation needs one combination candidate/);
  assert.ok(!/all night-side/.test(m1), "the combination slot is exempt from the balance rule");
  assert.match(noveltyLint(nightNew, champ, prior, t5 + 3, opts).join(), /D62/);
  assert.deepEqual(noveltyLint(nightNew, champ, prior, t5 + 4, opts), [], `waived after ${COMBO_MISSES_MAX} refusals`);
  // a candidate another check refused (commit: false) never joins the draft: its repair is no duplicate of itself
  _resetNoveltyDraft();
  const t6 = t5 + 2 * 60 * 60 * 1000;
  assert.deepEqual(noveltyLint(n1, champ, prior, t6, { ...opts, commit: false }), []);
  assert.deepEqual(noveltyLint(n1, champ, prior, t6 + 1, opts), []);
  // first-time steering (overseer, Nov 19): with first-time tasks, the last slot must be an F candidate (generic,
  // procedure-agnostic night change) when none is in yet; waived after 2 refusals; a ledger-free lint still steers
  _resetNoveltyDraft();
  const t7 = t6 + 2 * 60 * 60 * 1000;
  const fopts = { count: 3, firstTime: true };
  assert.deepEqual(noveltyLint(n1, champ, prior, t7, fopts), []);
  assert.deepEqual(noveltyLint(d1, champ, prior, t7 + 1, fopts), []);
  assert.match(noveltyLint(n2, champ, prior, t7 + 2, fopts).join(), /First-time steering/);
  const fcand = night("## One library for every procedure\nMake the library answer for any procedure, not only the one it was written for.\nKey centring and reach to generic stages, whatever the procedure is called.\nRehearse it with a reach fix that also wins on the day's orders.\n");
  assert.deepEqual(noveltyLint(fcand, champ, prior, t7 + 3, fopts), []);
  _resetNoveltyDraft();
  const t8 = t7 + 2 * 60 * 60 * 1000;
  assert.deepEqual(noveltyLint(fcand, champ, prior, t8, fopts), [], "an F candidate first: no requirement later");
  assert.deepEqual(noveltyLint(d1, champ, prior, t8 + 1, fopts), []);
  assert.deepEqual(noveltyLint(n2, champ, prior, t8 + 2, fopts), []);
  _resetNoveltyDraft();
  const t9 = t8 + 2 * 60 * 60 * 1000;
  assert.deepEqual(noveltyLint(n1, champ, prior, t9, fopts), []);
  assert.deepEqual(noveltyLint(d1, champ, prior, t9 + 1, fopts), []);
  assert.match(noveltyLint(n2, champ, prior, t9 + 2, fopts).join(), /First-time/);
  assert.match(noveltyLint(n2, champ, prior, t9 + 3, fopts).join(), /First-time/);
  assert.deepEqual(noveltyLint(n2, champ, prior, t9 + 4, fopts), [], "waived after 2 refusals");
  // a ledger that throws fails open (D51 only)
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint(n1, champ, prior, t4 + 3 * 60 * 60 * 1000, { ledger: () => { throw new Error("x"); }, count: 3 }), []);
  assert.equal(draftCount(["node", "cli.ts", "run", "--candidates", "4"], {}), 4);
  assert.equal(draftCount(["node"], { JH_CANDIDATES: "2" }), 2);
  assert.equal(draftCount(["node"], {}), 3);
});

test("a night cutoff is not-measured (untested, not weak): its own status, its lines in the dossier, no near-duplicate", () => {
  const root = fixture();
  const run = join(root, "lineage-3");
  const id = "g1-dddddddd";
  const D_NIGHT = "## Rehearse the checker first\nRun the checker's own rehearsal before the routines.\nFit the head on every pole frame of the day.\nShip the checker alone when it wins.\n";
  const d = join(run, "gens", "gen-1", "cands", id);
  put(d, { ...champ, ...night(D_NIGHT) });
  writeFileSync(join(d, "candidate.json"), JSON.stringify({ id, label: "checker-first", rationale: "x" }));
  const cutNight = { shipped: false, wall_s: 7222, rehearsal: { wins: 0, losses: 0, n: 2, orders: 0, sha: null } };
  put(join(run, "rounds", id), {
    "round.json": JSON.stringify({ nights: [cutNight, { ...cutNight, wall_s: 7221 }] }),
    "no-change.json": JSON.stringify({ rule: "D28" }),
    "night/night.json": JSON.stringify({ hard_cap: { cap_min: 120, rehearsals_cut: 2 } }),
  });
  put(join(run, "rounds", `${id}.n1`), { "night/night.json": JSON.stringify({ hard_cap: { cap_min: 120, rehearsals_cut: 1 } }) });
  // a real D28 no-change (the nights finished a rehearsal and kept the library) stays "screened"
  const e = join(run, "gens", "gen-1", "cands", "g1-eeeeeeee");
  put(e, { ...champ, ...night("## Other\nSomething else entirely for the night.\nAnd a second line of it.\n") });
  writeFileSync(join(e, "candidate.json"), JSON.stringify({ id: "g1-eeeeeeee", label: "kept", rationale: "x" }));
  put(join(run, "rounds", "g1-eeeeeeee"), {
    "round.json": JSON.stringify({ nights: [{ shipped: false, wall_s: 6000, rehearsal: { orders: 84, sha: "abc" } }] }),
    "no-change.json": "{}",
  });
  const led = buildLedger(priorCandidates(root), root);
  const cd = led.components.find((c) => c.candidate === id);
  assert.equal(cd?.effect.status, "not-measured");
  assert.equal(cd?.effect.cause, "night cutoff");
  assert.match(cd?.effect.note ?? "", /all 2 nights hit the 120-min cap before any rehearsal finished/);
  assert.equal(cd?.promising, null);
  assert.equal(led.components.find((c) => c.candidate === "g1-eeeeeeee")?.effect.status, "screened");
  const text = componentsDossier(led, champ).join("\n");
  assert.match(text, /\| l3\/g1\/checker-first\/crystallizer-skill \| 3, 1 \| night \| not measured \(night cutoff\): untested, not weak/);
  assert.match(text, /### Untested components \(their nights ran out of time\): untested, not weak/);
  assert.match(text, /\+ Run the checker's own rehearsal before the routines\./);
  assert.match(text, /"Night time budget": any training done by about 20 min \(a head-only fine-tune/);
  assert.match(text, /ship\.full_set_frac/);
  assert.match(ledgerMarkdown(led, "T"), /1 untested \(night cutoff\)/);
  assert.equal(JSON.parse(ledgerJson(led, "T")).totals.untested, 1);
  // carrying it again (with a lighter plan) is not a near-duplicate of the cut-off candidate
  const prior = () => priorCandidates(root);
  const carry = night(`${D_NIGHT}Keep the first rehearsal to one order per group.\n`);
  assert.match(noveltyProblems(carry, champ, prior()).join(), /near-duplicate of an earlier candidate "checker-first"/);
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint(carry, champ, prior, 9_000_000, { ledger: () => led, count: 3 }), []);
});

test("the dossier section: aggregates, the requirement and the promising components' lines; no first-time, guard or held-out detail", () => {
  const root = fixture();
  // a Veil word and a first-time id inside a promising component's text are withheld, never shown
  const d = join(root, "lineage-3", "gens", "gen-1", "cands", "g1-aaaaaaaa", "skills", "crystallizer", "SKILL.md");
  writeFileSync(d, `${readFileSync(d, "utf8")}Compare with the simulator run of the evening.\nThe T302 order went fine.\n`);
  const led = buildLedger(priorCandidates(root), root);
  const text = componentsDossier(led, champ).join("\n");
  assert.match(text, /## Component ledger: combine partial wins \(D62/);
  assert.match(text, /This generation needs at least one combination candidate/);
  assert.match(text, /\| l3\/g1\/hand-checker-from-own-audit\/crystallizer-skill \[learned-model\] \| 3, 1 \| night \|/);
  assert.match(text, /\+ Label every logged pole frame yourself before fitting\./);
  assert.match(text, /line\(s\) withheld/);
  assert.ok(!/simulator|T302|F3-|held-out|lost in|friction_low/i.test(text), text);
  // the pack's section writes the snapshot and never throws
  const out = componentsSection(join(root, "lineage-3"), champ, Object.keys(champ), root).join("\n");
  assert.match(out, /Component ledger/);
  assert.equal(JSON.parse(readFileSync(join(root, "lineage-3", "components.json"), "utf8")).decision, "D62");
  const none = componentsSection(join(root, "nope"), champ, Object.keys(champ), join(root, "nope")).join("\n");
  assert.equal(none, "");
  // the requirement only counts components a candidate may change in this lineage
  assert.equal(combinationNeed(led, champ, ["skills/crystallizer/SKILL.md"]), null);
});

test("lane-starved nights (change-ledger lane-capacity): the cut-off candidate is 'not measured, lane-starved', measured ones keep their deltas", () => {
  const root = fixture();
  const run = join(root, "lineage-3");
  const id = "g1-dddddddd";
  const d = join(run, "gens", "gen-1", "cands", id);
  put(d, { ...champ, ...night("## Rehearse the checker first\nRun the checker's own rehearsal before the routines.\nFit the head on every pole frame of the day.\n") });
  writeFileSync(join(d, "candidate.json"), JSON.stringify({ id, label: "checker-first", rationale: "x" }));
  const cutNight = { shipped: false, wall_s: 7222, rehearsal: { orders: 0, sha: null } };
  put(join(run, "rounds", id), {
    "round.json": JSON.stringify({ nights: [cutNight, cutNight] }), "no-change.json": "{}",
    "night/night.json": JSON.stringify({ hard_cap: { cap_min: 120, rehearsals_cut: 2 }, ship_reason: "no completed rehearsal" }),
  });
  put(join(run, "rounds", `${id}.n1`), { "night/night.json": JSON.stringify({ hard_cap: { cap_min: 120, rehearsals_cut: 1 }, ship_reason: "no completed rehearsal" }) });
  // A (measured) had one night out of time
  put(join(run, "rounds", "g1-aaaaaaaa"), { "night/night.json": JSON.stringify({ ship_reason: "last rehearsal covered 10 orders, 84 needed" }) });
  writeFileSync(join(run, "change-ledger.jsonl"), `${JSON.stringify({ kind: "change-applied", subject: "lane-capacity", generation: 1, summary: "apparatus" })}\n{torn\n`);
  const led = buildLedger(priorCandidates(root), root);
  const cd = led.components.find((c) => c.candidate === id);
  assert.equal(cd?.effect.status, "not-measured");
  assert.equal(cd?.effect.cause, "lane-starved nights");
  assert.equal(cd?.effect.laneStarved, true);
  const a = led.components.find((c) => c.candidate === "g1-aaaaaaaa");
  assert.equal(a?.effect.status, "measured");
  assert.equal(a?.effect.dK, 0.01);
  assert.deepEqual(a?.effect.outOfTime, [true, false]);
  const text = componentsDossier(led, champ).join("\n");
  assert.match(text, /\| l3\/g1\/checker-first\/crystallizer-skill \| 3, 1 \| night \| not measured, lane-starved: untested \(lane-starved nights\), deserves a fair retry/);
  assert.match(text, /1 of 2 nights ran out of time \(lane-starved: the night outcome says nothing about the idea; the dev delta vs the same-generation champion stands\)/);
  assert.match(cd?.effect.note ?? "", /^lane-starved nights .*deserves a fair retry/);
});

test("D62 addendum (Nov 20): a combination declared by reference (combines) is recognised however it is worded", () => {
  const root = fixture();
  const led = buildLedger(priorCandidates(root), root);
  const prior = () => priorCandidates(root);
  const opts = { ledger: () => led, count: 3 };
  const A = "g1-aaaaaaaa", B = "g1-bbbbbbbb", C = "g1-cccccccc";
  // A's night mechanism and B's day mechanism, both reworded: the line matcher sees a new candidate
  const reworded = {
    ...night("## Your own hand checker\nLabel the logged pole frames yourself, then fit the checker.\nFine-tune only the last block of the backbone tonight.\nTest the checker per order before you rehearse.\n"),
    "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}If one failure keeps repeating, let the routine's change stand.\nBefore answering, ask which step changes something real.\n`,
  };
  assert.equal(classify(reworded, champ, led.components).kind, "new");
  const d = declaredCombination([A, B], reworded, champ, led.components);
  assert.equal(d.cls?.kind, "combination");
  assert.deepEqual(d.problems, []);
  assert.deepEqual(d.cls?.declared, [A, B]);
  assert.ok(d.cls?.components.includes("l3/g1/hand-checker-from-own-audit/crystallizer-skill"));
  assert.ok(d.cls?.components.includes("l3/g1/let-a-changing-routine-stand/realtime-skill"));
  // component ids and a candidate's component prefix work too
  assert.equal(declaredCombination(["l3/g1/hand-checker-from-own-audit/crystallizer-skill", "l3/g1/let-a-changing-routine-stand"],
    reworded, champ, led.components).cls?.kind, "combination");
  // absent or [] is no declaration; malformed, unknown, untouched or a single candidate go back for repair
  assert.deepEqual(declaredCombination(undefined, reworded, champ, led.components), { problems: [], candidates: [] });
  assert.deepEqual(declaredCombination([], reworded, champ, led.components), { problems: [], candidates: [] });
  assert.match(declaredCombination("g1-aaaaaaaa", reworded, champ, led.components).problems.join(), /must be a list/);
  assert.match(declaredCombination([A, "g9-nope"], reworded, champ, led.components).problems.join(), /"g9-nope", which is no earlier candidate/);
  const nightOnly = { "skills/crystallizer/SKILL.md": reworded["skills/crystallizer/SKILL.md"] };
  const m = declaredCombination([A, B], nightOnly, champ, led.components).problems.join();
  assert.match(m, /let-a-changing-routine-stand \(g1-bbbbbbbb\), but this draft changes none of the files .*skills\/realtime\/SKILL.md/);
  assert.match(declaredCombination([A], reworded, champ, led.components).problems.join(), /a combination stacks components of at least two/);

  // the lint: the reworded stack in the combination slot is accepted when declared, sent back with the D62 need when not
  _resetNoveltyDraft();
  const t = 70_000_000;
  const n1 = night("## Mining\nGroup the lost orders by the failing stage first.\nWrite one recovery per group tonight.\nRehearse the groups before the whole set.\n");
  const d1 = { "skills/realtime/SKILL.md": `${champ["skills/realtime/SKILL.md"]}Count the bins before you pick.\nSay the count in the shift summary.\nAsk again after a dropped ball.\n`, "settings.json": candB["settings.json"] };
  assert.deepEqual(noveltyLint(n1, champ, prior, t, opts), []);
  assert.deepEqual(noveltyLint(d1, champ, prior, t + 1, opts), []);
  assert.match(noveltyLint(reworded, champ, prior, t + 2, opts).join(), /D62: this generation needs one combination candidate/);
  assert.deepEqual(noveltyLint(reworded, champ, prior, t + 3, { ...opts, declared: [A, B] }), []);
  // a declaration that names a candidate without promising components (C failed a regression gate) when a need exists
  _resetNoveltyDraft();
  const t2 = t + 60 * 60 * 1000;
  const withC = { ...reworded, "skills/crystallizer/SKILL.md": `${reworded["skills/crystallizer/SKILL.md"]}Watch where the objects moved and re-plan to them.\n` };
  const mc = noveltyLint(withC, champ, prior, t2, { ...opts, declared: [C, A] }).join();
  assert.match(mc, /D62: combines names 2 earlier candidate\(s\), 1 of them with promising components/);
  // a bad declaration counts as a refused combination attempt and is ignored after COMBO_MISSES_MAX (never fails closed)
  _resetNoveltyDraft();
  const t3 = t2 + 60 * 60 * 1000;
  const fresh = night("## Ship rule\nShip only the groups whose own rehearsal won.\nKeep the rest for the next night.\nSay which in the report.\n");
  assert.match(noveltyLint(fresh, champ, prior, t3, { ...opts, declared: [A, B] }).join(), /D62: combines names .*changes none of the files/);
  assert.match(noveltyLint(fresh, champ, prior, t3 + 1, { ...opts, declared: [A, B] }).join(), /D62/);
  assert.deepEqual(noveltyLint(fresh, champ, prior, t3 + 2, { ...opts, declared: [A, B] }), [], `ignored after ${COMBO_MISSES_MAX} refusals`);

  // the ledger honours a prior candidate's declared combines (candidate.json), so its lines are not new components
  const run = join(root, "lineage-3");
  const dd = join(run, "gens", "gen-2", "cands", "g2-dddddddd");
  put(dd, { ...champ, ...reworded });
  writeFileSync(join(dd, "candidate.json"), JSON.stringify({ id: "g2-dddddddd", label: "stack-a-and-b", rationale: "x", combines: [A, B] }));
  const led2 = buildLedger(priorCandidates(root), root);
  const row = led2.candidates.find((c) => c.id === "g2-dddddddd");
  assert.equal(row?.kind, "combination");
  assert.ok(row?.includes?.includes("l3/g1/hand-checker-from-own-audit/crystallizer-skill"));
  assert.ok(led2.components.filter((c) => c.candidate === "g2-dddddddd").every((c) => c.promising === null && c.adds.length === 0));
});

test("D95: a night voided for a rig fault (night-void.json) is left out of the candidate's nights and out-of-time flags", () => {
  const root = mkdtempSync(join(tmpdir(), "jh-nv-"));
  const run = join(root, "lineage-7");
  const id = "g4-aaaaaaaa";
  mkdirSync(join(run, "rounds", id), { recursive: true });
  writeFileSync(join(run, "rounds", id, "round.json"), JSON.stringify({ nights: [{ shipped: true }, { shipped: false }] }));
  mkdirSync(join(run, "rounds", `${id}.n1`, "night"), { recursive: true });
  writeFileSync(join(run, "rounds", `${id}.n1`, "night", "night.json"), JSON.stringify({ ship_reason: "no completed rehearsal" }));
  const before = candidateEffect(run, 4, id);
  assert.deepEqual(before.nights, [true, false]);
  assert.deepEqual(before.outOfTime, [false, true]);
  writeFileSync(join(run, "rounds", id, "night-void.json"), JSON.stringify({ nights: { "1": { reason: "rig fault" } } }));
  const after = candidateEffect(run, 4, id);
  assert.deepEqual(after.nights, [true]);
  assert.deepEqual(after.nightsVoided, [1]);
  assert.equal(after.outOfTime, undefined);
});

// D104: the operator's annotations and the start-library offset (real lineage 6-8 records are not needed: a run dir in tmp)
test("D104: an annotation makes a measured loss untested (numbers kept as recorded); retry/carried; the shared offset note", async () => {
  const { mkdtempSync, mkdirSync, writeFileSync, rmSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { annotate, buildLedger, effectCells, untested } = await import("../components.ts");
  const e = annotate({ status: "measured", dO: -0.028, ciO: [-0.035, -0.021], lowerO: -0.034, dK: -0.01, dF: -0.05, verdict: "not promoted", nights: [true, false] },
    { status: "not-measured", cause: "start-library reset (D104)", note: "ran on the raw start library f881c6c4 (reset, D104); its two drafted ideas were not measured", carried: "lineage 9 gen 1" });
  assert.equal(e.status, "not-measured");
  assert.equal(e.dO, undefined);
  assert.deepEqual(e.recorded, { dO: -0.028, ciO: [-0.035, -0.021], dK: -0.01, dF: -0.05, verdict: "not promoted" });
  assert.match(effectCells(e).verdict, /^not measured \(start-library reset \(D104\)\): untested, not weak; carried into lineage 9 gen 1; the record's ΔO -0\.028 measured the reset, not the idea \(ran on the raw start library f881c6c4 .*\)$/);
  // a run with one generation whose two candidates both started from a start library the champion did not
  const t = mkdtempSync(join(tmpdir(), "jh-annot-"));
  try {
    const run = join(t, "lineage-8");
    const put = (p: string, v: unknown) => { mkdirSync(join(run, p, ".."), { recursive: true }); writeFileSync(join(run, p), typeof v === "string" ? v : JSON.stringify(v)); };
    put("seed/settings.json", "{}\n");
    put("seed/candidate.json", JSON.stringify({ id: "g0-jane-harness-seed" }));
    put("rounds/g0-jane-harness-seed/round.json", { library_in: join(run, "seed-library") });
    put("seed-library.json", { library_sha: "21ad94f6" });
    const sl = '{"start":"hybrid-rs-2"}\n';
    for (const [id, extra] of [["g1-aaaaaaaaaaaaaaaa", {}], ["g1-bbbbbbbbbbbbbbbb", { "skills/realtime/SKILL.md": "Name the item before you agree to a new target.\n" }]] as const) {
      put(`gens/gen-1/cands/${id}/candidate.json`, { id, label: id.slice(0, 6), changed: Object.keys({ "start-library.json": 1, ...extra }) });
      put(`gens/gen-1/cands/${id}/settings.json`, "{}\n");
      put(`gens/gen-1/cands/${id}/start-library.json`, sl);
      for (const [p, v] of Object.entries(extra)) put(`gens/gen-1/cands/${id}/${p}`, v);
      put(`rounds/${id}/round.json`, { start_library: { library_sha: "f881c6c47fa3d3c6" }, nights: [{ shipped: true }, { shipped: false }] });
    }
    put("gens/gen-1/record.json", { gen: 1, championBefore: "g0-jane-harness-seed", at: "x", winner: null, candidates: ["g1-aaaaaaaaaaaaaaaa", "g1-bbbbbbbbbbbbbbbb"].map((id) => ({ id, label: id.slice(0, 6), passed: false,
      compare: { objective: { cand: 0.84, champ: 0.87, delta: -0.03, ci90: [-0.04, -0.02], lower: -0.04 }, categories: {}, score: { cand: 0, champ: 0, delta: 0 }, scenarios: [], n: [1, 1] } })) });
    const { priorCandidates } = await import("../pack.ts");
    const plain = buildLedger(priorCandidates(t), t, {});
    for (const c of plain.candidates) {
      assert.equal(c.effect.status, "measured");
      assert.match(effectCells(c.effect).verdict, /all 2 candidates of the generation started from the start library f881c6c4; the champion's cells ran on its library 21ad94f6 \(D104: a shared start-library offset/);
    }
    const ann = buildLedger(priorCandidates(t), t, {
      "lineage-8/g1-aaaaaaaaaaaaaaaa": { status: "not-measured", cause: "start-library reset (D104)", note: "the reset itself", retry: false },
      "lineage-8/g1-bbbbbbbbbbbbbbbb": { status: "not-measured", cause: "start-library reset (D104)", note: "ran on the raw start library" } });
    assert.deepEqual(ann.candidates.map((c) => c.effect.status), ["not-measured", "not-measured"]);
    // retriable: the realtime idea; never the start-library component or the reset candidate itself
    const files = ["settings.json", "skills/realtime/SKILL.md", "start-library.json"];
    assert.deepEqual(untested(ann, { "settings.json": "{}\n" }, files).map((c) => c.file), ["skills/realtime/SKILL.md"]);
    assert.deepEqual(untested(ann, { "settings.json": "{}\n" }, files, new Set(["g1-bbbbbbbbbbbbbbbb"])), []);   // carried this generation
  } finally {
    rmSync(t, { recursive: true, force: true });
  }
});

// D120: an operator marks a measured candidate "confounded" (night luck): its numbers move to `recorded`, it is never
// promising, never a win and never offered as an untested retry
test("D120: a confounded annotation keeps the record as recorded and is no win and no retry", async () => {
  const { annotate, effectCells } = await import("../components.ts");
  const e = annotate({ status: "measured", dO: 0.03, ciO: [0.01, 0.049], lowerO: 0.015, dK: 0.037, lowerK: 0.03, dF: 0.023, lowerF: -0.004,
    verdict: "PROMOTED", promoted: true, nights: [true, true] },
  { status: "confounded", cause: "night luck (D120)", note: "against the champion's better night ΔO -0.008 (lower -0.021)", retry: false });
  assert.equal(e.status, "confounded");
  assert.equal(e.dO, undefined);
  assert.equal(e.lowerK, undefined);
  assert.deepEqual(e.recorded, { dO: 0.03, ciO: [0.01, 0.049], dK: 0.037, dF: 0.023, verdict: "PROMOTED" });
  assert.equal(promisingWhy(e), null);
  const cells = effectCells(e);
  assert.equal(cells.k, "not shown");
  assert.match(cells.verdict, /^confounded \(night luck \(D120\)\): like-for-like effect not shown, not counted as a win; the record's ΔO \+0\.030 \(PROMOTED\) is not the idea's \(against the champion's better night/);
});
