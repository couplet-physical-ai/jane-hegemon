# Data archive

Every byte of Jane-Hegemon data is kept off the devbox, permanently, in
**`s3://exowatt-jane-hegemon-archive`** (account 340752802981, us-east-1, the Vault's region). Code and docs stay in
git; this page is about the data that git does not hold: run dirs, Jane's libraries, Jev and realtime call logs,
frames, diagnostics, ledgers, parity and gate runs, fleet state, and the Vault's sealed held-out sets.

The archive never deletes anything: syncs run without `--delete`, the bucket keeps every version of every object,
and the lifecycle only changes storage class.

| | |
|---|---|
| Bucket | `s3://exowatt-jane-hegemon-archive` (versioned, private, TLS only, SSE-S3) |
| Script | `scripts/archive.sh` (`sync`, `restore`, `verify`, `ensure-bucket`, `sources`) |
| Units | `scripts/systemd/jh-archive.{service,timer}`, `scripts/systemd/jh-archive-boundary@.{path,service}` |
| Log | `/data/jane-hegemon/archive/archive.log` (copied to `meta/archive.log` every sync) |
| Index | `INDEX.json` + `INDEX.md` at the bucket root, refreshed every sync |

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

Symlinks are not followed (the round `shifts/day` and `rehearse-*-old` links point into the run's `shared/`, which is
archived once). Each prefix's links are recorded in `meta/symlinks/<prefix with / as +>.tsv` and `restore`
recreates them, targets verbatim.

`INDEX.json` / `INDEX.md` list every prefix with its source path, file count and bytes of the synced set, excluded
file count, last successful sync time and reason, last exit code, the lineage's generation (from `state.json`), and
the generation-boundary syncs per lineage.

## Schedule

- **Every 15 minutes**: `jh-archive.timer` → `jh-archive.service` runs `archive.sh sync --reason timer`
  (`Persistent=true`: a missed run happens at the next boot/login).
- **At every generation boundary**: the core rewrites `runs/<lineage>/state.json` when a generation ends;
  `jh-archive-boundary@<lineage>.path` (`PathChanged=`) starts `jh-archive-boundary@<lineage>.service`, which runs
  `archive.sh sync --reason boundary-<lineage> --lineage <lineage>` and records the generation number in `INDEX`.
- **One sync at a time**: a second invocation waits on the flock `/data/jane-hegemon/archive/sync.lock` (up to 4 h)
  rather than running in parallel. A path trigger that fires while its service is already running is folded into it.
- **Low priority**: nice 19, idle I/O class, `CPUQuota=100%`, `MemoryMax=4G` (in the unit's cgroup; run by hand
  the script re-execs itself under `systemd-run --user --scope -p CPUQuota=100%`). Every aws call is under `timeout`.
- The units run the **newer (mtime)** of the live checkout's `~/src/jane-hegemon/scripts/archive.sh` and the pinned
  copy `/data/jane-hegemon/archive/bin/archive.sh`. **Re-pin** a fix at once, without touching the live checkout:
  `install -m755 scripts/archive.sh /data/jane-hegemon/archive/bin/archive.sh` (from a worktree at the fixed commit);
  the live checkout takes over again when it pulls a newer copy at a boundary.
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
install -m644 scripts/systemd/jh-archive.service scripts/systemd/jh-archive.timer \
  'scripts/systemd/jh-archive-boundary@.path' 'scripts/systemd/jh-archive-boundary@.service' ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now jh-archive.timer jh-archive-boundary@lineage-2.path
systemctl --user list-timers | grep jh-archive
```

### A new lineage

The run dir is picked up by the 15-minute sync on its own (`runs/<lineage>/`). For syncs at its generation
boundaries, once `runs/<lineage>/state.json` exists:

```bash
systemctl --user enable --now jh-archive-boundary@lineage-3.path
```

## Lifecycle

One rule, `glacier-ir-after-30d`, on the whole bucket: current versions move to **Glacier Instant Retrieval** 30
days after creation, noncurrent versions 30 days after they become noncurrent. There is no expiration rule of any
kind and none may be added: nothing in the archive is ever deleted. Glacier IR reads are immediate, so restores
work the same at any age. S3's default minimum size for transitions applies: objects under 128 KB (most frames and
logs) stay in S3 Standard.

Versioning means a file the sync uploads again (a growing `events.jsonl`, a rewritten `state.json`) keeps every
earlier upload as a noncurrent version; `aws s3api list-object-versions` shows them.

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
- If the content scan does not finish, that source is not synced this round.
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
