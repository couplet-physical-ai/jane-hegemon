"""D108 rule 3 smoke (jh-id-close, Nov 24): the same cells with the narrow view (exam key library_view: narrow) and
without it, side by side in one plan, on lineage 9's seed champion (harness runs/lineage-9/seed-harness + library
runs/lineage-9/seed-library 4e311201, read-only), at lab 0c2757a, through the round's own compile path
(stage.ftexam / stage.exam + stage.round.exam_hooks with lineage 9's exam, its lab pin set to 0c2757a, and the key
added for the "on" arm) and this worktree's bundle (branch l10-narrow). Kit cells at validation offsets (+16, +17:
never an exam seed); P4a cells at train seeds. Built from scratch/era2-f5-s2/shared/era2_jane_smoke.py.

    cd <worktree on l10-narrow>
    python3 ~/src/jane-hegemon/scripts/era2_box.py run --worker jh-id-close --box i-... --lanes 4 \
        --lab-commit 0c2757a -- python3 lineages/lineage-10/narrow-tools/viewsmoke.py run --box {box} \
        --lanes {lanes} --port0 {port0}
    python3 lineages/lineage-10/narrow-tools/viewsmoke.py table <run dir>
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path

REPO = Path.cwd()
sys.path.insert(0, str(REPO))
ROOT = Path(os.environ.get("JH_ROOT", "/data/jane-hegemon"))
LIB = ROOT / "runs" / "lineage-9" / "seed-library"
HARNESS = ROOT / "runs" / "lineage-9" / "seed-harness"
EXAM_P = REPO / "pack" / "exams" / "lineage-9.json"
SEALED = ROOT / "sealed" / "ft-validate" / "_jane-smoke"
LAB = "0c2757a"
# (task, condition, l2_on): T981 v:taken (family 8, a first-time pool task: L2 off only, no Jane exposure; its
# occupied first position fires the library's clear_spot), T911 (family 1) and T932 (family 3), T461 (family 0 kit):
# graduated known tasks, L2 on and off
KIT = [("T981", "v:taken", False), ("T911", "v:misaligned", False), ("T932", "v:blocked", True),
       ("T461", "v:jam", True)]
P4A = [("P4a/nominal", False), ("P4a/v1:pose_far", True)]
P4A_SEEDS = [940100, 940101]


def log(m: str) -> None:
    print(time.strftime("%H:%M:%S ") + m, flush=True)


def exams(lab: str) -> dict:
    e = json.loads(EXAM_P.read_text())
    e["lab_commit"] = lab
    on = copy.deepcopy(e)
    on["library_view"] = "narrow"
    return {"off": e, "on": on}


def compile_arms(lab: str, worker: str, tasks: list[str] | None = None, p4a: bool = True) -> tuple[list[dict], list[dict]]:
    import tasks.kit as K
    from stage import exam as X
    from stage import ftexam
    from stage import round as R
    from tasks import validate as V
    kit_specs, p4a_specs = [], []
    for arm, ex in exams(lab).items():
        for tid, cond, l2 in KIT:
            if tasks and tid not in tasks:
                continue
            t = K.load(REPO / "tasks" / tid)
            cells = [{"scenario": f"{tid}/{cond}/{p}", "seed": K.seed_for(t, cond, p, o), "rep": o - 16}
                     for p in ("reg", "hard") for o in (16, 17)]
            sp = ftexam.compile_ft_cells(cells, "dev", f"view-{arm}", l2, library_pkg=LIB, harness_dir=HARNESS,
                                         candidate=f"view-{arm}-{worker}", validation=True, tasks_root=REPO / "tasks")
            sp = R.exam_hooks(ex, sp)
            kit_specs += [{**s, "view_arm": arm} for s in V.dressed(t, sp)]
        for sc, l2 in (P4A if p4a else []):
            cells = [{"scenario": f"{sc}/{p}", "seed": sd, "rep": i} for p in ("reg", "hard")
                     for i, sd in enumerate(P4A_SEEDS[:1])] + [{"scenario": f"{sc}/reg", "seed": P4A_SEEDS[1], "rep": 1},
                                                              {"scenario": f"{sc}/hard", "seed": P4A_SEEDS[1], "rep": 1}]
            sp = X.compile_cells(cells=cells, split="train", phase=f"view-{arm}", l2_on=l2, library_pkg=LIB,
                                 harness_dir=HARNESS, candidate=f"view-{arm}-{worker}")
            p4a_specs += [{**s, "view_arm": arm} for s in R.exam_hooks(ex, sp)]
    return kit_specs, p4a_specs


def start_plan(box, rd: Path, rdir: str, name: str, specs: list[dict], lab: str, content: str, lanes: int,
               port0: int, budget: int) -> str:
    """Start one plan (its own out dir: the kit batch names a cell's dir by task/condition/seed, so the two arms
    never share a plan). -> the remote dir."""
    from stage import box as B
    from stage import lanes as LN
    specs = [{k: v for k, v in s.items() if k != "view_arm"} for s in specs]
    mod = LN.batch_module(specs)
    (rd / f"{name}.plan.json").write_text(json.dumps({"episodes": specs}, indent=1, default=str))
    sub = f"{rdir}/{name}"
    B.bash(box, f"rm -rf ~/{sub} && mkdir -p ~/{sub}", 30)
    if B.rsync(box, str(rd / f"{name}.plan.json"), f"{sub}/plan.json", 120) != 0:
        raise SystemExit("rsync plan")
    key = f"{name}{os.getpid()}"
    B.push_secrets(box, key, gateway_url=f"https://{LN.GATEWAY_HOST}:{LN.TUNNEL_PORT}")
    cmd = (f"set -a; . /dev/shm/jh_env_{key}; set +a; rm -f /dev/shm/jh_env_{key}; {B.env_prelude(lab, content)}; "
           f"timeout {budget} python -u -m {mod} --plan ~/{sub}/plan.json --out ~/{sub}/out --lanes {lanes} "
           f"--port0 {port0} --episode-timeout 2400")
    rc, out, err = B.bash(box, f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{sub}/batch.log 2>&1 < /dev/null & "
                               f"echo $! > ~/{sub}/batch.pid; echo started", 60)
    if "started" not in out:
        raise SystemExit(f"start {name}: {err[-300:]}")
    log(f"{name}: {len(specs)} specs, module {mod}, lanes {lanes} from port {port0}")
    return sub


def wait_plans(box, rd: Path, subs: dict, budget: int) -> None:
    from stage import box as B
    t0 = time.time()
    left = dict(subs)
    while left:
        time.sleep(30)
        for name, sub in list(left.items()):
            rc, out, _ = B.bash(box, f"P=$(cat ~/{sub}/batch.pid); if [[ \"$P\" =~ ^[0-9]+$ ]] && kill -0 $P 2>/dev/null; "
                                     f"then echo RUNNING; else echo DONE; fi; find ~/{sub}/out -name result.json | wc -l", 60)
            over = time.time() - t0 > budget + 300
            if over:
                B.bash(box, f"P=$(cat ~/{sub}/batch.pid); [[ \"$P\" =~ ^[0-9]+$ ]] && [ \"$P\" -gt 1 ] && kill -TERM -$P", 30)
            if "DONE" in out or over:
                B.rsync(box, f"{sub}/", str(rd / name) + "/", 900, down=True,
                        extra=["--exclude", "*.mp4", "--exclude", "*.mcap", "--exclude", "_stage"])
                B.bash(box, f"rm -rf ~/{sub}", 60)
                log(f"{name}: done at {round(time.time() - t0)} s")
                left.pop(name)
            else:
                log(f"{name}: {out.split()[-1] if out.split() else '?'} episodes done")


def run(a) -> None:
    from stage import box as B
    from stage import lanes as LN
    kit_specs, p4a_specs = compile_arms(a.lab, a.worker, a.tasks, not a.no_p4a)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    SEALED.mkdir(parents=True, exist_ok=True)
    rd = SEALED / f"jh-id-close-view-{stamp}"
    rd.mkdir(parents=True)
    os.chmod(rd, 0o700)
    tids = sorted({t for t, _c, _l in KIT if not a.tasks or t in a.tasks})
    (rd / "meta.json").write_text(json.dumps({
        "box": a.box, "lab": a.lab, "lanes": a.lanes, "port0": a.port0, "kit": len(kit_specs), "p4a": len(p4a_specs),
        "library": str(LIB), "harness": str(HARNESS), "exam": str(EXAM_P), "tasks": tids,
        "jh_commit": os.popen("git rev-parse HEAD").read().strip(), "started": stamp, "worker": a.worker}, indent=1))
    box = B.own_box(a.box)
    allow = {"first_time": {"tasks": {}, "dev": tids, "reps": 1}}
    for tid in tids:
        t = json.loads((REPO / "tasks" / tid / "task.json").read_text())
        allow["first_time"]["tasks"][tid] = {"conditions": t["conditions"], "profiles": t["profiles"],
                                             "backend": t.get("backend") or {}}
    aw = rd / "bundle-exam.json"
    aw.write_text(json.dumps(allow))
    old = os.environ.get("JH_EXAM")
    os.environ["JH_EXAM"], os.environ["JH_TASKS_DIR"] = str(aw), str(REPO / "tasks")
    try:
        sdir, sver = B.build_src(src_dir=REPO)
    finally:
        if old is None:
            os.environ.pop("JH_EXAM", None)
        else:
            os.environ["JH_EXAM"] = old
    for f in ("floor/view.py", "tasks/kit/episode.py"):   # what the box runs (stage/viewspec.py is host-side)
        if not (sdir / f).exists():
            raise SystemExit(f"the bundle has no {f}: commit the branch first")
    content = B.src_content(sver)
    B._put_bundle(box, sdir, content)
    shutil.rmtree(sdir, ignore_errors=True)
    B.install_library(box, LIB)
    B.install_harness(box, HARNESS)
    LN.ensure_tunnel(box)
    name = f"vs{os.getpid()}"
    gw = f"https://{LN.GATEWAY_HOST}:{LN.TUNNEL_PORT}"
    B.push_secrets(box, name, gateway_url=gw)
    pre = B.preflight_l2(box, a.lab, name, content)
    (rd / "preflight.json").write_text(json.dumps(pre, indent=1))
    ok, why = B.preflight_ok(pre)
    if not ok:
        raise SystemExit(f"L2 preflight failed: {why}")
    log(f"bundle {sver}; L2 preflight ok; run {rd}")
    rdir = f"jh/jane-smoke/jh-id-close-view-{stamp}"
    B.bash(box, f"rm -rf ~/{rdir} && mkdir -p ~/{rdir}", 30)
    half = max(1, a.lanes // 2)
    for group in (("kit", kit_specs), ("p4a", p4a_specs)):
        g, specs = group
        if not specs:
            continue
        if a.lanes % 2:   # an odd lane count: the arms one after the other, each on every lane
            for arm in ("off", "on"):
                sp = [s for s in specs if s["view_arm"] == arm]
                wait_plans(box, rd, {f"{g}-{arm}": start_plan(box, rd, rdir, f"{g}-{arm}", sp, a.lab, content,
                                                              a.lanes, a.port0, a.budget)}, a.budget)
            continue
        subs = {}
        for i, arm in enumerate(("off", "on")):
            sp = [s for s in specs if s["view_arm"] == arm]
            subs[f"{g}-{arm}"] = start_plan(box, rd, rdir, f"{g}-{arm}", sp, a.lab, content, half,
                                            a.port0 + i * half, a.budget)
        wait_plans(box, rd, subs, a.budget)
    B.bash(box, f"rm -rf ~/{rdir}", 60)
    table(rd)


def rows_of(rd: Path) -> list[dict]:
    rows = []
    for f in sorted(rd.rglob("result.json")):
        d = f.parent
        r = json.loads(f.read_text())
        s = json.loads((d / "spec.json").read_text()) if (d / "spec.json").exists() else {}
        h = r.get("hook_results") or {}
        c = h.get("crystal") or {}
        fl = h.get("floor") or c.get("floor") or {}
        jh = s.get("jh") or {}
        reflexes = []
        for x in (d / "jev_calls.jsonl").read_text().splitlines() if (d / "jev_calls.jsonl").exists() else []:
            try:
                y = json.loads(x)
            except ValueError:
                continue
            if y.get("kind") == "decide" and y.get("reflex"):
                reflexes.append(y["reflex"])
        rt = (c.get("cfg") or {}).get("retry_tasks")
        rows.append({"arm": "on" if (s.get("crystal") or {}).get("view") == "narrow" else "off",
                     "scenario": jh.get("scenario") or (fl.get("scenario")), "seed": r.get("seed"),
                     "l2": c.get("l2"), "valid": r.get("valid"), "success": bool(r.get("success")),
                     "view": h.get("view"), "retry_tasks": rt,
                     "retry_ids": [x for x in rt or [] if re.fullmatch(r"T\d{3}", str(x))],
                     "reflexes": reflexes, "jane_calls": int(fl.get("realtime_calls") or 0),
                     "library_errors": c.get("l1_errors_total"), "error": str(r.get("error") or "")[:160],
                     "dir": str(d)})
    return rows


def table(rd) -> None:
    rd = Path(rd)
    rows = rows_of(rd)
    if (rd / "meta.json").exists() and json.loads((rd / "meta.json").read_text()).get("worker") == "jh-id-close":
        (rd / "view-rows.json").write_text(json.dumps(rows, indent=1))   # only into its own run dir
    by: dict = {}
    for x in rows:
        by.setdefault(("/".join(str(x["scenario"]).split("/")[:2]), x["l2"]), {}).setdefault(x["arm"], []).append(x)
    print("scenario | L2 | off: valid won/n | on: valid won/n | clear_spot off/on | retry ids on | view on")
    for (sc, l2), arms in sorted(by.items()):
        def f(xs):
            v = [x for x in xs if x["valid"]]
            return f"{sum(x['success'] for x in v)}/{len(v)}" + (f" ({len(xs) - len(v)} inv)" if len(v) < len(xs) else "")
        off, on = arms.get("off", []), arms.get("on", [])
        cs = lambda xs: sum(1 for x in xs for r in x["reflexes"] if "clear_spot" in r)
        print(f"{sc} | {l2} | {f(off)} | {f(on)} | {cs(off)}/{cs(on)} | "
              f"{sorted({i for x in on for i in x['retry_ids']})} | {sorted({json.dumps(x['view']) for x in on})}")
    on = [x for x in rows if x["arm"] == "on" and x["valid"]]
    off = [x for x in rows if x["arm"] == "off" and x["valid"]]
    print(f"valid on {len(on)} won {sum(x['success'] for x in on)}; off {len(off)} won {sum(x['success'] for x in off)}; "
          f"retry ids in on-arm records {sum(len(x['retry_ids']) for x in on)}; off-arm records with ids "
          f"{sum(1 for x in off if x['retry_ids'])}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "compile"):
        p = sub.add_parser(name)
        p.add_argument("--lab", default=LAB)
        p.add_argument("--worker", default="jh-id-close")
        if name == "run":
            p.add_argument("--box", required=True)
            p.add_argument("--lanes", type=int, default=4)
            p.add_argument("--port0", type=int, required=True)
            p.add_argument("--budget", type=int, default=4800)
            p.add_argument("--tasks", type=lambda x: x.split(","), default=None, help="kit tasks only these (a rerun)")
            p.add_argument("--no-p4a", action="store_true")
    t = sub.add_parser("table")
    t.add_argument("rd")
    a = ap.parse_args()
    if a.cmd == "table":
        table(a.rd)
    elif a.cmd == "compile":
        k, p = compile_arms(a.lab, a.worker)
        from stage import lanes as LN
        for name, sp in (("kit", k), ("p4a", p)):
            print(name, len(sp), LN.batch_module(sp))
            for s in sp:
                print(" ", s["view_arm"], s.get("task"), (s.get("jh") or {}).get("scenario"), s.get("seed"),
                      (s.get("crystal") or {}).get("l2"), (s.get("crystal") or {}).get("view"), s.get("hooks"),
                      ((s.get("params") or {}).get("kit") or {}).get("dressing"), s.get("lab_dressing"))
    else:
        run(a)


if __name__ == "__main__":
    main()
