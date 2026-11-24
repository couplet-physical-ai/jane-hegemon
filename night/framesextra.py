"""Frames from other lab stations for Jane's night (lineage 4+, exam `night.frames_extra`, D68).

Jane's hand checker (her r1 L1 checker: frozen ImageNet ResNet-18 + a logistic head) is fit at night from her own shift
logs, which all come from one bench. With the exam key

    "night": {..., "gpu_train": {...}, "frames_extra": {"set": "<64-hex manifest sha256>", "labels": ["hand"],
                                                       "max_frames": 4000}}

the night workspace also gets `stations/`: frame triples of the multi-scene train-only set (data/multiscene: the lab
bench under the lab's dressing and the dropped first-time tasks' rooms), each with the ground-truth answers named in
`labels`, in floor words only ("frames from other lab stations"):

    stations/README.md                      what the folder is (floor words)
    stations/labels.jsonl                   {"station": "st-07", "visit": "v3a9c01d2", "top": "st-07/v3a9c01d2/00012_top.jpg",
                                             "wrist_l": ..., "wrist_r": ..., "room": "kitchen", "hand": "yes"}
    stations/st-NN/vXXXXXXXX/<k>_<cam>.jpg  the pictures (metadata stripped by the Veil writer)

Station ids are a fixed relabelling of the set's sources (never a task id, a seed, a condition or a scenario); a visit
id is a hash of the episode; the frame index is the set's. Rooms are the task ledger's scene types. No dev, guard,
held-out or first-time material can be in the set (data/multiscene/leak.py, re-run here: files by sha256, pools
re-read; rows of a task that left the dropped pool, and P4a rows of a condition the exam cut (D106), are left out and
counted in the record's `left_out`), and a station frame can only reach a GPU job through
night/trainset.py's `stations` area, which accepts exactly this morning's station files.

Without the key nothing here runs and the night is byte-identical.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

KEY_FIELDS = ("set", "labels", "max_frames", "max_room_share")
LABELS = ("hand", "where", "placed", "upright")
DEFAULTS = {"labels": ["hand"], "max_frames": 4000, "max_room_share": 0.5}
AREA = "stations"
CAMS = ("top", "wrist_l", "wrist_r")


def check_key(key) -> dict:
    """The exam's night.frames_extra, normalised, or ValueError."""
    if not isinstance(key, dict):
        raise ValueError("night.frames_extra: want an object")
    bad = sorted(set(key) - set(KEY_FIELDS))
    if bad:
        raise ValueError(f"night.frames_extra: unknown fields {bad}")
    sha = key.get("set")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("night.frames_extra.set: want the set's manifest sha256 (64 hex; data/multiscene)")
    labels = key.get("labels", DEFAULTS["labels"])
    if not isinstance(labels, list) or not labels or any(x not in LABELS for x in labels) or len(set(labels)) != len(labels):
        raise ValueError(f"night.frames_extra.labels: want a non-empty list of {list(LABELS)}")
    mf = key.get("max_frames", DEFAULTS["max_frames"])
    if not isinstance(mf, int) or isinstance(mf, bool) or not 100 <= mf <= 20000:
        raise ValueError("night.frames_extra.max_frames: want an integer in [100, 20000]")
    ms = key.get("max_room_share", DEFAULTS["max_room_share"])
    if not isinstance(ms, (int, float)) or isinstance(ms, bool) or not 0.05 <= float(ms) <= 0.5:
        raise ValueError("night.frames_extra.max_room_share: want a number in [0.05, 0.5]")
    return {"set": sha, "labels": list(labels), "max_frames": int(mf), "max_room_share": float(ms)}


def key_of(rule: dict | None) -> dict | None:
    k = (rule or {}).get("frames_extra")
    return check_key(k) if k is not None else None


def station_ids(rows: list[dict]) -> dict:
    """task -> "st-NN": numbered by the hash of the task id (stable, says nothing about the task)."""
    tasks = sorted({r["task"] for r in rows}, key=lambda t: hashlib.sha256(f"station\0{t}".encode()).hexdigest())
    return {t: f"st-{i + 1:02d}" for i, t in enumerate(tasks)}


def visit_id(episode: str) -> str:
    return "v" + hashlib.sha256(f"visit\0{episode}".encode()).hexdigest()[:8]


