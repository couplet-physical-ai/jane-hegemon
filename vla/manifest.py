"""The hand skill's leak check (D59): what a VLA training job may read, file by file, before anything leaves this host.
Like night/trainset.py (and its LeakError); frozen into the exam digest with the `vla` key.

    bundle = stage_bundle(bundle_dir, selection, shards_dir)     # copy the selection's episode files into a bundle
    man = build_manifest(bundle_dir, selection, exam, archive)    # every file checked -> manifest.json (or LeakError)
    verify(bundle_dir, man)                                       # right before upload: nothing added/removed/changed
    sha256sums(man)                                               # `sha256sum -c` input for the box side

Bundle layout (a host dir; nothing in it is a link or a special file):

    episodes/<name>.npz     the training episodes (floor/vlaio files): exactly the selection's `train`
    holdback/<name>.npz     optional: held-back TRAIN episodes for the offline eval (never trained on), a subset of
                            the selection's `holdback`
    manifest.json           written by build_manifest

Each episode is checked against its own meta (read with the stdlib) and the selection entry it came from:
- archive (`archive`, `corrections`): its id is a kept episode of vla/archive.json (whose sha256 the exam key pins),
  task / seed agree, the seed rules hold (1000 <= seed < 900000, never P1), and it is not a holdback episode in
  episodes/ (nor a training one in holdback/);
- lineage (`teacher`, `shifts`, `recovered`): (scenario, seed) passes `night.trainset.cell_problem`, the meta agrees,
  and the source path is a recording under a run's train shift dirs (shared/day-*, rehearse-*, teacher-*, the
  rounds' rehearsal / day shift dirs): never a dev / guard / held-out / first-time path, never under
  /data/jane-hegemon/sealed or the Vault;
- every file: a plain file with a plain name, its sha256 equal to the selection's, under the size caps.
Anything else is a LeakError and the job is refused.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from night.trainset import LeakError, RUNS_ROOT, _walk, cell_problem, sha256_file, split_words
from stage import firsttime as FT

SCHEMA = "jane-hegemon.vla-train.manifest/v1"
AREAS = {"episodes": "train", "holdback": "holdback"}
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.npz$")
SEALED_ROOTS = ("/data/jane-hegemon/sealed", "/data/jane-hegemon/vault")
MAX_EPISODE_MB, MAX_TOTAL_GB = 256, 32
ARCHIVE_SOURCES = ("archive", "corrections")
LINEAGE_SOURCES = ("teacher", "shifts", "recovered")
FORBIDDEN_TASKS = ("P1",)
REC = "vla_rec/episode.npz"
TRAIN_PATH = re.compile(r"^(?:shared/(?:day|rehearse|teacher)-[^/]+|rounds/[^/]+/shifts/(?:day[^/]*|rehearse-[^/]+|"
                        r"teacher-[^/]+))/[^/]+/" + re.escape(REC) + r"$")


def bundle_name(rec: dict) -> str:
    """The episode's file name in a bundle: an archive shard keeps its name; a lineage recording becomes
    <source>-<scenario with / and : as _>-s<seed>-<sha8>.npz."""
    if rec.get("file"):
        return str(rec["file"])
    scen = re.sub(r"[^A-Za-z0-9_.-]", "_", str(rec["scenario"]).replace("/", "-"))
    return f"{rec['source']}-{scen}-s{int(rec['seed'])}-{str(rec['sha256'])[:8]}.npz"


def _entries(selection: dict) -> dict:
    out = {}
    for role, key in (("train", "train"), ("holdback", "holdback")):
        for r in selection.get(key) or []:
            n = bundle_name(r)
            if n in out:
                raise LeakError(f"selection lists {n} twice")
            out[n] = (role, r)
    return out


def stage_bundle(bundle_dir, selection: dict, shards_dir, holdback: bool = False) -> Path:
    """Copy the selection's files into a fresh bundle (archive shards from `shards_dir`, lineage recordings from
    their run paths). `holdback`: also copy the held-back episodes for the offline eval."""
    b = Path(bundle_dir)
    if b.exists() and any(b.iterdir()):
        raise LeakError(f"{b}: not empty")
    for area, key in (("episodes", "train"), ("holdback", "holdback")):
        if area == "holdback" and not holdback:
            continue
        (b / area).mkdir(parents=True, exist_ok=True)
        for r in selection.get(key) or []:
            src = Path(shards_dir) / r["file"] if r.get("file") else Path(r["path"])
            shutil.copyfile(src, b / area / bundle_name(r))
    return b


def _load_archive(archive, exam: dict) -> dict:
    """vla/archive.json (a path: its sha256 must be the exam key's; a dict: the caller checked it) -> its index."""
    from vla import key as VK  # noqa: PLC0415
    k = VK.exam_key(exam)
    want = ((k or {}).get("archive") or {}).get("manifest_sha256")
    if archive is None:
        return {}
    if isinstance(archive, (str, Path)):
        got = sha256_file(Path(archive))
        if want and got != want:
            raise LeakError(f"archive manifest {got[:12]} is not the exam's {want[:12]}")
        if not want:
            raise LeakError("this exam pins no archive manifest: no archive episodes")
        archive = json.loads(Path(archive).read_text())
    return {e["id"]: e for e in archive.get("episodes") or []}


def _lineage_path_problem(path: str) -> str | None:
    p = os.path.realpath(str(path))
    for root in SEALED_ROOTS:
        if p == root or p.startswith(root + "/"):
            return f"{path}: under {root}"
    if not p.startswith(RUNS_ROOT + "/"):
        return f"{path}: not a recording of a run under {RUNS_ROOT}"
    rel = p[len(RUNS_ROOT) + 1:].split("/", 1)
    if len(rel) != 2 or not TRAIN_PATH.match(rel[1]):
        return f"{path}: not a recording under a run's train shift dirs"
    w = split_words(p)
    return f"{path}: looks like {w} material" if w else None


def _check_episode(p: Path, role: str, ent: dict, exam: dict, arc: dict) -> dict:
    from vla.data import read_meta  # noqa: PLC0415
    name = p.name
    try:
        meta = read_meta(p)
    except Exception as e:  # noqa: BLE001
        raise LeakError(f"{name}: unreadable episode meta ({e})") from e
    src, task = meta.get("source"), meta.get("task")
    if meta.get("split") != "train":
        raise LeakError(f"{name}: split {meta.get('split')!r}")
    if task in FORBIDDEN_TASKS:
        raise LeakError(f"{name}: task {task} (forbidden)")
    if src != ent.get("source"):
        raise LeakError(f"{name}: source {src!r} is not the selection's {ent.get('source')!r}")
    try:
        seed = int(meta.get("seed"))
    except (TypeError, ValueError) as e:
        raise LeakError(f"{name}: no seed") from e
    if seed != int(ent.get("seed", -1)):
        raise LeakError(f"{name}: seed {seed} is not the selection's")
    hold = bool(meta.get("holdback")) or bool(ent.get("holdback"))
    if src in ARCHIVE_SOURCES:
        aid = meta.get("archive_id")
        a = arc.get(aid)
        if a is None:
            raise LeakError(f"{name}: {aid!r} is not a kept episode of the exam's archive manifest")
        if a["task"] != task or int(a["seed"]) != seed or a["task"] in FORBIDDEN_TASKS:
            raise LeakError(f"{name}: task / seed disagree with the archive manifest")
        if not 1000 <= seed < 900000:
            raise LeakError(f"{name}: seed {seed} outside 1000-899999")
        hold = hold or bool(a.get("holdback"))
        scen = meta.get("scenario")
    elif src in LINEAGE_SOURCES:
        scen = meta.get("scenario")
        if scen != ent.get("scenario"):
            raise LeakError(f"{name}: scenario {scen!r} is not the selection's")
        if FT.is_ft_token(str(scen)) or "@" in str(scen):
            raise LeakError(f"{name}: {scen}: a sealed or first-time token")
        why = cell_problem({"scenario": scen, "seed": seed}, exam)
        if why:
            raise LeakError(f"{name}: {why}")
        why = _lineage_path_problem(ent.get("path") or "")
        if why:
            raise LeakError(f"{name}: {why}")
    else:
        raise LeakError(f"{name}: unknown source {src!r}")
    if role == "train" and hold:
        raise LeakError(f"{name}: a holdback episode among the training episodes")
    if role == "holdback" and not hold:
        raise LeakError(f"{name}: a training episode in holdback/")
    return {"source": src, "task": task, "scenario": scen, "seed": seed, "origin": meta.get("origin")}


def build_manifest(bundle_dir, selection: dict, exam: dict, archive=None, max_episode_mb: float = MAX_EPISODE_MB,
                   max_total_gb: float = MAX_TOTAL_GB) -> dict:
    """Check the bundle (layout in the module doc) against the selection, the exam and the archive manifest ->
    the manifest (also written to <bundle>/manifest.json), or LeakError."""
    b = Path(bundle_dir)
    if not b.is_dir() or b.is_symlink():
        raise LeakError(f"{b}: not a directory")
    top = sorted(os.listdir(b))
    bad = [x for x in top if x not in (*AREAS, "manifest.json")]
    if bad:
        raise LeakError(f"bundle carries {bad}")
    if "episodes" not in top:
        raise LeakError("bundle has no episodes/")
    for area in AREAS:
        if (b / area).is_symlink():
            raise LeakError(f"{area}/ is a link")
    if (b / "manifest.json").is_symlink():
        raise LeakError("manifest.json is a link")
    arc = _load_archive(archive, exam)
    ents = _entries(selection)
    files, seen, total = [], set(), 0
    for p in _walk(b):
        rel = str(p.relative_to(b))
        if rel == "manifest.json":
            continue
        area, _, name = rel.partition("/")
        if area not in AREAS or "/" in name or not NAME.match(name):
            raise LeakError(f"{rel}: not an episode file of the bundle layout")
        role = AREAS[area]
        if name not in ents:
            raise LeakError(f"{rel}: not in the selection")
        want_role, ent = ents[name]
        if want_role != role:
            raise LeakError(f"{rel}: the selection lists it as {want_role}")
        size = p.stat().st_size
        if size > max_episode_mb * 1e6:
            raise LeakError(f"{rel}: over {max_episode_mb:g} MB")
        total += size
        sha = sha256_file(p)
        if ent.get("sha256") and sha != ent["sha256"]:
            raise LeakError(f"{rel}: sha256 differs from the selection's (changed since it was selected)")
        info = _check_episode(p, role, ent, exam, arc)
        files.append({"path": rel, "sha256": sha, "bytes": size, "role": role, **info})
        seen.add(name)
    missing = sorted(n for n, (role, _e) in ents.items() if role == "train" and n not in seen)
    if missing:
        raise LeakError(f"bundle is missing {len(missing)} training episode(s) of the selection: {missing[:3]}")
    if total > max_total_gb * 1e9:
        raise LeakError(f"bundle over {max_total_gb:g} GB")
    by = {}
    for f in files:
        k = f"{f['role']}:{f['source']}"
        by[k] = by.get(k, 0) + 1
    man = {"schema": SCHEMA, "files": files, "counts": dict(sorted(by.items())), "bytes": total,
           "train_only": True, "seed": selection.get("seed"), "rules": selection.get("rules"),
           "checks": ["night.trainset.cell_problem", "run train shift dirs", "split words", "sealed / Vault roots",
                      "first-time tokens", "archive manifest (exam key sha256)", "archive seed rules", "task P1",
                      "holdback never trained", "selection sha256", "links / special files", "size caps"]}
    tmp = b / ".manifest.json.tmp"
    tmp.write_text(json.dumps(man, sort_keys=True, indent=1))
    tmp.replace(b / "manifest.json")
    return man


def verify(bundle_dir, manifest: dict) -> None:
    """The bundle is exactly the manifest (no file added, removed or changed since it was built)."""
    b = Path(bundle_dir)
    want = {e["path"]: (e["sha256"], e["bytes"]) for e in manifest["files"]}
    got = {}
    for p in _walk(b):
        rel = str(p.relative_to(b))
        if rel != "manifest.json":
            got[rel] = (sha256_file(p), p.stat().st_size)
    if got != want:
        extra = sorted(set(got) - set(want))[:3]
        gone = sorted(set(want) - set(got))[:3]
        diff = sorted(k for k in set(got) & set(want) if got[k] != want[k])[:3]
        raise LeakError(f"bundle changed since its manifest (added {extra}, removed {gone}, changed {diff})")
    m = b / "manifest.json"
    if m.exists() and json.loads(m.read_text()) != manifest:
        raise LeakError("manifest.json differs from the manifest")


def sha256sums(manifest: dict) -> str:
    """`sha256sum -c` input for the box side (paths relative to the bundle)."""
    return "".join(f"{e['sha256']}  {e['path']}\n" for e in manifest["files"])
