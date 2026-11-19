"""Constants and pure builders for the look skill's SageMaker jobs (D61). Stdlib only; boto3 only inside `clients()`.

    from vlm.sm import config as C
    C.price("ml.g6.xlarge")                    # $/h, on-demand training, us-east-1 (Pricing API if given a client)
    C.job_name("lineage-4", "c3", digest, "train")
    C.tags("jh-vlm", "smoke-vlm-sm", "c3")    # [{"Key", "Value"}] for CreateTrainingJob
    C.tar_key("data", sha) / C.code_key(sha) / C.model_key(run, cfg_sha, sha)
"""
from __future__ import annotations

import hashlib
import json
import re

ACCOUNT = "340752802981"
REGION = "us-east-1"
BUCKET = "exowatt-jane-hegemon-archive"
PREFIX = "sagemaker/vlm/"            # our working prefix (assets/bases/, code/, data/, jobs/)
MODELS_PREFIX = "models/"            # the archive's models prefix: models/<run>/vlm/<config sha16>/<sha256>
ROLE_NAME = "jh-vlm-sagemaker"
ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/{ROLE_NAME}"
DLC_REGISTRY = "763104351884"        # AWS Deep Learning Containers (us-east-1)
DLC_REPO = "huggingface-pytorch-training"
# Pinned BY DIGEST (a tag can move). Checked Nov 18, 2026 with ecr describe-images / the image config: both carry the
# SageMaker script-mode toolkit (SAGEMAKER_TRAINING_MODULE=sagemaker_pytorch_container.training:main).
IMAGES = {
    "2.11.0-transformers5.13.1-cu130-amzn2023":
        "sha256:79366802d3eb25f63640c29fb163dce464eb48c33ecf764dc796e0467afeadc0",
    "2.9.0-transformers5.3.0-cu130-ubuntu22.04":
        "sha256:e380d949a9ffd5f316e012304491122ccae740c32ab94d7d0b20e90bbe7f5ae0",
}
IMAGE_TAG = "2.11.0-transformers5.13.1-cu130-amzn2023"
IMAGE = f"{DLC_REGISTRY}.dkr.ecr.{REGION}.amazonaws.com/{DLC_REPO}@{IMAGES[IMAGE_TAG]}"
_IMAGE_RE = re.compile(r"^(\d{12})\.dkr\.ecr\.([a-z0-9-]+)\.amazonaws\.com/([a-z0-9._/-]+)@(sha256:[0-9a-f]{64})$")

# On-demand SageMaker TRAINING price, us-east-1, $/instance-hour. Source: AWS Pricing API (service AmazonSageMaker,
# usagetype USE1-Train:<instance>, OnDemand term), read Nov 18, 2026. Managed spot is billed at this price for fewer
# seconds (BillableTimeInSeconds already carries the spot saving), so usd = BillableTimeInSeconds x price / 3600.
PRICES = {
    "ml.g6.xlarge": 1.127, "ml.g6.2xlarge": 1.222, "ml.g6.4xlarge": 1.654,
    "ml.g5.xlarge": 1.408, "ml.g5.2xlarge": 1.515,
    "ml.g6e.xlarge": 2.61, "ml.g6e.2xlarge": 2.80,
    "ml.g4dn.xlarge": 0.736, "ml.m5.large": 0.115,
}
PRICES_SOURCE = "AWS Pricing API AmazonSageMaker USE1-Train:<instance> OnDemand, read 2026-11-18"
# Serverless model customization is token-metered; no per-token price is published for our recipes yet: unknown
# price = usd None (the caller treats it as fail-closed in budgets).
SERVERLESS_TOKEN_PRICES: dict[str, float] = {}

# The serverless path (built, preflighted, tested; not run live): a SageMaker public-hub VLM, SFT + LoRA.
SERVERLESS = {
    "hub": "SageMakerPublicHub",
    "model": "huggingface-vlm-gemma-4-e2b-instruct",
    "recipe": "verl-sft-gemma-4-e2b-it-lora",
    "technique": "SFT",
    "peft": "LORA",
    "package_group": "jh-vlm-models",
    "max_runtime_s": 86400,
}

