"""(jh-paused-boot copy of /data/jane-hegemon/scratch/era2-actuator/pnp.py for D109 rule 4: PNP_LAB_BOOT=paused exports LAB_BOOT=paused on the box; everything else as the original.)
(era2-actuator copy of era2-pads/pnp.py: D103 actuators ideal vs recorded, 24 cells per arm, validation offsets +16/+17 of a fresh 962200 block (parity range))
Pick-and-place parity for the finger-pad switch (era2-pads, D99 note 8): the D83 frozen reference (L2 off) on
lineage 9's P4a conditions x reg/hard x 8 parity seeds = 96 cells per arm, every arm on ONE box, the same cells and
seeds. Cells are ordered seed-index outer so any prefix covers all 12 condition x profile pairs (arms run side by side).

    cd /data/jane-hegemon/wt/era2-pads
    python3 /data/jane-hegemon/scratch/era2-pads/pnp.py run NAME --tree <box lab tree> --lanes 2 --port0 P [--box ID]
    python3 /data/jane-hegemon/scratch/era2-pads/pnp.py pull NAME [...]
    python3 /data/jane-hegemon/scratch/era2-pads/pnp.py table NAME [...]
    python3 /data/jane-hegemon/scratch/era2-pads/pnp.py pairs A B   # paired flips, difference and its interval
"""
from __future__ import annotations

import json
import math
import os
import shlex
import sys
import time
from pathlib import Path

REPO = Path(os.environ.get("PNP_REPO", "/data/jane-hegemon/wt/era2-actuator"))   # any jane-hegemon worktree
sys.path.insert(0, str(REPO))
BOX = os.environ.get("ACT_BOX", "i-0ddb65a7dbe317504")
OUT = Path(os.environ.get("PNP_OUT", "/data/jane-hegemon/scratch/era2-actuator/pnp"))
CONDS = ("nominal", "v1:nudge_boat", "v1:pose_far", "v1:different_ball", "v2:camera_dropouts", "v2:missing_object")
PROFILES = ("reg", "hard")
NSEED = int(os.environ.get("PNP_NSEED", "2"))   # 8 -> 96 cells per arm (the assembled lineage-10 parity)
REF = Path("/data/jane-hegemon/stage/reference/ref-r1rs-2c7c6cb5")


def log(m):
    print(time.strftime("%H:%M:%S ") + m, flush=True)


def cells() -> list[dict]:
    pairs = [(c, p) for c in CONDS for p in PROFILES]
    out = []
    for k in range(NSEED):   # seed index outer: a prefix of the queue covers every condition x profile
        for i, (c, p) in enumerate(pairs):
            s = (962200 + 20 * i + 16 + k if NSEED <= 4 else int(os.environ.get("PNP_SEED_BASE", "962600")) + 10 * i + k)   # parity range 962000-962999 (stage/exam.py); NSEED <= 4: validation offsets +16..+19, never an exam seed; 8: era2-pads' 962600 + 10 i + k scheme
            out.append({"scenario": f"P4a/{c}/{p}", "seed": s, "rep": s - 962000})
    return out


def specs(tree: str) -> list[dict]:
    from stage import exam
    return exam.compile_cells(cells(), "parity", "parity-pnp", False, library_pkg=REF / "library", harness_dir=REF / "harness",
                              candidate="reference", lab=Path(f"/data/jane-hegemon/lab/{tree}"))


