"""Era-2 step-2 "challenge reaches Jane" smoke (overseer ruling, all families; Hegemon Nov 24): a kit task's validation
cells with Jane ON (L2 on, realtime on), on lineage 9's seed champion (harness runs/lineage-9/seed-harness + library
runs/lineage-9/seed-library, sha 4e311201, read-only), through the round's own compile path (stage.ftexam with
l2_on=True, stage.round.exam_hooks with lineage 9's exam and the lab pin of the run, the task's own kit dressing), the
floor hook, the Veil, Jev and Jane. Built from era2-freeze-l9's lineage-9 smoke (scratch/era2-freeze-l9/smoke.py +
smoketab.py), generalised to any kit task package in the worktree. Validation offsets only (D41: +16..+19 of each
task's blocks): never an exam seed. Runs under sealed/ft-validate/_jane-smoke/<worker>-<stamp>/ (exposure data, 0700).

The count the ruling asks for, per (task, condition): cells won with >= 1 Jane call (every call of a won cell precedes
its success: the episode ends at the success), cells won with 0 calls, cells lost with >= 1 call, cells lost with 0
calls, plus how many cells had a Jane decision accepted (an attempt's next action from Jane, src `l2j`).

    cd <your worktree>     # the task packages under tasks/, built (isaac/ present)
    python3 scripts/era2_jane_smoke.py compile T953 [--conds v:a,v:b] [--profiles reg,hard] [--offsets 16,17]
    python3 ~/src/jane-hegemon/scripts/era2_box.py run --worker W --box i-... --lanes 4 --lab-commit 0c2757a -- \\
        python3 scripts/era2_jane_smoke.py run T953 T954 --worker W --box {box} --lanes {lanes} --port0 {port0}
    python3 scripts/era2_jane_smoke.py table <run dir>

Defaults: every non-nominal condition, profiles reg+hard, offsets 16,17 (4 cells per condition), lab 0c2757a (the
box's ~/jh/lab/<lab> must exist; `era2_box.py labcheck`). `--nominal` adds the nominal cells (L2 on too).
"""
from __future__ import annotations

import argparse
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


def log(m: str) -> None:
    print(time.strftime("%H:%M:%S ") + m, flush=True)


def exam_doc(lab: str) -> dict:
    ex = json.loads(EXAM_P.read_text())
    ex["lab_commit"] = lab
    return ex


def plan_cells(tids: list[str], conds: list[str] | None, profiles: list[str], offsets: list[int], nominal: bool):
    import tasks.kit as K
    out, fam = [], {}
    for tid in tids:
        t = K.load(REPO / "tasks" / tid)
        fam[tid] = int(t.get("family") or 0)
        cs = [c for c in t["conditions"] if (c != "nominal" or nominal) and (not conds or c in conds or c == "nominal")]
        for c in cs:
            for p in profiles:
                if p not in t["profiles"]:
                    raise SystemExit(f"{tid}: profile {p} not in the task")
                for o in offsets:
                    if o not in (16, 17, 18, 19):
                        raise SystemExit("validation offsets only: 16..19 (D41)")
                    out.append({"scenario": f"{tid}/{c}/{p}", "seed": K.seed_for(t, c, p, o), "rep": o - 16})
    return out, fam


def compile_all(tids, conds, profiles, offsets, nominal, lab: str, candidate: str):
    import tasks.kit as K
    from stage import ftexam
    from stage import round as R
    from tasks import validate as V
    cells, fam = plan_cells(tids, conds, profiles, offsets, nominal)
    specs = ftexam.compile_ft_cells(cells, "dev", "jane-smoke", True, library_pkg=LIB, harness_dir=HARNESS,
                                    candidate=candidate, validation=True, tasks_root=REPO / "tasks")
    specs = R.exam_hooks(exam_doc(lab), specs)
    out = []
    for tid in tids:   # the task's own kit dressing key (tasks.validate.dressed), as its validation runs it
        t = K.load(REPO / "tasks" / tid)
        out += V.dressed(t, [s for s in specs if str(s.get("task")) == tid])
    return out, fam


