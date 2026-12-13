"""The DYNAMICS gates' devbox side (L13 B6 / B8): plans for the box, the re-judge of pulled episodes from their saved
states, the gate verdicts, the xeng-layout view for the MuJoCo-replay contact audit and frame sheets, and the offline
package checks (G-D1 lint + seed freshness). Stdlib only. The exact box commands: research/L13/dynamics/r1-exam.md.

    python3 -m tasks.kit.dyn.gates plan  --gate oracle|frdyn|hold|library [--lib-prefix P] --task TID
                                         [--conds nominal,v:lat0,v:lat20] [--offsets 16-19] [--repeat N] --out plan.json
    python3 -m tasks.kit.dyn.gates judge DIR [--json OUT]      re-judge every episode under DIR (G-D4): saved states
                                                                 vs the box's result.json; card lines; run scores
    python3 -m tasks.kit.dyn.gates verdict --gate oracle|frdyn DIR
    python3 -m tasks.kit.dyn.gates same DIR_A DIR_B             determinism / reproduce (G-D2, G-D7): per episode the
                                                                 credits and every attempt's trajectory sha equal
    python3 -m tasks.kit.dyn.gates noise DIR_A DIR_B [--json]   B8: per-scenario mean / SD of the run score, the paired
                                                                 difference SD and SE between two runs on the same cells
    python3 -m tasks.kit.dyn.gates xeng DIR OUT                 OUT/rows.jsonl + OUT/arm/seedNNNN.npz (symlinks) in the
                                                                 carded layout (scratch/jh-l13-dyn/xeng4 arm_audit.py,
                                                                 xeng5 sheet5.py); OUT/map.json names each pseudo seed
    python3 -m tasks.kit.dyn.gates check TID                    G-D1 offline: Veil lint of the work order / station
                                                                 label, the seed check (task, seed) over /data
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
from pathlib import Path

from . import judge as DJ
from . import spec as DS

REPO = Path(__file__).resolve().parents[3]
ORACLE_MIN = 0.90       # G-D5 (ladder.md 4; l13-build.md 6)
FRDYN_MAX = 0.60        # G-D6 headroom (D83's frozen-reference rule)


def _offsets(s: str) -> list[int]:
    out = []
    for part in s.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def plan(task: str, gate: str, conds: list[str] | None, offsets: list[int], lib_prefix: str | None = None,
         repeat: int = 1, profile: str = "reg", page: str = "gate") -> dict:
    """page "gate": the gates' own seeds (spec.gate_seed, 980000 + 20 x cell + offset); "exam": the kit's seeds
    (960000 + ...; offsets 16..19 only: the D41 validation offsets, never a scored cell)."""
    td = REPO / "tasks" / task
    t = DS.load(td)
    if gate == "library":
        if not lib_prefix:
            raise SystemExit("--gate library needs --lib-prefix (the installed library's jhlib_<sha8>)")
        src = DS.reflex_library(lib_prefix)
    elif gate == "hold":
        src = DS.reflex_hold()
    else:
        src = DS.reflex_ref(gate)
    eps = []
    for c in conds or t["conditions"]:
        for o in offsets:
            if page == "exam" and o not in range(16, 20):
                raise SystemExit(f"exam-page offset {o}: only the validation offsets 16..19")
            s = DS.cell_seed(t, c, profile, o) if page == "exam" else DS.gate_seed(t, c, profile, o)
            for r in range(repeat):
                e = DS.episode_spec(td, c, profile, s, src, rep=o)
                e["scenario"] = f"{task}/{c}/{profile}"
                if repeat > 1:
                    e["policy"] = f"{e['policy']}-r{r}"
                eps.append(e)
    return {"episodes": eps}


def episodes(d: Path) -> list[Path]:
    return sorted(p.parent for p in Path(d).rglob("spec.json") if (p.parent / "result.json").exists())


def rejudge(d) -> dict:
    """Every episode under d (a dir or a list of dirs): the box's result vs the saved states' re-judge; -> {rows,
    mismatches, card}."""
    rows, mism, results = [], [], []
    roots = [Path(x) for x in d] if isinstance(d, (list, tuple)) else [Path(d)]
    for ep, d in ((e, r) for r in roots for e in episodes(r)):
        spec = json.loads((ep / "spec.json").read_text())
        box = json.loads((ep / "result.json").read_text())
        dyn = spec["params"]["dyn"]
        t = DS.load(REPO / "tasks" / dyn["tid"])
        if not box.get("valid") and box.get("dyn") is None:
            rows.append(dict(ep=str(ep.relative_to(d)), scenario=spec.get("scenario"), valid=False,
                             why=box.get("invalid_reason"), run_score=None))
            results.append(box)
            continue
        again = DJ.judge_dir(ep, t)
        same = (again["valid"] == box["valid"] and again["dyn"]["credits"] == box["dyn"]["credits"])
        if not same:
            mism.append(str(ep.relative_to(d)))
        results.append(again)
        rows.append(dict(ep=str(ep.relative_to(d)), scenario=spec.get("scenario") or f"{dyn['tid']}/{dyn['condition']}/{dyn['profile']}",
                         seed=dyn["seed"], source=dyn["reflex"]["source"], valid=again["valid"], why=again["invalid_reason"],
                         run_score=again["dyn"]["run_score"], credits=again["dyn"]["credits"],
                         traj_shas=box.get("traj_shas"), wall_s=box.get("wall_s"), same_as_box=same))
    unjudged = sum(1 for r in results for a in ((r.get("dyn") or {}).get("attempts") or []) if a.get("invalid"))
    return dict(rows=rows, mismatches=mism, card=DJ.card_lines(results), unjudged_attempts=unjudged,
                invalid_fraction=(sum(not r["valid"] for r in rows) / len(rows)) if rows else None)


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def verdict(gate: str, d) -> dict:
    j = rejudge(d)
    ok_rows = [r for r in j["rows"] if r["valid"]]
    by = {}
    for r in ok_rows:
        by.setdefault(r["scenario"], []).append(r["run_score"])
    per = {k: round(_mean(v), 4) for k, v in sorted(by.items())}
    if gate == "oracle":
        nom = [v for k, v in by.items() if k.split("/")[1] == "nominal" for v in v]
        m = _mean(nom)
        ok = m is not None and m >= ORACLE_MIN
        rule = f"oracle mean run score on nominal cells >= {ORACLE_MIN}"
    elif gate == "frdyn":
        m = _mean([r["run_score"] for r in ok_rows])
        ok = m is not None and m <= FRDYN_MAX
        rule = f"FR-dyn mean run score over every dynamics cell <= {FRDYN_MAX} (K_D,ref)"
    else:
        m, ok, rule = _mean([r["run_score"] for r in ok_rows]), None, "report only"
    att = [a for r in ok_rows for a in [r["credits"]]]
    per_attempt = _mean([c for cs in att for c in cs])
    return dict(gate=gate, rule=rule, mean=None if m is None else round(m, 4), pass_=ok, per_scenario=per,
                per_attempt_success=None if per_attempt is None else round(per_attempt, 4), episodes=len(j["rows"]),
                valid=len(ok_rows), invalid_fraction=j["invalid_fraction"], mismatches=j["mismatches"],
                unjudged_attempts=j["unjudged_attempts"], card=j["card"])


def _key(r):
    return (r["scenario"], r["seed"], r["ep"].split("/")[-2].split("-r")[0])


def same(a: Path, b: Path) -> dict:
    ra = {_key(r): r for r in rejudge(a)["rows"] if r.get("seed") is not None}
    rb = {_key(r): r for r in rejudge(b)["rows"] if r.get("seed") is not None}
    common = sorted(set(ra) & set(rb))
    diff = [list(k) for k in common if (ra[k]["credits"], ra[k]["traj_shas"]) != (rb[k]["credits"], rb[k]["traj_shas"])]
    cred = [list(k) for k in common if ra[k]["credits"] != rb[k]["credits"]]
    return dict(episodes=len(common), traj_or_credit_differences=diff, credit_differences=cred,
                only_a=len(set(ra) - set(rb)), only_b=len(set(rb) - set(ra)), pass_=bool(common) and not diff)


def noise(a: Path, b: Path) -> dict:
    """B8 (scoring.md 9): per scenario the run score's mean and SD over its cells, and the paired difference
    (same cells, two runs) SD and SE; the pooled SE of the dynamics part's mean."""
    ra = {(r["scenario"], r["seed"]): r for r in rejudge(a)["rows"] if r["valid"]}
    rb = {(r["scenario"], r["seed"]): r for r in rejudge(b)["rows"] if r["valid"]}
    out, diffs = {}, []
    for sc in sorted({k[0] for k in ra} | {k[0] for k in rb}):
        xa = [ra[k]["run_score"] for k in ra if k[0] == sc]
        xb = [rb[k]["run_score"] for k in rb if k[0] == sc]
        dd = [ra[k]["run_score"] - rb[k]["run_score"] for k in ra if k[0] == sc and k in rb]
        diffs += dd
        out[sc] = dict(n_a=len(xa), mean_a=_mean(xa), sd_a=statistics.stdev(xa) if len(xa) > 1 else None,
                       n_b=len(xb), mean_b=_mean(xb), sd_b=statistics.stdev(xb) if len(xb) > 1 else None,
                       paired_n=len(dd), paired_sd=statistics.stdev(dd) if len(dd) > 1 else None)
    se = statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) > 1 else None
    return dict(per_scenario=out, paired_n=len(diffs), paired_mean=_mean(diffs),
                paired_sd=statistics.stdev(diffs) if len(diffs) > 1 else None, paired_se=se,
                tol_2_56_se=None if se is None else 2.56 * se)


