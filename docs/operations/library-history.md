# Library history

Every night Jane (the crystallizer) starts from a library, writes the next one and rehearses it. Whether it ships or
not, the library she left is recorded as one git commit in a bare repo on the devbox:

```
/data/jane-hegemon/library.git           the history (bare repo, ours; Jane never sees it)
/data/jane-hegemon/library-index.json    one row per commit, for the console
```

It is pure bookkeeping: `scripts/libhistory.py sync` reads finished nights from the run dirs and the library store
(`/data/jane-hegemon/libs/`) and writes only this repo, its scratch dir and the index. It changes no exam digest, no
frozen file, nothing a box loads and nothing Jane reads or writes. The repo is never bound into a night sandbox.

## How it is stored

**One commit per night library**, in night-finish order, author `Jane night runner`, committer
`Hegemon bookkeeping`, dated the night's finish time. The **parent is the night's input library**
(`library_sha_in`), so the history is a real DAG: a night that starts from a shipped library hangs under that
night's commit; today every night of lineages 1-3 starts from the base `ca293f89`, so they fan out from it.

| commit | tree |
|---|---|
| base / seed library (root) | `libs/base-r1` as stored: `library/`, `models/`, `models.json` |
| shipped night | the shipped library (`libs/rounds/<lineage>/<round>/`) |
| kept night with a revised library | Jane's final workspace library (`night/workspace/lib`) |
| kept night, nothing new written | the parent's tree with only `NIGHT-REPORT.md` changed |

Each tree also holds `NIGHT-REPORT.md` (the night's `report.md`), `lib-candidates/` when Jane kept a candidate
beside `lib/`, and `models.json`: path, sha256, bytes and where on `/data` of every model file. Files over 1 MB
(checkpoints) are listed there and never committed. Shift logs, frames, rehearsal cells and anything from
dev/guard/held-out/first-time never enter a tree.

Night reports are train-side, but each is checked for sealed material (held-out tokens, exam seed blocks,
first-time task ids, the machinery behind the curtain: exam, referee, lineage, sim words). A report with a hit is
left out and the commit says so, without quoting the words. Jane's own working words (the lab's digital twin, her
own held-out checks) are not sealed.

Diffs against the base show the Veil's reading copy too: Jane edits `r1.py` with comments and docstrings stripped
(`veil/reading.py`), so every night's first diff removes about 320 base lines before her own changes. Compare two
nights (`git diff A B`) or one file (`-- library/r2.py`) to see only what Jane changed.

### Commit message

```
lineage 2 gen 2 open-groups-tried-on-twin night 1: shipped (6−5 ×4)

Candidate, Round, Library: ca293f89 -> c4246970 (version r2), Tree (which source), Ship reason,
Rehearsals (each one: id, status, W/L/paired, orders, library sha, cut-off or error), Night usd and wall,
Exam digest, Run dir, Night report, Voided round (reason) when the round was voided

Lineage: 2
Gen: 2
Candidate: g2-bf504e7ff78ef53b
Round: g2-bf504e7ff78ef53b.n1
Night: 1
Shipped: yes
W: 6
L: 5
Library: c4246970
Kind: night
Key: /data/jane-hegemon/runs/lineage-2|g2-bf504e7ff78ef53b.n1|1
```

The subject is `lineage N gen G <candidate label> night K: shipped|kept (W−L ×R)`: W−L of the rehearsal that
decided, R = rehearsals that night (refused and cut-off ones included). Voided rounds carry a `Voided: yes` trailer.

### Refs

