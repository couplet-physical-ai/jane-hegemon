<!-- Lab diagnoses for the drafter (overseer, Nov 19). Read by pack/pack.ts readDiagnosis() at dossier time and shown in
the "Lab diagnoses" section. Aggregate mechanisms only: never a task id, task name, scenario, seed or held-out token
(such lines are withheld automatically). Newest first; each entry dated with the lineage/generation it comes from. -->
### How this round of drafts is measured, and what the last promotion turned out to be (Nov 25, this run's first drafts)

- The last run's promotion was checked afterwards on procedures that were never used to choose it. There it came out
  the same as the library it started from (a difference under 0.001). Its gain on the choosing measure was the luck
  of one weak night on the other side, not the three ideas. This confirms the "confounded" marks in the ledger: the
  three ideas are neither wins nor losses.
- In this round an unchanged copy of the champion goes through its own nights beside the candidates. An idea is
  credited only if it beats that copy, not only the champion's stored nights. Two nights of one unchanged set of files
  differ by about 0.02 on the overall measure in a typical pair and by up to 0.06 in a bad one, so a change worth
  less than that will not show, whatever its merit.
- This run's two first nights both shipped after a last rehearsal round won 11 of the re-run orders and lost none.
  One of them used one rehearsal round of two because its round waited behind the other night's on the lab's side;
  that wait is the lab's own, and no candidate needs to work around it.
- What can show at this resolution: a change that makes every night end at the same strength (see the next entry),
  or a change that wins a whole group of orders the champion loses with help off. Polish to a routine that already
  wins most of its orders cannot show.

### Read the ledger's "base to stack on" with this correction (Nov 24, the last round of drafts before this one)

- If the ledger names a base from an earlier run and says it "is not in the champion": that is out of date. The
  current champion already contains both of that base's components (the day-side floor notes and the night-side
  release of a routine's own branch first). **Start from the current champion's files, not from that base's.** Do not
  stack on it again and do not re-draft either of its components.
- The three ideas of the last round of drafts (planner-searched geometry, naming the item with cross-procedure checks, floor
  notes plus release) are marked "confounded" in the ledger. None is shown to help and none is shown to hurt: each
  came out the same as the champion's better night. Do not build on them as wins, and do not avoid them as losses.

### A night that ships after one short round can come out much weaker (Nov 24, eight nights from one start library)

- Eight nights started from the same library with the same day log. Seven shipped libraries of about the same
  strength (they won 16 or 17 of the orders their rehearsal re-ran, after 61 to 121 minutes). One shipped after 48
  minutes and a single rehearsal round in which it won 3 orders: its library came out about 0.06 lower on the overall
  measure, and it had not learned a recovery (reaching a goal past an obstruction in the way of a hinged part) that
  all seven others learned from the same day log.
- Across earlier runs about one night in eleven came out weak in this way. The difference between two nights
  of one unchanged set of files can be as large as the effect of any single idea measured so far, so an idea that makes weak nights rarer is
  worth more than an idea that adds a small gain to a good night.

What a candidate can change (generic, any procedure):

- Crystallizer skill: how a night decides it is done. For example, do not ship from a first rehearsal round that
  re-ran only a few orders while the day log holds failure groups the round did not cover and time remains; work
  through the day's failure groups in a fixed order (most frequent first) before polishing any one of them; say in
  the report which failure groups were left untouched. Whatever the rule, it must stay inside the night's time cap
  and must not ship a library that failed the lab's code checks.
- This is a hypothesis from one weak night in eight, not a measured mechanism: a candidate that tries it should say
  how its night's report will show whether the rule fired.

### Agreeing with a confident "look again" re-target plants a wrong stand-in (Nov 19, the hybrid start library's measured cells)

Where the hybrid start library lost L2-on cells the champion won (one first-time scene, all three candidates):

- The routine stopped because the item was not in the pose its step expects, and said so in its own words. The
  champion's library had no answer for that failure, so it went to Jev at once (about 1 s in), which answered
  REGRASP every time; the routine's own held-back recovery then ran and the cell succeeded (4 of 4).
- The generic procedure files any failure text it cannot type as an unknown cause and answers it confidently itself
  (settle, then look again), so Jev is not asked; Jane's realtime skill (L2) is asked only by the repeat trigger,
  8-15 s in, with the fast layer's REPLAN_TO_OBSERVED shown as confident.
- Jane's answer decided every cell: REGRASP 4 of 4 succeeded; REPLAN_TO_OBSERVED 0 of 7; GIVE_UP 0 of 1 (a misread frame).
- Why agreeing fails: when her answer is the same action as the fast layer's, its pending recovery runs. The
  look-again recovery widens the search and plants the closest-sized object as a stand-in target, with a size test
  that only bounds the footprint from above: here a thin, wall-like shape near the container. The routine plans on
  the stand-in, its own pose check is skipped, and no arm reaches it. With L2 off the same stand-in is planted in
  every such cell, so the generic procedure loses them all on its own (the champion loses them too, by never
  releasing the recovery).

What a candidate can change (generic, any procedure):

- Realtime skill: when asked over a fast-layer plan that re-targets to a newly observed object after the routine
  itself said what is wrong with the item (its pose, its grip), do not confirm the re-target; answer REGRASP on the
  item the routine named. Confirm a re-target only when the routine said the item was not seen at all.
- Crystallizer skill: a night that edits the library can keep the look-again stand-in for failures where the item was
  not seen or only partly seen, clear it when the routine explained the failure itself, and reject size matches whose
  footprint is far below the item's or that lie outside the unwidened pick region. The train pool rarely shows this
  failure, so a rehearsal may tie on it; the night's report should still name the change.
