"""The hand skill's archive with the multi-scene set's teacher episodes (D68): vla/archive-ms.json and its shards.

    python3 -m data.multiscene.vla --set ROOT/sets/<sha16> [--out vla/archive-ms.json] [--shards-root DIR]

vla/archive-ms.json = vla/archive.json (the audited archive, every byte of its episodes unchanged) plus one episode per
successful first-time-task episode of the set (the kit's scripted routine, every branch on: the teacher), id
`ms-<task>-<condition>-s<seed>`, subset "multiscene", source "archive", the work order as the instruction, the ledger's
verbs / objects / scene / lighting, holdback by sha256(scenario#seed) % 7 == 0 (the offline eval, never trained on).
Its sha256 is what an exam pins in `vla.archive.manifest_sha256` to opt in; vla/job.py finds the file by that sha.
The shards dir /data/jane-hegemon/vla/shards/archive-<sha8>/ links every shard of the audited archive's dir and adds
the set's episode files (floor/vlaio format, meta source "archive" + archive_id), with an index.json for the new sha.
Dressed P4a episodes stay out: the audited archive already holds the lab bench.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

from . import REPO
from . import build as MB
from . import leak as L

SHARDS_ROOT = Path(os.environ.get("JH_VLA_SHARDS", "/data/jane-hegemon/vla/shards"))
ARCHIVE = REPO / "vla" / "archive.json"
OUT = REPO / "vla" / "archive-ms.json"
HOLDBACK_MOD = 7


def holdback(scenario: str, seed: int) -> bool:
    return int(hashlib.sha256(f"{scenario}#{seed}".encode()).hexdigest()[:8], 16) % HOLDBACK_MOD == 0


def entries(set_dir: Path, exam: dict) -> list[dict]:
    """The set's teacher episodes as archive entries (admitted rows' tasks only; pools re-read)."""
    man, rows = MB.load_set(set_dir)
    kit = L.sources()["kit"]
    by_ep = {}
    for r in rows:
        by_ep.setdefault(r["episode"], r)
    out = []
    for e in man["episodes"]:
        v = e.get("vla")
        if not v or e["task"] == "P4a" or e["task"] not in kit:
            continue
        why = L.row_problem(e["task"], e["scenario"], int(e["seed"]), exam, kit)
        if why:
            raise L.LeakError(why)
        r = by_ep.get(e["episode"]) or {}
        f = man["files"][v["file"]]
        out.append({"id": v["archive_id"], "task": e["task"], "seed": int(e["seed"]), "condition": r.get("condition"),
                    "subset": "multiscene", "source": "multiscene", "split_src": "train", "holdback":
                    holdback(e["scenario"], int(e["seed"])), "instruction": r.get("work_order"),
                    "verbs": list(r.get("verbs") or []), "objects": list(r.get("objects") or []),
                    "scene": r.get("scene"), "lighting": r.get("lighting"), "rows": int(v["rows"]),
                    "frames": int(v["rows"]), "files": {"episode": {"key": f"{Path(set_dir).name}/{v['file']}",
                                                                     "sha256": f["sha256"]}}})
    return sorted(out, key=lambda x: x["id"])


def build(set_dir: Path, exam: dict, out: Path = OUT, shards_root: Path = SHARDS_ROOT) -> dict:
    from floor import vlaio  # noqa: PLC0415

    base = json.loads(ARCHIVE.read_text())
    base_sha = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    eps = entries(Path(set_dir), exam)
    if not eps:
        raise L.LeakError("no teacher episodes in the set")
    arc = copy.deepcopy(base)
    arc["doc"] = (base["doc"] + " archive-ms: the audited archive (vla/archive.json, every episode unchanged) plus the "
                  "multi-scene set's teacher episodes (data/multiscene, D68; train-only, re-checked by its leak rules).")
    arc["multiscene"] = {"set": MB.set_sha(Path(set_dir)), "base_archive_sha256": base_sha, "episodes": len(eps),
                         "holdback": sum(1 for e in eps if e["holdback"]), "holdback_rule": "sha256(scenario#seed) % 7",
                         "s3": MB.S3_PREFIX}
    arc["episodes"] = list(base["episodes"]) + eps
    text = json.dumps(arc, indent=1, sort_keys=True) + "\n"
    Path(out).write_text(text)
    sha = hashlib.sha256(text.encode()).hexdigest()
    # shards: link the audited archive's, add ours
    src = shards_root / f"archive-{base_sha[:8]}"
    dst = shards_root / f"archive-{sha[:8]}"
    idx0 = json.loads((src / "index.json").read_text())
    tmp = shards_root / f".archive-{sha[:8]}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    files = {}
    for name, ent in idx0["files"].items():
        os.link(src / name, tmp / name)
        files[name] = ent
    for e in eps:
        rel = e["files"]["episode"]["key"].split("/", 1)[1]
        ep = vlaio.read_episode(Path(set_dir) / rel)
        meta = dict(ep["meta"])
        meta.update(source="archive", archive_id=e["id"], holdback=e["holdback"], subset="multiscene", origin=e["id"],
                    scenario=f"archive/multiscene/{e['task']}", verbs=e["verbs"], objects=e["objects"],
                    condition=e["condition"], success=True, obs_every=None)
        imgs = {c: [vlaio.jpeg_bytes(ep, c, i) for i in range(len(ep["obs_idx"]))] for c in ep["cams"]}
        name = e["id"] + ".npz"
        p = vlaio.write_episode(tmp / name, meta, ep["state"], ep["action"], imgs, list(ep["obs_idx"]))
        files[name] = {"sha256": MB.sha256_file(p), "bytes": p.stat().st_size, "meta": meta}
    counts = dict(idx0.get("counts") or {})
    counts.update(episodes=len(files), multiscene=len(eps),
                  holdback=sum(1 for f in files.values() if (f.get("meta") or {}).get("holdback")))
    idx = {**{k: v for k, v in idx0.items() if k != "files"}, "archive_sha256": sha, "counts": counts,
           "files": dict(sorted(files.items()))}
    (tmp / "index.json").write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    if dst.exists():
        shutil.rmtree(dst)
    tmp.rename(dst)
    return {"archive": str(out), "archive_sha256": sha, "episodes_added": len(eps),
            "holdback_added": sum(1 for e in eps if e["holdback"]), "shards": str(dst)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.vla")
    ap.add_argument("--set", required=True)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--exam", default=str(REPO / "pack" / "exams" / "lineage-4.json"))
    ap.add_argument("--shards-root", default=str(SHARDS_ROOT))
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    print(json.dumps(build(Path(a.set), exam, Path(a.out), Path(a.shards_root)), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
