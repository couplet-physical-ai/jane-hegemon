"""In-memory fakes of the AWS clients vlm/sm uses (S3, SageMaker, IAM, ECR, Service Quotas, Pricing). No boto3."""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path

from vlm.sm import config as C


class FakeError(Exception):
    def __init__(self, code: str, msg: str = ""):
        super().__init__(f"{code}: {msg}")
        self.response = {"Error": {"Code": code, "Message": msg}}


class FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], dict] = {}
        self.calls: list[tuple] = []

    def head_object(self, Bucket, Key):
        o = self.objects.get((Bucket, Key))
        if o is None:
            raise FakeError("404", "Not Found")
        return {"ContentLength": len(o["body"]), "Metadata": dict(o["meta"])}

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None):
        self.calls.append(("upload_file", Bucket, Key))
        self.objects[(Bucket, Key)] = {"body": Path(Filename).read_bytes(),
                                       "meta": dict((ExtraArgs or {}).get("Metadata", {}))}

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, Metadata=None, **kw):
        self.calls.append(("put_object", Bucket, Key))
        if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
            raise FakeError("PreconditionFailed", "At least one of the pre-conditions you specified did not hold")
        self.objects[(Bucket, Key)] = {"body": Body if isinstance(Body, bytes) else Body.read(),
                                       "meta": dict(Metadata or {})}
        return {}

    def get_object(self, Bucket, Key):
        o = self.objects.get((Bucket, Key))
        if o is None:
            raise FakeError("NoSuchKey")
        return {"Body": io.BytesIO(o["body"])}

    def download_file(self, Bucket, Key, Filename):
        o = self.objects.get((Bucket, Key))
        if o is None:
            raise FakeError("404")
        Path(Filename).write_bytes(o["body"])

    def put(self, key, body: bytes, sha=None, bucket=C.BUCKET):
        self.objects[(bucket, key)] = {"body": body, "meta": {"sha256": sha} if sha else {}}


class FakeSageMaker:
    def __init__(self, hub=None):
        self.jobs: dict[str, dict] = {}
        self.scripts: dict[str, list[dict]] = {}   # name -> describe overrides popped one per describe
        self.created: list[dict] = []
        self.stopped: list[str] = []
        self.hub = hub

    def describe_training_job(self, TrainingJobName):
        j = self.jobs.get(TrainingJobName)
        if j is None:
            raise FakeError("ValidationException", "Requested resource not found.")
        s = self.scripts.get(TrainingJobName)
        if s:
            j.update(s.pop(0))
        if j.get("TrainingJobStatus") == "Stopping" and j.get("_stop_after", 0) <= 0:
            j["TrainingJobStatus"] = "Stopped"
        elif j.get("TrainingJobStatus") == "Stopping":
            j["_stop_after"] -= 1
        return copy.deepcopy({k: v for k, v in j.items() if not k.startswith("_")})

    def create_training_job(self, **req):
        n = req["TrainingJobName"]
        if n in self.jobs:
            raise FakeError("ResourceInUse", f"Training job {n} already exists")
        self.created.append(copy.deepcopy(req))
        self.jobs[n] = {**copy.deepcopy(req), "TrainingJobStatus": "InProgress",
                        "TrainingJobArn": f"arn:aws:sagemaker:us-east-1:{C.ACCOUNT}:training-job/{n}"}
        return {"TrainingJobArn": self.jobs[n]["TrainingJobArn"]}

    def stop_training_job(self, TrainingJobName):
        self.stopped.append(TrainingJobName)
        j = self.jobs[TrainingJobName]
        j["TrainingJobStatus"], j["_stop_after"] = "Stopping", 1

    def list_training_jobs(self, StatusEquals=None, NameContains="", MaxResults=100, NextToken=None):
        s = [{"TrainingJobName": n, "TrainingJobStatus": j["TrainingJobStatus"]} for n, j in sorted(self.jobs.items())
             if NameContains in n and (StatusEquals is None or j["TrainingJobStatus"] == StatusEquals)]
        return {"TrainingJobSummaries": s}

    def describe_hub_content(self, HubName, HubContentType, HubContentName):
        if self.hub is None:
            raise FakeError("ResourceNotFound")
        return copy.deepcopy(self.hub)