| ref | points at |
|---|---|
| `refs/nights/lineage-N/<round>` | every night commit (also the sync's key: run dir + round id + night index) |
| tag `shipped/lineage-N/<round>` | every shipped night library |
| tag `base/<sha8>` | a base or seed library (`base/ca293f89`) |
| tag `adopted/lineage-N` | the champion library of a lineage whose final adopted (`ended.json`); none yet |
| branch `champion/lineage-N` | the champion's first shipped night library, else the lineage's seed library; moves on promotion (reflog kept) |
| branch `main` | the newest lineage's champion |

### A Rust library (lineage 4+, D56)

A Rust library dir (`rust/Cargo.toml` or `library/build.json`) is recorded the same way, with two differences:

- **The sources are the tree.** `rust/` (the cargo workspace Jane evolves: crates, Cargo.toml, Cargo.lock),
  `library/` (the loaders and `build.json`, the manifest) and `models/`. `git diff` between two nights is a diff
  of Rust sources.
- **The built module is never a blob.** `library/<module>.abi3.so` goes into `models.json` by sha256, bytes and
  where it is on /data, marked `"built": true, "committed": false`, at any size. `build.json` records the same
  sha256 together with the sources' sha256 it was built from. `rust/target/` (build output) is skipped. The
  commit message counts the built modules.

## Reading it

```bash
export GIT_DIR=/data/jane-hegemon/library.git
git log --graph --all --oneline                      # the whole DAG
git log --oneline champion/lineage-2                 # what the champion runs
git tag -l 'shipped/*'                               # every shipped library
git show shipped/lineage-2/g2-bf504e7ff78ef53b.n1 --stat
git diff refs/nights/lineage-2/g3-af01515f23fa1f1b refs/nights/lineage-2/g3-af01515f23fa1f1b.n1 -- library/r2.py
git show shipped/lineage-1/g0-jane-harness-seed:NIGHT-REPORT.md
git log --format='%h %(trailers:key=Shipped,valueonly,separator=) %s' --all --no-walk

cd ~/src/jane-hegemon
python3 scripts/libhistory.py show                   # a table: lineage, gen, night, round, shipped/kept, W-L, +/-
python3 scripts/libhistory.py diffstat               # git diff --stat of every night against its input library
python3 scripts/libhistory.py diffstat g2-bf504e7ff78ef53b.n1
```

`library-index.json` rows: `{commit, parent, kind, lineage, gen, candidate, round, night, shipped, adopted, voided,
w, l, library, subject, refs, files_changed, insertions, deletions, at}`. Nothing is written to any lineage's
`events.jsonl`.

## Running it

`jh-libhistory.timer` (systemd user) runs `jh-libhistory.service` every 10 min (`timeout 300`, `MemoryMax=1G`,
`CPUQuota=100%`, nice 19). Like `jh-spend`, the service runs from its own detached checkout of `origin/main`, a
separate clone at `/data/jane-hegemon/libhistory/repo` (fetch + `checkout --detach` before each run), never the live
lineage checkout. It is the "night runner commits" path without touching `night/run.py`: a night is recorded within
10 minutes of its `night.json`. A sync is idempotent (a recorded night's ref exists, so it is skipped), takes a lock
(`libhistory/sync.lock`) and rebuilds the same hashes from scratch (fixed dates, trees from files only).

```bash
git clone -q --filter=blob:none https://github.com/Exowatt-Labs/jane-hegemon.git /data/jane-hegemon/libhistory/repo
cp scripts/systemd/jh-libhistory.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jh-libhistory.timer
systemctl --user start jh-libhistory.service && journalctl --user -u jh-libhistory -n 20
```

Sources: `runs/lineage-N/rounds/<round>/night/night.json` (+ `report.md`, `workspace/lib`, `workspace/lib-candidates`),
`libs/rounds/...`, `runs/lineage-N/state.json` (champion), `seed-library.json`, `ended.json` (adopted),
`instrument-void.json` (voided), `events.jsonl` (`dream-finished`: finish time, gen, exam digest). Only
`runs/lineage-<N>` dirs count: smoke, dress-rehearsal and calibration runs are skipped, and a night attempt voided
before it wrote `night.json` (e.g. `_void-night-*`) produced no library.

## Archive

`scripts/archive.sh` syncs `library.git` to `s3://exowatt-jane-hegemon-archive/library-history/library.git/` and the
index to `library-history/library-index.json` (a normal prefix, never under `vault-sealed/`). The repo never runs
`gc` or `pack-refs` (`gc.auto=0`) and refs only move forward, so the no-delete sync restores a consistent repo.
`libhistory/` (the code clone and scratch) is not archived. See [Data archive](data-archive.md).
