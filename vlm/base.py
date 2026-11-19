"""The look skill's pinned base model asset (D61, docs/concepts/vlm-skill.md): a Hugging Face snapshot at a pinned
commit, packed as ONE deterministic tarball whose sha256 goes into the exam key (`vlm.base.sha256`).

    python3 -m vlm.base fetch --name qwen3.5-2b [--root DIR] [--no-upload]
        -> ROOT/<name>/<revision>/            the snapshot files (only what loading needs; read-only)
           ROOT/<sha256>.tar                  deterministic tar (sorted names, mtime 0, uid/gid 0, mode 0444/0555)
           ROOT/bases.json                    {"bases": [{name, hf, revision, sha256, bytes, files, s3, built_utc}]}
           s3://exowatt-jane-hegemon-archive/sagemaker/vlm/assets/bases/<sha256>.tar   (head first; never overwritten)
    python3 -m vlm.base verify --sha256 HEX [--root DIR]      # re-hash the tarball (and its member list)

The tarball holds one directory, `<name>/`, the snapshot (config.json, the safetensors and their index, tokenizer,
processor, chat template, LICENSE). Every safetensors file is checked against the Hub's LFS sha256 for that revision.
The same command run on two hosts gives the same sha256 (the GPU box's copy is made this way). Stdlib only; boto3 is
imported only for the upload.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("JH_VLM_BASE_ROOT", "/data/jane-hegemon/models/vlm-base"))
BUCKET = "exowatt-jane-hegemon-archive"
S3_PREFIX = "sagemaker/vlm/assets/bases/"
HF = "https://huggingface.co"
# The pinned bases (Hub commit shas read from https://huggingface.co/api/models/<id> on Nov 18 2026). Apache-2.0.
BASES = {
    "qwen3.5-2b": {"hf": "Qwen/Qwen3.5-2B", "revision": "15852e8c16360a2fea060d615a32b45270f8a8fc"},
    "qwen3.5-0.8b": {"hf": "Qwen/Qwen3.5-0.8B", "revision": "2fc06364715b967f1860aea9cf38778875588b17"},
}
# What loading the model + processor needs; READMEs, .gitattributes and anything else are left out.
WANT = ("config.json", "generation_config.json", "chat_template.jinja", "chat_template.json", "merges.txt", "vocab.json",
        "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "preprocessor_config.json",
        "video_preprocessor_config.json", "processor_config.json", "model.safetensors.index.json", "LICENSE")


def wanted(name: str) -> bool:
    return "/" not in name and (name in WANT or name.endswith(".safetensors"))


def _get(url: str, timeout: int = 60):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jh-vlm-base/1"}), timeout=timeout)


def hub_files(hf: str, revision: str) -> dict:
    """{filename: {"size", "sha256" (LFS files only)}} at the revision (the Hub tree API)."""
    with _get(f"{HF}/api/models/{hf}/tree/{revision}") as r:
        tree = json.load(r)
    out = {}
    for e in tree:
        if e.get("type") == "file" and wanted(e["path"]):
            lfs = e.get("lfs") or {}
            out[e["path"]] = {"size": lfs.get("size", e.get("size")), "sha256": lfs.get("oid")}
    return out


def sha256_file(path, chunk: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def download(hf: str, revision: str, dest: Path, log=print) -> dict:
    """The wanted files of the snapshot into dest (resumable per file: an existing file of the right size and hash is
    kept). Returns {file: {"bytes", "sha256"}}."""
    dest.mkdir(parents=True, exist_ok=True)
    files = hub_files(hf, revision)
    if "config.json" not in files or not any(f.endswith(".safetensors") for f in files):
        raise SystemExit(f"{hf}@{revision}: no config.json / safetensors in the tree ({sorted(files)})")
    out = {}
    for name in sorted(files):
        meta, p = files[name], dest / name
        if not (p.exists() and (meta["size"] is None or p.stat().st_size == meta["size"])):
            tmp = p.with_name(p.name + ".part")
            t0 = time.time()
            with _get(f"{HF}/{hf}/resolve/{revision}/{name}", timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 22)
            os.replace(tmp, p)
            log(f"  {name}: {p.stat().st_size} B in {time.time() - t0:.0f} s")
        digest = sha256_file(p)
        if meta["sha256"] and digest != meta["sha256"]:
            p.unlink()
            raise SystemExit(f"{name}: sha256 {digest} != the Hub's LFS {meta['sha256']} (deleted; run again)")
        out[name] = {"bytes": p.stat().st_size, "sha256": digest}
    return out


def _info(arcname: str, size: int = 0, is_dir: bool = False) -> tarfile.TarInfo:
    ti = tarfile.TarInfo(arcname)
    ti.mtime, ti.uid, ti.gid, ti.uname, ti.gname = 0, 0, 0, "", ""
    if is_dir:
        ti.type, ti.mode = tarfile.DIRTYPE, 0o555
    else:
        ti.size, ti.mode = size, 0o444
    return ti


def pack(src: Path, top: str, out: Path) -> str:
    """A deterministic tar of the regular files directly in src under `top/` -> sha256 (of the tar bytes)."""
    names = sorted(p.name for p in src.iterdir() if p.is_file() and not p.name.endswith(".part"))
    h = hashlib.sha256()

    class _W(io.RawIOBase):          # hash while writing
        def __init__(self, f):
            self.f = f

        def writable(self):
            return True

        def write(self, b):
            h.update(b)
            return self.f.write(b)

    tmp = out.with_name(out.name + ".part")
    with open(tmp, "wb") as raw:
        w = _W(raw)
        with tarfile.open(fileobj=w, mode="w|", format=tarfile.GNU_FORMAT) as tf:
            tf.addfile(_info(top, is_dir=True))
            for n in names:
                p = src / n
                with open(p, "rb") as f:
                    tf.addfile(_info(f"{top}/{n}", p.stat().st_size), f)
    os.replace(tmp, out)
    return h.hexdigest()


def tar_members(path: Path) -> list[str]:
    with tarfile.open(path, "r:") as tf:
        return [m.name for m in tf.getmembers()]


def upload(path: Path, sha: str, log=print, s3=None) -> str:
    """Upload to the archive bucket unless an object with that key exists (never overwrite; a size mismatch is an
    error, not a re-upload)."""
    key = f"{S3_PREFIX}{sha}.tar"
    if s3 is None:
        import boto3   # lazy: the module imports without boto3
        s3 = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "exowatt-sso"), region_name="us-east-1").client("s3")
    try:
        head = s3.head_object(Bucket=BUCKET, Key=key)
    except Exception as e:   # noqa: BLE001 - botocore's ClientError 404 (no botocore import here)
        code = str(getattr(e, "response", {}).get("Error", {}).get("Code", ""))
        if code not in ("404", "NoSuchKey", "NotFound"):
            raise
        head = None
    uri = f"s3://{BUCKET}/{key}"
    if head is not None:
        if head["ContentLength"] != path.stat().st_size:
            raise SystemExit(f"{uri} exists with {head['ContentLength']} B != {path.stat().st_size} B (never overwritten)")
        log(f"  {uri}: already there")
        return uri
    t0 = time.time()
    s3.upload_file(str(path), BUCKET, key, ExtraArgs={"Metadata": {"sha256": sha}, "ContentType": "application/x-tar",
                                                      "Tagging": "exowatt:project=jane-hegemon&jh:campaign=jh-vlm"})
    log(f"  {uri}: uploaded in {time.time() - t0:.0f} s")
    return uri


def record(root: Path, rec: dict) -> None:
    p = root / "bases.json"
    data = json.loads(p.read_text()) if p.exists() else {"bases": []}
    data["bases"] = [b for b in data["bases"] if b.get("sha256") != rec["sha256"]] + [rec]
    tmp = p.with_name("bases.json.part")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    os.replace(tmp, p)


def fetch(name: str, root: Path = ROOT, upload_s3: bool = True, log=print) -> dict:
    if name not in BASES:
        raise SystemExit(f"unknown base {name!r}: one of {sorted(BASES)}")
    b = BASES[name]
    snap = root / name / b["revision"]
    log(f"{name}: {b['hf']}@{b['revision']} -> {snap}")
    if snap.exists():
        for p in [snap, *snap.iterdir()]:          # resumable: make writable again for .part files
            os.chmod(p, 0o755 if p.is_dir() else 0o644)
    files = download(b["hf"], b["revision"], snap, log)
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f".{name}.tar"
    sha = pack(snap, name, tmp)
    out = root / f"{sha}.tar"
    if out.exists():
        tmp.unlink()
    else:
        os.replace(tmp, out)
    for p in [*snap.iterdir(), out]:
        os.chmod(p, 0o444)
    os.chmod(snap, 0o555)
    rec = {"name": name, "hf": b["hf"], "revision": b["revision"], "sha256": sha, "bytes": out.stat().st_size,
           "files": files, "tar": str(out), "top": name, "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if upload_s3:
        rec["s3"] = upload(out, sha, log)
    record(root, rec)
    log(f"{name}: sha256 {sha} ({rec['bytes']} B)")
    return rec


def verify(sha: str, root: Path = ROOT) -> bool:
    p = root / f"{sha}.tar"
    return p.exists() and sha256_file(p) == sha


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m vlm.base")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--name", required=True, choices=sorted(BASES))
    f.add_argument("--root", default=str(ROOT))
    f.add_argument("--no-upload", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--sha256", required=True)
    v.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        rec = fetch(a.name, Path(a.root), not a.no_upload)
        print(json.dumps({k: rec[k] for k in ("name", "hf", "revision", "sha256", "bytes")}))
        return 0
    ok = verify(a.sha256, Path(a.root))
    print("ok" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
