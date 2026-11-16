"""A fake Secrets Manager + S3 + openssl behind the vault's runner (no network, no real crypto)."""
from __future__ import annotations

import hashlib
import json

from vault.store import BUCKET, FD, Proc


def _opt(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


class FakeWorld:
    def __init__(self):
        self.secrets: dict[str, str] = {}
        self.objects: dict[str, tuple[bytes, str, str]] = {}   # key -> (body, etag, sse)
        self.calls: list[list[str]] = []
        self.stdins: list[bytes] = []
        self.sso_expired = False
        self.fail_put = None          # ('PreconditionFailed' | ...) for the next put
        self._etag = 0

    # runner(argv, stdin=None, secret=None) -> Proc
    def __call__(self, argv, stdin=None, secret=None):
        assert argv[:2] == ["timeout", "60"], argv
        self.calls.append(list(argv))
        self.stdins.append(stdin or b"")
        tool = argv[2]
        if tool == "openssl":
            return self._openssl(argv, stdin or b"", secret)
        assert tool == "aws", argv
        assert "--no-cli-pager" in argv and _opt(argv, "--profile") == "exowatt-sso", argv
        assert _opt(argv, "--region") == "us-east-1", argv
        if self.sso_expired:
            return Proc(255, b"", b"Error when retrieving token from sso: Token has expired and refresh failed")
        svc, op = argv[3], argv[4]
        if op == "create-secret":
            return self._secretsmanager_create_secret(argv, secret)
        assert secret is None, "only create-secret takes a secret"
        return getattr(self, f"_{svc}_{op}".replace("-", "_"))(argv, stdin or b"")

    # -- openssl: a keyed, reversible toy cipher that fails on the wrong key
    def _openssl(self, argv, data, secret):
        assert secret is not None and f"fd:{FD}" in argv, "the key must go through a pipe fd"
        assert "-pbkdf2" in argv and _opt(argv, "-iter") == "200000" and "-aes-256-cbc" in argv
        tag = hashlib.sha256(secret).digest()[:16]
        if "-d" in argv:
            if not data.startswith(b"FAKE" + tag):
                return Proc(1, b"", b"bad decrypt")
            return Proc(0, bytes(b ^ 0x5A for b in data[20:]), b"")
        return Proc(0, b"FAKE" + tag + bytes(b ^ 0x5A for b in data), b"")

    # -- Secrets Manager
    @staticmethod
    def _nf(what):
        return Proc(254, b"", f"An error occurred (ResourceNotFoundException) when calling the operation: {what}".encode())

    def _secretsmanager_describe_secret(self, argv, _):
        sid = _opt(argv, "--secret-id")
        return Proc(0, json.dumps({"Name": sid}).encode(), b"") if sid in self.secrets else self._nf(sid)

    def _secretsmanager_create_secret(self, argv, secret):
        assert _opt(argv, "--secret-string") == f"file:///dev/fd/{FD}" and secret, "the value must go through a pipe fd"
        name = _opt(argv, "--name")
        if name in self.secrets:
            return Proc(254, b"", b"An error occurred (ResourceExistsException)")
        self.secrets[name] = secret.decode()
        return Proc(0, json.dumps(name).encode(), b"")

    def _secretsmanager_get_secret_value(self, argv, _):
        sid = _opt(argv, "--secret-id")
        return Proc(0, (self.secrets[sid] + "\n").encode(), b"") if sid in self.secrets else self._nf(sid)

    # -- S3
    def _s3api_head_object(self, argv, _):
        assert _opt(argv, "--bucket") == BUCKET
        key = _opt(argv, "--key")
        if key not in self.objects:
            return Proc(254, b"", b"An error occurred (404) when calling the HeadObject operation: Not Found")
        body, etag, sse = self.objects[key]
        return Proc(0, json.dumps({"ETag": etag, "ContentLength": len(body), "ServerSideEncryption": sse}).encode(), b"")

    def _s3api_get_object(self, argv, _):
        key = _opt(argv, "--key")
        if key not in self.objects:
            return Proc(254, b"", b"An error occurred (NoSuchKey) when calling the GetObject operation")
        body, etag, _sse = self.objects[key]
        with open(argv[argv.index(key) + 1], "wb") as f:
            f.write(body)
        return Proc(0, json.dumps({"ETag": etag}).encode(), b"")

    def _s3api_put_object(self, argv, _):
        key = _opt(argv, "--key")
        if self.fail_put:
            code, self.fail_put = self.fail_put, None
            return Proc(254, b"", f"An error occurred ({code}) when calling the PutObject operation".encode())
        if "--if-none-match" in argv and key in self.objects:
            return Proc(254, b"", b"An error occurred (PreconditionFailed) when calling the PutObject operation")
        if "--if-match" in argv and (key not in self.objects or self.objects[key][1] != _opt(argv, "--if-match")):
            return Proc(254, b"", b"An error occurred (PreconditionFailed) when calling the PutObject operation")
        with open(_opt(argv, "--body"), "rb") as f:
            body = f.read()
        self._etag += 1
        etag = f'"e{self._etag}"'
        self.objects[key] = (body, etag, _opt(argv, "--server-side-encryption") or "AES256")
        return Proc(0, json.dumps({"ETag": etag}).encode(), b"")

    # -- helpers for assertions
    def argv_text(self) -> str:
        return "\n".join(" ".join(c) for c in self.calls)
