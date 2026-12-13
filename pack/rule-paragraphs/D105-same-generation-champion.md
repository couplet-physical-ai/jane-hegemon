<!-- D105 item 2: the paragraph for lineage 10's ADOPTION-RULE template (pack/ADOPTION-RULE.lineage-10.md), section
"Selection (every generation)". It applies only with the exam key `champion_repeat: {"gate": true, "from_gen": 1}` in
pack/exams/lineage-10.json (branch d105-gate; lineages 1-9 have no key and are unchanged). Paste it in place of the first
bullet of "Selection (every generation)" and keep the other bullets. -->

- the statistic above on dev against the champion's stored dev cells (its gen-0 dev arm, or its re-evaluation after
  the promotion that made it champion), **and** the same statistic, with the same rule, resamples and seed, against the
  champion **scored again in the same generation**. From generation 1 on, the champion's harness and its own two night
  libraries are run again on every dev cell (L2 off and L2 on, `evals/g<K>-champ-repeat.json`). These arms are started
  with the generation's first candidate dev arm and run on the same lanes during the same hours, so rig drift between
  generations cannot move a candidate's verdict. A candidate passes selection only if it passes both comparisons.
  If the same-generation score is missing (the repeat arm failed or did not finish), no candidate of that generation is
  selected. The generation is recorded as "the same-generation champion was not measured" and the plateau counter
  advances as for a generation without a winner. Among passing candidates, the winner is still the one with the
  largest objective delta against the stored cells. The drift (the same-generation score minus the stored cells,
  paired, 90 % interval) and each candidate's delta against the same-generation score are reported beside the official
  numbers (`gens/gen-K/pairing.json`, `generation-pairing` event). Neither is used for anything other than this gate.
