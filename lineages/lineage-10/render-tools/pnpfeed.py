"""era2-feed guard: pick-and-place with the D83 frozen reference (L2 off) on era2-contact's 24 parity cells (P4a nominal,
v1:friction_low, v1:different_ball x reg, hard x seeds 962900..962903; its rigid runs A 21/24 and B 20/24 are the
run-to-run range), once per feed, both arms on ONE box. The hook is floor.escalation in both arms; the imx678 arm sets
floor.camera.model "imx678-v1" and runs a bundle built with lineages/lineage-10/boundary.patch applied (the main tree
is restored right after the build). --lib base-r1 runs the base library (the P4a teacher of the dressed control) instead.

    cd /data/jane-hegemon/wt/era2-feed
    python3 pnpfeed.py run NAME --feed v1|imx678 --tree <lab tree> --lanes N --port0 P --box ID [--lib ref|base]
    python3 pnpfeed.py wait NAME ; python3 pnpfeed.py table NAME ... ; python3 pnpfeed.py pairs A B
"""
from __future__ import annotations

import json
import math
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

REPO = Path("/data/jane-hegemon/wt/era2-render-guard")
sys.path.insert(0, str(REPO))
OUT = Path("/data/jane-hegemon/scratch/era2-render/pnp")
CONDS = ("nominal", "v1:friction_low", "v1:different_ball")
SEEDS = (962900, 962901, 962902, 962903)
REF = Path("/data/jane-hegemon/stage/reference/ref-r1rs-2c7c6cb5")
BASE = Path("/data/jane-hegemon/libs/base-r1")
PATCH = REPO / "lineages/lineage-10/boundary.patch"


def log(m):
    print(time.strftime("%H:%M:%S ") + m, flush=True)


def specs(tree: str, feed: str, lib: str) -> list[dict]:
    from stage import exam
    cells = []
    for i, (c, p) in enumerate((c, p) for c in CONDS for p in ("reg", "hard")):
        for k in range(len(SEEDS)):
            s = 962900 + 10 * i + k
            cells.append({"scenario": f"P4a/{c}/{p}", "seed": s, "rep": s - 962000})
    lp = REF / "library" if lib == "ref" else BASE
    sp = exam.compile_cells(cells, "parity", "parity-pnp", False, library_pkg=lp, harness_dir=REF / "harness",
                            candidate="reference", lab=Path(f"/data/jane-hegemon/lab/{tree}"))
    for s in sp:
        s["hooks"] = ["floor.escalation:make_hook" if h == "floor.hook:make_hook" else h for h in s.get("hooks") or []]
        if feed in ("imx678", "imx678lin"):
            s["floor"] = {**s["floor"], "camera": {"model": "imx678-v1"}}
        if feed == "imx678lin":   # era2-render: + the sensor's linear response (lab a74bcfb+ look, = level 8)
            srv = s["params"].setdefault("server", {})
            srv["env"] = {**(srv.get("env") or {}), "LAB_RENDER_LOOK": "sensor-linear-v1"}
    return sp


def bundle(box, B, feed: str) -> str:
    patched = False
    if feed in ("imx678", "imx678lin"):
        subprocess.run(["git", "apply", str(PATCH)], cwd=REPO, check=True, timeout=60)
        patched = True
    try:
        sdir, sver = B.build_src(src_dir=REPO)
    finally:
        if patched:
            subprocess.run(["git", "apply", "--reverse", str(PATCH)], cwd=REPO, check=True, timeout=60)
    content = B.src_content(sver)
    B._put_bundle(box, sdir, content)
    if feed in ("imx678", "imx678lin"):
        rc, o, e = B.bash(box, f"grep -c CAM3 ~/jh/srcs/{content}/floor/escalation.py", 30)
        assert o.strip() not in ("", "0"), f"bundle {content} has no patched escalation: {o} {e}"
    return content


