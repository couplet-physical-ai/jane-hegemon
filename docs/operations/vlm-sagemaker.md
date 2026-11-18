# The look skill's SageMaker pipeline (`vlm/sm/`, D61)

How a look-skill candidate's adapter is trained, evaluated, paid for and stored on SageMaker. The design is
[the look skill](../concepts/vlm-skill.md); this page is the operator's view of `vlm/sm/`. Modelled on agent-core's
`ml/serverless` pipeline, much smaller. Stdlib only at import; boto3 is imported lazily, and every function takes its
AWS clients as arguments (tests run on in-memory fakes and moto).

| | |
|---|---|
| Account / region | 340752802981, us-east-1 |
| Working prefix | `s3://exowatt-jane-hegemon-archive/sagemaker/vlm/` (`assets/bases/`, `code/`, `data/`, `smoke/`, `jobs/`) |
| Adapters | `/data/jane-hegemon/models/<run>/vlm/<config sha16>/<sha256>` + the archive copy `models/<run>/vlm/<config sha16>/<sha256>` |
| Job log | `/data/jane-hegemon/vlm/jobs.jsonl` (one line per job: campaign, run, candidate, name, status, billable s, $, adapter sha, eval summary) |
| Role | `jh-vlm-sagemaker` (`python -m vlm.sm.role show|ensure`) |
| Image | `huggingface-pytorch-training@sha256:79366802…` (2.11.0-transformers5.13.1-cu130-amzn2023), pinned by digest |
| Smoke | `python -m vlm.sm.smoke [--go] [--on-demand] [--attempt N]` |

## Modules

| module | does |
|---|---|
| `config.py` | constants; `PRICES` (on-demand training $/h, Pricing API `USE1-Train:<instance>`, read Nov 18) and `price()` (live when reachable, pinned otherwise, an unknown instance refused); deterministic job names `jh-vlm-<run>-<cand>-<t|e>-<digest10>` (<= 63 chars); tags; content-addressed S3 keys |
| `role.py` | the execution role, idempotent: trust `sagemaker.amazonaws.com` with `aws:SourceAccount`; one inline policy: S3 object read/write on `sagemaker/vlm/*` and `models/*` (+ ListBucket on those prefixes), ECR pull of the AWS DLC images, CloudWatch Logs `/aws/sagemaker/*`, `cloudwatch:PutMetricData`. No delete, no IAM, no other bucket |
| `submit.py` | deterministic tars (sorted, mtime 0, uid 0, no links) uploaded only if absent (sha256 in the object metadata; never overwritten); the code tarball with a generated shim; `job_request` / `serverless_request`; `plan_job`; read-only `preflight`; idempotent `submit`; bounded `wait` (past the deadline: StopTrainingJob, then a bounded wait); `meter` |
| `finalize.py` | downloads `model.tar.gz`, extracts only the contract's files (the whole tar is refused on a link, `..`, an absolute path or the size caps), checks `adapter.sha256` against the bytes |
| `register.py` | stores the adapter tar by sha256 (read-only, `index.jsonl`, `checkpoints.json`), puts the archive copy (head first), appends `jobs.jsonl` |
| `evaluate.py` | eval-only jobs (`mode=eval`, channel `adapter` = the archive copy); `summary(evaluate.json)` -> the one-line numbers |
| `probe_entry.py`, `smoke.py` | the plumbing smoke: lists and hashes channels, checks network isolation, writes a fake adapter |

## A job, step by step

1. **Inputs.** The pinned base tarball (`assets/bases/<sha256>.tar`, made by `vlm/base.py`), the dataset dir as a
   deterministic tar (`data/dataset-<sha256>.tar`), and the code: `code/<sha256>/sourcedir.tar.gz` with the training
   entry, `vlm/key.py`, vendored pure-Python wheels under `wheels/` (never a `requirements.txt`: the job has no
   network) and the generated shim `jh_vlm_entry.py`.
