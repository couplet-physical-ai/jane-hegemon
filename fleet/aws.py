"""The only way this package talks to AWS: `timeout 60 aws … --no-cli-pager`.

Read-only operations pass freely. Mutating operations need a `Permit` that only `fleet.guard`
issues, after the ownership and deny-list checks, for exactly the op, region and resource ids it
checked. Anything else (including every Service Quotas write) is refused here, before a process
is spawned.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Callable

from . import config

READ_OPS = {
    ("ec2", "describe-instances"),
    ("ec2", "describe-spot-instance-requests"),
    ("ec2", "describe-spot-price-history"),
    ("ec2", "describe-images"),
    ("ec2", "describe-instance-type-offerings"),
    ("ec2", "wait"),
    ("service-quotas", "get-service-quota"),
    ("cloudwatch", "get-metric-data"),
    ("sts", "get-caller-identity"),
    ("ssm", "get-parameter"),          # the public Ubuntu AMI parameter for CPU boxes (fleet.cpu)
}
MUTATING_OPS = {
    ("ec2", "run-instances"),
    ("ec2", "start-instances"),
    ("ec2", "stop-instances"),
    ("ec2", "terminate-instances"),
    ("ec2", "create-tags"),
    ("ec2", "modify-instance-metadata-options"),
    ("ec2", "cancel-spot-instance-requests"),
    ("ec2", "copy-image"),           # the account's own lab AMI to a configured region only (guard.authorize_copy_image)
}
ID_FLAGS = ("--instance-ids", "--instance-id", "--resources", "--spot-instance-request-ids", "--source-image-id")

CAPACITY = {"InsufficientInstanceCapacity", "InsufficientHostCapacity", "InsufficientCapacity",
            "Unsupported", "SpotMaxPriceTooLow", "InsufficientFreeAddressesInSubnet"}
QUOTA = {"VcpuLimitExceeded", "MaxSpotInstanceCountExceeded", "InstanceLimitExceeded",
         "Client.VcpuLimitExceeded", "Client.MaxSpotInstanceCountExceeded"}
RETRY = {"IncorrectSpotRequestState", "RequestLimitExceeded", "Throttling", "ThrottlingException",
         "InternalError", "InternalFailure", "ServiceUnavailable", "Unavailable", "timeout"}
AUTH = {"ExpiredToken", "ExpiredTokenException", "UnrecognizedClientException", "AuthFailure",
        "InvalidClientTokenId", "sso-expired"}
SSO_HINTS = ("token has expired", "sso session", "error loading sso token", "unauthorizedssotoken",
             "refresh failed", "sso token")


class GuardError(RuntimeError):
    """A mutating call without a matching permit, or a forbidden operation."""


class AwsError(RuntimeError):
    def __init__(self, code: str, message: str, kind: str, argv: list[str] | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.kind, self.argv = code, message, kind, argv or []


class AuthExpired(AwsError):
    pass


class Permit:
    """Issued by fleet.guard only. Binds one op to one region and an exact set of resource ids."""

    __slots__ = ("op", "region", "ids", "reason")
    _KEY = object()

    def __init__(self, key, op: str, region: str, ids: frozenset, reason: str):
        if key is not Permit._KEY:
            raise GuardError("Permit is issued by fleet.guard only")
        self.op, self.region, self.ids, self.reason = op, region, ids, reason


def classify(code: str, message: str = "") -> str:
    low = (code + " " + message).lower()
    if code in AUTH or any(h in low for h in SSO_HINTS):
        return "auth"
    if code in CAPACITY or "insufficient capacity" in low or "no spot capacity" in low:
        return "capacity"
    if code in QUOTA:
        return "quota"
    if code in RETRY:
        return "retry"
    return "fatal"


def parse_error(stderr: str, rc: int) -> tuple[str, str]:
    if rc == 124:
        return "timeout", "aws call exceeded its timeout"
    m = re.search(r"An error occurred \(([^)]+)\)[^:]*:\s*(.*)", stderr)
    if m:
        return m.group(1), m.group(2).strip()
    low = stderr.lower()
    if any(h in low for h in SSO_HINTS):
        return "sso-expired", stderr.strip()[-300:]
    return f"rc{rc}", stderr.strip()[-300:]


def _default_runner(argv: list[str], timeout: int, stdin: str | None) -> tuple[int, str, str]:
    env = dict(os.environ)
    env.setdefault("AWS_PROFILE", config.DEFAULT_PROFILE)
    env["AWS_PAGER"] = ""
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env,
                           timeout=timeout + 15, stdin=None if stdin is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, "", "python-side timeout"
    return p.returncode, p.stdout, p.stderr


_runner: Callable[[list[str], int, str | None], tuple[int, str, str]] = _default_runner
_sleep = time.sleep


def set_runner(fn) -> None:
    global _runner
    _runner = fn


def reset_runner() -> None:
    set_runner(_default_runner)


def ids_in(args: list[str]) -> set[str]:
    out, take = set(), False
    for a in args:
        if a in ID_FLAGS:
            take = True
            continue
        if take and a.startswith("--"):
            take = False
        if take:
            out.add(a)
    return out


def _check_permit(service: str, op: str, region: str, args: list[str], permit) -> None:
    if (service, op) not in MUTATING_OPS:
        raise GuardError(f"refused: aws {service} {op} is not an allowed operation")
    if not isinstance(permit, Permit):
        raise GuardError(f"refused: aws {service} {op} without a guard permit")
    if permit.op != op or permit.region != region:
        raise GuardError(f"refused: permit is for {permit.op}@{permit.region}, not {op}@{region}")
    if op == "run-instances":
        if permit.ids != frozenset({"new"}):
            raise GuardError("refused: run-instances needs a launch permit")
        return
    ids = ids_in(args)
    if not ids or not ids <= permit.ids:
        raise GuardError(f"refused: {op} on {sorted(ids)} not covered by permit {sorted(permit.ids)}")


def run(service: str, op: str, args: list[str], region: str | None = None, permit: Permit | None = None,
        timeout: int = config.AWS_TIMEOUT, retries: int = 2) -> dict | None:
    """Run one aws CLI call and return parsed JSON (None for empty output). Raises AwsError."""
    if (service, op) not in READ_OPS:
        _check_permit(service, op, region or "", args, permit)
    timeout = min(timeout, config.WAIT_TIMEOUT if op == "wait" else config.AWS_TIMEOUT)
    argv = ["timeout", str(timeout), "aws", service, op, *args, "--no-cli-pager", "--output", "json"]
    if region:
        argv += ["--region", region]
    attempt = 0
    while True:
        rc, out, err = _runner(argv, timeout, None)
        if (service, op) in MUTATING_OPS:
            _journal(service, op, region, args, permit, rc, err, out)
        if rc == 0:
            out = (out or "").strip()
            return json.loads(out) if out else None
        code, msg = parse_error(err or "", rc)
        kind = classify(code, msg)
        if kind == "auth":
            raise AuthExpired(code, msg + " — SSO expired: a human must run "
                              "`aws sso login --sso-session exowatt-sso --use-device-code`", kind, argv)
        # throttling / timeouts: retry here; IncorrectSpotRequestState is retried by the caller
        if kind == "retry" and code != "IncorrectSpotRequestState" and attempt < retries and op != "wait":
            attempt += 1
            _sleep(2 * attempt)
            continue
        raise AwsError(code, msg, kind, argv)


def _journal(service, op, region, args, permit, rc, err, out="") -> None:
    """Append-only record of every mutating call (fleet_dir/mutations.jsonl). Best effort."""
    try:
        os.makedirs(config.fleet_dir(), exist_ok=True)
        ids = sorted(ids_in(args)) or sorted(permit.ids)
        if op == "run-instances" and rc == 0:
            ids = [i.get("InstanceId") for i in json.loads(out or "{}").get("Instances", [])]
        with open(os.path.join(config.fleet_dir(), "mutations.jsonl"), "a") as f:
            f.write(json.dumps({"ts": int(time.time()), "op": f"{service} {op}", "region": region, "ids": ids,
                                "why": permit.reason, "rc": rc,
                                "err": (err or "").strip()[-200:] if rc else ""}) + "\n")
    except OSError:
        pass


def paginate_instances(region: str, filters: list[str], instance_ids: list[str] | None = None) -> list[dict]:
    args = []
    if filters:
        args += ["--filters", *filters]
    if instance_ids:
        args += ["--instance-ids", *instance_ids]
    data = run("ec2", "describe-instances", args, region=region) or {}
    return [i for r in data.get("Reservations", []) for i in r.get("Instances", [])]
