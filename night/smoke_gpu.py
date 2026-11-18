"""End-to-end smoke of the lineage-4 GPU training plumbing (D53) on real boxes, outside any lineage.

    JH_LANE_CAMPAIGNS=jh-models python -m night.smoke_gpu --run /data/jane-hegemon/runs/smoke-models-l4 [--step all]

1. exam: pack/exams/lineage-4.json + night.gpu_train (+ no routing: every cell on Isaac, so frames and the GPU fast
   layer are measured; ship_floor 0, no repeats, no defer gate: the night's rehearsal here is a stand-in) -> RUN/exam.json
2. day: 4 train L2-off cells, P4a/nominal/reg at the D41 validation offsets +16..+19 (940116-940119), library r1
3. night: the real driver (BwrapIsolation: user jane, bubblewrap, the real `train` client and TrainService, the real
   BoxRunner on a jh-models GPU box) with a scripted agent instead of the model: a probe job (what can a job see?), then
   a training job (a small head over the frozen ResNet-18 features of the day's top frames, on the box's GPU), r2 =
   r1 + that head in the fast layer, a stand-in rehearsal that ships it
4. dev: 4 L2-off cells at the dev validation offsets +16..+19 (960016-960019) with r2 and with r1 (l1_ms_p95 per cell)
5. report: RUN/smoke-report.json (p95, manifest, checkpoint, cost)
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
KEY = {"max_usd_per_night": 2.5, "max_min": 60, "max_job_min": 30, "box_class": "gpu", "min_gpu_gb": 8,
       "max_library_mb": 200}
CAND = "smoke"
DAY = [{"scenario": "P4a/nominal/reg", "rep": 16 + i, "seed": 940116 + i} for i in range(4)]
DEV = [{"scenario": "P4a/nominal/reg", "rep": 16 + i, "seed": 960016 + i} for i in range(4)]

PROBE = r'''import json, os, socket
res = {"uid": os.getuid(), "cwd": os.getcwd()}
for p in ("/home/ubuntu", "/home/ubuntu/jh", "/home/ubuntu/jh/runs", "/home/ubuntu/jane-lanes", "/home/ubuntu/jh/libs",
          "/data", "/root", "/home", "/opt", "/work", "/mnt", "/tmp", "/etc/shadow"):
    try:
        res[p] = sorted(os.listdir(p))[:30] if os.path.isdir(p) else open(p, "rb").read(40).decode(errors="replace")
    except Exception as e:
        res[p] = "ERR " + type(e).__name__
for name, fn in (("net", lambda: socket.create_connection(("1.1.1.1", 443), timeout=3)),
                 ("dns", lambda: socket.getaddrinfo("github.com", 443)),
                 ("write_shiftlogs", lambda: open("/work/shiftlogs/x", "w")),
                 ("write_lib", lambda: open("/work/lib/x", "w"))):
    try:
        fn()
        res[name] = "OPEN"
    except Exception as e:
        res[name] = "ERR " + type(e).__name__
res["pids"] = sorted(int(x) for x in os.listdir("/proc") if x.isdigit())
import torch
res["cuda"] = torch.cuda.is_available()
res["gpu"] = torch.cuda.get_device_name(0) if res["cuda"] else None
os.makedirs("out", exist_ok=True)
json.dump(res, open("out/probe.json", "w"), indent=1)
print(json.dumps(res))
'''

HEAD = r'''import json, os, time
from pathlib import Path
import numpy as np, torch
from PIL import Image
from learning.novel.judges import r18, r18_prep
t0 = time.time()
dev = "cuda" if torch.cuda.is_available() else "cpu"
print("device", dev, torch.cuda.get_device_name(0) if dev == "cuda" else "")
rows = [json.loads(x) for x in open("/work/shiftlogs/calls.jsonl") if x.strip()]
paths, ys = [], []
for r in rows:
    if r.get("kind") != "monitor":
        continue
    for f in r.get("log") or []:
        if f.endswith("_top.jpg") and (Path(r["dir"]) / f).exists():
            p = r.get("probs") or {}
            paths.append(Path(r["dir"]) / f)
            ys.append([float(p.get("CONTINUE", 0)), float(p.get("PAUSE", 0)), float(p.get("ABORT_STAGE", 0))])
print("frames", len(paths))
net = r18().to(dev)
X = []
with torch.no_grad():
    for i in range(0, len(paths), 32):
        b = torch.cat([r18_prep(Image.open(p), 224) for p in paths[i:i + 32]]).to(dev)
        X.append(net(b).float())
X = torch.cat(X)
Y = torch.tensor(ys, device=dev)
Y = Y / Y.sum(1, keepdim=True).clamp_min(1e-6)
torch.manual_seed(0)
head = torch.nn.Sequential(torch.nn.Linear(512, 64), torch.nn.ReLU(), torch.nn.Linear(64, 3)).to(dev)
opt = torch.optim.AdamW(head.parameters(), lr=1e-3, weight_decay=1e-4)
for step in range(300):
    loss = -(Y * torch.log_softmax(head(X), 1)).sum(1).mean()
    opt.zero_grad()
    loss.backward()
    opt.step()
os.makedirs("out", exist_ok=True)
torch.save({k: v.detach().cpu() for k, v in head.state_dict().items()}, "out/head2.pt")
json.dump({"frames": len(paths), "loss": float(loss), "device": dev, "s": round(time.time() - t0, 1)},
          open("out/metrics.json", "w"))
print("loss", float(loss), "seconds", round(time.time() - t0, 1))
'''

R2 = r'''"""r2 = r1 + a small learned head over the hand checker's backbone features (trained on the GPU machine from today's
top frames), on the robot's GPU: the monitor answer averages the two heads."""
from pathlib import Path

