#!/usr/bin/env python3
"""verify_refresh.py: the quick refresh of a lineage's verified-archive stamp (jh-archive-gate; Hegemon, Nov 28 23:00Z).

After lineage N ended and archive/bin/verify_sums.py wrote archive/verified/lineage-N.json, files of runs/lineage-N can
still change: the driver keeps writing its bookkeeping there during the boundary (driver.json, events.jsonl,
change-ledger.jsonl, NOTES.md, STATUS.md), and anything else may write too. The driver's archive gate passes only after
a refresh that started after its own boundary steps: every regular file changed (mtime or ctime) since the stamp's
`verify_started` is either

  - an allow-listed driver bookkeeping file at the top level of the run dir (listed with whether its S3 copy is current;
    it reaches S3 with the next sync of the run dir), or
  - re-verified now: the S3 object's size and content hash equal the local file's (single-part ETag == md5; multipart
    ETag "<hex>-<n>" == md5 of the part md5s at 8 MiB, else the object's own part size from head-object --part-number 1;
    a sealed path (a component `heldout` or starting with `sealed`): size only, never opened).

    verify_refresh.py --lineage N [--allow NAME ...] [--since ISO] [--dry-run]

It walks the run dir (metadata only; pauses while load1 > 10 or the disk is busy), head-objects only the changed files
(read-only on S3), reads only changed non-sealed files (12 MB/s cap), and writes the result into the stamp as `refresh`
{started, finished, since, changed, allowlisted[], rehashed, ok, bad[], tool} (atomic; the rest of the stamp kept).
Exit 0 = ok, 1 = a changed file is not in S3 as it is now, 2 = no stamp / usage.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
ADIR = Path(os.environ.get("JH_ARCHIVE_DIR", str(ROOT / "archive")))
BUCKET = os.environ.get("JH_ARCHIVE_BUCKET", "exowatt-jane-hegemon-archive")
ALLOW = ["driver.json", "events.jsonl", "change-ledger.jsonl", "NOTES.md", "STATUS.md"]
MiB = 1 << 20
PART = 8 * MiB
RATE = 12e6


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def epoch(s: str) -> float:
    import calendar
    return float(calendar.timegm(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")))


def aws(args: list[str], timeout: int = 120) -> tuple[int, str]:
    env = dict(os.environ, AWS_PROFILE=os.environ.get("AWS_PROFILE", "exowatt-sso"), AWS_PAGER="",
               AWS_CLI_AUTO_PROMPT="off", AWS_REGION="us-east-1", AWS_DEFAULT_REGION="us-east-1")
    try:
        p = subprocess.run(["timeout", str(timeout), os.environ.get("JH_AWS_BIN", "aws"), *args, "--no-cli-pager"],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        return p.returncode, p.stdout
    except OSError as e:
        return 127, str(e)


def head(key: str, part: bool = False) -> dict | None:
    rc, out = aws(["s3api", "head-object", "--bucket", BUCKET, "--key", key, *(["--part-number", "1"] if part else []),
                   "--output", "json"])
    try:
        return json.loads(out) if rc == 0 and out.strip() else None
    except ValueError:
        return None


def polite(n: int) -> None:
    """Every 20k entries: wait while load1 > 10 (the devbox runs lineages and their lanes)."""
    if n % 20000:
        return
    for _ in range(120):
        try:
            if float(open("/proc/loadavg").read().split()[0]) <= 10:
                return
        except (OSError, ValueError):
            return
        time.sleep(5)


def changed_files(src: Path, since: float, excluded: set[str]):
    """(relpath, size, mtime) of every regular file (no symlink) with max(mtime, ctime) > since; metadata only."""
    n, stack = 0, [src]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                n += 1
                polite(n)
                try:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                rel = os.path.relpath(e.path, src)
                if rel in excluded:
                    continue
                if max(st.st_mtime, st.st_ctime) > since:
                    yield rel, st.st_size, st.st_mtime


def local_hashes(path: Path, partsize: int) -> tuple[str, str]:
    whole, cur, parts, curn = hashlib.md5(), hashlib.md5(), [], 0
    t0, nread = time.time(), 0
    with open(path, "rb") as f:
        while True:
            b = f.read(min(MiB, partsize - curn))
            if not b:
                break
            nread += len(b)
            ahead = nread / RATE - (time.time() - t0)
            if ahead > 0:
                time.sleep(ahead)
            whole.update(b); cur.update(b); curn += len(b)
            if curn == partsize:
                parts.append(cur.digest()); cur = hashlib.md5(); curn = 0
    if curn or not parts:
        parts.append(cur.digest())
    return whole.hexdigest(), hashlib.md5(b"".join(parts)).hexdigest() + f"-{len(parts)}"


def sealed(rel: str) -> bool:
    return any(c == "heldout" or c.startswith("sealed") for c in rel.split("/")[:-1])


def check(key: str, path: Path, rel: str, size: int) -> tuple[bool, str]:
    h = head(key)
    if h is None:
        return False, "not in S3 (head-object found no object)"
    if int(h.get("ContentLength", -1)) != size:
        return False, f"S3 size {h.get('ContentLength')} != local {size}"
    if sealed(rel):
        return True, "size_only_sealed"
    etag = str(h.get("ETag", "")).strip('"')
    try:
        if "-" not in etag:
            md5, _ = local_hashes(path, PART)
            return (md5 == etag, "md5" if md5 == etag else "md5 differs")
        _, mp = local_hashes(path, PART)
        if mp == etag:
            return True, "multipart_etag"
        p1 = head(key, part=True)
        ps = int((p1 or {}).get("ContentLength") or 0)
        if ps and ps != PART:
            _, mp = local_hashes(path, ps)
            return (mp == etag, "multipart_etag" if mp == etag else "multipart ETag differs")
        return False, "multipart ETag differs"
    except OSError as e:
        return False, f"unreadable locally ({type(e).__name__})"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lineage", type=int, required=True)
    ap.add_argument("--allow", action="append", default=None, metavar="NAME",
                    help=f"top-level file of the run dir that may change (default: {', '.join(ALLOW)})")
    ap.add_argument("--since", help="ISO time; default the stamp's verify_started")
    ap.add_argument("--dry-run", action="store_true", help="print the result, do not write the stamp")
    a = ap.parse_args(argv)
    allow = a.allow if a.allow is not None else ALLOW
    src = ROOT / "runs" / f"lineage-{a.lineage}"
    sp = ADIR / "verified" / f"lineage-{a.lineage}.json"
    try:
        st = json.loads(sp.read_text())
    except (OSError, ValueError) as e:
        print(f"verify_refresh: no readable stamp {sp} ({type(e).__name__})", file=sys.stderr)
        return 2
    since_s = a.since or st.get("verify_started") or st.get("ts")
    try:
        since = epoch(since_s)
    except (ValueError, TypeError):
        print(f"verify_refresh: no start time in {sp} (verify_started)", file=sys.stderr)
        return 2
    prefix = f"runs/lineage-{a.lineage}"
    ex = set()
    xf = ADIR / "excluded" / f"{prefix.replace('/', '+')}.txt"
    if xf.exists():
        ex = {ln.rstrip("\n") for ln in xf.read_text(errors="replace").splitlines() if ln.strip()}
    t0 = time.time()
    allowlisted, bad, rehashed, n = [], [], 0, 0
    for rel, size, mt in changed_files(src, since, ex):
        n += 1
        key = f"{prefix}/{rel}"
        if "/" not in rel and any(fnmatch.fnmatchcase(rel, g) for g in allow):
            h = head(key)
            cur = bool(h) and int(h.get("ContentLength", -1)) == size and "-" not in str(h.get("ETag", "")) and \
                str(h.get("ETag", "")).strip('"') == local_hashes(src / rel, PART)[0]
            allowlisted.append({"path": rel, "mtime": iso(mt), "s3_current": cur})
            continue
        ok, how = check(key, src / rel, rel, size)
        rehashed += 1
        if not ok:
            bad.append({"path": rel, "mtime": iso(mt), "why": how})
    ref = {"started": iso(t0), "finished": iso(time.time()), "since": iso(since), "changed": n,
           "allowlisted": allowlisted, "allow": allow, "rehashed": rehashed, "ok": not bad, "bad": bad[:50],
           "bad_count": len(bad),
           "tool": "verify_refresh.py " + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]}
    print(json.dumps({k: v for k, v in ref.items() if k not in ("allowlisted", "bad")} | {
        "allowlisted": len(allowlisted), "bad_sample": bad[:5]}))
    if a.dry_run:
        return 0 if not bad else 1
    try:   # read again: verify_sums.py may have rewritten the stamp meanwhile; a newer full run wins over this refresh
        cur = json.loads(sp.read_text())
    except (OSError, ValueError):
        cur = st
    if cur.get("ts") != st.get("ts"):
        print("verify_refresh: the stamp was rewritten during the refresh; not written (run again)", file=sys.stderr)
        return 2
    cur["refresh"] = ref
    tmp = sp.with_name(sp.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(cur, indent=1) + "\n")
    os.chmod(tmp, 0o644)
    tmp.replace(sp)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
