# Remote nights (JH_NIGHT_REMOTE=1)

Jane's nights (the crystallizer pass: `night/run.py`, her sandbox `night/sandbox.py`, the Rust code gate
`night/jlbuild.py`, D56) can run on a fleet box instead of the devbox. The switch is one env flag, off by default.
With the flag unset, nothing changes: `night/run.py` never imports `night/remote.py` and every night runs exactly as
before.

## Why

Felipe's devbox rule: a lineage may use at most ~4 cores / 8 GB of the devbox. Nights run there in their own 3 GB
scopes (`night/sandbox.py` NIGHT_MEMORY_FLOOR), at most 2 at once (`stage/round.py` DEVBOX_NIGHTS_MAX, b7efbb2). From
gen 1 on, a lineage-6 generation has 6 nights (3 candidates × 2 nights, D27). They queue in 3 waves, and each wave is
a full night (up to the 120-min hard cap, D42). That adds about 2–3 h to every generation. On a night box, the 6
nights run at once, and the devbox keeps only the driver's light work.

## What moves, what stays

| Moves to the night box | Stays on the devbox |
|---|---|
| Jane's sandbox: bubblewrap as root, `setpriv` to user `jane`, phi as Jane, with the **same argv** that `Sandbox.argv()` builds on the devbox | Building the veiled workspace (Veil writer, work orders, references, README) and its lint |
| The outside end of the gateway relay (`<night>/gw/gw.sock`), which reaches the gateway through the fleet's reverse tunnel (`stage/lanes.py` `ensure_tunnel`) | The rehearsal service and its dispatch to lanes (`night/spool.py`, `stage/round.py` `rehearse_fn`); the train and look services (D53, D67) |
| The workspace (~18k files, ~300 MB), Jane's home, the spool, the pristine replay logs | The ship rule, `ship_verify`, the Veil lint of the library and the night report |
| The runtimes: `/data/floor/rt/<key>` (python, lab, phi, ~6 GB) and `/data/floor/rt/rust-<key>` (toolchain, vendored crates, warm cargo target, ~3 GB), synced once per key | `night.json`, events, the change ledger, the console |
| Each night's build cache, made **on the box** from the box's copy of the warm target (never sent) | Staging a new runtime key (a lock change rebuilds the warm cache here, once) |
| Every code gate step (`run_gate`: build for the robot, clippy, tests, the decision replay), in the night's own slice | Reading the gate's answer and installing the artifact (`install_artifact`) |

The box is a twin of the devbox: Graviton4, aarch64, 16 vCPU, 64 GB (devbox-farce is an `m8g.4xlarge`). The runtimes
are aarch64 binaries, and the code gate cross-builds x86_64 with zig from aarch64, so the box must be arm64. An x86 box
(c7i/m7i) would need a second runtime build and would show Jane a different machine. The `m8g`/`m8gd`/`c8g`/`c8gd`
4xlarge types were added to the fleet's CPU class (`fleet/config.py` `CPU_ARM_TYPES`). They launch only on an explicit
`--type`, never from the default ladder, with the arm64 Ubuntu AMI. The fleet guard checks the AMI per architecture.

## How (night/remote.py)

- **One flag, one branch point.** `run_night` builds `RemoteIsolation` (a subclass of `BwrapIsolation`) when
  `JH_NIGHT_REMOTE=1`. Everything is first done locally exactly as `BwrapIsolation` does it: the night dir, the chowns,
  the key files, the `Sandbox` object and its argv. Then it is mirrored to the box. `run.py` gained seven branches,
  each behind `getattr(isolation, "remote", False)`: the night slice, the build cache, the gate box, `night.json`'s
  `remote` record, and removing the box's copy of the night dir.
- **Same paths, same owners.** The night dir has the same absolute path on the box (`/data/floor/n-<id>`), and so do
  the runtimes. User `jane` has the devbox's uid/gid on the box. Every copy goes through rsync as root on both ends
  with `--numeric-ids -aH`, so files keep their owner, mode and mtime. Copies back (`copy_in`, `copy_out`, the session
  files) are a root `tar` on the box, unpacked here. The local result is the same as `sudo_copy_out` gives.