# The serverless lane's own execution role (like agent-core's exo-ml-serverless-role): the service resolves the hub
# model and registers the result in the package group, so it needs hub read + CreateModelPackage on jh-vlm-models, which
# the instance-job role jh-vlm-sagemaker does not have (vlm/sm/role.py serverless_policy).
SERVERLESS_ROLE_NAME = "jh-vlm-serverless"
SERVERLESS_ROLE_ARN = f"arn:aws:iam::{ACCOUNT}:role/{SERVERLESS_ROLE_NAME}"

# Serverless models by short name (`--model`). "gemma-4-e2b" is the original entry (SERVERLESS, unchanged). Qwen3.5-4B
# (probe, Nov 18): hub 1.15.1 InputModalities [Text, Image]; SFT LoRA recipe = verl 0.7 multi-turn SFT on 8 GPUs
# (template ..._sm_jobs_v2.1.6.yaml: messages_key messages, image_key images (verl default), <image> placeholders,
# global_batch_size enum 64..1024, drop_last: fewer than 64 train rows = zero steps). Price: Pricing API usagetype
# USE1-ServerlessTraining:FineTuning-SFT-LORA-huggingface-vlm-qwen3-5-4b = $0.50 per 1M tokens (read 2026-11-18).
SERVERLESS_MODELS: dict[str, dict] = {
    "gemma-4-e2b": SERVERLESS,
    "qwen3-5-4b": {
        "hub": "SageMakerPublicHub",
        "model": "huggingface-vlm-qwen3-5-4b",
        "hub_version": "1.15.1",
        "recipe": "verl-sft-qwen-3-dot-5-4b-lora",
        "recipe_template": "s3://jumpstart-cache-prod-us-east-1/recipes/"
                           "verl-sft-qwen-3-dot-5-4b-lora_payload_template_sm_jobs_v2.1.6.yaml",
        "technique": "SFT",
        "peft": "LORA",
        "package_group": "jh-vlm-models",
        "max_runtime_s": 86400,
        "role_arn": SERVERLESS_ROLE_ARN,
        "hp_enums": {"lora_rank": (8, 16, 32, 64, 128), "lora_alpha": (16, 32, 64, 128, 256),
                     "global_batch_size": (64, 128, 256, 512, 1024)},
        "min_train_rows": 64,
    },
}
# $ per token by hub model name (the BaseModelArn carries it: .../Model/<name>/<version>). Source above.
SERVERLESS_TOKEN_PRICES_BY_MODEL: dict[str, float] = {"huggingface-vlm-qwen3-5-4b": 0.50 / 1e6}
SERVERLESS_PRICES_SOURCE = ("AWS Pricing API AmazonSageMaker USE1-ServerlessTraining:FineTuning-SFT-LORA-<model>, "
                            "read 2026-11-18")


def serverless_model(name: str | None) -> dict:
    """The SERVERLESS_MODELS entry (None = the original SERVERLESS); ConfigError for an unknown name."""
    if name is None:
        return SERVERLESS
    if name not in SERVERLESS_MODELS:
        raise ConfigError(f"serverless model {name!r}: want one of {sorted(SERVERLESS_MODELS)}")
    return SERVERLESS_MODELS[name]


def serverless_token_price(base_model_arn: str) -> float | None:
    """$ per billable token for a serverless BaseModelArn: SERVERLESS_TOKEN_PRICES by ARN, else by the hub model name
    in the ARN; None = unknown (fail closed)."""
    arn = base_model_arn or ""
    if arn in SERVERLESS_TOKEN_PRICES:
        return SERVERLESS_TOKEN_PRICES[arn]
    m = re.search(r"/Model/([^/]+)(?:/|$)", arn)
    return SERVERLESS_TOKEN_PRICES_BY_MODEL.get(m.group(1)) if m else None


