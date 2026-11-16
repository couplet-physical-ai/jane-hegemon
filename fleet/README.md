# fleet/: the GPU fleet controller

`python -m fleet <cmd>` (or `fleet/fleet <cmd>` from anywhere). Python 3 stdlib only; it shells out to
the `aws` CLI and `ssh`. Runbook and design: [docs/infra/gpu-fleet.md](../docs/infra/gpu-fleet.md).

Owned by Hegemon. It packs lanes onto the boxes the quota allows, keeps every box tagged with an owner
and `exowatt:shutoff-at`, stops idle boxes, and never touches a box it did not launch.

## Hard rules (enforced in code, not just written here)

| rule | where it is enforced |
|---|---|
| Every AWS call is `timeout 60 aws … --no-cli-pager` (waits ≤ 600 s), stdin closed, `AWS_PAGER=""`. | `aws.run` is the only caller of the CLI; a test pins the argv |
| Every ssh is `-o BatchMode=yes -o ConnectTimeout=10` with a remote `timeout N` and a local `timeout N+15`; host keys pinned per instance id. `GIT_TERMINAL_PROMPT=0`. Nothing prompts. | `health.ssh_argv` |
| Profile `exowatt-sso`, account **340752802981**. If SSO is expired the command stops with exit 3 and the re-login line; it never tries a device login. | `aws.AuthExpired`, `ops.check_account` before any mutation |
| **Never request a quota increase.** | `aws.run` refuses every op outside a read allow-list and a 7-op mutating list; no Service Quotas write is in either |
| **Never touch an instance unless it carries `exowatt:controller=jane-hegemon` AND is recorded in the state file** with the same region and lane pool. | `guard.may_touch` |
| Hard deny-list checked before **every** mutating call, even when the tags match: `dodo-sim*`, `exowatt:app=gpuboxes`, `exowatt:gpubox-slot`, any ASG member, `eden-eval*`, `exowatt-omniverse*`, `arch-bench*`, `athena-*`, `emu-build-box`, `ercot-analyst*`, `dsv4-serve*`, `nemotron-transcribe*`, `owner` ≠ farce. | `guard.deny_reason`; every mutation gets a `Permit` from `guard.authorize*` after a **fresh** describe, bound to one op, one region and the exact ids |
| Never stop a box with foreign GPU processes or foreign SSH users (or one ssh cannot verify, unless `--unreachable-ok`). | `ops.take_down`, `health.activity` |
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
python -m fleet status [--json] [--no-quota]   # also writes /data/jane-hegemon/fleet/status.json
python -m fleet extend --hours H (--campaign X | --box ID | --all)
python -m fleet down (--campaign X | --box ID | --all) [--terminate] [--unreachable-ok]
python -m fleet idle-sweep [--dry-run]   # cron it: */5 * * * * cd ~/src/jane-hegemon && timeout 900 python3 -m fleet idle-sweep
python -m fleet gate --box ID            # re-run the health gate on one own box
```

Exit codes: `0` ok, `1` AWS error, `2` refused by a safety rule (or partial `up`), `3` SSO expired.

**Lanes per box** = min(vCPU / 4, cap): g7e.4xlarge 4, g7.8xlarge 6 (Jane's cap), g7e.12xlarge 12. Isaac evals
are CPU-bound (≤ 1 server per 4 vCPU). One GPU per lane.

**`up`** reconciles the state file, plans, then for each box: records a pending launch (token) → `run-instances`
with a `ClientToken` (a timed-out call is retried with the same token, so it cannot double-launch) → walks
AZs on capacity errors (`InsufficientInstanceCapacity`, `Unsupported`), drops a region/class on quota errors
(`VcpuLimitExceeded`, `MaxSpotInstanceCountExceeded`), retries `IncorrectSpotRequestState` every 10 s for ≤ 5 min
on restarts → health gate. Default market: persistent spot, stop on interruption. `--spot-type one-time`:
one-time spot, terminate on interruption and on shutdown (throw-away boxes, smoke tests).

**Health gate** (a box is `ready` only when all pass): `wait instance-running` (≤ 600 s); IMDS tags enabled
(fixed if not); ssh up (≤ 600 s); the lab AMI's autostarted Isaac units stopped on our box (`isaac-real-page`,
`puranjay`'s `isaac-lab-stream`/`isaac-sim-live`/`isaac-sim-page`, docker containers set `--restart=no` and
stopped); `gpubox-autooff --dry-run` prints `source=tag`; `nvidia-smi` shows a GPU on driver R580; no GPU process
of any other user left. EBS hydration (`learning/arch/box.sh setup`, ~25 min) is the lane runner's job, not the
gate's.

**`down`**: one-time spot → terminate; persistent spot / on-demand → stop (disk kept), or `--terminate`, which
cancels the persistent spot request first (otherwise AWS relaunches the instance). Then it lists the
controller-tagged pending/running/stopping set, which must be empty after a full teardown.

**`idle-sweep`**: a running own box is idle when GPU util < 10 %, no controller job (a live pid in
`~/.jane-hegemon/jobs/*.pid` on the box — the lane runner writes these), and no SSH pty from anyone. Idle for
≥ 15 min across sweeps (and uptime ≥ 15 min) → stop (persistent/on-demand) or terminate (one-time spot).
Foreign activity → never stopped, reported.

**`extend`** writes a **new** `exowatt:shutoff-at` = now + min(H, 12) h (gpubox-autooff caps each value at 12 h
after it first sees it) and re-verifies over ssh that the agent reads `source=tag` with that deadline.

## Files (`/data/jane-hegemon/fleet/`, `FLEET_DIR` overrides)

| file | what |
|---|---|
| `state.json` | the controller's ownership record: `boxes{id: {region, az, type, name, campaign, lifecycle, spot_type, spot_request_id, client_token, launched_at, started_at, run_s, usd_h, usd, lanes, ready, gate, shutoff_at, deadline, deadline_source, idle_since, active, ended_at}}`, `pending{token: …}` (launches in flight; adopted on the next run if the instance exists with that token), `campaigns{name: {created, hours, end, lanes, max_usd}}`. flock + atomic rename. |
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
    "deadline": 1794873600, "deadline_source": "tag", "usd_h": 2.3, "ready": true
  }],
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
- `orphans`: instance ids tagged `exowatt:controller=jane-hegemon` but not in the state file. Never touched; a
  human looks.

## Tests

```bash
python3 -m unittest discover -s fleet/tests -t .     # mocked AWS + ssh; no network. CI runs this (.woodpecker/ci.yaml)
```