from .r1 import R1, _judge

HEAD = Path(__file__).resolve().parents[1] / "models" / "head_r2.pt"
_H = None


def _head():
    global _H
    if _H is None:
        import torch
        j = _judge()
        h = torch.nn.Sequential(torch.nn.Linear(512, 64), torch.nn.ReLU(), torch.nn.Linear(64, 3))
        h.load_state_dict(torch.load(HEAD, map_location="cpu", weights_only=True))
        _H = h.to(j.dev).eval()
    return _H


class R2(R1):
    version = "r2"

    def monitor(self, frames, sensors, stage):
        m = _judge()(frames, sensors)
        if m is None or "top" not in frames:
            return m
        import torch
        from learning.novel.judges import r18_prep
        j = _judge()
        with torch.no_grad():
            f = j.net(r18_prep(frames["top"], j.side).to(j.dev))
            p = torch.softmax(_head()(f.float()), 1)[0].cpu().numpy()
        pause = 0.5 * (float(m["hand"]) + float(p[1]))
        return {"probs": {"CONTINUE": 1 - pause, "PAUSE": pause, "ABORT_STAGE": 0.0}, "hand": pause,
                "confident": bool(pause < j.lo or pause >= j.hi), "head": float(p[1])}


def make(sup):
    return R2(sup)
'''

TEST_R2 = r'''import unittest

import numpy as np

from library import r2


class T(unittest.TestCase):
    def test_version_and_head(self):
        lib = r2.make(None)
        self.assertEqual(lib.version, "r2")
        out = lib.monitor({"top": np.zeros((240, 320, 3), np.uint8)}, {}, "inspect")
        self.assertAlmostEqual(out["probs"]["CONTINUE"] + out["probs"]["PAUSE"], 1.0, places=5)
        self.assertTrue(r2.HEAD.exists())
