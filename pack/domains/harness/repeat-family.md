## A second way Jane is reached: a failure that comes back (this lineage only)

This adds to "Where Jane is actually reached" in the harness skill. Besides Jev's own answer (GIVE_UP, p <
`escalate_below`, Jev out; an accept inside `accept_band`), this lineage has a trigger Jev's confidence cannot hide:
`settings.json` → `escalation.repeat_family_after` = N. At a decision Jev answered, when the attempt that just failed
is attempt N or later and its failure is the same kind as the attempt before it (the routine's own failure text,
numbers ignored), Jane is asked even if Jev is confident. Jev's answer and p are shown to her; `max_calls_per_shift`
still caps every call.

- Bounds: 0 (off) or an integer 2-5. The seed sets it (see the champion's `settings.json`).
- Evidence that motivates it: in the earlier lineages Jane was asked about 5 times in 84 day shifts; the decisions
  that reached Jev were RETRY_STAGE at p 0.86-0.88 on a grasp failure that retrying does not fix, and those shifts
  then failed the same way.
- A realtime-skill candidate now has a channel that reaches Jane without moving `escalate_below`. Lowering N asks
  Jane earlier and more often (the LLM-calls gate allows +0.5 calls per shift over the champion); raising it or
  setting 0 hands those decisions back to Jev.
