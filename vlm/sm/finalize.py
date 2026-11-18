"""After a look-skill job: download its model.tar.gz, extract only the contract's files, verify the adapter (D61).

    from vlm.sm import finalize as F
    out = F.fetch_outputs(describe, s3, workdir)                 # -> {"dir", "metrics", "evaluate", "adapter_files"}
    art = F.adapter_tar(out, dest)                               # the stored artifact: a deterministic tar of adapter/
    rec = F.finalize(describe, cl, run=..., cfg_sha=..., ...)    # fetch + verify + register (vlm/sm/register.py)

The job's /opt/ml/model (SageMaker tars it to model.tar.gz) holds `adapter/` (peft files), `metrics.json`,
`evaluate.json` and `adapter.sha256`. `adapter.sha256` is either one sha256 (of adapter/adapter_model.safetensors) or
sha256sum lines `<hex>  <path>` (paths relative to /opt/ml/model, `adapter/` optional); every listed file must match
and the weights must be covered, else the job's output is refused (tampered or truncated).
"""
from __future__ import annotations

import json
import re
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from vlm.sm import config as C
from vlm.sm import submit as S

TOP_FILES = ("metrics.json", "evaluate.json", "adapter.sha256")
ADAPTER_DIR = "adapter"
WEIGHTS = "adapter_model.safetensors"
MAX_MEMBER = 2 << 30        # 2 GiB a file
MAX_TOTAL = 4 << 30         # 4 GiB extracted in all
_SAFE = re.compile(r"^[A-Za-z0-9._-]+$")


class FinalizeError(RuntimeError):
    pass


def _norm(name: str) -> str:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts:
        raise FinalizeError(f"refusing tar member {name!r} (absolute or ..)")
    parts = [x for x in p.parts if x not in (".", "")]
    return "/".join(parts)


def wanted(name: str) -> bool:
    if name in TOP_FILES:
        return True
    parts = name.split("/")
    return len(parts) == 2 and parts[0] == ADAPTER_DIR and bool(_SAFE.match(parts[1]))