def run(name: str, tree: str, lanes: int, port0: int, box_id: str) -> None:
    from stage import box as B
    box = B.own_box(box_id)
    sp = specs(tree)
    if os.environ.get("PNP_REVERSE"):   # a helper lane from the end of the same queue (merge by cell key)
        sp = sp[::-1]
    if os.environ.get("PNP_SLICE"):     # a helper on a slice of the same queue (merge by cell key)
        a_, b_ = (int(x) for x in os.environ["PNP_SLICE"].split(":"))
        sp = sp[a_:b_]
    local = OUT / name
    local.mkdir(parents=True, exist_ok=True)
    (local / "plan.json").write_text(json.dumps({"episodes": sp}, indent=1))
    (local / "meta.json").write_text(json.dumps({"box": box_id, "tree": tree, "lanes": lanes, "port0": port0,
                                                 "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
    B.install_library(box, REF / "library")
    B.install_harness(box, REF / "harness")
    sdir, sver = B.build_src(src_dir=REPO)
    content = B.src_content(sver)
    B._put_bundle(box, sdir, content)
    log(f"{name}: {len(sp)} specs, bundle {sver}, tree {tree}, box {box_id}")
    rdir = f"jh/actuator/{name}"
    B.bash(box, f"mkdir -p ~/{rdir}", 30)
    assert B.rsync(box, str(local / "plan.json"), f"{rdir}/plan.json", 120) == 0
    boot = os.environ.get("PNP_LAB_BOOT", "")   # D109 rule 4 (jh-paused-boot copy): PNP_LAB_BOOT=paused -> paused servers
    if boot not in ("", "paused"):
        raise SystemExit(f"PNP_LAB_BOOT={boot!r}: want paused or unset")
    cmd = (f"{B.env_prelude(tree, content)}{'; export LAB_BOOT=' + boot if boot else ''}; timeout 21600 python -u -m learning.eval.batch "
           f"--plan ~/{rdir}/plan.json --out ~/{rdir}/out --lanes {lanes} --port0 {port0} --episode-timeout 2400")
    rc, out, err = B.bash(box, f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{rdir}/batch.log 2>&1 < /dev/null & "
                               f"echo $! > ~/{rdir}/batch.pid; echo started $(cat ~/{rdir}/batch.pid)", 60)
    log(f"{name}: {out.strip()} {err[-200:]}")


def pull(name: str) -> None:
    from stage import box as B
    meta = json.loads((OUT / name / "meta.json").read_text())
    box = B.own_box(meta["box"])
    B.rsync(box, f"jh/actuator/{name}/", str(OUT / name) + "/", 900, down=True,
            extra=["--exclude", "*.mp4", "--exclude", "*.mcap", "--exclude", "server_*.log", "--exclude", "_stage",
                   "--exclude", "trace.json"])


def rows(name: str) -> dict:
    out = {}
    for f in sorted((OUT / name).rglob("result.json")):
        r = json.loads(f.read_text())
        jh = r.get("jh") or {}
        key = f"{r.get('condition') or 'nominal'}/{r.get('profile') or jh.get('profile') or ''}/s{r.get('seed')}"
        out[key] = {"seed": r.get("seed"), "cond": r.get("condition"), "valid": r.get("valid"), "success": r.get("success"),
                    "strict": r.get("success_strict"), "mode": r.get("failure_mode"), "slip": "slip" in str(r.get("failure_mode") or "") or "dropped" in str(r.get("failure_mode") or "")
                    or "slipped" in str(r.get("robot_reason") or ""), "wall": r.get("wall_s"),
                    "tq": r.get("peak_torque_ratio_max"), "dq": r.get("peak_speed_ratio_max")}
    return out


def table(names: list[str]) -> None:
    for n in names:
        rs = rows(n)
        v = [r for r in rs.values() if r["valid"]]
        modes: dict = {}
        for r in v:
            modes[r["mode"]] = modes.get(r["mode"], 0) + 1
        print(f"{n}: rows {len(rs)} valid {len(v)} invalid {len(rs) - len(v)} success {sum(bool(r['success']) for r in v)} "
              f"strict {sum(bool(r['strict']) for r in v)} slips {sum(bool(r['slip']) for r in v)} modes {modes} "
              f"peak torque/peak-rating max {max([r['tq'] or 0 for r in v] or [0])} speed/no-load max {max([r['dq'] or 0 for r in v] or [0])}")


def pairs(a: str, b: str) -> dict:
    """Paired cells valid in both: flips each way, the success difference b - a and its 95 % interval (paired normal
    approximation on the per-cell differences)."""
    ra, rb = rows(a), rows(b)
    ks = sorted(k for k in ra if k in rb and ra[k]["valid"] and rb[k]["valid"])
    d = [int(bool(rb[k]["success"])) - int(bool(ra[k]["success"])) for k in ks]
    n = len(d)
    if not n:
        return {"n": 0}
    m = sum(d) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / max(1, n - 1))
    h = 1.96 * sd / math.sqrt(n)
    res = {"n": n, "a_success": sum(int(bool(ra[k]["success"])) for k in ks), "b_success": sum(int(bool(rb[k]["success"])) for k in ks),
           "a_only": [k for k, x in zip(ks, d) if x < 0], "b_only": [k for k, x in zip(ks, d) if x > 0],
           "diff": round(m, 4), "ci95": [round(m - h, 4), round(m + h, 4)]}
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        run(a[1], a[a.index("--tree") + 1], int(a[a.index("--lanes") + 1]), int(a[a.index("--port0") + 1]),
            a[a.index("--box") + 1] if "--box" in a else BOX)
    elif a[0] == "pull":
        for n in a[1:]:
            pull(n)
    elif a[0] == "table":
        table(a[1:])
    elif a[0] == "pairs":
        pairs(a[1], a[2])
    elif a[0] == "specs":
        print(len(specs(a[1] if len(a) > 1 else "b069f37")))
