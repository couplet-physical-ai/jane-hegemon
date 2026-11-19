// First-time steering (overseer, Nov 19): the dossier section and the F-candidate detector.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fTarget, firstTimeDossier } from "../fsteer.ts";

test("fTarget: two generic crystallizer lines make an F candidate; day-only or one line does not", () => {
  const champ = { "skills/crystallizer/SKILL.md": "# Night\n\n## Rules\nx\n", "skills/realtime/SKILL.md": "# Day\n" };
  assert.equal(fTarget({ ...champ, "skills/crystallizer/SKILL.md": "# Night\n\nAnswer for any procedure.\nKey reach to generic stages.\n\n## Rules\nx\n" }, champ), true);
  assert.equal(fTarget({ ...champ, "skills/crystallizer/SKILL.md": "# Night\n\nAnswer for any procedure.\n\n## Rules\nx\n" }, champ), false);
  assert.equal(fTarget({ ...champ, "skills/realtime/SKILL.md": "# Day\nAny procedure.\nGeneric stages.\n" }, champ), false);
});

test("firstTimeDossier: measured ΔF per candidate, the requirement; [] without a ledger", () => {
  assert.deepEqual(firstTimeDossier(undefined, 3), []);
  const led = { components: [], candidates: [
    { id: "g1-a", label: "watch", lineage: 3, gen: 1, components: [], kind: "new",
      effect: { status: "measured", dF: 0, ciF: [0, 0], dK: -0.008, nights: [false, true] } },
    { id: "g1-b", label: "cut", lineage: 3, gen: 1, components: [], kind: "new", effect: { status: "not-measured" } },
    { id: "g1-c", label: "other lineage", lineage: 2, gen: 1, components: [], kind: "new", effect: { status: "measured", dF: 0.1 } },
  ] } as never;
  const t = firstTimeDossier(led, 3).join("\n");
  assert.match(t, /gen 1 "watch": ΔF \+0\.000 \[0\.000, 0\.000\], ΔK -0\.008; 1 of 2 night\(s\) shipped/);
  assert.doesNotMatch(t, /"cut"|other lineage/);
  assert.match(t, /\*\*Requirement:\*\* at least one candidate a generation is an F candidate/);
});
