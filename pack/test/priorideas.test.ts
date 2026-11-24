// node --test pack/test/priorideas.test.ts
// Hegemon's ruling 2 (Nov 24, era2-l11-wait-rule; exam candidates_tested, lineage 11+): the deferred queue at the END of a
// lineage is not carried as candidates. The next lineage's first drafting dossier lists the ideas as untested ideas (label
// and own words, oldest first, no ids, Veil-clean, at most PRIOR_IDEAS_MAX, each bounded), the drafter may re-draft any of
// them (the novelty check's untested exemption), and the component ledger records them "never tested".
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { candidateEffect } from "../components.ts";
import { _resetNoveltyDraft, noveltyLint, PRIOR_IDEA_LABEL_MAX, PRIOR_IDEA_WORDS_MAX, PRIOR_IDEAS_MAX, priorIdeaIds, priorIdeasDossier,
  priorLineageIdeas, veilHits } from "../pack.ts";

const champ = {
  "skills/realtime/SKILL.md": "# realtime\nRead the frames.\nDecide.\n",
  "skills/crystallizer/SKILL.md": "# night\nMine the day.\nWrite the library.\nRehearse.\n",
  "settings.json": '{\n "escalation": {\n  "escalate_below": 0.55\n }\n}\n',
  "skills/crystallizer/recipe.json": '{\n "max_rehearsals": 3\n}\n',
};
const night = (extra: string) => ({ "skills/crystallizer/SKILL.md": `${champ["skills/crystallizer/SKILL.md"]}${extra}` });
const IDEA = "Cluster the lost orders by the failing stage.\nWrite one recovery per cluster.\nRehearse those first.\n";

/** runs/lineage-11 ended with 8 ideas in its queue (oldest: gen 2), runs/lineage-12 seeded from it. */
function world(ended = true): { root: string; r11: string; r12: string; ids: string[] } {
  const root = mkdtempSync(join(tmpdir(), "jh-priorideas-"));
  const r11 = join(root, "lineage-11");
  const r12 = join(root, "lineage-12");
  mkdirSync(r12, { recursive: true });
  writeFileSync(join(r12, "seed-library.json"), JSON.stringify({ from_lineage: 11 }));
  const ids: string[] = [];
  const queue = [];
  for (let k = 0; k < 8; k += 1) {
    const gen = 2 + Math.floor(k / 2);
    const id = `g${gen}-${(0xabc000 + k).toString(16).padStart(16, "0")}`;
    ids.push(id);
    const d = join(r11, "gens", `gen-${gen}`, "cands", id);
    mkdirSync(d, { recursive: true });
    const carry = k === 1 ? `Carried by the pack (D122): ${id} was drafted and deferred untested in generation ${gen}.\n\n` : "";
    writeFileSync(join(d, "candidate.json"), JSON.stringify({
      label: `${k === 1 ? "carried-" : ""}idea-${k} after ${k === 2 ? "g1-1e6933dc7fcfa331" : "the champion"}`,
      rationale: `${carry}Idea ${k}: group the lost orders by the stage that failed and write one recovery for each group. ` +
        `It builds on g1-1e6933dc7fcfa331. ${"More words follow here. ".repeat(20)}` }));
    writeFileSync(join(d, "skills.txt"), IDEA);
    mkdirSync(join(r11, "rounds", id), { recursive: true });
    writeFileSync(join(r11, "rounds", id, "deferred.json"), JSON.stringify({ gen, rank: k, carry: { gen: gen + 1, why: "x" } }));
    queue.push({ round: id, origin: { round: id, gen, choice: k % 2 }, carry_gen: gen + 1 });
  }
  writeFileSync(join(r11, "candidate-queue.json"), JSON.stringify({ gen: 5, queue }));
  if (ended) writeFileSync(join(r11, "ended.json"), "{}");
  return { root, r11, r12, ids };
}

test("the ended lineage's queue: oldest first, no ids, bounded, Veil-clean; capped in the dossier", () => {
  const { r12, ids } = world();
  const ideas = priorLineageIdeas(r12);
  assert.deepEqual(ideas.map((i) => i.round), ids);                                   // queue order = oldest first
  for (const i of ideas) {
    assert.doesNotMatch(`${i.label} ${i.words}`, /\bg\d+-[0-9a-f]{4,16}\b/);           // no ids
    assert.doesNotMatch(i.label, /^carried-/);
    assert.ok(i.label.length <= PRIOR_IDEA_LABEL_MAX && i.words.length <= PRIOR_IDEA_WORDS_MAX, `${i.label} | ${i.words}`);
    assert.doesNotMatch(i.words, /^Carried by the/);
  }
  const lines = priorIdeasDossier(ideas);
  assert.equal(lines.filter((l) => /^\d+\. /.test(l)).length, PRIOR_IDEAS_MAX);
  assert.match(lines.join("\n"), /the first 6 of 8/);
  assert.match(lines[lines.length - PRIOR_IDEAS_MAX], /^1\. idea-0 after the champion: Idea 0: group the lost orders/);
  for (const l of lines) assert.deepEqual(veilHits("pack/dossier", l), [], l);
  assert.doesNotMatch(lines.join("\n"), /\bg\d+-[0-9a-f]{4,16}\b|lineage-\d/);
});

test("nothing while the previous lineage runs, without its queue, or for the first lineage", () => {
  assert.deepEqual(priorLineageIdeas(world(false).r12), []);
  const { r12, r11 } = world();
  writeFileSync(join(r11, "candidate-queue.json"), "{");
  assert.deepEqual(priorLineageIdeas(r12), []);
  assert.deepEqual(priorLineageIdeas(join(mkdtempSync(join(tmpdir(), "jh-pi-")), "lineage-1")), []);
  assert.deepEqual(priorIdeasDossier([]), []);
});

test("the ledger says never tested once the lineage ended; carried before that", () => {
  const { r11, ids } = world(false);
  assert.match(candidateEffect(r11, 2, ids[0]).note ?? "", /^deferred untested .*carried into the next generation/);
  writeFileSync(join(r11, "ended.json"), "{}");
  const e = candidateEffect(r11, 2, ids[0]);
  assert.equal(e.status, "screened");
  assert.match(e.note ?? "", /^never tested \(D122: deferred untested, still in the queue when its lineage ended\)/);
});

test("a re-draft of a never-tested idea is not refused as a repeat; without the exemption it is", () => {
  const { r12 } = world();
  const ids = priorIdeaIds(r12);
  const id = [...ids].find((x) => !x.includes("/")) as string;
  const prior = () => [{ id, label: "idea-0", lineage: "lineage-11", gen: 2, files: { ...champ, ...night(IDEA) }, base: champ }];
  _resetNoveltyDraft();
  assert.match(noveltyLint(night(`${IDEA}Also log it.\n`), champ, prior, 1_000).join(), /near-duplicate of an earlier candidate/);
  _resetNoveltyDraft();
  assert.deepEqual(noveltyLint(night(`${IDEA}Also log it.\n`), champ, prior, 2_000_000_000, { neverTested: ids }), []);
});
