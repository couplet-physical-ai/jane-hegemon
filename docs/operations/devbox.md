# Devbox guard (memory and earlyoom)

The loop's orchestrator runs on Felipe's devbox. It shares that machine with everything else he runs there: other
agent sessions, builds, Postgres clusters, Copper. The devbox has 63 GB of RAM, **no swap**, and runs
**earlyoom**, which sends SIGTERM to the highest-badness process whenever available memory falls to 10 % or below.

## The Nov 17 20:21Z incident

- **What happened.** At 20:21:17Z available memory dropped to 6.2 GB (9.9 %) for about eight seconds. earlyoom then
  sent SIGTERM to 18 of farce's processes, one by one: Copper's web process and Copper, two `aws s3 sync`
  processes (the archive backfill), **lineage 2's three gen-1 round processes**, the first spend-tracker run, Xvnc, two
  node processes and kache. The core saw its round die and exited ("stage.round round exited null").
- **What it was not.** It was not a stray `kill(-1)`. Processes such a kill would have hit (mcp-remote proxies,
  user systemd) survived, and the system journal names earlyoom for every kill.
- **The cause.** No single process can be named after the fact, because this box keeps no atop/sysstat history.
  Contributors were parallel test suites, kache (13 GB cgroup peak), the backfill, Copper, the lineage itself and the
  Postgres clusters of other sessions.
- **Recovery.** Lineage 2 resumed at 20:42Z with no work lost (hegemon#12: a generation resumes after drafting).

## jh-guard

`scripts/jh-guard.sh` runs as the user service `jh-guard` (`scripts/systemd/jh-guard.service`, installed as
`~/.local/bin/jh-guard`):

- **Protection.** Every minute it lowers `oom_score_adj` to −500 (`sudo -n choom`) on every process of every active
  `jane-lineage*` unit. That covers the core, its round processes and Jane's nights. Children inherit the value, so
  earlyoom and the kernel pick other victims first. Changes are logged to `/data/jane-hegemon/mem/protect.log`.
- **Memory watch.** Every 10 s it reads MemAvailable. Below 25 % it appends a snapshot to
  `/data/jane-hegemon/mem/<date>.log`, at most one per minute. A snapshot holds `free`, the top 20 processes by RSS
  and the 20 largest cgroups, so the next spike has a name.

A lineage killed anyway is restarted by the lineage driver ([Lineage driver](lineages.md)) and resumes where it was.

Install or update:

```bash
install -m 755 scripts/jh-guard.sh ~/.local/bin/jh-guard
cp scripts/systemd/jh-guard.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now jh-guard
systemctl --user restart jh-guard   # after an update
```

## Rules for local work

- Run every test suite under its own session and memory cap, one suite at a time:
  `systemd-run --user --scope -p MemoryMax=4G -p CPUQuota=200% setsid -w python3 -m unittest discover -s stage/tests -t ..`
- Every signal goes through `stage/safekill.py`. Box-side scripts guard inline. Test packages install a kill guard
  that fails any test signalling pid ≤ 1 or its own process group.

## Heavy jobs wait for memory

`scripts/jh-memok` (installed as `~/.local/bin/jh-memok`) exits 0 only when MemAvailable is at least 16 GB (or the
number of GB given). The archive units use it as `ExecCondition`: a sync that would start below 16 GB is skipped and
the next one catches up. Every job on this box runs in a `systemd-run --user` scope with MemoryMax ≤ 8G and
CPUQuota ≤ 400%. Anything bigger runs on a CPU box (`fleet --class cpu`).
