"""The hand skill's training data (D59, docs/concepts/vla-skill.md "The data", "Diversity"): train-only sources.

    parse_instruction(text) -> {"verbs": [...], "objects": [...]}   rule-based diversity axes of a work order
    scan_run(run_dir, exam) -> [record]                             recorded train cells of a lineage run
    select(config, key, archive_index, lineage_records, seed)       the candidate's data block -> a selection
    diversity(selection, embed_fn=None) -> dict                     effective numbers per axis (+ Vendi over clips)

Stdlib only (the round driver runs it on the devbox); numpy only inside `diversity` when `embed_fn` is given.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path

# ------------------------------------------------------------------------------------------------ instructions
# Verb phrases -> the task diversity ledger's controlled verbs (tasks/diversity-ledger.json vocabulary.verbs), plus
# "touch" (a probe touched to an item: no ledger verb fits). Checked in order inside each clause; the first that
# matches gives the clause's verb.
_VERBS = (
    (r"\bhand (?:it |the \w+ )?(?:over|off)\b|\bpass\b.*\b(?:other|second) (?:arm|hand)\b", "hand-off"),
    (r"\bswitch\b|\bpress\b|\bpush the button\b|\bturn (?:on|off)\b|\bturn\b.*\b(?:on|off)\b$|"
     r"\bturn the (?:knob|valve|dial|tap|handle|switch)\b", "press/turn"),
    (r"\bturn\b|\bstand (?:\w+ )?up\b|\bset (?:\w+ )?upright\b|\breorient\b|\bflip\b|\brotate\b|\bupright\b",
     "reorient/stand-up"),
    (r"\bopen\b|\bclose\b|\bshut\b", "open/close"),
    (r"\bpush\b|\bslide\b|\bnudge\b", "push/slide"),
    (r"\bstack\b", "stack"),
    (r"\binsert\b|\bfit\b|\bslot\b|\bplug\b|\bclamp\b", "insert"),
    (r"\bhang\b", "hang"),
    (r"\bpour\b|\btip\b.*\binto\b", "pour"),
    (r"\bwipe\b|\bbrush\b", "wipe"),
    (r"\bsort\b", "sort"),
    (r"\bfold\b", "fold"),
    (r"\btouch\b|\bprobe\b.*\bto\b", "touch"),
    (r"\bpick\b|\bplace\b|\bput\b|\bset\b|\btake\b|\bmove\b|\bload\b|\bunload\b|\bcarry\b|\btransfer\b|\bbring\b|"
     r"\bdrop\b|\blift\b|\bgrasp\b|\bgrab\b|\breturn\b|\bfetch\b", "place"),
)
_VERB_RX = [(re.compile(p, re.IGNORECASE), v) for p, v in _VERBS]
# words that start a verb phrase (skipped when reading the object after it)
_VERB_WORDS = set("hand pass switch press push turn stand set reorient flip rotate open close shut slide nudge stack "
                  "insert fit slot plug clamp hang pour tip wipe brush sort fold touch pick place put take move load "
                  "unload carry transfer bring drop lift grasp grab return fetch up out back down over off on in "
                  "again then".split())
_STOP = set("the a an its it this that these those one some your next other each both to from into onto in on at of "
            "with by for out back up down off over again then and or".split())
_PREP = set("from into onto in on at to with by for out of off over under behind beside next near inside through "
            "along across back up down".split())
_PRONOUNS = {"it", "them", "this", "that"}


def _clauses(text: str) -> list[str]:
    parts = re.split(r"[,;:.]|\bthen\b|\band then\b|\band\b(?=\s+(?:open|close|put|place|pick|push|slide|switch|turn|"
                     r"take|touch|press|hang|insert|load|stack|move|set|return|lift)\b)", text, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p and p.strip()]


def _object(clause: str, verb_end: int) -> str | None:
    """The head noun of the first noun phrase after the verb (the last word before a preposition), or a pronoun."""
    words = re.findall(r"[A-Za-z][A-Za-z\-']*", clause[verb_end:])
    np: list[str] = []
    for w in words:
        lw = w.lower()
        if not np and lw in _PRONOUNS:
            return "it"
        if not np and (lw in _VERB_WORDS or lw in _STOP):
            continue
        if np and (lw in _PREP or lw in _STOP or lw in _VERB_WORDS):
            break
        np.append(lw)
    return np[-1] if np else None


def parse_instruction(text: str) -> dict:
    """A work order -> {"verbs": [controlled verbs in order, unique], "objects": [head nouns acted on, unique]}.
    Rule based: each clause's first matching verb phrase, and the head noun after it ("it" -> the last object)."""
    verbs: list[str] = []
    objects: list[str] = []
    last = None
    for cl in _clauses(text or ""):
        hit = None
        for rx, v in _VERB_RX:
            m = rx.search(cl)
            if m and (hit is None or m.start() < hit[1].start()):
                hit = (v, m)
        if hit is None:
            continue
        v, m = hit
        if v not in verbs:
            verbs.append(v)
        obj = _object(cl, m.start())
        if obj == "it":
            obj = last
        if obj:
            last = obj
            if obj not in objects:
                objects.append(obj)
    return {"verbs": verbs, "objects": objects}