- **Same system files.** The sandbox binds `/usr` and some `/etc` files (`SB.ETC_DIRS`, `SB.ETC_FILES`). The devbox's
  copies are synced to `/data/jhsys` on the box. The box's own system is never touched. Every sandbox launch (Jane and
  each gate step) runs in a private mount namespace (`unshare --mount`, helper `ns.py`) that bind-mounts those copies
  over `/usr` and `/etc/...`. Then it runs the argv as the box user. `systemd-run --user --scope`, `sudo`, `timeout`,
  `bwrap` and everything inside are the devbox's binaries. A change in the devbox's package set (`dpkg` status,
  `ld.so.cache`, `/usr/local`) re-syncs before the next night.
- **Spool mirror.** One persistent ssh session (`sync.py`, root on the box) runs once a second:
  - It pushes the driver's spool files and dirs to the box, with owner and mode, deletions included. It never writes
    into a `req` dir and never sends a `.tmp`.
  - It brings back Jane's `req/*.json`. Each one is opened `O_NOFOLLOW` and must be ≤ 1 MB. It lands atomically at the
    same path here, with her owner and mode.
  - It brings back the agent's stdout/stderr (appended to `phi.jsonl` and `agent.stderr.log` as they grow) and its exit
    code. The exit code counts only once the output is drained.
  - The rehearsal, train and look services poll the local spool, unchanged.
- **The code gate.** `RemoteGate` (a subclass of `BwrapGate`) runs each step's argv on the box with
  `ns.py call` (`subprocess.run` semantics; text decoded as `text=True` would decode it). After each step it copies
  back the outputs the gate reads, at the same paths: the robot `.so` and `replay.json`. Only files that changed are
  copied, and a file gone on the box is removed here too.
- **The night slice** keeps the same name and `MemoryMax` (3G). It is created in the box user's systemd manager, so
  Jane and the gate share one night's memory there, as on the devbox. Its `MemoryPeak` is recorded in
  `night.json.remote`.