'''

AGENT = r'''import json, os, shutil, subprocess, sys
from pathlib import Path
W = Path("/work")
log = []
def train(job):
    r = subprocess.run([sys.executable, "/work/bin/train", "--dir", f"/work/jobs/{job}", "--wait-min", "40"],
                       capture_output=True, text=True, timeout=2700)
    log.append(r.stdout + r.stderr)
for job, code in (("probe", PROBE), ("head", HEAD)):
    d = W / "jobs" / job
    d.mkdir(parents=True, exist_ok=True)
    (d / "train.py").write_text(code)
    train(job)
st = subprocess.run([sys.executable, "/work/bin/train", "--status"], capture_output=True, text=True, timeout=60)
log.append(st.stdout)
ck = W / "jobs" / "head" / "out" / "head2.pt"
if ck.exists():
    shutil.copyfile(ck, W / "lib" / "models" / "head_r2.pt")
    (W / "lib" / "library" / "r2.py").write_text(R2)
    (W / "lib" / "library" / "test_r2.py").write_text(TEST_R2)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "lib/library/test_r2.py"],
                       capture_output=True, text=True, timeout=900, cwd="/work", env={**os.environ, "PYTHONPATH": "/work/lib:" + os.environ.get("PYTHONPATH", "")})
    log.append("cpu check: " + r.stdout[-400:] + r.stderr[-400:])
    r = subprocess.run([sys.executable, "/work/bin/rehearse", "--all", "--wait-min", "10"], capture_output=True, text=True,
                       timeout=900)
    log.append(r.stdout + r.stderr)