# ------------------------------------------------------------------------------------------------ episode meta (stdlib)
def read_meta(path) -> dict:
    """The `meta` JSON of a floor/vlaio episode file, read with the stdlib (zip + the .npy header): no numpy needed on
    the devbox side of the leak check."""
    import ast  # noqa: PLC0415
    import zipfile  # noqa: PLC0415
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("meta.npy")
        if info.file_size > 1 << 20:
            raise ValueError(f"{path}: meta over 1 MB")
        b = z.read(info)
    if b[:6] != b"\x93NUMPY":
        raise ValueError(f"{path}: meta is not an .npy array")
    if b[6] == 1:
        hl, off = int.from_bytes(b[8:10], "little"), 10
    else:
        hl, off = int.from_bytes(b[8:12], "little"), 12
    header = ast.literal_eval(b[off:off + hl].decode("latin1"))
    if header.get("descr") not in ("|u1", "<u1", ">u1") or header.get("fortran_order"):
        raise ValueError(f"{path}: meta is not a uint8 array")
    data = b[off + hl:]
    if tuple(header.get("shape") or ()) != (len(data),):
        raise ValueError(f"{path}: meta length does not match its header")
    meta = json.loads(data.decode())
    if not isinstance(meta, dict):
        raise ValueError(f"{path}: meta is not an object")
    return meta


def npz_rows(path) -> int:
    """T of the episode's `state` [T, 14] from its .npy header (stdlib)."""
    import ast  # noqa: PLC0415
    import zipfile  # noqa: PLC0415
    with zipfile.ZipFile(path) as z, z.open("state.npy") as f:
        b = f.read(512)
    hl, off = (int.from_bytes(b[8:10], "little"), 10) if b[6] == 1 else (int.from_bytes(b[8:12], "little"), 12)
    shape = ast.literal_eval(b[off:off + hl].decode("latin1"))["shape"]
    return int(shape[0])


# ------------------------------------------------------------------------------------------------ lineage sources
LINEAGE_SOURCES = ("teacher", "shifts", "recovered")
ARCHIVE_SOURCES = ("archive", "corrections")
TRAIN_PHASES = ("day", "rehearse")
JEV_OR_JANE = ("l2", "l2j", "jane", "realtime", "you")   # floor.escalation / veil.logs: Jev = l2, Jane = l2j/realtime
REC_FILE = "vla_rec/episode.npz"
# where train cells of a run live (run-relative globs); dev / guard / held-out shift dirs are never scanned
TRAIN_GLOBS = ("shared/day-*/*", "shared/rehearse-*/*", "shared/teacher-*/*", "rounds/*/shifts/day*/*",
               "rounds/*/shifts/rehearse-*/*", "rounds/*/shifts/teacher-*/*")
LEDGER = Path(__file__).resolve().parent.parent / "tasks" / "diversity-ledger.json"
FORBIDDEN_TASKS = ("P1",)


