# GPU fleet

The runbook for the AWS GPU boxes that run Jane's Isaac Sim lanes, and the fleet controller Hegemon
owns (`fleet/`, `python -m fleet`; [usage](#the-controller-python-m-fleet), [shared GPUs](#shared-gpus),
[smoke test](#smoke-test-2026-11-16)).
Source: `ingest/aws-infra.md`, a read-only snapshot taken from `devbox-farce` on **2026-11-16 ~21:13 UTC**
(describe/list/get only; nothing was started, stopped, created or quota-requested). Tracking: Feads
`robot-8sr`.

**Fleet state changes hourly.** The quota and box tables below are a snapshot; re-run the read-only
inventory commands before acting on them. The rules, ids, recipes and gotchas are durable.

## The rules that never bend

- **Never request an AWS quota increase.** Quota is a human decision (Felipe/Collin). The controller packs
  lanes onto the headroom that exists.
- **Never start, stop, terminate or re-tag a box we did not launch.** Lifecycle changes only on instances the
  controller launched and tagged (see [Ownership](#ownership-model)).
- **GPUs are shared; never evict anyone.** Other tenants on a box are normal. We run lanes where they fit,
  including as a guest on shared boxes, and stop only our own processes (see [Shared GPUs](#shared-gpus)).
- **No GPU spend without an explicit go from Felipe for that run, and never without `--max-usd`.**
- **Never stop a box someone is working on**: an ssh user, a DCV viewer, another tenant's GPU util ≥ 10 % or
  ≥ 2 vCPU. Stop our lanes instead and leave the box to them.
- Every AWS call: `timeout 60 aws … --no-cli-pager --region <r>`. Every ssh:
  `ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 <alias> 'timeout N …'`.
- No pattern kills (`pkill -f`); kill by recorded PID or process group only.

**Signal hygiene.** Every signal sent from repo code goes through `stage/safekill.py`: `safe_kill(pid, sig)` and
`safe_killpg(pgid, sig)` refuse (log, return False, never raise) a pid ≤ 1 (0 is our own process group, -1 every
process we own, 1 init), a pgid ≤ 1, our own process group and our own pid, and `alive(pid)` answers False for
pid ≤ 1 (`os.kill(-1, 0)` "succeeds"). Code that cannot import it carries the same guard inline: the box-side
scripts (`stage/lanes.py` STOP/PROBE, `fleet/health.py` STOP_LANES/PROBE), `sim/mujoco/batch.py` (its box bundle has
no `stage/`), and the bash in the lane launcher and HYDRATE (`[[ "$p" =~ ^[0-9]+$ ]] && [ "$p" -gt 1 ]` before every
`kill`). Tests run one suite at a time under `setsid -w` in a memory-capped `systemd-run --user --scope`, and every
test package installs `stage/testguard.py`, which makes any `os.kill`/`os.killpg` of pid ≤ 1 or our own group fail
the test that made it. This is hardening only: the lineage that died at 20:21Z on Nov 17 was killed by earlyoom
under memory pressure (several suites ran in parallel on the devbox), not by a stray signal
([the incident](../operations/devbox.md#the-nov-17-2021z-incident)).

## CPU lanes and the devbox: never starve devbox-farce (HARD RULE, Felipe, Nov 16, 2026)

devbox-farce runs every agent session (Hegemon, the overseer, the console, robo-novel and others). An OOM kill or
CPU starvation there takes all of them down.

- **Bulk CPU work runs on dedicated boxes**: MuJoCo lanes, parity batches, sweeps, DR and data generation go on CPU
  spot boxes (c7i / c8g / c7a; on-demand only if spot is unavailable) launched through `python -m fleet` with the
  usual owner tags, `exowatt:shutoff-at` and idle-sweep. CPU (Standard family) quota is separate from the G/P GPU
  quotas; check it with `python -m fleet quota`. Never request a quota increase.
- **On the devbox, only tiny things**: unit tests, small parity probes, builds. Cap them at **4 cores and 8 GB in
  total** (`systemd-run --user --scope -p CPUQuota=400% -p MemoryMax=8G -- <cmd>`, or `nice -n 19` plus
  `ulimit -v`), and keep them short.
- **Check first**: before any local run, read `free -g` and the load (`nproc`, `uptime`); skip the run if available
  memory is under 16 GB or the 1-minute load is above half the cores.
- **Never** run a CPU lane pool, a parallel sweep or a heavy build on the devbox without those caps.

MuJoCo lanes ([Backends](../concepts/backends.md)) are CPU lanes: the controller launches and tracks CPU boxes like GPU
boxes (`--class cpu`), with the same ownership, tags, shutoff and idle-sweep: see [CPU boxes](#cpu-boxes-class-cpu).

## Account, regions, ids

| item | value |
|---|---|
| AWS account | **340752802981** (all GPU boxes) |
| profile on devbox-farce | `AWS_PROFILE=exowatt-sso`, default region us-east-1. SSO re-login: `aws sso login --sso-session exowatt-sso --use-device-code` (a human approves with a passkey) |
| instance profile | `praxis-lab-box` (S3 results + Secrets Manager) |
| results bucket | `s3://exowatt-ml-models-340752802981/robot-bench/` |
| key pair | `isaac-sim-farce` |
| regions | **us-east-1** (primary), us-east-2 and us-west-2 (overflow, AMI copies), ap-northeast-1 (g6e on-demand only) |

| region | VPC | subnets | SGs for our boxes |
|---|---|---|---|
| us-east-1 | `vpc-08ce799dfd0410c48` (default) | 1a `subnet-0a4334a6a026d23dd`, 1b `subnet-0b245a0009c4cc235`, 1c `subnet-0aa2ae8b6c11d936c`, 1d `subnet-0b1825c0011e233b6`, 1e `subnet-0cca609667d9af593`, 1f `subnet-047bc94fdec9f0e54` | `isaac-sim-felipe` `sg-0627531ade50bd325`; `praxis-train` `sg-074731e20eb121fbb` |
| us-east-2 | `vpc-0be327a3734aeba45` | 2a `subnet-031494c20d1b3c3f4`, 2b `subnet-07ad51beee3a9af6c`, 2c `subnet-0320529e3388ef1d6` | `vla-bench-use2` `sg-0bd35be54b832e7a6` |
| us-west-2 | `vpc-062125e03067144d5` | 2a `subnet-0742a3928109535a2`, 2b `subnet-054003fadd3e3c8a4`, 2c `subnet-0e9cfcdb19b04d9a3`, 2d `subnet-084b62dbb55983128` | `vla-data-usw2` `sg-03a40d5ff83b2361f` |
| ap-northeast-1 | `vpc-0fba06991ac2bc56a` | 1a `subnet-0722ab0af6d2efde6` | (foreign SGs only) |

### AMIs

| region | AMI | what |
|---|---|---|
| us-east-1 | **`ami-0059939897ef44b82`** `openyam-render-20261111-1941` | the Isaac lab AMI: Isaac Sim 6.1 `/opt/IsaacSim`, Isaac Lab 3.0 / Sim 6.2 `~/isaaclab3`, driver **R580**, gpubox-autooff agent |
| us-east-2 | `ami-048a9ac8bf2c10d14` | copy of the lab AMI |
| us-west-2 | `ami-096c7ec178e5414ce` | copy of the lab AMI |
| us-east-1 | `ami-0bc3ef36d18721261` | devboxes pool golden image; not for our lanes |
| us-east-1 | `ami-0d641985b0baa6246` | NVIDIA marketplace image; ships R595, Isaac 5.1 crashes on it |

## Quotas (vCPU), snapshot 21:13Z

| region | G on-demand | G spot | P on-demand | P spot |
|---|---|---|---|---|
| us-east-1 | 128 (**160 used**: treat as full) | 256 (232 used, **24 free**) | 0 | 128 |
| us-east-2 | 64 (0 used) | 256 (0 used) | 0 | 0 |
| us-west-2 | **0** | 128 (0 used) | 0 | 0 |
| ap-northeast-1 | 64 (0 used) | **0** | 0 | 0 |

Standard (CPU boxes, class `STD`), snapshot 2026-11-16 23:20Z: on-demand `L-1216C47A` and spot `L-34B43A08` are
256 vCPU each in all four regions; used: us-east-1 on-demand 176 (headroom 48 after the 32 margin), every other
region and market ~0 (us-east-2 on-demand 2), so CPU plans have 224–256 vCPU of spot headroom per region.

Requests already filed by humans (not by the controller): us-east-1 spot G → 384 (`CASE_OPENED` 2026-11-11),
us-west-2 spot G → 256 (`CASE_OPENED` 2026-11-15). Spot quotas count running/pending spot instances;
stopped persistent spot instances do not count until started. Service Quotas can disagree with reality
(us-east-1 on-demand G reads 128 while 160 vCPU run): trust the launch-time API error and the
CloudWatch `AWS/Usage ResourceCount` metric.

```bash
# read-only: quota values
for r in us-east-1 us-east-2 us-west-2 ap-northeast-1; do for q in L-DB2E81BA L-3819A6DF L-417A185B L-7212CCBC; do
  timeout 60 aws service-quotas get-service-quota --no-cli-pager --region $r --service-code ec2 --quota-code $q \
    --query '[Quota.QuotaCode,Quota.QuotaName,Quota.Value]' --output text | sed "s/^/$r\t/"; done; done
# read-only: live G spot usage in us-east-1 (Class: G/OnDemand, G/Spot, P/OnDemand, P/Spot)
timeout 60 aws cloudwatch get-metric-statistics --no-cli-pager --region us-east-1 --namespace AWS/Usage --metric-name ResourceCount \
  --dimensions Name=Service,Value=EC2 Name=Type,Value=Resource Name=Resource,Value=vCPU Name=Class,Value=G/Spot \
  --start-time $(date -u -d -15min +%FT%TZ) --end-time $(date -u +%FT%TZ) --period 300 --statistics Maximum --output text
```

## The fleet, snapshot 21:13Z

11 GPU boxes running (all us-east-1, ≈ $34/h), 32 stopped (18 us-east-1, 8 us-east-2, 4 us-west-2,
2 ap-northeast-1). None belong to jane-hegemon yet.

| group | boxes | jane-hegemon may |
|---|---|---|
| Felipe's running work | `vla-bench-1..5` (VLA bake-off), `superdroid-sim`, `superdroid-sim-2`, `nemotron-transcribe-ec2` (ASG `rgs-gpu`) | nothing |
| Felipe's stopped boxes | `yam-render`, `yam-render-3`, `yam-sim`, `lab-robots`, `lab-render`, `praxis-*`, `vla-cosmos-1`, `vla-fineart-1`, `vla-flexpi-1`, `vla-mr0-1`, `vla-bench-u2-*`, `vla-praxis-u2-*`, `vla-data-5..8` | adopt only with Felipe's explicit approval per box (he adds the controller tag by hand) |
| **not ours: never started, stopped or re-tagged** (guest lanes only if listed in the opt-in guest pool) | `dodo-sim`, `dodo-sim-2`, `dodo-sim-3` (shared devboxes pool; Puranjay's live services), `dodo-sim-4` (rhammond), `arch-bench-hg`, `athena-isaac-v3`, `emu-build-box`, `dsv4-serve` (crijock), `ercot-analyst-vllm`, `eden-eval-1`, `exowatt-omniverse-render` (kboussaid) | no lifecycle action, ever; our lanes as a guest only if Felipe lists the box in the guest pool |

```bash
# read-only inventory: the source of truth
for r in us-east-1 us-east-2 us-west-2 ap-northeast-1; do
 timeout 60 aws ec2 describe-instances --no-cli-pager --region $r \
  --filters "Name=instance-type,Values=g4dn.*,g5.*,g6.*,g6e.*,gr6.*,g7.*,g7e.*,p4d.*,p5.*,p5e.*,p5en.*,p6-b200.*,p6-b300.*" \
            "Name=instance-state-name,Values=pending,running,stopping,stopped" \
  --query 'Reservations[].Instances[].[Tags[?Key==`Name`]|[0].Value,InstanceId,InstanceType,State.Name,Placement.AvailabilityZone,InstanceLifecycle,Tags[?Key==`exowatt:shutoff-at`]|[0].Value,MetadataOptions.InstanceMetadataTags,PublicIpAddress]' \
  --output text | sed "s/^/$r\t/"; done
```

## Cost (USD/h, Linux)

| type | vCPU | GPU | on-demand us-east-1 | spot us-east-1, 24 h range (cheapest AZ now) |
|---|---|---|---|---|
| **g7.8xlarge** | 32 | 1× RTX PRO 4500 32 GB | **4.086** | **0.72–0.82 (1b 0.72)** |
| g7.4xlarge | 16 | 1× RTX PRO 4500 32 GB | 3.042 | 0.42–0.57 (1b 0.42) |
| g7e.4xlarge | 16 | 1× RTX PRO 6000 96 GB | 3.998 | 1.24–1.58 (1d 1.32) |
| g7e.12xlarge | 48 | 2× RTX PRO 6000 | 8.286 | 4.36–5.41 (1b 4.49) |
| g6e.4xlarge | 16 | 1× L40S 48 GB | 3.004 | 1.53–1.77 |

Spot g7.8xlarge in us-east-1 is ~18 % of on-demand: prefer spot. Measured rules of thumb: a scripted
Isaac eval episode ≈ $0.05 on g7e.4xlarge spot; a learned-policy episode ≈ $1. Stopped boxes still bill
EBS (a 1000 GB gp3 root ≈ $80/month).

## Launching a box (mutating: needs Felipe's go)

Every box jane-hegemon launches carries:

| requirement | how |
|---|---|
| `Name` | the ssh alias |
| `owner`, `exowatt:owner` | `farce` / `farce@exowatt.com` (or the real requester); never blank |
| **`exowatt:shutoff-at`** | **Unix epoch seconds** (ISO strings are silently ignored), e.g. `$(( $(date +%s) + 12*3600 ))` |
| **`exowatt:controller=jane-hegemon`** + `exowatt:lane-pool=<campaign>` | the only tags the controller ever acts on |
| `purpose`, `exowatt:purpose`, `thread`, `Project` | e.g. `exowatt:purpose=jane-hegemon` |
| IMDS | `--metadata-options 'HttpTokens=required,HttpEndpoint=enabled,InstanceMetadataTags=enabled'` |
| volume and spot-request tags | `ResourceType=volume,…` and `ResourceType=spot-instances-request,…` |
| instance profile | `--iam-instance-profile Name=praxis-lab-box` |

Lane box shape: spot **g7.8xlarge** from `ami-0059939897ef44b82`, SG `sg-0627531ade50bd325`, key
`isaac-sim-farce`, us-east-1b (walk 1a, 1d, … on capacity errors), persistent spot with stop on
interruption, no data volume. This is Recipe A of the runbook (`learning/vla/cosmos/tools/launch.sh`)
with the eval-box changes. Collin's `learning/arch/hegemon/box.sh launch` does not set IMDS tags or
`exowatt:shutoff-at`: fine for his throw-away boxes, wrong for ours.

No launch template exists; the recommendation is one `jane-hegemon-isaac-lane` template per region, a
human-approved create.

Post-launch checklist:

```bash
timeout 600 aws ec2 wait instance-running --region $R --instance-ids $ID
timeout 60 aws ec2 describe-instances --region $R --instance-ids $ID \
  --query 'Reservations[0].Instances[0].[PublicIpAddress,MetadataOptions.InstanceMetadataTags]'
# only if 'disabled':
timeout 60 aws ec2 modify-instance-metadata-options --region $R --instance-id $ID --instance-metadata-tags enabled
ssh -o BatchMode=yes -o ConnectTimeout=10 $ALIAS 'sudo -n timeout 20 gpubox-autooff --dry-run'   # MUST print source=tag
ssh -o BatchMode=yes -o ConnectTimeout=10 $ALIAS 'nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total --format=csv,noheader'
# then: stop the AMI's autostarted Isaac units (gotcha 7), hydrate EBS (box.sh setup, ~25 min)
```

## Start, stop, terminate (own boxes only)

Ownership gate before any of these: the instance carries the controller's tag (or is named in an explicit
allow-list from Felipe) and is not on the deny-list.

| action | command | notes |
|---|---|---|
| start | `timeout 60 aws ec2 start-instances --region $R --instance-ids $ID` | re-write `exowatt:shutoff-at` **first**; new public IP; persistent spot may return `IncorrectSpotRequestState` for ~20 s–5 min after a stop (retry every 10 s; not a capacity signal) |
| extend | `timeout 60 aws ec2 create-tags --region $R --resources $ID --tags Key=exowatt:shutoff-at,Value=$(( $(date +%s) + 12*3600 ))` | must be a **new** value; re-tag every few hours for > 12 h jobs |
| stop | `timeout 60 aws ec2 stop-instances --region $R --instance-ids $ID` | never a busy box; copy results off first |
| terminate (on-demand / one-time spot) | `timeout 60 aws ec2 terminate-instances --region $R --instance-ids $ID` | volumes are deleted |
| terminate persistent spot | `cancel-spot-instance-requests` **then** `terminate-instances` | otherwise AWS relaunches it |

### gpubox-autooff: the 12 h cap

Baked into the Isaac AMIs (`/usr/local/sbin/gpubox-autooff`, systemd timer every 60 s). Each minute it
reads `exowatt:shutoff-at` from IMDS; deadline = min(tag, first time this value was seen + 12 h). With no
usable tag (IMDS tags disabled, missing, ISO string, older than this boot) the deadline is boot + 12 h. At
the deadline it powers off (EC2 stop, disk kept). **A box never runs more than 12 h past boot or its last
re-tag.** This killed boxes in both hegemon dodo rounds and stopped `vla-bench-u2-5/6` mid-bake-off on
2026-11-16 ~09:30Z.

## Ownership model

The core safety property of the fleet controller:

- It acts **only** on instances that carry `exowatt:controller=jane-hegemon` **and** an
  `exowatt:lane-pool=<campaign>` it created, recorded with the spot request id in a local state file
  (`/data/jane-hegemon/fleet/state.json`); both the tag and the state file must match before any
  mutation.
- Hard deny-list, checked before every mutating call even if tags match: `dodo-sim`, `dodo-sim-2`,
  `dodo-sim-3`, `dodo-sim-4`, anything tagged `exowatt:app=gpuboxes` or `exowatt:gpubox-slot`, anything in
  an autoscaling group (`dsv4-serve`, nemotron), `eden-eval-1`, `exowatt-omniverse-render`,
  `arch-bench*`, `athena-*`, `emu-build-box`, `ercot-analyst-vllm`, and any owner other than the
  controller's.
- Felipe's existing boxes are adopt-only, with his explicit approval per box.
- Guest-pool boxes (opt-in, [Shared GPUs](#shared-gpus)) are never mutated, even if a tag or record matched: the
  guard refuses them before any other check. Only our own lane processes on them are managed.

## The controller: `python -m fleet`

Built 2026-11-16 in `fleet/` (Python 3 stdlib, shells out to the `aws` CLI and `ssh`; 93 unit tests with
mocked AWS and ssh, plus the real on-box scripts run against a temp home, in Roadrunner CI). Full reference, file formats and the `status.json` schema the
console reads: [`fleet/README.md`](https://github.com/Exowatt-Labs/jane-hegemon/blob/main/fleet/README.md).

```bash
cd ~/src/jane-hegemon
python3 -m fleet audit             # every GPU instance in the 4 regions + "controller may touch: yes/no (why)"
python3 -m fleet quota             # quota, used (describe + CloudWatch AWS/Usage), margin, headroom per region/class/market
python3 -m fleet plan --lanes 8 --hours 6 [--campaign X] [--region us-east-2]… [--type g7e.4xlarge]…
python3 -m fleet up --campaign X --lanes 8 --hours 6 --max-usd 40 --approve [--spot-type one-time]
python3 -m fleet status [--json]   # also writes /data/jane-hegemon/fleet/status.json
python3 -m fleet extend --hours 6 --campaign X
python3 -m fleet down --campaign X [--terminate]
python3 -m fleet idle-sweep        # cron every 5 min: stops own boxes idle ≥ 15 min
python3 -m fleet gate --box i-…    # re-run the health gate
python3 -m fleet lanes-stop --box i-… | --guest NAME   # stop OUR lane processes only
```

| property | how it holds |
|---|---|
| touches only its own boxes | a mutation needs a permit from `fleet/guard.py`, issued after a **fresh** describe shows `exowatt:controller=jane-hegemon`, a matching record (region, lane pool) in `/data/jane-hegemon/fleet/state.json`, and no deny-list hit (names, `exowatt:app=gpuboxes`, slot tags, ASG members, owner ≠ farce). The permit binds one op, one region and the exact ids. |
| never asks for quota | `fleet/aws.py` runs only an allow-list of read ops plus 7 EC2 mutations; Service Quotas writes cannot be expressed |
| never hangs | every AWS call `timeout 60 aws … --no-cli-pager` (waits ≤ 600 s); every ssh `BatchMode=yes ConnectTimeout=10` with a remote and a local timeout; SSO expiry stops the command with exit 3 |
| stays inside budget | `up` needs `--approve` and `--max-usd`, refuses a plan over the cap, and skips any capacity fallback that would cross it |
| no double launches | a pending launch is recorded before `run-instances` with a `ClientToken`; a lost reply is adopted on the next run by its `exowatt:launch-token` tag |
| never evicts a tenant | `down`/`idle-sweep` never stop a box another tenant is working on: `down` stops our lanes and records `deferred`; a box ssh cannot verify needs `--unreachable-ok` |
| never mutates a guest box | guest-pool names/ids are on the guard's deny path; only the read-only probe and stop-our-lanes run there |
| leaves a trail | `mutations.jsonl`: every mutating call with ids, reason and result |

Plan order: spare capacity on guest boxes ($0, nothing started) → restart the campaign's own stopped boxes → spot g7.8xlarge → spot g7e.4xlarge, cheapest spot AZ
first, us-east-1 → us-east-2 → us-west-2 (region AMI copies) → on-demand only with `--on-demand-ok`. Lanes per
box = min(vCPU / 4, cap) when empty (g7e.4xlarge 4, g7.8xlarge 6); on a running box, what fits now. Headroom = quota − max(described, CloudWatch) − margin
(32 vCPU in us-east-1, which today leaves **0** for both G classes there, so plans go to us-east-2).

## CPU boxes (`--class cpu`)

MuJoCo lanes ([Backends](../concepts/backends.md)) run on CPU spot boxes launched by the controller, never on
devbox-farce ([the HARD RULE](#cpu-lanes-and-the-devbox-never-starve-devbox-farce-hard-rule-felipe-nov-16-2026)).
Added 2026-11-16 (`fleet/cpu.py`); GPU behaviour is unchanged and a golden test pins GPU plan output byte for byte.

```bash
cd ~/src/jane-hegemon
python3 -m fleet quota                                          # STD rows = Standard on-demand / spot
python3 -m fleet plan --class cpu --lanes 32 --hours 4 [--region us-east-2] [--cpu-per-lane 2]
python3 -m fleet up   --class cpu --campaign mj-1 --lanes 32 --hours 4 --max-usd 5 --approve [--spot-type one-time]
python3 -m fleet status; python3 -m fleet extend --campaign mj-1 --hours 2; python3 -m fleet down --campaign mj-1
```

| item | CPU class |
|---|---|
| types, in ladder order | `c7i.8xlarge` (32 vCPU, 64 GiB, $1.428/h on-demand), `c7a.8xlarge` (32, 64 GiB, $1.642), `c7i.16xlarge` (64, 128 GiB, $2.856), `c7a.16xlarge` (64, 128 GiB, $3.284); x86_64, one AMI family. Prices: AWS Price List API, Linux, 2026-11-16, identical in us-east-1/2 and us-west-2. Spot c7i.8xlarge in us-east-2: $0.29–0.31/h. Graviton c8g needs an arm64 AMI per region and is not on the ladder yet. |
| lanes | one MuJoCo lane per 2 vCPU (`--cpu-per-lane`): 16 per 8xlarge, 32 per 16xlarge. On a running box, what fits now: free vCPU and free RAM (2 GiB per lane, or our lanes' measured mean when larger; 4 GiB kept for the OS; another process tree's use reserved × 1.25), from the probe |
| quota | Standard family: `L-1216C47A` (Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances), `L-34B43A08` (All Standard Spot Instance Requests); usage = max(described running Standard instances, CloudWatch `AWS/Usage` `Standard/OnDemand` / `Standard/Spot`); same per-region margin. `--class cpu` plans only on STD headroom. No increase is ever requested. |
| AMI | plain Ubuntu 24.04 amd64, per region from the public SSM parameter `/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id` (2026-11-16: us-east-1 `ami-08b275ac6cc5dbefb`, us-east-2 `ami-096d6538c463eb1db`, us-west-2 `ami-0346507e743a5ffc6`); the guard refuses any other AMI for a CPU type. Same key pair, SG, subnets and `praxis-lab-box` profile as the region's GPU boxes |
| disk | 200 GB gp3 root at baseline, deleted on terminate (vs 1000 GB on GPU boxes) |
| user-data | cloud-init installs the autooff guard first, then `python3-venv build-essential` (bounded `apt-get -y`); MuJoCo itself comes from the lane bootstrap. Nothing is limited (no ulimits, cgroup caps or rate limits) |
| autooff | `jh-autooff.timer` (every 60 s) reads `exowatt:shutoff-at` from IMDS: deadline = min(tag, first sight of that value + 12 h); without a usable tag (IMDS tags off, missing, ISO string, older than this boot) boot + 12 h; at the deadline `systemctl poweroff`. IMDS instance-metadata tags are enabled at launch, as for GPU boxes ([gotcha 1](#gotchas)). `gpubox-autooff` is a symlink to it, so the gate, `status` and `extend` verify `source=tag` exactly as on GPU boxes |
| gate | ssh, cloud-init finished, python3 + venv present, the timer active, `source=tag`. No GPU or driver check, no DCV or Isaac autostart handling (lab AMI only). Ready in ~46 s from launch in the smoke |
| lifecycle | `status`, `idle-sweep`, `extend`, `down` treat CPU boxes like GPU boxes: same owner/controller/lane-pool tags (plus `exowatt:lane-class=cpu`), state file, guard and deny-list. `status` shows GPU util `-`. A CPU box is idle when none of our lanes or jobs run and no other tenant is active (ssh user, ≥ 2 vCPU of another process tree) |

Smoke, 2026-11-16 23:25Z (log `/data/jane-hegemon/fleet/cpu-smoke-20261116T2325Z.log`):

| step | result |
|---|---|
| `up --class cpu --campaign jh-cpu-smoke --lanes 8 --hours 1 --max-usd 3 --region us-east-2 --spot-type one-time --approve` | plan: one spot c7i.8xlarge, 16 lanes, $0.29/h; 2c returned `InsufficientInstanceCapacity`, launched `i-03e4cc64a83a020a2` in **us-east-2a at $0.3071/h**; ssh 18 s, cloud-init done 44 s, **READY 46 s after launch** (`source=tag`, 63 GB RAM, 16 lanes fit) |
| on the box | `systemctl list-timers jh-autooff.timer`: next run in 54 s, last 5 s ago, enabled; journal: `deadline=1794875129 source=tag action=none`; build-essential and python3-venv installed; no limits (`ulimit` unlimited) |
| `status`, `extend --hours 1` | ready, GPU `-`, deadline from the tag; extend wrote a new epoch and the box read it back (`verified: true`) |
| `down --campaign jh-cpu-smoke` | one-time spot → **terminated** 104 s after launch, root volume deleted, spot request closed; est. $0.01 |
| autooff end to end | a second box (`i-07066d3cff38919cf`, `--hours 0.05`) was ready in 45 s and then **powered off by its own timer** at the tag deadline: terminated, `Client.InstanceInitiatedShutdown`; $0.03 |

Total smoke cost about **$0.04**.

## Shared GPUs

Decision [D18](../decisions/index.md#d18-gpus-are-shared-we-need-cycles-not-exclusivity) (Nov 16, 2026, Felipe):
*"our GPUs are shared — it's OK to share as long as we are still getting cycles in."*

- **Co-tenancy is normal.** Another user's GPU process, an ssh user or the lab AMI's DCV autologin desktop on a
  box doesn't fail the health gate and doesn't block our lanes there. `status` lists them as `tenants`.
- **Capacity, not exclusivity.** Lanes per box = what fits right now: ≤ 1 Isaac server per 4 free vCPU, 5 GB
  GPU per lane (3–7 GB; a larger measured mean wins), the other tenant's measured use reserved × 1.25, 1.5 GB
  headroom per GPU. Measured on every probe; `plan` counts it for running boxes.
- **Throughput.** Each lane keeps a progress counter in `~/jane-lanes/<lane>/progress` (cumulative shifts or
  episodes plus its `expected_per_h`). Every `status` / `idle-sweep` samples it: units/h over 15 min, ratio to
  expected, and our share of the GPU's SM time.
- **Starved** = our lanes below 50 % of their expected rate over 15 min. The controller then advises moving the
  lanes the box isn't delivering to boxes with free capacity, or adding capacity (`status.json` `rebalance`). It
  never evicts the other tenant.
- **Guest boxes.** Shared boxes we don't own (the `dodo-sim` pool, a teammate's box) can run our lanes when they
  have spare capacity, if Felipe lists them in the opt-in guest pool (`config.GUEST_POOL` or
  `/data/jane-hegemon/fleet/guests.json`, empty by default). We ssh in, run our lanes under `~/jane-lanes/`, and
  clean up only our own processes (`lanes-stop --guest`). A guest box is never started, stopped, terminated or
  re-tagged.
- **Stopping our own box while someone else works on it**: `down` doesn't stop it. It stops our lanes, leaves
  the box running for them and records `deferred`. The box still auto-offs at its `exowatt:shutoff-at`.
  `idle-sweep` stops a box only when nobody is working: none of our lanes, no active tenant, GPU util < 10 %.

Not built yet: the lane runner that writes `~/jane-lanes/<lane>/{pid,progress}` and acts on `rebalance`. Until it
exists, `rebalance` is advice in `status.json`.

### The lab AMI's own autostart (Nov 16 finding)

On every box the controller launches fresh from the lab AMI, the "other tenant" in status was the image itself, not a
colleague: user `puranjay`'s autostarted units (`isaac-lab-stream.service` = `kit isaacsim.exp.full.streaming.kit`, ~10
cores and 3.3 GB of GPU at 47-89 % utilisation, plus `isaac-sim-page`/`isaac-sim-live`, system `isaac-real-page`) and the
GDM autologin console session with its DCV agent (573 MB). The only "client" was the kit talking to itself on
127.0.0.1:49100; `dcv list-connections console` showed no client. On our own boxes the gate now stops these units and turns
them off for good (a drop-in `ConditionPathExists=!/etc/jh-autostart-off`; `systemctl mask` refuses unit files that live
in `/etc/systemd/system` or `~/.config/systemd/user`), disables the GDM autologin and ends the autologin console session
when no DCV client is connected. A unit with a real (non-loopback) client is left running. Co-tenancy (D18) still applies
to real people on shared boxes.

Nov 17 additions: the gate also stops and disables the display manager (`gdm`/`gdm3`; its greeter Xorg held a GPU
context; lanes are headless) and sets the default target to `multi-user`, unless a DCV client is connected. `fleet
status` (the `*/5` cron) re-runs the same cleanup on one of our GPU boxes when `puranjay` or `gdm` shows up on its GPU
again (a persistent spot box that AWS restarts skips the gate), but only while none of our lanes or `ubuntu` processes
run there and no Jane night is running on the controller. In tenant lists, the ssh user `ubuntu` is ours and `gdm` is the
image (`config.SYSTEM_GPU_USERS`).

## Smoke test, 2026-11-16

Felipe's go for one box, cap $5. Transcript: `/data/jane-hegemon/fleet/smoke-20261116T2157Z.log` on devbox-farce.

| step | result |
|---|---|
| `plan --lanes 4 --hours 1` | one spot g7.8xlarge in us-east-2 (us-east-1 G headroom 0), 6 lanes, $1.84/h |
| `up --campaign smoke … --region us-east-2 --region us-west-2 --spot-type one-time --max-usd 5` | `i-0d9197cbb785ef3c6` (`jh-smoke-1`), one-time spot **g7.8xlarge, us-east-2c**, first AZ tried; running 16 s after launch, ssh 68 s, gate passed at 90 s (`source=tag`, RTX PRO 4500, driver 580.178.04) |
| `status` / `extend --hours 1` / `idle-sweep --dry-run` | `ready`, GPU 0 %, deadline from the tag; extend wrote a new epoch and the agent read it back; idle 0 min, left running |
| `down --campaign smoke` | **refused**: a `puranjay` GPU process had appeared (finding below). After the gate fix and `gate --box`, `down` terminated it: terminate sent 3 min 47 s after launch |
| `audit` after | 43 GPU instances before and after, **no state changes**; controller-tagged running set empty; spot request closed, root volume deleted; the mutation journal holds 3 calls, all on `i-0d9197cbb785ef3c6` |

Cost: about **$0.15** (3.8 min of spot at $1.84/h plus the 1000 GB root for ~10 min); the controller's
conservative estimate, which then still counted the 6 min terminate wait, said $0.32. Wall time of the whole
smoke: ~11 min. Time to ready with the fixed gate (it now waits for boot to settle): ~3.5 min.

Finding: about 2 minutes after boot the lab AMI autologins `puranjay` into GDM and Amazon DCV attaches a
console session; its `dcvagent` holds ~570 MiB of GPU as a compute process. Under the exclusive model `down`
saw another user's GPU process and refused, and `94854d6` made the gate disable DCV. Since
[D18](#shared-gpus) that desktop is just co-tenancy: the gate leaves DCV alone, the idle desktop costs ~0.7 GB of
capacity, and it doesn't block a stop unless someone is viewing it.

## The controller loop

Every 60 s, every AWS call `timeout 60`, every ssh `BatchMode=yes ConnectTimeout=10`. Built today as
one-shot commands (`status`, `extend`, `idle-sweep` from cron); not yet a daemon. Not built: the automatic
keep-alive re-tag, EBS hydration and the smoke Isaac server in the gate, and spot-interruption rescheduling.

1. **Inventory** controller-tagged instances and their spot requests; reconcile with the state file.
2. **Headroom** per region and class = quota − live usage − a safety margin (32 vCPU in us-east-1). us-east-1
   on-demand G reads over-limit → 0. Never plan beyond headroom; never file quota requests.
3. **Plan** lanes wanted vs lanes that fit now (capacity, measured each tick; starved boxes rebalanced). Isaac
   evals are CPU-bound: **≤ 1 Isaac server per 4 free vCPU**
   (≤ 4 per 16 vCPU), 3–7 GB GPU each, staggered starts; for Jane **≤ 6 lanes per g7.8xlarge**; one GPU
   per lane (Kit multi-GPU rendering changes the scene). Preference: restart own stopped boxes → spot
   g7.8xlarge us-east-1b/1a/1d → spot g7e.4xlarge → us-east-2 / us-west-2 spot → on-demand where quota
   allows. Never Tokyo spot (quota 0).
4. **Launch / start** only with an approved budget, `ClientToken=<campaign>-<slot>` for idempotency,
   `exowatt:shutoff-at = min(now + 12 h, campaign end)`. Error classes: `InsufficientInstanceCapacity` →
   next AZ/type; `MaxSpotInstanceCountExceeded` / `VcpuLimitExceeded` → stop trying that region/class this
   tick; `IncorrectSpotRequestState` → retry 10 s for ≤ 5 min.
5. **Health gate**: ssh reachable; `gpubox-autooff --dry-run` says `source=tag`; `nvidia-smi` shows the
   expected GPU and driver R580; idle AMI autostart units stopped; co-tenants recorded, never a failure;
   EBS hydrated; one smoke Isaac server comes up within 120 s.
6. **Keep-alive**: while lanes have work and the campaign is open, write a new shutoff epoch every ~3 h and
   re-verify.
7. **Idle stop**: no work from anyone (no lane or controller job of ours, no active tenant, GPU util < 10 %) for
   ≥ 15 min → pull results, stop or terminate. Another tenant working → stop our lanes, leave the box, record it.
8. **Spot interruption**: the job runner polls IMDS `spot/instance-action` (2-min notice), checkpoints and
   marks the lane lost; the controller reschedules those cells. Pair results only within one GPU class.
9. **Teardown**: drain → pull → stop/terminate own boxes → verify the controller-tagged running set is
   empty → report cost (Σ type-hours × price).

Interfaces: `fleet plan --lanes N --until <epoch>` (read-only), `fleet up` (requires an `--approve`
token), `fleet status` (JSON), `fleet extend <hours ≤ 12>`, `fleet down [--box id]`, `fleet audit` (every
GPU instance in the account with owner and "controller may touch: yes/no").

## Gotchas

| # | gotcha | fix |
|---|---|---|
| 1 | IMDS instance-metadata tags disabled → autooff ignores `exowatt:shutoff-at`, stops at boot + 12 h | `modify-instance-metadata-options --instance-metadata-tags enabled`, then `--dry-run` must say `source=tag` |
| 2 | the tag is an epoch with a 12 h cap per value; rewriting the same value does not extend | write a new epoch; after a long stop, re-tag before start |
| 3 | quota errors are frequent (`MaxSpotInstanceCountExceeded` ×16 in us-east-1 in 14 days; `VcpuLimitExceeded` today) | plan within headroom; treat the error as truth |
| 4 | capacity (ICE) is the other wall; g7 is easier to get than g7e | walk AZs and types; pair results within one GPU class |
| 5 | spot interruptions happen (20 `BidEvictedEvent`s in us-east-1 since 10-31) | independent lanes, checkpoint to S3, boot hook |
| 6 | NCCL 2.26.2 dies on 2-GPU g7e | `timeout 600 uv pip install -q --no-deps nvidia-nccl-cu12==2.27.7` |
| 7 | the lab AMI autostarts Puranjay's Isaac services (they come back after stop/start) | on **our** boxes only, and only when each unit is provably idle (no client, no GPU use, nobody logged in): disable `isaac-real-page.service` and the `puranjay` user units. Unsure → leave it and count it against capacity. Never on boxes we don't own; docker left alone |
| 8 | stopping a box someone is working on | don't: ssh user, DCV viewer, their GPU util ≥ 10 % or ≥ 2 vCPU → stop our lanes, leave the box, record `deferred` |
| 9 | other people's boxes look like ours | the deny-list, the guest pool and the controller tag, every call |
| 10 | Isaac evals are CPU-bound (7 servers on 16 vCPU → `camera wrist_l produced no image`) | ≤ 4 servers per 16 vCPU, staggered starts, one fresh server per counted episode |
| 11 | cold EBS: the first Isaac start times out | pre-read `~/isaaclab3` and `~/.cache/ov` (~25 min) before counting anything |
| 12 | Isaac Sim 5.1 crashes on R595 drivers | driver pin R580; never `apt upgrade` nvidia packages |
| 13 | public IP changes on every start | resolve from `describe-instances` every time |
| 14 | persistent spot start race | retry `IncorrectSpotRequestState` with backoff |
| 15 | persistent spot terminate relaunches | cancel the spot request first |
| 16 | shared GPU render lock `/tmp/yam-gpu-render.lock` | wiped by stop/reboot |
| 17 | `pkill -f` killed a sibling worker (2026-10-26) | kill by recorded PID/process group only |
| 18 | `ssh host 'setsid nohup … &'` can hang the client | `nohup setsid bash -c '…' >log 2>&1 </dev/null &` with a pidfile, or `ssh -f` |
| 19 | secrets | the Jev key comes from Secrets Manager `exo-ani/jev-gate`, piped over ssh stdin into `/dev/shm` (mode 600) and deleted after sourcing; never argv, disk or git |
| 20 | Service Quotas disagrees with reality | trust the launch-time error and CloudWatch usage |
| 21 | SageMaker is a separate quota pool | not used here |
| 22 | GPU acquisition is the long pole | provision in the first wave; assign a teardown owner |
| 23 | ~2 min after boot the lab AMI autologins `puranjay` into GDM and DCV's `dcvagent` takes ~570 MiB of GPU | co-tenancy, not an error ([Shared GPUs](#shared-gpus)): the gate leaves DCV alone, capacity reserves ~0.7 GB for it, and it blocks a stop only while someone is viewing the desktop |

## Campaign budget (Nov 17)

`python3 -m fleet budget --campaign C --max-usd N --why "..."` records a campaign's spend cap in the fleet state (with a
`budget_log` row). The cap is what `up` plans against and what the console's Fleet view shows; it never starts or stops a
box by itself. jh-l1 went from $250 to $1500 at 03:29Z on Nov 17 (lineage 1's budget is $3000; GPU boxes are about
$13.9/h for 8 boxes). Note that the lineage's own `--max-usd` counts each shift's share of its box, not idle box hours
(during Jane's nights between rehearsals): compare it with the Fleet view's campaign spend, not instead of it.

Nights: the rehearsals run 2 × 84 shifts on the same boxes, so the fleet stays up during a night; between rehearsals it
idles (~$14/h). Stopping and restarting boxes costs ~10 min of 44 lanes, so a mid-night downsize only pays when a
night's idle stretch is long; measure it per night before changing this. us-east-1 on-demand G is free to use again
since robo-novel's proof finished (32/128 vCPU used account-wide at 03:25Z).

