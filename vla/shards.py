"""The archive shards of the hand skill (D59): every kept episode of `vla/archive.json` as one `floor/vlaio` episode file
(96 px JPEG q90 per camera every 2nd row = 7.5 Hz, state `observation.state_bench`, action `action_bench`, both bench14 at
15 Hz; DAgger: target_mask = the expert's correction rows only). Built on a GPU/CPU box, not the devbox.

Devbox side (the box is the shared vla-l4 box; everything bounded, host key pinned by stage.box):

    python3 -m vla.shards launch [--box i-...] [--jobs 20]   # push code + archive.json, start the build (nohup setsid)
    python3 -m vla.shards status [--box i-...]               # progress (done / failed / log tail)
    python3 -m vla.shards fetch  [--box i-...]               # rsync back, sha256-verify, write index.json LAST
    python3 -m vla.shards stop   [--box i-...]               # stop our build by its recorded pid (argv checked)

Box side (`python shards.py run --archive archive.json --out DIR --jobs N`): downloads only the kept episodes' files by
exact key (boto3, the box's instance profile), checks each file's sha256 against the archive manifest, decodes the three
cameras with ffmpeg, resizes with `vlaio.resize` (the same function the box hook uses on live frames) and writes
`<subset>-<episode index>.npz` + `_done/<file>.json` (sha256, bytes, meta). Resumable: done episodes are skipped.

The devbox copy lives at /data/jane-hegemon/vla/shards/archive-<archive.json sha8>/ with index.json:
{"schema", "archive_sha256", "format", "px", "obs_every", "counts", "files": {file: {"sha256", "bytes", "meta"}}}.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BOX_ID = "i-0921be4a9f612ad26"          # jh-jh-vla-1 (vla-l4's shared box)
BOX_DIR = "vla/data"                     # under the box user's home
BOX_PY = "~/isaaclab3/IsaacLab/.venv/bin/python"
BUCKET = "exowatt-ml-models-340752802981"
PREFIX = "physical-ai-lab/vla/data/"
SHARDS_ROOT = Path("/data/jane-hegemon/vla/shards")
PX, OBS_EVERY, JPEG_Q, HZ = 96, 2, 90, 15
SRC_W, SRC_H = 416, 260                  # the archive videos (BAKEOFF_V1.md: 416x260 H.264)
CAMS = ("top", "wrist_l", "wrist_r")
INDEX_SCHEMA = "jane-hegemon.vla-shards/v1"


def shard_name(ep: dict) -> str:
    return ep["id"].replace("/", "-") + ".npz"


def episode_meta(ep: dict) -> dict:
    """The vlaio meta of one archive episode (floor/vlaio.py fields + additive: verbs, objects, holdback, archive_id)."""
    return {"source": "corrections" if ep["subset"] == "dagger" else "archive", "task": ep["task"],
            "scenario": f"archive/{ep['subset']}/{ep['task']}", "seed": ep["seed"], "split": "train",
            "instruction": ep["instruction"], "verb": (ep["verbs"] or [None])[0], "verbs": list(ep["verbs"]),
            "object": (ep["objects"] or [None])[0], "objects": list(ep["objects"]), "scene": ep["scene"],
            "lighting": ep["lighting"], "condition": ep["condition"], "hz": HZ, "px": PX, "obs_every": OBS_EVERY,
            "success": True, "origin": ep["id"], "archive_id": ep["id"], "holdback": bool(ep["holdback"]),
            "subset": ep["subset"]}


# ------------------------------------------------------------------------------------------------ box side
def _sha(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _vlaio():
    try:
        from floor import vlaio  # noqa: PLC0415
    except ImportError:
        import vlaio  # noqa: PLC0415  (box copy next to this file)
    return vlaio


def _download(s3, key: str, sha: str, dest: Path, tries: int = 3) -> None:
    for i in range(tries):
        try:
            s3.download_file(BUCKET, PREFIX + key, str(dest))
            got = _sha(dest)
            if got == sha:
                return
            raise ValueError(f"{key}: sha256 {got[:12]} != manifest {sha[:12]}")
        except Exception:  # noqa: BLE001
            if i == tries - 1:
                raise
            time.sleep(2 + 3 * i)


def decode_frames(mp4: Path, every: int = OBS_EVERY, w: int = SRC_W, h: int = SRC_H):
    """Every `every`-th frame (0, every, 2 every, ...) as uint8 [N, h, w, 3] (ffmpeg, rgb24)."""
    import numpy as np  # noqa: PLC0415
    vf = f"select=not(mod(n\\,{every}))" if every > 1 else "null"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "2", "-i", str(mp4), "-vf", vf,
           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=600, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg {mp4.name}: {r.stderr.decode(errors='replace')[-300:]}")
    n = len(r.stdout) // (w * h * 3)
    if n * w * h * 3 != len(r.stdout):
        raise RuntimeError(f"ffmpeg {mp4.name}: {len(r.stdout)} bytes is not a whole number of {w}x{h} frames")
    return np.frombuffer(r.stdout, dtype=np.uint8).reshape(n, h, w, 3)


def build_one(ep: dict, out: Path, tmp: Path) -> dict:
    import numpy as np  # noqa: PLC0415
    import pyarrow.parquet as pq  # noqa: PLC0415
    import boto3  # noqa: PLC0415
    vlaio = _vlaio()
    s3 = boto3.client("s3", region_name="us-east-1")
    name = shard_name(ep)
    work = tmp / name[:-4]
    work.mkdir(parents=True, exist_ok=True)
    try:
        paths = {}
        for k, f in ep["files"].items():
            paths[k] = work / f"{k}-{Path(f['key']).name}"   # the three videos share a basename
            _download(s3, f["key"], f["sha256"], paths[k])
        cols = ["frame_index", "observation.state_bench", "action_bench"]
        if ep["subset"] == "dagger":
            cols.append("is_correction")
        t = pq.read_table(paths["data"], columns=cols)
        fi = np.asarray(t.column("frame_index").to_pylist(), dtype=np.int64)
        T = len(fi)
        if T != ep["rows"] or not np.array_equal(fi, np.arange(T)):
            raise ValueError(f"{name}: {T} rows / frame_index not 0..T-1 (manifest {ep['rows']})")
        state = np.asarray(t.column("observation.state_bench").to_pylist(), dtype=np.float32)
        action = np.asarray(t.column("action_bench").to_pylist(), dtype=np.float32)
        mask = (np.asarray(t.column("is_correction").to_pylist(), dtype=np.uint8) if ep["subset"] == "dagger"
                else np.ones(T, dtype=np.uint8))
        obs_idx = np.arange(0, T, OBS_EVERY, dtype=np.int32)
        images = {}
        for cam in CAMS:
            fr = decode_frames(paths[cam])
            if len(fr) < len(obs_idx):
                raise ValueError(f"{name}: {cam} has {len(fr)} sampled frames for {len(obs_idx)} observations")
            images[cam] = [vlaio.encode_jpeg(vlaio.resize(fr[i], PX), JPEG_Q) for i in range(len(obs_idx))]
        meta = episode_meta(ep)
        meta["rows"], meta["obs"], meta["target_rows"] = int(T), int(len(obs_idx)), int(mask.sum())
        dest = out / name
        vlaio.write_episode(dest, meta, state, action, images, obs_idx, mask)
        rec = {"sha256": _sha(dest), "bytes": dest.stat().st_size, "meta": {**meta, "format": vlaio.FORMAT,
                                                                             "cams": sorted(images)}}
        d = out / "_done"
        d.mkdir(exist_ok=True)
        tmpj = d / f".{name}.json.tmp"
        tmpj.write_text(json.dumps(rec, sort_keys=True))
        tmpj.replace(d / f"{name}.json")
        return rec
    finally:
        for p in work.glob("*"):
            p.unlink()
        work.rmdir()


def _worker(args):
    ep, out, tmp = args
    t0 = time.time()
    try:
        build_one(ep, Path(out), Path(tmp))
        return ep["id"], None, time.time() - t0
    except Exception as e:  # noqa: BLE001
        return ep["id"], f"{type(e).__name__}: {e}"[:400], time.time() - t0


def run(archive: Path, out: Path, jobs: int, limit: int | None = None) -> int:
    import multiprocessing as mp  # noqa: PLC0415
    arc = json.loads(Path(archive).read_text())
    out.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / (out.name + "-tmp")
    tmp.mkdir(exist_ok=True)
    eps = [e for e in arc["episodes"] if not (out / "_done" / f"{shard_name(e)}.json").exists()]
    eps.sort(key=lambda e: -e["rows"])          # longest first: the pool drains evenly
    if limit:
        eps = eps[:limit]
    print(f"{time.strftime('%H:%M:%S')} {len(arc['episodes'])} kept, {len(eps)} to build, {jobs} workers", flush=True)
    failed = []
    t0 = time.time()
    with mp.get_context("spawn").Pool(jobs, maxtasksperchild=20) as pool:
        for i, (eid, err, dt) in enumerate(pool.imap_unordered(_worker, [(e, str(out), str(tmp)) for e in eps]), 1):
            if err:
                failed.append({"id": eid, "error": err})
                print(f"FAIL {eid}: {err}", flush=True)
            if i % 25 == 0 or i == len(eps):
                print(f"{time.strftime('%H:%M:%S')} {i}/{len(eps)} ({time.time() - t0:.0f} s, {len(failed)} failed)",
                      flush=True)
    (out / "_failed.json").write_text(json.dumps(failed, indent=1))
    print(f"{time.strftime('%H:%M:%S')} done: {len(eps) - len(failed)} built, {len(failed)} failed", flush=True)
    return 1 if failed else 0


# ------------------------------------------------------------------------------------------------ devbox side
def _box(ident: str):
    from stage import box as B  # noqa: PLC0415
    return B, B.resolve(ident)


def _here() -> Path:
    return Path(__file__).resolve().parent.parent


def archive_sha8() -> str:
    from vla import archive as A  # noqa: PLC0415
    return A.file_sha256()[:8]


def launch(ident: str, jobs: int, limit: int | None = None) -> None:
    B, b = _box(ident)
    root = _here()
    sha8 = archive_sha8()
    rc, o, e = B.bash(b, f"mkdir -p ~/{BOX_DIR}/src ~/{BOX_DIR}/out-{sha8}; cat ~/{BOX_DIR}/pid 2>/dev/null; "
                         f"[ -f ~/{BOX_DIR}/pid ] && ps -o args= -p $(cat ~/{BOX_DIR}/pid) || true", 60)
    if "shards.py run" in o:
        raise SystemExit(f"a build is already running on the box:\n{o}")
    for src, dst in ((root / "vla/shards.py", "src/shards.py"), (root / "floor/vlaio.py", "src/vlaio.py"),
                     (root / "vla/archive.json", "src/archive.json")):
        if B.rsync(b, str(src), f"~/{BOX_DIR}/{dst}", 300) != 0:
            raise SystemExit(f"rsync {src} failed")
    lim = f" --limit {int(limit)}" if limit else ""
    script = (f"cd ~/{BOX_DIR} || exit 1\nPYTHONPATH=~/{BOX_DIR}/pydeps:~/{BOX_DIR}/src nohup setsid timeout 7200 "
              f"{BOX_PY} src/shards.py run --archive src/archive.json --out out-{sha8} --jobs {int(jobs)}{lim} "
              f">> run-{sha8}.log 2>&1 < /dev/null & echo $! > ~/{BOX_DIR}/pid; sleep 2; cat ~/{BOX_DIR}/pid")
    rc, o, e = B.bash(b, script, 60)
    print(f"launched on {b.name}: pid {o.strip()} (log ~/{BOX_DIR}/run-{sha8}.log) rc {rc} {e.strip()}")


def status(ident: str) -> str:
    B, b = _box(ident)
    sha8 = archive_sha8()
    rc, o, e = B.bash(b, f"cd ~/{BOX_DIR}; p=$(cat pid 2>/dev/null); echo pid $p; ps -o etime=,args= -p $p 2>/dev/null "
                         f"| cut -c1-120; ls out-{sha8}/_done 2>/dev/null | wc -l; du -sh out-{sha8} 2>/dev/null; "
                         f"tail -n 5 run-{sha8}.log 2>/dev/null", 60)
    return o


def stop(ident: str) -> None:
    B, b = _box(ident)
    rc, o, e = B.bash(b, f"p=$(cat ~/{BOX_DIR}/pid 2>/dev/null); a=$(ps -o args= -p $p 2>/dev/null); "
                         f"case \"$a\" in *'shards.py run'*) kill -TERM -- -$p 2>/dev/null || kill -TERM $p; "
                         f"echo stopped $p;; *) echo 'no build of ours running';; esac", 60)
    print(o.strip())


def build_index(dest: Path, archive_sha: str) -> dict:
    """index.json from the fetched `_done/*.json` records, each file re-hashed here (a mismatch raises)."""
    files, counts = {}, {"episodes": 0, "holdback": 0, "train": 0, "bytes": 0, "rows": 0, "obs": 0}
    for j in sorted((dest / "_done").glob("*.npz.json")):
        rec = json.loads(j.read_text())
        name = j.name[:-5]
        p = dest / name
        got = _sha(p)
        if got != rec["sha256"] or p.stat().st_size != rec["bytes"]:
            raise ValueError(f"{name}: sha256/size differ from the box's record")
        files[name] = rec
        counts["episodes"] += 1
        counts["holdback" if rec["meta"].get("holdback") else "train"] += 1
        counts["bytes"] += rec["bytes"]
        counts["rows"] += int(rec["meta"].get("rows") or 0)
        counts["obs"] += int(rec["meta"].get("obs") or 0)
    return {"schema": INDEX_SCHEMA, "archive_sha256": archive_sha, "format": "jh-vla-episode/1", "px": PX,
            "obs_every": OBS_EVERY, "hz": HZ, "jpeg_quality": JPEG_Q, "cams": list(CAMS), "counts": counts,
            "files": files}


def fetch(ident: str) -> Path:
    from vla import archive as A  # noqa: PLC0415
    B, b = _box(ident)
    sha = A.file_sha256()
    dest = SHARDS_ROOT / f"archive-{sha[:8]}"
    dest.mkdir(parents=True, exist_ok=True)
    rc = B.rsync(b, f"~/{BOX_DIR}/out-{sha[:8]}/", str(dest) + "/", 3600, down=True,
                 extra=["--exclude", ".*.tmp", "--exclude", "_failed.json"])
    if rc != 0:
        raise SystemExit(f"rsync down failed ({rc})")
    idx = build_index(dest, sha)
    want = {shard_name(e) for e in A.load()["episodes"]}
    missing = sorted(want - set(idx["files"]))
    extra = sorted(set(idx["files"]) - want)
    if extra:
        raise SystemExit(f"files not in the archive manifest: {extra[:3]}")
    tmp = dest / ".index.json.tmp"
    tmp.write_text(json.dumps(idx, sort_keys=True, indent=1))
    if missing:
        print(f"{len(missing)} episodes missing (index not written): {missing[:5]}")
        tmp.unlink()
        return dest
    tmp.replace(dest / "index.json")
    print(f"{dest}/index.json: {idx['counts']}")
    return dest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vla.shards")
    ap.add_argument("cmd", choices=("run", "launch", "status", "fetch", "stop"))
    ap.add_argument("--box", default=BOX_ID)
    ap.add_argument("--archive")
    ap.add_argument("--out")
    ap.add_argument("--jobs", type=int, default=20)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return run(Path(a.archive), Path(a.out), a.jobs, a.limit)
    if a.cmd == "launch":
        launch(a.box, a.jobs, a.limit)
    elif a.cmd == "status":
        print(status(a.box))
    elif a.cmd == "fetch":
        fetch(a.box)
    else:
        stop(a.box)
    return 0


if __name__ == "__main__":
    sys.exit(main())
