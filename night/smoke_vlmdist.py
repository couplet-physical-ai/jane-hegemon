"""Smoke of the look model's night refresh (D67, worker vlm-distill): one night on lineage 3's train day shifts with the
real night driver (bubblewrap sandbox, rehearsal service, GPU budget, the refresh on a real lane GPU, real Isaac
rehearsals on --campaign), a scripted night agent (no LLM), a temp lineage-4 exam copy with night.vlm_refresh, and one
VLM candidate whose skill is vlm-l4's smoke-2 adapter (job jh-vlm-smoke-vlm-e2e2-g0-vlm-t-d658ba22e4).

    python -m night.smoke_vlmdist --run /data/jane-hegemon/vlmdist/smoke/lineage-3 --campaign jh-vlmdist \\
        [--step all|exam|day|night|report] [--night '{"lr": 5e-05}'] [--force-ship] [--cand g1-vlmd]

1. exam: pack/exams/lineage-4.json + night.vlm_refresh {max_min 10, max_usd 0.5}; the ship path relaxed (ship_floor 0,
   no repeats, no defer gate: the smoke's library code does not change) -> RUN/exam.json (never the real exam).
2. day: lineage 3's day-41267e1c3961 (train split, not in the smoke-2 adapter's set), copied to
   RUN/rounds/<cand>/shifts/day. RUN is named lineage-3 so the cells keep their lineage's exam checks (vlm/data.py);
   JH_LIBS and JH_MODELS_ROOT point inside RUN, so nothing lands in the real lineage-3 trees.
3. night: run_night with the scripted agent: README's look paragraph, `refresh-look --no-wait`, r2 = r1 (same code)
   + test, a rehearsal of 24 orders while the refresh trains (Isaac lanes busy on the same GPU), the refresh's answer,
   and, when the refresh was kept, a second rehearsal with lib/models/look.json; the driver ships by the relaxed rule.
   --force-ship (a ship-path smoke only): the night keeps the refreshed adapter whatever the rule says; the rule's
   own decision is recorded next to it (decision.real), so the pointer, the rehearsal with the refreshed adapter on
   real lanes (floor/vlm.py loading it) and the ship check run end to end.
4. report: RUN/smoke-report.json (rows, train time and GPU memory, per-question tables, the decision, the shipped
   pointer, the rehearsals' adapters, $).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAND = "g1-vlmd"
DAY_SRC = Path("/data/jane-hegemon/runs/lineage-3/shared/day-41267e1c3961")
E2E2 = Path("/data/jane-hegemon/vlm/smoke/e2e2/smoke-vlm-e2e2/rounds/g0-vlm/vlm.json")
JOB_SET = Path("/data/jane-hegemon/vlm/stage/smoke-vlm-e2e2/g0-vlm/dataset-1795046107")
SEED_LIB = Path("/data/jane-hegemon/libs/base-r1")
HARNESS = ("AGENT.md", "settings.json", "skills/realtime/SKILL.md", "skills/crystallizer/SKILL.md",
           "skills/crystallizer/recipe.json")
ORDERS = 24

AGENT = r"""set -u
cd /work
echo "== the look model paragraph"; awk '/^## The look model/,0' README.md | head -24
OUT=$(timeout 120 refresh-look --no-wait); echo "$OUT"
RID=$(echo "$OUT" | awk '/refresh-look --wait/{print $NF}')
sleep __STAGGER__
cp lib/library/r1.py lib/library/r2.py && sed -i 's/version = "r1"/version = "r2"/' lib/library/r2.py
cp lib/library/test_r1.py lib/library/test_r2.py
ORD=$(ls shiftlogs | grep '^WO-' | head -__N__ | paste -sd, -)
echo "== rehearsal 1 ($ORD)"
timeout 4200 rehearse --orders "$ORD" --wait-min 65 > /work/reh1.txt 2>&1 &
R1=$!
echo "== refresh $RID"; timeout 3000 refresh-look --wait "$RID" --wait-min 48 | tee /work/refresh.txt
wait $R1; cat /work/reh1.txt
if [ -f lib/models/look.json ]; then
  echo "== rehearsal 2 with the refreshed look model"; cat lib/models/look.json
  timeout 4200 rehearse --orders "$ORD" --wait-min 65 | tee /work/reh2.txt
