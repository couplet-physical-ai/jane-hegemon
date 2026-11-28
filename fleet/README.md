# fleet/: the GPU (and CPU) fleet controller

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
CPU boxes: [CPU boxes](#cpu-boxes---class-cpu) below.

## Hard rules (enforced in code, not just written here)

| rule | where it is enforced |
|---|---|
| Every AWS call is `timeout 60 aws … --no-cli-pager` (waits ≤ 600 s), stdin closed, `AWS_PAGER=""`. | `aws.run` is the only caller of the CLI; a test pins the argv |
| Every ssh is `-o BatchMode=yes -o ConnectTimeout=10` with a remote `timeout N` and a local `timeout N+15`; host keys pinned per instance id. `GIT_TERMINAL_PROMPT=0`. Nothing prompts. | `health.ssh_argv` |
| Profile `exowatt-sso`, account **340752802981**. If SSO is expired the command stops with exit 3 and the re-login line; it never tries a device login. | `aws.AuthExpired`, `ops.check_account` before any mutation |
| **Never request a quota increase.** | `aws.run` refuses every op outside a read allow-list and an 8-op mutating list (the 8th, `copy-image`, copies only the account's own configured lab AMI to a region in `config.AMI_COPY`, tagged); no Service Quotas write is in either |
| **ap-northeast-1 (Tokyo) is for `jh-era2-*` authoring/kit campaigns only**: never jh-l1 (an exam's lanes), jh-night, jh-mj, jh-parity or any `$JH_*_CAMPAIGNS`; never on the default ladder (`--region ap-northeast-1` names it). | `config.region_refusal` in `ops.build_plan` and `guard.authorize_launch`; `tests/test_tokyo.py` |
| **Never touch an instance unless it carries `exowatt:controller=jane-hegemon` AND is recorded in the state file** with the same region and lane pool. | `guard.may_touch` |
| Hard deny-list checked before **every** mutating call, even when the tags match: `dodo-sim*`, `exowatt:app=gpuboxes`, `exowatt:gpubox-slot`, any ASG member, `eden-eval*`, `exowatt-omniverse*`, `arch-bench*`, `athena-*`, `emu-build-box`, `ercot-analyst*`, `dsv4-serve*`, `nemotron-transcribe*`, `owner` ≠ farce. | `guard.deny_reason`; every mutation gets a `Permit` from `guard.authorize*` after a **fresh** describe, bound to one op, one region and the exact ids |
| Never evict another tenant. A box we own that another tenant is actively using (ssh user, DCV viewer, their GPU util ≥ 10 % or ≥ 2 vCPU) is not stopped: our lanes are stopped, the box is left for them and the deferral is recorded. A box ssh cannot verify is not stopped unless `--unreachable-ok`. | `ops.take_down`, `health.activity` |
| Guest-pool boxes are never started, stopped, terminated or re-tagged; over ssh only the read-only probe and the stop-our-lanes script run there. | `guard.guest_reason` (deny path of every permit and launch), `ops.cmd_lanes_stop` |
| Our processes are stopped only by recorded pid / process group under `~/jane-lanes/<lane>/pid`, after checking they belong to the ssh user. | `health.STOP_LANES` |
| Never `pkill`/`killall`; kill nothing by pattern. | a source test fails the build if either word appears |
| No limits in robot/sim code. | nothing here touches robots or sims |
| `up` needs `--approve`. No dollar cap (D101): `--max-usd` is optional (given, `up` refuses a plan whose estimate exceeds it; nothing in this repo passes one). | `ops.cmd_up` |
| Every box: IMDSv2 + `InstanceMetadataTags=enabled`, `exowatt:shutoff-at` a Unix epoch ≤ now + 12 h, owner tags, volume and spot-request tags, `ClientToken`. | `guard.authorize_launch` refuses a request missing any of them |
| A CPU box launches only from the Ubuntu AMI resolved from the public SSM parameter in this process, with the `jh-autooff` timer in its user-data. | `guard.authorize_launch` |

## Commands

```bash
python -m fleet audit [--json]           # every GPU instance in us-east-1/us-east-2/us-west-2/ap-northeast-1:
                                         # name, id, type, state, lifecycle, owner, launched, "controller may touch: yes/no (why)"
python -m fleet quota [--json]           # per region × G/P/STD × on-demand/spot: quota, used (describe + CloudWatch AWS/Usage),
                                         # safety margin (32 vCPU in us-east-1), headroom; over-limit reads headroom 0
python -m fleet plan --lanes N --hours H [--campaign X] [--region R]… [--type T]… [--on-demand-ok] [--spot-type one-time]
                     [--class gpu|cpu] [--cpu-per-lane N]
                                         # read-only: restart own stopped boxes first, then the spot ladder
                                         # --on-demand-ok [--od-region R]… (D64 on-demand fill): on-demand only in
                                         # those regions, cheapest per lane first, quota-bound (no $/h cap, D101;
                                         # --od-max-usd-h C still exists, nothing passes it)
                                         # g7.8xlarge → g7e.4xlarge over AZs (cheapest spot AZ first), us-east-1 → us-east-2 → us-west-2
                                         # --class cpu: c7i.8xlarge → c7a.8xlarge → c7i.16xlarge → c7a.16xlarge on Standard quota
python -m fleet up --campaign X --lanes N --hours H --approve [--max-usd D] [plan flags] [--no-gate]
python -m fleet status [--json] [--no-quota]   # also writes /data/jane-hegemon/fleet/status.json; the tick for
                                         # capacity/throughput/guests: */5 * * * * … timeout 600 python3 -m fleet status --no-quota
python -m fleet extend --hours H (--campaign X | --box ID | --all)
python -m fleet keep-tags [--dry-run] [--box ID]   # a running booked jh-era2-* box never reaches its shutoff tag:
                                         # tag >= max(latest live booking expiry + 60 min, now + 120 min), else extend
                                         # (extend's guard + on-box check) to max(expiry + 180 min, now + 4 h), <= 12 h;
                                         # never shortens; stopped-but-booked / cap / unreadable store / failed extend =
                                         # alert (tag-keeper.alert, exit 1). Stores: config.BOOKING_STORES or
                                         # $FLEET_BOOKING_STORES. cron */5 (log tag-keeper.log); `era2_box.py book` runs it
                                         # for the booked box
python -m fleet down (--campaign X | --box ID | --all) [--terminate] [--unreachable-ok]
python -m fleet idle-sweep [--dry-run] [--campaign X | --campaign-prefix P]
                                         # cron it: */5 * * * * cd ~/src/jane-hegemon && timeout 900 python3 -m fleet idle-sweep
                                         # jh-era2-* boxes: a */5 cron runs `idle-sweep --campaign-prefix jh-era2-` even
                                         # while a lineage runs (fleet-tick.sh never sweeps jh-l1 then)
python -m fleet copy-ami --src-region us-east-1 --dst-region ap-northeast-1   # the lab AMI copy (config.AMI_COPY)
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

## Never request quota; use all spare (D102)

Felipe, Nov 23 2026: no quota request, ever (Service Quotas, support case, account manager); every spare GPU the
account already has is used for `jh-era2-*` work. The sweep is a command and is read-only by construction (only
`describe-*`/`get-*`/`list-*` verbs; anything else raises before it runs; `scripts/tests/test_quota_sweep.py`):

```bash
AWS_PROFILE=exowatt-sso timeout 900 python3 scripts/quota_sweep.py --md /data/jane-hegemon/era2/spare/quota-sweep.md
```

Every enabled region (17) x G/VT, P, DL, F, X on-demand and spot (codes L-DB2E81BA, L-3819A6DF, L-417A185B,
L-7212CCBC, L-6E869C2A, L-85EED4F7, L-74FC7D96, L-88CF9481, L-7295265B, L-E3A00192), usage = max(described vCPU,
CloudWatch AWS/Usage), ours by campaign / others by count, RTX types offered, lab AMI. Sweep of 2026-11-23 21:28Z:

| region | family / market | quota | used | headroom | what uses it |
|---|---|---|---|---|---|
| us-east-1 | G on-demand | 128 | 96 | 32 = the margin | `jh-era2-final`: one g7.8xlarge, `--final` bookings only, tripwire below |
| us-east-1 | G spot | 256 | 248 | 8 (fragment) | `jh-era2-pool`: one g7e.2xlarge (2 lanes, iteration only) |
| us-east-1 | P spot | 128 | 0 | 96 (32 margin) | unused: the lab AMI (Marketplace product) refuses every P type (`UnsupportedOperation`) and the teacher perceives with cameras; CPU work goes to c7i (`--class cpu`: orb venv 4 s, kit build 16 s, isaac/mjcf hashes = devbox) |
| us-east-2 | G on-demand / spot | 64 / 256 | full | 0 | lineage jh-l1 + jh-era2-* boxes |
| us-west-2 | G spot | 128 | 128 | 0 | jh-l1 |
| ap-northeast-1 | G on-demand | 64 | 64 | 0 | jh-era2-pool (2 x g6e.8xlarge) |
| every other region | G, P | 0 | 0 | 0 | nothing to enable |
| every region | DL 96, F 64 (od + spot) | | 0 | unused | not Isaac-capable (dl1 Gaudi, dl2q Qualcomm AI 100, FPGA); CPU work has Standard quota instead |

**Margin release (`config.MARGIN_RELEASE`, `quota.campaign_headroom`):** the us-east-1 margin (32 vCPU, held for
lineage replacements) is planned as headroom for exactly one campaign and one row: `jh-era2-final`, us-east-1 G
on-demand. Any other `jh-era2-*` campaign may use only the fragment `(quota - used) mod 32` of a margin row (vCPU no
g7.8xlarge replacement could use). jh-l1, jh-night, jh-mj, jh-parity and `$JH_*_CAMPAIGNS` plan exactly as before
(`fleet/tests/test_spare.py`, `test_gpu_golden.py`). The fleet still subtracts the margin for jh-l1 itself: when the
tripwire frees the margin, using it for the lineage is a human/overseer step, as before D102.

**Tripwire (`scripts/era2_margin_watch.py`, user timer `jh-era2-margin.timer`, every 2 min, CPUQuota=20%):**
terminates the `jh-era2-final` box(es) (by id, after re-checking the tags controller=jane-hegemon and
lane-pool=jh-era2-final; a line to `era2/box-share.txt` first) when lineage 8's live lanes (running + ready jh-l1 lanes
in status.json) < `od_floor` + 6, when a quota code (VcpuLimitExceeded, MaxSpotInstanceCountExceeded,
InstanceLimitExceeded) appears in new lines of `fleet/warm.log` / `runs/lineage-8/lineage.log` or in
`driver/LAST.md`. Log: `/data/jane-hegemon/era2/spare/margin-watch.log`.

**The lineage wins (same script and timer; `--dry-run` prints the decision).** Each run reads lineage 8's live lanes,
`capacity.json` (`od_floor` 70, `lanes_target` 80), the warm pool's last attempt (the last `fleet up` block of
`fleet/warm.log`: shortfall, `skip-start ... no G <market> headroom in <region>`, `up: no headroom`, quota codes)
and `era2/bookings.json`. At or above floor + 6 it does nothing (under target with a quota-blocked top-up: one line per
attempt in `era2/box-share.txt`). Below floor + 6 with a blocked top-up it releases ONE Era-2 box per warm attempt (at
most one per 6 min; two per run below the floor) of the market and region that was refused (an on-demand skip-start
in us-east-2 -> an Era-2 on-demand box there; a spot shortfall -> an Era-2 spot box where the lineage runs spot, the
region of its last lost box first): a box with no live booking first, then non-final bookings only, then fewest final
lanes and least time run; only g boxes of >= 32 vCPU, never Tokyo, never `jh-era2-final` unless us-east-1 on-demand
was refused. Release = a box-share line, its bookings moved to `ended` ("released for the lineage"), the tags
re-checked (controller=jane-hegemon, lane-pool `jh-era2-*`), then `fleet down --box ID --terminate` (transient unit),
and the freed vCPU held for 35 min in `fleet/lineage-hold.json`, which only `jh-era2-*` plans subtract
(`quota.lineage_holds`), so another Era-2 `fleet up` cannot take it first. It launches nothing and never touches the
lineage's boxes: the driver's warm pool takes the quota at its next attempt, which is at most one `fleet up` per
30 min (`lineages.py` WARM_EVERY_S, counted from the blocked attempt), so a release helps within <= 30 min; nothing
re-triggers it sooner short of a new capacity plan. The final-box tripwire above still runs, after the useful release
in the same run. A fleet status older than 20 min now does nothing (logged loudly): a stale file is not evidence that
the lineage needs quota. Caveat: in us-east-1 the fleet keeps the 32-vCPU margin away from jh-l1 too, so a release
there only helps once usage falls below quota - 64.

## Tokyo (ap-northeast-1): Era-2 authoring and kit boxes only

Overseer, Nov 23 2026: the account's unused G on-demand quota in Tokyo (64 vCPU; spot quota 0) may hold Era-2
authoring, kit and prototype boxes (campaigns `jh-era2-*`). Scoring lanes (jh-l1), the night box, MuJoCo and parity
stay in their GPU class and US regions (paired comparisons need it); `config.region_refusal` refuses them in `plan`,
`up` and the launch guard. Tokyo offers no g7: the types are g7e.8xlarge (RTX PRO 6000 Blackwell, 96 GB, 32 vCPU:
8 lanes by vCPU; the pool publishes 6) → g7e.4xlarge → g6e.8xlarge (L40S, 48 GB) → g6e.4xlarge. AMI
`ami-06e43f1ca90031608` = `copy-ami` of the us-east-1 lab AMI (same lab stack, R580); key `eden-eval` (the AMI carries
the fleet's ssh key); SG `eden-eval` (22 from the devbox /32); subnets 1a, 1c.

```bash
python3 -m fleet up --campaign jh-era2-pool --lanes 12 --hours 4 --region ap-northeast-1 --type g7e.8xlarge \
  --on-demand-ok --max-usd 200 --approve       # also restarts the campaign's stopped boxes first
python3 -m fleet extend --campaign jh-era2-pool --hours 4
```

## CPU boxes (`--class cpu`)

MuJoCo lanes ([backends](../docs/concepts/backends.md)) run on CPU spot boxes, never on devbox-farce. `--class cpu` on
`plan` and `up` (default `gpu`, unchanged); code: `fleet/cpu.py` plus the `is_cpu_type` branches.

```bash
python -m fleet plan --class cpu --lanes 32 --hours 4 [--region us-east-2] [--cpu-per-lane 2]
python -m fleet up   --class cpu --campaign mj-1 --lanes 32 --hours 4 --approve [--spot-type one-time]
python -m fleet status | extend --campaign mj-1 --hours 2 | down --campaign mj-1    # same as GPU boxes
```

| item | CPU class |
|---|---|
| types (ladder) | `c7i.8xlarge` (32 vCPU, 64 GiB, $1.428/h on-demand) → `c7a.8xlarge` (32, 64 GiB, $1.642) → `c7i.16xlarge` (64, 128 GiB, $2.856) → `c7a.16xlarge` (64, 128 GiB, $3.284). x86_64 only. List prices: AWS Price List API (`aws pricing get-products`, Linux, shared tenancy, 2026-11-16), same in us-east-1/2 and us-west-2. Spot was $0.29–0.31/h for c7i.8xlarge in us-east-2. c8g (Graviton) is not on the ladder: it needs an arm64 AMI per region. |
| lanes | vCPU // `--cpu-per-lane` (default 2): 16 on an 8xlarge, 32 on a 16xlarge. On a running box: what fits now = min(free vCPU // cpu-per-lane, free RAM // 2 GiB per lane (a larger measured mean of our lanes wins), type count); free RAM = total − the rest of the box's use × 1.25 − 4 GiB, from the probe's `/proc/meminfo` |
| quota | Standard: on-demand `L-1216C47A`, spot `L-34B43A08`, usage = max(described running Standard instances, CloudWatch `Standard/OnDemand` / `Standard/Spot`); class `STD` in `quota` and `status.json` `quota[]`; same margin per region as G/P (32 vCPU in us-east-1). `plan --class cpu` uses only STD headroom, `--class gpu` only G/P. Never requests an increase. |
| AMI | plain Ubuntu 24.04 amd64 gp3, resolved per region from the public SSM parameter `/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id` (read-only `ssm get-parameter`, cached per process). Same key pair, SG, subnets and `praxis-lab-box` instance profile as the region's GPU config. |
| root disk | 200 GB gp3 at baseline (3000 IOPS, 125 MB/s), deleted on terminate; $0.022/h |
| user-data | cloud-init: writes `/usr/local/sbin/jh-autooff` + `jh-autooff.{service,timer}`, links `gpubox-autooff` → `jh-autooff`, enables the timer, then `apt-get -y install python3-venv build-essential` (bounded). MuJoCo is the lane bootstrap's job. No ulimits, cgroup caps or any other limit. Tag `exowatt:lane-class=cpu`. |
| autooff | `jh-autooff.timer` runs every 60 s: reads `exowatt:shutoff-at` from IMDS (instance-metadata tags are enabled at launch, as on GPU boxes), deadline = min(tag, first time that value was seen + 12 h), no usable tag → boot + 12 h, then `systemctl poweroff` (stop; terminate for one-time spot). Same contract and `--dry-run` line as the lab AMI's gpubox-autooff, so the gate, `status` and `extend` read it unchanged. |
| gate | ssh → `cloud-init status --wait` → python3 + venv present, `jh-autooff.timer` active, `gpubox-autooff --dry-run` says `source=tag`. No GPU/driver checks, no boot-settle wait, no DCV/Isaac autostart handling (lab AMI only). |
| status / idle-sweep / down / extend | as GPU boxes (same tags, state file and guard). `gpu` is `[]` (`-` in the table); `capacity` carries `mem_*`/`lane_mem_mb`/`cpu_per_lane` instead of `gpu_mem_*`, `limit` is `vcpu`/`mem`/`cap`. Idle = none of our lanes or jobs and no active tenant (ssh user or ≥ 2 vCPU of another process tree); there is no GPU term. |

State records of CPU boxes add `box_class: "cpu"`, `cpu_per_lane`, `cloud_init`, `mem_mb`; the campaign record adds
`box_class` and `cpu_per_lane`. GPU records, GPU plans and their AWS calls are unchanged (`tests/test_gpu_golden.py`
pins a GPU plan's text, JSON and AWS calls byte for byte to the pre-CPU controller).

Smoke, 2026-11-16: `i-03e4cc64a83a020a2`, one-time spot c7i.8xlarge in us-east-2a at $0.3071/h (2c had no spot
capacity), ssh 18 s, cloud-init done 44 s, ready 46 s after launch; `down` terminated it after 104 s ($0.01). A second
box launched with `--hours 0.05` was powered off by its own `jh-autooff.timer` at the tag deadline and terminated
(`Client.InstanceInitiatedShutdown`). Log: `/data/jane-hegemon/fleet/cpu-smoke-20261116T2325Z.log`.

### The shared Era-2 CPU box (`jh-era2-cpu`, D102)

One c7a/c7i.16xlarge (64 x86 cores, spot persistent, us-east-1/2) for workers' NEW sweeps and test suites, off the
devbox. Workers reach it only through `scripts/era2_cpu.py run --worker W --cores N -- <cmd>` (rsync of their worktree
to the same path, a `systemd-run --scope` with CPUQuota/MemoryMax, core accounting under flock in
`/data/jane-hegemon/era2/cpu-runs.json`, a refused-path list for sealed/Vault/exam material; tests
`scripts/tests/test_era2_cpu.py`). Each run writes `~/.jane-hegemon/jobs/era2cpu-*.pid`, so the probe counts it as a
controller job and the idle sweep never stops the box under a run. Idle time is per campaign
(`config.IDLE_MINUTES_BY_CAMPAIGN`): 30 min for `jh-era2-cpu`, `IDLE_MINUTES` (15) for every other campaign
(`tests/test_cpu.py test_era2_cpu_box_idle_30_minutes_and_busy_under_a_scope`). Measured parity with the devbox
(aarch64): kit build scene_sha256, realism check output, plan/reach sweep output and suite results identical
(era2/BOXES.md "The shared CPU box").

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
| `tag-keeper.log` / `tag-keeper.alert` | `keep-tags` (cron */5): one dated line per extension / alerts (kept >= 1 h after the last, then `.alert.old`) |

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
- `quota`: one row per region × class (`G`/`P`/`STD`) × market (`on-demand`/`spot`); `quota` is `null` when unreadable.
- CPU boxes (`--class cpu`): `gpu` is `[]`; `capacity` has `vcpu`, `vcpu_other`, `vcpu_free`, `mem_total_mb`,
  `mem_other_mb`, `mem_ours_mb`, `mem_free_mb`, `lane_mem_mb`, `cpu_per_lane`, `lanes_fit`, `lanes_ours`, `lanes_free`,
  `over_capacity`, `limit` (`vcpu`/`mem`/`cap`).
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
