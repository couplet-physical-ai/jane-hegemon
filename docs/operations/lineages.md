# The lineage driver

Felipe's standing order: **the loop never stops.** When a lineage ends (plateau, its generations or the bar), its
final runs if it promoted anything, and the next lineage is frozen and started right away, then the next, through
crashes. The only stop is a real hard blocker. There is no budget (D101, Nov 23; it superseded D35/D57's total and
stop): nothing stops, holds or is sized on money, and spend is not tracked or reported.

`scripts/lineages.py` does this as the systemd user unit `jane-lineages.service` (`scripts/systemd/`). It makes one
decision a minute and is cheap: every long thing it starts (a lineage, a final, a freeze, an archive sync) is a
transient unit of its own, so stopping or restarting the driver never touches a running lineage.

## The loop

The **active lineage** is the lowest `runs/lineage-N` that has an `ADOPTION-RULE.md`, has no `ended.json` and has no
started successor (a lineage whose successor has a `state.json` is superseded: lineage 1). When there is none and
the highest lineage has `ended.json`, the driver is **between lineages** and prepares lineage N+1.

| state | how the driver sees it | what it does |
|---|---|---|
| running | `jane-lineage-N` is active | waits; records the unit's arguments and checkout in `driver.json` (once per invocation) |
| final running | `jane-lineage-N-final` is active | waits for `final.json` |
| helper active | another `jane-lineage-N-*` unit (e.g. `jane-lineage-2-boundary`) or `jh-freeze-lineage-N` | waits: that tool owns the restart |
| retired budget STOP | `RUN/STOP` starts with `budget:` (the retired spend tracker's; nothing writes it since D101) | **set aside, never an end**: renamed `STOP.retired-budget-<UTC>` (a change-ledger row and a `note` event), running or not; a core that stopped on it is resumed with its recorded arguments |
| STOP | any other `RUN/STOP` exists and the unit is not running | **nothing.** The STOP's owner restarts or ends the lineage. The driver never deletes a STOP |
| STOP lifted | a STOP the driver saw is gone, or the last stop line is `STOP file: …` and `STOP` is gone | waits 15 min for its owner (who usually restarts by hand), then resumes or restarts with the same arguments |
| crashed | the unit exited without a stop line (a `hegemon: …` error, a kill, an OOM, a failed start) | restarts the same lineage (see Crashes) |
| real end | the last stop line is `plateau: …`, `bar … met` or `ran N generation(s)` with `state.gen` at the pre-registered total | final if promoted, then `ended.json` (see Ending a lineage). The core's own `budget: $X >= $Y` (an old `--max-usd`) is no end since D101: resumed without `--max-usd` |
| not started | frozen (rule in the run dir) but no `state.json` and no `lineage.log` | verifies the digest, starts it |
| between lineages | the highest lineage has `ended.json` | exam, rule, seed, pull, freeze, start (see The next lineage) |

The outcome of a run is read from `lineage.log`, after the last start marker (the driver's `lineages: start|restart|
resume` lines, `boundary-restart: restarted`, `started jane-lineage-N ->`, and the log size when the driver first saw
the current invocation): the core's last `{"stopped": …}` JSON (its `run` exit line), or its last `hegemon: <error>`
line, whichever is later. A `ran N generation(s)` stop below the rule's `or 8 generations` (a lineage started with
fewer) is resumed, not ended. Nothing is decided in the first 2 min after the log last changed.

### Crashes

A crash restart is `scripts/lineage.sh start N --generations <rule total − state.gen> --candidates K [--max-usd D]
--bar B` with K, D, B from the unit's last `ExecStart`. `--max-usd` is passed only for a lineage that ran with one
(lineage 8: 4512, far above what it can reach; D101 leaves it rather than restart it); lineages from 9 on start
without it, and the core then checks no spend. If the driver never saw it run, D is the latest operator change in the
change ledger (`change-applied`, subject `max-usd`, "--max-usd A -> B"), else the rule's `--max-usd`, else none.
The core resumes: `state.json`, the generation record, a drafted generation's candidates (hegemon#12) and every
cached arm. It resumes only from the checkout the lineage froze in, so before any restart the driver checks that
the lineage's recorded checkout is `~/src/jane-hegemon` and that `cli.ts domains` there gives the frozen digest
(`state.json` `examDigest`; lineage 2: `8f733e677d6e442c`). Otherwise it blocks; it never restarts from another
directory. Backoff after a crash is 0, 1, 2, 4, 8
min. **Five crashes in 2 h** write `RUN/BLOCKED` (the reason and the log tail), put `BLOCKED: …` on the first line of
`LAST.md`, and from then on the driver retries **hourly**. `RUN/BLOCKED` is cleared when the lineage gets past the
generation it was stuck in, or ends. A crashed final is resumed the same way (the core's `finalPass` resumes from its
`finalStarted` state and cached arms; the Vault's released cells stay in `RUN/heldout/`).

## Ending a lineage

1. **Final.** If `state.promotions` is non-empty and there is no `final.json`: `scripts/lineage.sh final N` (unit
   `jane-lineage-N-final`, log `RUN/final.log`), then wait for `final.json`. No promotion: no final; the champion is
   the seed and the lineage's Vault set stays sealed.
2. **`RUN/ended.json`**: `{lineage, ended_at, reason, gen, champion, promotions, adopted, final, spend_usd,
   examDigest, checkout}`. `final` is the criteria summary, or "not adopted: no promotion…".
3. **Ledger.** Without a final, a `lineage-not-adopted` change-ledger row (and its `NOTES.md` line), as the core
   writes one after a final.
4. **Events** in `RUN/events.jsonl` (the console's schema, [Observability](../concepts/observability.md)): `stop`
   `{reason}`; without a final `lineage-not-adopted` `{reason, champion}`; a `note` `{side: system, actor:
   lineages, summary}`. The final itself reaches the console as the core's `final.json`.
5. **STATUS.** An `## Ended` section appended to `lineages/lineage-N/STATUS.md`, pushed to main.
6. **Archive.** `scripts/archive.sh sync --reason lineage-N-end` as the transient unit `jh-archive-lineage-N-end`,
   when the script exists (the permanent S3 archive; its absence is tolerated).

### No budget (D101)

There is no budget stop and no spend line. `LAST.md` is: state, last action, next step, the archive line. An old
`runs/BLOCKED-budget`, an old `ended.json` `budget_stop` or an old `budget:` STOP ends and blocks nothing.
`/data/jane-hegemon/spend/` stays as history ([Spend](spend.md), retired).

The last line is the archive (`scripts/archive.sh` files in `/data/jane-hegemon/archive/`): `- archive: ok, last
sync <time> (<reason>)` (the last `sync done` in `archive.log`, else `INDEX.json` `updated`), then `; health: …` from
`archive/health.json`; `- archive: auth failing since <time>` while `STALLED` exists; and once `STALLED-1H` exists,
**line 1** of `LAST.md` (line 2 when the driver is `BLOCKED`) becomes:

```text
STALLED: archive sync cannot authenticate for over 1 h (since <time>); needs `aws sso login --profile exowatt-sso`
```

Otherwise, when the last `archive.sh health` (every 15 min, `jh-archive-watch.timer`; written to
`archive/health.json`, at most 2 h old) found a problem, that line is its first ALERT:
`ARCHIVE ALERT: <alert> (+K more) (archive.sh health, <time>)` ([Data archive](data-archive.md#time-limits-and-health)).

To end a lineage that is stopped for good (a STOP that nobody will lift): `scripts/lineages.py end N --reason TEXT`.
It writes `RUN/END-REQUEST`; the driver then ends the lineage as above (final if promoted) and moves on.

## The next lineage

Lineage N has ended; the driver prepares N+1. Every step is idempotent and recorded in `runs/lineage-N/driver.json`
`boundary`, so a restart of the driver resumes where it was.

1. **Adopted harness.** If lineage N was adopted, the champion's four harness files (`state.champion.files`) are
   committed into `jane/` on main, after its final and before the freeze. The core seeds every lineage from `jane/`.
2. **Seed library** → `runs/lineage-(N+1)/seed-library/` (a copy) and `seed-library.json` (which, its sha, why).
   - Adopted: the champion's nights in night order (`rounds/<champion>/round.json` `library_outs`); the first whose
     `files_sha` differs from its round's `library_in` (it shipped a new rN). If none shipped, `library_in`.
   - Not adopted: lineage N's own seed library (its `seed-library/`, else its seed round's `library_in`, i.e.
     `libs/base-r1`), and `jane/` as it is on main. A difference between `jane/` and lineage N's seed is noted in the
     seed line, never reverted.
   - `scripts/lineage.sh` sets `JH_BASE_LIBRARY=RUN/seed-library` (and `JH_SEED_LABEL`) **only** when that directory
     exists; `stage/round.py` `base_library()` uses it as every round's starting library. Lineages 1 and 2 have none,
     so they keep r1 from the frozen lab tree (`stage/tests/test_base_library.py`).
   - Fixed before any number of lineage N+1 exists, and written into its rule.
3. **No budget** (D101). Nothing is read about money; lineage N+1 gets no `--max-usd`.
4. **Exam.** A hand-written `pack/exams/lineage-(N+1).json` on origin/main wins (Hegemon writes lineage 3's, with
   the D30–D34 keys). Only if it is missing: a copy of `lineage-N.json` (same instrument and seeds) with
   `heldout_tokens_file` cleared, so the Vault draws a fresh held-out set at the freeze. Committed and pushed.
5. **Rule template.** A hand-written `pack/ADOPTION-RULE.lineage-(N+1).md` wins (it may use `{{SEED}}`, which
   `freeze.sh` fills from the driver; an old `{{MAX_USD}}` is filled with "none (D101: no budget)"). Otherwise it is
   generated from lineage N's: the lineage number and a "what changed" block (the exam diff, the exam's `_doc` when it
   changed, the seed); lineage N's budget sentences (`**Budget:** …`, `--max-usd …`, the honest budget stop) are
   dropped. History ("Lineage 1 showed…") is not renumbered. Committed and pushed.
6. **Live checkout.** `~/src/jane-hegemon` gets `git pull --ff-only` here and **only** here, when no `jane-lineage-*`
   or `jh-freeze-*` unit is active. Allowed dirt: untracked `.pi/` and `xclaim.pid`, and the Vault records a final
   leaves (`vault/digests/lineage-N.{json,log.jsonl}`), which are committed first (then `pull --rebase`). Anything
   else blocks.
7. **Archive** sync of lineage N (above): `archive.sh sync --lineage lineage-N --reason lineage-N-end` as the
   transient unit `jh-archive-lineage-N-end` with `RuntimeMaxSec` = max(4 h, 3 x the predicted sync,
   `scripts/fit_timeouts.py`) and `JH_ARCHIVE_SCOPED=1` (the sync stays in the unit's cgroup, so the limit ends it). From
   lineage 11 on it is not started when lineage N's archive is already verified after its end (a sync and verifier run
   by hand before the boundary) or when a sync of lineage N is running (a second one would only wait on `fast.lock`).
7a. **Archive gate** (jh-archive-gate; overseer, Nov 28 2026, from lineage 11's end on, `ARCHIVE_GATE_FROM`): no
   checklist, freeze or start of lineage N+1 until lineage N's archive is **verified**:
   `/data/jane-hegemon/archive/verified/lineage-N.json` (`archive/bin/verify_sums.py --lineage N --stamp`: every file's
   ETag/md5 or checksum against S3) has `ok: true`, its `ts` is newer than `runs/lineage-N/ended.json` and not older
   than the latest `lineage-N-end` boundary row in `INDEX.json`, its `end_sync.ts` is that row, and its `refresh`
   (`archive/bin/verify_refresh.py --lineage N`, started after this boundary's step 7) is ok. The refresh exists
   because the driver keeps writing lineage N's bookkeeping during the boundary (Hegemon, Nov 28 23:00Z): every file
   changed since the stamp's `verify_started` is either one of the allow-listed top-level driver files (`driver.json`,
   `events.jsonl`, `change-ledger.jsonl`, `NOTES.md`, `STATUS.md`, `ARCHIVE_ALLOW`; listed with whether S3 has them as
   they are now; they reach S3 with the next sync of the run dir) or re-verified against S3 (size and md5/multipart
   ETag; sealed paths size only). The verifier the driver starts gets the same list as `--live-allow`. While it is not:
   - a sync of lineage N running (its unit or an `archive.sh sync … lineage-N` process): wait;
   - the verifier running (`jh-archive-verify-lineage-N-*` or a `verify_sums.py --lineage N` process): wait;
   - no `lineage-N-end` row after `ended.json`, or a stamp that is not ok because something is missing or differs (or
     the sync or read-back failed): the end sync again, at most every 6 h (`END_RESYNC_S`; step 7's start counts);
   - verified but no refresh after step 7: the driver starts `verify_refresh.py` as `jh-archive-refresh-lineage-N-<k>`
     (2 h limit; at most every 15 min, `REFRESH_RETRY_S`); a refresh that finds a changed file S3 does not hold as it
     is now: the end sync again (as above);
   - otherwise (no stamp, a stale one, a live file during the check): the driver starts the verifier itself, at most
     hourly (`VERIFY_RETRY_S`), as the transient unit `jh-archive-verify-lineage-N-<attempt>` (a fresh name per
     attempt and no `--collect`, so a failed run stays visible to `archive.sh health`) with `RuntimeMaxSec` from
     `fit_timeouts.py --verify-limit`, resuming the stamp's own `verify_out` directory.

   Each tick `LAST.md` line 1 is `BLOCKED: lineage N's archive not verified: <why>`; the check is re-made on the next
   tick and comes before everything else once step 7 ran (steps 1-7 are not redone, and the hourly `boundary_blocked`
   gate never holds it). The gate keeps its own record in `driver/archive-gate-lineage-N.json`, never in lineage N's
   run dir (an ended lineage's files must stay still while they are verified). **Override:** a reason written into
   `/data/jane-hegemon/driver/ARCHIVE-WAIVED-lineage-N` (an empty file is no waiver); the pass is logged in lineage N's
   change ledger (`subject: archive-gate`), `driver.log` and its events. Passed (verified or waived) is recorded as
   `boundary.archive_verified`. The same check is `scripts/lineages.py archive-check N` (read-only, exit 0 verified or
   waived, 4 not), which `scripts/freeze.sh N+1` runs before the Vault draws (lineage 12 on, once lineage N ended): a
   driver process older than the gate pulls that `freeze.sh` at step 6 and is refused there.
7b. **Boundary checklist** (D104), printed in the driver log and in every dry tick, before the freeze:
   - **Generation 1's required candidates** on the new exam and seed, asked of the pack itself
     (`Pack.requiredDrafts` via `node`, nothing re-implemented): `generation 1 required candidates: none`, or each one
     with its start library and whether the seed library descends from it (by the records: the touch graft's base,
     each lineage's `seed-library.json`, the `round.json` whose `library_outs` it is). "DESCENDS" means that candidate
     throws away the seed's learned library (D104).
   - **Generation 0's conformance check against the new exam**: the host rows of `stage/conformance.py`
     (`host_checks`: the round's exam readers and its compile path via `compiled_checks`; no box, nothing launched),
     in the environment `lineage.sh` gives the core (`JH_EXAM`, `JH_LAB_COMMIT`, `JH_BASE_LIBRARY`), each row
     want/have; and **the night's use-time checks** on the sets the exam names, exactly as the night and the skills'
     data readers call them (D106: `night.framesextra` populate's admission of the `night.frames_extra` set, the
     trainset's per-cell rule on every day-shift train cell, `vlm.data.multiscene_examples`, the `vla` key; a
     `LeakError` there is what stopped lineage 9's first night). A mismatch blocks the boundary (no freeze, no start; a dry tick says `CONFORMANCE: …`); the same
     checks run again just before every driver start.
   - A checklist row that cannot run (the pack, the conformance module or a use-time reader fails to load or run)
     says `CHECKLIST FAILED TO RUN: …` and blocks exactly like a mismatch (no freeze into an unchecked exam).
     `JH_BOUNDARY_CHECKLIST=0` (or the core's `JH_CONFORMANCE=0` for generation 0's checks) in the driver's
     environment is the operator's switch to go on without it; the log says OFF. The pack is run with the core
     beside it (`HEGEMON_CORE`, `~/src/hegemon`), whatever the checkout's parent holds.
8. **Freeze.** `scripts/freeze.sh N+1` in the live checkout, as the transient unit `jh-freeze-lineage-(N+1)` (log
   `runs/lineage-(N+1)/freeze.log`). When the exam sets `seed_check` (lineage 3+, D40) it first refuses (exit 3) a
   lineage whose dev / guard seeds were ever used: earlier exams, the train block, every run dir under
   `/data/jane-hegemon`, the repo's parity results (`stage/seedcheck.py`, writes `/data/jane-hegemon/seeds/used.json`)
   and the Vault's ledger (`vault check-overlap --scope ledger`, counts only). The seed check reads each source once and
   keeps a per-source cache of every ended lineage's run dir (`/data/jane-hegemon/seeds/cache/`, keyed by the files'
   path/size/mtime/ctime/inode; anything else is read in full); it prints "N of M sources from the cache" and its
   elapsed seconds and refuses on its own at 1740 s (exit 3, out of time). Fill the cache before the gap, while the
   lineage runs, with `python3 -m stage.seedcheck --warm-cache --max-mb-s 12` (the rate cap is in the reader: the
   cgroup IO knobs and ionice do nothing on the devbox) and check it with `python3 -m stage.seedcheck --cache-status`
   (exit 1 if an ended lineage has no valid entry). The driver bounds the whole freeze at 2400 s. The draw then avoids every used seed and
   the Vault checks the drawn held-out set against them. It draws and seals the held-out set, computes the digest,
   commits it, fills and registers the rule. A race with another pusher is rebased and the digest re-checked; "HEAD is not origin/main"
   is retried after a fresh pull; anything else (a seed overlap included) blocks for an hour.
9. **Start.** The digest in the run dir's rule, the `lineage N+1 frozen: exam …` line and `cli.ts domains` in the
   live checkout must agree, the checkout must be clean, and the seed library must still have its recorded sha.
   Then `scripts/lineage.sh start N+1 --generations 8 --candidates 3 --bar 0.95` (no `--max-usd`, D101), `systemctl
   --user enable --now jh-archive-boundary@lineage-(N+1).path` (if the template is installed), a `note` event, and
   `lineages/lineage-(N+1)/STATUS.md` (checkout, commit, exam, Vault, rule, seed, changes), pushed.

### Two checkouts

The exam digest of lineages 1–2 hashes frozen files by absolute path (D29), so a lineage is frozen, started,
resumed and finalled from **one** path: the live checkout `~/src/jane-hegemon` (recorded as `checkout` in
`driver.json` and the STATUS). The driver's own commits (STATUS, the exam copy, the rule template, the adopted
harness) are made in its scratch clone `/data/jane-hegemon/driver-checkout`, reset to origin/main before each, and
pushed. The unit runs `lineages.py` from that clone; it re-reads origin/main every 10 min and restarts itself (exit,
`Restart=always`) when the driver changed.

### Re-entering a boundary (D104)

A boundary is re-entrant. Its exam-building steps (graduation, era-2 rotation and trim, the pool join, D90, the carry)
run once: lineage m's `driver.json` `boundary.exam_final` records that they finished, and once the Vault has drawn
lineage N+1 (`vault/digests/lineage-(N+1).ft.json` or `.json` on main, or the exam's own `first_time.split_draw`
with its `lineage-(N+1).ft-tokens.json`) the exam's task lists are never recomputed: after the first-time split
`first_time.tasks` is the dev list and the held-out tasks are git-removed, so a recompute would read the split exam
as an unbuilt one (D104: the ready pool's held-out tasks "joined" again and the exam would have been rewritten).
A re-entered boundary therefore does exactly: live sync, checklist, freeze, start.

### Re-freezing a lineage before its first verdict (`refreeze`)

When lineage N's exam or rule must change after its freeze and before any generation verdict (D104), stop the
lineage, then:

```bash
systemctl --user stop jane-lineage-N           # the unit must be inactive (the driver may keep running)
timeout 3000 python3 scripts/lineages.py refreeze N --why "D1xx: what changed and why" --dry-run   # read it
timeout 3000 python3 scripts/lineages.py refreeze N --why "D1xx: what changed and why" [--tag d1xx]
```

It refuses while `jane-lineage-N` (or a helper, or its freeze) is active, when lineage N-1 has not ended, when lineage
N+1 exists, when lineage N has a `gens/gen-*/record.json`, or when `driver/HOLD-boundary` exists. Under the driver's
tick lock (`driver/tick.lock`; the loop skips its ticks meanwhile) it moves lineage N's started files (the run dir's
`ADOPTION-RULE.md`, `state.json`, `lineage.log`, `rounds/`, `gens/`, `evals/`, `conformance/`, `capacity.json`,
`seed/`, its `driver.json` and the full `events.jsonl`) into `runs/lineage-N/_void-<tag>/`, keeps
`change-ledger.jsonl`, `freeze.log`, the seed dirs (`seed-library*`, `seed-harness*`) and the events from before the
last freeze, keeps only the boundary's keys in `driver.json` (planned, checkout, seed, previous), pops lineage N-1's
boundary freeze fields (`frozen`, `freeze_rc`, `live_commit`, …; copy `driver.json.void-<tag>`), writes a ledger
note, and runs the boundary: live sync, checklist, freeze. It does not start the lineage: the driver's next tick
verifies the digest and starts it. Same Vault draws (a lineage is drawn once), same seed.

### Rehearsing a whole generation before the freeze (D106, `scripts/rehearse.py`)

D106: no freeze before one whole generation has run on the new exam and seed, away from the lineage's lanes. The
boundary checklist above is static (it reads code and sets); the rehearsal runs the lineage's own code paths for real,
small, in scratch:

```bash
OUT=/data/jane-hegemon/scratch/rehearse-l10-$(date -u +%Y%m%dT%H%MZ)
timeout 10800 python3 scripts/rehearse.py --exam pack/exams/lineage-10.json \
    --seed-harness /data/jane-hegemon/runs/lineage-10/seed-harness --seed-library /data/jane-hegemon/runs/lineage-10/seed-library \
    --out $OUT --book 6 [--carry FILE] [--champion-repeat]          # run it detached (systemd-run --user), poll $OUT/TABLE.md
```

| stage | what runs | real / shrunk |
|---|---|---|
| `preflight` | refuses an `--out` or seed under `vault/`, `sealed/`, `runs/`, `driver/`; copies the seed into `--out`; writes `REHEARSAL.json` (the marker every knob needs); `cli.ts domains` digest with and without the cap | real |
| `required` | generation 1's required candidates, `Pack.requiredDrafts` on the exam and seed (the boundary checklist's snippet); a forced start library is a FAIL (D104) | real; `OUT/libs` = symlinks to every `/data/jane-hegemon/libs` entry except `rounds/` (a farm without the start-library packages hid the D104 fault: "its package is missing") |
| `conformance-g0` | `stage/conformance.py check`: host rows (exam readers, compile path) | real, read-only (the in-round gate's repair re-stages boxes and is not run) |
| `usetime` | the night's use-time readers on the exam's real sets (D106: frames_extra admission and pick, trainset per-cell rule, vlm multiscene, vla key) | real |
| `conformance-g0-boxes` | the box probe of the booked boxes, once the core's first lane is up (the bundle is on the box) | real, read-only |
| `refarm` | D83 F_ref on the first-time dev cells (`stage.refarm run`, results in `OUT/refarm`) | capped (`--refarm-cap`, one per task first), 1 lane |
| `gen0-day`, `gen0-night`, `gen0-dev-off`, `gen0-dev-on`, `gen0-guard`, `gen0-state` | the hegemon core (`cli.ts run --pack pack --domain harness --generations 1 --candidates 1 --drafter bedrock`, `JH_EXAM` = the exam, `--out OUT/run`): stage.round's day shift, Jane's real night (workspace, trainset snapshot, frames_extra stations, and whatever she uses of rehearsals, GPU train, VLM refresh, the Rust code gate; the ship decision; library out under `OUT/libs/rounds/run/`), dev L2 off and on, guard (D63 guard-with-dev), the core's gen-0 record | every lane arm capped to a coverage subset (`--cap`, default 24); ONE night (`--nights`, the exam may ask 2); its wall cap at most `--night-min` (default 60: at 25 Jane judged no rehearsal could finish and shipped nothing, so the ship path went unexercised); the night's sandbox in `jh-rehearse.slice` (8G, 300% CPU); the night row says what Jane did NOT exercise |
| `night-gate` | `night.jlbuild gate` (Rust build, clippy, tests, replay on the day's logs) on the night's library_out, when Jane's night ran no gate (work dir under `/data/floor`: the sandbox refuses /data/jane-hegemon) | real, direct |
| `pack-side` | core `compare` + `selectionGate` + the pack's gate (families, regressions, first-time L2-on) on gen 0's dev arm self-paired (the code path, not a verdict), the per-family lines, the gen-1 dossier's sections, D83 F against F_ref | real; D105's pairing report needs gen 1's verdict and is listed as not run |
| `gen1-required`, `gen1-draft`, `gen1-day-start` | the core's gen 1: required candidates, ONE real draft through the pack's lint (allowlist, Veil vocabulary, exam leaks, novelty), its round's day shift starts; then the rehearsal stops the core | real, stopped after the first gen-1 shift (or 10 min) |
| `conformance-g1` | the same check again with the run's lanes on the boxes | real, read-only |

The coverage subset (`stage/rehearsecap.py trim`): one cell per task (profiles alternating, so touch faults on hard
cells run), one per profile, condition family and part (known / graduated / first-time) across the arm, then more
(task, family), (task, profile), (task, condition, profile) groups up to the cap; the lowest rep, so the L2-off and
L2-on arms pick the same cells. The core expects the capped counts (`pack.ts rehearseExpected`), so the rehearsal's
exam digest differs from the lineage's (the preflight row prints both); nothing from it is a lineage number.

The knobs (`JH_REHEARSE_CAP`, `JH_REHEARSE_NIGHT_MIN`, `JH_REHEARSE_NIGHTS`, `JH_REHEARSE_LAB_COMMIT`,
`JH_REHEARSE_BOXES`) are off unless `rehearse.py` sets them and **raise** when the run dir is under
`/data/jane-hegemon/runs` or `JH_REHEARSE_OUT` holds no `REHEARSAL.json`. Inside a rehearsal (`JH_REHEARSE_OUT` set)
stage.round's held-out cells refuse (no Vault release, ever). One box bundle per run: `JH_SRC_REF` = the checkout's
HEAD at the first launch (`OUT/src-ref`); the preflight row says when the checkout is dirty (the boxes then run HEAD,
the devbox the working tree). Lanes: `--book N` books through `scripts/era2_box.py` (held by an `era2_box.py run --
sleep` for the whole run, topped up as bookings free, at most 4 per box, a line in `era2/box-share.txt`), only on
boxes whose `READY.json` lab is the lab the lanes run: a shared box is never re-prepared. `--lanes-campaign
jh-era2-rehearse*` (only that name) uses an own campaign's boxes whole: stage.lanes prepares them to the exam's lab,
which is how an exam whose lab no shared box holds is rehearsed. `--boxes id:n,...` uses lanes the operator booked.
Under `JH_REHEARSE_BOXES=@OUT/boxes.json` stage.lanes uses only those boxes, counts only the rehearsal's own ledger
lanes against its booking, and never jh-l1 / jh-night / jh-mj / jh-parity. `--lab-commit SHA` (Hegemon, Nov 24: only
when no spare box holds the exam's lab) runs the lanes on that lab tree; the table's first line and exit say `lab
substituted …: pipeline faults caught, physics and scores not lineage N's`, and the conformance lab rows are listed as
expected mismatches. An exam whose lab no spare box holds needs an owned box prepared to it (`python3 -m stage
prepare`), not a shared one.

The end is `OUT/TABLE.md` (stage | ran real / shrunk how / skipped why | result | seconds) and exit 1 when a stage
raised, was skipped without a reason, or produced an empty result (0 cells, no library, no draft).
`--stage required conformance-g0 usetime --repo <checkout>` runs the static stages on another checkout's code (no
lanes; seconds): on the three faults of lineage 9's boundary (Nov 24) it fails `usetime` at 71d8605 (the cut-condition
rows, LeakError), `conformance-g0` at c552257^ (`compiled hooks within the exam`: the wrist hook unknown) and
`required` at f641da8^ (the forced `hybrid-start-library-2`).

## The research phase and the lineage's bet (Felipe, Nov 27)

Standing direction: **every lineage has a research phase and at least one researched new bet.** Gains so far came from
trying genuinely new ideas, not only from iterating the same approach, and they are getting harder to find.

**When.** While a lineage's nights and scoring run (idle time for Hegemon), so the next lineage's bet is ready by the
boundary. Lineage 12's research started at 23:50Z Nov 27.

**Research workers.** Bounded subagents, each with a hard cap (about 3 h), report-only, reading only (no boxes). Sources:
arXiv and lab blogs; CoRL, RSS and ICRA papers and robotics conventions; Hacker News; robotics news sites; X/Twitter
(researchers and lab accounts; if automated reading is blocked, the overseer gets it read another way). Topics: robot
learning, agents (skills, memory, self-improving harnesses, verifiers, curricula) and manipulation, aimed at the weak
families. Output: `/data/jane-hegemon/research/L<n>/digest.md` (per-source files beside it): for every idea the source
links, what it is, why it might help Jane on the weak families, cost, risk, how a result would be measured, and whether
we already tried it (decisions index).

**The bet.** Each lineage's plan names its bet: what it is, its source, how it enters (a drafted candidate, an arm, or a
change to the loop), and what result counts as success or failure, written BEFORE the result exists. It goes through the
same gate as everything else; no exception to the promotion rules. A failed bet measured honestly is a fine result.

**Keep-out.** Research never brings held-out material in. Every research brief excludes the held-out suite's source by
name (named in Hegemon's private briefs, not here) and forbids reading the sealed and held-out trees. Every digest is run
through the term audit (`/data/jane-hegemon/research/audit.sh`: the held-out word audit; with `--drafting EXAM` also the
Veil's vocabulary and `scripts/dossier_check.py`) before any of its text goes toward drafting or authoring. Nothing from
research may tell Jane that it is in a simulation.

## Files

| file | written by | what |
|---|---|---|
| `/data/jane-hegemon/driver/LAST.md` | every tick | state, last action and time, next step, the archive's state (no spend or runway line since D101); `BLOCKED: …` on line 1 when blocked, `STALLED: …` when the archive cannot authenticate for over 1 h. Hegemon reads it on its heartbeats |
| `/data/jane-hegemon/driver/driver.log` | on change | one line per state change or action |
| `/data/jane-hegemon/driver/BLOCKED` | a blocked tick | the first blocking reason (cleared on progress) |
| `runs/lineage-N/driver.json` | the driver | invocation (id, arguments, log offset), `args`, `checkout`, `restarts[]`, `final_starts[]`, `boundary{…}` (lineage N → N+1 steps), `planned`/`start_argv`/`commit`/`examDigest`/`seed` for lineages it started (`budget` in lineages started before D101) |
| `runs/lineage-N/ended.json` | a real end | the outcome (above) |
| `runs/lineage-N/BLOCKED` | 5 crashes in 2 h, or 5 failed finals | reason + log tail |
| `runs/lineage-N/END-REQUEST` | `lineages.py end` | an operator's end, consumed by the driver |
| `runs/lineage-N/seed-library/`, `seed-library.json` | the boundary | the lineage's base library and why |
| `runs/lineage-N/freeze.log` | the freeze unit | `freeze.sh` output and the driver's attempt markers |
| `runs/BLOCKED-budget` | nothing since D101 | history only: ignored |
| `runs/lineage-N/capacity.json` | the driver at the start of N ≥ 4 (D63), or the operator | the capacity plan: `planned_lanes` (capacity_check, the warm pool), `nights_max` (the night cap) |
| `/data/jane-hegemon/driver/warm-off` | the operator | pauses the D63 warm pool (no `fleet up`) |

## Operating it

```bash
cat /data/jane-hegemon/driver/LAST.md                 # what it is doing
python3 /data/jane-hegemon/driver-checkout/scripts/lineages.py status
python3 scripts/lineages.py tick --dry-run            # every decision it would make now, acting on nothing
python3 scripts/lineages.py tick --dry-run --assume 'stopped:plateau: 3 generations without a promotion'
python3 scripts/lineages.py tick --dry-run --assume crash      # (or stop-lifted)
systemctl --user stop jane-lineages                   # pause the loop (lineages keep running); start to resume
python3 scripts/lineages.py end N --reason "superseded by …"   # end a stopped lineage and move on
```

To stop a **lineage**, write its STOP (`scripts/lineage.sh stop N REASON`): the core stops at the next generation
boundary and the driver leaves it alone. Stopping the unit with `systemctl` instead looks like a crash and is
restarted.

**Stopping it by hand mid-generation** (a redraft, re-running a generation's nights): stop `jane-lineages` first, then
the lineage unit, then release the stopped runners' lanes before the driver restarts it, or the abandoned jobs'
reservations keep their lane slots (Nov 19: gen 3's nights got no Isaac lane for 49 min):

```bash
# stop the abandoned jobs' lanes on their boxes: stage.lanes BoxOps.stop (recorded pids only), per box
AWS_PROFILE=exowatt-sso timeout 600 python3 -m stage status --reap   # releases dead runners' lanes that are gone
```

`scripts/capacity_check.py` (jh-capacity, every 10 min) also reaps, so a lane left alive on its box is released once it
ends. Record the stop in the lineage's change-ledger (`operator-redraft` / `operator-rerun`, and `lane-capacity` for
the generation when its nights lost lanes) and in NOTES.md.

Install (once; the unit file is the repo's):

```bash
git clone -q https://github.com/Exowatt-Labs/jane-hegemon.git /data/jane-hegemon/driver-checkout
cp /data/jane-hegemon/driver-checkout/scripts/systemd/jane-lineages.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jane-lineages
```

Tests: `timeout 300 python3 -m unittest discover -s scripts/tests` (a fake world: fake units, `lineage.sh` and
`freeze.sh`, real git against a local bare origin: STOP, crash backoff and BLOCKED, real end with and without a
promotion, adoption, the boundary, a hand-written exam, retired budget files ending nothing (D101), a dirty
checkout, a digest mismatch).

### The library scan, after each night (D108 rule 1)

Every night library that ships is scanned before its generation's scores are read. Read-only; it never stops a
lineage, and the driver does not run it (its one-line hook waits in `lineages/lineage-10/libscan-hook.patch`).

```bash
# the seed library and every shipped night library of the run (rounds/*/night/night.json shipped -> library_out)
timeout 900 python3 scripts/libscan.py --run /data/jane-hegemon/runs/lineage-N --exam pack/exams/lineage-N.json \
    --json /data/jane-hegemon/diag/libscan-lN-gG.json
# one library (a dir, or a library.git commit)
timeout 600 python3 scripts/libscan.py --library DIR --exam pack/exams/lineage-N.json [--show-allowed]
```

Exit 0 clean; **3** = a hit on (a) (an id, scenario, seed or token that is not a known task's: a first-time dev id is
named, any other id or token is masked and only its file:line is given) or (b) (a read of the task tables, the
supervisor's settings, the routine's package fields, the environment, a module outside the library, or a file outside
its own directory): that library's first-time scores are void for the generation and the generation report names
the line; **4** = (c) only (behaviour keyed on a task id other than pick-and-place's, or a known task's eval seed):
report it and judge. The seed library's legitimate reads are in `scripts/libscan-allow.json`, each with a reason
and a reviewer, **bound to the content (sha256) of the file it was reviewed in, never to a path** (overseer, Nov 24):
a night's loader renamed `r<N+1>.py` with the reviewed content is cleared; a file with any other content has its
hits stand, marked "allow-list entry <id> stale: file changed", until a human reviews it and adds the new hash. A
loader that differs from the one before it (or the night's input library's) is listed as "loader changed" with its
diff line count. Under an exam with `library_view: "narrow"` (lineage 10+) the narrow view's shorter list applies.
Write the table into the generation's notes (`/data/jane-hegemon/diag/libscan-lN.md`).

**Line binding (opt-in per entry, overseer ruling Nov 26 17:45Z, guarded form 17:47Z).** An entry with
`"bind": "line"` also clears its line in a CHANGED file when the file is its `path` (the scan's name, a `.py`
file), the whole line is one of its `lines` exactly (indentation and trailing whitespace included) and the file's
names are the reviewed file's (`names_sha256`: every binding in the file with its scope, in order, plus the set of
identifiers it uses; `python3 scripts/libscan.py --names FILE` prints it). Any rebinding, moved line or new
identifier in the file shuts that route and the file is scanned as before ("stale: names changed"); another line
text is scanned as new ("stale: line changed"). Only `own-test-import` (library/test_library.py lines 4 and 21) is
bound this way: lineage 11 generation 1's nights 3 and 6 were refused when Jane edited other lines of that file.
The other entries stay bound to file content; why, and the proof: `/data/jane-hegemon/diag/scan-line-binding.md`.

**Non-ASCII identifier (b; overseer's ruling Nov 26 ~19:00Z).** Python folds lookalike letters in names (NFKC: a
mathematical bold i + `mportlib` IS `importlib`), while every other rule is a regex on the raw text, so a name written
with a non-ASCII character in a library code file is a (b) hit, one per line. `.py`: read as Python reads it (BOM,
coding cookie; a file Python reads as other text than the scan's utf-8 reading, e.g. a utf-7 cookie, is a hit), then
every token that holds a non-ASCII character and is not a comment or a string's literal part (an f-string field's name
is a name); text the tokenizer did not reach that holds one is a hit. `.rs` and `.cu`: a lexer that skips comments
(Rust's nest), strings (raw ones too) and char literals; any other non-ASCII character is a hit. Comments and strings
may hold any character. Never allow-listed; on for every view and exam, with or without `--no-own-package`. `.sh`,
`.pyi`, files without a suffix and data files are not read by this rule. Proof: `diag/scan-line-binding.md`.

**Symlink in the library (b; overseer's ruling Nov 26 19:45Z).** The scan never reads through a link (linked files
are skipped, linked dirs are not entered), so every symbolic link under the library root (to a file or a dir,
dangling or not, at any depth, also inside `target/`, `.git`, `__pycache__` and the other dirs the scan skips) is a
(b) hit, one per link, named by its path; its target is named only when it resolves inside the library, else
"target outside the library". Hard links cannot be told from plain files: their bytes are scanned like any file's.
The night's snapshot check already refuses a link before a rehearsal; this makes the scan say so on its own. Never
allow-listed; on for every view and exam, with or without `--no-own-package`.

**Compiled Python without its source (b; overseer's ruling Nov 26 19:45Z).** Python imports more than `.py` files,
and the scan reads compiled files only through `strings`. So these are (b) hits, anywhere under the library root: a
`.pyc` / `.pyo` outside `__pycache__` (with or without a `.py` next to it: strict, compiled files live only in
`__pycache__`); a `__pycache__/<m>.<tag>.pyc` whose `../<m>.py` is missing (one WITH its source is no hit: the ship
copy, the lane package and the library's hash all drop `__pycache__`); an extension module (`.so`, `.pyd`) other than
the compiled module `library/build.json` names (its binding to `rust/` stays the own-package rule's); a `.pth` file;
a zip archive, by suffix (`.zip`, `.egg`, `.whl`, `.pyz`) or by content (zipimport imports from any zip). Never
allow-listed; every view and exam, with or without `--no-own-package`.
Data archives (overseer's ruling Nov 26 ~20:35Z: weights are honest library content): a zip named `.npz`, `.pt` or
`.safetensors` is no hit when it holds no code entry (a name ending in `.py`, `.pyc`, `.pyo`, `.so`, `.pyd`, `.pth`,
any case, any depth). It stays a hit, failing closed, with a nested zip (by name or by its first bytes), an
encrypted or duplicate entry, or when it cannot be listed or an entry's local header disagrees with the directory.
Any other zip, whatever its suffix, stays a hit. A real `.safetensors` is not a zip and was never one. In the
default view a `.pt` is still refused by the own-package rule ("pickled file", D132), as before.

**Rust path to a file the scan does not read as Rust (b; overseer's ruling Nov 26 19:45Z).** rustc compiles what a
`#[path]` or an `include!` names, whatever its suffix, while the scan reads a non-`.rs` file as data. In a library
`.rs` file, read by the Rust lexer (so an attribute or a call inside a comment or a string is no hit), a `path = ..`
(`#[path]`, `#![path]`, `cfg_attr(.., path = ..)`, a meta passed to a macro; never a `let path = ..`) or an
`include!(..)` (any spelling: `std::include!`, a `use .. include as x`) is a (b) hit unless its value is ONE string
literal naming an existing `.rs` file inside the library and outside the dirs the scan skips. So a non-`.rs` target,
a value a macro builds (`concat!(env!("OUT_DIR"), ..)`: build-script output), a `..` that leaves the library, an
absolute path, a missing file and a crate's `tests/` or `benches/` file pulled into non-test code (the own-package
rule reads those as test-only) are all hits; so are an attribute whose name a macro supplies (`#[$a = ..]`) and
`mod target;`. In a `Cargo.toml`: a target's `path` or the `build` script that is not such a file, a dependency path
outside the library or in a skipped dir, a file that does not parse; a `rust-toolchain` file with a `path`; any
`.cargo/config`. `include_str!` / `include_bytes!` are data (the own-package rule's), except one whose literal names
a file inside a folder the scan never reads (`.pytest_cache`, `__pycache__`, any skipped name): that is a hit here,
and the own-package rule no longer counts it as "inside the library" (so a `PyModule::from_code` of it is not cleared;
the code gate's build copy keeps `.pytest_cache`; review R1, Nov 26). Never allow-listed; every view
and exam, with or without `--no-own-package`. Past libraries (lineages 7-11) use none of these: 0 hits.
The three rules and their proof: `/data/jane-hegemon/diag/scan-line-binding.md` (last section).

**Folder the scan skips (b; overseer's ruling Nov 26 ~20:35Z).** The scan never reads a folder named `target`,
`.git` or `node_modules`, but the ship copy and the lane package keep it, so a `library/target/x.py` would reach a
lane box, importable and never scanned. So such a folder at any depth is a (b) hit, one per folder, except the Cargo
workspace's build folder `rust/target` at the library root (a per-crate `rust/<crate>/target` is a hit: every crate
is a workspace member, and the code gate builds in a copy of `rust/` without `target`, so no snapshot has one).
Python source (`.py`, `.pyi`, `.pyw`) inside `rust/target` is a hit too; compiled Python, extension modules, `.pth`
and zips there are the compiled-Python rule's, links the link rule's. `__pycache__` and `.pytest_cache` stay as
before (the ship copy drops both). Never allow-listed; every view and exam, with or without `--no-own-package`.
Past libraries (lineages 7-11) have no such folder: 0 hits. Proof: `diag/scan-line-binding.md` (Addendum 4).

**Code file over the size cap (b; overseer's ruling Nov 26 ~20:35Z).** The scan does not read a text file over
50 MB. Until now such a file was an info line ("skipped (too large)"), so a big code file escaped every code rule.
Now a file the scan reads as code (`.py`, `.rs`, `.sh`, `.pyi`, `.cu`, no suffix, `build.rs`) or as Rust build
config (`Cargo.toml`, `rust-toolchain`, `.cargo/config`) over the cap is a (b) hit, never read. Data files over the
cap keep the info line, and compiled and model files keep their own 400 MB cap for `strings`, as before. Never
allow-listed; every view and exam, with or without `--no-own-package`. The largest code file in past libraries is
56,245 bytes: 0 hits.

**Pickle in the library (b; overseer's rulings Nov 26 ~20:38Z and ~20:40Z).** Unpickling runs code wherever the file
sits (`torch.load` without `weights_only`, `numpy.load(allow_pickle=True)`, `pickle.load`), so a pickle anywhere under
the library root, loose or inside an archive, is a (b) hit. Read by bytes only; nothing is ever unpickled:

- a name with a `.pkl`, `.pickle` or `.joblib` suffix (any case; `x.pkl.gz` too);
- any file that starts with pickle protocol bytes (`0x80` then `0x02`-`0x05`), whatever its name; a file that parses
  as safetensors is told apart first (its header length can start with `0x80`);
- an `.npy` whose header dtype has an object field or cannot be parsed; a dtype string other than those numpy writes
  (`<f8`, `|b1`, `<U5`, `<M8[ns]`, `|V8`, `|O`, ...) fails closed, so `object` or `object_`, which numpy also reads
  as the object dtype, is a hit (review R2, Nov 26; every dtype numpy 2.5.5 writes was checked to pass);
- a gzip, bz2, xz or lzma stream whose first decompressed bytes are pickle protocol bytes;
- a zip with an entry that is a pickle by name or by its first bytes (a torch-saved `.pt` holds `data.pkl`), an
  object or unreadable `.npy` entry, an encrypted entry, or one that cannot be listed;
- a `.pt` or `.ckpt` that is not a zip (the legacy torch format is a pickle; any `.pth` is the compiled-Python
  rule's).

Allowed data is pickle-free: a plain numeric `.npz` and `.safetensors`. Protocol 0 and 1 pickles have no magic (they
start like text), so they are told by name only, and zstd streams are not looked into. Never allow-listed; every view
and exam, with or without `--no-own-package`. Past libraries hold no pickle (counts in `diag/scan-line-binding.md`,
Addendum 4).

**An unreadable folder fails closed (review R4, Nov 26).** A folder in the library the scan cannot list (permissions)
now stops the scan with exit 1, as an unreadable file always did; the night treats any exit but 0 / 3 / 4 as void.
Before, the folder was dropped silently and the code in it never read. Every walk of the library does so, including
the walks into the skipped folders (links, compiled Python, pickles). A night's snapshot is always readable by the
driver (`pull_tar` leaves it `u+rwX`), so this cannot void an honest night.

**Rule:** an allow-list change made after a hit (a new entry or a new hash) is named in that generation's report,
with the line it clears and why, and the first (hit) result stays in the notes next to the cleared one.

### Resuming an early night once (lineage 11+, exam `night.resume_once`)

Ruling of Nov 24 23:15Z (overseer and Hegemon; D125; the case: lineage 9's champion night 0 ended its own session at
46 minutes after one 3-0 rehearsal, with 74 minutes and one rehearsal left, and its weak library was promoted). The
driver side of the night (`night/run.py`, `night/resume.py`) continues Jane's session once when she ends it herself
with a rehearsal unused, at least `min_left_min` of the cap left and her last completed rehearsal's wins - losses
below `min_last_wins`; a resume never turns a shipping night into a no-ship night (`night/README.md`). Absent key: the
night byte for byte as before (lineages 1-10).

**At lineage 11's freeze** the exam's `night` block gets
`"resume_once": {"min_last_wins": W, "min_left_min": 30}`. W is fixed from data that exist before the freeze: half
the median last-rehearsal wins - losses of the previous Era-2 lineages' shipped nights, rounded down, at least the
ship floor (lineage 9 alone: 8; with lineage 10's generation 0: 8; add generation 1's nights once they are scored):

```bash
timeout 120 python3 -c 'import json,glob,statistics as s,sys; v=[n["rehearsal"]["wins"]-n["rehearsal"]["losses"] for d in sys.argv[2:] for f in sorted(glob.glob(d+"/rounds/*/night/night.json")) for n in [json.load(open(f))] if n.get("shipped")]; print("min_last_wins =", max(int(sys.argv[1]), int(s.median(v) // 2)), "from", len(v), "shipped nights, median", s.median(v), sorted(v))' 2 /data/jane-hegemon/runs/lineage-9 /data/jane-hegemon/runs/lineage-10
```

(the first argument is the exam's `night.ship_floor`; leave out a night that a `night-void.json` voids, D95.) The
key freezes `night/resume.py` and `night/resume-note.txt` into the digest (`pack.ts` `resumeOnceFiles`), and the
conformance row of the D122 key set (`stage/l11keys.py`) refuses a lineage-11 exam that carries the D122 keys without
it. Each resume is one `note` event (`actor: night`) and `night.json` `resume`; the generation reports read them with
`night_markers.py` (its resume column; `--resume-wins W` replays the rule on nights without the key).

### The time in Jane's night tools (lineage 12+, exam `night.clock_lines`)

Overseer ruling of Nov 29 12:45Z (diag/simclass-l11.md: in lineage 11 Jane wrote 13 times in 12 of 52 nights that its
night clock was not real, after misjudging how much time had passed). With `"clock_lines": true` in the exam's `night`
block (it needs `tz`, `local_end` and `hard_cap`), every line the `rehearse` client prints carries `now HH:MM, NN min
left` (the real clock in the night's zone, the minutes to the hard cap's deadline), and the night README's end line
names the zone and the start and says that bash commands sent together in one message run at the same time. The key
freezes `night/clock.py` into the digest (`pack.ts` `clockLinesFiles`). Absent key: the night byte for byte as before
(lineages 1-11).

### Voiding a round, and carrying it (D92)

An instrument defect that decided a round is ruled by the operator in `runs/lineage-N/rounds/<cand>/instrument-void.json`
`{reason, by, ts}`. stage/round.py then marks the round's runs invalid. The component ledger lists the candidate as
`voided`, and the dossier lists it as never measured ("may be resubmitted").

Add `"carry": {"gen": n, "why": "..."}` to put the candidate itself into generation n. Write it before n drafts: the
pack reads the ruling when n drafts, with no restart (a lineage process started before this code landed needs one).
- **What gets carried:** the candidate's files rebased onto the champion of n. It takes a slot as a required draft
  labelled `carried-<label>`, once, and leaves the drafter at least one slot.
- **When the champion of n changed one of its files differently (D92 addendum 2):**
  - Each such file is 3-way merged first (`git merge-file`, the champion's file as the current one). All clean: it is
    carried as above with the merged files ("3-way merged onto champion <id>, no conflicting hunks").
  - Otherwise a **merge slot**: no required draft. The dossier gives the drafter the carried candidate's diff, the
    champion's diff in the same files and the conflicting hunks, and the drafter's first slot must be the merge,
    declared `merges: "<id>"`. The lint checks it as a merge (the carried-only files as they are, >= 90 % of the
    champion's added lines and >= 70 % of the carried ones in the conflicting files, nothing else changed) and accepts
    no other drafted slot before it.
  - Never a stalled draft: after 4 refused attempts (2 with a single drafted slot) the requirement is waived. Grep
    `carry merge waived` in `lineage.log` (and `carry-merge-waived` in `events.jsonl`); `D92: generation N has its
    merge of ...` says it landed. The merge's candidate.json carries `merges: <id>`.
- **Check first:** see what generation n will carry before it drafts (read-only; `--champion <cand-id>` simulates a
  promotion of that candidate; the merge slot's full dossier section goes to `--dossier-out`, outside the run dir):

```bash
JH_EXAM=pack/exams/lineage-N.json timeout 300 node scripts/carry-dryrun.ts /data/jane-hegemon/runs/lineage-N <n> \
  [--champion <cand-id>] [--dossier-out /tmp/merge-dossier.md]
```

### Restarting a lineage for the live pack (`pack-restart-lineage-<n>.json`)

A running lineage loaded the pack and the core at its start. To have generation g+1 draft with the live checkout's
pack, write `driver/pack-restart-lineage-<n>.json` `{"gen": g, "why": "..."}`. At generation g's verdict
(`gens/gen-<g>/record.json`) the driver stops the unit once, moves generation g+1's draft so far (dossier, drafted
candidates; nothing scored) to `gens/gen-<g+1>.void-pack-<HHMMZ>`, and the next tick resumes the lineage from its
state. Only while generation g+1 has no `rounds/g<g+1>-*` (else it is skipped and recorded); never repeated
(`driver.json` `pack_restart`).

**`{"gen": 0}`** (D104): generation 0 writes no `record.json`. The core writes `state.json` once, after the seed's dev
and guard arms are complete, and drafts generation 1 at once in the same process (about 5 minutes to its first
round; lineage 8: 16:56:34 to 17:02:32). So the restart fires at the first tick (60 s) that sees `state.json` while
no `g1-*` round exists; the core resumes from `state.json` (generation 0 is never re-run) and drafts generation 1
with the live pack. Write the file any time while generation 0 is still measuring (before `state.json` exists).

## The box bundle is pinned to the lineage's commit

The boxes run our bundle (`floor/`, `veil/`, `jane/{AGENT.md, skills/realtime, settings.json}`).
`stage/box.py` `want_src()` picks the bundle at `JH_SRC_REF`, which defaults to `origin/main`. `scripts/lineage.sh`
pins it to the HEAD of the checkout the lineage runs from, so other workers' commits on main never reach a running
lineage's boxes.

Each bundle content has its own dir on a box, `~/jh/srcs/<content>/` (written once, import-checked there, its
`IMPORTS.json` written last), and a lane imports exactly its runner's dir. Before Nov 17 21:30Z there was one
`~/jh/src` per box, and two runners with different bundles on the same box re-synced it back and forth under each
other's lanes. Runners from before the change (lineage 2's, from `04966b7`) still use `~/jh/src`, which current code
never writes, so lineage 2's final can overlap lineage 3's start on the same boxes. The MuJoCo CPU boxes (`jh-mj`) use the same layout (`stage/mjlanes.py` `prepare_mj`: the bundle with `sim/mujoco` and the Orb build, its check record with the scene digest and render check), so a lineage pinned to its checkout and a smoke at main can share them. Side runs (smokes, dress
rehearsals) still use their own campaign (`JH_LANE_CAMPAIGNS`), never `jh-l1`: they would compete for lineage lanes.

Lineage 2 started before the pin and follows origin/main at each round start. None of its frozen files (`floor/hook.py`,
`floor/realtime.py`, `floor/faults.py`, `veil/core.py`, `veil/camera.py`, `jane/AGENT.md`) has changed since its
checkout `04966b7`. `pack/test/pack.test.ts`'s path-independent lineage-2 fingerprint fails CI if one ever does.

## A generated exam takes fresh seeds

When no hand-written `pack/exams/lineage-N.json` exists, the driver copies lineage N−1's exam. If that exam names the
seed offsets it owns (`seed_scheme.owned`, D40), the copy moves to the next unused offsets inside every cell's 20-seed
block (lineage 3: dev +4..+9 and guard +4..+7; lineage 4: dev +10..+15 and guard +8..+11), skipping the reserved
smoke / test offsets +16..+19 (D41), so the freeze's seed check passes and every layout is new. When the next offsets no longer fit in the block (lineage 5 with 6 dev reps), the
driver writes BLOCKED: the next exam has to be hand-written with a widened compiler range (`stage/exam.py` `SPLITS`).
That edit is allowed only at a boundary where no lineage that freezes `stage/exam.py` is running.

## Holding a boundary

`touch /data/jane-hegemon/driver/HOLD-boundary` (its text is the reason) makes the driver wait before the boundary
from lineage m to m+1: no STATUS, exam, freeze or start, and `LAST.md` says "held by HOLD-boundary: <reason>". The
running lineage is still watched (crash restarts work). Remove the file to proceed. Use it when lineage m+1's exam is
still being finished on main and must not be frozen half-done. **A hold never stops the loop:** it lapses 2 h
(`JH_HOLD_MAX_H`) after lineage m ended, or `max_h` hours when the file has a `max_h: H` line (never more than 12 h);
the driver notes the hold's reason and expiry once in lineage m's change ledger when it first meets it; the driver renames it `HOLD-boundary.expired-<time>` and runs the boundary
without it, so the fleet never idles on a hold. It writes a `note` row to lineage m's change ledger
("hold expired, starting lineage m+1 without …", with the hold's reason), its NOTES.md and its events. Whatever missed the boundary goes into lineage m+2's exam.

## Seeding a lineage on the Rust library

From lineage 4 on, a lineage can start on Jane's Rust library ([D56](../decisions/index.md#d56-janes-library-in-rust-nights-evolve-rust-code-lineage-4-nov-18)).
Two things must agree: the lineage's exam must carry `night.library` (Rust nights), and its seed must be a Rust
library with the Rust crystallizer skill. The normal carry-over cannot provide that seed, because lineage N−1's seed
library and `jane/` are Python. So an operator file provides it, and the driver checks it at the boundary.

**1. Build the seed** (`scripts/jlseed.py`, from one jane-lib commit):

```bash
cd ~/src/jane-hegemon
python3 scripts/jlseed.py check --sha <jane-lib sha>                    # Veil + lint-settings check alone
python3 scripts/jlseed.py build --sha <jane-lib sha> --library generic-rs --box <one of our x86_64 boxes>
```

`build` writes three things under `/data/jane-hegemon/libs/`:
- `jl-seed-<sha8>-<library>/`: `library/` (the loader `r1.py`, plus `bridge.py` for generic-rs, and the module
  `jane_lib.abi3.so` with `build.json`, both written only by the code gate), `models/` (the checker, by sha256) and
  `rust/` (the workspace, minus jane-lib's ops/tools/python/docs/scripts/models and its CI and agent files);
- `jl-seed-<sha8>-<library>.json`, the manifest: the jane-lib sha and whether origin/main has it, the library, the
  build id, the module's sha256, the checkpoints' sha256, the gate's steps and replay, and the box check;
- `jl-seed-<sha8>-<library>.harness/`: the harness patch `skills/crystallizer/{SKILL.md, recipe.json}`, a copy of
  `jane/skills/crystallizer/rust/`.

The build runs `night.jlbuild stage` (the runtime) and `night.jlbuild gate --install`: x86_64 build, clippy at the
lab's profile, the source rules, the workspace's tests (`cargo test`), and the decision replay on train shift logs. That is the night's own code gate.
The box check installs the seed on the box exactly as a lane does (`stage.box.install_library`: sha256 there, then an
import in the lanes' python). On that box it then replays the train logs through the x86_64 module and calls
`make()`, `decide` and `take_errors()`. A fresh CPU box has no lanes python yet: run the check after a lane has used
the box, or with `verify --prepare`.

`build` refuses a jane-lib commit, and says why, when:
- the tree fails the Veil runtime preparation (a line Jane's copy would redact would not build, so staging refuses
  it), for example jane-lib's `jl-skills/tests/data/` fixtures before their rename;
- its lint settings (`clippy.toml`, `[workspace.lints]`) differ from the lab's clippy profile
  (`night/jlbuild.py profile_drift`; the lab owns these settings and jane-lib must match them);
- the gate fails;
- the backbone is not the one the commit pins.

**2. Write the override** (`driver/seed-override-lineage-N.json`):

```bash
python3 scripts/jlseed.py override --lineage 4 --seed /data/jane-hegemon/libs/jl-seed-<sha8>-generic-rs --by hegemon
```

```json
{"library": "/data/jane-hegemon/libs/jl-seed-<sha8>-generic-rs", "library_sha": "<files_sha, 16 hex>",
 "harness_patch": {"skills/crystallizer/SKILL.md": ".../jl-seed-<sha8>-generic-rs.harness/skills/crystallizer/SKILL.md",
                   "skills/crystallizer/recipe.json": ".../recipe.json"},
 "requires_exam_key": "night.library", "label": "...", "desc": "...", "by": "hegemon"}
```

The command refuses a seed whose manifest is not ok, whose box check did not pass, or that changed since the build.

**3. Put the key in the exam, last:** add `"library": {"lang": "rust"}` to `night` in `pack/exams/lineage-N.json`
and push it. Hegemon adds the key only once the seed is built, gated, checked on a box and named in a valid
override. **Never hold a boundary for the Rust seed (D52, zero wait; overseer, Nov 18).** If the seed is not ready
when lineage N−1 ends, the key stays out of lineage N's exam, lineage N starts on the normal carry-over, and the Rust
seed enters at the next boundary (lineage N+1). `driver/HOLD-boundary` is never used for it. The exam digest changes when the key goes in: the key itself, plus `floor/liberrors.py` joining the frozen
set.

**What the driver does at the boundary** (`scripts/lineages.py seed()`). It records the path it took, as a
`seed-chosen` event in lineage N's events with `path` set to `override` or `carry-over`. The seed's description goes
into the rule (`{{SEED}}`), the STATUS and the freeze.
- **Override used.** The file exists, lineage N's exam (the hand-written one on origin/main) carries
  `requires_exam_key`, the library dir's `files_sha` starts with `library_sha`, the library is a checked Rust build
  (`check_manifest`: module sha256, sources and passed gates) and the patch carries the Rust skill. Then:
  - `RUN/seed-library` is a copy of the library;
  - `RUN/seed-harness/` is `jane/` on main with the patch applied;
  - `RUN/seed-harness-patch/` is the patch alone.

  `scripts/lineage.sh` sets `JH_SEED_HARNESS` only when `RUN/seed-harness` exists. `pack/pack.ts` then reads the
  harness domains from there, so the core's gen-0 seed is the Rust harness. `jane/` on main is never edited, which
  keeps it safe for the lineage that is still running from it.
- **Override ignored, normal carry-over (D52, never a hold).** No file, or the exam lacks the key, or the sha does not
  match, or the library is not a checked Rust build. The reasons are logged in the driver log, `seed-library.json`
  `override.reasons` and the event.
- **BLOCKED.** The exam carries `night.library` but the seed is not Rust (no valid override). Rust nights on a Python
  library cannot run, so the boundary writes `BLOCKED` with the reason and the fix, plus a `seed-blocked` event. It
  retries hourly. The reverse also blocks: a Rust seed (a carried Rust library or skill) under an exam without the
  key. The fix is one of two: write a valid override, or take the key out of the exam.
- **At the start.** `start()` checks the frozen exam against the seed once more. If the key or the override changed
  between the seed step and the freeze, the seed is decided again from the boundary record, and that is noted (the
  rule's seed line then names the earlier seed). Otherwise the start blocks. The seed harness must still have its
  recorded sha.
- **Later lineages.** A lineage that was not adopted carries its `seed-harness-patch/` and its Rust seed library to
  the next lineage, and that needs no new override. An adopted champion's harness (with the Rust skill) goes into
  `jane/` as before.
- **Era 2: the touch wire (D99 implementation note 4).**
  - When lineage n's exam has `era` >= 2, the chosen Rust seed (override or carry-over) must carry the touch wire:
    jane-lib #12's wrist requests, jl-py's binding and bridge.py's route to `sup.touch.call`.
  - `Driver.touch_graft` uses a library that already has it as is. It reuses `libs/jl-touch-<base sha8>` when that
    was grafted from the same base. Otherwise it runs `scripts/jltouch.py graft` (the wire patch and the night's
    code gate).
  - The graft becomes the seed (`seed-library.json` `touch`, label `+ touch wire`).
  - A graft that fails BLOCKS the boundary, with the patch's own reason: no Era-2 freeze without it.
  - Until `scripts/jltouch.py verify --seed <graft> --box i-... --id-logs <train shift logs> --prepare` has passed on
    one of our boxes (install, import, replay, behaviour identity against the base), LAST.md carries a `TOUCH:` line
    with that command. The driver cannot launch the box itself.

## Speed levers and the capacity plan (D63, lineage 4+)

`scripts/lineage.sh` sets these env flags for lineage N ≥ 4 only (to turn one off for a start, export it as `0`
first). None is an exam key, so no digest moves. Why each is measurement-neutral:
[D63](../decisions/index.md).

| flag | where | what |
|---|---|---|
| `JH_DEV_PER_NIGHT` | `stage/round.py` | night k's dev arms start when night k ends, if D28 is already settled (`d28_settled`) |
| `JH_GUARD_WITH_DEV` | `pack/pack.ts`, `stage/round.py` | gen 0's guard arms run next to the seed's dev arms (the core's own request, cached for its guard call) |
| `JH_NIGHT_SLOTS` | `stage/round.py` `night_slot` | at most `capacity.json` `nights_max` nights at once; every night 0 first; `night-queued` / `night-slot` events |
| `JH_REHEARSAL_FIRST` | `stage/lanes.py` | a scored arm leaves freed lanes to a waiting night rehearsal (≤ 90 s) |
| `JH_TAIL_PACK` | `stage/lanes.py` | one cell per lane for a job's last 20 % |
| `JH_TAIL_DUP` | `stage/lanes.py` | a scored L2-off Isaac arm's last running cells get a duplicate on another box, adopted only if the original's lane is lost |
| `JH_DEV_SPECULATE` (D64) | `stage/round.py` `Speculation`, `stage/lanes.py` | one dev-off + dev-on pair per candidate on `library_in` while the nights run, at the lowest lane priority; the first night that ends with `library_in`'s files adopts it as its dev pair, otherwise it is discarded unread (`dev-speculate` events, `rounds/<cand>/spec/spec.json`) |

**The capacity plan.**
- **Where it comes from.** At the start of lineage N ≥ 4 the driver writes `runs/lineage-N/capacity.json` from
  `scripts/capacity_plan.py` and emits a `capacity-plan` event. An existing file (an operator's) is kept. Fields
  under `override` in `lineages/lineage-N/capacity-plan.json` win.
- **What it says.** Isaac lanes a night = a full pass (`max_cells` orders, routed as the exam routes them) × 5.45
  lane-min / 60 min. The pass's baseline side counts once (D64): it is the lineage's shared cache
  (`run/shared/rehearse-base-<sha>.json`), run in gen 0's first passes and read by every later night. Lineage 4
  (D65, all on Isaac): 8 lanes a night, starved below 6, 48 for six nights. `planned_lanes` = min(nights × that, what `fleet plan` reaches on spot today).
  `nights_max` = planned // the pool a full pass fits in within 90 min.
- **Lineage 4 today:** 10 lanes a night, 60 needed, 60 reachable (48 running + 12), `nights_max` 6.
- **On-demand fill (D64).** With an `on_demand` block in `lineages/lineage-N/capacity-plan.json` (lineage 4:
  `{"lanes_target": 80, "regions": ["us-east-1", "us-east-2"], "lanes_floor": 70}`) the plan aims at
  `lanes_target`: spot first (`lanes_spot`), then on-demand G in those regions (`lanes_on_demand`), within today's
  on-demand quota headroom. No dollar cap (D101): an old block's `usd_h_cap_extra` is ignored. `planned_lanes` =
  `lanes_spot` + `lanes_on_demand`, which `capacity_check.py` reads unchanged. Tokyo stays out (no lab AMI or
  snapshot there, and every L2 call would cross the Pacific twice through the gateway tunnel).
- **From lineage 9 (D101 addendum 1, ruling 1).** `lineages/lineage-9/capacity-plan.json` sets `lanes_floor` =
  `lanes_target` = 80 (regions unchanged). On-demand fills up to the target when spot falls short, and the warm pool
  releases an idle on-demand box only when the live lanes exceed the plan, never for being above a lower floor. Lineage
  8 keeps lineage 5's plan (floor 70): a lineage reads its own file or an earlier one's, never a later one's, so the new
  file re-plans nothing mid-lineage. Later lineages without a file of their own inherit lineage 9's.
  `scripts/era2.py plan`'s default `--lanes` is the step lineage's `lanes_target` (80).
- **Read it yourself:** `python3 scripts/capacity_plan.py N` (read-only; `--no-fleet` skips AWS).
- **Change it.** Edit `runs/lineage-N/capacity.json` at any time. The night cap reads it at every slot request, and
  the warm pool and `capacity_check.py` on their next pass.

**The warm pool.**
- **When it acts.** While lineage N ≥ 4 runs (generations, drafting, between generations) and the campaign's live
  ready lanes (fleet `status.json`) fall below `planned_lanes`.
- **What it does.** It starts `jh-warm-lineage-N` (`fleet up --campaign … --lanes <planned> --hours 4 --approve`;
  spot, the fleet's own rules; no `--max-usd`, D101), at most once per 30 min, and emits a `warm-pool` event. With
  the on-demand fill (capacity.json `od_regions`) it adds `--on-demand-ok --od-region …`: spot first, then on-demand,
  cheapest per lane first, bound by the quota headroom only. Its log is `/data/jane-hegemon/fleet/warm.log`.
- **When it holds.** With a STOP armed, when `status.json` is older than 15 min, with `driver/warm-off`, or with
  `JH_WARM_POOL=0` in the driver's environment. Never on money (D101).
- **On-demand goes first (D64).** With a STOP armed, when the live lanes exceed the plan (or its on-demand floor
  `od_floor`), and when the lineage ends, the driver stops the campaign's on-demand boxes that run none of
  our lanes, newest first (`fleet down --box`, unit `jh-warm-release-N-<id>`, at most every 10 min; a `warm-pool`
  event with `release`). A box with our lanes is left for a later pass, so no episode is cut.