def run(name: str, feed: str, tree: str, lanes: int, port0: int, box_id: str, lib: str, cells: str = "0:24") -> None:
    from stage import box as B
    box = B.own_box(box_id)
    a, b = (int(x) for x in cells.split(":"))
    sp = specs(tree, feed, lib)[a:b]
    local = OUT / name
    local.mkdir(parents=True, exist_ok=True)
    (local / "plan.json").write_text(json.dumps({"episodes": sp}, indent=1))
    (local / "meta.json").write_text(json.dumps({"box": box_id, "tree": tree, "feed": feed, "lib": lib}))
    if lib == "ref":
        B.install_library(box, REF / "library")
    else:
        B.install_library(box, BASE)
    B.install_harness(box, REF / "harness")
    content = bundle(box, B, feed)
    log(f"{name}: {len(sp)} specs, bundle {content}, tree {tree}, feed {feed}, lib {lib}")
    rdir = f"jh/era2render/{name}"
    B.bash(box, f"rm -rf ~/{rdir} && mkdir -p ~/{rdir}", 30)
    assert B.rsync(box, str(local / "plan.json"), f"{rdir}/plan.json", 120) == 0
    cmd = (f"{B.env_prelude(tree, content)}; timeout 7000 python -u -m learning.eval.batch "
           f"--plan ~/{rdir}/plan.json --out ~/{rdir}/out --lanes {lanes} --port0 {port0} --episode-timeout 2400")
    rc, out, err = B.bash(box, f"nohup setsid bash -c {shlex.quote(cmd)} > ~/{rdir}/batch.log 2>&1 < /dev/null & "
                               f"echo $! > ~/{rdir}/batch.pid; echo started", 60)
    log(f"{name}: {out.strip()} {err[-200:]}")


def wait(name: str, budget: int = 7000) -> None:
    from stage import box as B
    meta = json.loads((OUT / name / "meta.json").read_text())
    box = B.own_box(meta["box"])
    rdir = f"jh/era2render/{name}"
    t0 = time.time()
    while time.time() - t0 < budget:
        rc, o, _ = B.bash(box, f"P=$(cat ~/{rdir}/batch.pid); if [[ \"$P\" =~ ^[0-9]+$ ]] && kill -0 $P 2>/dev/null; "
                               f"then echo RUNNING; else echo DONE; fi; grep -c 'success=' ~/{rdir}/batch.log || true", 60)
        log(f"{name}: {o.split()}")
        if "DONE" in o:
            break
        time.sleep(60)
    B.rsync(box, f"{rdir}/", str(OUT / name) + "/", 900, down=True,
            extra=["--exclude", "*.mp4", "--exclude", "*.mcap", "--exclude", "server_*.log", "--exclude", "_stage"])


def rows(name: str) -> dict:
    out = {}
    for f in sorted(x for n in name.split("+") for x in (OUT / n).rglob("result.json")):
        r = json.loads(f.read_text())
        out[f"{r.get('condition') or 'nominal'}/s{r.get('seed')}"] = {
            "valid": r.get("valid"), "success": r.get("success"), "strict": r.get("success_strict"),
            "mode": r.get("failure_mode")}
    return out


def table(names: list[str]) -> None:
    for n in names:
        rs = rows(n)
        v = [r for r in rs.values() if r["valid"]]
        modes: dict = {}
        for r in v:
            modes[r["mode"]] = modes.get(r["mode"], 0) + 1
        print(f"{n}: rows {len(rs)} valid {len(v)} success {sum(bool(r['success']) for r in v)} "
              f"strict {sum(bool(r['strict']) for r in v)} modes {modes}")


def pairs(a: str, b: str) -> None:
    ra, rb = rows(a), rows(b)
    ks = sorted(k for k in ra if k in rb and ra[k]["valid"] and rb[k]["valid"])
    d = [int(bool(rb[k]["success"])) - int(bool(ra[k]["success"])) for k in ks]
    print(json.dumps({"n": len(ks), "a": sum(int(bool(ra[k]["success"])) for k in ks),
                      "b": sum(int(bool(rb[k]["success"])) for k in ks),
                      "a_only": [k for k, x in zip(ks, d) if x < 0], "b_only": [k for k, x in zip(ks, d) if x > 0]}))


if __name__ == "__main__":
    a = sys.argv[1:]
    g = lambda k, d=None: a[a.index(k) + 1] if k in a else d  # noqa: E731
    if a[0] == "run":
        run(a[1], g("--feed"), g("--tree"), int(g("--lanes")), int(g("--port0")), g("--box"), g("--lib", "ref"),
            g("--cells", "0:24"))
    elif a[0] == "wait":
        wait(a[1])
    elif a[0] == "table":
        table(a[1:])
    elif a[0] == "pairs":
        pairs(a[1], a[2])
