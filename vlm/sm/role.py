"""The look skill's SageMaker execution role `jh-vlm-sagemaker` (D61), least privilege, idempotent.

    python -m vlm.sm.role show      # the role, its trust and inline policy (read-only)
    python -m vlm.sm.role ensure    # create or update it (SSO admin); prints what changed

Trust: sagemaker.amazonaws.com, only on behalf of our account (aws:SourceAccount). Inline policy: S3 read/write on the
archive bucket's sagemaker/vlm/* and models/* (+ ListBucket on those prefixes), ECR pull of the AWS DLC images,
CloudWatch Logs for /aws/sagemaker/*, cloudwatch:PutMetricData. Nothing else (no iam:PassRole, no other bucket).
"""
from __future__ import annotations

import json
import sys

from vlm.sm import config as C

POLICY_NAME = "jh-vlm-sagemaker-least-privilege"
DESCRIPTION = "jane-hegemon look skill (D61): SageMaker training jobs; S3 sagemaker/vlm/* + models/* only"
PREFIXES = (C.PREFIX.rstrip("/"), C.MODELS_PREFIX.rstrip("/"))


def trust_policy(account: str = C.ACCOUNT) -> dict:
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "sagemaker.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": account}}}]}


def access_policy(bucket: str = C.BUCKET, account: str = C.ACCOUNT, region: str = C.REGION) -> dict:
    objs = [f"arn:aws:s3:::{bucket}/{p}/*" for p in PREFIXES]
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "ObjectsInOurPrefixes", "Effect": "Allow",
         "Action": ["s3:GetObject", "s3:PutObject", "s3:GetObjectTagging", "s3:PutObjectTagging",
                    "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"],
         "Resource": objs},
        {"Sid": "ListOurPrefixes", "Effect": "Allow", "Action": "s3:ListBucket",
         "Resource": f"arn:aws:s3:::{bucket}",
         "Condition": {"StringLike": {"s3:prefix": [f"{p}/*" for p in PREFIXES] + [f"{p}/" for p in PREFIXES]}}},
        {"Sid": "BucketLocation", "Effect": "Allow", "Action": "s3:GetBucketLocation",
         "Resource": f"arn:aws:s3:::{bucket}"},
        {"Sid": "EcrAuth", "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
        {"Sid": "EcrPullDlc", "Effect": "Allow",
         "Action": ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"],
         "Resource": f"arn:aws:ecr:{region}:{C.DLC_REGISTRY}:repository/*"},
        {"Sid": "Logs", "Effect": "Allow",
         "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"],
         "Resource": [f"arn:aws:logs:{region}:{account}:log-group:/aws/sagemaker/*",
                      f"arn:aws:logs:{region}:{account}:log-group:/aws/sagemaker/*:log-stream:*"]},
        {"Sid": "Metrics", "Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
         "Condition": {"StringLike": {"cloudwatch:namespace": ["/aws/sagemaker/*", "aws/sagemaker/*"]}}},
    ]}


SERVERLESS_POLICY_NAME = "jh-vlm-serverless-least-privilege"
SERVERLESS_DESCRIPTION = ("jane-hegemon look skill (D61): SageMaker serverless customization; S3 sagemaker/vlm/* + "
                          "models/*, public hub read, packages in jh-vlm-models only")


def serverless_policy(bucket: str = C.BUCKET, account: str = C.ACCOUNT, region: str = C.REGION) -> dict:
    """The serverless lane's role (C.SERVERLESS_ROLE_NAME), like agent-core's exo-ml-serverless-role: our S3 prefixes
    and logs (as access_policy, no ECR: the service pulls its own image), read of the public hub's model content, and
    model packages only in our group(s)."""
    base = [s for s in access_policy(bucket, account, region)["Statement"] if s["Sid"] not in ("EcrAuth", "EcrPullDlc")]
    groups = sorted({m["package_group"] for m in C.SERVERLESS_MODELS.values()})
    garns = [f"arn:aws:sagemaker:{region}:{account}:model-package-group/{g}" for g in groups]
    pkgs = [f"arn:aws:sagemaker:{region}:{account}:model-package/{g}/*" for g in groups]
    return {"Version": "2012-10-17", "Statement": base + [
        # "*" as agent-core's role has it: the service checks DescribeHubContent on a resource the public-hub ARN
        # pattern does not match (live, Nov 18: "Access denied to hub content: SageMakerPublicHub/Model/<m>/null").
        {"Sid": "DescribePublicHubModel", "Effect": "Allow", "Action": "sagemaker:DescribeHubContent",
         "Resource": ["*", f"arn:aws:sagemaker:{region}:aws:hub-content/SageMakerPublicHub/*"]},
        {"Sid": "ListPublicHubModels", "Effect": "Allow", "Action": "sagemaker:ListHubContents",
         "Resource": f"arn:aws:sagemaker:{region}:aws:hub/SageMakerPublicHub"},
        {"Sid": "CreateOutputPackages", "Effect": "Allow", "Action": "sagemaker:CreateModelPackage",
         "Resource": garns + pkgs},
        {"Sid": "InspectOutputPackages", "Effect": "Allow",
         "Action": ["sagemaker:DescribeModelPackage", "sagemaker:DescribeModelPackageGroup",
                    "sagemaker:ListModelPackages"],
         "Resource": garns + pkgs},
    ]}