CAMPAIGN_SMOKE = "jh-vlm"
PROJECT = "jane-hegemon"
OWNER = "farce"
MANAGED_BY = "jane-hegemon-vlm"
VOLUME_GB = 50
NAME_PREFIX = "jh-vlm-"


class ConfigError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ price
def _pricing_lookup(pricing_client, instance: str) -> float | None:
    """The live on-demand training price from the Pricing API, or None (unreachable, no product, unparseable)."""
    try:
        r = pricing_client.get_products(
            ServiceCode="AmazonSageMaker", MaxResults=10,
            Filters=[{"Type": "TERM_MATCH", "Field": "usagetype", "Value": f"USE1-Train:{instance}"}])
        for item in r.get("PriceList", []):
            p = json.loads(item) if isinstance(item, str) else item
            for term in p.get("terms", {}).get("OnDemand", {}).values():
                for dim in term.get("priceDimensions", {}).values():
                    usd = float(dim["pricePerUnit"]["USD"])
                    if usd > 0:
                        return usd
    except Exception:  # noqa: BLE001 - the pinned price is the fallback
        return None
    return None


def price_info(instance: str, pricing_client=None) -> dict:
    """{"usd_h", "source", "pinned"} for a known instance; ValueError for an unknown one (fail closed: no price, no
    job). The Pricing API wins when reachable; the pinned value otherwise."""
    if instance not in PRICES:
        raise ConfigError(f"no pinned training price for {instance!r} (known: {sorted(PRICES)}); refusing")
    live = _pricing_lookup(pricing_client, instance) if pricing_client is not None else None
    if live:
        return {"usd_h": live, "source": "pricing-api", "pinned": PRICES[instance]}
    return {"usd_h": PRICES[instance], "source": PRICES_SOURCE, "pinned": PRICES[instance]}


def price(instance: str, pricing_client=None) -> float:
    return price_info(instance, pricing_client)["usd_h"]


# ------------------------------------------------------------------------------------------------ names, tags, keys
def _slug(s: str, n: int) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")
    return (s[:n].strip("-") or "x")


def job_name(run: str, candidate: str, digest: str, mode: str = "train") -> str:
    """`jh-vlm-<run>-<candidate>-<t|e>-<digest[:10]>`, <= 63 chars, [a-z0-9-]. Deterministic: the same run, candidate,
    mode and digest (the caller's hash of config, base, dataset and attempt) give the same name, so a resumed caller
    finds its own job instead of starting a second one."""
    if mode not in ("train", "eval"):
        raise ConfigError(f"mode {mode!r}: want train or eval")
    d = re.sub(r"[^0-9a-f]", "", str(digest).lower())
    if len(d) < 10:
        raise ConfigError("job digest: want >= 10 hex chars")
    name = f"{NAME_PREFIX}{_slug(run, 22)}-{_slug(candidate, 16)}-{mode[0]}-{d[:10]}"
    assert len(name) <= 63 and re.match(r"^[a-zA-Z0-9](-*[a-zA-Z0-9]){0,62}$", name), name
    return name


def job_digest(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()


_TAG_BAD = re.compile(r"[^\w .:/=+\-@]", re.UNICODE)


def _tag_value(v) -> str:
    return _TAG_BAD.sub("_", str(v))[:256]


def tags(campaign: str, run: str, candidate: str, extra: dict | None = None) -> list[dict]:
    t = {"jh:campaign": campaign, "jh:run": run, "jh:candidate": candidate, "exowatt:project": PROJECT,
         "exowatt:owner": OWNER, "ManagedBy": MANAGED_BY, **(extra or {})}
    return [{"Key": k, "Value": _tag_value(v)} for k, v in t.items()]


def _sha(s: str) -> str:
    if not (isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)):
        raise ConfigError(f"want a sha256 (64 hex), got {s!r}")
    return s


TAR_KINDS = {"base": ("assets/bases/", ""), "data": ("data/", "dataset-"), "adapter": ("adapters/", "adapter-"),
             "smoke": ("smoke/", "")}