fi
printf '# Night report\n\nsmoke: refresh-look, then rehearsals.\n' > night-report.md
"""


def smoke_exam(run: Path) -> Path:
    e = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
    e["night"] = {**e["night"], "vlm_refresh": {"max_min": 10, "max_usd": 0.5}, "rerun_discordant": 0, "ship_floor": 0}
    e["night"].pop("defer_gate", None)
    e.pop("routing", None)
    e["_doc"] = "vlm-distill smoke (D67): lineage-4.json + night.vlm_refresh, relaxed ship path; NOT a lineage exam"
    p = run / "exam.json"
    p.write_text(json.dumps(e, indent=1) + "\n")
    return p


def copy_day(run: Path) -> list[str]:
    day = run / "rounds" / CAND / "shifts" / "day"
    day.mkdir(parents=True, exist_ok=True)
    got = []
    for d in sorted(DAY_SRC.iterdir()):
        if d.is_dir() and (d / "result.json").is_file():
            spec = json.loads((d / "spec.json").read_text())
            if (spec.get("jh") or {}).get("split") != "train":
                raise SystemExit(f"{d} is not a train shift")
            if not (day / d.name).exists():
                shutil.copytree(d, day / d.name, symlinks=True)
            got.append(d.name)
    return got


def candidate(run: Path, night_over: dict, orders: int = ORDERS) -> Path:
    """RUN/rounds/<cand>/vlm.json (the smoke-2 skill) + the harness: jane/ files, a recipe for a 75 min night with a
    24-order rehearsal, and vlm/config.json = the trained config + `night`."""
    rd = run / "rounds" / CAND
    rd.mkdir(parents=True, exist_ok=True)
    rec = json.loads(E2E2.read_text())
    h = run / f"harness-{CAND}"
    (rd / "vlm.json").write_text(json.dumps(rec, indent=1))
    for rel in HARNESS:
        (h / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / "jane" / rel, h / rel)
    rp = h / "skills" / "crystallizer" / "recipe.json"
    r = json.loads(rp.read_text())
    r.update(night_max_min=75, max_cells=orders)
    r["ship"] = {**(r.get("ship") or {}), "full_set_frac": 0.25}
    rp.write_text(json.dumps(r, indent=2) + "\n")
    (h / "vlm").mkdir(exist_ok=True)
    (h / "vlm" / "config.json").write_text(json.dumps({**rec["config"], "night": {"on": True, **night_over}}, indent=1))
    return h


def force_ship() -> None:
    from vlm import night as VN
    real = VN.decide

    def forced(*a):
        d = real(*a)
        return {**d, "ship": True, "real": dict(d), "why": f"smoke: kept by --force-ship (the rule: {d['why']})"}
    VN.decide = forced


def night(run: Path, h: Path, stagger: int = 0, orders: int = ORDERS) -> dict:
    from night.run import run_night
    from stage import round as R   # reads JH_EXAM at import
    day = run / "rounds" / CAND / "shifts" / "day"
    nd = R.night_dir(run, CAND, 0)
    out_pkg = Path(os.environ["JH_LIBS"]) / "rounds" / run.name / CAND
    tags: dict = {}

    def rehearse_fn(cells, library_pkg_dir, baseline_pkg_dir, rerun: int = 0, deadline=None) -> dict:
        uniq = {}
        for c in cells:
            uniq.setdefault((c["scenario"], int(c["seed"])), c)
        cells = list(uniq.values())
        tag = R.sha8(str(library_pkg_dir), str(time.time()))
        tags[str(library_pkg_dir)] = tag
        dl = {"deadline": deadline} if deadline is not None else {}
        with cf.ThreadPoolExecutor(2) as ex:
            a = ex.submit(R.arm, run, CAND, "rehearse", "train", cells, Path(library_pkg_dir), False, h, False,
                          f"rehearse-{tag}-new", **dl)
            base = Path(baseline_pkg_dir)
            b = ex.submit(R.arm, run, CAND, "rehearse", "train", cells, base, False, h, False, f"rehearse-{tag}-old",
                          f"rehearse-base-{R.files_sha(base)}", **dl)
            return {"new": a.result(), "old": b.result()}

    recipe = json.loads((h / "skills/crystallizer/recipe.json").read_text())
    if stagger:   # the rehearsal's lanes are planned from a capacity probe taken while the refresh holds the GPU
        import subprocess
        import threading

        def probe():
            time.sleep(max(10, stagger - 40))
            subprocess.run(["timeout", "300", "python3", "-m", "fleet", "status", "--json", "--no-quota"], cwd=str(REPO),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=320)
        threading.Thread(target=probe, daemon=True).start()
    res = run_night(round_dir=nd, library_in=SEED_LIB, shift_dirs=[day], harness_dir=h, settings=recipe,
                    rehearse_fn=rehearse_fn, library_out=out_pkg, events_path=run / "events.jsonl", candidate=CAND,
                    rule=R.exam_night_rule(R.EXAM),
                    driver={"agent_cmd": ["bash", "-c", AGENT.replace("__N__", str(orders)).replace(
                        "__STAGGER__", str(stagger))], "keep_night_dir": True})
    (nd / "night" / "night.json").write_text(json.dumps(res, indent=1, default=str))
    return res


def report(run: Path) -> dict:
    nd = run / "rounds" / CAND / "night"
    res = json.loads((nd / "night.json").read_text())
    look = res.get("look_refresh") or {}
    recs = [json.loads(p.read_text()) for p in sorted((nd / "look").glob("refresh-*.json"))]
    rehs = []
    for r in res.get("rehearsals") or []:
        rehs.append({k: r.get(k) for k in ("n", "status", "orders", "wins", "losses", "wall_s", "error")})
    adapters = {}
    for sd in sorted((run / "rounds" / CAND / "shifts").glob("rehearse-*")):
        for c in sorted(sd.iterdir())[:1]:
            try:
                spec = json.loads((c / "spec.json").read_text())
                adapters[sd.name] = ((spec.get("floor") or {}).get("vlm") or {}).get("adapter_sha256", "")[:16]
            except (OSError, ValueError):
                pass
    return {"shipped": res.get("shipped"), "ship_reason": res.get("ship_reason"), "usd": res.get("usd"),
            "gpu_usd": res.get("gpu_usd"), "wall_s": res.get("wall_s"), "look_refresh": look,
            "refresh_records": [{k: r.get(k) for k in ("id", "status", "why", "box", "usd", "wall_s", "set", "decision",
                                                        "memory", "timing", "train", "box_run", "stored", "tables")}
                                for r in recs],
            "rehearsals": rehs, "rehearsal_adapters": adapters, "library_out": res.get("library_out")}


def main(argv=None) -> int:
    global CAND
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="/data/jane-hegemon/vlmdist/smoke/lineage-3")
    ap.add_argument("--campaign", default="jh-vlmdist")
    ap.add_argument("--step", default="all", choices=["all", "exam", "day", "night", "report"])
    ap.add_argument("--night", default="{}", help="extra keys of the candidate's night block (JSON)")
    ap.add_argument("--force-ship", action="store_true")
    ap.add_argument("--orders", type=int, default=ORDERS, help="orders a rehearsal covers")
    ap.add_argument("--stagger", type=int, default=0, help="s between the refresh and the rehearsal (0: at once)")
    ap.add_argument("--cand", default="g1-vlmd")
    a = ap.parse_args(argv)
    CAND = a.cand
    run = Path(a.run)
    if "/runs/lineage-" in str(run) or run.name != "lineage-3":
        raise SystemExit("RUN must be a scratch dir named lineage-3, never under runs/")
    run.mkdir(parents=True, exist_ok=True)
    for k in ("JH_LANE_CAMPAIGNS", "JH_MJ_LANE_CAMPAIGNS", "JH_TRAIN_CAMPAIGNS"):
        os.environ[k] = a.campaign
    os.environ["JH_LIBS"] = str(run / "libs")
    os.environ["JH_MODELS_ROOT"] = str(run / "models")
    os.environ["JH_LOOK_JOB_SET"] = str(JOB_SET)
    os.environ["JH_EXAM"] = str(smoke_exam(run))
    steps = {"exam", "day", "night", "report"} if a.step == "all" else {a.step}
    t = json.loads((run / "timing.json").read_text()) if (run / "timing.json").exists() else {}
    if "day" in steps:
        t[f"day_shifts_{CAND}"] = len(copy_day(run))
    if "night" in steps:
        if a.force_ship:
            force_ship()
        h = candidate(run, json.loads(a.night), a.orders)
        t0 = time.time()
        res = night(run, h, a.stagger, a.orders)
        t[f"night_s_{CAND}"] = round(time.time() - t0, 1)
        print(json.dumps({k: res.get(k) for k in ("shipped", "ship_reason", "usd", "gpu_usd", "library_out")}),
              flush=True)
    (run / "timing.json").write_text(json.dumps(t, indent=1))
    if "report" in steps:
        rep = report(run)
        (run / f"smoke-report-{CAND}.json").write_text(json.dumps(rep, indent=1, default=str))
        print(json.dumps(rep, indent=1, default=str)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