def pick(rows: list[dict], key: dict, seed: int = 0) -> list[dict]:
    """Rows with every wanted label, cut so no room holds more than max_room_share, then at most max_frames spread
    evenly over the visits (episodes). Deterministic."""
    import random

    from night import diversity as DV
    want = [r for r in rows if all((r.get("labels") or {}).get(q) is not None for q in key["labels"])]
    want.sort(key=lambda r: r["id"])
    want = DV.rebalance(want, "scene", key["max_room_share"], rng=random.Random(seed))
    if len(want) > key["max_frames"]:
        by: dict = {}
        for r in want:
            by.setdefault(r["episode"], []).append(r)
        out, i = [], 0
        eps = sorted(by)
        while len(out) < key["max_frames"]:
            took = False
            for e in eps:
                if i < len(by[e]) and len(out) < key["max_frames"]:
                    out.append(by[e][i])
                    took = True
            if not took:
                break
            i += 1
        want = sorted(out, key=lambda r: r["id"])
    return want


def populate(writer, key: dict, exam: dict, set_dir: Path | None = None) -> dict:
    """Write stations/ through the Veil writer (`writer`: veil.logs.VeilWriter over the workspace). -> a record
    {"set", "rows", "frames", "stations", "rooms", "left_out", "files": {rel: sha256}} (the files as written, for the
    morning snapshot). Raises data.multiscene.leak.LeakError when the set fails its checks."""
    from data.multiscene import build as MB
    from data.multiscene import leak as ML
    d = Path(set_dir) if set_dir is not None else MB.find_set(key["set"])
    if MB.set_sha(d) != key["set"]:
        raise ML.LeakError(f"{d}: not the exam's set {key['set'][:16]}")
    man, rows = MB.load_set(d)
    rows, gone = ML.admitted_rows(rows, exam)
    rows = pick(rows, key)
    st = station_ids(rows)
    files, labels = {}, []
    for r in rows:
        vdir = f"{st[r['task']]}/{visit_id(r['episode'])}"
        ent = {"station": st[r["task"]], "visit": visit_id(r["episode"]), "room": r.get("scene")}
        for cam in CAMS:
            rel = f"{vdir}/{int(r['k']):05d}_{cam}.jpg"
            p = writer.jpeg(f"{AREA}/{rel}", (d / r["frames"][cam]).read_bytes())
            if p is None:
                raise ML.LeakError(f"{AREA}/{rel}: refused by the Veil writer")
            files[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            ent[cam] = rel
        for q in key["labels"]:
            ent[q] = r["labels"][q]
        labels.append(ent)
    p = writer.jsonl(f"{AREA}/labels.jsonl", labels)
    files["labels.jsonl"] = hashlib.sha256(p.read_bytes()).hexdigest()
    p = writer.text(f"{AREA}/README.md", readme_area(key, len(labels), len(st), Counter(x["room"] for x in labels)))
    files["README.md"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return {"set": key["set"], "rows": len(rows), "frames": 3 * len(rows), "stations": len(st),
            "rooms": dict(sorted(Counter(x["room"] for x in labels).items())), "left_out": gone,
            "labels": list(key["labels"]), "files": dict(sorted(files.items()))}


ANSWERS = {"hand": "`hand`: yes when a person's hand or arm is in the work area in the top picture, no when none is",
           "where": "`where`: where the item is (gripper, source, target, bench, unseen)",
           "placed": "`placed`: yes when the item rests at its destination",
           "upright": "`upright`: yes when the item stands upright"}


def readme_area(key: dict, n: int, n_st: int, rooms: Counter) -> str:
    lines = "\n".join(f"- {ANSWERS[q]}." for q in key["labels"])
    return f"""# Frames from other lab stations

{n} picture triples (top, left wrist, right wrist) from {n_st} other stations the robots work at, in
{len(rooms)} kinds of rooms, each labelled. `labels.jsonl` has one line per triple: the station, the visit,
the room, the three pictures and the answers:

{lines}

They are here so the models you fit at night see more than one bench. No room holds more than half of them. They are
not your shifts: they never appear in `shiftlogs/` and the rehearsals never replay them.
"""


def readme(key: dict) -> str:
    """The workspace README's paragraph (only with the key)."""
    return f"""
## Frames from other lab stations

- `stations/` holds picture triples from other stations and rooms of the lab, each with the answer to
  {', '.join('`' + q + '`' for q in key['labels'])} (`stations/README.md`, `stations/labels.jsonl`).
  A `train` job reads them at `/work/stations` (read-only), like `/work/shiftlogs`. Fit your checkers on your shifts
  and these together, and check them on stations they were not fit on.
"""


def snapshot_entry(rec: dict) -> dict:
    """What night/trainset.py's snapshot keeps about stations/: {rel: sha256} of every file written."""
    return {"set": rec["set"], "files": dict(rec["files"])}
