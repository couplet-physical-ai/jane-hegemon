# fleet/: the GPU fleet controller

`python -m fleet <cmd>` (or `fleet/fleet <cmd>` from anywhere). Python 3 stdlib only; it shells out to
the `aws` CLI and `ssh`. Runbook and design: [docs/infra/gpu-fleet.md](../docs/infra/gpu-fleet.md).

Owned by Hegemon. It packs lanes onto the boxes the quota allows, keeps every box tagged with an owner
and `exowatt:shutoff-at`, stops idle boxes, and never starts, stops or re-tags a box it did not launch.

**GPUs are shared** (decision D18): other tenants on a box are normal. The controller schedules by
capacity (what fits next to them right now), watches our throughput, and never evicts anyone. See
[Shared tenancy](#shared-tenancy).

## Never starve devbox-farce (HARD RULE)

The devbox runs every agent session. Bulk CPU work (MuJoCo lanes, parity batches, sweeps) runs on CPU spot boxes
launched by this controller (c7i/c8g/c7a; Standard quota, separate from G/P; never request increases). On the devbox
only tiny, capped things: 4 cores + 8 GB total (`systemd-run --user --scope -p CPUQuota=400% -p MemoryMax=8G`), and
skip when available memory < 16 GB or load > half the cores. Details: [gpu-fleet.md](../docs/infra/gpu-fleet.md).

## Hard rules (enforced in code, not just written here)

| rule | where it is enforced |
|---|---|
| Every AWS call is `timeout 60 aws … --no-cli-pager` (waits ≤ 600 s), stdin closed, `AWS_PAGER=""`. | `aws.run` is the only caller of the CLI; a test pins the argv |
| Every ssh is `-o BatchMode=yes -o ConnectTimeout=10` with a remote `timeout N` and a local `timeout N+15`; host keys pinned per instance id. `GIT_TERMINAL_PROMPT=0`. Nothing prompts. | `health.ssh_argv` |
| Profile `exowatt-sso`, account **340752802981**. If SSO is expired the command stops with exit 3 and the re-login line; it never tries a device login. | `aws.AuthExpired`, `ops.check_account` before any mutation |
| **Never request a quota increase.** | `aws.run` refuses every op outside a read allow-list and a 7-op mutating list; no Service Quotas write is in either |
| **Never touch an instance unless it carries `exowatt:controller=jane-hegemon` AND is recorded in the state file** with the same region and lane pool. | `guard.may_touch` |
| Hard deny-list checked before **every** mutating call, even when the tags match: `dodo-sim*`, `exowatt:app=gpuboxes`, `exowatt:gpubox-slot`, any ASG member, `eden-eval*`, `exowatt-omniverse*`, `arch-bench*`, `athena-*`, `emu-build-box`, `ercot-analyst*`, `dsv4-serve*`, `nemotron-transcribe*`, `owner` ≠ farce. | `guard.deny_reason`; every mutation gets a `Permit` from `guard.authorize*` after a **fresh** describe, bound to one op, one region and the exact ids |
| Never evict another tenant. A box we own that another tenant is actively using (ssh user, DCV viewer, their GPU util ≥ 10 % or ≥ 2 vCPU) is not stopped: our lanes are stopped, the box is left for them and the deferral is recorded. A box ssh cannot verify is not stopped unless `--unreachable-ok`. | `ops.take_down`, `health.activity` |
| Guest-pool boxes are never started, stopped, terminated or re-tagged; over ssh only the read-only probe and the stop-our-lanes script run there. | `guard.guest_reason` (deny path of every permit and launch), `ops.cmd_lanes_stop` |
| Our processes are stopped only by recorded pid / process group under `~/jane-lanes/<lane>/pid`, after checking they belong to the ssh user. | `health.STOP_LANES` |
| Never `pkill`/`killall`; kill nothing by pattern. | a source test fails the build if either word appears |
| No limits in robot/sim code. | nothing here touches robots or sims |
| `up` needs `--approve` (Felipe's go for that run) and `--max-usd`; it refuses a plan whose estimate exceeds it. | `ops.cmd_up` |
| Every box: IMDSv2 + `InstanceMetadataTags=enabled`, `exowatt:shutoff-at` a Unix epoch ≤ now + 12 h, owner tags, volume and spot-request tags, `ClientToken`. | `guard.authorize_launch` refuses a request missing any of them |

## Commands

```bash
python -m fleet audit [--json]           # every GPU instance in us-east-1/us-east-2/us-west-2/ap-northeast-1:
                                         # name, id, type, state, lifecycle, owner, launched, "controller may touch: yes/no (why)"
python -m fleet quota [--json]           # per region × G/P × on-demand/spot: quota, used (describe + CloudWatch AWS/Usage),
                                         # safety margin (32 vCPU in us-east-1), headroom; over-limit reads headroom 0
python -m fleet plan --lanes N --hours H [--campaign X] [--region R]… [--type T]… [--on-demand-ok] [--spot-type one-time]
                                         # read-only: restart own stopped boxes first, then the spot ladder
                                         # g7.8xlarge → g7e.4xlarge over AZs (cheapest spot AZ first), us-east-1 → us-east-2 → us-west-2
python -m fleet up --campaign X --lanes N --hours H --max-usd D --approve [plan flags] [--no-gate]
python -m fleet status [--json] [--no-quota]   # also writes /data/jane-hegemon/fleet/status.json; the tick for
                                         # capacity/throughput/guests: */5 * * * * … timeout 600 python3 -m fleet status --no-quota
python -m fleet extend --hours H (--campaign X | --box ID | --all)
python -m fleet down (--campaign X | --box ID | --all) [--terminate] [--unreachable-ok]
python -m fleet idle-sweep [--dry-run]   # cron it: */5 * * * * cd ~/src/jane-hegemon && timeout 900 python3 -m fleet idle-sweep
python -m fleet gate --box ID            # re-run the health gate on one own box
python -m fleet lanes-stop (--box ID | --guest NAME) [--lane L]…   # stop OUR lane processes only; nothing else
```

Exit codes: `0` ok, `1` AWS error, `2` refused by a safety rule (or partial `up`, or `down` deferred for an
active tenant), `3` SSO expired.

**Lanes per box** on an empty box = min(vCPU / 4, cap): g7e.4xlarge 4, g7.8xlarge 6 (Jane's cap), g7e.12xlarge
12. On a running box it is what fits right now (see [Shared tenancy](#shared-tenancy)); `plan` uses that
measurement when it is ≤ 15 min old.

**`up`** reconciles the state file, plans, then for each box: records a pending launch (token) → `run-instances`
with a `ClientToken` (a timed-out call is retried with the same token, so it cannot double-launch) → walks
AZs on capacity errors (`InsufficientInstanceCapacity`, `Unsupported`), drops a region/class on quota errors
(`VcpuLimitExceeded`, `MaxSpotInstanceCountExceeded`), retries `IncorrectSpotRequestState` every 10 s for ≤ 5 min
on restarts → health gate. Default market: persistent spot, stop on interruption. `--spot-type one-time`:
one-time spot, terminate on interruption and on shutdown (throw-away boxes, smoke tests).

**Health gate** (a box is `ready` only when all pass): `wait instance-running` (≤ 600 s); IMDS tags enabled
(fixed if not); ssh up (≤ 600 s); boot settled (uptime ≥ 180 s, systemd running); `gpubox-autooff --dry-run`
prints `source=tag`; `nvidia-smi` shows a GPU on driver R580. Other users' GPU processes, ssh sessions and the
AMI's DCV autologin desktop are co-tenancy and **do not** fail the gate; the gate records them (`tenants`) and
how many lanes fit next to them. On our boxes it stops the lab AMI's autostarted Isaac units (`isaac-real-page`,
`puranjay`'s `isaac-lab-stream`/`isaac-sim-live`/`isaac-sim-page`) only when each is provably idle (no client
connection, no GPU use, nobody logged in); anything it can't prove idle is left running and simply uses
capacity. It never touches DCV, desktops, docker or anyone's session. EBS hydration (`learning/arch/box.sh
setup`, ~25 min) is the lane runner's job, not the gate's.

**`down`**: one-time spot → terminate; persistent spot / on-demand → stop (disk kept), or `--terminate`, which
cancels the persistent spot request first (otherwise AWS relaunches the instance). If another tenant is actively
working on the box, `down` doesn't stop it: it stops **our** lanes, leaves the box for them, records
`deferred {ts, why, tenants}` in the state file and returns `deferred` (exit 2); the box still auto-offs at its
shutoff tag. An idle co-tenant (the DCV autologin desktop with no viewer) doesn't defer. Then it lists the
controller-tagged pending/running/stopping set, which must be empty after a full teardown.

**`idle-sweep`**: idleness = no work from anyone: none of our lanes or controller jobs alive
(`~/jane-lanes/*/pid`, `~/.jane-hegemon/jobs/*.pid`), no active tenant (ssh user, DCV viewer, their GPU util
≥ 10 % or ≥ 2 vCPU), total GPU util < 10 %. Idle for ≥ 15 min across sweeps (and uptime ≥ 15 min) → stop
(persistent/on-demand) or terminate (one-time spot). An active tenant → never stopped while they work. Each sweep
also records a throughput sample.

**`extend`** writes a **new** `exowatt:shutoff-at` = now + min(H, 12) h (gpubox-autooff caps each value at 12 h
after it first sees it) and re-verifies over ssh that the agent reads `source=tag` with that deadline.

## Shared tenancy

Decision D18 (Nov 16, 2026, Felipe): *"our GPUs are shared — it's OK to share as long as we are still getting
cycles in."* Code: `fleet/share.py` (pure), `health.PROBE`, `ops.observe`.

**Who is on the box.** The probe treats processes in our lane trees (the setsid leader in
`~/jane-lanes/<lane>/pid` and controller jobs in `~/.jane-hegemon/jobs/*.pid`, plus their descendants, process
group and session) as ours; everything else is another tenant, whatever the user. It samples CPU for 2 s
(total busy vCPU and ours), reads per-process GPU memory (`--query-compute-apps`) and SM % (`nvidia-smi pmon`),
ssh ptys (`who`, tmux/screen panes excluded) and DCV viewers (established connections on :8443).

**Capacity** (each probe; `status.json` `boxes[].capacity`):

| field | how |
|---|---|
| `vcpu_free` | vCPU − (other tenant's busy vCPU − 1 noise vCPU) × 1.25 |
| `gpu_mem_free_mb` | Σ GPU memory − other tenant's memory × 1.25 − 1536 MiB per GPU |
| `lane_gpu_mb` | 5000 MiB, or the measured mean of our running lanes when larger |
| `lanes_fit` | min(⌊`vcpu_free` / 4⌋, ⌊`gpu_mem_free_mb` / `lane_gpu_mb`⌋, type cap or guest `max_lanes`): our lanes in total, running ones included |
| `lanes_ours`, `lanes_free`, `over_capacity`, `limit` | our live lanes; `lanes_fit − lanes_ours`; `lanes_ours > lanes_fit`; which bound binds (`vcpu`/`gpu_mem`/`cap`) |

**Throughput.** Each lane writes a progress counter to `~/jane-lanes/<lane>/progress`: JSON
`{"units": <cumulative shifts or episodes>, "unit": "episode", "expected_per_h": <its expected rate>, "ts": <epoch>}`
or a bare number (mtime is the timestamp). Every `status` / `idle-sweep` records a sample per box (state file,
40 min kept). `throughput` = our units/h over the trailing 15 min (lanes present at both ends; a counter that goes
backwards is a restart, counted as 0), `expected_per_h` = Σ the lanes' declared rates, `ratio`, `gpu_util_ours`
(our SM %) and `gpu_share` (ours / everyone's SM %). **Starved** = `ratio` < 0.5 over a full 15 min window
(`null` while the window fills or when no lane declares `expected_per_h`); `starved_since` is recorded.

**Rebalance** (`status.json` `rebalance[]`, advice only, never an eviction): a starved box keeps
⌊lanes × ratio⌋ lanes (what it is actually delivering) and the rest go to non-starved boxes with `lanes_free`
(own first, then guests, most free first); what doesn't fit is `add_lanes` for `fleet plan` / `up` (launching
still needs Felipe's go). The lane runner (not built yet) acts on it with `lanes-stop` + a start elsewhere.

**Guest pool.** `config.GUEST_POOL` (empty by default) plus `$FLEET_DIR/guests.json` (a JSON list), entries
`{"name", "host", "user", "key", "max_lanes", "id", "region"}`. Guest boxes are probed read-only by `status`
(`guests[]` in `status.json`), their fresh non-starved `lanes_free` is used by `plan` before anything is started
or launched (`guest` items, $0), and `lanes-stop --guest NAME` stops our lanes there. The guard refuses every
mutating call and launch name that matches a guest; nothing else ever runs on a guest.

## Files (`/data/jane-hegemon/fleet/`, `FLEET_DIR` overrides)

| file | what |
|---|---|
| `state.json` | the controller's ownership record: `boxes{id: {region, az, type, name, campaign, lifecycle, spot_type, spot_request_id, client_token, launched_at, started_at, run_s, usd_h, usd, lanes, ready, gate, shutoff_at, deadline, deadline_source, idle_since, active, ended_at, tenants, lanes_fit, lanes_free, capacity_ts, progress_samples, starved_since, deferred}}`, `pending{token: …}` (launches in flight; adopted on the next run if the instance exists with that token), `campaigns{name: {created, hours, end, lanes, max_usd}}`, `guests{name: {tenants, lanes_fit, lanes_free, capacity_ts, progress_samples, starved_since}}` (measurements only). flock + atomic rename. |
| `guests.json` | optional guest pool entries (see [Shared tenancy](#shared-tenancy)) |
| `status.json` | written by every `status` (schema below) |
| `mutations.jsonl` | append-only journal of every mutating AWS call: `{ts, op, region, ids, why, rc, err}` |
| `quota-cache.json` | quota values for `status` (15 min TTL; `quota` and `plan` always read live) |
| `known_hosts.d/<instance-id>` | pinned host key per instance |

## `status.json` schema (stable; the console reads it)

```json
{
  "schema": "jane-hegemon.fleet.status/v1",
  "ts": 1794870000,
  "boxes": [{
    "id": "i-…", "name": "jh-smoke-1", "region": "us-east-2", "type": "g7e.4xlarge",
    "lifecycle": "spot", "state": "running", "ip": "3.…", "campaign": "smoke", "lanes": 4,
    "gpu": [{"util": 0, "mem_used": 512, "mem_total": 97887}],
    "deadline": 1794873600, "deadline_source": "tag", "usd_h": 2.3, "ready": true,
    "role": "own", "tenants": ["puranjay"],
    "capacity": {"vcpu": 32, "vcpu_other": 0.4, "vcpu_free": 32.0, "gpu_mem_total_mb": 32607,
                 "gpu_mem_other_mb": 570, "gpu_mem_ours_mb": 0, "gpu_mem_free_mb": 30358, "lane_gpu_mb": 5000,
                 "lanes_fit": 6, "lanes_ours": 0, "lanes_free": 6, "over_capacity": false, "limit": "gpu_mem"},
    "throughput": {"units_per_h": null, "expected_per_h": null, "ratio": null, "window_s": 0, "starved": false,
                   "gpu_util_ours": 0, "gpu_share": null, "starved_since": null},
    "deferred": null
  }],
  "guests": [],
  "rebalance": [],
  "quota": [{"region": "us-east-2", "class": "G", "market": "spot", "quota": 256.0, "used": 128,
             "used_described": 128, "used_cloudwatch": null, "margin": 0, "headroom": 128, "over_limit": false}],
  "usd_h_total": 2.3,
  "orphans": []
}
```

- `ts`, `deadline`: Unix epoch seconds (UTC). `deadline_source`: `tag` / `boot` (what gpubox-autooff on the box
  says; `boot` means the box will stop at boot + 12 h whatever the tag says), `tag-unverified` (box not probed:
  stopped or unreachable), `null`.
- `boxes`: active boxes in the state file (terminated ones drop out). `gpu` is empty unless the box is running
  and answered the probe. `mem_*` in MiB, `util` in %.
- `usd_h`: compute price (current spot price of its AZ, or on-demand list price) + root EBS while running;
  root EBS only while stopped. `usd_h_total` sums them.
- `quota`: one row per region × class (`G`/`P`) × market (`on-demand`/`spot`); `quota` is `null` when unreadable.
- `role`, `tenants`, `capacity`, `throughput`, `deferred` (additive, still `v1`): see
  [Shared tenancy](#shared-tenancy). `capacity`/`throughput` are `null` for a box that wasn't probed.
  `tenants` = other users seen on the box (presence; not an error).
- `guests`: one row per guest-pool box `{name, host, region, role: "guest", reachable, tenants, gpu, capacity,
  throughput}`. `rebalance`: `{from, name, role, lanes, keep, to: [{box, name, role, lanes}], add_lanes, why}`.
- `orphans`: instance ids tagged `exowatt:controller=jane-hegemon` but not in the state file. Never touched; a
  human looks.

## Tests

```bash
python3 -m unittest discover -s fleet/tests -t .     # mocked AWS + ssh; no network. CI runs this (.woodpecker/ci.yaml)
```