2. **Request.** `CreateTrainingJob` with the image by digest, File mode, channels `code`, `base`, `dataset` (+
   `adapter` for eval), `EnableNetworkIsolation`, managed spot when the key says so (`MaxWaitTimeInSeconds` >=
   `MaxRuntimeInSeconds`, checkpoints under `jobs/<name>/checkpoints/`), `MaxRuntimeInSeconds` from the key's
   `max_minutes`, 50 GB volume, one instance, no warm pool, tags `jh:campaign`, `jh:run`, `jh:candidate`, `jh:mode`,
   `exowatt:project`, `exowatt:owner`, `ManagedBy`. Outputs land at `jobs/<name>/output/model.tar.gz`.
3. **Script mode without network.** As the SageMaker SDK does for isolated jobs, the code tarball comes in as a
   channel and `sagemaker_submit_directory` is its local path (`/opt/ml/input/data/code/sourcedir.tar.gz`). The
   toolkit runs the shim, which puts the code root and `wheels/*.whl` on `sys.path` and runs the entry module with no
   argv. Every hyperparameter is a JSON string: `config` (the normalised `vlm/config.json`), `mode`, `deadline_s`
   (when the entry stops training, leaving the save + eval margin inside the runtime cap), `min_p`, `base_sha256`,
   `dataset_sha256`, and `adapter_sha256` for eval.
4. **Preflight** (read-only; `submit` refuses on any problem): the role exists with exactly our trust and policy;
   every input object exists, is content-addressed and carries the expected sha256; the image digest is in ECR; the job
   name is unused; the instance's (spot or on-demand) training quota is > 0 and not used up by our own active jobs;
   the worst case `MaxRuntimeInSeconds x price` is within the key's `max_usd_per_candidate`. An unknown price is a
   refusal (fail closed). Quota increases are never requested.
5. **Submit** is idempotent by name: an existing job is returned, never doubled. The request is claimed once at
   `jobs/<name>/request.json` (If-None-Match); a different request under a claimed name is refused.
6. **Wait** polls `DescribeTrainingJob`; past our deadline it stops the job and waits a bounded time for it to stop.
7. **Meter.** `usd = BillableTimeInSeconds x` the on-demand price `/ 3600` (managed spot is already in the billable
   seconds). Serverless jobs are token-metered: billable tokens, and usd only from a pinned per-token price (none
   yet), else `None`.
8. **Finalize and register.** Only a `Completed` job; the adapter's files are checked against `adapter.sha256`
   (`<hex>  adapter/<file>` lines, or one hex for `adapter/adapter_model.safetensors`); the stored artifact is a
   deterministic tar of `adapter/`, named by its sha256.

## The serverless path

`serverless_request` / `plan_serverless` build agent-core-style requests for SageMaker serverless model customization
(`ServerlessJobConfig` FineTuning, SFT + LoRA, the public hub's `huggingface-vlm-gemma-4-e2b-instruct` 1.2.0 recipe
`verl-sft-gemma-4-e2b-it-lora`, model package group `jh-vlm-models`, no `ResourceConfig`). It is built, preflighted
and tested, never run live; with no pinned per-token price, preflight refuses it.

## Smoke (Nov 18)

`python -m vlm.sm.smoke --go --on-demand --attempt 1`: job `jh-vlm-smoke-vlm-sm-probe-t-b28240ac2d`, ml.g6.xlarge
on demand, 10-minute cap (worst case $0.19). Completed: 179 billable seconds = **$0.056**. Inside the job: both
channels' bytes matched their sha256, DNS and outbound TCP were blocked (network isolation holds), the shim ran the
entry with no argv, every hyperparameter arrived as a string, torch 2.11.0+cu130 saw an NVIDIA L4. Finalize verified
`adapter.sha256` and stored the (fake) adapter at
`/data/jane-hegemon/models/smoke-vlm-sm/vlm/5cebc06f059f9a9e/c495e76e…` and its archive copy under `models/`.

Capacity is the practical risk: two managed-spot attempts (ml.g6.xlarge, then ml.g5.xlarge) sat in "Insufficient
capacity error from EC2" for 13 and 6 minutes and were stopped before they ran (unbilled); the on-demand job waited
about 10 minutes for capacity before it started. Waiting is not billed, but a lineage's skill phase should budget
for it (`evaluate.wait_budget`: runtime + spot wait + 10 min).
