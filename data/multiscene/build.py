"""Build the multi-scene set from recorded episodes: rows, content-addressed frames, the hand skill's episodes, the
manifest (sources, seeds, labels per row, sha256s), the leak check and the D60 diversity report.

    python3 -m data.multiscene.build build --raw ROOT/raw/<run> [--raw ...] --into ROOT/sets [--no-embed]
    python3 -m data.multiscene.build check --set ROOT/sets/<sha16>       # at use time: files, pools, seeds, Veil
    python3 -m data.multiscene.build stats --set ROOT/sets/<sha16>

Set dir (nothing in it is a link):

    rows.jsonl              one row per labelled frame triple: id, task, scenario, condition, seed, episode, k, t,
                            frames {cam: frames/<sha256>.jpg}, labels {hand, where, placed, upright}, step, stage,
                            scene, lighting, verbs, objects (the ledger's, by task), work_order (the text a model
                            is given as the work order), hand_vis, success (the episode's)
    frames/<sha256>.jpg     the recorded JPEG bytes (the name is the content's sha256)
    episodes/<id>.npz       the hand skill's episodes (floor/vlaio.py), meta source "archive" + archive_id, for the
                            episodes the routine finished with success (vla/archive-ms.json lists them)
    diversity.json          the D60 report (effective numbers per axis, the largest scene's share, Vendi)
    manifest.json           schema, sources (each task.json's sha256 and pool at build time), the seed rules, counts,
                            files {rel: {sha256, bytes}}, the leak check record; the set's id = sha256 of this file

The build refuses (leak.LeakError) when any episode's task is not a dropped task right now, a seed breaks its rule, a
source path is sealed, or a work order fails the Veil. A step caption that fails the Veil is dropped from its row.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from . import P4A_OFFSETS, REPO, ROOT, S3_PREFIX, SCHEMA, SEED_HI, SEED_LO
from . import leak as L

CAMS = ("top", "wrist_l", "wrist_r")
EMBED_PYTHON = os.environ.get("JH_VLM_EMBED_PYTHON", "/data/jane-hegemon/jlib-cache/venv/bin/python")
P4A_TEXT = "move the white ceramic ball (densetone) from its sample dish into the alumina boat"   # vlm/data.py TASK_TEXT
MAX_SCENE_SHARE = 0.5
AXES = ("scene", "lighting", "object", "verb", "task", "condition", "clip")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def ledger() -> dict:
    d = json.loads((REPO / "tasks" / "diversity-ledger.json").read_text())
    return {e["task"]: e for e in d.get("tasks") or []}


def episode_dirs(raw: Path) -> list[Path]:
    """Every recorded episode dir under a raw run (a dir with result.json and ms/labels.jsonl)."""
    out = []
    for r in sorted(Path(raw).rglob("result.json")):
        d = r.parent
        if L._under(d):
            raise L.LeakError(f"{d}: a sealed path")
        if (d / "ms" / "labels.jsonl").is_file():
            out.append(d)
    return out


def plan_index(raw: Path) -> dict:
    """(task, seed) -> the plan spec's ms block and scenario, from the run's plan-b*.json files."""
    idx = {}
    for p in sorted(Path(raw).glob("plan-*.json")):
        for s in json.loads(p.read_text()).get("episodes") or []:
            idx[(str(s["task"]), int(s["seed"]))] = s
    return idx


def _rows_of(d: Path) -> list[dict]:
    out = []
    for line in (d / "ms" / "labels.jsonl").read_text().splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def clean_stage(text: str, problems: Counter) -> str:
    if not text:
        return ""
    if L.veil_problems([text]):
        problems["stage caption dropped (Veil)"] += 1
        return ""
    return text


def build(raws: list[Path], into: Path, exam: dict, embed: bool = True, tasks_root: Path | None = None,
          min_frames: int = 3) -> dict:
    t0 = time.time()
    src = L.sources(tasks_root)
    kit = src["kit"]
    led = ledger()
    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".build-", dir=into))
    (tmp / "frames").mkdir()
    (tmp / "episodes").mkdir()
    problems: Counter = Counter()
    rows, eps_meta, files = [], [], {}
    task_sha = {}
    wo_cache: dict = {}
    try:
        for raw in raws:
            idx = plan_index(raw)
            for d in episode_dirs(raw):
                res = json.loads((d / "result.json").read_text())
                task, seed = str(res.get("task")), int(res.get("seed"))
                spec = idx.get((task, seed))
                if spec is None:
                    raise L.LeakError(f"{d}: no plan entry for {task} s{seed}")
                ms = spec.get("ms") or {}
                scen = ms["scenario"]
                why = L.row_problem(task, scen, seed, exam, kit)
                if why:
                    raise L.LeakError(f"{d}: {why}")
                if task != "P4a" and task not in task_sha:
                    task_sha[task] = sha256_file(Path(kit[task]) / "task.json")
                if task not in wo_cache:
                    if task == "P4a":
                        wo_cache[task] = P4A_TEXT
                    else:
                        wo = json.loads((Path(kit[task]) / "task.json").read_text()).get("work_order") or ""
                        bad = L.veil_problems([wo])
                        if bad:
                            raise L.LeakError(f"{task}: work order fails the Veil: {bad[:2]}")
                        wo_cache[task] = wo
                lr = _rows_of(d)
                if len(lr) < min_frames:
                    problems["episode with too few frames"] += 1
                    continue
                e = led.get(task) or {}
                cond = scen.split("/")[1]
                epi = f"{task}/{cond}/s{seed}"
                info = json.loads((d / "ms" / "info.json").read_text()) if (d / "ms" / "info.json").is_file() else {}
                success = bool(res.get("success"))
                meta = {"task": task, "scenario": scen, "condition": cond, "seed": seed, "episode": epi,
                        "scene": e.get("scene_type"), "lighting": e.get("lighting_label"), "verbs": e.get("verbs") or [],
                        "objects": sorted({o.get("class") for o in e.get("objects") or [] if o.get("class")}),
                        "work_order": wo_cache[task], "success": success, "person": bool(ms.get("person")),
                        "hand_driver": bool(ms.get("hand"))}
                n_ok = 0
                for r in lr:
                    fr = {}
                    for cam in CAMS:
                        rel = (r.get("frames") or {}).get(cam)
                        if not rel:
                            break
                        p = d / "ms" / rel
                        if p.is_symlink() or not p.is_file():
                            break
                        b = p.read_bytes()
                        if not b.startswith(b"\xff\xd8\xff"):
                            break
                        h = sha256_bytes(b)
                        q = tmp / "frames" / f"{h}.jpg"
                        if not q.exists():
                            q.write_bytes(b)
                            files[f"frames/{h}.jpg"] = {"sha256": h, "bytes": len(b)}
                        fr[cam] = f"frames/{h}.jpg"
                    if len(fr) != len(CAMS):
                        problems["frame triple incomplete"] += 1
                        continue
                    labels = {k: r.get(k) for k in ("hand", "where", "placed", "upright") if r.get(k) is not None}
                    rid = sha256_bytes(f"{scen}#{seed}#{int(r['k'])}".encode())[:16]
                    rows.append({"id": rid, **meta, "k": int(r["k"]), "t": r.get("t"), "frames": fr, "labels": labels,
                                 "step": r.get("step"), "stage": clean_stage(r.get("stage") or "", problems),
                                 "hand_vis": r.get("hand_vis"), "hand_pts": r.get("hand_pts")})
                    n_ok += 1
                ep = d / "ms" / "episode.npz"
                ep_rec = {"episode": epi, "task": task, "scenario": scen, "seed": seed, "rows": info.get("rows"),
                          "frames": n_ok, "success": success, "vla": None, "hand_visits": sum(
                              1 for v in info.get("hand_visits") or [] if v.get("state") in ("active", "done")),
                          "errors": info.get("errors") or {}}
                if ep.is_file() and success and task != "P4a":
                    ep_rec["vla"] = _vla_episode(ep, tmp / "episodes", meta, files)
                eps_meta.append(ep_rec)
        if not rows:
            raise L.LeakError("no rows")
        L.check_rows(rows, exam, tasks_root)
        bad = L.veil_problems(sorted({r["work_order"] for r in rows}))
        if bad:
            raise L.LeakError(f"Veil: {bad[:3]}")
        rows.sort(key=lambda r: r["id"])
        text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
        (tmp / "rows.jsonl").write_text(text)
        files["rows.jsonl"] = {"sha256": sha256_bytes(text.encode()), "bytes": len(text.encode())}
        div = diversity(rows, tmp if embed else None)
        dtext = json.dumps(div, indent=1, sort_keys=True) + "\n"
        (tmp / "diversity.json").write_text(dtext)
        files["diversity.json"] = {"sha256": sha256_bytes(dtext.encode()), "bytes": len(dtext.encode())}
        man = {
            "schema": SCHEMA, "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sources": {"kit": {t: {"task_json_sha256": s, "pool": "dropped"} for t, s in sorted(task_sha.items())},
                        "refused": src["refused"], "p4a": {"lab_dressing": (exam.get("veil") or {}).get("lab_dressing"),
                                                            "train_offsets": list(P4A_OFFSETS)}},
            "seeds": {"kit_block": [SEED_LO, SEED_HI], "rule": "data.multiscene.kit_seed / p4a_seed",
                      "kit": sorted({r["seed"] for r in rows if r["task"] != "P4a"}),
                      "p4a": sorted({r["seed"] for r in rows if r["task"] == "P4a"})},
            "counts": counts(rows, eps_meta),
            "episodes": sorted(eps_meta, key=lambda e: e["episode"]),
            "files": dict(sorted(files.items())),
            "leak": {"checks": ["pools re-read at build (only 'dropped', none named by an exam)",
                                "kit seeds in 880000-889999, outside every split / forbidden / Vault / first-time range",
                                "P4a seeds: train cells of the exam at offsets 2..15",
                                "no sealed path opened", "work orders and step captions pass the Veil"],
                     "pass": True, "problems": dict(problems)},
            "diversity": {"max_scene_share": div["max_scene_share"], "target_max_scene_share": MAX_SCENE_SHARE,
                          "effective": {a: div["axes"][a]["effective"] for a in AXES}},
            "s3": S3_PREFIX,
        }
        if div["max_scene_share"] > MAX_SCENE_SHARE:
            raise L.LeakError(f"the largest scene holds {div['max_scene_share']:.0%} of the rows (> 50 %)")
        mtext = json.dumps(man, indent=1, sort_keys=True) + "\n"
        (tmp / "manifest.json").write_text(mtext)
        sha = sha256_bytes(mtext.encode())
        final = into / sha[:16]
        if final.exists():
            shutil.rmtree(tmp)
        else:
            tmp.rename(final)
        return {"set": str(final), "manifest_sha256": sha, "rows": len(rows), "episodes": len(eps_meta),
                "counts": man["counts"], "diversity": man["diversity"], "problems": dict(problems),
                "wall_s": round(time.time() - t0, 1)}
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _vla_episode(path: Path, dest: Path, meta: dict, files: dict) -> dict | None:
    """Rewrite a recorded episode as an archive episode of the set (meta source archive, archive_id)."""
    try:
        from floor import vlaio  # noqa: PLC0415 - numpy
    except ImportError:
        return None
    ep = vlaio.read_episode(path)
    aid = f"ms-{meta['task']}-{meta['condition'].replace(':', '_')}-s{meta['seed']}"
    m = dict(ep["meta"])
    m.update(source="archive", archive_id=aid, task=meta["task"], scenario=meta["scenario"], seed=meta["seed"],
             split="train", instruction=meta["work_order"], verb=(meta["verbs"] or [None])[0],
             object=(meta["objects"] or [None])[0], scene=meta["scene"], lighting=meta["lighting"],
             condition=meta["condition"], holdback=False, origin="multiscene")
    imgs = {c: [vlaio.jpeg_bytes(ep, c, i) for i in range(len(ep["obs_idx"]))] for c in ep["cams"]}
    out = vlaio.write_episode(dest / f"{aid}.npz", m, ep["state"], ep["action"], imgs, list(ep["obs_idx"]))
    rel = f"episodes/{out.name}"
    files[rel] = {"sha256": sha256_file(out), "bytes": out.stat().st_size}
    return {"archive_id": aid, "file": rel, "rows": int(len(ep["state"])), "obs": int(len(ep["obs_idx"]))}


def counts(rows: list[dict], eps: list[dict]) -> dict:
    by = lambda k: dict(sorted(Counter(str(r.get(k)) for r in rows).items()))  # noqa: E731
    lab = {}
    for q in ("hand", "where", "placed", "upright"):
        lab[q] = dict(sorted(Counter(r["labels"][q] for r in rows if q in r["labels"]).items()))
    hand_scene = {}
    for r in rows:
        if r["labels"].get("hand") == "yes":
            hand_scene[r["scene"]] = hand_scene.get(r["scene"], 0) + 1
    return {"rows": len(rows), "episodes": len(eps), "episodes_with_actions": sum(1 for e in eps if e.get("vla")),
            "by_scene": by("scene"), "by_lighting": by("lighting"), "by_task": by("task"),
            "labels": lab, "hand_yes_by_scene": dict(sorted(hand_scene.items())),
            "p4a_share": round(sum(1 for r in rows if r["task"] == "P4a") / max(1, len(rows)), 4)}


def diversity(rows: list[dict], set_dir: Path | None = None, max_frames: int = 1024) -> dict:
    """D60 report: effective number (night.diversity, Hill q=1) per axis over the rows, the largest scene's share, and
    Vendi over clip embeddings (night/embed.py, the pinned DINOv2-small) when set_dir is given."""
    from night import diversity as DV  # noqa: PLC0415
    items = [{"scene": r["scene"], "lighting": r["lighting"], "object": r["objects"] or None, "verb": r["verbs"] or None,
              "task": r["task"], "condition": f"{r['task']}/{r['condition']}", "clip": r["episode"]} for r in rows]
    axes = {a: DV.summary(DV.axis_counts(items, a)) for a in AXES}
    sc = Counter(r["scene"] for r in rows)
    out = {"n": len(rows), "axes": axes, "max_scene_share": round(max(sc.values()) / len(rows), 4) if rows else 0.0,
           "largest_scene": max(sc, key=lambda k: (sc[k], str(k))) if rows else None}
    if set_dir is not None:
        out["visual"] = visual(rows, set_dir, max_frames)
    return out


def visual(rows: list[dict], set_dir: Path, max_frames: int = 1024, python: str | None = None, timeout_s: int = 1800) -> dict:
    """Vendi over the top frames (one folder per episode = clip), night/embed.py with the pinned encoder, CPU."""
    py = python or EMBED_PYTHON
    if not Path(py).exists():
        return {"error": f"no interpreter with torch ({py})"}
    stage = Path(tempfile.mkdtemp(prefix=".vendi-", dir=str(Path(set_dir).parent)))
    try:
        for r in rows:
            d = stage / hashlib.sha256(r["episode"].encode()).hexdigest()[:12]
            d.mkdir(exist_ok=True)
            os.link(Path(set_dir) / r["frames"]["top"], d / f"{r['k']:05d}_top.jpg") \
                if not (d / f"{r['k']:05d}_top.jpg").exists() else None
        env = dict(os.environ, PYTHONPATH=str(REPO), OMP_NUM_THREADS="4", MKL_NUM_THREADS="4", CUDA_VISIBLE_DEVICES="")
        p = subprocess.run([py, "-m", "night.embed", "--root", str(stage), "--max", str(max_frames)], cwd=str(REPO),
                           env=env, capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL)
        for line in p.stdout.splitlines():
            if line.startswith("DIVERSITY "):
                v = json.loads(line[len("DIVERSITY "):])
                v.pop("s", None)
                return v
        return {"error": f"no result (rc {p.returncode}): {(p.stderr or p.stdout)[-300:]}"}
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return {"error": f"{type(e).__name__}: {e}"[:300]}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ use time
def load_set(set_dir: Path, verify_files: bool = True) -> tuple[dict, list[dict]]:
    """(manifest, rows) of a set dir, every file re-hashed against the manifest (LeakError on any difference)."""
    set_dir = Path(set_dir)
    if L._under(set_dir):
        raise L.LeakError(f"{set_dir}: a sealed path")
    man = json.loads((set_dir / "manifest.json").read_text())
    if man.get("schema") != SCHEMA:
        raise L.LeakError(f"{set_dir}: schema {man.get('schema')!r}")
    if verify_files:
        for rel, f in man["files"].items():
            p = set_dir / rel
            if p.is_symlink() or not p.is_file() or p.stat().st_size != f["bytes"] or sha256_file(p) != f["sha256"]:
                raise L.LeakError(f"{set_dir.name}/{rel}: not the manifest's")
    rows = [json.loads(x) for x in (set_dir / "rows.jsonl").read_text().splitlines() if x.strip()]
    return man, rows


def set_sha(set_dir: Path) -> str:
    return sha256_file(Path(set_dir) / "manifest.json")


def find_set(sha: str, root: Path | None = None) -> Path:
    """The set dir whose manifest's sha256 is `sha` (or starts with it, >= 16 hex)."""
    if not re.fullmatch(r"[0-9a-f]{16,64}", str(sha)):
        raise L.LeakError(f"set id {sha!r}")
    d = Path(root or ROOT / "sets") / sha[:16]
    if not (d / "manifest.json").is_file() or not set_sha(d).startswith(sha):
        raise L.LeakError(f"no set {sha[:16]} under {d.parent}")
    return d