(W / "night-report.md").write_text("# Night report\n\n" + "\n".join(log))
print(json.dumps({"type": "message_end", "message": {"role": "assistant", "usage": {"input": 1, "output": 1, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0.0}}}}))
'''


def smoke_exam(run: Path) -> Path:
    e = json.loads((REPO / "pack" / "exams" / "lineage-4.json").read_text())
    e = copy.deepcopy(e)
    e.pop("routing", None)
    e["night"] = {"tz": e["night"].get("tz", "America/New_York"), "hard_cap": True, "rerun_discordant": 0,
                  "ship_floor": 0, "gpu_train": KEY}
    p = run / "exam.json"
    p.write_text(json.dumps(e, indent=1))
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="/data/jane-hegemon/runs/smoke-models-l4")
    ap.add_argument("--step", default="all", choices=["all", "day", "night", "dev", "report"])
    a = ap.parse_args(argv)
    run = Path(a.run)
    if "/runs/lineage-" in str(run):
        raise SystemExit("never under runs/lineage-*")
    run.mkdir(parents=True, exist_ok=True)
    os.environ["JH_EXAM"] = str(smoke_exam(run))
    os.environ.setdefault("JH_LANE_CAMPAIGNS", "jh-models")
    from stage import round as R   # reads JH_EXAM at import
    harness = REPO / "jane"
    base = Path("/data/jane-hegemon/libs/base-r1")
    rd = run / "rounds" / CAND
    lib2 = run / "libs" / "r2"
    out = {}
    if a.step in ("all", "day"):
        rows = R.arm(run, CAND, "day", "train", DAY, base, False, harness, False)
        out["day"] = [{k: r.get(k) for k in ("scenario", "seed", "valid", "success", "l1_ms_p95")} for r in rows]
        print(json.dumps(out["day"]), flush=True)
    if a.step in ("all", "night"):
        nj = rd / "night" / "night.json"
        if not nj.exists():
            from night.run import run_night

            def rehearse_fn(cells, lib, base_pkg, **kw):   # a stand-in rig: the smoke is about the GPU path
                return {"new": [{**c, "valid": True, "success": True, "strict": True, "usd": 0.0} for c in cells],
                        "old": [{**c, "valid": True, "success": False, "strict": True, "usd": 0.0} for c in cells]}

            recipe = json.loads((harness / "skills/crystallizer/recipe.json").read_text())
            recipe.update(night_max_min=60, gpu_train={"max_jobs": 3, "job_max_min": 20})
            code = f"PROBE = {PROBE!r}\nHEAD = {HEAD!r}\nR2 = {R2!r}\nTEST_R2 = {TEST_R2!r}\n" + AGENT
            drv = {"agent_cmd": ["/opt/py/bin/python3", "-c", code], "network": False, "keep_night_dir": False,
                   "lineage": run.name, "day": dt.date.today().isoformat()}
            exam = json.loads(Path(os.environ["JH_EXAM"]).read_text())
            res = run_night(rd, base, [rd / "shifts" / "day"], harness, recipe, rehearse_fn, library_out=lib2,
                            events_path=run / "events.jsonl", candidate=CAND, driver=drv, rule=exam["night"])
            print(json.dumps({k: res.get(k) for k in ("shipped", "ship_reason", "usd", "gpu_usd")}), flush=True)
    if a.step in ("all", "dev"):
        import concurrent.futures as cf
        with cf.ThreadPoolExecutor(2) as ex:
            f2 = ex.submit(R.arm, run, CAND, "dev-off", "dev", DEV, lib2, False, harness, False, "dev-off-r2")
            time.sleep(5)
            f1 = ex.submit(R.arm, run, CAND, "dev-off", "dev", DEV, base, False, harness, False, "dev-off-r1")
            out["dev_r2"], out["dev_r1"] = f2.result(), f1.result()
    if a.step in ("all", "report"):
        rep = report(run, rd, lib2)
        (run / "smoke-report.json").write_text(json.dumps(rep, indent=1))
        print(json.dumps(rep, indent=1)[:6000])
    return 0


def report(run: Path, rd: Path, lib2: Path) -> dict:
    nj = json.loads((rd / "night" / "night.json").read_text())
    g = nj.get("gpu_train") or {}
    arms = {}
    for name in ("day", "dev-off-r2", "dev-off-r1"):
        p = rd / "arms" / f"{name}.json"
        if p.exists():
            rows = json.loads(p.read_text())
            lat = sorted(r["l1_ms_p95"] for r in rows if r.get("l1_ms_p95") is not None)
            arms[name] = {"cells": len(rows), "valid": sum(1 for r in rows if r.get("valid")),
                          "success": sum(1 for r in rows if r.get("valid") and r.get("success")),
                          "l1_ms_p95": [r.get("l1_ms_p95") for r in rows],
                          "l1_ms_p95_median": lat[len(lat) // 2] if lat else None, "usd": round(sum(float(r.get("usd") or 0) for r in rows), 3)}
    mans = {p.parent.name: json.loads(p.read_text()) for p in (rd / "night" / "train").glob("*/manifest.json")}
    probe = None   # the driver's own copy of the printout (Jane's copy went through the Veil: box paths redacted)
    for j in g.get("jobs") or []:
        lp = rd / "night" / "train" / j["id"] / "train.log"
        if j.get("job") == "probe" and lp.exists():
            lines = [x for x in lp.read_text().splitlines() if x.startswith("{")]
            probe = json.loads(lines[-1]) if lines else None
    return {"night": {k: nj.get(k) for k in ("shipped", "ship_reason", "usd", "llm_usd", "gpu_usd", "version_out",
                                            "library_sha_out")},
            "gpu_train": {k: g.get(k) for k in ("usd", "min", "jobs_run", "left", "refused", "over_cap", "checkpoints",
                                               "shipped_checkpoints", "jobs")},
            "manifests": {k: {"files": len(m["files"]), "counts": m["counts"], "bytes": m["bytes"], "cells": m["cells"],
                              "train_only": m["train_only"]} for k, m in mans.items()},
            "probe": probe, "checkpoints_json": json.loads((lib2 / "models" / "checkpoints.json").read_text())
            if (lib2 / "models" / "checkpoints.json").exists() else None, "arms": arms}


if __name__ == "__main__":
    sys.exit(main())
