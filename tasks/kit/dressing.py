"""Set dressing the episode server can open: a local mirror of the library models a task's setting references.

The Isaac episode server does not resolve https asset references (every `@https://…/SM_*.usd@` dressing reference fails
to open on the boxes: "Could not open asset"), so a task whose task.json sets `"dressing_local": true` references its
dressing models by a path relative to its setting layer, `./dressing/<path under ASSET_BASE>` (tasks.kit.build), and
pins every file those models need (the .usd, its sublayers, references, payloads and textures) in
`isaac/dressing.json`: [{"path", "sha256", "size"}]. The files are not committed (tens of MB of textures per task).

On the box, `ensure(task_dir)` (tasks.kit.register before each episode stage is written, and tasks.kit.probe) fetches
any pinned file missing from the box's mirror (JH_FT_ASSET_MIRROR, default ~/jh/ft-assets; one mirror for every task,
since the paths are the library's), checks its sha256 and links `isaac/dressing` to the mirror. The paths are the
library's own, so the models' relative material and texture paths resolve inside the mirror. Looks only: the build
already switched the models' colliders and rigid bodies off. A task without the manifest (lineage 3's) is untouched.
Fails open: a file that cannot be fetched is logged and the episode runs without that model.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ASSET_BASE = os.environ.get("JH_FT_ASSET_BASE", "https://omniverse-content-production.s3-us-west-2.amazonaws.com/Assets")
MANIFEST = "isaac/dressing.json"


def mirror_root() -> Path:
    return Path(os.environ.get("JH_FT_ASSET_MIRROR", str(Path.home() / "jh" / "ft-assets")))


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _fetch(url: str, dest: Path, timeout: float = 60.0) -> None:
    tmp = dest.with_name(dest.name + f".part{os.getpid()}")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    tmp.replace(dest)


def _log(msg: str) -> None:
    print(f"tasks.kit.dressing: {msg}", file=sys.stderr, flush=True)


def ensure(task_dir: Path, fetch=_fetch, root: Path | None = None) -> bool:
    """Make the task's pinned dressing files present and linked. -> True when every file is there (or no manifest)."""
    td = Path(task_dir)
    man = td / MANIFEST
    if not man.exists():
        return True
    files = json.loads(man.read_text()).get("files") or []
    root = Path(root) if root is not None else mirror_root()
    root.mkdir(parents=True, exist_ok=True)
    ok = True
    with open(root / ".lock", "a+") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            for f in files:
                dest = root / f["path"]
                if dest.exists() and dest.stat().st_size == int(f["size"]) and _sha(dest) == f["sha256"]:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                url = f"{ASSET_BASE}/{f['path']}"
                for attempt in range(3):
                    try:
                        fetch(url, dest)
                        break
                    except Exception as e:  # noqa: BLE001 - fail open: logged, retried, then skipped
                        _log(f"fetch {f['path']} failed ({type(e).__name__}: {str(e)[:120]}), try {attempt + 1}/3")
                        time.sleep(1 + attempt)
                if not dest.exists() or _sha(dest) != f["sha256"]:
                    _log(f"{f['path']}: missing or sha256 mismatch; the episode runs without it")
                    ok = False
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
    link = td / "isaac" / "dressing"
    try:
        if link.is_symlink() and Path(os.readlink(link)) != root:
            link.unlink()
        if not link.exists() and not link.is_symlink():
            link.symlink_to(root, target_is_directory=True)
    except OSError as e:   # e.g. a concurrent lane made it first
        if not link.exists():
            _log(f"link {link}: {e}")
            ok = False
    return ok