def run(a) -> None:
    from stage import box as B
    from stage import lanes as LN
    tids = a.tids
    specs, fam = compile_all(tids, a.conds, a.profiles, a.offsets, a.nominal, a.lab, f"jane-smoke-{a.worker}")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    SEALED.mkdir(parents=True, exist_ok=True)
    os.chmod(SEALED, 0o700)
    rd = SEALED / f"{a.worker}-{stamp}"
    rd.mkdir(parents=True)
    os.chmod(rd, 0o700)
    mod = LN.batch_module(specs)
    (rd / "plan.json").write_text(json.dumps({"episodes": specs}, indent=1, default=str))
    (rd / "meta.json").write_text(json.dumps({
        "box": a.box, "lab": a.lab, "lanes": a.lanes, "port0": a.port0, "n": len(specs), "module": mod,
        "library": str(LIB), "harness": str(HARNESS), "exam": str(EXAM_P), "family": fam, "tasks": tids,
        "jh_commit": os.popen("git rev-parse HEAD").read().strip(), "started": stamp, "worker": a.worker}, indent=1))
    log(f"{len(specs)} specs, module {mod}, run {rd}")
    box = B.own_box(a.box)
    allow = {"first_time": {"tasks": {}, "dev": list(tids), "reps": 1}}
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
    for tid in tids:
        if not (sdir / "tasks" / tid / "task.json").exists():
            raise SystemExit(f"the bundle has no tasks/{tid}")
    content = B.src_content(sver)
    B._put_bundle(box, sdir, content)
    shutil.rmtree(sdir, ignore_errors=True)
    B.install_library(box, LIB)
    B.install_harness(box, HARNESS)
    LN.ensure_tunnel(box)
    name = f"js{os.getpid()}"
    gw = f"https://{LN.GATEWAY_HOST}:{LN.TUNNEL_PORT}"
    B.push_secrets(box, name, gateway_url=gw)
    pre = B.preflight_l2(box, a.lab, name, content)
    (rd / "preflight.json").write_text(json.dumps(pre, indent=1))
    ok, why = B.preflight_ok(pre)
    if not ok:
        raise SystemExit(f"L2 preflight failed: {why}")
    log(f"bundle {sver}; L2 preflight ok")
    B.push_secrets(box, name, gateway_url=gw)
    rdir = f"jh/jane-smoke/{a.worker}-{stamp}"
    B.bash(box, f"rm -rf ~/{rdir} && mkdir -p ~/{rdir}", 30)
    if B.rsync(box, str(rd / "plan.json"), f"{rdir}/plan.json", 120) != 0:
        raise SystemExit("rsync plan")
    from tasks import validate as V   # D109 rule 3: JH_LANE_BOOT=paused -> the box's batch boots its servers paused
    cmd = (f"set -a; . /dev/shm/jh_env_{name}; set +a; rm -f /dev/shm/jh_env_{name}; {B.env_prelude(a.lab, content)}{V.boot_export()}; "
           f"timeout {a.budget} python -u -m {mod} --plan ~/{rdir}/plan.json --out ~/{rdir}/out --lanes {a.lanes} "
           f"--port0 {a.port0} --episode-timeout 2400")
    rc, out, err = B.bash(box, f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{rdir}/batch.log 2>&1 < /dev/null & "
                               f"echo $! > ~/{rdir}/batch.pid; echo started", 60)
    if "started" not in out:
        raise SystemExit(f"start: {err[-300:]}")
    t0 = time.time()
    while True:
        time.sleep(30)
        rc, out, _ = B.bash(box, f"P=$(cat ~/{rdir}/batch.pid); if [[ \"$P\" =~ ^[0-9]+$ ]] && kill -0 $P 2>/dev/null; "
                                 f"then echo RUNNING; else echo DONE; fi; find ~/{rdir}/out -name result.json | wc -l", 60)
        if "DONE" in out:
            break
        if time.time() - t0 > a.budget + 300:
            B.bash(box, f"P=$(cat ~/{rdir}/batch.pid); [[ \"$P\" =~ ^[0-9]+$ ]] && [ \"$P\" -gt 1 ] && kill -TERM -$P", 30)
            break
        log(f"{out.split()[-1] if out.split() else '?'}/{len(specs)} episodes")
    rc = B.rsync(box, f"{rdir}/", str(rd) + "/", 900, down=True,
                 extra=["--exclude", "*.mp4", "--exclude", "*.mcap", "--exclude", "_stage"])
    if rc != 0:   # never delete the box-side copy of a run that was not copied back (Nov 24: a box stopped mid-copy)
        raise SystemExit(f"copy back failed (rsync rc {rc}): the run stays on the box at ~/{rdir}; copy it, then remove it")
    B.bash(box, f"rm -rf ~/{rdir}", 60)
    log(f"done in {round(time.time() - t0)} s: {rd}")
    table(rd)