# role name -> (inline policy name, policy builder, description)
ROLES = {C.ROLE_NAME: (POLICY_NAME, access_policy, DESCRIPTION),
         C.SERVERLESS_ROLE_NAME: (SERVERLESS_POLICY_NAME, serverless_policy, SERVERLESS_DESCRIPTION)}


def _spec(name: str):
    return ROLES.get(name, ROLES[C.ROLE_NAME])


def role_tags() -> list[dict]:
    return [{"Key": "exowatt:project", "Value": C.PROJECT}, {"Key": "exowatt:owner", "Value": C.OWNER},
            {"Key": "ManagedBy", "Value": C.MANAGED_BY}, {"Key": "jh:campaign", "Value": C.CAMPAIGN_SMOKE}]


def _doc(v) -> dict:
    """IAM returns policy documents URL-encoded JSON strings (boto3 decodes them to dicts); accept both."""
    if isinstance(v, dict):
        return v
    from urllib.parse import unquote
    return json.loads(unquote(v))


def show(iam, name: str = C.ROLE_NAME) -> dict | None:
    """{"arn", "trust", "policy", "tags"} or None when the role does not exist."""
    try:
        r = iam.get_role(RoleName=name)["Role"]
    except Exception as e:  # noqa: BLE001
        if C.is_not_found(e):
            return None
        raise
    try:
        pol = _doc(iam.get_role_policy(RoleName=name, PolicyName=_spec(name)[0])["PolicyDocument"])
    except Exception as e:  # noqa: BLE001
        if not C.is_not_found(e):
            raise
        pol = None
    attached = iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies", [])
    inline = iam.list_role_policies(RoleName=name).get("PolicyNames", [])
    return {"arn": r["Arn"], "trust": _doc(r["AssumeRolePolicyDocument"]), "policy": pol, "inline": inline,
            "attached": [a.get("PolicyArn") for a in attached], "tags": r.get("Tags", [])}


def problems(state: dict | None, name: str = C.ROLE_NAME) -> list[str]:
    """What is wrong with the role for our jobs ([] = fine): missing, wrong trust, missing or extra policies."""
    if state is None:
        return [f"role {name} does not exist (python -m vlm.sm.role ensure)"]
    out = []
    pname, pol, _ = _spec(name)
    if state["trust"] != trust_policy():
        out.append(f"role {name}: trust policy is not sagemaker.amazonaws.com with aws:SourceAccount {C.ACCOUNT}")
    if state["policy"] != pol():
        out.append(f"role {name}: inline policy {pname} missing or different")
    extra = [p for p in state.get("inline", []) if p != pname] + list(state.get("attached", []))
    if extra:
        out.append(f"role {name}: extra policies {extra} (least privilege: only {pname})")
    return out


def ensure(iam, name: str = C.ROLE_NAME) -> dict:
    """Create the role or bring it to the wanted trust/policy/tags. Idempotent; never touches another role and never
    deletes a policy it did not write (extra policies are reported, not removed)."""
    changed = []
    pname, pol, desc = _spec(name)
    state = show(iam, name)
    trust = json.dumps(trust_policy(), sort_keys=True)
    if state is None:
        iam.create_role(RoleName=name, AssumeRolePolicyDocument=trust, Description=desc,
                        MaxSessionDuration=3600, Tags=role_tags())
        changed.append("created")
    else:
        if state["trust"] != trust_policy():
            iam.update_assume_role_policy(RoleName=name, PolicyDocument=trust)
            changed.append("trust")
        have = {t["Key"]: t["Value"] for t in state.get("tags", [])}
        if any(have.get(t["Key"]) != t["Value"] for t in role_tags()):
            iam.tag_role(RoleName=name, Tags=role_tags())
            changed.append("tags")
    if state is None or state["policy"] != pol():
        iam.put_role_policy(RoleName=name, PolicyName=pname,
                            PolicyDocument=json.dumps(pol(), sort_keys=True))
        changed.append("policy")
    after = show(iam, name)
    return {"role": name, "arn": after["arn"] if after else None, "changed": changed, "problems": problems(after, name)}


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    name = C.ROLE_NAME
    if args[1:] == ["--serverless"]:
        name, args = C.SERVERLESS_ROLE_NAME, args[:1]
    if args not in (["show"], ["ensure"]):
        print("usage: python -m vlm.sm.role show|ensure [--serverless]", file=sys.stderr)
        return 2
    iam = C.clients().iam
    if args == ["show"]:
        st = show(iam, name)
        print(json.dumps({"state": st, "problems": problems(st, name)}, indent=1, default=str))
        return 0 if not problems(st, name) else 1
    out = ensure(iam, name)
    print(json.dumps(out, indent=1))
    return 0 if not out["problems"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