def ledger_meta(path: Path = LEDGER) -> dict:
    """{task: {"verbs", "objects", "scene", "lighting"}} from the public task ledger ({} when unreadable)."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for e in d.get("tasks") or []:
        objs = [o.get("class") for o in e.get("objects") or [] if isinstance(o, dict) and o.get("class")]
        out[e["task"]] = {"verbs": list(e.get("verbs") or []), "objects": objs, "scene": e.get("scene_type"),
                          "lighting": e.get("lighting_label")}
    return out


def _chaos_class_problem(cond: str, families: dict | None) -> str | None:
    """Our rule on lineage cells too: no chaos v2 physics / compound / restart_* class (unknown v2 class: dropped)."""
    if not cond.startswith("v2:"):
        return None
    name = cond[3:]
    if name.startswith("restart_"):
        return f"chaos v2 restart_* class ({name})"
    fam = (families or {}).get(name)
    if fam is None:
        return f"chaos v2 class of {name} unknown (dropped)"
    if fam in ("physics", "compound"):
        return f"chaos v2 {fam} class ({name})"
    return None


def recovered(result: dict, calls: list[dict] | None = None) -> bool:
    """A train shift in which Jev's or Jane's decision led to success: the shift succeeded (referee verdict when
    present), and after a failed attempt the decision for the next one (crystal attempts[i].jev_next, or a `decide`
    row of jev_calls applied before a later successful attempt began) came from Jev or Jane and was not a give-up."""
    succ = result.get("success_referee", result.get("success"))
    if succ is not True:
        return False
    atts = (((result.get("hook_results") or {}).get("crystal") or {}).get("attempts")) or []
    for i, a in enumerate(atts):
        nxt = a.get("jev_next") or {}
        if (not a.get("success") and nxt.get("src") in JEV_OR_JANE and nxt.get("action") not in (None, "GIVE_UP")
                and any(b.get("success") for b in atts[i + 1:])):
            return True
    wins = [float(b.get("t0") or 0) for b in atts if b.get("success")]
    for c in calls or []:
        if (c.get("kind") == "decide" and c.get("src") in JEV_OR_JANE and c.get("ok") and c.get("choice")
                not in (None, "GIVE_UP") and any(float(c.get("t_apply") or 0) <= t for t in wins)):
            return True
    return False


def _read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _read_calls(p: Path) -> list[dict]:
    out = []
    try:
        for line in p.read_text(errors="replace").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return out


def scan_run(run_dir, exam: dict, families: dict | None = None, ledger: dict | None = None,
             problems: list | None = None) -> list[dict]:
    """The recorded train cells of a lineage run -> episode records, every one checked: the recording exists, the
    cell's spec says split train and phase day / rehearse (or a teacher recording), `night.trainset.cell_problem` passes
    for (scenario, seed), the path carries no split words, the recording's own meta agrees (split train, same seed and
    scenario), the shift succeeded, no forbidden task or chaos class. Classified `teacher` (the full scripted teacher:
    spec floor.vla_record.source == "teacher"), `recovered` (see `recovered`) or `shifts`. Refusals go to `problems`
    (when given) and are skipped. `families`: chaos v2 {scenario: family} (default: the lab registry; without it every
    v2 cell is dropped)."""
    from night import trainset as TS  # noqa: PLC0415
    run = Path(run_dir)
    if families is None:
        try:
            from vla import archive as A  # noqa: PLC0415
            families = A.chaos_registry(A.LAB_DIR)["families"]
        except (OSError, ValueError, KeyError):
            families = {}
    led = ledger_meta() if ledger is None else ledger
    seen, out = set(), []

    def refuse(where, why):
        if problems is not None:
            problems.append({"cell": where, "reason": why})

    cells = sorted({p for g in TRAIN_GLOBS for p in run.glob(g) if (p / REC_FILE).is_file()})
    for cdir in cells:
        rel = str(cdir.relative_to(run))
        real = os.path.realpath(cdir / REC_FILE)
        if real in seen:
            continue
        seen.add(real)
        rec = cdir / REC_FILE
        if rec.is_symlink() or not os.path.realpath(real).startswith(os.path.realpath(run) + "/"):
            refuse(rel, "the recording is a link or outside the run")
            continue
        w = TS.split_words(rel) or TS.split_words(os.path.relpath(real, os.path.realpath(run)))
        if w:
            refuse(rel, f"path looks like {w} material")
            continue
        spec = _read_json(cdir / "spec.json") or {}
        fl = spec.get("floor") or {}
        vrec = fl.get("vla_record") or {}
        teacher = vrec.get("source") == "teacher"
        if fl.get("split") != "train" or (spec.get("jh") or {}).get("split", "train") != "train":
            refuse(rel, f"spec split {fl.get('split')!r}")
            continue
        if fl.get("phase") not in TRAIN_PHASES and not (teacher and fl.get("phase") == "teacher"):
            refuse(rel, f"spec phase {fl.get('phase')!r}")
            continue
        cell = {"scenario": fl.get("scenario"), "seed": fl.get("cell_seed")}
        why = TS.cell_problem(cell, exam)
        if why:
            refuse(rel, why)
            continue
        scen, seed = str(cell["scenario"]), int(cell["seed"])
        task, cond, _prof = scen.split("/")
        if task in FORBIDDEN_TASKS:
            refuse(rel, f"task {task} (forbidden)")
            continue
        why = _chaos_class_problem(cond, families)
        if why:
            refuse(rel, why)
            continue
        try:
            meta = read_meta(rec)
        except (OSError, ValueError, KeyError) as e:
            refuse(rel, f"unreadable recording: {e}")
            continue
        if meta.get("split") != "train" or int(meta.get("seed", -1)) != seed or meta.get("scenario") not in (None, scen):
            refuse(rel, "the recording's meta disagrees with its cell (split / seed / scenario)")
            continue
        result = _read_json(cdir / "result.json") or {}
        succ = result.get("success_referee", result.get("success"))
        if succ is not True:
            refuse(rel, "the shift did not succeed")
            continue
        source = "teacher" if teacher else ("recovered" if recovered(result, _read_calls(cdir / "jev_calls.jsonl"))
                                            else "shifts")
        lm = led.get(task) or {}
        text = str(meta.get("instruction") or "")
        parsed = parse_instruction(text)
        out.append({
            "source": source, "task": task, "scenario": scen, "seed": seed, "phase": fl.get("phase"),
            "split": "train", "path": str(rec), "rel": f"{rel}/{REC_FILE}", "sha256": _sha256(rec),
            "bytes": rec.stat().st_size, "rows": npz_rows(rec), "instruction": text,
            "verbs": list(lm.get("verbs") or parsed["verbs"]), "objects": list(lm.get("objects") or parsed["objects"]),
            "scene": meta.get("scene") or lm.get("scene") or "unlabelled",
            "lighting": meta.get("lighting") or lm.get("lighting"),
            "condition": cond, "success": True, "holdback": seed % 20 == 7, "origin": f"{rel}",
        })
    return out


def _sha256(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------------ selection
def archive_records(archive_index: dict | None, key: dict | None) -> list[dict]:
    """The shards index (vla/shards.py index.json) -> episode records. Refused (ValueError) when the exam key pins
    another archive manifest; none when the key has no archive."""
    if not archive_index or not key or not key.get("archive"):
        return []
    want = key["archive"]["manifest_sha256"]
    if archive_index.get("archive_sha256") != want:
        raise ValueError(f"archive shards are for {str(archive_index.get('archive_sha256'))[:12]}, the exam pins "
                         f"{want[:12]}")
    out = []
    for name, ent in sorted((archive_index.get("files") or {}).items()):
        m = ent.get("meta") or {}
        out.append({"source": m.get("source"), "task": m.get("task"), "scenario": m.get("scenario"),
                    "seed": m.get("seed"), "split": m.get("split"), "file": name, "sha256": ent.get("sha256"),
                    "bytes": ent.get("bytes"), "instruction": m.get("instruction"),
                    "verbs": list(m.get("verbs") or ([m["verb"]] if m.get("verb") else [])),
                    "objects": list(m.get("objects") or ([m["object"]] if m.get("object") else [])),
                    "scene": m.get("scene"), "lighting": m.get("lighting"), "condition": m.get("condition"),
                    "rows": m.get("rows"), "holdback": bool(m.get("holdback")), "archive_id": m.get("archive_id"),
                    "origin": m.get("origin")})
    return out


def select(config: dict, key: dict, archive_index: dict | None, lineage_records: list[dict], seed: int = 0,
           exam: dict | None = None) -> dict:
    """The candidate's `data` block applied: per source weight (0 = not used; else the per-episode sampling weight),
    `tasks` ("all", or "same" = the exam's task and graduated first-time tasks; without `exam` the lineage records'
    tasks), `rebalance: scene` (night.diversity.rebalance on the scene, `max_share`, fixed draw `seed`). Holdback
    episodes never train: they come back in `holdback` for the offline eval. -> {"train": [...], "holdback": [...],
    "counts", "rules"}."""
    from night import diversity as D  # noqa: PLC0415
    data = config["data"]
    weights = {s: float(w) for s, w in (data.get("sources") or {}).items()}
    recs = [dict(r) for r in archive_records(archive_index, key)] + [dict(r) for r in lineage_records]
    dropped = Counter()
    if data.get("tasks") == "same":
        same = set()
        if exam:
            from stage import firsttime as FT  # noqa: PLC0415
            same = {exam.get("task")} | set(FT.graduated_tids(exam))
        if not same:
            same = {r["task"] for r in lineage_records}
        same.discard(None)
    keep = []
    for r in recs:
        if r.get("split") != "train" or r.get("task") in FORBIDDEN_TASKS:
            dropped["not train / forbidden task"] += 1
            continue
        w = weights.get(r.get("source"), 0.0)
        if w <= 0:
            dropped[f"source {r.get('source')} weight 0"] += 1
            continue
        if data.get("tasks") == "same" and r.get("task") not in same:
            dropped["tasks: same"] += 1
            continue
        r["weight"] = w
        keep.append(r)
    hold = [r for r in keep if r.get("holdback")]
    train = [r for r in keep if not r.get("holdback")]
    before = len(train)
    if data.get("rebalance") == "scene" and train:
        train = D.rebalance(train, "scene", float(data.get("max_share", 0.5)), rng=int(seed))
    dropped["rebalance: scene"] += before - len(train)
    by = Counter(r["source"] for r in train)
    return {"train": train, "holdback": hold, "seed": int(seed),
            "counts": {"train": len(train), "holdback": len(hold), "by_source": dict(sorted(by.items())),
                       "rows_train": sum(int(r.get("rows") or 0) for r in train), "dropped": dict(dropped)},
            "rules": {"sources": weights, "tasks": data.get("tasks"), "rebalance": data.get("rebalance"),
                      "max_share": data.get("max_share")}}


# ------------------------------------------------------------------------------------------------ diversity
AXES = {"task": "task", "verb": "verbs", "object": "objects",
        "scene_lighting": lambda r: f"{r.get('scene')}/{r.get('lighting')}" if r.get("scene") else None,
        "condition": "condition"}


def diversity(selection: dict, embed_fn=None) -> dict:
    """Before every job (D60): the effective number (Hill q=1) per axis over the training episodes (task, verb,
    object, scene_lighting, condition), unweighted (`episodes`) and as the trainer samples them (`sampled`: weight x
    rows), plus the Vendi score over clip embeddings when `embed_fn(train_records) -> [vector]` is given (the model
    worker's frozen encoder). Logged with every checkpoint."""
    from night import diversity as D  # noqa: PLC0415
    items = selection["train"]
    out = {"episodes": D.measure(items, AXES),
           "sampled": D.measure(items, AXES, weight=lambda r: float(r.get("weight") or 1.0) * float(r.get("rows") or 1)),
           "vendi": None}
    if embed_fn is not None and items:
        vecs = embed_fn(items)
        out["vendi"] = {"score": round(D.vendi(vecs, center=True), 3), "n": len(vecs), "center": True}
    return out
