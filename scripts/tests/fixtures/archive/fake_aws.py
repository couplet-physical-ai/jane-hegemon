#!/usr/bin/env python3
"""A fake `aws` for scripts/tests/test_archive.py (JH_AWS_BIN): sts get-caller-identity and the s3 sync / cp / ls subset
scripts/archive.sh uses, against a directory per bucket under $FAKE_S3. Every call is logged to $FAKE_S3/calls.log.
No network. Never on a real PATH."""
import fnmatch
import os
import shutil
import subprocess
import sys
from pathlib import Path

D = Path(os.environ["FAKE_S3"])
D.mkdir(parents=True, exist_ok=True)
a = [x for x in sys.argv[1:] if x != "--no-cli-pager"]
with open(D / "calls.log", "a") as f:
    f.write(" ".join(a) + "\n")
if os.environ.get("FAKE_AWS_FAIL_AUTH") and a[:2] == ["sts", "get-caller-identity"]:
    sys.exit(255)
if a[:2] == ["sts", "get-caller-identity"]:
    print("123 arn:fake 456")
    sys.exit(0)


def s3path(u):
    assert u.startswith("s3://"), u
    return D / "bucket" / u[5:].split("/", 1)[1]


def excluded(rel, pats):
    return any(fnmatch.fnmatchcase(rel, p) for p in pats)


def put(t, data):
    """Write the current object and keep every version under $FAKE_S3/versions/<key>/<n> (a versioned bucket)."""
    t.parent.mkdir(parents=True, exist_ok=True)
    t.write_bytes(data)
    v = D / "versions" / t.relative_to(D / "bucket")
    v.mkdir(parents=True, exist_ok=True)
    (v / f"{len(list(v.iterdir())):06d}").write_bytes(data)


def hook():
    """FAKE_AWS_HOOK: a shell command run between aws's listing (sizes taken) and its reads, as a live writer would.
    FAKE_AWS_HOOK_ONCE=1: only on the first upload call."""
    h = os.environ.get("FAKE_AWS_HOOK")
    if not h:
        return
    mark = D / "hook.ran"
    if os.environ.get("FAKE_AWS_HOOK_ONCE") and mark.exists():
        return
    mark.touch()
    subprocess.run(["bash", "-c", h], check=True, timeout=30)


opts = [a[i + 1] for i, x in enumerate(a) if x == "--exclude"]
pos = [x for i, x in enumerate(a[2:], 2) if not x.startswith("--") and a[i - 1] not in ("--exclude", "--include",
       "--sse", "--sse-kms-key-id", "--content-type", "--output")]
rc = 0
if a[:2] == ["s3", "cp"] and "--recursive" in a and pos[0].startswith("s3://"):      # download, filters in order
    base, dst = s3path(pos[0].rstrip("/") + "/"), pos[1]
    filt = [(x, a[i + 1]) for i, x in enumerate(a) if x in ("--exclude", "--include")]
    for p in sorted(base.rglob("*")) if base.exists() else []:
        if not p.is_file():
            continue
        rel, keep = str(p.relative_to(base)), True
        for kind, pat in filt:
            if fnmatch.fnmatchcase(rel, pat):
                keep = kind == "--include"
        if keep:
            t = Path(dst) / rel
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, t)
elif a[:2] == ["s3api", "head-object"]:
    t = D / "bucket" / a[a.index("--key") + 1]
    if not t.is_file():
        print("An error occurred (404) when calling the HeadObject operation: Not Found", file=sys.stderr)
        sys.exit(254)
    print(t.stat().st_size)
elif a[:2] == ["s3api", "list-object-versions"]:       # emulates the parse-check query: IsLatest Size LastModified Key
    pre = a[a.index("--prefix") + 1]
    vroot = D / "versions"
    for kd in sorted(p for p in vroot.rglob("*") if p.is_dir() and any(c.is_file() for c in p.iterdir())) if vroot.exists() else []:
        key = str(kd.relative_to(vroot))
        if not key.startswith(pre):
            continue
        vs = sorted(kd.iterdir())
        for i, v in enumerate(vs):
            lm = os.environ.get("FAKE_AWS_LM", "2026-11-25T14:00:00+00:00")
            print(f"{'True' if i == len(vs) - 1 else 'False'}\t{v.stat().st_size}\t{lm}\t{key}")
elif a[:2] == ["s3", "sync"] or (a[:2] == ["s3", "cp"] and "--recursive" in a):
    src, dst = pos[0].rstrip("/"), pos[1]
    follow = "--no-follow-symlinks" not in a
    todo = []                       # like aws: list (sizes) first, read later
    for dp, dn, fn in os.walk(src):
        for n in fn:
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, src)
            if excluded(rel, opts):
                continue
            if os.path.islink(p) and not follow:
                continue
            if not os.path.exists(p):
                print(f"warning: Skipping file {p}. File does not exist.", file=sys.stderr)
                rc = 2
                continue
            if os.environ.get("FAKE_AWS_FAIL_GLOB") and fnmatch.fnmatchcase(rel, os.environ["FAKE_AWS_FAIL_GLOB"]):
                if os.environ.get("FAKE_AWS_FAIL_REWRITE"):        # the file is rewritten while aws reads it
                    with open(os.path.realpath(p), "a") as f:
                        f.write("+")
                print(f"upload failed: {os.path.relpath(p)} to {dst.rstrip('/')}/{rel} [Errno 2] changed", file=sys.stderr)
                rc = 1
                continue
            t = s3path(dst.rstrip("/") + "/" + rel)
            if a[1] == "sync" and t.exists() and t.stat().st_size == os.path.getsize(p) \
                    and t.stat().st_mtime >= os.path.getmtime(p):
                continue
            todo.append((p, rel, t, os.path.getsize(p)))
    hook()
    for p, rel, t, size in todo:
        with open(p, "rb") as f:            # reads the size taken at listing time (s3transfer's ReadFileChunk)
            data = f.read(size)
        put(t, data)
        with open(D / "uploads.log", "a") as f:
            f.write(dst.rstrip("/") + "/" + rel + "\n")
elif a[:2] == ["s3", "cp"]:
    src, dst = pos[0], pos[1]
    if src.startswith("s3://"):
        sys.stdout.write(s3path(src).read_text()) if dst == "-" else shutil.copyfile(s3path(src), dst)
    else:
        put(s3path(dst), Path(src).read_bytes())
elif a[:2] == ["s3api", "get-bucket-lifecycle-configuration"]:
    lc = D / "lifecycle.json"                     # the bucket's live lifecycle, as the real CLI prints it
    if not lc.exists():
        print("An error occurred (NoSuchLifecycleConfiguration) when calling the GetBucketLifecycleConfiguration "
              "operation: The lifecycle configuration does not exist", file=sys.stderr)
        sys.exit(254)
    sys.stdout.write(lc.read_text())
elif a[:2] == ["s3", "ls"]:
    base = s3path(pos[0])
    root = D / "bucket"
    if base.exists():
        for p in sorted(base.rglob("*")):
            if p.is_file():
                print(f"2026-11-25 14:00:00 {p.stat().st_size:>10} {p.relative_to(root)}")
else:
    print(f"fake aws: unsupported {a[:2]}", file=sys.stderr)
    sys.exit(2)
sys.exit(rc)
