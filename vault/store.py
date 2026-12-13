"""The only way the Vault talks to AWS and openssl, through one injectable runner.

`JH_VAULT_STORE=local:<dir>` (the single-machine demo, scripts/demo.py) swaps Secrets Manager + S3 for `LocalStore`:
secrets and ciphertext objects as mode-600 files under <dir> (mode 700), with create-only / if-match writes emulated;
the openssl calls stay exactly as below. `default_store()` picks one; without the variable it is `Store()`, as before.

Every aws call is `timeout 60 aws … --no-cli-pager --region us-east-1 --profile example-sso`; every
openssl call is `timeout 60 openssl enc -aes-256-cbc -pbkdf2 -iter 200000`. A key never appears on a
command line or on disk: it is handed to openssl through an inherited pipe (`-pass fd:N`) and to
Secrets Manager the same way
(`--secret-string file:///dev/fd/N`). Plaintext travels on stdin/stdout
only. The one temp file is ciphertext (S3 put/get bodies), mode 600 under /dev/shm, deleted at once.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import random
import subprocess
import tempfile
from typing import Callable, NamedTuple

REGION = "us-east-1"
PROFILE = "example-sso"
BUCKET = "example-ml-models"
PREFIX = "jane-hegemon/vault"
SECRET_PREFIX = "jane-hegemon/vault"
LEDGER_SECRET = f"{SECRET_PREFIX}/ledger"
LEDGER_KEY = f"{PREFIX}/ledger/used-seeds.enc"
FD = "{FD}"          # placeholder in argv, replaced by the fd number of the secret pipe
OPENSSL_ENC = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-md", "sha256"]
SHM = "/dev/shm" if os.path.isdir("/dev/shm") else None
SSO_HINTS = ("token has expired", "sso session", "error loading sso token", "unauthorizedssotoken",
             "refresh failed", "sso token", "expiredtoken", "the sso session associated")


class Proc(NamedTuple):
    rc: int
    out: bytes
    err: bytes


# runner(argv, stdin=None, secret=None) -> Proc. `secret` (bytes) is fed through a pipe whose fd
# number replaces FD in argv. Tests inject a fake.
Runner = Callable[..., Proc]


class VaultError(RuntimeError):
    """Base for everything the CLI reports as a failure."""
    exit_code = 1


class Refused(VaultError):
    exit_code = 2


class AwsError(VaultError):
    exit_code = 3

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


class SsoExpired(AwsError):
    pass


class IntegrityError(VaultError):
    exit_code = 4


def real_runner(argv: list[str], stdin: bytes | None = None, secret: bytes | None = None) -> Proc:
    if argv[:2] != ["timeout", "60"]:
        raise VaultError("vault runner: every command must start with `timeout 60`")
    pass_fds: tuple[int, ...] = ()
    r = None
    if secret is not None:
        if len(secret) > 4096:
            raise VaultError("vault runner: secret too large for a pipe write")
        r, w = os.pipe()
        try:
            os.write(w, secret)
        finally:
            os.close(w)
        argv = [a.replace(FD, str(r)) for a in argv]
        pass_fds = (r,)
    env = dict(os.environ, AWS_PAGER="", AWS_CLI_AUTO_PROMPT="off")
    try:
        p = subprocess.run(argv, input=stdin if stdin is not None else b"", capture_output=True,
                           pass_fds=pass_fds, timeout=90, env=env)
        return Proc(p.returncode, p.stdout, p.stderr)
    except subprocess.TimeoutExpired:
        return Proc(124, b"", b"timeout")
    finally:
        if r is not None:
            os.close(r)


def _error(argv: list[str], p: Proc) -> AwsError:
    err = p.err.decode("utf-8", "replace").strip()
    low = err.lower()
    if any(h in low for h in SSO_HINTS):
        return SsoExpired("sso-expired", "AWS SSO session for profile example-sso has expired; "
                          "a human must run `aws sso login --profile example-sso` (the vault never starts one)")
    if p.rc == 124:
        return AwsError("timeout", " ".join(argv[2:5]))
    for code in ("ResourceNotFoundException", "ResourceExistsException", "PreconditionFailed",
                 "InvalidRequestException", "AccessDenied", "NoSuchKey"):
        if code in err:
            return AwsError(code, err[-300:])
    if "(404)" in err or "Not Found" in err:
        return AwsError("NotFound", err[-300:])
    if "(412)" in err:
        return AwsError("PreconditionFailed", err[-300:])
    return AwsError(f"rc{p.rc}", err[-300:])


class Store:
    """Secrets Manager + S3 + openssl through `runner`."""

    def __init__(self, runner: Runner | None = None):
        self.runner = runner or real_runner

    # -- plumbing
    def aws(self, *args: str, secret: bytes | None = None) -> bytes:
        argv = ["timeout", "60", "aws", *args, "--no-cli-pager", "--region", REGION, "--profile", PROFILE]
        p = self.runner(argv, secret=secret) if secret is not None else self.runner(argv)
        if p.rc != 0:
            raise _error(argv, p)
        return p.out

    def _openssl(self, key_hex: str, data: bytes, decrypt: bool) -> bytes:
        argv = ["timeout", "60", *OPENSSL_ENC, *(["-d"] if decrypt else ["-salt"]), "-pass", f"fd:{FD}"]
        p = self.runner(argv, stdin=data, secret=key_hex.encode())
        if p.rc != 0:
            raise IntegrityError(f"openssl {'decrypt' if decrypt else 'encrypt'} failed (rc {p.rc})")
        return p.out

    def encrypt(self, key_hex: str, plaintext: bytes) -> bytes:
        return self._openssl(key_hex, plaintext, decrypt=False)

    def decrypt(self, key_hex: str, ciphertext: bytes) -> bytes:
        return self._openssl(key_hex, ciphertext, decrypt=True)

    # -- Secrets Manager
    def secret_exists(self, secret_id: str) -> bool:
        try:
            self.aws("secretsmanager", "describe-secret", "--secret-id", secret_id, "--output", "json")
            return True
        except AwsError as e:
            if e.code == "ResourceNotFoundException":
                return False
            raise

    def create_secret(self, secret_id: str, value: str, description: str) -> None:
        """The value goes through an inherited pipe (`file:///dev/fd/N`), never argv or disk."""
        tags = json.dumps([{"Key": "exowatt:owner", "Value": "jane-hegemon"},
                           {"Key": "exowatt:component", "Value": "vault"}])
        self.aws("secretsmanager", "create-secret", "--name", secret_id, "--description", description,
                 "--secret-string", f"file:///dev/fd/{FD}", "--tags", tags, "--output", "json", "--query", "Name",
                 secret=value.encode())

    def get_secret(self, secret_id: str) -> str:
        out = self.aws("secretsmanager", "get-secret-value", "--secret-id", secret_id,
                       "--query", "SecretString", "--output", "text")
        return out.decode().strip()

    # -- S3
    @staticmethod
    def uri(key: str) -> str:
        return f"s3://{BUCKET}/{key}"

    def head(self, key: str) -> dict | None:
        try:
            out = self.aws("s3api", "head-object", "--bucket", BUCKET, "--key", key, "--output", "json")
        except AwsError as e:
            if e.code in ("NotFound", "NoSuchKey"):
                return None
            raise
        return json.loads(out or b"{}")

    def get(self, key: str) -> tuple[bytes, str]:
        """(ciphertext, ETag). The body lands in a mode-600 /dev/shm file read and deleted at once."""
        fd, path = tempfile.mkstemp(prefix="vault-", suffix=".enc", dir=SHM)
        os.close(fd)
        try:
            out = self.aws("s3api", "get-object", "--bucket", BUCKET, "--key", key, path, "--output", "json")
            with open(path, "rb") as f:
                body = f.read()
        finally:
            _unlink(path)
        return body, json.loads(out or b"{}").get("ETag", "")

    def put(self, key: str, body: bytes, *, if_match: str | None = None) -> dict:
        """Write ciphertext with SSE-KMS; create-only unless `if_match` (an ETag) is given."""
        fd, path = tempfile.mkstemp(prefix="vault-", suffix=".enc", dir=SHM)
        try:
            os.write(fd, body)
        finally:
            os.close(fd)
        cond = ["--if-match", if_match] if if_match else ["--if-none-match", "*"]
        try:
            out = self.aws("s3api", "put-object", "--bucket", BUCKET, "--key", key, "--body", path,
                           "--server-side-encryption", "aws:kms", *cond, "--output", "json")
        finally:
            _unlink(path)
        return json.loads(out or b"{}")


LOCAL_SSE = "local:openssl-file-0600"   # LocalStore's at-rest marker (head ServerSideEncryption): openssl, mode 600


def encrypted_at_rest(head: dict | None) -> bool:
    """A stored blob's at-rest protection, as head() reports it: SSE-KMS in S3, or LocalStore's mode-600 openssl file."""
    return (head or {}).get("ServerSideEncryption") in ("aws:kms", LOCAL_SSE)


class LocalStore(Store):
    """Secrets Manager + S3 as files under one directory (JH_VAULT_STORE=local:<dir>). The openssl path is Store's own.

    - secrets: <dir>/secrets/<id>, mode 600, created once (ResourceExistsException), read whole;
    - objects: <dir>/objects/<key>, mode 600; ETag = quoted sha256[:32] of the body; put is create-only
      (PreconditionFailed when the key exists) unless `if_match` names the current ETag (PreconditionFailed otherwise);
      every write is atomic (a private temp file + link / rename) and serialized by a lock file.
    Nothing here makes the blob secret from someone who can read <dir>: the key file sits next to the ciphertext. It
    keeps the Vault's protocol (draw once, register the rule, release once inside final) on a machine without AWS."""

    def __init__(self, root: str | os.PathLike, runner: Runner | None = None):
        super().__init__(runner)
        self.root = os.path.abspath(os.fspath(root))
        for d in (self.root, os.path.join(self.root, "secrets"), os.path.join(self.root, "objects")):
            os.makedirs(d, mode=0o700, exist_ok=True)
            os.chmod(d, 0o700)

    def aws(self, *args: str, secret: bytes | None = None) -> bytes:   # never reached: every caller is overridden
        raise VaultError("LocalStore has no AWS")

    def _path(self, kind: str, name: str) -> str:
        parts = [p for p in str(name).split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            raise Refused(f"bad {kind} name {name!r}")
        return os.path.join(self.root, kind, *parts)

    def _lock(self):
        f = open(os.path.join(self.root, ".lock"), "a")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    @staticmethod
    def _write_new(path: str, data: bytes) -> bool:
        """Create `path` with `data` (mode 600) unless it exists; atomic. False when it already existed."""
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.chmod(tmp, 0o600)
        try:
            os.link(tmp, path)
            return True
        except FileExistsError:
            return False
        finally:
            _unlink(tmp)

    @staticmethod
    def etag(body: bytes) -> str:
        return '"' + hashlib.sha256(body).hexdigest()[:32] + '"'

    # -- secrets
    def secret_exists(self, secret_id: str) -> bool:
        return os.path.isfile(self._path("secrets", secret_id))

    def create_secret(self, secret_id: str, value: str, description: str) -> None:
        if not self._write_new(self._path("secrets", secret_id), value.encode()):
            raise AwsError("ResourceExistsException", f"secret {secret_id} already exists")

    def get_secret(self, secret_id: str) -> str:
        try:
            with open(self._path("secrets", secret_id), "rb") as f:
                return f.read().decode().strip()
        except FileNotFoundError:
            raise AwsError("ResourceNotFoundException", f"secret {secret_id}") from None

    # -- objects
    @staticmethod
    def uri(key: str) -> str:
        return f"local://vault/{key}"

    def head(self, key: str) -> dict | None:
        p = self._path("objects", key)
        try:
            with open(p, "rb") as f:
                body = f.read()
            mode = os.stat(p).st_mode & 0o777
        except FileNotFoundError:
            return None
        return {"ETag": self.etag(body), "ContentLength": len(body),
                **({"ServerSideEncryption": LOCAL_SSE} if mode == 0o600 else {})}

    def get(self, key: str) -> tuple[bytes, str]:
        try:
            with open(self._path("objects", key), "rb") as f:
                body = f.read()
        except FileNotFoundError:
            raise AwsError("NoSuchKey", f"{self.uri(key)}") from None
        return body, self.etag(body)

    def put(self, key: str, body: bytes, *, if_match: str | None = None) -> dict:
        p = self._path("objects", key)
        lk = self._lock()
        try:
            if not if_match:
                if not self._write_new(p, body):
                    raise AwsError("PreconditionFailed", f"{self.uri(key)} exists (create-only put)")
            else:
                cur = self.head(key)
                if cur is None or cur["ETag"] != if_match:
                    raise AwsError("PreconditionFailed", f"{self.uri(key)}: ETag does not match")
                fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(p))
                try:
                    os.write(fd, body)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.chmod(tmp, 0o600)
                os.replace(tmp, p)
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
            lk.close()
        return {"ETag": self.etag(body), "ServerSideEncryption": LOCAL_SSE}


def default_store(runner: Runner | None = None) -> Store:
    """JH_VAULT_STORE=local:<dir> -> LocalStore(<dir>); unset -> Store() (Secrets Manager + S3, as before)."""
    v = os.environ.get("JH_VAULT_STORE", "").strip()
    if not v:
        return Store(runner)
    if not v.startswith("local:") or not v[len("local:"):]:
        raise Refused(f"JH_VAULT_STORE={v!r}: want local:<dir> (or unset for Secrets Manager + S3)")
    return LocalStore(os.path.expanduser(v[len("local:"):]), runner)


def default_rand():
    """JH_VAULT_SEED=<int> (offline demos and CI only): a reproducible byte source for draws (salts, seeds, keys), so a
    demo's held-out tokens and seeds repeat. Unset: None (the callers' os.urandom, as before)."""
    v = os.environ.get("JH_VAULT_SEED", "").strip()
    if not v:
        return None
    try:
        seed = int(v)
    except ValueError:
        raise Refused(f"JH_VAULT_SEED={v!r}: want an integer") from None
    return random.Random(seed).randbytes


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