def check(set_dir: Path, exam: dict, tasks_root: Path | None = None) -> dict:
    """The use-time check: files, pools (rows of tasks that left the dropped pool are reported, never used), seeds,
    the Veil on work orders and step captions."""
    man, rows = load_set(set_dir)
    keep, gone = L.admitted_rows(rows, exam, tasks_root)
    bad = L.veil_problems(sorted({r["work_order"] for r in keep} | {r["stage"] for r in keep if r.get("stage")}))
    if bad:
        raise L.LeakError(f"Veil: {bad[:3]}")
    return {"set": str(set_dir), "manifest_sha256": set_sha(set_dir), "rows": len(rows), "admitted": len(keep),
            "left_out": gone}


def archive(set_dir: Path, profile: str = "exowatt-sso") -> int:
    """Copy the set to the archive bucket (no --delete; the bucket keeps every version)."""
    dest = f"{S3_PREFIX}{Path(set_dir).name}/"
    p = subprocess.run(["timeout", "3600", "aws", "s3", "sync", str(set_dir), dest, "--only-show-errors",
                        "--no-progress", "--profile", profile], capture_output=True, text=True, timeout=3700,
                       stdin=subprocess.DEVNULL, env=dict(os.environ, AWS_PAGER=""))
    if p.returncode != 0:
        print(p.stderr[-500:], file=sys.stderr)
    return p.returncode


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m data.multiscene.build")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--raw", action="append", required=True)
    b.add_argument("--into", default=str(ROOT / "sets"))
    b.add_argument("--exam", default=str(REPO / "pack" / "exams" / "lineage-4.json"))
    b.add_argument("--no-embed", action="store_true")
    for n in ("check", "stats", "archive"):
        s = sub.add_parser(n)
        s.add_argument("--set", required=True)
        s.add_argument("--exam", default=str(REPO / "pack" / "exams" / "lineage-4.json"))
    a = ap.parse_args(argv)
    exam = json.loads(Path(a.exam).read_text())
    if a.cmd == "build":
        res = build([Path(x) for x in a.raw], Path(a.into), exam, embed=not a.no_embed)
    elif a.cmd == "check":
        res = check(Path(a.set), exam)
    elif a.cmd == "archive":
        return archive(Path(a.set))
    else:
        man, rows = load_set(Path(a.set), verify_files=False)
        res = {"counts": man["counts"], "diversity": man["diversity"], "sources": sorted(man["sources"]["kit"])}
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