def judge_of(ep: Path) -> dict:
    tid = json.loads((Path(ep) / "spec.json").read_text())["params"]["dyn"]["tid"]
    return DS.load(REPO / "tasks" / tid)["dyn"]["judge"]


def xeng(d: Path, out: Path) -> dict:
    out = Path(out)
    (out / "arm").mkdir(parents=True, exist_ok=True)
    mp, n = {}, 0
    with open(out / "rows.jsonl", "w") as f:
        for ep in episodes(d):
            for k in range(5):
                a = DJ.read_attempt(ep / f"att{k}.json.gz")
                npz = ep / "arm" / f"a{k}.npz"
                if a is None or not npz.exists():
                    continue
                pseudo = n
                n += 1
                if pseudo > 9999:
                    raise SystemExit("more than 10000 attempts: split the directory")
                cs = [[c["link"], c["other"], c["f_max"], c["steps"], c["t_first"], c["t_last"], c["points_max"]]
                      for c in a.get("contacts") or []]
                f.write(json.dumps(dict(kind="attempt", seed=pseudo, success=a["runner_success"],
                                        fell_off=DJ.task_verdict(a, judge_of(ep))["fell"],
                                        traj_sha=a.get("traj_sha"), contacts=cs)) + "\n")
                dst = out / "arm" / f"seed{pseudo:04d}.npz"
                if dst.exists() or dst.is_symlink():
                    dst.unlink()
                os.symlink(npz.resolve(), dst)
                mp[f"{pseudo:04d}"] = dict(ep=str(ep), k=k, seed=a["meta"]["seed"])
    (out / "map.json").write_text(json.dumps(mp, indent=0))
    return dict(attempts=n, out=str(out))