def rows_of(rd: Path) -> list[dict]:
    meta = json.loads((rd / "meta.json").read_text())
    fam = meta.get("family") or {}
    rows = []
    for f in sorted((rd / "out").rglob("result.json")):
        d = f.parent
        r = json.loads(f.read_text())
        s = json.loads((d / "spec.json").read_text()) if (d / "spec.json").exists() else {}
        jh = s.get("jh") or {}
        h = r.get("hook_results") or {}
        c = h.get("crystal") or {}
        fl = h.get("floor") or c.get("floor") or {}
        txt = "".join(p.read_text(errors="replace") for p in (d / "episode.log", f) if p.exists())
        acts = [((x.get("jev_next") or {}).get("action"), (x.get("jev_next") or {}).get("src")) for x in c.get("attempts") or []]
        sc = jh.get("scenario") or f"{r.get('task')}/{r.get('condition')}"
        rows.append({
            "task": r.get("task"), "fam": fam.get(str(r.get("task")), "?"), "scenario": sc,
            "condition": sc.split("/")[1] if sc.count("/") >= 2 else r.get("condition"), "seed": r.get("seed"),
            "l2": c.get("l2") or fl.get("l2"), "valid": r.get("valid"), "success": bool(r.get("success")),
            "mode": r.get("failure_mode"), "wall_s": r.get("wall_s"),
            "jane_calls": int(fl.get("realtime_calls") or 0), "jane_by_kind": fl.get("realtime_by_kind"),
            "jane_decided": sum(1 for _, src in acts if src == "l2j"), "next_actions": acts,
            "withheld_fired": [w.get("id") for w in c.get("withheld_fired") or []],
            "veil_violations": fl.get("veil_violations"), "leak": bool(re.search(r"LeakError", txt)),
            "error": str(r.get("error") or "")[:200]})
    return rows


def table(rd) -> None:
    rd = Path(rd)
    rows = rows_of(rd)
    (rd / "rows.json").write_text(json.dumps(rows, indent=1))
    for x in rows:
        print(json.dumps({k: x[k] for k in ("scenario", "seed", "valid", "success", "mode", "jane_calls", "jane_decided",
                                             "withheld_fired", "next_actions", "veil_violations", "leak")}))
    print("--- per task x condition (valid cells): won with Jane calls / won with 0 calls / lost with calls / lost with 0 "
          "calls; cells with a Jane decision; Jane calls in won cells")
    by: dict = {}
    for x in rows:
        if x["valid"]:
            by.setdefault((x["task"], x["condition"]), []).append(x)
    for (tid, cond), xs in sorted(by.items()):
        wc = sum(1 for x in xs if x["success"] and x["jane_calls"] > 0)
        w0 = sum(1 for x in xs if x["success"] and x["jane_calls"] == 0)
        lc = sum(1 for x in xs if not x["success"] and x["jane_calls"] > 0)
        l0 = sum(1 for x in xs if not x["success"] and x["jane_calls"] == 0)
        print(f"{tid} {cond}: n {len(xs)}; won+calls {wc}, won 0 calls {w0}, lost+calls {lc}, lost 0 calls {l0}; "
              f"Jane decided in {sum(1 for x in xs if x['jane_decided'])}; calls preceding success "
              f"{sum(x['jane_calls'] for x in xs if x['success'])}; reaches Jane: {'YES' if wc >= 1 else 'NO'}")
    print(f"invalid {sum(1 for x in rows if not x['valid'])}, leaks {sum(1 for x in rows if x['leak'])}, veil violations "
          f"{sum(x['veil_violations'] or 0 for x in rows)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "compile"):
        p = sub.add_parser(name)
        p.add_argument("tids", nargs="+")
        p.add_argument("--conds", type=lambda s: [x for x in s.split(",") if x], default=None)
        p.add_argument("--profiles", type=lambda s: s.split(","), default=["reg", "hard"])
        p.add_argument("--offsets", type=lambda s: [int(x) for x in s.split(",")], default=[16, 17])
        p.add_argument("--nominal", action="store_true")
        p.add_argument("--lab", default=LAB)
        p.add_argument("--worker", default=os.environ.get("USER", "w"))
        if name == "run":
            p.add_argument("--box", required=True)
            p.add_argument("--lanes", type=int, default=4)
            p.add_argument("--port0", type=int, required=True)
            p.add_argument("--budget", type=int, default=5400)
    t = sub.add_parser("table")
    t.add_argument("rd")
    a = ap.parse_args()
    if a.cmd == "table":
        table(a.rd)
    elif a.cmd == "compile":
        specs, fam = compile_all(a.tids, a.conds, a.profiles, a.offsets, a.nominal, a.lab, "jane-smoke-compile")
        from stage import lanes as LN
        print(len(specs), LN.batch_module(specs), fam)
        for s in specs:
            print(s.get("task"), (s.get("jh") or {}).get("scenario"), s.get("seed"), (s.get("crystal") or {}).get("l2"),
                  ((s.get("floor") or {}).get("realtime") or {}).get("on"), s.get("hooks"),
                  ((s.get("params") or {}).get("kit") or {}).get("dressing"))
    else:
        run(a)


if __name__ == "__main__":
    main()