class FakeIAM:
    def __init__(self):
        self.roles: dict[str, dict] = {}
        self.calls: list[str] = []

    def _role(self, n):
        if n not in self.roles:
            raise FakeError("NoSuchEntity", f"The role with name {n} cannot be found.")
        return self.roles[n]

    def get_role(self, RoleName):
        r = self._role(RoleName)
        return {"Role": {"Arn": f"arn:aws:iam::{C.ACCOUNT}:role/{RoleName}", "RoleName": RoleName,
                         "AssumeRolePolicyDocument": json.loads(r["trust"]), "Tags": list(r["tags"])}}

    def create_role(self, RoleName, AssumeRolePolicyDocument, Tags=(), **kw):
        self.calls.append("create_role")
        if RoleName in self.roles:
            raise FakeError("EntityAlreadyExists")
        self.roles[RoleName] = {"trust": AssumeRolePolicyDocument, "tags": list(Tags), "inline": {}, "attached": []}

    def update_assume_role_policy(self, RoleName, PolicyDocument):
        self.calls.append("update_assume_role_policy")
        self._role(RoleName)["trust"] = PolicyDocument

    def put_role_policy(self, RoleName, PolicyName, PolicyDocument):
        self.calls.append("put_role_policy")
        self._role(RoleName)["inline"][PolicyName] = PolicyDocument

    def get_role_policy(self, RoleName, PolicyName):
        r = self._role(RoleName)
        if PolicyName not in r["inline"]:
            raise FakeError("NoSuchEntity")
        return {"PolicyDocument": json.loads(r["inline"][PolicyName])}

    def list_role_policies(self, RoleName):
        return {"PolicyNames": sorted(self._role(RoleName)["inline"])}

    def list_attached_role_policies(self, RoleName):
        return {"AttachedPolicies": [{"PolicyArn": a} for a in self._role(RoleName)["attached"]]}

    def tag_role(self, RoleName, Tags):
        self.calls.append("tag_role")
        r = self._role(RoleName)
        have = {t["Key"]: t for t in r["tags"]}
        have.update({t["Key"]: t for t in Tags})
        r["tags"] = list(have.values())


class FakeECR:
    def __init__(self, digests=(C.IMAGES[C.IMAGE_TAG],)):
        self.digests = set(digests)

    def describe_images(self, registryId, repositoryName, imageIds):
        d = imageIds[0]["imageDigest"]
        if d not in self.digests:
            raise FakeError("ImageNotFoundException")
        return {"imageDetails": [{"imageDigest": d}]}


class FakeQuotas:
    def __init__(self, values: dict[str, float] | None = None):
        self.values = values if values is not None else {
            "ml.g6.xlarge for spot training job usage": 1.0, "ml.g6.xlarge for training job usage": 1.0,
            "ml.p5.48xlarge for training job usage": 0.0}

    def list_service_quotas(self, ServiceCode, MaxResults=100, NextToken=None):
        items = [{"QuotaName": k, "Value": v} for k, v in sorted(self.values.items())]
        half = len(items) // 2
        if NextToken is None:   # two pages, to exercise pagination
            return {"Quotas": items[:half], "NextToken": "p2"}
        return {"Quotas": items[half:]}


class FakePricing:
    def __init__(self, usd=None, fail=False):
        self.usd, self.fail = usd, fail

    def get_products(self, **kw):
        if self.fail:
            raise FakeError("AccessDenied")
        if self.usd is None:
            return {"PriceList": []}
        return {"PriceList": [json.dumps({"terms": {"OnDemand": {"t": {"priceDimensions": {
            "d": {"unit": "Hrs", "pricePerUnit": {"USD": str(self.usd)}}}}}}})]}


def clients(**over):
    given = {"s3": FakeS3(), "sagemaker": FakeSageMaker(), "iam": FakeIAM(), "ecr": FakeECR(),
             "service_quotas": FakeQuotas(), "pricing": FakePricing()}
    given.update(over)
    return C.Clients(**given)