def check(task: str, scan: bool = True) -> dict:
    td = REPO / "tasks" / task
    t = DS.load(td)
    from veil import core as V  # noqa: PLC0415
    texts = {"work_order": t.get("work_order"), "station_label": t.get("station_label")}
    hits = {k: [h.word for h in V.lint(str(v or ""), where=k)] for k, v in texts.items()}
    ids = [k for k, v in texts.items() if not v or task.lower() in str(v).lower()]
    out = dict(lint_pass=not any(hits.values()) and not ids, lint_hits={k: v for k, v in hits.items() if v}, empty_or_id=ids)
    if scan:
        from stage import seedcheck as SC  # noqa: PLC0415
        e = {"reps": 10, "dynamics": {"tasks": {task: {}}, "reps": 10}}
        r = SC.ft_check(e, 13, Path(os.environ.get("JH_ROOT", "/data/jane-hegemon")), REPO)
        overl = {k: v for k, v in r["overlaps"].items() if v}
        out["seeds"] = dict(pass_=not r["problems"] and not overl, planned=r["n"], problems=r["problems"], overlaps=overl)
    out["pass_"] = out["lint_pass"] and (out.get("seeds") or {}).get("pass_", True)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--gate", required=True, choices=("oracle", "frdyn", "trap04", "hold", "library"))
    p.add_argument("--task", required=True)
    p.add_argument("--page", default="gate", choices=("gate", "exam"))
    p.add_argument("--shards", type=int, default=1, help="write OUT.0.json .. OUT.<n-1>.json (round-robin)")
    p.add_argument("--conds", default=None)
    p.add_argument("--offsets", default="0-7")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--lib-prefix", default=None)
    p.add_argument("--out", required=True)
    j = sub.add_parser("judge")
    j.add_argument("dir", nargs="+")
    j.add_argument("--json", default=None)
    v = sub.add_parser("verdict")
    v.add_argument("--gate", required=True, choices=("oracle", "frdyn", "trap04", "hold", "library"))
    v.add_argument("dir", nargs="+")
    v.add_argument("--json", default=None)
    s = sub.add_parser("same")
    s.add_argument("a")
    s.add_argument("b")
    n = sub.add_parser("noise")
    n.add_argument("a")
    n.add_argument("b")
    n.add_argument("--json", default=None)
    x = sub.add_parser("xeng")
    x.add_argument("dir")
    x.add_argument("out")
    c = sub.add_parser("check")
    c.add_argument("task")
    c.add_argument("--no-scan", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        pl = plan(a.task, a.gate, a.conds.split(",") if a.conds else None, _offsets(a.offsets), a.lib_prefix, a.repeat,
                  page=a.page)
        if a.shards <= 1:
            Path(a.out).write_text(json.dumps(pl, indent=1))
            print(f"{len(pl['episodes'])} episodes -> {a.out}")
            return 0
        stem = a.out[:-5] if a.out.endswith(".json") else a.out
        for i in range(a.shards):
            sh = {"episodes": pl["episodes"][i::a.shards]}
            Path(f"{stem}.{i}.json").write_text(json.dumps(sh, indent=1))
            print(f"{len(sh['episodes'])} episodes -> {stem}.{i}.json")
        return 0
    if a.cmd == "judge":
        r = rejudge(a.dir)
    elif a.cmd == "verdict":
        r = verdict(a.gate, a.dir)
    elif a.cmd == "same":
        r = same(Path(a.a), Path(a.b))
    elif a.cmd == "noise":
        r = noise(Path(a.a), Path(a.b))
    elif a.cmd == "xeng":
        r = xeng(Path(a.dir), Path(a.out))
    else:
        r = check(a.task, scan=not a.no_scan)
    txt = json.dumps(r, indent=1, default=float)
    if getattr(a, "json", None):
        Path(a.json).write_text(txt)
    print(txt if len(txt) < 20000 else txt[:20000] + "\n... (truncated; --json for all)")
    return 0 if r.get("pass_", True) is not False else 1


if __name__ == "__main__":
    sys.exit(main())
