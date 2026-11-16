# Console

**Not built.** The generations console is tracked as Feads `robot-wlj`; this page becomes its runbook
when it ships.

What it will show is fixed by the [event schema](../concepts/observability.md): lineages, generations,
candidates, shifts on lanes, dreams, the fleet, teacher-side changes and Veil violations, all keyed by
`{ts, lineage, gen, examDigest}`.

Rules it must keep:

- **Motion is data.** Only real work animates: a shift running, a box booting, a dream in progress, a
  change being applied. Idle is still. No ambient motion.
- **Epochs.** Exam re-freezes (a new `examDigest`) are epoch boundaries; score curves are never drawn
  across them. Teacher and student events share one timeline, each teacher event linking its evidence.
- **No coloured borders, rails or tinted callout boxes.** State is a small glyph and the colour of the
  status word; sections are separated by neutral hairlines or whitespace.
- Internal hosting only (`*.apps.exowatt.com`).

The build brief from Switchyard's console patterns is `ingest/switchyard.md` (the lead's ingest; see the
[source index](../reference/sources.md)).