def tar_key(kind: str, sha: str) -> str:
    """Content-addressed key of a channel tarball: assets/bases/<sha>.tar, data/dataset-<sha>.tar,
    adapters/adapter-<sha>.tar, smoke/<sha>.tar (plumbing probes) (under sagemaker/vlm/)."""
    if kind not in TAR_KINDS:
        raise ConfigError(f"tar kind {kind!r}: want one of {sorted(TAR_KINDS)}")
    d, pre = TAR_KINDS[kind]
    return f"{PREFIX}{d}{pre}{_sha(sha)}.tar"


def code_key(sha: str) -> str:
    """The script-mode code tarball: code/<sha>/sourcedir.tar.gz (the channel `code` points at the directory)."""
    return f"{PREFIX}code/{_sha(sha)}/sourcedir.tar.gz"


def job_prefix(name: str) -> str:
    return f"{PREFIX}jobs/{name}/"


def model_key(run: str, cfg_sha: str, sha: str) -> str:
    """The archive copy of a stored adapter: models/<run>/vlm/<config sha16>/<sha256> (vla/job.py's store layout)."""
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$", run or ""):
        raise ConfigError(f"run {run!r}: want a run dir name")
    return f"{MODELS_PREFIX}{run}/vlm/{_sha(cfg_sha)[:16]}/{_sha(sha)}"


def s3_uri(key: str, bucket: str = BUCKET) -> str:
    return f"s3://{bucket}/{key}"


def s3_parts(uri: str) -> tuple[str, str]:
    m = re.match(r"^s3://([^/]+)/(.*)$", uri or "")
    if not m:
        raise ConfigError(f"not an s3 uri: {uri!r}")
    return m.group(1), m.group(2)


def image_parts(image: str) -> tuple[str, str, str, str]:
    """(registry, region, repository, digest) of an image pinned by digest; ConfigError for a tag."""
    m = _IMAGE_RE.match(image or "")
    if not m:
        raise ConfigError(f"image {image!r}: want <registry>.dkr.ecr.<region>.amazonaws.com/<repo>@sha256:<64 hex>")
    return m.group(1), m.group(2), m.group(3), m.group(4)


# ------------------------------------------------------------------------------------------------ AWS clients
class Clients:
    """The AWS clients a step needs; attributes are created lazily (boto3 imported on first use). Tests pass fakes."""

    NAMES = ("s3", "sagemaker", "iam", "ecr", "service_quotas", "pricing", "sts")

    def __init__(self, region: str = REGION, profile: str | None = None, **given):
        self._region, self._profile, self._given = region, profile, dict(given)
        self._session = None

    def __getattr__(self, name):
        if name.startswith("_") or name not in self.NAMES:
            raise AttributeError(name)
        if name not in self._given:
            if self._session is None:
                import boto3  # lazy: the repo's CI image has no boto3
                self._session = boto3.Session(profile_name=self._profile, region_name=self._region)
            svc = name.replace("_", "-")
            self._given[name] = self._session.client(svc, region_name=REGION if svc != "pricing" else "us-east-1")
        return self._given[name]


def clients(profile: str | None = None, **given) -> Clients:
    import os
    return Clients(REGION, profile or os.environ.get("AWS_PROFILE") or None, **given)


def error_code(exc: Exception) -> str:
    r = getattr(exc, "response", None)
    if isinstance(r, dict):
        return str(r.get("Error", {}).get("Code", ""))
    return type(exc).__name__


def is_not_found(exc: Exception) -> bool:
    code = error_code(exc)
    if code in ("404", "NoSuchKey", "NotFound", "NoSuchEntity", "ResourceNotFound", "ImageNotFoundException",
                "RepositoryNotFoundException", "NoSuchQuota"):
        return True
    # SageMaker answers DescribeTrainingJob on an unknown name with ValidationException "Requested resource not found"
    return code == "ValidationException" and "not found" in str(exc).lower()
