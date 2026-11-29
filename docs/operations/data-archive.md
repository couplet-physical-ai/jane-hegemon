# Data archive

Every byte of Jane-Hegemon data is kept off the devbox, permanently, in
**`s3://exowatt-jane-hegemon-archive`** (account 340752802981, us-east-1, the Vault's region). Code and docs stay in
git; this page is about the data that git does not hold: run dirs, Jane's libraries, Jev and realtime call logs,
frames, diagnostics, ledgers, parity and gate runs, fleet state, and the Vault's sealed held-out sets.

The archive never deletes anything: syncs run without `--delete`, the bucket keeps every version of every object,
and **no version is ever expired** (overseer's ruling, Nov 25 2026 16:08Z); the lifecycle only changes storage class.
See [Lifecycle](#lifecycle).

| | |
|---|---|
| Bucket | `s3://exowatt-jane-hegemon-archive` (versioned, private, TLS only, SSE-S3) |
| Script | `scripts/archive.sh` (`sync --lane fast\|slow\|all`, `sync --lineage L`, `lag`, `health`, `compare`, `parse-check`, `restore`, `verify`, `ensure-bucket`, `lifecycle-check`, `sources`); `scripts/fit_timeouts.py` (the units' time limits) |
| Units | `scripts/systemd/jh-archive-fast-lane.{service,timer}` (15 min), `scripts/systemd/jh-archive-slow.{service,timer}` (6 h), `scripts/systemd/jh-archive-boundary@.{path,service}` (+ a fitted `TimeoutStartSec` drop-in per lineage), `scripts/systemd/jh-archive-watch.{service,timer}` (15 min: health + limits) |
| Log | `/data/jane-hegemon/archive/archive.log` (copied to `meta/archive.log` by every slow pass and boundary) |
| Index | `INDEX.json` + `INDEX.md` at the bucket root, refreshed by every pass of either lane |

## What's where

| prefix | source on devbox-farce | holds |
|---|---|---|
| `runs/<lineage>/` | `/data/jane-hegemon/runs/<lineage>/` (every dir there, so `lineage-1`, `lineage-2`, `smoke-real-1` and each new lineage automatically) | `events.jsonl`, `state.json`, `lineage.log`, `NOTES.md`, `ADOPTION-RULE.md`, `change-ledger.jsonl`, `spend.jsonl`, `diagnostics/`, `evals/`, `gens/` (drafts, candidates, records, dossiers), `seed/`, `shared/` (rehearsal bases, day pools) and `rounds/` (shift logs, episode specs and results, `crystal_frames/`, `jev_frames/`, `jev_calls.jsonl`, Jane realtime calls, night workspaces, rehearsals, arms, phi session logs) |
| `libs/` | `/data/jane-hegemon/libs/` | every Jane library version (`rN.py`), the crystallizer and realtime skills per round |
| `models/` | `/data/jane-hegemon/models/` | lineage 4+ (D53): every checkpoint a night's GPU training job wrote or a shipped library carries, `<run>/<candidate>/<night>/<sha256>` plus `index.jsonl` |
| `smoke/` | `/data/jane-hegemon/smoke/` | smoke runs, canaries, Jane probes, the smoke libraries |
| `parity/mj/` | `/data/jane-hegemon/mj/` minus `uv-cache/`, `venv/` | MuJoCo/Isaac parity runs, Orb builds, scratch renders, launch scripts |
| `parity/mjprobe/` | `/data/jane-hegemon/mjprobe/` minus its code copy `src/` (only `src/SRC_COMMIT` kept) | MuJoCo probe runs, plans, `prelim.json` |
| `parity/janegate/` | `/data/jane-hegemon/janegate/` minus `src/`, `__pycache__/` | the Jane-stack gate runs, plans, logs |
| `findings/` | `/data/jane-hegemon/findings/` | finding data (frames, metrics) |
| `analysis/` | `/data/jane-hegemon/analysis/` | analysis scripts behind findings |
| `fleet/` | `/data/jane-hegemon/fleet/` | fleet state, mutation ledger, lane reservations, quota cache, smoke audits |
| `stage/` | `/data/jane-hegemon/stage/` minus `src/` (a code checkout) | harness settings and skills per sha, preflight records, tunnel records |
| `stage-logs/` | `/data/jane-hegemon/stage-logs/` | prepare / smoke logs |
| `notes/briefs/` | `/data/jane-hegemon/briefs/` | worker briefs |
| `notes/hegemon/` | `~/src/jane-hegemon/.pi/notes/` | Hegemon's agent notes |
| `context/ingest/`, `context/deck/`, `context/deck-shots/` | the same dirs under `/data/jane-hegemon/` | ingested context, the deck and its screenshots |
| `library-history/library.git/`, `library-history/library-index.json` | `/data/jane-hegemon/library.git`, `/data/jane-hegemon/library-index.json` | the git history of Jane's night libraries and its console index ([Library history](library-history.md)) |
| `reference/` | `/data/jane-hegemon/reference/` | D83: the frozen reference `ref-r1rs-2c7c6cb5/` (library + harness + sha256 manifest, read-only, never changes; first uploaded one-shot Nov 20 and restore-verified against its pinned shas), F_ref results per lineage (`results/lineage-N.json`) and the reference arm's runs (`runs/lineage-N/`: shifts, rows, events) |
| `vault/digests/` | `~/src/jane-hegemon/vault/digests/` | Vault manifests: per-lineage digest, token list, Vault command log |
| `vault-sealed/` | `s3://exowatt-ml-models-340752802981/jane-hegemon/vault/` (server-side copy) | sealed held-out ciphertext + the used-seeds ledger, SSE-KMS |
| `vault-sealed/ft-validate/` | `/data/jane-hegemon/sealed/ft-validate/` (D44: first-time validation runs, sealed exposure data, dir 0700) | every validation run of a first-time task (scripted teacher, champion, canary, parity), SSE-KMS under the Vault's key, deny-read like the rest of `vault-sealed/`; never under a normal prefix |
| `other/<name>/` | any new dir under `/data/jane-hegemon/` that is not listed here and not code | so a new data dir is never silently left out |
| `meta/symlinks/`, `meta/excluded/`, `meta/archive.log` | the archive's own records | symlink manifests per prefix, exclusion lists, the log |

Not archived, because they are code checkouts or caches (code lives in git): `lab/` (physical-ai-lab at a commit),
`src/`, `repo/`, `libhistory/` (the library history's code clone and scratch), `tmp-snap/`, `orbsrc/` (Orb source + venv), `wt/` and `wt-*` (worker worktrees), `tmp/`, any dir
with a `.git`, `mj/uv-cache/`, `mj/venv/`, the `src/` code copies inside `mjprobe/`, `janegate/` and `stage/`.
**Build output inside `other/*`** (since Nov 25; `other/scratch` held 50 GB with build dirs) is left out too: cargo
`target/` dirs, `node_modules/`, Python venvs (a dir with `pyvenv.cfg`), `__pycache__/`, any cache dir with a
`CACHEDIR.TAG`, and nested git checkouts (a dir with `.git`). Each prefix's list is
`archive/excluded/<prefix with / as +>.build.txt` (one `dir/` per line) and `meta/excluded/` in the bucket. What was
uploaded before stays in S3 (nothing is deleted).

Symlinks are not followed (the round `shifts/day` and `rehearse-*-old` links point into the run's `shared/`, which is
archived once). Each prefix's links are recorded in `meta/symlinks/<prefix with / as +>.tsv` and `restore`
recreates them, targets verbatim.

`INDEX.json` / `INDEX.md` list every prefix with its source path, file count and bytes of the synced set, excluded
file count, last successful sync time and reason, last exit code, the lineage's generation (from `state.json`), and
the generation-boundary syncs per lineage.

## Schedule: two lanes

**Nov 25, 2026 finding.** The single 15-minute sync was one pass over every source under one lock, and by Nov 25 a
pass took about 5 hours (`other/scratch` alone 2 h 13 min, with cargo build dirs), so a run dir reached S3 once
per pass: lineage 10's run dir was last synced at 10:23Z although it ended at 12:28Z, and lineage 11 (started
13:14Z) was not in S3 at all. Since then the archive has two lanes with separate locks, and the running lineage is
synced every 15 minutes whatever the slow lane is doing.

| lane | unit (timer) | what | lock | upload (= read) cap |
|---|---|---|---|---|
| **fast** | `jh-archive-fast-lane` (every 15 min, `*:02/15`) | the running lineage's run dir; any `runs/lineage-*` that ended (has `ended.json`) since its last complete sync; the small prefixes `fleet`, `notes/briefs`, `notes/hegemon`, `vault/digests`, `findings`, `analysis`, `stage-logs`, `other/driver`, `other/era2`, `other/diag`, `other/reports`, `other/seeds`, `other/spend`, `other/timing`, `other/jlib-ready`, `other/jlib-review`, `other/mem`; `library-history/library-index.json` | `archive/fast.lock` | 15 MB/s (`JH_ARCHIVE_FAST_BW`) |
| **slow** | `jh-archive-slow` (every 6 h, `00/6:40`, `Persistent=true`) | every other source, as before (`other/*`, `libs`, `models`, `reference`, ended lineages' run dirs, ...), then the Vault's sealed copy and `vault-sealed/ft-validate/` | `archive/sync.lock` | 12 MB/s (`JH_ARCHIVE_SLOW_BW`) |
| **boundary** | `jh-archive-boundary@<lineage>` (path unit, at each generation end) and `sync --reason lineage-N-end` (lineages.py at a lineage's end) | that lineage's run dir + every fast-lane prefix, each a **full compare**; records the boundary (generation, reason) in `INDEX`; no slow sources | `archive/fast.lock` (waits for a running fast pass) | 15 MB/s |

- **How the fast lane stays fast.** Each fast prefix keeps a manifest of what it uploaded
  (`archive/manifests/<prefix>.tsv`: path, size, mtime). A pass walks the tree (metadata only), uploads the files
  that are new or changed against the manifest (hard-linked into `archive/staging/` and sent with one
  `aws s3 cp --recursive`; no S3 listing), and on success the walk becomes the new manifest. A file that vanished
  meanwhile (a worker removing old files) is skipped, never an error. A **full compare** (`aws s3 sync`, which lists
  the prefix) runs when a prefix has no manifest, every 6 h (`JH_ARCHIVE_FULL_EVERY`), at every boundary, and with
  `sync --lane fast --full`. The result is the same set of objects as a full sync.
- **Whole files** (Nov 25). aws takes a file's size when it lists the upload and reads the bytes later. Through a
  symlink stage, a file replaced by tmp + rename in between (`_lanes/state.json`, every few seconds) went up as the
  NEW bytes cut to the OLD size, with aws exit 0 (reproduced with aws-cli 2.37.10 against a local endpoint; 15 of 105
  versions of lineage 11's `_lanes/state.json` were cut off, 1 of them current). Now:
  - The stage holds **hard links** (the stage and the run dirs are both on `/data`): a hard link is the old file,
    frozen and whole, so a tmp + rename writer can no longer be cut off; a file appended in place (`*.jsonl`, logs)
    goes up as a whole beginning. Across filesystems (`notes/hegemon`, `vault/digests` live under `~`) the stage
    falls back to symlinks and the log says so. `rm -rf --one-file-system` of the stage removes the links only (the
    source keeps its data; its link count returns to 1). A link bumps the source's ctime, so `lag` and `compare`
    count the files of the last pass as written after it.
  - **Hard links only where a file can still be replaced** (Hegemon, Nov 25 16:4xZ). A hard link changes the source's
    ctime (on link and again on unlink), and `stage/seedcheck.py` keys its per-source cache on (path, size,
    mtime_ns, ctime_ns, inode) of every json of an ENDED lineage's run dir (ctime stays in the key on purpose: it
    catches a file rewritten with its mtime put back). So `stage_policy` stages by **hard link** only the running
    lineage's run dir (the `runs/lineage-N` without `ended.json` that `active_lineage_dir` picks: highest N with
    `ADOPTION-RULE.md` and no `ended.json`) and the live-state prefixes (`FAST_STATIC`: `fleet`, `notes/*`,
    `other/driver`, ...), and by **symlink** everything else: every `runs/*` with `ended.json` (the same rule as
    `fast_set`, `active_lineage_dir` and parse-check's `running`), any other `runs/*` dir, any other prefix. It is
    decided right before each staging step (the incremental diff, the same-pass re-upload, `parse-check --fix`), so
    a lineage that ends during a pass is symlinked from then on and its boundary sync (`--full`: `aws s3 sync`, no
    stage; re-uploads and `--fix` by symlink) never links it. Links that the in-flight pass made before `ended.json`
    appeared stay until its stage is removed (at most one pass after the end); that is fine: the files no longer
    change, and a seed check that cached the lineage inside that window would read it cold once, never wrongly. The
    slow lane (`aws s3 sync`) never stages. The pass line shows `link=hard|symlink`. Measured at the change
    (16:55Z Nov 25): no file of `runs/lineage-1..10` has a ctime after 15:54Z (the hard-link code went live at
    16:02Z and staged only lineage 11 and the live-state prefixes; the slow pass running since 15:09Z is old code
    and `aws s3 sync`, which does not change ctime).
  - **Same-pass size check**: after a prefix's upload, every uploaded `*.json` whose file changed during the upload
    (stat now differs from the stat at link time; full mode: from the walk) gets one `head-object` (8 at a time,
    60 s per prefix, `JH_ARCHIVE_HEAD_CAP`); if S3's size differs from the file's size now it is uploaded again from a
    fresh hard link, once. If it differs again, or S3 gave no answer, it is left out of the manifest (the next pass
    takes it). The pass line shows `reup=N still=M`.
  - **`archive.sh parse-check <prefix> [--full] [--fix]`**: the `*.json` keys with more than one version in S3 (only a
    rewritten file can be cut off; one `list-object-versions`), the CURRENT version of each read (one capped
    `s3 cp --recursive` per directory group 4 levels down, the fast lane's bandwidth) and parsed. Exit 1 if one is cut off or unread. A
    file whose local copy is not json either is listed, not failed. On a running lineage a failure on a file changed
    in the last 20 min is `live`, not a failure. **Incremental by default** (Nov 25: 110 s at 15:52Z, 292 s at 16:34Z
    on lineage 11, growing): only keys whose current version was uploaded after the stamp
    `archive/stamps/<prefix with / as +>.parsecheck` are read; the stamp is written only when a check ends OK, as
    the listing's start minus 15 min (`JH_ARCHIVE_PC_MARGIN`, an upload in flight carries an earlier LastModified)
    and never later than a `live` key's upload (it is read again next time). A key whose current version is older
    than the stamp was read by an earlier OK check (S3 never adds a version below the current one; nothing is
    deleted). No stamp or an unreadable one: a full run. `--full` reads every key and ignores the stamp. A cut
    current version found by an incremental run fails exactly as in a full run. The result line starts with
    `mode=full` or `mode=incremental since <stamp>, skipped N unchanged`. The `list-object-versions` listing is
    always the whole prefix; only the reads shrink. The end-of-lineage sync (`sync --reason lineage-N-end`) runs
    it with `--full --fix` after the upload (failures re-uploaded from a fresh link of the local file, checked once
    more) and records the result in the log and in the boundary's INDEX entry (`parse_check`, with `mode`).
- **"As it is written"** means: a file the running lineage writes is in S3 within about 15 minutes plus one pass
  (a pass starts every 15 min; worst case about 30 min). A full compare of a lineage's run dir near its end
  (about 700k files) takes 20+ minutes; that pass is longer, and the lag stays under the 45-minute check.
- **Measured** (Nov 25, lineage 11 running, the disk busy with other jobs): a timer fast pass took **64 s**
  (14:54:52-14:55:56Z), of which lineage 11 (49k files, 4.3 GB) was an incremental 5,422 files / 656 MB in 49 s at
  the 15 MB/s cap; a full compare of lineage 11 (43.6k files) 39 s; of lineage 10 (765,572 files, 21.5 GB, ended)
  184 s; the boundary pass `sync --reason lineage-10-end` (lineage 10 + every fast prefix, all full) 467 s. The slow
  lane is the old pass minus the fast prefixes and minus build output (the old pass took about 5 h, `other/scratch`
  2 h 13 min of it).
- **Lag check**: `archive.sh lag` prints `archive lag: OK` or `archive lag: BEHIND <prefix> <minutes>`, then one line
  per fast prefix: age of its last successful sync (to the time its walk started), and the count and bytes of local
  files newer than that (mtime or ctime). Exit 1 when the running lineage's run dir is more than 45 minutes behind
  (`JH_ARCHIVE_LAG_MAX_MIN`), else 0; another prefix behind is marked `BEHIND` on its line but does not fail the
  check. Hegemon's heartbeat calls it (through `archive.sh health`, see [Time limits and health](#time-limits-and-health)).
- **Listing proof**: `archive.sh compare <local-dir> <prefix>` lists the prefix (`aws s3 ls`) and reports, without
  reading any file, every local file that is not a symlink and not excluded against S3: counts and bytes both ways,
  missing files, size differences.
- **Read-rate cap.** The upload rate is the read rate: each lane writes a private AWS config
  (`archive/aws-config-fast`, `aws-config-slow`, a copy of `~/.aws/config` with `s3.max_bandwidth`) and points
  `AWS_CONFIG_FILE` at it. On devbox-farce `IOSchedulingClass=`, `IOReadBandwidthMax=`, `IOWeight=` and `ionice` do
  nothing (the io cgroup controller is not delegated to the user slice, and the disk has no scheduler), so the units
  no longer carry them. The secret scan reads only the files changed since its stamp.
- **Locks.** Fast and slow lanes never wait on each other. The index (`index-state.json` → `INDEX.json`, `INDEX.md`)
  stays one file for both, written under its own short lock `archive/index.lock`.
- **Low priority**: nice 19, `CPUQuota=100%`, `MemoryMax=4G`, `ExecCondition=jh-memok 16`. Every aws call is under
  `timeout`.
- The units run the **newer (mtime)** of the live checkout's `~/src/jane-hegemon/scripts/archive.sh` and the pinned
  copy `/data/jane-hegemon/archive/bin/archive.sh`. **Re-pin** a fix at once, without touching the live checkout:
  `cp scripts/archive.sh /data/jane-hegemon/archive/bin/archive.sh.new && chmod 755 /data/jane-hegemon/archive/bin/archive.sh.new && mv -f /data/jane-hegemon/archive/bin/archive.sh.new /data/jane-hegemon/archive/bin/archive.sh`
  (from a worktree at the fixed commit; a new file renamed over the old one, so a pass that is running keeps
  reading its own copy: bash reads a script as it runs);
  the live checkout takes over again when it pulls a newer copy at a boundary. Note: lineages.py starts
  `sync --reason lineage-N-end` from the live checkout's copy, so until the live checkout has pulled this version, a
  lineage end runs the old full pass (it shares `sync.lock` with the slow lane).
- **Credentials**: the units use `AWS_PROFILE=exowatt-sso` (Felipe's SSO session; deliberately no long-lived IAM
  keys). The script never starts a login. A lapsed session is made loud, never silent:
  - The first sync that cannot authenticate writes `archive/STALLED` (the time) and an `archive-stalled` row in the
    active lineage's `change-ledger.jsonl`. The Ansible console shows it as a journal note.
  - After 1 h it writes `archive/STALLED-1H` and a second row. Hegemon checks for that file on every heartbeat and asks
    the overseer to get Felipe to run `aws sso login --profile exowatt-sso`.
  - The first sync that authenticates again writes `archive-resumed` and clears both files. Nothing is lost: data
    waits on `/data` and the next sync catches up.

Install or reinstall the units:

```bash
install -m644 scripts/systemd/jh-archive-fast-lane.service scripts/systemd/jh-archive-fast-lane.timer \
  scripts/systemd/jh-archive-slow.service scripts/systemd/jh-archive-slow.timer \
  'scripts/systemd/jh-archive-boundary@.path' 'scripts/systemd/jh-archive-boundary@.service' ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now jh-archive-fast-lane.timer jh-archive-slow.timer
systemctl --user list-timers | grep jh-archive
```

(`jh-archive.{service,timer}`, the old single 15-minute pass, are retired: disable and remove them if present.)

### A new lineage

Its run dir is in the fast lane on its own as soon as it has `ADOPTION-RULE.md` and no `ended.json`; when it ends,
it stays in the fast lane until a complete sync after its `ended.json`. For syncs at its generation boundaries,
once `runs/<lineage>/state.json` exists:

```bash
systemctl --user enable --now jh-archive-boundary@lineage-3.path
```

## Time limits and health

**Nov 28, 2026 finding (jh-archive-gate).** Lineage 11's generation-2 boundary sync (`jh-archive-boundary@lineage-11`,
`TimeoutStartSec=4h`) started 10:07:17Z and was killed by that limit at 14:07:17Z, in the last download of its
read-back (45,120 of 45,121 multi-version json read; the last group, the top-level files, lists the whole prefix).
Nothing alerted. A boundary sync's time grows with the run dir, and lineage 11 had outgrown 4 h:

| boundary sync of lineage 11 | files (compare) | compare | multi-version json | read-back (`parse-check --full --fix`) |
|---|---:|---:|---:|---:|
| Nov 25 21:46Z (gen 0) | 653,655 | 3,464 s (a freak; others 150-180 s) | 320 | ~2 min |
| Nov 26 08:10Z (gen 0 re-run) | 1,433,712 | 362 s | 34,094 | 8,340 s (pass 1) |
| Nov 27 08:28Z (gen 1) | 2,613,528 | 660 s | 41,707 | 11,871 s |
| Nov 28 10:07Z (gen 2) | 3,875,007 | 941 s | 45,121 | killed after 13,413 s (listing ~1,160 s) |

**Fitted limits.** `scripts/fit_timeouts.py` (pinned copy `archive/bin/fit_timeouts.py`) predicts a boundary sync as
the fast-lock wait (the longest fast pass of the last 48 h) + the compare (files / the slow-end compare rate) + the
small prefixes + the version listing (files / rate) + the reads (multi-version json x seconds per file) + a fixed
part. The multi-version count is the last one archive.log has for that lineage (or a killed check's plan left in
`archive/staging/parse.*/`), scaled with the run dir's growth, else files x the largest ratio measured. Rates are
measured from `archive.log` (since this change `parse-check` logs `plan json= multi= bytes= skipped= listing_secs=`
and ends its result line with `secs= reads_secs=`), with Nov 25-28 bootstrap values until it has its own. The limit is
**max(4 h, 3 x predicted)**, rounded up to 30 min.

- `fit_timeouts.py` prints the table (lineage, files, multi, predicted, limit, current drop-in, verifier limit);
  `--apply` writes `~/.config/systemd/user/jh-archive-boundary@lineage-N.service.d/timeout.conf`
  (`TimeoutStartSec=`) for every enabled `jh-archive-boundary@lineage-N.path` and the running lineage, and runs
  `systemctl --user daemon-reload` only when a value changed (status: `archive/fit.json`). A raised limit also reaches
  a boundary sync that is already running: the reload re-arms its start timeout from the new value (checked with a
  scratch unit, Nov 28).
- `--limit N` / `--verify-limit N`: the seconds the driver gives `jh-archive-lineage-N-end` and
  `jh-archive-verify-lineage-N-*` as `RuntimeMaxSec` (those transient units had no limit: a hung sync ran for ever).
- Lineage 11 at the change (4.34M files, ~50.5k multi-version json): predicted 5 h 29 min, limit 16 h 30 min; the
  ended lineages 2-10 keep 4 h.

**Health.** `archive.sh health` prints one `ALERT: ...` line per problem (exit 1) and `WARN: ...` lines (exit 0 when
there is no ALERT), then `archive health: OK` or the counts, and writes `archive/health.json`; the driver's `LAST.md`
shows its first ALERT as the headline. ALERTs: a failed `jh-archive*` unit (name, `Result`, when); a boundary sync that
died (an `archive.log` `sync start lane=boundary` without its `sync done`, with the journal's timeout named if there is
one; fast and boundary passes share `fast.lock`, so the next start, or a free lock, proves it died) or ended with
failures, unless a complete boundary sync of that lineage followed; a timeout or failure in the journal (48 h) of a
collected transient unit; `archive.sh lag` failing; an ended lineage (11 on) whose stamp
`archive/verified/lineage-N.json` is missing, not ok or older than its `ended.json`, 2 h after it ended (a
`driver/ARCHIVE-WAIVED-lineage-N` turns it into a note), or whose stamp's `refresh` (`scripts/verify_refresh.py`,
pinned in `archive/bin/`) found a file changed since the verification that S3 does not hold as it is now (the driver's
allow-listed bookkeeping files, `driver.json`, `events.jsonl`, `change-ledger.jsonl`, `NOTES.md`, `STATUS.md` at the
run dir's top level, never count); `fit_timeouts.py --apply` failing. WARNs: an archive unit past
80 % of its time limit; a lineage sync or verifier running over 4 h without one; the fit not run for 2 h. Read-only
(systemctl, journalctl, `/proc/locks`, the log, the stamps); one at a time (`health.lock`) and never re-entered.

**Slow-lane sources (jh-archive-slowfix, Nov 29, 2026).** `other/scratch` (`/data/jane-hegemon/scratch`) had not
synced since Nov 25 18:57Z: four slow passes in a row (Nov 27 06:40Z to Nov 28 18:40Z) killed its `aws s3 sync` at the
fixed 3 h `SYNC_TIMEOUT` (rc=124), two more refused it at the secret scan (`content scan incomplete (rc=1)`). Causes:

- **The full compare was CPU-bound in aws's filters.** The slow lane ran a plain `aws s3 sync` of every source every
  pass, with one `--exclude` glob per excluded file. Scratch had 1,441 (1,340 secret-scan exclusions, mostly cargo
  `thin-lto-past-keys.bin` and vendored `*key*` names, + 101 build dirs) and its S3 prefix 823,634 keys (never
  deleted, 4x the live set): aws fnmatches every local file and every S3 key against every glob, ~1.6 G matches, at
  one core under nice 19. A `--dryrun` of the same command (Nov 28 23:43Z) ran at 98 % CPU for over 8 min without
  printing one line. The few minutes left of 3 h uploaded little, so the gap never closed: at the fix 39,878 files
  (9.15 GB) of the 197,869-file, 18.9 GB set were not in S3.
- **The scan failed on one unreadable dir.** `scratch/jh-scan-branch-review/B/v-E3/library/sub` is mode 000 (a review
  fixture, Nov 26). `find` exits 1 on it; under `pipefail` the pipeline's status is the last non-zero one, so whenever
  every `rg` batch matched or there was nothing new to scan (xargs 0), the scan read rc=1 and the source was skipped.

Now:

- Slow sources (`JH_ARCHIVE_SLOW_INCR_FILES`, default 0 = all without globs; or a manifest already) go by manifest
  like the fast lane: walk, diff, `aws s3 cp` of the changed files. The full compare (no manifest, `--full`, or every
  max(24 h, 20 x its predicted time)) links the set into a staging tree (symlinks; ended lineages are never hard
  linked) and syncs the tree **without globs** (excluded files are simply not staged). Scratch's staged walk + stage
  took 9 s in a rehearsal against the real dir. Pass lines start `slow <prefix>`. The slow lane keeps its own manifests (`archive/manifests/slow/`), seeded once from the fast lane's: an ended lineage leaves the fast set after its complete sync and the lanes share no lock (lineage 11 did so at 22:26Z Nov 28, so the 00:40Z slow pass takes `runs/lineage-11` incrementally).
- Time limits from the data, the model of `fit_timeouts.py`: max(floor = the old value, 3 x predicted), rounded up to
  5 min. Sync: files / 500 per s (slowest slow-lane compare measured: lineage-7, 684/s) + changed files / 20 per s +
  changed bytes / 8 MB/s + 60 s; changed = vs the manifest, else modified since the last full compare. Scan: files /
  2,000 per s + bytes / 50 MB/s + 60 s, floor 1,800 s. Each pass line and `index-state.json` (`limit_s`) carry it.
- The content scan runs in chunks of 2,000 files (`JH_ARCHIVE_SCAN_CHUNK`), each time-boxed (600 s) under the source's
  limit. Unfinished chunks go to `archive/excluded/<prefix>.pending`: left out of this sync, scanned first next pass;
  the source syncs everything already scanned and the pass counts a failure. Paths `find` cannot read go to
  `archive/excluded/<prefix>.unreadable` and no longer stop the scan. Only a listing killed by its timeout still skips
  the source (recorded as rc=97).
- **Content changes with size and mtime kept.** `jh-archive-verify-all` (Nov 29) found 3 lineage-8 files whose S3
  copy had the right size but other bytes: the seed library had been re-installed with its old mtimes. Neither path
  could see it: the manifest held (size, mtime) and `aws s3 sync` compares size and mtime against LastModified. The
  manifest now also holds the file's **ctime**, which any write, rename-over or `utime` sets to now and nothing sets
  back: the incremental diff uploads a file whose ctime changed; a full compare first lists the files whose size and
  mtime match the manifest but whose ctime does not (`blind`) and uploads them by `s3 cp` after the sync (a failure
  leaves them out of the manifest: next pass). Staging by hard link changes the source's ctime (link and unlink), so
  after the stages are removed the pass records the ctime of the files it hard linked (`rectime`, only when size and
  mtime still match), else every pass would upload again what the last one staged. Cost: ~20 bytes per manifest
  line (lineage 11: 573 MB -> ~660 MB), no extra syscalls on the walk (the lstat already has it), a re-upload (one
  more S3 version, same bytes) when only metadata changed (chmod, a new hard link by someone else). Older manifests
  (no ctime) compare on size+mtime and are filled in by the next walk, without uploads; a file damaged before its
  manifest had a ctime is not found by this (the checksum verifier finds it). Slow sources go by manifest by default
  (`JH_ARCHIVE_SLOW_INCR_FILES=0`); only those with `--exclude` globs (`parity/*`) and the sealed prefixes keep a plain
  sync, which cannot see such a change.
- `health` names failed sources from `index-state.json`: ALERT `archive source <prefix> (<dir>) failed: ... rc=N
  (killed by its time limit (limit N s) | ...)` until a good sync (fast-lane sources after an hour of failing), ALERT
  for a scan remainder (`scan_pending`), WARN for unreadable paths.

`jh-archive-watch.timer` (every 15 min, `*:09/15`) runs `archive.sh health`, then `fit_timeouts.py --apply`. It is a
timer of its own, not part of the fast lane: a fast pass can wait 30 min on `fast.lock`, be skipped by its
`ExecCondition` or fail, and the fit and the check must run anyway; an archive pass should not reload systemd.

```bash
install -m644 scripts/systemd/jh-archive-watch.service scripts/systemd/jh-archive-watch.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jh-archive-watch.timer
```

The driver's archive gate (no next lineage before the previous one's archive is verified) is described in
[Lineages](lineages.md#the-next-lineage), step 7a.

## Lifecycle

One rule, `glacier-ir-after-30d`, on the whole bucket (`archive.sh ensure-bucket` applies exactly this one;
`archive.sh lifecycle-check` compares the live bucket with it, read-only, and exits 1 on any difference): current
versions move to **Glacier Instant Retrieval** 30 days after creation, noncurrent versions 30 days after they become
noncurrent. Glacier IR reads are immediate, so restores work the same at any age. S3's default minimum size for
transitions applies: objects under 128 KB (most frames and logs) stay in S3 Standard.

**No version is ever expired** (overseer's ruling, Nov 25 2026 16:08Z): the noncurrent versions include the only
copies of earlier attempts' logs. A noncurrent-expiry rule for `runs/` (`runs-noncurrent-expire-14d-keep-2`, commit
ef92d07d) was ruled out the same day and removed from `ensure-bucket`. `lifecycle-check` fails on any `Expiration`
of current versions, any `NoncurrentVersionExpiration` (any prefix) and an `ExpiredObjectDeleteMarker` rule.

Versioning means a file the sync uploads again (a growing `events.jsonl`, a rewritten `state.json`) keeps every
earlier upload as a noncurrent version. On Nov 25 2026 every noncurrent version under `runs/` that is **not a
beginning of the current file** (an earlier attempt's log, an older snapshot of a rewritten file) was also copied to
the plain prefix `runs-attempts/<lineage>/<path>.<version-time>` (260 objects; manifest
`runs-attempts/MANIFEST.jsonl` in the bucket and `/data/jane-hegemon/archive/runs-attempts-manifest.jsonl`; tool
`/data/jane-hegemon/scratch/ops/s3-versions-gate.py copy`), so they are ordinary current objects as well.

`aws s3api list-object-versions` shows every version.

## Security

- Block Public Access: all four settings on. Object ownership: bucket owner enforced (no ACLs).
- Default encryption SSE-S3 (AES256, bucket key); SSE-C is blocked.
- Bucket policy: deny every request not over TLS; deny reads of `vault-sealed/*` and `other/sealed/*` to everyone but the account's
  `AWSReservedSSO_AdministratorAccess_*` role.
- Tags: `project=jane-hegemon`, `owner=farce`, `purpose=permanent-archive`.
- `archive.sh ensure-bucket` re-applies all of it (idempotent).
- Jane and the drafter hold no AWS credentials and never see an archive path: the archive runs only as Felipe's
  user units on devbox-farce, outside every Jane workspace and prompt.

## The Vault

- **Manifests** (`vault/digests/*`: per-lineage digest, token list, the Vault's own command log) are copied as-is
  to `vault/digests/`. Run-dir records of the held-out (the `ADOPTION-RULE.md`, evals) travel with `runs/<lineage>/`.
- **Sealed objects** (`jane-hegemon/vault/<lineage>/heldout.enc`, `jane-hegemon/vault/ledger/used-seeds.enc` in
  `s3://exowatt-ml-models-340752802981`) are copied **server-side** (`aws s3 sync s3://… s3://…/vault-sealed/
  --sse aws:kms --sse-kms-key-id <the Vault's key>`), never decrypted and never written to local disk. They stay
  under the same KMS key as the Vault (`arn:aws:kms:us-east-1:340752802981:key/f8e7e57d-f4b9-4838-8833-63bc6fe0e8bd`,
  the AWS-managed `alias/aws/s3`) and remain openssl ciphertext whose key lives only in Secrets Manager.
- `archive.sh restore` refuses `vault-sealed/`; a held-out set comes back only through the Vault CLI, under the
  Teacher Covenant (touched once, by `final`).
- **First-time validation runs** (D44, `/data/jane-hegemon/sealed/ft-validate/<TID>/`) are exposure data: `sources`
  never lists `sealed/` (no `other/sealed/`), and `sync_sealed` uploads it only to `vault-sealed/ft-validate/`
  (SSE-KMS, the Vault's key, after the usual secret scan). `restore` refuses it like every `vault-sealed*` prefix.
- **Incident, Nov 18 05:33Z**: before that fix the 15-minute sync put the first two validation files (1977 bytes) under
  `other/sealed/`. Nothing is deleted from the archive, so they stay, but the bucket policy now denies reads of
  `other/sealed/*` exactly as of `vault-sealed/*` (`archive.sh ensure-bucket`, applied 05:43Z); the next syncs go to
  `vault-sealed/ft-validate/` only.

## Exclusions (nothing secret goes to S3)

Before a source is uploaded, `archive.sh` scans it and excludes every hit by exact path:

- **By name** (case-insensitive): `.env`, `.env.*`, `*.env`, `*key*`, `*secret*`, `*credential*`, `*password*`,
  `*passwd*`, `*.pem`, `*.p12`, `*.pfx`, `id_rsa*`, `id_dsa*`, `id_ecdsa*`, `id_ed25519*`, `.netrc`, `.npmrc`,
  `.pypirc`, `auth.json`, `*.kubeconfig`.
- **By content** (ripgrep, every file changed since the last scan; the first sync scanned everything): gateway keys
  `sk-…`, AWS access key ids `AKIA…`/`ASIA…`, `aws_secret_access_key`, `aws_session_token`, PEM private keys,
  `Bearer …` tokens and `x-api-key` headers (phi session logs), GitHub `ghp_…`/`github_pat_…`, Slack `xox…-`,
  Hypergoose `hg_…`, JWTs, and JSON fields `api_key`/`access_token`/`auth_token`/`password`/`client_secret`/`private_key`
  with a value.
- If the content scan does not finish within the source's limit, the unscanned files are left out of this sync and
  scanned first next round (`excluded/<prefix>.pending`, a `health` ALERT); the rest syncs ([Time limits and
  health](#time-limits-and-health)).
- The exclusion lists only grow (a file that ever held a secret stays out) and are kept in
  `/data/jane-hegemon/archive/excluded/` and `meta/excluded/` (paths only).

**First scan, Nov 17, 2026**: 171,610 files in scope, **0 hits**, nothing excluded. Checked by hand: the four
`sk-` pattern hits of a looser first pass were the candidate label `ask-jane-on-confident-retry`;
`smoke/tokens.json` and `vault/digests/*.tokens.json` hold Vault cell tokens (`H2-…`, opaque ids, not credentials)
and are archived as Vault manifests; `fleet/known_hosts.d/` holds public host keys; the phi session logs under
`night/sessions/` carry no headers or keys.

## Restore

`archive.sh restore <prefix> <dest>` downloads a prefix (current versions) and recreates its symlinks. It needs the
SSO profile; it never touches `vault-sealed/`.

```bash
A=~/src/jane-hegemon/scripts/archive.sh
# one round (shifts, night workspace, arms, frames, Jev calls)
$A restore runs/lineage-2/rounds/g0-jane-harness-seed /data/jane-hegemon/restore/g0-seed
# a whole lineage
$A restore runs/lineage-1 /data/jane-hegemon/restore/lineage-1
# one library version: libs/base-r1 (the seed's r1) or libs/rounds/<lineage>/<round>/ (library/rN.py + models/)
aws s3 ls --recursive s3://exowatt-jane-hegemon-archive/libs/ | grep '/library/r[0-9]*\.py$'
$A restore libs/rounds/lineage-2/g1-20ee7525fe2beb33 /data/jane-hegemon/restore/lib-g1-20ee7525
# an earlier version of a file
aws s3api list-object-versions --bucket exowatt-jane-hegemon-archive --prefix runs/lineage-2/state.json
aws s3api get-object --bucket exowatt-jane-hegemon-archive --key runs/lineage-2/state.json --version-id <id> state.json
# check a local dir against the archive (sha256 against a fresh restore; --quick = md5/ETag + size, no download)
$A verify /data/jane-hegemon/runs/lineage-2/rounds/g0-jane-harness-seed runs/lineage-2/rounds/g0-jane-harness-seed
```

Restore into a scratch dir on `/data`, never over a live run dir.

## Restore test

**Nov 17, 2026, 20:42Z**: `archive.sh verify /data/jane-hegemon/runs/lineage-2/rounds/g0-jane-harness-seed
runs/lineage-2/rounds/g0-jane-harness-seed --keep /data/jane-hegemon/restore-test/g0-jane-harness-seed`, which
restores the round and compares the sha256 of every file with the local original.

| | |
|---|---|
| Round | lineage 2, `g0-jane-harness-seed` (793 MB, incl. the night workspace (2,360 files), `arms/`, `shifts/`, the phi session, rehearsals, frames, Jev calls) |
| Files restored | 29,039, plus 6 symlinks recreated with targets identical to the originals |
| sha256 match | **29,039 / 29,039** |
| Mismatch / missing / excluded | 0 / 0 / 0 |
| Changed locally since the sync (live) | 0 (the round was finished) |

The restore dir was deleted afterwards. The three `vault-sealed/` objects (`lineage-1/heldout.enc`,
`lineage-2/heldout.enc`, `ledger/used-seeds.enc`) were checked with `head-object` only, not downloaded: each shows
`ServerSideEncryption: aws:kms` with the Vault's key `…key/f8e7e57d-f4b9-4838-8833-63bc6fe0e8bd`.

**First full sync**, Nov 17, 2026: 175,633 objects, 3.75 GB (3,749,337,484 bytes) across 23 prefixes, 0 files
excluded. The largest prefixes are `runs/lineage-2/` (100,802 files, 2.12 GB), `runs/lineage-1/` (59,004 files, 1.06 GB),
`parity/mj/` (230 MB) and `parity/janegate/` (189 MB). An unchanged re-sync takes about 2.5 minutes.