def safe_extract(tar_path, dest, max_member: int = MAX_MEMBER, max_total: int = MAX_TOTAL,
                 require_adapter: bool = True) -> list[str]:
    """Extract only the contract's files from a model.tar.gz into dest. The WHOLE tar is refused if any member is a
    link (sym or hard), a device/fifo, absolute or has `..`, or the sizes exceed the caps. -> the extracted names."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    total, picked = 0, []
    with tarfile.open(tar_path, "r:*") as tf:
        members = tf.getmembers()
        for m in members:
            n = _norm(m.name)
            if m.issym() or m.islnk():
                raise FinalizeError(f"refusing a link in the job's output: {m.name!r}")
            if not (m.isfile() or m.isdir()):
                raise FinalizeError(f"refusing a special file in the job's output: {m.name!r}")
            if m.isfile():
                if m.size > max_member:
                    raise FinalizeError(f"{m.name}: {m.size} bytes > the {max_member} cap")
                if n and wanted(n):
                    total += m.size
                    if total > max_total:
                        raise FinalizeError(f"the job's output exceeds {max_total} bytes")
                    picked.append((n, m))
        names = [n for n, _ in picked]
        if len(set(names)) != len(names):
            raise FinalizeError("duplicate names in the job's output")
        for n, m in picked:
            out = dest / n
            out.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            with open(out, "wb") as f:
                while True:
                    b = src.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
    if require_adapter and f"{ADAPTER_DIR}/{WEIGHTS}" not in names:
        raise FinalizeError(f"the job's output has no {ADAPTER_DIR}/{WEIGHTS}")
    return sorted(names)


def parse_sums(text: str) -> dict[str, str]:
    """adapter.sha256 -> {path under adapter/: sha256}."""
    text = text.strip()
    if re.fullmatch(r"[0-9a-f]{64}", text):
        return {WEIGHTS: text}
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"([0-9a-f]{64}) [ *]?(.+)", line.strip())
        if not m:
            raise FinalizeError(f"adapter.sha256: bad line {line!r}")
        p = _norm(m.group(2))
        if p.startswith(ADAPTER_DIR + "/"):
            p = p[len(ADAPTER_DIR) + 1:]
        if "/" in p:
            raise FinalizeError(f"adapter.sha256: {p!r} is not a file of adapter/")
        out[p] = m.group(1)
    if not out:
        raise FinalizeError("adapter.sha256 is empty")
    return out


def verify_adapter(d) -> dict[str, str]:
    """Check every file adapter.sha256 lists against its bytes; the weights must be listed. -> {name: sha256}."""
    d = Path(d)
    sp = d / "adapter.sha256"
    if not sp.is_file():
        raise FinalizeError("the job's output has no adapter.sha256")
    sums = parse_sums(sp.read_text())
    if WEIGHTS not in sums:
        raise FinalizeError(f"adapter.sha256 does not cover {WEIGHTS}")
    for name, want in sums.items():
        p = d / ADAPTER_DIR / name
        if not p.is_file():
            raise FinalizeError(f"adapter.sha256 lists {name}, which is not in the output")
        have = S.sha256_file(p)
        if have != want:
            raise FinalizeError(f"adapter/{name}: sha256 {have} != adapter.sha256's {want} (tampered or truncated)")
    return sums


def _json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def download_artifact(describe: dict, s3, dest) -> Path:
    uri = (describe.get("ModelArtifacts") or {}).get("S3ModelArtifacts")
    if not uri:
        raise FinalizeError(f"{describe.get('TrainingJobName')}: no ModelArtifacts")
    b, k = C.s3_parts(uri)
    dest = Path(dest)
    s3.download_file(b, k, str(dest))
    return dest


def fetch_outputs(describe: dict, s3, workdir, require_adapter: bool = True) -> dict:
    """Download and safely extract a Completed job's outputs into workdir/out; verify the adapter when required."""
    st = describe.get("TrainingJobStatus")
    if st != "Completed":
        raise FinalizeError(f"{describe.get('TrainingJobName')}: status {st}, not Completed "
                            f"({describe.get('FailureReason', '')})")
    w = Path(workdir)
    w.mkdir(parents=True, exist_ok=True)
    tar = download_artifact(describe, s3, w / "model.tar.gz")
    out = w / "out"
    names = safe_extract(tar, out, require_adapter=require_adapter)
    sums = verify_adapter(out) if require_adapter else {}
    return {"dir": str(out), "files": names, "adapter_sums": sums, "metrics": _json(out / "metrics.json"),
            "evaluate": _json(out / "evaluate.json"), "artifact_uri": describe["ModelArtifacts"]["S3ModelArtifacts"]}


def adapter_tar(out: dict, dest) -> dict:
    """The stored artifact: a deterministic tar of adapter/ (the verified files) -> {"sha256", "bytes", "files"}."""
    d = Path(out["dir"]) / ADAPTER_DIR
    entries = [(f"{ADAPTER_DIR}/{p.name}", p) for p in sorted(d.iterdir()) if p.is_file()]
    return S.deterministic_tar(entries, dest)


def finalize(describe: dict, cl, *, run: str, cfg_sha: str, plan: dict | None = None, extra: dict | None = None,
             price_usd_h: float | None = None, upload: bool = True) -> dict:
    """fetch + verify + register: the adapter stored by sha256 (models store + archive copy), the job recorded."""
    from vlm.sm import register as RG
    with tempfile.TemporaryDirectory(dir=S._tmpdir()) as td:
        out = fetch_outputs(describe, cl.s3, td)
        art = adapter_tar(out, Path(td) / "adapter.tar")
        m = S.meter(describe, price_usd_h)
        job = RG.job_record(describe, m, plan=plan, evaluate=out["evaluate"])
        rec = {"skill": "vlm", "cfg_sha": cfg_sha, "job": job, "meter": m, "metrics": out["metrics"],
               "evaluate": out["evaluate"], "adapter_files": out["adapter_sums"], "artifact_uri": out["artifact_uri"],
               **(extra or {})}
        stored = RG.put_adapter(run, cfg_sha, Path(td) / "adapter.tar", rec, s3=cl.s3 if upload else None)
    RG.record_job({**job, "adapter_sha256": stored["sha256"], "stored": stored["path"],
                   "archive": stored.get("archive_uri")})
    return stored