- **ssh.** All ssh uses the fleet's options: `BatchMode=yes`, `ConnectTimeout=10`, the host key pinned per instance,
  `IdentitiesOnly`, `ServerAliveInterval`, and `timeout` on both ends. A `ControlMaster` per box multiplexes the calls.
  The large argv (the system prompt) travels as a root-only file (`.agent/argv.json`), never on a command line. The
  gateway key travels inside the home dir rsync (mode 600, jane's) and is removed on both ends at cleanup.
- **Box choice.** `JH_NIGHT_BOX` names an instance. Otherwise the running arm64 box of campaign `JH_NIGHT_CAMPAIGN`
  (default `jh-night`) with the fewest live nights is used.
- **Devbox cap.** With the flag on, `stage/round.py` `devbox_nights()` is false. `night_cap` falls back to the
  capacity plan's `nights_max`, so with `JH_NIGHT_SLOTS` the plan alone decides how many nights run at once.

## The Veil guarantees

1. **Nothing the sandbox sees changes.** The argv is the devbox's argv, byte for byte. A test compares the argv shipped
   to the box with `Sandbox.argv()`; `night.json.remote.argv_sha` records it. The bind sources are the same paths with
   the same bytes: the workspace, home, spool, cache, the replay logs, the runtimes, and `/usr` plus `/etc` through the
   namespace. The box's CPU model, vCPU count and memory are the devbox's (an m8g.4xlarge), so `/proc/cpuinfo`,
   `/proc/meminfo` and `/sys/devices/system/cpu` read the same. The only difference Jane could notice is the kernel
   patch release in `uname -r` (box 7.0.0-1018-aws, devbox 7.0.0-1014-aws).
2. **The same files are visible to Jane.** The night dir parts are pushed with `--numeric-ids --delete` after the
   local handover chowns, so owners, modes and contents are identical. The night dir, `.agent/` and `/data/jhsys` are
   never bind sources. The driver's files reach the spool only through the mirror, which refuses any path outside
   `spool/` and any `req` dir.
3. **Nothing leaves the devbox's Veil boundary.** The workspace is built and linted here before anything is sent. The
   box holds only what the sandbox would see plus the helper scripts. Jane's output (workspace, report, library) is
   linted here, as before.

## Failures

- **Box loss is a night failure.** If the mirror gets no answer for `JH_NIGHT_REMOTE_LOST_S` (default 300 s), the
  agent's `poll()` raises `BoxLost`. `run_night`'s failure path emits `dream-finished` with the error and cleans up,
  and the round fails like any failed night. A spot interruption gives two minutes' notice and then the same path. A
  copy that fails during a rehearsal request is a refusal ("could not be read"). A gate step that cannot reach the box
  is a rig error, which does not count against Jane.
- **The hard cap is kept.** The driver's deadline loop (D42) stops Jane at the night's end through the box. The argv's
  own `timeout --kill-after=30` ends the sandbox on the box even if the devbox cannot reach it. The relay is bounded by
  the night's cap plus 15 min. Every box-side process of a night is bounded.
- **No box.** `pick_host` raises (no running arm64 box in the campaign), and the night fails before Jane starts.
  Bring a box up (below), or unset the flag at the next restart.

## Where and cost

| Option | Box | $/h (us-east-1, Nov 20) | Fits |
|---|---|---|---|
| **Recommended** | `m8gd.4xlarge` spot (16 vCPU, 64 GB, 950 GB NVMe for `/data`) | spot $0.16–0.70 by AZ, OD $0.92 | 6 nights at 3 GB each, with room to spare |
| Same, no local disk | `m8g.4xlarge` spot (EBS gp3) | spot $0.27–0.38, OD $0.72 | 6 nights; the warm-cache copy and cargo IO go through gp3 |
| Not used | c7i/m7i.2xlarge (x86) | $0.2–0.4 | needs an x86 runtime and toolchain build; the sandbox would see another machine |
| Not used | spare RAM on the jh-l1 GPU boxes | $0 extra | x86 again, and a night would compete with lanes for CPU on lineage 6's boxes |

Cost per night, measured (smoke below): box time is wall time × $/h ÷ nights sharing the box. A 120-min night alone
on an m8g.4xlarge spot is about $0.53. With 6 nights at once it is about $0.09 each. Root EBS adds $0.022/h per box.
Data in and out is about 0.4 GB per night inside the region, and the one-time sync is about 17 GB.

## Turning it on (operator)

```bash
AWS_PROFILE=exowatt-sso python -m fleet up --class cpu --type m8gd.4xlarge --type m8g.4xlarge \
    --campaign jh-night --lanes 8 --hours 12 --spot-type one-time --max-usd 6
python -m night.remote check                 # sync /usr + runtimes, a sandbox `true`, the gateway through the tunnel
scripts/lineage.sh stop N "remote nights from the next generation"   # at a generation boundary
JH_NIGHT_REMOTE=1 scripts/lineage.sh start N # resumable; lineage.sh passes the flag (and JH_NIGHT_CAMPAIGN)
```

`scripts/fleet-tick.sh` extends the night campaign's boxes (`JH_NIGHT_CAMPAIGNS`, default `jh-night`) while a lineage
is active, as it does for the lanes. Turning it off is the same restart without the flag.

## Smoke (Nov 21)

`night/smoke_remote.py` runs on a copy of lineage 6's gen-0 day under
`/data/jane-hegemon/scratch/remote-nights/smoke`, never in `runs/`. The night uses the real driver, the real sandbox,
the real code gate and lineage 6's exam `night` rule. The rehearsal rig is a stand-in (each order replays its own day
outcome; no lanes), and there is no GPU machine. Numbers are in the table below and in `smoke-report.json`.

The smoke box was an `m8g.4xlarge` spot in us-east-1a at $0.265/h, 200 GB gp3 root, no instance disk. The memory
figure is the night slice's `MemoryPeak` (3G cap) and includes page cache.

| Night | Where | Agent | Wall | Code gate (steps) | Rehearsals | Memory peak | LLM |
|---|---|---|---|---|---|---|---|
| rs3 | box | scripted | 170 s | ok 63.4 s (build 14.2, clippy 4.5, test-build 13.8, test 0.6, build-here 14.7, replay 13.9) | 1 started, 1 finished | 1.75 GB | $0 |
| ds1 | devbox | scripted (same) | 164 s | ok 63.6 s (build 13.8, clippy 3.4, test-build 13.7, test 0.5, build-here 14.5, replay 13.9) | 1 started, 1 finished | 1.33 GB | $0 |
| rj1 | box | **Jane** (Opus, 30-min cap) | 925 s (she ended at 15 min) | ok 63.3 s, then ok 43.5 s | 2 started (84 orders, at +4.2 and +11.8 min) | 2.33 GB | $1.00 |
| L6 g0 n0 (recorded) | devbox | Jane (120-min cap, real lanes) | 6162 s | first at +23 min, 67.1 s | 3 | (not recorded) | $11.21 |

