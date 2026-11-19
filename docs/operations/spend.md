# Spend

Felipe set one budget for the whole Jane-Hegemon effort across every lineage, campaign and model call. It was
**$5,000** (Nov 17) and is now **$10,000** (Nov 18, D57). `scripts/spend.py` keeps the running total and raises a flag
when it passes **$8,000** (80 %; Hegemon reports it to the overseer). It **stops the running lineage when it reaches
$9,200** (92 %, the same ratio as D38's $4,600 of $5,000; the budget stop, below). The budget is `JH_BUDGET_USD`
(default 10000). The alert line is `JH_BUDGET_ALERT_USD` (default 80 % of the budget) and the reserve is
`JH_BUDGET_STOP_RESERVE_USD` (default 8 %).

## The budget stop

There are two budget levels, and only the second one binds:

1. **The core's `--max-usd`.** The lineage driver starts each lineage with `--max-usd = spend.py remaining − 150`.
   The core compares it with its own `spend.jsonl`, which undercounts the real cost 2–3.5× (no box time between
   cells, no EBS, no Jev), so it practically never trips. It is a backstop, not the budget.
2. **The honest stop, `STOP_AT` = budget − reserve = $10,000 − $800 = $9,200** (was $5,000 − $400 = $4,600). Every run of `spend.py` (the timer,
   or `spend.py remaining`) that finds the honest total at or over `STOP_AT`:
   - writes `RUN/STOP` for the **active lineage** (the driver's own rule, `scripts/lineages.py` `active_lineage`: an
     open lineage with `ADOPTION-RULE.md`, no `ended.json` and no started successor) with the text `budget: honest
     total $X of $10000 crossed $9200 (scripts/spend.py <as_of>); the generation in flight finishes, then the
     lineage ends`. Only if there is no STOP: another owner's STOP is **never overwritten** (the budget STOP is
     written on a later run, once that STOP is lifted, while the total is still over the line);
   - the first time only: `BUDGET-STOP` in the spend dir and a change-ledger row (`side: teacher`, `actor:
     spend-tracker`, `kind: note`, `subject: budget`) in the active lineage.

   It is idempotent: later runs change nothing. The core finishes the generation in flight and exits with
   `STOP file: budget: …`; the lineage driver treats a `budget:` STOP as a real end: the final if it promoted
   anything, `ended.json`, STATUS, the archive sync, then `runs/BLOCKED-budget` and no next lineage
   ([Lineage driver](lineages.md#two-budgets)).

**The reserve** (`JH_BUDGET_STOP_RESERVE_USD`, default $400) is what is still spent after the stop: the generation
in flight (~$150–250) and a final (~$50–100), with ~$50–150 headroom for the 15-min timer cadence and box
shutdown. After the stop the remaining money (about $400) is not used by anything automatic; raising the budget
(`JH_BUDGET_USD` in `jh-spend.service` and `JH_TOTAL_USD` for the driver) and removing `runs/BLOCKED-budget` and the
lineage's STOP is a human decision.

## Spend

The core's `spend.jsonl` (`node core/cli.ts spend --out <run>`) is not the total. It prices cells, not boxes:
each shift is charged its share of a box while it runs, so idle box time (Jane's nights between rehearsals,
gaps between generations), boot and gate time, the parity/probe/smoke campaigns, root EBS and public IPv4 never
reach it, and Jev's model calls are not priced at all. On Nov 17 the tracker put lineage 1 at about 2× the core's
figure and lineage 2 (mid gen 1) at about 3.5×.

### Where the numbers come from

| category | source | price |
|---|---|---|
| `gpu_boxes`, `cpu_boxes` | Every instance the fleet controller ever ran: `fleet/state.json` boxes, `fleet/mutations.jsonl` launches, and a live `describe-instances` on the `exowatt:controller=jane-hegemon` tag in each fleet region. Running intervals come from **CloudTrail** `lookup-events` per instance (RunInstances, StartInstances, StopInstances, TerminateInstances, including spot interruptions, which show up as Stop/Start by user `InstanceTermination`). | Spot: the AZ's **spot price history** (Linux/UNIX), integrated piecewise over each interval. On-demand: list price (`fleet/config.py` `TYPES`). Fleet `usd_h` only when no history exists. |
| `ebs` | Root volume from the RunInstances request in CloudTrail (GPU boxes: 1000 GB gp3, 8000 IOPS, 700 MB/s; CPU boxes: 200 GB gp3). Billed from launch to termination, **stopped boxes included**. | gp3 list: $0.08/GB-month, $0.005 per IOPS-month above 3000, $0.04 per MB/s-month above 125 (≈ $0.178/h per GPU box). |
| `ipv4` | One public IPv4 per box while running. | $0.005/h. |
| `jane_nights` | `rounds/*/night/night.json` `llm_usd` (phi's own usage cost). A night without a `night.json` (killed, voided, still running) is priced from its `phi.jsonl` usage, as `night/run.py` does. `rehearsal_usd` is **not** added: rehearsal cells ran on the boxes, which are already counted. | Gateway Opus 5.5 list, as recorded by phi. |
| `jane_realtime` | Cell rows `usd_realtime` in every `rounds/*/arms/*.json` (dev, guard, day and rehearsal arms). | As the floor's realtime client priced it (gateway cost header, else Opus list). |
| `jev` | `jev_calls.jsonl` token `usage` of every Jev call (`src` `l2`), across `runs/`, `janegate/`, `smoke/`, `mjprobe/`; identical copies count once (by content hash). | **Assumed** $4 / $20 per M input/output tokens (the gateway's Opus 5.5 list). Jev is TypeSafe System One (`api.typesafe.ai/v1/systemone`, `learning/vla/jev/client.py`); TypeSafe publishes no per-token rate, so the tracker uses a deliberately high one. Override with `JH_JEV_USD_PER_MTOK=in,out`. |
| `drafter` | The core's `spend.jsonl` `drafter` rows: Bedrock tokens at list (`core/spend.ts`), content-filtered re-sends included (`core/drafter.ts` records every request). | Bedrock Opus 5.5 list. |
| `vla_train`, `vlm_train` (itemised; `<skill>_train`) | D59/D61, lineage 4+: the learned skills' gen-level training jobs, `rounds/*/<skill>.json` and `<skill>-invalid.json` `usd` / `gpu_min` (vla/job.py: box time from acquisition to clean-up at the box's $/h). Itemised per lineage (jobs, invalid, cached): jobs on our own GPU boxes are already in `gpu_boxes`, so **never added to the total a second time** (as D53's night jobs); a job billed elsewhere sets `billing: "service"` and is listed as `outside_boxes_usd`. | The box's fleet `usd_h` (the whole box's price: conservative). |
| `vlm_train`, `vlm_infer` (added) | D61: the look skill's managed jobs, from its own ledger `/data/jane-hegemon/vlm/jobs.jsonl` (one row per SageMaker training / eval job, written by `vlm/sm` at job end, and per labelling batch; the last row of a job counts once). SageMaker is not EC2, so these are **added to the total**: `vlm_train` (training, eval, labelling), `vlm_infer` (managed inference, if ever used; inference on our lane boxes is in `gpu_boxes`). Lineage = the job's run when it is a lineage run, else outside-lineages; campaign = the job's tag (`jh-vlm` for smokes). | `BillableTimeInSeconds` x the instance's on-demand training price (Pricing API, pinned in `vlm/sm/config.py`) at job end, not Cost Explorer; labelling: the calls' own usage x list price. |

### Attribution

- **Per lineage.** Box time of the lineage lane campaign (`jh-l<N>`, default `jh-l1`) goes to the lineage whose
  window it falls in: a lineage owns the time from its first `events.jsonl` row to the next lineage's first row
  (the newest lineage: to now). Box time before lineage 1 and every other campaign (parity, MuJoCo, probes,
  smoke) is `outside-lineages`. LLM spend goes to the lineage of the run dir it was logged in; `smoke-real-1`,
  `janegate/` and the other non-lineage dirs are `outside-lineages`.
- **Per campaign.** Box costs by the box's `exowatt:lane-pool` campaign. LLM spend logged under `runs/` counts
  to the lane campaign; `janegate/`, `smoke/`, `mjprobe/` to their own.

### Known gaps

- **Hegemon's own agent sessions** (overseer, workers, reviewers on phi) are not counted. They bill to Felipe's
  gateway key along with every other session and cannot be separated.
- **Jev's rate is assumed** (above). Jev calls that logged no usage (the `l1` fallbacks) count as zero.
- **Retried cells:** a retried attempt's row is replaced, so its Jane realtime calls are lost (a few cents so
  far). The call logs' own `l2j` usd is kept in `total.json` (`llm.jane_realtime_call_log_usd`) as a check.
- Data transfer, snapshots, CloudWatch and CloudTrail are not priced (small at our volume).
- An instance-initiated shutdown leaves no CloudTrail event. The interval is then closed at the live state's
  transition time, else at the fleet's `ended_at` (`end_source` in `boxes[]` says which). A Start seen while
  already running (a missed stop) is counted as running, an upper bound, and warned.
- Repeated interruption Stops (`InstanceTermination` retries every minute) are ignored after the first: billing
  stops when the instance enters `stopping`.
- **No Cost Explorer cross-check.** The fleet's tags (`exowatt:controller`, `Project`, `exowatt:lane-pool`) are not
  activated as cost-allocation tags in the payer account (checked Nov 17: all spend lands in the empty tag
  bucket), and resource-level Cost Explorer data is not enabled. The tracker re-checks every 6 h and reports
  `cost_explorer.status`. Activating `exowatt:controller` in the payer account would give an exact daily check
  about 24 h behind.
- When AWS auth fails (an expired SSO session) the run keeps the last cached CloudTrail and describe data and
  counts a box last seen running as running until now (an upper bound), with a warning.

### Outputs

All under `/data/jane-hegemon/spend/`:

| file | what |
|---|---|
| `total.json` | `total`, `budget` (10000), `remaining`, `alert` (at `alert_threshold`, 8000), `budget_stop`, `stop_at` (9200), `stop_reserve`, `as_of`; `by_category`, `by_lineage`, `by_campaign` (each with every category and `total`); `burn_usd_per_h` (boxes running and stopped right now); `core` and `core_vs_tracker` (the core's own per-lineage figure next to ours); `boxes[]` (per instance: intervals, run hours, compute/EBS/IPv4 USD, price and end sources); `llm` detail (nights, Jev tokens, assumed rate); `cost_explorer`; `warnings`; `gaps`. |
| `history.jsonl` | One line per run: `as_of`, `total`, `remaining`, `by_category`, `by_lineage`, `burn_usd_per_h`; from Nov 19 also `by_campaign` (totals), `burn_6h_usd_h` and `fleet_run_rate_usd_h`. The burn is the slope of these rows ([Burn and runway](#burn-and-runway)). |
| `total.json` `runway` | `burn_6h` / `burn_24h` (`hours`, `from`, `to`, `usd`, `usd_h`, `fleet_usd_h`, `llm_usd_h`, `other_usd_h`, `by_category_usd_h`, `by_campaign_usd_h`), `fleet_run_rate` (`usd_h`, `as_of`, `by_campaign`), `hours_to_stop` / `days_to_stop`, `stop_eta` (UTC) and `stop_eta_et`, `hours_to_alert` / `days_to_alert`, `alert_eta` / `alert_eta_et`, `over_stop`, `burn_alert` (`armed`, `active`, `fired_at`, `fired_burn`, `below_since`), `line` (the runway sentence LAST.md and STATUS print). |
| `ALERT-BURN45` | Present while the burn alert is active: the 6 h burn passed $45/h. JSON: `ts`, `burn_usd_h`, `threshold_usd_h`, `total`, `days_to_stop`, `stop_eta(_et)`, `contributors` (fleet / LLM / VLM-jobs $/h from the 6 h slope, the 6 h slope by category and by campaign, the fleet run-rate by campaign), `lineage`, `summary`. Removed when the alert re-arms. |
| `burn-alert.json`, `burn-alerts.jsonl` | The alert's state, and one line per firing and per re-arm. |
| `SUMMARY.md` | The same as tables, for people. |
| `BUDGET-STOP` | Written once, the first time the total reaches the budget stop ($9,200): timestamp, total and what happened to the active lineage's STOP. |
| `ALERT-8000` | Written once, the first time the total reaches the alert line, $8,000 (timestamp and total; the file is named for the line, so the $5,000 budget's would have been `ALERT-4000`). The same run appends a change-ledger row (`side: teacher`, `actor: spend-tracker`, `kind: note`, `subject: budget`) to the active lineage's `change-ledger.jsonl`. |
| `cache/` | CloudTrail per instance (frozen an hour after termination), spot price history per AZ and type, describe state, per-file scan results keyed by size and mtime. Deleting it forces a full rebuild (about 30 s). |

### Burn and runway

`scripts/runway.py`, called by every `spend.py` run before it writes `total.json` (so every 15 min). It changes
nothing but its own files and one event line.

- **Burn** is the honest total's slope over a trailing window: `(total now − total of the last history row at or
  before now − W) / the hours between them`, for **W = 6 h** (the headline number) and **24 h** (context). A window
  needs history over at least half its length, else it is `null` and the line says so. The same slope per
  category gives the split: **fleet** = `gpu_boxes + cpu_boxes + ebs + ipv4`, **LLM** = `jane_nights + jane_realtime
  + jev + drafter`, **VLM jobs** = `vlm_train + vlm_infer` (SageMaker and labelling calls).
  Night LLM cost lands when a night writes its `night.json`, so the 6 h number moves in steps; that is the spend.
- **Fleet run-rate** is a different number and is shown next to it: what the fleet controller says its running boxes
  accrue right now (`fleet/status.json` `usd_h_total`, the figure `python3 -m fleet status` prints), with $/h by
  campaign. It is an instant, not a slope, and has no LLM in it.
- **Runway** = `(9,200 − honest total) / 6 h burn` hours to the hard stop, and `(8,000 − total) / 6 h burn` to the
  alert line, with the projected times in ET (rounded to the hour; Felipe reads ET). Over the stop, or with no burn,
  there is no runway number and the line says why.
- **Burn alert.** When the 6 h burn passes **$45/h** (`JH_BURN_ALERT_USD_H`): `ALERT-BURN45` (above) and one
  `spend-burn-alert` line in the running lineage's `events.jsonl` (the driver's active lineage; none → the file
  only), so Hegemon sees it in `LAST.md`'s flags and the console's feed. It fires **once per crossing** and re-arms
  only after the 6 h burn has stayed **below $40/h for 2 h** (`JH_BURN_REARM_USD_H`); a reading at or over $40/h
  restarts that clock. No STOP, no hold, no other side effect: what to do about the burn is Hegemon's call.

Where it shows: `LAST.md` (the line after the spend line), each lineage's `STATUS.md` (a `Spend and runway` block
refreshed with the first-time block every generation), `SUMMARY.md` (`**Runway:**`) and the Ansible console's status
line (`runway 7.5 d at $44/h`, carried by the publisher's `spend-runway` event; [Observability](../concepts/observability.md#spend-and-runway-nov-19)).

```text
- runway: 7.5 days at $44/h (6 h burn; fleet $19/h, LLM $20/h, VLM jobs $5/h) → hard stop ~Nov 26 8 AM ET; $8,000
  alert in 6.4 days (24 h burn $28/h; fleet run-rate now $21/h)
```

### Commands

```bash
python3 scripts/spend.py              # run: refresh and write total.json, history.jsonl, SUMMARY.md
python3 scripts/spend.py remaining    # prints budget - total, e.g. 4584.32 (recomputes if total.json is > 20 min old)
python3 scripts/spend.py show         # print SUMMARY.md
python3 scripts/spend.py selftest     # arithmetic checks (intervals, lineage split, spot integration, EBS)
python3 scripts/spend.py --no-aws     # cache and fleet state only
```

The lineage driver sets the next lineage's `--max-usd` from `spend.py remaining` (leave headroom: the number is
the whole effort's remaining budget, not the lineage's), and shows the honest total and remaining from `total.json`
on every tick in `/data/jane-hegemon/driver/LAST.md`.

### Schedule

`jh-spend.timer` (systemd user) runs `jh-spend.service` every 15 min with `Persistent=true`. The service is a
oneshot at `Nice=19`, idle I/O, `CPUQuota=100%`, `MemoryMax=1G`, with `timeout 170` on the script. It runs
from a detached worktree of `origin/main` at `/data/jane-hegemon/spend/repo` and refreshes it first, so it is
never the live lineage checkout. A cached run takes a few seconds; a run with cold caches about 30 s.

```bash
cp scripts/systemd/jh-spend.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jh-spend.timer
systemctl --user list-timers jh-spend.timer
journalctl --user -u jh-spend.service -n 20
```
