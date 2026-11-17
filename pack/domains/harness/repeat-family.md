## A second way Jane is reached: a failure that comes back (this lineage only)

This adds to "Where Jane is actually reached" in the harness skill. Besides Jev's own answer (GIVE_UP, p <
`escalate_below`, Jev out; an accept inside `accept_band`), this lineage has a trigger that neither the fast layer's
confidence nor Jev's can hide: `settings.json` → `escalation.repeat_family_after` = N. At a failure decision, whether
the fast layer settled it (most of them) or Jev answered it, when the attempt that just failed is attempt N or later
and its failure is the same kind as the attempt before it (the routine's own failure text, numbers ignored), Jane is
asked even if the fast layer or Jev is confident. She is shown the answer she is asked over: the fast layer's step
and the recovery routine it would run, or Jev's answer and p. If she picks a different step, the fast layer's
recovery routine does not run and the robot does a normal back-off before her step. `max_calls_per_shift` still caps
every call; once it is spent, the first answer stands.

- Bounds: 0 (off) or an integer 2-5. The seed sets it (see the champion's `settings.json`).
- Evidence that motivates it: in the earlier lineages Jane was asked about 5 times in 84 day shifts. The fast layer
  settled 13 of 16 failure decisions itself, so they never reached Jev. The ones that did reach Jev got RETRY_STAGE at
  p 0.86-0.88, on a grasp failure that retrying does not fix, and those shifts then failed the same way.
- A realtime-skill candidate now has a channel that reaches Jane without moving `escalate_below`. Lowering N asks
  Jane earlier and more often (the LLM-calls gate allows +0.5 calls per shift over the champion). Raising N, or
  setting it to 0, hands those decisions back to the fast layer and Jev.
- At night Jane sees these calls in her shift logs as her own answers, with the fast layer's answer beside them
  (`l1` on the row). A fast-layer answer she replaced is marked `replaced_by` and is left out of the digest's
  decision table, because it did not decide the next attempt.