- **Same outputs.** rs3 and ds1 ran the same script on the same inputs:
  - The code gate's robot artifact is byte-identical (sha256 `389b53d7…`, 5,879,504 bytes), from identical sources.
  - Every workspace file matches (18,065 files, same names, modes and contents). The only differences are the night's
    end time in `README.md` (and so in `system-prompt.md`) and the script's own timings in `night-report.md`.
  - The script's first look inside the sandbox reads the same thing on both: `jane`, aarch64, 18,066 files under
    `/work`, 295 MB, the same cargo.
- **What Jane sees**, from `python -m night.remote check` (the same probe in a devbox sandbox and a box sandbox):
  - The same: CPU part and count, MemTotal, hostname, uid/gid, every bound `/etc` file, the environment, the binaries
    (python, bash, cc, libc), and the workspace and home manifests.
  - In `/usr` (233,459 files) and `/opt`, names, sizes, modes, owners, mtimes and link targets all match. Three
    metadata fields differ:
    - `st_nlink` of the runtime's site-packages files: 6 on the devbox, where they are hardlinked from the lab venv
      into 5 runtime keys; 1 on the box.
    - `st_size` of 171 directories (ext4 directory blocks).
    - The second of the sandbox's own `/opt` tmpfs.
- **Memory.** The box's slice peak is higher on a fresh box: the runtime's first reads land in the night's cgroup as
  page cache. On the devbox those pages are already cached by earlier nights. Jane's night peaked at 2.33 GB of 3 GB.
- **Devbox load during a remote night**: the driver process only (about 140 MB RSS; about 30 s of CPU for building the
  workspace, then near idle). The devbox ran no cargo and no bwrap for the night.
- **One-time box preparation**: the first `check` took 206 s (`/usr` in 156 s, one runtime in 40 s). A Rust runtime
  took 27 s. Later nights start in about 1 s, and pushing the workspace takes 1–2 s.
- **Hard cap on the box** (night `rcap`): a scripted agent sleeping past a 5-min cap was stopped through the box at the
  deadline. `agent_stopped_at_deadline` was true and the agent's rc was -15 (SIGTERM), as on the devbox. The night
  ended 2 s after its deadline, with nothing left on the box (no process, no night dir).
- **Spend**: box about 1.3 h × $0.265 + EBS ≈ $0.40, LLM $1.00 (Jane's night), data ≈ $0.3.

## Open risks

- The box's kernel patch release differs from the devbox's (`uname -r`); everything else Jane can read is the same.
- `/usr` is re-synced when the devbox's package set changes. A non-package change under `/usr` (outside
  `/usr/local/{bin,lib,sbin}`) is not detected; `python -m night.remote check` after a manual install re-syncs only if
  the stamp moved.
- A new Rust runtime key (a `Cargo.lock` change) still builds its warm cache on the devbox once (`warm_with`), then
  syncs.
- Each box serves the nights placed on it (one box: every night). Losing it fails every night running on it.

## Several night boxes: placements (Nov 25, jh-l11-nights)

A generation's nights start in the same second and each picks its box (`pick_host`, in `RemoteIsolation.prepare`)
minutes before its agent runs. Counting live agents only, every night saw 0 everywhere and went to the first box
(14 of 14 with 3 boxes). With two or more boxes answering, a pick now counts, per box, the larger of its live agents
and the nights this devbox placed there and has not cleaned up: `/data/floor/.night-picks.json`
({night dir: box, round pid, until}), flock'd and shared by every round process. Ties go to the lowest box id. 16 nights
on 3 boxes land 6/5/5, 14 land 5/5/4, 12 land 4/4/4. The night's cleanup (and a failed prepare) releases its entry; an
entry whose round process is gone, or older than the night's cap + 30 min, drops out. Each pick is one log line with
the counts it saw, and night.json `remote.pick` holds the same. The file is driver-side: no sandbox binds the floor's
root, the Veil does not read it, and no box sync copies it.

- **One box:** exactly as before. No file is read or written, and night.json has no `pick`.
- **Pinned (`JH_NIGHT_BOX`):** the same.
- **Fails open:** the file unreadable or unparseable, or its lock not taken in 10 s: that night picks by live agents
  only (one log line). A night is never refused for it.

## Fallback when the night box fails (Nov 21, overseer)

If the night box is unreachable at a night's start, or it is lost mid-night, stage/round.py reruns that night from
scratch on the devbox. That covers RemoteError, BoxLost included: no box, a failed prepare, no answer for 300 s, and
sandbox or mirror failures. It never covers Jane's, the library's or the rig's own errors.
- **Driver:** the rerun uses driver `force_local`, run in its own devbox slot: at most `DEVBOX_NIGHTS_MAX` (2) at once,
  tracked in `run/devbox-night-slots.json` across the lineage's round processes, under Felipe's devbox rule.
