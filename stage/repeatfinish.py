"""Finish a CUT champion repeat (D105) outside its lineage, on booked Era-2 lanes (overseer's order, Nov 24 2026).

When a generation's verdict is written before its champion repeat (`stage.round eval --tag g<K>-champ-repeat`, the
pack's championRepeat) finished, the driver stops the lineage unit and records the cut; the partial rows stay in the
lineage's run dir, which this module only READS. The missing cells are finished in a work dir of their own under
/data/jane-hegemon/reference/runs, with the same champion harness and libraries, the same seeds, the same lab pin and
bundle (the lineage's JH_SRC_REF / JH_LAB_COMMIT, checked against the lineage's own recorded environment), by the
same entry the pack used (stage.round main `eval`, same --cand-id/--cand-dir/--split/--tag and a byte-equal
scenarios file; only --run differs: the work dir's copy, whose name stays lineage-<n>).

    python3 -m stage.repeatfinish prepare --lineage 9 --tag g1-champ-repeat --work W [--proof CELLS.json]
    python3 -m stage.repeatfinish status --work W [--lanes N]
    python3 -m stage.repeatfinish speccheck --work W
    JH_CHAMP_REPEAT_BOXES=@BOXES.json python3 -m stage.repeatfinish run --work W [--result OUT.json]
    python3 -m stage.repeatfinish provenance --work W [--out P.json]
    python3 -m stage.repeatfinish proofcheck --work W

prepare copies (read-only on the source; sha256 of every file, source and copy, in W/copy-manifest.json) the
champion's round.json, the repeat's scenarios file, the finished arms' caches and the four arms' shift dirs (cell
dirs with result.json/spec.json + _lanes/state.json). stage.lanes.JobRun.resume then counts every pulled cell done, so
`run` runs ONLY the missing cells. --proof {arm: [cell_key, ...]} (a rig proof on cells the lineage already scored):
the scenarios file is restricted to those cells' scenarios, no arm cache is copied, and the named cells are removed
from the copy (dir + state entries), so exactly they run again.

The key JH_CHAMP_REPEAT_BOXES (stage/lanes.py) is accepted only here: an explicit {box: lanes} file, a work dir under
ROOT/reference/runs, a tag ending `champ-repeat`. Its L2-on lanes count against W/l2on-cap.json (the booked lanes),
never fleet/l2on.json."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
# spec.json keys a box fills in (its out path, port, server env, generated stage file): never part of the comparison
BOX_SIDE = ("out", "server_env", "server_script", "stage", "target")
# the lineage runner's environment keys that fix what a cell is (exam, bundle, lab pin, generation, exam digest)
PINNED_ENV = ("JH_EXAM", "JH_SRC_REF", "JH_LAB_COMMIT", "JH_GEN", "JH_EXAM_DIGEST")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%SZ', time.gmtime())}] repeatfinish: {msg}", file=sys.stderr, flush=True)


def jdump(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    os.replace(tmp, p)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def spec_sha(spec: dict) -> str:
    """The cell's spec without the box-side keys, canonical JSON, sha256 (16 hex)."""
    s = {k: v for k, v in spec.items() if k not in BOX_SIDE}
    return hashlib.sha256(json.dumps(s, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()[:16]


def under(p: Path, root: Path) -> bool:
    p, root = p.resolve(), root.resolve()
    return p == root or root in p.parents


def refuse_work(work: Path) -> None:
    if under(work, ROOT / "runs") or not under(work, ROOT / "reference" / "runs") or work.resolve() == (ROOT / "reference" / "runs").resolve():
        raise SystemExit(f"refused: work dir {work} must be a dir under {ROOT / 'reference' / 'runs'} (never under {ROOT / 'runs'})")


def cfg(work: Path) -> dict:
    p = work / "finish.json"
    if not p.is_file():
        raise SystemExit(f"{work}: not prepared (no finish.json)")
    return json.loads(p.read_text())


def arm_names(tag: str, nights: int) -> list[str]:
    sfx = lambda name, k: name if k == 0 else f"{name}-n{k}"  # noqa: E731 - stage.round._do_eval's names
    return [sfx(f"{tag}-off", k) for k in range(nights)] + [sfx(f"{tag}-on", k) for k in range(nights)]


# prepare -------------------------------------------------------------------------------------------------------------
def prepare(lineage: int, tag: str, work: Path, proof: dict | None = None, champion: str | None = None,
            env_file: Path | None = None) -> dict:
    refuse_work(work)
    if not tag.endswith("champ-repeat"):
        raise SystemExit(f"refused: tag {tag!r} is not a champion repeat")
    if (work / "finish.json").is_file():
        c = cfg(work)
        if (c["lineage"], c["tag"], bool(c.get("proof"))) != (lineage, tag, bool(proof)):
            raise SystemExit(f"refused: {work} was prepared for lineage {c['lineage']} {c['tag']} proof={bool(c.get('proof'))}")
        log(f"{work}: already prepared at {c['prepared_at']} (copy kept; nothing re-copied)")
        return c
    src = ROOT / "runs" / f"lineage-{lineage}"
    if champion is None:
        hits = sorted(src.glob(f"rounds/*/{tag}.scenarios.json"))
        if len(hits) != 1:
            raise SystemExit(f"refused: {len(hits)} rounds/*/{tag}.scenarios.json under {src} (want exactly one)")
        champion = hits[0].parent.name
    srd = src / "rounds" / champion
    state = json.loads((srd / "round.json").read_text())
    nights = len(state.get("library_outs") or [state["library_out"]])
    arms = arm_names(tag, nights)
    run = work / f"lineage-{lineage}"   # run.name stays lineage-<n>: the job ids' prefix and every lineage-number parse
    drd = run / "rounds" / champion
    if drd.exists():
        raise SystemExit(f"refused: {drd} exists without finish.json (a half-done prepare: remove {work} first)")
    t0 = time.time()
    files: dict[str, str] = {}

    def copy(s: Path, d: Path) -> None:
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
        a, b = sha256(s), sha256(d)
        if a != b:
            raise SystemExit(f"copy of {s} differs ({a} != {b})")
        files[str(d.relative_to(work))] = a

    copy(srd / "round.json", drd / "round.json")
    scen_src = srd / f"{tag}.scenarios.json"
    scen = json.loads(scen_src.read_text())
    if proof:
        want = {k for ks in proof.values() for k in ks}
        keep = [s for s in scen["scenarios"] if any(k.startswith(s.replace("/", "-").replace(":", "_") + "-s") for k in want)]
        if not keep:
            raise SystemExit("refused: --proof names no cell of the repeat's scenarios")
        jdump(drd / f"{tag}.scenarios.json", {"scenarios": keep, "reps": scen["reps"]})
        files[str((drd / f"{tag}.scenarios.json").relative_to(work))] = sha256(drd / f"{tag}.scenarios.json")
    else:
        copy(scen_src, drd / f"{tag}.scenarios.json")
    copied_arms = []
    for a in arms:
        cache = srd / "arms" / f"{a}.json"
        if cache.is_file() and not proof:
            copy(cache, drd / "arms" / f"{a}.json")
            copied_arms.append(a)
        sd = srd / "shifts" / a
        if not sd.exists():
            continue
        if sd.is_symlink():
            raise SystemExit(f"refused: {sd} is a symlink (a shared arm), not a repeat's own shifts")
        for p in sorted(sd.rglob("*")):
            if p.is_file() and not p.is_symlink() and ".tmp." not in p.name:
                copy(p, drd / "shifts" / a / p.relative_to(sd))
    removed: dict[str, list[str]] = {}
    if proof:
        for a, keys in proof.items():
            if a not in arms:
                raise SystemExit(f"refused: --proof arm {a} is not one of {arms}")
            sdir = drd / "shifts" / a
            st_p = sdir / "_lanes" / "state.json"
            st = json.loads(st_p.read_text())
            for k in keys:
                if not (srd / "shifts" / a / k / "result.json").is_file():
                    raise SystemExit(f"refused: proof cell {a}/{k} has no result in the lineage (pick scored cells)")
                shutil.rmtree(sdir / k)
                st.get("rows", {}).pop(k, None)
                st.get("cells", {}).pop(k, None)
                for f in [f for f in files if f.startswith(str((sdir / k).relative_to(work)) + "/")]:
                    files.pop(f)
                removed.setdefault(a, []).append(k)
            jdump(st_p, st)
            files[str(st_p.relative_to(work))] = sha256(st_p)
    env = json.loads(env_file.read_text()) if env_file else {}
    c = {"lineage": lineage, "tag": tag, "champion": champion, "nights": nights, "arms": arms, "src_run": str(src),
         "run": str(run), "cand_dir": state.get("cand_dir"), "scenarios": str(drd / f"{tag}.scenarios.json"),
         "scenarios_src": str(scen_src), "arm_caches_copied": copied_arms, "proof": proof or None,
         "proof_removed": removed or None, "lineage_env": {k: env.get(k) for k in PINNED_ENV} if env else None,
         "prepared_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "copy_s": round(time.time() - t0, 1)}
    jdump(work / "copy-manifest.json", {"src": str(srd), "n": len(files), "files": files, "at": c["prepared_at"]})
    jdump(work / "finish.json", c)
    log(f"prepared {work}: {len(files)} files copied and checksummed in {c['copy_s']} s; arms {arms}; caches {copied_arms}")
    return c


# status --------------------------------------------------------------------------------------------------------------
def _cells(c: dict) -> dict[str, list[dict]]:
    """{arm: cells} exactly as stage.round._do_eval builds them (same functions, same exam)."""
    from stage import round as R  # noqa: PLC0415
    scen = json.loads(Path(c["scenarios"]).read_text())
    off = R.dev_off_cells(scen["scenarios"], int(scen["reps"]))
    on = R.cells_for("dev", scen["scenarios"], R.EXAM.get("dev_on_reps", [0]))
    return {a: (on if f"{c['tag']}-on" in a else off) for a in c["arms"]}


def _done(sdir: Path, key: str, st: dict) -> bool:
    """stage.lanes.JobRun.resume's rule: a pulled result that is valid, or the cell's last attempt (max_attempts 2)."""
    p = sdir / key / "result.json"
    if not p.is_file():
        return False
    try:
        res = json.loads(p.read_text())
    except ValueError:
        return False
    att = max(int(((st.get("cells") or {}).get(key) or {}).get("attempts") or 0), 1)
    return bool(res.get("valid")) or att >= 2


def status(work: Path, lanes: int | None = None) -> dict:
    from stage import exam as stage_exam  # noqa: PLC0415
    c = cfg(work)
    rd = Path(c["run"]) / "rounds" / c["champion"]
    out = {"arms": {}, "missing": 0, "total": 0}
    lane_s = {"off": [], "on": []}
    for a, cells in _cells(c).items():
        kind = "on" if f"{c['tag']}-on" in a else "off"
        if (rd / "arms" / f"{a}.json").is_file():
            out["arms"][a] = {"total": len(cells), "missing": 0, "cached": True}
            out["total"] += len(cells)
            continue
        sdir = rd / "shifts" / a
        st = json.loads((sdir / "_lanes" / "state.json").read_text()) if (sdir / "_lanes" / "state.json").is_file() else {}
        miss = [k for k in (stage_exam.cell_key(x["scenario"], x["seed"]) for x in cells) if not _done(sdir, k, st)]
        for r in (st.get("rows") or {}).values():
            if r.get("lane_s"):
                lane_s[kind].append(float(r["lane_s"]))
        out["arms"][a] = {"total": len(cells), "missing": len(miss), "kind": kind, "missing_cells": miss}
        out["total"] += len(cells)
        out["missing"] += len(miss)
    # minutes: the arm's own mean lane time per cell (L2 off / on), cells spread over the lanes, + 10 min boot/sync
    med = {k: (sum(v) / len(v) if v else (330.0 if k == "off" else 600.0)) for k, v in lane_s.items()}
    work_s = sum(a["missing"] * med[a.get("kind", "off")] for a in out["arms"].values())
    out["mean_lane_s"] = {k: round(v, 1) for k, v in med.items()}
    out["cell_lane_minutes"] = round(work_s / 60, 1)
    if lanes:
        out["lanes"] = lanes
        out["expected_minutes"] = round(work_s / lanes / 60 + 10, 1) if out["missing"] else 0
    return out


# speccheck: the cells compiled by the real entry vs the stored spec.json ---------------------------------------------
class _Captured(Exception):
    pass


def capture_jobs(c: dict) -> dict[str, dict]:
    """{arm: job} that stage.round.main eval would hand to stage.lanes.run_job right now (run_job is replaced by a
    recorder that raises, so nothing runs, no arm cache is written; only arm-started events land in the work dir)."""
    from stage import lanes as L  # noqa: PLC0415
    from stage import round as R  # noqa: PLC0415
    jobs: dict[str, dict] = {}

    def rec(job, *a, **k):
        jobs[str(job.get("arm") or job.get("phase"))] = job
        raise _Captured(job["id"])
    orig = L.run_job
    L.run_job = rec
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(_Captured):
            R.main(eval_argv(c))
    finally:
        L.run_job = orig
    return jobs


def eval_argv(c: dict) -> list[str]:
    """The pack's championRepeat arguments (pack.ts: eval, candArgs, --split dev, --tag, --scenarios), --run = the copy."""
    return ["eval", "--run", c["run"], "--cand-id", c["champion"], "--cand-dir", c["cand_dir"], "--split", "dev",
            "--tag", c["tag"], "--scenarios", c["scenarios"]]


def speccheck(work: Path) -> dict:
    c = cfg(work)
    src = Path(c["src_run"]) / "rounds" / c["champion"] / "shifts"
    jobs = capture_jobs(c)
    out = {"arms": {}, "equal": 0, "differ": 0, "no_stored": 0, "differ_keys": {}}
    for a, job in jobs.items():
        eq = df = ns = 0
        for s in job["cells"]:
            k = s["cell_key"] if "cell_key" in s else None
            from stage import exam as stage_exam  # noqa: PLC0415
            k = k or stage_exam.cell_key((s.get("jh") or {}).get("scenario") or s["floor"]["scenario"], s["seed"])
            p = src / a / k / "spec.json"
            if not p.is_file():
                ns += 1
                continue
            stored = json.loads(p.read_text())
            stored.setdefault("cell_key", k)
            mine = {**s, "cell_key": k}
            if spec_sha(stored) == spec_sha(mine):
                eq += 1
            else:
                df += 1
                for key in sorted(set(stored) | set(mine)):
                    if key not in BOX_SIDE and stored.get(key) != mine.get(key):
                        out["differ_keys"][key] = out["differ_keys"].get(key, 0) + 1
        out["arms"][a] = {"job": job["id"], "cells": len(job["cells"]), "equal": eq, "differ": df, "no_stored": ns,
                          "lab_commit": job.get("lab_commit")}
        out["equal"] += eq
        out["differ"] += df
        out["no_stored"] += ns
    return out


# run -----------------------------------------------------------------------------------------------------------------
def check_env(c: dict) -> None:
    want = c.get("lineage_env") or {}
    bad = {k: (os.environ.get(k), v) for k, v in want.items() if v is not None and os.environ.get(k) != v}
    if bad:
        raise SystemExit(f"refused: environment differs from the lineage's: {bad}")


def run(work: Path, result: Path | None = None) -> list[dict]:
    from stage import box as B  # noqa: PLC0415
    from stage import lanes as L  # noqa: PLC0415
    c = cfg(work)
    check_env(c)
    L.allow_repeat_boxes(work, c["tag"])   # raises: work dir, tag, explicit {box: lanes} file
    boxes = L.booked_boxes() or {}
    jdump(work / "l2on-cap.json", {"cap": sum(boxes.values()), "why": "repeatfinish: the booked lanes (never fleet/l2on.json)"})
    want = B.want_src()
    jdump(work / "run.json", {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "boxes": boxes,
                              "bundle": want, "src_ref": os.environ.get("JH_SRC_REF"), "lab_commit": os.environ.get("JH_LAB_COMMIT"),
                              "argv": eval_argv(c), "pid": os.getpid()})
    log(f"{c['tag']} lineage {c['lineage']}: booked lanes {boxes}, bundle {want}, eval {' '.join(eval_argv(c))}")
    from stage import round as R  # noqa: PLC0415
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        R.main(eval_argv(c))
    rows = json.loads(buf.getvalue().strip().split("\n")[-1] or "[]")
    jdump(Path(c["run"]) / "evals" / f"{c['tag']}.json", rows)
    if result is not None:
        if result.exists():
            raise SystemExit(f"refused: {result} exists")
        jdump(result, rows)
    prov = provenance(work)
    jdump(work / "provenance.json", prov)
    if result is not None:
        jdump(result.with_name(result.stem + ".provenance.json"), prov)
        with open(result.with_name(result.stem + ".cells.jsonl"), "w") as f:
            for r in prov["cells"]:
                f.write(json.dumps(r) + "\n")
    rec = json.loads((work / "run.json").read_text())
    jdump(work / "run.json", {**rec, "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "n": len(rows),
                              "valid": sum(1 for r in rows if r.get("valid"))})
    log(f"done: {len(rows)} runs, {sum(1 for r in rows if r.get('valid'))} valid")
    return rows


# provenance ----------------------------------------------------------------------------------------------------------
def provenance(work: Path) -> dict:
    """Every cell of the repeat: where it ran (the lineage's lane, or this finisher on a booked Era-2 box), box, GPU
    model string, lab commit (the episode's repo_commit), bundle, when its result was pulled, in_generation."""
    c = cfg(work)
    man = json.loads((work / "copy-manifest.json").read_text())["files"]
    rd = Path(c["run"]) / "rounds" / c["champion"]
    rj = json.loads((work / "run.json").read_text()) if (work / "run.json").is_file() else {}
    env = c.get("lineage_env") or {}
    cells = []
    for a in c["arms"]:
        m = re.search(r"-n(\d+)$", a)
        night = int(m.group(1)) if m else 0
        cached = (rd / "arms" / f"{a}.json").is_file() and a in (c.get("arm_caches_copied") or [])
        if cached:   # an arm the lineage finished (its cache copied): every cell is the lineage's
            rows = {r["cell_key"]: r for r in json.loads((rd / "arms" / f"{a}.json").read_text())}
        else:
            st_p = rd / "shifts" / a / "_lanes" / "state.json"
            rows = (json.loads(st_p.read_text()).get("rows") or {}) if st_p.is_file() else {}
        for k, r in rows.items():
            rp = rd / "shifts" / a / k / "result.json"
            res = json.loads(rp.read_text()) if rp.is_file() else {}
            copied = cached or str(rp.relative_to(work)) in man
            cells.append({"arm": a, "night": night, "l2_on": f"{c['tag']}-on" in a, "cell_key": k,
                          "scenario": r.get("scenario"), "rep": r.get("rep"), "seed": r.get("seed"),
                          "where": "lineage" if copied else "era2-booked", "in_generation": copied,
                          "box": r.get("box"), "box_id": r.get("box_id"), "gpu": r.get("gpu"),
                          "lab_commit": res.get("repo_commit"),
                          "bundle": (f"lineage runner JH_SRC_REF {env.get('JH_SRC_REF')}" if copied else rj.get("bundle")),
                          "src_ref": env.get("JH_SRC_REF") if copied else rj.get("src_ref"),
                          "pulled_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(rp.stat().st_mtime)) if rp.is_file() else None,
                          "valid": r.get("valid"), "success": r.get("success"), "failure_mode": r.get("failure_mode")})
    n_out = sum(1 for x in cells if not x["in_generation"])
    return {"lineage": c["lineage"], "tag": c["tag"], "champion": c["champion"], "work": str(work),
            "n": len(cells), "in_generation": len(cells) - n_out, "outside": n_out, "finisher": rj or None, "cells": cells}


def proofcheck(work: Path) -> dict:
    c = cfg(work)
    if not c.get("proof_removed"):
        raise SystemExit("not a proof work dir")
    src = Path(c["src_run"]) / "rounds" / c["champion"] / "shifts"
    rd = Path(c["run"]) / "rounds" / c["champion"] / "shifts"
    out = []
    for a, keys in c["proof_removed"].items():
        st_src = json.loads((src / a / "_lanes" / "state.json").read_text()).get("rows") or {}
        st_new = json.loads((rd / a / "_lanes" / "state.json").read_text()).get("rows") or {}
        for k in keys:
            o, n = st_src.get(k) or {}, st_new.get(k) or {}
            so = json.loads((src / a / k / "spec.json").read_text())
            sn = json.loads((rd / a / k / "spec.json").read_text()) if (rd / a / k / "spec.json").is_file() else None
            ro = json.loads((src / a / k / "result.json").read_text())
            rn = json.loads((rd / a / k / "result.json").read_text()) if (rd / a / k / "result.json").is_file() else {}
            out.append({"arm": a, "cell": k, "lineage": {"valid": o.get("valid"), "success": o.get("success"),
                                                          "failure_mode": o.get("failure_mode"), "gpu": o.get("gpu"), "box": o.get("box"),
                                                          "lab": ro.get("repo_commit"), "llm_calls": o.get("llm_calls")},
                        "finisher": {"valid": n.get("valid"), "success": n.get("success"), "failure_mode": n.get("failure_mode"),
                                     "gpu": n.get("gpu"), "box": n.get("box"), "lab": rn.get("repo_commit"), "llm_calls": n.get("llm_calls")},
                        "spec_sha": [spec_sha(so), spec_sha(sn) if sn else None],
                        "agree": bool(n) and o.get("valid") == n.get("valid") and o.get("success") == n.get("success")})
    return {"agree": sum(1 for x in out if x["agree"]), "n": len(out),
            "spec_equal": sum(1 for x in out if x["spec_sha"][0] == x["spec_sha"][1]), "cells": out}


def boxcheck(box_id: str, commit: str) -> dict:
    """A booked box's fitness for the finisher, read over the fleet's ssh (bounded): the ADDITIONAL lab tree
    ~/jh/lab/<commit> is the devbox's build of that commit (the same .jh-snapshot.json repo_commit stage.lanes checks),
    its GPU model string, its type. Never writes on the box."""
    from stage import box as B  # noqa: PLC0415
    from stage import lanes as L  # noqa: PLC0415
    b = L.FleetView.box_any(L.FleetView(), box_id)
    if b is None:
        return {"box": box_id, "ok": False, "why": "not running in the fleet state"}
    box = L.FleetView.box_obj(b)
    rc, out, err = B.bash(box, f"cat ~/jh/lab/{commit}/.jh-snapshot.json 2>/dev/null | head -c 2000; echo; echo ===;"
                               " nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1", 60)
    if rc != 0:
        return {"box": box_id, "ok": False, "why": f"ssh rc {rc}: {err[-200:]}"}
    snap, _, gpu = out.partition("===")
    try:
        have = json.loads(snap.strip() or "{}").get("repo_commit")
    except ValueError:
        have = None
    want = json.loads((B.build_lab(commit) / ".jh-snapshot.json").read_text())["repo_commit"]
    ok = bool(have) and have == want
    return {"box": box_id, "name": b.get("name"), "type": b.get("type"), "region": b.get("region"), "gpu": gpu.strip(),
            "lab_tree": have, "devbox_build": want, "ok": ok,
            "why": None if ok else f"~/jh/lab/{commit} is {have or 'absent'}, not {want}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["prepare", "status", "speccheck", "run", "provenance", "proofcheck", "boxcheck"])
    ap.add_argument("--work")
    ap.add_argument("--box")
    ap.add_argument("--lab-commit", default="b069f37")
    ap.add_argument("--lineage", type=int)
    ap.add_argument("--tag")
    ap.add_argument("--champion")
    ap.add_argument("--proof")
    ap.add_argument("--env-file")
    ap.add_argument("--lanes", type=int)
    ap.add_argument("--result")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "boxcheck":
        r = boxcheck(a.box, a.lab_commit)
        print(json.dumps(r))
        return 0 if r["ok"] else 3
    if not a.work:
        raise SystemExit("--work is required")
    work = Path(a.work)
    refuse_work(work)
    if a.cmd == "prepare":
        c = prepare(a.lineage, a.tag, work, json.loads(Path(a.proof).read_text()) if a.proof else None, a.champion,
                    Path(a.env_file) if a.env_file else None)
        print(json.dumps({k: c[k] for k in ("lineage", "tag", "champion", "arms", "arm_caches_copied", "prepared_at")}))
    elif a.cmd == "status":
        print(json.dumps(status(work, a.lanes), indent=1))
    elif a.cmd == "speccheck":
        print(json.dumps(speccheck(work), indent=1))
    elif a.cmd == "run":
        rows = run(work, Path(a.result) if a.result else None)
        print(json.dumps({"n": len(rows), "valid": sum(1 for r in rows if r.get("valid"))}))
    elif a.cmd == "provenance":
        p = provenance(work)
        if a.out:
            jdump(Path(a.out), p)
        print(json.dumps({k: p[k] for k in ("n", "in_generation", "outside")}))
    elif a.cmd == "proofcheck":
        print(json.dumps(proofcheck(work), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
