# The look skill's SageMaker pipeline (`vlm/sm/`, D61)

How a look-skill candidate's adapter is trained, evaluated, paid for and stored on SageMaker. The design is
[the look skill](../concepts/vlm-skill.md); this page is the operator's view of `vlm/sm/`. Modelled on agent-core's
`ml/serverless` pipeline, much smaller. Stdlib only at import; boto3 is imported lazily, and every function takes its
AWS clients as arguments (tests run on in-memory fakes and moto).

| | |
|---|---|
| Account / region | 000000000000, us-east-1 |
| Working prefix | `s3://example-jane-hegemon-archive/sagemaker/vlm/` (`assets/bases/`, `code/`, `data/`, `smoke/`, `jobs/`) |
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

### Image probe, Qwen3.5-4B (Nov 19): images YES

`python -m vlm.sm.serverless_probe go <dataset> <out> --model qwen3-5-4b` (vlm-l4/probe). `--model qwen3-5-4b` =
hub `huggingface-vlm-qwen3-5-4b` 1.15.1 (`InputModalities [Text, Image]`), recipe `verl-sft-qwen-3-dot-5-4b-lora`
(template `..._payload_template_sm_jobs_v2.1.6.yaml`: verl 0.7 multi-turn SFT, `messages_key: messages`,
`max_length` 4096, `global_batch_size` enum 64..1024), price **[cost] / M tokens** (Pricing API usagetype
`USE1-ServerlessTraining:FineTuning-SFT-LORA-huggingface-vlm-qwen3-5-4b`, now pinned, so preflight prices it:
estimated tokens x epochs x price x 2). The gemma entry is unchanged.

- **Row format that works** (JSONL, one object per line; verl's `MultiTurnSFTDataset`, image key `images`):
  `{"messages": [{"role": "user", "content": "<image><image><image>\n" + vlm.key.prompt(q, ctx, cams)},
  {"role": "assistant", "content": "<letter>"}], "images": [{"image": "data:image/jpeg;base64,<the stored JPEG>"}, ...]}`
  (one `<image>` per image, in `cams` order; the dict form, not a bare string). Rows from TRAIN examples of dataset
  `9525ba2cb2b1b4a4`: 64 train + 16 validation, 3 cameras each, uploaded content-addressed under
  `s3://example-jane-hegemon-archive/sagemaker/vlm/serverless-probe/` (`train-2fdd7da8….jsonl`,
  `validation-9cb38f52….jsonl`).
- **At least 64 train rows**: the smallest batch is 64 and verl drops the last partial batch, so 16 rows would be
  zero steps (verl 0.7's `global_step // steps_per_epoch` would then divide by zero, from the source; not run), never
  reading an image.
- **Role**: its own `jh-vlm-serverless` (`python -m vlm.sm.role ensure --serverless`): our S3 prefixes + logs,
  `sagemaker:DescribeHubContent` (on `*`: the service checks it on `SageMakerPublicHub/Model/<m>/null`, the first
  submit was refused without it), `ListHubContents`, `CreateModelPackage`/describe/list in `jh-vlm-models` only. The
  instance-job role `jh-vlm-sagemaker` is unchanged.
- **Job** `jh-vlm-smoke-vlm-probe-qwen3-5-4b-t-73be898ac6` (1 epoch, LoRA r 8 / alpha 16, batch 64, lr 1e-4):
  Completed. Created 00:09:51Z, 1 min waiting for capacity, 6 min image download, verl from 00:18:32Z, the one step
  136.5 s on 8x A100-SXM4-80GB, done 00:23:13Z (**13.4 min wall**). `BillableTokenCount` **22,879** (train tokens,
  images included; the 16 validation rows were not billed: fewer than one batch) = **[cost]**.
- **Evidence that the images were read**: CloudWatch `/aws/sagemaker/TrainingJobs`, the job's stream, step 1:
  `data/train_seq_len_min:302 - max:436 - mean:357.484375 - median:359.0`, `perf/total_num_tokens:22879`. The
  Qwen3.5 tokenizer (local qwen3.5-2b copy, same vocabulary) gives exactly these numbers when each 256x192 frame
  becomes 70 image tokens (the processor's `min_pixels` 65536 upsizes it to 320x224; 32 px per merged token);
  text-only would be 9,503 tokens (mean 148.5). The train loader logged `dataset len: 64`; no image error.
- **Output**: `s3://example-jane-hegemon-archive/sagemaker/vlm/jobs/jh-vlm-smoke-vlm-probe-qwen3-5-4b-t-73be898ac6/output/model/`
  (`checkpoints/hf/` = the LoRA adapter, 32.5 MB `adapter_model.safetensors` + processor/tokenizer files;
  `checkpoints/hf_merged/` = merged weights 10.35 GB; `global_step_1/` = FSDP shards; 30 GB in all, in the versioned
  bucket). The service also registered model package `jh-vlm-models/1` (no endpoint, nothing deployed).
- Notes for real runs: the step logged `train/num_valid_tokens:2560` (loss_mask_ratio 0.112, about 40 tokens per
  row) for a one-letter answer, so the loss covers more than the letter (template tokens of the assistant turn): the
  serverless lane trains plain SFT on the answer turn, not our soft-target letter loss. Image tokens count at 70
  per frame, so a 3-camera row is ~360 tokens: 20 k rows x 3 epochs ~ 21.5 M tokens ~ [cost].

## Smoke (Nov 18)

`python -m vlm.sm.smoke --go --on-demand --attempt 1`: job `jh-vlm-smoke-vlm-sm-probe-t-b28240ac2d`, ml.g6.xlarge
on demand, 10-minute cap (worst case [cost]). Completed: 179 billable seconds = **[cost]**. Inside the job: both
channels' bytes matched their sha256, DNS and outbound TCP were blocked (network isolation holds), the shim ran the
entry with no argv, every hyperparameter arrived as a string, torch 2.11.0+cu130 saw an NVIDIA L4. Finalize verified
`adapter.sha256` and stored the (fake) adapter at
`/data/jane-hegemon/models/smoke-vlm-sm/vlm/5cebc06f059f9a9e/c495e76e…` and its archive copy under `models/`.

Capacity is the practical risk: two managed-spot attempts (ml.g6.xlarge, then ml.g5.xlarge) sat in "Insufficient
capacity error from EC2" for 13 and 6 minutes and were stopped before they ran (unbilled); the on-demand job waited
about 10 minutes for capacity before it started. Waiting is not billed, but a lineage's skill phase should budget
for it (`evaluate.wait_budget`: runtime + spot wait + 10 min).
