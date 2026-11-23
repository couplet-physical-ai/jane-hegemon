# Spend (retired)

**Retired by D101 (Felipe, Nov 23): there is no budget.** Nothing stops, slows, holds or is sized on money, and spend
is no longer tracked or reported. Superseded: D35/D57's total ($5,000, then $10,000), the $9,200 honest budget stop
(D38), the $8,000 alert, the $45/h burn alert and the runway.

- `scripts/spend.py`, `scripts/runway.py` and their tests are deleted; the `jh-spend` timer and service are disabled.
  Their last state stays in `/data/jane-hegemon/spend/` as history (`total.json`, `history.jsonl`, `SUMMARY.md`,
  `ALERT-*`, `cache/`); nothing reads it any more except the Ansible publisher's runway panel (its own thread removes
  it). The page's earlier text is in git history (`git log -- docs/operations/spend.md`).
- The lineage driver has no budget stop and no spend or runway line ([Lineage driver](lineages.md#no-budget-d101)); a
  new lineage starts without `--max-usd`.
- The fleet has no dollar cap: `fleet up` needs no `--max-usd`, the on-demand fill has no $/h ceiling.
- **What stays:** the per-episode measurements (each cell's `usd`, LLM calls, latency, the core's `spend.jsonl` and a
  lineage's `ended.json` `spend_usd`). They are Jane's efficiency measurements, frozen in the exams, not a budget. And
  the sense rules: idle boxes are stopped, the devbox is never starved.