- **Deadline:** the rerun gets its own (D42).
- **Record:** a `night-fallback` event and an `operator-rerun` row in the change ledger.
- **Measurement-neutral:** the lost night never finished, so nothing of it is read.
- **The box after a reclaim:** the box is a persistent spot request, with interruption behaviour stop: AWS restarts the same
  box when capacity returns (its instance disk is wiped). A later round process re-prepares it (about 3.5 min) and nights
  go remote again.

## One sync per runtime tree (Nov 21)

Lineage 6's gen 2 started four nights in two round processes within a second. Both processes rsynced the same runtime
tree to the box at once, and rsync failed with rc 23 ("File exists" on hard links). All four nights fell back to the
devbox, as designed.
- **The fix:** `night/remote.py` `tree_lock`, a local flock per (box, tree) around the mark check and the sync, so a
  tree syncs once across every round process.
- **Timeout:** a holder waits at most 65 min. After that it gets RemoteError and its night falls back to the devbox.

## The model route at every night start (Nov 26, jh-tunnel-night)

At 00:59:47Z Nov 26 the gateway tunnels of two night boxes ended at their 12-hour bound (`timeout 43200 ssh -N -R`).
The tunnel was made only in `Host.prepare` (once per round process), so nothing re-made it: two nights started with no
route to the model, got zero output twice and ended the round, while `night_preflight` (run from the devbox) said ok.
Now `RemoteIsolation.agent` calls `night_route` right before Jane starts (and `agent_again` before a resumed part):
- **Tunnel:** `stage/lanes.py ensure_tunnel` every night (alive: returns at once; dead: made again). A night box's
  tunnel is made with its own bound, 72 h (`ensure_tunnel(box, bound_s=...)`, `NIGHT_TUNNEL_BOUND_S`, env
  `JH_NIGHT_TUNNEL_BOUND_S`), kept in the record as `bound`: a generation runs 20-28 h with nights live nearly all the
  time, so a 12-hour tunnel would end under live nights. Lanes keep 12 h: their call, argv and record are unchanged, and
  a record without `bound` reads as 12 h. If the record says the tunnel reaches its bound before now + the night's
  cap + 30 min, it is re-made (at 72 h) when no other night is live on the box; with one live it is kept and logged.
  "Live" = an agent running there (pick_host's count) or a night that passed its check and has not started its agent
  yet (a mark under `/data/floor/rt/.remote-<box>-starting/`, dropped when the agent's pid is up or the night ends).
  Every night start logs the tunnel's age and what is left of its bound; `night.json` `remote.route` has `age_min`,
  `left_min`, `bound_h` and `made` (true / false).
- **Lock:** the per-box lock (`tree_lock` "tunnel") is held only while the tunnel is made or re-made, never across a
  model call: nights on one box check at once. Not taken in 15 min: `NoModelRoute` (never a plain RemoteError).
- **Model check from the box:** one call through `https://llm.dev.exowatt.com:18443/v1/messages` with the night's key,
  endpoint and model (`night_preflight`'s request). The key travels on ssh's stdin into `curl --config -` only (a `"` or
  `\` in it is escaped for curl's config). Pass = HTTP 200 with text and billed tokens; any other reply (a null token
  count, a reply that is not a JSON object) is a failed check. A failure: one re-make (no other night live; none when
  another night re-made the tunnel meanwhile) and one more call; still failing: `NoModelRoute` (a RemoteError).
- **Round:** `NoModelRoute` never goes to the devbox fallback: the night waits 10 min (`JH_NIGHT_ROUTE_WAIT_S`) and
  tries again, at most 3 tries; `pick_host` skips a box whose check failed (or whose tunnel could not be made in
  `Host.prepare`) in the last 15 min while another box is up, and then keeps the per-box limit (exam
  `night_slots.per_box`): with every other box at it, the night waits in `pick_host` for room. After 3 the round fails
  with "no night box had a route to the model". A remote night whose model never answered gets 3 tries 10 min apart
  (devbox nights: 2, as before). A lost box (BoxLost, other RemoteError) still reruns on the devbox. A tunnel that
  cannot be made in `Host.prepare` is `NoModelRoute` too (it used to end the round).
- **Jane's clock:** the night's deadline is fixed when the night starts (`night/run.py` `_run_night`), before the box is
  picked; the pick, the route step and any wait for room come out of the night's own cap, like the rest of its setup.
